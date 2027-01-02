import json
import pytest
from unittest.mock import MagicMock, patch
from services.publisher.instagram_publisher import InstagramPublisher


@pytest.fixture
def publisher():
    with patch("services.publisher.instagram_publisher.get_supabase_admin_client"):
        pub = InstagramPublisher()
        return pub


@pytest.fixture
def mock_account():
    return {
        "access_token": "mock-token-xyz",
        "instagram_user_id": "17841400000000",
        "base_url": "https://graph.facebook.com/v26.0",
    }


def test_publish_reel_with_trial_graduation_manual(publisher, mock_account):
    """Reel con trial_graduation='MANUAL' incluye trial_params en el payload del contenedor."""
    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(publisher, "_publish_container", return_value="published-media-id-1"),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/reel/1"}
        ),
        patch("services.publisher.instagram_publisher.requests.post") as mock_post,
    ):
        mock_post.return_value.json.return_value = {"id": "container-123"}
        mock_post.return_value.raise_for_status = MagicMock()

        res = publisher.publish_post(
            media_url="https://example.com/video.mp4",
            caption="Test Trial Reel Manual",
            instagram_account_id=1,
            post_type="REELS",
            video_url="https://example.com/video.mp4",
            trial_graduation="MANUAL",
        )

        assert res["id"] == "published-media-id-1"
        assert res["media_type"] == "REELS"

        assert mock_post.called
        sent_payload = mock_post.call_args[1]["data"]
        assert sent_payload["media_type"] == "REELS"
        assert "trial_params" in sent_payload
        parsed_trial = json.loads(sent_payload["trial_params"])
        assert parsed_trial == {"graduation_strategy": "MANUAL"}


def test_publish_reel_with_trial_graduation_ss_performance(publisher, mock_account):
    """Reel con trial_graduation='SS_PERFORMANCE' incluye trial_params adecuado."""
    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(publisher, "_publish_container", return_value="published-media-id-2"),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/reel/2"}
        ),
        patch("services.publisher.instagram_publisher.requests.post") as mock_post,
    ):
        mock_post.return_value.json.return_value = {"id": "container-456"}
        mock_post.return_value.raise_for_status = MagicMock()

        publisher.publish_post(
            media_url="https://example.com/video.mp4",
            caption="Test Trial Reel SS",
            instagram_account_id=1,
            post_type="REELS",
            video_url="https://example.com/video.mp4",
            trial_graduation="SS_PERFORMANCE",
        )

        sent_payload = mock_post.call_args[1]["data"]
        assert "trial_params" in sent_payload
        parsed_trial = json.loads(sent_payload["trial_params"])
        assert parsed_trial == {"graduation_strategy": "SS_PERFORMANCE"}


def test_publish_reel_without_trial_graduation(publisher, mock_account):
    """Reel sin trial_graduation NO incluye trial_params en el payload."""
    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(publisher, "_publish_container", return_value="published-media-id-3"),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/reel/3"}
        ),
        patch("services.publisher.instagram_publisher.requests.post") as mock_post,
    ):
        mock_post.return_value.json.return_value = {"id": "container-789"}
        mock_post.return_value.raise_for_status = MagicMock()

        publisher.publish_post(
            media_url="https://example.com/video.mp4",
            caption="Test Normal Reel",
            instagram_account_id=1,
            post_type="REELS",
            video_url="https://example.com/video.mp4",
            trial_graduation=None,
        )

        sent_payload = mock_post.call_args[1]["data"]
        assert "trial_params" not in sent_payload


def test_publish_feed_post_ignores_trial_graduation(publisher, mock_account):
    """Post FEED ignora trial_graduation (trial_params solo permitido en REELS)."""
    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(publisher, "_publish_container", return_value="published-feed-id"),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/p/feed"}
        ),
        patch("services.publisher.instagram_publisher.requests.post") as mock_post,
    ):
        mock_post.return_value.json.return_value = {"id": "container-feed"}
        mock_post.return_value.raise_for_status = MagicMock()

        publisher.publish_post(
            media_url="https://example.com/image.jpg",
            caption="Test Feed Post",
            instagram_account_id=1,
            post_type="FEED",
            trial_graduation="MANUAL",
        )

        sent_payload = mock_post.call_args[1]["data"]
        assert "trial_params" not in sent_payload
        assert sent_payload["image_url"] == "https://example.com/image.jpg"


