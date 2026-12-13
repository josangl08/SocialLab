"""
Bandeja de recomendaciones del Radar (AD-18): filas `algorithm_directive` de
`account_performance_insights` que nacen `pending` y solo influyen al aprobarlas.

pending → approved (aprobar) | discarded (descartar o 14 días sin revisar)
approved → discarded (retirar) | superseded (otra aprobada la sustituye)
Cada transición es un update condicionado al estado esperado: si ya cambió, 409.
"""

import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from database.supabase_client import get_supabase_admin_client
from models.schemas import WorkshopType
from services.hermes.memory import record_agent_decision
from services.hermes.workshops.workshop_service import (
    WorkshopConflict,
    WorkshopInvalid,
    WorkshopNotFound,
)

logger = logging.getLogger(__name__)

PENDING_TTL = timedelta(days=14)
CATEGORIES = ("horarios", "formatos", "estilo", "temas", "descripciones")
FITS = ("encaja", "neutral", "choca")
ACTION_TYPES = ("context", "strategy", "idea")
RELATIONS = ("sustituye", "suma")
# Campo de estrategia → (decision_type, clave en tool_args) que entiende revert-auto-tuning
STRATEGY_FIELDS = {
    "best_times": ("suggest_schedule_change", "suggested_best_times"),
    "content_type_mix": ("suggest_mix_change", "suggested_content_type_mix"),
    "content_pillars": ("suggest_pillars_change", "suggested_content_pillars"),
}
DIRECTIVE = "algorithm_directive"
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MIX_KEYS = ("post", "reel", "carousel", "story")
MAX_PER_WEEK = 7  # el mismo tope por formato que el editor de Estrategia


def recommendation_key(title: str) -> str:
    """Clave estable por título: la misma recomendación con el mismo título no se repite."""
    normalized = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("utf-8")
    return re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")[:80]


def _valid_strategy_value(field: str, value: Any) -> bool:
    """Valor en el formato con que la cuenta lo usa: publicaciones por semana enteras
    (`prompts.py` ignora el resto y dejaría vacíos el objetivo y el mix) de los formatos
    de la cuenta y hasta el tope semanal (porcentajes como enteros lo superan), horas
    `HH:MM` y pilares como textos."""
    if field == "content_type_mix":
        return (
            isinstance(value, dict)
            and any(value.values())
            and set(value) <= set(MIX_KEYS)
            and all(
                isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_PER_WEEK
                for v in value.values()
            )
        )
    if field == "best_times":
        return (
            isinstance(value, list)
            and bool(value)
            and all(isinstance(t, str) and HHMM.match(t) for t in value)
        )
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(p, str) and p.strip() for p in value)
    )


def clean_action(raw: Any) -> Dict[str, Any]:
    """Acción válida: una de estrategia sin un único campo permitido con un valor válido pasa a `context`."""
    raw = raw if isinstance(raw, dict) else {}
    action_type = raw.get("type") if raw.get("type") in ACTION_TYPES else "context"
    action: Dict[str, Any] = {"type": action_type}
    valid_workshops = {t.value for t in WorkshopType}
    workshops = [w for w in raw.get("workshops") or [] if w in valid_workshops]
    if workshops and action_type == "context":
        action["workshops"] = workshops
    if action_type == "strategy":
        patch = raw.get("patch") if isinstance(raw.get("patch"), dict) else {}
        field, value = next(iter(patch.items()), (None, None))
        if len(patch) == 1 and field in STRATEGY_FIELDS and _valid_strategy_value(field, value):
            action["patch"] = patch
        else:
            action = {"type": "context"}
    return action


