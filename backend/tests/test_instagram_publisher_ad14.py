"""Tests adversariales AD-14.4 desde specs/instagram-publish/spec.md.

Invariantes:
- Si la sonda del contenedor (`_probe_container`) recibe un HTTP 200 con cuerpo sin
  JSON válido, equivale a «sin respuesta» (`None`) y `_publish_container` lanza
  `InstagramPublishUncertain`, sin reintentar ni propagar `JSONDecodeError`.
"""

import json
from unittest.mock import patch

import pytest
import requests

from services.publisher.instagram_publisher import (
    InstagramPublishUncertain,
    InstagramPublisher,
)

GRAPH_BASE = "https://graph.facebook.com/v26.0"
IG_USER = "17841400000000"
TOKEN = "mock-token-xyz"
CONTAINER = "container-ad14"


def _raw_resp(status: int, content: bytes) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = content
    r.url = "https://graph.test/"
    return r


@pytest.fixture
def publisher():
    with patch("services.publisher.instagram_publisher.get_supabase_admin_client"):
        return InstagramPublisher()


@pytest.mark.parametrize(
    "raw_body",
    [
        b"<html>Bad Gateway</html>",
        b"not valid json",
        b"",
    ],
)
@pytest.mark.parametrize(
    "publish_failure",
    [
        _raw_resp(500, json.dumps({"error": {"code": 1, "message": "Temporary error"}}).encode()),
        requests.exceptions.ReadTimeout("read timed out"),
    ],
)
def test_probe_200_without_valid_json_raises_instagram_publish_uncertain(
    publisher, raw_body, publish_failure
):
    publish_calls = 0

    def fake_post(url, **_kw):
        nonlocal publish_calls
        publish_calls += 1
        if isinstance(publish_failure, Exception):
            raise publish_failure
        return publish_failure

    probe_resp = _raw_resp(200, raw_body)

    with (
        patch("services.publisher.instagram_publisher.requests.post", side_effect=fake_post),
        patch("services.publisher.instagram_publisher.requests.get", return_value=probe_resp),
        patch("services.publisher.instagram_publisher.time.sleep"),
    ):
        with pytest.raises(InstagramPublishUncertain):
            publisher._publish_container(GRAPH_BASE, IG_USER, TOKEN, CONTAINER, caption="Post")

    assert publish_calls == 1


@pytest.mark.parametrize("raw_body", [b"<html>proxy</html>", b"not-json", b""])
def test_probe_container_returns_none_on_200_invalid_json(publisher, raw_body):
    with (
        patch(
            "services.publisher.instagram_publisher.requests.get",
            return_value=_raw_resp(200, raw_body),
        ),
        patch("services.publisher.instagram_publisher.time.sleep"),
    ):
        assert publisher._probe_container(GRAPH_BASE, CONTAINER, TOKEN) is None
