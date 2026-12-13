"""
Tests adversariales desde `specs/instagram-publish/spec.md` («Token rechazado en la publicación programada», AD-5):
error 190 en media_publish en el primer intento falla sin reintentos ni sonda, marca la cuenta
`token_invalid=True` y envía el aviso `'token_invalid'` por Telegram.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import requests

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
    return FakeSupabase(
        {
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
                    "token_invalid": False,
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
        }
    )


def _patch_graph_api_190_on_publish():
    """Parchea requests para crear el contenedor y devolver error 190 en media_publish."""
    counters = {"media_publish": 0, "probe": 0}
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
            return _json_response(
                200, {"data": [{"quota_usage": 0, "config": {"quota_total": 100}}]}
            )
        if url.endswith(f"/{CONTAINER_ID}"):
            fields = (params.get("fields") or "").split(",")
            if "status" in fields:
                return _json_response(200, {"status_code": "FINISHED"})
            if params.get("fields") == "status_code":
                counters["probe"] += 1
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


def test_190_on_media_publish_fails_first_attempt_without_retry_or_probe():
    db = _make_db(retry_count=0, max_retries=3)
    counters, fake_head, fake_get, fake_post = _patch_graph_api_190_on_publish()

    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.publisher.instagram_publisher.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        patch("requests.head", side_effect=fake_head),
        patch("requests.get", side_effect=fake_get),
        patch("requests.post", side_effect=fake_post),
    ):
        publish_post_job(POST_ID)

    post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
    job = next(j for j in db.store["scheduled_jobs"] if j["post_id"] == POST_ID)
    account = next(a for a in db.store["instagram_accounts"] if a["id"] == ACCOUNT_ID)

    assert post["status"] == "failed"
    assert post.get("instagram_post_id") is None
    assert job["status"] == "failed"
    assert (job.get("error_message") or "").startswith("TOKEN_INVALID")
    assert account["token_invalid"] is True
    assert counters["media_publish"] == 1
    assert counters["probe"] == 0
    mock_scheduler.scheduler.add_job.assert_not_called()
    mock_telegram.send_status_notification.assert_awaited_once()
    assert mock_telegram.send_status_notification.await_args.args[:3] == (
        "tg-chat-1",
        POST_ID,
        "token_invalid",
    )
