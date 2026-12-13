"""
Tests desde spec con adversarial-tests para `POST /api/workshops/rules/{id}/activate` (tarea 6.15):
- Reactivar una regla inexistente devuelve 404 Not Found.
- Reactivar una regla de una cuenta de otro usuario devuelve 403 Forbidden y no cambia `is_active`.
- Reactivar una regla inactiva propia devuelve 200 y la deja con `is_active = True`.
"""

import copy
from unittest.mock import patch

from tests.test_workshop_mind_rules import _setup_rules_db


def test_activate_nonexistent_rule_returns_404(client) -> None:
    fake_db = _setup_rules_db()
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/99999/activate")
        assert resp.status_code == 404


def test_activate_other_user_rule_returns_403_without_changing_is_active(client) -> None:
    fake_db = _setup_rules_db()
    # Añadimos una regla inactiva en la cuenta 2 (propiedad de user-2)
    fake_db.store["account_brand_rules"].append(
        {
            "id": 202,
            "account_id": 2,
            "rule_type": "tone",
            "rule_text": "Regla inactiva de cuenta ajena",
            "workshop_type": "rapid_reaction",
            "is_active": False,
        }
    )

    before = copy.deepcopy(fake_db.store)

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/202/activate")
        assert resp.status_code == 403

    assert fake_db.store == before


def test_activate_own_inactive_rule_sets_is_active_true(client) -> None:
    fake_db = _setup_rules_db()
    # Regla 104 en _setup_rules_db pertenece a account_id=1 (user-1) y tiene is_active=False
    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.post("/api/workshops/rules/104/activate")
        assert resp.status_code == 200

        matching = [r for r in fake_db.store["account_brand_rules"] if r["id"] == 104]
        assert len(matching) == 1
        assert matching[0]["is_active"] is True
