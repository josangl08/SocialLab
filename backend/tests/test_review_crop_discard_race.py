"""
Tests desde spec.md y design.md (adversarial-tests) para la carrera entre recorte y descarte
en la Sala de Revisión del Editorial (backend/tests/test_review_crop_discard_race.py).

Casos según tasks.md y design.md (Desviaciones):
1. Si la pieza A se descarta mientras se descarga la foto de Drive de B para recortarla (5-8 s),
   al terminar el recorte A sigue fuera de content_proposals.slots y B tiene su recorte.
2. Si el propio post B es borrado/descartado en ese intervalo, crop_post lanza SlotNotFound
   (HTTP 404 en la ruta) sin escribir ni restaurar la propuesta.
"""

import io
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from routes import workshop_routes
from services.hermes.workshops.review_slot_service import (
    SlotNotFound,
    crop_post,
    discard_post_slot,
)
from tests.fake_supabase import FakeSupabase

CURRENT_USER = User(id="user-race-1", email="user-race@example.com")


def _image_bytes(size=(1000, 3000), color=(120, 80, 200)) -> bytes:
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=95)
    return out.getvalue()


class MockStorageBucket:
    def __init__(self):
        self.files: Dict[str, bytes] = {}

    def upload(self, path: str, data: bytes, options: Any = None):
        self.files[path] = data
        return {"Key": path}

    def get_public_url(self, path: str) -> str:
        return f"https://storage.test/media/{path}"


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


def _setup_race_db():
    session_id = f"sess-race-{uuid4().hex[:8]}"
    proposal_id = f"prop-race-{uuid4().hex[:8]}"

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
                        {"post_id": 101, "drive_file_id": "drive-file-101"},
                        {"post_id": 102, "drive_file_id": "drive-file-102"},
                    ],
                    "post_ids": [101, 102],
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
                        {"post_id": 101, "issues": []},
                        {"post_id": 102, "issues": ["La foto no cabe en el feed: recórtala a 4:5"]},
                    ],
                    "issues": ["Post 102: La foto no cabe en el feed: recórtala a 4:5"],
                },
            },
        ],
        "content_proposals": [
            {
                "id": proposal_id,
                "account_id": 1,
                "status": "pending_approval",
                "slots": [
                    {
                        "post_id": 101,
                        "day": "Monday",
                        "image_id": "drive-file-101",
                        "post_type": "post",
                    },
                    {
                        "post_id": 102,
                        "day": "Wednesday",
                        "image_id": "drive-file-102",
                        "post_type": "post",
                    },
                ],
            }
        ],
        "posts": [
            {
                "id": 101,
                "instagram_account_id": 1,
                "user_id": CURRENT_USER.id,
                "status": "draft",
                "content_format": "post",
                "drive_file_id": "drive-file-101",
                "media_url": None,
            },
            {
                "id": 102,
                "instagram_account_id": 1,
                "user_id": CURRENT_USER.id,
                "status": "draft",
                "content_format": "post",
                "drive_file_id": "drive-file-102",
                "media_url": None,
            },
        ],
    }
    return StorageAwareFakeSupabase(tables), session_id, proposal_id


@pytest.mark.asyncio
async def test_crop_post_race_with_discard_preserves_discarded_slot_removal():
    """
    Si la pieza A (101) se descarta mientras se descarga la foto de B (102),
    al terminar el recorte A sigue fuera de content_proposals.slots y B tiene su recorte.
    """
    fake_db, session_id, proposal_id = _setup_race_db()
    img_data = _image_bytes()

    async def _mock_download(user_id, image_id):
        # Simula la carrera: mientras B descarga su imagen, el usuario descarta A
        discard_post_slot(fake_db, session_id, proposal_id, 101)
        return img_data

    with (
        patch(
            "services.hermes.workshops.review_slot_service.TelegramService._download_drive_image",
            side_effect=_mock_download,
        ),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
    ):
        res = await crop_post(
            fake_db, session_id, proposal_id, post_id=102, anchor=0.5, user_id=CURRENT_USER.id
        )

    assert "media_url" in res

    # Verificación en la propuesta: A (101) debe seguir FUERA de slots
    prop = fake_db.table("content_proposals").select("*").eq("id", proposal_id).execute().data[0]
    slot_pids = [s.get("post_id") for s in prop["slots"]]
    assert 101 not in slot_pids, (
        "El post 101 descartado durante la descarga fue restaurado incorrectamente"
    )
    assert 102 in slot_pids, "El post 102 no quedó en los slots de la propuesta"
    assert len(prop["slots"]) == 1

    # Slot 102 tiene su recorte y source_drive_id
    slot_102 = next(s for s in prop["slots"] if s["post_id"] == 102)
    assert slot_102.get("media_url") == res["media_url"]
    assert slot_102.get("source_drive_id") == "drive-file-102"

    # Post 101 sigue borrado y post 102 actualizado
    p101 = fake_db.table("posts").select("*").eq("id", 101).execute().data
    assert len(p101) == 0
    p102 = fake_db.table("posts").select("*").eq("id", 102).execute().data[0]
    assert p102["media_url"] == res["media_url"]


