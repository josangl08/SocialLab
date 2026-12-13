"""
Versión única de la Instagram/Facebook Graph API (env `INSTAGRAM_GRAPH_API_VERSION`).

Las URLs de OAuth (`oauth/authorize`, `oauth/access_token`) van sin versión y no usan esto.
"""

import json
import logging
import re
from collections.abc import Mapping
from typing import Any, Literal, Optional

import config

logger = logging.getLogger(__name__)

GRAPH_API_VERSION: str = config.INSTAGRAM_GRAPH_API_VERSION
GRAPH_BASE_URL: str = f"https://graph.facebook.com/{GRAPH_API_VERSION}"
# Las versiones anteriores ya han caducado o caducan pronto: Meta reenvía a la más antigua disponible
MIN_SUPPORTED_MAJOR = 24

LoginType = Literal["facebook", "instagram"]

THROTTLE_CODES = {4, 17, 32, 613, 80002}


class InstagramTokenInvalid(Exception):
    """Instagram rechazó el token (OAuth 190): solo se arregla reconectando la cuenta."""


def graph_error_code(response: Any) -> Optional[int]:
    """`error.code` del cuerpo JSON de una respuesta de Graph; None si no hay o no es JSON."""
    if response is None:
        return None
    try:
        data = response.json()
    except (ValueError, TypeError, AttributeError):
        return None
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    if not isinstance(error, dict):
        return None
    code = error.get("code")
    if code is None or isinstance(code, bool):
        return None
    try:
        return int(code)
    except (ValueError, TypeError):
        return None


def _get_header_ci(headers: Mapping[str, Any], name: str) -> Any:
    val = headers.get(name)
    if val is not None:
        return val
    target = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == target:
            return value
    return None


def _parse_json_dict(raw: Any) -> Optional[dict[str, Any]]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _max_usage_pct(entry: dict[str, Any]) -> int:
    max_pct = 0
    for key in ("call_count", "total_cputime", "total_time"):
        val = entry.get(key)
        if val is not None and not isinstance(val, bool):
            try:
                max_pct = max(max_pct, int(float(val)))
            except (ValueError, TypeError):
                continue
    return max_pct


def parse_usage(headers: Optional[Mapping[str, Any]]) -> tuple[int, Optional[int]]:
    """(% máximo usado, minutos hasta recuperar acceso) de X-Business-Use-Case-Usage.
    Toma el máximo de call_count, total_cputime y total_time de todas las entradas.
    Si no está, prueba X-App-Usage, que no trae minutos. Sin cabecera o ilegible: (0, None)."""
    if not headers:
        return (0, None)

    buc_data = _parse_json_dict(_get_header_ci(headers, "X-Business-Use-Case-Usage"))
    if buc_data is not None:
        max_pct = 0
        regain_minutes: Optional[int] = None
        for entries in buc_data.values():
            if isinstance(entries, dict):
                entries = [entries]
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                max_pct = max(max_pct, _max_usage_pct(entry))
                eta = entry.get("estimated_time_to_regain_access")
                if eta is not None and not isinstance(eta, bool):
                    try:
                        eta_int = int(float(eta))
                    except (ValueError, TypeError):
                        continue
                    if eta_int > 0:
                        regain_minutes = max(regain_minutes or 0, eta_int)
        return (max_pct, regain_minutes)

    app_data = _parse_json_dict(_get_header_ci(headers, "X-App-Usage"))
    if app_data is not None:
        return (_max_usage_pct(app_data), None)

    return (0, None)


def graph_base_url(login_type: LoginType) -> str:
    """Host de la Graph API según cómo se conectó la cuenta (Instagram Login o Facebook Login)."""
    host = "graph.instagram.com" if login_type == "instagram" else "graph.facebook.com"
    return f"https://{host}/{GRAPH_API_VERSION}"


def graph_url(path: str) -> str:
    """graph_url("me/accounts") → "https://graph.facebook.com/v26.0/me/accounts"."""
    return f"{GRAPH_BASE_URL}/{path.lstrip('/')}"


def warn_if_outdated() -> None:
    """Avisa en logs si la versión configurada es anterior a v{MIN_SUPPORTED_MAJOR}.0."""
    match = re.fullmatch(r"v(\d+)\.\d+", GRAPH_API_VERSION)
    if not match:
        logger.warning(f"INSTAGRAM_GRAPH_API_VERSION con formato inesperado: {GRAPH_API_VERSION}")
    elif int(match.group(1)) < MIN_SUPPORTED_MAJOR:
        logger.warning(
            f"Graph API {GRAPH_API_VERSION} caducada o próxima a caducar: "
            f"usa v{MIN_SUPPORTED_MAJOR}.0 o posterior en INSTAGRAM_GRAPH_API_VERSION"
        )