def test_publish_story_ignores_trial_graduation(publisher, mock_account):
    """Story ignora trial_graduation."""
    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(publisher, "_publish_container", return_value="published-story-id"),
        patch("services.publisher.instagram_publisher.requests.post") as mock_post,
    ):
        mock_post.return_value.json.return_value = {"id": "container-story"}
        mock_post.return_value.raise_for_status = MagicMock()

        publisher.publish_post(
            media_url="https://example.com/story.jpg",
            caption="Test Story",
            instagram_account_id=1,
            post_type="STORY",
            trial_graduation="MANUAL",
        )

        sent_payload = mock_post.call_args[1]["data"]
        assert "trial_params" not in sent_payload


def test_publish_carousel_ignores_trial_graduation(publisher, mock_account):
    """Carrusel ignora trial_graduation."""
    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(publisher, "_publish_container", return_value="published-carousel-id"),
        patch.object(
            publisher,
            "_get_media_info",
            return_value={"permalink": "https://instagram.com/p/carousel"},
        ),
        patch("services.publisher.instagram_publisher.time.sleep"),
        patch("services.publisher.instagram_publisher.requests.post") as mock_post,
    ):
        mock_post.return_value.json.return_value = {"id": "container-item"}
        mock_post.return_value.raise_for_status = MagicMock()

        publisher.publish_post(
            media_url="https://example.com/c1.jpg",
            caption="Test Carousel",
            instagram_account_id=1,
            post_type="FEED",
            is_carousel=True,
            carousel_children=["https://example.com/c1.jpg", "https://example.com/c2.jpg"],
            trial_graduation="MANUAL",
        )

        for call_item in mock_post.call_args_list:
            data = call_item[1].get("data", {})
            assert "trial_params" not in data


# --- resolve_publish_type: tipo guardado en posts -> argumentos de publish_post ---

from services.publisher.instagram_publisher import resolve_publish_type


@pytest.mark.parametrize(
    "post",
    [
        {"post_type": "reel", "content_format": "reel", "media_url": "https://x/v.mp4"},  # Studio
        {"post_type": "REELS", "media_url": "https://x/v.mp4"},  # Hermes
        {"post_type": "VIDEO", "media_url": "https://x/v.mp4"},  # sync
    ],
)
def test_resolve_reels_use_media_url_as_video(post):
    assert resolve_publish_type(post) == {"post_type": "REELS", "video_url": "https://x/v.mp4"}


@pytest.mark.parametrize(
    "post,expected",
    [
        ({"post_type": "story"}, "STORY"),
        ({"post_type": "STORIES"}, "STORY"),
        ({"post_type": "post", "content_format": "post"}, "FEED"),
        ({"post_type": "IMAGE"}, "FEED"),
        ({}, "FEED"),
    ],
)
def test_resolve_other_types(post, expected):
    assert resolve_publish_type(post) == {"post_type": expected, "video_url": None}


def test_resolve_carousel_without_image_slides_raises_value_error():
    with pytest.raises(ValueError) as exc_info:
        resolve_publish_type({"post_type": "carousel", "content_format": "carousel"})

    msg = str(exc_info.value).lower()
    assert "carrusel" in msg
    assert "2" in msg and "5" in msg


def test_content_format_wins_over_post_type():
    assert (
        resolve_publish_type({"post_type": "FEED", "content_format": "reel", "media_url": "u"})[
            "post_type"
        ]
        == "REELS"
    )


