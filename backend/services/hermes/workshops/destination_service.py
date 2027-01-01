"""
Destino y encadenamiento de Hermes Studio (AD-8, AD-9).

Los posts de los talleres de contenido se crean aquí (los del Editorial ya existen
en su propuesta), siempre con `user_id` + `instagram_account_id`: sin `user_id` son
invisibles para la UI con RLS. Una sesión se despacha una sola vez: el paso
`ready → dispatched | stored` es una actualización condicional (doble envío → 409).
"""

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi.responses import JSONResponse

from database.supabase_client import get_supabase_admin_client
from models.schemas import User, WorkshopType
from services.analytics.analytics_service import AnalyticsService
from services.analytics.performance_insights import post_format
from services.carousel_children import save_slides_children
from services.hermes.workshops.base_workshop import get_workshop, piece_draft
from services.hermes.workshops.radar_recommendations import get_recommendation
from services.hermes.workshops.workshop_service import (
    WorkshopConflict,
    WorkshopInvalid,
    WorkshopNotFound,
    _context,
    _load_account,
    _load_session,
    _load_substeps,
    _now,
    create_session,
    get_session,
)
from services.post_publish_service import PublishedButNotSaved, publish_post_now
from utils.timezones import effective_timezone, local_to_utc, local_today, to_local

logger = logging.getLogger(__name__)

# Encadenamiento permitido (AD-9): origen → destinos
CHAIN_MATRIX: Dict[str, Tuple[str, ...]] = {
    WorkshopType.RADAR_INTELLIGENCE.value: (
        WorkshopType.RAPID_REACTION.value,
        WorkshopType.EDITORIAL_PLANNER.value,
    ),
    WorkshopType.RAPID_REACTION.value: (WorkshopType.DAILY_STORIES.value,),
    WorkshopType.EDITORIAL_PLANNER.value: (
        WorkshopType.DAILY_STORIES.value,
        WorkshopType.REPURPOSING_EVERGREEN.value,
    ),
    WorkshopType.REPURPOSING_EVERGREEN.value: (WorkshopType.EDITORIAL_PLANNER.value,),
}
# Fabricación terminada: el resultado del origen ya se puede encadenar
_CHAINABLE = {"review", "ready", "stored", "dispatched"}
DEFAULT_HOUR = 9
SCHEDULE_HORIZON_DAYS = 60


class WorkshopQuotaExceeded(Exception):
    """Cupo diario de publicaciones de Instagram agotado (429)."""


class WorkshopMediaRequired(WorkshopInvalid):
    """Posts sin imagen ni foto de Drive: programarlos los dejaría "programados" sin
    que nunca se publiquen (422 MEDIA_REQUIRED)."""

    def __init__(self, post_ids: List[int]):
        super().__init__("Añade una imagen a las publicaciones antes de programarlas")
        self.post_ids = post_ids


# --- Posts ---


def create_draft_posts(account: Dict[str, Any], drafts: List[Dict[str, Any]]) -> List[int]:
    """Inserta las piezas como posts `draft` de la cuenta y devuelve sus ids."""
    supabase = get_supabase_admin_client()
    ids = []
    for draft in drafts:
        res = (
            supabase.table("posts")
            .insert(
                {
                    **draft,
                    "user_id": account.get("user_id"),
                    "instagram_account_id": account["id"],
                    "status": "draft",
                    "is_ai_generated": True,
                }
            )
            .execute()
        )
        ids.append(res.data[0]["id"])
        save_slides_children(supabase, res.data[0])
    return ids


