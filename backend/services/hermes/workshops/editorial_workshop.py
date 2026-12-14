"""
Taller Editorial (AD-4): contexto → plan → panel de audiencia → producción → control.

El plan sale de `run_session(phase="plan")` sin herramientas de escritura; la línea
se para tras el panel para que el usuario vea el plan con la opinión de la audiencia
(en ejecución programada no se para). `produce` crea posts + propuesta con el plan
aprobado. La Sala de revisión es siempre obligatoria.
"""

import asyncio
import hashlib
import json
import logging
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

import httpx
from postgrest.exceptions import APIError

from database.supabase_client import get_supabase_admin_client
from models.schemas import GateMode, ReviewMode, WorkshopType
from services.gemini_service import (
    clean_and_parse_json,
    generate_gemini_content,
    regenerate_slot_caption,
)
from services.hermes.memory import (
    get_active_algorithm_directives,
    get_active_brand_rules,
    get_active_performance_insights,
    record_agent_decision,
)
from services.hermes.orchestrator import run_session
from services.hermes.decision_context import (
    campaign_block,
    decision_thumbnail,
    limit_block,
    material_block,
    profile_block,
)
from services.hermes.prompts import (
    _CAPTION_QUALITY_RULES,
    _build_strategy_context,
    build_workshop_context,
    workshop_context_blocks,
)
from services.post_media import (
    drive_image_size,
    feed_crop_target,
    is_feed_post,
    remove_deleted_post_crops,
    slide_drive_ids,
)
from services.hermes.workshops.audience_panel import panel_summary, run_audience_panel
from services.hermes.workshops.editorial_input_service import current_week_shots
from services.media_coverage import (
    CAROUSEL_PHOTOS_ESTIMATE,
    plan_gaps,
    weekly_need,
)
from services.hermes.workshops.reference_examples import get_reference_examples
from services.hermes.workshops.base_workshop import (
    MIN_HOOK_SCORE,
    BaseWorkshop,
    StepResult,
    Substep,
    WorkshopContext,
    WorkshopStepError,
    caption_control,
    register_workshop,
)
from utils.timezones import effective_timezone, local_to_utc, to_local, utc_now

logger = logging.getLogger(__name__)

_SESSION_ERRORS = {
    "hermes_plan_unparseable": "La respuesta no traía un plan legible.",
    "hermes_max_turns_exceeded": "Se agotaron los turnos antes de terminar.",
    "drive_disconnected": "Drive está desconectado.",
}
_SESSION_ERROR_CODES = {
    "hermes_plan_unparseable": "unreadable",
    "drive_disconnected": "drive_disconnected",
}


def _session_error(error: str) -> str:
    if error.startswith("gemini_error"):
        return "Gemini no está disponible ahora."
    return _SESSION_ERRORS.get(error, "No se pudo completar este paso.")


def _session_error_code(error: str) -> str:
    if error.startswith("gemini_error"):
        return "ai_unavailable"
    return _SESSION_ERROR_CODES.get(error, "step")


def _load_proposal_slots(proposal_id: str, client: Optional[Any] = None) -> List[Dict[str, Any]]:
    supabase = client or get_supabase_admin_client()
    res = supabase.table("content_proposals").select("slots").eq("id", proposal_id).execute()
    return (res.data[0].get("slots") if res.data else None) or []


def _schedule_conflict(account_id: int, pieces: int) -> Optional[str]:
    """Aviso de conflicto entre la configuración manual de días y las piezas de la propuesta
    (la Revisión lo muestra desde la metadata de la sesión). Best-effort: sin cuenta, None."""
    from services.hermes.prompts import schedule_conflict_warning

    try:
        rows = (
            get_supabase_admin_client()
            .table("instagram_accounts")
            .select("*")
            .eq("id", account_id)
            .execute()
            .data
        )
    except Exception as e:
        logger.warning(f"No se pudo leer la cuenta {account_id} para el aviso de conflicto: {e}")
        return None
    return schedule_conflict_warning(rows[0], pieces) if rows else None


