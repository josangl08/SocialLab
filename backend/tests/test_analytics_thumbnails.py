"""Tests desde spec.md para miniaturas persistentes en top_posts y recent_posts (AD-1)."""

from unittest.mock import MagicMock, patch
import pytest

from services.analytics.analytics_service import AnalyticsService


def _chain_query(data=None):
    """Query mock encadenable para métodos de supabase-py."""
    query = MagicMock()
    for method in (
        "select",
        "eq",
        "neq",
        "is_",
        "gte",
        "lte",
        "in_",
        "order",
        "limit",
        "single",
    ):
        getattr(query, method).return_value = query
    query.not_.is_.return_value = query
    query.execute.return_value = MagicMock(data=data if data is not None else [])
    return query


@pytest.fixture
def mock_db():
    return MagicMock()


def _sample_post(
    row_id: int = 59411,
    ig_id: str = "17912345678901234",
    drive_file_id: str | None = "drv-file-1",
    thumbnail_url_base: str | None = "https://storage.example/thumbnails/u1/59411/abc",
    media_thumbnail_url: str | None = "https://scontent.cdninstagram.com/cover.jpg",
    impressions: int = 1200,
    likes: int = 80,
    pub_date: str = "2026-12-01T10:00:00+00:00",
) -> dict:
    return {
        "id": row_id,
        "instagram_post_id": ig_id,
        "content": "Post con miniatura",
        "media_url": "https://scontent.cdninstagram.com/v/t51/media.mp4?oe=123",
        "permalink": f"https://instagram.com/p/{ig_id}",
        "post_type": "VIDEO",
        "publication_date": pub_date,
        "drive_file_id": drive_file_id,
        "thumbnail_url_base": thumbnail_url_base,
        "media_thumbnail_url": media_thumbnail_url,
        "post_performance": {
            "likes": likes,
            "comments": 5,
            "saves": 3,
            "shares": 12,
            "impressions": impressions,
            "reach": 900,
            "engagement_rate": 5.5,
        },
    }


@pytest.mark.parametrize("sort_by", ["engagement", "outlier"])
def test_top_posts_preserve_instagram_id_and_add_thumbnail_metadata(mock_db, sort_by):
    service = AnalyticsService(db_client=mock_db)
    row = _sample_post()

    items = service._get_top_posts([row], limit=3, median_views=300.0, sort_by=sort_by)

    assert len(items) == 1
    item = items[0]
    assert item["id"] == "17912345678901234"
    assert item["post_id"] == 59411
    assert item["drive_file_id"] == "drv-file-1"
    assert item["thumbnail_url_base"] == "https://storage.example/thumbnails/u1/59411/abc"
    assert item["media_thumbnail_url"] == "https://scontent.cdninstagram.com/cover.jpg"


def test_recent_posts_preserve_instagram_id_and_add_thumbnail_metadata(mock_db):
    service = AnalyticsService(db_client=mock_db)
    row = _sample_post()

    items = service._get_recent_posts([row], limit=5, median_views=300.0)

    assert len(items) == 1
    item = items[0]
    assert item["id"] == "17912345678901234"
    assert item["post_id"] == 59411
    assert item["drive_file_id"] == "drv-file-1"
    assert item["thumbnail_url_base"] == "https://storage.example/thumbnails/u1/59411/abc"
    assert item["media_thumbnail_url"] == "https://scontent.cdninstagram.com/cover.jpg"


@pytest.mark.parametrize("sort_by", ["engagement", "outlier"])
def test_top_posts_handle_rows_missing_thumbnail_fields(mock_db, sort_by):
    """Fila antigua o vídeo sin portada: sin excepción, campos en None y post_id presente."""
    service = AnalyticsService(db_client=mock_db)
    legacy_row = {
        "id": 42,
        "instagram_post_id": "ig-legacy-42",
        "content": "Post antiguo",
        "media_url": "https://scontent.cdninstagram.com/old.jpg",
        "publication_date": "2026-10-01T10:00:00+00:00",
        "post_performance": {"likes": 10, "comments": 1, "impressions": 200, "reach": 150},
    }

    items = service._get_top_posts([legacy_row], limit=3, median_views=100.0, sort_by=sort_by)

    assert len(items) == 1
    item = items[0]
    assert item["id"] == "ig-legacy-42"
    assert item["post_id"] == 42
    assert item["drive_file_id"] is None
    assert item["thumbnail_url_base"] is None
    assert item["media_thumbnail_url"] is None


