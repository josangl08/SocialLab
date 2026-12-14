"""Entrada del Editorial: lo que usará Hermes para planificar la próxima semana, sin
llamar a Gemini (semana, estrategia, huecos libres y fotos candidatas de Drive)."""

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from mcp.supabase_server import next_planning_week
from services.campaign_shot_list import week_of_month
from services.media_coverage import coverage
from services.post_media import committed_drive_ids
from services.scheduler.fixed_days import weekdays_from_names
from utils.timezones import effective_timezone, get_zone_info, local_today, to_local

logger = logging.getLogger(__name__)

SPANISH_WEEKDAYS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
FORMAT_LABELS = {"post": "post", "carousel": "carrusel", "reel": "reel", "story": "story"}


def _mix_label(mix: Dict[str, Any]) -> str:
    parts = [f"{int(n)} {FORMAT_LABELS.get(k, k)}" for k, n in (mix or {}).items() if n]
    return ", ".join(parts)


def _free_days(client: Any, account_id: int, tz: str, week_start: date, weekdays: List[int]) -> int:
    """Días de la semana (los preferidos o, sin ellos, los 7) sin ninguna publicación ya en el calendario."""
    zone = get_zone_info(tz)
    start = datetime.combine(week_start, time.min, zone)
    end = start + timedelta(days=7) - timedelta(seconds=1)
    rows = (
        client.table("posts")
        .select("scheduled_at")
        .eq("instagram_account_id", account_id)
        .neq("status", "cancelled")
        .gte("scheduled_at", start.astimezone(timezone.utc).isoformat())
        .lte("scheduled_at", end.astimezone(timezone.utc).isoformat())
        .execute()
        .data
        or []
    )
    occupied = {
        to_local(
            datetime.fromisoformat(str(r["scheduled_at"]).replace("Z", "+00:00")), tz
        ).weekday()
        for r in rows
        if r.get("scheduled_at")
    }
    return len([d for d in weekdays if d not in occupied])


def _used_drive_ids(client: Any, account_id: int) -> set:
    """Fotos ya comprometidas en posts o en propuestas activas (mismo criterio que el Plan)."""
    return committed_drive_ids(client, account_id)


def _drive_free_media(client: Any, account: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """(fotos, vídeos) libres en Drive; None si Drive no está vinculado o falla."""
    if not account.get("drive_folder_id") or not account.get("user_id"):
        return None
    from services.google_drive_connector import get_drive_connector

    try:
        drive = get_drive_connector(str(account["user_id"]))
        files = drive.list_files(folder_id=account["drive_folder_id"], raise_errors=True)
    except Exception as e:
        logger.warning(
            f"Entrada del Editorial: Drive no disponible para la cuenta {account.get('id')}: {e}"
        )
        return None
    used = _used_drive_ids(client, account["id"])
    free_files = [f for f in (files or []) if f.get("id") not in used]
    photos = sum(1 for f in free_files if str(f.get("mimeType") or "image/").startswith("image/"))
    videos = sum(1 for f in free_files if str(f.get("mimeType") or "").startswith("video/"))
    return photos, videos


def _drive_candidates(client: Any, account: Dict[str, Any]) -> Optional[int]:
    """Fotos de la carpeta de Drive aún sin usar; None si Drive no está vinculado o falla."""
    media = _drive_free_media(client, account)
    return media[0] if media is not None else None


def current_week_shots(
    client: Any, account_id: int, week_start: date
) -> Tuple[Optional[int], List[Dict[str, str]]]:
    """(semana, peticiones) de la campaña aprobada del mes; (None, []) sin ellas."""
    rows = (
        client.table("monthly_campaigns")
        .select("status, shot_list")
        .eq("account_id", account_id)
        .eq("month_date", week_start.replace(day=1).isoformat())
        .execute()
        .data
        or []
    )
    if not rows or rows[0].get("status", "approved") != "approved":
        return None, []
    week = week_of_month(week_start)
    shot_list = rows[0].get("shot_list")
    raw = shot_list.get(str(week)) if isinstance(shot_list, dict) else None
    items = [i for i in raw if isinstance(i, dict)] if isinstance(raw, list) else []
    return (week, items) if items else (None, [])


def weekly_coverage_for_account(
    client: Any, account: Dict[str, Any], today: Optional[date] = None
) -> Dict[str, Any]:
    """Cobertura semanal, semana que planificará el Editorial y shot_list vigente.

    `today` es la fecha en la que correrá el Editorial (por defecto, hoy en la zona de la cuenta).
    """
    account_id = account["id"]
    tz = effective_timezone(account)
    week_start = date.fromisoformat(
        next_planning_week(client, account_id, today or local_today(tz))
    )
    media = _drive_free_media(client, account)
    free_photos, free_videos = media if media is not None else (None, None)
    cov = coverage(account.get("content_type_mix"), free_photos, free_videos)
    campaign_week, shots = current_week_shots(client, account_id, week_start)
    return {
        "week_start": week_start,
        "coverage": cov,
        "campaign_week": campaign_week,
        "shot_list": shots,
        "free_photos": free_photos,
        "free_videos": free_videos,
    }


def input_preview(client: Any, account: Dict[str, Any]) -> Dict[str, Any]:
    """Resumen de la Entrada del Editorial para la cuenta (fila completa de instagram_accounts)."""
    from services.hermes.prompts import schedule_conflict_warning

    account_id = account["id"]
    tz = effective_timezone(account)
    cov_data = weekly_coverage_for_account(client, account)
    week_start = cov_data["week_start"]
    preferred = sorted(weekdays_from_names(account.get("preferred_days") or []))
    weekdays = preferred or list(range(7))
    pieces = (
        account.get("posts_per_week") or sum((account.get("content_type_mix") or {}).values()) or 0
    )
    return {
        "week_start": week_start.isoformat(),
        "week_end": (week_start + timedelta(days=6)).isoformat(),
        "pieces_per_week": account.get("posts_per_week"),
        "mix": _mix_label(account.get("content_type_mix") or {}),
        "days": [SPANISH_WEEKDAYS[d] for d in preferred],
        "free_slots": _free_days(client, account_id, tz, week_start, weekdays),
        "drive_candidates": cov_data["free_photos"],
        "schedule_conflict": schedule_conflict_warning(account, pieces),
        "coverage": cov_data["coverage"],
        "campaign_week": cov_data["campaign_week"],
        "shot_list": cov_data["shot_list"],
    }
