"""Tests desde spec para Hermes Mind en las fábricas (AD-17).

- `factory_of`: atribución determinista de cada decisión a exactamente una fábrica:
  * con subpaso -> tipo de taller de la sesión del subpaso
  * origin = telegram -> telegram
  * source = reference_accounts -> radar_intelligence
  * sugerencias de mezcla/horarios y auto_applied -> learning
  * sesión semanal antigua (supabase_create_post / supabase_create_proposal / editorial_*) -> editorial_planner
  * tipo desconocido / cualquier otra -> editorial_planner
- `GET /api/workshops/mind/{account_id}`:
  * por fábrica: última decisión (decision_id, verb, confidence, created_at), influencias, rule_count, edited_posts_of
  * influencias recolectadas de tool_args.influences y applied_rule_ids
  * Telegram: edited_posts_of mapea related_post_id a la fábrica que lo creó
  * ventana de 30 días (decisiones anteriores no cuentan)
  * cuenta ajena -> 403
  * fábrica sin decisiones -> latest: None
- `GET /api/workshops/mind/{account_id}/decisions`:
  * filtrado por fábrica (factory)
  * filtrado por influencia (influence = directive:id | lesson:id | rule:id)
  * limit=20 paginado
  * cuenta ajena -> 403
- `run_edit_session`:
  * marca origin = "telegram" en las decisiones que registra
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase
from tests.test_workshops import WorkshopFakeSupabase, _WorkshopQuery, _init_db


# mind_service será implementado en 7.21
def _get_factory_of():
    from services.hermes.workshops.mind_service import factory_of

    return factory_of


NOW = datetime.now(timezone.utc)
CURRENT_USER = User(id=USER_ID, email="user1@example.com")
OTHER_USER = User(id="user-2", email="user2@example.com")


class _RouteWorkshopQuery(_WorkshopQuery):
    def execute(self):
        if self.op in ("insert", "upsert") and self.table == "workshop_sessions":
            if isinstance(self.payload, dict) and "id" not in self.payload:
                self.payload["id"] = str(uuid4())
        return super().execute()


class MindRouteFakeSupabase(WorkshopFakeSupabase):
    def table(self, name: str) -> _RouteWorkshopQuery:
        return _RouteWorkshopQuery(self.store, name)


# ---------------------------------------------------------------------------
# 1. Tests de factory_of (función pura / atribución)
# ---------------------------------------------------------------------------


def test_factory_of_with_substep_resolves_to_session_workshop_type():
    factory_of = _get_factory_of()
    substep_id = str(uuid4())
    session_id = str(uuid4())
    db = FakeSupabase(
        {
            "workshop_substeps": [{"id": substep_id, "session_id": session_id}],
            "workshop_sessions": [{"id": session_id, "workshop_type": "rapid_reaction"}],
        }
    )
    decision = {
        "id": "dec-1",
        "substep_id": substep_id,
        "tool_args": {},
        "decision_type": "rapid_reaction_angle",
    }
    assert factory_of(decision, db_client=db) == "rapid_reaction"


def test_factory_of_telegram_origin_resolves_to_telegram():
    factory_of = _get_factory_of()
    decision = {
        "id": "dec-2",
        "substep_id": None,
        "tool_args": {"origin": "telegram"},
        "decision_type": "supabase_update_post_schedule",
    }
    assert factory_of(decision) == "telegram"


def test_factory_of_reference_accounts_resolves_to_radar():
    factory_of = _get_factory_of()
    decision = {
        "id": "dec-3",
        "substep_id": None,
        "tool_args": {"source": "reference_accounts"},
        "decision_type": "suggest_schedule_change",
    }
    assert factory_of(decision) == "radar_intelligence"


def test_factory_of_schedule_or_mix_suggestions_resolves_to_learning():
    factory_of = _get_factory_of()
    for dec_type in ("suggest_schedule_change", "suggest_mix_change"):
        decision = {
            "id": f"dec-{dec_type}",
            "substep_id": None,
            "tool_args": {},
            "decision_type": dec_type,
            "status": "suggested",
        }
        assert factory_of(decision) == "learning"


def test_factory_of_auto_applied_resolves_to_learning():
    factory_of = _get_factory_of()
    decision = {
        "id": "dec-auto",
        "substep_id": None,
        "tool_args": {},
        "decision_type": "suggest_mix_change",
        "status": "auto_applied",
    }
    assert factory_of(decision) == "learning"


def test_factory_of_legacy_weekly_session_resolves_to_editorial():
    factory_of = _get_factory_of()
    for dec_type in ("supabase_create_post", "supabase_create_proposal", "editorial_plan"):
        decision = {
            "id": f"dec-{dec_type}",
            "substep_id": None,
            "tool_args": {},
            "decision_type": dec_type,
            "status": "active",
        }
        assert factory_of(decision) == "editorial_planner"


def test_factory_of_unknown_fallback_resolves_to_editorial():
    factory_of = _get_factory_of()
    decision = {
        "id": "dec-unknown",
        "substep_id": None,
        "tool_args": {},
        "decision_type": "custom_unexpected_tool",
    }
    assert factory_of(decision) == "editorial_planner"


# ---------------------------------------------------------------------------
# 2. Tests de GET /api/workshops/mind/{account_id}
# ---------------------------------------------------------------------------


def _setup_mind_db():
    base = _init_db(1)
    fake = MindRouteFakeSupabase(base.store)
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": CURRENT_USER.id,
            "id": 1,
        }
    )
    # Cuenta ajena
    fake.store["instagram_accounts"].append(
        {
            "id": 2,
            "user_id": OTHER_USER.id,
            "username": "other_account",
            "is_active": True,
        }
    )
    return fake


def test_get_mind_summary_forbidden_for_other_user(client):
    fake_db = _setup_mind_db()
    with (
        patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
    ):
        resp = client.get("/api/workshops/mind/2")
        assert resp.status_code == 403


def test_get_mind_summary_returns_null_latest_when_no_decisions(client):
    fake_db = _setup_mind_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1")
        assert resp.status_code == 200
        data = resp.json()
        assert "editorial_planner" in data
        assert data["editorial_planner"]["latest"] is None
        assert data["editorial_planner"]["influences"] == {
            "directives": [],
            "lessons": [],
            "rules": [],
        }
        assert data["editorial_planner"]["rule_count"] == 0


def test_get_mind_summary_collects_latest_and_influences_within_30_days(client):
    fake_db = _setup_mind_db()
    sess_id = str(uuid4())
    substep_id = str(uuid4())
    fake_db.store["workshop_sessions"].append(
        {
            "id": sess_id,
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "created_at": (NOW - timedelta(days=5)).isoformat(),
        }
    )
    fake_db.store["workshop_substeps"].append(
        {
            "id": substep_id,
            "session_id": sess_id,
            "step_name": "produce",
        }
    )

    # Decisión reciente (5 días) con influencias
    fake_db.store["agent_decisions"].append(
        {
            "id": 101,
            "account_id": 1,
            "substep_id": substep_id,
            "decision_type": "editorial_produce",
            "confidence_score": 0.88,
            "tool_args": {
                "influences": {
                    "directives": ["dir-1"],
                    "lessons": ["lesson-1"],
                }
            },
            "applied_rule_ids": ["rule-1", "rule-2"],
            "status": "active",
            "created_at": (NOW - timedelta(days=5)).isoformat(),
        }
    )

    # Decisión antigua (> 30 días, 35 días)
    fake_db.store["agent_decisions"].append(
        {
            "id": 100,
            "account_id": 1,
            "substep_id": substep_id,
            "decision_type": "editorial_produce",
            "confidence_score": 0.95,
            "tool_args": {
                "influences": {"directives": ["old-dir"]},
            },
            "applied_rule_ids": ["old-rule"],
            "status": "active",
            "created_at": (NOW - timedelta(days=35)).isoformat(),
        }
    )

    # Regla activa del taller
    fake_db.store["account_brand_rules"].append(
        {
            "id": "rule-1",
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "is_active": True,
            "rule_text": "No usar emojis en el título",
        }
    )

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1")
        assert resp.status_code == 200
        editorial = resp.json()["editorial_planner"]
        assert editorial["latest"] is not None
        assert editorial["latest"]["decision_id"] == 101
        assert editorial["latest"]["confidence"] == 0.88
        assert "dir-1" in editorial["influences"]["directives"]
        assert "old-dir" not in editorial["influences"]["directives"]
        assert "lesson-1" in editorial["influences"]["lessons"]
        assert set(editorial["influences"]["rules"]) == {"rule-1", "rule-2"}
        assert editorial["rule_count"] == 1


def test_get_mind_summary_telegram_maps_edited_posts_to_origin_factory(client):
    fake_db = _setup_mind_db()
    sess_rr = str(uuid4())
    fake_db.store["workshop_sessions"].append(
        {
            "id": sess_rr,
            "account_id": 1,
            "workshop_type": "rapid_reaction",
            "metadata": {"post_ids": [555]},
        }
    )
    post_id = 555
    fake_db.store["posts"].append(
        {
            "id": post_id,
            "instagram_account_id": 1,
        }
    )

    fake_db.store["agent_decisions"].append(
        {
            "id": 201,
            "account_id": 1,
            "substep_id": None,
            "tool_args": {"origin": "telegram"},
            "related_post_id": post_id,
            "decision_type": "supabase_update_post_schedule",
            "confidence_score": 0.9,
            "status": "active",
            "created_at": (NOW - timedelta(days=2)).isoformat(),
        }
    )

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1")
        assert resp.status_code == 200
        telegram_factory = resp.json()["telegram"]
        assert telegram_factory["latest"]["decision_id"] == 201
        assert "rapid_reaction" in telegram_factory["edited_posts_of"]


# ---------------------------------------------------------------------------
# 3. Tests de GET /api/workshops/mind/{account_id}/decisions
# ---------------------------------------------------------------------------


def test_list_mind_decisions_filtered_by_factory_and_influence(client):
    fake_db = _setup_mind_db()
    # 2 decisiones de learning
    fake_db.store["agent_decisions"].extend(
        [
            {
                "id": 301,
                "account_id": 1,
                "decision_type": "suggest_schedule_change",
                "status": "suggested",
                "tool_args": {
                    "influences": {"lessons": ["lesson-abc"]},
                },
                "created_at": (NOW - timedelta(days=1)).isoformat(),
            },
            {
                "id": 302,
                "account_id": 1,
                "decision_type": "suggest_mix_change",
                "status": "suggested",
                "tool_args": {
                    "influences": {"lessons": ["lesson-xyz"]},
                },
                "created_at": (NOW - timedelta(days=2)).isoformat(),
            },
        ]
    )

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        # Filtro por fábrica
        resp = client.get("/api/workshops/mind/1/decisions?factory=learning")
        assert resp.status_code == 200
        items = resp.json()["data"] if "data" in resp.json() else resp.json()
        assert len(items) == 2

        # Filtro por influencia
        resp_inf = client.get(
            "/api/workshops/mind/1/decisions?factory=learning&influence=lesson:lesson-abc"
        )
        assert resp_inf.status_code == 200
        items_inf = resp_inf.json()["data"] if "data" in resp_inf.json() else resp_inf.json()
        assert len(items_inf) == 1
        assert items_inf[0]["id"] == 301


def test_list_mind_decisions_forbidden_for_other_user(client):
    fake_db = _setup_mind_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/2/decisions?factory=editorial_planner")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# 4. Tests de run_edit_session marca origin = "telegram"
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_edit_session_records_decision_with_origin_telegram():
    from services.hermes.orchestrator import run_edit_session

    fake_db = _setup_mind_db()
    # MagicMock(name=...) no fija el atributo .name: se asigna después
    function_call = MagicMock(args={"post_id": 1, "scheduled_at": "2026-10-30T10:00:00Z"})
    function_call.name = "supabase_update_post_schedule"
    mock_post_client = MagicMock()
    mock_post_client.generate_content.return_value = MagicMock(
        candidates=[MagicMock(content=MagicMock(parts=[MagicMock(function_call=function_call)]))],
        text="",
    )

    with (
        patch("services.hermes.orchestrator.ToolBridge") as MockBridge,
        patch("services.hermes.orchestrator.record_agent_decision") as mock_record_decision,
        patch(
            "services.hermes.orchestrator._FallbackGenerativeModel", return_value=mock_post_client
        ),
        patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=fake_db),
        patch("services.hermes.prompts.get_supabase_admin_client", return_value=fake_db),
    ):
        mock_bridge_inst = MockBridge.return_value
        mock_bridge_inst.discover_tools = AsyncMock(return_value=[])
        mock_bridge_inst.dispatch = AsyncMock(return_value={"id": 1, "status": "scheduled"})

        await run_edit_session(
            account_id=1,
            edit_type="TIME",
            context={"post_id": 1},
            user_message="Ponlo mañana a las 10:00",
        )

        assert mock_record_decision.called
        call_kwargs = mock_record_decision.call_args.kwargs
        # AD-17: tool_args debe tener origin = "telegram"
        assert call_kwargs.get("tool_args", {}).get("origin") == "telegram"
