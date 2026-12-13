"""
Tests desde specs (`specs/application-security` § Authenticated Drive Notifications y
`specs/oauth-state-protection` § Callback Without State Key Configured) y design.md (AD-8).
"""

import hmac
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from services import drive_webhook_service
from tests.fake_supabase import FakeSupabase

client = TestClient(app)


# --- Webhook de Drive: hmac.compare_digest -----------------------------------


def test_drive_webhook_wrong_token_ignored():
    db = FakeSupabase(
        {
            "drive_watch_channels": [
                {
                    "channel_id": "ch-1",
                    "channel_token": "real-secret",
                    "account_id": 1,
                    "folder_id": "fold-1",
                }
            ]
        }
    )
    with (
        patch("services.drive_webhook_service.get_supabase_admin_client", return_value=db),
        patch("services.drive_webhook_service.analyze_new_files_fast_path") as mock_analyze,
    ):
        drive_webhook_service.handle_notification("ch-1", "add", "wrong-secret")

    mock_analyze.assert_not_called()


def test_drive_webhook_correct_token_processes_notification():
    db = FakeSupabase(
        {
            "drive_watch_channels": [
                {
                    "channel_id": "ch-1",
                    "channel_token": "real-secret",
                    "account_id": 1,
                    "folder_id": "fold-1",
                }
            ]
        }
    )
    with (
        patch("services.drive_webhook_service.get_supabase_admin_client", return_value=db),
        patch("services.drive_webhook_service.analyze_new_files_fast_path") as mock_analyze,
    ):
        drive_webhook_service.handle_notification("ch-1", "add", "real-secret")

    mock_analyze.assert_called_once_with(1, "fold-1")


def test_drive_webhook_none_stored_token_ignored_without_exception():
    db = FakeSupabase(
        {
            "drive_watch_channels": [
                {
                    "channel_id": "ch-1",
                    "channel_token": None,
                    "account_id": 1,
                    "folder_id": "fold-1",
                }
            ]
        }
    )
    with (
        patch("services.drive_webhook_service.get_supabase_admin_client", return_value=db),
        patch("services.drive_webhook_service.analyze_new_files_fast_path") as mock_analyze,
    ):
        drive_webhook_service.handle_notification("ch-1", "update", "some-token")

    mock_analyze.assert_not_called()


def test_drive_webhook_uses_hmac_compare_digest():
    db = FakeSupabase(
        {
            "drive_watch_channels": [
                {
                    "channel_id": "ch-1",
                    "channel_token": "real-secret",
                    "account_id": 1,
                    "folder_id": "fold-1",
                }
            ]
        }
    )
    with (
        patch("services.drive_webhook_service.get_supabase_admin_client", return_value=db),
        patch("services.drive_webhook_service.analyze_new_files_fast_path"),
        patch("hmac.compare_digest", wraps=hmac.compare_digest) as spy_cmp,
    ):
        drive_webhook_service.handle_notification("ch-1", "add", "real-secret")

    spy_cmp.assert_called_once()


# --- Callbacks OAuth sin OAUTH_STATE_KEY -------------------------------------


def test_instagram_callback_without_state_key_returns_400_generic(monkeypatch):
    monkeypatch.delenv("OAUTH_STATE_KEY", raising=False)
    res = client.get("/callback/instagram?code=x&state=y", follow_redirects=False)
    assert res.status_code == 400
    assert res.json()["detail"] == "Parámetro state inválido o expirado."
    assert "OAUTH_STATE_KEY" not in res.text


def test_drive_callback_without_state_key_returns_400_generic(monkeypatch):
    monkeypatch.delenv("OAUTH_STATE_KEY", raising=False)
    res = client.get("/api/drive/callback/google?code=x&state=y", follow_redirects=False)
    assert res.status_code == 400
    assert res.json()["detail"] == "Parámetro state inválido o expirado."
    assert "OAUTH_STATE_KEY" not in res.text
