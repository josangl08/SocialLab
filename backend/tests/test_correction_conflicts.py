"""Tests adversariales de acciones sobre el contexto y conflictos entre correcciones (K11)."""

from contextlib import contextmanager
import copy
import inspect
from typing import Any, Dict, List
from unittest.mock import patch

import database.supabase_client as supabase_client_module
from models.schemas import User
from services.hermes.memory import extract_rule_from_correction, get_active_brand_rules
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase, _Query

CURRENT_USER = User(id=USER_ID, email="user1@example.com")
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


def _setup_db() -> ConflictFakeSupabase:
    return ConflictFakeSupabase(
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
            "account_brand_rules": [],
            "account_performance_insights": [],
            "agent_memory": [],
            "agent_decisions": [],
            "decision_context_blocks": [],
            "workshop_sessions": [],
            "workshop_substeps": [],
        }
    )


@contextmanager
def _use_db(db: ConflictFakeSupabase):
    prev = supabase_client_module._supabase_admin_client
    supabase_client_module._supabase_admin_client = db
    with (
        patch("services.hermes.memory.get_supabase_admin_client", return_value=db),
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=db),
        patch("routes.workshop_routes.admin_supabase", db),
        patch("routes.agent_routes.get_supabase_admin_client", return_value=db),
        patch("routes.agent_routes.admin_supabase", db),
    ):
        try:
            yield db
        finally:
            supabase_client_module._supabase_admin_client = prev


# ---------------------------------------------------------------------------
# (a) Corrección clasificada conflict: inactiva, pending y fuera de prompts
# ---------------------------------------------------------------------------


def test_a_conflict_correction_inserted_inactive_pending_and_excluded_from_active_rules():
    db = _setup_db()
    db.store["account_brand_rules"].append(
        {
            "id": 50,
            "account_id": 1,
            "rule_type": "tone",
            "rule_text": "Usa siempre tono formal",
            "is_active": True,
            "workshop_type": None,
            "times_applied": 3,
            "confidence": 0.9,
        }
    )

    with (
        _use_db(db),
        patch(
            "services.hermes.memory._classify_correction",
            return_value={
                "rule_type": "tone",
                "rule_text": "Usa tono informal y coloquial",
                "relation": "conflict",
            },
        ),
    ):
        inserted = extract_rule_from_correction(
            1,
            {
                "id": 100,
                "content": {
                    "user_message": "Sé informal",
                    "resolution": "Ajustado",
                },
            },
        )

        assert inserted is not None
        stored_new = next(r for r in db.store["account_brand_rules"] if r["id"] == inserted["id"])
        assert stored_new.get("is_active") is False
        assert stored_new.get("conflicts_with_id") == 50
        assert stored_new.get("conflict_status") == "pending"
        assert stored_new.get("rule_text") == "Usa tono informal y coloquial"

        stored_old = next(r for r in db.store["account_brand_rules"] if r["id"] == 50)
        assert stored_old.get("is_active") is True

        active_rules = get_active_brand_rules(1)
        assert [r["id"] for r in active_rules] == [50]


# ---------------------------------------------------------------------------
# (b) POST /api/workshops/rules/{id}/resolve: replaced, kept_both, cancelled
# ---------------------------------------------------------------------------


