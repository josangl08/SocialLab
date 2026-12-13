"""
Tests adversariales de aislamiento al recortar y sin caché en crop-preview:
- POST /api/workshops/sessions/{sid}/posts/{pid}/crop rechaza posts ajenos
  (con y sin slide_index, incluso si están referenciados en una propuesta propia)
  sin descargar de Drive, sin subir a Storage y sin mutar content_structure.
- review_slot_service.set_slide_image exige pertenencia por user_id antes de
  validar slide_index o escribir en Storage/BD, y actualiza la lámina propia.
- GET /api/workshops/sessions/{sid}/posts/{pid}/crop-preview responde 200 con
  Cache-Control: private, no-store y Vary: Authorization.
"""

import copy
import io
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from main import app
from models.schemas import User
from routes import workshop_routes
from services.hermes.workshops import review_slot_service
from tests.fake_supabase import FakeSupabase

USER_A_TOKEN = "jwt-crop-iso-user-a"
USER_A = User(id="user-crop-a", email="a@example.com")
USER_B = User(id="user-crop-b", email="b@example.com")

client = TestClient(app)


class _CropIsoFakeSupabase(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__({k: copy.deepcopy(v) for k, v in tables.items()})
        self.postgrest = MagicMock()
        self.storage_uploads: List[Tuple[str, bytes]] = []
        self._bucket = MagicMock()
        self._bucket.upload.side_effect = self._record_upload
        self._bucket.get_public_url.side_effect = lambda path: (
            f"https://mock.storage.test/posts/{path}"
        )
        self.storage = MagicMock()
        self.storage.from_.return_value = self._bucket

    def _record_upload(self, path: str, data: bytes, _opts: Any = None):
        self.storage_uploads.append((path, data))
        return {"Key": path}


def _jpeg_bytes() -> bytes:
    img = Image.new("RGB", (600, 1200), (110, 160, 210))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


@pytest.fixture
def crop_env():
    saved_overrides = app.dependency_overrides.copy()
    app.dependency_overrides.clear()

    db = _CropIsoFakeSupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "user_id": USER_A.id,
                    "instagram_account_id": 1,
                    "media_url": "https://storage.test/p10.jpg",
                    "drive_file_id": "drive-a-10",
                    "media_thumbnail_url": None,
                    "thumbnail_url_base": None,
                    "status": "draft",
                    "post_type": "post",
                    "content_format": "post",
                },
                {
                    "id": 20,
                    "user_id": USER_B.id,
                    "instagram_account_id": 2,
                    "media_url": "https://storage.test/p20-cover.jpg",
                    "drive_file_id": "drive-b-20",
                    "media_thumbnail_url": None,
                    "thumbnail_url_base": None,
                    "status": "draft",
                    "post_type": "carousel",
                    "content_format": "carousel",
                    "content_structure": {
                        "slides": [
                            {
                                "drive_file_id": "drive-b-slide-0",
                                "media_url": "https://storage.test/p20-s0.jpg",
                            },
                            {
                                "drive_file_id": "drive-b-slide-1",
                                "media_url": "https://storage.test/p20-s1.jpg",
                            },
                        ]
                    },
                },
                {
                    "id": 30,
                    "user_id": USER_B.id,
                    "instagram_account_id": 2,
                    "media_url": None,
                    "drive_file_id": "drive-b-30",
                    "media_thumbnail_url": None,
                    "thumbnail_url_base": None,
                    "status": "draft",
                    "post_type": "post",
                    "content_format": "post",
                },
            ],
            "instagram_accounts": [
                {"id": 1, "user_id": USER_A.id, "primary_timezone": "Europe/Madrid"},
                {"id": 2, "user_id": USER_B.id, "primary_timezone": "Europe/Madrid"},
            ],
            "workshop_sessions": [
                {
                    "id": "sess-a",
                    "account_id": 1,
                    "workshop_type": "editorial_planner",
                    "stage": "review",
                    "status": "review",
                    "metadata": {"proposal_id": "prop-a"},
                },
                {
                    "id": "sess-b",
                    "account_id": 2,
                    "workshop_type": "editorial_planner",
                    "stage": "review",
                    "status": "review",
                    "metadata": {"proposal_id": "prop-b"},
                },
            ],
            "content_proposals": [
                {
                    "id": "prop-a",
                    "slots": [
                        {
                            "day": "Monday",
                            "post_id": 10,
                            "image_id": "drive-a-10",
                            "post_type": "post",
                        },
                        {
                            "day": "Tuesday",
                            "post_id": 30,
                            "image_id": "drive-b-30",
                            "post_type": "post",
                        },
                    ],
                },
                {
                    "id": "prop-b",
                    "slots": [
                        {
                            "day": "Monday",
                            "post_id": 20,
                            "image_id": "drive-b-20",
                            "post_type": "carousel",
                        },
                        {
                            "day": "Tuesday",
                            "post_id": 30,
                            "image_id": "drive-b-30",
                            "post_type": "post",
                        },
                    ],
                },
            ],
        }
    )

    async def fake_user_from_token(tok: str):
        return USER_A if tok == USER_A_TOKEN else None

    try:
        with (
            patch("auth.dependencies._user_from_token", side_effect=fake_user_from_token),
            patch("auth.dependencies.create_client", return_value=db),
            patch("database.supabase_client.get_supabase_admin_client", return_value=db),
            patch.object(workshop_routes, "admin_supabase", db),
        ):
            yield db
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved_overrides)