def _session_posts(session: Dict[str, Any], account: Dict[str, Any]) -> List[int]:
    """Posts de la sesión, creándolos la primera vez (un reintento no duplica). Los
    del Editorial son los de su propuesta."""
    substeps = _load_substeps(str(session["id"]))
    metadata = session.get("metadata") or {}
    if session["workshop_type"] == WorkshopType.EDITORIAL_PLANNER.value:
        produce = next((s.get("payload") or {} for s in substeps if s["step_key"] == "produce"), {})
        post_ids = list(produce.get("post_ids") or [])
        if post_ids and post_ids != metadata.get("post_ids"):
            session["metadata"] = {**metadata, "post_ids": post_ids}
            get_supabase_admin_client().table("workshop_sessions").update(
                {"metadata": session["metadata"]}
            ).eq("id", session["id"]).execute()
        return post_ids

    if metadata.get("post_ids"):
        existing = (
            get_supabase_admin_client()
            .table("posts")
            .select("id")
            .in_("id", metadata["post_ids"])
            .execute()
            .data
            or []
        )
        if len(existing) == len(metadata["post_ids"]):
            return list(metadata["post_ids"])

    workshop = get_workshop(session["workshop_type"])
    post_ids = create_draft_posts(
        account, workshop.drafts(_context(session, account, substeps, substeps[-1]))
    )
    if post_ids:
        session["metadata"] = {**metadata, "post_ids": post_ids}
        get_supabase_admin_client().table("workshop_sessions").update(
            {"metadata": session["metadata"]}
        ).eq("id", session["id"]).execute()
    return post_ids


def _parse_hour(value: Any) -> Optional[int]:
    """ "19:00", "9:30" o 19 → 19."""
    try:
        return int(str(value).split(":")[0]) % 24
    except (TypeError, ValueError):
        return None


def _busy_days(account_id: int, tz: str) -> Set[date]:
    """Días locales que ya tienen un post programado."""
    res = (
        get_supabase_admin_client()
        .table("posts")
        .select("scheduled_at")
        .eq("instagram_account_id", account_id)
        .eq("status", "scheduled")
        .gte("scheduled_at", datetime.now(timezone.utc).isoformat())
        .execute()
    )
    days = set()
    for row in res.data or []:
        try:
            days.add(
                to_local(
                    datetime.fromisoformat(str(row["scheduled_at"]).replace("Z", "+00:00")), tz
                ).date()
            )
        except (KeyError, TypeError, ValueError):
            continue
    return days


def next_best_slots(
    account: Dict[str, Any],
    count: int,
    exclude_days: Optional[Set[date]] = None,
    weekdays: Optional[List[int]] = None,
    margin: timedelta = timedelta(0),
) -> List[datetime]:
    """Próximos `count` huecos (UTC) en los horarios con mejor rendimiento de la cuenta
    (`get_empirical_scheduling_data`, si no `best_times`, si no 09:00), en su zona:
    uno por día y saltando los días que ya tienen un post programado. Opcional: días
    locales a excluir, solo ciertos días de la semana (0=lunes) y un margen mínimo
    respecto a ahora."""
    tz = effective_timezone(account)
    try:
        empirical = AnalyticsService(
            db_client=get_supabase_admin_client()
        ).get_empirical_scheduling_data(account["id"])
    except Exception:
        logger.warning(
            "empirical scheduling failed for account_id=%s", account["id"], exc_info=True
        )
        empirical = {}
    by_weekday = empirical.get("best_times_by_weekday") or {}
    fallback = next(
        (
            h
            for h in map(
                _parse_hour, (empirical.get("top_times") or []) + (account.get("best_times") or [])
            )
            if h is not None
        ),
        DEFAULT_HOUR,
    )
    busy = _busy_days(account["id"], tz) | (exclude_days or set())
    now = datetime.now(timezone.utc) + margin
    slots: List[datetime] = []
    today = local_today(tz)
    for offset in range(SCHEDULE_HORIZON_DAYS):
        if len(slots) == count:
            break
        day = today + timedelta(days=offset)
        if day in busy or (weekdays is not None and day.weekday() not in weekdays):
            continue
        weekday_hour = by_weekday.get(day.weekday(), by_weekday.get(str(day.weekday())))
        hour = _parse_hour(weekday_hour) if weekday_hour is not None else None
        candidate = local_to_utc(
            datetime.combine(day, time(hour if hour is not None else fallback)), tz
        )
        if candidate > now:
            slots.append(candidate)
    return slots


def _in_two_hours() -> datetime:
    """Ahora + 2 h, redondeado al siguiente cuarto de hora."""
    target = datetime.now(timezone.utc) + timedelta(hours=2)
    rounded = target.replace(second=0, microsecond=0) + timedelta(minutes=-target.minute % 15)
    return rounded if rounded >= target else rounded + timedelta(minutes=15)


