"""
Tests desde spec ("Fábrica Telegram", "Avisos", AD-20) con adversarial-tests:
1. GET /api/telegram/settings/{account_id}:
   - Defaults cuando telegram_settings es null o vacío (briefing enabled=True, hour=9, notify_status=True, notify_reconnect=True, review_mode: editorial='review', resto='none')
   - Configuración personalizada guardada
   - Cuenta ajena -> 403 Forbidden
   - Cuenta inexistente -> 404 Not Found
2. PATCH /api/telegram/settings/{account_id}:
   - Actualización parcial (briefing, notify_status, notify_reconnect, review_mode)
   - Validación: hour debe ser entre 0 y 23 (422 si < 0 o > 23)
   - Validación: review_mode debe ser 'none', 'notify' o 'review' (422 si inválido)
   - Cuenta ajena -> 403 Forbidden
3. Briefing diario por zona horaria de la cuenta:
   - Envío solo a la hora configurada en la zona horaria de la cuenta
   - Idempotente: una sola vez al día aunque el job corra cada hora o se re-ejecute
   - Desactivado (briefing.enabled=False) -> no se envía
4. Avisos condicionados:
   - notify_status=False -> no se envían avisos de publicación
   - notify_reconnect=False -> no se envían recordatorios de reconexión
"""

import copy
import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import datetime, date, timezone
from fastapi.testclient import TestClient
from zoneinfo import ZoneInfo

from main import app
from auth.dependencies import get_current_user
from models.schemas import User

USER_ID = "user-telegram-settings-1"
OTHER_USER_ID = "user-telegram-settings-2"

CURRENT_USER = User(id=USER_ID, email="owner@example.com")
OTHER_USER = User(id=OTHER_USER_ID, email="other@example.com")


@pytest.fixture
def client():
    app.dependency_overrides[get_current_user] = lambda: CURRENT_USER
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def mock_supabase():
    with patch("database.supabase_client.get_supabase_admin_client") as mock_get_admin:
        admin_client = MagicMock()
        mock_get_admin.return_value = admin_client
        yield admin_client


# ---------------------------------------------------------------------------
# 1. GET /api/telegram/settings/{account_id}
# ---------------------------------------------------------------------------


def test_get_telegram_settings_returns_defaults_when_null(client, mock_supabase):
    """
    Spec: Fábrica Telegram / Configuración
    Cuenta sin telegram_settings devuelve defaults que reproducen el comportamiento actual:
    - briefing: {enabled: true, hour: 9}
    - notify_status: true
    - notify_reconnect: true
    - review_mode: editorial='review', resto='none'
    """
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(
            data=[
                {
                    "id": 101,
                    "user_id": USER_ID,
                    "telegram_chat_id": "chat-101",
                    "telegram_settings": None,
                }
            ]
        )
    )

    response = client.get("/api/telegram/settings/101")
    assert response.status_code == 200
    data = response.json()
    assert data["briefing"] == {"enabled": True, "hour": 9}
    assert data["notify_status"] is True
    assert data["notify_reconnect"] is True
    assert data["review_mode"]["editorial"] == "review"
    assert data["review_mode"]["quick_reaction"] == "none"
    assert data["review_mode"]["stories"] == "none"
    assert data["review_mode"]["recycling"] == "none"
    assert data["review_mode"]["radar"] == "none"
    assert data["review_mode"]["learning"] == "none"


def test_get_telegram_settings_returns_saved_settings(client, mock_supabase):
    """
    Devuelve los ajustes personalizados almacenados en instagram_accounts.telegram_settings.
    """
    custom_settings = {
        "briefing": {"enabled": False, "hour": 14},
        "notify_status": False,
        "notify_reconnect": True,
        "review_mode": {
            "editorial": "notify",
            "quick_reaction": "review",
            "stories": "none",
            "recycling": "none",
            "radar": "review",
            "learning": "notify",
        },
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(
            data=[
                {
                    "id": 102,
                    "user_id": USER_ID,
                    "telegram_chat_id": "chat-102",
                    "telegram_settings": custom_settings,
                }
            ]
        )
    )

    response = client.get("/api/telegram/settings/102")
    assert response.status_code == 200
    data = response.json()
    assert data["briefing"] == {"enabled": False, "hour": 14}
    assert data["notify_status"] is False
    assert data["review_mode"]["editorial"] == "notify"
    assert data["review_mode"]["quick_reaction"] == "review"


def test_get_telegram_settings_other_user_forbidden(client):
    """
    Invariante de aislamiento: una cuenta de otro usuario devuelve 403 Forbidden.
    """
    from tests.fake_supabase import FakeSupabase

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 103,
                    "user_id": OTHER_USER_ID,
                    "telegram_chat_id": "chat-103",
                    "telegram_settings": None,
                }
            ]
        }
    )
    before = copy.deepcopy(db.store)
    with patch("database.supabase_client.get_supabase_admin_client", return_value=db):
        response = client.get("/api/telegram/settings/103")
    assert response.status_code == 403
    assert db.store == before


