"""Tests desde spec ("Hermes Mind en las fábricas", AD-17) con adversarial-tests.

Valida que `GET /api/workshops/mind/{account_id}` devuelve un `verb` en español
para las decisiones de los talleres:
- `rapid_panel` (Reacción Rápida) -> "Consultó al panel"
- `stories_sequence` (Stories Diarias) -> "Creó la secuencia"
- `repurposing_piece` (Reciclaje) -> "Reformuló la pieza"
Nunca debe devolverse la clave técnica cruda ("rapid_panel", "stories_sequence", "repurposing_piece")
ni cadenas con guiones bajos o sin traducir en el resumen para la Planta.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User, WorkshopType
from tests.test_workshops import WorkshopFakeSupabase, _WorkshopQuery, _init_db

NOW = datetime.now(timezone.utc)
CURRENT_USER = User(id="user-verbs-1", email="user-verbs@example.com")


class _VerbsWorkshopQuery(_WorkshopQuery):
    def execute(self):
        if self.op in ("insert", "upsert") and self.table == "workshop_sessions":
            if isinstance(self.payload, dict) and "id" not in self.payload:
                self.payload["id"] = str(uuid4())
        return super().execute()


class VerbsMindFakeSupabase(WorkshopFakeSupabase):
    def table(self, name: str) -> _VerbsWorkshopQuery:
        return _VerbsWorkshopQuery(self.store, name)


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


def _setup_verbs_db():
    base = _init_db(1)
    fake = VerbsMindFakeSupabase(base.store)
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": CURRENT_USER.id,
            "id": 1,
        }
    )
    return fake


def test_get_mind_summary_rapid_panel_verb_in_spanish(client):
    """En Reacción Rápida, rapid_panel devuelve un verbo en español (Consultó al panel) y nunca la clave cruda."""
    fake_db = _setup_verbs_db()
    sess_id = str(uuid4())
    substep_id = str(uuid4())

    fake_db.store["workshop_sessions"].append(
        {
            "id": sess_id,
            "account_id": 1,
            "workshop_type": WorkshopType.RAPID_REACTION.value,
            "created_at": (NOW - timedelta(days=2)).isoformat(),
        }
    )
    fake_db.store["workshop_substeps"].append(
        {
            "id": substep_id,
            "session_id": sess_id,
            "step_name": "panel",
        }
    )
    fake_db.store["agent_decisions"].append(
        {
            "id": 901,
            "account_id": 1,
            "substep_id": substep_id,
            "decision_type": "rapid_panel",
            "confidence_score": 0.85,
            "tool_args": {"best": [{"format": "reel", "angle": "Ángulo viral"}]},
            "rationale": "reel: Panel 8.5/10",
            "status": "active",
            "created_at": (NOW - timedelta(days=2)).isoformat(),
        }
    )

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1")
        assert resp.status_code == 200
        rapid = resp.json()["rapid_reaction"]
        assert rapid["latest"] is not None
        assert rapid["latest"]["decision_type"] == "rapid_panel"
        # Invariante: nunca la clave técnica con guiones bajos
        assert rapid["latest"]["verb"] != "rapid_panel"
        assert "_" not in rapid["latest"]["verb"]
        assert rapid["latest"]["verb"] == "Consultó al panel"


def test_get_mind_summary_stories_sequence_verb_in_spanish(client):
    """En Stories Diarias, stories_sequence devuelve un verbo en español (Creó la secuencia) y nunca la clave cruda."""
    fake_db = _setup_verbs_db()
    sess_id = str(uuid4())
    substep_id = str(uuid4())

    fake_db.store["workshop_sessions"].append(
        {
            "id": sess_id,
            "account_id": 1,
            "workshop_type": WorkshopType.DAILY_STORIES.value,
            "created_at": (NOW - timedelta(days=1)).isoformat(),
        }
    )
    fake_db.store["workshop_substeps"].append(
        {
            "id": substep_id,
            "session_id": sess_id,
            "step_name": "sequence",
        }
    )
    fake_db.store["agent_decisions"].append(
        {
            "id": 902,
            "account_id": 1,
            "substep_id": substep_id,
            "decision_type": "stories_sequence",
            "confidence_score": 0.8,
            "tool_args": {"topic": "Consejo del día", "frames": 4},
            "rationale": "Secuencia de 4 frames sobre el tema del día.",
            "status": "active",
            "created_at": (NOW - timedelta(days=1)).isoformat(),
        }
    )

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1")
        assert resp.status_code == 200
        stories = resp.json()["daily_stories"]
        assert stories["latest"] is not None
        assert stories["latest"]["decision_type"] == "stories_sequence"
        assert stories["latest"]["verb"] != "stories_sequence"
        assert "_" not in stories["latest"]["verb"]
        assert stories["latest"]["verb"] == "Creó la secuencia"


def test_get_mind_summary_repurposing_piece_verb_in_spanish(client):
    """En Reciclaje, repurposing_piece devuelve un verbo en español (Reformuló la pieza) y nunca la clave cruda."""
    fake_db = _setup_verbs_db()
    sess_id = str(uuid4())
    substep_id = str(uuid4())

    fake_db.store["workshop_sessions"].append(
        {
            "id": sess_id,
            "account_id": 1,
            "workshop_type": WorkshopType.REPURPOSING_EVERGREEN.value,
            "created_at": (NOW - timedelta(hours=5)).isoformat(),
        }
    )
    fake_db.store["workshop_substeps"].append(
        {
            "id": substep_id,
            "session_id": sess_id,
            "step_name": "piece",
        }
    )
    fake_db.store["agent_decisions"].append(
        {
            "id": 903,
            "account_id": 1,
            "substep_id": substep_id,
            "decision_type": "repurposing_piece",
            "confidence_score": 0.8,
            "tool_args": {"caption": "Caption reciclada"},
            "rationale": "Reformulación a formato reel.",
            "status": "active",
            "created_at": (NOW - timedelta(hours=5)).isoformat(),
        }
    )

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1")
        assert resp.status_code == 200
        repurposing = resp.json()["repurposing_evergreen"]
        assert repurposing["latest"] is not None
        assert repurposing["latest"]["decision_type"] == "repurposing_piece"
        assert repurposing["latest"]["verb"] != "repurposing_piece"
        assert "_" not in repurposing["latest"]["verb"]
        assert repurposing["latest"]["verb"] == "Reformuló la pieza"


def test_get_mind_summary_multiple_workshops_all_verbs_translated_without_underscores(client):
    """Caso límite adversarial: los 3 talleres con decisiones simultáneas devuelven sus verbos en español sin claves crudas."""
    fake_db = _setup_verbs_db()

    workshops_info = [
        (WorkshopType.RAPID_REACTION.value, "panel", "rapid_panel", "Consultó al panel", 911),
        (
            WorkshopType.DAILY_STORIES.value,
            "sequence",
            "stories_sequence",
            "Creó la secuencia",
            912,
        ),
        (
            WorkshopType.REPURPOSING_EVERGREEN.value,
            "piece",
            "repurposing_piece",
            "Reformuló la pieza",
            913,
        ),
    ]

    for w_type, step, dec_type, _, dec_id in workshops_info:
        sess_id = str(uuid4())
        substep_id = str(uuid4())
        fake_db.store["workshop_sessions"].append(
            {
                "id": sess_id,
                "account_id": 1,
                "workshop_type": w_type,
                "created_at": (NOW - timedelta(days=1)).isoformat(),
            }
        )
        fake_db.store["workshop_substeps"].append(
            {
                "id": substep_id,
                "session_id": sess_id,
                "step_name": step,
            }
        )
        fake_db.store["agent_decisions"].append(
            {
                "id": dec_id,
                "account_id": 1,
                "substep_id": substep_id,
                "decision_type": dec_type,
                "confidence_score": 0.8,
                "status": "active",
                "created_at": (NOW - timedelta(days=1)).isoformat(),
            }
        )

    with patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db):
        resp = client.get("/api/workshops/mind/1")
        assert resp.status_code == 200
        data = resp.json()
        for w_type, _, dec_type, expected_verb, dec_id in workshops_info:
            latest = data[w_type]["latest"]
            assert latest is not None
            assert latest["decision_id"] == dec_id
            assert latest["decision_type"] == dec_type
            assert latest["verb"] != dec_type
            assert "_" not in latest["verb"]
            assert latest["verb"] == expected_verb
