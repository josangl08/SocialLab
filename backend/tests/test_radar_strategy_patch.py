"""
Patch de estrategia del Radar (6.8): solo se aplica un valor que la cuenta sabe usar.
Una mezcla en fracciones ({post: 0.1, reel: 0.5, carousel: 0.4}) aprobada vaciaba en
silencio el objetivo semanal y el mix del prompt (`prompts.py` solo cuenta enteros > 0).
"""

import json
from datetime import timedelta
from typing import Any, Dict, List
from unittest.mock import patch
from uuid import uuid4

import pytest

from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.radar_recommendations import clean_action
from services.hermes.workshops.radar_workshop import RadarWorkshop
from tests.test_radar_recommendations import NOW, client, db  # noqa: F401 (fixtures)


@pytest.mark.parametrize(
    "patch_value",
    [
        {"content_type_mix": {"post": 0.1, "reel": 0.5, "carousel": 0.4}},
        {"content_type_mix": {"post": 2, "reel": -1}},
        {"content_type_mix": {"post": True, "reel": 0}},
        {"content_type_mix": {"post": 0, "reel": 0}},
        {"content_type_mix": [2, 3]},
        {"best_times": ["9am", "19:00"]},
        {"best_times": ["25:00"]},
        {"best_times": "19:00"},
        {"content_pillars": ["viajes", ""]},
        {"content_pillars": ["viajes", 3]},
        {"content_pillars": "viajes"},
    ],
)
def test_strategy_patch_with_a_value_the_account_cannot_use_becomes_context(
    patch_value: Dict[str, Any],
) -> None:
    assert clean_action({"type": "strategy", "patch": patch_value}) == {"type": "context"}


@pytest.mark.parametrize(
    "patch_value",
    [
        {"content_type_mix": {"post": 1, "reel": 3, "carousel": 2, "story": 0}},
        {"best_times": ["09:00", "19:30"]},
        {"content_pillars": ["viajes low cost", "rutas"]},
    ],
)
def test_valid_strategy_patch_is_kept(patch_value: Dict[str, Any]) -> None:
    assert clean_action({"type": "strategy", "patch": patch_value}) == {
        "type": "strategy",
        "patch": patch_value,
    }


def test_approving_fractional_mix_does_not_touch_the_account(client, db) -> None:  # noqa: F811
    original_mix = {"post": 1, "reel": 2, "carousel": 1}
    db.store["instagram_accounts"][0]["content_type_mix"] = original_mix
    db.store["account_performance_insights"].append(
        {
            "id": 61,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "mezcla-fracciones",
            "title": "Mezcla 10/50/40",
            "status": "pending",
            "category": "formatos",
            "action": {
                "type": "strategy",
                "patch": {"content_type_mix": {"post": 0.1, "reel": 0.5, "carousel": 0.4}},
            },
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/61/approve")

    assert resp.status_code == 200
    assert db.store["instagram_accounts"][0]["content_type_mix"] == original_mix
    assert not [d for d in db.store["agent_decisions"] if d.get("account_id") == 1]


async def test_synthesis_prompt_asks_for_weekly_integers_in_the_mix(db) -> None:  # noqa: F811
    ctx = WorkshopContext(
        session_id=str(uuid4()),
        account_id=1,
        account=db.store["instagram_accounts"][0],
        trigger="manual",
        input={},
        metadata={},
        substep_id=1,
        payloads={"search": {"brief": "Info nicho"}},
    )
    prompts: List[str] = []

    async def _gen(prompt: str, **kwargs: Any) -> str:
        prompts.append(prompt)
        return json.dumps({"recommendations": []})

    with patch(
        "services.hermes.workshops.radar_workshop.generate_gemini_content", side_effect=_gen
    ):
        await RadarWorkshop().step_synthesis(ctx)

    assert "publicaciones por semana" in prompts[0].lower()
    assert "HH:MM" in prompts[0]
