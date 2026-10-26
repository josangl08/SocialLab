"""
Hermes Studio API (design.md "API Changes"): la Planta y las líneas de los
talleres. Todas las rutas verifican propiedad de la cuenta/sesión (404 / 403).
Las rutas son síncronas (threadpool) y lanzan la línea en background.
"""
import asyncio
import logging
from typing import Any, Callable, Coroutine

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import JSONResponse

from auth.dependencies import get_current_user
from database.supabase_client import get_supabase_admin_client
from models.schemas import (
    ReviewCommentCreateRequest,
    User,
    WorkshopAutorunRequest,
    WorkshopContinueRequest,
    WorkshopDispatchRequest,
    WorkshopHubItem,
    WorkshopPatchSubstepRequest,
    WorkshopQueuePatchRequest,
    WorkshopRadarRefreshRequest,
    WorkshopRunSubstepRequest,
    WorkshopSession,
    WorkshopStartRequest,
    WorkshopType,
)
from services.hermes.workshops.destination_service import (
    WorkshopMediaRequired,
    WorkshopQuotaExceeded,
    chain_session,
    dispatch_session,
)
from services.hermes.workshops.workshop_service import (
    WorkshopConflict,
    WorkshopInvalid,
    WorkshopNotFound,
    add_review_comment,
    continue_session,
    create_session,
    discard_session,
    execute_substep,
    get_hub,
    get_session,
    patch_recycling_queue,
    get_recycling_queue,
    patch_substep,
    piece_target,
    request_piece_regeneration,
    request_substep_run,
    run_line,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/workshops", tags=["Workshops"])

admin_supabase = get_supabase_admin_client()

# Comentario → indicación de "Regenerar": mismo límite que custom_instructions
MAX_REGEN_INSTRUCTIONS = 500


def _owned_account(account_id: int, current_user: User) -> dict:
    acc_res = admin_supabase.table("instagram_accounts").select("id, user_id").eq("id", account_id).execute()
    if not acc_res.data:
        raise HTTPException(status_code=404, detail="Cuenta no encontrada")
    if str(acc_res.data[0]["user_id"]) != str(current_user.id):
        raise HTTPException(status_code=403, detail="No tienes acceso a esta cuenta")
    return acc_res.data[0]


def _owned_session(session_id: str, current_user: User) -> dict:
    """Carga la sesión y verifica que la cuenta pertenece al usuario (404 / 403)."""
    res = admin_supabase.table("workshop_sessions").select("*").eq("id", session_id).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Sesión de taller no encontrada")
    session = res.data[0]
    acc_res = admin_supabase.table("instagram_accounts").select("id, user_id").eq("id", session["account_id"]).execute()
    if not acc_res.data:
        raise HTTPException(status_code=404, detail="Cuenta no encontrada")
    if str(acc_res.data[0]["user_id"]) != str(current_user.id):
        raise HTTPException(status_code=403, detail="No tienes acceso a esta sesión")
    return session


def _serialize(session: dict) -> dict:
    return WorkshopSession(**session).model_dump(mode="json")


def _in_background(background_tasks: BackgroundTasks, label: str, coro: Callable[[], Coroutine[Any, Any, None]]) -> None:
    def _run() -> None:
        try:
            asyncio.run(coro())
        except Exception:
            logger.exception("workshop background task failed: %s", label)
    background_tasks.add_task(_run)


def _handle(call: Callable[[], Any]) -> Any:
    """Traduce los errores del motor a HTTP (404 / 409 / 422)."""
    try:
        return call()
    except WorkshopNotFound:
        raise HTTPException(status_code=404, detail="Paso no encontrado")
    except WorkshopConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except WorkshopMediaRequired:
        raise  # 422 con código y posts afectados, en la ruta de despacho
    except WorkshopInvalid as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("", response_model=list[WorkshopHubItem])
def list_workshops(account_id: int, current_user: User = Depends(get_current_user)):
    _owned_account(account_id, current_user)
    return get_hub(account_id)


@router.patch("/autorun")
def set_autorun(request: WorkshopAutorunRequest, current_user: User = Depends(get_current_user)):
    _owned_account(request.account_id, current_user)
    res = admin_supabase.table("instagram_accounts").select("studio_autorun").eq("id", request.account_id).execute()
    autorun = (res.data[0].get("studio_autorun") if res.data else None) or {}
    autorun[request.workshop_type.value] = request.enabled
    admin_supabase.table("instagram_accounts").update({"studio_autorun": autorun}).eq("id", request.account_id).execute()
    return {"workshop_type": request.workshop_type.value, "enabled": request.enabled}


def _start(account_id: int, workshop_type: str, input: dict, background_tasks: BackgroundTasks) -> dict:
    created = create_session(account_id, workshop_type, input)
    session_id = str(created["id"])
    _in_background(background_tasks, f"run_line {session_id}", lambda: run_line(session_id))
    return _serialize(created)


@router.post("/start", status_code=201)
def start_workshop(
    request: WorkshopStartRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    _owned_account(request.account_id, current_user)
    return _start(request.account_id, request.workshop_type.value, request.input, background_tasks)


@router.post("/radar/refresh")
def radar_refresh(
    request: WorkshopRadarRefreshRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    _owned_account(request.account_id, current_user)
    return _start(request.account_id, WorkshopType.RADAR_INTELLIGENCE.value, {}, background_tasks)


@router.patch("/queue/{session_id}")
def patch_queue(
    session_id: str,
    request: WorkshopQueuePatchRequest,
    current_user: User = Depends(get_current_user),
):
    session = _owned_session(session_id, current_user)
    if session["workshop_type"] != WorkshopType.REPURPOSING_EVERGREEN.value or session["trigger"] != "queue":
        raise HTTPException(status_code=422, detail="La cola solo aplica al taller de Reciclaje")
    queue = _handle(lambda: patch_recycling_queue(session_id, position=request.position, remove=bool(request.remove)))
    return {"queue": queue}


@router.get("/queue/{account_id}")
def get_queue(account_id: int, current_user: User = Depends(get_current_user)):
    _owned_account(account_id, current_user)
    queue = _handle(lambda: get_recycling_queue(account_id))
    return [
        {
            "id": str(session["id"]),
            "input": session.get("input") or {},
            "queue_position": session.get("queue_position") if session.get("queue_position") is not None else (idx + 1),
            "status": session["status"],
        }
        for idx, session in enumerate(queue[:5])
    ]


@router.get("/{session_id}")
def get_workshop_session(session_id: str, current_user: User = Depends(get_current_user)):
    _owned_session(session_id, current_user)
    return _serialize(get_session(session_id))


@router.post("/{session_id}/continue", status_code=202)
def continue_workshop(
    session_id: str,
    request: WorkshopContinueRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    _owned_session(session_id, current_user)
    updated = _handle(lambda: continue_session(session_id, request.payload))
    if updated["status"] == "running":
        _in_background(background_tasks, f"run_line {session_id}", lambda: run_line(session_id))
    return _serialize(updated)


@router.post("/{session_id}/substeps/{step_key}/run", status_code=202)
def run_substep(
    session_id: str,
    step_key: str,
    request: WorkshopRunSubstepRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    _owned_session(session_id, current_user)
    substep = _handle(lambda: request_substep_run(session_id, step_key))
    _in_background(
        background_tasks,
        f"execute_substep {session_id}/{step_key}",
        lambda: execute_substep(
            session_id, step_key, slot_index=request.slot_index, custom_instructions=request.custom_instructions
        ),
    )
    return substep


@router.patch("/{session_id}/substeps/{step_key}")
def patch_workshop_substep(
    session_id: str,
    step_key: str,
    request: WorkshopPatchSubstepRequest,
    current_user: User = Depends(get_current_user),
):
    _owned_session(session_id, current_user)
    return _serialize(_handle(lambda: patch_substep(session_id, step_key, request.payload)))


@router.post("/{session_id}/review/comments", status_code=201)
def create_review_comment(
    session_id: str,
    request: ReviewCommentCreateRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    """Comentario de la Sala de revisión → regla del taller (AD-5). Con `regenerate`,
    rehace solo esa pieza aplicando el comentario (1 llamada más, en background)."""
    _owned_session(session_id, current_user)
    # Un piece_ref erróneo no deja comentario a medias
    if request.regenerate:
        _handle(lambda: piece_target(session_id, request.piece_ref))
    result = _handle(lambda: add_review_comment(session_id, request.piece_ref, request.body))
    target = _handle(lambda: request_piece_regeneration(session_id, request.piece_ref)) if request.regenerate else None
    if target:
        key, slot_index = target
        instructions = request.body[:MAX_REGEN_INSTRUCTIONS]
        _in_background(
            background_tasks,
            f"regenerate_piece {session_id}/{request.piece_ref}",
            lambda: execute_substep(
                session_id, key, slot_index=slot_index, custom_instructions=instructions, refresh_after=True
            ),
        )
    return {**result, "regenerating": bool(target)}


@router.post("/{session_id}/dispatch")
def dispatch_workshop(
    session_id: str,
    request: WorkshopDispatchRequest,
    current_user: User = Depends(get_current_user),
):
    _owned_session(session_id, current_user)
    try:
        return _handle(lambda: dispatch_session(session_id, request.dispatch_action, current_user))
    except WorkshopMediaRequired as e:
        return JSONResponse(status_code=422, content={
            "detail": str(e), "code": "MEDIA_REQUIRED", "post_ids": e.post_ids,
        })
    except WorkshopQuotaExceeded as e:
        raise HTTPException(status_code=429, detail=str(e))


@router.post("/{session_id}/discard")
def discard_workshop(session_id: str, current_user: User = Depends(get_current_user)):
    _owned_session(session_id, current_user)
    return _handle(lambda: discard_session(session_id))


@router.post("/{session_id}/chain-to/{target_type}", status_code=201)
def chain_to_workshop(
    session_id: str,
    target_type: str,
    background_tasks: BackgroundTasks,
    index: int = 0,
    current_user: User = Depends(get_current_user),
):
    """Encadena el resultado a otro taller (AD-9). `index` elige la directiva del Radar
    o el post del Editorial que se encadena (por defecto el primero)."""
    _owned_session(session_id, current_user)
    created = _handle(lambda: chain_session(session_id, target_type, max(0, index)))
    if created["status"] == "running":
        created_id = str(created["id"])
        _in_background(background_tasks, f"run_line {created_id}", lambda: run_line(created_id))
    return _serialize(created)
