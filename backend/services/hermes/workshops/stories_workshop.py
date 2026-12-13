"""
Taller Stories Diarias (AD-3, AD-7): contexto → secuencia → control. Bajo riesgo:
sin puertas intermedias y revisión solo con incidencias.
"""

import asyncio
from dataclasses import asdict
from typing import Any, Dict, List

from models.schemas import ReviewMode, WorkshopType
from database.supabase_client import get_supabase_admin_client
from services.content_formats import generate_story
from services.hermes.decision_context import (
    ContextBlock,
    directive_blocks,
    factory_voice_blocks,
    lesson_blocks,
    material_block,
    rule_blocks,
)
from services.hermes.memory import (
    get_active_algorithm_directives,
    get_active_brand_rules,
    get_active_performance_insights,
    record_agent_decision,
)
from services.hermes.workshops.base_workshop import (
    BaseWorkshop,
    StepResult,
    Substep,
    WorkshopContext,
    WorkshopStepError,
    piece_draft,
    register_workshop,
)
from services.hermes.workshops.reference_examples import get_reference_examples

# Lectura cómoda en 7 segundos: ~20 palabras por frame
MAX_WORDS_PER_FRAME = 20


@register_workshop
class StoriesWorkshop(BaseWorkshop):
    TYPE = WorkshopType.DAILY_STORIES
    SUBSTEPS = (
        Substep("context", "Contexto"),
        Substep("story", "Secuencia"),
        Substep("control", "Control"),
    )
    REVIEW_MODE = ReviewMode.ON_ISSUE
    DESTINATIONS = ("calendar", "save_draft")
    PIECE_STEP = "story"

    def drafts(self, ctx: WorkshopContext) -> List[Dict[str, Any]]:
        story = (ctx.payloads.get("story") or {}).get("story") or {}
        frames = story.get("frames") or []
        if not frames:
            return []
        caption = story.get("caption") or "\n".join(str(f.get("text") or "") for f in frames)
        return [piece_draft("story", caption, story)]

    async def step_context(self, ctx: WorkshopContext) -> StepResult:
        lessons, directives, rules = await asyncio.gather(
            asyncio.to_thread(get_active_performance_insights, ctx.account_id),
            asyncio.to_thread(
                get_active_algorithm_directives, ctx.account_id, None, self.TYPE.value
            ),
            asyncio.to_thread(get_active_brand_rules, ctx.account_id, self.TYPE.value),
        )
        return StepResult(
            payload={
                "lessons": [lesson.get("title") for lesson in lessons if lesson.get("title")],
                "directives": [d.get("title") for d in directives if d.get("title")],
                "rules": [rule.get("rule_text") for rule in rules if rule.get("rule_text")],
                # Los mismos elementos con id y texto, para registrarlos en la decisión (bloque K)
                "context_blocks": [
                    asdict(b)
                    for b in lesson_blocks(lessons)
                    + directive_blocks(directives)
                    + rule_blocks(rules)
                ],
            }
        )

    async def step_story(self, ctx: WorkshopContext) -> StepResult:
        topic = str(ctx.input.get("topic") or "").strip()
        if not topic:
            # Sin tema explícito: el último post publicado con texto marca el hilo del día
            # (los reels y posts sincronizados sin caption traen content vacío)
            res = await asyncio.to_thread(
                lambda: (
                    get_supabase_admin_client()
                    .table("posts")
                    .select("content")
                    .eq("instagram_account_id", ctx.account_id)
                    .eq("status", "published")
                    .order("publication_date", desc=True)
                    .limit(10)
                    .execute()
                )
            )
            last = next(
                (row["content"] for row in res.data or [] if str(row.get("content") or "").strip()),
                None,
            )
            if not last:
                raise WorkshopStepError(
                    "Falta el tema de las stories del día", code="missing_input"
                )
            topic = str(last).strip()[:300]
        if ctx.custom_instructions:
            topic = f"{topic}. Indicaciones: {ctx.custom_instructions}"
        examples = await asyncio.to_thread(get_reference_examples, ctx.account_id, "story")
        context = ctx.payloads.get("context") or {}
        lessons = list(context.get("lessons") or [])
        directives = list(context.get("directives") or [])
        rules = list(context.get("rules") or [])
        voice, voice_blocks = await asyncio.to_thread(
            factory_voice_blocks, ctx.account_id, ctx.account, "yes"
        )
        prompt_context = ""
        if lessons or directives or rules or examples:
            parts = []
            if lessons:
                parts.append("Lecciones de rendimiento: " + "; ".join(str(l) for l in lessons))
            if directives:
                parts.append("Directivas de Radar: " + "; ".join(str(d) for d in directives))
            if rules:
                parts.append("Reglas de marca: " + "; ".join(str(r) for r in rules))
            if examples:
                parts.append("Ganchos que ya funcionan: " + "; ".join(e["hook"] for e in examples))
            prompt_context = " " + " ".join(parts)
        prompt_context = f"{prompt_context}\n\n{voice}"
        story = await generate_story(
            ctx.account_id,
            topic=f"{topic}{prompt_context}",
            language=ctx.language,
            use_cache=not ctx.regenerating,
        )
        frames = story.frames
        if not 3 <= len(frames) <= 5:
            raise WorkshopStepError(
                f"La secuencia debe tener entre 3 y 5 frames (tiene {len(frames)})"
            )
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="stories_sequence",
            tool_args={"topic": topic, "frames": len(frames)},
            rationale=f"Secuencia de {len(frames)} frames sobre el tema del día.",
            confidence_source="none",
            context=[
                *voice_blocks,
                *(ContextBlock(**b) for b in context.get("context_blocks") or []),
                material_block("Tema del día", topic),
                *(
                    [
                        material_block(
                            "Ejemplos propios que funcionan", "; ".join(e["hook"] for e in examples)
                        )
                    ]
                    if examples
                    else []
                ),
            ],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={"story": story.model_dump()},
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_control(self, ctx: WorkshopContext) -> StepResult:
        story = (ctx.payloads.get("story") or {}).get("story") or {}
        frames = story.get("frames") or []
        issues = []
        if not frames:
            issues.append("La secuencia no tiene frames")
        for frame in frames:
            words = len(str(frame.get("text") or "").split())
            if words > MAX_WORDS_PER_FRAME:
                issues.append(
                    f"Frame {frame.get('index')}: demasiado largo para 7 s ({words} palabras)"
                )
        if frames and all((frame.get("sticker") or "none") == "none" for frame in frames):
            issues.append("Ningún frame tiene sticker interactivo")
        return StepResult(payload={"frames": frames}, issues=issues)
