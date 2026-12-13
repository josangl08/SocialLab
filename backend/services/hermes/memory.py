import logging
import re
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
from uuid import UUID, uuid4
from database.supabase_client import get_supabase_admin_client
from services.gemini_service import (
    summarize_corrections as _summarize_corrections_llm,
    get_gemini_client,
    DECISION_GEMINI_MODELS,
)
from services.hermes.decision_context import (
    ContextBlock,
    declared_influences,
    declared_rules,
    store_blocks,
)
from utils.timezones import utc_now_naive
from services.analytics.performance_insights import list_active_insights

logger = logging.getLogger(__name__)

_RULE_TYPES = {"tone", "frequency", "format", "topic", "brand_safety", "other"}


def load_session_history(account_id: int, session_id: UUID) -> List[Dict[str, Any]]:
    """Carga los turnos previos de una sesión de agente desde agent_memory."""
    supabase = get_supabase_admin_client()
    response = (
        supabase.table("agent_memory")
        .select("*")
        .eq("account_id", account_id)
        .eq("session_id", str(session_id))
        .order("id", desc=False)
        .execute()
    )
    return response.data or []


def append_turn(
    account_id: int,
    session_id: UUID,
    role: str,
    content: Optional[Any] = None,
    tool_name: Optional[str] = None,
    tool_args: Optional[Dict[str, Any]] = None,
    tool_result: Optional[Any] = None,
) -> Dict[str, Any]:
    """Guarda un turno en la base de datos agent_memory."""
    supabase = get_supabase_admin_client()
    turn_data = {
        "account_id": account_id,
        "session_id": str(session_id),
        "role": role,
        "content": content,
        "tool_name": tool_name,
        "tool_args": tool_args,
        "tool_result": tool_result,
    }
    response = supabase.table("agent_memory").insert(turn_data).execute()
    if response.data and len(response.data) > 0:
        return response.data[0]
    return {}


