"""
Motor de talleres de Hermes Studio (AD-2, AD-3, AD-6).

Una sesión recorre los subpasos de Fabricación de su taller en orden y solo se
detiene en una puerta (`review`, o `on_issue` con incidencia), en un subpaso
`stale` o al terminar (Sala de revisión o Destino). Las rutas llaman a
`create_session` / `continue_session` / `request_substep_run` de forma síncrona y
lanzan `run_line` / `execute_substep` en background.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from database.supabase_client import get_supabase_admin_client
from mcp.supabase_server import next_planning_week
from models.schemas import GateMode, ReviewMode, WorkshopType
from services.analytics.performance_insights import post_format
from services.hermes.memory import append_correction
from services.hermes.workshops.base_workshop import (
    LOW_CONFIDENCE,
    BaseWorkshop,
    StepResult,
    WorkshopContext,
    classify_failure,
    get_workshop,
)
from services.hermes.workshops.schedule_service import next_occurrence, resolve_schedule
from services.story_sequence_service import delete_draft_post
from utils.timezones import effective_timezone, to_local, utc_now_naive

logger = logging.getLogger(__name__)

STALE_MESSAGE = "El concepto ha cambiado; pulsa refrescar para sincronizar"
STATUS_CHANGED_MESSAGE = "La sesión ha cambiado mientras tanto; recarga y vuelve a intentarlo"
# Sesiones cerradas: no se pueden reanudar, editar ni regenerar
_CLOSED = {"dispatched", "discarded"}
# Sesión visible en la Planta como la sesión abierta del taller
_OPEN = {"running", "paused", "review", "ready", "failed"}
_HUB_STATES = {
    "running": "working",
    "paused": "needs_review",
    "review": "needs_review",
    "failed": "failed",
    "ready": "ready",
}


class WorkshopNotFound(Exception):
    pass


class WorkshopConflict(Exception):
    pass


class WorkshopInvalid(Exception):
    """Petición que no aplica a este taller (422)."""


# --- Acceso a datos (síncrono; se llama vía asyncio.to_thread) ---


def _now() -> str:
    return utc_now_naive().isoformat()


def _load_session(session_id: str) -> Dict[str, Any]:
    res = (
        get_supabase_admin_client()
        .table("workshop_sessions")
        .select("*")
        .eq("id", session_id)
        .execute()
    )
    if not res.data:
        raise WorkshopNotFound(session_id)
    return res.data[0]


def _load_substeps(session_id: str) -> List[Dict[str, Any]]:
    res = (
        get_supabase_admin_client()
        .table("workshop_substeps")
        .select("*")
        .eq("session_id", session_id)
        .execute()
    )
    return sorted(res.data or [], key=lambda s: s["position"])


def _load_account(account_id: int) -> Dict[str, Any]:
    res = (
        get_supabase_admin_client()
        .table("instagram_accounts")
        .select("*")
        .eq("id", account_id)
        .execute()
    )
    return res.data[0] if res.data else {}


def _update_session(
    session: Dict[str, Any],
    *,
    not_status: Optional[str] = None,
    expected_status: Optional[str] = None,
    **fields: Any,
) -> bool:
    fields["updated_at"] = _now()
    query = (
        get_supabase_admin_client()
        .table("workshop_sessions")
        .update(fields)
        .eq("id", session["id"])
    )
    if not_status is not None:
        query = query.neq("status", not_status)
    if expected_status is not None:
        query = query.eq("status", expected_status)
    res = query.execute()
    if res.data:
        session.update(fields)
        return True
    return False


def _update_substep(substep: Dict[str, Any], **fields: Any) -> None:
    fields["updated_at"] = _now()
    get_supabase_admin_client().table("workshop_substeps").update(fields).eq(
        "id", substep["id"]
    ).execute()
    substep.update(fields)


def _claim_substep(substep: Dict[str, Any]) -> None:
    """Marca el subpaso `running` solo si no lo estaba ya (doble arranque → 409)."""
    res = (
        get_supabase_admin_client()
        .table("workshop_substeps")
        .update({"status": "running", "updated_at": _now()})
        .eq("id", substep["id"])
        .neq("status", "running")
        .execute()
    )
    if not res.data:
        raise WorkshopConflict("Ese paso ya se está ejecutando")
    substep["status"] = "running"


def get_session(session_id: str) -> Dict[str, Any]:
    """Sesión con sus subpasos y comentarios de revisión."""
    session = _load_session(session_id)
    comments = (
        get_supabase_admin_client()
        .table("workshop_review_comments")
        .select("*")
        .eq("session_id", session_id)
        .execute()
    )
    return {
        **session,
        "substeps": _load_substeps(session_id),
        "review_comments": sorted(comments.data or [], key=lambda c: c["id"]),
    }


def create_session(
    account_id: int,
    workshop_type: str,
    input: Dict[str, Any],
    trigger: str = "manual",
    metadata: Optional[Dict[str, Any]] = None,
    status: str = "running",
) -> Dict[str, Any]:
    """Crea la sesión y sus subpasos `pending`. Con `status="queued"` queda en la
    Entrada (cola de Reciclaje), con `"stored"` directamente en el almacén
    (Reciclaje → Editorial); si no, lista para `run_line`."""
    workshop = get_workshop(workshop_type)
    supabase = get_supabase_admin_client()
    res = (
        supabase.table("workshop_sessions")
        .insert(
            {
                "account_id": account_id,
                "workshop_type": workshop_type,
                "trigger": trigger,
                "stage": {"queued": "input", "stored": "destination"}.get(status, "fabrication"),
                "status": status,
                "input": input,
                "metadata": metadata or {},
                "updated_at": _now(),
            }
        )
        .execute()
    )
    session_id = res.data[0]["id"]
    for position, substep in enumerate(workshop.SUBSTEPS, start=1):
        supabase.table("workshop_substeps").insert(
            {
                "session_id": session_id,
                "position": position,
                "step_key": substep.key,
                "status": "pending",
                "payload": {},
                "decision_ids": [],
            }
        ).execute()
    return get_session(session_id)


# --- Ejecución de la línea ---


def _context(
    session: Dict[str, Any],
    account: Dict[str, Any],
    substeps: List[Dict[str, Any]],
    substep: Dict[str, Any],
    slot_index: Optional[int] = None,
    custom_instructions: Optional[str] = None,
    regenerating: bool = False,
) -> WorkshopContext:
    return WorkshopContext(
        session_id=str(session["id"]),
        account_id=session["account_id"],
        account=account,
        trigger=session.get("trigger") or "manual",
        input=session.get("input") or {},
        metadata=session.get("metadata") or {},
        payloads={s["step_key"]: s.get("payload") or {} for s in substeps},
        substep_id=substep["id"],
        slot_index=slot_index,
        custom_instructions=custom_instructions,
        regenerating=regenerating,
    )


def _progress(substeps: List[Dict[str, Any]], substep: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "step_key": substep["step_key"],
        "position": substep["position"],
        "total": len(substeps),
    }


async def _execute(
    workshop: BaseWorkshop,
    session: Dict[str, Any],
    account: Dict[str, Any],
    substeps: List[Dict[str, Any]],
    substep: Dict[str, Any],
    slot_index: Optional[int] = None,
    custom_instructions: Optional[str] = None,
    regenerating: bool = False,
) -> Optional[StepResult]:
    """Ejecuta un subpaso ya `running` y guarda su payload. Un fallo deja el subpaso
    en `error` (conservando su payload anterior) y la sesión `failed` en "paso N de M"."""
    progress = _progress(substeps, substep)
    await asyncio.to_thread(
        _update_session, session, metadata={**(session.get("metadata") or {}), "progress": progress}
    )
    ctx = _context(
        session, account, substeps, substep, slot_index, custom_instructions, regenerating
    )
    try:
        result = await workshop.run_substep(substep["step_key"], ctx)
    except Exception as e:
        code, message = classify_failure(e)
        logger.warning(
            "workshop_step_failed session=%s step=%s",
            session["id"],
            substep["step_key"],
            exc_info=True,
        )
        fresh_session = await asyncio.to_thread(_load_session, session["id"])
        if fresh_session.get("status") == "discarded":
            await asyncio.to_thread(_clean_session_resources, fresh_session)
            return None
        await asyncio.to_thread(
            _update_substep,
            substep,
            status="error",
            payload={**(substep.get("payload") or {}), "error": message},
        )
        metadata = {
            **(fresh_session.get("metadata") or {}),
            "failure": {**progress, "code": code, "message": message},
        }
        metadata.pop("gate", None)
        updated = await asyncio.to_thread(
            _update_session,
            fresh_session,
            not_status="discarded",
            status="failed",
            stage="fabrication",
            metadata=metadata,
        )
        if not updated:
            try:
                fresh = await asyncio.to_thread(_load_session, session["id"])
            except WorkshopNotFound:
                fresh = fresh_session
            target_session = {**fresh, "metadata": {**(fresh.get("metadata") or {}), **metadata}}
            await asyncio.to_thread(_clean_session_resources, target_session)
            return None
        await _notify_telegram(fresh_session, "failed")
        return None

    payload = {**result.payload, "issues": result.issues}
    if result.confidence is not None:
        payload["confidence"] = result.confidence
    # Regenerar un slot añade sus decisiones a las del resto del subpaso
    decision_ids = result.decision_ids
    if slot_index is not None:
        decision_ids = list(dict.fromkeys((substep.get("decision_ids") or []) + decision_ids))
    await asyncio.to_thread(_update_substep, substep, payload=payload, decision_ids=decision_ids)
    fresh_session = await asyncio.to_thread(_load_session, session["id"])
    metadata = {**(fresh_session.get("metadata") or {}), **result.metadata}
    metadata.pop("failure", None)
    updated = await asyncio.to_thread(
        _update_session, fresh_session, not_status="discarded", metadata=metadata
    )
    if not updated or fresh_session.get("status") == "discarded":
        try:
            fresh = await asyncio.to_thread(_load_session, session["id"])
        except WorkshopNotFound:
            fresh = fresh_session
        await asyncio.to_thread(_clean_session_resources, {**fresh, "metadata": metadata})
        return None
    return result


def _gate_reason(
    workshop: BaseWorkshop, gate: GateMode, substep: Dict[str, Any], result: StepResult
) -> Optional[str]:
    """Motivo por el que la línea se para tras este subpaso, o None si sigue (AD-3)."""
    if gate == GateMode.REVIEW:
        label = next(s.label for s in workshop.SUBSTEPS if s.key == substep["step_key"])
        return f"Revisa «{label}» y pulsa Continuar"
    if gate == GateMode.ON_ISSUE:
        if result.issues:
            return "; ".join(result.issues[:3])
        if result.confidence is not None and result.confidence < LOW_CONFIDENCE:
            return f"Hermes tiene poca confianza en este paso ({result.confidence:.2f})"
    return None


async def _notify_telegram(session: Dict[str, Any], status: str) -> None:
    """Aviso por Telegram (AD-20) cuando la línea espera al usuario; best-effort."""
    from services.telegram_review import notify_session

    await notify_session(session, status)


async def _pause(session: Dict[str, Any], substep: Dict[str, Any], reason: str) -> None:
    metadata = {
        **(session.get("metadata") or {}),
        "gate": {
            "step_key": substep["step_key"],
            "position": substep["position"],
            "reason": reason,
        },
    }
    updated = await asyncio.to_thread(
        _update_session,
        session,
        not_status="discarded",
        status="paused",
        stage="fabrication",
        metadata=metadata,
    )
    if not updated:
        try:
            fresh = await asyncio.to_thread(_load_session, session["id"])
        except WorkshopNotFound:
            fresh = session
        target_session = {**fresh, "metadata": {**(fresh.get("metadata") or {}), **metadata}}
        await asyncio.to_thread(_clean_session_resources, target_session)
        return
    await _notify_telegram(session, "paused")


def _delete_draft_posts(session: Dict[str, Any]) -> None:
    supabase = get_supabase_admin_client()
    for pid in (session.get("metadata") or {}).get("post_ids") or []:
        rows = (
            supabase.table("posts")
            .select("id, content_format, post_type, content_structure")
            .eq("id", pid)
            .eq("status", "draft")
            .execute()
            .data
        )
        if not rows:
            continue
        try:
            delete_draft_post(supabase, rows[0])
        except Exception:
            # No se relanza: dejaría la sesión a medias. El borrador queda y se puede eliminar
            logger.exception(f"Post {pid}: no se pudo borrar el borrador sustituido")


def _clean_session_draft_posts(session: Dict[str, Any]) -> None:
    """Borradores de la pieza al regenerarla. En el Editorial son los de la propuesta,
    que se conservan mientras siga viva."""
    if session.get("workshop_type") != WorkshopType.EDITORIAL_PLANNER.value:
        _delete_draft_posts(session)


def _clean_session_resources(session: Dict[str, Any]) -> None:
    """Lo que deja una sesión descartada: borradores; en Editorial, la propuesta si
    está pendiente; en el Radar, las recomendaciones que dejó pendientes."""
    supabase = get_supabase_admin_client()
    workshop_type = session.get("workshop_type")
    if workshop_type == WorkshopType.EDITORIAL_PLANNER.value:
        proposal_id = (session.get("metadata") or {}).get("proposal_id")
        if proposal_id:
            res = (
                supabase.table("content_proposals").select("status").eq("id", proposal_id).execute()
            )
            if res.data and res.data[0].get("status") in ("pending_approval", "pending"):
                from services.hermes.workshops.editorial_workshop import _retire_proposal

                _retire_proposal(proposal_id, client=supabase)
    elif workshop_type == WorkshopType.RADAR_INTELLIGENCE.value:
        # Las ya aprobadas o descartadas por el usuario no se tocan
        supabase.table("account_performance_insights").update({"status": "discarded"}).eq(
            "insight_type", "algorithm_directive"
        ).eq("status", "pending").eq("metrics_payload->>session_id", str(session["id"])).execute()
    _delete_draft_posts(session)


async def _finish(
    workshop: BaseWorkshop,
    session: Dict[str, Any],
    account: Dict[str, Any],
    substeps: List[Dict[str, Any]],
) -> None:
    """Fin de Fabricación: Sala de revisión según REVIEW_MODE (AD-3) o Destino, que
    puede ser automático (p. ej. directivas del Radar)."""
    try:
        fresh_session = await asyncio.to_thread(_load_session, session["id"])
    except WorkshopNotFound:
        fresh_session = session
    if fresh_session.get("status") == "discarded":
        await asyncio.to_thread(_clean_session_resources, fresh_session)
        return
    if fresh_session.get("status") != "running":
        return
    session = fresh_session
    issues = [i for s in substeps for i in (s.get("payload") or {}).get("issues") or []]
    metadata = {
        k: v
        for k, v in (session.get("metadata") or {}).items()
        if k not in ("gate", "progress", "review_refresh")
    }
    needs_review = workshop.REVIEW_MODE == ReviewMode.ALWAYS or (
        workshop.REVIEW_MODE == ReviewMode.ON_ISSUE and issues
    )
    if needs_review:
        review_metadata = {**metadata, "review_issues": issues}
        updated = await asyncio.to_thread(
            _update_session,
            session,
            not_status="discarded",
            status="review",
            stage="review",
            metadata=review_metadata,
        )
        if not updated:
            try:
                fresh = await asyncio.to_thread(_load_session, session["id"])
            except WorkshopNotFound:
                fresh = session
            target_session = {
                **fresh,
                "metadata": {**(fresh.get("metadata") or {}), **review_metadata},
            }
            await asyncio.to_thread(_clean_session_resources, target_session)
            return
        await _notify_telegram(session, "review")
        return
    ctx = _context(session, account, substeps, substeps[-1])
    # Una pieza rehecha desde la Sala de revisión espera al usuario en Destino: el
    # Almacén automático es solo para ejecuciones programadas que nadie ha tocado
    refreshed = bool((session.get("metadata") or {}).get("review_refresh"))
    if (
        session.get("trigger") == "scheduled"
        and "save_draft" in workshop.DESTINATIONS
        and not refreshed
    ):
        # Almacén automático (AD-8/AD-10): una ejecución programada sin incidencias
        # deja sus piezas como borradores; nunca programa ni publica
        await asyncio.to_thread(_clean_session_draft_posts, session)
        from services.hermes.workshops.destination_service import create_draft_posts

        post_ids = await asyncio.to_thread(create_draft_posts, account, workshop.drafts(ctx))
        try:
            fresh = await asyncio.to_thread(_load_session, session["id"])
        except WorkshopNotFound:
            fresh = session
        if fresh.get("status") == "discarded":
            session_with_new_posts = {
                **fresh,
                "metadata": {**(fresh.get("metadata") or {}), "post_ids": post_ids},
            }
            await asyncio.to_thread(_clean_session_resources, session_with_new_posts)
            return
        stored_metadata = {**metadata, "post_ids": post_ids}
        updated = await asyncio.to_thread(
            _update_session,
            session,
            not_status="discarded",
            status="stored",
            stage="destination",
            metadata=stored_metadata,
        )
        if not updated:
            session_with_new_posts = {
                **fresh,
                "metadata": {**(fresh.get("metadata") or {}), **stored_metadata},
            }
            await asyncio.to_thread(_clean_session_resources, session_with_new_posts)
            return
        return
    final_status = await workshop.auto_dispatch(ctx)
    try:
        fresh = await asyncio.to_thread(_load_session, session["id"])
    except WorkshopNotFound:
        fresh = session
    if fresh.get("status") == "discarded":
        await asyncio.to_thread(_clean_session_resources, fresh)
        return
    updated = await asyncio.to_thread(
        _update_session,
        session,
        not_status="discarded",
        status=final_status or "ready",
        stage="destination",
        metadata=metadata,
    )
    if not updated:
        try:
            fresh = await asyncio.to_thread(_load_session, session["id"])
        except WorkshopNotFound:
            fresh = session
        target_session = {**fresh, "metadata": {**(fresh.get("metadata") or {}), **metadata}}
        await asyncio.to_thread(_clean_session_resources, target_session)
        return
    if session.get("status") == "ready":
        await _notify_telegram(session, "ready")


async def run_line(session_id: str) -> None:
    """Avanza la línea desde el primer subpaso sin terminar hasta una puerta, un fallo
    o el final. Solo actúa sobre sesiones `running`."""
    session = await asyncio.to_thread(_load_session, session_id)
    if session["status"] != "running":
        return
    workshop = get_workshop(session["workshop_type"])
    account = await asyncio.to_thread(_load_account, session["account_id"])
    substeps = await asyncio.to_thread(_load_substeps, session_id)

    for substep in substeps:
        if substep["status"] in ("done", "skipped"):
            continue
        if substep["status"] == "running":
            return
        if substep["status"] == "review":
            payload = substep.get("payload") or {}
            await _pause(
                session,
                substep,
                STALE_MESSAGE if payload.get("stale") else payload.get("gate_reason") or "",
            )
            return
        # Descartada mientras corría el paso anterior
        session = await asyncio.to_thread(_load_session, session_id)
        if session["status"] == "discarded":
            await asyncio.to_thread(_clean_session_resources, session)
            return
        if session["status"] != "running":
            return
        await asyncio.to_thread(_claim_substep, substep)
        result = await _execute(workshop, session, account, substeps, substep)
        session = await asyncio.to_thread(_load_session, session_id)
        if session["status"] == "discarded":
            await asyncio.to_thread(_clean_session_resources, session)
            return
        if result is None:
            return
        if session["status"] != "running":
            return
        ctx = _context(session, account, substeps, substep)
        reason = _gate_reason(
            workshop, workshop.gate_for(substep["step_key"], ctx), substep, result
        )
        if reason:
            await asyncio.to_thread(
                _update_substep,
                substep,
                status="review",
                payload={**substep["payload"], "gate_reason": reason},
            )
            await _pause(session, substep, reason)
            return
        await asyncio.to_thread(_update_substep, substep, status="done")

    session = await asyncio.to_thread(_load_session, session_id)
    if session["status"] == "discarded":
        await asyncio.to_thread(_clean_session_resources, session)
        return
    if session["status"] != "running":
        return

    await _finish(workshop, session, account, substeps)


async def start_session(
    account_id: int,
    workshop_type: str,
    input: Dict[str, Any],
    trigger: str = "manual",
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Crea la sesión y ejecuta la línea en el acto (jobs programados y encadenados)."""
    session = await asyncio.to_thread(
        create_session, account_id, workshop_type, input, trigger, metadata
    )
    await run_line(str(session["id"]))
    return await asyncio.to_thread(get_session, str(session["id"]))


