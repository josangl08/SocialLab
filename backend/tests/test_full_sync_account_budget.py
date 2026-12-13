"""
Tests adversariales para `routes.analytics_routes.full_sync_account` desde
`specs/instagram-api-budget/spec.md` («Error 190 en el sync de métricas»,
«Instagram frena la cuenta») y AD-7.
"""

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import patch

import requests

from routes.analytics_routes import full_sync_account
from services.instagram_insights import InstagramInsightsService, _PAUSED_UNTIL
from tests.fake_supabase import FakeSupabase, _Query


class _MatchQuery(_Query):
    """Extiende FakeSupabase con `.match(dict)`, usado por `full_sync_account`."""

    def match(self, criteria: dict):
        for col, val in criteria.items():
            self.eq(col, val)
        return self


class _MatchDB(FakeSupabase):
    def table(self, name: str) -> _MatchQuery:
        return _MatchQuery(self.store, name)


def _json_response(
    status_code: int,
    payload: dict,
    url: str = "https://graph.instagram.com/v26.0/ig-1",
) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = json.dumps(payload).encode("utf-8")
    resp.headers["Content-Type"] = "application/json"
    resp.url = url
    return resp


def _insights_payload() -> dict:
    return {
        "data": [
            {"name": "reach", "values": [{"value": 250}]},
            {"name": "saved", "values": [{"value": 12}]},
            {"name": "shares", "values": [{"value": 5}]},
            {"name": "total_interactions", "values": [{"value": 125}]},
            {"name": "views", "values": [{"value": 400}]},
        ]
    }


def _media_item(ig_id: str, ts: datetime) -> dict:
    return {
        "id": ig_id,
        "caption": f"Caption {ig_id}",
        "media_type": "IMAGE",
        "media_url": f"https://cdn.example.com/{ig_id}.jpg",
        "thumbnail_url": None,
        "permalink": f"https://instagram.com/p/{ig_id}",
        "timestamp": ts.isoformat(),
        "like_count": 10,
        "comments_count": 2,
    }


def _make_db() -> _MatchDB:
    return _MatchDB(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "u1",
                    "instagram_business_account_id": "ig-1",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                }
            ],
            "instagram_account_snapshots": [],
            "audience_demographics": [],
            "online_followers_data": [],
            "posts": [],
            "post_performance": [],
        }
    )


_AUDIENCE_METRICS = {
    "follower_demographics",
    "engaged_audience_demographics",
    "online_followers",
}
_ACCOUNT_METRICS = {
    "total_interactions",
    "reach",
    "follows_and_unfollows",
    "profile_links_taps",
}


def _ok_account_response(url: str, params: dict | None) -> requests.Response | None:
    metric = (params or {}).get("metric")
    if url.endswith("/ig-1"):
        return _json_response(
            200,
            {
                "followers_count": 100,
                "media_count": 5,
                "name": "Test",
                "username": "test",
                "profile_picture_url": "https://cdn.example.com/avatar.jpg",
            },
            url=url,
        )
    if url.endswith("/ig-1/insights") and metric in _ACCOUNT_METRICS:
        if metric == "total_interactions":
            return _json_response(
                200,
                {"data": [{"name": "total_interactions", "total_value": {"value": 42}}]},
                url=url,
            )
        if metric == "reach":
            return _json_response(
                200, {"data": [{"name": "reach", "values": [{"value": 300}]}]}, url=url
            )
        return _json_response(200, {"data": []}, url=url)
    return None


def _ok_audience_response(url: str, params: dict | None) -> requests.Response | None:
    metric = (params or {}).get("metric")
    if url.endswith("/ig-1/insights") and metric in _AUDIENCE_METRICS:
        return _json_response(200, {"data": []}, url=url)
    return None


