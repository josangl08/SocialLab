# backend/tests/test_encryption.py

import os
from unittest.mock import patch
import pytest
from cryptography.fernet import Fernet

from utils.encryption import encrypt_token, decrypt_token


def test_encrypt_decrypt_roundtrip_with_explicit_key():
    """
    Verify that when TOKENS_ENCRYPTION_KEY is explicitly set to a valid Fernet key,
    encrypt_token and decrypt_token perform a successful round-trip.
    """
    key = Fernet.generate_key().decode("utf-8")
    env_mock = {
        "TOKENS_ENCRYPTION_KEY": key,
        "SUPABASE_KEY": "should-not-be-used",
    }
    
    with patch.dict(os.environ, env_mock):
        original_value = "super-secret-token-123"
        
        # Encrypt the token
        ciphertext = encrypt_token(original_value)
        assert ciphertext != original_value
        
        # Decrypt the token
        decrypted_value = decrypt_token(ciphertext)
        assert decrypted_value == original_value


def test_encrypt_decrypt_roundtrip_with_derived_key(monkeypatch):
    """
    Verify that when TOKENS_ENCRYPTION_KEY is unset, encrypt_token and
    decrypt_token raise EncryptionKeyMissing instead of deriving from SUPABASE_KEY.
    """
    import utils.encryption as encryption
    EncryptionKeyMissing = encryption.EncryptionKeyMissing

    monkeypatch.setenv("SUPABASE_KEY", "some-arbitrary-supabase-key-value-12345")
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", raising=False)

    with pytest.raises(EncryptionKeyMissing):
        encrypt_token("another-secret-token-456")

    with pytest.raises(EncryptionKeyMissing):
        decrypt_token("gAAAAABfake-ciphertext")


def test_empty_or_none_inputs():
    """
    Verify that None or empty string inputs are returned unchanged by
    both encrypt_token and decrypt_token.
    """
    for val in [None, ""]:
        assert encrypt_token(val) == val
        assert decrypt_token(val) == val


def test_decrypt_legacy_plaintext_fallback():
    """
    Verify that passing legacy plain text (which is not valid Fernet ciphertext)
    to decrypt_token raises TokenDecryptionError instead of returning plain text.
    """
    import utils.encryption as encryption
    TokenDecryptionError = encryption.TokenDecryptionError

    legacy_token = "gho_legacyPlaintextTokenThatIsNotFernetCompatible123"

    key = Fernet.generate_key().decode("utf-8")
    env_mock = {"TOKENS_ENCRYPTION_KEY": key}

    with patch.dict(os.environ, env_mock):
        with pytest.raises(TokenDecryptionError):
            decrypt_token(legacy_token)


def test_decrypt_wrong_key_fallback():
    """
    Verify that if a token was encrypted with Key A, but decrypted when
    Key B is active, decrypt_token raises TokenDecryptionError instead of
    returning the ciphertext unchanged.
    """
    import utils.encryption as encryption
    TokenDecryptionError = encryption.TokenDecryptionError

    key_a = Fernet.generate_key().decode("utf-8")
    key_b = Fernet.generate_key().decode("utf-8")

    original_value = "secret-token-key-rotation"

    # Encrypt with Key A
    with patch.dict(os.environ, {"TOKENS_ENCRYPTION_KEY": key_a}):
        ciphertext = encrypt_token(original_value)

    # Attempt to decrypt with Key B
    with patch.dict(os.environ, {"TOKENS_ENCRYPTION_KEY": key_b}):
        with pytest.raises(TokenDecryptionError):
            decrypt_token(ciphertext)