def _missing_media(post_ids: List[int]) -> List[int]:
    rows = (
        get_supabase_admin_client()
        .table("posts")
        .select("id, media_url, drive_file_id, content_format, post_type, content_structure")
        .in_("id", post_ids)
        .execute()
        .data
        or []
    )
    from services.story_sequence_service import is_sequence, missing_frames

    # Una secuencia tiene imagen solo si la tienen todas sus pantallas (AD-6)
    with_media = {
        r["id"]
        for r in rows
        if (
            not missing_frames(r)
            if is_sequence(r)
            else r.get("media_url") or r.get("drive_file_id")
        )
    }
    return [post_id for post_id in post_ids if post_id not in with_media]


def _materialize_drive_photo(post_id: int) -> None:
    """Publicar ahora necesita `media_url`: una foto de Drive se sube antes a Storage,
    como hace `schedule_post` al programar."""
    from services.post_media import materialize_drive_media, needs_media_materialize

    post = (
        get_supabase_admin_client().table("posts").select("*").eq("id", post_id).execute().data[0]
    )
    if not needs_media_materialize(post):
        return
    try:
        materialize_drive_media(post)
    except ValueError as e:
        raise WorkshopInvalid(str(e)) from e


def _schedule(post_ids: List[int], times: List[datetime]) -> int:
    """Posts `scheduled` en sus horas. Solo los que tienen media (o foto de Drive)
    reciben job de publicación, como al aprobar una propuesta."""
    from services.scheduler.post_scheduler import PostScheduler, require_scheduling_enabled

    require_scheduling_enabled()  # AD-2: en modo pasivo, ningún post queda en 'scheduled'
    supabase = get_supabase_admin_client()
    posts = {
        p["id"]: p
        for p in supabase.table("posts")
        .select("id, media_url, drive_file_id")
        .in_("id", post_ids)
        .execute()
        .data
        or []
    }
    scheduler = PostScheduler()
    jobs = 0
    for post_id, when in zip(post_ids, times, strict=False):
        supabase.table("posts").update(
            {"status": "scheduled", "scheduled_at": when.isoformat()}
        ).eq("id", post_id).execute()
        post = posts.get(post_id) or {}
        if post.get("media_url") or post.get("drive_file_id"):
            try:
                scheduler.schedule_post(post_id, when)
                jobs += 1
            except Exception:
                logger.warning("Could not schedule post %s", post_id, exc_info=True)
    return jobs


class ProposalAlreadyResolved(WorkshopConflict):
    """La propuesta ya no está pendiente: se cierra la sesión según su estado en vez de volver a ready."""

    def __init__(
        self, proposal_status: str, message: str = "La propuesta ya no está pendiente de aprobación"
    ):
        super().__init__(message)
        self.proposal_status = proposal_status


