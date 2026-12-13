"""Tests adversariales desde specs/operacion-produccion/spec.md (Bloque 8.1).

Cubren:
- APP_TIMEZONE ausente o vacía: error en el log y todos los cron jobs en UTC (sin Europe/Madrid)
- Log de registro de cron jobs nombrando la zona efectiva (Asia/Kuching o UTC)
- Aviso diario por Telegram dentro del job `check_instagram_tokens` por desfase horario:
  - desajuste por detected_timezone
  - primary_timezone manda sobre detected_timezone
  - mismo desfase actual con otro nombre IANA (Asia/Kuala_Lumpur vs Asia/Kuching) sin aviso
  - APP_TIMEZONE ausente con cuenta fuera de UTC → aviso nombrando UTC
  - cuenta sin zona, inactiva o sin chat → sin aviso
  - repetición diaria mientras dure el desajuste
  - fallo al enviar en una cuenta sin cortar las demás
- Aislamiento dentro de `check_instagram_tokens`: fallo del aviso no corta la comprobación
  de tokens y viceversa, manteniendo exactamente 12 cron jobs.
"""

from datetime import datetime, timezone
import logging
import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import tzlocal

import database.supabase_client as supabase_client_module
import main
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


class _ProjectingQuery(_Query):
    """Proyecta las columnas de SELECT para detectar olvidos al consultar instagram_accounts."""

    def __init__(self, store, table):
        super().__init__(store, table)
        self._select_cols = None

    def select(self, *args, **kwargs):
        if args and isinstance(args[0], str) and args[0].strip() != "*":
            self._select_cols = [c.strip() for c in args[0].split(",") if c.strip()]
        return super().select(*args, **kwargs)

    def execute(self):
        res = super().execute()
        if self.op == "select" and self._select_cols is not None and isinstance(res.data, list):
            res.data = [{k: row[k] for k in self._select_cols if k in row} for row in res.data]
        return res


class _ProjectingSupabase(FakeSupabase):
    def table(self, name: str):
        return _ProjectingQuery(self.store, name)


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


@pytest.fixture(autouse=True)
def telegram_bot_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:BOT_TOKEN_TEST_VALUE")


def _capture_cron_jobs():
    """Ejecuta _register_cron_jobs contra un scheduler en memoria y devuelve {job_id: (func, trigger)}."""
    jobs = {}

    def add_job(func, trigger=None, id=None, **kwargs):
        jobs[id] = (func, trigger)

    def remove_job(job_id):
        jobs.pop(job_id, None)

    fake_ps = SimpleNamespace(scheduler=SimpleNamespace(add_job=add_job, remove_job=remove_job))
    with patch("services.scheduler.post_scheduler.PostScheduler", return_value=fake_ps):
        main._register_cron_jobs()
    return jobs


def _ok_telegram_response():
    resp = MagicMock()
    resp.status_code = 200
    resp.text = '{"ok": true}'
    resp.json.return_value = {"ok": True}
    resp.raise_for_status.return_value = None
    return resp


def _use_db(monkeypatch, db):
    monkeypatch.setattr(supabase_client_module, "_supabase_admin_client", db)
    monkeypatch.setattr("services.instagram_token.get_supabase_admin_client", lambda: db)


# ---------------------------------------------------------------------------
# 1. APP_TIMEZONE sin valor por defecto y zona efectiva visible en el log
# ---------------------------------------------------------------------------


def test_missing_app_timezone_logs_error_and_registers_all_12_jobs_in_utc(
    tz_utc, monkeypatch, caplog
):
    monkeypatch.delenv("APP_TIMEZONE", raising=False)

    with caplog.at_level(logging.INFO):
        jobs = _capture_cron_jobs()

    assert set(jobs.keys()) == EXPECTED_CRON_JOB_IDS
    for job_id, (_, trigger) in jobs.items():
        assert str(trigger.timezone) == "UTC", f"{job_id} usó {trigger.timezone!r} en vez de UTC"

    error_msgs = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("APP_TIMEZONE" in msg and "inválida" not in msg.lower() for msg in error_msgs), (
        f"Se esperaba un error indicando que falta APP_TIMEZONE; logs={error_msgs!r}"
    )

    info_msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert any("UTC" in msg for msg in info_msgs), (
        f"El log de registro debe indicar la zona efectiva UTC; logs={info_msgs!r}"
    )


@pytest.mark.parametrize("empty_value", ["", "   "])
def test_empty_app_timezone_logs_missing_error_and_uses_utc(
    tz_utc, monkeypatch, caplog, empty_value
):
    monkeypatch.setenv("APP_TIMEZONE", empty_value)

    with caplog.at_level(logging.INFO):
        jobs = _capture_cron_jobs()

    assert set(jobs.keys()) == EXPECTED_CRON_JOB_IDS
    for job_id, (_, trigger) in jobs.items():
        assert str(trigger.timezone) == "UTC", f"{job_id} usó {trigger.timezone!r} en vez de UTC"

    error_msgs = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("APP_TIMEZONE" in msg and "inválida" not in msg.lower() for msg in error_msgs), (
        f"Con APP_TIMEZONE vacía debe registrar error de variable no definida/ausente; logs={error_msgs!r}"
    )


