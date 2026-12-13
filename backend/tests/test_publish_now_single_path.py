"""
Tests adversariales desde spec (`specs/instagram-publish/spec.md` — «Una sola vía de publicación inmediata»
y «Proactive Token Expiry Check») para AD-2.
"""

import re
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from services.post_publish_service import publish_post_now
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase, _Query
from utils.encryption import encrypt_token


class _EmbeddedSelectQuery(_Query):
    """Emula PostgREST: de la relación embebida `instagram_accounts(...)` solo devuelve las columnas pedidas."""

    def select(self, *args, **kwargs):
        self._select_expr = args[0] if args else "*"
        return super().select(*args, **kwargs)

    def execute(self):
        result = super().execute()
        expr = getattr(self, "_select_expr", "") or ""
        m = re.search(r"instagram_accounts\s*\(([^)]+)\)", expr)
        if m and self.table == "posts" and self.op == "select" and result.data:
            cols = {c.strip() for c in m.group(1).split(",") if c.strip()}
            rows = result.data if isinstance(result.data, list) else [result.data]
            for row in rows:
                acc = row.get("instagram_accounts")
                if isinstance(acc, dict):
                    row["instagram_accounts"] = {k: v for k, v in acc.items() if k in cols}
        return result


class _EmbeddedSelectDB(FakeSupabase):
    def table(self, name: str) -> _EmbeddedSelectQuery:
        return _EmbeddedSelectQuery(self.store, name)


def _user() -> User:
    return User(id=USER_ID, email="test@example.com")


def _make_publish_db(
    expires_at: str | None,
    *,
    has_account: bool = True,
    media_url: str | None = "https://cdn.example.com/photo.jpg",
    drive_file_id: str | None = None,
) -> _EmbeddedSelectDB:
    account_rel = (
        {
            "long_lived_access_token": "enc-token",
            "instagram_business_account_id": "ig-123",
            "expires_at": expires_at,
        }
        if has_account
        else None
    )
    return _EmbeddedSelectDB(
        {
            "posts": [
                {
                    "id": 42,
                    "user_id": USER_ID,
                    "status": "draft",
                    "content": "Post inmediato",
                    "media_url": media_url,
                    "drive_file_id": drive_file_id,
                    "post_type": "image",
                    "instagram_account_id": 7 if has_account else None,
                    "instagram_post_id": None,
                    "instagram_accounts": account_rel,
                }
            ],
            "scheduled_jobs": [],
        }
    )


def test_legacy_publish_route_removed_and_does_not_call_instagram():
    """POST /instagram/publish/{id} con usuario autenticado devuelve 404 o 405 y no llama a Instagram."""

    async def mock_user():
        return _user()

    mock_sup = MagicMock()
    mock_sup.table.return_value.select.return_value.eq.return_value.eq.return_value.single.return_value.execute.return_value = MagicMock(
        data={
            "id": 11,
            "user_id": USER_ID,
            "content": "Hola",
            "media_url": "https://cdn.example.com/11.jpg",
            "post_type": "image",
            "status": "draft",
            "instagram_account_id": 1,
            "instagram_post_id": None,
        }
    )
    mock_admin = MagicMock()
    mock_admin.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
        data=[
            {
                "id": 1,
                "instagram_business_account_id": "ig-123",
                "long_lived_access_token": encrypt_token("valid-token"),
                "expires_at": (datetime.now(timezone.utc) + timedelta(days=10)).isoformat(),
                "is_active": True,
                "login_type": "instagram",
            }
        ]
    )

    mock_post_resp = MagicMock(status_code=200)
    mock_post_resp.json.return_value = {"id": "ig-res-1"}

    prev_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = mock_user
    try:
        with (
            patch("routes.instagram_routes.supabase", mock_sup),
            patch("routes.instagram_routes.admin_supabase", mock_admin),
            patch(
                "routes.instagram_routes.requests.post", return_value=mock_post_resp
            ) as mock_post_req,
            patch("routes.instagram_routes.requests.get") as mock_get_req,
        ):
            response = TestClient(app).post("/instagram/publish/11")
    finally:
        if prev_user is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = prev_user

    assert response.status_code in (404, 405), response.text
    mock_post_req.assert_not_called()
    mock_get_req.assert_not_called()


def test_publish_post_now_expired_token_returns_401_without_drive_quota_publish_or_reservation():
    """Token caducado devuelve 401 con mensaje de reconexión antes de Drive, cupo, publisher y reserva."""
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    db = _make_publish_db(expires_at=past, media_url=None, drive_file_id="drive-file-99")

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("services.post_media.materialize_drive_media") as mock_materialize,
    ):
        with pytest.raises(HTTPException) as exc_info:
            publish_post_now(42, _user(), db)

    assert exc_info.value.status_code == 401
    detail = exc_info.value.detail.lower()
    assert "expirado" in detail
    assert "reconect" in detail or "vuelve a conectar" in detail
    mock_materialize.assert_not_called()
    publisher.get_publishing_quota.assert_not_called()
    publisher.publish_post.assert_not_called()
    assert not any(j.get("status") == "running" for j in db.store["scheduled_jobs"])


def test_publish_post_now_without_expires_at_publishes():
    """Sin expires_at registrado en la cuenta, publish_post_now publica con normalidad."""
    db = _make_publish_db(expires_at=None)
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.return_value = {
        "id": "ig-ok-1",
        "permalink": "https://instagram.com/p/1",
    }

    with patch("services.post_publish_service.InstagramPublisher", return_value=publisher):
        result = publish_post_now(42, _user(), db)

    publisher.publish_post.assert_called_once()
    assert result.instagram_post_id == "ig-ok-1"
    assert db.store["posts"][0]["status"] == "published"


def test_publish_post_now_with_future_expires_at_publishes():
    """Con expires_at futuro, publish_post_now publica con normalidad."""
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    db = _make_publish_db(expires_at=future)
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.return_value = {
        "id": "ig-ok-2",
        "permalink": "https://instagram.com/p/2",
    }

    with patch("services.post_publish_service.InstagramPublisher", return_value=publisher):
        result = publish_post_now(42, _user(), db)

    publisher.publish_post.assert_called_once()
    assert result.instagram_post_id == "ig-ok-2"
    assert db.store["posts"][0]["status"] == "published"


def test_publish_post_now_without_linked_account_returns_error_without_calling_instagram():
    """Un post sin instagram_account_id devuelve error HTTP 400 y no llama a Instagram."""
    db = _make_publish_db(expires_at=None, has_account=False)
    publisher = MagicMock()

    with patch("services.post_publish_service.InstagramPublisher", return_value=publisher):
        with pytest.raises(HTTPException) as exc_info:
            publish_post_now(42, _user(), db)

    assert exc_info.value.status_code == 400
    publisher.get_publishing_quota.assert_not_called()
    publisher.publish_post.assert_not_called()
