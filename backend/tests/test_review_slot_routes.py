"""
Tests desde spec.md y design.md (adversarial-tests) para los endpoints de recorte y descarte
por post_id en la Sala de Revisión del Editorial (backend/routes/workshop_routes.py).

Contrato acordado (design.md / tasks.md):
- GET  /api/workshops/sessions/{session_id}/posts/{post_id}/crop-preview?anchor=0.5
- POST /api/workshops/sessions/{session_id}/posts/{post_id}/crop body: {"anchor": 0.5}
- DELETE /api/workshops/sessions/{session_id}/posts/{post_id}

Invariantes y casos críticos:
1. Descartar dos piezas seguidas (la primera y la siguiente) borra exactamente esos dos borradores
   y deja los demás; el payload produce de la sesión y la propuesta quedan con los mismos slots.
2. Recortar tras un descarte actualiza el post pedido, no el de la posición vecina.
3. post_id que no está en la propuesta → 404; sesión de otro usuario → 404/403; post programado
   o publicado no se borra.
4. Fallo de BD al actualizar la propuesta → 500 (no 200 silencioso).
5. Aceptar el recorte quita la incidencia de tamaño de esa pieza en el payload control.
6. Sin artificios: no depende de _find_session_setup_in_frames ni comprobaciones MagicMock.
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
from models.schemas import User
from routes import workshop_routes
from services.post_media import image_size
from tests.fake_supabase import FakeSupabase

CURRENT_USER = User(id="user-1", email="user1@example.com")
OTHER_USER = User(id="user-2", email="user2@example.com")

VALID_QUERY_TOKEN = "valid-preview-token"
OTHER_USER_QUERY_TOKEN = "other-preview-token"
INVALID_QUERY_TOKEN = "invalid-preview-token"


def _image_bytes(size=(1000, 3000), color=(120, 80, 200)) -> bytes:
    """Imagen con relación 1:3 (más alta que 4:5), que exige recorte al feed."""
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=95)
    return out.getvalue()


class MockStorageBucket:
    def __init__(self):
        self.files = {}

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
        if token == OTHER_USER_QUERY_TOKEN:
            return OTHER_USER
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
    proposal_id = str(uuid4())

    accounts = [
        {"id": 1, "user_id": CURRENT_USER.id, "primary_timezone": "Europe/Madrid"},
        {"id": 2, "user_id": OTHER_USER.id, "primary_timezone": "Europe/Madrid"},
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
        {
            "id": "other-user-session",
            "account_id": 2,
            "workshop_type": "editorial_planner",
            "stage": "review",
            "status": "review",
            "metadata": {"proposal_id": "other-prop"},
        },
    ]
    posts = [
        {
            "id": 101,
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "draft",
            "drive_file_id": "drive-file-101",
            "media_url": None,
        },
        {
            "id": 102,
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "draft",
            "drive_file_id": "drive-file-102",
            "media_url": None,
        },
        {
            "id": 103,
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "draft",
            "drive_file_id": "drive-file-103",
            "media_url": None,
        },
        {
            "id": 104,
            "instagram_account_id": 1,
            "user_id": CURRENT_USER.id,
            "status": "scheduled",
            "drive_file_id": "drive-file-104",
            "media_url": "https://example.com/sched.jpg",
        },
    ]
    slots = [
        {
            "day": "Monday",
            "post_id": 101,
            "image_id": "drive-file-101",
            "post_type": "post",
            "theme": "Slot 1 tema",
        },
        {
            "day": "Wednesday",
            "post_id": 102,
            "image_id": "drive-file-102",
            "post_type": "post",
            "theme": "Slot 2 tema",
        },
        {
            "day": "Friday",
            "post_id": 103,
            "image_id": "drive-file-103",
            "post_type": "post",
            "theme": "Slot 3 tema",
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
            "id": 1,
            "session_id": session_id,
            "step_key": "produce",
            "status": "done",
            "payload": {
                "proposal_id": proposal_id,
                "slots": [dict(s) for s in slots],
                "post_ids": [101, 102, 103],
            },
        },
        {
            "id": 2,
            "session_id": session_id,
            "step_key": "control",
            "status": "done",
            "payload": {
                "pieces": [
                    {
                        "post_id": 101,
                        "issues": ["La foto no cabe en el feed: recórtala a 4:5", "Sin hora de publicación"],
                    },
                    {
                        "post_id": 102,
                        "issues": ["La foto no cabe en el feed: recórtala a 4:5"],
                    },
                    {
                        "post_id": 103,
                        "issues": [],
                    },
                ],
                "issues": [
                    "Post 101: La foto no cabe en el feed: recórtala a 4:5",
                    "Post 101: Sin hora de publicación",
                    "Post 102: La foto no cabe en el feed: recórtala a 4:5",
                ],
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


def test_crop_preview_by_post_id_returns_jpeg_respecting_anchor(client, test_env):
    """GET /posts/{post_id}/crop-preview devuelve un JPEG con la proporción del feed y refleja anchor."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]
    original_img = _image_bytes((1000, 3000))

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db), \
         patch("services.telegram_service.TelegramService._download_drive_image", new_callable=AsyncMock, return_value=original_img):
        res1 = client.get(f"/api/workshops/sessions/{session_id}/posts/101/crop-preview?token={VALID_QUERY_TOKEN}&anchor=0.0")
        res2 = client.get(f"/api/workshops/sessions/{session_id}/posts/101/crop-preview?token={VALID_QUERY_TOKEN}&anchor=1.0")

        # Casos adversariales de autenticación por ?token=:
        # sin token → no 200
        res_no_token = client.get(f"/api/workshops/sessions/{session_id}/posts/101/crop-preview?anchor=0.5")
        # token inválido → 401
        res_invalid_token = client.get(
            f"/api/workshops/sessions/{session_id}/posts/101/crop-preview?token={INVALID_QUERY_TOKEN}&anchor=0.5"
        )
        # solo con la cabecera Authorization (sin ?token=) → no 200 (la <img> del navegador no manda cabecera)
        res_header_only = client.get(
            f"/api/workshops/sessions/{session_id}/posts/101/crop-preview?anchor=0.5",
            headers={"Authorization": "Bearer some-token"},
        )
        # token de otro usuario → 404
        res_other_token = client.get(
            f"/api/workshops/sessions/{session_id}/posts/101/crop-preview?token={OTHER_USER_QUERY_TOKEN}&anchor=0.5"
        )

    assert res1.status_code == 200
    assert res1.headers["content-type"] == "image/jpeg"
    w1, h1 = image_size(res1.content)
    assert abs((w1 / h1) - 0.8) < 0.05
    assert max(w1, h1) <= 1600

    assert res2.status_code == 200
    assert res1.content != res2.content

    assert res_no_token.status_code != 200
    assert res_invalid_token.status_code == 401
    assert res_header_only.status_code != 200
    assert res_other_token.status_code == 404


