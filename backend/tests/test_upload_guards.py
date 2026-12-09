"""Guardas de regresión para subidas multipart grandes (design.md AD-6).

Protegen el comportamiento actual de `POST /api/posts` y `PUT /api/posts/{post_id}`
frente a cambios en Starlette 1.x / python-multipart (p. ej. `max_part_size`,
`spool_max_size` o lectura de `UploadFile.file`):
- Multipart con `media_file` de ~12 MB + `content` de 2200 caracteres (límite de Instagram)
- El archivo llega completo e íntegro al servicio de almacenamiento
- El texto de 2200 caracteres llega completo a la BD y a la respuesta HTTP
- Aislamiento por `user_id` cuando se intenta subir un archivo de 12 MB sobre un post ajeno
"""

import hashlib
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import main
from auth.dependencies import get_current_user, get_user_supabase_client
from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase


TWELVE_MB = 12 * 1024 * 1024
INSTAGRAM_CAPTION_MAX_CHARS = 2200


def _make_payload(size: int) -> bytes:
    """Genera un bloque binario determinista no uniforme con marcadores de inicio y fin."""
    chunk = (b"SL-UPLOAD-GUARD-0123456789ABCDEF" * 32)  # 1024 bytes
    body = (chunk * (size // len(chunk) + 1))[:size]
    # Marcadores distintos al principio y al final para detectar truncado o desfase
    return b"HEAD-12MB-" + body[10:-10] + b"-TAIL-12MB"


def _make_caption(length: int = INSTAGRAM_CAPTION_MAX_CHARS) -> str:
    """Genera un pie de foto de exactamente `length` caracteres con multibyte UTF-8."""
    unit = "Crónica de partido #SocialLab ⚽️ — análisis táctico. "
    text = (unit * (length // len(unit) + 1))[:length]
    assert len(text) == length
    return text


class _RecordingStorageBucket:
    def __init__(self, uploads: list, removals: list):
        self._uploads = uploads
        self._removals = removals

    def upload(self, path: str, data: bytes, file_options=None):
        self._uploads.append({"path": path, "data": data, "options": file_options})
        return {"Key": path}

    def get_public_url(self, path: str) -> str:
        return f"https://mock.storage.test/posts/{path}"

    def remove(self, paths: list[str]):
        self._removals.extend(paths)
        return []


class _RecordingStorage:
    def __init__(self):
        self.uploads: list[dict] = []
        self.removals: list[str] = []

    def from_(self, bucket: str) -> _RecordingStorageBucket:
        assert bucket == "posts"
        return _RecordingStorageBucket(self.uploads, self.removals)


class _PostsFakeSupabase(FakeSupabase):
    """FakeSupabase que añade `created_at` al insertar en `posts` y registra storage."""

    def __init__(self, tables: dict):
        super().__init__(tables)
        self.storage = _RecordingStorage()

    def table(self, name: str):
        query = super().table(name)
        orig_insert = query.insert

        def insert_with_defaults(data):
            payload = {"created_at": "2026-12-09T12:00:00+00:00", **data}
            return orig_insert(payload)

        query.insert = insert_with_defaults
        return query


@pytest.fixture
def upload_env():
    saved_overrides = dict(main.app.dependency_overrides)
    user_db = _PostsFakeSupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "user_id": USER_ID,
                    "content": "Borrador inicial",
                    "media_url": "https://mock.storage.test/posts/drafts/old.jpg",
                    "post_type": "post",
                    "status": "draft",
                    "scheduled_at": None,
                    "instagram_account_id": None,
                    "created_at": "2026-12-09T10:00:00+00:00",
                },
                {
                    "id": 99,
                    "user_id": "other-user-uuid-9999",
                    "content": "Post de otro usuario",
                    "media_url": "https://mock.storage.test/posts/drafts/other.jpg",
                    "post_type": "post",
                    "status": "draft",
                    "scheduled_at": None,
                    "instagram_account_id": None,
                    "created_at": "2026-12-09T10:00:00+00:00",
                },
            ]
        }
    )
    admin_db = _PostsFakeSupabase(
        {
            "instagram_accounts": [
                {"id": 1, "user_id": USER_ID, "telegram_chat_id": None},
                {"id": 2, "user_id": "other-user-uuid-9999", "telegram_chat_id": None},
            ]
        }
    )

    async def _fake_user() -> User:
        return User(id=USER_ID, email="guard@sociallab.test")

    main.app.dependency_overrides[get_current_user] = _fake_user
    main.app.dependency_overrides[get_user_supabase_client] = lambda: user_db

    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            yield TestClient(main.app), user_db, admin_db
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(saved_overrides)


