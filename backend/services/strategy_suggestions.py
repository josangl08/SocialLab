"""Aceptar / descartar sugerencias de Hermes y revertir ajustes automáticos (AD-11, AD-12, AD-20).

Lo usan la app (`routes/agent_routes.py`) y Telegram (`services/telegram_review.py`). Las
escrituras están condicionadas al estado de la decisión: si otro canal la resolvió antes,
se lanza `SuggestionConflict` y no se escribe nada.
"""

from datetime import datetime, timezone
from typing import Any, Dict

# Columna de configuración que escribe cada tipo de sugerencia y la clave de `tool_args`
# que guarda el valor sugerido
SUGGESTION_APPLY = {
    "suggest_schedule_change": ("best_times", "suggested_best_times"),
    "suggest_mix_change": ("content_type_mix", "suggested_content_type_mix"),
    "suggest_pillars_change": ("content_pillars", "suggested_content_pillars"),
}


class SuggestionConflict(Exception):
    """La decisión ya no está en el estado esperado (409)."""


class SuggestionInvalid(Exception):
    """La sugerencia no se puede aplicar (422)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _claim(
    db: Any, decision_id: int, expected: str, changes: Dict[str, Any], conflict: str
) -> None:
    res = (
        db.table("agent_decisions")
        .update(changes)
        .eq("id", decision_id)
        .eq("status", expected)
        .execute()
    )
    if not res.data:
        raise SuggestionConflict(conflict)


def _release(db: Any, decision_id: int, claimed: str, changes: Dict[str, Any]) -> None:
    """Devuelve la decisión a su estado anterior si falló la escritura de la configuración,
    para poder reintentar; condicionado a que nadie la haya movido entretanto."""
    db.table("agent_decisions").update(changes).eq("id", decision_id).eq(
        "status", claimed
    ).execute()


def accept(db: Any, decision: Dict[str, Any]) -> Dict[str, Any]:
    """Escribe el valor sugerido en la configuración y marca la decisión `accepted`."""
    if decision.get("status") != "suggested":
        raise SuggestionConflict("Esta decisión no es una sugerencia pendiente")
    apply = SUGGESTION_APPLY.get(decision.get("decision_type"))
    if apply is None:
        raise SuggestionInvalid("Este tipo de sugerencia no se puede aplicar automáticamente")
    config_column, args_key = apply
    suggested_value = (decision.get("tool_args") or {}).get(args_key)
    if not suggested_value:
        raise SuggestionInvalid("La sugerencia no incluye un valor aplicable")

    _claim(
        db,
        decision["id"],
        "suggested",
        {"status": "accepted", "accepted_at": _now()},
        "Esta decisión no es una sugerencia pendiente",
    )
    try:
        db.table("instagram_accounts").update({config_column: suggested_value}).eq(
            "id", decision["account_id"]
        ).execute()
    except Exception:
        _release(db, decision["id"], "accepted", {"status": "suggested", "accepted_at": None})
        raise
    return {"accepted": True, "config_column": config_column, "applied_value": suggested_value}


def dismiss(db: Any, decision: Dict[str, Any]) -> Dict[str, Any]:
    """Descarta una sugerencia pendiente sin tocar la configuración."""
    if decision.get("status") != "suggested":
        raise SuggestionConflict("Esta decisión no es una sugerencia pendiente")
    _claim(
        db,
        decision["id"],
        "suggested",
        {"status": "dismissed", "dismissed_at": _now()},
        "Esta decisión no es una sugerencia pendiente",
    )
    return {"dismissed": True}


def revert(db: Any, decision: Dict[str, Any]) -> Dict[str, Any]:
    """Restaura `previous_value` de un ajuste `auto_applied` y lo marca `overridden`. No pisa
    una configuración que el usuario cambió después del ajuste."""
    if decision.get("status") != "auto_applied":
        raise SuggestionConflict("Esta decisión no es un ajuste automático")
    apply = SUGGESTION_APPLY.get(decision.get("decision_type"))
    previous_value = decision.get("previous_value") or {}
    if apply is None or apply[0] not in previous_value:
        raise SuggestionConflict("Este ajuste no guarda el valor previo")
    config_column, args_key = apply

    acc_res = (
        db.table("instagram_accounts")
        .select(config_column)
        .eq("id", decision["account_id"])
        .execute()
    )
    current = (acc_res.data[0] if acc_res.data else {}).get(config_column)
    if current != (decision.get("tool_args") or {}).get(args_key):
        raise SuggestionConflict(
            "La configuración cambió después del ajuste automático; revísala a mano"
        )

    _claim(
        db,
        decision["id"],
        "auto_applied",
        {"status": "overridden", "overridden_at": _now()},
        "Esta decisión no es un ajuste automático",
    )
    restored_value = previous_value[config_column]
    try:
        db.table("instagram_accounts").update({config_column: restored_value}).eq(
            "id", decision["account_id"]
        ).execute()
    except Exception:
        _release(
            db, decision["id"], "overridden", {"status": "auto_applied", "overridden_at": None}
        )
        raise
    return {"reverted": True, "restored_value": restored_value}
