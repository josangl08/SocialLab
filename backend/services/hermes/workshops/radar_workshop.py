"""
Taller Radar & Tendencias (AD-13, AD-18): búsqueda → síntesis, sin revisión.

Búsqueda con grounding (1 llamada, forzada) + estado de los referentes (`reference_context`:
respeta su caché y solo consulta los caducados);
síntesis en ≤ 3 recomendaciones (1 llamada) frente a la estrategia, las lecciones y
las recomendaciones ya aprobadas o pendientes. Se guardan `pending` en la bandeja
del Radar: solo influyen cuando el usuario las aprueba. Nunca toca los playbooks.
"""

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from database.supabase_client import get_supabase_admin_client
from models.schemas import ReviewMode, WorkshopType
from services.gemini_service import clean_and_parse_json, generate_gemini_content
from services.hermes.decision_context import lesson_blocks, material_block, profile_block
from services.hermes.memory import get_active_performance_insights, record_agent_decision
from services.hermes.skills import build_niche_key, get_niche_insight, run_niche_research_skill
from services.hermes.workshops.base_workshop import (
    BaseWorkshop,
    StepResult,
    Substep,
    WorkshopContext,
    WorkshopStepError,
    register_workshop,
)
from services.hermes.workshops.radar_recommendations import (
    CATEGORIES,
    FITS,
    RELATIONS,
    clean_action,
    is_safe_source_url,
    list_recommendations,
    save_pending,
)
from services.reference_accounts import reference_context

logger = logging.getLogger(__name__)

MAX_RECOMMENDATIONS = 3
DIRECTIVE_CONFIDENCE = 0.7


def _clean_sources(raw: Any) -> List[Dict[str, str]]:
    """Fuentes `{title, domain, url}` http(s); el dominio sale de la URL (sin `www.`)."""
    sources = []
    for item in raw or []:
        item = {"url": item} if isinstance(item, str) else item
        url = str((item or {}).get("url") or "").strip() if isinstance(item, dict) else ""
        if not is_safe_source_url(url):
            continue
        domain = urlparse(url).netloc.removeprefix("www.")
        sources.append(
            {"title": str(item.get("title") or domain).strip(), "domain": domain, "url": url}
        )
    return sources[:3]


def _clean_recommendations(raw: Any, approved_ids: List[Any]) -> List[Dict[str, Any]]:
    """Recomendaciones válidas (categoría, encaje y razón obligatorios), como mucho 3.
    La relación solo vale si apunta a una aprobada que el Radar tenía delante."""
    recommendations = []
    for item in (raw.get("recommendations") if isinstance(raw, dict) else None) or []:
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            continue
        if item.get("category") not in CATEGORIES or item.get("fit") not in FITS:
            continue
        fit_reason = str(item.get("fit_reason") or "").strip()
        if not fit_reason:
            continue
        related = item.get("related_insight_id")
        has_relation = (
            item.get("relation") in RELATIONS
            and related is not None
            and str(related) in approved_ids
        )
        recommendations.append(
            {
                "title": str(item["title"]).strip()[:160],
                "summary": str(item.get("summary") or "").strip(),
                "category": item["category"],
                "fit": item["fit"],
                "fit_reason": fit_reason[:300],
                "action": clean_action(item.get("action")),
                "relation": item["relation"] if has_relation else None,
                "related_insight_id": int(related) if has_relation else None,
                "sources": _clean_sources(item.get("sources")),
            }
        )
    return recommendations[:MAX_RECOMMENDATIONS]


