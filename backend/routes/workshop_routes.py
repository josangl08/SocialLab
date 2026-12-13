"""
Hermes Studio API (design.md "API Changes"): la Planta y las líneas de los
talleres. Todas las rutas verifican propiedad de la cuenta/sesión (404 / 403).
Las rutas son síncronas (threadpool) y lanzan la línea en background.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse

from auth.dependencies import get_current_user
from database.supabase_client import ThreadLocalClient, get_supabase_admin_client
from mcp.supabase_server import next_planning_week
from models.schemas import (
    RuleConflictResolveRequest,
    ContextBlockStat,
    DecisionContextDetail,
    FactoryMindSummary,
    FactoryType,
    RadarRecommendation,
    ReviewCommentCreateRequest,
    User,
    WorkshopAutorunRequest,
    WorkshopChainRequest,
    WorkshopContinueRequest,
    WorkshopCropRequest,
    WorkshopDispatchRequest,
    WorkshopHubItem,
    WorkshopPatchSubstepRequest,
    WorkshopQueuePatchRequest,
    WorkshopRadarRefreshRequest,
    WorkshopRunSubstepRequest,
    WorkshopScheduleRequest,
    WorkshopSession,
    WorkshopStartRequest,
    WorkshopType,
)
from services.hermes.workshops import review_slot_service
from services.hermes.workshops.editorial_input_service import input_preview
from services.hermes.workshops.schedule_service import (
    next_occurrence,
    resolve_schedule,
    validate_schedule,
)
from utils.timezones import effective_timezone, to_local
from services.hermes.workshops.approval_service import LatePostsPending
from services.scheduler.post_scheduler import SchedulingDisabledError
from services.hermes.workshops.destination_service import (
    WorkshopMediaRequired,
    WorkshopQuotaExceeded,
    chain_session,
    dispatch_session,
)
from services.hermes.workshops import radar_recommendations
from services.hermes.workshops.mind_service import (
    activate_rule,
    context_stats,
    deactivate_rule,
    get_decision_context,
    get_rule,
    list_decisions,
    list_workshop_rules,
    mind_summary,
    resolve_rule_conflict,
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

admin_supabase = ThreadLocalClient(get_supabase_admin_client)

# Comentario → indicación de "Regenerar": mismo límite que custom_instructions
MAX_REGEN_INSTRUCTIONS = 500


def _owned_account(account_id: int, current_user: User, client: Any = None) -> dict:
    acc_res = (
        (client or admin_supabase)
        .table("instagram_accounts")
        .select("id, user_id")
        .eq("id", account_id)
        .execute()
    )
    if not acc_res.data:
        raise HTTPException(status_code=404, detail="Cuenta no encontrada")
    if str(acc_res.data[0]["user_id"]) != str(current_user.id):
        raise HTTPException(status_code=403, detail="No tienes acceso a esta cuenta")
    return acc_res.data[0]


def _owned_session(session_id: str, current_user: User, client: Any = None) -> dict:
    """Carga la sesión y verifica que la cuenta pertenece al usuario (404 / 403)."""
    client = client or admin_supabase
    res = client.table("workshop_sessions").select("*").eq("id", session_id).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Sesión de taller no encontrada")
    session = res.data[0]
    acc_res = (
        client.table("instagram_accounts")
        .select("id, user_id")
        .eq("id", session["account_id"])
        .execute()
    )
    if not acc_res.data:
        raise HTTPException(status_code=404, detail="Cuenta no encontrada")
    if str(acc_res.data[0]["user_id"]) != str(current_user.id):
        raise HTTPException(status_code=403, detail="No tienes acceso a esta sesión")
    return session


def _serialize(session: dict) -> dict:
    return WorkshopSession(**session).model_dump(mode="json")


def _in_background(
    background_tasks: BackgroundTasks, label: str, coro: Callable[[], Coroutine[Any, Any, None]]
) -> None:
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
    res = (
        admin_supabase.table("instagram_accounts")
        .select("studio_autorun, studio_schedule")
        .eq("id", request.account_id)
        .execute()
    )
    row = res.data[0] if res.data else {}
    autorun = dict(row.get("studio_autorun") or {})
    autorun[request.workshop_type.value] = request.enabled
    updates: dict[str, Any] = {"studio_autorun": autorun}

    if request.enabled:
        schedules = dict(row.get("studio_schedule") or {})
        existing = dict(schedules.get(request.workshop_type.value) or {})
        if not existing:
            base = resolve_schedule(None, request.workshop_type.value)
            if base is not None:
                existing = base
        if existing or resolve_schedule(None, request.workshop_type.value) is not None:
            existing["armed_at"] = datetime.now(timezone.utc).isoformat()
            schedules[request.workshop_type.value] = existing
            updates["studio_schedule"] = schedules

    admin_supabase.table("instagram_accounts").update(updates).eq(
        "id", request.account_id
    ).execute()
    return {"workshop_type": request.workshop_type.value, "enabled": request.enabled}


@router.patch("/schedule")
def set_schedule(request: WorkshopScheduleRequest, current_user: User = Depends(get_current_user)):
    _owned_account(request.account_id, current_user)
    try:
        validate_schedule(request.workshop_type, request.freq, request.day, request.hour)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    res = (
        admin_supabase.table("instagram_accounts")
        .select("studio_schedule, primary_timezone, detected_timezone")
        .eq("id", request.account_id)
        .execute()
    )
    row = res.data[0] if res.data else {}
    schedules = dict(row.get("studio_schedule") or {})
    day_val = None if request.freq == "daily" else request.day
    now_utc = datetime.now(timezone.utc)
    schedules[request.workshop_type] = {
        "freq": request.freq,
        "day": day_val,
        "hour": request.hour,
        "armed_at": now_utc.isoformat(),
    }
    admin_supabase.table("instagram_accounts").update({"studio_schedule": schedules}).eq(
        "id", request.account_id
    ).execute()

    tz_name = effective_timezone(row)
    now_local = to_local(now_utc, tz_name)
    next_local = next_occurrence(now_local, request.freq, day_val, request.hour)
    next_run = next_local.astimezone(timezone.utc).isoformat()
    plans_week_of = (
        next_planning_week(admin_supabase, request.account_id, next_local.date())
        if request.workshop_type == WorkshopType.EDITORIAL_PLANNER.value
        else None
    )
    return {
        "workshop_type": request.workshop_type,
        "schedule": {
            "freq": request.freq,
            "day": day_val,
            "hour": request.hour,
        },
        "next_run": next_run,
        "plans_week_of": plans_week_of,
    }


def _start(
    account_id: int, workshop_type: str, input: dict, background_tasks: BackgroundTasks
) -> dict:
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


@router.get("/radar/recommendations/{account_id}", response_model=list[RadarRecommendation])
def list_radar_recommendations(
    account_id: int,
    status: Literal["pending", "approved"] = "pending",
    current_user: User = Depends(get_current_user),
):
    """Bandeja del Radar (AD-18): pendientes de todas las ejecuciones o aprobadas."""
    _owned_account(account_id, current_user, get_supabase_admin_client())
    return radar_recommendations.list_recommendations(account_id, [status])


def _owned_recommendation(recommendation_id: int, current_user: User) -> dict:
    rec = _handle(lambda: radar_recommendations.get_recommendation(recommendation_id))
    _owned_account(rec["account_id"], current_user, get_supabase_admin_client())
    return rec


@router.post("/radar/recommendations/{recommendation_id}/approve")
def approve_radar_recommendation(
    recommendation_id: int, current_user: User = Depends(get_current_user)
):
    rec = _owned_recommendation(recommendation_id, current_user)
    return _handle(lambda: radar_recommendations.approve(rec))


@router.post("/radar/recommendations/{recommendation_id}/discard")
def discard_radar_recommendation(
    recommendation_id: int, current_user: User = Depends(get_current_user)
):
    rec = _owned_recommendation(recommendation_id, current_user)
    return _handle(lambda: radar_recommendations.discard(rec))


@router.post("/radar/recommendations/{recommendation_id}/withdraw")
def withdraw_radar_recommendation(
    recommendation_id: int, current_user: User = Depends(get_current_user)
):
    rec = _owned_recommendation(recommendation_id, current_user)
    return _handle(lambda: radar_recommendations.withdraw(rec))


@router.patch("/queue/{session_id}")
def patch_queue(
    session_id: str,
    request: WorkshopQueuePatchRequest,
    current_user: User = Depends(get_current_user),
):
    session = _owned_session(session_id, current_user)
    if (
        session["workshop_type"] != WorkshopType.REPURPOSING_EVERGREEN.value
        or session["trigger"] != "queue"
    ):
        raise HTTPException(status_code=422, detail="La cola solo aplica al taller de Reciclaje")
    queue = _handle(
        lambda: patch_recycling_queue(
            session_id, position=request.position, remove=bool(request.remove)
        )
    )
    return {"queue": queue}


@router.get("/queue/{account_id}")
def get_queue(account_id: int, current_user: User = Depends(get_current_user)):
    _owned_account(account_id, current_user)
    queue = _handle(lambda: get_recycling_queue(account_id))
    return [
        {
            "id": str(session["id"]),
            "input": session.get("input") or {},
            "queue_position": session.get("queue_position")
            if session.get("queue_position") is not None
            else (idx + 1),
            "status": session["status"],
        }
        for idx, session in enumerate(queue[:5])
    ]


@router.get("/mind/{account_id}", response_model=dict[str, FactoryMindSummary])
def get_mind(account_id: int, current_user: User = Depends(get_current_user)):
    """Resumen de Hermes Mind por fábrica para la Planta (AD-17)."""
    db = get_supabase_admin_client()
    _owned_account(account_id, current_user, db)
    return mind_summary(db, account_id)


@router.get("/mind/{account_id}/decisions")
def list_mind_decisions(
    account_id: int,
    factory: FactoryType,
    influence: Optional[str] = Query(None, pattern=r"^(directive|lesson|rule):.+$"),
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
):
    """Decisiones de una fábrica para su pestaña Mente, opcionalmente las de una influencia."""
    db = get_supabase_admin_client()
    _owned_account(account_id, current_user, db)
    decisions = list_decisions(db, account_id, factory, influence, limit)
    return {"data": decisions, "meta": {"total": len(decisions), "limit": limit}}


@router.get(
    "/mind/{account_id}/decisions/{decision_id}/context", response_model=DecisionContextDetail
)
def get_mind_decision_context(
    account_id: int, decision_id: int, current_user: User = Depends(get_current_user)
):
    """Texto exacto que recibió una decisión, por grupo (visor «Ver por qué»)."""
    db = get_supabase_admin_client()
    _owned_account(account_id, current_user, db)
    detail = get_decision_context(db, account_id, decision_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Decisión no encontrada")
    return detail


@router.get("/mind/{account_id}/context-stats", response_model=dict[str, list[ContextBlockStat]])
def get_mind_context_stats(
    account_id: int, factory: FactoryType, current_user: User = Depends(get_current_user)
):
    """Por elemento de contexto de una fábrica: usos y resultado (vista «Contexto»)."""
    db = get_supabase_admin_client()
    _owned_account(account_id, current_user, db)
    return {"data": context_stats(db, account_id, factory)}


@router.get("/rules/{account_id}")
def list_rules(
    account_id: int,
    workshop_type: Optional[FactoryType] = None,
    current_user: User = Depends(get_current_user),
):
    """Reglas activas de la pestaña Mente: globales + las de la fábrica pedida
    (talleres, Aprendizaje o Buzón)."""
    db = get_supabase_admin_client()
    _owned_account(account_id, current_user, db)
    rules = list_workshop_rules(db, account_id, workshop_type)
    return {"data": rules, "meta": {"total": len(rules)}}


@router.post("/rules/{rule_id}/deactivate")
def deactivate_workshop_rule(rule_id: int, current_user: User = Depends(get_current_user)):
    db = get_supabase_admin_client()
    rule = get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Regla no encontrada")
    _owned_account(rule["account_id"], current_user, db)
    return deactivate_rule(db, rule_id)


@router.post("/rules/{rule_id}/activate")
def activate_workshop_rule(rule_id: int, current_user: User = Depends(get_current_user)):
    db = get_supabase_admin_client()
    rule = get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Regla no encontrada")
    _owned_account(rule["account_id"], current_user, db)
    return _handle(lambda: activate_rule(db, rule_id))


@router.post("/rules/{rule_id}/resolve")
def resolve_workshop_rule_conflict(
    rule_id: int,
    request: RuleConflictResolveRequest,
    current_user: User = Depends(get_current_user),
):
    """Resuelve una corrección que contradice otra regla: replaced | kept_both | cancelled."""
    db = get_supabase_admin_client()
    rule = get_rule(db, rule_id)
    if rule is None:
        if request.resolution == "cancelled":
            # «Cancelar» repetido: la regla ya se borró; no revela datos de nadie.
            return {"id": rule_id, "deleted": True}
        raise HTTPException(status_code=404, detail="Regla no encontrada")
    _owned_account(rule["account_id"], current_user, db)
    return _handle(lambda: resolve_rule_conflict(db, rule_id, request.resolution))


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
            session_id,
            step_key,
            slot_index=request.slot_index,
            custom_instructions=request.custom_instructions,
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
    author_name = current_user.email.split("@")[0]
    result = _handle(
        lambda: add_review_comment(
            session_id,
            request.piece_ref,
            request.body,
            author_user_id=current_user.id,
            author_name=author_name,
        )
    )
    target = (
        _handle(lambda: request_piece_regeneration(session_id, request.piece_ref))
        if request.regenerate
        else None
    )
    if target:
        key, slot_index = target
        instructions = request.body[:MAX_REGEN_INSTRUCTIONS]
        _in_background(
            background_tasks,
            f"regenerate_piece {session_id}/{request.piece_ref}",
            lambda: execute_substep(
                session_id,
                key,
                slot_index=slot_index,
                custom_instructions=instructions,
                refresh_after=True,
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
        return _handle(
            lambda: dispatch_session(
                session_id, request.dispatch_action, current_user, request.decisions
            )
        )
    except LatePostsPending as e:
        return JSONResponse(
            status_code=409, content={"detail": str(e), "code": "late_posts", "posts": e.posts}
        )
    except SchedulingDisabledError as e:
        return JSONResponse(
            status_code=409, content={"detail": str(e), "code": "scheduling_disabled"}
        )
    except WorkshopMediaRequired as e:
        return JSONResponse(
            status_code=422,
            content={
                "detail": str(e),
                "code": "MEDIA_REQUIRED",
                "post_ids": e.post_ids,
            },
        )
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
    request: Optional[WorkshopChainRequest] = None,
    current_user: User = Depends(get_current_user),
):
    """Encadena el resultado a otro taller (AD-9). `index` elige la directiva del Radar
    o el post del Editorial que se encadena (por defecto el primero); en el Radar,
    `recommendation_id` encadena una idea aprobada de su bandeja (AD-18)."""
    _owned_session(session_id, current_user, get_supabase_admin_client())
    recommendation_id = request.recommendation_id if request else None
    created = _handle(
        lambda: chain_session(session_id, target_type, max(0, index), recommendation_id)
    )
    if created["status"] == "running":
        created_id = str(created["id"])
        _in_background(background_tasks, f"run_line {created_id}", lambda: run_line(created_id))
    return _serialize(created)


@router.get("/editorial_planner/input-preview")
def get_editorial_input_preview(account_id: int, current_user: User = Depends(get_current_user)):
    """Entrada del Editorial: semana, estrategia, huecos libres y fotos candidatas (sin Gemini)."""
    client = get_supabase_admin_client()
    _owned_account(account_id, current_user, client)
    account = client.table("instagram_accounts").select("*").eq("id", account_id).execute().data[0]
    return input_preview(client, account)


def _piece_approval(session_id: str, post_id: int, approved: bool, current_user: User) -> dict:
    _owned_session(session_id, current_user)
    try:
        return review_slot_service.set_piece_approval(admin_supabase, session_id, post_id, approved)
    except review_slot_service.SlotNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except review_slot_service.SlotConflict as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/{session_id}/review/pieces/{post_id}/approve")
def approve_review_piece(
    session_id: str, post_id: int, current_user: User = Depends(get_current_user)
):
    """Aprueba una pieza de la Sala de revisión sin aprobar la propuesta (idempotente)."""
    return _piece_approval(session_id, post_id, True, current_user)


@router.delete("/{session_id}/review/pieces/{post_id}/approve")
def unapprove_review_piece(
    session_id: str, post_id: int, current_user: User = Depends(get_current_user)
):
    """Quita la aprobación de una pieza (idempotente)."""
    return _piece_approval(session_id, post_id, False, current_user)


@router.get("/sessions/{session_id}/posts/{post_id}/crop-preview")
async def get_post_crop_preview(
    session_id: str,
    post_id: int,
    anchor: float = 0.5,
    slide_index: Optional[int] = None,
    current_user: User = Depends(get_current_user),
):
    """Vista previa JPEG del recorte con la proporción del feed y respetando el anchor."""
    try:
        session = await asyncio.to_thread(_owned_session, session_id, current_user)
    except HTTPException as e:
        if e.status_code == 403:
            raise HTTPException(status_code=404, detail="Sesión de taller no encontrada")
        raise
    proposal_id = (session.get("metadata") or {}).get("proposal_id")
    if not proposal_id:
        raise HTTPException(status_code=404, detail="Propuesta no encontrada")

    try:
        preview_jpeg = await review_slot_service.get_crop_preview(
            admin_supabase,
            session_id,
            proposal_id,
            post_id,
            anchor,
            str(current_user.id),
            slide_index=slide_index,
        )
        # Sin caché: tras recortar o sustituir la foto, la imagen del hueco cambia con la misma URL
        return Response(
            content=preview_jpeg,
            media_type="image/jpeg",
            headers={"Cache-Control": "private, no-store", "Vary": "Authorization"},
        )
    except review_slot_service.SlotNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except review_slot_service.SlotConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except review_slot_service.SlotBadRequest as e:
        raise HTTPException(status_code=400, detail=str(e))
    except review_slot_service.DatabaseError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/sessions/{session_id}/posts/{post_id}/crop")
async def crop_post_image(
    session_id: str,
    post_id: int,
    request: WorkshopCropRequest = WorkshopCropRequest(),
    current_user: User = Depends(get_current_user),
):
    """Aplica el recorte al post subiéndolo a Storage y actualizando post y slot."""
    session = await asyncio.to_thread(_owned_session, session_id, current_user)
    proposal_id = (session.get("metadata") or {}).get("proposal_id")
    if not proposal_id:
        raise HTTPException(status_code=404, detail="Propuesta no encontrada")

    try:
        return await review_slot_service.crop_post(
            admin_supabase,
            session_id,
            proposal_id,
            post_id,
            request.anchor,
            str(current_user.id),
            slide_index=request.slide_index,
        )
    except review_slot_service.SlotNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except review_slot_service.SlotConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except review_slot_service.SlotBadRequest as e:
        raise HTTPException(status_code=400, detail=str(e))
    except review_slot_service.DatabaseError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/sessions/{session_id}/posts/{post_id}")
def delete_post_slot(
    session_id: str,
    post_id: int,
    current_user: User = Depends(get_current_user),
):
    """Elimina un post de la propuesta y su borrador asociado de forma idempotente."""
    session = _owned_session(session_id, current_user)
    proposal_id = (session.get("metadata") or {}).get("proposal_id")
    if not proposal_id:
        raise HTTPException(status_code=404, detail="Propuesta no encontrada")

    try:
        return review_slot_service.discard_post_slot(
            admin_supabase, session_id, proposal_id, post_id
        )
    except review_slot_service.SlotNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except review_slot_service.SlotConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except review_slot_service.SlotBadRequest as e:
        raise HTTPException(status_code=400, detail=str(e))
    except review_slot_service.DatabaseError as e:
        raise HTTPException(status_code=500, detail=str(e))