def test_publisher_base_url_by_account_login_type(publisher):
    """AD-2: InstagramPublisher usa graph.instagram.com para cuenta 'instagram' y graph.facebook.com para 'facebook'."""
    account_ig = {
        "access_token": "token-ig",
        "instagram_user_id": "ig-123",
        "login_type": "instagram",
        "base_url": "https://graph.instagram.com/v26.0",
    }
    with (
        patch.object(publisher, "_get_instagram_account", return_value=account_ig),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(publisher, "_publish_container", return_value="pub-1"),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/p/1"}
        ),
        patch("services.publisher.instagram_publisher.requests.post") as mock_post,
    ):
        mock_post.return_value.json.return_value = {"id": "c-1"}
        mock_post.return_value.raise_for_status = MagicMock()

        publisher.publish_post(
            media_url="https://example.com/img.jpg",
            caption="Test login type instagram",
            instagram_account_id=1,
            post_type="FEED",
        )

        first_call_url = mock_post.call_args_list[0][0][0]
        assert first_call_url == "https://graph.instagram.com/v26.0/ig-123/media"


def test_get_instagram_account_resolves_base_url_from_login_type(publisher):
    """AD-2: _get_instagram_account devuelve el host según login_type de la fila."""
    query = publisher.supabase.table.return_value.select.return_value.eq.return_value.single.return_value
    for login_type, host in [
        ("facebook", "graph.facebook.com"),
        ("instagram", "graph.instagram.com"),
    ]:
        query.execute.return_value.data = {
            "long_lived_access_token": "enc",
            "instagram_business_account_id": "ig-1",
            "login_type": login_type,
        }
        with patch("services.publisher.instagram_publisher.decrypt_token", return_value="tok"):
            account = publisher._get_instagram_account(1)
        assert account["base_url"].startswith(f"https://{host}/")


def test_publish_story_waits_for_container_before_publishing(publisher, mock_account):
    """Smoke: publicar la Story sin esperar al contenedor fallaba de forma intermitente."""
    calls = []
    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container", side_effect=lambda *a: calls.append("wait")),
        patch.object(
            publisher,
            "_publish_container",
            side_effect=lambda *a: calls.append("publish") or "story-id",
        ),
        patch("services.publisher.instagram_publisher.requests.post") as mock_post,
    ):
        mock_post.return_value.json.return_value = {"id": "container-story"}

        publisher.publish_post(
            media_url="https://example.com/s.jpg",
            caption="",
            instagram_account_id=1,
            post_type="STORY",
        )

    assert calls == ["wait", "publish"]


def test_parse_error_response_reads_error_body_of_failed_response(publisher):
    """Un Response 400 es falsy: antes devolvía "No response from Instagram API" y ocultaba el error."""
    import requests

    response = requests.Response()
    response.status_code = 400
    response._content = json.dumps(
        {"error": {"message": "Media ID is not available", "code": 9007, "type": "OAuthException"}}
    ).encode()

    assert (
        publisher._parse_error_response(response)
        == "[9007] OAuthException: Media ID is not available"
    )
    assert publisher._parse_error_response(None) == "No response from Instagram API"


# =============================================================================
# postiz-inspirations — Tests desde specs/instagram-publish/spec.md (AD-1..AD-4)
#
# Invariantes:
# - Un post se publica como mucho una vez: tras un error de media_publish nunca se
#   vuelve a llamar a media_publish desde el publicador (una sola llamada).
# - Si no hay certeza de publicación → InstagramPublishUncertain (sin reintento).
# - Solo un "no se publicó" seguro → InstagramPublishError (reintentos normales).
# - El media id recuperado nunca se elige a ciegas (fecha + texto, un único candidato).
# =============================================================================

from datetime import datetime, timedelta, timezone
from unittest.mock import call

import requests

from services.publisher.instagram_publisher import (
    InstagramPublishError,
    InstagramPublishUncertain,
)

GRAPH_BASE = "https://graph.facebook.com/v26.0"
IG_USER = "17841400000000"
TOKEN = "mock-token-xyz"
CONTAINER = "container-777"
CAPTION = "Texto del post con colaboración"


def _http(status: int, body: dict) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(body).encode()
    response.url = "https://graph.test/"
    return response


