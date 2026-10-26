"""
Taller Radar & Tendencias (AD-13): búsqueda → síntesis, sin revisión.

Búsqueda con grounding (1 llamada, forzada) + referentes cacheados (sin Graph API);
síntesis en ≤ 5 directivas (1 llamada) que se guardan como insights
`algorithm_directive` con TTL de 14 días. Nunca toca los playbooks.
"""
import asyncio
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database.supabase_client import get_supabase_admin_client
from models.schemas import ReviewMode, WorkshopType
from services.gemini_service import clean_and_parse_json, generate_gemini_content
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
from services.reference_accounts import cached_reference_summary

MAX_DIRECTIVES = 5
DIRECTIVE_TTL = timedelta(days=14)
DIRECTIVE_CONFIDENCE = 0.7


def _directive_key(title: str) -> str:
    """Clave estable por título: la misma directiva otra semana renueva su caducidad."""
    normalized = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("utf-8")
    return re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")[:80]


def _clean_directives(raw: Any) -> List[Dict[str, Any]]:
    directives = []
    for item in (raw.get("directives") if isinstance(raw, dict) else None) or []:
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            continue
        directives.append({
            "title": str(item["title"]).strip()[:160],
            "summary": str(item.get("summary") or "").strip(),
            "sources": [str(u) for u in item.get("sources") or [] if u][:3],
        })
    return directives[:MAX_DIRECTIVES]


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
            raise WorkshopStepError("Completa el sector y el propósito de la cuenta para que el Radar sepa qué buscar")
        label = " ".join(
            str(ctx.account.get(k)).strip() for k in ("sector", "purpose", "target_audience")
            if ctx.account.get(k) and str(ctx.account.get(k)).strip()
        )
        research = await asyncio.to_thread(run_niche_research_skill, niche, label, True)
        if not research.get("regenerated"):
            raise WorkshopStepError("La búsqueda de tendencias no respondió; reintenta en unos minutos")
        insight, references = await asyncio.gather(
            asyncio.to_thread(get_niche_insight, niche),
            asyncio.to_thread(cached_reference_summary, ctx.account_id),
        )
        return StepResult(payload={
            "niche": niche,
            "brief": research.get("brief") or "",
            "sources": (insight or {}).get("sources") or [],
            "references": references or "",
        })

    async def step_synthesis(self, ctx: WorkshopContext) -> StepResult:
        search = ctx.payloads.get("search") or {}
        lessons = await asyncio.to_thread(get_active_performance_insights, ctx.account_id)
        prompt = (
            "Eres el Radar de Hermes, estratega de Instagram. Con la investigación de abajo, escribe "
            f"como máximo {MAX_DIRECTIVES} directivas breves y accionables (una frase imperativa cada "
            "una) sobre cambios del algoritmo, formatos al alza o estilos que esta cuenta debería "
            "aplicar las próximas dos semanas. Descarta lo genérico o lo que contradiga lo que ya "
            "funciona en la cuenta. Cita en sources las URLs de la investigación que lo respaldan.\n\n"
            f"Investigación del nicho:\n{search.get('brief') or 'sin datos'}\n\n"
            f"Fuentes: {json.dumps(search.get('sources') or [], ensure_ascii=False)}\n\n"
            f"Cuentas de referencia:\n{search.get('references') or 'sin datos'}\n\n"
            f"Lo que ya funciona en la cuenta: {json.dumps([l.get('title') for l in lessons], ensure_ascii=False)}\n\n"
            f"Indicaciones del usuario: {ctx.custom_instructions or 'ninguna'}\n\n"
            'Responde SOLO con JSON: {"directives": [{"title": "...", "summary": "por qué, en una '
            'frase", "sources": ["https://..."]}]}'
        )
        try:
            raw = await clean_and_parse_json(await generate_gemini_content(prompt, json_mode=True))
        except ValueError as e:
            raise WorkshopStepError("La síntesis del Radar devolvió una respuesta ilegible; reintenta") from e
        directives = _clean_directives(raw)
        decision = await asyncio.to_thread(
            record_agent_decision,
            account_id=ctx.account_id,
            session_id=None,
            decision_type="radar_synthesis",
            tool_args={"directives": [d["title"] for d in directives]},
            rationale=f"{len(directives)} directivas sintetizadas de la investigación del nicho y los referentes.",
            confidence_score=DIRECTIVE_CONFIDENCE,
            substep_id=ctx.substep_id,
            workshop_type=self.TYPE.value,
        )
        return StepResult(
            payload={"directives": directives},
            decision_ids=[decision["id"]] if decision.get("id") is not None else [],
        )

    async def auto_dispatch(self, ctx: WorkshopContext) -> Optional[str]:
        """Destino automático: las directivas pasan a influir en los demás talleres."""
        directives = (ctx.payloads.get("synthesis") or {}).get("directives") or []
        now = datetime.now(timezone.utc)

        def _save() -> None:
            supabase = get_supabase_admin_client()
            for directive in directives:
                supabase.table("account_performance_insights").upsert({
                    "account_id": ctx.account_id,
                    "insight_type": "algorithm_directive",
                    "insight_key": _directive_key(directive["title"]),
                    "title": directive["title"],
                    "summary": directive["summary"],
                    "metrics_payload": {"sources": directive["sources"], "session_id": ctx.session_id},
                    "confidence_score": DIRECTIVE_CONFIDENCE,
                    "generated_at": now.isoformat(),
                    "expires_at": (now + DIRECTIVE_TTL).isoformat(),
                }, on_conflict="account_id,insight_type,insight_key").execute()

        await asyncio.to_thread(_save)
        return "dispatched"
