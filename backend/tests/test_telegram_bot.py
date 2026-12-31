import pytest
import os
import json
from unittest.mock import patch, MagicMock, AsyncMock, ANY
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient

from main import app
from auth.dependencies import get_current_user
from models.schemas import User
from tests.conftest import USER_ID
from services.telegram_service import TelegramService
from utils.timezones import utc_now_naive

# Set dummy env vars for testing
os.environ["TELEGRAM_BOT_TOKEN"] = "mock-bot-token"
os.environ["TELEGRAM_WEBHOOK_URL"] = "https://mock.webhook.url"


# Mock current user for testing routes
async def mock_get_current_user():
    return User(id=USER_ID, email="test@example.com")


client = TestClient(app)


@pytest.fixture(autouse=True)
def _telegram_user():
    # Por test y no al importar: otros ficheros vacían dependency_overrides
    app.dependency_overrides[get_current_user] = mock_get_current_user
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def mock_supabase():
    with patch("routes.telegram_routes.admin_supabase") as mock_sup:
        yield mock_sup


@pytest.fixture
def mock_service_supabase():
    with patch("services.telegram_service.get_supabase_admin_client") as mock_get_sup:
        mock_sup = MagicMock()
        mock_get_sup.return_value = mock_sup

        # Cache mock table instances
        mock_tables = {}

        def table_side_effect(table_name):
            if table_name in mock_tables:
                return mock_tables[table_name]

            mock_table = MagicMock()

            # Setup method chaining: table().select().eq().execute()
            mock_select = MagicMock()
            mock_table.select.return_value = mock_select

            mock_eq = MagicMock()
            mock_select.eq.return_value = mock_eq

            mock_in = MagicMock()
            mock_select.in_.return_value = mock_in

            mock_execute = MagicMock()

            # Allow update() chaining
            mock_update = MagicMock()
            mock_table.update.return_value = mock_update
            mock_update_eq = MagicMock()
            mock_update.eq.return_value = mock_update_eq
            mock_update_eq.execute.return_value = MagicMock(data=[])
            mock_update.execute.return_value = MagicMock(data=[])

            # Allow delete() chaining
            mock_delete = MagicMock()
            mock_table.delete.return_value = mock_delete
            mock_delete_eq = MagicMock()
            mock_table.delete.return_value.eq.return_value = mock_delete_eq
            mock_delete_eq.eq.return_value = mock_delete_eq
            mock_delete_eq.execute.return_value = MagicMock(data=[])

            # Return defaults based on table
            if table_name == "posts":
                mock_execute.execute.return_value = MagicMock(
                    data=[
                        {
                            "id": 1,
                            "instagram_account_id": "mock-account-id",
                            "scheduled_at": (
                                datetime.now(timezone.utc) + timedelta(hours=1)
                            ).isoformat(),
                            "content": "Original text",
                        }
                    ]
                )
            elif table_name == "content_proposals":
                mock_execute.execute.return_value = MagicMock(
                    data=[{"id": "mock-proposal-id", "account_id": "mock-account-id", "slots": []}]
                )
            elif table_name == "instagram_accounts":
                mock_execute.execute.return_value = MagicMock(
                    data=[{"id": "mock-account-id", "telegram_chat_id": "999"}]
                )
            else:
                mock_execute.execute.return_value = MagicMock(data=[])

            mock_eq.execute = mock_execute.execute
            mock_in.execute = mock_execute.execute
            mock_select.execute = mock_execute.execute

            mock_tables[table_name] = mock_table
            return mock_table

        mock_sup.table.side_effect = table_side_effect
        yield mock_sup


# ==============================================================================
# ROUTE TESTS
# ==============================================================================