def test_crop_by_post_id_uploads_and_updates_post_and_slot(client, test_env):
    """POST /posts/{post_id}/crop sube a Storage, actualiza post y slot y guarda source_drive_id."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]
    original_img = _image_bytes((1000, 3000))

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db), \
         patch("services.telegram_service.TelegramService._download_drive_image", new_callable=AsyncMock, return_value=original_img):
        res = client.post(f"/api/workshops/sessions/{session_id}/posts/101/crop", json={"anchor": 0.5})

    assert res.status_code == 200
    data = res.json()
    assert "media_url" in data
    assert "telegram/" in data["media_url"]

    # Post actualizado en BD
    post_row = next(p for p in fake_db.store["posts"] if p["id"] == 101)
    assert post_row["media_url"] == data["media_url"]
    assert post_row["drive_file_id"] is None

    # Slot de la propuesta actualizado
    prop = fake_db.store["content_proposals"][0]
    slot = next(s for s in prop["slots"] if s["post_id"] == 101)
    assert slot["source_drive_id"] == "drive-file-101"
    assert slot["image_id"] is None
    assert slot["media_url"] == data["media_url"]


def test_crop_by_post_id_removes_size_issue_from_control_payload(client, test_env):
    """Aceptar el recorte quita la incidencia de tamaño de esa pieza en el payload control."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]
    original_img = _image_bytes((1000, 3000))

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db), \
         patch("services.telegram_service.TelegramService._download_drive_image", new_callable=AsyncMock, return_value=original_img):
        res = client.post(f"/api/workshops/sessions/{session_id}/posts/101/crop", json={"anchor": 0.5})

    assert res.status_code == 200

    # Comprobar el substep de control
    control_substep = next(s for s in fake_db.store["workshop_substeps"] if s["step_key"] == "control")
    payload = control_substep["payload"]
    piece_101 = next(p for p in payload["pieces"] if p["post_id"] == 101)
    # Se eliminó la incidencia de tamaño, pero se conserva la otra
    assert not any("no cabe en el feed" in i for i in piece_101["issues"])
    assert "Sin hora de publicación" in piece_101["issues"]

    # La pieza 102 no fue recortada, conserva su incidencia
    piece_102 = next(p for p in payload["pieces"] if p["post_id"] == 102)
    assert any("no cabe en el feed" in i for i in piece_102["issues"])


