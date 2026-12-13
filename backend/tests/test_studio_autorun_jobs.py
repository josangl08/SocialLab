"""
Job de Stories Diarias (migrado a `run_scheduled_workshops` en `programacion-fabricas`):
arranca a partir de las 07:00 en la zona horaria de cada cuenta y lee `is_active`
y los campos de zona horaria de la cuenta.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

import main

ACCOUNT = {
    "id": 1,
    "is_active": True,
    "studio_autorun": {"daily_stories": True},
    "studio_schedule": {},
    "primary_timezone": "Asia/Kuching",
    "detected_timezone": None,
}


def _admin(accounts):
    admin = MagicMock()

    def table_side_effect(name):
        q = MagicMock()
        if name == "instagram_accounts":
            q.select.return_value.execute.return_value = MagicMock(data=accounts)
        else:
            q.select.return_value.eq.return_value.execute.return_value = MagicMock(data=[])
            q.select.return_value.execute.return_value = MagicMock(data=[])
        return q

    admin.table.side_effect = table_side_effect
    return admin


def _run_at(local_hour: int, accounts=None):
    local_now = datetime(2026, 10, 26, local_hour, 5, tzinfo=ZoneInfo("Asia/Kuching"))
    admin = _admin(accounts if accounts is not None else [ACCOUNT])
    start = AsyncMock(return_value={"id": "s1", "status": "stored"})
    with (
        patch.object(main, "admin_supabase", admin),
        patch.object(main, "get_supabase_admin_client", return_value=admin),
        patch("utils.timezones.to_local", return_value=local_now) as to_local,
        patch("services.hermes.workshops.workshop_service.start_session", start),
    ):
        main.run_scheduled_workshops()
    return admin, start, to_local


@pytest.mark.parametrize("hour", [0, 6])
def test_stories_wait_until_seven_local(hour):
    _, start, _ = _run_at(hour)

    start.assert_not_called()


@pytest.mark.parametrize("hour", [7, 12])
def test_stories_run_from_seven_local(hour):
    _, start, _ = _run_at(hour)

    start.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")


def test_stories_use_account_timezone():
    admin, _, to_local = _run_at(7)

    accounts_table_calls = [
        c for c in admin.table.call_args_list if c.args and c.args[0] == "instagram_accounts"
    ]
    assert accounts_table_calls
    assert to_local.call_args.args[1] == "Asia/Kuching"


def test_inactive_accounts_are_skipped():
    _, start, _ = _run_at(7, [{**ACCOUNT, "is_active": False}])

    start.assert_not_called()