def _ig_ts(seconds_from_now: int = 0) -> str:
    """Formato de timestamp de la Graph API (`2026-12-09T07:00:00+0000`)."""
    moment = datetime.now(timezone.utc) + timedelta(seconds=seconds_from_now)
    return moment.strftime("%Y-%m-%dT%H:%M:%S+0000")


PUBLISH_500 = _http(
    500,
    {"error": {"code": 2, "type": "OAuthException", "message": "An unexpected error has occurred"}},
)


class GraphFake:
    """Graph API falsa: media_publish, sonda `status_code` del contenedor y lista `/{ig}/media`."""

    def __init__(self, publish, statuses=("FINISHED",), media=None, probe=None, media_error=None):
        self.publish = publish
        self.statuses = list(statuses)
        self.media = media if media is not None else []
        self.probe = probe  # Exception o Response que sustituye a la sonda normal
        self.media_error = media_error
        self.publish_calls = 0
        self.probe_calls = 0
        self.media_calls = 0

    def post(self, url, data=None, **_kw):
        if url.endswith("/media_publish"):
            self.publish_calls += 1
            if isinstance(self.publish, Exception):
                raise self.publish
            return self.publish
        raise AssertionError(f"POST inesperado: {url}")

    def get(self, url, params=None, **_kw):
        params = params or {}
        if url.endswith(f"/{IG_USER}/media"):
            self.media_calls += 1
            if self.media_error is not None:
                raise self.media_error
            return _http(200, {"data": self.media})
        if url.endswith(f"/{CONTAINER}") and "status_code" in str(params.get("fields", "")):
            self.probe_calls += 1
            if isinstance(self.probe, Exception):
                raise self.probe
            if isinstance(self.probe, requests.Response):
                return self.probe
            status = self.statuses[min(self.probe_calls - 1, len(self.statuses) - 1)]
            return _http(200, {"id": CONTAINER, "status_code": status})
        raise AssertionError(f"GET inesperado: {url} {params}")


def _run_publish_container(publisher, graph: GraphFake, caption=CAPTION):
    with (
        patch("services.publisher.instagram_publisher.requests.post", side_effect=graph.post),
        patch("services.publisher.instagram_publisher.requests.get", side_effect=graph.get),
        patch("services.publisher.instagram_publisher.time.sleep"),
    ):
        return publisher._publish_container(GRAPH_BASE, IG_USER, TOKEN, CONTAINER, caption=caption)


def _assert_definite_error(exc_info) -> None:
    assert isinstance(exc_info.value, InstagramPublishError)
    assert not isinstance(exc_info.value, InstagramPublishUncertain), (
        "Un fallo seguro debe ser InstagramPublishError (reintentable), no Uncertain"
    )


# --- AD-1 / AD-2: error de media_publish con contenedor PUBLISHED ----------------


def test_publish_error_with_published_container_returns_recovered_media_id(publisher):
    graph = GraphFake(
        PUBLISH_500,
        statuses=["PUBLISHED"],
        media=[{"id": "ig-media-recovered", "timestamp": _ig_ts(0), "caption": CAPTION}],
    )

    media_id = _run_publish_container(publisher, graph)

    assert media_id == "ig-media-recovered"
    assert graph.publish_calls == 1, "Nunca se vuelve a llamar a media_publish tras el error"


def test_published_container_after_read_timeout_also_recovers_media_id(publisher):
    """El caso «sin respuesta» actual también sonda antes de declarar incertidumbre."""
    graph = GraphFake(
        requests.exceptions.ReadTimeout("read timed out"),
        statuses=["PUBLISHED"],
        media=[{"id": "ig-after-timeout", "timestamp": _ig_ts(-5), "caption": CAPTION}],
    )

    assert _run_publish_container(publisher, graph) == "ig-after-timeout"
    assert graph.publish_calls == 1


@pytest.mark.parametrize("status", ["FINISHED", "ERROR", "EXPIRED"])
def test_publish_error_with_unpublished_container_is_normal_error(publisher, status):
    graph = GraphFake(PUBLISH_500, statuses=[status])

    with pytest.raises(InstagramPublishError) as exc_info:
        _run_publish_container(publisher, graph)

    _assert_definite_error(exc_info)
    assert graph.publish_calls == 1
    assert graph.media_calls == 0, "Si no se publicó no se busca ningún media id"


