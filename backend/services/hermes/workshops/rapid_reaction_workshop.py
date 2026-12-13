"""
Taller Reacción Rápida (AD-3, AD-7): extracto → 6 ángulos → panel → pieza → control.

La puerta `review` tras el panel deja elegir 1 de las 3 propuestas (la mejor de cada
formato según el panel): `panel.chosen` es su índice en `panel.best`. El resto avanza
solo: en el resto manda la velocidad.
"""

import asyncio
import re
from typing import Any, Dict, List, Optional

from models.schemas import GateMode, ReviewMode, WorkshopType
from services import content_formats
from services.analytics.performance_insights import normalize_format
from services.gemini_service import clean_and_parse_json, generate_gemini_content
from services.hermes.decision_context import factory_voice_blocks, material_block, profile_block
from services.hermes.memory import record_agent_decision
from services.hermes.prompts import build_workshop_context, workshop_context_blocks
from services.hermes.workshops.audience_panel import panel_summary, run_audience_panel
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

ANGLE_FORMATS = ("reel", "carousel", "post")
_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*%?\b")


def _angle_format(raw: Any) -> str:
    # Gemini puede devolver "Reel", "reels" o un formato inventado: fuera de los tres, post
    fmt = normalize_format(raw)
    return fmt if fmt in ANGLE_FORMATS else "post"


def _require_all_formats(angles: List[Dict[str, Any]]) -> None:
    # La puerta ofrece una propuesta por formato: sin los tres no hay elección que hacer
    missing = [f for f in ANGLE_FORMATS if f not in {a["format"] for a in angles}]
    if missing:
        raise WorkshopStepError(
            f"La respuesta no traía ángulos de todos los formatos (falta: {', '.join(missing)}).",
            code="unreadable",
        )


def _reference_block(examples: List[Dict[str, Any]]) -> str:
    if not examples:
        return "Sin ejemplos propios aún."
    lines = [f"- «{e['hook']}» (x{e['outlier_multiple']})" for e in examples]
    return "\n".join(lines)


async def _generate_debate_post(
    account_id: int, topic: str, language: str = "es", extra_context: str = ""
) -> Dict[str, Any]:
    """Generador propio del post de debate (1 llamada), sin pasar por generate_reel."""
    prompt = (
        "Eres Hermes, estratega de Instagram. Escribe un post de debate (un párrafo potente que "
        "plantea una postura y termina con una pregunta que invite a comentar).\n"
        f"Idioma: {language}.\nTema: {topic}{extra_context}\n\n"
        'Responde SOLO con JSON: {"caption": "..."}'
    )
    try:
        raw = await clean_and_parse_json(await generate_gemini_content(prompt, json_mode=True))
    except ValueError as e:
        raise WorkshopStepError(
            "La respuesta no traía un post de debate legible.", code="unreadable"
        ) from e
    caption = str((raw or {}).get("caption") or "").strip()
    if not caption:
        raise WorkshopStepError(
            "La respuesta no traía un post de debate legible.", code="unreadable"
        )
    return {"caption": caption}


