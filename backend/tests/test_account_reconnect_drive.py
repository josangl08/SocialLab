"""Tests adversariales desde `specs/instagram-account-connection/spec.md`
(«Drive y Telegram tras reconectar») y `design.md` #6:
si `register_channel` lanza una excepción al reconectar, la reconexión termina bien
y la cuenta queda activa, sin duplicarse ni perder configuración.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import database.supabase_client as supabase_client_mod
from main import app
from services.instagram_token import (
    exchange_code_for_account,
    exchange_facebook_code_for_account,
)
from tests.fake_supabase import FakeSupabase


def _future_iso(days: int = 60) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _mock_instagram_exchange(ig_user_id: str = "ig-10"):
    post_resp = MagicMock()
    post_resp.json.return_value = {"access_token": "short-ig-tok"}
    get_resps = [
        MagicMock(
            json=MagicMock(return_value={"access_token": "long-ig-tok", "expires_in": 5184000})
        ),
        MagicMock(json=MagicMock(return_value={"user_id": ig_user_id, "username": "cuenta_ig"})),
    ]
    return post_resp, get_resps


def _mock_facebook_exchange(ig_user_id: str = "ig-10"):
    post_resp = MagicMock()
    post_resp.json.return_value = {"access_token": "short-fb-tok"}
    get_resps = [
        MagicMock(
            json=MagicMock(return_value={"access_token": "long-fb-tok", "expires_in": 5184000})
        ),
        MagicMock(
            json=MagicMock(
                return_value={
                    "data": [{"id": "page-1", "instagram_business_account": {"id": ig_user_id}}]
                }
            )
        ),
    ]
    return post_resp, get_resps


def _disconnected_db(account_id: int = 7, ig_id: str = "ig-7") -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": account_id,
                    "user_id": "u-drive-1",
                    "instagram_business_account_id": ig_id,
                    "username": f"user_{account_id}",
                    "is_active": False,
                    "token_invalid": True,
                    "long_lived_access_token": "",
                    "drive_folder_id": f"folder-{account_id}",
                    "telegram_chat_id": None,
                    "telegram_settings": {"daily_briefing": True, "auto_sync": False},
                    "expires_at": _future_iso(30),
                }
            ],
            "posts": [
                {
                    "id": 501,
                    "user_id": "u-drive-1",
                    "instagram_account_id": account_id,
                    "status": "published",
                    "content": "Post histórico",
                }
            ],
            "drive_watch_channels": [],
        }
    )


@pytest.mark.parametrize(
    "login_type,use_account_id",
    [
        ("instagram", True),
        ("instagram", False),
        ("facebook", True),
        ("facebook", False),
    ],
)
def test_reconnect_succeeds_and_activates_account_when_drive_register_channel_raises(
    monkeypatch, login_type: str, use_account_id: bool
):
    """Si `register_channel` lanza una excepción (tanto en update por `account_id` como en
    upsert, por Instagram Login o Facebook Login), la reconexión termina bien y la cuenta queda activa."""
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_ID", "ig-app")
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_SECRET", "ig-sec")
    monkeypatch.setenv("INSTAGRAM_APP_ID", "fb-app")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "fb-sec")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "http://localhost:8000/callback/instagram")

    db = _disconnected_db(account_id=7, ig_id="ig-7")
    state_data = {"user_id": "u-drive-1"}
    if use_account_id:
        state_data["account_id"] = 7

    if login_type == "facebook":
        post_resp, get_resps = _mock_facebook_exchange("ig-7")
        exchange_fn = exchange_facebook_code_for_account
    else:
        post_resp, get_resps = _mock_instagram_exchange("ig-7")
        exchange_fn = exchange_code_for_account

    with (
        patch("services.instagram_token.requests.post", return_value=post_resp),
        patch("services.instagram_token.requests.get", side_effect=get_resps),
        patch(
            "services.instagram_token.get_reconnect_deadline",
            return_value={
                "is_valid": True,
                "reconnect_by": datetime.now(timezone.utc) + timedelta(days=60),
            },
        ),
        patch("services.instagram_token.encrypt_token", side_effect=lambda t: f"enc:{t}"),
        patch("services.instagram_token.get_supabase_admin_client", return_value=db),
        patch(
            "services.drive_webhook_service.register_channel",
            side_effect=ConnectionError("Drive webhook unreachable"),
        ) as mock_register,
    ):
        exchange_fn("oauth-code-123", state_data)

    mock_register.assert_called_once_with(7, "folder-7")
    assert len(db.store["instagram_accounts"]) == 1
    acc = db.store["instagram_accounts"][0]
    assert acc["id"] == 7
    assert acc["is_active"] is True
    assert acc["token_invalid"] is False
    assert acc["long_lived_access_token"].startswith("enc:")
    assert acc["drive_folder_id"] == "folder-7"
    assert acc["telegram_chat_id"] is None
    assert acc["telegram_settings"] == {"daily_briefing": True, "auto_sync": False}
    assert len(db.store["posts"]) == 1


def test_oauth_callback_route_completes_when_drive_register_channel_raises(monkeypatch):
    """El callback HTTP `/callback/instagram` redirige al dashboard como conectado y deja
    la cuenta activa aunque `register_channel` falle."""
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_ID", "ig-app")
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_SECRET", "ig-sec")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "http://localhost:8000/callback/instagram")
    monkeypatch.setenv("FRONTEND_URL", "https://app.sociallab.test")

    db = _disconnected_db(account_id=12, ig_id="ig-12")
    post_resp, get_resps = _mock_instagram_exchange("ig-12")

    client = TestClient(app)
    with (
        patch("routes.instagram_routes.config.INSTAGRAM_LOGIN_APP_ID", "ig-app"),
        patch("routes.instagram_routes.config.INSTAGRAM_LOGIN_APP_SECRET", "ig-sec"),
        patch(
            "routes.instagram_routes.config.INSTAGRAM_REDIRECT_URI",
            "http://localhost:8000/callback/instagram",
        ),
        patch("routes.instagram_routes.config.FRONTEND_URL", "https://app.sociallab.test"),
        patch(
            "routes.instagram_routes.verify_state_token",
            return_value={"user_id": "u-drive-1", "account_id": 12, "login_type": "instagram"},
        ),
        patch("services.instagram_token.requests.post", return_value=post_resp),
        patch("services.instagram_token.requests.get", side_effect=get_resps),
        patch("services.instagram_token.encrypt_token", side_effect=lambda t: f"enc:{t}"),
        patch("services.instagram_token.get_supabase_admin_client", return_value=db),
        patch.object(supabase_client_mod, "_supabase_admin_client", db),
        patch(
            "services.drive_webhook_service.register_channel",
            side_effect=RuntimeError("Google Drive 503"),
        ) as mock_register,
    ):
        res = client.get(
            "/callback/instagram?code=cb-unique-drive-fail-1&state=signed-state",
            follow_redirects=False,
        )

    assert res.status_code in (302, 307)
    assert (
        res.headers["location"] == "https://app.sociallab.test/dashboard?instagram_connected=true"
    )
    mock_register.assert_called_once_with(12, "folder-12")
    assert db.store["instagram_accounts"][0]["is_active"] is True
    assert db.store["instagram_accounts"][0]["telegram_chat_id"] is None
