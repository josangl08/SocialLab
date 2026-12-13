"""
Taller Reciclaje Evergreen (AD-3, AD-7): tesis → reformulación a un formato no
usado → control (canibalización 20 días + linters). Preselecciona el mejor
candidato; el usuario puede cambiarlo, no se le obliga.
"""

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from database.supabase_client import get_supabase_admin_client
from models.schemas import ReviewMode, WorkshopType
from services.analytics.performance_insights import normalize_format
from services.content_formats import generate_repurpose
from services.gemini_service import clean_and_parse_json, generate_gemini_content
from services.hermes.decision_context import factory_voice_blocks, material_block
from services.hermes.memory import record_agent_decision
from services.hermes.prompts import build_workshop_context, workshop_context_blocks
from services.hermes.workshops.base_workshop import (
    BaseWorkshop,
    StepResult,
    Substep,
    WorkshopContext,
    WorkshopStepError,
    caption_control,
    piece_draft,
    register_workshop,
)
from services.hermes.workshops.reference_examples import get_reference_examples

CANIBALIZATION_DAYS = 20


# Una caption con menos palabras de contenido no dice de qué tema habla ("Buenos días")
MIN_TOPIC_WORDS = 4
_WORD_RE = re.compile(r"\w+")
_STOPWORDS = frozenset(
    "para como cuando este esta estos estas todo todos toda todas sobre desde hasta pero porque "
    "donde entre otro otra otros otras cada mismo misma muy mucho mucha tiene tienen hace hacer "
    "puede pueden también solo sólo aquí ahora".split()
)


def _topic_words(text: str) -> set:
    return {w for w in _WORD_RE.findall(text.lower()) if len(w) >= 4 and w not in _STOPWORDS}


def _overlap(a: str, b: str) -> float:
    words_a = _topic_words(a)
    words_b = _topic_words(b)
    if min(len(words_a), len(words_b)) < MIN_TOPIC_WORDS:
        return 0.0
    return len(words_a & words_b) / min(len(words_a), len(words_b))


@register_workshop
class RepurposingWorkshop(BaseWorkshop):
    TYPE = WorkshopType.REPURPOSING_EVERGREEN
    SUBSTEPS = (
        Substep("thesis", "Tesis"),
        Substep("repurpose", "Reformulación"),
        Substep("control", "Control"),
    )
    REVIEW_MODE = ReviewMode.ON_ISSUE
    DESTINATIONS = ("calendar", "publish_now", "save_draft")
    PIECE_STEP = "repurpose"

    def drafts(self, ctx: WorkshopContext) -> List[Dict[str, Any]]:
        piece = ctx.payloads.get("repurpose") or {}
        if not piece.get("caption"):
            return []
        return [piece_draft(piece["format"], piece["caption"], piece.get("piece") or {})]

    async def step_thesis(self, ctx: WorkshopContext) -> StepResult:
        source = str(ctx.input.get("source_post") or ctx.input.get("topic") or "").strip()
        if not source:
            raise WorkshopStepError("Falta el post original del que partir.", code="missing_input")
        prompt = (
            "Eres Hermes. Del post original de abajo extrae la tesis ganadora en una frase: la "
            "idea concreta que hizo que funcionara (o la más potente que contiene).\n\n"
            f"Post original:\n{source}\n\n"
            'Responde SOLO con JSON: {"thesis": "..."}'
        )
        try:
            raw = await clean_and_parse_json(await generate_gemini_content(prompt, json_mode=True))
        except ValueError as e:
            raise WorkshopStepError(
                "La respuesta no traía una tesis legible.", code="unreadable"
            ) from e
        thesis = str((raw or {}).get("thesis") or "").strip()
        if not thesis:
            raise WorkshopStepError("La respuesta no traía una tesis legible.", code="unreadable")
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="repurposing_thesis",
            tool_args={"thesis": thesis},
            rationale="Tesis extraída del post original.",
            confidence_source="none",
            context=[material_block("Post original", source)],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={"thesis": thesis},
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_repurpose(self, ctx: WorkshopContext) -> StepResult:
        thesis = (ctx.payloads.get("thesis") or {}).get("thesis") or ""
        if not thesis:
            raise WorkshopStepError("Falta la tesis del post original.", code="missing_input")
        original_type = normalize_format(ctx.input.get("original_post_type")) or "post"
        if ctx.custom_instructions:
            thesis = f"{thesis}. Indicaciones: {ctx.custom_instructions}"
        learned = await asyncio.to_thread(build_workshop_context, ctx.account_id, self.TYPE.value)
        learned_blocks = await asyncio.to_thread(
            workshop_context_blocks, ctx.account_id, self.TYPE.value
        )
        voice, voice_blocks = await asyncio.to_thread(
            factory_voice_blocks, ctx.account_id, ctx.account, "yes"
        )
        # Formato no usado por el original: carrusel → reel; cualquier otro → carrusel
        destination_format = "reel" if original_type == "carousel" else "carousel"
        examples = await asyncio.to_thread(
            get_reference_examples, ctx.account_id, destination_format
        )
        examples_text = "; ".join(e["hook"] for e in examples) or "ninguno aún"
        extra_context = f"{learned}\n\n{voice}\n\nEjemplos de ganchos que funcionan en esta cuenta: {examples_text}"
        result = await generate_repurpose(
            ctx.account_id,
            thesis,
            language=ctx.language,
            use_cache=not ctx.regenerating,
            extra_context=extra_context,
        )
        candidates = result.reels if destination_format == "reel" else result.carousels
        if not candidates:
            # Nunca se cae al formato original: el paso falla para reintentarlo
            label = "reel" if destination_format == "reel" else "carrusel"
            raise WorkshopStepError(
                f"La respuesta no traía ninguna reformulación en {label}.", code="unreadable"
            )
        chosen = candidates[0]
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="repurposing_piece",
            tool_args={"caption": chosen.caption},
            rationale=f"Reformulación a un formato distinto de {original_type}.",
            confidence_source="none",
            context=[
                *voice_blocks,
                *learned_blocks,
                material_block("Tesis del post original", thesis),
                *(
                    [material_block("Ejemplos propios que funcionan", examples_text)]
                    if examples
                    else []
                ),
            ],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={
                "format": destination_format,
                "caption": chosen.caption,
                "piece": chosen.model_dump(),
            },
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_control(self, ctx: WorkshopContext) -> StepResult:
        caption = (ctx.payloads.get("repurpose") or {}).get("caption") or ""
        control = caption_control(caption, ctx.language, ctx.account.get("banned_phrases") or [])
        issues = list(control["issues"])

        def _recent() -> List[Dict[str, Any]]:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=CANIBALIZATION_DAYS)).isoformat()
            res = (
                get_supabase_admin_client()
                .table("posts")
                .select("id, content")
                .eq("instagram_account_id", ctx.account_id)
                .eq("status", "published")
                .gte("publication_date", cutoff)
                .execute()
            )
            return res.data or []

        for post in await asyncio.to_thread(_recent):
            if _overlap(caption, post.get("content") or "") > 0.5:
                issues.append(
                    f"Canibalización: solapa con el post {post['id']} de los últimos {CANIBALIZATION_DAYS} días"
                )
                break
        return StepResult(payload={"control": control}, issues=issues)
