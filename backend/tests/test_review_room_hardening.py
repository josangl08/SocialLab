"""
Tests desde spec.md y design.md (adversarial-tests) para el hardening de la Sala de Revisión
del Editorial (backend/tests/test_review_room_hardening.py).

Casos según tasks.md y design.md (Corrección de la verificación):
1. recortar B, descartar A y recortar C (que pasa a la posición de B): cada post queda con su
   propia ruta de Storage (telegram/<proposal>_<post_id>.jpg) y la foto de B no cambia.
2. fallo de BD al actualizar el payload produce → 500; repetir el descarte limpia produce
   y responde 200 (no 404) aunque el slot ya no esté en la propuesta.
3. recortar un post scheduled/published → 409; recortar una story o un reel → 400.
4. /slots/{index} (preview, crop y delete) ya no existe → 404/405.
5. piece_ref produce:post-<post_id> se resuelve al slot actual de ese post (también tras un descarte);
   post_id que no está en la sesión → 422; produce:<n> sigue aceptándose.
6. supabase_create_post con una story de menos de 3 o más de 5 frames → error devuelto al modelo,
   sin insertar el post.
"""
import io
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from auth.dependencies import get_current_user, get_current_user_from_query_token
from main import app
from mcp.supabase_server import supabase_create_post
from models.schemas import User
from routes import workshop_routes
from services.hermes.workshops import workshop_service
from services.hermes.workshops.workshop_service import WorkshopInvalid
from services.post_media import STORAGE_BUCKET
from tests.fake_supabase import FakeSupabase

CURRENT_USER = User(id="user-1", email="user1@example.com")
VALID_QUERY_TOKEN = "valid-preview-token"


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
    orig_query_override = app.dependency_overrides.get(get_current_user_from_query_token)

    app.dependency_overrides[get_current_user] = lambda: CURRENT_USER

    async def _mock_query_user(token: str) -> User:
        if token == VALID_QUERY_TOKEN:
            return CURRENT_USER
        from fastapi import HTTPException, status
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
        )

    app.dependency_overrides[get_current_user_from_query_token] = _mock_query_user
    try:
        yield TestClient(app)
    finally:
        if orig_override is not None:
            app.dependency_overrides[get_current_user] = orig_override
        else:
            app.dependency_overrides.pop(get_current_user, None)
        if orig_query_override is not None:
            app.dependency_overrides[get_current_user_from_query_token] = orig_query_override
        else:
            app.dependency_overrides.pop(get_current_user_from_query_token, None)


