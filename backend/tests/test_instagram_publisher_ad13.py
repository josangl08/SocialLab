"""Tests adversariales AD-13.1 y AD-13.3 desde specs/instagram-publish/spec.md.

Invariantes:
- Si `media_publish` no recibe respuesta (ReadTimeout, ConnectionError), solo ERROR o EXPIRED
  son fallo seguro; FINISHED, IN_PROGRESS, 4xx o sonda sin respuesta → InstagramPublishUncertain.
- Si `media_publish` sí recibió respuesta HTTP (4xx/5xx), FINISHED y 4xx siguen siendo
  InstagramPublishError (reintentable).
- El media id de una Story recuperada tras `PUBLISHED` se busca en `/{ig_user_id}/stories`
  y nunca se toma un post de `/{ig_user_id}/media`.
"""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
import requests

from services.publisher.instagram_publisher import (
    InstagramPublishError,
    InstagramPublishUncertain,
    InstagramPublisher,
)

GRAPH_BASE = "https://graph.facebook.com/v26.0"
IG_USER = "17841400000000"
TOKEN = "mock-token-xyz"
CONTAINER = "container-ad13"
ACCOUNT = {
    "access_token": TOKEN,
    "instagram_user_id": IG_USER,
    "base_url": GRAPH_BASE,
}


def _http(status: int, body: dict) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(body).encode()
    response.url = "https://graph.test/"
    return response


def _ig_ts(seconds_from_now: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds_from_now)).strftime(
        "%Y-%m-%dT%H:%M:%S+0000"
    )


@pytest.fixture
def publisher():
    with patch("services.publisher.instagram_publisher.get_supabase_admin_client"):
        return InstagramPublisher()


class _GraphAD13:
    def __init__(
        self,
        publish,
        probe_status: str = "FINISHED",
        probe_response=None,
        media=None,
        stories=None,
        stories_error=None,
    ):
        self.publish = publish
        self.probe_status = probe_status
        self.probe_response = probe_response
        self.media = media if media is not None else []
        self.stories = stories if stories is not None else []
        self.stories_error = stories_error
        self.publish_calls = 0
        self.media_calls = 0
        self.stories_calls = 0
        self.stories_params = []

    def post(self, url, data=None, **_kw):
        if url.endswith("/media_publish"):
            self.publish_calls += 1
            if isinstance(self.publish, Exception):
                raise self.publish
            return self.publish
        if url.endswith(f"/{IG_USER}/media"):
            return _http(200, {"id": CONTAINER})
        raise AssertionError(f"POST inesperado: {url}")

    def get(self, url, params=None, **_kw):
        params = params or {}
        if url.endswith(f"/{IG_USER}/stories"):
            self.stories_calls += 1
            self.stories_params.append(dict(params))
            if self.stories_error is not None:
                raise self.stories_error
            return _http(200, {"data": self.stories})
        if url.endswith(f"/{IG_USER}/media"):
            self.media_calls += 1
            return _http(200, {"data": self.media})
        if url.endswith(f"/{CONTAINER}") and "status_code" in str(params.get("fields", "")):
            if self.probe_response is not None:
                if isinstance(self.probe_response, Exception):
                    raise self.probe_response
                return self.probe_response
            return _http(200, {"id": CONTAINER, "status_code": self.probe_status})
        raise AssertionError(f"GET inesperado: {url} {params}")


def _run_container(publisher: InstagramPublisher, graph: _GraphAD13, caption: str = "Post") -> str:
    with (
        patch("services.publisher.instagram_publisher.requests.post", side_effect=graph.post),
        patch("services.publisher.instagram_publisher.requests.get", side_effect=graph.get),
        patch("services.publisher.instagram_publisher.time.sleep"),
    ):
        return publisher._publish_container(GRAPH_BASE, IG_USER, TOKEN, CONTAINER, caption=caption)


# --- AD-13.1: media_publish sin respuesta vs con respuesta HTTP ------------------


@pytest.mark.parametrize(
    "exc",
    [
        requests.exceptions.ReadTimeout("read timed out"),
        requests.exceptions.ConnectionError("connection aborted"),
    ],
)
def test_no_response_with_finished_probe_is_uncertain(publisher, exc):
    """Sin respuesta de media_publish, FINISHED no garantiza que no se publicó."""
    graph = _GraphAD13(exc, probe_status="FINISHED")

    with pytest.raises(InstagramPublishUncertain):
        _run_container(publisher, graph)

    assert graph.publish_calls == 1


@pytest.mark.parametrize(
    "exc",
    [
        requests.exceptions.ReadTimeout("read timed out"),
        requests.exceptions.ConnectionError("connection reset"),
    ],
)
def test_no_response_with_4xx_probe_is_uncertain(publisher, exc):
    """Sin respuesta de media_publish, un 4xx al sondear tampoco descarta la publicación."""
    probe_400 = _http(
        400, {"error": {"code": 190, "type": "OAuthException", "message": "Token expired"}}
    )
    graph = _GraphAD13(exc, probe_response=probe_400)

    with pytest.raises(InstagramPublishUncertain):
        _run_container(publisher, graph)

    assert graph.publish_calls == 1