def test_get_telegram_settings_account_not_found(client, mock_supabase):
    """
    Cuenta inexistente devuelve 404 Not Found.
    """
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[])
    )

    response = client.get("/api/telegram/settings/99999")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 2. PATCH /api/telegram/settings/{account_id}
# ---------------------------------------------------------------------------


def test_patch_telegram_settings_partial_update(client, mock_supabase):
    """
    Actualización parcial: modifica solo los campos enviados y preserva el resto.
    """
    existing_settings = {
        "briefing": {"enabled": True, "hour": 9},
        "notify_status": True,
        "notify_reconnect": True,
        "review_mode": {
            "editorial": "review",
            "quick_reaction": "none",
            "stories": "none",
            "recycling": "none",
            "radar": "none",
            "learning": "none",
        },
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(
            data=[
                {
                    "id": 104,
                    "user_id": USER_ID,
                    "telegram_settings": existing_settings,
                }
            ]
        )
    )
    mock_supabase.table.return_value.update.return_value.eq.return_value.execute.return_value = (
        MagicMock(
            data=[
                {
                    "id": 104,
                    "user_id": USER_ID,
                    "telegram_settings": {
                        **existing_settings,
                        "briefing": {"enabled": True, "hour": 11},
                        "notify_status": False,
                    },
                }
            ]
        )
    )

    patch_payload = {
        "briefing": {"hour": 11},
        "notify_status": False,
    }
    response = client.patch("/api/telegram/settings/104", json=patch_payload)
    assert response.status_code == 200
    data = response.json()
    assert data["briefing"]["hour"] == 11
    assert data["briefing"]["enabled"] is True
    assert data["notify_status"] is False


def test_patch_telegram_settings_validates_hour_range(client, mock_supabase):
    """
    Límites: hour debe ser entre 0 y 23. Valores negativos o >= 24 dan 422.
    """
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[{"id": 105, "user_id": USER_ID, "telegram_settings": None}])
    )

    # Hora 24 -> 422
    resp_high = client.patch("/api/telegram/settings/105", json={"briefing": {"hour": 24}})
    assert resp_high.status_code == 422

    # Hora -1 -> 422
    resp_low = client.patch("/api/telegram/settings/105", json={"briefing": {"hour": -1}})
    assert resp_low.status_code == 422


def test_patch_telegram_settings_validates_review_mode(client, mock_supabase):
    """
    Límites: cada review_mode solo puede ser 'none', 'notify' o 'review'.
    """
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[{"id": 106, "user_id": USER_ID, "telegram_settings": None}])
    )

    invalid_payload = {
        "review_mode": {
            "quick_reaction": "invalid_mode",
        }
    }
    response = client.patch("/api/telegram/settings/106", json=invalid_payload)
    assert response.status_code == 422


def test_patch_telegram_settings_other_user_forbidden(client):
    """
    Invariante: no se pueden modificar los ajustes de cuenta de otro usuario (403).
    """
    from tests.fake_supabase import FakeSupabase

    db = FakeSupabase(
        {"instagram_accounts": [{"id": 107, "user_id": OTHER_USER_ID, "telegram_settings": None}]}
    )
    before = copy.deepcopy(db.store)
    with patch("database.supabase_client.get_supabase_admin_client", return_value=db):
        response = client.patch("/api/telegram/settings/107", json={"notify_status": False})
    assert response.status_code == 403
    assert db.store == before


# ---------------------------------------------------------------------------
# 3. Briefing diario por zona horaria de la cuenta e idempotencia
# ---------------------------------------------------------------------------


def test_daily_briefing_job_sends_only_at_account_hour_in_its_timezone():
    """
    Spec: Avisos / AD-20
    El job de las 09:00 pasa a horario por cuenta en su zona:
    corre cada hora y envía si 'hour' coincide en la zona de la cuenta.
    """
    from main import send_daily_briefings_for_all_accounts

    # Cuenta 1: Tokyo (UTC+9), briefing hour=9. A las 00:00 UTC son las 09:00 Tokyo -> DEBE enviar.
    # Cuenta 2: Madrid (UTC+1 o +2), briefing hour=9. A las 00:00 UTC son las 01:00 o 02:00 -> NO debe enviar.
    accounts_mock = [
        {
            "id": 201,
            "telegram_chat_id": "chat-tokyo",
            "is_active": True,
            "timezone": "Asia/Tokyo",
            "telegram_settings": {"briefing": {"enabled": True, "hour": 9}},
            "briefing_last_sent_at": None,
        },
        {
            "id": 202,
            "telegram_chat_id": "chat-madrid",
            "is_active": True,
            "timezone": "Europe/Madrid",
            "telegram_settings": {"briefing": {"enabled": True, "hour": 9}},
            "briefing_last_sent_at": None,
        },
    ]

    with (
        patch("main.admin_supabase") as mock_admin,
        patch(
            "services.telegram_service.TelegramService.send_daily_briefing", new_callable=AsyncMock
        ) as mock_send,
        patch("main.utc_now_naive", return_value=datetime(2026, 10, 29, 0, 0, 0)),
    ):  # 00:00 UTC
        mock_admin.table.return_value.select.return_value.execute.return_value = MagicMock(
            data=accounts_mock
        )

        send_daily_briefings_for_all_accounts()

        # Solo cuenta 201 estaba a las 09:00 locales
        sent_account_ids = [call.args[0] for call in mock_send.await_args_list]
        assert 201 in sent_account_ids
        assert 202 not in sent_account_ids


