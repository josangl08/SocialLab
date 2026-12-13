# backend/utils/oauth_state.py

import json
import os
from typing import Optional, TypedDict

from cryptography.fernet import Fernet, InvalidToken

from utils.graph_api import LoginType


class OAuthStatePayload(TypedDict):
    user_id: str
    account_id: Optional[str]
    login_type: LoginType


class OAuthStateKeyMissing(ValueError):
    """Error de configuración cuando falta OAUTH_STATE_KEY."""


def _get_state_fernet() -> Fernet:
    key = os.environ.get("OAUTH_STATE_KEY")
    if not key:
        raise OAuthStateKeyMissing("OAUTH_STATE_KEY is not configured")
    return Fernet(key.encode("utf-8"))


def generate_state_token(
    user_id: str, account_id: Optional[str] = None, login_type: LoginType = "instagram"
) -> str:
    fernet = _get_state_fernet()
    payload = json.dumps({"user_id": user_id, "account_id": account_id, "login_type": login_type})
    return fernet.encrypt(payload.encode("utf-8")).decode("utf-8")


def verify_state_token(state_token: str, ttl: int = 600) -> OAuthStatePayload:
    fernet = _get_state_fernet()
    try:
        decrypted = fernet.decrypt(state_token.encode("utf-8"), ttl=ttl).decode("utf-8")
    except (InvalidToken, ValueError) as e:
        raise ValueError("Parámetro state inválido o expirado.") from e
    try:
        payload = json.loads(decrypted)
        login_type = payload.get("login_type", "instagram")
        if login_type not in ("instagram", "facebook"):
            raise ValueError("Parámetro state inválido o expirado.")
        return {
            "user_id": payload["user_id"],
            "account_id": payload.get("account_id"),
            "login_type": login_type,
        }
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise ValueError("Parámetro state inválido o expirado.") from e
