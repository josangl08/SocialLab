"""Tests adversariales desde specs/operacion-produccion/spec.md (Bloque 7.1).

Cubren:
- APP_TIMEZONE como zona horaria de referencia de los 12 cron jobs (Asia/Kuching y fallback UTC)
- Fechas locales en APP_TIMEZONE en check_account_tokens y _days_until_month_end
- Omisión de cuentas con token_invalid=True (preservando NULL/False) en ambos syncs,
  fallo de la primera página de /media vs lista vacía, y limpieza de marca desfasada
- Registro real del webhook de Telegram en register_webhook y startup_event sin exponer el token
- Autenticación de POST /api/telegram/webhook con X-Telegram-Bot-Api-Secret-Token,
  registro con secret_token sin token en la URL, y retirada de /webhook/{token}
"""

from datetime import date, datetime, timedelta, timezone
import logging
import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest
import requests
import tzlocal

import main
from services.instagram_insights import InstagramInsightsService
from services.instagram_token import check_account_tokens
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase, _Query


EXPECTED_CRON_JOB_IDS = {
    "sync_instagram_metrics",
    "sync_story_insights",
    "check_instagram_tokens",
    "refresh_instagram_tokens",
    "run_monthly_strategy",
    "send_daily_briefings",
    "renew_drive_channels",
    "refresh_niche_insights",
    "refresh_performance_insights",
    "run_scheduled_workshops",
    "cleanup_orphan_thumbnails",
    "sweep_overdue_posts",
}


class _SqlNullAwareQuery(_Query):
    """Simula proyección de SELECT y lógica tri-valuada SQL (NULL != val es falsy en .neq)."""

    def __init__(self, store, table, selected_calls):
        super().__init__(store, table)
        self._selected_calls = selected_calls
        self._select_cols = None

    def select(self, *args, **kwargs):
        self._selected_calls.append((self.table, args))
        if args and isinstance(args[0], str) and args[0].strip() != "*":
            self._select_cols = [c.strip() for c in args[0].split(",") if c.strip()]
        return super().select(*args, **kwargs)

    def neq(self, col, val):
        self.filters.append(lambda r: r.get(col) is not None and r.get(col) != val)
        return self

    def execute(self):
        res = super().execute()
        if self.op == "select" and self._select_cols is not None and isinstance(res.data, list):
            res.data = [{k: row[k] for k in self._select_cols if k in row} for row in res.data]
        return res


class _SqlNullAwareSupabase(FakeSupabase):
    def __init__(self, tables):
        super().__init__(tables)
        self.selected_calls = []

    def table(self, name: str):
        return _SqlNullAwareQuery(self.store, name, self.selected_calls)


@pytest.fixture
def tz_utc(monkeypatch):
    old_tz = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "UTC")
    if hasattr(time, "tzset"):
        time.tzset()
    tzlocal.reload_localzone()
    try:
        yield
    finally:
        if old_tz is None:
            monkeypatch.delenv("TZ", raising=False)
        else:
            monkeypatch.setenv("TZ", old_tz)
        if hasattr(time, "tzset"):
            time.tzset()
        tzlocal.reload_localzone()


def _capture_cron_triggers():
    """Ejecuta _register_cron_jobs contra un scheduler en memoria y devuelve {job_id: trigger}."""
    triggers = {}

    def add_job(func, trigger=None, id=None, **kwargs):
        triggers[id] = trigger

    def remove_job(job_id):
        triggers.pop(job_id, None)

    fake_ps = SimpleNamespace(scheduler=SimpleNamespace(add_job=add_job, remove_job=remove_job))
    with patch("services.scheduler.post_scheduler.PostScheduler", return_value=fake_ps):
        main._register_cron_jobs()
    return triggers


def _make_fixed_datetime(utc_now: datetime):
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return utc_now.replace(tzinfo=None)
            return utc_now.astimezone(tz)

    return _FixedDatetime