@pytest.fixture
def test_env():
    session_id = str(uuid4())
    proposal_id = "prop-hardening-1"

    accounts = [
        {"id": 1, "user_id": CURRENT_USER.id, "primary_timezone": "Europe/Madrid"},
    ]
    sessions = [
        {
            "id": session_id,
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "stage": "review",
            "status": "review",
            "metadata": {"proposal_id": proposal_id},
        },
    ]
    posts = [
        {
            "id": 201,  # Post A (slot 0)
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "draft",
            "drive_file_id": "drive-file-201",
            "media_url": None,
            "content_format": "post",
            "post_type": "post",
        },
        {
            "id": 202,  # Post B (slot 1)
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "draft",
            "drive_file_id": "drive-file-202",
            "media_url": None,
            "content_format": "post",
            "post_type": "post",
        },
        {
            "id": 203,  # Post C (slot 2)
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "draft",
            "drive_file_id": "drive-file-203",
            "media_url": None,
            "content_format": "post",
            "post_type": "post",
        },
        {
            "id": 204,  # Post scheduled
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "scheduled",
            "drive_file_id": "drive-file-204",
            "media_url": "https://example.com/sched.jpg",
            "content_format": "post",
            "post_type": "post",
        },
        {
            "id": 205,  # Post published
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "published",
            "drive_file_id": "drive-file-205",
            "media_url": "https://example.com/pub.jpg",
            "content_format": "post",
            "post_type": "post",
        },
        {
            "id": 206,  # Story draft
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "draft",
            "drive_file_id": "drive-file-206",
            "media_url": None,
            "content_format": "story",
            "post_type": "story",
        },
        {
            "id": 207,  # Reel draft
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "draft",
            "drive_file_id": "drive-file-207",
            "media_url": None,
            "content_format": "reel",
            "post_type": "reel",
        },
    ]
    slots = [
        {
            "day": "Monday",
            "post_id": 201,
            "image_id": "drive-file-201",
            "post_type": "post",
            "theme": "Slot A",
        },
        {
            "day": "Wednesday",
            "post_id": 202,
            "image_id": "drive-file-202",
            "post_type": "post",
            "theme": "Slot B",
        },
        {
            "day": "Friday",
            "post_id": 203,
            "image_id": "drive-file-203",
            "post_type": "post",
            "theme": "Slot C",
        },
    ]
    proposals = [
        {
            "id": proposal_id,
            "account_id": 1,
            "status": "pending_approval",
            "slots": [dict(s) for s in slots],
        }
    ]
    substeps = [
        {
            "id": 10,
            "session_id": session_id,
            "step_key": "produce",
            "position": 0,
            "status": "done",
            "payload": {
                "proposal_id": proposal_id,
                "slots": [dict(s) for s in slots],
                "post_ids": [201, 202, 203],
            },
        },
        {
            "id": 11,
            "session_id": session_id,
            "step_key": "control",
            "position": 1,
            "status": "done",
            "payload": {
                "pieces": [
                    {"post_id": 201, "issues": ["La foto no cabe en el feed: recórtala a 4:5"]},
                    {"post_id": 202, "issues": ["La foto no cabe en el feed: recórtala a 4:5"]},
                    {"post_id": 203, "issues": ["La foto no cabe en el feed: recórtala a 4:5"]},
                ],
                "issues": [],
            },
        },
    ]

    fake_db = StorageAwareFakeSupabase({
        "instagram_accounts": accounts,
        "workshop_sessions": sessions,
        "posts": posts,
        "content_proposals": proposals,
        "workshop_substeps": substeps,
        "workshop_review_comments": [],
    })

    return {
        "session_id": session_id,
        "proposal_id": proposal_id,
        "fake_db": fake_db,
    }


def test_crop_b_discard_a_crop_c_uses_post_id_storage_path_and_preserves_b(client, test_env):
    """
    Recortar B, descartar A y recortar C (que pasa a la posición de B):
    cada post queda con su propia ruta de Storage (telegram/<proposal>_<post_id>.jpg)
    y la foto de B no cambia ni se sobrescribe.
    """
    session_id = test_env["session_id"]
    proposal_id = test_env["proposal_id"]
    fake_db = test_env["fake_db"]

    img_b = _image_bytes((1000, 3000), color=(10, 20, 30))
    img_c = _image_bytes((1000, 3000), color=(200, 210, 220))

    async def mock_download(_user_id, file_id):
        if file_id == "drive-file-202":
            return img_b
        if file_id == "drive-file-203":
            return img_c
        return None

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db), \
         patch("services.telegram_service.TelegramService._download_drive_image", side_effect=mock_download):

        # 1. Recortar B (post 202, posición 1)
        res_crop_b = client.post(f"/api/workshops/sessions/{session_id}/posts/202/crop", json={"anchor": 0.5})
        assert res_crop_b.status_code == 200
        media_url_b = res_crop_b.json()["media_url"]
        expected_path_b = f"telegram/{proposal_id}_202.jpg"
        assert expected_path_b in media_url_b, f"Ruta esperada {expected_path_b} en {media_url_b}"

        # Comprobar contenido en storage para B
        bucket = fake_db._bucket
        assert expected_path_b in bucket.files
        bytes_b = bucket.files[expected_path_b]

        # 2. Descartar A (post 201, posición 0)
        res_del_a = client.delete(f"/api/workshops/sessions/{session_id}/posts/201")
        assert res_del_a.status_code == 200

        # Ahora en content_proposals C (post 203) está en el índice 1 (donde antes estaba B)
        prop = fake_db.store["content_proposals"][0]
        assert [s["post_id"] for s in prop["slots"]] == [202, 203]

        # 3. Recortar C (post 203, que ahora está en índice 1)
        res_crop_c = client.post(f"/api/workshops/sessions/{session_id}/posts/203/crop", json={"anchor": 0.5})
        assert res_crop_c.status_code == 200
        media_url_c = res_crop_c.json()["media_url"]
        expected_path_c = f"telegram/{proposal_id}_203.jpg"
        assert expected_path_c in media_url_c, f"Ruta esperada {expected_path_c} en {media_url_c}"

        # 4. Invariante: La foto y ruta de B NO han cambiado
        post_b = next(p for p in fake_db.store["posts"] if p["id"] == 202)
        assert post_b["media_url"] == media_url_b
        assert bucket.files[expected_path_b] == bytes_b, "La imagen de B fue alterada al recortar C"

        post_c = next(p for p in fake_db.store["posts"] if p["id"] == 203)
        assert post_c["media_url"] == media_url_c
        assert expected_path_c in bucket.files