def test_error_190_in_account_metrics_marks_token_invalid_and_skips_rest():
    db = _make_db()
    recorded_calls: list[tuple[str, str | None]] = []

    def fake_get(url, params=None, **_kwargs):
        metric = (params or {}).get("metric")
        recorded_calls.append((url, metric))
        if url.endswith("/ig-1"):
            return _json_response(
                400,
                {
                    "error": {
                        "code": 190,
                        "type": "OAuthException",
                        "message": "Invalid OAuth access token",
                    }
                },
                url=url,
            )
        raise AssertionError(
            f"No debería haber llamadas tras el 190 en métricas de cuenta: {url} ({metric})"
        )

    svc = InstagramInsightsService("tok-1", "ig-1", "instagram")
    with (
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        full_sync_account(svc, db, "u1", 1)

    assert db.store["instagram_accounts"][0]["token_invalid"] is True
    assert len(recorded_calls) == 1
    assert not any(m in _AUDIENCE_METRICS for _, m in recorded_calls)
    assert not any(
        u.endswith("/media") or u.endswith("/collaborative_media") for u, _ in recorded_calls
    )


def test_error_190_on_third_post_insight_marks_token_invalid_and_saves_partial():
    now = datetime.now(timezone.utc)
    posts_data = [_media_item(f"p{i}", now - timedelta(hours=1 + i)) for i in range(5)]
    db = _make_db()
    recorded_urls: list[str] = []
    insight_n = 0

    def fake_get(url, params=None, **_kwargs):
        nonlocal insight_n
        recorded_urls.append(url)
        acc_resp = _ok_account_response(url, params)
        if acc_resp is not None:
            return acc_resp
        aud_resp = _ok_audience_response(url, params)
        if aud_resp is not None:
            return aud_resp
        if url.endswith("/ig-1/media"):
            return _json_response(200, {"data": posts_data, "paging": {}}, url=url)
        if url.endswith("/ig-1/collaborative_media"):
            return _json_response(200, {"data": [], "paging": {}}, url=url)
        if url.endswith("/insights"):
            insight_n += 1
            if insight_n == 3:
                return _json_response(
                    400,
                    {"error": {"code": 190, "message": "Session expired"}},
                    url=url,
                )
            return _json_response(200, _insights_payload(), url=url)
        raise AssertionError(f"URL inesperada: {url}")

    svc = InstagramInsightsService("tok-1", "ig-1", "instagram")
    with (
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        full_sync_account(svc, db, "u1", 1)

    assert db.store["instagram_accounts"][0]["token_invalid"] is True
    assert not any("p3" in u or "p4" in u for u in recorded_urls)

    posts_by_ig = {p["instagram_post_id"]: p["id"] for p in db.store["posts"]}
    perf_post_ids = {r["post_id"] for r in db.store["post_performance"]}
    assert posts_by_ig["p0"] in perf_post_ids
    assert posts_by_ig["p1"] in perf_post_ids


def test_throttling_80002_in_audience_block_pauses_account_and_skips_posts():
    db = _make_db()
    calls_after_throttle: list[tuple[str, str | None]] = []
    throttled = False

    def fake_get(url, params=None, **_kwargs):
        nonlocal throttled
        metric = (params or {}).get("metric")
        if throttled:
            calls_after_throttle.append((url, metric))
            raise AssertionError(f"No debería haber llamadas tras 80002: {url} ({metric})")
        acc_resp = _ok_account_response(url, params)
        if acc_resp is not None:
            return acc_resp
        if url.endswith("/ig-1/insights") and metric == "follower_demographics":
            throttled = True
            return _json_response(
                400,
                {
                    "error": {
                        "code": 80002,
                        "message": "There have been too many calls from this ad-account",
                    }
                },
                url=url,
            )
        raise AssertionError(f"URL inesperada: {url} ({metric})")

    svc = InstagramInsightsService("tok-1", "ig-1", "instagram")
    with (
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch.object(
            svc, "sync_posts_to_database", wraps=svc.sync_posts_to_database
        ) as sync_posts_spy,
    ):
        full_sync_account(svc, db, "u1", 1)

    assert throttled is True
    assert calls_after_throttle == []
    assert "ig-1" in _PAUSED_UNTIL
    assert db.store["instagram_accounts"][0]["token_invalid"] is False
    sync_posts_spy.assert_not_called()


def test_generic_error_100_in_audience_block_does_not_stop_posts_sync():
    now = datetime.now(timezone.utc)
    db = _make_db()

    def fake_get(url, params=None, **_kwargs):
        metric = (params or {}).get("metric")
        acc_resp = _ok_account_response(url, params)
        if acc_resp is not None:
            return acc_resp
        if url.endswith("/ig-1/insights") and metric in _AUDIENCE_METRICS:
            return _json_response(
                400,
                {"error": {"code": 100, "message": "Unsupported get request"}},
                url=url,
            )
        if url.endswith("/ig-1/media"):
            return _json_response(
                200,
                {"data": [_media_item("p0", now - timedelta(hours=1))], "paging": {}},
                url=url,
            )
        if url.endswith("/ig-1/collaborative_media"):
            return _json_response(200, {"data": [], "paging": {}}, url=url)
        if url.endswith("/p0/insights"):
            return _json_response(200, _insights_payload(), url=url)
        raise AssertionError(f"URL inesperada: {url} ({metric})")

    svc = InstagramInsightsService("tok-1", "ig-1", "instagram")
    with (
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        full_sync_account(svc, db, "u1", 1)

    assert db.store["instagram_accounts"][0]["token_invalid"] is False
    assert "ig-1" not in _PAUSED_UNTIL
    assert len(db.store["posts"]) == 1
    assert db.store["posts"][0]["instagram_post_id"] == "p0"
    assert len(db.store["post_performance"]) == 1
