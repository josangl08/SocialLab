"""Un reinicio a mitad de «Publicar ahora» (AD-14.1) no deja filas `running` huérfanas."""

from unittest.mock import patch

import pytest

from services.scheduler.post_scheduler import PostScheduler
from tests.fake_supabase import FakeSupabase


@pytest.mark.parametrize(
    "status,expected",
    [
        ("draft", "publish_uncertain"),
        ("failed", "publish_uncertain"),
        ("scheduled", "publish_uncertain"),
        ("published", "published"),
        ("publish_uncertain", "publish_uncertain"),
    ],
)
def test_startup_closes_running_row_whatever_the_post_status(status, expected):
    db = FakeSupabase(
        {
            "posts": [{"id": 1, "status": status, "instagram_account_id": 1}],
            "scheduled_jobs": [{"id": 1, "post_id": 1, "status": "running"}],
            "instagram_accounts": [],
        }
    )
    scheduler = object.__new__(PostScheduler)
    scheduler.supabase = db

    with patch("services.scheduler.post_scheduler._notify_status"):
        scheduler._resolve_interrupted_publications()

    assert db.store["posts"][0]["status"] == expected
    assert db.store["scheduled_jobs"][0]["status"] == "failed"
