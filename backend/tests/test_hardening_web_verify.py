"""
Tests adversariales de verificación (bloque 11):
- Cabeceras Cache-Control: private y Vary: Authorization en las respuestas 200 de imágenes protegidas.
- Subidas por encima del límite lanzadas en paralelo sin llamar a read() y sin bloquear /health.
- Inicio de OAuth sin OAUTH_STATE_KEY → 500 genérico ("OAuth no configurado") sin filtrar detalles.
- Aislamiento por user_id en /crop-preview (sesión ajena y post ajeno con o sin slide_index).
"""

import asyncio
import io
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import starlette.datastructures as starlette_ds
from fastapi.testclient import TestClient
from PIL import Image

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from routes import workshop_routes
from tests.fake_supabase import FakeSupabase

MB = 1_000_000
IMAGE_LIMIT = 20 * MB
VIDEO_LIMIT = 150 * MB

USER_A_TOKEN = "jwt-verify-user-a"
USER_A = User(id="user-verify-a", email="a@example.com")
USER_B = User(id="user-verify-b", email="b@example.com")

client = TestClient(app)


class _VerifyFakeSupabase(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.postgrest = MagicMock()
        self.storage_uploads: List[str] = []
        self._bucket = MagicMock()
        self._bucket.upload.side_effect = self._record_upload
        self._bucket.get_public_url.return_value = "https://mock.storage.test/posts/ok.jpg"
        self.storage = MagicMock()
        self.storage.from_.return_value = self._bucket

    def _record_upload(self, path: str, _data: bytes, _opts: Any = None):
        self.storage_uploads.append(path)
        return {"Key": path}


def _jpeg_bytes() -> bytes:
    img = Image.new("RGB", (600, 1200), (90, 140, 200))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


@pytest.fixture
def clean_auth_overrides():
    saved = app.dependency_overrides.copy()
    app.dependency_overrides.clear()
    try:
        yield
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)


