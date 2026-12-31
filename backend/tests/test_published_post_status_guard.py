"""Tests adversariales para PUT /api/posts/{id}: una publicación ya publicada no puede volver a borrador (task 15.3a)."""

import io
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

from PIL import Image
import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-owner", email="owner@example.com")
OTHER = User(id="user-other", email="other@example.com")


class _WriteSpyQuery:
    def __init__(self, inner: Any, on_write: Any):
        self._inner = inner
        self._on_write = on_write

    def update(self, *args: Any, **kwargs: Any) -> Any:
        self._on_write("update")
        return self._inner.update(*args, **kwargs)

    def insert(self, *args: Any, **kwargs: Any) -> Any:
        self._on_write("insert")
        return self._inner.insert(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        self._on_write("delete")
        return self._inner.delete(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _WriteSpySupabase(FakeSupabase):
    """FakeSupabase que registra cualquier escritura sobre las tablas."""

    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.writes: List[str] = []

    def table(self, name: str):
        return _WriteSpyQuery(super().table(name), lambda op: self.writes.append(f"{op}:{name}"))


def _make_post(post_id: int = 10, user_id: str = OWNER.id, **overrides: Any) -> Dict[str, Any]:
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": None,
        "content": "Texto original",
        "media_url": "https://cdn.example.test/post.jpg",
        "post_type": "post",
        "content_format": "post",
        "status": "published",
        "scheduled_at": None,
        "publication_date": "2026-12-10T10:00:00Z",
        "created_at": "2026-12-09T10:00:00Z",
        "content_structure": None,
        "collaborators": [],
        **overrides,
    }


def _client_for(user_db: FakeSupabase, user: User = OWNER):
    async def _user():
        return user

    prev_u = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_user_supabase_client] = lambda: user_db
    return TestClient(app), (prev_u, prev_db)


def _restore(prev) -> None:
    prev_u, prev_db = prev
    for dep, val in ((get_current_user, prev_u), (get_user_supabase_client, prev_db)):
        if val is None:
            app.dependency_overrides.pop(dep, None)
        else:
            app.dependency_overrides[dep] = val


def _tiny_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=(120, 140, 160)).save(buf, format="JPEG")
    return buf.getvalue()


def test_published_post_cannot_revert_to_draft_and_writes_nothing() -> None:
    """Una publicación ya publicada no puede pasar a draft y la fila queda intacta."""
    post = _make_post(post_id=10, status="published", content="Texto original")
    user_db = _WriteSpySupabase({"posts": [post]})

    client, prev = _client_for(user_db, OWNER)
    try:
        res = client.put(
            "/api/posts/10",
            data={"content": "Texto cambiado", "post_type": "post", "status": "draft"},
        )
    finally:
        _restore(prev)

    assert res.status_code in (400, 409, 422), (
        f"Esperado rechazo 4xx, recibido {res.status_code}: {res.text}"
    )
    assert user_db.writes == []
    stored = user_db.store["posts"][0]
    assert stored["status"] == "published"
    assert stored["content"] == "Texto original"
    assert stored["publication_date"] == "2026-12-10T10:00:00Z"


@pytest.mark.parametrize(
    "target_status,extra",
    [
        ("scheduled", {"scheduled_at": "2030-01-15T10:00:00+00:00"}),
        ("failed", {}),
    ],
)
def test_published_post_cannot_change_to_non_published_status(
    target_status: str, extra: Dict[str, str]
) -> None:
    """Una publicación ya publicada tampoco puede pasar a scheduled ni failed."""
    post = _make_post(post_id=10, status="published", content="Texto original")
    user_db = _WriteSpySupabase({"posts": [post]})

    client, prev = _client_for(user_db, OWNER)
    try:
        with (
            patch("routes.posts_routes.require_scheduling_enabled"),
            patch("routes.posts_routes.require_not_publishing"),
            patch("services.scheduler.post_scheduler.PostScheduler"),
        ):
            res = client.put(
                "/api/posts/10",
                data={"content": "Intento", "post_type": "post", "status": target_status, **extra},
            )
    finally:
        _restore(prev)

    assert res.status_code in (400, 409, 422), (
        f"Esperado rechazo 4xx, recibido {res.status_code}: {res.text}"
    )
    assert user_db.writes == []
    assert user_db.store["posts"][0]["status"] == "published"