def sync_proposal_workshop_session(
    proposal_id: str,
    action: str,
    account_id: Optional[int] = None,
    client: Optional[Any] = None,
) -> None:
    """Sincroniza la sesión Editorial cuando su propuesta se aprueba o rechaza.

    Helper síncrono compartido entre agent_routes (web) y telegram_service.
    Filtra por account_id (si se conoce) y por `metadata.proposal_id`.
    action: 'approve'/'approved' -> status='dispatched', stage='destination'
            'reject'/'rejected' -> status='discarded'
    Nunca lanza excepción: la propuesta ya está resuelta y quien llama debe poder
    seguir (p. ej. programar sus posts).
    """
    supabase = client or get_supabase_admin_client()
    if not account_id:
        try:
            prop_res = (
                supabase.table("content_proposals")
                .select("account_id")
                .eq("id", proposal_id)
                .execute()
            )
            if prop_res.data:
                account_id = prop_res.data[0].get("account_id")
        except Exception as e:
            logger.warning(f"No se pudo consultar account_id para propuesta {proposal_id}: {e}")

    if action == "unapprove":
        # Deshacer la aprobación: la sesión despachada vuelve a Revisión (nunca reabre una descartada)
        try:
            query = (
                supabase.table("workshop_sessions")
                .select("id, status")
                .eq("workshop_type", WorkshopType.EDITORIAL_PLANNER.value)
                .eq("metadata->>proposal_id", str(proposal_id))
            )
            if account_id:
                query = query.eq("account_id", account_id)
            for s in query.execute().data or []:
                if s.get("status") == "dispatched":
                    supabase.table("workshop_sessions").update(
                        {
                            "status": "review",
                            "stage": "review",
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        }
                    ).eq("id", s["id"]).execute()
        except Exception as e:
            logger.warning(
                f"No se pudo reabrir la sesión Editorial de la propuesta {proposal_id}: {e}"
            )
        return

    target_status = "dispatched" if action in ("approve", "approved") else "discarded"
    payload: Dict[str, Any] = {
        "status": target_status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if target_status == "dispatched":
        payload["stage"] = "destination"
    try:
        query = (
            supabase.table("workshop_sessions")
            .select("id, status")
            .eq("workshop_type", WorkshopType.EDITORIAL_PLANNER.value)
            .eq("metadata->>proposal_id", str(proposal_id))
        )
        if account_id:
            query = query.eq("account_id", account_id)
        for s in query.execute().data or []:
            if s.get("status") not in ("dispatched", "discarded"):
                supabase.table("workshop_sessions").update(payload).eq("id", s["id"]).execute()
    except Exception as e:
        logger.warning(
            f"No se pudo sincronizar la sesión Editorial de la propuesta {proposal_id}: {e}"
        )


# --- Despacho ---


def _claim(session: Dict[str, Any], status: str) -> None:
    res = (
        get_supabase_admin_client()
        .table("workshop_sessions")
        .update({"status": status, "stage": "destination", "updated_at": _now()})
        .eq("id", session["id"])
        .eq("status", "ready")
        .execute()
    )
    if not res.data:
        raise WorkshopConflict("La sesión ya se envió a su destino")


def _release(session: Dict[str, Any]) -> None:
    get_supabase_admin_client().table("workshop_sessions").update(
        {"status": "ready", "updated_at": _now()}
    ).eq("id", session["id"]).execute()


def _save_instagram_post_id(session: Dict[str, Any], instagram_post_id: str) -> None:
    """Best effort: deja en la sesión el id de Instagram que no se pudo guardar en el post."""
    try:
        metadata = {
            **(_load_session(session["id"]).get("metadata") or {}),
            "instagram_post_id": instagram_post_id,
        }
        get_supabase_admin_client().table("workshop_sessions").update(
            {"metadata": metadata, "updated_at": _now()}
        ).eq("id", session["id"]).execute()
    except Exception:
        logger.exception(
            "Session %s: could not save instagram_post_id %s", session["id"], instagram_post_id
        )


def dispatch_session(
    session_id: str,
    action: str,
    current_user: User,
    decisions: Optional[List[Any]] = None,
) -> Dict[str, Any]:
    """Envía el resultado aprobado a su destino (AD-8): calendario, publicar ahora, en
    2 h o almacén. 409 si no está lista o ya se envió; 422 si la acción no es de
    este taller, no hay piezas o falta la imagen para programar o publicar; 429 con el cupo de
    Instagram agotado. El Editorial al calendario pasa por la aprobación única (AD-11):
    `LatePostsPending` (409 `late_posts`) con publicaciones pasadas sin `decisions`;
    si se omiten todas, la sesión queda descartada."""
    from services.hermes.workshops.approval_service import (
        apply_approval,
        load_proposal,
        plan_approval,
    )

    session = _load_session(session_id)
    workshop = get_workshop(session["workshop_type"])
    if action not in workshop.DESTINATIONS:
        raise WorkshopInvalid("Acción de destino no válida para este taller")
    if session["status"] in ("dispatched", "stored"):
        raise WorkshopConflict("La sesión ya se envió a su destino")
    if session["status"] == "review":
        raise WorkshopConflict("Aprueba la revisión antes de enviar la sesión")
    if session["status"] != "ready":
        raise WorkshopConflict("La sesión aún no ha terminado de fabricarse")

    final_status = "stored" if action == "save_draft" else "dispatched"
    _claim(session, final_status)
    try:
        account = _load_account(session["account_id"])
        post_ids = _session_posts(session, account)
        if not post_ids:
            raise WorkshopInvalid("La sesión no tiene piezas que enviar")
        proposal_id = (session.get("metadata") or {}).get("proposal_id")
        is_editorial_proposal = session[
            "workshop_type"
        ] == WorkshopType.EDITORIAL_PLANNER.value and bool(proposal_id)
        plan = None
        if action == "calendar" and is_editorial_proposal:
            # Una propuesta ya resuelta cierra la sesión antes de exigir imagen; las
            # publicaciones omitidas no la necesitan
            plan = plan_approval(
                get_supabase_admin_client(),
                load_proposal(get_supabase_admin_client(), proposal_id),
                account,
                decisions,
            )
            missing = _missing_media(list(plan.schedule)) if plan.schedule else []
            if missing:
                raise WorkshopMediaRequired(missing)
        elif action in ("calendar", "in_2h", "publish_now"):
            # Publicar ahora solo publica la primera pieza
            missing = _missing_media(post_ids[:1] if action == "publish_now" else post_ids)
            if missing:
                # Los borradores quedan creados: se les añade la imagen y se reintenta
                raise WorkshopMediaRequired(missing)

        if action == "calendar":
            if plan is not None:
                from services.scheduler.post_scheduler import PostScheduler

                if (
                    apply_approval(get_supabase_admin_client(), plan, PostScheduler)["status"]
                    == "rejected"
                ):
                    # Omitidas todas: la semana queda libre para volver a planificarse
                    final_status = "discarded"
                    get_supabase_admin_client().table("workshop_sessions").update(
                        {"status": final_status, "updated_at": _now()}
                    ).eq("id", session["id"]).execute()
            else:
                _schedule(post_ids, next_best_slots(account, len(post_ids)))
        elif action == "in_2h":
            _schedule(post_ids, [_in_two_hours()] * len(post_ids))
        elif action == "publish_now":
            _materialize_drive_photo(post_ids[0])
            result = publish_post_now(post_ids[0], current_user, get_supabase_admin_client())
            if isinstance(result, JSONResponse):
                raise WorkshopQuotaExceeded(
                    "Se ha alcanzado el límite diario de publicaciones de Instagram (100 en 24 h). Inténtalo más tarde."
                )
    except ProposalAlreadyResolved as exc:
        # Si la propuesta ya estaba resuelta, cerrar la sesión según su estado en vez de devolverla a ready
        closed_status = (
            "dispatched" if exc.proposal_status in ("approved", "dispatched") else "discarded"
        )
        update_data: Dict[str, Any] = {"status": closed_status, "updated_at": _now()}
        if closed_status == "dispatched":
            update_data["stage"] = "destination"
        get_supabase_admin_client().table("workshop_sessions").update(update_data).eq(
            "id", session["id"]
        ).execute()
        raise
    except PublishedButNotSaved as exc:
        # Ya salió en Instagram: la sesión queda enviada para que un reintento no lo duplique
        logger.error(
            "Session %s published post %s as %s but could not save it",
            session["id"],
            post_ids[0],
            exc.instagram_post_id,
        )
        if exc.instagram_post_id:
            _save_instagram_post_id(session, exc.instagram_post_id)
        raise
    except Exception:
        # Los posts creados se quedan en la sesión: reintentar no los duplica
        _release(session)
        raise
    return {"dispatched": True, "posts_count": len(post_ids), "status": final_status}


# --- Encadenamiento ---


def _first_line(text: str) -> str:
    return next((line.strip() for line in (text or "").splitlines() if line.strip()), "")


def _post(post_id: Any) -> Dict[str, Any]:
    res = (
        get_supabase_admin_client()
        .table("posts")
        .select("id, content, content_format, post_type")
        .eq("id", post_id)
        .execute()
    )
    return (res.data or [{}])[0]


def _chained_input(source: Dict[str, Any], target_type: str, index: int) -> Dict[str, Any]:
    """Entrada del taller destino rellena con el resultado del origen (AD-9)."""
    payloads = {s["step_key"]: s.get("payload") or {} for s in source["substeps"]}
    source_type = source["workshop_type"]
    if source_type == WorkshopType.RADAR_INTELLIGENCE.value:
        directives = (payloads.get("synthesis") or {}).get("directives") or []
        if not directives:
            raise WorkshopInvalid("El Radar no dejó ninguna tendencia que encadenar")
        directive = directives[min(index, len(directives) - 1)]
        trend = f"{directive.get('title')}: {directive.get('summary') or ''}".strip(": ")
        return (
            {"topic": trend}
            if target_type == WorkshopType.RAPID_REACTION.value
            else {"brief": f"Tendencia a aprovechar esta semana: {trend}"}
        )
    if source_type == WorkshopType.RAPID_REACTION.value:
        piece = payloads.get("piece") or {}
        return {
            "topic": f"{piece.get('angle') or ''}. Gancho: {_first_line(piece.get('caption') or '')}".strip(
                ". "
            )
        }
    # Editorial: el post elegido de la semana
    post_ids = (payloads.get("produce") or {}).get("post_ids") or []
    if not post_ids:
        raise WorkshopInvalid("El Editorial no produjo ninguna publicación que encadenar")
    post = _post(post_ids[min(index, len(post_ids) - 1)])
    if target_type == WorkshopType.DAILY_STORIES.value:
        return {
            "topic": f"Amplifica el post: {_first_line(post.get('content') or '')}",
            "source_post_id": post.get("id"),
        }
    return {
        "source_post": post.get("content") or "",
        "original_post_type": post_format(post) or "post",
        "source_post_id": post.get("id"),
    }


def _recommendation_input(
    source: Dict[str, Any], target_type: str, recommendation_id: int
) -> Dict[str, Any]:
    """Entrada con una idea aprobada de la bandeja del Radar (AD-18) como tema."""
    if source["workshop_type"] != WorkshopType.RADAR_INTELLIGENCE.value:
        raise WorkshopInvalid("Solo el Radar encadena recomendaciones")
    rec = get_recommendation(recommendation_id)
    if str(rec.get("account_id")) != str(source["account_id"]):
        raise WorkshopNotFound()
    if rec.get("status") != "approved" or (rec.get("action") or {}).get("type") != "idea":
        raise WorkshopConflict("Solo se fabrican las ideas aprobadas")
    idea = f"{rec.get('title')}: {rec.get('summary') or ''}".strip(": ")
    return (
        {"topic": idea}
        if target_type == WorkshopType.RAPID_REACTION.value
        else {"brief": f"Idea del Radar a fabricar: {idea}"}
    )


def chain_session(
    session_id: str, target_type: str, index: int = 0, recommendation_id: Optional[int] = None
) -> Dict[str, Any]:
    """Crea una sesión nueva del taller destino (`trigger='chained'`) con la Entrada
    rellena; el origen no cambia. Reciclaje → Editorial deja la pieza como borrador
    sugerido para el primer hueco libre (sesión `stored`), sin relanzar run_session.
    Con `recommendation_id`, la Entrada es esa idea aprobada del Radar.
    422 fuera de la matriz; 409 si el origen aún no terminó de fabricar."""
    source = get_session(session_id)
    if target_type not in CHAIN_MATRIX.get(source["workshop_type"], ()):
        raise WorkshopInvalid("Estos talleres no se pueden encadenar")
    if source["status"] not in _CHAINABLE:
        raise WorkshopConflict("El taller de origen aún no ha terminado de fabricar")
    metadata = {"source_session_id": str(source["id"])}
    if recommendation_id is not None:
        return create_session(
            source["account_id"],
            target_type,
            _recommendation_input(source, target_type, recommendation_id),
            "chained",
            metadata={**metadata, "recommendation_id": recommendation_id},
        )

    if source["workshop_type"] == WorkshopType.REPURPOSING_EVERGREEN.value:
        piece = next(
            (s.get("payload") or {} for s in source["substeps"] if s["step_key"] == "repurpose"), {}
        )
        if not piece.get("caption"):
            raise WorkshopInvalid("El Reciclaje no tiene una pieza que enviar al Editorial")
        account = _load_account(source["account_id"])
        gap = next(iter(next_best_slots(account, 1)), None)
        suggested_gap = gap.isoformat() if gap else None
        draft = {
            **piece_draft(piece["format"], piece["caption"], piece.get("piece") or {}),
            "ai_metadata": {"suggested_gap": suggested_gap, "source_session_id": str(source["id"])},
        }
        post_ids = create_draft_posts(account, [draft])
        return create_session(
            source["account_id"],
            target_type,
            {"source_post_id": post_ids[0]},
            "chained",
            metadata={**metadata, "post_ids": post_ids, "suggested_gap": suggested_gap},
            status="stored",
        )
    return create_session(
        source["account_id"],
        target_type,
        _chained_input(source, target_type, index),
        "chained",
        metadata=metadata,
    )
