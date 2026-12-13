"""
Tests adversariales desde `specs/instagram-publish/spec.md` («Token rechazado en la publicación programada», AD-5):
- Error 190 al crear el contenedor -> fallo inmediato sin llamar a media_publish
- Error 190 en _wait_for_container -> fallo en el primer sondeo sin agotar intentos
- Cuenta ya con token_invalid=True -> 0 llamadas a Instagram ni Drive, post y job failed con aviso
- Error 100 genérico -> sigue programando reintento (regresión)
- Re-ejecución sobre el post ya failed -> 0 llamadas a Instagram
- TelegramService.send_status_notification(..., 'token_invalid') -> pide reconectar ("Reconnect")
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from services.publisher.instagram_publisher import InstagramPublishError
from services.scheduler.post_scheduler import publish_post_job
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase
from utils.encryption import encrypt_token

POST_ID = 702
USER_ID = "user-token-inv"
ACCOUNT_ID = 22
IG_USER_ID = "17841400000000002"
CONTAINER_ID = "container-inv-test"


def _json_response(status_code: int, payload: dict) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = json.dumps(payload).encode("utf-8")
    resp.headers["Content-Type"] = "application/json"
    resp.url = f"https://graph.instagram.com/v26.0/{IG_USER_ID}"
    return resp


def _ok_head(url, **_kwargs) -> requests.Response:
    resp = requests.Response()
    resp.status_code = 200
    resp.headers["Content-Type"] = "image/jpeg"
    resp.url = url
    return resp


def _make_db(
    *,
    token_invalid: bool = False,
    media_url: str | None = "https://cdn.example.com/photo.jpg",
    drive_file_id: str | None = None,
) -> FakeSupabase:
    return FakeSupabase(
        {
            "posts": [
                {
                    "id": POST_ID,
                    "user_id": USER_ID,
                    "status": "scheduled",
                    "content": "Post programado",
                    "media_url": media_url,
                    "drive_file_id": drive_file_id,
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
                    "token_invalid": token_invalid,
                    "telegram_chat_id": "tg-chat-inv",
                    "drive_folder_id": None,
                    "long_lived_access_token": encrypt_token("ig-access-token"),
                    "instagram_business_account_id": IG_USER_ID,
                    "login_type": "instagram",
                }
            ],
            "scheduled_jobs": [
                {
                    "id": 1,
                    "post_id": POST_ID,
                    "status": "pending",
                    "retry_count": 0,
                    "max_retries": 3,
                    "error_message": None,
                }
            ],
            "content_proposals": [],
        }
    )


_PAYLOAD_190 = {
    "error": {
        "code": 190,
        "type": "OAuthException",
        "message": "Error validating access token: Session has expired",
    }
}


def test_190_on_create_container_fails_immediately_without_media_publish():
    db = _make_db()
    media_publish_calls = 0

    def fake_get(url, **_kwargs):
        if url.endswith("/content_publishing_limit"):
            return _json_response(
                200, {"data": [{"quota_usage": 0, "config": {"quota_total": 100}}]}
            )
        raise AssertionError(f"GET inesperado: {url}")

    def fake_post(url, **_kwargs):
        nonlocal media_publish_calls
        if url.endswith(f"/{IG_USER_ID}/media"):
            return _json_response(400, _PAYLOAD_190)
        if url.endswith(f"/{IG_USER_ID}/media_publish"):
            media_publish_calls += 1
            return _json_response(200, {"id": "unexpected"})
        raise AssertionError(f"POST inesperado: {url}")

    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.publisher.instagram_publisher.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        patch("requests.head", side_effect=_ok_head),
        patch("requests.get", side_effect=fake_get),
        patch("requests.post", side_effect=fake_post),
    ):
        publish_post_job(POST_ID)

    post = db.store["posts"][0]
    job = db.store["scheduled_jobs"][0]
    account = db.store["instagram_accounts"][0]

    assert media_publish_calls == 0
    assert post["status"] == "failed"
    assert job["status"] == "failed"
    assert (job.get("error_message") or "").startswith("TOKEN_INVALID")
    assert account["token_invalid"] is True
    mock_scheduler.scheduler.add_job.assert_not_called()
    mock_telegram.send_status_notification.assert_awaited_once()
    assert mock_telegram.send_status_notification.await_args.args[:3] == (
        "tg-chat-inv",
        POST_ID,
        "token_invalid",
    )


def test_190_on_wait_for_container_fails_on_first_poll():
    db = _make_db()
    status_checks = 0
    media_publish_calls = 0

    def fake_get(url, **_kwargs):
        nonlocal status_checks
        if url.endswith("/content_publishing_limit"):
            return _json_response(
                200, {"data": [{"quota_usage": 0, "config": {"quota_total": 100}}]}
            )
        if url.endswith(f"/{CONTAINER_ID}"):
            status_checks += 1
            return _json_response(400, _PAYLOAD_190)
        raise AssertionError(f"GET inesperado: {url}")

    def fake_post(url, **_kwargs):
        nonlocal media_publish_calls
        if url.endswith(f"/{IG_USER_ID}/media"):
            return _json_response(200, {"id": CONTAINER_ID})
        if url.endswith(f"/{IG_USER_ID}/media_publish"):
            media_publish_calls += 1
            return _json_response(200, {"id": "unexpected"})
        raise AssertionError(f"POST inesperado: {url}")

    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.publisher.instagram_publisher.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        patch("services.publisher.instagram_publisher.time.sleep"),
        patch("requests.head", side_effect=_ok_head),
        patch("requests.get", side_effect=fake_get),
        patch("requests.post", side_effect=fake_post),
    ):
        publish_post_job(POST_ID)

    post = db.store["posts"][0]
    job = db.store["scheduled_jobs"][0]
    account = db.store["instagram_accounts"][0]

    assert status_checks == 1
    assert media_publish_calls == 0
    assert post["status"] == "failed"
    assert job["status"] == "failed"
    assert (job.get("error_message") or "").startswith("TOKEN_INVALID")
    assert account["token_invalid"] is True
    mock_scheduler.scheduler.add_job.assert_not_called()
    mock_telegram.send_status_notification.assert_awaited_once()
    assert mock_telegram.send_status_notification.await_args.args[:3] == (
        "tg-chat-inv",
        POST_ID,
        "token_invalid",
    )


def test_already_token_invalid_account_skips_instagram_and_drive():
    db = _make_db(token_invalid=True, media_url=None, drive_file_id="drive-file-999")

    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.publisher.instagram_publisher.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        patch("services.post_media.materialize_drive_media") as mock_materialize,
        patch("requests.head") as mock_head,
        patch("requests.get") as mock_get,
        patch("requests.post") as mock_post,
    ):
        publish_post_job(POST_ID)

    post = db.store["posts"][0]
    job = db.store["scheduled_jobs"][0]

    mock_get.assert_not_called()
    mock_post.assert_not_called()
    mock_head.assert_not_called()
    mock_materialize.assert_not_called()
    assert post["status"] == "failed"
    assert job["status"] == "failed"
    assert (job.get("error_message") or "").startswith("TOKEN_INVALID")
    mock_scheduler.scheduler.add_job.assert_not_called()
    mock_telegram.send_status_notification.assert_awaited_once()
    assert mock_telegram.send_status_notification.await_args.args[:3] == (
        "tg-chat-inv",
        POST_ID,
        "token_invalid",
    )


def test_generic_error_100_still_schedules_retry():
    db = _make_db()
    payload_100 = {
        "error": {
            "code": 100,
            "type": "GraphMethodException",
            "message": "Unsupported post request",
        }
    }

    def fake_get(url, params=None, **_kwargs):
        params = params or {}
        if url.endswith("/content_publishing_limit"):
            return _json_response(
                200, {"data": [{"quota_usage": 0, "config": {"quota_total": 100}}]}
            )
        if url.endswith(f"/{CONTAINER_ID}"):
            if "status" in (params.get("fields") or "").split(","):
                return _json_response(200, {"status_code": "FINISHED"})
            return _json_response(400, payload_100)
        raise AssertionError(f"GET inesperado: {url}")

    def fake_post(url, **_kwargs):
        if url.endswith(f"/{IG_USER_ID}/media"):
            return _json_response(200, {"id": CONTAINER_ID})
        if url.endswith(f"/{IG_USER_ID}/media_publish"):
            return _json_response(400, payload_100)
        raise AssertionError(f"POST inesperado: {url}")

    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.publisher.instagram_publisher.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        patch("requests.head", side_effect=_ok_head),
        patch("requests.get", side_effect=fake_get),
        patch("requests.post", side_effect=fake_post),
    ):
        with pytest.raises(InstagramPublishError):
            publish_post_job(POST_ID)

    job = db.store["scheduled_jobs"][0]
    account = db.store["instagram_accounts"][0]

    assert job["status"] == "retrying"
    assert account["token_invalid"] is False
    mock_scheduler.scheduler.add_job.assert_called_once()


def test_rerunning_job_on_failed_post_does_not_call_instagram():
    db = _make_db()
    calls = {"get": 0, "post": 0}

    def fake_get(url, params=None, **_kwargs):
        calls["get"] += 1
        params = params or {}
        if url.endswith("/content_publishing_limit"):
            return _json_response(
                200, {"data": [{"quota_usage": 0, "config": {"quota_total": 100}}]}
            )
        if url.endswith(f"/{CONTAINER_ID}") and "status" in (params.get("fields") or "").split(","):
            return _json_response(200, {"status_code": "FINISHED"})
        raise AssertionError(f"GET inesperado: {url}")

    def fake_post(url, **_kwargs):
        calls["post"] += 1
        if url.endswith(f"/{IG_USER_ID}/media"):
            return _json_response(200, {"id": CONTAINER_ID})
        if url.endswith(f"/{IG_USER_ID}/media_publish"):
            return _json_response(400, _PAYLOAD_190)
        raise AssertionError(f"POST inesperado: {url}")

    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.publisher.instagram_publisher.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        patch("requests.head", side_effect=_ok_head),
        patch("requests.get", side_effect=fake_get),
        patch("requests.post", side_effect=fake_post),
    ):
        publish_post_job(POST_ID)
        assert db.store["posts"][0]["status"] == "failed"

        calls["get"] = 0
        calls["post"] = 0
        publish_post_job(POST_ID)

    assert calls == {"get": 0, "post": 0}
    assert db.store["posts"][0]["status"] == "failed"


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_telegram_token_invalid_notification_mentions_reconnect(mock_post):
    mock_sup = MagicMock()
    mock_sup.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[{"id": 1, "telegram_settings": None}])
    )
    with patch("services.telegram_service.get_supabase_admin_client", return_value=mock_sup):
        await TelegramService().send_status_notification("chat-1", POST_ID, "token_invalid")

    mock_post.assert_awaited_once()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert "Reconnect" in text
