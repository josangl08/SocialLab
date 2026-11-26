"""
Tests desde specs/programacion-fabricas/spec.md y design.md (AD-5)
para `notify_schedule_skipped(account_id, factory, occurrence_iso)` en `telegram_review.py`.
"""
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.fake_supabase import FakeSupabase

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "mock-bot-token")
os.environ.setdefault("FRONTEND_URL", "https://app.sociallab.com")


@pytest.mark.asyncio
async def test_notify_schedule_skipped_routes_to_destination_with_topic_and_factory_label():
    """
    Spec: Sesión sin revisar -> envía al chat y tema de la fábrica (`destination_for`)
    nombrando la fábrica (`_label`).
    """
    from services.telegram_review import notify_schedule_skipped

    fake_db = FakeSupabase({
        "instagram_accounts": [{
            "id": 10,
            "telegram_chat_id": "main-chat-10",
            "telegram_settings": {
                "destinations": {
                    "stories": {"chat_id": "-100777", "thread_id": 42, "label": "#stories"}
                }
            },
            "studio_schedule": {},
        }]
    })

    with patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db), \
         patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=MagicMock(status_code=200)) as mock_post:
        sent = await notify_schedule_skipped(10, "daily_stories", "2026-11-24T07:00:00+08:00")

    assert sent is True
    mock_post.assert_awaited_once()
    payload = mock_post.call_args.kwargs["json"]
    assert payload["chat_id"] == "-100777"
    assert payload["message_thread_id"] == 42
    assert "Stories Diarias" in payload["text"]


@pytest.mark.asyncio
async def test_notify_schedule_skipped_ignores_review_mode_none():
    """Spec: El aviso ignora el modo de revisión ('none')."""
    from services.telegram_review import notify_schedule_skipped

    fake_db = FakeSupabase({
        "instagram_accounts": [{
            "id": 11,
            "telegram_chat_id": "main-chat-11",
            "telegram_settings": {
                "review_mode": {"radar": "none"},
                "notify_failures": {"radar": False},
            },
            "studio_schedule": {},
        }]
    })

    with patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db), \
         patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=MagicMock(status_code=200)) as mock_post:
        sent = await notify_schedule_skipped(11, "radar_intelligence", "2026-11-23T07:00:00+00:00")

    assert sent is True
    mock_post.assert_awaited_once()
    payload = mock_post.call_args.kwargs["json"]
    assert payload["chat_id"] == "main-chat-11"
    assert "Radar" in payload["text"]


@pytest.mark.asyncio
async def test_notify_schedule_skipped_once_per_occurrence_and_again_next_occurrence():
    """Spec: El aviso no se repite en la misma ocurrencia (`last_skip_notice`), y vuelve a avisar en la siguiente."""
    from services.telegram_review import notify_schedule_skipped

    fake_db = FakeSupabase({
        "instagram_accounts": [{
            "id": 12,
            "telegram_chat_id": "main-chat-12",
            "telegram_settings": {},
            "studio_schedule": {
                "editorial_planner": {"freq": "weekly", "day": 6, "hour": 22}
            },
        }]
    })

    occ1 = "2026-11-22T22:00:00+00:00"
    occ2 = "2026-11-29T22:00:00+00:00"

    with patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db), \
         patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=MagicMock(status_code=200)) as mock_post:
        first = await notify_schedule_skipped(12, "editorial_planner", occ1)
        second = await notify_schedule_skipped(12, "editorial_planner", occ1)
        next_occ = await notify_schedule_skipped(12, "editorial_planner", occ2)

    assert first is True
    assert second is False
    assert next_occ is True
    assert mock_post.await_count == 2
    saved_entry = fake_db.store["instagram_accounts"][0]["studio_schedule"]["editorial_planner"]
    assert saved_entry["last_skip_notice"] == occ2
    # Preserva la configuración existente de la fábrica
    assert saved_entry["freq"] == "weekly"
    assert saved_entry["hour"] == 22


@pytest.mark.asyncio
async def test_notify_schedule_skipped_without_chat_does_not_send_or_mark():
    """Spec: Sin Telegram configurado -> no envía ni marca `last_skip_notice`."""
    from services.telegram_review import notify_schedule_skipped

    fake_db = FakeSupabase({
        "instagram_accounts": [{
            "id": 13,
            "telegram_chat_id": None,
            "telegram_settings": {},
            "studio_schedule": {},
        }]
    })

    with patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db), \
         patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        sent = await notify_schedule_skipped(13, "daily_stories", "2026-11-24T07:00:00+00:00")

    assert sent is False
    mock_post.assert_not_called()
    assert fake_db.store["instagram_accounts"][0]["studio_schedule"] == {}


@pytest.mark.asyncio
async def test_notify_schedule_skipped_telegram_error_never_raises():
    """AD-5: Best-effort — un error de Telegram no lanza ni rompe el job."""
    from services.telegram_review import notify_schedule_skipped

    fake_db = FakeSupabase({
        "instagram_accounts": [{
            "id": 14,
            "telegram_chat_id": "main-chat-14",
            "telegram_settings": {},
            "studio_schedule": {},
        }]
    })

    with patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db), \
         patch("httpx.AsyncClient.post", new_callable=AsyncMock, side_effect=RuntimeError("Telegram timeout")):
        sent = await notify_schedule_skipped(14, "repurposing_evergreen", "2026-11-23T06:00:00+00:00")

    assert sent is False
