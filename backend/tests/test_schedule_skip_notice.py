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

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "telegram_chat_id": "main-chat-10",
                    "telegram_settings": {
                        "destinations": {
                            "stories": {"chat_id": "-100777", "thread_id": 42, "label": "#stories"}
                        }
                    },
                    "studio_schedule": {},
                }
            ]
        }
    )

    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            return_value=MagicMock(status_code=200),
        ) as mock_post,
    ):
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

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 11,
                    "telegram_chat_id": "main-chat-11",
                    "telegram_settings": {
                        "review_mode": {"radar": "none"},
                        "notify_failures": {"radar": False},
                    },
                    "studio_schedule": {},
                }
            ]
        }
    )

    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            return_value=MagicMock(status_code=200),
        ) as mock_post,
    ):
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

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 12,
                    "telegram_chat_id": "main-chat-12",
                    "telegram_settings": {},
                    "studio_schedule": {
                        "editorial_planner": {"freq": "weekly", "day": 6, "hour": 22}
                    },
                }
            ]
        }
    )

    occ1 = "2026-11-22T22:00:00+00:00"
    occ2 = "2026-11-29T22:00:00+00:00"

    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            return_value=MagicMock(status_code=200),
        ) as mock_post,
    ):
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

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 13,
                    "telegram_chat_id": None,
                    "telegram_settings": {},
                    "studio_schedule": {},
                }
            ]
        }
    )

    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db),
        patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post,
    ):
        sent = await notify_schedule_skipped(13, "daily_stories", "2026-11-24T07:00:00+00:00")

    assert sent is False
    mock_post.assert_not_called()
    assert fake_db.store["instagram_accounts"][0]["studio_schedule"] == {}


@pytest.mark.asyncio
async def test_notify_schedule_skipped_telegram_error_never_raises():
    """AD-5: Best-effort — un error de Telegram no lanza ni rompe el job."""
    from services.telegram_review import notify_schedule_skipped

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 14,
                    "telegram_chat_id": "main-chat-14",
                    "telegram_settings": {},
                    "studio_schedule": {},
                }
            ]
        }
    )

    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            side_effect=RuntimeError("Telegram timeout"),
        ),
    ):
        sent = await notify_schedule_skipped(
            14, "repurposing_evergreen", "2026-11-23T06:00:00+00:00"
        )

    assert sent is False


@pytest.mark.asyncio
async def test_notify_schedule_skipped_includes_deadline_hour_in_account_timezone():
    """Spec: El aviso incluye la hora límite («hasta las HH:MM») en la zona horaria de la cuenta."""
    from services.telegram_review import notify_schedule_skipped

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 15,
                    "primary_timezone": "Asia/Kuching",  # UTC+8
                    "detected_timezone": None,
                    "telegram_chat_id": "main-chat-15",
                    "telegram_settings": {},
                    "studio_schedule": {},
                }
            ]
        }
    )

    # 07:00 UTC == 15:00 Asia/Kuching -> límite +6 h = 21:00 en la zona de la cuenta
    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            return_value=MagicMock(status_code=200),
        ) as mock_post,
    ):
        sent = await notify_schedule_skipped(15, "daily_stories", "2026-11-24T07:00:00+00:00")

    assert sent is True
    payload = mock_post.call_args.kwargs["json"]
    assert "hasta las 21:00" in payload["text"].lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("occurrence_utc_iso", "expected_phrase"),
    [
        # Lunes 2026-11-23 22:00 Asia/Kuching -> cambia semana a medianoche; última comprobación válida 23:00
        ("2026-11-23T14:00:00+00:00", "hasta las 23:00"),
        # Lunes 2026-11-23 18:00 Asia/Kuching -> cambia semana a medianoche; última comprobación válida 23:00
        ("2026-11-23T10:00:00+00:00", "hasta las 23:00"),
        # Domingo 2026-11-22 22:00 Asia/Kuching -> lunes 04:00 sigue en la misma semana; límite 04:00
        ("2026-11-22T14:00:00+00:00", "hasta las 04:00"),
    ],
)
async def test_notify_schedule_skipped_editorial_deadline_respects_week_change(
    occurrence_utc_iso, expected_phrase
):
    """
    Spec: Sesión sin revisar — en el Editorial anuncia la última comprobación horaria que aún lanza
    (23:00 si a medianoche cambia la semana; +6 h si no cambia, p. ej. domingo 22:00 -> 04:00).
    """
    from services.telegram_review import notify_schedule_skipped

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 16,
                    "primary_timezone": "Asia/Kuching",  # UTC+8
                    "detected_timezone": None,
                    "telegram_chat_id": "main-chat-16",
                    "telegram_settings": {},
                    "studio_schedule": {},
                }
            ]
        }
    )

    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake_db),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            return_value=MagicMock(status_code=200),
        ) as mock_post,
    ):
        sent = await notify_schedule_skipped(16, "editorial_planner", occurrence_utc_iso)

    assert sent is True
    payload = mock_post.call_args.kwargs["json"]
    assert expected_phrase in payload["text"].lower()