@pytest.fixture
def verify_env(clean_auth_overrides):
    db = _VerifyFakeSupabase(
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
                },
                {
                    "id": 20,
                    "user_id": USER_B.id,
                    "instagram_account_id": 2,
                    "media_url": None,
                    "drive_file_id": "drive-b-20",
                    "media_thumbnail_url": None,
                    "thumbnail_url_base": None,
                    "status": "draft",
                    "post_type": "carousel",
                    "content_format": "carousel",
                    "content_structure": {"slides": [{"drive_file_id": "drive-b-slide-0"}]},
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

    with (
        patch("auth.dependencies._user_from_token", side_effect=fake_user_from_token),
        patch("auth.dependencies.create_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch.object(workshop_routes, "admin_supabase", db),
    ):
        yield db


def _assert_session_cache_headers(res) -> None:
    cache_control = res.headers.get("cache-control", "").lower()
    vary_tokens = [v.strip().lower() for v in res.headers.get("vary", "").split(",") if v.strip()]
    assert "private" in cache_control
    assert "authorization" in vary_tokens


# --- 1. Caché por sesión: Cache-Control: private + Vary: Authorization ---------


def test_post_thumbnail_200_includes_private_cache_and_vary_authorization(verify_env):
    sizes = {160: b"webp-160", 320: b"webp-320", 640: b"webp-640", 960: b"webp-960"}
    with (
        patch(
            "routes.posts_routes.generate_once", new_callable=AsyncMock, return_value=(None, sizes)
        ),
        patch("routes.posts_routes.save_in_background", new_callable=AsyncMock),
    ):
        res = client.get(
            "/api/posts/10/thumbnail?size=160",
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )
    assert res.status_code == 200
    _assert_session_cache_headers(res)


def test_drive_image_thumbnail_200_includes_private_cache_and_vary_authorization(verify_env):
    with patch(
        "routes.drive_routes.get_thumbnail", new_callable=AsyncMock, return_value=b"webp-drive"
    ):
        res = client.get(
            "/api/drive/files/drive-a-10/image?size=160",
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )
    assert res.status_code == 200
    _assert_session_cache_headers(res)


def test_drive_image_original_200_includes_private_cache_and_vary_authorization(verify_env):
    mock_drive = MagicMock()
    mock_drive.get_image_bytes.return_value = (b"orig-jpeg", "image/jpeg")
    with patch("routes.drive_routes.get_drive_connector", return_value=mock_drive):
        res = client.get(
            "/api/drive/files/drive-a-10/image",
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )
    assert res.status_code == 200
    _assert_session_cache_headers(res)


def test_crop_preview_200_includes_private_cache_and_vary_authorization(verify_env):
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
    _assert_session_cache_headers(res)


# --- 2. Subidas grandes en paralelo sin leer ni bloquear /health -------------


def test_concurrent_oversized_uploads_return_413_without_reading_and_health_stays_200(
    clean_auth_overrides,
    monkeypatch,
):
    db = _VerifyFakeSupabase({"posts": []})
    app.dependency_overrides[get_current_user] = lambda: USER_A
    app.dependency_overrides[get_user_supabase_client] = lambda: db

    read_calls = 0
    orig_upload_init = starlette_ds.UploadFile.__init__
    orig_upload_read = starlette_ds.UploadFile.read

    def spy_upload_init(self, *args, **kwargs):
        orig_upload_init(self, *args, **kwargs)
        orig_file_read = self.file.read

        def wrapped_file_read(*f_args, **f_kwargs):
            nonlocal read_calls
            read_calls += 1
            return orig_file_read(*f_args, **f_kwargs)

        self.file.read = wrapped_file_read

    async def spy_upload_read(self, size: int = -1):
        nonlocal read_calls
        read_calls += 1
        return await orig_upload_read(self, size)

    monkeypatch.setattr(starlette_ds.UploadFile, "__init__", spy_upload_init)
    monkeypatch.setattr(starlette_ds.UploadFile, "read", spy_upload_read)

    def _multipart_stream(
        boundary: str,
        field_name: str,
        filename: str,
        content_type: str,
        total_bytes: int,
        extra_fields: Dict[str, str],
    ):
        async def _gen():
            for k, v in extra_fields.items():
                yield (
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                ).encode("utf-8")
            yield (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8")
            chunk = b"x" * MB
            remaining = total_bytes
            while remaining > 0:
                n = min(MB, remaining)
                yield chunk if n == MB else b"x" * n
                remaining -= n
            yield f"\r\n--{boundary}--\r\n".encode("utf-8")

        return _gen()

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:

            async def upload_big_video(idx: int):
                boundary = f"VideoBoundary{idx}"
                stream = _multipart_stream(
                    boundary=boundary,
                    field_name="media_file",
                    filename=f"big-{idx}.mp4",
                    content_type="video/mp4",
                    total_bytes=VIDEO_LIMIT + 1,
                    extra_fields={"content": f"Reel {idx}", "post_type": "reel", "status": "draft"},
                )
                return await ac.post(
                    "/api/posts",
                    content=stream,
                    headers={"content-type": f"multipart/form-data; boundary={boundary}"},
                )

            async def upload_big_image(idx: int):
                boundary = f"ImageBoundary{idx}"
                stream = _multipart_stream(
                    boundary=boundary,
                    field_name="file",
                    filename=f"big-{idx}.jpg",
                    content_type="image/jpeg",
                    total_bytes=IMAGE_LIMIT + 1,
                    extra_fields={},
                )
                return await ac.post(
                    "/ai/analyze-image",
                    content=stream,
                    headers={"content-type": f"multipart/form-data; boundary={boundary}"},
                )

            return await asyncio.gather(
                upload_big_video(1),
                upload_big_video(2),
                upload_big_image(1),
                upload_big_image(2),
                ac.get("/health"),
            )

    with (
        patch("routes.posts_routes.admin_supabase", db),
        patch("routes.ai_routes.analyze_image_vision", new_callable=AsyncMock) as mock_vision,
    ):
        vid1, vid2, img1, img2, health = asyncio.run(_run())

    for res in (vid1, vid2):
        assert res.status_code == 413
        assert "150" in res.json()["detail"]

    for res in (img1, img2):
        assert res.status_code == 413
        assert "20" in res.json()["detail"]

    assert health.status_code == 200
    assert read_calls == 0
    assert db.storage_uploads == []
    assert db.store["posts"] == []
    mock_vision.assert_not_called()


# --- 3. Inicio de OAuth sin OAUTH_STATE_KEY ----------------------------------


def test_instagram_login_url_without_oauth_state_key_returns_500_generic(verify_env, monkeypatch):
    monkeypatch.delenv("OAUTH_STATE_KEY", raising=False)
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_ID", "ig-app-id")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "http://localhost:8000/callback/instagram")

    res = client.post(
        "/instagram/login-url",
        json={"account_id": "1", "method": "instagram"},
        headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
    )
    assert res.status_code == 500
    body = res.json()
    assert body["detail"] == "OAuth no configurado"
    assert "url" not in body
    assert "OAUTH_STATE_KEY" not in res.text
    assert "Traceback" not in res.text


def test_drive_auth_url_without_oauth_state_key_returns_500_generic(verify_env, monkeypatch):
    monkeypatch.delenv("OAUTH_STATE_KEY", raising=False)
    mock_flow = MagicMock()
    mock_flow.authorization_url.return_value = ("https://accounts.google.com/o/oauth2/auth", "s")
    mock_svc = MagicMock()
    mock_svc.build_flow.return_value = mock_flow

    with patch("services.drive_oauth_service.DriveOAuthService", return_value=mock_svc):
        res = client.post(
            "/api/drive/auth-url",
            json={"account_id": 1},
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code == 500
    body = res.json()
    assert body["detail"] == "OAuth no configurado"
    assert "url" not in body
    assert "OAUTH_STATE_KEY" not in res.text
    assert "Traceback" not in res.text


# --- 4. Aislamiento por user_id en /crop-preview -----------------------------


def test_crop_preview_rejects_other_users_session_without_generating_crop(verify_env):
    with patch(
        "services.telegram_service.TelegramService._download_drive_image",
        new_callable=AsyncMock,
        return_value=_jpeg_bytes(),
    ) as mock_download:
        res = client.get(
            "/api/workshops/sessions/sess-b/posts/20/crop-preview?anchor=0.5",
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code in (403, 404)
    assert "image/" not in res.headers.get("content-type", "").lower()
    mock_download.assert_not_called()


def test_crop_preview_rejects_other_users_post_in_own_session_without_generating_crop(verify_env):
    with patch(
        "services.telegram_service.TelegramService._download_drive_image",
        new_callable=AsyncMock,
        return_value=_jpeg_bytes(),
    ) as mock_download:
        res = client.get(
            "/api/workshops/sessions/sess-a/posts/20/crop-preview?anchor=0.5",
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code in (403, 404)
    assert "image/" not in res.headers.get("content-type", "").lower()
    mock_download.assert_not_called()


def test_crop_preview_rejects_other_users_carousel_post_with_slide_index(verify_env):
    with patch(
        "services.telegram_service.TelegramService._download_drive_image",
        new_callable=AsyncMock,
        return_value=_jpeg_bytes(),
    ) as mock_download:
        res = client.get(
            "/api/workshops/sessions/sess-a/posts/20/crop-preview?anchor=0.5&slide_index=0",
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code in (403, 404)
    assert "image/" not in res.headers.get("content-type", "").lower()
    mock_download.assert_not_called()


def test_crop_preview_rejects_other_users_post_even_when_referenced_in_own_proposal(verify_env):
    with patch(
        "services.telegram_service.TelegramService._download_drive_image",
        new_callable=AsyncMock,
        return_value=_jpeg_bytes(),
    ) as mock_download:
        res = client.get(
            "/api/workshops/sessions/sess-a/posts/30/crop-preview?anchor=0.5",
            headers={"Authorization": f"Bearer {USER_A_TOKEN}"},
        )

    assert res.status_code in (403, 404)
    assert "image/" not in res.headers.get("content-type", "").lower()
    mock_download.assert_not_called()