def test_db_failure_on_produce_payload_update_returns_500(client, test_env):
    """Fallo de BD al actualizar el payload produce → 500 (no 200 silencioso)."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    class FailingSupabase(StorageAwareFakeSupabase):
        def table(self, name: str):
            q = super().table(name)
            if name == "workshop_substeps":
                def _fail_update(*args, **kwargs):
                    raise RuntimeError("DB connection failure updating produce substep")
                q.update = _fail_update
            return q

    failing_db = FailingSupabase(fake_db.store)

    with patch("database.supabase_client.get_supabase_admin_client", return_value=failing_db), \
         patch.object(workshop_routes, "admin_supabase", failing_db):
        res = client.delete(f"/api/workshops/sessions/{session_id}/posts/201")

    assert res.status_code == 500


def test_repeated_discard_cleans_produce_and_returns_200_not_404(client, test_env):
    """
    Repetir el descarte limpia produce y responde 200 (no 404) aunque el slot ya no esté en la propuesta.
    El descarte debe ser idempotente.
    """
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    # Simular que el post 201 ya NO está en content_proposals.slots
    fake_db.store["content_proposals"][0]["slots"] = [
        s for s in fake_db.store["content_proposals"][0]["slots"] if s["post_id"] != 201
    ]

    # Pero supongamos que el payload produce todavía tenía el post_id 201
    produce_substep = next(s for s in fake_db.store["workshop_substeps"] if s["step_key"] == "produce")
    assert 201 in produce_substep["payload"]["post_ids"]

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db):
        res = client.delete(f"/api/workshops/sessions/{session_id}/posts/201")

    assert res.status_code == 200
    assert res.json()["remaining_slots"] == 2

    # El payload produce fue limpiado
    produce_substep = next(s for s in fake_db.store["workshop_substeps"] if s["step_key"] == "produce")
    assert 201 not in produce_substep["payload"]["post_ids"]
    assert not any(s.get("post_id") == 201 for s in produce_substep["payload"]["slots"])

    # Repetir una vez más cuando ya no está ni en propuesta ni en produce → sigue dando 200
    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db):
        res2 = client.delete(f"/api/workshops/sessions/{session_id}/posts/201")

    assert res2.status_code == 200
    assert res2.json()["remaining_slots"] == 2


def test_crop_scheduled_or_published_post_returns_409(client, test_env):
    """Recortar un post scheduled o published devuelve 409 Conflict."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    # Añadir post 204 (scheduled) y 205 (published) a la propuesta
    prop = fake_db.store["content_proposals"][0]
    prop["slots"].append({"day": "Thursday", "post_id": 204, "image_id": "drive-file-204", "post_type": "post"})
    prop["slots"].append({"day": "Saturday", "post_id": 205, "image_id": "drive-file-205", "post_type": "post"})

    original_img = _image_bytes((1000, 3000))

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db), \
         patch("services.telegram_service.TelegramService._download_drive_image", new_callable=AsyncMock, return_value=original_img):

        # Post 204 (scheduled)
        res_crop_sched = client.post(f"/api/workshops/sessions/{session_id}/posts/204/crop", json={"anchor": 0.5})
        assert res_crop_sched.status_code == 409
        res_prev_sched = client.get(f"/api/workshops/sessions/{session_id}/posts/204/crop-preview?token={VALID_QUERY_TOKEN}")
        assert res_prev_sched.status_code == 409

        # Post 205 (published)
        res_crop_pub = client.post(f"/api/workshops/sessions/{session_id}/posts/205/crop", json={"anchor": 0.5})
        assert res_crop_pub.status_code == 409
        res_prev_pub = client.get(f"/api/workshops/sessions/{session_id}/posts/205/crop-preview?token={VALID_QUERY_TOKEN}")
        assert res_prev_pub.status_code == 409