def _http_response(status_code: int, payload=None, text: str = ""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.json.return_value = payload if payload is not None else {}
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(
            f"{status_code} Error", response=resp
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


# ---------------------------------------------------------------------------
# 1. Zona horaria de referencia de las tareas programadas (APP_TIMEZONE)
# ---------------------------------------------------------------------------


def test_daily_and_monthly_cron_triggers_use_app_timezone_asia_kuching(tz_utc, monkeypatch):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")

    triggers = _capture_cron_triggers()

    assert set(triggers.keys()) == EXPECTED_CRON_JOB_IDS
    for job_id, trigger in triggers.items():
        assert str(trigger.timezone) == "Asia/Kuching", f"{job_id} tiene zona {trigger.timezone!r}"

    # 2026-12-08 18:00 UTC == 2026-12-09 02:00 Asia/Kuching
    ref_daily = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
    expected_daily_utc = {
        "refresh_instagram_tokens": datetime(
            2026, 12, 8, 19, 0, tzinfo=timezone.utc
        ),  # 03:00 Kuching
        "cleanup_orphan_thumbnails": datetime(
            2026, 12, 8, 20, 0, tzinfo=timezone.utc
        ),  # 04:00 Kuching
        "refresh_performance_insights": datetime(
            2026, 12, 8, 21, 0, tzinfo=timezone.utc
        ),  # 05:00 Kuching
        "check_instagram_tokens": datetime(
            2026, 12, 8, 23, 0, tzinfo=timezone.utc
        ),  # 07:00 Kuching
        "run_monthly_strategy": datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc),  # 08:00 Kuching
    }
    for job_id, expected_utc in expected_daily_utc.items():
        next_fire = triggers[job_id].get_next_fire_time(None, ref_daily).astimezone(timezone.utc)
        assert next_fire == expected_utc, f"{job_id}: esperado {expected_utc}, obtenido {next_fire}"

    # 2026-12-31 18:00 UTC == 2027-01-01 02:00 Asia/Kuching (día 1)
    ref_monthly = datetime(2026, 12, 31, 18, 0, tzinfo=timezone.utc)
    next_niche = (
        triggers["refresh_niche_insights"]
        .get_next_fire_time(None, ref_monthly)
        .astimezone(timezone.utc)
    )
    assert next_niche == datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)


def test_hourly_cron_triggers_preserve_minutes_under_asia_kuching(tz_utc, monkeypatch):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")

    triggers = _capture_cron_triggers()
    ref = datetime(2026, 12, 8, 22, 5, tzinfo=timezone.utc)

    assert triggers["sync_instagram_metrics"].get_next_fire_time(None, ref).astimezone(
        timezone.utc
    ) == datetime(2026, 12, 8, 23, 0, tzinfo=timezone.utc)
    assert triggers["send_daily_briefings"].get_next_fire_time(None, ref).astimezone(
        timezone.utc
    ) == datetime(2026, 12, 8, 23, 0, tzinfo=timezone.utc)
    assert triggers["run_scheduled_workshops"].get_next_fire_time(None, ref).astimezone(
        timezone.utc
    ) == datetime(2026, 12, 8, 23, 0, tzinfo=timezone.utc)
    assert triggers["sync_story_insights"].get_next_fire_time(None, ref).astimezone(
        timezone.utc
    ) == datetime(2026, 12, 8, 22, 30, tzinfo=timezone.utc)
    assert triggers["renew_drive_channels"].get_next_fire_time(None, ref).astimezone(
        timezone.utc
    ) == datetime(2026, 12, 8, 22, 15, tzinfo=timezone.utc)