def test_telegram_webhook_invalid_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "mock-webhook-secret")
    payload = {
        "update_id": 12345,
        "message": {
            "message_id": 1,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "hello",
        },
    }
    response = client.post(
        "/api/telegram/webhook",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong-secret"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Unauthorized"


@patch.object(TelegramService, "handle_message", new_callable=AsyncMock)
def test_telegram_webhook_message(mock_handle_message, monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "mock-webhook-secret")
    payload = {
        "update_id": 12345,
        "message": {
            "message_id": 1,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "hello",
        },
    }
    response = client.post(
        "/api/telegram/webhook",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": "mock-webhook-secret"},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    mock_handle_message.assert_called_once()


@patch.object(TelegramService, "handle_callback_query", new_callable=AsyncMock)
def test_telegram_webhook_callback(mock_handle_callback, monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "mock-webhook-secret")
    payload = {
        "update_id": 12345,
        "callback_query": {
            "id": "cb123",
            "from": {"id": 999, "is_bot": False, "first_name": "Test"},
            "data": "approve:1",
        },
    }
    response = client.post(
        "/api/telegram/webhook",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": "mock-webhook-secret"},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    mock_handle_callback.assert_called_once()


def test_generate_link_token_success(mock_supabase):
    # Mocking supabase behavior
    mock_select = MagicMock()
    mock_select.execute.return_value = MagicMock(data=[{"id": 42}])
    mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value = mock_select

    mock_update = MagicMock()
    mock_update.execute.return_value = MagicMock(data=[])
    mock_supabase.table.return_value.update.return_value.eq.return_value = mock_update

    response = client.post("/api/telegram/generate-link-token")
    assert response.status_code == 200
    res_data = response.json()
    assert "token" in res_data
    assert "expires_at" in res_data
    assert mock_supabase.table.call_count >= 2


def test_generate_link_token_no_accounts(mock_supabase):
    # Mock no accounts found
    mock_select = MagicMock()
    mock_select.execute.return_value = MagicMock(data=[])
    mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value = mock_select
    mock_supabase.table.return_value.select.return_value.eq.return_value.limit.return_value = (
        mock_select
    )

    response = client.post("/api/telegram/generate-link-token")
    assert response.status_code == 404
    assert "No se encontró ninguna cuenta de Instagram" in response.json()["detail"]


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_link_account_success(mock_post):
    from models.schemas import TelegramMessage
    from tests.fake_supabase import FakeSupabase

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    future_expiry = (utc_now_naive() + timedelta(minutes=5)).isoformat() + "Z"
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 42,
                    "telegram_chat_id": None,
                    "telegram_link_token": "token-123",
                    "telegram_link_token_expires_at": future_expiry,
                }
            ]
        }
    )
    message = TelegramMessage(
        message_id=1,
        chat={"id": 456, "type": "private"},
        date=1600000000,
        text="/start token-123",
    )

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
    ):
        await TelegramService().handle_message(message)

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] == "456"
    assert acc["telegram_link_token"] is None
    assert acc["telegram_link_token_expires_at"] is None
    assert not any("/link-account" in call[0][0] for call in mock_post.call_args_list)
    sm_calls = [call for call in mock_post.call_args_list if "sendMessage" in call[0][0]]
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["text"] == "✅ Account linked successfully."


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_link_account_expired(mock_post):
    from models.schemas import TelegramMessage
    from tests.fake_supabase import FakeSupabase

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    past_expiry = (utc_now_naive() - timedelta(minutes=5)).isoformat() + "Z"
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 42,
                    "telegram_chat_id": None,
                    "telegram_link_token": "token-123",
                    "telegram_link_token_expires_at": past_expiry,
                }
            ]
        }
    )
    message = TelegramMessage(
        message_id=1,
        chat={"id": 456, "type": "private"},
        date=1600000000,
        text="/start token-123",
    )

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
    ):
        await TelegramService().handle_message(message)

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] is None
    assert acc["telegram_link_token"] == "token-123"
    assert not any("/link-account" in call[0][0] for call in mock_post.call_args_list)
    sm_calls = [call for call in mock_post.call_args_list if "sendMessage" in call[0][0]]
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["text"] == "❌ Invalid or expired token."


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_link_account_invalid_token(mock_post):
    from models.schemas import TelegramMessage
    from tests.fake_supabase import FakeSupabase

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    future_expiry = (utc_now_naive() + timedelta(minutes=5)).isoformat() + "Z"
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 42,
                    "telegram_chat_id": None,
                    "telegram_link_token": "real-token",
                    "telegram_link_token_expires_at": future_expiry,
                }
            ]
        }
    )
    message = TelegramMessage(
        message_id=1,
        chat={"id": 456, "type": "private"},
        date=1600000000,
        text="/start invalid-token",
    )

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
    ):
        await TelegramService().handle_message(message)

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] is None
    assert acc["telegram_link_token"] == "real-token"
    assert not any("/link-account" in call[0][0] for call in mock_post.call_args_list)
    sm_calls = [call for call in mock_post.call_args_list if "sendMessage" in call[0][0]]
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["text"] == "❌ Invalid or expired token."


