"""
Tests desde spec ("Aprobar una recomendación", AD-18) con adversarial-tests:
- Un patch de content_type_mix con claves fuera de post/reel/carousel/story (p. ej. {"reels": 3, "carousels": 2})
  pasa a context; al aprobarlo no toca instagram_accounts ni crea decisión en agent_decisions.
- Un patch de content_type_mix con valores por encima del tope semanal (porcentajes como enteros:
  {reel: 50, post: 10, carousel: 40}) pasa a context; al aprobarlo no toca instagram_accounts ni crea decisión.
- Una mezcla válida con claves permitidas y volumen semanal razonable se conserva como strategy.
"""

from datetime import timedelta
from typing import Any, Dict

import pytest

from services.hermes.workshops.radar_recommendations import clean_action
from tests.test_radar_recommendations import NOW, client, db  # noqa: F401 (fixtures)


@pytest.mark.parametrize(
    "invalid_mix",
    [
        {"reels": 3, "carousels": 2},
        {"static": 2, "video": 1},
        {"reel": 2, "unknown_format": 1},
        {"posts": 3, "reel": 1},
        {"stories": 2, "reel": 1},
    ],
)
def test_strategy_patch_with_invalid_mix_keys_becomes_context(invalid_mix: Dict[str, Any]) -> None:
    action = {"type": "strategy", "patch": {"content_type_mix": invalid_mix}}
    assert clean_action(action) == {"type": "context"}


@pytest.mark.parametrize(
    "excessive_mix",
    [
        {"reel": 50, "post": 10, "carousel": 40},
        {"reel": 50},
        {"post": 25, "reel": 25},
        {"reel": 70, "carousel": 30},
    ],
)
def test_strategy_patch_exceeding_weekly_cap_becomes_context(excessive_mix: Dict[str, Any]) -> None:
    action = {"type": "strategy", "patch": {"content_type_mix": excessive_mix}}
    assert clean_action(action) == {"type": "context"}


@pytest.mark.parametrize(
    "valid_mix",
    [
        {"post": 1, "reel": 3, "carousel": 2, "story": 0},
        {"reel": 2, "post": 1},
        {"story": 1, "reel": 1},
    ],
)
def test_valid_mix_within_limits_and_allowed_keys_is_kept(valid_mix: Dict[str, Any]) -> None:
    action = {"type": "strategy", "patch": {"content_type_mix": valid_mix}}
    assert clean_action(action) == {"type": "strategy", "patch": {"content_type_mix": valid_mix}}


def test_approving_mix_with_invalid_keys_does_not_touch_account_nor_create_decision(
    client,  # noqa: F811
    db,  # noqa: F811
) -> None:
    original_mix = {"post": 2, "reel": 1, "carousel": 1, "story": 0}
    db.store["instagram_accounts"][0]["content_type_mix"] = original_mix
    db.store["account_performance_insights"].append(
        {
            "id": 91,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "mezcla-claves-invalidas",
            "title": "Mezcla con plurales",
            "status": "pending",
            "category": "formatos",
            "action": {
                "type": "strategy",
                "patch": {"content_type_mix": {"reels": 3, "carousels": 2}},
            },
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/91/approve")

    assert resp.status_code == 200
    assert db.store["instagram_accounts"][0]["content_type_mix"] == original_mix
    assert not [d for d in db.store["agent_decisions"] if d.get("account_id") == 1]


def test_approving_mix_exceeding_weekly_cap_does_not_touch_account_nor_create_decision(
    client,  # noqa: F811
    db,  # noqa: F811
) -> None:
    original_mix = {"post": 2, "reel": 1, "carousel": 1, "story": 0}
    db.store["instagram_accounts"][0]["content_type_mix"] = original_mix
    db.store["account_performance_insights"].append(
        {
            "id": 92,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "mezcla-porcentajes-enteros",
            "title": "Mezcla porcentajes como enteros",
            "status": "pending",
            "category": "formatos",
            "action": {
                "type": "strategy",
                "patch": {"content_type_mix": {"reel": 50, "post": 10, "carousel": 40}},
            },
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/92/approve")

    assert resp.status_code == 200
    assert db.store["instagram_accounts"][0]["content_type_mix"] == original_mix
    assert not [d for d in db.store["agent_decisions"] if d.get("account_id") == 1]


def test_approving_mix_with_mixed_valid_and_invalid_keys_does_not_touch_account(client, db) -> None:  # noqa: F811
    original_mix = {"post": 1, "reel": 2}
    db.store["instagram_accounts"][0]["content_type_mix"] = original_mix
    db.store["account_performance_insights"].append(
        {
            "id": 93,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "mezcla-clave-desconocida",
            "title": "Mezcla con formato desconocido",
            "status": "pending",
            "category": "formatos",
            "action": {
                "type": "strategy",
                "patch": {"content_type_mix": {"reel": 2, "unknown_format": 1}},
            },
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/93/approve")

    assert resp.status_code == 200
    assert db.store["instagram_accounts"][0]["content_type_mix"] == original_mix
    assert not [d for d in db.store["agent_decisions"] if d.get("account_id") == 1]
