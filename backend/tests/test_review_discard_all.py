"""
Tests desde spec.md (adversarial-tests) para el descarte completo de piezas
en la Sala de Revisión del Editorial (backend/tests/test_review_discard_all.py).

Casos según tasks.md y spec.md (Requisito: Descartar):
- Descartar una a una todas las piezas de la propuesta deja la propuesta con status 'rejected'.
- Después, "Aprobar y pasar a Destino" (POST /api/workshops/{id}/continue) no programa nada,
  no responde 500 y la sesión queda 'discarded'.
"""

from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from routes import workshop_routes
from services.hermes.workshops.review_slot_service import discard_post_slot
from tests.fake_supabase import FakeSupabase

CURRENT_USER = User(id="user-discard-all-1", email="discard-all@example.com")


class MockStorageBucket:
    def __init__(self):
        self.files: Dict[str, bytes] = {}

    def upload(self, path: str, data: bytes, options: Any = None):
        self.files[path] = data
        return {"Key": path}

    def get_public_url(self, path: str) -> str:
        return f"https://storage.test/media/{path}"

    def remove(self, paths: List[str]):
        for p in paths:
            self.files.pop(p, None)


class StorageAwareFakeSupabase(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self._bucket = MockStorageBucket()

    @property
    def storage(self):
        m = MagicMock()
        m.from_.return_value = self._bucket
        return m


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


def _setup_discard_all_db():
    session_id = f"sess-da-{uuid4().hex[:8]}"
    proposal_id = f"prop-da-{uuid4().hex[:8]}"

    tables = {
        "instagram_accounts": [
            {"id": 1, "user_id": CURRENT_USER.id, "primary_timezone": "Europe/Madrid"}
        ],
        "workshop_sessions": [
            {
                "id": session_id,
                "account_id": 1,
                "workshop_type": "editorial_planner",
                "stage": "review",
                "status": "review",
                "metadata": {"proposal_id": proposal_id},
            }
        ],
        "workshop_substeps": [
            {
                "id": 1,
                "session_id": session_id,
                "step_key": "produce",
                "position": 3,
                "status": "done",
                "payload": {
                    "slots": [
                        {"post_id": 301, "drive_file_id": "d-301"},
                        {"post_id": 302, "drive_file_id": "d-302"},
                    ],
                    "post_ids": [301, 302],
                },
            },
            {
                "id": 2,
                "session_id": session_id,
                "step_key": "control",
                "position": 4,
                "status": "done",
                "payload": {
                    "pieces": [
                        {"post_id": 301, "issues": []},
                        {"post_id": 302, "issues": []},
                    ],
                    "issues": [],
                },
            },
        ],
        "content_proposals": [
            {
                "id": proposal_id,
                "account_id": 1,
                "status": "pending_approval",
                "slots": [
                    {"post_id": 301, "day": "Monday", "image_id": "d-301", "post_type": "post"},
                    {"post_id": 302, "day": "Wednesday", "image_id": "d-302", "post_type": "post"},
                ],
            }
        ],
        "posts": [
            {
                "id": 301,
                "instagram_account_id": 1,
                "user_id": CURRENT_USER.id,
                "status": "draft",
                "content_format": "post",
                "drive_file_id": "d-301",
                "scheduled_at": "2026-11-16T10:00:00Z",
            },
            {
                "id": 302,
                "instagram_account_id": 1,
                "user_id": CURRENT_USER.id,
                "status": "draft",
                "content_format": "post",
                "drive_file_id": "d-302",
                "scheduled_at": "2026-11-18T10:00:00Z",
            },
        ],
    }
    return StorageAwareFakeSupabase(tables), session_id, proposal_id


def test_discard_slots_one_by_one_leaves_proposal_rejected(client):
    """
    Descartar una a una todas las piezas deja la propuesta 'rejected' y sus borradores eliminados.
    """
    fake_db, session_id, proposal_id = _setup_discard_all_db()

    with (
        patch("routes.workshop_routes.admin_supabase", fake_db),
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
    ):
        # 1. Descartar la primera pieza (301)
        resp1 = client.delete(f"/api/workshops/sessions/{session_id}/posts/301")
        assert resp1.status_code == 200
        prop_after_1 = (
            fake_db.table("content_proposals").select("*").eq("id", proposal_id).execute().data[0]
        )
        assert prop_after_1["status"] == "pending_approval"
        assert len(prop_after_1["slots"]) == 1

        # 2. Descartar la segunda pieza (302) -> se agotan los slots
        resp2 = client.delete(f"/api/workshops/sessions/{session_id}/posts/302")
        assert resp2.status_code == 200
        prop_after_2 = (
            fake_db.table("content_proposals").select("*").eq("id", proposal_id).execute().data[0]
        )
        assert prop_after_2["status"] == "rejected", "La propuesta con 0 slots debe quedar rejected"
        assert len(prop_after_2["slots"]) == 0

        # Invariante: todos los borradores fueron borrados
        posts_left = fake_db.table("posts").select("*").in_("id", [301, 302]).execute().data
        assert len(posts_left) == 0


def test_continue_after_discarding_all_slots_does_not_schedule_and_leaves_session_discarded(client):
    """
    Tras descartar todas las piezas, "Aprobar y pasar a Destino" (POST /api/workshops/{id}/continue)
    no programa nada, no responde 500 y la sesión queda 'discarded'.
    """
    fake_db, session_id, proposal_id = _setup_discard_all_db()

    with (
        patch("routes.workshop_routes.admin_supabase", fake_db),
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
    ):
        client.delete(f"/api/workshops/sessions/{session_id}/posts/301")
        client.delete(f"/api/workshops/sessions/{session_id}/posts/302")

        resp_continue = client.post(f"/api/workshops/{session_id}/continue", json={})
        # No responde 500
        assert resp_continue.status_code in (200, 202, 409)

        # Verificar que no se programó nada
        scheduled_posts = (
            fake_db.table("posts").select("*").eq("status", "scheduled").execute().data
        )
        assert len(scheduled_posts) == 0

        # La sesión queda discarded
        sess = fake_db.table("workshop_sessions").select("*").eq("id", session_id).execute().data[0]
        assert sess["status"] == "discarded", (
            f"La sesión debió quedar discarded pero está en status: {sess['status']}"
        )
