"""Entrada del Editorial: lo que usará Hermes para planificar la próxima semana, sin
llamar a Gemini (semana, estrategia, huecos libres y fotos candidatas de Drive)."""

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional

from mcp.supabase_server import next_planning_week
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
    posts = (
        client.table("posts")
        .select("drive_file_id")
        .eq("instagram_account_id", account_id)
        .in_("status", ["draft", "scheduled", "published"])
        .execute()
        .data
        or []
    )
    used = {r["drive_file_id"] for r in posts if r.get("drive_file_id")}
    proposals = (
        client.table("content_proposals")
        .select("slots")
        .eq("account_id", account_id)
        .in_("status", ["pending_approval", "approved"])
        .execute()
        .data
        or []
    )
    for prop in proposals:
        for slot in prop.get("slots") or []:
            if isinstance(slot, dict) and slot.get("image_id"):
                used.add(slot["image_id"])
    return used


def _drive_candidates(client: Any, account: Dict[str, Any]) -> Optional[int]:
    """Fotos de la carpeta de Drive aún sin usar; None si Drive no está vinculado o falla."""
    if not account.get("drive_folder_id") or not account.get("user_id"):
        return None
    from services.google_drive_connector import get_drive_connector

    try:
        drive = get_drive_connector(str(account["user_id"]))
        files = drive.list_files(folder_id=account["drive_folder_id"])
    except Exception as e:
        logger.warning(
            f"Entrada del Editorial: Drive no disponible para la cuenta {account.get('id')}: {e}"
        )
        return None
    used = _used_drive_ids(client, account["id"])
    images = [f for f in files or [] if str(f.get("mimeType") or "image/").startswith("image/")]
    return len([f for f in images if f.get("id") not in used])


def input_preview(client: Any, account: Dict[str, Any]) -> Dict[str, Any]:
    """Resumen de la Entrada del Editorial para la cuenta (fila completa de instagram_accounts)."""
    from services.hermes.prompts import schedule_conflict_warning

    account_id = account["id"]
    tz = effective_timezone(account)
    week_start = date.fromisoformat(next_planning_week(client, account_id, local_today(tz)))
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
        "drive_candidates": _drive_candidates(client, account),
        "schedule_conflict": schedule_conflict_warning(account, pieces),
    }