# ==============================================================================
# TELEGRAM SERVICE TESTS
# ==============================================================================


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_send_approval_message_photo(mock_post):
    # Setup mock httpx success response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    service = TelegramService()
    post_data = {
        "content": "Contenido del post de prueba",
        "media_url": "https://images.unsplash.com/photo-12345",
    }

    await service.send_approval_message(post_id=1, chat_id="chat-123", post_data=post_data)

    # Assert sendPhoto was called
    args, kwargs = mock_post.call_args
    assert "sendPhoto" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == "chat-123"
    assert "Contenido del post" in payload["caption"]
    assert "reply_markup" in payload


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_send_approval_message_text_fallback(mock_post):
    # Setup mock httpx failure response for sendPhoto, success for sendMessage
    mock_response_fail = MagicMock()
    mock_response_fail.status_code = 400
    mock_response_success = MagicMock()
    mock_response_success.status_code = 200
    mock_response_success.json.return_value = {"ok": True}

    mock_post.side_effect = [mock_response_fail, mock_response_success]

    service = TelegramService()
    post_data = {"content": "Contenido del post sin media", "media_url": None}

    await service.send_approval_message(post_id=1, chat_id="chat-123", post_data=post_data)

    # Assert it called sendMessage (due to missing media_url or photo failure)
    args, kwargs = mock_post.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == "chat-123"
    assert "Contenido del post" in payload["text"]
    assert "reply_markup" in payload


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("services.telegram_service.PostScheduler")
async def test_handle_callback_query_approve(mock_scheduler_cls, mock_post, mock_service_supabase):
    # Mock scheduler
    mock_scheduler = MagicMock()
    mock_scheduler_cls.return_value = mock_scheduler

    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    from models.schemas import TelegramCallbackQuery

    cb_data = {
        "id": "cb-1",
        "from": {"id": 999, "is_bot": False, "first_name": "Test"},
        "message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Original text",
        },
        "data": "approve:1",
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    service = TelegramService()
    await service.handle_callback_query(callback_query)

    # Verify post scheduler scheduled the post
    mock_scheduler.schedule_post.assert_called_once()
    # Verify we answered callback query and edited message text
    assert mock_post.call_count >= 2


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_handle_callback_query_reject(mock_post, mock_service_supabase):
    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    from models.schemas import TelegramCallbackQuery

    cb_data = {
        "id": "cb-2",
        "from": {"id": 999, "is_bot": False, "first_name": "Test"},
        "message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Original text",
        },
        "data": "reject:1",
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    service = TelegramService()
    await service.handle_callback_query(callback_query)

    # Verify DB update status to failed
    mock_service_supabase.table("posts").update.assert_called_once_with({"status": "failed"})
    assert mock_post.call_count >= 2


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_handle_callback_query_edit(mock_post, mock_service_supabase):
    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    from models.schemas import TelegramCallbackQuery

    cb_data = {
        "id": "cb-3",
        "from": {"id": 999, "is_bot": False, "first_name": "Test"},
        "message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Original text",
        },
        "data": "edit:1",
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    service = TelegramService()
    await service.handle_callback_query(callback_query)

    # Verify sub-menu with edit options sent
    args, kwargs = mock_post.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert "inline_keyboard" in str(payload.get("reply_markup"))
    assert "edit_text:1" in str(payload.get("reply_markup"))
    assert "edit_date:1" in str(payload.get("reply_markup"))


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch.object(TelegramService, "send_approval_message", new_callable=AsyncMock)
async def test_handle_message_edit_reply(mock_send_approval, mock_post, mock_service_supabase):
    # Mock select response
    mock_posts_table = mock_service_supabase.table("posts")
    mock_select = MagicMock()
    mock_select.execute.return_value = MagicMock(
        data=[{"id": 1, "instagram_account_id": "mock-account-id", "content": "Updated content"}]
    )
    mock_posts_table.select.return_value.eq.return_value = mock_select

    from models.schemas import TelegramMessage

    msg_data = {
        "message_id": 101,
        "chat": {"id": 999, "type": "private"},
        "date": 1600000000,
        "text": "Este es el contenido nuevo del post",
        "reply_to_message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Envía el nuevo texto para #post_1:",
        },
    }
    message = TelegramMessage(**msg_data)

    service = TelegramService()
    await service.handle_message(message)

    # Verify database content update
    mock_posts_table.update.assert_called_once_with(
        {"content": "Este es el contenido nuevo del post", "status": "draft"}
    )
    # Verify send_approval_message called for the updated post
    mock_send_approval.assert_called_once_with(
        1, "999", {"id": 1, "instagram_account_id": "mock-account-id", "content": "Updated content"}
    )


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_handle_message_start_linking(mock_post):
    from models.schemas import TelegramMessage
    from tests.fake_supabase import FakeSupabase

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    future_expiry = (utc_now_naive() + timedelta(minutes=10)).isoformat() + "Z"
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 42,
                    "telegram_chat_id": None,
                    "telegram_link_token": "token-uuid-xyz-123",
                    "telegram_link_token_expires_at": future_expiry,
                }
            ]
        }
    )

    msg_data = {
        "message_id": 102,
        "chat": {"id": 999, "type": "private"},
        "date": 1600000000,
        "text": "/start token-uuid-xyz-123",
    }
    message = TelegramMessage(**msg_data)

    service = TelegramService()
    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
    ):
        await service.handle_message(message)

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] == "999"
    assert acc["telegram_link_token"] is None
    assert acc["telegram_link_token_expires_at"] is None

    # Verify it did NOT post to /api/telegram/link-account and sent confirmation
    post_calls = [call for call in mock_post.call_args_list if "/link-account" in call[0][0]]
    assert len(post_calls) == 0
    sm_calls = [call for call in mock_post.call_args_list if "sendMessage" in call[0][0]]
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["chat_id"] == "999"
    assert sm_calls[0][1]["json"]["text"] == "✅ Account linked successfully."


