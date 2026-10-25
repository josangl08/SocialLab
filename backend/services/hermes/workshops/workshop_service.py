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
from typing import Any, Dict, List, Optional

from database.supabase_client import get_supabase_admin_client
from models.schemas import GateMode, ReviewMode, WorkshopType
from services.hermes.workshops.base_workshop import (
    LOW_CONFIDENCE,
    BaseWorkshop,
    StepResult,
    WorkshopContext,
    WorkshopStepError,
    get_workshop,
)
from utils.timezones import utc_now_naive

logger = logging.getLogger(__name__)

STALE_MESSAGE = "El concepto ha cambiado; pulsa refrescar para sincronizar"
# Sesiones cerradas: no se pueden reanudar, editar ni regenerar
_CLOSED = {"dispatched", "discarded"}
# Sesión visible en la Planta como la sesión abierta del taller
_OPEN = {"running", "paused", "review", "ready", "failed"}
_HUB_STATES = {"running": "working", "paused": "needs_review", "review": "needs_review", "failed": "failed", "ready": "ready"}


class WorkshopNotFound(Exception):
    pass


class WorkshopConflict(Exception):
    pass


# --- Acceso a datos (síncrono; se llama vía asyncio.to_thread) ---

def _now() -> str:
    return utc_now_naive().isoformat()


def _load_session(session_id: str) -> Dict[str, Any]:
    res = get_supabase_admin_client().table("workshop_sessions").select("*").eq("id", session_id).execute()
    if not res.data:
        raise WorkshopNotFound(session_id)
    return res.data[0]


def _load_substeps(session_id: str) -> List[Dict[str, Any]]:
    res = get_supabase_admin_client().table("workshop_substeps").select("*").eq("session_id", session_id).execute()
    return sorted(res.data or [], key=lambda s: s["position"])


def _load_account(account_id: int) -> Dict[str, Any]:
    res = get_supabase_admin_client().table("instagram_accounts").select("*").eq("id", account_id).execute()
    return res.data[0] if res.data else {}


def _update_session(session: Dict[str, Any], **fields: Any) -> None:
    fields["updated_at"] = _now()
    get_supabase_admin_client().table("workshop_sessions").update(fields).eq("id", session["id"]).execute()
    session.update(fields)


def _update_substep(substep: Dict[str, Any], **fields: Any) -> None:
    fields["updated_at"] = _now()
    get_supabase_admin_client().table("workshop_substeps").update(fields).eq("id", substep["id"]).execute()
    substep.update(fields)


def _claim_substep(substep: Dict[str, Any]) -> None:
    """Marca el subpaso `running` solo si no lo estaba ya (doble arranque → 409)."""
    res = get_supabase_admin_client().table("workshop_substeps")\
        .update({"status": "running", "updated_at": _now()})\
        .eq("id", substep["id"]).neq("status", "running").execute()
    if not res.data:
        raise WorkshopConflict("Ese paso ya se está ejecutando")
    substep["status"] = "running"


