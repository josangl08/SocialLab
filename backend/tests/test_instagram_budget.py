"""
Tests adversariales desde `specs/instagram-api-budget/spec.md` (AD-1 a AD-4).

Cubren:
- Presupuesto horario exacto (paginación cortada a los 90 días, sin colaboraciones,
  solo contadores para posts de 7-90 días frescos)
- Pendiente diario (>23 h o sin fila en post_performance) y re-ejecución inmediata
- Sync completo (full_history=True): todas las páginas, colaboraciones y >90 días
- Tope INSIGHTS_CALL_BUDGET (prioridad a los más recientes, variante fallback reel)
- Freno por cabecera X-Business-Use-Case-Usage >= 80 % y por errores de throttling
- Comportamiento sin cabecera de uso
- Error 190 en página de media, en tercer insight y en sync de Stories
- Selección de full_history=True solo a las 04:00 en app_timezone()
"""

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import MagicMock, patch

import pytest
import requests

import main
from services.instagram_insights import InstagramInsightsService
from tests.fake_supabase import FakeSupabase, _Query


class _BatchUpsertQuery(_Query):
    """Extiende FakeSupabase para soportar upsert por lotes (list[dict]), como supabase-py."""

    def execute(self):
        if self.op == "upsert" and isinstance(self.payload, list):
            rows = self.store.setdefault(self.table, [])
            keys = [k.strip() for k in self.on_conflict.split(",") if k.strip()]
            saved = []
            for item in self.payload:
                matched_row = next(
                    (r for r in rows if keys and all(r.get(k) == item.get(k) for k in keys)),
                    None,
                )
                if matched_row is not None:
                    matched_row.update(item)
                    saved.append(dict(matched_row))
                else:
                    new = {"id": len(rows) + 1, **item}
                    rows.append(new)
                    saved.append(dict(new))
            return MagicMock(data=saved)
        return super().execute()


class _BatchUpsertDB(FakeSupabase):
    def table(self, name: str) -> _BatchUpsertQuery:
        return _BatchUpsertQuery(self.store, name)


def _json_response(
    status_code: int,
    payload: dict,
    headers: dict | None = None,
    url: str = "https://graph.instagram.com/v26.0/ig-acc-1",
) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = json.dumps(payload).encode("utf-8")
    resp.headers["Content-Type"] = "application/json"
    if headers:
        for k, v in headers.items():
            resp.headers[k] = v
    resp.url = url
    return resp