def test_create_post_accepts_12mb_multipart_and_2200_char_content(upload_env):
    client, user_db, admin_db = upload_env
    payload = _make_payload(TWELVE_MB)
    caption = _make_caption(INSTAGRAM_CAPTION_MAX_CHARS)
    expected_sha256 = hashlib.sha256(payload).hexdigest()

    response = client.post(
        "/api/posts",
        data={
            "content": caption,
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
            "notify_telegram": "false",
        },
        files={
            "media_file": ("large_photo.jpg", payload, "image/jpeg"),
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"] == caption
    assert len(body["content"]) == INSTAGRAM_CAPTION_MAX_CHARS

    # El archivo llega completo e íntegro al servicio de almacenamiento
    assert len(admin_db.storage.uploads) == 1
    uploaded = admin_db.storage.uploads[0]["data"]
    assert len(uploaded) == TWELVE_MB
    assert hashlib.sha256(uploaded).hexdigest() == expected_sha256
    assert uploaded[:10] == b"HEAD-12MB-"
    assert uploaded[-10:] == b"-TAIL-12MB"

    # El registro persistido conserva el texto completo y la URL subida
    created_rows = [r for r in user_db.store["posts"] if r["id"] not in (10, 99)]
    assert len(created_rows) == 1
    assert created_rows[0]["content"] == caption
    assert created_rows[0]["media_url"] == body["media_url"]


def test_update_post_accepts_12mb_multipart_and_2200_char_content(upload_env):
    client, user_db, admin_db = upload_env
    payload = _make_payload(TWELVE_MB)
    caption = _make_caption(INSTAGRAM_CAPTION_MAX_CHARS)
    expected_sha256 = hashlib.sha256(payload).hexdigest()

    response = client.put(
        "/api/posts/10",
        data={
            "content": caption,
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
        },
        files={
            "media_file": ("updated_large.png", payload, "image/png"),
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == 10
    assert body["content"] == caption
    assert len(body["content"]) == INSTAGRAM_CAPTION_MAX_CHARS

    # Sustituye el archivo anterior y sube el nuevo archivo entero (12 MB exactos)
    assert admin_db.storage.removals == ["drafts/old.jpg"]
    assert len(admin_db.storage.uploads) == 1
    uploaded = admin_db.storage.uploads[0]["data"]
    assert len(uploaded) == TWELVE_MB
    assert hashlib.sha256(uploaded).hexdigest() == expected_sha256
    assert uploaded[:10] == b"HEAD-12MB-"
    assert uploaded[-10:] == b"-TAIL-12MB"

    updated_row = next(r for r in user_db.store["posts"] if r["id"] == 10)
    assert updated_row["content"] == caption
    assert updated_row["media_url"] == body["media_url"]


def test_update_post_12mb_rejects_foreign_post_without_uploading(upload_env):
    client, user_db, admin_db = upload_env
    payload = _make_payload(TWELVE_MB)
    caption = _make_caption(INSTAGRAM_CAPTION_MAX_CHARS)

    response = client.put(
        "/api/posts/99",
        data={
            "content": caption,
            "post_type": "post",
            "status": "draft",
        },
        files={
            "media_file": ("hijack.jpg", payload, "image/jpeg"),
        },
    )

    assert response.status_code == 404
    assert admin_db.storage.uploads == []
    assert admin_db.storage.removals == []
    foreign_row = next(r for r in user_db.store["posts"] if r["id"] == 99)
    assert foreign_row["content"] == "Post de otro usuario"


def test_create_post_12mb_rejects_foreign_instagram_account_without_uploading(upload_env):
    client, user_db, admin_db = upload_env
    payload = _make_payload(TWELVE_MB)
    caption = _make_caption(INSTAGRAM_CAPTION_MAX_CHARS)
    initial_count = len(user_db.store["posts"])

    response = client.post(
        "/api/posts",
        data={
            "content": caption,
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "2",
            "notify_telegram": "false",
        },
        files={
            "media_file": ("forbidden.jpg", payload, "image/jpeg"),
        },
    )

    assert response.status_code == 403
    assert admin_db.storage.uploads == []
    assert len(user_db.store["posts"]) == initial_count