def test_container_still_in_progress_after_probes_is_uncertain(publisher):
    graph = GraphFake(PUBLISH_500, statuses=["IN_PROGRESS"])

    with pytest.raises(InstagramPublishUncertain):
        _run_publish_container(publisher, graph)

    assert 1 <= graph.probe_calls <= 3, f"Sonda acotada a 3 consultas; hizo {graph.probe_calls}"
    assert graph.publish_calls == 1


def test_in_progress_then_published_within_probes_recovers_id(publisher):
    graph = GraphFake(
        PUBLISH_500,
        statuses=["IN_PROGRESS", "PUBLISHED"],
        media=[{"id": "ig-late-published", "timestamp": _ig_ts(0), "caption": CAPTION}],
    )

    assert _run_publish_container(publisher, graph) == "ig-late-published"


@pytest.mark.parametrize(
    "probe_failure",
    [
        requests.exceptions.ConnectionError("network down"),
        requests.exceptions.ReadTimeout("probe timed out"),
    ],
)
def test_probe_without_answer_is_uncertain(publisher, probe_failure):
    graph = GraphFake(PUBLISH_500, probe=probe_failure)

    with pytest.raises(InstagramPublishUncertain):
        _run_publish_container(publisher, graph)
    assert graph.publish_calls == 1


def test_probe_with_5xx_is_uncertain(publisher):
    graph = GraphFake(
        PUBLISH_500, probe=_http(503, {"error": {"code": 2, "message": "Service unavailable"}})
    )

    with pytest.raises(InstagramPublishUncertain):
        _run_publish_container(publisher, graph)


def test_probe_with_4xx_is_normal_error(publisher):
    """La API contesta con un 4xx (token caducado): es definitivo, no hay duda de publicación."""
    graph = GraphFake(
        PUBLISH_500,
        probe=_http(
            400,
            {
                "error": {
                    "code": 190,
                    "type": "OAuthException",
                    "message": "Error validating access token",
                }
            },
        ),
    )

    with pytest.raises(InstagramPublishError) as exc_info:
        _run_publish_container(publisher, graph)
    _assert_definite_error(exc_info)


def test_connect_timeout_is_normal_error_without_probe(publisher):
    """ConnectTimeout: la petición no salió; error normal y sin gastar llamadas en sondas."""
    graph = GraphFake(requests.exceptions.ConnectTimeout("connect timed out"))

    with pytest.raises(InstagramPublishError) as exc_info:
        _run_publish_container(publisher, graph)

    _assert_definite_error(exc_info)
    assert graph.probe_calls == 0
    assert graph.media_calls == 0


# --- AD-2: identificar el media id sin elegir a ciegas ---------------------------


@pytest.mark.parametrize(
    "media_factory",
    [
        pytest.param(lambda: [], id="ninguno"),
        pytest.param(
            lambda: [
                {"id": "ig-a", "timestamp": _ig_ts(0), "caption": CAPTION},
                {"id": "ig-b", "timestamp": _ig_ts(-10), "caption": CAPTION},
            ],
            id="dos-iguales",
        ),
        pytest.param(
            lambda: [{"id": "ig-old", "timestamp": _ig_ts(-600), "caption": CAPTION}],
            id="anterior-a-la-publicacion",
        ),
        pytest.param(
            lambda: [
                {
                    "id": "ig-other",
                    "timestamp": _ig_ts(0),
                    "caption": "Otro post publicado desde la app",
                }
            ],
            id="texto-distinto",
        ),
    ],
)
def test_published_container_with_ambiguous_or_missing_id_is_uncertain(publisher, media_factory):
    graph = GraphFake(PUBLISH_500, statuses=["PUBLISHED"], media=media_factory())

    with pytest.raises(InstagramPublishUncertain):
        _run_publish_container(publisher, graph)
    assert graph.publish_calls == 1