def test_b_resolve_rule_endpoint_replaced_kept_both_and_cancelled(client):
    import routes.workshop_routes as wr

    resolve_routes = [
        route
        for route in wr.router.routes
        if getattr(route, "path", "") == "/api/workshops/rules/{rule_id}/resolve"
        and "POST" in getattr(route, "methods", set())
    ]
    assert resolve_routes, "Debe existir POST /api/workshops/rules/{rule_id}/resolve"
    assert not inspect.iscoroutinefunction(resolve_routes[0].endpoint), (
        "La ruta /rules/{rule_id}/resolve debe ser def síncrona para no bloquear el event loop"
    )

    db = _setup_db()
    db.store["account_brand_rules"].extend(
        [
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
        ]
    )

    with _use_db(db):
        # replaced -> activa la nueva, desactiva la antigua
        resp_replaced = client.post(
            "/api/workshops/rules/102/resolve",
            json={"resolution": "replaced"},
        )
        assert resp_replaced.status_code == 200
        r101 = next(r for r in db.store["account_brand_rules"] if r["id"] == 101)
        r102 = next(r for r in db.store["account_brand_rules"] if r["id"] == 102)
        assert r102["is_active"] is True
        assert r102["conflict_status"] == "replaced"
        assert r101["is_active"] is False

        # kept_both -> activa la nueva, deja la antigua activa
        resp_kept = client.post(
            "/api/workshops/rules/202/resolve",
            json={"resolution": "kept_both"},
        )
        assert resp_kept.status_code == 200
        r201 = next(r for r in db.store["account_brand_rules"] if r["id"] == 201)
        r202 = next(r for r in db.store["account_brand_rules"] if r["id"] == 202)
        assert r202["is_active"] is True
        assert r202["conflict_status"] == "kept_both"
        assert r201["is_active"] is True

        # cancelled -> borra la nueva, deja la antigua intacta
        resp_cancelled = client.post(
            "/api/workshops/rules/302/resolve",
            json={"resolution": "cancelled"},
        )
        assert resp_cancelled.status_code == 200
        assert not any(r["id"] == 302 for r in db.store["account_brand_rules"])
        r301 = next(r for r in db.store["account_brand_rules"] if r["id"] == 301)
        assert r301["is_active"] is True


# ---------------------------------------------------------------------------
# (c) Aislamiento por cuenta, idempotencia y 409 en regla sin conflicto
# ---------------------------------------------------------------------------


def test_c_resolve_other_account_idempotent_and_non_conflict_409(client):
    db = _setup_db()
    db.store["account_brand_rules"].extend(
        [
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
            {
                "id": 501,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Máximo 2 párrafos",
                "is_active": True,
            },
            {
                "id": 502,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Captions largos de 5 párrafos",
                "is_active": False,
                "conflicts_with_id": 501,
                "conflict_status": "pending",
            },
            {
                "id": 503,
                "account_id": 1,
                "rule_type": "topic",
                "rule_text": "Casos reales",
                "is_active": True,
            },
            {
                "id": 504,
                "account_id": 1,
                "rule_type": "topic",
                "rule_text": "Tutoriales paso a paso",
                "is_active": False,
                "conflicts_with_id": 503,
                "conflict_status": "pending",
            },
            {
                "id": 601,
                "account_id": 1,
                "rule_type": "tone",
                "rule_text": "Regla sin conflicto",
                "is_active": True,
                "conflicts_with_id": None,
                "conflict_status": None,
            },
        ]
    )

    with _use_db(db):
        # Otra cuenta: rechazado sin modificar estado y sin confundir con ruta inexistente
        before = copy.deepcopy(db.store)
        other_resp = client.post(
            "/api/workshops/rules/402/resolve",
            json={"resolution": "replaced"},
        )
        assert other_resp.status_code == 403
        assert other_resp.json().get("detail") != "Not Found"
        assert db.store == before

        # Regla inexistente -> 404 de negocio (no de routing)
        missing_resp = client.post(
            "/api/workshops/rules/99999/resolve",
            json={"resolution": "replaced"},
        )
        assert missing_resp.status_code == 404
        assert missing_resp.json().get("detail") != "Not Found"

        # Idempotencia en replaced
        first_rep = client.post("/api/workshops/rules/502/resolve", json={"resolution": "replaced"})
        second_rep = client.post(
            "/api/workshops/rules/502/resolve", json={"resolution": "replaced"}
        )
        assert first_rep.status_code == 200
        assert second_rep.status_code == 200
        r501 = next(r for r in db.store["account_brand_rules"] if r["id"] == 501)
        r502 = next(r for r in db.store["account_brand_rules"] if r["id"] == 502)
        assert r502["is_active"] is True
        assert r502["conflict_status"] == "replaced"
        assert r501["is_active"] is False

        # Idempotencia en kept_both
        first_kept = client.post(
            "/api/workshops/rules/504/resolve", json={"resolution": "kept_both"}
        )
        second_kept = client.post(
            "/api/workshops/rules/504/resolve", json={"resolution": "kept_both"}
        )
        assert first_kept.status_code == 200
        assert second_kept.status_code == 200
        r503 = next(r for r in db.store["account_brand_rules"] if r["id"] == 503)
        r504 = next(r for r in db.store["account_brand_rules"] if r["id"] == 504)
        assert r503["is_active"] is True
        assert r504["is_active"] is True
        assert r504["conflict_status"] == "kept_both"

        # Regla sin conflicto -> 409
        no_conflict_resp = client.post(
            "/api/workshops/rules/601/resolve",
            json={"resolution": "replaced"},
        )
        assert no_conflict_resp.status_code == 409


