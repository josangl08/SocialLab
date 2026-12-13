"""Tests adversariales AD-13.4 desde specs/colaboradores-post/spec.md.

Invariantes:
- Si falla la creación del contenedor con `collaborators` y el error no está en el
  mapa de Instagram, el mensaje explica en español que se compruebe que los
  colaboradores existen y son públicos, conservando el texto original.
- Sin `collaborators`, el mismo error no añade la pista de colaboradores.
- Si el error SÍ está en el mapa (p. ej. 190 token caducado), se usa el mensaje del
  mapa sin añadir la pista de colaboradores.
"""

import json
from unittest.mock import patch

import pytest
import requests

from services.publisher.instagram_publisher import (
    InstagramPublishError,
    InstagramPublisher,
)

ACCOUNT = {
    "access_token": "mock-token-xyz",
    "instagram_user_id": "17841400000000",
    "base_url": "https://graph.facebook.com/v26.0",
}


def _err_resp(body: dict, status: int = 400) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = json.dumps(body).encode()
    return r


@pytest.fixture
def publisher():
    with patch("services.publisher.instagram_publisher.get_supabase_admin_client"):
        return InstagramPublisher()


UNMAPPED_ERROR = {
    "error": {
        "message": "Invalid parameter",
        "type": "OAuthException",
        "code": 100,
        "error_subcode": 2207013,
        "error_user_msg": "collaborator not allowed",
    }
}

MAPPED_ERROR_190 = {
    "error": {
        "message": "Error validating access token: Session has expired",
        "type": "OAuthException",
        "code": 190,
    }
}


@pytest.mark.parametrize(
    "post_kwargs",
    [
        dict(media_url="https://x/a.jpg", post_type="FEED"),
        dict(media_url="https://x/v.mp4", video_url="https://x/v.mp4", post_type="REELS"),
        dict(
            media_url="https://x/1.jpg",
            post_type="FEED",
            is_carousel=True,
            carousel_children=["https://x/1.jpg", "https://x/2.jpg"],
        ),
    ],
)
def test_unmapped_container_error_with_collaborators_prepends_spanish_hint_and_keeps_original(
    publisher, post_kwargs
):
    published = []

    def fake_post(url, data=None, **_kw):
        if url.endswith("/media_publish"):
            published.append(url)
        data = data or {}
        # En carrusel, los hijos no llevan colaboradores y se crean bien; el padre sí falla
        if post_kwargs.get("is_carousel") and data.get("is_carousel_item"):
            r = requests.Response()
            r.status_code = 200
            r._content = json.dumps({"id": "child-ok"}).encode()
            return r
        return _err_resp(UNMAPPED_ERROR)

    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch("services.publisher.instagram_publisher.requests.post", side_effect=fake_post),
    ):
        with pytest.raises(InstagramPublishError) as exc_info:
            publisher.publish_post(
                caption="Texto",
                instagram_account_id=1,
                collaborators=["no.existe"],
                **post_kwargs,
            )

    msg = str(exc_info.value)
    assert "comprueba que los colaboradores existen y son públicos" in msg.lower()
    assert "[100]" in msg
    assert "Invalid parameter" in msg
    assert published == []


@pytest.mark.parametrize("collaborators", [None, []])
def test_unmapped_container_error_without_collaborators_keeps_original_message(
    publisher, collaborators
):
    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch(
            "services.publisher.instagram_publisher.requests.post",
            return_value=_err_resp(UNMAPPED_ERROR),
        ),
    ):
        with pytest.raises(InstagramPublishError) as exc_info:
            publisher.publish_post(
                media_url="https://x/a.jpg",
                caption="Texto",
                instagram_account_id=1,
                post_type="FEED",
                collaborators=collaborators,
            )

    msg = str(exc_info.value)
    assert "colaboradores" not in msg.lower()
    assert "[100] OAuthException: Invalid parameter" in msg


def test_mapped_container_error_with_collaborators_does_not_prepend_collaborator_hint(publisher):
    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch(
            "services.publisher.instagram_publisher.requests.post",
            return_value=_err_resp(MAPPED_ERROR_190),
        ),
    ):
        with pytest.raises(InstagramPublishError) as exc_info:
            publisher.publish_post(
                media_url="https://x/a.jpg",
                caption="Texto",
                instagram_account_id=1,
                post_type="FEED",
                collaborators=["ana.foto"],
            )

    msg = str(exc_info.value)
    assert "[190]" in msg
    assert "colaboradores existen y son públicos" not in msg.lower()
