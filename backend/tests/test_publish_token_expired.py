"""Tests de caracterización para publish_post_job cuando el token caduca en media_publish (código 190)."""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from services.publisher.instagram_publisher import InstagramPublishError
from services.scheduler.post_scheduler import publish_post_job
from tests.fake_supabase import FakeSupabase
from utils.encryption import encrypt_token

POST_ID = 701
USER_ID = "user-token-exp"
ACCOUNT_ID = 21
IG_USER_ID = "17841400000000001"
CONTAINER_ID = "container-190-test"


def _json_response(status_code: int, payload: dict) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = json.dumps(payload).encode("utf-8")
    resp.headers["Content-Type"] = "application/json"
    resp.url = f"https://graph.instagram.com/v26.0/{IG_USER_ID}"
    return resp


def _make_db(retry_count: int = 0, max_retries: int = 3) -> FakeSupabase:
    return FakeSupabase({
        "posts": [
            {
                "id": POST_ID,
                "user_id": USER_ID,
                "status": "scheduled",
                "content": "Post con token caducado",
                "media_url": "https://cdn.example.com/photo.jpg",
                "post_type": "post",
                "instagram_account_id": ACCOUNT_ID,
                "instagram_post_id": None,
                "publication_date": None,
            }
        ],
        "instagram_accounts": [
            {
                "id": ACCOUNT_ID,
                "user_id": USER_ID,
                "is_active": True,
                "telegram_chat_id": "tg-chat-1",
                "drive_folder_id": None,
                "long_lived_access_token": encrypt_token("expired-ig-access-token"),
                "instagram_business_account_id": IG_USER_ID,
                "login_type": "instagram",
            }
        ],
        "scheduled_jobs": [
            {
                "id": 1,
                "post_id": POST_ID,
                "status": "pending",
                "retry_count": retry_count,
                "max_retries": max_retries,
                "error_message": None,
            }
        ],
        "content_proposals": [],
    })


def _patch_graph_api_190_on_publish():
    """Parchea requests para crear el contenedor y devolver error 190 en media_publish."""
    counters = {"media_publish": 0}
    expired_payload = {
        "error": {
            "code": 190,
            "type": "OAuthException",
            "message": "Error validating access token: Session has expired",
        }
    }

    def fake_head(url, **_kwargs):
        resp = requests.Response()
        resp.status_code = 200
        resp.headers["Content-Type"] = "image/jpeg"
        resp.url = url
        return resp

    def fake_get(url, params=None, **_kwargs):
        params = params or {}
        if url.endswith("/content_publishing_limit"):
            return _json_response(200, {"data": [{"quota_usage": 0, "config": {"quota_total": 100}}]})
        if url.endswith(f"/{CONTAINER_ID}"):
            if "status" in (params.get("fields") or "").split(","):
                return _json_response(200, {"status_code": "FINISHED"})
            return _json_response(400, expired_payload)
        raise AssertionError(f"GET inesperado a Graph API: {url}")

    def fake_post(url, **_kwargs):
        if url.endswith(f"/{IG_USER_ID}/media"):
            return _json_response(200, {"id": CONTAINER_ID})
        if url.endswith(f"/{IG_USER_ID}/media_publish"):
            counters["media_publish"] += 1
            return _json_response(400, expired_payload)
        raise AssertionError(f"POST inesperado a Graph API: {url}")

    return counters, fake_head, fake_get, fake_post


def test_expired_token_on_media_publish_does_not_publish_and_schedules_retry():
    db = _make_db(retry_count=0, max_retries=3)
    counters, fake_head, fake_get, fake_post = _patch_graph_api_190_on_publish()

    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
         patch("services.publisher.instagram_publisher.get_supabase_admin_client", return_value=db), \
         patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler), \
         patch("services.telegram_service.TelegramService", return_value=mock_telegram), \
         patch("requests.head", side_effect=fake_head), \
         patch("requests.get", side_effect=fake_get), \
         patch("requests.post", side_effect=fake_post):
        with pytest.raises(InstagramPublishError):
            publish_post_job(POST_ID)

    post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
    job = next(j for j in db.store["scheduled_jobs"] if j["post_id"] == POST_ID)

    assert post["status"] != "published"
    assert post.get("instagram_post_id") is None
    assert post.get("instagram_media_id") is None
    assert job["status"] == "retrying"
    assert "reconecta la cuenta" in (job.get("error_message") or "")
    assert counters["media_publish"] == 1
    mock_scheduler.scheduler.add_job.assert_called_once()


def test_expired_token_with_exhausted_retries_marks_job_and_post_failed():
    db = _make_db(retry_count=3, max_retries=3)
    counters, fake_head, fake_get, fake_post = _patch_graph_api_190_on_publish()

    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
         patch("services.publisher.instagram_publisher.get_supabase_admin_client", return_value=db), \
         patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler), \
         patch("services.telegram_service.TelegramService", return_value=mock_telegram), \
         patch("requests.head", side_effect=fake_head), \
         patch("requests.get", side_effect=fake_get), \
         patch("requests.post", side_effect=fake_post):
        with pytest.raises(InstagramPublishError):
            publish_post_job(POST_ID)

    post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
    job = next(j for j in db.store["scheduled_jobs"] if j["post_id"] == POST_ID)

    assert job["status"] == "failed"
    assert post["status"] == "failed"
    assert post.get("instagram_post_id") is None
    assert post.get("instagram_media_id") is None
    assert "reconecta la cuenta" in (job.get("error_message") or "")
    assert counters["media_publish"] == 1
    mock_scheduler.scheduler.add_job.assert_not_called()
