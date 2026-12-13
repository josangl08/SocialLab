import base64
import json
import time
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from utils.oauth_state import generate_state_token, verify_state_token
from tests.conftest import USER_ID


def _make_key(seed: bytes) -> str:
    return base64.urlsafe_b64encode(seed * 32).decode("ascii")


def test_generate_and_verify_round_trip():
    token = generate_state_token(USER_ID)
    payload = verify_state_token(token)
    assert payload["user_id"] == USER_ID
    assert payload["account_id"] is None
    assert payload["login_type"] == "instagram"


def test_generate_and_verify_round_trip_with_account_id():
    token = generate_state_token(USER_ID, account_id="7")
    payload = verify_state_token(token)
    assert payload["user_id"] == USER_ID
    assert payload["account_id"] == "7"


def test_verify_tampered_token_raises():
    token = generate_state_token(USER_ID)
    tampered = token[:-4] + ("A" if token[-4] != "A" else "B") + token[-3:]
    with pytest.raises(ValueError):
        verify_state_token(tampered)


def test_verify_expired_token_raises():
    now = 1_700_000_000.0
    with patch("time.time", return_value=now):
        token = generate_state_token(USER_ID)
    with patch("time.time", return_value=now + 601):
        with pytest.raises(ValueError):
            verify_state_token(token, ttl=600)


def test_tokens_for_same_user_are_not_identical():
    token_a = generate_state_token(USER_ID)
    token_b = generate_state_token(USER_ID)
    assert token_a != token_b


def test_token_length_within_provider_limits():
    token = generate_state_token(USER_ID)
    assert len(token) < 512


def test_round_trip_with_facebook_login_type():
    payload = verify_state_token(
        generate_state_token(USER_ID, account_id="7", login_type="facebook")
    )
    assert payload["login_type"] == "facebook"


def test_state_signed_with_tokens_encryption_key_is_rejected(monkeypatch):
    tokens_key = _make_key(b"a")
    state_key = _make_key(b"b")
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", tokens_key)
    monkeypatch.setenv("OAUTH_STATE_KEY", state_key)

    payload = json.dumps({"user_id": USER_ID, "account_id": None, "login_type": "instagram"})
    forged_with_tokens_key = (
        Fernet(tokens_key.encode("ascii")).encrypt(payload.encode("utf-8")).decode("utf-8")
    )

    with pytest.raises(ValueError):
        verify_state_token(forged_with_tokens_key)


def test_missing_or_malformed_oauth_state_key_raises_explicit_error(monkeypatch):
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", _make_key(b"a"))
    monkeypatch.delenv("OAUTH_STATE_KEY", raising=False)

    with pytest.raises((RuntimeError, ValueError)):
        generate_state_token(USER_ID)

    with pytest.raises((RuntimeError, ValueError)):
        verify_state_token("gAAAAABfake")

    monkeypatch.setenv("OAUTH_STATE_KEY", "not-a-valid-fernet-key")
    with pytest.raises((RuntimeError, ValueError)):
        generate_state_token(USER_ID)


def test_changing_oauth_state_key_invalidates_previous_state_and_callback_returns_400(monkeypatch):
    monkeypatch.setenv("OAUTH_STATE_KEY", _make_key(b"1"))
    token = generate_state_token(USER_ID)

    monkeypatch.setenv("OAUTH_STATE_KEY", _make_key(b"2"))
    with pytest.raises(ValueError):
        verify_state_token(token)

    from main import app

    client = TestClient(app)
    resp = client.get("/api/drive/callback/google", params={"code": "dummy-code", "state": token})
    assert resp.status_code == 400


def test_oauth_state_works_without_tokens_encryption_key(monkeypatch):
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)
    monkeypatch.setenv("OAUTH_STATE_KEY", _make_key(b"s"))

    token = generate_state_token(USER_ID, account_id="9", login_type="instagram")
    payload = verify_state_token(token)
    assert payload["user_id"] == USER_ID
    assert payload["account_id"] == "9"