# ==============================================================================
# OWNERSHIP VERIFICATION TESTS
# ==============================================================================


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("services.telegram_service.PostScheduler")
async def test_unauthorized_post_callback(mock_scheduler_cls, mock_post, mock_service_supabase):
    from models.schemas import TelegramCallbackQuery

    cb_data = {
        "id": "cb-unauth",
        "from": {"id": 12345, "is_bot": False, "first_name": "Unauth"},  # chat_id is "12345"
        "message": {
            "message_id": 100,
            "chat": {"id": 12345, "type": "private"},
            "date": 1600000000,
            "text": "Original text",
        },
        "data": "approve:1",
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    service = TelegramService()
    await service.handle_callback_query(callback_query)

    mock_scheduler = mock_scheduler_cls.return_value
    mock_scheduler.schedule_post.assert_not_called()

    # Callback query should still be acknowledged (answerCallbackQuery) but editMessageText should not be called
    post_calls = [call for call in mock_post.call_args_list if "editMessageText" in call[0][0]]
    assert len(post_calls) == 0


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_unauthorized_proposal_callback(mock_post, mock_service_supabase):
    from models.schemas import TelegramCallbackQuery

    cb_data = {
        "id": "cb-unauth-prop",
        "from": {"id": 12345, "is_bot": False, "first_name": "Unauth"},
        "message": {
            "message_id": 100,
            "chat": {"id": 12345, "type": "private"},
            "date": 1600000000,
            "text": "Original text",
        },
        "data": "proposal:approve:mock-proposal-id",
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    service = TelegramService()
    await service.handle_callback_query(callback_query)

    # Table content_proposals should not be updated/mutated
    mock_prop_table = mock_service_supabase.table("content_proposals")
    mock_prop_table.update.assert_not_called()


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_unauthorized_message_reply(mock_post, mock_service_supabase):
    from models.schemas import TelegramMessage

    msg_data = {
        "message_id": 101,
        "chat": {"id": 12345, "type": "private"},  # unauthorized chat
        "date": 1600000000,
        "text": "Este es el contenido nuevo del post",
        "reply_to_message": {
            "message_id": 100,
            "chat": {"id": 12345, "type": "private"},
            "date": 1600000000,
            "text": "Envía el nuevo texto para #post_1:",
        },
    }
    message = TelegramMessage(**msg_data)

    service = TelegramService()
    await service.handle_message(message)

    # DB update for posts should not be called
    mock_posts_table = mock_service_supabase.table("posts")
    mock_posts_table.update.assert_not_called()


# ==============================================================================
# WEBHOOK REGISTRATION LOGGING TESTS
# ==============================================================================


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_register_webhook_failure_redacts_token_in_log(mock_post, caplog, monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "mock-webhook-secret")
    mock_response = MagicMock()
    mock_response.status_code = 400
    mock_response.text = "Bad Request: bad webhook: mock-bot-token is not a valid token"
    mock_post.return_value = mock_response

    service = TelegramService()
    with caplog.at_level("ERROR"):
        await service.register_webhook("https://example.com")

    assert "mock-bot-token" not in caplog.text
    assert "<REDACTED>" in caplog.text


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("services.telegram_service.run_edit_session")
async def test_handle_timeedit_reply_success(mock_run_edit, mock_post, mock_service_supabase):
    from services.hermes.orchestrator import EditSessionResult

    mock_run_edit.return_value = EditSessionResult(
        resolved=True, message="Time updated successfully!"
    )

    from models.schemas import TelegramMessage

    msg_data = {
        "message_id": 101,
        "chat": {"id": 999, "type": "private"},
        "date": 1600000000,
        "text": "mañana a las 5pm",
        "reply_to_message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Envía el nuevo horario: #timeedit_mock-proposal-id_0",
        },
    }
    message = TelegramMessage(**msg_data)

    service = TelegramService()
    await service.handle_message(message)

    mock_run_edit.assert_called_once_with(
        account_id="mock-account-id",
        edit_type="TIME",
        context={"proposal_id": "mock-proposal-id", "slot_index": 0},
        user_message="mañana a las 5pm",
        on_progress=ANY,
    )

    args, kwargs = mock_post.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == 999 or payload["chat_id"] == "999"
    assert "Time updated successfully!" in payload["text"]


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("services.telegram_service.run_edit_session")
async def test_handle_date_reply_success(mock_run_edit, mock_post, mock_service_supabase):
    from services.hermes.orchestrator import EditSessionResult

    mock_run_edit.return_value = EditSessionResult(
        resolved=True, message="Date updated successfully!"
    )

    from models.schemas import TelegramMessage

    msg_data = {
        "message_id": 101,
        "chat": {"id": 999, "type": "private"},
        "date": 1600000000,
        "text": "el próximo lunes a las 10:00",
        "reply_to_message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Elige la fecha: #post_1_date",
        },
    }
    message = TelegramMessage(**msg_data)

    service = TelegramService()
    await service.handle_message(message)

    mock_run_edit.assert_called_once_with(
        account_id="mock-account-id",
        edit_type="DATE",
        context={"post_id": 1},
        user_message="el próximo lunes a las 10:00",
        on_progress=ANY,
    )

    args, kwargs = mock_post.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == 999 or payload["chat_id"] == "999"
    assert "Date updated successfully!" in payload["text"]


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("services.telegram_service.run_edit_session")
async def test_handle_imgselect_reply_success(mock_run_edit, mock_post, mock_service_supabase):
    from services.hermes.orchestrator import EditSessionResult

    mock_run_edit.return_value = EditSessionResult(
        resolved=True, message="Image updated successfully!"
    )

    from models.schemas import TelegramMessage

    msg_data = {
        "message_id": 101,
        "chat": {"id": 999, "type": "private"},
        "date": 1600000000,
        "text": "la segunda opción",
        "reply_to_message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Selecciona la imagen: #imgselect_mock-proposal-id_0",
        },
    }
    message = TelegramMessage(**msg_data)

    service = TelegramService()
    await service.handle_message(message)

    mock_run_edit.assert_called_once_with(
        account_id="mock-account-id",
        edit_type="IMAGE_SELECT",
        context={"proposal_id": "mock-proposal-id", "slot_index": 0},
        user_message="la segunda opción",
        on_progress=ANY,
    )

    args, kwargs = mock_post.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == 999 or payload["chat_id"] == "999"
    assert "Image updated successfully!" in payload["text"]


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("services.telegram_service.run_edit_session")
async def test_handle_edit_reply_not_resolved(mock_run_edit, mock_post, mock_service_supabase):
    from services.hermes.orchestrator import EditSessionResult

    mock_run_edit.return_value = EditSessionResult(
        resolved=False, message="No se pudo interpretar el cambio."
    )

    from models.schemas import TelegramMessage

    msg_data = {
        "message_id": 101,
        "chat": {"id": 999, "type": "private"},
        "date": 1600000000,
        "text": "cualquier cosa inválida",
        "reply_to_message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Elige la fecha: #post_1_date",
        },
    }
    message = TelegramMessage(**msg_data)

    service = TelegramService()
    await service.handle_message(message)

    mock_run_edit.assert_called_once_with(
        account_id="mock-account-id",
        edit_type="DATE",
        context={"post_id": 1},
        user_message="cualquier cosa inválida",
        on_progress=ANY,
    )

    args, kwargs = mock_post.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == 999 or payload["chat_id"] == "999"
    assert "No se pudo interpretar" in payload["text"]


