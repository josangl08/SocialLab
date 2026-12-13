"""Lecciones de rendimiento deterministas (AD-12)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from services.analytics.performance_insights import (
    compute_performance_insights,
    confidence_for,
    list_active_insights,
    refresh_performance_insights,
)
from tests.fake_supabase import FakeSupabase

NOW = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)
_ids = iter(range(1, 10_000))


def _post(fmt="IMAGE", likes=100, days_ago=10, hour=18, **extra):
    published = (NOW - timedelta(days=days_ago)).replace(hour=hour, minute=0)
    return {
        "id": next(_ids),
        "post_type": fmt,
        "content_format": None,
        "publication_date": published.isoformat(),
        "instagram_post_id": "ig",
        "is_collaboration": False,
        "post_performance": {
            "likes": likes,
            "comments": 0,
            "shares": 0,
            "saves": 0,
            "total_interactions": 0,
        },
        **extra,
    }


def _by_key(rows):
    return {(r["insight_type"], r["insight_key"]): r for r in rows}


def test_reels_above_median_emit_format_lesson_with_formula_confidence():
    posts = [_post("IMAGE", 100, d) for d in (5, 6, 7, 8)] + [
        _post("VIDEO", 200, d) for d in (9, 10, 11)
    ]

    rows = _by_key(compute_performance_insights(7, posts, "UTC", NOW))

    reel = rows[("format_traction", "reel")]
    assert reel["metrics_payload"]["delta_pct"] == 100.0
    assert reel["metrics_payload"]["group_posts"] == 3
    assert reel["confidence_score"] == 0.8
    assert reel["expires_at"] == (NOW + timedelta(days=14)).isoformat()
    assert "+100 %" in reel["title"]


def test_confidence_caps_at_one():
    assert confidence_for(3) == 0.8
    assert confidence_for(9) == 1.0


def test_fewer_than_five_mature_posts_emits_nothing():
    posts = [_post("IMAGE", 100, d) for d in (5, 6)] + [_post("VIDEO", 500, d) for d in (7, 8)]
    assert compute_performance_insights(7, posts, "UTC", NOW) == []


def test_recent_old_collab_story_and_unsynced_posts_do_not_count():
    mature = [_post("IMAGE", 100, d) for d in (5, 6, 7, 8)]
    excluded = [
        _post("VIDEO", 900, days_ago=1),  # < 72 h
        _post("VIDEO", 900, days_ago=120),  # > 90 d
        _post("VIDEO", 900, is_collaboration=True),
        _post("story", 900),
        _post("VIDEO", 900, instagram_post_id=None),
        {**_post("VIDEO", 900), "post_performance": None},
    ]
    assert compute_performance_insights(7, mature + excluded, "UTC", NOW) == []


def test_differences_below_thirty_percent_emit_nothing():
    posts = [_post("IMAGE", 100, d) for d in (5, 6, 7)] + [
        _post("VIDEO", 125, d) for d in (8, 9, 10)
    ]
    assert compute_performance_insights(7, posts, "UTC", NOW) == []


def test_schedule_peak_uses_account_local_hour():
    posts = [_post("IMAGE", 100, d, hour=8) for d in (5, 6, 7, 8)] + [
        _post("IMAGE", 300, d, hour=10) for d in (9, 10)
    ]

    rows = _by_key(compute_performance_insights(7, posts, "Asia/Kuala_Lumpur", NOW))

    # 10:00 UTC = 18:00 en Malasia (UTC+8)
    assert ("schedule_peak", "18:00") in rows
    assert rows[("schedule_peak", "18:00")]["metrics_payload"]["delta_pct"] == 200.0


def test_single_post_group_is_not_a_lesson():
    posts = [_post("IMAGE", 100, d) for d in (5, 6, 7, 8)] + [_post("CAROUSEL_ALBUM", 900, 9)]
    rows = _by_key(compute_performance_insights(7, posts, "UTC", NOW))
    assert ("format_traction", "carousel") not in rows


def _fake_db(posts):
    return FakeSupabase(
        {
            "instagram_accounts": [{"id": 7, "primary_timezone": "UTC", "detected_timezone": None}],
            "posts": [{**p, "instagram_account_id": 7, "status": "published"} for p in posts],
            "account_performance_insights": [],
        }
    )


def test_refresh_is_idempotent_across_runs():
    db = _fake_db(
        [_post("IMAGE", 100, d) for d in (5, 6, 7, 8)]
        + [_post("VIDEO", 200, d) for d in (9, 10, 11)]
    )

    with patch(
        "services.analytics.performance_insights.get_supabase_admin_client", return_value=db
    ):
        first = refresh_performance_insights(7, now=NOW)
        refresh_performance_insights(7, now=NOW + timedelta(hours=1))

    stored = db.store["account_performance_insights"]
    assert len(first) > 0
    assert len(stored) == len(first)
    assert len({(r["insight_type"], r["insight_key"]) for r in stored}) == len(stored)
    assert all(r["generated_at"] == (NOW + timedelta(hours=1)).isoformat() for r in stored)


def test_dismiss_during_refresh_is_not_overwritten():
    """Descartar entre la lectura de lecciones y el upsert del recálculo no la revive."""
    db = _fake_db(
        [_post("IMAGE", 100, d) for d in (5, 6, 7, 8)]
        + [_post("VIDEO", 200, d) for d in (9, 10, 11)]
    )

    with patch(
        "services.analytics.performance_insights.get_supabase_admin_client", return_value=db
    ):
        refresh_performance_insights(7, now=NOW)
        reel = next(
            r for r in db.store["account_performance_insights"] if r["insight_key"] == "reel"
        )
        assert reel["status"] == "approved"

        real_table = db.table

        def table(name):
            query = real_table(name)
            real_upsert = query.upsert

            def upsert(data, on_conflict=""):
                if data.get("insight_key") == "reel":
                    # El usuario descarta justo ahora: la ruta guarda estado y signo
                    reel.update(
                        status="discarded",
                        metrics_payload={**reel["metrics_payload"], "dismissed_delta_sign": "+"},
                    )
                return real_upsert(data, on_conflict)

            query.upsert = upsert
            return query

        with patch.object(db, "table", side_effect=table):
            refresh_performance_insights(7, now=NOW + timedelta(hours=1))
        assert reel["status"] == "discarded"

        # El upsert pisó el payload sin signo; el siguiente recálculo lo recupera del Δ actual
        refresh_performance_insights(7, now=NOW + timedelta(days=1))
        assert reel["status"] == "discarded"
        assert reel["metrics_payload"]["dismissed_delta_sign"] == "+"
        assert all(
            r["insight_key"] != "reel" for r in list_active_insights(7, now=NOW + timedelta(days=1))
        )


def test_list_active_insights_hides_expired_and_sorts_by_confidence():
    db = FakeSupabase(
        {
            "account_performance_insights": [
                {
                    "id": 1,
                    "account_id": 7,
                    "insight_type": "format_traction",
                    "confidence_score": 0.6,
                    "expires_at": (NOW + timedelta(days=1)).isoformat(),
                    "status": "approved",
                },
                {
                    "id": 2,
                    "account_id": 7,
                    "insight_type": "format_traction",
                    "confidence_score": 0.9,
                    "expires_at": (NOW + timedelta(days=1)).isoformat(),
                    "status": "approved",
                },
                {
                    "id": 3,
                    "account_id": 7,
                    "insight_type": "format_traction",
                    "confidence_score": 1.0,
                    "expires_at": (NOW - timedelta(days=1)).isoformat(),
                    "status": "approved",
                },
                {
                    "id": 4,
                    "account_id": 8,
                    "insight_type": "format_traction",
                    "confidence_score": 1.0,
                    "expires_at": (NOW + timedelta(days=1)).isoformat(),
                    "status": "approved",
                },
            ]
        }
    )

    with patch(
        "services.analytics.performance_insights.get_supabase_admin_client", return_value=db
    ):
        rows = list_active_insights(7, now=NOW)

    assert [r["id"] for r in rows] == [2, 1]


def test_daily_job_skips_inactive_and_isolates_failures():
    from main import refresh_performance_insights_for_all_accounts

    admin = MagicMock()
    admin.table.return_value.select.return_value.execute.return_value = MagicMock(
        data=[{"id": 1}, {"id": 2, "is_active": False}, {"id": 3}]
    )
    with (
        patch("main.admin_supabase", admin),
        patch(
            "services.analytics.performance_insights.refresh_performance_insights",
            side_effect=[Exception("boom"), []],
        ) as refresh,
    ):
        refresh_performance_insights_for_all_accounts()

    assert [c.args[0] for c in refresh.call_args_list] == [1, 3]