def test_invalid_app_timezone_logs_error_and_registers_all_12_jobs_in_utc(
    tz_utc, monkeypatch, caplog
):
    monkeypatch.setenv("APP_TIMEZONE", "Mars/Olympus_Mons")

    with caplog.at_level(logging.ERROR):
        triggers = _capture_cron_triggers()

    assert set(triggers.keys()) == EXPECTED_CRON_JOB_IDS
    for job_id, trigger in triggers.items():
        assert str(trigger.timezone) == "UTC", f"{job_id} debe caer a UTC ante zona inválida"
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_check_account_tokens_uses_app_timezone_local_date(tz_utc, monkeypatch):
    """A las 23:00 UTC del 8-dic ya es 9-dic 07:00 en Kuching: un deadline el 16-dic está a 7 días."""
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    fixed_dt = _make_fixed_datetime(datetime(2026, 12, 8, 23, 0, tzinfo=timezone.utc))

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "username": "acc7d",
                    "long_lived_access_token": "tok-7d",
                    "telegram_chat_id": "chat-1",
                    "telegram_settings": None,
                    "login_type": "facebook",
                    "secondary_timezone": "Europe/Madrid",
                    "is_active": True,
                },
                {
                    "id": 2,
                    "username": "acc6d",
                    "long_lived_access_token": "tok-6d",
                    "telegram_chat_id": "chat-2",
                    "telegram_settings": None,
                    "login_type": "facebook",
                    "secondary_timezone": "Europe/Madrid",
                    "is_active": True,
                },
            ]
        }
    )

    statuses = {
        # 16-dic: 7 días desde 9-dic (Kuching), 8 días desde 8-dic (UTC)
        "tok-7d": {
            "is_valid": True,
            "reconnect_by": datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc),
        },
        # 15-dic: 6 días desde 9-dic (Kuching), 7 días desde 8-dic (UTC)
        "tok-6d": {
            "is_valid": True,
            "reconnect_by": datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc),
        },
    }

    telegram = MagicMock()
    telegram.send_reconnect_reminder = AsyncMock()

    with (
        patch("services.instagram_token.get_supabase_admin_client", return_value=db),
        patch("services.instagram_token.decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_token.get_reconnect_deadline", side_effect=lambda t: statuses[t]),
        patch("services.telegram_service.TelegramService", return_value=telegram),
        patch("services.instagram_token.datetime", fixed_dt),
        patch("utils.timezones.datetime", fixed_dt),
    ):
        check_account_tokens()

    telegram.send_reconnect_reminder.assert_awaited_once_with("chat-1", "acc7d", 7)


def test_days_until_month_end_and_monthly_strategy_use_app_timezone(tz_utc, monkeypatch):
    """El 28-dic 23:30 UTC es 29-dic 07:30 en Kuching → faltan 2 días para el 31 y genera campañas."""
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    fixed_dt = _make_fixed_datetime(datetime(2026, 12, 28, 23, 30, tzinfo=timezone.utc))

    class _Dec28UtcDate(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 28)

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "telegram_chat_id": None,
                    "is_active": True,
                    "secondary_timezone": "Europe/Madrid",
                },
            ]
        }
    )

    mock_session = AsyncMock(
        return_value=SimpleNamespace(created=False, campaign_id=None, error=None)
    )

    with (
        patch("main.admin_supabase", db),
        patch("main.date", _Dec28UtcDate),
        patch("main.datetime", fixed_dt, create=True),
        patch("utils.timezones.datetime", fixed_dt),
        patch("services.hermes.monthly_strategy.run_monthly_strategy_session", mock_session),
    ):
        assert main._days_until_month_end() == 2
        main.run_monthly_strategy_for_all_accounts()

    mock_session.assert_awaited_once_with(10)


# ---------------------------------------------------------------------------
# 2. Sincronización con tokens de Instagram inválidos
# ---------------------------------------------------------------------------


def test_sync_all_accounts_metrics_skips_token_invalid_true_and_syncs_null_and_false():
    db = _SqlNullAwareSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "u1",
                    "long_lived_access_token": "tok-1",
                    "instagram_business_account_id": "ig-1",
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": True,
                    "last_sync_at": "2026-12-01T00:00:00+00:00",
                },
                {
                    "id": 2,
                    "user_id": "u2",
                    "long_lived_access_token": "tok-2",
                    "instagram_business_account_id": "ig-2",
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
                {
                    "id": 3,
                    "user_id": "u3",
                    "long_lived_access_token": "tok-3",
                    "instagram_business_account_id": "ig-3",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": None,
                    "last_sync_at": None,
                },
            ]
        }
    )

    synced_account_ids = []

    class _FakeInsights:
        def __init__(self, access_token, instagram_account_id, login_type):
            self.instagram_account_id = instagram_account_id

        def sync_posts_to_database(
            self, db_client, user_id, instagram_account_id_db, full_history: bool = True
        ):
            synced_account_ids.append(instagram_account_id_db)

    with (
        patch("main.admin_supabase", db),
        patch("main.decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_insights.InstagramInsightsService", _FakeInsights),
    ):
        main.sync_all_accounts_metrics()

    assert synced_account_ids == [2, 3]
    rows = {r["id"]: r for r in db.store["instagram_accounts"]}
    assert rows[1]["last_sync_at"] == "2026-12-01T00:00:00+00:00"
    assert rows[2]["last_sync_at"] is not None
    assert rows[3]["last_sync_at"] is not None


