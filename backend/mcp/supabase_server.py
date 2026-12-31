import logging
import re
from datetime import datetime, timedelta, date, timezone
from typing import Optional, List, Dict, Any, Literal
from mcp.server.mcpserver import MCPServer
from database.supabase_client import get_supabase_admin_client
from models.schemas import CalendarSlot
from services.carousel_children import save_slides_children
from services.content_quality import humanize, enforce_hashtag_limit, lint_caption
from utils.timezones import (
    effective_timezone,
    get_zone_info,
    local_today,
    parse_schedule_time,
    to_local,
)
from services.scheduler.fixed_days import resolve_allowed_day, weekdays_from_names
from services.account_timezone import get_account_timezone
from services.campaign_shot_list import normalize_shot_list, week_of_month

logger = logging.getLogger(__name__)

mcp = MCPServer("Supabase Database Server")


def _humanize_for_account(text: str, account: Dict[str, Any]) -> str:
    """Anti-slop filter (AD-4) unless the account disabled it, with its banned phrases."""
    if not account.get("humanizer_enabled", True):
        return text
    cleaned, _ = humanize(text, extra_banned=account.get("banned_phrases") or [])
    return cleaned


@mcp.tool()
def supabase_get_posts(instagram_account_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    """Retrieve posts for a specific Instagram account ID, up to a limit."""
    supabase = get_supabase_admin_client()
    response = (
        supabase.table("posts")
        .select("*")
        .eq("instagram_account_id", instagram_account_id)
        .limit(limit)
        .execute()
    )
    return response.data or []


ACCOUNT_PROFILE_COLUMNS = (
    "id, user_id, username, sector, purpose, target_audience, style_guide, "
    "caption_voice, content_pillars, content_type_mix, default_language, "
    "default_tone, hashtag_strategy, posts_per_week, preferred_days, best_times, "
    "scheduling_mode, drive_folder_id, primary_timezone, detected_timezone, "
    "humanizer_enabled, banned_phrases, agent_memory_summary, last_sync_at"
)


@mcp.tool()
def supabase_get_account(instagram_account_id: int) -> Optional[Dict[str, Any]]:
    """Retrieve account details for a specific Instagram account ID."""
    supabase = get_supabase_admin_client()
    response = (
        supabase.table("instagram_accounts")
        .select(ACCOUNT_PROFILE_COLUMNS)
        .eq("id", instagram_account_id)
        .execute()
    )
    if response.data and len(response.data) > 0:
        return response.data[0]
    return None


@mcp.tool()
def supabase_write_agent_log(
    account_id: int,
    images_scanned: int,
    images_analyzed: int,
    posts_drafted: int,
    error: Optional[str] = None,
    duration_ms: int = 0,
) -> Dict[str, Any]:
    """Write an execution log for the agent to the agent_logs table."""
    supabase = get_supabase_admin_client()
    log_data = {
        "account_id": account_id,
        "images_scanned": images_scanned,
        "images_analyzed": images_analyzed,
        "posts_drafted": posts_drafted,
        "error": error,
        "duration_ms": duration_ms,
    }
    response = supabase.table("agent_logs").insert(log_data).execute()
    if response.data and len(response.data) > 0:
        return response.data[0]
    return {}


def _schedule_to_utc(
    supabase: Any, instagram_account_id: int, value: str, account: Optional[Dict[str, Any]] = None
) -> str:
    """Normaliza la hora que da Hermes a UTC: con offset se respeta; sin offset se
    interpreta en la zona efectiva de la cuenta (AD-11)."""
    if datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None:
        tz = "UTC"
    else:
        if account is None:
            acc_res = (
                supabase.table("instagram_accounts")
                .select("primary_timezone, detected_timezone")
                .eq("id", instagram_account_id)
                .execute()
            )
            account = acc_res.data[0] if acc_res.data else None
        tz = effective_timezone(account)
    return parse_schedule_time(value, tz).strftime("%Y-%m-%dT%H:%M:%SZ")


def _apply_fixed_days(
    supabase: Any, instagram_account_id: int, account: Dict[str, Any], scheduled_at: str
) -> tuple[str, Optional[Dict[str, str]]]:
    """Red de seguridad de días específicos (AD-3): con scheduling_mode='fixed', un post
    en un día no permitido se mueve (misma hora local) al día permitido más adecuado.
    Devuelve (scheduled_at UTC final, schedule_adjustment | None)."""
    allowed = weekdays_from_names(account.get("preferred_days") or [])
    if account.get("scheduling_mode") != "fixed" or not allowed:
        return scheduled_at, None

    tz = effective_timezone(account)
    zone = get_zone_info(tz)
    local_dt = to_local(datetime.fromisoformat(scheduled_at.replace("Z", "+00:00")), tz)
    if local_dt.weekday() in allowed:
        return scheduled_at, None

    week_start = datetime.combine(
        local_dt.date() - timedelta(days=local_dt.weekday()), datetime.min.time(), zone
    )
    week_end = week_start + timedelta(days=7)
    occupied_res = (
        supabase.table("posts")
        .select("scheduled_at")
        .eq("instagram_account_id", instagram_account_id)
        .neq("status", "cancelled")
        .eq("is_collaboration", False)
        .gte("scheduled_at", week_start.astimezone(timezone.utc).isoformat())
        .lt("scheduled_at", week_end.astimezone(timezone.utc).isoformat())
        .execute()
    )
    occupied = {
        to_local(datetime.fromisoformat(str(p["scheduled_at"]).replace("Z", "+00:00")), tz).date()
        for p in (occupied_res.data or [])
        if p.get("scheduled_at")
    }

    def _scores() -> Dict[int, float]:
        from services.analytics.analytics_service import AnalyticsService

        return AnalyticsService(db_client=supabase).get_weekday_engagement_scores(
            instagram_account_id
        )

    new_local, reason = resolve_allowed_day(local_dt, allowed, occupied, _scores, local_today(tz))
    if reason is None:
        return scheduled_at, None
    return (
        new_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        {"from": local_dt.isoformat(), "to": new_local.isoformat(), "reason": reason},
    )


_STRUCTURE_KEYS: Dict[str, tuple] = {
    "carousel": ("slides",),
    "reel": ("hooks", "beats", "on_screen_text"),
}


def _structure_for_format(
    content_format: Optional[str], content_structure: Optional[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """Keeps only the list fields that belong to the format (same shape as piece_draft)."""
    is_carousel = (content_format or "").lower() == "carousel"
    if not isinstance(content_structure, dict):
        if is_carousel:
            raise ValueError("El carrusel requiere entre 2 y 5 fotos.")
        return None
    if is_carousel:
        slides = content_structure.get("slides")
        if not isinstance(slides, list):
            raise ValueError("El carrusel requiere entre 2 y 5 fotos.")
        photos = [
            s
            for s in slides
            if isinstance(s, dict) and (s.get("drive_file_id") or s.get("media_url"))
        ]
        if len(photos) > 5:
            raise ValueError("El carrusel permite un máximo de 5 fotos.")
        if len(photos) < 2:
            raise ValueError("El carrusel requiere entre 2 y 5 fotos.")
    allowed = _STRUCTURE_KEYS.get(content_format or "", ())
    kept = {k: content_structure[k] for k in allowed if isinstance(content_structure.get(k), list)}
    return kept or None


@mcp.tool()
def supabase_create_post(
    instagram_account_id: int,
    caption: str,
    media_url: Optional[str] = None,
    scheduled_publish_time: Optional[str] = None,
    media_product_type: str = "FEED",
    drive_file_id: Optional[str] = None,
    content_format: Optional[Literal["post", "reel", "carousel", "story"]] = None,
    matrix_role: Optional[
        Literal["proof", "teach", "opinion", "offer", "story", "learning", "reflection"]
    ] = None,
    trial_graduation: Optional[Literal["MANUAL", "SS_PERFORMANCE"]] = None,
    content_structure: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a new post draft in the posts table. The caption is cleaned before
    saving: anti-slop humanizer (unless the account disabled it) and a hard limit
    of 5 hashtags. content_format is the post format; matrix_role is the slot's role
    in the weekly content matrix. trial_graduation publishes a Reel as a Trial Reel
    (shown only to non-followers) to test its hook: MANUAL or SS_PERFORMANCE;
    ignored unless content_format is "reel". scheduled_publish_time is ISO 8601 with
    offset; a value without offset is read in the account's time zone.
    content_structure is the piece's structure by format: carousel {"slides": [...]},
    reel {"hooks", "beats", "on_screen_text"}; story and post keep none, and keys that
    don't belong to content_format are dropped. post_type is saved as content_format
    when given (media_product_type otherwise)."""
    supabase = get_supabase_admin_client()
    # Resolve the owning user_id from the account: this tool runs with the
    # service-role client (bypasses RLS), but /api/posts reads with the user's
    # client (RLS: user_id = auth.uid()), so a post without user_id is invisible
    # in the calendar even though it exists.
    acc_res = (
        supabase.table("instagram_accounts")
        .select(
            "user_id, humanizer_enabled, banned_phrases, primary_timezone, detected_timezone, "
            "scheduling_mode, preferred_days"
        )
        .eq("id", instagram_account_id)
        .execute()
    )
    account: Dict[str, Any] = acc_res.data[0] if acc_res.data else {}
    user_id: Optional[str] = account.get("user_id")
    if user_id is None:
        logger.warning(
            "supabase_create_post: no user_id for instagram_account_id=%s", instagram_account_id
        )

    # Quality filter (AD-4): this is Hermes' single write point for captions.
    caption = enforce_hashtag_limit(_humanize_for_account(caption, account))
    quality_report = lint_caption(
        caption, format=content_format or "post", extra_banned=account.get("banned_phrases") or []
    )

    scheduled_at: Optional[str] = None
    if scheduled_publish_time:
        scheduled_at, adjustment = _apply_fixed_days(
            supabase,
            instagram_account_id,
            account,
            _schedule_to_utc(supabase, instagram_account_id, scheduled_publish_time, account),
        )
        if adjustment:
            quality_report["schedule_adjustment"] = adjustment

    post_data = {
        "instagram_account_id": instagram_account_id,
        "user_id": user_id,
        "content": caption,
        "media_url": media_url,
        "scheduled_at": scheduled_at,
        "post_type": content_format or media_product_type,
        "drive_file_id": drive_file_id,
        "status": "draft",
        "is_ai_generated": True,
        "content_format": content_format,
        "matrix_role": matrix_role,
        "quality_report": quality_report,
        "trial_graduation": trial_graduation if content_format == "reel" else None,
        "content_structure": _structure_for_format(content_format, content_structure),
    }
    response = supabase.table("posts").insert(post_data).execute()
    if response.data and len(response.data) > 0:
        save_slides_children(supabase, response.data[0])
        return response.data[0]
    return {}


@mcp.tool()
def supabase_create_proposal(
    instagram_account_id: int, week_start: str, slots: Optional[List[CalendarSlot]] = None
) -> Dict[str, Any]:
    """Create a new content proposal for a week. Each slot MUST include day, theme
    and caption (post_id, image_id, post_type are optional) — this shape is what
    the planner UI renders, so an incomplete slot won't display correctly. status
    is not a caller-settable param — a new proposal always starts pending_approval,
    same principle as supabase_create_monthly_campaign hardcoding its own status.
    Captions and hook_candidates go through the same quality filter as
    supabase_create_post, so a hook chosen later in the planner is already clean."""
    supabase = get_supabase_admin_client()
    acc_res = (
        supabase.table("instagram_accounts")
        .select("humanizer_enabled, banned_phrases")
        .eq("id", instagram_account_id)
        .execute()
    )
    account: Dict[str, Any] = acc_res.data[0] if acc_res.data else {}

    slots_data = []
    for slot in slots or []:
        data = slot.model_dump()
        data["caption"] = enforce_hashtag_limit(_humanize_for_account(data["caption"], account))
        if data.get("hook_candidates"):
            data["hook_candidates"] = [
                _humanize_for_account(h, account) for h in data["hook_candidates"]
            ]
        slots_data.append(data)

    proposal_data = {
        "account_id": instagram_account_id,
        "week_start": week_start,
        "status": "pending_approval",
        "slots": slots_data,
    }
    response = supabase.table("content_proposals").insert(proposal_data).execute()
    if response.data and len(response.data) > 0:
        return response.data[0]
    return {}


@mcp.tool()
def supabase_list_visual_analyses(
    instagram_account_id: int, limit: int = 10
) -> List[Dict[str, Any]]:
    """Retrieve visual analyses for a specific Instagram account ID, up to a limit."""
    supabase = get_supabase_admin_client()
    response = (
        supabase.table("visual_analyses")
        .select("*")
        .eq("account_id", instagram_account_id)
        .limit(limit)
        .execute()
    )
    return response.data or []


@mcp.tool()
def supabase_save_visual_analysis(
    instagram_account_id: int, drive_file_id: str, analysis_result: Dict[str, Any]
) -> Dict[str, Any]:
    """Save a new visual analysis record."""
    supabase = get_supabase_admin_client()
    analysis_data = {
        "account_id": instagram_account_id,
        "drive_file_id": drive_file_id,
        "gemini_description": analysis_result,
    }
    response = supabase.table("visual_analyses").insert(analysis_data).execute()
    if response.data and len(response.data) > 0:
        return response.data[0]
    return {}


@mcp.tool()
def supabase_get_campaign(
    instagram_account_id: int, week_start: str, include_pending: bool = False
) -> Dict[str, Any]:
    """Retrieve the monthly campaign context for the week starting on week_start
    (YYYY-MM-DD): a formatted text of this week's narrative/commercial focus plus
    any milestones landing in that week. Returns has_campaign=False when there's no
    campaign configured for that month. By default only an approved campaign is
    considered — a pending Hermes draft never leaks into caption generation unless
    the caller explicitly opts in with include_pending=True."""
    supabase = get_supabase_admin_client()
    week_start_date = date.fromisoformat(week_start)
    month_date = week_start_date.replace(day=1).isoformat()

    response = (
        supabase.table("monthly_campaigns")
        .select("*")
        .eq("account_id", instagram_account_id)
        .eq("month_date", month_date)
        .execute()
    )
    campaign = response.data[0] if response.data else None

    if campaign and not include_pending and campaign.get("status", "approved") != "approved":
        campaign = None

    if not campaign:
        return {
            "has_campaign": False,
            "campaign_id": None,
            "context_text": "",
            "milestones_in_range": [],
        }

    week = week_of_month(week_start_date)
    focus = (campaign.get("weekly_focus") or {}).get(str(week), "").strip()

    week_end = week_start_date + timedelta(days=6)
    milestones_in_range = [
        m
        for m in (campaign.get("milestones") or [])
        if m.get("date") and week_start_date.isoformat() <= m["date"] <= week_end.isoformat()
    ]

    if not focus and not milestones_in_range:
        return {
            "has_campaign": True,
            "campaign_id": campaign["id"],
            "context_text": "",
            "milestones_in_range": [],
        }

    strategy_mode = campaign.get("strategy_mode", "personal_storyline")
    title = campaign.get("title", "")

    if strategy_mode == "commercial_campaign":
        parts = [f"ENFOQUE DE CAMPAÑA DEL MES: '{title}' (campaña comercial)."]
        if focus:
            parts.append(
                f"Foco de esta semana: {focus}. Alinea el lenguaje y las CTAs con este objetivo del embudo."
            )
    else:
        parts = [f"HILO NARRATIVO DEL MES: '{title}' (historia personal)."]
        if focus:
            parts.append(
                f"Esta semana el hilo se centra en: {focus}. Continúa la narrativa en primera persona."
            )

    if milestones_in_range:
        events = "; ".join(f"{m['date']}: {m['event']}" for m in milestones_in_range)
        parts.append(
            f"Hitos de esta semana ({events}) — asegúrate de que al menos un post los mencione explícitamente."
        )

    return {
        "has_campaign": True,
        "campaign_id": campaign["id"],
        "context_text": " ".join(parts),
        "milestones_in_range": milestones_in_range,
    }


def _fetch_planned_weeks(supabase, instagram_account_id: int) -> List[str]:
    response = (
        supabase.table("content_proposals")
        .select("week_start")
        .eq("account_id", instagram_account_id)
        .neq("status", "rejected")
        .execute()
    )
    return [row["week_start"] for row in response.data] if response.data else []


@mcp.tool()
def supabase_get_planned_weeks(instagram_account_id: int) -> List[str]:
    """Retrieve list of week starts that already have proposals (not rejected)."""
    supabase = get_supabase_admin_client()
    return _fetch_planned_weeks(supabase, instagram_account_id)


@mcp.tool()
def supabase_get_next_planning_week(instagram_account_id: int) -> str:
    """Deterministically computes the next Monday (week_start, YYYY-MM-DD) not
    covered by a non-rejected proposal, starting from today. Hermes must use this
    value as-is when choosing which week to plan — do not recompute it."""
    supabase = get_supabase_admin_client()
    # "Hoy" en la zona de la cuenta, no en la del servidor (AD-15)
    return next_planning_week(
        supabase, instagram_account_id, local_today(get_account_timezone(instagram_account_id))
    )


def next_planning_week(supabase: Any, instagram_account_id: int, today: date) -> str:
    """Primer lunes desde `today` sin propuesta no rechazada (también lo usa la Entrada del Editorial)."""
    planned = set(_fetch_planned_weeks(supabase, instagram_account_id))
    candidate = today + timedelta(days=(7 - today.weekday()) % 7)
    while candidate.isoformat() in planned:
        candidate += timedelta(days=7)
    return candidate.isoformat()


@mcp.tool()
def supabase_update_last_sync(instagram_account_id: int) -> Dict[str, Any]:
    """Update last_agent_sync timestamp to now for the given Instagram account ID."""
    from datetime import datetime, timezone

    supabase = get_supabase_admin_client()
    now_iso = datetime.now(timezone.utc).isoformat()
    response = (
        supabase.table("instagram_accounts")
        .update({"last_agent_sync": now_iso})
        .eq("id", instagram_account_id)
        .execute()
    )
    if response.data and len(response.data) > 0:
        return response.data[0]
    return {}


@mcp.tool()
def supabase_update_post_schedule(
    instagram_account_id: int, post_id: int, scheduled_at: str
) -> Dict[str, Any]:
    """Update the scheduled publish time for a specific post and reschedule its
    APScheduler publish job so it actually fires at the new time. scheduled_at is
    ISO 8601 with offset; a value without offset is read in the account's time zone."""
    supabase = get_supabase_admin_client()
    scheduled_at = _schedule_to_utc(supabase, instagram_account_id, scheduled_at)
    if datetime.fromisoformat(scheduled_at) <= datetime.now(timezone.utc):
        # AD-16: nunca se mueve un post a una fecha pasada; la fecha actual se conserva
        return {
            "error": "Esa fecha ya ha pasado: la publicación conserva su fecha. Pide una fecha y hora futuras."
        }
    from services.scheduler.post_scheduler import PostScheduler, scheduling_enabled

    passive = not scheduling_enabled()
    if passive:
        # AD-2: un post 'scheduled' es de producción; cambiar su fecha aquí la desincronizaría del job
        current = (
            supabase.table("posts")
            .select("status")
            .eq("id", post_id)
            .eq("instagram_account_id", instagram_account_id)
            .execute()
        )
        if current.data and current.data[0].get("status") == "scheduled":
            return {
                "error": "Programación desactivada en este entorno: la publicación programada conserva su fecha."
            }
    response = (
        supabase.table("posts")
        .update({"scheduled_at": scheduled_at})
        .eq("id", post_id)
        .eq("instagram_account_id", instagram_account_id)
        .execute()
    )
    if not response.data:
        return {}

    updated = response.data[0]
    if updated.get("media_url") and not passive:
        try:
            PostScheduler().reschedule_post(post_id, datetime.fromisoformat(scheduled_at))
        except Exception as e:
            logger.warning(f"No se pudo reprogramar el job de APScheduler para post {post_id}: {e}")
    return updated


@mcp.tool()
def supabase_update_post_collaborators(
    instagram_account_id: int, post_id: int, collaborators: List[str]
) -> Dict[str, Any]:
    """Set the Instagram collaborators (up to 3 usernames, with or without @) of an
    unpublished post of this account. An empty list clears them. Not applied to Stories."""
    from utils.collaborators import normalize_collaborators

    try:
        normalized = normalize_collaborators(collaborators)
    except ValueError as e:
        return {"error": str(e)}
    supabase = get_supabase_admin_client()
    current = (
        supabase.table("posts")
        .select("status")
        .eq("id", post_id)
        .eq("instagram_account_id", instagram_account_id)
        .execute()
    )
    if not current.data:
        return {}
    if current.data[0].get("status") in ("published", "sequence_done"):
        return {"error": "El post ya está publicado: no se pueden cambiar sus colaboradores."}
    response = (
        supabase.table("posts")
        .update({"collaborators": normalized})
        .eq("id", post_id)
        .eq("instagram_account_id", instagram_account_id)
        .neq("status", "published")
        .neq("status", "sequence_done")
        .execute()
    )
    return response.data[0] if response.data else {}


@mcp.tool()
def supabase_update_post_image(
    instagram_account_id: int, post_id: int, drive_file_id: str
) -> Dict[str, Any]:
    """Update the drive file ID/image for a specific post."""
    supabase = get_supabase_admin_client()
    response = (
        supabase.table("posts")
        .update({"drive_file_id": drive_file_id})
        .eq("id", post_id)
        .eq("instagram_account_id", instagram_account_id)
        .execute()
    )
    if response.data and len(response.data) > 0:
        return response.data[0]
    return {}


# Los mismos que CampaignRole en MonthlyCampaignBlock.tsx.
_CAMPAIGN_ROLES = {"proof", "teach", "opinion", "offer", "story", "learning", "reflection"}


def _normalize_weekly_focus(raw: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Rekeys weekly_focus to "1"-"4" using the last number in each key
    (telemetry_2 -> "2", "semana 3" -> "3"). Keys without a valid week are
    dropped; on duplicates the first one wins."""
    normalized: Dict[str, str] = {}
    for key, value in (raw or {}).items():
        numbers = re.findall(r"\d+", str(key))
        week = int(numbers[-1]) if numbers else 0
        if not 1 <= week <= 4:
            logger.warning(
                f"[MonthlyCampaign] weekly_focus key without a valid week dropped: {key!r}"
            )
            continue
        if isinstance(value, dict):
            # La matriz de contenidos hace que el modelo devuelva {focus, matrix_role}.
            role = str(value.get("matrix_role") or "").strip().lower()
            value = str(value.get("focus") or "").strip()
            # El rol se guarda como prefijo, que es lo que el Planner pinta como etiqueta (AD-21).
            if value and role in _CAMPAIGN_ROLES and not value.startswith("["):
                value = f"[{role.capitalize()}] {value}"
        normalized.setdefault(str(week), str(value).strip())
    return normalized


@mcp.tool()
def supabase_create_monthly_campaign(
    instagram_account_id: int,
    month_date: str,
    strategy_mode: str,
    title: str,
    description: Optional[str] = None,
    milestones: Optional[List[Dict[str, Any]]] = None,
    weekly_focus: Optional[Dict[str, Any]] = None,
    shot_list: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Draft a monthly campaign for an account, idempotently: no-ops if a pending
    or approved campaign already exists for that month (returns it as-is),
    replaces a rejected one, and inserts fresh if none exists. Returns
    {"created": bool, "campaign": {...}}."""
    supabase = get_supabase_admin_client()
    existing_res = (
        supabase.table("monthly_campaigns")
        .select("*")
        .eq("account_id", instagram_account_id)
        .eq("month_date", month_date)
        .execute()
    )
    existing = existing_res.data[0] if existing_res.data else None

    if existing and existing.get("status") in ("pending_approval", "approved"):
        return {"created": False, "campaign": existing}

    payload = {
        "account_id": instagram_account_id,
        "month_date": month_date,
        "strategy_mode": strategy_mode,
        "title": title,
        "description": description,
        "milestones": milestones or [],
        "weekly_focus": _normalize_weekly_focus(weekly_focus),
        "shot_list": normalize_shot_list(shot_list, strategy_mode),
        "status": "pending_approval",
        "generated_by": "hermes",
    }

    if existing and existing.get("status") == "rejected":
        response = (
            supabase.table("monthly_campaigns")
            .upsert(payload, on_conflict="account_id,month_date")
            .execute()
        )
    else:
        response = supabase.table("monthly_campaigns").insert(payload).execute()

    campaign = response.data[0] if response.data else {}
    return {"created": True, "campaign": campaign}


@mcp.tool()
def supabase_update_campaign_focus(
    instagram_account_id: int,
    campaign_id: str,
    week_number: int,
    focus_text: str,
) -> Dict[str, Any]:
    """Update the weekly_focus text for a single week (1-4) of a monthly campaign,
    leaving the other weeks untouched."""
    supabase = get_supabase_admin_client()
    existing_res = (
        supabase.table("monthly_campaigns")
        .select("weekly_focus")
        .eq("id", campaign_id)
        .eq("account_id", instagram_account_id)
        .execute()
    )
    if not existing_res.data:
        return {}
    weekly_focus = dict(existing_res.data[0].get("weekly_focus") or {})
    weekly_focus[str(week_number)] = focus_text
    response = (
        supabase.table("monthly_campaigns")
        .update({"weekly_focus": weekly_focus})
        .eq("id", campaign_id)
        .eq("account_id", instagram_account_id)
        .execute()
    )
    return response.data[0] if response.data else {}


@mcp.tool()
def supabase_update_campaign_milestones(
    instagram_account_id: int,
    campaign_id: str,
    milestones: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Replace the full milestones list of a monthly campaign."""
    supabase = get_supabase_admin_client()
    response = (
        supabase.table("monthly_campaigns")
        .update({"milestones": milestones})
        .eq("id", campaign_id)
        .eq("account_id", instagram_account_id)
        .execute()
    )
    return response.data[0] if response.data else {}


@mcp.tool()
def supabase_update_campaign_details(
    instagram_account_id: int,
    campaign_id: str,
    title: Optional[str] = None,
    description: Optional[str] = None,
) -> Dict[str, Any]:
    """Update the title and/or description of a monthly campaign."""
    supabase = get_supabase_admin_client()
    updates: Dict[str, Any] = {}
    if title is not None:
        updates["title"] = title
    if description is not None:
        updates["description"] = description
    if not updates:
        return {}
    response = (
        supabase.table("monthly_campaigns")
        .update(updates)
        .eq("id", campaign_id)
        .eq("account_id", instagram_account_id)
        .execute()
    )
    return response.data[0] if response.data else {}