def save_pending(
    account_id: int,
    recommendations: List[Dict[str, Any]],
    session_id: Optional[str] = None,
    source: Optional[str] = None,
    confidence: float = 0.7,
    db: Any = None,
) -> List[Dict[str, Any]]:
    """Guarda como `pending` las recomendaciones cuya clave no exista ya en ningún
    estado: una pendiente o aprobada no se repite y una descartada no vuelve.
    Devuelve las filas creadas."""
    supabase = db or get_supabase_admin_client()
    by_key: Dict[str, Dict[str, Any]] = {}
    for rec in recommendations:
        by_key.setdefault(recommendation_key(rec["title"]), rec)
    if not by_key:
        return []
    existing = (
        supabase.table("account_performance_insights")
        .select("insight_key")
        .eq("account_id", account_id)
        .eq("insight_type", DIRECTIVE)
        .in_("insight_key", list(by_key))
        .execute()
    )
    taken = {r["insight_key"] for r in existing.data or []}
    now = datetime.now(timezone.utc)
    created = []
    for key, rec in by_key.items():
        if key in taken:
            continue
        metrics: Dict[str, Any] = {"sources": rec.get("sources") or []}
        if session_id:
            metrics["session_id"] = session_id
        if source:
            metrics["source"] = source
        res = (
            supabase.table("account_performance_insights")
            .insert(
                {
                    "account_id": account_id,
                    "insight_type": DIRECTIVE,
                    "insight_key": key,
                    "title": rec["title"],
                    "summary": rec.get("summary") or "",
                    "metrics_payload": metrics,
                    "confidence_score": confidence,
                    "generated_at": now.isoformat(),
                    "expires_at": (now + PENDING_TTL).isoformat(),
                    "status": "pending",
                    "category": rec["category"],
                    "fit": rec["fit"],
                    "fit_reason": rec["fit_reason"],
                    "action": rec["action"],
                    "relation": rec.get("relation"),
                    "related_insight_id": rec.get("related_insight_id"),
                }
            )
            .execute()
        )
        created.extend(res.data or [])
    return created


def is_safe_source_url(url: Any) -> bool:
    """True solo para direcciones http(s) con host no vacío."""
    if not isinstance(url, str):
        return False
    text = url.strip()
    if not text:
        return False
    parsed = urlparse(text)
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


def _with_tray_fields(row: Dict[str, Any], titles: Dict[Any, str]) -> Dict[str, Any]:
    metrics = row.get("metrics_payload") or {}
    return {
        **row,
        "sources": [
            s
            for s in metrics.get("sources") or []
            if isinstance(s, dict) and is_safe_source_url(s.get("url"))
        ],
        "related_title": titles.get(row.get("related_insight_id")),
        "decision_id": metrics.get("decision_id"),
    }


def list_recommendations(account_id: int, statuses: List[str]) -> List[Dict[str, Any]]:
    """Recomendaciones de la cuenta en esos estados, las más recientes primero, con
    `sources`, `related_title` ("Sustituye a …") y `decision_id` (para Revertir)."""
    supabase = get_supabase_admin_client()
    res = (
        supabase.table("account_performance_insights")
        .select("*")
        .eq("account_id", account_id)
        .eq("insight_type", DIRECTIVE)
        .in_("status", statuses)
        .execute()
    )
    rows = sorted(res.data or [], key=lambda r: str(r.get("generated_at") or ""), reverse=True)
    related_ids = list(
        {r["related_insight_id"] for r in rows if r.get("related_insight_id") is not None}
    )
    titles: Dict[Any, str] = {}
    if related_ids:
        rel = (
            supabase.table("account_performance_insights")
            .select("id, title")
            .in_("id", related_ids)
            .execute()
        )
        titles = {r["id"]: r["title"] for r in rel.data or []}
    return [_with_tray_fields(r, titles) for r in rows]


def get_recommendation(recommendation_id: int) -> Dict[str, Any]:
    res = (
        get_supabase_admin_client()
        .table("account_performance_insights")
        .select("*")
        .eq("id", recommendation_id)
        .eq("insight_type", DIRECTIVE)
        .execute()
    )
    if not res.data:
        raise WorkshopNotFound()
    return res.data[0]


def _transition(
    rec: Dict[str, Any], expected: str, changes: Dict[str, Any], conflict: str
) -> Dict[str, Any]:
    res = (
        get_supabase_admin_client()
        .table("account_performance_insights")
        .update(changes)
        .eq("id", rec["id"])
        .eq("status", expected)
        .execute()
    )
    if not res.data:
        raise WorkshopConflict(conflict)
    return {**rec, **changes}