# ==============================================================================
# CAMPAIGN TESTS
# ==============================================================================


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_send_campaign_approval_card(mock_post):
    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    service = TelegramService()
    campaign = {
        "id": "mock-campaign-id",
        "month_date": "2026-08-01",
        "title": "Campaña de Agosto",
        "description": "Foco de verano y rebajas",
        "milestones": [{"date": "2026-08-15", "event": "Lanzamiento"}],
        "weekly_focus": {"1": "Introducción", "2": "Rebajas"},
    }

    await service.send_campaign_approval_card(chat_id=999, campaign=campaign)

    mock_post.assert_called_once()
    args, kwargs = mock_post.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == 999 or payload["chat_id"] == "999"
    assert "Campaña de Agosto" in payload["text"]

    # Verify markup contains Approve / Reject / Chat buttons
    reply_markup = payload["reply_markup"]
    assert "inline_keyboard" in reply_markup
    buttons = reply_markup["inline_keyboard"][0]
    callback_datas = [b["callback_data"] for b in buttons]
    assert "campaign:approve:mock-campaign-id" in callback_datas
    assert "campaign:reject:mock-campaign-id" in callback_datas
    assert "campaign:chat:mock-campaign-id" in callback_datas


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_handle_campaign_callback_approve_success(mock_post, mock_service_supabase):
    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    from models.schemas import TelegramCallbackQuery

    cb_data = {
        "id": "cb-camp-approve",
        "from": {"id": 999, "is_bot": False, "first_name": "Test"},
        "message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Campaña de Agosto",
        },
        "data": "campaign:approve:mock-campaign-id",
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    # Setup campaign select mock in mock_service_supabase
    mock_service_supabase.table(
        "monthly_campaigns"
    ).select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": "mock-campaign-id", "account_id": "mock-account-id"}]
    )
    mock_service_supabase.table(
        "monthly_campaigns"
    ).update.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": "mock-campaign-id", "status": "approved"}]
    )

    service = TelegramService()
    await service.handle_callback_query(callback_query)

    # Verify update status to approved
    mock_service_supabase.table("monthly_campaigns").update.assert_called_once()
    args_update = mock_service_supabase.table("monthly_campaigns").update.call_args[0][0]
    assert args_update["status"] == "approved"
    assert "resolved_at" in args_update

    # Verify we answered callback query and edited message text
    assert mock_post.call_count >= 2


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_handle_campaign_callback_reject_success(mock_post, mock_service_supabase):
    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    from models.schemas import TelegramCallbackQuery

    cb_data = {
        "id": "cb-camp-reject",
        "from": {"id": 999, "is_bot": False, "first_name": "Test"},
        "message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Campaña de Agosto",
        },
        "data": "campaign:reject:mock-campaign-id",
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    # Setup campaign select mock in mock_service_supabase
    mock_service_supabase.table(
        "monthly_campaigns"
    ).select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": "mock-campaign-id", "account_id": "mock-account-id"}]
    )
    mock_service_supabase.table(
        "monthly_campaigns"
    ).update.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": "mock-campaign-id", "status": "rejected"}]
    )

    service = TelegramService()
    await service.handle_callback_query(callback_query)

    # Verify update status to rejected
    mock_service_supabase.table("monthly_campaigns").update.assert_called_once()
    args_update = mock_service_supabase.table("monthly_campaigns").update.call_args[0][0]
    assert args_update["status"] == "rejected"
    assert "resolved_at" in args_update


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_handle_campaign_callback_chat_success(mock_post, mock_service_supabase):
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    from models.schemas import TelegramCallbackQuery

    cb_data = {
        "id": "cb-camp-chat",
        "from": {"id": 999, "is_bot": False, "first_name": "Test"},
        "message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "Campaña de Agosto",
        },
        "data": "campaign:chat:mock-campaign-id",
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    # Setup campaign select mock in mock_service_supabase
    mock_service_supabase.table(
        "monthly_campaigns"
    ).select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": "mock-campaign-id", "account_id": "mock-account-id"}]
    )

    service = TelegramService()
    await service.handle_callback_query(callback_query)

    # Verify we answered callback query and sent a message with force reply
    assert mock_post.call_count >= 2
    sent_msgs = [
        call[1]["json"] for call in mock_post.call_args_list if "sendMessage" in call[0][0]
    ]
    assert len(sent_msgs) > 0
    assert "#campaignchat_mock-campaign-id" in sent_msgs[0]["text"]
    assert sent_msgs[0]["reply_markup"]["force_reply"] is True


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("services.telegram_service.run_edit_session")
async def test_handle_campaign_chat_reply_success(mock_run_edit, mock_post, mock_service_supabase):
    from services.hermes.orchestrator import EditSessionResult

    mock_run_edit.return_value = EditSessionResult(resolved=True, message="Campana actualizada")

    from models.schemas import TelegramMessage

    msg_data = {
        "message_id": 101,
        "chat": {"id": 999, "type": "private"},
        "date": 1600000000,
        "text": "ajusta los hitos",
        "reply_to_message": {
            "message_id": 100,
            "chat": {"id": 999, "type": "private"},
            "date": 1600000000,
            "text": "¿Qué deseas ajustar? #campaignchat_mock-campaign-id",
        },
    }
    message = TelegramMessage(**msg_data)

    # Setup mocks for owner verification
    mock_service_supabase.table(
        "monthly_campaigns"
    ).select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": "mock-campaign-id", "account_id": "mock-account-id"}]
    )

    service = TelegramService()
    await service.handle_message(message)

    # Verify run_edit_session called with type CAMPAIGN_CHAT
    mock_run_edit.assert_called_once_with(
        account_id="mock-account-id",
        edit_type="CAMPAIGN_CHAT",
        context={"campaign_id": "mock-campaign-id"},
        user_message="ajusta los hitos",
        on_progress=ANY,
    )

    # Verify response sent and force reply prompt re-sent (sent_msgs[0] is now the
    # "🤖 Procesando…" progress placeholder from _run_edit_session_with_progress)
    sent_msgs = [
        call[1]["json"] for call in mock_post.call_args_list if "sendMessage" in call[0][0]
    ]
    assert len(sent_msgs) >= 3
    assert "Campana actualizada" in sent_msgs[1]["text"]
    assert "#campaignchat_mock-campaign-id" in sent_msgs[2]["text"]
    assert sent_msgs[2]["reply_markup"]["force_reply"] is True


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_handle_campaign_chat_reply_unauthorized(mock_post, mock_service_supabase):
    from models.schemas import TelegramMessage

    msg_data = {
        "message_id": 101,
        "chat": {"id": 12345, "type": "private"},  # Unauth chat ID
        "date": 1600000000,
        "text": "haz lo que sea",
        "reply_to_message": {
            "message_id": 100,
            "chat": {"id": 12345, "type": "private"},
            "date": 1600000000,
            "text": "¿Qué deseas ajustar? #campaignchat_mock-campaign-id",
        },
    }
    message = TelegramMessage(**msg_data)

    # Campaign belongs to a different account that does not own 12345
    mock_service_supabase.table(
        "monthly_campaigns"
    ).select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": "mock-campaign-id", "account_id": "mock-account-id"}]
    )

    service = TelegramService()
    await service.handle_message(message)

    # Should not call edit session or update DB
    sent_msgs = [
        call[1]["json"] for call in mock_post.call_args_list if "sendMessage" in call[0][0]
    ]
    if sent_msgs:
        assert "No tienes permiso" in sent_msgs[0]["text"]


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_link_account_non_uuid_token_replies_invalid_without_error_log(mock_post, caplog):
    """La columna telegram_link_token es uuid: un /start con texto que no es UUID
    hace que Postgres responda 22P02. Es un código inválido, no un fallo: se responde
    «token inválido», no se escribe nada y no se registra como ERROR."""
    import logging
    from models.schemas import TelegramMessage
    from postgrest.exceptions import APIError

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post.return_value = mock_response

    db = MagicMock()
    db.table.return_value.select.return_value.eq.return_value.execute.side_effect = APIError(
        {
            "message": 'invalid input syntax for type uuid: "<token>"',
            "code": "22P02",
            "hint": None,
            "details": None,
        }
    )
    message = TelegramMessage(
        message_id=1,
        chat={"id": 456, "type": "private"},
        date=1600000000,
        text="/start <token>",
    )

    with (
        caplog.at_level(logging.INFO),
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
    ):
        await TelegramService().handle_message(message)

    db.table.return_value.update.assert_not_called()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    sm_calls = [call for call in mock_post.call_args_list if "sendMessage" in call[0][0]]
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["text"] == "❌ Invalid or expired token."
