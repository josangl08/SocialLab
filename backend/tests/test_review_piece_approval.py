"""
Tests desde spec.md y design.md (adversarial-tests) para la aprobación pieza a pieza
en la Sala de Revisión del Editorial.

Endpoints y servicios bajo prueba:
- POST   /api/workshops/{session_id}/review/pieces/{post_id}/approve
- DELETE /api/workshops/{session_id}/review/pieces/{post_id}/approve
- Integración con descarte: discard_post_slot limpia review_approved
"""

import copy
from typing import Any, Dict, List
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from services.hermes.workshops.review_slot_service import discard_post_slot
from tests.fake_supabase import FakeSupabase

CURRENT_USER = User(id="user-approve-1", email="user1@example.com")
OTHER_USER = User(id="user-approve-2", email="user2@example.com")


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


def _setup_db(
    session_status: str = "review",
    user_id: str = "user-approve-1",
    review_approved: List[int] = None,
) -> FakeSupabase:
    session_id = "sess-appr-100"
    proposal_id = "prop-appr-100"
    return FakeSupabase(
        {
            "instagram_accounts": [{"id": 1, "user_id": user_id}],
            "workshop_sessions": [
                {
                    "id": session_id,
                    "account_id": 1,
                    "status": session_status,
                    "workshop_type": "editorial_planner",
                    "metadata": {
                        "proposal_id": proposal_id,
                        "review_approved": review_approved or [],
                    },
                }
            ],
            "content_proposals": [
                {
                    "id": proposal_id,
                    "account_id": 1,
                    "status": "proposed",
                    "slots": [
                        {"post_id": 1001, "post_type": "post"},
                        {"post_id": 1002, "post_type": "carousel"},
                    ],
                }
            ],
            "posts": [
                {"id": 1001, "status": "draft", "user_id": user_id},
                {"id": 1002, "status": "draft", "user_id": user_id},
            ],
            "workshop_substeps": [
                {
                    "id": "sub-1",
                    "session_id": session_id,
                    "step_key": "produce",
                    "payload": {
                        "post_ids": [1001, 1002],
                        "slots": [{"post_id": 1001}, {"post_id": 1002}],
                    },
                },
                {
                    "id": "sub-2",
                    "session_id": session_id,
                    "step_key": "control",
                    "payload": {"pieces": [{"post_id": 1001}, {"post_id": 1002}]},
                },
            ],
        }
    )


# --- 1. POST approve guarda en metadata.review_approved sin cambiar estados ---


def test_approve_piece_persists_in_session_metadata(client):
    """POST .../pieces/{post_id}/approve añade post_id a metadata.review_approved,
    manteniendo la sesión en 'review' y la propuesta en 'proposed'."""
    fake_db = _setup_db()

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("routes.workshop_routes.admin_supabase", fake_db),
    ):
        resp = client.post("/api/workshops/sess-appr-100/review/pieces/1001/approve")

    assert resp.status_code == 200
    sess = (
        fake_db.table("workshop_sessions").select("*").eq("id", "sess-appr-100").execute().data[0]
    )
    approved = sess.get("metadata", {}).get("review_approved") or []
    assert 1001 in approved
    assert sess["status"] == "review"

    prop = (
        fake_db.table("content_proposals").select("*").eq("id", "prop-appr-100").execute().data[0]
    )
    assert prop["status"] == "proposed"


def test_approve_piece_idempotent(client):
    """Repetir POST approve para la misma pieza no duplica post_id en review_approved."""
    fake_db = _setup_db(review_approved=[1001])

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("routes.workshop_routes.admin_supabase", fake_db),
    ):
        resp = client.post("/api/workshops/sess-appr-100/review/pieces/1001/approve")

    assert resp.status_code == 200
    sess = (
        fake_db.table("workshop_sessions").select("*").eq("id", "sess-appr-100").execute().data[0]
    )
    approved = sess.get("metadata", {}).get("review_approved") or []
    assert approved.count(1001) == 1


# --- 2. DELETE approve quita de metadata.review_approved ---