# ---------------------------------------------------------------------------
# (d) Conflicto ya existente (activo, conflicts_with_id, conflict_status NULL)
# ---------------------------------------------------------------------------


def test_d_legacy_active_conflict_with_null_conflict_status_can_be_resolved_and_is_exposed_by_mind_service(
    client,
):
    db = _setup_db()
    db.store["account_brand_rules"].extend(
        [
            {
                "id": 701,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Captions cortos",
                "is_active": True,
                "workshop_type": None,
            },
            {
                "id": 702,
                "account_id": 1,
                "rule_type": "format",
                "rule_text": "Captions largos de 5 párrafos",
                "is_active": True,
                "conflicts_with_id": 701,
                "conflict_status": None,
                "workshop_type": None,
            },
            {
                "id": 703,
                "account_id": 1,
                "rule_type": "tone",
                "rule_text": "Tono técnico",
                "is_active": True,
                "workshop_type": None,
            },
            {
                "id": 704,
                "account_id": 1,
                "rule_type": "tone",
                "rule_text": "Tono coloquial",
                "is_active": True,
                "conflicts_with_id": 703,
                "conflict_status": None,
                "workshop_type": None,
            },
        ]
    )

    with _use_db(db):
        list_resp = client.get("/api/workshops/rules/1")
        assert list_resp.status_code == 200
        rules_data = list_resp.json()["data"]
        listed_702 = next(r for r in rules_data if r["id"] == 702)
        assert "conflict_status" in listed_702
        assert listed_702["conflict_status"] is None
        assert isinstance(listed_702.get("conflicts_with"), dict)
        assert listed_702["conflicts_with"].get("id") == 701
        assert listed_702["conflicts_with"].get("rule_text") == "Captions cortos"

        resp_replace = client.post(
            "/api/workshops/rules/702/resolve",
            json={"resolution": "replaced"},
        )
        assert resp_replace.status_code == 200
        r701 = next(r for r in db.store["account_brand_rules"] if r["id"] == 701)
        r702 = next(r for r in db.store["account_brand_rules"] if r["id"] == 702)
        assert r702["is_active"] is True
        assert r702["conflict_status"] == "replaced"
        assert r701["is_active"] is False

        resp_cancel = client.post(
            "/api/workshops/rules/704/resolve",
            json={"resolution": "cancelled"},
        )
        assert resp_cancel.status_code == 200
        assert not any(r["id"] == 704 for r in db.store["account_brand_rules"])
        r703 = next(r for r in db.store["account_brand_rules"] if r["id"] == 703)
        assert r703["is_active"] is True


# ---------------------------------------------------------------------------
# (e) reinforce y new no cambian
# ---------------------------------------------------------------------------


