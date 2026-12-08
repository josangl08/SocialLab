"""Tests desde spec ("Pestaña Mente", hermes-mind "Rule learned in a workshop") con adversarial-tests.

Contratos cubiertos:
- Backend:
  * GET /api/workshops/rules/{account_id}?workshop_type={workshop_type}:
    - Devuelve las reglas activas globales (workshop_type NULL) y las del taller pedido.
    - No devuelve reglas de otro taller ni reglas inactivas.
    - Cuenta ajena -> 403 Forbidden.
  * POST /api/workshops/rules/{rule_id}/deactivate:
    - Desactiva una regla de marca (is_active = False).
    - Regla de cuenta ajena -> 403 Forbidden.
    - Regla inexistente -> 404 Not Found.
  * GET /api/workshops/mind/{account_id}:
    - influences["directives"] y influences["lessons"] devuelven objetos con id y title.
  * GET /api/workshops/mind/{account_id}/decisions:
    - Decisiones devuelven influencias (directivas y lecciones) con su title.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase
from tests.test_workshops import WorkshopFakeSupabase, _WorkshopQuery

NOW = datetime.now(timezone.utc)
CURRENT_USER = User(id="user-1", email="user1@example.com")
OTHER_USER = User(id="user-2", email="user2@example.com")


class _MindRulesWorkshopQuery(_WorkshopQuery):
    def execute(self):
        if self.op in ("insert", "upsert") and self.table == "workshop_sessions":
            if isinstance(self.payload, dict) and "id" not in self.payload:
                self.payload["id"] = str(uuid4())
        return super().execute()


class MindRulesFakeSupabase(WorkshopFakeSupabase):
    def table(self, name: str) -> _MindRulesWorkshopQuery:
        return _MindRulesWorkshopQuery(self.store, name)


@pytest.fixture
def client():
    orig_override = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: CURRENT_USER
    try:
        yield TestClient(app)
    finally:
        if orig_override is not None:
            app.dependency_overrides[get_current_user] = orig_override
        else:
            app.dependency_overrides.pop(get_current_user, None)


def _setup_rules_db() -> MindRulesFakeSupabase:
    return MindRulesFakeSupabase({
        "instagram_accounts": [
            {"id": 1, "user_id": "user-1", "username": "account_1"},
            {"id": 2, "user_id": "user-2", "username": "account_2"},
        ],
        "account_brand_rules": [
            {
                "id": 101,
                "account_id": 1,
                "rule_type": "tone",
                "rule_text": "Regla global activa",
                "workshop_type": None,
                "is_active": True,
            },
            {
                "id": 102,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Regla de Reacción Rápida activa",
                "workshop_type": "rapid_reaction",
                "is_active": True,
            },
            {
                "id": 103,
                "account_id": 1,
                "rule_type": "topic",
                "rule_text": "Regla de Editorial activa",
                "workshop_type": "editorial_planner",
                "is_active": True,
            },
            {
                "id": 104,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Regla inactiva de Reacción Rápida",
                "workshop_type": "rapid_reaction",
                "is_active": False,
            },
            {
                "id": 201,
                "account_id": 2,
                "rule_type": "tone",
                "rule_text": "Regla de cuenta 2",
                "workshop_type": "rapid_reaction",
                "is_active": True,
            },
        ],
        "workshop_sessions": [],
        "workshop_substeps": [],
        "agent_decisions": [],
        "posts": [],
        "monthly_campaigns": [],
    })


# ---------------------------------------------------------------------------
# 1. Listar reglas de un taller
# ---------------------------------------------------------------------------


def test_list_rules_for_workshop_returns_global_and_own_workshop_only(client):
    fake_db = _setup_rules_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/rules/1?workshop_type=rapid_reaction")
        assert resp.status_code == 200
        data = resp.json()
        rules = data if isinstance(data, list) else data.get("data", [])

        rule_ids = {r["id"] for r in rules}
        assert 101 in rule_ids, "Debe incluir la regla global (workshop_type = null)"
        assert 102 in rule_ids, "Debe incluir la regla del taller pedido"
        assert 103 not in rule_ids, "NO debe incluir reglas de otro taller (editorial_planner)"
        assert 104 not in rule_ids, "NO debe incluir reglas inactivas"


def test_list_rules_forbidden_for_other_user_account(client):
    fake_db = _setup_rules_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/rules/2?workshop_type=rapid_reaction")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# 2. Desactivar regla
# ---------------------------------------------------------------------------


def test_deactivate_rule_leaves_rule_inactive(client):
    fake_db = _setup_rules_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/102/deactivate")
        assert resp.status_code in (200, 204)

        matching = [r for r in fake_db.store["account_brand_rules"] if r["id"] == 102]
        assert len(matching) == 1
        assert matching[0]["is_active"] is False, "La regla debe quedar inactiva"


def test_deactivate_rule_forbidden_for_other_user_account(client):
    fake_db = _setup_rules_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/201/deactivate")
        assert resp.status_code == 403

        # La regla no debe haberse modificado
        matching = [r for r in fake_db.store["account_brand_rules"] if r["id"] == 201]
        assert len(matching) == 1
        assert matching[0]["is_active"] is True


def test_deactivate_nonexistent_rule_returns_404(client):
    fake_db = _setup_rules_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/99999/deactivate")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# 3. getMind y listMindDecisions devuelven directivas y lecciones con su título
# ---------------------------------------------------------------------------


def test_get_mind_returns_directives_and_lessons_with_titles(client):
    fake_db = _setup_rules_db()
    sess_id = str(uuid4())
    substep_id = str(uuid4())

    fake_db.store["workshop_sessions"].append({
        "id": sess_id,
        "account_id": 1,
        "workshop_type": "rapid_reaction",
    })
    fake_db.store["workshop_substeps"].append({
        "id": substep_id,
        "session_id": sess_id,
        "step_key": "piece",
    })

    fake_db.store["agent_decisions"].append({
        "id": 501,
        "account_id": 1,
        "substep_id": substep_id,
        "decision_type": "rapid_reaction_piece",
        "confidence_score": 0.9,
        "status": "active",
        "tool_args": {
            "influences": {
                "directives": [{"id": "dir-1", "title": "Priorizar ganchos cuantitativos"}],
                "lessons": [{"id": "les-1", "title": "Evitar tecnicismos en economía"}],
            },
        },
        "applied_rule_ids": [102],
        "created_at": (NOW - timedelta(days=1)).isoformat(),
    })

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1")
        assert resp.status_code == 200
        summary = resp.json()["rapid_reaction"]
        directives = summary["influences"]["directives"]
        lessons = summary["influences"]["lessons"]

        assert len(directives) >= 1
        assert isinstance(directives[0], dict), "Cada directiva debe ser un objeto con id y title"
        assert directives[0]["id"] == "dir-1"
        assert directives[0]["title"] == "Priorizar ganchos cuantitativos"

        assert len(lessons) >= 1
        assert isinstance(lessons[0], dict), "Cada lección debe ser un objeto con id y title"
        assert lessons[0]["id"] == "les-1"
        assert lessons[0]["title"] == "Evitar tecnicismos en economía"


def test_list_mind_decisions_returns_directives_and_lessons_with_titles(client):
    fake_db = _setup_rules_db()
    sess_id = str(uuid4())
    substep_id = str(uuid4())

    fake_db.store["workshop_sessions"].append({
        "id": sess_id,
        "account_id": 1,
        "workshop_type": "rapid_reaction",
    })
    fake_db.store["workshop_substeps"].append({
        "id": substep_id,
        "session_id": sess_id,
        "step_key": "piece",
    })

    fake_db.store["agent_decisions"].append({
        "id": 502,
        "account_id": 1,
        "substep_id": substep_id,
        "decision_type": "rapid_reaction_piece",
        "confidence_score": 0.88,
        "status": "active",
        "tool_args": {
            "influences": {
                "directives": [{"id": "dir-1", "title": "Priorizar ganchos cuantitativos"}],
                "lessons": [{"id": "les-1", "title": "Evitar tecnicismos en economía"}],
            },
        },
        "applied_rule_ids": [102],
        "created_at": (NOW - timedelta(days=2)).isoformat(),
    })

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1/decisions?factory=rapid_reaction")
        assert resp.status_code == 200
        data = resp.json()
        decisions = data if isinstance(data, list) else data.get("data", [])
        assert len(decisions) == 1
        dec = decisions[0]

        assert "influences" in dec, "La decisión devuelta por listMindDecisions debe incluir 'influences'"
        directives = dec["influences"].get("directives", [])
        lessons = dec["influences"].get("lessons", [])

        assert len(directives) >= 1
        assert isinstance(directives[0], dict)
        assert directives[0]["id"] == "dir-1"
        assert directives[0]["title"] == "Priorizar ganchos cuantitativos"

        assert len(lessons) >= 1
        assert isinstance(lessons[0], dict)
        assert lessons[0]["id"] == "les-1"
        assert lessons[0]["title"] == "Evitar tecnicismos en economía"