def _insights_payload(reach: int = 250, saved: int = 12, shares: int = 5, views: int = 400) -> dict:
    return {
        "data": [
            {"name": "reach", "values": [{"value": reach}]},
            {"name": "saved", "values": [{"value": saved}]},
            {"name": "shares", "values": [{"value": shares}]},
            {"name": "total_interactions", "values": [{"value": reach // 2}]},
            {"name": "views", "values": [{"value": views}]},
        ]
    }


def _reel_payload() -> dict:
    return {
        "data": [
            {"name": "ig_reels_avg_watch_time", "values": [{"value": 4500}]},
            {"name": "ig_reels_video_view_total_time", "values": [{"value": 90000}]},
            {"name": "reels_skip_rate", "values": [{"value": 28.5}]},
        ]
    }


def _media_item(
    ig_id: str,
    ts: datetime,
    media_type: str = "IMAGE",
    likes: int = 10,
    comments: int = 2,
) -> dict:
    return {
        "id": ig_id,
        "caption": f"Caption {ig_id}",
        "media_type": media_type,
        "media_url": f"https://cdn.example.com/{ig_id}.jpg",
        "thumbnail_url": None,
        "permalink": f"https://instagram.com/p/{ig_id}",
        "timestamp": ts.isoformat(),
        "like_count": likes,
        "comments_count": comments,
    }


def _build_budget_fixture(
    now: datetime,
    stale_mid_indices: set[int] | None = None,
    missing_perf_mid_indices: set[int] | None = None,
):
    """Construye 10 <7d (5 REELS, 5 IMAGE), 20 de 7-90d y 200 >90d en páginas de 100."""
    stale_mid_indices = stale_mid_indices or set()
    missing_perf_mid_indices = missing_perf_mid_indices or set()

    recent_items = []
    for i in range(10):
        mtype = "REELS" if i < 5 else "IMAGE"
        recent_items.append(
            _media_item(
                f"recent-{i}",
                now - timedelta(days=1, hours=i),
                media_type=mtype,
                likes=50 + i,
                comments=3 + i,
            )
        )

    mid_items = []
    posts_rows = []
    perf_rows = []
    two_hours_ago = (now - timedelta(hours=2)).isoformat()
    thirty_hours_ago = (now - timedelta(hours=30)).isoformat()

    for i in range(20):
        ig_id = f"mid-{i}"
        mid_items.append(
            _media_item(
                ig_id, now - timedelta(days=15 + i), media_type="IMAGE", likes=99, comments=12
            )
        )
        internal_id = 100 + i
        posts_rows.append(
            {
                "id": internal_id,
                "user_id": "user-1",
                "instagram_account_id": 1,
                "instagram_post_id": ig_id,
                "content": f"Caption {ig_id}",
                "media_url": f"https://cdn.example.com/{ig_id}.jpg",
                "post_type": "IMAGE",
                "publication_date": (now - timedelta(days=15 + i)).isoformat(),
                "status": "published",
                "is_collaboration": False,
            }
        )
        if i not in missing_perf_mid_indices:
            synced_at = thirty_hours_ago if i in stale_mid_indices else two_hours_ago
            perf_rows.append(
                {
                    "id": 1000 + i,
                    "post_id": internal_id,
                    "likes": 1,
                    "comments": 0,
                    "reach": 500,
                    "saves": 25,
                    "shares": 10,
                    "impressions": 700,
                    "last_synced_at": synced_at,
                }
            )

    old_items = [
        _media_item(
            f"old-{i}", now - timedelta(days=100 + i), media_type="IMAGE", likes=77, comments=8
        )
        for i in range(200)
    ]

    all_items = recent_items + mid_items + old_items  # 230 total, más nuevo primero
    pages = [all_items[0:100], all_items[100:200], all_items[200:230]]
    db = _BatchUpsertDB({"posts": posts_rows, "post_performance": perf_rows})
    return db, pages, two_hours_ago


def _make_media_get(
    pages: list[list[dict]], recorded_urls: list[str], collab_items: list[dict] | None = None
):
    def fake_get(url, params=None, **_kwargs):
        recorded_urls.append(url)
        if url.endswith("/collaborative_media"):
            return _json_response(200, {"data": collab_items or [], "paging": {}}, url=url)
        if "after=page2" in url:
            return _json_response(
                200,
                {
                    "data": pages[1],
                    "paging": {
                        "next": "https://graph.instagram.com/v26.0/ig-acc-1/media?after=page3"
                    },
                },
                url=url,
            )
        if "after=page3" in url:
            return _json_response(200, {"data": pages[2], "paging": {}}, url=url)
        if url.endswith("/media"):
            return _json_response(
                200,
                {
                    "data": pages[0],
                    "paging": {
                        "next": "https://graph.instagram.com/v26.0/ig-acc-1/media?after=page2"
                    },
                },
                url=url,
            )
        if url.endswith("/insights"):
            metric = (params or {}).get("metric", "")
            if "ig_reels_avg_watch_time" in metric:
                return _json_response(200, _reel_payload(), url=url)
            return _json_response(200, _insights_payload(), url=url)
        raise AssertionError(f"URL inesperada: {url}")

    return fake_get


# ---------------------------------------------------------------------------
# 1. Presupuesto horario exacto
# ---------------------------------------------------------------------------


def test_hourly_sync_exact_budget_and_counter_only_update():
    now = datetime.now(timezone.utc)
    db, pages, two_hours_ago = _build_budget_fixture(now)
    collab = [_media_item("collab-1", now - timedelta(days=3), media_type="IMAGE")]
    urls: list[str] = []

    svc = InstagramInsightsService("tok-1", "ig-acc-1", "instagram")
    with (
        patch(
            "services.instagram_insights.requests.get",
            side_effect=_make_media_get(pages, urls, collab),
        ),
        patch("services.instagram_insights.time.sleep"),
    ):
        svc.sync_posts_to_database(
            db_client=db, user_id="user-1", instagram_account_id_db=1, full_history=False
        )

    assert len(urls) == 16
    assert sum(1 for u in urls if "/media" in u and "/insights" not in u) == 1
    assert sum(1 for u in urls if u.endswith("/insights")) == 15
    assert not any("after=page2" in u or "after=page3" in u for u in urls)
    assert not any("/collaborative_media" in u for u in urls)

    perf_by_post = {r["post_id"]: r for r in db.store["post_performance"]}
    for i in range(20):
        row = perf_by_post[100 + i]
        assert row["likes"] == 99
        assert row["comments"] == 12
        assert row["reach"] == 500
        assert row["saves"] == 25
        assert row["last_synced_at"] == two_hours_ago


# ---------------------------------------------------------------------------
# 2. Pendiente diario (7-90d >23 h o sin fila)
# ---------------------------------------------------------------------------


def test_hourly_sync_refreshes_stale_and_missing_mid_age_posts():
    now = datetime.now(timezone.utc)
    stale_indices = {1, 5, 10}
    missing_indices = {17}
    db, pages, two_hours_ago = _build_budget_fixture(
        now,
        stale_mid_indices=stale_indices,
        missing_perf_mid_indices=missing_indices,
    )
    urls: list[str] = []

    svc = InstagramInsightsService("tok-1", "ig-acc-1", "instagram")
    with (
        patch("services.instagram_insights.requests.get", side_effect=_make_media_get(pages, urls)),
        patch("services.instagram_insights.time.sleep"),
    ):
        svc.sync_posts_to_database(
            db_client=db, user_id="user-1", instagram_account_id_db=1, full_history=False
        )

    insight_urls = [u for u in urls if u.endswith("/insights")]
    # 15 de <7d + 4 de 7-90d (3 stale + 1 sin fila)
    assert len(insight_urls) == 19
    for idx in stale_indices | missing_indices:
        assert any(f"mid-{idx}/insights" in u for u in insight_urls)

    perf_by_post = {r["post_id"]: r for r in db.store["post_performance"]}
    for idx in stale_indices | missing_indices:
        row = perf_by_post[100 + idx]
        assert row["reach"] == 250
        assert row["saves"] == 12
        assert row["last_synced_at"] > two_hours_ago

    for idx in set(range(20)) - (stale_indices | missing_indices):
        assert not any(f"mid-{idx}/insights" in u for u in insight_urls)
        assert perf_by_post[100 + idx]["last_synced_at"] == two_hours_ago


# ---------------------------------------------------------------------------
# 3. Re-ejecución inmediata
# ---------------------------------------------------------------------------


def test_hourly_sync_rerun_only_fetches_under_7_days():
    now = datetime.now(timezone.utc)
    db, pages, _ = _build_budget_fixture(
        now, stale_mid_indices={0, 1}, missing_perf_mid_indices={2}
    )

    urls_run1: list[str] = []
    with (
        patch(
            "services.instagram_insights.requests.get",
            side_effect=_make_media_get(pages, urls_run1),
        ),
        patch("services.instagram_insights.time.sleep"),
    ):
        InstagramInsightsService("tok-1", "ig-acc-1", "instagram").sync_posts_to_database(
            db_client=db, user_id="user-1", instagram_account_id_db=1, full_history=False
        )

    assert sum(1 for u in urls_run1 if u.endswith("/insights")) == 18

    urls_run2: list[str] = []
    with (
        patch(
            "services.instagram_insights.requests.get",
            side_effect=_make_media_get(pages, urls_run2),
        ),
        patch("services.instagram_insights.time.sleep"),
    ):
        InstagramInsightsService("tok-1", "ig-acc-1", "instagram").sync_posts_to_database(
            db_client=db, user_id="user-1", instagram_account_id_db=1, full_history=False
        )

    insight_urls_2 = [u for u in urls_run2 if u.endswith("/insights")]
    assert len(insight_urls_2) == 15
    assert not any("mid-" in u for u in insight_urls_2)


# ---------------------------------------------------------------------------
# 4. Sync completo (full_history=True)
# ---------------------------------------------------------------------------


def test_full_history_sync_fetches_all_pages_collabs_and_old_counters():
    now = datetime.now(timezone.utc)
    db, pages, _ = _build_budget_fixture(now)
    collab = [_media_item("collab-1", now - timedelta(days=40), media_type="IMAGE")]
    urls: list[str] = []

    svc = InstagramInsightsService("tok-1", "ig-acc-1", "instagram")
    with (
        patch(
            "services.instagram_insights.requests.get",
            side_effect=_make_media_get(pages, urls, collab),
        ),
        patch("services.instagram_insights.time.sleep"),
    ):
        svc.sync_posts_to_database(
            db_client=db, user_id="user-1", instagram_account_id_db=1, full_history=True
        )

    assert any(u.endswith("/media") for u in urls)
    assert any("after=page2" in u for u in urls)
    assert any("after=page3" in u for u in urls)
    assert any(u.endswith("/collaborative_media") for u in urls)

    assert any(
        p["instagram_post_id"] == "collab-1" and p.get("is_collaboration") is True
        for p in db.store["posts"]
    )

    posts_by_ig = {p["instagram_post_id"]: p["id"] for p in db.store["posts"]}
    perf_by_post = {r["post_id"]: r for r in db.store["post_performance"]}
    for i in range(200):
        pid = posts_by_ig[f"old-{i}"]
        assert perf_by_post[pid]["likes"] == 77
        assert perf_by_post[pid]["comments"] == 8
    assert not any("old-" in u and u.endswith("/insights") for u in urls)


# ---------------------------------------------------------------------------
# 5. Tope INSIGHTS_CALL_BUDGET
# ---------------------------------------------------------------------------


def test_insights_call_budget_caps_at_budget_and_prioritizes_newest():
    from services.instagram_insights import INSIGHTS_CALL_BUDGET

    now = datetime.now(timezone.utc)
    # 200 REELS de <7 días, del más nuevo (hace 1 h) al más antiguo (hace 200 h)
    reels = [
        _media_item(f"reel-{i:03d}", now - timedelta(hours=1 + i), media_type="REELS")
        for i in range(200)
    ]
    # Invertir el orden en la API para comprobar que el servicio ordena del más nuevo al más viejo
    api_items = list(reversed(reels))
    pages = [api_items[:100], api_items[100:200]]
    db = _BatchUpsertDB({"posts": [], "post_performance": []})
    urls: list[str] = []

    svc = InstagramInsightsService("tok-1", "ig-acc-1", "instagram")
    with (
        patch("services.instagram_insights.requests.get", side_effect=_make_media_get(pages, urls)),
        patch("services.instagram_insights.time.sleep"),
    ):
        svc.sync_posts_to_database(
            db_client=db, user_id="user-1", instagram_account_id_db=1, full_history=False
        )

    insight_calls = [u for u in urls if u.endswith("/insights")]
    assert 0 < len(insight_calls) <= INSIGHTS_CALL_BUDGET

    posts_by_id = {p["id"]: p for p in db.store["posts"]}
    processed_indices = sorted(
        int(posts_by_id[r["post_id"]]["instagram_post_id"].split("-")[1])
        for r in db.store["post_performance"]
    )
    assert len(processed_indices) > 0
    assert len(processed_indices) < 200
    # Deben haberse procesado estrictamente los más nuevos: 0, 1, ..., k-1
    assert processed_indices == list(range(len(processed_indices)))
    assert len(db.store["post_performance"]) == len(processed_indices)


def test_insights_call_budget_caps_with_reel_fallback():
    from services.instagram_insights import INSIGHTS_CALL_BUDGET

    now = datetime.now(timezone.utc)
    reels = [
        _media_item(f"reel-{i:03d}", now - timedelta(hours=1 + i), media_type="REELS")
        for i in range(200)
    ]
    pages = [reels[:100], reels[100:200]]
    db = _BatchUpsertDB({"posts": [], "post_performance": []})
    insight_urls: list[str] = []

    def fake_get(url, params=None, **_kwargs):
        if "after=page2" in url:
            return _json_response(200, {"data": pages[1], "paging": {}}, url=url)
        if url.endswith("/media"):
            return _json_response(
                200,
                {
                    "data": pages[0],
                    "paging": {
                        "next": "https://graph.instagram.com/v26.0/ig-acc-1/media?after=page2"
                    },
                },
                url=url,
            )
        if url.endswith("/insights"):
            insight_urls.append(url)
            metric = (params or {}).get("metric", "")
            if "reels_skip_rate" in metric:
                return _json_response(
                    400, {"error": {"code": 100, "message": "Metric in development"}}, url=url
                )
            if "ig_reels_avg_watch_time" in metric:
                return _json_response(
                    200,
                    {"data": [{"name": "ig_reels_avg_watch_time", "values": [{"value": 3200}]}]},
                    url=url,
                )
            return _json_response(200, _insights_payload(), url=url)
        raise AssertionError(f"URL inesperada: {url}")

    svc = InstagramInsightsService("tok-1", "ig-acc-1", "instagram")
    with (
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        svc.sync_posts_to_database(
            db_client=db, user_id="user-1", instagram_account_id_db=1, full_history=False
        )

    assert 0 < len(insight_urls) <= INSIGHTS_CALL_BUDGET
    assert len(insight_urls) % 3 == 0
    assert len(db.store["post_performance"]) == len(insight_urls) // 3


# ---------------------------------------------------------------------------
# 6. Cabecera X-Business-Use-Case-Usage >= 80 %
# ---------------------------------------------------------------------------


def test_buc_header_high_usage_pauses_account_across_syncs_until_expiry():
    t0 = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    clock = [t0]

    class _ClockDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0] if tz else clock[0].replace(tzinfo=None)

    posts = [
        _media_item(f"p-{i}", t0 - timedelta(hours=1 + i), media_type="IMAGE") for i in range(6)
    ]
    db = _BatchUpsertDB({"posts": [], "post_performance": []})
    calls: list[str] = []
    insight_count = 0

    buc_high = json.dumps(
        {
            "biz-1": [
                {
                    "type": "instagram",
                    "call_count": 85,
                    "total_cputime": 10,
                    "total_time": 10,
                    "estimated_time_to_regain_access": 0,
                }
            ]
        }
    )

    def fake_get(url, params=None, **_kwargs):
        nonlocal insight_count
        calls.append(url)
        if url.endswith("/media"):
            return _json_response(200, {"data": posts, "paging": {}}, url=url)
        if url.endswith("/insights"):
            insight_count += 1
            headers = {"X-Business-Use-Case-Usage": buc_high} if insight_count == 3 else None
            return _json_response(200, _insights_payload(), headers=headers, url=url)
        if url.endswith("/stories"):
            return _json_response(200, {"data": []}, url=url)
        raise AssertionError(f"URL inesperada: {url}")

    account = {
        "id": 1,
        "user_id": "user-1",
        "instagram_business_account_id": "ig-acc-1",
        "login_type": "instagram",
    }

    with (
        patch("services.instagram_insights.datetime", _ClockDatetime),
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        InstagramInsightsService("tok-1", "ig-acc-1", "instagram").sync_posts_to_database(
            db_client=db, user_id="user-1", instagram_account_id_db=1, full_history=False
        )

        # 1 media + 3 insights = 4 GETs; no debe llamar a insights 4, 5 ni 6
        assert len(calls) == 4
        assert len(db.store["post_performance"]) == 3

        # Story sync posterior sobre la misma cuenta dentro de la pausa: 0 GETs
        calls.clear()
        InstagramInsightsService("tok-1", "ig-acc-1", "instagram").sync_story_insights(account, db)
        assert calls == []

        # Al avanzar 61 minutos (pausa por defecto 60 min al venir estimated_time=0), vuelve a llamar
        clock[0] = t0 + timedelta(minutes=61)
        InstagramInsightsService("tok-1", "ig-acc-1", "instagram").sync_story_insights(account, db)
        assert len(calls) == 1


# ---------------------------------------------------------------------------
# 7. Errores de throttling (80002 y 4)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("throttle_code", [80002, 4])
def test_throttle_error_code_pauses_account_without_failing_job(throttle_code: int):
    t0 = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    clock = [t0]

    class _ClockDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0] if tz else clock[0].replace(tzinfo=None)

    posts_acc1 = [
        _media_item(f"a1-{i}", t0 - timedelta(hours=1 + i), media_type="IMAGE") for i in range(4)
    ]
    posts_acc2 = [_media_item("a2-0", t0 - timedelta(hours=1), media_type="IMAGE")]

    db = _BatchUpsertDB(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "u1",
                    "long_lived_access_token": "tok-1",
                    "instagram_business_account_id": "ig-1",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
                {
                    "id": 2,
                    "user_id": "u2",
                    "long_lived_access_token": "tok-2",
                    "instagram_business_account_id": "ig-2",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
            ],
            "posts": [],
            "post_performance": [],
        }
    )

    calls_acc1: list[str] = []
    calls_acc2: list[str] = []
    acc1_insights = 0

    def fake_get(url, params=None, **_kwargs):
        nonlocal acc1_insights
        if "ig-1/media" in url:
            calls_acc1.append(url)
            return _json_response(200, {"data": posts_acc1, "paging": {}}, url=url)
        if "a1-" in url and url.endswith("/insights"):
            calls_acc1.append(url)
            acc1_insights += 1
            if acc1_insights == 2:
                return _json_response(
                    400,
                    {
                        "error": {
                            "code": throttle_code,
                            "message": "Application request limit reached",
                        }
                    },
                    url=url,
                )
            return _json_response(200, _insights_payload(), url=url)
        if "ig-1/stories" in url:
            calls_acc1.append(url)
            return _json_response(200, {"data": []}, url=url)
        if "ig-2/media" in url:
            calls_acc2.append(url)
            return _json_response(200, {"data": posts_acc2, "paging": {}}, url=url)
        if "ig-2/collaborative_media" in url:
            calls_acc2.append(url)
            return _json_response(200, {"data": [], "paging": {}}, url=url)
        if "a2-0/insights" in url:
            calls_acc2.append(url)
            return _json_response(200, _insights_payload(), url=url)
        raise AssertionError(f"URL inesperada: {url}")

    with (
        patch("services.instagram_insights.datetime", _ClockDatetime),
        patch.object(main, "admin_supabase", db),
        patch.object(main, "decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        # No debe lanzar; la cuenta 1 se pausa en su segundo insight y la cuenta 2 sí se sincroniza
        main.sync_all_accounts_metrics()

        assert len(calls_acc1) == 3  # 1 media + 1 ok + 1 throttle
        assert any(p["instagram_post_id"] == "a1-0" for p in db.store["posts"])
        assert len(db.store["post_performance"]) >= 2  # a1-0 + a2-0
        assert any(p["instagram_post_id"] == "a2-0" for p in db.store["posts"])
        assert len(calls_acc2) >= 2

        # Story sync posterior sobre cuenta 1: 0 GETs mientras dure la pausa
        calls_acc1.clear()
        InstagramInsightsService("tok-1", "ig-1", "instagram").sync_story_insights(
            db.store["instagram_accounts"][0], db
        )
        assert calls_acc1 == []

        # Al vencer la pausa (61 min), vuelve a llamar
        clock[0] = t0 + timedelta(minutes=61)
        InstagramInsightsService("tok-1", "ig-1", "instagram").sync_story_insights(
            db.store["instagram_accounts"][0], db
        )
        assert len(calls_acc1) == 1


# ---------------------------------------------------------------------------
# 8. Sin cabecera de uso
# ---------------------------------------------------------------------------


def test_no_usage_header_sync_completes_normally():
    now = datetime.now(timezone.utc)
    posts = [
        _media_item(f"nohdr-{i}", now - timedelta(days=1, hours=i), media_type="IMAGE")
        for i in range(3)
    ]
    db = _BatchUpsertDB({"posts": [], "post_performance": []})

    def fake_get(url, params=None, **_kwargs):
        if url.endswith("/media"):
            return _json_response(200, {"data": posts, "paging": {}}, url=url)
        if url.endswith("/collaborative_media"):
            return _json_response(200, {"data": [], "paging": {}}, url=url)
        if url.endswith("/insights"):
            return _json_response(200, _insights_payload(), url=url)
        raise AssertionError(f"URL inesperada: {url}")

    svc = InstagramInsightsService("tok-1", "ig-acc-1", "instagram")
    with (
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        svc.sync_posts_to_database(db_client=db, user_id="user-1", instagram_account_id_db=1)

    assert len(db.store["posts"]) == 3
    assert len(db.store["post_performance"]) == 3


# ---------------------------------------------------------------------------
# 9. Error 190 en el sync (media, tercer insight y stories)
# ---------------------------------------------------------------------------


def test_error_190_on_media_page_marks_token_invalid_and_continues_other_account():
    now = datetime.now(timezone.utc)
    db = _BatchUpsertDB(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "u1",
                    "long_lived_access_token": "tok-1",
                    "instagram_business_account_id": "ig-1",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
                {
                    "id": 2,
                    "user_id": "u2",
                    "long_lived_access_token": "tok-2",
                    "instagram_business_account_id": "ig-2",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
            ],
            "posts": [],
            "post_performance": [],
        }
    )
    acc1_calls: list[str] = []

    def fake_get(url, params=None, **_kwargs):
        if "ig-1/" in url:
            acc1_calls.append(url)
            return _json_response(
                400,
                {"error": {"code": 190, "type": "OAuthException", "message": "Invalid token"}},
                url=url,
            )
        if "ig-2/media" in url:
            return _json_response(
                200,
                {"data": [_media_item("a2-p1", now - timedelta(days=1))], "paging": {}},
                url=url,
            )
        if "ig-2/collaborative_media" in url:
            return _json_response(200, {"data": [], "paging": {}}, url=url)
        if "a2-p1/insights" in url:
            return _json_response(200, _insights_payload(), url=url)
        raise AssertionError(f"URL inesperada: {url}")

    with (
        patch.object(main, "admin_supabase", db),
        patch.object(main, "decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        main.sync_all_accounts_metrics()

        accounts = {a["id"]: a for a in db.store["instagram_accounts"]}
        assert accounts[1]["token_invalid"] is True
        assert accounts[1]["last_sync_at"] is None
        assert accounts[2]["token_invalid"] is False
        assert accounts[2]["last_sync_at"] is not None
        assert len(acc1_calls) == 1

        # Siguiente sync omite la cuenta 1
        acc1_calls.clear()
        main.sync_all_accounts_metrics()
        assert acc1_calls == []


def test_error_190_on_third_insight_saves_partial_and_marks_token_invalid():
    now = datetime.now(timezone.utc)
    posts_acc1 = [
        _media_item(f"a1-p{i}", now - timedelta(hours=1 + i), media_type="IMAGE") for i in range(5)
    ]
    posts_acc2 = [_media_item("a2-p0", now - timedelta(hours=1), media_type="IMAGE")]

    db = _BatchUpsertDB(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "u1",
                    "long_lived_access_token": "tok-1",
                    "instagram_business_account_id": "ig-1",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
                {
                    "id": 2,
                    "user_id": "u2",
                    "long_lived_access_token": "tok-2",
                    "instagram_business_account_id": "ig-2",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
            ],
            "posts": [],
            "post_performance": [],
        }
    )
    acc1_calls: list[str] = []
    acc1_insight_n = 0

    def fake_get(url, params=None, **_kwargs):
        nonlocal acc1_insight_n
        if "ig-1/media" in url:
            acc1_calls.append(url)
            return _json_response(200, {"data": posts_acc1, "paging": {}}, url=url)
        if "ig-1/collaborative_media" in url:
            acc1_calls.append(url)
            return _json_response(200, {"data": [], "paging": {}}, url=url)
        if "a1-p" in url and url.endswith("/insights"):
            acc1_calls.append(url)
            acc1_insight_n += 1
            if acc1_insight_n == 3:
                return _json_response(
                    400, {"error": {"code": 190, "message": "Session expired"}}, url=url
                )
            return _json_response(200, _insights_payload(), url=url)
        if "ig-2/media" in url:
            return _json_response(200, {"data": posts_acc2, "paging": {}}, url=url)
        if "ig-2/collaborative_media" in url:
            return _json_response(200, {"data": [], "paging": {}}, url=url)
        if "a2-p0/insights" in url:
            return _json_response(200, _insights_payload(), url=url)
        raise AssertionError(f"URL inesperada: {url}")

    with (
        patch.object(main, "admin_supabase", db),
        patch.object(main, "decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        main.sync_all_accounts_metrics()

    accounts = {a["id"]: a for a in db.store["instagram_accounts"]}
    assert accounts[1]["token_invalid"] is True
    assert accounts[2]["last_sync_at"] is not None

    # No se pide el 4.º ni 5.º insight de la cuenta 1
    assert not any("a1-p3" in u or "a1-p4" in u for u in acc1_calls)

    # Los dos primeros posts de la cuenta 1 sí tienen su fila guardada en post_performance
    posts_by_ig = {p["instagram_post_id"]: p["id"] for p in db.store["posts"]}
    perf_post_ids = {r["post_id"] for r in db.store["post_performance"]}
    assert posts_by_ig["a1-p0"] in perf_post_ids
    assert posts_by_ig["a1-p1"] in perf_post_ids
    assert posts_by_ig["a2-p0"] in perf_post_ids


def test_error_190_on_story_sync_marks_token_invalid():
    now = datetime.now(timezone.utc)
    db = _BatchUpsertDB(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "u1",
                    "long_lived_access_token": "tok-1",
                    "instagram_business_account_id": "ig-1",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                },
                {
                    "id": 2,
                    "user_id": "u2",
                    "long_lived_access_token": "tok-2",
                    "instagram_business_account_id": "ig-2",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                },
            ],
            "posts": [],
            "post_performance": [],
        }
    )
    acc1_calls: list[str] = []

    def fake_get(url, params=None, **_kwargs):
        if "ig-1/stories" in url:
            acc1_calls.append(url)
            return _json_response(
                200,
                {"data": [{"id": "st-1", "media_type": "IMAGE", "timestamp": now.isoformat()}]},
                url=url,
            )
        if "st-1/insights" in url:
            acc1_calls.append(url)
            return _json_response(
                400, {"error": {"code": 190, "message": "Invalid OAuth token"}}, url=url
            )
        if "ig-2/stories" in url:
            return _json_response(
                200,
                {"data": [{"id": "st-2", "media_type": "IMAGE", "timestamp": now.isoformat()}]},
                url=url,
            )
        if "st-2/insights" in url:
            if (params or {}).get("metric") == "navigation":
                return _json_response(200, {"data": []}, url=url)
            return _json_response(
                200, {"data": [{"name": "views", "values": [{"value": 50}]}]}, url=url
            )
        raise AssertionError(f"URL inesperada: {url}")

    with (
        patch.object(main, "admin_supabase", db),
        patch.object(main, "decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch.object(InstagramInsightsService, "store_story_thumbnail", return_value=None),
    ):
        main.sync_all_accounts_story_insights()

        accounts = {a["id"]: a for a in db.store["instagram_accounts"]}
        assert accounts[1]["token_invalid"] is True
        assert accounts[2]["token_invalid"] is False
        assert any(p["instagram_post_id"] == "st-2" for p in db.store["posts"])

        acc1_calls.clear()
        main.sync_all_accounts_story_insights()
        assert acc1_calls == []


# ---------------------------------------------------------------------------
# 10. Hora del sync completo (04:00 en app_timezone())
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "utc_instant,expected_full_history",
    [
        # 20:00 UTC = 04:00 Asia/Kuching (+08:00) -> full_history=True
        (datetime(2026, 12, 13, 20, 0, tzinfo=timezone.utc), True),
        # 04:00 UTC = 12:00 Asia/Kuching (+08:00) -> full_history=False (no usa UTC)
        (datetime(2026, 12, 13, 4, 0, tzinfo=timezone.utc), False),
        # 19:00 UTC = 03:00 Asia/Kuching (+08:00) -> full_history=False
        (datetime(2026, 12, 13, 19, 0, tzinfo=timezone.utc), False),
    ],
)
def test_sync_all_accounts_metrics_full_history_only_at_hour_4(
    monkeypatch, utc_instant: datetime, expected_full_history: bool
):
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kuching")

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return utc_instant.replace(tzinfo=None)
            return utc_instant.astimezone(tz)

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "u1",
                    "long_lived_access_token": "tok-1",
                    "instagram_business_account_id": "ig-1",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                }
            ]
        }
    )
    recorded_kwargs: list[dict] = []

    class _FakeInsights:
        def __init__(self, access_token, instagram_account_id, login_type):
            pass

        def sync_posts_to_database(self, **kwargs):
            recorded_kwargs.append(kwargs)

    with (
        patch("main.admin_supabase", db),
        patch("main.decrypt_token", side_effect=lambda t: t),
        patch("main.datetime", _FixedDatetime, create=True),
        patch("utils.timezones.datetime", _FixedDatetime),
        patch("services.instagram_insights.InstagramInsightsService", _FakeInsights),
    ):
        main.sync_all_accounts_metrics()

    assert len(recorded_kwargs) == 1
    assert recorded_kwargs[0]["full_history"] is expected_full_history
