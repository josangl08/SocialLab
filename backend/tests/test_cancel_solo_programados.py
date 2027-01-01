"""`cancel_scheduled_post` solo toca publicaciones programadas (29.4)."""

from unittest.mock import MagicMock

import pytest

from services.scheduler.post_scheduler import PostScheduler
from tests.fake_supabase import FakeSupabase


@pytest.mark.parametrize("status", ["published", "sequence_done", "sent_to_telegram"])
def test_cancel_leaves_non_scheduled_post_untouched(status: str) -> None:
    scheduler = object.__new__(PostScheduler)
    scheduler.supabase = FakeSupabase({"posts": [{"id": 1, "status": status}]})
    scheduler.scheduler = MagicMock()

    assert scheduler.cancel_scheduled_post(1) is False
    assert scheduler.supabase.store["posts"][0]["status"] == status
    scheduler.scheduler.remove_job.assert_not_called()