def test_published_post_revert_with_media_file_does_not_touch_storage() -> None:
    """Si se intenta pasar una publicada a borrador adjuntando archivo, Storage no se toca."""
    post = _make_post(post_id=10, status="published", content="Texto original")
    user_db = _WriteSpySupabase({"posts": [post]})
    fake_admin = MagicMock()
    fake_admin.storage.from_.return_value.get_public_url.return_value = (
        "https://cdn.example.test/new.jpg"
    )

    client, prev = _client_for(user_db, OWNER)
    try:
        with patch("routes.posts_routes.admin_supabase", fake_admin):
            res = client.put(
                "/api/posts/10",
                data={"content": "Con foto nueva", "post_type": "post", "status": "draft"},
                files={"media_file": ("foto.jpg", _tiny_jpeg_bytes(), "image/jpeg")},
            )
    finally:
        _restore(prev)

    assert res.status_code in (400, 409, 422), (
        f"Esperado rechazo 4xx, recibido {res.status_code}: {res.text}"
    )
    assert user_db.writes == []
    fake_admin.storage.from_.return_value.remove.assert_not_called()
    fake_admin.storage.from_.return_value.upload.assert_not_called()
    assert user_db.store["posts"][0]["status"] == "published"


def test_published_post_text_edit_keeping_published_status_succeeds() -> None:
    """Editar el texto de una publicación ya publicada manteniendo status=published sigue funcionando."""
    post = _make_post(post_id=10, status="published", content="Texto original")
    user_db = _WriteSpySupabase({"posts": [post]})

    client, prev = _client_for(user_db, OWNER)
    try:
        res = client.put(
            "/api/posts/10",
            data={"content": "Texto corregido", "post_type": "post", "status": "published"},
        )
    finally:
        _restore(prev)

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "published"
    assert body["content"] == "Texto corregido"
    assert user_db.store["posts"][0]["status"] == "published"
    assert user_db.store["posts"][0]["content"] == "Texto corregido"


def test_scheduled_post_can_revert_to_draft() -> None:
    """Una publicación programada sí puede volver a borrador."""
    post = _make_post(
        post_id=11,
        status="scheduled",
        content="Programada",
        scheduled_at="2030-01-10T10:00:00+00:00",
        publication_date=None,
    )
    user_db = _WriteSpySupabase({"posts": [post]})

    client, prev = _client_for(user_db, OWNER)
    try:
        res = client.put(
            "/api/posts/11",
            data={"content": "Programada editada", "post_type": "post", "status": "draft"},
        )
    finally:
        _restore(prev)

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "draft"
    assert body["content"] == "Programada editada"
    assert user_db.store["posts"][0]["status"] == "draft"
    assert user_db.store["posts"][0]["content"] == "Programada editada"


def test_published_post_update_by_other_user_returns_404_and_writes_nothing() -> None:
    """Un usuario no puede modificar (ni revertir a draft) la publicación de otro usuario."""
    post = _make_post(post_id=10, user_id=OWNER.id, status="published", content="Texto original")
    user_db = _WriteSpySupabase({"posts": [post]})

    client, prev = _client_for(user_db, OTHER)
    try:
        res = client.put(
            "/api/posts/10",
            data={"content": "Intrusión", "post_type": "post", "status": "draft"},
        )
    finally:
        _restore(prev)

    assert res.status_code == 404
    assert user_db.writes == []
    assert user_db.store["posts"][0]["status"] == "published"
    assert user_db.store["posts"][0]["content"] == "Texto original"