def test_sync_all_accounts_story_insights_skips_token_invalid_true_and_syncs_null_and_false():
    db = _SqlNullAwareSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "u1",
                    "long_lived_access_token": "tok-1",
                    "instagram_business_account_id": "ig-1",
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": True,
                },
                {
                    "id": 2,
                    "user_id": "u2",
                    "long_lived_access_token": "tok-2",
                    "instagram_business_account_id": "ig-2",
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": False,
                },
                {
                    "id": 3,
                    "user_id": "u3",
                    "long_lived_access_token": "tok-3",
                    "instagram_business_account_id": "ig-3",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": None,
                },
            ]
        }
    )

    synced_account_ids = []

    class _FakeInsights:
        def __init__(self, access_token, instagram_account_id, login_type):
            self.instagram_account_id = instagram_account_id

        def sync_story_insights(self, account, db_client):
            synced_account_ids.append(account["id"])
            return 0

    with (
        patch("main.admin_supabase", db),
        patch("main.decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_insights.InstagramInsightsService", _FakeInsights),
    ):
        main.sync_all_accounts_story_insights()

    assert synced_account_ids == [2, 3]


def test_sync_posts_first_media_page_400_counts_as_failed_without_updating_last_sync_at(caplog):
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": "u7",
                    "long_lived_access_token": "tok-7",
                    "instagram_business_account_id": "ig-7",
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": "2026-12-01T00:00:00+00:00",
                },
            ]
        }
    )

    with (
        patch("main.admin_supabase", db),
        patch("main.decrypt_token", side_effect=lambda t: t),
        patch(
            "services.instagram_insights.requests.get",
            return_value=_http_response(400, {"error": {"message": "Invalid OAuth"}}),
        ),
        caplog.at_level(logging.INFO),
    ):
        main.sync_all_accounts_metrics()

    assert db.store["instagram_accounts"][0]["last_sync_at"] == "2026-12-01T00:00:00+00:00"
    assert "sincronizada correctamente" not in caplog.text
    assert "0 exitosas, 1 fallidas" in caplog.text

    svc = InstagramInsightsService("tok-7", "ig-7", "facebook")
    with patch("services.instagram_insights.requests.get", return_value=_http_response(400)):
        with pytest.raises(HTTPException):
            svc._get_all_media_paginated()


def test_sync_posts_empty_media_succeeds_and_updates_last_sync_at(caplog):
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 8,
                    "user_id": "u8",
                    "long_lived_access_token": "tok-8",
                    "instagram_business_account_id": "ig-8",
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
            ]
        }
    )

    with (
        patch("main.admin_supabase", db),
        patch("main.decrypt_token", side_effect=lambda t: t),
        patch(
            "services.instagram_insights.requests.get",
            return_value=_http_response(200, {"data": []}),
        ),
        caplog.at_level(logging.INFO),
    ):
        main.sync_all_accounts_metrics()

    assert db.store["instagram_accounts"][0]["last_sync_at"] is not None
    assert "sincronizada correctamente" in caplog.text
    assert "1 exitosas, 0 fallidas" in caplog.text


def test_check_account_tokens_clears_stale_token_invalid_when_debug_token_is_valid():
    reconnect_by = datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "username": "acc7",
                    "long_lived_access_token": "tok-7",
                    "telegram_chat_id": None,
                    "telegram_settings": None,
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": True,
                    "expires_at": None,
                },
                {
                    "id": 8,
                    "username": "acc8",
                    "long_lived_access_token": "tok-8",
                    "telegram_chat_id": None,
                    "telegram_settings": None,
                    "login_type": "facebook",
                    "is_active": True,
                    "token_invalid": True,
                    "expires_at": None,
                },
            ]
        }
    )

    statuses = {
        "tok-7": {"is_valid": True, "reconnect_by": reconnect_by},
        "tok-8": {"is_valid": True, "reconnect_by": None},
    }

    with (
        patch("services.instagram_token.get_supabase_admin_client", return_value=db),
        patch("services.instagram_token.decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_token.get_reconnect_deadline", side_effect=lambda t: statuses[t]),
    ):
        check_account_tokens()

    rows = {r["id"]: r for r in db.store["instagram_accounts"]}
    assert rows[7]["token_invalid"] is False
    assert rows[7]["expires_at"] == reconnect_by.isoformat()
    assert rows[8]["token_invalid"] is False


