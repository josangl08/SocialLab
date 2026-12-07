"""Tests adversariales desde specs/exposicion-produccion/spec.md (Requirement Fechas en UTC, AD-6).

Simulan una máquina en UTC+8 (`Asia/Kuala_Lumpur` + `time.tzset()`) y verifican que:
- Todos los timestamps escritos en BD (`completed_at`, `publication_date`, `last_synced_at`)
  llevan offset `+00:00` y corresponden a la hora UTC real (no +8 h).
- Los cortes temporales de 90 días (`instagram_insights.sync_posts_to_database`),
  N días (`instagram_insights.get_engagement_trend`) y N días (`post_cleanup.cleanup_old_drafts`)
  separan exactamente los posts a ±1 hora del límite en UTC.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import os
import time
from unittest.mock import MagicMock, patch

import pytest

from routes.content_generation import publish_to_instagram
from services.instagram_insights import InstagramInsightsService
from services.post_cleanup import PostCleanupService
from services.publisher.instagram_publisher import InstagramPublishUncertain
from services.scheduler.post_scheduler import (
    MAX_QUOTA_DEFERRALS,
    PostScheduler,
    _defer_for_quota,
    publish_post_job,
)
from tests.fake_supabase import FakeSupabase, _Query


@pytest.fixture
def tz_utc_plus_8(monkeypatch):
    old_tz = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "Asia/Kuala_Lumpur")
    if hasattr(time, "tzset"):
        time.tzset()
    try:
        yield
    finally:
        if old_tz is None:
            monkeypatch.delenv("TZ", raising=False)
        else:
            monkeypatch.setenv("TZ", old_tz)
        if hasattr(time, "tzset"):
            time.tzset()


def _assert_utc_iso(ts: str, before: datetime, after: datetime) -> None:
    assert isinstance(ts, str), f"Expected ISO string, got {ts!r}"
    dt = datetime.fromisoformat(ts)
    assert dt.tzinfo is not None, f"Timestamp sin zona horaria: {ts!r}"
    assert dt.utcoffset() == timedelta(0), f"Timestamp no está en UTC: {ts!r}"
    assert before - timedelta(seconds=5) <= dt <= after + timedelta(seconds=5), (
        f"Timestamp {dt.isoformat()} fuera del rango UTC [{before.isoformat()}, {after.isoformat()}]"
    )


class _UtcTestQuery(_Query):
    def lt(self, col, val):
        cutoff = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        if cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=timezone.utc)

        def _is_older(row):
            raw = row.get(col)
            if not raw:
                return False
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt < cutoff

        self.filters.append(_is_older)
        return self

    def execute(self):
        if self.op == "upsert" and isinstance(self.payload, list):
            rows = self.store.setdefault(self.table, [])
            keys = [k.strip() for k in self.on_conflict.split(",") if k.strip()]
            result = []
            for item in self.payload:
                matched = next(
                    (r for r in rows if keys and all(r.get(k) == item.get(k) for k in keys)),
                    None,
                )
                if matched is not None:
                    matched.update(item)
                    result.append(dict(matched))
                else:
                    new = {"id": len(rows) + 1, **item}
                    rows.append(new)
                    result.append(dict(new))
            return MagicMock(data=result)
        return super().execute()


class _UtcTestDB(FakeSupabase):
    def __init__(self, tables):
        super().__init__(tables)
        self.lt_values = []

    def table(self, name):
        q = _UtcTestQuery(self.store, name)
        orig_lt = q.lt

        def _lt(col, val):
            self.lt_values.append(val)
            return orig_lt(col, val)

        q.lt = _lt
        return q


def _scheduler_db(post: dict, job: dict | None = None) -> FakeSupabase:
    return FakeSupabase({
        "posts": [post],
        "scheduled_jobs": [job or {
            "id": 1, "post_id": post["id"], "job_id": f"post_{post['id']}",
            "status": "pending", "retry_count": 0, "max_retries": 3,
        }],
        "instagram_accounts": [{"id": 10, "user_id": "u1", "is_active": True, "telegram_chat_id": None, "drive_folder_id": None}],
        "content_proposals": [],
    })


# ---------------------------------------------------------------------------
# 1. post_scheduler.py (8 sitios)
# ---------------------------------------------------------------------------

def test_publish_post_job_success_writes_utc_timestamps(tz_utc_plus_8):
    db = _scheduler_db({
        "id": 1, "user_id": "u1", "status": "scheduled", "post_type": "post",
        "media_url": "https://cdn.test/img.jpg", "content": "Hola",
    })
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.return_value = {"id": "ig-1", "permalink": "https://ig/p/1"}

    before = datetime.now(timezone.utc)
    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
         patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher), \
         patch("services.post_cleanup.PostCleanupService"):
        publish_post_job(1)
    after = datetime.now(timezone.utc)

    _assert_utc_iso(db.store["posts"][0]["publication_date"], before, after)
    _assert_utc_iso(db.store["scheduled_jobs"][0]["completed_at"], before, after)


def test_publish_post_job_non_scheduled_writes_utc_completed_at(tz_utc_plus_8):
    db = _scheduler_db({"id": 2, "user_id": "u1", "status": "draft", "media_url": "https://cdn.test/img.jpg"})

    before = datetime.now(timezone.utc)
    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
         patch("services.scheduler.post_scheduler.InstagramPublisher"):
        publish_post_job(2)
    after = datetime.now(timezone.utc)

    _assert_utc_iso(db.store["scheduled_jobs"][0]["completed_at"], before, after)


def test_publish_post_job_invalid_media_writes_utc_completed_at(tz_utc_plus_8):
    db = _scheduler_db({
        "id": 3, "user_id": "u1", "status": "scheduled",
        "post_type": "post", "content_format": "carousel", "media_url": None,
    })
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None

    before = datetime.now(timezone.utc)
    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
         patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher):
        publish_post_job(3)
    after = datetime.now(timezone.utc)

    _assert_utc_iso(db.store["scheduled_jobs"][0]["completed_at"], before, after)


def test_publish_post_job_quota_defer_writes_utc_completed_at(tz_utc_plus_8):
    db = _scheduler_db(
        {"id": 4, "user_id": "u1", "status": "scheduled", "post_type": "post", "media_url": "https://cdn.test/img.jpg"},
        job={"id": 1, "post_id": 4, "job_id": "post_4", "status": "pending", "quota_deferrals": MAX_QUOTA_DEFERRALS - 1},
    )
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = {"quota_usage": 100, "quota_total": 100}

    before = datetime.now(timezone.utc)
    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
         patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher):
        publish_post_job(4)
    after = datetime.now(timezone.utc)

    _assert_utc_iso(db.store["scheduled_jobs"][0]["completed_at"], before, after)


def test_defer_for_quota_writes_utc_completed_at(tz_utc_plus_8):
    db = _scheduler_db(
        {"id": 5, "user_id": "u1", "status": "scheduled"},
        job={"id": 1, "post_id": 5, "job_id": "post_5", "status": "pending", "quota_deferrals": MAX_QUOTA_DEFERRALS - 1},
    )
    before = datetime.now(timezone.utc)
    _defer_for_quota(db, 5, None)
    after = datetime.now(timezone.utc)

    _assert_utc_iso(db.store["scheduled_jobs"][0]["completed_at"], before, after)


def test_publish_post_job_uncertain_writes_utc_completed_at(tz_utc_plus_8):
    db = _scheduler_db({
        "id": 6, "user_id": "u1", "status": "scheduled", "post_type": "post",
        "media_url": "https://cdn.test/img.jpg", "content": "Hola",
    })
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = InstagramPublishUncertain("timeout")

    before = datetime.now(timezone.utc)
    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
         patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher):
        publish_post_job(6)
    after = datetime.now(timezone.utc)

    _assert_utc_iso(db.store["scheduled_jobs"][0]["completed_at"], before, after)


def test_publish_post_job_max_retries_writes_utc_completed_at(tz_utc_plus_8):
    db = _scheduler_db(
        {"id": 7, "user_id": "u1", "status": "scheduled", "post_type": "post", "media_url": "https://cdn.test/img.jpg"},
        job={"id": 1, "post_id": 7, "job_id": "post_7", "status": "pending", "retry_count": 3, "max_retries": 3},
    )
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = RuntimeError("API error")

    before = datetime.now(timezone.utc)
    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
         patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher):
        with pytest.raises(RuntimeError):
            publish_post_job(7)
    after = datetime.now(timezone.utc)

    _assert_utc_iso(db.store["scheduled_jobs"][0]["completed_at"], before, after)


def test_cancel_scheduled_post_writes_utc_completed_at(tz_utc_plus_8):
    db = _scheduler_db({"id": 8, "user_id": "u1", "status": "scheduled"})
    scheduler = object.__new__(PostScheduler)
    scheduler.supabase = db
    scheduler.scheduler = MagicMock()

    before = datetime.now(timezone.utc)
    ok = scheduler.cancel_scheduled_post(8)
    after = datetime.now(timezone.utc)

    assert ok is True
    _assert_utc_iso(db.store["scheduled_jobs"][0]["completed_at"], before, after)


# ---------------------------------------------------------------------------
# 2. content_generation.py (1 sitio)
# ---------------------------------------------------------------------------

def test_publish_to_instagram_writes_utc_publication_date(tz_utc_plus_8):
    db = FakeSupabase({"posts": [{"id": 9, "status": "draft"}]})

    before = datetime.now(timezone.utc)
    with patch("routes.content_generation.get_supabase_client", return_value=db):
        asyncio.run(publish_to_instagram(9, "u1"))
    after = datetime.now(timezone.utc)

    _assert_utc_iso(db.store["posts"][0]["publication_date"], before, after)


# ---------------------------------------------------------------------------
# 3. instagram_insights.py (sync timestamps + cortes de 90 días y N días)
# ---------------------------------------------------------------------------

def test_sync_story_insights_writes_utc_last_synced_at(tz_utc_plus_8):
    db = _UtcTestDB({
        "posts": [{"id": 20, "instagram_account_id": 7, "post_type": "story", "instagram_post_id": "st-1", "thumbnail_url_base": "https://cdn/t.jpg"}],
        "post_performance": [],
    })
    svc = InstagramInsightsService("tok", "ig-1", "facebook")

    before = datetime.now(timezone.utc)
    with patch.object(svc, "get_live_stories", return_value=[{"id": "st-1", "media_type": "IMAGE", "timestamp": before.isoformat()}]), \
         patch.object(svc, "get_story_insights", return_value={"views": 10, "reach": 8}):
        count = svc.sync_story_insights({"id": 7, "user_id": "u1", "instagram_business_account_id": "ig-1"}, db)
    after = datetime.now(timezone.utc)

    assert count == 1
    _assert_utc_iso(db.store["post_performance"][0]["last_synced_at"], before, after)


def test_sync_posts_90_day_cutoff_and_last_synced_at_in_utc(tz_utc_plus_8):
    now_utc = datetime.now(timezone.utc)
    outside_90d = (now_utc - timedelta(days=90, hours=1)).isoformat()
    inside_90d = (now_utc - timedelta(days=89, hours=23)).isoformat()

    media = [
        {"id": "ig-old", "media_type": "IMAGE", "media_url": "https://cdn/1.jpg", "timestamp": outside_90d, "like_count": 1, "comments_count": 0},
        {"id": "ig-in", "media_type": "IMAGE", "media_url": "https://cdn/2.jpg", "timestamp": inside_90d, "like_count": 2, "comments_count": 1},
    ]
    db = _UtcTestDB({"posts": [], "post_performance": []})
    svc = InstagramInsightsService("tok", "ig-1", "facebook")

    before = datetime.now(timezone.utc)
    with patch.object(svc, "_get_all_media_paginated", return_value=media), \
         patch.object(svc, "get_collaboration_post_rows", return_value=[]), \
         patch.object(svc, "link_confirmed_posts"), \
         patch.object(svc, "get_media_insights", return_value={"reach": 100, "impressions": 120, "saved": 3, "shares": 1}) as mock_insights, \
         patch("services.instagram_insights.time.sleep"):
        svc.sync_posts_to_database(db, user_id="u1", instagram_account_id_db=7)
    after = datetime.now(timezone.utc)

    called_ids = [c.args[0] for c in mock_insights.call_args_list]
    assert "ig-in" in called_ids, "Post de hace 89d 23h UTC debe quedar dentro del corte de 90 días"
    assert "ig-old" not in called_ids, "Post de hace 90d 1h UTC debe quedar fuera del corte de 90 días"
    for perf in db.store["post_performance"]:
        _assert_utc_iso(perf["last_synced_at"], before, after)


def test_get_engagement_trend_cutoff_separates_boundary_in_utc(tz_utc_plus_8):
    now_utc = datetime.now(timezone.utc)
    outside = now_utc - timedelta(days=7, hours=1)
    inside = now_utc - timedelta(days=6, hours=23)

    svc = InstagramInsightsService("tok", "ig-1", "facebook")
    media = [
        {"id": "m-old", "timestamp": outside.isoformat(), "like_count": 100, "comments_count": 0},
        {"id": "m-in", "timestamp": inside.isoformat(), "like_count": 5, "comments_count": 2},
    ]
    with patch.object(svc, "get_media_list", return_value=media):
        trend = svc.get_engagement_trend(days=7)

    total_posts = sum(row["posts_count"] for row in trend)
    total_engagement = sum(row["engagement"] for row in trend)
    assert total_posts == 1
    assert total_engagement == 7


# ---------------------------------------------------------------------------
# 4. post_cleanup.py (corte de N días en UTC)
# ---------------------------------------------------------------------------

def test_cleanup_old_drafts_cutoff_separates_boundary_in_utc(tz_utc_plus_8):
    now_utc = datetime.now(timezone.utc)
    older_than_30d = (now_utc - timedelta(days=30, hours=1)).isoformat()
    newer_than_30d = (now_utc - timedelta(days=29, hours=23)).isoformat()

    db = _UtcTestDB({
        "posts": [
            {"id": 1, "status": "draft", "media_url": None, "created_at": older_than_30d},
            {"id": 2, "status": "draft", "media_url": None, "created_at": newer_than_30d},
        ]
    })

    svc = object.__new__(PostCleanupService)
    svc.supabase = db

    res = svc.cleanup_old_drafts(days=30)

    assert res["success"] is True
    assert res["cleaned"] == 1
    assert [p["id"] for p in db.store["posts"]] == [2]
    assert db.lt_values, "Debe consultar con .lt(created_at, cutoff)"
    cutoff_dt = datetime.fromisoformat(db.lt_values[0])
    assert cutoff_dt.tzinfo is not None and cutoff_dt.utcoffset() == timedelta(0)
