"""
Tests desde spec (`specs/post-media-upload` § Upload Size Limits) y design.md (AD-6):
límites de 150 MB (vídeo) y 20 MB (imagen) sin cargar archivos excesivos en RAM.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import BackgroundTasks, HTTPException, UploadFile
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from routes.ai_routes import analyze_image
from routes.posts_routes import create_post, update_post
from routes.templates import upload_template_image
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase

MB = 1_000_000
IMAGE_LIMIT = 20 * MB
VIDEO_LIMIT = 150 * MB
CURRENT_USER = User(id=USER_ID, email="upload@example.com")


class _VirtualSpyStream:
    """Flujo virtual de tamaño arbitrario sin asignar cientos de MB en RAM."""

    def __init__(self, virtual_size: int):
        self.virtual_size = virtual_size
        self.pos = 0
        self.read_calls = 0
        self.total_bytes_read = 0
        self.unbounded_read = False

    def read(self, size: int = -1) -> bytes:
        self.read_calls += 1
        remaining = max(0, self.virtual_size - self.pos)
        if size is None or size < 0:
            self.unbounded_read = True
            n = remaining
        else:
            n = min(size, remaining)
        self.pos += n
        self.total_bytes_read += n
        return b"a" * n


class _AsyncSpyUploadFile:
    """Simula UploadFile con .size y .file para probar sin asignar 150 MB reales."""

    def __init__(self, filename: str, content_type: str, size: int | None, virtual_size: int):
        self.filename = filename
        self.headers = Headers({"content-type": content_type})
        self.size = size
        self.file = _VirtualSpyStream(virtual_size)

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    async def read(self, size: int = -1) -> bytes:
        return self.file.read(size)


class _StorageSpySupabase(FakeSupabase):
    def __init__(self, tables: dict):
        super().__init__(tables)
        self.storage_uploads = []
        self._bucket = MagicMock()
        self._bucket.upload.side_effect = self._record_upload
        self._bucket.get_public_url.return_value = "https://mock.storage.test/posts/ok.jpg"
        self.storage = MagicMock()
        self.storage.from_.return_value = self._bucket

    def table(self, name: str):
        query = super().table(name)
        if name == "posts":
            orig_insert = query.insert
            query.insert = lambda data: orig_insert(
                {"created_at": "2026-12-12T00:00:00+00:00", **data}
            )
        return query

    def _record_upload(self, path, data, opts=None):
        self.storage_uploads.append(path)
        return {"Key": path}


@pytest.fixture
def auth_client():
    db = _StorageSpySupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "user_id": USER_ID,
                    "content": "ok",
                    "status": "draft",
                    "post_type": "post",
                }
            ],
            "templates": [{"id": 5, "user_id": USER_ID}],
        }
    )
    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = lambda: CURRENT_USER
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        yield TestClient(app), db
    finally:
        if prev_user is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = prev_user
        if prev_db is None:
            app.dependency_overrides.pop(get_user_supabase_client, None)
        else:
            app.dependency_overrides[get_user_supabase_client] = prev_db


# --- HTTP 413 end-to-end para > 20 MB en los 4 endpoints ---------------------


def test_create_post_rejects_image_over_20mb_with_413(auth_client):
    client, db = auth_client
    oversized = b"x" * (IMAGE_LIMIT + 1)
    with patch("routes.posts_routes.admin_supabase", db):
        res = client.post(
            "/api/posts",
            data={"content": "Hola", "post_type": "post", "status": "draft"},
            files={"media_file": ("big.jpg", oversized, "image/jpeg")},
        )
    assert res.status_code == 413
    assert "20" in res.json()["detail"]
    assert db.storage_uploads == []
    assert len(db.store["posts"]) == 1


def test_update_post_rejects_image_over_20mb_with_413(auth_client):
    client, db = auth_client
    oversized = b"x" * (IMAGE_LIMIT + 1)
    with patch("routes.posts_routes.admin_supabase", db):
        res = client.put(
            "/api/posts/10",
            data={"content": "Editado", "post_type": "post", "status": "draft"},
            files={"media_file": ("big.jpg", oversized, "image/jpeg")},
        )
    assert res.status_code == 413
    assert "20" in res.json()["detail"]
    assert db.storage_uploads == []
    assert db.store["posts"][0]["content"] == "ok"


def test_analyze_image_rejects_over_20mb_without_calling_gemini(auth_client):
    client, _ = auth_client
    oversized = b"x" * (IMAGE_LIMIT + 1)
    with patch(
        "routes.ai_routes.analyze_image_vision", new_callable=AsyncMock, return_value={"ok": True}
    ) as mock_vision:
        res = client.post(
            "/ai/analyze-image",
            files={"file": ("big.jpg", oversized, "image/jpeg")},
        )
    assert res.status_code == 413
    assert "20" in res.json()["detail"]
    mock_vision.assert_not_called()


def test_upload_template_image_rejects_over_20mb_without_storing(auth_client):
    client, db = auth_client
    oversized = b"x" * (IMAGE_LIMIT + 1)
    with patch("routes.templates.admin_supabase", db):
        res = client.post(
            "/templates/5/upload-image",
            files={"file": ("big.png", oversized, "image/png")},
        )
    assert res.status_code == 413
    assert "20" in res.json()["detail"]
    assert db.storage_uploads == []


# --- Límite de 150 MB para vídeo y espía de no lectura -----------------------


def test_create_and_update_post_reject_video_over_150mb_without_reading_file():
    db = _StorageSpySupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "user_id": USER_ID,
                    "content": "ok",
                    "status": "draft",
                    "post_type": "reel",
                }
            ],
        }
    )
    spy_upload_create = _AsyncSpyUploadFile(
        "video.mp4", "video/mp4", VIDEO_LIMIT + 1, VIDEO_LIMIT + 1
    )
    spy_upload_update = _AsyncSpyUploadFile(
        "video.mp4", "video/mp4", VIDEO_LIMIT + 1, VIDEO_LIMIT + 1
    )

    with patch("routes.posts_routes.admin_supabase", db):
        with pytest.raises(HTTPException) as exc_create:
            create_post(
                background_tasks=BackgroundTasks(),
                content="Reel",
                post_type="reel",
                status="draft",
                scheduled_at=None,
                media_file=spy_upload_create,  # type: ignore[arg-type]
                instagram_account_id=None,
                notify_telegram=False,
                content_format=None,
                content_structure=None,
                trial_graduation=None,
                collaborators=None,
                current_user=CURRENT_USER,
                supabase=db,  # type: ignore[arg-type]
            )
        with pytest.raises(HTTPException) as exc_update:
            update_post(
                post_id=10,
                content="Reel editado",
                post_type="reel",
                status="draft",
                scheduled_at=None,
                media_file=spy_upload_update,  # type: ignore[arg-type]
                instagram_account_id=None,
                content_format=None,
                content_structure=None,
                collaborators=None,
                current_user=CURRENT_USER,
                supabase=db,  # type: ignore[arg-type]
            )

    assert exc_create.value.status_code == 413
    assert "150" in exc_create.value.detail
    assert spy_upload_create.file.read_calls == 0

    assert exc_update.value.status_code == 413
    assert "150" in exc_update.value.detail
    assert spy_upload_update.file.read_calls == 0
    assert db.storage_uploads == []


@pytest.mark.asyncio
async def test_ai_and_template_reject_over_20mb_without_reading_file():
    db = _StorageSpySupabase({"templates": [{"id": 5, "user_id": USER_ID}]})
    spy_ai = _AsyncSpyUploadFile("big.jpg", "image/jpeg", IMAGE_LIMIT + 1, IMAGE_LIMIT + 1)
    spy_tmpl = _AsyncSpyUploadFile("big.png", "image/png", IMAGE_LIMIT + 1, IMAGE_LIMIT + 1)

    with patch(
        "routes.ai_routes.analyze_image_vision", new_callable=AsyncMock, return_value={"ok": True}
    ) as mock_vision:
        with pytest.raises(HTTPException) as exc_ai:
            await analyze_image(file=spy_ai, current_user=CURRENT_USER)  # type: ignore[arg-type]
        mock_vision.assert_not_called()

    with patch("routes.templates.admin_supabase", db):
        with pytest.raises(HTTPException) as exc_tmpl:
            await upload_template_image(
                template_id=5,
                file=spy_tmpl,  # type: ignore[arg-type]
                current_user=CURRENT_USER,
                supabase=db,  # type: ignore[arg-type]
            )

    assert exc_ai.value.status_code == 413
    assert spy_ai.file.read_calls == 0
    assert exc_tmpl.value.status_code == 413
    assert spy_tmpl.file.read_calls == 0


# --- Exactamente en el límite pasa -------------------------------------------


def test_create_post_exactly_at_150mb_video_limit_passes():
    db = _StorageSpySupabase({"posts": []})
    spy_exact = _AsyncSpyUploadFile("exact.mp4", "video/mp4", VIDEO_LIMIT, VIDEO_LIMIT)

    with (
        patch("routes.posts_routes.admin_supabase", db),
        patch("routes.posts_routes.normalize_upload", return_value=(b"vid", "mp4", "video/mp4")),
    ):
        res = create_post(
            background_tasks=BackgroundTasks(),
            content="Reel exacto",
            post_type="reel",
            status="draft",
            scheduled_at=None,
            media_file=spy_exact,  # type: ignore[arg-type]
            instagram_account_id=None,
            notify_telegram=False,
            content_format=None,
            content_structure=None,
            trial_graduation=None,
            collaborators=None,
            current_user=CURRENT_USER,
            supabase=db,  # type: ignore[arg-type]
        )

    assert res["content"] == "Reel exacto"
    assert len(db.storage_uploads) == 1


@pytest.mark.asyncio
async def test_analyze_image_exactly_at_20mb_limit_passes():
    spy_exact = _AsyncSpyUploadFile("exact.jpg", "image/jpeg", IMAGE_LIMIT, IMAGE_LIMIT)
    with patch(
        "routes.ai_routes.analyze_image_vision", new_callable=AsyncMock, return_value={"ok": True}
    ) as mock_vision:
        res = await analyze_image(file=spy_exact, current_user=CURRENT_USER)  # type: ignore[arg-type]

    assert res == {"ok": True}
    mock_vision.assert_awaited_once()


# --- size=None con cuerpo > límite lee como mucho max + 1 bytes ---------------


def test_create_post_size_none_over_limit_reads_at_most_max_plus_one():
    db = _StorageSpySupabase({"posts": []})
    spy_unknown = _AsyncSpyUploadFile("unknown.jpg", "image/jpeg", None, IMAGE_LIMIT + 500_000)

    with patch("routes.posts_routes.admin_supabase", db):
        with pytest.raises(HTTPException) as exc:
            create_post(
                background_tasks=BackgroundTasks(),
                content="Unknown size",
                post_type="post",
                status="draft",
                scheduled_at=None,
                media_file=spy_unknown,  # type: ignore[arg-type]
                instagram_account_id=None,
                notify_telegram=False,
                content_format=None,
                content_structure=None,
                trial_graduation=None,
                collaborators=None,
                current_user=CURRENT_USER,
                supabase=db,  # type: ignore[arg-type]
            )

    assert exc.value.status_code == 413
    assert not spy_unknown.file.unbounded_read
    assert spy_unknown.file.total_bytes_read <= IMAGE_LIMIT + 1
    assert db.storage_uploads == []


@pytest.mark.asyncio
async def test_analyze_image_size_none_over_limit_reads_at_most_max_plus_one():
    spy_unknown = _AsyncSpyUploadFile("unknown.jpg", "image/jpeg", None, IMAGE_LIMIT + 500_000)

    with patch(
        "routes.ai_routes.analyze_image_vision", new_callable=AsyncMock, return_value={"ok": True}
    ) as mock_vision:
        with pytest.raises(HTTPException) as exc:
            await analyze_image(file=spy_unknown, current_user=CURRENT_USER)  # type: ignore[arg-type]

    assert exc.value.status_code == 413
    assert not spy_unknown.file.unbounded_read
    assert spy_unknown.file.total_bytes_read <= IMAGE_LIMIT + 1
    mock_vision.assert_not_called()
