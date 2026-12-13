"""Tests adversariales para el cifrado dedicado de tokens y rotación con MultiFernet."""

import base64
import hashlib
import logging
from unittest.mock import MagicMock, patch

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from tests.fake_supabase import FakeSupabase


def _enc_mod():
    import utils.encryption as encryption

    return encryption


def _make_key(seed: bytes) -> str:
    return base64.urlsafe_b64encode(seed * 32).decode("ascii")


def _derived_from_supabase_key(supabase_key: str) -> bytes:
    digest = hashlib.sha256(supabase_key.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def test_missing_key_raises_explicit_error_and_never_derives_from_supabase(monkeypatch):
    enc = _enc_mod()
    EncryptionKeyMissing = enc.EncryptionKeyMissing
    TokenDecryptionError = enc.TokenDecryptionError

    supabase_key = "public-anon-key-must-never-derive-cipher-key"
    monkeypatch.setenv("SUPABASE_KEY", supabase_key)
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)

    legacy_cipher = (
        Fernet(_derived_from_supabase_key(supabase_key)).encrypt(b"ig-secret").decode("utf-8")
    )

    with pytest.raises(EncryptionKeyMissing):
        enc.encrypt_token("ig-secret")

    with pytest.raises(EncryptionKeyMissing):
        enc.decrypt_token(legacy_cipher)

    # Incluso con clave dedicada configurada, sin PREVIOUS no descifra lo cifrado con SUPABASE_KEY
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", _make_key(b"a"))
    with pytest.raises(TokenDecryptionError):
        enc.decrypt_token(legacy_cipher)


def test_malformed_key_raises_error(monkeypatch):
    enc = _enc_mod()
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", "not-a-valid-fernet-key")
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)

    with pytest.raises(ValueError):
        enc.encrypt_token("secret")

    with pytest.raises(ValueError):
        enc.decrypt_token("gAAAAABfake")

    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", _make_key(b"a"))
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", "bad-previous-key")
    with pytest.raises(ValueError):
        enc.decrypt_token("gAAAAABfake")


@pytest.mark.parametrize(
    "bad_value_factory",
    [
        lambda: (
            Fernet(_make_key(b"z").encode("ascii")).encrypt(b"real-secret-token").decode("utf-8")
        ),
        lambda: "EAABsbCS_plaintext_secret_that_should_fail",
        lambda: "corrupted-non-fernet-garbage-987654321",
    ],
    ids=["unknown_key", "plaintext", "garbage"],
)
def test_decrypt_failure_raises_and_logs_error_without_secret(
    monkeypatch, caplog, bad_value_factory
):
    enc = _enc_mod()
    TokenDecryptionError = enc.TokenDecryptionError

    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", _make_key(b"a"))
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)

    bad_value = bad_value_factory()

    with caplog.at_level(logging.ERROR):
        with pytest.raises(TokenDecryptionError):
            enc.decrypt_token(bad_value)

    error_records = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert error_records, "El fallo de descifrado debe registrarse con nivel ERROR"
    assert bad_value not in caplog.text
    for rec in error_records:
        assert bad_value not in rec.getMessage()


def test_empty_and_none_values_returned_unchanged(monkeypatch):
    enc = _enc_mod()
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", _make_key(b"a"))

    assert enc.encrypt_token("") == ""
    assert enc.decrypt_token("") == ""
    assert enc.encrypt_token(None) is None
    assert enc.decrypt_token(None) is None


def test_health_check_responds_without_encryption_keys(monkeypatch):
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)
    monkeypatch.delenv("OAUTH_STATE_KEY", raising=False)

    from main import app

    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200


def test_rotation_with_previous_key_and_removal(monkeypatch):
    enc = _enc_mod()
    old_key = _make_key(b"1")
    new_key = _make_key(b"2")

    old_cipher = Fernet(old_key.encode("ascii")).encrypt(b"token-live-007").decode("utf-8")

    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", old_key)

    # Lectura de token antiguo con PREVIOUS configurado
    assert enc.decrypt_token(old_cipher) == "token-live-007"
    assert enc.needs_rotation(old_cipher) is True

    # Escritura nueva usa la clave principal sola
    new_cipher = enc.encrypt_token("token-live-007")
    assert enc.needs_rotation(new_cipher) is False
    assert (
        Fernet(new_key.encode("ascii")).decrypt(new_cipher.encode("utf-8")).decode("utf-8")
        == "token-live-007"
    )

    # Rotación produce un ciphertext descifrable solo con la nueva clave
    rotated = enc.rotate_token(old_cipher)
    assert rotated != old_cipher
    assert enc.needs_rotation(rotated) is False
    assert (
        Fernet(new_key.encode("ascii")).decrypt(rotated.encode("utf-8")).decode("utf-8")
        == "token-live-007"
    )

    # Un token ilegible no necesita rotación (no es descifrable por ninguna clave)
    assert enc.needs_rotation("not-a-valid-token") is False

    # Retirar PREVIOUS tras rotar mantiene todo descifrable
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)
    assert enc.decrypt_token(rotated) == "token-live-007"
    assert enc.decrypt_token(new_cipher) == "token-live-007"


def test_unknown_key_token_never_sent_to_instagram_api(monkeypatch):
    enc = _enc_mod()
    TokenDecryptionError = enc.TokenDecryptionError

    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", _make_key(b"a"))
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)

    wrong_cipher = (
        Fernet(_make_key(b"b").encode("ascii")).encrypt(b"secret-access-token").decode("utf-8")
    )
    account = {
        "id": 10,
        "long_lived_access_token": wrong_cipher,
        "login_type": "facebook",
        "instagram_business_account_id": "17841400000",
    }

    from services.instagram_insights import fetch_media_comments

    with patch("services.instagram_insights.requests.get") as mock_get:
        with pytest.raises(TokenDecryptionError):
            fetch_media_comments(account, "17890000000000")
        mock_get.assert_not_called()


def test_sync_job_skips_broken_token_and_processes_valid_account(monkeypatch, caplog):
    enc = _enc_mod()
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", _make_key(b"a"))
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)

    valid_cipher = enc.encrypt_token("valid-ig-access-token")
    broken_token = "corrupted-token-cannot-decrypt"

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "user-1",
                    "long_lived_access_token": broken_token,
                    "instagram_business_account_id": "ig-broken",
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": False,
                },
                {
                    "id": 2,
                    "user_id": "user-2",
                    "long_lived_access_token": valid_cipher,
                    "instagram_business_account_id": "ig-valid",
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": False,
                },
            ]
        }
    )

    processed_tokens = []
    synced_accounts = []

    class _FakeInsightsService:
        def __init__(self, access_token, instagram_account_id, login_type):
            processed_tokens.append((instagram_account_id, access_token))
            self.instagram_account_id = instagram_account_id

        def sync_story_insights(self, account, db_client):
            synced_accounts.append(account["id"])

    import main

    with (
        patch.object(main, "admin_supabase", fake_db),
        patch("services.instagram_insights.InstagramInsightsService", _FakeInsightsService),
        caplog.at_level(logging.ERROR),
    ):
        main.sync_all_accounts_story_insights()

    assert processed_tokens == [("ig-valid", "valid-ig-access-token")]
    assert synced_accounts == [2]
    assert broken_token not in caplog.text
