"""
Tests desde spec con adversarial-tests para `POST /api/workshops/rules/{id}/activate` (tarea 6.17):
- Reactivar una versión anterior mientras su sucesora (`previous_version_id = id`) sigue activa
  devuelve 409 Conflict sin cambiar `is_active`.
- Si entre varias filas con `previous_version_id = id` alguna sigue activa, devuelve 409 sin cambiar `is_active`.
- Reactivar la versión anterior cuando su sucesora ya está inactiva devuelve 200 y deja `is_active = True`.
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


def test_activate_previous_version_while_successor_is_active_returns_409_without_changing_is_active(client) -> None:
    fake_db = _setup_rules_db()
    # Regla 104 en _setup_rules_db pertenece a account_id=1 y tiene is_active=False.
    # Añadimos su sucesora 105 (previous_version_id=104) activa.
    fake_db.store["account_brand_rules"].append({
        "id": 105,
        "account_id": 1,
        "rule_type": "format",
        "rule_text": "Regla reforzada que sustituye a la 104",
        "workshop_type": "rapid_reaction",
        "previous_version_id": 104,
        "is_active": True,
    })

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/104/activate")
        assert resp.status_code == 409

        prev_rule = next(r for r in fake_db.store["account_brand_rules"] if r["id"] == 104)
        succ_rule = next(r for r in fake_db.store["account_brand_rules"] if r["id"] == 105)
        assert prev_rule["is_active"] is False, "No debe activar la versión anterior si su sucesora sigue activa"
        assert succ_rule["is_active"] is True


def test_activate_previous_version_blocks_when_any_successor_remains_active(client) -> None:
    fake_db = _setup_rules_db()
    fake_db.store["account_brand_rules"].extend([
        {
            "id": 105,
            "account_id": 1,
            "rule_type": "format",
            "rule_text": "Sucesora inactiva",
            "workshop_type": "rapid_reaction",
            "previous_version_id": 104,
            "is_active": False,
        },
        {
            "id": 106,
            "account_id": 1,
            "rule_type": "format",
            "rule_text": "Otra sucesora aún activa",
            "workshop_type": "rapid_reaction",
            "previous_version_id": 104,
            "is_active": True,
        },
    ])

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/104/activate")
        assert resp.status_code == 409

        prev_rule = next(r for r in fake_db.store["account_brand_rules"] if r["id"] == 104)
        assert prev_rule["is_active"] is False


def test_activate_previous_version_when_successor_is_inactive_returns_200(client) -> None:
    fake_db = _setup_rules_db()
    fake_db.store["account_brand_rules"].append({
        "id": 105,
        "account_id": 1,
        "rule_type": "format",
        "rule_text": "Regla reforzada ya desactivada",
        "workshop_type": "rapid_reaction",
        "previous_version_id": 104,
        "is_active": False,
    })

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/104/activate")
        assert resp.status_code == 200
        assert resp.json()["is_active"] is True

        prev_rule = next(r for r in fake_db.store["account_brand_rules"] if r["id"] == 104)
        succ_rule = next(r for r in fake_db.store["account_brand_rules"] if r["id"] == 105)
        assert prev_rule["is_active"] is True
        assert succ_rule["is_active"] is False