# ---------------------------------------------------------------------------
# 3. Registro del webhook de Telegram con resultado real
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_webhook_and_startup_when_telegram_rejects_webhook(monkeypatch, caplog):
    bot_token = "123456:BOT_TOKEN_SECRET_VALUE"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", bot_token)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_URL", "https://sociallab.example.ts.net")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "webhook-secret-32-chars-minimum-01")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")

    reject_resp = MagicMock()
    reject_resp.status_code = 200
    reject_resp.text = (
        f'{{"ok": false, "description": "Bad webhook: Failed to resolve host {bot_token}"}}'
    )
    reject_resp.json.return_value = {
        "ok": False,
        "description": f"Bad webhook: Failed to resolve host {bot_token}",
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=reject_resp):
        ok = await TelegramService().register_webhook("https://sociallab.example.ts.net")
    assert ok is False

    caplog.clear()
    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=reject_resp),
        caplog.at_level(logging.INFO),
    ):
        await main.startup_event()

    assert "✅ Telegram webhook registrado correctamente" not in caplog.text
    assert bot_token not in caplog.text
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


@pytest.mark.asyncio
async def test_register_webhook_and_startup_when_telegram_returns_ok_true(monkeypatch, caplog):
    bot_token = "123456:BOT_TOKEN_SECRET_VALUE"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", bot_token)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_URL", "https://sociallab.example.ts.net")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "webhook-secret-32-chars-minimum-01")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.text = '{"ok": true}'
    ok_resp.json.return_value = {"ok": True}

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=ok_resp):
        ok = await TelegramService().register_webhook("https://sociallab.example.ts.net")
    assert ok is True

    caplog.clear()
    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=ok_resp),
        caplog.at_level(logging.INFO),
    ):
        await main.startup_event()

    assert "✅ Telegram webhook registrado correctamente" in caplog.text
    assert bot_token not in caplog.text


@pytest.mark.asyncio
async def test_register_webhook_and_startup_when_webhook_url_empty(monkeypatch, caplog):
    bot_token = "123456:BOT_TOKEN_SECRET_VALUE"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", bot_token)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_URL", "")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "webhook-secret-32-chars-minimum-01")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")

    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post,
        caplog.at_level(logging.INFO),
    ):
        ok = await TelegramService().register_webhook("")
        await main.startup_event()

    assert ok is False
    mock_post.assert_not_awaited()
    assert "✅ Telegram webhook registrado correctamente" not in caplog.text
    assert "Telegram webhook" in caplog.text or "TELEGRAM_WEBHOOK_URL" in caplog.text
    assert bot_token not in caplog.text


@pytest.mark.asyncio
async def test_register_webhook_and_startup_when_network_error_occurs(monkeypatch, caplog):
    bot_token = "123456:BOT_TOKEN_SECRET_VALUE"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", bot_token)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_URL", "https://sociallab.example.ts.net")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "webhook-secret-32-chars-minimum-01")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")

    err = httpx.ConnectError(f"Failed to resolve host for {bot_token}")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, side_effect=err):
        ok = await TelegramService().register_webhook("https://sociallab.example.ts.net")
    assert ok is False

    caplog.clear()
    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, side_effect=err),
        caplog.at_level(logging.INFO),
    ):
        await main.startup_event()

    assert "✅ Telegram webhook registrado correctamente" not in caplog.text
    assert bot_token not in caplog.text
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


# ---------------------------------------------------------------------------
# 4. Webhook de Telegram sin el token del bot en la URL
# ---------------------------------------------------------------------------


def test_telegram_webhook_accepts_valid_secret_header_and_processes_updates(monkeypatch):
    secret = "valid-secret-token-with-32-chars-xy"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:BOT_TOKEN_SECRET_VALUE")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", secret)

    client = TestClient(main.app)

    msg_payload = {
        "update_id": 1001,
        "message": {
            "message_id": 1,
            "chat": {"id": 999, "type": "private"},
            "date": 1700000000,
            "text": "hola",
        },
    }
    cb_payload = {
        "update_id": 1002,
        "callback_query": {
            "id": "cb1",
            "from": {"id": 999, "is_bot": False, "first_name": "Ana"},
            "data": "approve:1",
        },
    }

    with (
        patch.object(TelegramService, "handle_message", new_callable=AsyncMock) as mock_msg,
        patch.object(TelegramService, "handle_callback_query", new_callable=AsyncMock) as mock_cb,
    ):
        res_msg = client.post(
            "/api/telegram/webhook",
            json=msg_payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": secret},
        )
        res_cb = client.post(
            "/api/telegram/webhook",
            json=cb_payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": secret},
        )

    assert res_msg.status_code == 200
    assert res_msg.json() == {"ok": True}
    mock_msg.assert_awaited_once()

    assert res_cb.status_code == 200
    assert res_cb.json() == {"ok": True}
    mock_cb.assert_awaited_once()