def test_delete_piece_approval(client):
    """DELETE .../pieces/{post_id}/approve quita el post_id de review_approved."""
    fake_db = _setup_db(review_approved=[1001, 1002])

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("routes.workshop_routes.admin_supabase", fake_db),
    ):
        resp = client.delete("/api/workshops/sess-appr-100/review/pieces/1001/approve")

    assert resp.status_code == 200
    sess = (
        fake_db.table("workshop_sessions").select("*").eq("id", "sess-appr-100").execute().data[0]
    )
    approved = sess.get("metadata", {}).get("review_approved") or []
    assert 1001 not in approved
    assert 1002 in approved


def test_delete_piece_approval_idempotent(client):
    """Quitar la aprobación de una pieza que no estaba aprobada responde 200 (idempotente)."""
    fake_db = _setup_db(review_approved=[1002])

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("routes.workshop_routes.admin_supabase", fake_db),
    ):
        resp = client.delete("/api/workshops/sess-appr-100/review/pieces/1001/approve")

    assert resp.status_code == 200
    sess = (
        fake_db.table("workshop_sessions").select("*").eq("id", "sess-appr-100").execute().data[0]
    )
    approved = sess.get("metadata", {}).get("review_approved") or []
    assert approved == [1002]


# --- 3. Validación de errores (404 / 409) ---


def test_approve_piece_post_not_in_proposal_returns_404(client):
    """Un post_id que no pertenece a los slots de la propuesta devuelve 404."""
    fake_db = _setup_db()

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("routes.workshop_routes.admin_supabase", fake_db),
    ):
        resp = client.post("/api/workshops/sess-appr-100/review/pieces/9999/approve")

    assert resp.status_code == 404


def test_approve_piece_other_user_returns_403(client):
    """Sesión perteneciente a otro usuario responde 403 sin modificar la BD."""
    fake_db = _setup_db(user_id="user-approve-2")
    before = copy.deepcopy(fake_db.store)

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("routes.workshop_routes.admin_supabase", fake_db),
    ):
        resp = client.post("/api/workshops/sess-appr-100/review/pieces/1001/approve")

    assert resp.status_code == 403
    assert fake_db.store == before


def test_approve_piece_session_not_in_review_returns_409(client):
    """Si la sesión no está en estado 'review' (ej. 'stored' o 'running'), devuelve 409."""
    fake_db = _setup_db(session_status="stored")

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("routes.workshop_routes.admin_supabase", fake_db),
    ):
        resp = client.post("/api/workshops/sess-appr-100/review/pieces/1001/approve")

    assert resp.status_code == 409


# --- 4. Descarte de pieza aprobada limpia review_approved ---


def test_discard_approved_piece_cleans_review_approved():
    """Descartar un slot que estaba aprobado lo quita de metadata.review_approved."""
    fake_db = _setup_db(review_approved=[1001, 1002])

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db):
        discard_post_slot(fake_db, "sess-appr-100", "prop-appr-100", 1001)

    sess = (
        fake_db.table("workshop_sessions").select("*").eq("id", "sess-appr-100").execute().data[0]
    )
    approved = sess.get("metadata", {}).get("review_approved") or []
    assert 1001 not in approved
    assert 1002 in approved


# --- 5. Aprobación general funciona con 0, algunas o todas aprobadas ---


def test_full_proposal_approval_works_regardless_of_piece_approvals(client):
    """'Aprobar y pasar a Destino' (continue_session) sigue funcionando sin bloquear aunque 0 piezas estén en review_approved."""
    fake_db = _setup_db(review_approved=[])

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("routes.workshop_routes.admin_supabase", fake_db),
        patch(
            "routes.workshop_routes.continue_session",
            return_value={
                "id": "sess-appr-100",
                "account_id": 1,
                "workshop_type": "editorial_planner",
                "status": "stored",
                "stage": "destination",
            },
        ),
    ):
        resp = client.post("/api/workshops/sess-appr-100/continue", json={})

    assert resp.status_code in (200, 202)
