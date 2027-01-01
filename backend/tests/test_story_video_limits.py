"""Tests adversariales para límites de vídeo en Drive y Telegram (block 13.3)."""

from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.story_sequence_service import TELEGRAM_FILE_MAX_BYTES, deliver
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-owner", email="owner@example.com")
ACCOUNT_ID = 12
POST_ID = 501
STORY_VIDEO_MAX_BYTES = 100 * 1024 * 1024


def _mp4_bytes(size: int = 128) -> bytes:
    header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    return header + b"\x00" * max(0, size - len(header))


def _seq_row(delivery: str = "instagram", rendered_url: str | None = "https://cdn.test/1.jpg"):
    return {
        "id": POST_ID,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Vídeo",
        "media_url": rendered_url,
        "post_type": "STORIES",
        "content_format": "story",
        "status": "draft",
        "created_at": "2026-12-16T08:00:00+00:00",
        "content_structure": {
            "delivery": delivery,
            "frames": [
                {
                    "index": 1,
                    "role": "hook",
                    "text": "Mira esto",
                    "sticker": None,
                    "media_type": "video"
                    if rendered_url and rendered_url.endswith(".mp4")
                    else "image",
                    "rendered_url": rendered_url,
                    "state": "pending",
                },
                {
                    "index": 2,
                    "role": "cta",
                    "text": "Segunda",
                    "sticker": None,
                    "media_type": "image",
                    "rendered_url": "https://cdn.test/2.jpg",
                    "state": "pending",
                },
            ],
        },
    }


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_drive_video_over_100mb_rejected_413_without_downloading() -> None:
    db = FakeSupabase(
        {
            "posts": [_seq_row()],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "UTC"}
            ],
            "scheduled_jobs": [],
        }
    )
    drive = MagicMock()
    drive.get_file_metadata.return_value = {
        "mimeType": "video/mp4",
        "size": str(STORY_VIDEO_MAX_BYTES + 1),
    }
    drive.service.files.return_value.get.return_value.execute.return_value = {
        "mimeType": "video/mp4",
        "size": str(STORY_VIDEO_MAX_BYTES + 1),
    }
    drive.get_image_bytes.side_effect = AssertionError(
        "No debe descargar un vídeo de Drive que ya anuncia más de 100 MB"
    )

    app.dependency_overrides[get_current_user] = lambda: OWNER
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.story_routes.get_drive_connector", return_value=drive),
    ):
        res = TestClient(app).patch(
            f"/api/stories/{POST_ID}/frames/1", json={"drive_file_id": "big-video-1"}
        )

    assert res.status_code == 413
    drive.get_image_bytes.assert_not_called()
    assert (
        db.store["posts"][0]["content_structure"]["frames"][0]["rendered_url"]
        == "https://cdn.test/1.jpg"
    )


def test_telegram_video_over_50mb_sent_as_link_even_without_content_length() -> None:
    db = FakeSupabase(
        {
            "posts": [_seq_row(delivery="telegram", rendered_url="https://cdn.test/1.mp4")],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": OWNER.id,
                    "telegram_chat_id": "999",
                    "primary_timezone": "UTC",
                }
            ],
        }
    )
    # HEAD sin Content-Length: no se conoce el tamaño antes de descargar
    head_resp = MagicMock(headers={})
    big_get_resp = MagicMock(status_code=200, content=_mp4_bytes(TELEGRAM_FILE_MAX_BYTES + 1))
    small_get_resp = MagicMock(status_code=200, content=b"\xff\xd8\xff\xe0jpg")

    methods_called: List[str] = []

    async def _fake_tg(method: str, payload: Dict[str, Any], files: Any = None):
        methods_called.append(f"{method}:{payload.get('caption') or payload.get('text', '')}")
        return {"ok": True}

    fake_tg = MagicMock()
    fake_tg._make_request = AsyncMock(side_effect=_fake_tg)

    def _fake_get(url: str, **_kwargs: Any):
        return big_get_resp if url.endswith(".mp4") else small_get_resp

    with (
        patch("services.story_sequence_service.httpx.head", return_value=head_resp),
        patch("services.story_sequence_service.httpx.get", side_effect=_fake_get),
        patch("services.telegram_service.TelegramService", return_value=fake_tg),
    ):
        deliver(db, MagicMock(), db.store["posts"][0])

    # Frame 1 (vídeo > 50 MB sin Content-Length) → sendMessage con el enlace, nunca sendDocument
    assert any(
        m.startswith("sendMessage:") and "https://cdn.test/1.mp4" in m for m in methods_called
    )
    assert not any(m.startswith("sendDocument:") and "1 de 2" in m for m in methods_called)
    # Frame 2 (imagen pequeña) → sendDocument normal
    assert any(m.startswith("sendDocument:") and "2 de 2" in m for m in methods_called)


def test_telegram_video_head_error_and_exact_50mb_sent_as_document() -> None:
    db = FakeSupabase(
        {
            "posts": [_seq_row(delivery="telegram", rendered_url="https://cdn.test/1.mp4")],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": OWNER.id,
                    "telegram_chat_id": "999",
                    "primary_timezone": "UTC",
                }
            ],
        }
    )
    exact_get_resp = MagicMock(status_code=200, content=_mp4_bytes(TELEGRAM_FILE_MAX_BYTES))
    small_get_resp = MagicMock(status_code=200, content=b"\xff\xd8\xff\xe0jpg")
    methods_called: List[str] = []

    async def _fake_tg(method: str, payload: Dict[str, Any], files: Any = None):
        methods_called.append(method)
        return {"ok": True}

    fake_tg = MagicMock()
    fake_tg._make_request = AsyncMock(side_effect=_fake_tg)

    def _fake_get(url: str, **_kwargs: Any):
        return exact_get_resp if url.endswith(".mp4") else small_get_resp

    with (
        patch(
            "services.story_sequence_service.httpx.head",
            side_effect=httpx.ConnectError("no head"),
        ),
        patch("services.story_sequence_service.httpx.get", side_effect=_fake_get),
        patch("services.telegram_service.TelegramService", return_value=fake_tg),
    ):
        deliver(db, MagicMock(), db.store["posts"][0])

    # 50 MB exactos siguen entrando como sendDocument
    assert methods_called[:2] == ["sendDocument", "sendDocument"]
