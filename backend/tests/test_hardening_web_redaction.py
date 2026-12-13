"""
Tests desde spec (`specs/application-security` § Secrets Kept Out of Logs) y design.md (AD-1)
para evitar la filtración del token del bot de Telegram y del token de Instagram en logs,
errores y salidas de diagnóstico.
"""

import io
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from services.telegram_service import TelegramService
from services.timezone_alert import check_timezone_mismatch
from utils.redaction import RedactSecretsFilter, redact_secrets

BOT_TOKEN = "123456:AAH-x_y_secret_bot_token"
BOT_URL = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"


def test_redact_secrets_masks_telegram_bot_token_and_preserves_mocks():
    redacted = redact_secrets(BOT_URL)
    assert BOT_TOKEN not in redacted
    assert "bot***" in redacted
    # Mocks usados en el resto de la suite no deben alterarse
    assert (
        redact_secrets("https://api.telegram.org/bot-mock/sendMessage")
        == "https://api.telegram.org/bot-mock/sendMessage"
    )
    assert (
        redact_secrets("https://api.telegram.org/bot123/sendMessage")
        == "https://api.telegram.org/bot123/sendMessage"
    )


def _mock_async_client(response: httpx.Response):
    client = AsyncMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client.post = AsyncMock(return_value=response)
    return client


def _assert_token_absent_in_exception(exc: BaseException, token: str) -> None:
    cur: BaseException | None = exc
    while cur is not None:
        assert token not in str(cur)
        assert token not in repr(cur)
        cur = cur.__cause__ or cur.__context__


@pytest.mark.asyncio
async def test_send_overdue_notification_500_raises_without_bot_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT_TOKEN)

    request = httpx.Request("POST", BOT_URL)
    response = httpx.Response(500, request=request, json={"ok": False, "description": "Internal"})
    service = TelegramService()

    with (
        patch.object(service, "_status_settings", return_value={"notify_status": True}),
        patch(
            "services.telegram_service.httpx.AsyncClient", return_value=_mock_async_client(response)
        ),
    ):
        with pytest.raises(RuntimeError) as exc_info:
            await service.send_overdue_notification("chat-1", 42, "10:00", 2.0)

    _assert_token_absent_in_exception(exc_info.value, BOT_TOKEN)
    assert "500" in str(exc_info.value)


@pytest.mark.asyncio
async def test_send_overdue_notification_ok_false_still_raises(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT_TOKEN)

    request = httpx.Request("POST", BOT_URL)
    response = httpx.Response(200, request=request, json={"ok": False, "description": "Forbidden"})
    service = TelegramService()

    with (
        patch.object(service, "_status_settings", return_value={"notify_status": True}),
        patch(
            "services.telegram_service.httpx.AsyncClient", return_value=_mock_async_client(response)
        ),
    ):
        with pytest.raises(RuntimeError):
            await service.send_overdue_notification("chat-1", 42, "10:00", 2.0)


@pytest.mark.asyncio
async def test_send_timezone_mismatch_alert_500_raises_without_bot_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT_TOKEN)

    request = httpx.Request("POST", BOT_URL)
    response = httpx.Response(500, request=request, text="Bad Gateway")
    service = TelegramService()

    with patch(
        "services.telegram_service.httpx.AsyncClient", return_value=_mock_async_client(response)
    ):
        with pytest.raises(RuntimeError) as exc_info:
            await service.send_timezone_mismatch_alert(
                "chat-1", "mi_cuenta", "America/New_York", "Europe/Madrid"
            )

    _assert_token_absent_in_exception(exc_info.value, BOT_TOKEN)
    assert "500" in str(exc_info.value)


def test_redact_secrets_filter_sanitizes_httpx_url_arg_and_exc_info():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s:%(message)s"))
    handler.addFilter(RedactSecretsFilter())

    test_logger = logging.getLogger("test.redaction.filter")
    test_logger.handlers = [handler]
    test_logger.setLevel(logging.DEBUG)
    test_logger.propagate = False

    test_logger.error("Fallo llamando a %s", httpx.URL(BOT_URL))
    try:
        raise RuntimeError(f"Connection failed for {BOT_URL}")
    except RuntimeError:
        test_logger.error("Error inesperado", exc_info=True)

    output = stream.getvalue()
    assert BOT_TOKEN not in output
    assert "bot***" in output


def test_check_timezone_mismatch_connect_error_masked_in_caplog(monkeypatch, caplog):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setenv("APP_TIMEZONE", "Europe/Madrid")

    fake_db = MagicMock()
    fake_db.table.return_value.select.return_value.execute.return_value = MagicMock(
        data=[
            {
                "id": 7,
                "username": "cuenta_tz",
                "is_active": True,
                "telegram_chat_id": "chat-7",
                "primary_timezone": "America/New_York",
                "detected_timezone": None,
            }
        ]
    )

    caplog.set_level(logging.ERROR, logger="services.timezone_alert")

    async def fail_send(*_args, **_kwargs):
        raise httpx.ConnectError(f"All connection attempts failed to {BOT_URL}")

    with (
        patch("services.timezone_alert.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.telegram_service.TelegramService.send_timezone_mismatch_alert",
            side_effect=fail_send,
        ),
    ):
        check_timezone_mismatch()

    assert len(caplog.records) >= 1
    assert BOT_TOKEN not in caplog.text


def test_diagnose_instagram_api_does_not_print_token_prefix(capsys):
    from scripts.diagnose_instagram_api import diagnose_instagram_api

    secret_token = "IGTEST_SECRET_TOKEN_SHOULD_NEVER_PRINT_PREFIX_123456"
    fake_db = MagicMock()
    fake_db.table.return_value.select.return_value.execute.return_value = MagicMock(
        data=[
            {
                "id": 1,
                "username": "demo",
                "is_active": True,
                "instagram_business_account_id": "ig-1",
                "long_lived_access_token": secret_token,
            }
        ]
    )

    bad_response = MagicMock(status_code=401, text="unauthorized")
    bad_response.json.return_value = {}

    with (
        patch("scripts.diagnose_instagram_api.get_supabase_admin_client", return_value=fake_db),
        patch("scripts.diagnose_instagram_api.requests.get", return_value=bad_response),
    ):
        diagnose_instagram_api()

    out = capsys.readouterr().out
    # Ningún prefijo relevante (ni primeros 8/30 chars) debe aparecer en stdout
    assert secret_token[:8] not in out
    assert secret_token[:30] not in out
    assert str(len(secret_token)) in out
