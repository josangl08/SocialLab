"""
Tests adversariales de pausa al leer la media (`specs/instagram-api-budget/spec.md`,
«Instagram frena la cuenta») cubriendo la desviación AD-2/AD-4 ya implementada.
"""

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import patch

import requests

import main
from services.instagram_insights import _PAUSED_UNTIL
from tests.fake_supabase import FakeSupabase


def _json_response(
    status_code: int,
    payload: dict,
    url: str = "https://graph.instagram.com/v26.0/ig-1/media",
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


def _accounts_db() -> FakeSupabase:
    return FakeSupabase(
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


def test_throttling_80002_on_media_page_pauses_account_and_syncs_second():
    now = datetime.now(timezone.utc)
    db = _accounts_db()
    acc1_calls: list[str] = []

    def fake_get(url, params=None, **_kwargs):
        if "ig-1/" in url:
            acc1_calls.append(url)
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
        if "ig-2/media" in url:
            return _json_response(
                200,
                {"data": [_media_item("a2-p1", now - timedelta(hours=2))], "paging": {}},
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
    assert accounts[1]["last_sync_at"] is None
    assert accounts[1]["token_invalid"] is False
    assert len(acc1_calls) == 1
    assert "ig-1" in _PAUSED_UNTIL

    assert accounts[2]["last_sync_at"] is not None
    assert accounts[2]["token_invalid"] is False
    assert any(p["instagram_post_id"] == "a2-p1" for p in db.store["posts"])


def test_pre_paused_account_makes_zero_gets_and_syncs_second():
    now = datetime.now(timezone.utc)
    db = _accounts_db()
    _PAUSED_UNTIL["ig-1"] = now + timedelta(minutes=30)
    acc1_calls: list[str] = []

    def fake_get(url, params=None, **_kwargs):
        if "ig-1/" in url:
            acc1_calls.append(url)
            raise AssertionError(f"La cuenta pausada ig-1 no debe llamar a Instagram: {url}")
        if "ig-2/media" in url:
            return _json_response(
                200,
                {"data": [_media_item("a2-p1", now - timedelta(hours=2))], "paging": {}},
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
    assert acc1_calls == []
    assert accounts[1]["last_sync_at"] is None
    assert accounts[1]["token_invalid"] is False

    assert accounts[2]["last_sync_at"] is not None
    assert accounts[2]["token_invalid"] is False
    assert any(p["instagram_post_id"] == "a2-p1" for p in db.store["posts"])
