"""Fecha real de reconexión de las cuentas de Instagram (AD-4)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.instagram_token import check_account_tokens, get_reconnect_deadline

DATA_ACCESS = int(datetime(2027, 1, 16, 12, 38, 55, tzinfo=timezone.utc).timestamp())


@pytest.fixture(autouse=True)
def _utc_app_timezone(monkeypatch):
    """_in_days cuenta días UTC: el job debe contar en la misma zona, sea cual sea el .env."""
    monkeypatch.setenv("APP_TIMEZONE", "UTC")


def _debug_response(**data):
    response = MagicMock()
    response.json.return_value = {"data": data}
    return response


def test_deadline_is_data_access_expiry_when_token_never_expires():
    with patch(
        "services.instagram_token.requests.get",
        return_value=_debug_response(
            is_valid=True, expires_at=0, data_access_expires_at=DATA_ACCESS
        ),
    ) as mock_get:
        status = get_reconnect_deadline("tok")

    assert status == {
        "is_valid": True,
        "reconnect_by": datetime(2027, 1, 16, 12, 38, 55, tzinfo=timezone.utc),
    }
    assert mock_get.call_args[0][0].endswith("/debug_token")
    assert mock_get.call_args[1]["params"]["input_token"] == "tok"


def test_deadline_uses_token_expiry_when_earlier():
    token_expiry = DATA_ACCESS - 86400 * 30
    with patch(
        "services.instagram_token.requests.get",
        return_value=_debug_response(
            is_valid=True, expires_at=token_expiry, data_access_expires_at=DATA_ACCESS
        ),
    ):
        status = get_reconnect_deadline("tok")

    assert status["reconnect_by"] == datetime.fromtimestamp(token_expiry, tz=timezone.utc)


def test_deadline_none_when_debug_token_fails():
    with patch("services.instagram_token.requests.get", side_effect=Exception("timeout")):
        assert get_reconnect_deadline("tok") is None


def _run_job(accounts, statuses):
    """Ejecuta el job con cuentas y estados de debug_token simulados (por token)."""
    db = MagicMock()
    db.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=accounts
    )
    telegram = MagicMock()
    telegram.send_reconnect_reminder = AsyncMock()

    def deadline(token):
        status = statuses[token]
        if isinstance(status, Exception):
            raise status
        return status

    with (
        patch("services.instagram_token.get_supabase_admin_client", return_value=db),
        patch("services.instagram_token.decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_token.get_reconnect_deadline", side_effect=deadline),
        patch("services.telegram_service.TelegramService", return_value=telegram),
    ):
        check_account_tokens()
    return db, telegram


def _account(account_id, token, chat="111"):
    return {
        "id": account_id,
        "username": f"user{account_id}",
        "long_lived_access_token": token,
        "telegram_chat_id": chat,
        "is_active": True,
    }


def _in_days(days):
    """Mediodía UTC dentro de `days` días: el job cuenta días de calendario UTC."""
    day = datetime.now(timezone.utc).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)


def test_job_updates_expires_at_without_reminder_far_from_deadline():
    reconnect_by = _in_days(60)
    db, telegram = _run_job(
        [_account(1, "t1")], {"t1": {"is_valid": True, "reconnect_by": reconnect_by}}
    )

    db.table.return_value.update.assert_called_once_with({"expires_at": reconnect_by.isoformat()})
    telegram.send_reconnect_reminder.assert_not_awaited()


def test_job_reminds_only_at_7_3_and_1_days():
    accounts = [_account(i, f"t{i}") for i in (1, 2, 3, 4, 5)]
    statuses = {
        f"t{i}": {"is_valid": True, "reconnect_by": _in_days(days)}
        for i, days in zip((1, 2, 3, 4, 5), (7, 3, 1, 5, 2), strict=False)
    }
    _, telegram = _run_job(accounts, statuses)

    reminded = sorted(c.args[2] for c in telegram.send_reconnect_reminder.await_args_list)
    assert reminded == [1, 3, 7]


def test_job_marks_invalid_token_and_does_not_remind():
    reconnect_by = _in_days(7)
    db, telegram = _run_job(
        [_account(1, "t1")], {"t1": {"is_valid": False, "reconnect_by": reconnect_by}}
    )

    db.table.return_value.update.assert_called_once_with(
        {"token_invalid": True, "expires_at": reconnect_by.isoformat()}
    )
    telegram.send_reconnect_reminder.assert_not_awaited()


def test_job_leaves_account_untouched_when_debug_token_fails_and_continues():
    accounts = [_account(1, "t1"), _account(2, "t2"), _account(3, "t3")]
    statuses = {
        "t1": None,
        "t2": RuntimeError("boom"),
        "t3": {"is_valid": True, "reconnect_by": _in_days(3)},
    }
    db, telegram = _run_job(accounts, statuses)

    db.table.return_value.update.assert_called_once()
    db.table.return_value.update.return_value.eq.assert_called_once_with("id", 3)
    telegram.send_reconnect_reminder.assert_awaited_once_with("111", "user3", 3)


def test_job_only_checks_facebook_login_accounts():
    """debug_token no sirve para tokens de Instagram Login: el job filtra login_type='facebook'."""
    db, _ = _run_job([], {})

    db.table.return_value.select.return_value.eq.assert_called_once_with("login_type", "facebook")


# --- Reconexión y reactivación de cuentas desconectadas ---


def _mock_instagram_exchange(ig_user_id: str = "ig-10"):
    post_resp = MagicMock()
    post_resp.json.return_value = {"access_token": "short-tok"}
    get_resps = [
        MagicMock(json=MagicMock(return_value={"access_token": "long-tok", "expires_in": 5184000})),
        MagicMock(json=MagicMock(return_value={"user_id": ig_user_id, "username": "cuenta"})),
    ]
    return post_resp, get_resps


def _mock_facebook_exchange(ig_user_id: str = "ig-10"):
    post_resp = MagicMock()
    post_resp.json.return_value = {"access_token": "short-fb-tok"}
    get_resps = [
        MagicMock(
            json=MagicMock(return_value={"access_token": "long-fb-tok", "expires_in": 5184000})
        ),
        MagicMock(
            json=MagicMock(
                return_value={
                    "data": [{"id": "page-1", "instagram_business_account": {"id": ig_user_id}}]
                }
            )
        ),
    ]
    return post_resp, get_resps


def test_reconnect_by_account_id_reactivates_and_registers_drive_channel(monkeypatch):
    """Reconectar desde la tarjeta (state con account_id) pone is_active=True y registra Drive
    si tiene drive_folder_id y no hay canal."""
    from services.instagram_token import exchange_code_for_account
    from tests.fake_supabase import FakeSupabase

    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_ID", "ig-app")
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_SECRET", "ig-sec")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "http://localhost:8000/callback/instagram")

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": "u-1",
                    "instagram_business_account_id": "ig-7",
                    "is_active": False,
                    "token_invalid": True,
                    "long_lived_access_token": "",
                    "drive_folder_id": "folder-7",
                    "telegram_chat_id": None,
                    "telegram_settings": {"daily_briefing": True},
                }
            ],
            "drive_watch_channels": [],
        }
    )
    post_resp, get_resps = _mock_instagram_exchange("ig-7")

    with (
        patch("services.instagram_token.requests.post", return_value=post_resp),
        patch("services.instagram_token.requests.get", side_effect=get_resps),
        patch("services.instagram_token.encrypt_token", side_effect=lambda t: f"enc:{t}"),
        patch("services.instagram_token.get_supabase_admin_client", return_value=db),
        patch("services.drive_webhook_service.register_channel") as mock_register,
    ):
        exchange_code_for_account("code-1", {"user_id": "u-1", "account_id": 7})

    acc = db.store["instagram_accounts"][0]
    assert acc["is_active"] is True
    assert acc["token_invalid"] is False
    assert acc["telegram_chat_id"] is None
    assert acc["telegram_settings"] == {"daily_briefing": True}
    mock_register.assert_called_once_with(7, "folder-7")


def test_reconnect_via_upsert_reactivates_existing_row_without_duplicating_and_registers_drive(
    monkeypatch,
):
    """Conectar de nuevo la misma cuenta sin account_id (upsert) reactiva la fila existente
    conservando su id y configuración, y registra Drive si falta el canal."""
    from services.instagram_token import exchange_facebook_code_for_account
    from tests.fake_supabase import FakeSupabase

    monkeypatch.setenv("INSTAGRAM_APP_ID", "fb-app")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "fb-sec")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "http://localhost:8000/callback/instagram")

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 8,
                    "user_id": "u-1",
                    "instagram_business_account_id": "ig-8",
                    "is_active": False,
                    "token_invalid": True,
                    "long_lived_access_token": "",
                    "drive_folder_id": "folder-8",
                    "telegram_chat_id": None,
                    "telegram_settings": {"daily_briefing": False},
                }
            ],
            "drive_watch_channels": [],
        }
    )
    post_resp, get_resps = _mock_facebook_exchange("ig-8")

    with (
        patch("services.instagram_token.requests.post", return_value=post_resp),
        patch("services.instagram_token.requests.get", side_effect=get_resps),
        patch(
            "services.instagram_token.get_reconnect_deadline",
            return_value={"is_valid": True, "reconnect_by": _in_days(60)},
        ),
        patch("services.instagram_token.encrypt_token", side_effect=lambda t: f"enc:{t}"),
        patch("services.instagram_token.get_supabase_admin_client", return_value=db),
        patch("services.drive_webhook_service.register_channel") as mock_register,
    ):
        exchange_facebook_code_for_account("code-2", {"user_id": "u-1"})

    assert len(db.store["instagram_accounts"]) == 1
    acc = db.store["instagram_accounts"][0]
    assert acc["id"] == 8
    assert acc["is_active"] is True
    assert acc["token_invalid"] is False
    assert acc["telegram_chat_id"] is None
    assert acc["telegram_settings"] == {"daily_briefing": False}
    mock_register.assert_called_once_with(8, "folder-8")


def test_reconnect_does_not_duplicate_drive_channel_or_register_without_folder(monkeypatch):
    """Si ya existe un canal en drive_watch_channels o no tiene drive_folder_id, no llama a
    register_channel; si register_channel falla, la reconexión no falla."""
    from services.instagram_token import exchange_code_for_account
    from tests.fake_supabase import FakeSupabase

    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_ID", "ig-app")
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_SECRET", "ig-sec")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "http://localhost:8000/callback/instagram")

    # Caso 1: ya existe canal -> no duplicar
    db_with_channel = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 9,
                    "user_id": "u-1",
                    "instagram_business_account_id": "ig-9",
                    "is_active": True,
                    "drive_folder_id": "folder-9",
                }
            ],
            "drive_watch_channels": [{"id": 1, "account_id": 9, "channel_id": "existing-ch"}],
        }
    )
    post1, gets1 = _mock_instagram_exchange("ig-9")
    with (
        patch("services.instagram_token.requests.post", return_value=post1),
        patch("services.instagram_token.requests.get", side_effect=gets1),
        patch("services.instagram_token.encrypt_token", side_effect=lambda t: f"enc:{t}"),
        patch("services.instagram_token.get_supabase_admin_client", return_value=db_with_channel),
        patch("services.drive_webhook_service.register_channel") as mock_register_1,
    ):
        exchange_code_for_account("code-3", {"user_id": "u-1", "account_id": 9})

    mock_register_1.assert_not_called()

    # Caso 2: sin carpeta -> no registrar
    db_no_folder = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": "u-1",
                    "instagram_business_account_id": "ig-10",
                    "is_active": False,
                    "drive_folder_id": None,
                }
            ],
            "drive_watch_channels": [],
        }
    )
    post2, gets2 = _mock_instagram_exchange("ig-10")
    with (
        patch("services.instagram_token.requests.post", return_value=post2),
        patch("services.instagram_token.requests.get", side_effect=gets2),
        patch("services.instagram_token.encrypt_token", side_effect=lambda t: f"enc:{t}"),
        patch("services.instagram_token.get_supabase_admin_client", return_value=db_no_folder),
        patch("services.drive_webhook_service.register_channel") as mock_register_2,
    ):
        exchange_code_for_account("code-4", {"user_id": "u-1", "account_id": 10})

    mock_register_2.assert_not_called()

    # Caso 3: register_channel lanza error -> la reconexión igualmente reactiva y no lanza
    db_fail_reg = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 11,
                    "user_id": "u-1",
                    "instagram_business_account_id": "ig-11",
                    "is_active": False,
                    "drive_folder_id": "folder-11",
                }
            ],
            "drive_watch_channels": [],
        }
    )
    post3, gets3 = _mock_instagram_exchange("ig-11")
    with (
        patch("services.instagram_token.requests.post", return_value=post3),
        patch("services.instagram_token.requests.get", side_effect=gets3),
        patch("services.instagram_token.encrypt_token", side_effect=lambda t: f"enc:{t}"),
        patch("services.instagram_token.get_supabase_admin_client", return_value=db_fail_reg),
        patch(
            "services.drive_webhook_service.register_channel",
            side_effect=RuntimeError("Drive down"),
        ),
    ):
        exchange_code_for_account("code-5", {"user_id": "u-1", "account_id": 11})

    assert db_fail_reg.store["instagram_accounts"][0]["is_active"] is True