def _plan_fingerprint(plan: List[Dict[str, Any]]) -> str:
    return hashlib.sha256(
        json.dumps(plan, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def _retire_proposal(proposal_id: str, client: Optional[Any] = None) -> None:
    """Como rechazar la propuesta: borra sus posts aún en borrador y la marca rechazada."""
    supabase = client or get_supabase_admin_client()
    slots = _load_proposal_slots(proposal_id, client=supabase)
    deleted: List[Dict[str, Any]] = []
    for slot in slots:
        if slot.get("post_id") is not None:
            res = (
                supabase.table("posts")
                .delete()
                .eq("id", slot["post_id"])
                .eq("status", "draft")
                .execute()
            )
            deleted.extend(res.data or [])
    remove_deleted_post_crops(supabase, proposal_id, slots, deleted)
    supabase.table("content_proposals").update(
        {
            "status": "rejected",
            "resolved_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("id", proposal_id).execute()


def _slot_drive_ids(slot: Dict[str, Any]) -> Set[str]:
    """Archivos de Drive que ocupa un slot: portada, fotos de carrusel y láminas."""
    ids = {slot.get("drive_file_id"), *slide_drive_ids(slot.get("content_structure"))}
    ids.update(i for i in slot.get("carousel_photos") or [] if isinstance(i, str))
    return {i for i in ids if i}


def _week_shots(account_id: int, week_start: Any) -> List[Dict[str, str]]:
    """Peticiones de la semana, solo para el brief de los huecos (best-effort)."""
    try:
        return current_week_shots(
            get_supabase_admin_client(), account_id, date.fromisoformat(str(week_start))
        )[1]
    except (APIError, httpx.HTTPError, ValueError) as e:
        logger.warning(f"Sin peticiones de campaña para los huecos de la cuenta {account_id}: {e}")
        return []


async def _plan_gaps(
    ctx: WorkshopContext,
    slots: List[Dict[str, Any]],
    drive_files: List[Dict[str, Any]],
    week_start: Any,
) -> List[Dict[str, Any]]:
    """Huecos sin foto del plan (AD-3); nunca entran en `slots`."""
    mix = ctx.account.get("content_type_mix")
    mimes = {f.get("id"): str(f.get("mime_type") or "") for f in drive_files}
    used: Set[str] = set().union(*(_slot_drive_ids(s) for s in slots))
    free = [mime for file_id, mime in mimes.items() if file_id not in used]
    # Como la Entrada (AD-2): sin tipo es foto; carpetas, PDF y demás no cuentan
    photos = sum(not mime or mime.startswith("image/") for mime in free)
    videos = sum(mime.startswith("video/") for mime in free)
    typed = [{**s, "mime_type": mimes.get(s.get("drive_file_id"))} for s in slots]
    gaps = plan_gaps(mix, typed, photos, videos)
    if not gaps:
        return []
    shots = await asyncio.to_thread(_week_shots, ctx.account_id, week_start)
    return plan_gaps(mix, typed, photos, videos, shot_list=shots)


def _no_media_message(mix: Any, drive_files: List[Dict[str, Any]]) -> str:
    """Plan sin ningún slot: con mezcla, detalla lo que falta por formato (AD-4)."""
    base = "No hay fotos nuevas en la carpeta de Drive"
    need = weekly_need(mix)
    pieces = need["pieces"]
    detail = []
    for key, one, many in (
        ("post", "post", "posts"),
        ("carousel", "carrusel", "carruseles"),
        ("story", "story", "stories"),
    ):
        count = pieces.get(key, 0)
        if count:
            suffix = f" de ~{CAROUSEL_PHOTOS_ESTIMATE}" if key == "carousel" else ""
            detail.append(f"{count} {one if count == 1 else many}{suffix}")
    missing = []
    photos = need["photos"]
    if photos:
        missing.append(f"{photos} {'foto' if photos == 1 else 'fotos'} ({', '.join(detail)})")
    videos = need["videos"]
    if videos and not any(str(f.get("mime_type") or "").startswith("video/") for f in drive_files):
        missing.append(f"{videos} {'vídeo' if videos == 1 else 'vídeos'}")
    if not missing:
        return f"{base} para planificar la semana."
    verb = "Falta" if photos + videos == 1 else "Faltan"
    return f"{base}. {verb} {' y '.join(missing)}."


def _editorial_context_blocks(
    ctx: WorkshopContext,
    profile: str,
    learned_blocks: List[Any],
    campaign_text: str,
    campaign_id: Optional[str],
    material: List[Any],
) -> List[Any]:
    """Bloques de lo que reciben el replanteo de un slot y la reescritura de un caption: el
    perfil entero, la campaña (texto, foco semanal e hitos), lo aprendido, los límites y el material."""
    blocks = [profile_block(profile)]
    if campaign_text:
        blocks.append(campaign_block(campaign_text, campaign_id))
    blocks.extend(learned_blocks)
    blocks.append(limit_block(ctx.account.get("banned_phrases") or [], _CAPTION_QUALITY_RULES))
    blocks.extend(material)
    return blocks


def _post_thumbnail(user_id: str, post_id: Any) -> Optional[str]:
    """Miniatura de la foto del post de un slot, para la decisión que lo describe."""
    rows = (
        get_supabase_admin_client()
        .table("posts")
        .select("media_url, drive_file_id")
        .eq("id", post_id)
        .execute()
        .data
        or []
    )
    if not rows:
        return None
    return decision_thumbnail(user_id, rows[0].get("media_url"), rows[0].get("drive_file_id"))


def _produce_payload(proposal_id: str, posts_drafted: Optional[int] = None) -> Dict[str, Any]:
    slots = _load_proposal_slots(proposal_id)
    payload: Dict[str, Any] = {
        "proposal_id": proposal_id,
        "slots": slots,
        "post_ids": [s["post_id"] for s in slots if s.get("post_id") is not None],
    }
    if posts_drafted is not None:
        payload["posts_drafted"] = posts_drafted
    return payload


@register_workshop
class EditorialWorkshop(BaseWorkshop):
    TYPE = WorkshopType.EDITORIAL_PLANNER
    SUBSTEPS = (
        Substep("context", "Contexto"),
        Substep("plan", "Plan de la semana"),
        Substep("panel", "Plan con la opinión del panel", GateMode.REVIEW),
        Substep("produce", "Producción"),
        Substep("control", "Control"),
    )
    REVIEW_MODE = ReviewMode.ALWAYS
    DESTINATIONS = ("calendar", "save_draft")
    PIECE_STEP = "produce"

    def gate_for(self, key: str, ctx: WorkshopContext) -> GateMode:
        # Programada (cron semanal): no se para en el plan, llega a la Sala de revisión
        if key == "panel" and ctx.scheduled:
            return GateMode.AUTO
        return super().gate_for(key, ctx)

    async def step_context(self, ctx: WorkshopContext) -> StepResult:
        """Lo que entra (0 llamadas): lecciones, directivas y reglas que verá el plan."""
        lessons, directives, rules = await asyncio.gather(
            asyncio.to_thread(get_active_performance_insights, ctx.account_id),
            asyncio.to_thread(
                get_active_algorithm_directives, ctx.account_id, None, self.TYPE.value
            ),
            asyncio.to_thread(get_active_brand_rules, ctx.account_id, self.TYPE.value),
        )
        return StepResult(
            payload={
                "lessons": [{"id": r.get("id"), "title": r.get("title")} for r in lessons],
                "directives": [{"id": r.get("id"), "title": r.get("title")} for r in directives],
                "rules": [
                    {
                        "id": r.get("id"),
                        "rule_text": r.get("rule_text"),
                        "workshop_type": r.get("workshop_type"),
                    }
                    for r in rules
                ],
            }
        )

    async def step_plan(self, ctx: WorkshopContext) -> StepResult:
        previous = ctx.payloads.get("plan") or {}
        if ctx.slot_index is not None and previous.get("slots"):
            return await self._regenerate_plan_slot(ctx, previous)

        examples = []
        for content_format in ("reel", "carousel", "post"):
            examples.extend(
                await asyncio.to_thread(get_reference_examples, ctx.account_id, content_format)
            )
        # Encadenado desde el Radar: la tendencia elegida orienta la semana (AD-9)
        brief = str(ctx.input.get("brief") or "").strip()
        instructions = " ".join(p for p in (brief, ctx.custom_instructions or "") if p)
        if examples:
            instructions += "\n\nGanchos que ya funcionan en esta cuenta: " + "; ".join(
                e["hook"] for e in examples
            )
        result = await run_session(
            ctx.account_id, phase="plan", substep_id=ctx.substep_id, instructions=instructions
        )
        if not result.plan:
            raise WorkshopStepError(
                _session_error(result.error or ""), code=_session_error_code(result.error or "")
            )
        drive_files = (result.plan_context or {}).get("drive_files") or []
        if not result.plan["slots"]:
            raise WorkshopStepError(
                _no_media_message(ctx.account.get("content_type_mix"), drive_files),
                code="missing_input",
            )
        slots, past_warning = _avoid_past_slots(
            list(result.plan["slots"]), result.plan.get("week_start"), ctx.account
        )
        if not slots:
            raise WorkshopStepError(
                "Todas las publicaciones propuestas caían en fechas pasadas y no queda ningún día libre "
                "esta semana. Vuelve a planificar cuando empiece la semana siguiente.",
                code="past_week",
            )
        confidences = [
            float(s.get("confidence", 0.5)) for s in slots if _is_number(s.get("confidence"))
        ]
        gaps = await _plan_gaps(ctx, slots, drive_files, result.plan.get("week_start"))
        return StepResult(
            payload={
                **result.plan,
                "slots": slots,
                "gaps": gaps,
                "plan_context": result.plan_context or {},
            },
            decision_ids=result.decision_ids,
            confidence=min(confidences) if confidences else None,
            metadata={
                "plan_context": result.plan_context or {},
                "past_slot_warning": past_warning,
                "schedule_conflict_warning": past_warning,
                "plan_gaps": gaps,
            },
        )

    async def _regenerate_plan_slot(
        self, ctx: WorkshopContext, previous: Dict[str, Any]
    ) -> StepResult:
        """Un solo slot del plan (1 llamada), con las fotos que no usa el resto del plan."""
        slots = list(previous["slots"])
        if not 0 <= ctx.slot_index < len(slots):
            raise WorkshopStepError("Ese slot no existe en el plan")
        used: Set[str] = set()
        for i, s in enumerate(slots):
            if i == ctx.slot_index:
                continue
            used.update(_slot_drive_ids(s))
        plan_context = previous.get("plan_context") or {}
        free_files = [f for f in plan_context.get("drive_files") or [] if f.get("id") not in used]
        learned = await asyncio.to_thread(build_workshop_context, ctx.account_id, self.TYPE.value)
        learned_blocks = await asyncio.to_thread(
            workshop_context_blocks, ctx.account_id, self.TYPE.value
        )
        profile = await asyncio.to_thread(_build_strategy_context, ctx.account)
        current_slot = slots[ctx.slot_index]
        is_carousel = (current_slot.get("content_type") or "").lower() == "carousel"
        carousel_instruction = (
            " Este slot es un carrusel: mantén entre 2 y 5 fotos en `carousel_photos` "
            "(incluyendo `drive_file_id` como portada)."
            if is_carousel
            else ""
        )
        keys_spec = (
            "day, time, topic, pillar, content_type, matrix_role, drive_file_id, carousel_photos, rationale, confidence"
            if is_carousel
            else "day, time, topic, pillar, content_type, matrix_role, drive_file_id, rationale, confidence"
        )
        prompt = (
            "Eres Hermes, planificador de contenido de Instagram. Replantea este slot del plan semanal "
            f"manteniendo su día ({current_slot.get('day')}).{carousel_instruction}\n"
            f"Slot actual: {json.dumps(current_slot, ensure_ascii=False, default=str)}\n"
            f"Resto del plan (no repitas su ángulo): {json.dumps([s for i, s in enumerate(slots) if i != ctx.slot_index], ensure_ascii=False, default=str)}\n"
            f"Fotos disponibles: {json.dumps(free_files, ensure_ascii=False)}\n"
            f"Campaña: {json.dumps(plan_context.get('campaign') or {}, ensure_ascii=False, default=str)}\n"
            f"Indicaciones del usuario: {ctx.custom_instructions or 'ninguna'}{learned}\n\n"
            f"Perfil de la cuenta:\n{profile}\n\n"
            f"Responde SOLO con el slot en JSON con las mismas claves ({keys_spec})."
        )
        try:
            slot = await clean_and_parse_json(await generate_gemini_content(prompt, json_mode=True))
        except ValueError as e:
            raise WorkshopStepError(
                "La respuesta no traía un slot legible.", code="unreadable"
            ) from e
        if not isinstance(slot, dict):
            raise WorkshopStepError("La respuesta no traía un slot legible.", code="unreadable")
        slot["day"] = slots[ctx.slot_index].get("day")
        slots[ctx.slot_index] = slot
        checked, past_warning = _avoid_past_slots(slots, previous.get("week_start"), ctx.account)
        if len(checked) != len(slots):
            raise WorkshopStepError(
                "El hueco caía en una fecha pasada y no queda ningún día libre esta semana.",
                code="past_week",
            )
        slots = checked
        slot = slots[ctx.slot_index]
        confidence = float(slot["confidence"]) if _is_number(slot.get("confidence")) else 0.5
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="editorial_plan_slot",
            tool_args=slot,
            campaign_id=(plan_context.get("campaign") or {}).get("campaign_id"),
            rationale=str(slot.get("rationale") or "Slot replanteado."),
            confidence_score=max(0.0, min(1.0, confidence)),
            confidence_source="model",
            context=_editorial_context_blocks(
                ctx,
                profile,
                learned_blocks,
                json.dumps(plan_context.get("campaign") or {}, ensure_ascii=False, default=str)
                if plan_context.get("campaign")
                else "",
                (plan_context.get("campaign") or {}).get("campaign_id"),
                [
                    material_block(
                        "Slot actual y resto del plan",
                        json.dumps(
                            {
                                "slot": previous["slots"][ctx.slot_index],
                                "resto": [
                                    s
                                    for i, s in enumerate(previous["slots"])
                                    if i != ctx.slot_index
                                ],
                            },
                            ensure_ascii=False,
                            default=str,
                        ),
                    ),
                    material_block("Fotos disponibles", json.dumps(free_files, ensure_ascii=False)),
                    *(
                        [material_block("Indicaciones del usuario", ctx.custom_instructions)]
                        if ctx.custom_instructions
                        else []
                    ),
                ],
            ),
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        gaps = await _plan_gaps(
            ctx, slots, plan_context.get("drive_files") or [], previous.get("week_start")
        )
        warnings = (
            {"past_slot_warning": past_warning, "schedule_conflict_warning": past_warning}
            if past_warning
            else {}
        )
        return StepResult(
            payload={
                **{
                    k: v
                    for k, v in previous.items()
                    if k not in ("issues", "confidence", "stale", "error")
                },
                "slots": slots,
                "gaps": gaps,
            },
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
            metadata={**warnings, "plan_gaps": gaps},
        )

    async def step_panel(self, ctx: WorkshopContext) -> StepResult:
        slots = (ctx.payloads.get("plan") or {}).get("slots") or []
        candidates = [
            {k: s.get(k) for k in ("day", "topic", "pillar", "content_type")} for s in slots
        ]
        panel = await run_audience_panel(ctx.account, candidates)
        reviewed = [
            {**slot, "panel": opinion}
            for slot, opinion in zip(slots, panel["opinions"], strict=False)
        ]
        issues = [
            f"{s.get('day')}: baja puntuación del panel ({s['panel']['score']}/10)"
            for s in reviewed
            if s["panel"].get("weak")
        ]
        scores = [s["panel"]["score"] for s in reviewed if s["panel"].get("score") is not None]
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="editorial_panel",
            tool_args={"slots": [{k: s.get(k) for k in ("day", "topic")} for s in reviewed]},
            rationale=" | ".join(f"{s.get('day')}: {panel_summary(s['panel'])}" for s in reviewed)
            or "Sin opinión del panel.",
            confidence_score=sum(scores) / len(scores) / 10 if scores else 0.5,
            confidence_source="measured",
            context=[
                profile_block(
                    f"Sector: {ctx.account.get('sector') or 'no indicado'}.\n"
                    f"Audiencia: {ctx.account.get('target_audience') or 'comunidad general'}.",
                    "Audiencia y sector que usa el panel",
                ),
                material_block(
                    "Plan evaluado", json.dumps(candidates, ensure_ascii=False, default=str)
                ),
            ],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={"slots": reviewed, "personas": panel["personas"]},
            issues=issues,
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_produce(self, ctx: WorkshopContext) -> StepResult:
        proposal_id = ctx.metadata.get("proposal_id")
        if proposal_id and ctx.slot_index is not None:
            return await self._regenerate_slot_caption(ctx, proposal_id)

        approved = (ctx.payloads.get("panel") or {}).get("slots") or []
        if not approved:
            raise WorkshopStepError("El plan aprobado está vacío; añade al menos una publicación")
        plan = [
            {
                **{k: v for k, v in slot.items() if k != "panel"},
                "panel_opinion": panel_summary(slot.get("panel") or {}),
            }
            for slot in approved
        ]
        fingerprint = _plan_fingerprint(plan)
        if proposal_id:
            if fingerprint == ctx.metadata.get("produced_plan") and not ctx.regenerating:
                # Idempotencia (AD-6): la propuesta ya es de este plan, se reutiliza
                return StepResult(payload=await asyncio.to_thread(_produce_payload, proposal_id))
            # El plan cambió (o se pide regenerar): la propuesta anterior se retira y
            # libera sus fotos de Drive antes de producir la nueva
            await asyncio.to_thread(_retire_proposal, proposal_id)

        plan_context = (
            (ctx.payloads.get("plan") or {}).get("plan_context")
            or ctx.metadata.get("plan_context")
            or {}
        )
        result = await run_session(
            ctx.account_id,
            phase="produce",
            plan=plan,
            plan_context=plan_context,
            substep_id=ctx.substep_id,
            instructions=ctx.custom_instructions,
        )
        if not result.proposal_id:
            raise WorkshopStepError(
                _session_error(result.error or ""), code=_session_error_code(result.error or "")
            )
        slots = await asyncio.to_thread(_load_proposal_slots, result.proposal_id)
        post_ids = [s["post_id"] for s in slots if s.get("post_id") is not None]
        conflict = await asyncio.to_thread(_schedule_conflict, ctx.account_id, len(slots))
        # El aviso del hueco movido por fecha pasada (AD-10) se conserva junto al de días fijos
        conflict = (
            " ".join(w for w in (conflict, ctx.metadata.get("past_slot_warning")) if w) or None
        )
        return StepResult(
            payload=await asyncio.to_thread(
                _produce_payload, result.proposal_id, result.posts_drafted
            ),
            decision_ids=result.decision_ids,
            metadata={
                "proposal_id": result.proposal_id,
                "produced_plan": fingerprint,
                "post_ids": post_ids,
                "schedule_conflict_warning": conflict,
            },
        )

    async def _regenerate_slot_caption(self, ctx: WorkshopContext, proposal_id: str) -> StepResult:
        """Una sola pieza de la propuesta (1 llamada), como el endpoint de slot existente."""
        slots = await asyncio.to_thread(_load_proposal_slots, proposal_id)
        if not 0 <= ctx.slot_index < len(slots) or not slots[ctx.slot_index].get("post_id"):
            raise WorkshopStepError("Ese slot no tiene una publicación asociada")
        slot = slots[ctx.slot_index]
        theme = slot.get("theme") or slot.get("topic") or ""
        if ctx.custom_instructions:
            theme = f"{theme}. Indicaciones: {ctx.custom_instructions}"
        learned = await asyncio.to_thread(build_workshop_context, ctx.account_id, self.TYPE.value)
        learned_blocks = await asyncio.to_thread(
            workshop_context_blocks, ctx.account_id, self.TYPE.value
        )
        profile = await asyncio.to_thread(_build_strategy_context, ctx.account)
        plan_context = (
            (ctx.payloads.get("plan") or {}).get("plan_context")
            or ctx.metadata.get("plan_context")
            or {}
        )
        campaign = plan_context.get("campaign") or {}
        campaign_text = str(campaign.get("context_text") or "").strip()
        extra_context = f"{learned}\n\nPerfil de la cuenta:\n{profile}" + (
            f"\n\nCampaña del mes:\n{campaign_text}" if campaign_text else ""
        )
        caption = await regenerate_slot_caption(
            theme=theme, visual_context="", language=ctx.language, extra_context=extra_context
        )

        def _save() -> None:
            supabase = get_supabase_admin_client()
            supabase.table("posts").update({"content": caption}).eq("id", slot["post_id"]).execute()
            slots[ctx.slot_index]["caption"] = caption
            supabase.table("content_proposals").update({"slots": slots}).eq(
                "id", proposal_id
            ).execute()

        await asyncio.to_thread(_save)
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="editorial_slot_caption",
            tool_args={"post_id": slot["post_id"], "caption": caption},
            related_post_id=slot["post_id"],
            related_proposal_id=proposal_id,
            rationale=f"Caption reescrito para {slot.get('day') or 'el slot'}.",
            confidence_source="none",
            context=_editorial_context_blocks(
                ctx,
                profile,
                learned_blocks,
                campaign_text,
                campaign.get("campaign_id"),
                [material_block("Tema del slot", theme)],
            ),
            thumbnail_path=await asyncio.to_thread(
                _post_thumbnail, str(ctx.account.get("user_id") or ""), slot["post_id"]
            ),
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        previous = ctx.payloads.get("produce") or {}
        return StepResult(
            payload={**previous, **await asyncio.to_thread(_produce_payload, proposal_id)},
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_control(self, ctx: WorkshopContext) -> StepResult:
        """Linters + horarios (0 llamadas) sobre los posts de la propuesta."""
        post_ids = (ctx.payloads.get("produce") or {}).get("post_ids") or []

        def _posts() -> List[Dict[str, Any]]:
            if not post_ids:
                return []
            res = (
                get_supabase_admin_client()
                .table("posts")
                .select(
                    "id, content, post_type, content_format, scheduled_at, drive_file_id, media_url, content_structure"
                )
                .in_("id", post_ids)
                .execute()
            )
            return res.data or []

        posts = await asyncio.to_thread(_posts)
        size_issues = await asyncio.to_thread(
            _feed_size_issues, posts, str(ctx.account.get("user_id") or "")
        )
        tz = effective_timezone(ctx.account)
        banned = ctx.account.get("banned_phrases") or []
        days = Counter()
        pieces = []
        for post in posts:
            control = caption_control(post.get("content") or "", ctx.language, banned)
            # El gancho bajo es un consejo en el Editorial: no impide publicar (sí en caption_control)
            hook_prefix = f"Gancho por debajo de {MIN_HOOK_SCORE}"
            advice = [i for i in control["issues"] if i.startswith(hook_prefix)]
            piece_issues = [i for i in control["issues"] if not i.startswith(hook_prefix)]
            local_day = _local_day(post.get("scheduled_at"), tz)
            if local_day is None:
                piece_issues.append("Sin hora de publicación")
            else:
                days[local_day] += 1
            if _is_carousel_post(post):
                photo_count = _carousel_photo_count(post)
                if not 2 <= photo_count <= 5:
                    piece_issues.append(
                        f"Carrusel con {photo_count} {'foto' if photo_count == 1 else 'fotos'}: necesita entre 2 y 5"
                    )
            if post["id"] in size_issues:
                post_size_issues = size_issues[post["id"]]
                if isinstance(post_size_issues, list):
                    piece_issues.extend(post_size_issues)
                else:
                    piece_issues.append(post_size_issues)
            pieces.append(
                {
                    "post_id": post["id"],
                    "day": local_day,
                    "hook_score": control["lint"]["hook"]["score"],
                    "warnings": control["lint"]["warnings"],
                    "issues": piece_issues,
                    "advice": advice,
                }
            )
        for piece in pieces:
            if piece["day"] and days[piece["day"]] > 1:
                piece["issues"].append("Dos publicaciones el mismo día")
        issues = [f"Post {p['post_id']}: {issue}" for p in pieces for issue in p["issues"]]
        if not posts:
            issues.append("La producción no creó ninguna publicación")
        return StepResult(payload={"pieces": pieces}, issues=issues)


def _is_carousel_post(post: Dict[str, Any]) -> bool:
    return (post.get("content_format") or post.get("post_type") or "").lower() == "carousel"


def _carousel_slides(post: Dict[str, Any]) -> Optional[List[Any]]:
    structure = post.get("content_structure")
    if not isinstance(structure, dict):
        return None
    slides = structure.get("slides")
    return slides if isinstance(slides, list) else None


def _carousel_photo_count(post: Dict[str, Any]) -> int:
    slides = _carousel_slides(post) or []
    return sum(
        1
        for slide in slides
        if isinstance(slide, dict) and (slide.get("drive_file_id") or slide.get("media_url"))
    )


def _check_drive_size(drive: Any, file_id: str, label: str, post_id: Any) -> Optional[str]:
    """Comprueba el encaje en el feed de un archivo de Drive; devuelve la incidencia o None."""
    try:
        size = drive_image_size(drive, file_id)
    except Exception as e:
        logger.warning(
            f"Control editorial: no se pudo leer el tamaño de la foto del post {post_id}: {e}"
        )
        return None
    if size is None:
        logger.warning(
            f"Control editorial: Drive no devolvió medidas de la foto del post {post_id}"
        )
        return None
    target = feed_crop_target(*size)
    if target:
        return f"{label} no cabe en el feed: recórtala a {target[0]}"
    return None


def _feed_size_issues(posts: List[Dict[str, Any]], user_id: str) -> Dict[Any, List[str]]:
    """Incidencias de tamaño por post de feed (o láminas de carrusel) que aún usan foto de Drive
    sin media_url y no están entre 4:5 y 1.91:1. Si Drive falla o no da medidas, no hay incidencia."""
    checks: List[tuple] = []
    for post in posts:
        if not is_feed_post(post):
            continue
        slides = _carousel_slides(post) if _is_carousel_post(post) else None
        if slides:
            for idx, slide in enumerate(slides, start=1):
                if (
                    isinstance(slide, dict)
                    and slide.get("drive_file_id")
                    and not slide.get("media_url")
                ):
                    checks.append((post["id"], slide["drive_file_id"], f"La lámina {idx}"))
        elif post.get("drive_file_id") and not post.get("media_url"):
            checks.append((post["id"], post["drive_file_id"], "La foto"))
    if not checks:
        return {}
    from services.google_drive_connector import get_drive_connector

    try:
        drive = get_drive_connector(user_id)
    except Exception as e:
        logger.warning(
            f"Control editorial: sin acceso a Drive para comprobar el tamaño de las fotos: {e}"
        )
        return {}
    issues: Dict[Any, List[str]] = {}
    for post_id, file_id, label in checks:
        issue = _check_drive_size(drive, file_id, label, post_id)
        if issue:
            issues.setdefault(post_id, []).append(issue)
    return issues


def _is_number(value: Any) -> bool:
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def _local_day(value: Optional[str], tz: str) -> Optional[str]:
    if not value:
        return None
    try:
        return (
            to_local(datetime.fromisoformat(str(value).replace("Z", "+00:00")), tz)
            .date()
            .isoformat()
        )
    except ValueError:
        return None


_WEEK_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
PAST_SLOT_MARGIN = timedelta(minutes=5)


def _slot_when(week_start: date, day_index: int, hhmm: str, tz: str) -> datetime:
    hour, minute = (int(part) for part in hhmm.split(":")[:2])
    return local_to_utc(
        datetime.combine(week_start + timedelta(days=day_index), time(hour, minute)), tz
    )


def _avoid_past_slots(
    slots: List[Dict[str, Any]],
    week_start: Any,
    account: Dict[str, Any],
) -> tuple[List[Dict[str, Any]], Optional[str]]:
    """AD-10: un hueco con fecha y hora pasadas (o a menos de 5 min) pasa al siguiente
    día futuro de la misma semana sin hueco, a la misma hora (con días fijos, solo un
    día permitido); si no lo hay, se descarta y su foto queda libre. Devuelve los
    huecos y un aviso informativo (None si no se tocó nada)."""
    from services.hermes.prompts import _DAYS_TO_SPANISH
    from services.hermes.workshops.approval_service import fixed_weekdays

    try:
        start = date.fromisoformat(str(week_start))
    except ValueError:
        return slots, None
    tz = effective_timezone(account)
    limit = utc_now() + PAST_SLOT_MARGIN
    allowed = fixed_weekdays(account) or list(range(7))

    def when(slot: Dict[str, Any], day_index: int) -> Optional[datetime]:
        try:
            return _slot_when(start, day_index, str(slot.get("time") or ""), tz)
        except ValueError:
            return None

    def day_index(slot: Dict[str, Any]) -> Optional[int]:
        name = str(slot.get("day") or "").capitalize()
        return _WEEK_DAYS.index(name) if name in _WEEK_DAYS else None

    past = []
    taken = set()
    for i, slot in enumerate(slots):
        idx = day_index(slot)
        slot_when = when(slot, idx) if idx is not None else None
        if slot_when is not None and slot_when <= limit:
            past.append(i)
        elif idx is not None:
            taken.add(idx)
    if not past:
        return slots, None

    moved, dropped = [], []
    keep = [True] * len(slots)
    for i in past:
        slot = slots[i]
        target = next(
            (d for d in allowed if d not in taken and (when(slot, d) or limit) > limit),
            None,
        )
        topic = slot.get("topic") or "una publicación"
        if target is None:
            keep[i] = False
            dropped.append(f"«{topic}»")
            continue
        taken.add(target)
        slots[i] = {**slot, "day": _WEEK_DAYS[target]}
        moved.append(
            f"«{topic}» al {_DAYS_TO_SPANISH[_WEEK_DAYS[target].lower()].lower()} a las {slot.get('time')}"
        )

    parts = []
    if moved:
        parts.append(
            "Se movió al siguiente hueco porque se propuso una fecha pasada: "
            + "; ".join(moved)
            + "."
        )
    if dropped:
        parts.append(
            "Se descartó "
            + ", ".join(dropped)
            + " porque se propuso una fecha pasada y no quedaba ningún día libre esa semana; su foto queda libre."
        )
    return [slot for slot, k in zip(slots, keep, strict=False) if k], " ".join(parts)