def test_daily_briefing_job_idempotent_once_per_day():
    """
    Spec: Avisos / AD-20
    El resumen se envía una sola vez al día aunque el job se re-ejecute en la misma hora.
    """
    from main import send_daily_briefings_for_all_accounts

    # Cuenta que ya recibió el briefing hoy (2026-10-29T09:05:00)
    account_already_sent = {
        "id": 203,
        "telegram_chat_id": "chat-203",
        "is_active": True,
        "timezone": "UTC",
        "telegram_settings": {"briefing": {"enabled": True, "hour": 9}},
        "briefing_last_sent_at": "2026-10-29T09:00:00+00:00",
    }

    with (
        patch("main.admin_supabase") as mock_admin,
        patch(
            "services.telegram_service.TelegramService.send_daily_briefing", new_callable=AsyncMock
        ) as mock_send,
        patch("main.utc_now_naive", return_value=datetime(2026, 10, 29, 9, 30, 0)),
    ):
        mock_admin.table.return_value.select.return_value.execute.return_value = MagicMock(
            data=[account_already_sent]
        )

        send_daily_briefings_for_all_accounts()

        # No debe enviar de nuevo
        mock_send.assert_not_awaited()


def test_daily_briefing_job_skipped_when_disabled():
    """
    Spec: Avisos / AD-20
    Si briefing.enabled es False, no se envía nada aunque coincida la hora.
    """
    from main import send_daily_briefings_for_all_accounts

    account_disabled = {
        "id": 204,
        "telegram_chat_id": "chat-204",
        "is_active": True,
        "timezone": "UTC",
        "telegram_settings": {"briefing": {"enabled": False, "hour": 9}},
        "briefing_last_sent_at": None,
    }

    with (
        patch("main.admin_supabase") as mock_admin,
        patch(
            "services.telegram_service.TelegramService.send_daily_briefing", new_callable=AsyncMock
        ) as mock_send,
        patch("main.utc_now_naive", return_value=datetime(2026, 10, 29, 9, 0, 0)),
    ):
        mock_admin.table.return_value.select.return_value.execute.return_value = MagicMock(
            data=[account_disabled]
        )

        send_daily_briefings_for_all_accounts()

        mock_send.assert_not_awaited()


# ---------------------------------------------------------------------------
# 4. Avisos condicionados: notify_status y notify_reconnect
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_status_disabled_skips_post_status_notification():
    """
    Spec: Avisos / AD-20
    notify_status: false -> Telegram no envía avisos de publicación ni de fallo de publicación.
    """
    from services.telegram_service import TelegramService

    with (
        patch("services.telegram_service.get_supabase_admin_client") as mock_get_admin,
        patch("httpx.AsyncClient.post") as mock_http_post,
    ):
        mock_admin = MagicMock()
        mock_get_admin.return_value = mock_admin

        # Cuenta con notify_status = False
        mock_admin.table.return_value.select.return_value.eq.return_value.execute.return_value = (
            MagicMock(
                data=[
                    {
                        "id": 301,
                        "telegram_settings": {"notify_status": False},
                    }
                ]
            )
        )

        service = TelegramService()
        await service.send_status_notification(post_id=555, chat_id="chat-301", status="published")

        # No debe haber hecho llamada HTTP sendMessage
        mock_http_post.assert_not_called()


def test_notify_reconnect_disabled_skips_reconnect_reminder():
    """
    Spec: Avisos / AD-20
    notify_reconnect: false -> Telegram no envía recordatorio de reconexión de token.
    """
    from services.instagram_token import check_account_tokens

    account_data = {
        "id": 302,
        "user_id": USER_ID,
        "instagram_username": "testuser",
        "long_lived_access_token": "enc-token-123",
        "telegram_chat_id": "chat-302",
        "telegram_settings": {"notify_reconnect": False},
    }

    deadline = {
        "is_valid": True,
        "reconnect_by": datetime(2026, 11, 1, tzinfo=timezone.utc),  # faltan 3 días
    }

    with (
        patch("services.instagram_token.get_supabase_admin_client") as mock_get_admin,
        patch("services.instagram_token.decrypt_token", return_value="raw-token"),
        patch("services.instagram_token.get_reconnect_deadline", return_value=deadline),
        patch(
            "services.telegram_service.TelegramService.send_reconnect_reminder",
            new_callable=AsyncMock,
        ) as mock_remind,
    ):
        mock_admin = MagicMock()
        mock_get_admin.return_value = mock_admin
        mock_admin.table.return_value.select.return_value.eq.return_value.execute.return_value = (
            MagicMock(data=[account_data])
        )

        check_account_tokens()

        mock_remind.assert_not_awaited()
