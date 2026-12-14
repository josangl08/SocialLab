"""Normalización de `shot_list` semanal para campañas mensuales (AD-7)."""

import logging
import re
from datetime import date
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

SHOT_FORMATS = frozenset({"post", "carousel", "story", "reel"})
SHOT_CAPS: Dict[str, int] = {
    "commercial_campaign": 3,
    "personal_storyline": 1,
}
DEFAULT_SHOT_CAP = 3
MAX_BRIEF_LENGTH = 200


def week_of_month(d: date) -> int:
    """Semana de campaña (1..4) a la que pertenece el día; los días 29-31 caen en la 4."""
    return min((d.day - 1) // 7 + 1, 4)


def normalize_shot_list(
    raw: Any, strategy_mode: str = "commercial_campaign"
) -> Dict[str, List[Dict[str, str]]]:
    """Normaliza `shot_list` a claves `"1".."4"` con items `{"format", "brief"}` validados
    y acotados según `strategy_mode` (3 en comercial, 1 en narrativa personal).

    Idempotente: `normalize_shot_list(normalize_shot_list(x, m), m) == normalize_shot_list(x, m)`.
    """
    if not isinstance(raw, dict):
        if raw is not None:
            logger.warning(
                f"[MonthlyCampaign] shot_list no es dict, se descarta: {type(raw).__name__}"
            )
        return {}

    cap = SHOT_CAPS.get(strategy_mode, DEFAULT_SHOT_CAP)
    normalized: Dict[str, List[Dict[str, str]]] = {}

    for key, items in raw.items():
        numbers = re.findall(r"\d+", str(key))
        week = int(numbers[-1]) if numbers else 0
        if not 1 <= week <= 4:
            logger.warning(f"[MonthlyCampaign] shot_list key without a valid week dropped: {key!r}")
            continue

        if not isinstance(items, list):
            logger.warning(f"[MonthlyCampaign] shot_list week {week} items is not a list, dropped")
            continue

        valid_items: List[Dict[str, str]] = []
        for item in items:
            if not isinstance(item, dict):
                logger.warning(
                    f"[MonthlyCampaign] shot_list week {week} non-dict item dropped: {item!r}"
                )
                continue

            fmt = str(item.get("format") or "").strip().lower()
            if fmt not in SHOT_FORMATS:
                logger.warning(
                    f"[MonthlyCampaign] shot_list week {week} invalid format dropped: {fmt!r}"
                )
                continue

            brief = str(item.get("brief") or "").strip()
            if not brief:
                logger.warning(f"[MonthlyCampaign] shot_list week {week} empty brief dropped")
                continue

            if len(brief) > MAX_BRIEF_LENGTH:
                brief = brief[:MAX_BRIEF_LENGTH].rstrip()

            valid_items.append({"format": fmt, "brief": brief})

        week_key = str(week)
        combined = normalized.get(week_key, []) + valid_items
        capped = combined[:cap]
        if capped:
            normalized[week_key] = capped

    return normalized