@register_workshop
class RapidReactionWorkshop(BaseWorkshop):
    TYPE = WorkshopType.RAPID_REACTION
    SUBSTEPS = (
        Substep("extract", "Extracto"),
        Substep("angles", "6 ángulos"),
        Substep("panel", "Panel de audiencia", GateMode.REVIEW),
        Substep("piece", "Pieza"),
        Substep("control", "Control"),
    )
    REVIEW_MODE = ReviewMode.ON_ISSUE
    DESTINATIONS = ("calendar", "publish_now", "in_2h", "save_draft")
    PIECE_STEP = "piece"

    def drafts(self, ctx: WorkshopContext) -> List[Dict[str, Any]]:
        piece = ctx.payloads.get("piece") or {}
        if not piece.get("caption"):
            return []
        return [piece_draft(piece["format"], piece["caption"], piece.get("piece") or {})]

    async def step_extract(self, ctx: WorkshopContext) -> StepResult:
        topic = str(ctx.input.get("topic") or "").strip()
        if not topic:
            raise WorkshopStepError(
                "Falta el material de partida de la fábrica.", code="missing_input"
            )
        prompt = (
            "Eres Hermes. Del material de partida, extrae el extracto más potente y concreto "
            "(máximo 2 frases) para reaccionar rápido en Instagram. Sin adornos.\n\n"
            f"Material: {topic}\n\n"
            'Responde SOLO con JSON: {"excerpt": "..."}'
        )
        try:
            raw = await clean_and_parse_json(await generate_gemini_content(prompt, json_mode=True))
        except ValueError as e:
            raise WorkshopStepError(
                "La respuesta no traía un extracto legible.", code="unreadable"
            ) from e
        excerpt = str((raw or {}).get("excerpt") or "").strip()
        if not excerpt:
            raise WorkshopStepError("La respuesta no traía un extracto legible.", code="unreadable")
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="rapid_extract",
            tool_args={"excerpt": excerpt},
            rationale="Extracto elegido como base de la reacción rápida.",
            confidence_source="none",
            context=[material_block("Material de partida", topic)],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={"excerpt": excerpt},
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_angles(self, ctx: WorkshopContext) -> StepResult:
        excerpt = (ctx.payloads.get("extract") or {}).get("excerpt") or ""
        if not excerpt:
            raise WorkshopStepError("Falta el extracto de partida.", code="missing_input")
        prompt = (
            "Eres Hermes, estratega de Instagram. Del extracto de abajo genera exactamente 6 ángulos "
            "distintos para publicar la reacción: 2 para reel, 2 para carrusel y 2 para post. "
            "Cada ángulo: una frase de qué se cuenta y por qué engancha.\n\n"
            f"Extracto: {excerpt}\n\n"
            'Responde SOLO con JSON: {"angles": [{"format": "reel|carousel|post", "angle": "..."}]}'
        )
        try:
            raw = await clean_and_parse_json(await generate_gemini_content(prompt, json_mode=True))
        except ValueError as e:
            raise WorkshopStepError(
                "La respuesta no traía ángulos legibles.", code="unreadable"
            ) from e
        angles = [
            {"format": _angle_format(a.get("format")), "angle": str(a.get("angle") or "").strip()}
            for a in (raw or {}).get("angles") or []
            if str(a.get("angle") or "").strip()
        ][:6]
        if len(angles) < 3:
            raise WorkshopStepError("La respuesta no traía ángulos suficientes.", code="unreadable")
        _require_all_formats(angles)
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="rapid_angles",
            tool_args={"angles": angles},
            rationale=f"{len(angles)} ángulos del extracto para que el panel elija el mejor por formato.",
            confidence_source="none",
            context=[material_block("Extracto", excerpt)],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={"angles": angles},
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_panel(self, ctx: WorkshopContext) -> StepResult:
        angles = (ctx.payloads.get("angles") or {}).get("angles") or []
        _require_all_formats(angles)
        panel = await run_audience_panel(
            ctx.account, [{"format": a["format"], "idea": a["angle"]} for a in angles]
        )
        best: Dict[str, Dict[str, Any]] = {}
        for angle, opinion in zip(angles, panel["opinions"], strict=False):
            current = best.get(angle["format"])
            # Sin votos suficientes el panel devuelve `score` None: cuenta como la peor nota
            score = opinion.get("score")
            current_score = (current.get("panel") or {}).get("score") if current else None
            if current is None or (score if score is not None else -1) > (
                current_score if current_score is not None else -1
            ):
                best[angle["format"]] = {**angle, "panel": opinion}
        scores = [(a["panel"].get("score") or 0) for a in best.values()]
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="rapid_panel",
            tool_args={
                "best": [{"format": a["format"], "angle": a["angle"]} for a in best.values()]
            },
            rationale=" | ".join(
                f"{a['format']}: {panel_summary(a['panel'])}" for a in best.values()
            )
            or "Sin opinión del panel.",
            confidence_score=max(scores) / 10 if scores else 0.5,
            confidence_source="measured",
            context=[
                profile_block(
                    f"Sector: {ctx.account.get('sector') or 'no indicado'}.\n"
                    f"Audiencia: {ctx.account.get('target_audience') or 'comunidad general'}.",
                    "Audiencia y sector que usa el panel",
                ),
                material_block(
                    "Ángulos evaluados", "\n".join(f"- {a['format']}: {a['angle']}" for a in angles)
                ),
            ],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={
                "opinions": panel["opinions"],
                "personas": panel["personas"],
                "best": list(best.values()),
            },
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_piece(self, ctx: WorkshopContext) -> StepResult:
        panel = ctx.payloads.get("panel") or {}
        best = panel.get("best") or []
        chosen: Optional[Dict[str, Any]] = None
        index = panel.get("chosen")
        if isinstance(index, int) and 0 <= index < len(best):
            chosen = best[index]
        elif best:
            # Sin elección del usuario: la mejor puntuada por el panel
            chosen = max(best, key=lambda a: (a.get("panel") or {}).get("score") or -1)
        if not chosen:
            raise WorkshopStepError(
                "No hay ángulo del que fabricar la pieza.", code="missing_input"
            )
        excerpt = (ctx.payloads.get("extract") or {}).get("excerpt") or ""
        topic = f"{chosen['angle']}. Contexto: {excerpt}. Indicaciones: {ctx.custom_instructions or 'ninguna'}"
        learned = await asyncio.to_thread(build_workshop_context, ctx.account_id, self.TYPE.value)
        learned_blocks = await asyncio.to_thread(
            workshop_context_blocks, ctx.account_id, self.TYPE.value
        )
        voice, voice_blocks = await asyncio.to_thread(
            factory_voice_blocks, ctx.account_id, ctx.account, "hint"
        )
        examples = await asyncio.to_thread(get_reference_examples, ctx.account_id, chosen["format"])
        extra_context = (
            f"{learned}\n\n{voice}\n\n"
            f"Ganchos que ya funcionan en esta cuenta ({chosen['format']}):\n{_reference_block(examples)}"
        )
        if chosen["format"] == "carousel":
            piece = await content_formats.generate_carousel(
                ctx.account_id,
                topic,
                slides=6,
                language=ctx.language,
                use_cache=not ctx.regenerating,
                extra_context=extra_context,
            )
            caption = piece.caption
        elif chosen["format"] == "post":
            piece = await _generate_debate_post(
                ctx.account_id, topic, language=ctx.language, extra_context=extra_context
            )
            caption = piece["caption"]
        else:
            piece = await content_formats.generate_reel(
                ctx.account_id,
                topic,
                language=ctx.language,
                use_cache=not ctx.regenerating,
                extra_context=extra_context,
            )
            caption = piece.caption
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="rapid_piece",
            tool_args={"format": chosen["format"], "angle": chosen["angle"], "caption": caption},
            rationale=f"Ángulo elegido ({chosen['format']}).",
            confidence_source="none",
            context=[
                *voice_blocks,
                *learned_blocks,
                material_block("Ángulo y extracto", topic),
                *(
                    [material_block("Ejemplos propios que funcionan", _reference_block(examples))]
                    if examples
                    else []
                ),
            ],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={
                "format": chosen["format"],
                "angle": chosen["angle"],
                "caption": caption,
                "piece": piece.model_dump() if hasattr(piece, "model_dump") else piece,
            },
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def step_control(self, ctx: WorkshopContext) -> StepResult:
        piece = ctx.payloads.get("piece") or {}
        caption = piece.get("caption") or ""
        control = caption_control(caption, ctx.language, ctx.account.get("banned_phrases") or [])
        issues = list(control["issues"])
        if (
            _NUMBER_RE.search(caption)
            and "fuente" not in caption.lower()
            and "según" not in caption.lower()
        ):
            issues.append("Cifras sin fuente citada")
        return StepResult(payload={"control": control}, issues=issues)
