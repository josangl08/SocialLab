"""Tests adversariales para impedir entrega mixta Telegram + Instagram (bloque 22.1d, S7).

Contrato desde `specs/story-sequences/spec.md` («Telegram se agota a mitad»):
- Programar con `delivery=instagram` una secuencia con alguna pantalla `sent` devuelve 409
  y no escribe nada ni llama al scheduler.
- Programar con `delivery=telegram` esa misma secuencia sí se admite.
"""

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-mix-owner", email="owner@example.com")
OTHER = User(id="user-mix-other", email="other@example.com")
ACCOUNT_ID = 12


def _partial_telegram_sequence(
    post_id: int = 920,
    *,
    delivery: str | None = "telegram",
    status: str = "failed",
    user_id: str = OWNER.id,
) -> dict[str, Any]:
    structure: dict[str, Any] = {
        "topic": "Receta del domingo",
        "frames": [
            {
                "index": 1,
                "role": "hook",
                "text": "Paso 1",
                "rendered_url": f"https://cdn.example.test/{post_id}/1.jpg",
                "state": "sent",
            },
            {
                "index": 2,
                "role": "body",
                "text": "Paso 2",
                "rendered_url": f"https://cdn.example.test/{post_id}/2.jpg",
                "state": "sent",
            },
            {
                "index": 3,
                "role": "body",
                "text": "Paso 3",
                "rendered_url": f"https://cdn.example.test/{post_id}/3.jpg",
                "state": "pending",
            },
            {
                "index": 4,
                "role": "cta",
                "text": "Paso 4",
                "rendered_url": f"https://cdn.example.test/{post_id}/4.jpg",
                "state": "pending",
            },
        ],
    }
    if delivery is not None:
        structure["delivery"] = delivery
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Secuencia parcial",
        "post_type": "STORIES",
        "content_format": "story",
        "status": status,
        "scheduled_at": None,
        "media_url": f"https://cdn.example.test/{post_id}/1.jpg",
        "content_structure": structure,
    }


def _client(db: FakeSupabase, user: User = OWNER) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    app.dependency_overrides.clear()


def test_schedule_instagram_with_sent_frame_returns_409_and_does_not_write():
    """Programar en Instagram con pantallas ya enviadas por Telegram devuelve 409 y no muta."""
    post = _partial_telegram_sequence(status="failed", delivery="telegram")
    db = FakeSupabase(
        {
            "posts": [post],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "telegram_chat_id": "999"}
            ],
            "scheduled_jobs": [],
        }
    )
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    scheduler = MagicMock()
    client = _client(db)

    with (
        patch("routes.story_routes.scheduling_enabled", return_value=True),
        patch("routes.story_routes.get_scheduler", return_value=scheduler),
    ):
        resp = client.put(
            f"/api/stories/{post['id']}/schedule",
            json={"delivery": "instagram", "scheduled_at": future},
        )

    assert resp.status_code == 409, resp.text
    row = db.store["posts"][0]
    assert row["status"] == "failed"
    assert row["scheduled_at"] is None
    assert row["content_structure"]["delivery"] == "telegram"
    scheduler.schedule_post.assert_not_called()


def test_schedule_instagram_with_sent_frame_and_missing_delivery_returns_409():
    """Aunque falte `delivery` en el JSON, una pantalla en `sent` impide pasarla a Instagram."""
    post = _partial_telegram_sequence(post_id=921, status="draft", delivery=None)
    db = FakeSupabase(
        {
            "posts": [post],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "telegram_chat_id": "999"}
            ],
            "scheduled_jobs": [],
        }
    )
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    scheduler = MagicMock()
    client = _client(db)

    with (
        patch("routes.story_routes.scheduling_enabled", return_value=True),
        patch("routes.story_routes.get_scheduler", return_value=scheduler),
    ):
        resp = client.put(
            f"/api/stories/{post['id']}/schedule",
            json={"delivery": "instagram", "scheduled_at": future},
        )

    assert resp.status_code == 409, resp.text
    assert db.store["posts"][0]["status"] == "draft"
    assert db.store["posts"][0]["content_structure"].get("delivery") is None
    scheduler.schedule_post.assert_not_called()


def test_schedule_telegram_with_sent_frame_is_allowed():
    """Continuar por Telegram con pantallas ya en `sent` sí se admite."""
    post = _partial_telegram_sequence(post_id=922, status="failed", delivery="telegram")
    db = FakeSupabase(
        {
            "posts": [post],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "telegram_chat_id": "999"}
            ],
            "scheduled_jobs": [],
        }
    )
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    scheduler = MagicMock()
    client = _client(db)

    with (
        patch("routes.story_routes.scheduling_enabled", return_value=True),
        patch("routes.story_routes.get_scheduler", return_value=scheduler),
    ):
        resp = client.put(
            f"/api/stories/{post['id']}/schedule",
            json={"delivery": "telegram", "scheduled_at": future},
        )

    assert resp.status_code == 200, resp.text
    row = db.store["posts"][0]
    assert row["status"] == "scheduled"
    assert row["content_structure"]["delivery"] == "telegram"
    scheduler.schedule_post.assert_called_once()


def test_schedule_mixed_delivery_foreign_user_returns_404():
    """Un usuario ajeno recibe 404 y no modifica la secuencia."""
    post = _partial_telegram_sequence(post_id=923, user_id=OWNER.id)
    db = FakeSupabase(
        {
            "posts": [post],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "telegram_chat_id": "999"}
            ],
            "scheduled_jobs": [],
        }
    )
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    scheduler = MagicMock()
    client = _client(db, user=OTHER)

    with (
        patch("routes.story_routes.scheduling_enabled", return_value=True),
        patch("routes.story_routes.get_scheduler", return_value=scheduler),
    ):
        resp = client.put(
            f"/api/stories/{post['id']}/schedule",
            json={"delivery": "instagram", "scheduled_at": future},
        )

    assert resp.status_code == 404
    assert db.store["posts"][0]["status"] == "failed"
    scheduler.schedule_post.assert_not_called()
