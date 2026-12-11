# backend/utils/encryption.py

import logging
import os

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

logger = logging.getLogger(__name__)


class TokenDecryptionError(Exception):
    """Raised when a stored token cannot be decrypted with any configured key."""


class EncryptionKeyMissing(RuntimeError):
    """Raised when TOKENS_ENCRYPTION_KEY is not configured."""


def _keys() -> list[bytes]:
    """Return configured Fernet keys ordered [primary, previous?]."""
    primary = os.environ.get("TOKENS_ENCRYPTION_KEY")
    if not primary:
        raise EncryptionKeyMissing("TOKENS_ENCRYPTION_KEY is not configured")

    keys = [primary.encode("utf-8")]
    previous = os.environ.get("TOKENS_ENCRYPTION_KEY_PREVIOUS")
    if previous:
        keys.append(previous.encode("utf-8"))
    return keys


def get_fernet() -> MultiFernet:
    """Return a MultiFernet instance encrypting with primary key and decrypting with any."""
    return MultiFernet([Fernet(k) for k in _keys()])


def encrypt_token(value: str) -> str:
    if not value:
        return value
    fernet = get_fernet()
    return fernet.encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_token(value: str) -> str:
    if not value:
        return value
    fernet = get_fernet()
    try:
        return fernet.decrypt(value.encode("utf-8")).decode("utf-8")
    except InvalidToken as e:
        logger.error("Token decryption failed: %s", type(e).__name__)
        raise TokenDecryptionError("Token decryption failed") from e


def needs_rotation(value: str) -> bool:
    """Return True if value decrypts only via a secondary key, not the primary key."""
    if not value:
        return False
    keys = _keys()
    fernets = [Fernet(k) for k in keys]
    if len(fernets) < 2:
        return False

    token_bytes = value.encode("utf-8")
    try:
        fernets[0].decrypt(token_bytes)
        return False
    except InvalidToken:
        pass

    try:
        MultiFernet(fernets).decrypt(token_bytes)
        return True
    except InvalidToken:
        return False


def rotate_token(value: str) -> str:
    """Re-encrypt value under the primary key using MultiFernet.rotate."""
    if not value:
        return value
    fernet = get_fernet()
    try:
        return fernet.rotate(value.encode("utf-8")).decode("utf-8")
    except InvalidToken as e:
        logger.error("Token rotation failed: %s", type(e).__name__)
        raise TokenDecryptionError("Token decryption failed") from e