def test_crop_after_discard_updates_target_post_not_neighbor(client, test_env):
    """Recortar tras un descarte actualiza el post pedido, no el de la posición vecina."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]
    original_img = _image_bytes((1000, 3000))

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db), \
         patch("services.telegram_service.TelegramService._download_drive_image", new_callable=AsyncMock, return_value=original_img):
        # Descartar primero el post 101
        del_res = client.delete(f"/api/workshops/sessions/{session_id}/posts/101")
        assert del_res.status_code == 200

        # Ahora recortar post 102
        crop_res = client.post(f"/api/workshops/sessions/{session_id}/posts/102/crop", json={"anchor": 0.5})
        assert crop_res.status_code == 200

    # Post 102 recibió media_url
    post_102 = next(p for p in fake_db.store["posts"] if p["id"] == 102)
    assert post_102["media_url"] is not None

    # Post 103 sigue intacto sin media_url
    post_103 = next(p for p in fake_db.store["posts"] if p["id"] == 103)
    assert post_103["media_url"] is None
    assert post_103["drive_file_id"] == "drive-file-103"


def test_delete_two_consecutive_slots_cleans_posts_and_both_payloads(client, test_env):
    """Descartar dos piezas seguidas borra exactamente esos dos borradores y deja los demás;

    el payload produce de la sesión y la propuesta quedan con los mismos slots.
    """
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db):
        res1 = client.delete(f"/api/workshops/sessions/{session_id}/posts/101")
        assert res1.status_code == 200
        assert res1.json()["remaining_slots"] == 2

        res2 = client.delete(f"/api/workshops/sessions/{session_id}/posts/102")
        assert res2.status_code == 200
        assert res2.json()["remaining_slots"] == 1

    # Borradores 101 y 102 eliminados de posts; 103 sigue existiendo
    post_ids = [p["id"] for p in fake_db.store["posts"]]
    assert 101 not in post_ids
    assert 102 not in post_ids
    assert 103 in post_ids

    # content_proposals solo conserva slot de 103
    prop = fake_db.store["content_proposals"][0]
    prop_post_ids = [s["post_id"] for s in prop["slots"]]
    assert prop_post_ids == [103]

    # workshop_substeps produce tiene los mismos slots y post_ids
    produce_substep = next(s for s in fake_db.store["workshop_substeps"] if s["step_key"] == "produce")
    produce_payload = produce_substep["payload"]
    assert produce_payload["post_ids"] == [103]
    assert [s["post_id"] for s in produce_payload["slots"]] == [103]


def test_delete_all_slots_marks_proposal_rejected(client, test_env):
    """Al descartar todos los slots de la propuesta, la propuesta queda rechazada."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    # Reducir a solo 1 slot
    fake_db.store["content_proposals"][0]["slots"] = [
        {"day": "Monday", "post_id": 101, "image_id": "drive-file-101", "post_type": "post"}
    ]
    produce = next(s for s in fake_db.store["workshop_substeps"] if s["step_key"] == "produce")
    produce["payload"]["slots"] = [fake_db.store["content_proposals"][0]["slots"][0]]
    produce["payload"]["post_ids"] = [101]

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db):
        res = client.delete(f"/api/workshops/sessions/{session_id}/posts/101")

    assert res.status_code == 200
    assert res.json()["remaining_slots"] == 0

    prop = fake_db.store["content_proposals"][0]
    assert prop["status"] == "rejected"
    assert prop.get("resolved_at") is not None