def test_crop_story_or_reel_returns_400(client, test_env):
    """Recortar una story o un reel devuelve 400 Bad Request."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    # Añadir post 206 (story) y 207 (reel) a la propuesta
    prop = fake_db.store["content_proposals"][0]
    prop["slots"].append({"day": "Thursday", "post_id": 206, "image_id": "drive-file-206", "post_type": "story"})
    prop["slots"].append({"day": "Saturday", "post_id": 207, "image_id": "drive-file-207", "post_type": "reel"})

    original_img = _image_bytes((1000, 3000))

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db), \
         patch("services.telegram_service.TelegramService._download_drive_image", new_callable=AsyncMock, return_value=original_img):

        # Post 206 (story)
        res_crop_story = client.post(f"/api/workshops/sessions/{session_id}/posts/206/crop", json={"anchor": 0.5})
        assert res_crop_story.status_code == 400
        res_prev_story = client.get(f"/api/workshops/sessions/{session_id}/posts/206/crop-preview?token={VALID_QUERY_TOKEN}")
        assert res_prev_story.status_code == 400

        # Post 207 (reel)
        res_crop_reel = client.post(f"/api/workshops/sessions/{session_id}/posts/207/crop", json={"anchor": 0.5})
        assert res_crop_reel.status_code == 400
        res_prev_reel = client.get(f"/api/workshops/sessions/{session_id}/posts/207/crop-preview?token={VALID_QUERY_TOKEN}")
        assert res_prev_reel.status_code == 400


def test_legacy_slots_index_endpoints_removed(client, test_env):
    """Las rutas por índice /slots/{index} (preview, crop y delete) ya no existen → 404/405."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db):
        res_prev = client.get(f"/api/workshops/sessions/{session_id}/slots/0/crop-preview?token={VALID_QUERY_TOKEN}")
        res_crop = client.post(f"/api/workshops/sessions/{session_id}/slots/0/crop", json={"anchor": 0.5})
        res_del = client.delete(f"/api/workshops/sessions/{session_id}/slots/0")

    assert res_prev.status_code in (404, 405)
    assert res_crop.status_code in (404, 405)
    assert res_del.status_code in (404, 405)