def test_recent_posts_handle_rows_missing_thumbnail_fields(mock_db):
    service = AnalyticsService(db_client=mock_db)
    legacy_row = {
        "id": 43,
        "instagram_post_id": "ig-legacy-43",
        "publication_date": "2026-10-02T10:00:00+00:00",
        "post_performance": {"likes": 5, "impressions": 100},
    }

    items = service._get_recent_posts([legacy_row], limit=5, median_views=100.0)

    assert len(items) == 1
    item = items[0]
    assert item["id"] == "ig-legacy-43"
    assert item["post_id"] == 43
    assert item["drive_file_id"] is None
    assert item["thumbnail_url_base"] is None
    assert item["media_thumbnail_url"] is None


def test_get_posts_from_db_selects_thumbnail_columns_and_keeps_filters(mock_db):
    posts_query = _chain_query(data=[])
    mock_db.table.return_value = posts_query
    service = AnalyticsService(db_client=mock_db)

    service._get_posts_from_db(instagram_account_id=1, days=30)

    mock_db.table.assert_called_with("posts")
    posts_query.select.assert_called()
    select_arg = posts_query.select.call_args.args[0]
    for column in (
        "id",
        "instagram_post_id",
        "drive_file_id",
        "thumbnail_url_base",
        "media_thumbnail_url",
    ):
        assert column in select_arg

    calls_str = str(posts_query.mock_calls)
    assert "eq('is_collaboration', False)" in calls_str
    assert "instagram_post_id" in calls_str


def test_get_comprehensive_analytics_propagates_thumbnails_to_all_post_lists(mock_db):
    service = AnalyticsService(db_client=mock_db)
    rows = [
        _sample_post(
            row_id=59411,
            ig_id="ig-1",
            drive_file_id=None,
            thumbnail_url_base="https://storage.example/thumbnails/u1/59411/k1",
            media_thumbnail_url=None,
            impressions=1500,
            likes=90,
            pub_date="2026-12-02T10:00:00+00:00",
        ),
        _sample_post(
            row_id=59412,
            ig_id="ig-2",
            drive_file_id="drv-2",
            thumbnail_url_base=None,
            media_thumbnail_url="https://scontent.cdninstagram.com/cover2.jpg",
            impressions=600,
            likes=20,
            pub_date="2026-12-01T10:00:00+00:00",
        ),
    ]

    with (
        patch.object(
            service,
            "_get_account_info",
            return_value={
                "id": 1,
                "username": "cuenta",
                "follower_count": 1000,
                "reach": 5000,
                "timezone": "UTC",
                "last_sync_at": "2026-12-03T00:00:00+00:00",
            },
        ),
        patch.object(service, "_get_posts_from_db", return_value=rows),
        patch.object(service, "_get_median_views_90d", return_value=300.0),
        patch.object(
            service,
            "_get_follower_growth",
            return_value={"follower_growth": None, "contact_button_taps": 0},
        ),
        patch.object(service, "_analyze_audience", return_value={"online_hours": {}}),
        patch.object(service, "_calculate_best_posting_times", return_value=[]),
        patch.object(service, "_generate_insights", return_value=[]),
        patch(
            "services.analytics.analytics_service.get_strategy_mode",
            return_value="personal_storyline",
        ),
    ):
        result = service.get_comprehensive_analytics(
            user_id="user-1", instagram_account_id=1, days=30
        )

    data = result["data"]
    for key in ("top_posts", "top_posts_by_outlier", "recent_posts"):
        by_ig_id = {item["id"]: item for item in data[key]}
        assert by_ig_id["ig-1"]["post_id"] == 59411
        assert (
            by_ig_id["ig-1"]["thumbnail_url_base"]
            == "https://storage.example/thumbnails/u1/59411/k1"
        )
        assert by_ig_id["ig-1"]["drive_file_id"] is None
        assert by_ig_id["ig-1"]["media_thumbnail_url"] is None

        assert by_ig_id["ig-2"]["post_id"] == 59412
        assert by_ig_id["ig-2"]["drive_file_id"] == "drv-2"
        assert by_ig_id["ig-2"]["thumbnail_url_base"] is None
        assert (
            by_ig_id["ig-2"]["media_thumbnail_url"]
            == "https://scontent.cdninstagram.com/cover2.jpg"
        )