def _apply_strategy(rec: Dict[str, Any]) -> int:
    """Aplica el patch en la cuenta como decisión `auto_applied` con `previous_value`
    (fábrica Radar), registrada antes de escribir para que `revert-auto-tuning` la
    deshaga. Devuelve el id de la decisión."""
    supabase = get_supabase_admin_client()
    column, value = next(iter(rec["action"]["patch"].items()))
    decision_type, args_key = STRATEGY_FIELDS[column]
    acc = supabase.table("instagram_accounts").select(column).eq("id", rec["account_id"]).execute()
    previous = (acc.data[0] if acc.data else {}).get(column)
    if column == "content_type_mix" and isinstance(previous, dict) and isinstance(value, dict):
        value = {**previous, **value}
    decision = record_agent_decision(
        account_id=rec["account_id"],
        session_id=None,
        decision_type=decision_type,
        status="auto_applied",
        confidence_score=float(rec.get("confidence_score") or 0.7),
        rationale=f"Recomendación del Radar aprobada: {rec['title']}.",
        tool_args={
            "source": "radar_recommendations",
            "recommendation_id": rec["id"],
            args_key: value,
        },
        previous_value={column: previous},
    )
    if not decision.get("id"):
        raise WorkshopConflict("No se pudo registrar el cambio de estrategia; reintenta")
    try:
        supabase.table("instagram_accounts").update({column: value}).eq(
            "id", rec["account_id"]
        ).execute()
    except Exception:
        # Sin cambio aplicado no hay nada que revertir
        supabase.table("agent_decisions").update({"status": "overridden"}).eq(
            "id", decision["id"]
        ).execute()
        raise
    return decision["id"]


def approve(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Aprueba una pendiente según su acción; si `sustituye` a otra aprobada, esa pasa
    a `superseded` (su cambio de estrategia no se revierte: el nuevo lo pisa)."""
    raw = rec.get("action") if isinstance(rec.get("action"), dict) else {}
    action = clean_action(raw)
    # Una de estrategia que no trae ningún patch no promete nada aplicable; con un patch
    # inválido, `clean_action` ya la rebajó a `context` y se aprueba como tal
    if raw.get("type") == "strategy" and not raw.get("patch"):
        raise WorkshopInvalid("Esta recomendación no trae un cambio de estrategia aplicable")
    approved = _transition(
        rec,
        "pending",
        {"status": "approved", "expires_at": None},
        "Esta recomendación ya no está pendiente",
    )
    if action["type"] == "strategy":
        try:
            decision_id = _apply_strategy({**approved, "action": action})
        except Exception:
            get_supabase_admin_client().table("account_performance_insights").update(
                {"status": "pending", "expires_at": rec.get("expires_at")}
            ).eq("id", rec["id"]).execute()
            raise
        metrics = {**(rec.get("metrics_payload") or {}), "decision_id": decision_id}
        get_supabase_admin_client().table("account_performance_insights").update(
            {"metrics_payload": metrics}
        ).eq("id", rec["id"]).execute()
        approved["metrics_payload"] = metrics
    if rec.get("relation") == "sustituye" and rec.get("related_insight_id") is not None:
        get_supabase_admin_client().table("account_performance_insights").update(
            {"status": "superseded"}
        ).eq("id", rec["related_insight_id"]).eq("account_id", rec["account_id"]).eq(
            "status", "approved"
        ).execute()
    return _with_tray_fields(approved, {})


def discard(rec: Dict[str, Any]) -> Dict[str, Any]:
    return _with_tray_fields(
        _transition(
            rec, "pending", {"status": "discarded"}, "Esta recomendación ya no está pendiente"
        ),
        {},
    )


def withdraw(rec: Dict[str, Any]) -> Dict[str, Any]:
    return _with_tray_fields(
        _transition(
            rec, "approved", {"status": "discarded"}, "Esta recomendación no está aprobada"
        ),
        {},
    )


def expire_pending_recommendations(now: Optional[datetime] = None, db: Any = None) -> int:
    """Job diario: las pendientes con 14 días sin revisar pasan a `discarded` (no se
    borran, para no volver a proponerlas). Idempotente."""
    now = now or datetime.now(timezone.utc)
    res = (
        (db or get_supabase_admin_client())
        .table("account_performance_insights")
        .update({"status": "discarded"})
        .eq("insight_type", DIRECTIVE)
        .eq("status", "pending")
        .lte("expires_at", now.isoformat())
        .execute()
    )
    return len(res.data or [])