def get_session(session_id: str) -> Dict[str, Any]:
    """Sesión con sus subpasos y comentarios de revisión."""
    session = _load_session(session_id)
    comments = get_supabase_admin_client().table("workshop_review_comments")\
        .select("*").eq("session_id", session_id).execute()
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
    Entrada (cola de Reciclaje); si no, lista para `run_line`."""
    workshop = get_workshop(workshop_type)
    supabase = get_supabase_admin_client()
    res = supabase.table("workshop_sessions").insert({
        "account_id": account_id,
        "workshop_type": workshop_type,
        "trigger": trigger,
        "stage": "input" if status == "queued" else "fabrication",
        "status": status,
        "input": input,
        "metadata": metadata or {},
        "updated_at": _now(),
    }).execute()
    session_id = res.data[0]["id"]
    for position, substep in enumerate(workshop.SUBSTEPS, start=1):
        supabase.table("workshop_substeps").insert({
            "session_id": session_id,
            "position": position,
            "step_key": substep.key,
            "status": "pending",
            "payload": {},
            "decision_ids": [],
        }).execute()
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
    return {"step_key": substep["step_key"], "position": substep["position"], "total": len(substeps)}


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
    ctx = _context(session, account, substeps, substep, slot_index, custom_instructions, regenerating)
    try:
        result = await workshop.run_substep(substep["step_key"], ctx)
    except Exception as e:
        message = str(e) if isinstance(e, WorkshopStepError) else "Error inesperado al fabricar este paso"
        logger.warning(
            "workshop_step_failed session=%s step=%s", session["id"], substep["step_key"], exc_info=True
        )
        await asyncio.to_thread(
            _update_substep, substep, status="error", payload={**(substep.get("payload") or {}), "error": message}
        )
        metadata = {**(session.get("metadata") or {}), "failure": {**progress, "message": message}}
        metadata.pop("gate", None)
        await asyncio.to_thread(_update_session, session, status="failed", stage="fabrication", metadata=metadata)
        return None

    payload = {**result.payload, "issues": result.issues}
    if result.confidence is not None:
        payload["confidence"] = result.confidence
    # Regenerar un slot añade sus decisiones a las del resto del subpaso
    decision_ids = result.decision_ids
    if slot_index is not None:
        decision_ids = list(dict.fromkeys((substep.get("decision_ids") or []) + decision_ids))
    await asyncio.to_thread(
        _update_substep, substep, payload=payload, decision_ids=decision_ids
    )
    metadata = {**(session.get("metadata") or {}), **result.metadata}
    metadata.pop("failure", None)
    await asyncio.to_thread(_update_session, session, metadata=metadata)
    return result


def _gate_reason(workshop: BaseWorkshop, gate: GateMode, substep: Dict[str, Any], result: StepResult) -> Optional[str]:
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


async def _pause(session: Dict[str, Any], substep: Dict[str, Any], reason: str) -> None:
    metadata = {
        **(session.get("metadata") or {}),
        "gate": {"step_key": substep["step_key"], "position": substep["position"], "reason": reason},
    }
    await asyncio.to_thread(_update_session, session, status="paused", stage="fabrication", metadata=metadata)


async def _finish(workshop: BaseWorkshop, session: Dict[str, Any], account: Dict[str, Any], substeps: List[Dict[str, Any]]) -> None:
    """Fin de Fabricación: Sala de revisión según REVIEW_MODE (AD-3) o Destino, que
    puede ser automático (p. ej. directivas del Radar)."""
    issues = [i for s in substeps for i in (s.get("payload") or {}).get("issues") or []]
    metadata = {k: v for k, v in (session.get("metadata") or {}).items() if k not in ("gate", "progress")}
    needs_review = workshop.REVIEW_MODE == ReviewMode.ALWAYS or (workshop.REVIEW_MODE == ReviewMode.ON_ISSUE and issues)
    if needs_review:
        await asyncio.to_thread(
            _update_session, session, status="review", stage="review", metadata={**metadata, "review_issues": issues}
        )
        return
    ctx = _context(session, account, substeps, substeps[-1])
    final_status = await workshop.auto_dispatch(ctx)
    await asyncio.to_thread(
        _update_session, session, status=final_status or "ready", stage="destination", metadata=metadata
    )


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
            await _pause(session, substep, STALE_MESSAGE if payload.get("stale") else payload.get("gate_reason") or "")
            return
        # Descartada mientras corría el paso anterior
        if (await asyncio.to_thread(_load_session, session_id))["status"] != "running":
            return
        await asyncio.to_thread(_claim_substep, substep)
        result = await _execute(workshop, session, account, substeps, substep)
        if result is None:
            return
        ctx = _context(session, account, substeps, substep)
        reason = _gate_reason(workshop, workshop.gate_for(substep["step_key"], ctx), substep, result)
        if reason:
            await asyncio.to_thread(
                _update_substep, substep, status="review", payload={**substep["payload"], "gate_reason": reason}
            )
            await _pause(session, substep, reason)
            return
        await asyncio.to_thread(_update_substep, substep, status="done")

    await _finish(workshop, session, account, substeps)


async def start_session(
    account_id: int,
    workshop_type: str,
    input: Dict[str, Any],
    trigger: str = "manual",
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Crea la sesión y ejecuta la línea en el acto (jobs programados y encadenados)."""
    session = await asyncio.to_thread(create_session, account_id, workshop_type, input, trigger, metadata)
    await run_line(str(session["id"]))
    return await asyncio.to_thread(get_session, str(session["id"]))