def test_register_cron_jobs_logs_effective_timezone_asia_kuching(tz_utc, monkeypatch, caplog):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")

    with caplog.at_level(logging.INFO):
        jobs = _capture_cron_jobs()

    assert set(jobs.keys()) == EXPECTED_CRON_JOB_IDS
    info_msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert any("Asia/Kuching" in msg for msg in info_msgs), (
        f"El log de registro debe nombrar Asia/Kuching; logs={info_msgs!r}"
    )


# ---------------------------------------------------------------------------
# 2. Aviso de zona horaria desajustada en check_instagram_tokens
# ---------------------------------------------------------------------------


def test_mismatch_via_detected_timezone_sends_telegram_alert_and_logs_warning(
    tz_utc, monkeypatch, caplog
):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "username": "madrid_acc",
                    "is_active": True,
                    "telegram_chat_id": "chat-madrid",
                    "primary_timezone": None,
                    "detected_timezone": "Europe/Madrid",
                    "login_type": "instagram",
                }
            ]
        }
    )
    _use_db(monkeypatch, db)

    daily_job, _ = _capture_cron_jobs()["check_instagram_tokens"]

    with (
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_telegram_response()
        ) as mock_post,
        caplog.at_level(logging.WARNING),
    ):
        daily_job()

    mock_post.assert_awaited_once()
    payload = mock_post.call_args.kwargs["json"]
    assert str(payload["chat_id"]) == "chat-madrid"
    assert "Europe/Madrid" in payload["text"]
    assert "Asia/Kuching" in payload["text"]
    assert "APP_TIMEZONE" in payload["text"]
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_primary_timezone_takes_precedence_over_detected_timezone(tz_utc, monkeypatch):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "username": "ok_primary",
                    "is_active": True,
                    "telegram_chat_id": "chat-ok",
                    "primary_timezone": "Asia/Kuching",
                    "detected_timezone": "Europe/Madrid",
                    "login_type": "instagram",
                },
                {
                    "id": 2,
                    "username": "mismatch_primary",
                    "is_active": True,
                    "telegram_chat_id": "chat-mismatch",
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": "Asia/Kuching",
                    "login_type": "instagram",
                },
            ]
        }
    )
    _use_db(monkeypatch, db)

    daily_job, _ = _capture_cron_jobs()["check_instagram_tokens"]

    with patch(
        "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_telegram_response()
    ) as mock_post:
        daily_job()

    mock_post.assert_awaited_once()
    payload = mock_post.call_args.kwargs["json"]
    assert str(payload["chat_id"]) == "chat-mismatch"
    assert "Europe/Madrid" in payload["text"]
    assert "Asia/Kuching" in payload["text"]


def test_same_utc_offset_different_iana_name_sends_no_alert(tz_utc, monkeypatch):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "username": "kl_primary",
                    "is_active": True,
                    "telegram_chat_id": "chat-kl-1",
                    "primary_timezone": "Asia/Kuala_Lumpur",
                    "detected_timezone": None,
                    "login_type": "instagram",
                },
                {
                    "id": 2,
                    "username": "kl_detected",
                    "is_active": True,
                    "telegram_chat_id": "chat-kl-2",
                    "primary_timezone": None,
                    "detected_timezone": "Asia/Kuala_Lumpur",
                    "login_type": "instagram",
                },
            ]
        }
    )
    _use_db(monkeypatch, db)

    daily_job, _ = _capture_cron_jobs()["check_instagram_tokens"]

    with patch(
        "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_telegram_response()
    ) as mock_post:
        daily_job()

    mock_post.assert_not_awaited()


def test_missing_app_timezone_with_account_outside_utc_alerts_naming_utc(tz_utc, monkeypatch):
    monkeypatch.delenv("APP_TIMEZONE", raising=False)
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "username": "kuching_acc",
                    "is_active": True,
                    "telegram_chat_id": "chat-kuching",
                    "primary_timezone": "Asia/Kuching",
                    "detected_timezone": None,
                    "login_type": "instagram",
                }
            ]
        }
    )
    _use_db(monkeypatch, db)

    daily_job, _ = _capture_cron_jobs()["check_instagram_tokens"]

    with patch(
        "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_telegram_response()
    ) as mock_post:
        daily_job()

    mock_post.assert_awaited_once()
    payload = mock_post.call_args.kwargs["json"]
    assert str(payload["chat_id"]) == "chat-kuching"
    assert "UTC" in payload["text"]
    assert "Asia/Kuching" in payload["text"]
    assert "APP_TIMEZONE" in payload["text"]