def test_e_reinforce_and_new_corrections_remain_unchanged():
    db = _setup_db()
    db.store["account_brand_rules"].append(
        {
            "id": 801,
            "account_id": 1,
            "rule_type": "tone",
            "rule_text": "Tono profesional",
            "is_active": True,
            "workshop_type": None,
            "times_applied": 2,
            "confidence": 0.8,
        }
    )

    with _use_db(db):
        with patch(
            "services.hermes.memory._classify_correction",
            return_value={
                "rule_type": "format",
                "rule_text": "Usar listas numeradas",
                "relation": "new",
            },
        ):
            new_rule = extract_rule_from_correction(
                1,
                {"id": 201, "content": {"user_message": "Usa listas", "resolution": "Hecho"}},
            )
            assert new_rule is not None
            stored_new = next(
                r for r in db.store["account_brand_rules"] if r["id"] == new_rule["id"]
            )
            assert stored_new.get("is_active") is not False
            assert stored_new.get("conflicts_with_id") is None
            assert stored_new.get("conflict_status") is None
            assert (
                next(r for r in db.store["account_brand_rules"] if r["id"] == 801)["is_active"]
                is True
            )

        with patch(
            "services.hermes.memory._classify_correction",
            return_value={
                "rule_type": "tone",
                "rule_text": "Tono muy profesional",
                "relation": "reinforce",
            },
        ):
            reinforced = extract_rule_from_correction(
                1,
                {"id": 202, "content": {"user_message": "Más profesional", "resolution": "Hecho"}},
            )
            assert reinforced is not None
            stored_reinf = next(
                r for r in db.store["account_brand_rules"] if r["id"] == reinforced["id"]
            )
            assert stored_reinf.get("previous_version_id") == 801
            assert stored_reinf.get("is_active") is not False
            assert stored_reinf.get("conflicts_with_id") is None
            assert stored_reinf.get("conflict_status") is None
            assert (
                next(r for r in db.store["account_brand_rules"] if r["id"] == 801)["is_active"]
                is False
            )


# ---------------------------------------------------------------------------
# (f) La respuesta de /api/agent/... de append_correction incluye conflict
# ---------------------------------------------------------------------------


def test_f_override_decision_response_includes_conflict_with_contradicted_rule(client):
    db = _setup_db()
    db.store["account_brand_rules"].append(
        {
            "id": 901,
            "account_id": 1,
            "rule_type": "format",
            "rule_text": "Sin emojis en el gancho",
            "is_active": True,
            "workshop_type": "rapid_reaction",
            "times_applied": 4,
            "confidence": 0.9,
        }
    )
    db.store["agent_decisions"].append(
        {
            "id": 42,
            "account_id": 1,
            "decision_type": "rapid_piece",
            "status": "active",
        }
    )

    with (
        _use_db(db),
        patch(
            "services.hermes.memory._classify_correction",
            return_value={
                "rule_type": "format",
                "rule_text": "Usa 3 emojis en el gancho",
                "relation": "conflict",
            },
        ),
    ):
        resp = client.post(
            "/api/agent/decisions/42/override",
            json={
                "user_message": "Pon 3 emojis en el gancho",
                "workshop_type": "rapid_reaction",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body.get("overridden") is True
        conflict = body.get("conflict")
        assert isinstance(conflict, dict), (
            "La respuesta debe incluir 'conflict' cuando la corrección contradice una regla"
        )
        assert (conflict.get("id") or conflict.get("rule_id")) is not None
        contradicted = (
            conflict.get("conflicts_with")
            if isinstance(conflict.get("conflicts_with"), dict)
            else conflict
        )
        assert contradicted.get("id") == 901 or conflict.get("conflicts_with_id") == 901
        assert "Sin emojis en el gancho" in str(conflict)


# ---------------------------------------------------------------------------
# (g) Regresión: POST /performance-insights/{id}/dismiss idempotente y 409 Radar
# ---------------------------------------------------------------------------


def test_g_dismiss_performance_insight_remains_idempotent_and_rejects_algorithm_directive_with_409(
    client,
):
    db = _setup_db()
    db.store["account_performance_insights"].extend(
        [
            {
                "id": 30,
                "account_id": 1,
                "insight_type": "format_traction",
                "status": "approved",
                "metrics_payload": {"delta_pct": 25.0},
            },
            {
                "id": 40,
                "account_id": 1,
                "insight_type": "algorithm_directive",
                "status": "approved",
                "metrics_payload": {},
            },
        ]
    )

    with _use_db(db):
        first = client.post("/api/agent/performance-insights/30/dismiss")
        assert first.status_code == 200
        assert first.json() == {"dismissed": True}
        assert db.store["account_performance_insights"][0]["status"] == "discarded"

        second = client.post("/api/agent/performance-insights/30/dismiss")
        assert second.status_code == 200
        assert second.json() == {"dismissed": True}
        assert db.store["account_performance_insights"][0]["status"] == "discarded"

        radar_resp = client.post("/api/agent/performance-insights/40/dismiss")
        assert radar_resp.status_code == 409
        assert db.store["account_performance_insights"][1]["status"] == "approved"
