"""Tests adversariales: Analíticas, lecciones, Reciclaje y último post excluyen sequence_done (block 13.2)."""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

from services.analytics.analytics_service import AnalyticsService
from services.analytics.performance_insights import refresh_performance_insights
from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.stories_workshop import StoriesWorkshop
from services.hermes.workshops.workshop_service import refresh_recycling_queue
from tests.fake_supabase import FakeSupabase, _Query

OWNER_ID = "user-analytics"
ACCOUNT_ID = 12


class _AnalyticsQuery(_Query):
    def lt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def lte(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) <= str(val))
        return self

    def neq(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) != val)
        return self


class _AnalyticsDB(FakeSupabase):
    def table(self, name: str):
        return _AnalyticsQuery(self.store, name)


def _seed_posts(now: datetime, age_days: int = 5) -> List[Dict[str, Any]]:
    pub = (now - timedelta(days=age_days)).isoformat()
    seq_row = {
        "id": 900,
        "user_id": OWNER_ID,
        "instagram_account_id": ACCOUNT_ID,
        "post_type": "STORIES",
        "content_format": "story",
        "status": "sequence_done",
        "is_collaboration": False,
        "instagram_post_id": None,
        "content": "SECUENCIA NO DEBE CONTAR",
        "publication_date": now.isoformat(),
        "post_performance": {
            "impressions": 999999,
            "reach": 999999,
            "likes": 9999,
            "comments": 999,
            "shares": 999,
            "saves": 999,
            "total_interactions": 99999,
        },
        "content_structure": {
            "delivery": "instagram",
            "frames": [
                {"index": 1, "state": "published", "instagram_post_id": "ig-s1"},
                {"index": 2, "state": "published", "instagram_post_id": "ig-s2"},
                {"index": 3, "state": "published", "instagram_post_id": "ig-s3"},
                {"index": 4, "state": "published", "instagram_post_id": "ig-s4"},
                {"index": 5, "state": "published", "instagram_post_id": "ig-s5"},
            ],
        },
    }
    synced = [
        {
            "id": 901 + i,
            "user_id": OWNER_ID,
            "instagram_account_id": ACCOUNT_ID,
            "post_type": "STORIES",
            "content_format": "story",
            "status": "published",
            "is_collaboration": False,
            "instagram_post_id": f"ig-s{i + 1}",
            "content": f"Pantalla sincronizada {i + 1}",
            "publication_date": pub,
            "post_performance": {
                "impressions": views,
                "reach": views,
                "likes": 10,
                "comments": 2,
                "shares": 1,
                "saves": 1,
                "total_interactions": 14,
            },
        }
        for i, views in enumerate((100, 120, 150, 200, 500))
    ]
    return [seq_row, *synced]


def test_analytics_metrics_count_synced_screens_once_and_never_sequence_done() -> None:
    now = datetime.now(timezone.utc)
    db = _AnalyticsDB({"posts": _seed_posts(now, age_days=5)})
    service = AnalyticsService(db)

    posts = service._get_posts_from_db(ACCOUNT_ID, 30)
    ids = [p["id"] for p in posts]
    assert 900 not in ids
    assert sorted(ids) == [901, 902, 903, 904, 905]

    # Mediana de [100, 120, 150, 200, 500] = 150 (si entrara 999999 subiría a 175)
    assert service._get_median_views_90d(ACCOUNT_ID) == 150.0


def test_lessons_never_include_sequence_done_row() -> None:
    now = datetime.now(timezone.utc)
    db = _AnalyticsDB(
        {
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER_ID, "primary_timezone": "UTC"}
            ],
            "posts": _seed_posts(now, age_days=5),
            "account_performance_insights": [],
        }
    )
    captured: Dict[str, Any] = {}

    def _fake_compute(account_id: int, posts: List[Dict[str, Any]], tz: str, at: datetime):
        captured["post_ids"] = [p["id"] for p in posts]
        return []

    with (
        patch("services.analytics.performance_insights.get_supabase_admin_client", return_value=db),
        patch(
            "services.analytics.performance_insights.compute_performance_insights",
            side_effect=_fake_compute,
        ),
    ):
        refresh_performance_insights(ACCOUNT_ID, now=now)

    assert 900 not in captured["post_ids"]
    assert sorted(captured["post_ids"]) == [901, 902, 903, 904, 905]


def test_recycling_queue_never_picks_sequence_done_row() -> None:
    now = datetime.now(timezone.utc)
    db = _AnalyticsDB(
        {
            "posts": _seed_posts(now, age_days=90),
            "workshop_sessions": [],
        }
    )
    with patch(
        "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
    ):
        queue = refresh_recycling_queue(ACCOUNT_ID)

    source_ids = [(s.get("input") or {}).get("source_post_id") for s in queue]
    assert 900 not in source_ids
    assert 905 in source_ids


def test_stories_workshop_last_published_post_skips_sequence_done() -> None:
    now = datetime.now(timezone.utc)
    db = _AnalyticsDB({"posts": _seed_posts(now, age_days=2)})
    ctx = WorkshopContext(
        session_id="sess-1",
        account_id=ACCOUNT_ID,
        account={"id": ACCOUNT_ID, "username": "casa.kuching"},
        trigger="manual",
        input={},
        metadata={},
        payloads={},
        custom_instructions=None,
    )
    captured: Dict[str, str] = {}

    async def _fake_generate(_account_id: int, **kwargs: Any):
        captured["topic"] = kwargs.get("topic", "")
        result = MagicMock()
        result.frames = [MagicMock(), MagicMock(), MagicMock()]
        result.model_dump.return_value = {"frames": []}
        return result

    workshop = StoriesWorkshop()
    with (
        patch(
            "services.hermes.workshops.stories_workshop.get_supabase_admin_client", return_value=db
        ),
        patch("services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]),
        patch(
            "services.hermes.workshops.stories_workshop.factory_voice_blocks",
            return_value=("", []),
        ),
        patch(
            "services.hermes.workshops.stories_workshop.generate_story",
            side_effect=_fake_generate,
        ),
        patch(
            "services.hermes.workshops.stories_workshop.record_agent_decision",
            return_value={"id": "dec-1"},
        ),
    ):
        asyncio.run(workshop.step_story(ctx))

    assert "SECUENCIA NO DEBE CONTAR" not in captured["topic"]
    assert "Pantalla sincronizada" in captured["topic"]