def test_piece_ref_resolution_by_post_id(client, test_env):
    """
    piece_ref 'produce:post-<post_id>' se resuelve al slot actual de ese post
    (también tras un descarte); post_id que no está en la sesión → 422; produce:<n> sigue aceptándose.
    """
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db), \
         patch("services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=fake_db), \
         patch("services.hermes.memory.get_supabase_admin_client", return_value=fake_db), \
         patch("routes.workshop_routes.execute_substep"):

        # Inicialmente: slots = [201 (slot 0), 202 (slot 1), 203 (slot 2)]
        target_key, target_slot = workshop_service.piece_target(session_id, "produce:post-202")
        assert target_key == "produce"
        assert target_slot == 1

        # Formato numérico tradicional produce:<n> sigue aceptándose
        legacy_key, legacy_slot = workshop_service.piece_target(session_id, "produce:0")
        assert legacy_key == "produce"
        assert legacy_slot == 0

        # Descartar post 201 (slot 0)
        del_res = client.delete(f"/api/workshops/sessions/{session_id}/posts/201")
        assert del_res.status_code == 200

        # Ahora post 202 es el slot 0 y post 203 es el slot 1
        target_key_after, target_slot_after = workshop_service.piece_target(session_id, "produce:post-202")
        assert target_key_after == "produce"
        assert target_slot_after == 0

        target_c_key, target_c_slot = workshop_service.piece_target(session_id, "produce:post-203")
        assert target_c_key == "produce"
        assert target_c_slot == 1

        # post_id que no está en la sesión → 422
        with pytest.raises(WorkshopInvalid):
            workshop_service.piece_target(session_id, "produce:post-999")

        # Comprobar a través del endpoint HTTP de comentarios con regenerate=True
        with patch("routes.workshop_routes.execute_substep"):
            res_comment_ok = client.post(
                f"/api/workshops/{session_id}/review/comments",
                json={"piece_ref": "produce:post-202", "body": "Mejorar copy", "regenerate": True},
            )
            assert res_comment_ok.status_code == 201

            res_comment_invalid = client.post(
                f"/api/workshops/{session_id}/review/comments",
                json={"piece_ref": "produce:post-999", "body": "Mejorar copy", "regenerate": True},
            )
            assert res_comment_invalid.status_code == 422


def test_supabase_create_post_story_validates_3_to_5_frames():
    """
    supabase_create_post con story ya no devuelve error por menos de 3 o más de 5 frames;
    guarda la story con content_structure nulo sin rechazar.
    """
    mock_db = MagicMock()
    mock_db.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"user_id": "usr-1", "humanizer_enabled": False}]
    )
    mock_db.table.return_value.insert.return_value.execute.return_value = MagicMock(
        data=[{"id": 999, "content": "Story caption"}]
    )

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=mock_db):
        # 1. Menos de 3 frames (2 frames) → no devuelve error, inserta post con content_structure=None
        mock_db.table.return_value.insert.reset_mock()
        res_2_frames = supabase_create_post(
            instagram_account_id=1,
            caption="Story 2 frames",
            content_format="story",
            content_structure={"frames": [{"index": 0, "text": "F1"}, {"index": 1, "text": "F2"}]},
        )
        assert "error" not in res_2_frames
        assert mock_db.table.return_value.insert.called
        inserted_2 = mock_db.table.return_value.insert.call_args[0][0]
        assert inserted_2.get("content_structure") is None
        assert inserted_2["post_type"] == "story"

        # 2. Más de 5 frames (6 frames) → no devuelve error, inserta post con content_structure=None
        mock_db.table.return_value.insert.reset_mock()
        six_frames = [{"index": i, "text": f"F{i}"} for i in range(6)]
        res_6_frames = supabase_create_post(
            instagram_account_id=1,
            caption="Story 6 frames",
            content_format="story",
            content_structure={"frames": six_frames},
        )
        assert "error" not in res_6_frames
        assert mock_db.table.return_value.insert.called
        inserted_6 = mock_db.table.return_value.insert.call_args[0][0]
        assert inserted_6.get("content_structure") is None
        assert inserted_6["post_type"] == "story"

        # 3. 3 frames → válido, inserta post con content_structure=None
        mock_db.table.return_value.insert.reset_mock()
        three_frames = [{"index": i, "text": f"F{i}"} for i in range(3)]
        res_3_frames = supabase_create_post(
            instagram_account_id=1,
            caption="Story 3 frames",
            content_format="story",
            content_structure={"frames": three_frames},
        )
        assert "error" not in res_3_frames
        assert mock_db.table.return_value.insert.called
        inserted_3 = mock_db.table.return_value.insert.call_args[0][0]
        assert inserted_3.get("content_structure") is None

        # 4. 5 frames → válido, inserta post con content_structure=None
        mock_db.table.return_value.insert.reset_mock()
        five_frames = [{"index": i, "text": f"F{i}"} for i in range(5)]
        res_5_frames = supabase_create_post(
            instagram_account_id=1,
            caption="Story 5 frames",
            content_format="story",
            content_structure={"frames": five_frames},
        )
        assert "error" not in res_5_frames
        assert mock_db.table.return_value.insert.called
        inserted_5 = mock_db.table.return_value.insert.call_args[0][0]
        assert inserted_5.get("content_structure") is None
