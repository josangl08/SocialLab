"""Tests adversariales para Story activa en vídeo sin portada (bloque 22.1e, S1 backend).

Contrato desde `specs/story-sequences/spec.md` («Story activa en vídeo sin portada»):
- Cuando una Story activa es un vídeo sin portada, `GET /api/stories` no devuelve la URL
  del vídeo como imagen (`media_url` es `None`).
- Si sí tiene portada (`cover_url` o `media_thumbnail_url`), devuelve la portada.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-vid-owner", email="owner@example.com")
ACCOUNT_ID = 12


def _iso_hours_ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def _client(db: FakeSupabase) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: OWNER
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    app.dependency_overrides.clear()


def test_active_sequence_video_frame_without_cover_returns_none_media_url():
    """Una pantalla de secuencia en vídeo sin portada nunca devuelve el `.mp4` como imagen."""
    video_url = "https://storage.local/stories/950/1.mp4"
    img_url = "https://storage.local/stories/950/2.jpg"
    seq = {
        "id": 950,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Secuencia mixta",
        "post_type": "STORIES",
        "content_format": "story",
        "status": "scheduled",
        "media_url": video_url,
        "created_at": _iso_hours_ago(5),
        "content_structure": {
            "frames": [
                {
                    "index": 1,
                    "role": "hook",
                    "text": "Vídeo sin portada",
                    "media_type": "video",
                    "rendered_url": video_url,
                    "cover_url": None,
                    "state": "published",
                    "instagram_post_id": "ig-seq-vid-1",
                    "published_at": _iso_hours_ago(2),
                },
                {
                    "index": 2,
                    "role": "body",
                    "text": "Foto normal",
                    "media_type": "image",
                    "rendered_url": img_url,
                    "state": "published",
                    "instagram_post_id": "ig-seq-img-2",
                    "published_at": _iso_hours_ago(1.5),
                },
            ]
        },
    }
    db = FakeSupabase(
        {
            "posts": [seq],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "UTC"}
            ],
        }
    )
    client = _client(db)
    with patch("routes.story_routes._story_views", return_value={}):
        resp = client.get(f"/api/stories?account_id={ACCOUNT_ID}")

    assert resp.status_code == 200, resp.text
    active = {item["instagram_post_id"]: item for item in resp.json()["active"]}
    assert active["ig-seq-vid-1"]["media_url"] is None
    assert active["ig-seq-img-2"]["media_url"] == img_url


def test_active_sequence_video_frame_with_cover_returns_cover_url():
    """Con portada, la Story activa en vídeo devuelve su `cover_url`."""
    cover_url = "https://storage.local/stories/951/1_cover.jpg"
    seq = {
        "id": 951,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Secuencia con portada",
        "post_type": "STORIES",
        "content_format": "story",
        "status": "scheduled",
        "media_url": "https://storage.local/stories/951/1.mp4",
        "created_at": _iso_hours_ago(5),
        "content_structure": {
            "frames": [
                {
                    "index": 1,
                    "role": "hook",
                    "text": "Vídeo con portada",
                    "media_type": "video",
                    "rendered_url": "https://storage.local/stories/951/1.mp4",
                    "cover_url": cover_url,
                    "state": "published",
                    "instagram_post_id": "ig-seq-vid-cov",
                    "published_at": _iso_hours_ago(2),
                },
                {
                    "index": 2,
                    "role": "cta",
                    "text": "Segunda",
                    "media_type": "image",
                    "rendered_url": "https://storage.local/stories/951/2.jpg",
                    "state": "pending",
                },
            ]
        },
    }
    db = FakeSupabase(
        {
            "posts": [seq],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "UTC"}
            ],
        }
    )
    client = _client(db)
    with patch("routes.story_routes._story_views", return_value={}):
        resp = client.get(f"/api/stories?account_id={ACCOUNT_ID}")

    assert resp.status_code == 200, resp.text
    active = {item["instagram_post_id"]: item for item in resp.json()["active"]}
    assert active["ig-seq-vid-cov"]["media_url"] == cover_url


def test_active_single_video_story_without_cover_returns_none_media_url():
    """Una Story suelta en vídeo (`.mp4` o `.mov?v=...`) sin portada devuelve `media_url=None`."""
    single_mp4 = {
        "id": 952,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "instagram_post_id": "ig-single-mp4",
        "content": "Story vídeo mp4",
        "post_type": "VIDEO",
        "content_format": "story",
        "status": "published",
        "media_url": "https://storage.local/stories/952.mp4",
        "media_thumbnail_url": None,
        "publication_date": _iso_hours_ago(3),
        "created_at": _iso_hours_ago(4),
    }
    single_mov = {
        "id": 953,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "instagram_post_id": "ig-single-mov",
        "content": "Story vídeo mov",
        "post_type": "STORIES",
        "content_format": "story",
        "status": "published",
        "media_url": "https://storage.local/stories/953.mov?v=abc123",
        "media_thumbnail_url": None,
        "publication_date": _iso_hours_ago(2),
        "created_at": _iso_hours_ago(3),
    }
    single_with_thumb = {
        "id": 954,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "instagram_post_id": "ig-single-thumb",
        "content": "Story vídeo con portada",
        "post_type": "STORIES",
        "content_format": "story",
        "status": "published",
        "media_url": "https://storage.local/stories/954.mp4",
        "media_thumbnail_url": "https://storage.local/stories/954_thumb.jpg",
        "publication_date": _iso_hours_ago(1),
        "created_at": _iso_hours_ago(2),
    }
    db = FakeSupabase(
        {
            "posts": [single_mp4, single_mov, single_with_thumb],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "UTC"}
            ],
        }
    )
    client = _client(db)
    with patch("routes.story_routes._story_views", return_value={}):
        resp = client.get(f"/api/stories?account_id={ACCOUNT_ID}")

    assert resp.status_code == 200, resp.text
    active = {item["instagram_post_id"]: item for item in resp.json()["active"]}
    assert active["ig-single-mp4"]["media_url"] is None
    assert active["ig-single-mov"]["media_url"] is None
    assert active["ig-single-thumb"]["media_url"] == "https://storage.local/stories/954_thumb.jpg"
