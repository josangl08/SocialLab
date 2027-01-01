"""El filtro de secretos actúa también fuera de main.py (scripts, MCP, sesiones sueltas)."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import requests
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1]
URL = "https://graph.facebook.com/v26.0/1/media?access_token=EAAsecret&limit=5"


@pytest.mark.parametrize(
    "emit",
    [
        "log.error(URL)",
        "log.error('fallo %s', URL)",
        "logging.basicConfig(); log.error(URL)",
        "\ntry:\n    raise ValueError(URL)\nexcept ValueError:\n    log.exception('fallo')",
    ],
)
def test_script_that_imports_utils_never_logs_the_token(emit):
    code = f"import logging\nimport utils\nURL = {URL!r}\nlog = logging.getLogger('x')\n{emit}"
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=True
    ).stderr
    assert "access_token=***" in out
    assert "EAAsecret" not in out


def test_graph_error_does_not_carry_the_token():
    from services.instagram_insights import InstagramInsightsService

    response = requests.Response()
    response.status_code, response.url, response.reason = 400, URL, "Bad Request"
    response._content = b"{}"
    service = InstagramInsightsService("EAAsecret", "1", "facebook_login")
    with patch("services.instagram_insights.requests.get", return_value=response):
        with pytest.raises(HTTPException) as raised:
            service._make_request("1/media")
    assert "EAAsecret" not in str(raised.value.detail)
    assert "EAAsecret" not in str(raised.value.__cause__ or raised.value.__context__)