def test_accounts_without_timezone_inactive_or_without_chat_receive_no_alert(tz_utc, monkeypatch):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "username": "no_tz",
                    "is_active": True,
                    "telegram_chat_id": "chat-1",
                    "primary_timezone": None,
                    "detected_timezone": None,
                    "login_type": "instagram",
                },
                {
                    "id": 2,
                    "username": "blank_tz",
                    "is_active": True,
                    "telegram_chat_id": "chat-2",
                    "primary_timezone": "",
                    "detected_timezone": "  ",
                    "login_type": "instagram",
                },
                {
                    "id": 3,
                    "username": "inactive",
                    "is_active": False,
                    "telegram_chat_id": "chat-3",
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "login_type": "instagram",
                },
                {
                    "id": 4,
                    "username": "no_chat",
                    "is_active": True,
                    "telegram_chat_id": None,
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "login_type": "instagram",
                },
                {
                    "id": 5,
                    "username": "empty_chat",
                    "is_active": True,
                    "telegram_chat_id": "",
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "login_type": "instagram",
                },
            ]
        }
    )
    _use_db(monkeypatch, db)

    daily_job, _ = _capture_cron_jobs()["check_instagram_tokens"]

    with patch(
        "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_telegram_response()
    ) as mock_post:
        daily_job()

    mock_post.assert_not_awaited()


def test_mismatch_alert_repeats_while_mismatch_persists(tz_utc, monkeypatch):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "username": "repeat_acc",
                    "is_active": True,
                    "telegram_chat_id": "chat-repeat",
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "login_type": "instagram",
                }
            ]
        }
    )
    _use_db(monkeypatch, db)

    daily_job, _ = _capture_cron_jobs()["check_instagram_tokens"]

    with patch(
        "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_telegram_response()
    ) as mock_post:
        daily_job()
        daily_job()

    assert mock_post.await_count == 2


def test_send_failure_on_one_account_logs_error_and_sends_to_remaining_accounts(
    tz_utc, monkeypatch, caplog
):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "username": "acc_fail",
                    "is_active": True,
                    "telegram_chat_id": "chat-fail",
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "login_type": "instagram",
                },
                {
                    "id": 2,
                    "username": "acc_ok",
                    "is_active": True,
                    "telegram_chat_id": "chat-ok",
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "login_type": "instagram",
                },
            ]
        }
    )
    _use_db(monkeypatch, db)

    attempted_chats = []

    async def _post_side_effect(*args, **kwargs):
        chat_id = str(kwargs["json"]["chat_id"])
        attempted_chats.append(chat_id)
        if chat_id == "chat-fail":
            raise httpx.ConnectError("Telegram unreachable")
        return _ok_telegram_response()

    daily_job, _ = _capture_cron_jobs()["check_instagram_tokens"]

    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, side_effect=_post_side_effect),
        caplog.at_level(logging.ERROR),
    ):
        daily_job()

    assert set(attempted_chats) == {"chat-fail", "chat-ok"}
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


# ---------------------------------------------------------------------------
# 3. Aislamiento entre comprobación de tokens y aviso de zona en el job diario
# ---------------------------------------------------------------------------


def test_check_instagram_tokens_runs_token_check_even_when_timezone_alert_fails(
    tz_utc, monkeypatch, caplog
):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    reconnect_by = datetime(2027, 4, 1, 12, 0, tzinfo=timezone.utc)
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "username": "acc_fb",
                    "long_lived_access_token": "tok-7",
                    "is_active": True,
                    "telegram_chat_id": "chat-7",
                    "telegram_settings": None,
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "login_type": "facebook",
                    "token_invalid": True,
                    "expires_at": None,
                }
            ]
        }
    )
    _use_db(monkeypatch, db)

    daily_job, _ = _capture_cron_jobs()["check_instagram_tokens"]

    with (
        patch("services.instagram_token.decrypt_token", side_effect=lambda t: t),
        patch(
            "services.instagram_token.get_reconnect_deadline",
            return_value={"is_valid": True, "reconnect_by": reconnect_by},
        ),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            side_effect=httpx.ConnectError("telegram down"),
        ),
        caplog.at_level(logging.ERROR),
    ):
        daily_job()

    row = db.store["instagram_accounts"][0]
    assert row["token_invalid"] is False
    assert row["expires_at"] == reconnect_by.isoformat()
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_check_instagram_tokens_runs_timezone_alert_even_when_token_check_fails(
    tz_utc, monkeypatch, caplog
):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 9,
                    "username": "acc_tz",
                    "is_active": True,
                    "telegram_chat_id": "chat-9",
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "login_type": "instagram",
                }
            ]
        }
    )
    _use_db(monkeypatch, db)

    boom = MagicMock(side_effect=RuntimeError("token check failed"))
    monkeypatch.setattr("services.instagram_token.check_account_tokens", boom)
    if hasattr(main, "check_account_tokens"):
        monkeypatch.setattr(main, "check_account_tokens", boom)

    jobs = _capture_cron_jobs()
    assert len(jobs) == 12
    daily_job, _ = jobs["check_instagram_tokens"]

    with (
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_telegram_response()
        ) as mock_post,
        caplog.at_level(logging.ERROR),
    ):
        daily_job()

    boom.assert_called_once()
    mock_post.assert_awaited_once()
    payload = mock_post.call_args.kwargs["json"]
    assert str(payload["chat_id"]) == "chat-9"
    assert "Europe/Madrid" in payload["text"]
    assert "Asia/Kuching" in payload["text"]
    assert any(r.levelno >= logging.ERROR for r in caplog.records)
