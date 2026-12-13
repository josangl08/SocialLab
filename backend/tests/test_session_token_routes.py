"""
Tests desde specs (`specs/session-token-protection` y `specs/oauth-state-protection`
§ Signed State on Login) y design.md (AD-4):
- Rutas de imagen exigen cabecera Authorization (sin ?token=).
- Inicio de OAuth por POST /instagram/login-url y POST /api/drive/auth-url sin JWT en URLs.
- GET /instagram/login y GET /api/drive/auth eliminadas; DELETE /api/drive/auth intacta.
- auth.dependencies ya no exporta *_from_query_token.
"""

from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from auth import dependencies
from main import app
from models.schemas import User
from routes import workshop_routes
from tests.fake_supabase import FakeSupabase
from utils.oauth_state import verify_state_token

VALID_JWT = "jwt-session-secret-token"
CURRENT_USER = User(id="user-session-1", email="session@example.com")
client = TestClient(app)


class _SessionFakeSupabase(FakeSupabase):
    def __init__(self, tables: dict):
        super().__init__(tables)
        self.postgrest = MagicMock()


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
def session_db(clean_auth_overrides):
    db = _SessionFakeSupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "user_id": CURRENT_USER.id,
                    "media_url": "https://storage.test/p.jpg",
                    "drive_file_id": None,
                    "media_thumbnail_url": None,
                    "thumbnail_url_base": "https://cdn.supabase.test/thumbs/u/10/abc",
                    "status": "draft",
                    "post_type": "post",
                }
            ],
            "instagram_accounts": [
                {"id": 1, "user_id": CURRENT_USER.id, "primary_timezone": "Europe/Madrid"}
            ],
            "workshop_sessions": [
                {
                    "id": "sess-1",
                    "account_id": 1,
                    "workshop_type": "editorial_planner",
                    "stage": "review",
                    "status": "review",
                    "metadata": {"proposal_id": "prop-1"},
                }
            ],
            "content_proposals": [
                {
                    "id": "prop-1",
                    "slots": [
                        {
                            "day": "Monday",
                            "post_id": 10,
                            "image_id": "drive-10",
                            "post_type": "post",
                        }
                    ],
                }
            ],
        }
    )

    async def fake_user_from_token(tok: str):
        return CURRENT_USER if tok == VALID_JWT else None

    with (
        patch("auth.dependencies._user_from_token", side_effect=fake_user_from_token),
        patch("auth.dependencies.create_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch.object(workshop_routes, "admin_supabase", db),
    ):
        yield db


# --- Dependencias obsoletas eliminadas ---------------------------------------


def test_auth_dependencies_no_longer_exports_query_token_helpers():
    assert not hasattr(dependencies, "get_current_user_from_query_token")
    assert not hasattr(dependencies, "get_user_supabase_client_from_query_token")


# --- Rutas de imagen protegidas por Authorization ----------------------------


@pytest.mark.parametrize(
    "url",
    [
        "/api/posts/10/thumbnail",
        "/api/drive/files/drive-10/image",
        "/api/workshops/sessions/sess-1/posts/10/crop-preview",
    ],
)
def test_protected_images_reject_missing_header_and_query_token_only(session_db, url):
    res_no_auth = client.get(url, follow_redirects=False)
    assert res_no_auth.status_code == 401

    res_query_only = client.get(f"{url}?token={VALID_JWT}", follow_redirects=False)
    assert res_query_only.status_code == 401


def test_post_thumbnail_with_auth_header_redirects_when_stored(session_db):
    res = client.get(
        "/api/posts/10/thumbnail?size=160",
        headers={"Authorization": f"Bearer {VALID_JWT}"},
        follow_redirects=False,
    )
    assert res.status_code == 302
    assert res.headers["location"] == "https://cdn.supabase.test/thumbs/u/10/abc_160.webp"


def test_drive_image_with_auth_header_returns_200(session_db):
    with patch(
        "routes.drive_routes.get_thumbnail", new_callable=AsyncMock, return_value=b"webp-bytes"
    ):
        res = client.get(
            "/api/drive/files/drive-10/image?size=160",
            headers={"Authorization": f"Bearer {VALID_JWT}"},
        )
    assert res.status_code == 200
    assert res.content == b"webp-bytes"


def test_crop_preview_with_auth_header_returns_200(session_db):
    with patch(
        "routes.workshop_routes.review_slot_service.get_crop_preview",
        new_callable=AsyncMock,
        return_value=b"jpeg-bytes",
    ):
        res = client.get(
            "/api/workshops/sessions/sess-1/posts/10/crop-preview?anchor=0.5",
            headers={"Authorization": f"Bearer {VALID_JWT}"},
        )
    assert res.status_code == 200
    assert res.content == b"jpeg-bytes"


# --- Inicio de OAuth por POST autenticado ------------------------------------


def test_oauth_start_endpoints_require_auth_header(session_db):
    assert client.post("/instagram/login-url", json={"method": "instagram"}).status_code == 401
    assert client.post("/api/drive/auth-url", json={}).status_code == 401


@pytest.mark.parametrize(
    "method,expected_host",
    [
        ("instagram", "https://www.instagram.com/oauth/authorize"),
        ("facebook", "https://www.facebook.com/"),
    ],
)
def test_post_instagram_login_url_returns_signed_state_without_jwt(
    session_db, monkeypatch, method, expected_host
):
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_ID", "ig-app-id")
    monkeypatch.setenv("INSTAGRAM_APP_ID", "fb-app-id")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "http://localhost:8000/callback/instagram")

    res = client.post(
        "/instagram/login-url",
        json={"account_id": "42", "method": method},
        headers={"Authorization": f"Bearer {VALID_JWT}"},
    )
    assert res.status_code == 200
    auth_url = res.json()["url"]
    assert auth_url.startswith(expected_host)
    assert VALID_JWT not in auth_url

    state = parse_qs(urlparse(auth_url).query)["state"][0]
    payload = verify_state_token(state)
    assert payload["user_id"] == CURRENT_USER.id
    assert payload["account_id"] == "42"
    assert payload["login_type"] == method