def _invalidate_after(substeps: List[Dict[str, Any]], position: int) -> List[Dict[str, Any]]:
    """Los subpasos posteriores ya fabricados pasan a `review` con `stale` (AD-6)."""
    stale = []
    for s in substeps:
        if s["position"] > position and s["status"] in ("done", "review"):
            _update_substep(s, status="review", payload={**(s.get("payload") or {}), "stale": True})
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


def continue_session(session_id: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """"Continuar": en una puerta, fusiona lo que envía el usuario (ángulo elegido,
    plan editado…) en ese subpaso, refresca los `stale` y deja la sesión `running`
    para `run_line`. En la Sala de revisión, aprueba y pasa a Destino. 409 en otro caso."""
    session = _load_session(session_id)
    if session["status"] == "review":
        _update_session(session, status="ready", stage="destination")
        return get_session(session_id)
    if session["status"] != "paused":
        raise WorkshopConflict("La sesión no está esperando en una puerta ni en revisión")

    substeps = _load_substeps(session_id)
    for s in substeps:
        if s["status"] != "review":
            continue
        current = {k: v for k, v in (s.get("payload") or {}).items() if k != "gate_reason"}
        if current.get("stale"):
            _update_substep(s, status="pending", payload={k: v for k, v in current.items() if k != "stale"})
        else:
            _update_substep(s, status="done", payload={**current, **(payload or {})})
    metadata = {k: v for k, v in (session.get("metadata") or {}).items() if k != "gate"}
    _update_session(session, status="running", stage="fabrication", metadata=metadata)
    return get_session(session_id)


def request_substep_run(session_id: str, key: str) -> Dict[str, Any]:
    """Reserva un subpaso para regenerarlo (o reintentarlo). 409 si la línea o ese
    paso ya están en marcha. Recuerda su estado previo para `execute_substep`."""
    session = _load_session(session_id)
    substeps = _load_substeps(session_id)
    substep = _find_substep(substeps, key)
    _ensure_idle(session, substeps)
    previous = {"step_key": key, "status": substep["status"], "stale": bool((substep.get("payload") or {}).get("stale"))}
    _claim_substep(substep)
    metadata = {k: v for k, v in (session.get("metadata") or {}).items() if k not in ("gate", "failure")}
    _update_session(session, status="running", stage="fabrication", metadata={**metadata, "regen": previous})
    return substep


async def execute_substep(
    session_id: str,
    key: str,
    slot_index: Optional[int] = None,
    custom_instructions: Optional[str] = None,
) -> None:
    """Regenera un subpaso reservado (todo o un solo slot), invalida los posteriores y
    deja que la línea siga hasta la siguiente parada."""
    session = await asyncio.to_thread(_load_session, session_id)
    workshop = get_workshop(session["workshop_type"])
    account = await asyncio.to_thread(_load_account, session["account_id"])
    substeps = await asyncio.to_thread(_load_substeps, session_id)
    substep = _find_substep(substeps, key)
    previous = (session.get("metadata") or {}).get("regen") or {}

    result = await _execute(
        workshop, session, account, substeps, substep, slot_index, custom_instructions, regenerating=True
    )
    metadata = {k: v for k, v in (session.get("metadata") or {}).items() if k != "regen"}
    await asyncio.to_thread(_update_session, session, metadata=metadata)
    if result is None:
        return

    # Una puerta regenerada sigue siendo puerta; el resto queda hecho
    if previous.get("status") == "review" and not previous.get("stale"):
        reason = _gate_reason(workshop, workshop.gate_for(key, _context(session, account, substeps, substep)), substep, result)
        await asyncio.to_thread(
            _update_substep, substep, status="review", payload={**substep["payload"], "gate_reason": reason or ""}
        )
    else:
        await asyncio.to_thread(_update_substep, substep, status="done")
    await asyncio.to_thread(_invalidate_after, substeps, substep["position"])
    await run_line(session_id)


def patch_substep(session_id: str, key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Edición manual de un subpaso: fusiona el payload y marca `stale` los posteriores."""
    session = _load_session(session_id)
    substeps = _load_substeps(session_id)
    substep = _find_substep(substeps, key)
    _ensure_idle(session, substeps)
    _update_substep(substep, payload={**(substep.get("payload") or {}), **payload, "edited": True})
    stale = _invalidate_after(substeps, substep["position"])
    if stale:
        first = stale[0]
        metadata = {
            **(session.get("metadata") or {}),
            "gate": {"step_key": first["step_key"], "position": first["position"], "reason": STALE_MESSAGE},
        }
        _update_session(session, status="paused", stage="fabrication", metadata=metadata)
    return get_session(session_id)


def discard_session(session_id: str) -> Dict[str, Any]:
    session = _load_session(session_id)
    if session["status"] == "dispatched":
        raise WorkshopConflict("La sesión ya se envió a su destino")
    _update_session(session, status="discarded")
    return {"status": "discarded"}


# --- Planta (Hub) ---

def _summary(session: Dict[str, Any]) -> Optional[str]:
    metadata = session.get("metadata") or {}
    if session["status"] == "paused":
        return (metadata.get("gate") or {}).get("reason")
    if session["status"] == "failed":
        return (metadata.get("failure") or {}).get("message")
    if session["status"] == "review":
        issues = metadata.get("review_issues") or []
        return f"{len(issues)} incidencias" if issues else "Listo para revisar"
    return None


def get_hub(account_id: int) -> List[Dict[str, Any]]:
    """Estado de cada taller para la Planta, sin tocar Gemini ni los subpasos."""
    supabase = get_supabase_admin_client()
    acc = supabase.table("instagram_accounts").select("studio_autorun").eq("id", account_id).execute()
    autorun = (acc.data[0].get("studio_autorun") if acc.data else None) or {}
    res = supabase.table("workshop_sessions")\
        .select("id, workshop_type, status, stage, metadata, updated_at")\
        .eq("account_id", account_id).order("updated_at", desc=True).limit(200).execute()
    sessions = res.data or []

    items = []
    for workshop_type in WorkshopType:
        own = [s for s in sessions if s["workshop_type"] == workshop_type.value]
        open_session = next((s for s in own if s["status"] in _OPEN), None)
        stored = [s for s in own if s["status"] == "stored"]
        stored_count = sum(len((s.get("metadata") or {}).get("post_ids") or []) or 1 for s in stored)
        progress = ((open_session or {}).get("metadata") or {}).get("progress")
        if open_session:
            state = _HUB_STATES[open_session["status"]]
        else:
            state = "stored" if stored_count else "idle"
        items.append({
            "workshop_type": workshop_type.value,
            "autorun": bool(autorun.get(workshop_type.value, False)),
            "state": state,
            "session_id": open_session["id"] if open_session else None,
            "stage": open_session["stage"] if open_session else None,
            "substep_progress": f"paso {progress['position']} de {progress['total']}" if progress and state == "working" else None,
            "queue_count": sum(1 for s in own if s["status"] == "queued"),
            "stored_count": stored_count,
            "summary": _summary(open_session) if open_session else None,
        })
    return items
