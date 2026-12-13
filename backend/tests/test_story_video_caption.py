"""Stories de foto o vídeo y sin caption (specs/instagram-publish y zonas-seguras, AD-11)."""

import json
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
import requests
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.publisher.instagram_publisher import InstagramPublisher
from tests.conftest import USER_ID

ACCOUNT = {"access_token": "tok", "instagram_user_id": "ig-1", "base_url": "https://graph.test"}


def _resp(body: Dict[str, Any]) -> requests.Response:
    r = requests.Response()
    r.status_code = 200
    r._content = json.dumps(body).encode()
    return r


def _publish_story(media_url: str):
    """Publica una Story con Instagram simulado; devuelve (payloads de contenedor, mock de la espera)."""
    with patch("services.publisher.instagram_publisher.get_supabase_admin_client"):
        publisher = InstagramPublisher()
    created: List[Dict[str, Any]] = []

    def fake_post(url, data=None, **_kw):
        created.append(dict(data or {}))
        return _resp({"id": "container-1"})

    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container") as wait,
        patch.object(publisher, "_publish_container", return_value="media-1"),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/p/x"}
        ),
        patch("services.publisher.instagram_publisher.requests.post", side_effect=fake_post),
    ):
        publisher.publish_post(
            instagram_account_id=1, caption="Texto", post_type="STORY", media_url=media_url
        )
    return created, wait


@pytest.mark.parametrize(
    "url",
    [
        "https://s.test/posts/drafts/a.mp4",
        "https://s.test/posts/drafts/a.MOV",
        "https://s.test/posts/drafts/a.mp4?token=x.jpg",
        # get_public_url de Supabase puede terminar en "?"
        "https://s.test/posts/drafts/a.mp4?",
    ],
)
def test_video_story_is_sent_as_video_without_caption(url):
    created, _ = _publish_story(url)

    assert len(created) == 1
    assert created[0]["media_type"] == "STORIES"
    assert created[0]["video_url"] == url
    assert "image_url" not in created[0]
    assert "caption" not in created[0]


def test_video_story_waits_as_long_as_a_reel():
    _, wait = _publish_story("https://s.test/posts/drafts/a.mp4")

    assert wait.call_args.kwargs.get("max_checks") == 24


@pytest.mark.parametrize(
    "url",
    [
        "https://s.test/posts/drafts/a.jpg",
        "https://s.test/posts/drafts/a.jpg?name=clip.mp4",
        "https://s.test/posts/mp4/a.png",
    ],
)
def test_photo_story_is_still_sent_as_image(url):
    created, _ = _publish_story(url)

    assert created[0]["media_type"] == "STORIES"
    assert created[0]["image_url"] == url
    assert "video_url" not in created[0]
    assert "caption" not in created[0]


@pytest.fixture
def api():
    async def user():
        return User(id=USER_ID, email="t@example.com")

    sup = MagicMock()
    row = {
        "id": 1,
        "user_id": USER_ID,
        "content": "",
        "post_type": "story",
        "status": "draft",
        "created_at": "2026-06-27T12:00:00",
    }
    sup.table.return_value.insert.return_value.execute.return_value = MagicMock(data=[row])
    sup.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": 1, "media_url": None}]
    )
    sup.table.return_value.update.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[row]
    )
    prev_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = user
    app.dependency_overrides[get_user_supabase_client] = lambda: sup
    with patch("routes.posts_routes.admin_supabase"):
        yield TestClient(app), sup
    app.dependency_overrides.pop(get_user_supabase_client, None)
    if prev_user is None:
        app.dependency_overrides.pop(get_current_user, None)
    else:
        app.dependency_overrides[get_current_user] = prev_user


def _form(**extra) -> Dict[str, Any]:
    return {"content": "", "status": "draft", "notify_telegram": False, **extra}


STORY_FORMS = [
    {"post_type": "story", "content_format": "story"},
    {"post_type": "story"},
    {"post_type": "STORIES"},
]


@pytest.mark.parametrize("kind", STORY_FORMS)
def test_create_story_without_caption(api, kind):
    client, sup = api

    resp = client.post("/api/posts", data=_form(**kind))

    assert resp.status_code == 200, resp.text
    assert sup.table.return_value.insert.call_args[0][0]["content"] == ""


@pytest.mark.parametrize("kind", STORY_FORMS)
def test_update_story_without_caption(api, kind):
    client, sup = api

    resp = client.put("/api/posts/1", data=_form(**kind))

    assert resp.status_code == 200, resp.text
    assert sup.table.return_value.update.call_args[0][0]["content"] == ""


@pytest.mark.parametrize("kind", ["post", "reel", "carousel"])
def test_other_formats_still_require_a_caption(api, kind):
    client, sup = api

    created = client.post("/api/posts", data=_form(post_type=kind))
    updated = client.put("/api/posts/1", data=_form(post_type=kind))

    assert created.status_code == 422, created.text
    assert updated.status_code == 422, updated.text
    sup.table.return_value.insert.assert_not_called()
    sup.table.return_value.update.assert_not_called()
