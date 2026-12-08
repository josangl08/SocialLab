"""
Tests desde spec con adversarial-tests para `POST /api/workshops/rules/{id}/activate` (tarea 6.15):
- Reactivar una regla inexistente devuelve 404 Not Found.
- Reactivar una regla de una cuenta de otro usuario devuelve 403 Forbidden y no cambia `is_active`.
- Reactivar una regla inactiva propia devuelve 200 y la deja con `is_active = True`.
"""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from tests.test_workshop_mind_rules import _setup_rules_db

CURRENT_USER = User(id="user-1", email="user1@example.com")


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


def test_activate_nonexistent_rule_returns_404(client) -> None:
    fake_db = _setup_rules_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/99999/activate")
        assert resp.status_code == 404


def test_activate_other_user_rule_returns_403_without_changing_is_active(client) -> None:
    fake_db = _setup_rules_db()
    # Añadimos una regla inactiva en la cuenta 2 (propiedad de user-2)
    fake_db.store["account_brand_rules"].append({
        "id": 202,
        "account_id": 2,
        "rule_type": "tone",
        "rule_text": "Regla inactiva de cuenta ajena",
        "workshop_type": "rapid_reaction",
        "is_active": False,
    })

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/202/activate")
        assert resp.status_code == 403

        matching = [r for r in fake_db.store["account_brand_rules"] if r["id"] == 202]
        assert len(matching) == 1
        assert matching[0]["is_active"] is False, "No debe cambiar is_active cuando la cuenta es de otro usuario"


def test_activate_own_inactive_rule_sets_is_active_true(client) -> None:
    fake_db = _setup_rules_db()
    # Regla 104 en _setup_rules_db pertenece a account_id=1 (user-1) y tiene is_active=False
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/104/activate")
        assert resp.status_code == 200

        matching = [r for r in fake_db.store["account_brand_rules"] if r["id"] == 104]
        assert len(matching) == 1
        assert matching[0]["is_active"] is True
