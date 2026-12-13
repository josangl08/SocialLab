"""Tests adversariales de API, resultado (outcome), estadísticas y miniaturas de la Mente (K1: f, g, h, i)."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import inspect
from typing import Any, Dict, List, Optional
from unittest.mock import patch
from uuid import uuid4

import pytest

import database.supabase_client as supabase_client_module
from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase, _Query

NOW = datetime.now(timezone.utc)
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


class _FakeStorageBucket:
    def __init__(self, bucket_name: str) -> None:
        self.bucket_name = bucket_name

    def get_public_url(self, path: str) -> str:
        return f"https://mock.storage.test/storage/v1/object/public/{self.bucket_name}/{path}"

    def create_signed_url(self, path: str, _expires_in: int = 3600) -> Dict[str, str]:
        return {
            "signedURL": f"https://mock.storage.test/storage/v1/object/sign/{self.bucket_name}/{path}"
        }


class _FakeStorage:
    def from_(self, bucket_name: str) -> _FakeStorageBucket:
        return _FakeStorageBucket(bucket_name)


class MindContextFakeSupabase(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.storage = _FakeStorage()

    def table(self, name: str) -> _FlexQuery:
        return _FlexQuery(self.store, name)


def _setup_db() -> MindContextFakeSupabase:
    return MindContextFakeSupabase(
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
            "workshop_sessions": [],
            "workshop_substeps": [],
            "content_proposals": [],
            "posts": [],
            "monthly_campaigns": [],
            "account_brand_rules": [],
            "account_performance_insights": [],
            "agent_memory": [],
            "agent_decisions": [],
            "decision_context_blocks": [],
        }
    )


@contextmanager
def _use_db(db: MindContextFakeSupabase):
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


def _unwrap_stats_items(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("data", "items", "blocks"):
            if isinstance(payload.get(key), list):
                return payload[key]
    raise AssertionError(f"Formato inesperado para context-stats: {payload!r}")


# ---------------------------------------------------------------------------
# (f) Tres rutas de la sección 7 + síncronas (`def`) + aislamiento por cuenta
# ---------------------------------------------------------------------------


def test_mind_context_routes_are_sync_functions():
    import routes.workshop_routes as wr

    mind_routes = [
        route
        for route in wr.router.routes
        if getattr(route, "path", "").startswith("/api/workshops/mind/")
    ]
    paths = {route.path for route in mind_routes}
    assert "/api/workshops/mind/{account_id}/decisions" in paths
    assert "/api/workshops/mind/{account_id}/decisions/{decision_id}/context" in paths
    assert "/api/workshops/mind/{account_id}/context-stats" in paths

    for route in mind_routes:
        assert not inspect.iscoroutinefunction(route.endpoint), (
            f"La ruta {route.path} debe ser def síncrona para no bloquear el event loop"
        )


def test_decisions_endpoint_returns_context_refs_summary_legacy_and_honest_confidence(client):
    db = _setup_db()
    sess_id = str(uuid4())
    db.store["workshop_sessions"].append(
        {
            "id": sess_id,
            "account_id": 1,
            "workshop_type": "rapid_reaction",
            "stage": "destination",
            "status": "dispatched",
        }
    )
    db.store["workshop_substeps"].append(
        {
            "id": 11,
            "session_id": sess_id,
            "step_key": "piece",
        }
    )
    db.store["decision_context_blocks"].extend(
        [
            {
                "id": "blk-perfil",
                "account_id": 1,
                "group": "perfil",
                "source_kind": "profile",
                "source_id": None,
                "title": "Perfil de la cuenta",
                "text": "Voz profesional. Audiencia: pymes.",
                "text_hash": "h1",
            },
            {
                "id": "blk-leccion-1",
                "account_id": 1,
                "group": "leccion",
                "source_kind": "performance_insight",
                "source_id": "30",
                "title": "Reels cortos retienen más",
                "text": "Los reels <20s retienen un 31% más.",
                "text_hash": "h2",
            },
        ]
    )
    db.store["agent_decisions"].extend(
        [
            {
                "id": 101,
                "account_id": 1,
                "substep_id": 11,
                "decision_type": "rapid_piece",
                "status": "active",
                "confidence_source": "none",
                "confidence_score": None,
                "rationale": "Pieza generada.",
                "context_refs": {"perfil": ["blk-perfil"], "leccion": ["blk-leccion-1"]},
                "thumbnail_path": "user-1/decisions/101_160.webp",
                "created_at": (NOW - timedelta(hours=1)).isoformat(),
            },
            {
                "id": 102,
                "account_id": 1,
                "substep_id": 11,
                "decision_type": "rapid_panel",
                "status": "active",
                "confidence_source": "measured",
                "confidence_score": 0.82,
                "rationale": "Panel 8.2/10",
                "context_refs": None,
                "thumbnail_path": None,
                "created_at": (NOW - timedelta(hours=2)).isoformat(),
            },
        ]
    )

    with _use_db(db):
        resp = client.get("/api/workshops/mind/1/decisions?factory=rapid_reaction")
        assert resp.status_code == 200
        by_id = {d["id"]: d for d in resp.json()["data"]}

        d101 = by_id[101]
        assert d101["context"]["recorded"] is True
        assert d101["context"]["groups"]["perfil"] == [
            {"id": "blk-perfil", "title": "Perfil de la cuenta"}
        ]
        assert d101["context"]["groups"]["leccion"] == [
            {"id": "blk-leccion-1", "title": "Reels cortos retienen más"}
        ]
        assert d101["confidence"] is None
        assert d101["confidence_source"] == "none"
        assert d101["outcome"] == "good"
        assert d101["thumbnail_url"] is not None
        assert "101_160.webp" in d101["thumbnail_url"]

        d102 = by_id[102]
        assert d102["context"]["recorded"] is False
        assert d102["context"]["groups"] == {}
        assert d102["confidence"] == pytest.approx(0.82)
        assert d102["confidence_source"] == "measured"
        assert d102["thumbnail_url"] is None

        # Cuenta de otro usuario -> 403
        assert (
            client.get("/api/workshops/mind/2/decisions?factory=rapid_reaction").status_code == 403
        )
        # Cuenta inexistente -> 404
        assert (
            client.get("/api/workshops/mind/999/decisions?factory=rapid_reaction").status_code
            == 404
        )


def test_decision_context_detail_returns_exact_text_and_isolates_accounts(client):
    db = _setup_db()
    sent_iso = (NOW - timedelta(hours=3)).isoformat()
    db.store["decision_context_blocks"].extend(
        [
            {
                "id": "blk-c1",
                "account_id": 1,
                "group": "correccion",
                "source_kind": "brand_rule",
                "source_id": "10",
                "title": "Sin tecnicismos",
                "text": "Evita siglas técnicas en la primera frase.",
                "text_hash": "hc1",
            },
            {
                "id": "blk-other",
                "account_id": 2,
                "group": "material",
                "source_kind": "input",
                "source_id": None,
                "title": "Secreto cuenta 2",
                "text": "Texto privado de la cuenta 2.",
                "text_hash": "ho1",
            },
        ]
    )
    db.store["agent_decisions"].extend(
        [
            {
                "id": 201,
                "account_id": 1,
                "decision_type": "rapid_piece",
                "status": "active",
                "confidence_source": "none",
                "confidence_score": None,
                "rationale": "Pieza generada.",
                "context_refs": {"correccion": ["blk-c1"]},
                "created_at": sent_iso,
            },
            {
                "id": 202,
                "account_id": 1,
                "decision_type": "rapid_panel",
                "status": "active",
                "context_refs": None,
                "created_at": sent_iso,
            },
            {
                "id": 203,
                "account_id": 2,
                "decision_type": "rapid_extract",
                "status": "active",
                "context_refs": {"material": ["blk-other"]},
                "created_at": sent_iso,
            },
        ]
    )

    with _use_db(db):
        ok = client.get("/api/workshops/mind/1/decisions/201/context")
        assert ok.status_code == 200
        body = ok.json()
        assert body["recorded"] is True
        assert body["sent_at"]
        blocks = body["groups"]["correccion"]
        assert len(blocks) == 1
        assert blocks[0]["id"] == "blk-c1"
        assert blocks[0]["title"] == "Sin tecnicismos"
        assert blocks[0]["text"] == "Evita siglas técnicas en la primera frase."
        assert blocks[0]["source_kind"] == "brand_rule"
        assert blocks[0]["source_id"] == "10"

        legacy = client.get("/api/workshops/mind/1/decisions/202/context")
        assert legacy.status_code == 200
        assert legacy.json()["recorded"] is False
        assert legacy.json()["groups"] == {}

        # Decisión de cuenta 2 consultada bajo cuenta 1 -> 404
        assert client.get("/api/workshops/mind/1/decisions/203/context").status_code == 404
        # Decisión inexistente -> 404
        assert client.get("/api/workshops/mind/1/decisions/9999/context").status_code == 404
        # Cuenta ajena -> 403
        assert client.get("/api/workshops/mind/2/decisions/203/context").status_code == 403


# ---------------------------------------------------------------------------
# (g) Cálculo de outcome: bad, good, pending
# ---------------------------------------------------------------------------


def test_outcome_cases_bad_good_and_pending(client):
    db = _setup_db()
    sess_dispatched = str(uuid4())
    sess_review = str(uuid4())

    db.store["workshop_sessions"].extend(
        [
            {
                "id": sess_dispatched,
                "account_id": 1,
                "workshop_type": "editorial_planner",
                "stage": "destination",
                "status": "dispatched",
            },
            {
                "id": sess_review,
                "account_id": 1,
                "workshop_type": "editorial_planner",
                "stage": "review",
                "status": "review",
            },
        ]
    )
    db.store["workshop_substeps"].extend(
        [
            {"id": 1, "session_id": sess_dispatched, "step_key": "produce"},
            {"id": 2, "session_id": sess_review, "step_key": "produce"},
        ]
    )
    db.store["posts"].append(
        {
            "id": 701,
            "instagram_account_id": 1,
            "post_type": "post",
            "content_format": "post",
            "status": "scheduled",
            "scheduled_at": (NOW + timedelta(days=1)).isoformat(),
        }
    )
    db.store["content_proposals"].extend(
        [
            {
                "id": "prop-ok",
                "account_id": 1,
                "status": "approved",
                "week_start": "2026-11-16",
                "slots": [{"day": "Monday", "post_id": 701, "theme": "Vivo"}],
            },
            {
                "id": "prop-rej",
                "account_id": 1,
                "status": "rejected",
                "week_start": "2026-11-09",
                "slots": [{"day": "Monday", "post_id": 702, "theme": "Descartado"}],
            },
        ]
    )
    # Corrección posterior que cita la decisión #304 aunque status siga 'active'
    db.store["agent_memory"].append(
        {
            "id": 88,
            "account_id": 1,
            "role": "correction",
            "content": {
                "edit_type": "HERMES_MIND_OVERRIDE",
                "user_message": "Demasiado largo",
                "resolution": "Usuario anuló la decisión #304 (editorial_slot_caption)",
            },
        }
    )

    db.store["agent_decisions"].extend(
        [
            # bad 1: status overridden
            {
                "id": 301,
                "account_id": 1,
                "substep_id": 1,
                "decision_type": "editorial_slot_caption",
                "status": "overridden",
                "created_at": (NOW - timedelta(minutes=1)).isoformat(),
            },
            # bad 2: status dismissed
            {
                "id": 302,
                "account_id": 1,
                "substep_id": 1,
                "decision_type": "editorial_plan_slot",
                "status": "dismissed",
                "created_at": (NOW - timedelta(minutes=2)).isoformat(),
            },
            # bad 3: pieza descartada (post eliminado + propuesta rechazada)
            {
                "id": 303,
                "account_id": 1,
                "substep_id": 1,
                "decision_type": "supabase_create_post",
                "related_post_id": 702,
                "related_proposal_id": "prop-rej",
                "status": "active",
                "created_at": (NOW - timedelta(minutes=3)).isoformat(),
            },
            # bad 4: corrección posterior que cita #304
            {
                "id": 304,
                "account_id": 1,
                "substep_id": 1,
                "decision_type": "editorial_slot_caption",
                "related_post_id": 701,
                "related_proposal_id": "prop-ok",
                "status": "active",
                "created_at": (NOW - timedelta(minutes=4)).isoformat(),
            },
            # good: activa con pieza viva y sesión despachada
            {
                "id": 305,
                "account_id": 1,
                "substep_id": 1,
                "decision_type": "supabase_create_post",
                "related_post_id": 701,
                "related_proposal_id": "prop-ok",
                "status": "active",
                "created_at": (NOW - timedelta(minutes=5)).isoformat(),
            },
            # pending: sesión esperando en Sala de revisión
            {
                "id": 306,
                "account_id": 1,
                "substep_id": 2,
                "decision_type": "supabase_create_post",
                "related_post_id": 701,
                "status": "active",
                "created_at": (NOW - timedelta(minutes=6)).isoformat(),
            },
        ]
    )

    with _use_db(db):
        resp = client.get("/api/workshops/mind/1/decisions?factory=editorial_planner&limit=20")
        assert resp.status_code == 200
        outcomes = {d["id"]: d["outcome"] for d in resp.json()["data"]}

    assert outcomes[301] == "bad"
    assert outcomes[302] == "bad"
    assert outcomes[303] == "bad"
    assert outcomes[304] == "bad"
    assert outcomes[305] == "good"
    assert outcomes[306] == "pending"


# ---------------------------------------------------------------------------
# (h) context-stats suma bien uses / good / bad por bloque
# ---------------------------------------------------------------------------


def test_context_stats_aggregates_uses_good_bad_by_block_and_factory(client):
    db = _setup_db()
    sess_rr = str(uuid4())
    sess_rr_review = str(uuid4())
    sess_ed = str(uuid4())
    db.store["workshop_sessions"].extend(
        [
            {
                "id": sess_rr,
                "account_id": 1,
                "workshop_type": "rapid_reaction",
                "stage": "destination",
                "status": "dispatched",
            },
            {
                "id": sess_rr_review,
                "account_id": 1,
                "workshop_type": "rapid_reaction",
                "stage": "review",
                "status": "review",
            },
            {
                "id": sess_ed,
                "account_id": 1,
                "workshop_type": "editorial_planner",
                "stage": "destination",
                "status": "dispatched",
            },
        ]
    )
    db.store["workshop_substeps"].extend(
        [
            {"id": 10, "session_id": sess_rr, "step_key": "piece"},
            {"id": 11, "session_id": sess_rr_review, "step_key": "piece"},
            {"id": 20, "session_id": sess_ed, "step_key": "produce"},
        ]
    )
    db.store["decision_context_blocks"].extend(
        [
            {
                "id": "blk-rule",
                "account_id": 1,
                "group": "correccion",
                "source_kind": "brand_rule",
                "source_id": "10",
                "title": "Cerrar siempre con pregunta",
                "text": "Cierra cada caption con una pregunta.",
                "text_hash": "hr",
            },
            {
                "id": "blk-lesson",
                "account_id": 1,
                "group": "leccion",
                "source_kind": "performance_insight",
                "source_id": "30",
                "title": "Reels cortos retienen más",
                "text": "Reels <20s retienen +31%.",
                "text_hash": "hl",
            },
            {
                "id": "blk-invest",
                "account_id": 1,
                "group": "invest",
                "source_kind": "algorithm_directive",
                "source_id": "40",
                "title": "Mezcla de carruseles",
                "text": "Carruseles de 6 láminas duplican guardados.",
                "text_hash": "hi",
            },
        ]
    )
    db.store["agent_decisions"].extend(
        [
            # RR 1: good -> usa blk-rule, blk-lesson, blk-invest
            {
                "id": 401,
                "account_id": 1,
                "substep_id": 10,
                "decision_type": "rapid_piece",
                "status": "active",
                "context_refs": {
                    "correccion": ["blk-rule"],
                    "leccion": ["blk-lesson"],
                    "invest": ["blk-invest"],
                },
                "created_at": (NOW - timedelta(hours=1)).isoformat(),
            },
            # RR 2: bad (overridden) -> usa blk-rule
            {
                "id": 402,
                "account_id": 1,
                "substep_id": 10,
                "decision_type": "rapid_piece",
                "status": "overridden",
                "context_refs": {"correccion": ["blk-rule"]},
                "created_at": (NOW - timedelta(hours=2)).isoformat(),
            },
            # RR 3: bad (dismissed) -> usa blk-rule
            {
                "id": 403,
                "account_id": 1,
                "substep_id": 10,
                "decision_type": "rapid_piece",
                "status": "dismissed",
                "context_refs": {"correccion": ["blk-rule"]},
                "created_at": (NOW - timedelta(hours=3)).isoformat(),
            },
            # RR 4: good -> usa blk-lesson
            {
                "id": 404,
                "account_id": 1,
                "substep_id": 10,
                "decision_type": "rapid_piece",
                "status": "active",
                "context_refs": {"leccion": ["blk-lesson"]},
                "created_at": (NOW - timedelta(hours=4)).isoformat(),
            },
            # RR 5: pending (review) -> usa blk-invest
            {
                "id": 405,
                "account_id": 1,
                "substep_id": 11,
                "decision_type": "rapid_piece",
                "status": "active",
                "context_refs": {"invest": ["blk-invest"]},
                "created_at": (NOW - timedelta(hours=5)).isoformat(),
            },
            # Editorial (otra fábrica): no debe sumarse cuando ?factory=rapid_reaction
            {
                "id": 406,
                "account_id": 1,
                "substep_id": 20,
                "decision_type": "editorial_slot_caption",
                "status": "overridden",
                "context_refs": {"correccion": ["blk-rule"]},
                "created_at": (NOW - timedelta(hours=6)).isoformat(),
            },
        ]
    )

    with _use_db(db):
        resp = client.get("/api/workshops/mind/1/context-stats?factory=rapid_reaction")
        assert resp.status_code == 200
        items = _unwrap_stats_items(resp.json())
        assert (
            client.get("/api/workshops/mind/2/context-stats?factory=rapid_reaction").status_code
            == 403
        )

    by_title = {item["title"]: item for item in items}

    rule_stat = by_title["Cerrar siempre con pregunta"]
    assert rule_stat["group"] == "correccion"
    assert rule_stat["uses"] == 3
    assert rule_stat["good"] == 1
    assert rule_stat["bad"] == 2
    assert set(rule_stat["decision_ids"]) == {401, 402, 403}

    lesson_stat = by_title["Reels cortos retienen más"]
    assert lesson_stat["group"] == "leccion"
    assert lesson_stat["uses"] == 2
    assert lesson_stat["good"] == 2
    assert lesson_stat["bad"] == 0
    assert set(lesson_stat["decision_ids"]) == {401, 404}

    invest_stat = by_title["Mezcla de carruseles"]
    assert invest_stat["group"] == "invest"
    assert invest_stat["uses"] == 2
    assert invest_stat["good"] == 1
    assert invest_stat["bad"] == 0
    assert set(invest_stat["decision_ids"]) == {401, 405}
