"""Tests adversariales para GET /api/workshops/rules/{account_id} con fábricas de sistema (W8.1 c)."""

from contextlib import contextmanager
import copy
from typing import Any, Dict, List
from unittest.mock import patch

import database.supabase_client as supabase_client_module
from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase, _Query

CURRENT_USER = User(id=USER_ID, email="user1@example.com")
OTHER_USER = User(id="user-2", email="user2@example.com")


class _FlexQuery(_Query):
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


class _RulesFakeSupabase(FakeSupabase):
    def table(self, name: str) -> _FlexQuery:
        return _FlexQuery(self.store, name)


def _setup_db(rules: List[Dict[str, Any]] | None = None) -> _RulesFakeSupabase:
    return _RulesFakeSupabase(
        {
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
            "account_brand_rules": rules or [],
        }
    )


@contextmanager
def _use_db(db: _RulesFakeSupabase):
    prev = supabase_client_module._supabase_admin_client
    supabase_client_module._supabase_admin_client = db
    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=db),
        patch("routes.workshop_routes.admin_supabase", db),
    ):
        try:
            yield db
        finally:
            supabase_client_module._supabase_admin_client = prev


def test_list_rules_accepts_learning_and_telegram_empty(client):
    db = _setup_db()

    with _use_db(db):
        for factory in ("learning", "telegram"):
            resp = client.get(f"/api/workshops/rules/1?workshop_type={factory}")
            assert resp.status_code == 200, (
                f"Se esperaba 200 para {factory}, llegó {resp.status_code}: {resp.text}"
            )
            body = resp.json()
            assert body == {"data": [], "meta": {"total": 0}}


def test_list_rules_filters_by_system_factory_and_active_status(client):
    db = _setup_db(
        [
            {
                "id": 10,
                "account_id": 1,
                "rule_type": "tone",
                "rule_text": "Regla global",
                "workshop_type": None,
                "is_active": True,
            },
            {
                "id": 11,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Regla de Aprendizaje",
                "workshop_type": "learning",
                "is_active": True,
            },
            {
                "id": 12,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Regla de Buzón",
                "workshop_type": "telegram",
                "is_active": True,
            },
            {
                "id": 13,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Regla de Reacción Rápida",
                "workshop_type": "rapid_reaction",
                "is_active": True,
            },
            {
                "id": 14,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Regla de Aprendizaje inactiva",
                "workshop_type": "learning",
                "is_active": False,
            },
            {
                "id": 15,
                "account_id": 2,
                "rule_type": "format",
                "rule_text": "Regla de otra cuenta",
                "workshop_type": "learning",
                "is_active": True,
            },
        ]
    )

    with _use_db(db):
        learning_resp = client.get("/api/workshops/rules/1?workshop_type=learning")
        assert learning_resp.status_code == 200
        learning_body = learning_resp.json()
        assert {r["id"] for r in learning_body["data"]} == {10, 11}
        assert learning_body["meta"]["total"] == 2

        telegram_resp = client.get("/api/workshops/rules/1?workshop_type=telegram")
        assert telegram_resp.status_code == 200
        telegram_body = telegram_resp.json()
        assert {r["id"] for r in telegram_body["data"]} == {10, 12}
        assert telegram_body["meta"]["total"] == 2


def test_list_rules_system_factories_account_isolation_returns_403_not_422(client):
    db = _setup_db(
        [
            {
                "id": 20,
                "account_id": 2,
                "rule_type": "tone",
                "rule_text": "Privada cuenta 2",
                "workshop_type": "learning",
                "is_active": True,
            },
        ]
    )
    before = copy.deepcopy(db.store)

    with _use_db(db):
        for factory in ("learning", "telegram"):
            missing = client.get(f"/api/workshops/rules/999?workshop_type={factory}")
            assert missing.status_code == 404, (
                f"Cuenta inexistente con {factory} devolvió {missing.status_code}"
            )

            foreign = client.get(f"/api/workshops/rules/2?workshop_type={factory}")
            assert foreign.status_code == 403, (
                f"Cuenta ajena con {factory} devolvió {foreign.status_code}"
            )

    assert db.store == before


def test_list_rules_rejects_unknown_workshop_type_with_422(client):
    db = _setup_db()

    with _use_db(db):
        resp = client.get("/api/workshops/rules/1?workshop_type=invalid_factory")
        assert resp.status_code == 422