def test_recovered_id_matches_caption_not_latest_post(publisher):
    """Un post ajeno publicado a la vez (más reciente) no se toma por el nuestro."""
    graph = GraphFake(
        PUBLISH_500,
        statuses=["PUBLISHED"],
        media=[
            {
                "id": "ig-foreign-newest",
                "timestamp": _ig_ts(0),
                "caption": "Publicado desde la app",
            },
            {"id": "ig-ours", "timestamp": _ig_ts(-20), "caption": CAPTION},
        ],
    )

    assert _run_publish_container(publisher, graph) == "ig-ours"


def test_story_without_caption_matches_by_time_only(publisher):
    graph = GraphFake(
        PUBLISH_500, statuses=["PUBLISHED"], media=[{"id": "ig-story", "timestamp": _ig_ts(0)}]
    )

    assert _run_publish_container(publisher, graph, caption=None) == "ig-story"


def test_story_without_caption_and_two_recent_posts_is_uncertain(publisher):
    graph = GraphFake(
        PUBLISH_500,
        statuses=["PUBLISHED"],
        media=[
            {"id": "ig-s1", "timestamp": _ig_ts(0)},
            {"id": "ig-s2", "timestamp": _ig_ts(-15), "caption": "Algo"},
        ],
    )

    with pytest.raises(InstagramPublishUncertain):
        _run_publish_container(publisher, graph, caption=None)


def test_media_list_unreachable_after_published_is_uncertain(publisher):
    """Publicado pero sin poder leer el id: reintentar duplicaría el post."""
    graph = GraphFake(
        PUBLISH_500,
        statuses=["PUBLISHED"],
        media_error=requests.exceptions.ConnectionError("network down"),
    )

    with pytest.raises(InstagramPublishUncertain):
        _run_publish_container(publisher, graph)
    assert graph.publish_calls == 1


# --- AD-3: errores de Instagram en español ---------------------------------------


def test_known_error_code_is_translated_and_keeps_code(publisher):
    english = "Error validating access token: Session has expired"
    msg = publisher._parse_error_response(
        _http(400, {"error": {"code": 190, "type": "OAuthException", "message": english}})
    )

    assert msg.startswith("[190] ")
    assert english not in msg
    assert "OAuthException" not in msg
    assert len(msg) > len("[190] ")


def test_known_subcode_is_translated(publisher):
    english = "The maximum number of posts that can be published has been reached"
    msg = publisher._parse_error_response(
        _http(
            400,
            {
                "error": {
                    "code": 9,
                    "error_subcode": 2207042,
                    "type": "OAuthException",
                    "message": english,
                }
            },
        )
    )

    assert msg.startswith("[9] ")
    assert english not in msg


def test_known_code_with_unknown_subcode_falls_back_to_code_text(publisher):
    english = "Error validating access token: The user has not authorized application"
    msg = publisher._parse_error_response(
        _http(
            400,
            {
                "error": {
                    "code": 190,
                    "error_subcode": 458,
                    "type": "OAuthException",
                    "message": english,
                }
            },
        )
    )

    assert msg.startswith("[190] ")
    assert english not in msg


def test_unknown_error_code_keeps_original_format(publisher):
    msg = publisher._parse_error_response(
        _http(
            400,
            {
                "error": {
                    "code": 100,
                    "error_subcode": 33,
                    "type": "GraphMethodException",
                    "message": "Unsupported get request",
                }
            },
        )
    )

    assert msg == "[100] GraphMethodException: Unsupported get request"


def test_definite_publish_error_carries_translated_message(publisher):
    english = "The maximum number of posts that can be published has been reached"
    graph = GraphFake(
        _http(
            400,
            {
                "error": {
                    "code": 9,
                    "error_subcode": 2207042,
                    "type": "OAuthException",
                    "message": english,
                }
            },
        ),
        statuses=["FINISHED"],
    )

    with pytest.raises(InstagramPublishError) as exc_info:
        _run_publish_container(publisher, graph)

    _assert_definite_error(exc_info)
    assert "[9]" in str(exc_info.value)
    assert english not in str(exc_info.value)