def _get_post(db: _CropIsoFakeSupabase, post_id: int) -> Dict[str, Any]:
    return next(p for p in db.store["posts"] if p["id"] == post_id)


# --- 1. Aislamiento al recortar vía POST .../crop ----------------------------


def test_crop_post_with_slide_index_rejects_other_users_post_without_side_effects(crop_env):
    before_structure = copy.deepcopy(_get_post(crop_env, 20)["content_structure"])

    with patch(
        "services.telegram_service.TelegramService._download_drive_image",
        new_callable=AsyncMock,
        return_value=_jpeg_bytes(),
    ) as mock_download:
        res = client.post(
            "/api/workshops/sessions/sess-a/posts/20/crop",
            json={"anchor": 0.5, "slide_index": 0},
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code == 404
    mock_download.assert_not_called()
    assert crop_env.storage_uploads == []
    assert _get_post(crop_env, 20)["content_structure"] == before_structure


def test_crop_post_without_slide_index_rejects_other_users_post_even_in_own_proposal(crop_env):
    before_post = copy.deepcopy(_get_post(crop_env, 30))

    with patch(
        "services.telegram_service.TelegramService._download_drive_image",
        new_callable=AsyncMock,
        return_value=_jpeg_bytes(),
    ) as mock_download:
        res = client.post(
            "/api/workshops/sessions/sess-a/posts/30/crop",
            json={"anchor": 0.5},
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code == 404
    mock_download.assert_not_called()
    assert crop_env.storage_uploads == []
    assert _get_post(crop_env, 30) == before_post


def test_crop_post_rejects_other_users_session_without_side_effects(crop_env):
    with patch(
        "services.telegram_service.TelegramService._download_drive_image",
        new_callable=AsyncMock,
        return_value=_jpeg_bytes(),
    ) as mock_download:
        res = client.post(
            "/api/workshops/sessions/sess-b/posts/20/crop",
            json={"anchor": 0.5, "slide_index": 0},
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code in (403, 404)
    mock_download.assert_not_called()
    assert crop_env.storage_uploads == []


def test_crop_post_without_session_returns_401(crop_env):
    res_no_auth = client.post(
        "/api/workshops/sessions/sess-a/posts/10/crop",
        json={"anchor": 0.5},
    )
    res_query_tok = client.post(
        f"/api/workshops/sessions/sess-a/posts/10/crop?token={USER_A_TOKEN}",
        json={"anchor": 0.5},
    )
    assert res_no_auth.status_code == 401
    assert res_query_tok.status_code == 401


# --- 2. Aislamiento en review_slot_service.set_slide_image -------------------


@pytest.mark.asyncio
async def test_set_slide_image_rejects_other_users_post_without_writes(crop_env):
    before_structure = copy.deepcopy(_get_post(crop_env, 20)["content_structure"])

    with pytest.raises(review_slot_service.SlotNotFound):
        await review_slot_service.set_slide_image(crop_env, 20, 0, _jpeg_bytes(), user_id=USER_A.id)

    assert crop_env.storage_uploads == []
    assert _get_post(crop_env, 20)["content_structure"] == before_structure


@pytest.mark.asyncio
async def test_set_slide_image_rejects_other_users_post_before_slide_index_validation(crop_env):
    before_structure = copy.deepcopy(_get_post(crop_env, 20)["content_structure"])

    with pytest.raises(review_slot_service.SlotNotFound):
        await review_slot_service.set_slide_image(
            crop_env, 20, 99, _jpeg_bytes(), user_id=USER_A.id
        )

    assert crop_env.storage_uploads == []
    assert _get_post(crop_env, 20)["content_structure"] == before_structure


@pytest.mark.asyncio
async def test_set_slide_image_updates_own_post_slide_without_touching_cover_or_other_slides(
    crop_env,
):
    before_post = copy.deepcopy(_get_post(crop_env, 20))
    new_jpeg = _jpeg_bytes()

    media_url = await review_slot_service.set_slide_image(
        crop_env, 20, 1, new_jpeg, user_id=USER_B.id
    )

    assert media_url == "https://mock.storage.test/posts/posts/20/slide_1.jpg"
    assert crop_env.storage_uploads == [("posts/20/slide_1.jpg", new_jpeg)]

    after_post = _get_post(crop_env, 20)
    assert after_post["media_url"] == before_post["media_url"]
    assert (
        after_post["content_structure"]["slides"][0]
        == before_post["content_structure"]["slides"][0]
    )
    assert after_post["content_structure"]["slides"][1]["media_url"] == media_url


# --- 3. crop-preview sin caché -----------------------------------------------


def test_crop_preview_200_forbids_cache_with_no_store_private_and_vary_authorization(crop_env):
    with patch(
        "routes.workshop_routes.review_slot_service.get_crop_preview",
        new_callable=AsyncMock,
        return_value=b"jpeg-preview",
    ):
        res = client.get(
            "/api/workshops/sessions/sess-a/posts/10/crop-preview?anchor=0.5",
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code == 200
    cache_tokens = {
        t.strip().lower() for t in res.headers.get("cache-control", "").split(",") if t.strip()
    }
    vary_tokens = {t.strip().lower() for t in res.headers.get("vary", "").split(",") if t.strip()}
    assert "private" in cache_tokens
    assert "no-store" in cache_tokens
    assert "authorization" in vary_tokens