@pytest.mark.asyncio
async def test_crop_post_deleted_during_download_raises_slot_not_found():
    """
    Si el post pedido para recortar (102) se borra/descarta durante la descarga,
    crop_post debe lanzar SlotNotFound sin escribir ni restaurar la propuesta.
    """
    fake_db, session_id, proposal_id = _setup_race_db()
    img_data = _image_bytes()

    async def _mock_download(user_id, image_id):
        # Simula la carrera: durante la descarga se descarta el post que se intentaba recortar
        discard_post_slot(fake_db, session_id, proposal_id, 102)
        return img_data

    with (
        patch(
            "services.hermes.workshops.review_slot_service.TelegramService._download_drive_image",
            side_effect=_mock_download,
        ),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
    ):
        with pytest.raises(SlotNotFound):
            await crop_post(
                fake_db, session_id, proposal_id, post_id=102, anchor=0.5, user_id=CURRENT_USER.id
            )

    # Invariante: post 102 no debe haber sido restaurado ni en posts ni en slots
    prop = fake_db.table("content_proposals").select("*").eq("id", proposal_id).execute().data[0]
    slot_pids = [s.get("post_id") for s in prop["slots"]]
    assert 102 not in slot_pids
    p102 = fake_db.table("posts").select("*").eq("id", 102).execute().data
    assert len(p102) == 0


def test_crop_route_race_with_discard_via_api(client):
    """
    A nivel de endpoint HTTP: recortar un post mientras otro se descarta
    responde 200 y no restaura el slot descartado en la propuesta.
    """
    fake_db, session_id, proposal_id = _setup_race_db()
    img_data = _image_bytes()

    async def _mock_download(user_id, image_id):
        discard_post_slot(fake_db, session_id, proposal_id, 101)
        return img_data

    with (
        patch(
            "services.hermes.workshops.review_slot_service.TelegramService._download_drive_image",
            side_effect=_mock_download,
        ),
        patch("routes.workshop_routes.admin_supabase", fake_db),
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
    ):
        resp = client.post(
            f"/api/workshops/sessions/{session_id}/posts/102/crop", json={"anchor": 0.5}
        )

    assert resp.status_code == 200
    prop = fake_db.table("content_proposals").select("*").eq("id", proposal_id).execute().data[0]
    slot_pids = [s.get("post_id") for s in prop["slots"]]
    assert 101 not in slot_pids
    assert 102 in slot_pids


def test_crop_route_deleted_during_download_returns_404(client):
    """
    A nivel de endpoint HTTP: si el post a recortar se borra durante la descarga,
    el endpoint responde 404 y no escribe la propuesta.
    """
    fake_db, session_id, proposal_id = _setup_race_db()
    img_data = _image_bytes()

    async def _mock_download(user_id, image_id):
        discard_post_slot(fake_db, session_id, proposal_id, 102)
        return img_data

    with (
        patch(
            "services.hermes.workshops.review_slot_service.TelegramService._download_drive_image",
            side_effect=_mock_download,
        ),
        patch("routes.workshop_routes.admin_supabase", fake_db),
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
    ):
        resp = client.post(
            f"/api/workshops/sessions/{session_id}/posts/102/crop", json={"anchor": 0.5}
        )

    assert resp.status_code == 404
    prop = fake_db.table("content_proposals").select("*").eq("id", proposal_id).execute().data[0]
    slot_pids = [s.get("post_id") for s in prop["slots"]]
    assert 102 not in slot_pids