def test_delete_post_never_deletes_published_or_scheduled_post(client, test_env):
    """Invariante: si el post asociado está scheduled o published, no se borra de posts."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    # Post 104 está scheduled, añadirlo como slot
    fake_db.store["content_proposals"][0]["slots"].append(
        {"day": "Friday", "post_id": 104, "image_id": "drive-file-104", "post_type": "post"}
    )

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db):
        res = client.delete(f"/api/workshops/sessions/{session_id}/posts/104")

    # Post 104 NO se ha borrado de posts
    assert any(p["id"] == 104 for p in fake_db.store["posts"])


def test_post_not_in_proposal_returns_404(client, test_env):
    """post_id que no está en la propuesta devuelve 404."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db):
        res_preview = client.get(f"/api/workshops/sessions/{session_id}/posts/999/crop-preview?token={VALID_QUERY_TOKEN}")
        res_crop = client.post(f"/api/workshops/sessions/{session_id}/posts/999/crop", json={"anchor": 0.5})
        res_del = client.delete(f"/api/workshops/sessions/{session_id}/posts/999")

    assert res_preview.status_code == 404
    assert res_crop.status_code == 404
    assert res_del.status_code == 404


def test_session_isolation_other_user_returns_404_or_403(client, test_env):
    """Una sesión de otro usuario es rechazada (404 o 403) sin acceder a sus slots."""
    other_session_id = "other-user-session"
    fake_db = test_env["fake_db"]

    with patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db), \
         patch.object(workshop_routes, "admin_supabase", fake_db):
        res_preview = client.get(f"/api/workshops/sessions/{other_session_id}/posts/101/crop-preview?token={VALID_QUERY_TOKEN}")
        res_crop = client.post(f"/api/workshops/sessions/{other_session_id}/posts/101/crop", json={"anchor": 0.5})
        res_del = client.delete(f"/api/workshops/sessions/{other_session_id}/posts/101")

    assert res_preview.status_code in (403, 404)
    assert res_crop.status_code in (403, 404)
    assert res_del.status_code in (403, 404)


def test_db_failure_on_proposal_update_raises_500(client, test_env):
    """Fallo de BD al actualizar la propuesta → 500 (no 200 silencioso)."""
    session_id = test_env["session_id"]
    fake_db = test_env["fake_db"]

    class FailingSupabase(StorageAwareFakeSupabase):
        def table(self, name: str):
            q = super().table(name)
            if name == "content_proposals":
                orig_update = q.update

                def _fail_update(*args, **kwargs):
                    orig_update(*args, **kwargs)
                    raise RuntimeError("DB connection failure")

                q.update = _fail_update
            return q

    failing_db = FailingSupabase(fake_db.store)

    with patch("database.supabase_client.get_supabase_admin_client", return_value=failing_db), \
         patch.object(workshop_routes, "admin_supabase", failing_db):
        res = client.delete(f"/api/workshops/sessions/{session_id}/posts/101")

    # No debe tragar el fallo ni devolver 200
    assert res.status_code == 500
