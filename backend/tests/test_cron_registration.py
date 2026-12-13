"""Tests de caracterización para el registro de cron jobs y job_defaults del planificador."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from apscheduler.triggers.cron import CronTrigger

import main
from services.scheduler.post_scheduler import PostScheduler
from tests.fake_supabase import FakeSupabase


EXPECTED_CRON_FIELDS = {
    "sync_instagram_metrics": {"hour": "*"},
    "sync_story_insights": {"minute": "30"},
    "check_instagram_tokens": {"hour": "7"},
    "refresh_instagram_tokens": {"hour": "3"},
    "run_monthly_strategy": {"hour": "8"},
    "send_daily_briefings": {"minute": "0"},
    "renew_drive_channels": {"minute": "*/15"},
    "refresh_niche_insights": {"day": "1", "hour": "6"},
    "refresh_performance_insights": {"hour": "5"},
    "run_scheduled_workshops": {"minute": "0"},
    "cleanup_orphan_thumbnails": {"hour": "4"},
    "sweep_overdue_posts": {"minute": "*/15"},
}


def _trigger_fields(trigger: CronTrigger) -> dict[str, str]:
    return {field.name: str(field) for field in trigger.fields}


def _make_scheduler_double():
    jobs: dict[str, dict] = {}
    calls: list[dict] = []

    def add_job(func, trigger=None, id=None, **kwargs):
        entry = {"id": id, "func": func, "trigger": trigger, **kwargs}
        calls.append(entry)
        jobs[id] = entry

    def remove_job(job_id):
        jobs.pop(job_id, None)

    fake_ps = SimpleNamespace(scheduler=SimpleNamespace(add_job=add_job, remove_job=remove_job))
    return fake_ps, jobs, calls


def test_cron_jobs_registered_with_expected_triggers_and_guards():
    fake_ps, jobs, _ = _make_scheduler_double()

    with patch("services.scheduler.post_scheduler.PostScheduler", return_value=fake_ps):
        main._register_cron_jobs()

    assert set(jobs.keys()) == set(EXPECTED_CRON_FIELDS.keys())

    for job_id, expected_fields in EXPECTED_CRON_FIELDS.items():
        job = jobs[job_id]
        assert isinstance(job["trigger"], CronTrigger), f"{job_id} debe usar CronTrigger"
        assert job.get("max_instances") == 1, f"{job_id} debe fijar max_instances=1"
        assert job.get("replace_existing") is True, f"{job_id} debe fijar replace_existing=True"

        actual_fields = _trigger_fields(job["trigger"])
        for field_name, expected_expr in expected_fields.items():
            assert actual_fields[field_name] == expected_expr, (
                f"{job_id}.{field_name}: esperado {expected_expr!r}, obtenido {actual_fields[field_name]!r}"
            )


def test_registering_cron_jobs_twice_preserves_ids_without_duplicates():
    fake_ps, jobs, calls = _make_scheduler_double()

    with patch("services.scheduler.post_scheduler.PostScheduler", return_value=fake_ps):
        main._register_cron_jobs()
        first_run_ids = list(jobs.keys())
        main._register_cron_jobs()
        second_run_ids = list(jobs.keys())

    assert len(calls) == 2 * len(EXPECTED_CRON_FIELDS)
    assert set(first_run_ids) == set(second_run_ids) == set(EXPECTED_CRON_FIELDS.keys())
    assert len(jobs) == len(EXPECTED_CRON_FIELDS)
    assert all(call.get("replace_existing") is True for call in calls)


def test_post_scheduler_configures_expected_job_defaults(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/sociallab")
    PostScheduler._instance = None
    captured_kwargs: dict = {}

    def fake_background_scheduler(**kwargs):
        captured_kwargs.update(kwargs)
        return MagicMock()

    try:
        with (
            patch(
                "services.scheduler.post_scheduler.get_supabase_admin_client",
                return_value=FakeSupabase({}),
            ),
            patch("services.scheduler.post_scheduler.InstagramPublisher"),
            patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
            patch(
                "services.scheduler.post_scheduler.BackgroundScheduler",
                side_effect=fake_background_scheduler,
            ),
            patch.object(PostScheduler, "_resolve_interrupted_publications"),
            patch.object(PostScheduler, "_restore_pending_jobs"),
        ):
            PostScheduler()
    finally:
        PostScheduler._instance = None

    assert captured_kwargs["job_defaults"] == {
        "max_instances": 1,
        "misfire_grace_time": 300,
        "coalesce": False,
    }