def test_telegram_webhook_rejects_missing_or_wrong_secret_header_with_401(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:BOT_TOKEN_SECRET_VALUE")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "valid-secret-token-with-32-chars-xy")

    client = TestClient(main.app)
    payload = {
        "update_id": 1003,
        "message": {
            "message_id": 1,
            "chat": {"id": 999, "type": "private"},
            "date": 1700000000,
            "text": "hola",
        },
    }

    with patch.object(TelegramService, "handle_message", new_callable=AsyncMock) as mock_msg:
        res_missing = client.post("/api/telegram/webhook", json=payload)
        res_wrong = client.post(
            "/api/telegram/webhook",
            json=payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong-secret"},
        )

    assert res_missing.status_code == 401
    assert res_wrong.status_code == 401
    mock_msg.assert_not_awaited()


@pytest.mark.asyncio
async def test_telegram_webhook_and_register_fail_when_secret_not_configured(monkeypatch, caplog):
    bot_token = "123456:BOT_TOKEN_SECRET_VALUE"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", bot_token)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_URL", "https://sociallab.example.ts.net")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")

    client = TestClient(main.app)
    payload = {
        "update_id": 1004,
        "message": {
            "message_id": 1,
            "chat": {"id": 999, "type": "private"},
            "date": 1700000000,
            "text": "hola",
        },
    }

    with patch.object(TelegramService, "handle_message", new_callable=AsyncMock) as mock_msg:
        res_no_hdr = client.post("/api/telegram/webhook", json=payload)
        res_empty_hdr = client.post(
            "/api/telegram/webhook",
            json=payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": ""},
        )
        res_any_hdr = client.post(
            "/api/telegram/webhook",
            json=payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": "anything"},
        )

    assert res_no_hdr.status_code == 401
    assert res_empty_hdr.status_code == 401
    assert res_any_hdr.status_code == 401
    mock_msg.assert_not_awaited()

    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post,
        caplog.at_level(logging.INFO),
    ):
        ok = await TelegramService().register_webhook("https://sociallab.example.ts.net")
        await main.startup_event()

    assert ok is False
    mock_post.assert_not_awaited()
    assert "✅ Telegram webhook registrado correctamente" not in caplog.text
    assert bot_token not in caplog.text
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


@pytest.mark.asyncio
async def test_register_webhook_sends_tokenless_url_and_secret_token(monkeypatch):
    bot_token = "123456:BOT_TOKEN_SECRET_VALUE"
    secret = "valid-secret-token-with-32-chars-xy"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", bot_token)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", secret)

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.text = '{"ok": true}'
    ok_resp.json.return_value = {"ok": True}

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=ok_resp) as mock_post:
        ok = await TelegramService().register_webhook("https://sociallab.example.ts.net")

    assert ok is True
    mock_post.assert_awaited_once()
    _, kwargs = mock_post.call_args
    payload = kwargs["json"]
    assert payload["url"] == "https://sociallab.example.ts.net/api/telegram/webhook"
    assert bot_token not in payload["url"]
    assert payload["secret_token"] == secret


def test_legacy_telegram_webhook_route_with_token_does_not_process(monkeypatch):
    bot_token = "123456:BOT_TOKEN_SECRET_VALUE"
    secret = "valid-secret-token-with-32-chars-xy"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", bot_token)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", secret)

    client = TestClient(main.app)
    payload = {
        "update_id": 1005,
        "message": {
            "message_id": 1,
            "chat": {"id": 999, "type": "private"},
            "date": 1700000000,
            "text": "hola",
        },
    }

    with patch.object(TelegramService, "handle_message", new_callable=AsyncMock) as mock_msg:
        res = client.post(
            f"/api/telegram/webhook/{bot_token}",
            json=payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": secret},
        )

    assert res.status_code in (404, 405)
    mock_msg.assert_not_awaited()