def _invalidate_after(
    substeps: List[Dict[str, Any]], position: int, refresh: bool = False
) -> List[Dict[str, Any]]:
    """Los subpasos posteriores ya fabricados pasan a `review` con `stale` (AD-6), o
    con `refresh` vuelven a `pending` para que la línea los rehaga sin pararse."""
    stale = []
    for s in substeps:
        if s["position"] > position and s["status"] in ("done", "review"):
            if refresh:
                _update_substep(s, status="pending")
            else:
                _update_substep(
                    s, status="review", payload={**(s.get("payload") or {}), "stale": True}
                )
            stale.append(s)
    return stale


def _find_substep(substeps: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
    substep = next((s for s in substeps if s["step_key"] == key), None)
    if substep is None:
        raise WorkshopNotFound(key)
    return substep


def _ensure_idle(session: Dict[str, Any], substeps: List[Dict[str, Any]]) -> None:
    if session["status"] in _CLOSED:
        raise WorkshopConflict("La sesión ya está cerrada")
    if session["status"] == "running" or any(s["status"] == "running" for s in substeps):
        raise WorkshopConflict("La línea está trabajando; espera a que termine el paso en curso")


def _proposal_rejected(session: Dict[str, Any]) -> bool:
    """True si la propuesta de la sesión (Editorial) ya está rechazada, p. ej. tras descartar todas las piezas."""
    proposal_id = (session.get("metadata") or {}).get("proposal_id")
    if not proposal_id:
        return False
    res = (
        get_supabase_admin_client()
        .table("content_proposals")
        .select("status")
        .eq("id", proposal_id)
        .execute()
    )
    return bool(res.data) and res.data[0].get("status") == "rejected"


def continue_session(session_id: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """ "Continuar": en una puerta, fusiona lo que envía el usuario (ángulo elegido,
    plan editado…) en ese subpaso, refresca los `stale` y deja la sesión `running`
    para `run_line`. En la Sala de revisión, aprueba y pasa a Destino; en la cola de
    Reciclaje, arranca el candidato. 409 en otro caso."""
    session = _load_session(session_id)
    if session["status"] == "review":
        if _proposal_rejected(session):
            # Se descartaron todas las piezas: no hay nada que enviar a Destino
            if not _update_session(session, expected_status="review", status="discarded"):
                raise WorkshopConflict(STATUS_CHANGED_MESSAGE)
            _clean_session_resources(_load_session(session_id))
            return get_session(session_id)
        if not _update_session(
            session, expected_status="review", status="ready", stage="destination"
        ):
            raise WorkshopConflict(STATUS_CHANGED_MESSAGE)
        return get_session(session_id)
    if session["status"] == "queued":
        # Candidato de la cola de Reciclaje: sale de la Entrada y empieza a fabricarse
        if not _update_session(
            session,
            expected_status="queued",
            status="running",
            stage="fabrication",
            queue_position=None,
        ):
            raise WorkshopConflict(STATUS_CHANGED_MESSAGE)
        _renumber(_open_queue(session["account_id"]))
        return get_session(session_id)
    if session["status"] != "paused":
        raise WorkshopConflict("La sesión no está esperando en una puerta ni en revisión")

    # Primero la sesión: si se descartó entretanto, sus subpasos no se tocan
    metadata = {k: v for k, v in (session.get("metadata") or {}).items() if k != "gate"}
    if not _update_session(
        session, expected_status="paused", status="running", stage="fabrication", metadata=metadata
    ):
        raise WorkshopConflict(STATUS_CHANGED_MESSAGE)
    for s in _load_substeps(session_id):
        if s["status"] != "review":
            continue
        current = {k: v for k, v in (s.get("payload") or {}).items() if k != "gate_reason"}
        if current.get("stale"):
            _update_substep(
                s, status="pending", payload={k: v for k, v in current.items() if k != "stale"}
            )
        else:
            _update_substep(s, status="done", payload={**current, **(payload or {})})
    return get_session(session_id)


def request_substep_run(session_id: str, key: str) -> Dict[str, Any]:
    """Reserva un subpaso para regenerarlo (o reintentarlo). 409 si la línea o ese
    paso ya están en marcha."""
    session = _load_session(session_id)
    substeps = _load_substeps(session_id)
    substep = _find_substep(substeps, key)
    _ensure_idle(session, substeps)
    previous_status = substep["status"]
    _claim_substep(substep)
    before = {**session}
    metadata = {
        k: v
        for k, v in (session.get("metadata") or {}).items()
        if k not in ("gate", "failure", "post_ids")
    }
    if not _update_session(
        session,
        expected_status=session["status"],
        status="running",
        stage="fabrication",
        metadata=metadata,
    ):
        _update_substep(substep, status=previous_status)
        raise WorkshopConflict(STATUS_CHANGED_MESSAGE)
    _clean_session_draft_posts(before)
    return substep


async def execute_substep(
    session_id: str,
    key: str,
    slot_index: Optional[int] = None,
    custom_instructions: Optional[str] = None,
    refresh_after: bool = False,
) -> None:
    """Regenera un subpaso reservado (todo o un solo slot), invalida los posteriores y
    deja que la línea siga hasta la siguiente parada. Con `refresh_after` (pieza
    rehecha desde la Sala de revisión) los posteriores se rehacen en vez de quedar
    `stale`, y la sesión vuelve sola a revisión."""
    session = await asyncio.to_thread(_load_session, session_id)
    if session.get("status") == "discarded":
        await asyncio.to_thread(_clean_session_resources, session)
        return
    workshop = get_workshop(session["workshop_type"])
    account = await asyncio.to_thread(_load_account, session["account_id"])
    substeps = await asyncio.to_thread(_load_substeps, session_id)
    substep = _find_substep(substeps, key)

    result = await _execute(
        workshop,
        session,
        account,
        substeps,
        substep,
        slot_index,
        custom_instructions,
        regenerating=True,
    )
    session = await asyncio.to_thread(_load_session, session_id)
    if session.get("status") == "discarded":
        await asyncio.to_thread(_clean_session_resources, session)
        return
    if result is None:
        return
    if session.get("status") != "running":
        return

    metadata = dict(session.get("metadata") or {})
    if refresh_after:
        metadata["review_refresh"] = True
    if not await asyncio.to_thread(
        _update_session, session, not_status="discarded", metadata=metadata
    ):
        fresh = await asyncio.to_thread(_load_session, session_id)
        await asyncio.to_thread(_clean_session_resources, fresh)
        return

    # La puerta la decide el taller, no el estado previo: un reintento tras `error` también para
    reason = _gate_reason(
        workshop,
        workshop.gate_for(key, _context(session, account, substeps, substep)),
        substep,
        result,
    )
    if reason:
        await asyncio.to_thread(
            _update_substep,
            substep,
            status="review",
            payload={**substep["payload"], "gate_reason": reason},
        )
    else:
        await asyncio.to_thread(_update_substep, substep, status="done")
    await asyncio.to_thread(_invalidate_after, substeps, substep["position"], refresh_after)
    await run_line(session_id)


def patch_substep(session_id: str, key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Edición manual de un subpaso: fusiona el payload y marca `stale` los posteriores."""
    session = _load_session(session_id)
    substeps = _load_substeps(session_id)
    substep = _find_substep(substeps, key)
    _ensure_idle(session, substeps)
    # Primero la sesión (pausa si habrá `stale`): si se descartó entretanto, 409 sin tocar subpasos
    first = next(
        (
            s
            for s in substeps
            if s["position"] > substep["position"] and s["status"] in ("done", "review")
        ),
        None,
    )
    fields: Dict[str, Any] = {}
    if first:
        fields = {
            "status": "paused",
            "stage": "fabrication",
            "metadata": {
                **(session.get("metadata") or {}),
                "gate": {
                    "step_key": first["step_key"],
                    "position": first["position"],
                    "reason": STALE_MESSAGE,
                },
            },
        }
    if not _update_session(session, expected_status=session["status"], **fields):
        raise WorkshopConflict(STATUS_CHANGED_MESSAGE)
    _update_substep(substep, payload={**(substep.get("payload") or {}), **payload, "edited": True})
    _invalidate_after(substeps, substep["position"])
    return get_session(session_id)


# --- Sala de revisión (AD-5) ---


def _slot_of_post(session_id: str, key: str, post_id: int) -> int:
    """Posición actual del slot del post en el payload del subpaso de la pieza."""
    res = (
        get_supabase_admin_client()
        .table("workshop_substeps")
        .select("payload")
        .eq("session_id", session_id)
        .eq("step_key", key)
        .execute()
    )
    slots = ((res.data[0].get("payload") if res.data else None) or {}).get("slots") or []
    for index, slot in enumerate(slots):
        if str(slot.get("post_id")) == str(post_id):
            return index
    raise WorkshopInvalid("Esa pieza ya no está en la sesión")


def _parse_piece_ref(
    workshop: BaseWorkshop, piece_ref: str, session_id: str
) -> Tuple[str, Optional[int]]:
    """`<subpaso>`, `<subpaso>:<slot>` (p. ej. `produce:2`) o `<subpaso>:post-<post_id>`
    → (clave, slot). La forma por post se resuelve a la posición actual de su slot, que
    cambia al descartar otra pieza."""
    key, _, slot = piece_ref.partition(":")
    if not workshop.PIECE_STEP or key != workshop.PIECE_STEP:
        raise WorkshopInvalid("Esta sesión no tiene esa pieza que regenerar")
    if not slot:
        return key, None
    if slot.startswith("post-") and slot[len("post-") :].isdigit():
        return key, _slot_of_post(session_id, key, int(slot[len("post-") :]))
    if not slot.isdigit():
        raise WorkshopInvalid("Referencia de pieza no válida")
    return key, int(slot)


def add_review_comment(
    session_id: str,
    piece_ref: str,
    body: str,
    author_user_id: Optional[str] = None,
    author_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Un comentario enseña al taller: queda en el hilo de la pieza, se registra como
    corrección y se extrae una regla con el `workshop_type` de la sesión (1 llamada).
    Devuelve `{comment, rule}` (rule None si el comentario no expresa una regla)."""
    session = _load_session(session_id)
    if session["status"] not in ("review", "ready"):
        raise WorkshopConflict("La sesión no está en la Sala de revisión")
    supabase = get_supabase_admin_client()
    comment = (
        supabase.table("workshop_review_comments")
        .insert(
            {
                "session_id": session["id"],
                "piece_ref": piece_ref,
                "body": body,
                "author_user_id": author_user_id,
                "author_name": author_name,
            }
        )
        .execute()
        .data[0]
    )

    correction = append_correction(
        session["account_id"],
        "STUDIO_REVIEW",
        body,
        f"Comentario de la Sala de revisión sobre {piece_ref}",
        workshop_type=session["workshop_type"],
    )
    rule = None
    if correction.get("id") is not None:
        rules = (
            supabase.table("account_brand_rules")
            .select("*")
            .eq("account_id", session["account_id"])
            .eq("source_correction_id", correction["id"])
            .execute()
        )
        rule = (rules.data or [None])[0]
        links = {"correction_id": correction["id"], "rule_id": rule["id"] if rule else None}
        supabase.table("workshop_review_comments").update(links).eq("id", comment["id"]).execute()
        comment.update(links)
    return {"comment": comment, "rule": rule}


def piece_target(session_id: str, piece_ref: str) -> Tuple[str, Optional[int]]:
    """(clave, slot) de la pieza de la sesión; 422 si no es una pieza del taller."""
    session = _load_session(session_id)
    return _parse_piece_ref(get_workshop(session["workshop_type"]), piece_ref, session["id"])


def request_piece_regeneration(session_id: str, piece_ref: str) -> Tuple[str, Optional[int]]:
    """ "Regenerar esta pieza con el comentario": reserva el subpaso de la pieza (409
    si la línea trabaja) y devuelve (clave, slot) para `execute_substep`."""
    key, slot_index = piece_target(session_id, piece_ref)
    request_substep_run(session_id, key)
    return key, slot_index


def discard_session(session_id: str) -> Dict[str, Any]:
    session = _load_session(session_id)
    if session["status"] == "dispatched":
        raise WorkshopConflict("La sesión ya se envió a su destino")
    # Primero cerrar: desde aquí las escrituras de la línea en marcha fallan y limpian
    # lo suyo; después limpiar lo que ya tenía la sesión
    if not _update_session(session, not_status="dispatched", status="discarded"):
        raise WorkshopConflict("La sesión ya se envió a su destino")
    _clean_session_resources(_load_session(session_id))
    return {"status": "discarded"}


# --- Cola de Reciclaje (AD-10) ---

MAX_QUEUE = 5
OUTLIER_MIN_MULTIPLE = 2.0
OUTLIER_MIN_AGE_DAYS = 60
OUTLIER_USED_WINDOW_DAYS = 90


def _impressions(post: Dict[str, Any]) -> int:
    perf = post.get("post_performance") or {}
    if isinstance(perf, list):
        perf = perf[0] if perf else {}
    return int(perf.get("impressions") or 0)


def _median(values: List[int]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0
    if n % 2:
        return float(ordered[n // 2])
    return (ordered[n // 2 - 1] + ordered[n // 2]) / 2


def _open_queue(account_id: int) -> List[Dict[str, Any]]:
    """Candidatos `queued` de la cola, en su orden (los nuevos al final)."""
    res = (
        get_supabase_admin_client()
        .table("workshop_sessions")
        .select("id, input, queue_position, status, created_at")
        .eq("account_id", account_id)
        .eq("workshop_type", WorkshopType.REPURPOSING_EVERGREEN.value)
        .eq("trigger", "queue")
        .eq("status", "queued")
        .execute()
    )
    queue = res.data or []
    queue.sort(
        key=lambda s: (
            s.get("queue_position") is None,
            s.get("queue_position") or 0,
            str(s.get("created_at") or ""),
        )
    )
    return queue


def _renumber(queue: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    supabase = get_supabase_admin_client()
    for position, session in enumerate(queue, start=1):
        if session.get("queue_position") != position:
            supabase.table("workshop_sessions").update({"queue_position": position}).eq(
                "id", session["id"]
            ).execute()
            session["queue_position"] = position
    return queue


def refresh_recycling_queue(account_id: int) -> List[Dict[str, Any]]:
    """Candidatos = outliers propios (≥ 2x la mediana de impresiones, ≥ 60 días, sin
    colaboraciones, no usados en los últimos 90 días), máximo 5 en cola. Añade como
    sesiones `queued` (trigger 'queue', Entrada rellena) los que falten y devuelve la
    cola ordenada. 0 llamadas a Gemini."""
    supabase = get_supabase_admin_client()
    now = datetime.now(timezone.utc)
    posts = (
        supabase.table("posts")
        .select(
            "id, content, content_format, post_type, publication_date, post_performance(impressions)"
        )
        .eq("instagram_account_id", account_id)
        .eq("status", "published")
        .eq("is_collaboration", False)
        .lte("publication_date", (now - timedelta(days=OUTLIER_MIN_AGE_DAYS)).isoformat())
        .execute()
        .data
        or []
    )
    median = _median([_impressions(p) for p in posts])
    queue = _open_queue(account_id)
    if median <= 0:
        return _renumber(queue)

    used = (
        supabase.table("workshop_sessions")
        .select("input")
        .eq("account_id", account_id)
        .eq("workshop_type", WorkshopType.REPURPOSING_EVERGREEN.value)
        .gte("updated_at", (now - timedelta(days=OUTLIER_USED_WINDOW_DAYS)).isoformat())
        .execute()
        .data
        or []
    )
    used_post_ids = {(s.get("input") or {}).get("source_post_id") for s in used}

    candidates = [
        p
        for p in posts
        if _impressions(p) / median >= OUTLIER_MIN_MULTIPLE and p["id"] not in used_post_ids
    ]
    candidates.sort(key=_impressions, reverse=True)
    for post in candidates[: max(0, MAX_QUEUE - len(queue))]:
        created = create_session(
            account_id,
            WorkshopType.REPURPOSING_EVERGREEN.value,
            {
                "source_post": post.get("content") or "",
                "original_post_type": post_format(post) or "post",
                "source_post_id": post["id"],
                "outlier_multiple": round(_impressions(post) / median, 2),
            },
            "queue",
            status="queued",
        )
        queue.append(created)
    return _renumber(queue)


def get_recycling_queue(account_id: int) -> List[Dict[str, Any]]:
    """Candidatos `queued` en su orden actual, sin refrescar la cola ni mutar la base de datos."""
    return _open_queue(account_id)


def patch_recycling_queue(
    session_id: str, position: Optional[int] = None, remove: bool = False
) -> List[Dict[str, Any]]:
    """Reordena (posición 1..N) o quita un candidato de la cola y devuelve la cola."""
    session = _load_session(session_id)
    if session["status"] != "queued":
        raise WorkshopConflict("Ese candidato ya no está en la cola")
    queue = _open_queue(session["account_id"])
    if remove:
        # Solo si sigue en la cola: "Continuar" puede haberlo arrancado entretanto
        if not _update_session(
            session, expected_status="queued", status="discarded", queue_position=None
        ):
            raise WorkshopConflict("Ese candidato ya no está en la cola")
        queue = [s for s in queue if s["id"] != session["id"]]
    elif position is not None:
        moved = next(s for s in queue if s["id"] == session["id"])
        queue.remove(moved)
        queue.insert(max(0, min(position - 1, len(queue))), moved)
    return _renumber(queue)


async def run_next_in_queue(account_id: int) -> Optional[Dict[str, Any]]:
    """Ejecución semanal de Reciclaje: refresca la cola y fabrica el primer candidato
    como sesión programada nueva (sin incidencias → almacén); el candidato sale de la
    cola. None si no hay candidatos."""
    queue = await asyncio.to_thread(refresh_recycling_queue, account_id)
    # El primero que siga `queued`: los arrancados entretanto con "Continuar" ya son del usuario
    for candidate in queue:
        first = await asyncio.to_thread(_load_session, str(candidate["id"]))
        if await asyncio.to_thread(
            _update_session,
            first,
            expected_status="queued",
            status="discarded",
            queue_position=None,
        ):
            break
    else:
        return None
    await asyncio.to_thread(_renumber, await asyncio.to_thread(_open_queue, account_id))
    return await start_session(
        account_id,
        WorkshopType.REPURPOSING_EVERGREEN.value,
        first.get("input") or {},
        "scheduled",
        metadata={"queue_session_id": str(first["id"])},
    )


# --- Planta (Hub) ---


def _summary(session: Dict[str, Any]) -> Optional[str]:
    metadata = session.get("metadata") or {}
    if session["status"] == "paused":
        return (metadata.get("gate") or {}).get("reason")
    if session["status"] == "failed":
        failure = metadata.get("failure") or {}
        # Fallo antiguo sin `code`: su texto puede nombrar a Hermes (histórico), no se muestra
        return failure.get("message") if failure.get("code") else "Ha fallado algo que no esperaba."
    if session["status"] == "review":
        issues = metadata.get("review_issues") or []
        if not issues:
            return "Listo para revisar"
        return "1 incidencia" if len(issues) == 1 else f"{len(issues)} incidencias"
    return None


def get_hub(account_id: int) -> List[Dict[str, Any]]:
    """Estado de cada taller para la Planta, sin tocar Gemini ni los subpasos."""
    supabase = get_supabase_admin_client()
    acc = (
        supabase.table("instagram_accounts")
        .select("studio_autorun, studio_schedule, primary_timezone, detected_timezone")
        .eq("id", account_id)
        .execute()
    )
    account_row = acc.data[0] if acc.data else {}
    autorun = account_row.get("studio_autorun") or {}
    saved_schedules = account_row.get("studio_schedule") or {}
    tz_name = effective_timezone(account_row)
    now_local = to_local(datetime.now(timezone.utc), tz_name)
    res = (
        supabase.table("workshop_sessions")
        .select("id, workshop_type, status, stage, metadata, updated_at")
        .eq("account_id", account_id)
        .order("updated_at", desc=True)
        .limit(200)
        .execute()
    )
    sessions = res.data or []
    # Almacén = posts de sesiones `stored` que siguen en borrador (no los ya programados o borrados)
    stored_post_ids = [
        post_id
        for s in sessions
        if s["status"] == "stored"
        for post_id in (s.get("metadata") or {}).get("post_ids") or []
    ]
    drafts = set()
    if stored_post_ids:
        rows = (
            supabase.table("posts")
            .select("id")
            .in_("id", stored_post_ids)
            .eq("status", "draft")
            .execute()
        )
        drafts = {row["id"] for row in rows.data or []}

    items = []
    for workshop_type in WorkshopType:
        wt_val = workshop_type.value
        own = [s for s in sessions if s["workshop_type"] == wt_val]
        open_session = next((s for s in own if s["status"] in _OPEN), None)
        stored_count = sum(
            1
            for s in own
            if s["status"] == "stored"
            for post_id in (s.get("metadata") or {}).get("post_ids") or []
            if post_id in drafts
        )
        open_metadata = (open_session or {}).get("metadata") or {}
        progress = open_metadata.get("progress")
        failure = open_metadata.get("failure") or {}
        if open_session:
            state = _HUB_STATES[open_session["status"]]
        else:
            state = "stored" if stored_count else "idle"

        is_autorun = bool(autorun.get(wt_val, False))
        resolved = resolve_schedule(saved_schedules, wt_val)
        if resolved is not None:
            schedule_info: Optional[Dict[str, Any]] = {
                "freq": resolved["freq"],
                "day": None if resolved["freq"] == "daily" else resolved.get("day"),
                "hour": resolved["hour"],
                "timezone": tz_name,
            }
            if is_autorun:
                next_local = next_occurrence(
                    now_local, resolved["freq"], resolved.get("day"), resolved["hour"]
                )
                next_run_iso: Optional[str] = next_local.astimezone(timezone.utc).isoformat()
                plans_week_of: Optional[str] = (
                    next_planning_week(supabase, account_id, next_local.date())
                    if wt_val == WorkshopType.EDITORIAL_PLANNER.value
                    else None
                )
            else:
                next_run_iso = None
                plans_week_of = None
        else:
            schedule_info = None
            next_run_iso = None
            plans_week_of = None

        items.append(
            {
                "workshop_type": wt_val,
                "autorun": is_autorun,
                "state": state,
                "session_id": open_session["id"] if open_session else None,
                "stage": open_session["stage"] if open_session else None,
                "substep_progress": f"paso {progress['position']} de {progress['total']}"
                if progress and state == "working"
                else None,
                "step_key": (failure if state == "failed" else progress or {}).get("step_key")
                if state in ("working", "failed")
                else None,
                "failure_code": (failure.get("code") or "unexpected")
                if state == "failed"
                else None,
                "queue_count": sum(1 for s in own if s["status"] == "queued"),
                "stored_count": stored_count,
                "summary": _summary(open_session) if open_session else None,
                "schedule": schedule_info,
                "next_run": next_run_iso,
                "plans_week_of": plans_week_of,
            }
        )
    return items