@register_workshop
class RadarWorkshop(BaseWorkshop):
    TYPE = WorkshopType.RADAR_INTELLIGENCE
    SUBSTEPS = (
        Substep("search", "Búsqueda"),
        Substep("synthesis", "Síntesis"),
    )
    REVIEW_MODE = ReviewMode.NONE
    DESTINATIONS = ("directives",)

    async def step_search(self, ctx: WorkshopContext) -> StepResult:
        niche = build_niche_key(ctx.account)
        if not niche:
            raise WorkshopStepError(
                "Completa el sector y el propósito de la cuenta para que el Radar sepa qué buscar.",
                code="missing_input",
            )
        label = " ".join(
            str(ctx.account.get(k)).strip()
            for k in ("sector", "purpose", "target_audience")
            if ctx.account.get(k) and str(ctx.account.get(k)).strip()
        )
        research = await asyncio.to_thread(run_niche_research_skill, niche, label, True)
        if not research.get("regenerated"):
            raise WorkshopStepError("La búsqueda de tendencias no respondió.")
        insight, references = await asyncio.gather(
            asyncio.to_thread(get_niche_insight, niche),
            self._references(ctx.account_id),
        )
        return StepResult(
            payload={
                "niche": niche,
                "brief": research.get("brief") or "",
                "sources": (insight or {}).get("sources") or [],
                "references": references.get("summary") or "",
                "references_status": references.get("status"),
                "references_note": references.get("note"),
            }
        )

    @staticmethod
    async def _references(account_id: int) -> Dict[str, Any]:
        """Los referentes nunca paran el Radar: un fallo inesperado queda como `partial`."""
        try:
            return await asyncio.to_thread(reference_context, account_id)
        except Exception as e:
            logger.warning(f"Referentes del Radar fallidos para cuenta {account_id}: {e}")
            return {
                "status": "partial",
                "summary": None,
                "note": "No se pudieron analizar los referentes; el Radar sigue con la investigación del nicho",
            }

    async def step_synthesis(self, ctx: WorkshopContext) -> StepResult:
        search = ctx.payloads.get("search") or {}
        lessons, known = await asyncio.gather(
            asyncio.to_thread(get_active_performance_insights, ctx.account_id),
            asyncio.to_thread(list_recommendations, ctx.account_id, ["pending", "approved"]),
        )
        strategy = {
            "horarios": ctx.account.get("best_times") or [],
            "mezcla_de_formatos": ctx.account.get("content_type_mix") or {},
            "pilares": ctx.account.get("content_pillars") or [],
        }
        approved = [
            {"id": r["id"], "title": r["title"], "category": r.get("category")}
            for r in known
            if r["status"] == "approved"
        ]
        pending = [
            {"title": r["title"], "category": r.get("category")}
            for r in known
            if r["status"] == "pending"
        ]
        prompt = (
            "Eres el Radar de Hermes, estratega de Instagram. Con la investigación de abajo, propón "
            f"como máximo {MAX_RECOMMENDATIONS} recomendaciones nuevas y accionables sobre cambios del "
            "algoritmo, formatos al alza o estilos para esta cuenta. Descarta lo genérico. No repitas, "
            "ni con otras palabras, ninguna ya aprobada o pendiente.\n\n"
            f"Investigación del nicho:\n{search.get('brief') or 'sin datos'}\n\n"
            f"Fuentes: {json.dumps(search.get('sources') or [], ensure_ascii=False)}\n\n"
            + (
                f"Cuentas de referencia:\n{search['references']}\n\n"
                if search.get("references")
                else "No hay referentes analizados: recomienda solo a partir de la investigación del nicho.\n\n"
            )
            + f"Estrategia actual de la cuenta: {json.dumps(strategy, ensure_ascii=False)}\n\n"
            f"Lo que ya funciona en la cuenta: {json.dumps([l.get('title') for l in lessons], ensure_ascii=False)}\n\n"
            f"Recomendaciones aprobadas: {json.dumps(approved, ensure_ascii=False)}\n\n"
            f"Recomendaciones pendientes de revisar: {json.dumps(pending, ensure_ascii=False)}\n\n"
            f"Indicaciones del usuario: {ctx.custom_instructions or 'ninguna'}\n\n"
            "Para cada una: category (horarios | formatos | estilo | temas | descripciones); fit frente a "
            "los datos de la cuenta (encaja | neutral | choca) y fit_reason en una frase; action: "
            '{"type": "context", "workshops": [talleres afectados]} si es una indicación para generar, '
            '{"type": "strategy", "patch": {UN campo: best_times | content_type_mix | content_pillars, con el '
            'valor completo nuevo}} si cambia la estrategia (best_times: lista de horas "HH:MM"; '
            'content_type_mix: publicaciones por semana de cada formato en enteros, p. ej. {"post": 1, '
            '"reel": 3, "carousel": 2, "story": 0}, solo esas claves y como mucho 7 por formato, nunca '
            "porcentajes ni fracciones; content_pillars: lista "
            'de textos), o {"type": "idea"} si es un tema para un post. '
            'Si toca una aprobada: relation "sustituye" si la contradice o perjudica, "suma" si ambas '
            "aportan, con su id en related_insight_id. sources: las de la investigación que la respaldan.\n"
            'Responde SOLO con JSON: {"recommendations": [{"title": "...", "summary": "por qué, en una '
            'frase", "category": "...", "fit": "...", "fit_reason": "...", "action": {...}, "relation": null, '
            '"related_insight_id": null, "sources": [{"title": "...", "url": "https://..."}]}]}'
        )
        try:
            raw = await clean_and_parse_json(await generate_gemini_content(prompt, json_mode=True))
        except ValueError as e:
            raise WorkshopStepError(
                "La síntesis del Radar devolvió una respuesta ilegible.", code="unreadable"
            ) from e
        recommendations = _clean_recommendations(raw, [str(r["id"]) for r in approved])
        # Quedan pendientes en la bandeja desde ya: el destino automático no aplica nada
        created = await asyncio.to_thread(
            save_pending,
            ctx.account_id,
            recommendations,
            ctx.session_id,
            db=get_supabase_admin_client(),
        )
        from services.telegram_review import MAX_RECOMMENDATION_CARDS, notify_review

        for rec in (created if isinstance(created, list) else [])[:MAX_RECOMMENDATION_CARDS]:
            try:
                await notify_review(
                    ctx.account_id, "radar", {"recommendation_id": rec["id"], "title": rec["title"]}
                )
            except Exception:
                logger.warning("telegram radar notification failed", exc_info=True)
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="radar_synthesis",
            tool_args={"directives": [r["title"] for r in recommendations]},
            rationale=f"{len(recommendations)} recomendaciones para revisar, de la investigación del nicho"
            + (" y los referentes." if search.get("references") else "."),
            confidence_source="none",
            context=[
                profile_block(
                    f"Estrategia actual de la cuenta: {json.dumps(strategy, ensure_ascii=False)}",
                    "Estrategia que usa el Radar",
                ),
                *lesson_blocks(lessons),
                material_block("Investigación del nicho", f"{search.get('brief') or 'sin datos'}"),
            ],
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={"directives": recommendations},
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def auto_dispatch(self, ctx: WorkshopContext) -> Optional[str]:
        """Destino automático: las recomendaciones ya esperan en la bandeja del Radar
        (se guardaron en la síntesis) y solo influyen cuando el usuario las aprueba."""
        return "dispatched"