# --- AD-4: carrusel que espera al procesado --------------------------------------

CAROUSEL_URLS = [
    "https://example.com/c1.jpg",
    "https://example.com/c2.jpg",
    "https://example.com/c3.jpg",
]


def _carousel_post_side_effect(events: list):
    counter = {"child": 0}

    def fake_post(url, data=None, **_kw):
        data = data or {}
        if url.endswith("/media_publish"):
            events.append(("publish_http", data.get("creation_id")))
            return _http(200, {"id": "carousel-media"})
        if data.get("media_type") == "CAROUSEL":
            events.append(("create_parent", data.get("children")))
            return _http(200, {"id": "parent-1"})
        counter["child"] += 1
        child_id = f"child-{counter['child']}"
        events.append(("create_child", child_id))
        return _http(200, {"id": child_id})

    return fake_post


def test_carousel_waits_for_each_child_and_parent_without_fixed_sleep(publisher, mock_account):
    events: list = []
    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(
            publisher,
            "_wait_for_container",
            side_effect=lambda base, cid, *a, **k: events.append(("wait", cid)),
        ),
        patch.object(
            publisher,
            "_publish_container",
            side_effect=lambda base, ig, tok, cid, *a, **k: (
                events.append(("publish", cid)) or "carousel-media"
            ),
        ),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/p/c"}
        ),
        patch("services.publisher.instagram_publisher.time.sleep") as mock_sleep,
        patch(
            "services.publisher.instagram_publisher.requests.post",
            side_effect=_carousel_post_side_effect(events),
        ),
    ):
        result = publisher.publish_post(
            media_url=CAROUSEL_URLS[0],
            caption=CAPTION,
            instagram_account_id=1,
            post_type="FEED",
            is_carousel=True,
            carousel_children=CAROUSEL_URLS,
        )

    assert result["id"] == "carousel-media"
    assert call(3) not in mock_sleep.call_args_list, "No debe quedar el time.sleep(3) fijo"

    parent_created_at = events.index(("create_parent", "child-1,child-2,child-3"))
    for child in ("child-1", "child-2", "child-3"):
        assert ("wait", child) in events, f"No se esperó a {child}"
        assert events.index(("wait", child)) < parent_created_at, (
            f"Hay que esperar a {child} antes de crear el carrusel"
        )
    assert ("wait", "parent-1") in events, "No se esperó al contenedor padre"
    assert events.index(("wait", "parent-1")) < events.index(("publish", "parent-1"))


def test_carousel_with_child_in_error_is_not_published(publisher, mock_account):
    events: list = []

    def fake_get(url, params=None, **_kw):
        if url.endswith("/child-2"):
            return _http(
                200,
                {
                    "id": "child-2",
                    "status_code": "ERROR",
                    "status": "ERROR: Unsupported image format",
                },
            )
        return _http(200, {"id": url.rsplit("/", 1)[-1], "status_code": "FINISHED"})

    with (
        patch.object(publisher, "_get_instagram_account", return_value=mock_account),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch("services.publisher.instagram_publisher.time.sleep"),
        patch("services.publisher.instagram_publisher.requests.get", side_effect=fake_get),
        patch(
            "services.publisher.instagram_publisher.requests.post",
            side_effect=_carousel_post_side_effect(events),
        ),
    ):
        with pytest.raises(InstagramPublishError) as exc_info:
            publisher.publish_post(
                media_url=CAROUSEL_URLS[0],
                caption=CAPTION,
                instagram_account_id=1,
                post_type="FEED",
                is_carousel=True,
                carousel_children=CAROUSEL_URLS,
            )

    assert "Unsupported image format" in str(exc_info.value), (
        "El error indica el motivo de Instagram"
    )
    assert not any(kind == "publish_http" for kind, _ in events), "No se publica ni un subconjunto"
    assert not any(kind == "create_parent" for kind, _ in events), (
        "No se crea el carrusel con un hijo fallido"
    )