def test_post_drive_auth_url_returns_signed_state_without_jwt(session_db):
    mock_flow = MagicMock()
    mock_flow.authorization_url.side_effect = lambda **kw: (
        f"https://accounts.google.com/o/oauth2/auth?state={kw['state']}",
        kw["state"],
    )
    mock_svc = MagicMock()
    mock_svc.build_flow.return_value = mock_flow

    with patch("services.drive_oauth_service.DriveOAuthService", return_value=mock_svc):
        res = client.post(
            "/api/drive/auth-url",
            json={"account_id": 7},
            headers={"Authorization": f"Bearer {VALID_JWT}"},
        )

    assert res.status_code == 200
    auth_url = res.json()["url"]
    assert auth_url.startswith("https://accounts.google.com/")
    assert VALID_JWT not in auth_url

    state = parse_qs(urlparse(auth_url).query)["state"][0]
    payload = verify_state_token(state)
    assert payload["user_id"] == CURRENT_USER.id


def test_post_drive_auth_url_missing_credentials_returns_400(session_db):
    mock_svc = MagicMock()
    mock_svc.build_flow.side_effect = ValueError("Google credentials missing")

    with patch("services.drive_oauth_service.DriveOAuthService", return_value=mock_svc):
        res = client.post(
            "/api/drive/auth-url",
            json={},
            headers={"Authorization": f"Bearer {VALID_JWT}"},
        )

    assert res.status_code == 400


def test_old_get_oauth_start_routes_removed_and_delete_drive_preserved(session_db):
    assert client.get(
        f"/instagram/login?token={VALID_JWT}", follow_redirects=False
    ).status_code in (404, 405)
    assert (
        client.get(f"/api/drive/auth?token={VALID_JWT}", follow_redirects=False).status_code == 405
    )

    with patch("services.drive_oauth_service.DriveOAuthService", return_value=MagicMock()):
        res_del = client.delete(
            "/api/drive/auth",
            headers={"Authorization": f"Bearer {VALID_JWT}"},
        )
    assert res_del.status_code == 204
