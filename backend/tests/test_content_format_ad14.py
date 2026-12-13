"""Tests adversariales AD-14.2 desde specs/zonas-seguras/spec.md.

Invariantes:
- Si `PUT /api/posts/{id}` cambia `post_type` respecto al guardado y no envía
  `content_format`, cuando el post ya tenía `content_format` se actualiza al formato
  del nuevo tipo (`post`, `reel`, `carousel`, `story`), normalizando variantes de
  Hermes/sync, para que `resolve_publish_type` publique el tipo elegido.
- Guardar sin cambiar el tipo nunca sobrescribe ni rellena `content_format` (incluidos
  valores de Hermes como `STORIES` o `REELS` y carruseles con `content_format='carousel'`).
"""

from typing import Any, Dict, Optional
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.publisher.instagram_publisher import resolve_publish_type
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase


@pytest.fixture
def api():
    async def user():
        return User(id=USER_ID, email="t@example.com")

    db = FakeSupabase({"posts": []})
    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        with patch("routes.posts_routes.admin_supabase"):
            yield TestClient(app), db
    finally:
        for dep, prev in ((get_current_user, prev_user), (get_user_supabase_client, prev_db)):
            if prev is None:
                app.dependency_overrides.pop(dep, None)
            else:
                app.dependency_overrides[dep] = prev


def _stored_post(
    post_type: str,
    content_format: Optional[str],
    content_structure: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "id": 1,
        "user_id": USER_ID,
        "content": "Texto",
        "post_type": post_type,
        "content_format": content_format,
        "content_structure": content_structure,
        "status": "draft",
        "media_url": "https://cdn.test/1.jpg",
        "scheduled_at": None,
        "created_at": "2026-06-27T12:00:00",
    }


def test_put_post_changing_post_to_story_without_content_format_publishes_as_story(api):
    client, db = api
    db.store["posts"] = [_stored_post("post", "post")]

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "",
            "post_type": "story",
            "status": "draft",
        },
    )

    assert resp.status_code == 200, resp.text
    saved = db.store["posts"][0]
    assert saved["content_format"] == "story"
    assert resolve_publish_type(saved)["post_type"] == "STORY"


def test_put_post_changing_story_to_post_without_content_format_publishes_as_feed(api):
    client, db = api
    db.store["posts"] = [_stored_post("story", "story")]

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "Caption de feed",
            "post_type": "post",
            "status": "draft",
        },
    )

    assert resp.status_code == 200, resp.text
    saved = db.store["posts"][0]
    assert saved["content_format"] == "post"
    assert resolve_publish_type(saved)["post_type"] == "FEED"


@pytest.mark.parametrize(
    "new_type,expected_format,expected_publish_type",
    [
        ("reel", "reel", "REELS"),
        ("REELS", "reel", "REELS"),
        ("VIDEO", "reel", "REELS"),
        ("STORIES", "story", "STORY"),
    ],
)
def test_put_post_changing_type_normalizes_hermes_and_sync_variants(
    api, new_type, expected_format, expected_publish_type
):
    client, db = api
    db.store["posts"] = [_stored_post("post", "post")]

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "Texto",
            "post_type": new_type,
            "status": "draft",
        },
    )

    assert resp.status_code == 200, resp.text
    saved = db.store["posts"][0]
    assert saved["content_format"] == expected_format
    assert resolve_publish_type(saved)["post_type"] == expected_publish_type


def test_put_post_changing_story_to_feed_or_image_publishes_as_feed(api):
    client, db = api
    for target in ("FEED", "IMAGE"):
        db.store["posts"] = [_stored_post("STORIES", "story")]
        resp = client.put(
            "/api/posts/1",
            data={
                "content": "Texto",
                "post_type": target,
                "status": "draft",
            },
        )
        assert resp.status_code == 200, resp.text
        saved = db.store["posts"][0]
        assert saved["content_format"] == "post"
        assert resolve_publish_type(saved)["post_type"] == "FEED"


@pytest.mark.parametrize(
    "stored_type,stored_format,sent_type",
    [
        ("post", "post", "post"),
        ("post", "carousel", "post"),
        ("story", "story", "story"),
        ("reel", "reel", "reel"),
        ("STORIES", None, "STORIES"),
        ("STORIES", "story", "STORIES"),
        ("REELS", None, "REELS"),
        ("REELS", "reel", "REELS"),
        ("FEED", None, "FEED"),
    ],
)
def test_put_post_without_type_change_never_touches_content_format(
    api, stored_type, stored_format, sent_type
):
    client, db = api
    db.store["posts"] = [_stored_post(stored_type, stored_format)]

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "Texto editado",
            "post_type": sent_type,
            "status": "draft",
        },
    )

    assert resp.status_code == 200, resp.text
    assert db.store["posts"][0]["content_format"] == stored_format
    assert db.store["posts"][0]["content"] == "Texto editado"


def test_put_post_changing_type_when_content_format_was_null_leaves_it_null(api):
    client, db = api
    db.store["posts"] = [_stored_post("post", None)]

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "",
            "post_type": "story",
            "status": "draft",
        },
    )

    assert resp.status_code == 200, resp.text
    saved = db.store["posts"][0]
    assert saved["content_format"] is None
    assert resolve_publish_type(saved)["post_type"] == "STORY"
