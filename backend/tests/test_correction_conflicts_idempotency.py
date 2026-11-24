"""Tests adversariales de idempotencia de «Cancelar» al resolver conflictos (V2)."""
from contextlib import contextmanager
from typing import Any, Dict
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from auth.dependencies import get_current_user
import database.supabase_client as supabase_client_module
from main import app
from models.schemas import User
from services.hermes.workshops.mind_service import resolve_rule_conflict
from tests.fake_supabase import FakeSupabase, _Query

CURRENT_USER = User(id="user-1", email="user1@example.com")
OTHER_USER = User(id="user-2", email="user2@example.com")


class _ConflictQuery(_Query):
    def eq(self, col, val):
        if "->>" in col:
            return super().eq(col, val)

        def _match(row: Dict[str, Any]) -> bool:
            curr = row.get(col)
            if curr == val:
                return True
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) == str(val)
            return False

        self.filters.append(_match)
        return self

    def neq(self, col, val):
        def _match(row: Dict[str, Any]) -> bool:
            curr = row.get(col)
            if curr == val:
                return False
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) != str(val)
            return True

        self.filters.append(_match)
        return self


class ConflictFakeSupabase(FakeSupabase):
    def table(self, name: str) -> _ConflictQuery:
        return _ConflictQuery(self.store, name)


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


def _setup_db() -> ConflictFakeSupabase:
    return ConflictFakeSupabase({
        "instagram_accounts": [
            {
                "id": 1,
                "user_id": CURRENT_USER.id,
                "username": "cuenta_uno",
                "primary_timezone": "Europe/Madrid",
                "is_active": True,
            },
            {
                "id": 2,
                "user_id": OTHER_USER.id,
                "username": "cuenta_ajena",
                "primary_timezone": "Europe/Madrid",
                "is_active": True,
            },
        ],
        "account_brand_rules": [],
    })


@contextmanager
def _use_db(db: ConflictFakeSupabase):
    prev = supabase_client_module._supabase_admin_client
    supabase_client_module._supabase_admin_client = db
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=db), \
         patch("routes.workshop_routes.admin_supabase", db):
        try:
            yield db
        finally:
            supabase_client_module._supabase_admin_client = prev


def test_double_cancelled_resolve_is_idempotent_and_preserves_old_rule(client):
    db = _setup_db()
    db.store["account_brand_rules"].extend([
        {
            "id": 301,
            "account_id": 1,
            "rule_type": "topic",
            "rule_text": "Casos de clientes",
            "is_active": True,
            "workshop_type": None,
        },
        {
            "id": 302,
            "account_id": 1,
            "rule_type": "topic",
            "rule_text": "Solo noticias de producto",
            "is_active": False,
            "conflicts_with_id": 301,
            "conflict_status": "pending",
            "workshop_type": None,
        },
    ])

    with _use_db(db):
        first = client.post(
            "/api/workshops/rules/302/resolve",
            json={"resolution": "cancelled"},
        )
        assert first.status_code == 200
        assert first.json() == {"id": 302, "deleted": True}
        assert not any(r["id"] == 302 for r in db.store["account_brand_rules"])

        second = client.post(
            "/api/workshops/rules/302/resolve",
            json={"resolution": "cancelled"},
        )
        assert second.status_code == 200
        assert second.json() == first.json()

        service_repeat = resolve_rule_conflict(db, 302, "cancelled")
        assert service_repeat == {"id": 302, "deleted": True}

        old_rule = next(r for r in db.store["account_brand_rules"] if r["id"] == 301)
        assert old_rule["is_active"] is True
        assert old_rule["rule_text"] == "Casos de clientes"


def test_cancelled_after_replaced_returns_409_and_keeps_rules_intact(client):
    db = _setup_db()
    db.store["account_brand_rules"].extend([
        {
            "id": 101,
            "account_id": 1,
            "rule_type": "format",
            "rule_text": "Sin emojis",
            "is_active": True,
            "workshop_type": None,
        },
        {
            "id": 102,
            "account_id": 1,
            "rule_type": "format",
            "rule_text": "Usa emojis",
            "is_active": False,
            "conflicts_with_id": 101,
            "conflict_status": "pending",
            "workshop_type": None,
        },
    ])

    with _use_db(db):
        resolved = client.post(
            "/api/workshops/rules/102/resolve",
            json={"resolution": "replaced"},
        )
        assert resolved.status_code == 200

        cancelled_after = client.post(
            "/api/workshops/rules/102/resolve",
            json={"resolution": "cancelled"},
        )
        assert cancelled_after.status_code == 409

        old_rule = next(r for r in db.store["account_brand_rules"] if r["id"] == 101)
        new_rule = next(r for r in db.store["account_brand_rules"] if r["id"] == 102)
        assert old_rule["is_active"] is False
        assert new_rule["is_active"] is True
        assert new_rule["conflict_status"] == "replaced"


def test_cancelled_after_kept_both_returns_409_and_keeps_both_active(client):
    db = _setup_db()
    db.store["account_brand_rules"].extend([
        {
            "id": 201,
            "account_id": 1,
            "rule_type": "tone",
            "rule_text": "Tono directo",
            "is_active": True,
            "workshop_type": None,
        },
        {
            "id": 202,
            "account_id": 1,
            "rule_type": "tone",
            "rule_text": "Tono cercano",
            "is_active": False,
            "conflicts_with_id": 201,
            "conflict_status": "pending",
            "workshop_type": None,
        },
    ])

    with _use_db(db):
        resolved = client.post(
            "/api/workshops/rules/202/resolve",
            json={"resolution": "kept_both"},
        )
        assert resolved.status_code == 200

        cancelled_after = client.post(
            "/api/workshops/rules/202/resolve",
            json={"resolution": "cancelled"},
        )
        assert cancelled_after.status_code == 409

        old_rule = next(r for r in db.store["account_brand_rules"] if r["id"] == 201)
        new_rule = next(r for r in db.store["account_brand_rules"] if r["id"] == 202)
        assert old_rule["is_active"] is True
        assert new_rule["is_active"] is True
        assert new_rule["conflict_status"] == "kept_both"


def test_cancelled_on_other_account_rule_rejected_without_deleting(client):
    db = _setup_db()
    db.store["account_brand_rules"].extend([
        {
            "id": 401,
            "account_id": 2,
            "rule_type": "tone",
            "rule_text": "Regla antigua ajena",
            "is_active": True,
        },
        {
            "id": 402,
            "account_id": 2,
            "rule_type": "tone",
            "rule_text": "Regla en conflicto ajena",
            "is_active": False,
            "conflicts_with_id": 401,
            "conflict_status": "pending",
        },
    ])

    with _use_db(db):
        resp = client.post(
            "/api/workshops/rules/402/resolve",
            json={"resolution": "cancelled"},
        )
        assert resp.status_code in (403, 404)
        assert resp.json().get("detail") != "Not Found"

        other_rule = next(r for r in db.store["account_brand_rules"] if r["id"] == 402)
        assert other_rule["is_active"] is False
        assert other_rule["conflict_status"] == "pending"