@pytest.mark.parametrize(
    "exc",
    [
        requests.exceptions.ReadTimeout("read timed out"),
        requests.exceptions.ConnectionError("connection aborted"),
    ],
)
@pytest.mark.parametrize("status", ["ERROR", "EXPIRED"])
def test_no_response_with_error_or_expired_probe_is_normal_error(publisher, exc, status):
    """ERROR o EXPIRED tras timeout/corte sí son fallo definitivo (reintentable)."""
    graph = _GraphAD13(exc, probe_status=status)

    with pytest.raises(InstagramPublishError) as exc_info:
        _run_container(publisher, graph)

    assert not isinstance(exc_info.value, InstagramPublishUncertain)
    assert graph.publish_calls == 1


def test_http_response_error_with_finished_probe_remains_normal_error(publisher):
    """Con respuesta HTTP de media_publish, FINISHED sigue siendo fallo definitivo."""
    http_500 = _http(
        500, {"error": {"code": 2, "type": "OAuthException", "message": "Server error"}}
    )
    graph = _GraphAD13(http_500, probe_status="FINISHED")

    with pytest.raises(InstagramPublishError) as exc_info:
        _run_container(publisher, graph)

    assert not isinstance(exc_info.value, InstagramPublishUncertain)


# --- AD-13.3: id de una Story por /{ig_user_id}/stories -------------------------


def test_story_published_recovers_id_from_stories_endpoint_never_feed_media(publisher):
    """Una Story cuyo media_publish falla pero está PUBLISHED consulta /stories, nunca /media."""
    graph = _GraphAD13(
        _http(500, {"error": {"code": 2, "type": "OAuthException", "message": "Unexpected error"}}),
        probe_status="PUBLISHED",
        media=[{"id": "feed-post-should-never-match", "timestamp": _ig_ts(0)}],
        stories=[{"id": "ig-story-999", "timestamp": _ig_ts(0)}],
    )

    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch("services.publisher.instagram_publisher.time.sleep"),
        patch("services.publisher.instagram_publisher.requests.post", side_effect=graph.post),
        patch("services.publisher.instagram_publisher.requests.get", side_effect=graph.get),
    ):
        result = publisher.publish_post(
            media_url="https://cdn.test/story.jpg",
            caption="",
            instagram_account_id=1,
            post_type="STORY",
        )

    assert result["id"] == "ig-story-999"
    assert graph.stories_calls == 1
    assert graph.media_calls == 0
    assert "id" in str(graph.stories_params[0].get("fields", ""))
    assert "timestamp" in str(graph.stories_params[0].get("fields", ""))


def test_story_never_falls_back_to_feed_media_when_stories_empty(publisher):
    """Si /stories no tiene la Story pero /media sí tiene un post reciente, pasa a Uncertain."""
    graph = _GraphAD13(
        requests.exceptions.ReadTimeout("read timed out"),
        probe_status="PUBLISHED",
        media=[{"id": "feed-post-999", "timestamp": _ig_ts(0)}],
        stories=[],
    )

    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch("services.publisher.instagram_publisher.time.sleep"),
        patch("services.publisher.instagram_publisher.requests.post", side_effect=graph.post),
        patch("services.publisher.instagram_publisher.requests.get", side_effect=graph.get),
    ):
        with pytest.raises(InstagramPublishUncertain):
            publisher.publish_post(
                media_url="https://cdn.test/story.jpg",
                caption="",
                instagram_account_id=1,
                post_type="STORY",
            )

    assert graph.stories_calls == 1
    assert graph.media_calls == 0


def test_story_with_multiple_recent_stories_is_uncertain(publisher):
    graph = _GraphAD13(
        _http(500, {"error": {"code": 2, "type": "OAuthException", "message": "Unexpected error"}}),
        probe_status="PUBLISHED",
        stories=[
            {"id": "ig-story-1", "timestamp": _ig_ts(0)},
            {"id": "ig-story-2", "timestamp": _ig_ts(-10)},
        ],
    )

    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch("services.publisher.instagram_publisher.time.sleep"),
        patch("services.publisher.instagram_publisher.requests.post", side_effect=graph.post),
        patch("services.publisher.instagram_publisher.requests.get", side_effect=graph.get),
    ):
        with pytest.raises(InstagramPublishUncertain):
            publisher.publish_post(
                media_url="https://cdn.test/story.jpg",
                caption="",
                instagram_account_id=1,
                post_type="STORY",
            )


def test_feed_post_with_empty_caption_still_uses_media_endpoint_not_stories(publisher):
    """Un post de Feed con caption vacío busca su id en /media, nunca en /stories."""
    graph = _GraphAD13(
        _http(500, {"error": {"code": 2, "type": "OAuthException", "message": "Unexpected error"}}),
        probe_status="PUBLISHED",
        media=[{"id": "ig-feed-empty-caption", "timestamp": _ig_ts(0), "caption": ""}],
        stories=[{"id": "ig-story-unrelated", "timestamp": _ig_ts(0)}],
    )

    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/p/1"}
        ),
        patch("services.publisher.instagram_publisher.time.sleep"),
        patch("services.publisher.instagram_publisher.requests.post", side_effect=graph.post),
        patch("services.publisher.instagram_publisher.requests.get", side_effect=graph.get),
    ):
        result = publisher.publish_post(
            media_url="https://cdn.test/feed.jpg",
            caption="",
            instagram_account_id=1,
            post_type="FEED",
        )

    assert result["id"] == "ig-feed-empty-caption"
    assert graph.media_calls == 1
    assert graph.stories_calls == 0
