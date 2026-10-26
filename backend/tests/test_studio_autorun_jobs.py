"""
Job de Stories Diarias (AD-10): solo arranca a partir de las 07:00 en la zona
horaria de cada cuenta y lee de la cuenta los campos de zona horaria e is_active.
"""
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

import main

ACCOUNT = {
    "id": 1, "is_active": True, "studio_autorun": {"daily_stories": True},
    "primary_timezone": "Asia/Kuching", "detected_timezone": None,
}


def _admin(accounts):
    admin = MagicMock()
    admin.table.return_value.select.return_value.execute.return_value = MagicMock(data=accounts)
    return admin


def _run_at(local_hour: int, accounts=None):
    local_now = datetime(2026, 10, 26, local_hour, 5, tzinfo=ZoneInfo("Asia/Kuching"))
    admin = _admin(accounts if accounts is not None else [ACCOUNT])
    start = AsyncMock(return_value={"status": "stored"})
    with patch.object(main, "admin_supabase", admin), \
         patch.object(main, "_has_scheduled_session", return_value=False), \
         patch.object(main, "get_supabase_admin_client"), \
         patch("utils.timezones.to_local", return_value=local_now) as to_local, \
         patch("services.hermes.workshops.workshop_service.start_session", start):
        main.run_daily_stories_for_all_accounts()
    return admin, start, to_local


@pytest.mark.parametrize("hour", [0, 6])
def test_stories_wait_until_seven_local(hour):
    _, start, _ = _run_at(hour)

    start.assert_not_called()


@pytest.mark.parametrize("hour", [7, 15])
def test_stories_run_from_seven_local(hour):
    _, start, _ = _run_at(hour)

    start.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")


def test_stories_use_account_timezone():
    admin, _, to_local = _run_at(7)

    selected = admin.table.return_value.select.call_args.args[0]
    assert {"is_active", "primary_timezone", "detected_timezone"} <= {f.strip() for f in selected.split(",")}
    assert to_local.call_args.args[1] == "Asia/Kuching"


def test_inactive_accounts_are_skipped():
    _, start, _ = _run_at(7, [{**ACCOUNT, "is_active": False}])

    start.assert_not_called()