def append_correction(
    account_id: int,
    edit_type: str,
    user_message: str,
    resolution: str,
    workshop_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Guarda una corrección resuelta de run_edit_session como una fila de memoria de
    largo plazo — a diferencia de append_turn, esto no forma parte del historial de
    una sesión de edición concreta, es la señal que summarize_recent_corrections lee
    para construir el resumen inyectado en futuras sesiones semanales.

    Con `workshop_type`, la regla que se aprenda solo aplica a ese taller (AD-5)."""
    content = {
        "edit_type": edit_type,
        "user_message": user_message,
        "resolution": resolution,
    }
    if workshop_type is not None:
        content["workshop_type"] = workshop_type
    correction_row = append_turn(
        account_id=account_id,
        session_id=uuid4(),
        role="correction",
        content=content,
    )
    try:
        rule = extract_rule_from_correction(account_id, correction_row, workshop_type=workshop_type)
        if rule and rule.get("conflicts_with"):
            correction_row = {**correction_row, "conflict": rule}
    except Exception:
        logger.warning(
            "extract_rule_from_correction call failed for account_id=%s", account_id, exc_info=True
        )
    return correction_row


def get_correction_count_since(account_id: int, since: Optional[datetime]) -> int:
    """Cuenta correcciones nuevas desde la última vez que se recalculó el resumen —
    chequeo barato para evitar gastar una llamada a Gemini cuando no hay nada nuevo."""
    supabase = get_supabase_admin_client()
    query = (
        supabase.table("agent_memory")
        .select("id", count="exact")
        .eq("account_id", account_id)
        .eq("role", "correction")
    )
    if since is not None:
        query = query.gt("created_at", since.isoformat())
    response = query.execute()
    return response.count if isinstance(response.count, int) else 0


async def summarize_recent_corrections(account_id: int, limit: int = 20) -> Optional[str]:
    """Condensa las últimas correcciones del usuario en 2-4 frases vía Gemini. Devuelve
    None si no hay ninguna corrección todavía, para que el caller pueda saltarse el
    resumen sin gastar una llamada."""
    supabase = get_supabase_admin_client()
    response = (
        supabase.table("agent_memory")
        .select("*")
        .eq("account_id", account_id)
        .eq("role", "correction")
        .order("id", desc=True)
        .limit(limit)
        .execute()
    )
    rows = list(reversed(response.data or []))
    if not rows:
        return None
    return await _summarize_corrections_llm(rows)


def get_active_brand_rules(
    account_id: int, workshop_type: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Reglas de marca activas de una cuenta: las globales (workshop_type NULL) más,
    si se indica, las de ese taller. Nunca las de otro taller (AD-5)."""
    supabase = get_supabase_admin_client()
    response = (
        supabase.table("account_brand_rules")
        .select("*")
        .eq("account_id", account_id)
        .eq("is_active", True)
        .execute()
    )
    return [r for r in (response.data or []) if r.get("workshop_type") in (None, workshop_type)]


def get_active_performance_insights(
    account_id: int, limit: Optional[int] = 4
) -> List[Dict[str, Any]]:
    """Lecciones de rendimiento vigentes de mayor confianza (AD-12), sin las
    directivas de Radar. `limit=None` → todas. Best-effort: un fallo devuelve [] y
    el prompt sigue."""
    try:
        rows = list_active_insights(account_id)
    except Exception:
        logger.warning(
            "get_active_performance_insights failed for account_id=%s", account_id, exc_info=True
        )
        return []
    return [r for r in rows if r.get("insight_type") != "algorithm_directive"][:limit]


def get_active_algorithm_directives(
    account_id: int, limit: Optional[int] = None, workshop_type: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Recomendaciones del Radar aprobadas (AD-18), las más recientes primero: las
    pendientes, descartadas o sustituidas no influyen. Con `workshop_type`, solo las que
    afectan a ese taller (sin `action.workshops` = a todos). Best-effort: un fallo devuelve []."""
    try:
        res = (
            get_supabase_admin_client()
            .table("account_performance_insights")
            .select("*")
            .eq("account_id", account_id)
            .eq("insight_type", "algorithm_directive")
            .eq("status", "approved")
            .execute()
        )
    except Exception:
        logger.warning(
            "get_active_algorithm_directives failed for account_id=%s", account_id, exc_info=True
        )
        return []
    rows = sorted(res.data or [], key=lambda r: str(r.get("generated_at") or ""), reverse=True)
    if workshop_type:
        rows = [
            r
            for r in rows
            if workshop_type in ((r.get("action") or {}).get("workshops") or [workshop_type])
        ]
    return rows[:limit]


def _decision_influences(
    account_id: int, workshop_type: Optional[str] = None
) -> Dict[str, List[Dict[str, Any]]]:
    """Lecciones (las 4 de mayor confianza) y recomendaciones aprobadas del Radar: lo
    mismo que reciben los prompts. Best-effort: un fallo no deja influencias."""
    lessons = get_active_performance_insights(account_id)
    directives = get_active_algorithm_directives(account_id, workshop_type=workshop_type)
    influences = {
        "lessons": [{"id": r.get("id"), "title": r.get("title")} for r in lessons],
        "directives": [{"id": r.get("id"), "title": r.get("title")} for r in directives],
    }
    return {k: v for k, v in influences.items() if v}


def _humanize_rule_type(rule_type: str) -> str:
    return rule_type.replace("_", " ").title()


def _generate_decision_rationale(
    decision_type: str,
    tool_args: Optional[Dict[str, Any]],
    active_rules: List[Dict[str, Any]],
) -> Tuple[float, str]:
    """Pide a Gemini un confidence_score (0-1) y un rationale de una frase para una
    decisión de Hermes. Best-effort: cualquier fallo o respuesta no parseable cae a
    (0.5, rationale genérico) — nunca debe bloquear el registro de la decisión."""
    try:
        rules_text = (
            "; ".join(r["rule_text"] for r in active_rules if r.get("rule_text")) or "ninguna"
        )
        prompt = (
            f"Un agente de IA (Hermes) acaba de ejecutar la acción '{decision_type}' con "
            f"estos argumentos: {tool_args or {}}. Reglas de marca activas de la cuenta en "
            f"ese momento: {rules_text}.\n\n"
            "Responde EXACTAMENTE en este formato de dos líneas:\n"
            "CONFIDENCE: <número entre 0 y 1>\n"
            "RATIONALE: <una frase en español explicando por qué esta decisión encaja con "
            "el perfil y las reglas de la cuenta>"
        )
        client = get_gemini_client()
        response = client.models.generate_content(model=DECISION_GEMINI_MODELS[0], contents=prompt)
        text = (response.text or "").strip()

        confidence_match = re.search(r"CONFIDENCE:\s*([0-9]*\.?[0-9]+)", text)
        rationale_match = re.search(r"RATIONALE:\s*(.+)", text, re.DOTALL)
        confidence = (
            max(0.0, min(1.0, float(confidence_match.group(1)))) if confidence_match else 0.5
        )
        rationale = (
            rationale_match.group(1).strip()
            if rationale_match
            else (text or "Decisión registrada sin rationale detallado.")
        )
        return confidence, rationale
    except Exception:
        return (
            0.5,
            f"Decisión '{decision_type}' registrada automáticamente (rationale no disponible).",
        )


def record_agent_decision(
    account_id: int,
    session_id: Optional[UUID],
    decision_type: str,
    tool_args: Optional[Dict[str, Any]] = None,
    tool_result: Optional[Any] = None,
    related_post_id: Optional[int] = None,
    related_proposal_id: Optional[str] = None,
    campaign_id: Optional[str] = None,
    status: str = "active",
    rationale: Optional[str] = None,
    confidence_score: Optional[float] = None,
    substep_id: Optional[int] = None,
    previous_value: Optional[Dict[str, Any]] = None,
    workshop_type: Optional[str] = None,
    context: Optional[List[ContextBlock]] = None,
    confidence_source: Optional[str] = None,
    thumbnail_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Registra una decisión tomada por el agente Hermes con su confidence_score y
    rationale (best-effort vía Gemini). Nunca propaga una excepción — un fallo aquí
    no debe abortar la sesión de Hermes que originó la decisión (design.md).

    `campaign_id` enlaza la decisión a la campaña mensual consultada en la sesión.
    Para decisiones `status="suggested"` (sugerencias de horario/mix), el caller pasa
    su propio `rationale`/`confidence_score` y se salta la llamada a Gemini.
    `substep_id` enlaza la decisión al subpaso de taller que la tomó y
    `previous_value` guarda la config previa de un ajuste `auto_applied` (AD-12).
    `workshop_type` suma las reglas de ese taller a las globales (AD-5). Las
    decisiones `active` (las que generan contenido) guardan en `tool_args.influences`
    las lecciones y directivas vigentes que influyeron (ids + títulos).

    `context` (bloque K) es lo que el paso envió realmente al agente: se guarda en
    `context_refs` y las reglas e influencias salen solo de lo declarado (lista vacía = el
    paso no recibió ninguna). Con `context=None` (llamadores antiguos) se guardan las reglas
    y lecciones vigentes y `context_refs` queda NULL. `confidence_source` es `measured`
    (panel), `model` (la pone el modelo) o `none` (no hay medida: sin Gemini y confianza NULL)."""
    try:
        active_rules: List[Dict[str, Any]] = []
        if context is None:
            active_rules = get_active_brand_rules(account_id, workshop_type)
            applied_rule_ids = [r["id"] for r in active_rules if r.get("id") is not None]
            # Dedupe labels: two active rules of the same rule_type (a conflict pair)
            # would otherwise repeat the label and render as duplicate chips in the UI.
            # applied_rule_ids keeps both so the conflict detail is still available.
            applied_rule_labels = list(
                dict.fromkeys(
                    _humanize_rule_type(r["rule_type"]) for r in active_rules if r.get("rule_type")
                )
            )
        else:
            applied_rule_ids, applied_rule_labels = declared_rules(context)

        if confidence_source != "none" and rationale is None and confidence_score is None:
            confidence_score, rationale = _generate_decision_rationale(
                decision_type, tool_args, active_rules
            )
            confidence_source = confidence_source or "model"

        if status == "active":
            influences = (
                _decision_influences(account_id, workshop_type)
                if context is None
                else declared_influences(context)
            )
            if influences:
                tool_args = {**(tool_args or {}), "influences": influences}

        decision_data = {
            "account_id": account_id,
            "session_id": str(session_id) if session_id else None,
            "decision_type": decision_type,
            "related_post_id": related_post_id,
            "related_proposal_id": related_proposal_id,
            "campaign_id": campaign_id,
            "status": status,
            "applied_rule_ids": applied_rule_ids,
            "applied_rule_labels": applied_rule_labels,
            "confidence_score": confidence_score
            if confidence_score is not None
            else (None if confidence_source == "none" else 0.5),
            "rationale": rationale,
            "tool_args": tool_args,
            "tool_result": tool_result if isinstance(tool_result, dict) else None,
        }
        if substep_id is not None:
            decision_data["substep_id"] = substep_id
        if previous_value is not None:
            decision_data["previous_value"] = previous_value
        if confidence_source is not None:
            decision_data["confidence_source"] = confidence_source
        if thumbnail_path is not None:
            decision_data["thumbnail_path"] = thumbnail_path
        supabase = get_supabase_admin_client()
        if context is not None:
            try:
                decision_data["context_refs"] = store_blocks(supabase, account_id, context)
            except Exception:
                # Sin bloques la decisión se registra igual, como "contexto no registrado"
                logger.warning("store_blocks failed for account_id=%s", account_id, exc_info=True)
        response = supabase.table("agent_decisions").insert(decision_data).execute()
        return response.data[0] if response.data else {}
    except Exception:
        logger.warning("record_agent_decision failed for account_id=%s", account_id, exc_info=True)
        return {}


def _classify_correction(
    user_message: str,
    resolution: str,
    existing_rules: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, str]]:
    """Llama a Gemini para clasificar una corrección en rule_type + rule_text +
    relation, o None si no expresa una preferencia de marca reutilizable (p. ej. un
    ajuste puntual de horario). `relation` (new | reinforce | conflict) describe la
    corrección respecto a las reglas activas del MISMO rule_type que se le pasan en
    `existing_rules`. Best-effort: cualquier fallo o respuesta no parseable cae a
    None."""
    try:
        existing_rules = existing_rules or []
        rules_block = (
            "\n".join(
                f"- [{r.get('rule_type')}] {r.get('rule_text')}"
                for r in existing_rules
                if r.get("rule_text")
            )
            or "ninguna"
        )
        prompt = (
            "Un usuario corrigió una decisión de un agente de contenido para Instagram. "
            f'Mensaje del usuario: "{user_message}". Resolución aplicada: "{resolution}".\n\n'
            f"Reglas de marca ya activas de esta cuenta:\n{rules_block}\n\n"
            "1) ¿Esta corrección expresa una preferencia de marca reutilizable (no un ajuste "
            "puntual de una sola vez, como cambiar la hora de un post concreto)? Si no lo es, "
            "responde exactamente: NONE\n"
            "2) Si sí lo es, responde EXACTAMENTE estas tres líneas:\n"
            "RULE_TYPE: <uno de tone|frequency|format|topic|brand_safety|other>\n"
            "RULE_TEXT: <una frase corta y accionable con la regla>\n"
            "RELATION: <new|reinforce|conflict>\n"
            "   - reinforce = dice lo mismo (más fuerte o específico) que una regla activa "
            "del MISMO rule_type.\n"
            "   - conflict = contradice una regla activa del MISMO rule_type.\n"
            "   - new = no hay regla activa de ese rule_type, o trata otro aspecto."
        )
        client = get_gemini_client()
        response = client.models.generate_content(model=DECISION_GEMINI_MODELS[0], contents=prompt)
        text = (response.text or "").strip()
        if text.upper().startswith("NONE"):
            return None

        type_match = re.search(r"RULE_TYPE:\s*(\w+)", text)
        text_match = re.search(r"RULE_TEXT:\s*(.+)", text)
        if not type_match or not text_match:
            return None

        rule_type = type_match.group(1).strip().lower()
        if rule_type not in _RULE_TYPES:
            return None
        rule_text = text_match.group(1).strip()

        relation_match = re.search(r"RELATION:\s*(new|reinforce|conflict)", text, re.IGNORECASE)
        relation = relation_match.group(1).lower() if relation_match else "new"
        # Sin una regla activa del mismo rule_type no hay nada que reforzar ni
        # contradecir — fuerza "new" pase lo que diga Gemini.
        if not any(r.get("rule_type") == rule_type for r in existing_rules):
            relation = "new"
        return {"rule_type": rule_type, "rule_text": rule_text, "relation": relation}
    except Exception:
        return None


def extract_rule_from_correction(
    account_id: int,
    correction_row: Dict[str, Any],
    workshop_type: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Clasifica una corrección del usuario en una regla de marca estructurada y la
    persiste en account_brand_rules, versionando en vez de mutar en sitio:
      - new       → INSERT como fila activa nueva.
      - reinforce → INSERT nueva versión (previous_version_id = regla reforzada); la
                    versión anterior pasa a is_active=false pero sigue consultable como
                    historial.
      - conflict  → INSERT nueva versión inactiva y `conflict_status='pending'`
                    (conflicts_with_id = regla contradicha): no llega a los prompts hasta
                    que el usuario la resuelva (`mind_service.resolve_rule_conflict`).
    Con `workshop_type` la regla nueva queda en ese taller (AD-5): se compara con las
    globales y las del taller, pero solo refuerza (y desactiva) reglas de su mismo
    ámbito — reforzar desde un taller nunca apaga una regla global.
    Nunca propaga una excepción: llamada desde append_correction, un fallo aquí no
    debe romper el registro de la corrección misma."""
    try:
        content = correction_row.get("content") or {}
        user_message = content.get("user_message", "")
        resolution = content.get("resolution", "")

        active_rules = get_active_brand_rules(account_id, workshop_type)
        classification = _classify_correction(user_message, resolution, existing_rules=active_rules)
        if classification is None:
            return None

        rule_type = classification["rule_type"]
        rule_text = classification["rule_text"]
        relation = classification.get("relation", "new")

        # Sin embeddings (fuera de alcance v1), "mismo rule_type" se trata como el mismo
        # concepto de marca; la fila más aplicada es el proxy de "la que Hermes más usa".
        same_type = [r for r in active_rules if r.get("rule_type") == rule_type]
        if relation == "reinforce":
            same_type = [r for r in same_type if r.get("workshop_type") == workshop_type]
        target = max(same_type, key=lambda r: r.get("times_applied", 0)) if same_type else None

        supabase = get_supabase_admin_client()
        base_insert = {
            "account_id": account_id,
            "rule_type": rule_type,
            "rule_text": rule_text,
            "source_correction_id": correction_row.get("id"),
        }
        if workshop_type is not None:
            base_insert["workshop_type"] = workshop_type

        if target is None or relation == "new":
            response = supabase.table("account_brand_rules").insert(base_insert).execute()
            return response.data[0] if response.data else None

        if relation == "conflict":
            insert_data = {
                **base_insert,
                "conflicts_with_id": target["id"],
                "conflict_status": "pending",
                "is_active": False,
                "confidence": float(target.get("confidence", 1.0)),
            }
            response = supabase.table("account_brand_rules").insert(insert_data).execute()
            new_rule = response.data[0] if response.data else insert_data
            return {
                **new_rule,
                "conflicts_with": {"id": target["id"], "rule_text": target.get("rule_text")},
            }

        # relation == "reinforce": nueva versión enlazada hacia atrás; la anterior se
        # desactiva pero no se borra. Misma aritmética que la vieja mutación en sitio.
        insert_data = {
            **base_insert,
            "previous_version_id": target["id"],
            "confidence": min(1.0, float(target.get("confidence", 1.0)) + 0.1),
            "times_applied": target.get("times_applied", 0) + 1,
        }
        response = supabase.table("account_brand_rules").insert(insert_data).execute()
        supabase.table("account_brand_rules").update(
            {"is_active": False, "updated_at": utc_now_naive().isoformat()}
        ).eq("id", target["id"]).execute()
        return response.data[0] if response.data else {**target, **insert_data}
    except Exception:
        logger.warning(
            "extract_rule_from_correction failed for account_id=%s", account_id, exc_info=True
        )
        return None
