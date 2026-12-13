"""Tests adversariales desde specs/operacion-produccion/spec.md (Bloque 9.1).

Cubren el requirement «Vinculación del chat de Telegram sin llamadas al propio backend»:
- Token válido con `/start <token>`: vincula `telegram_chat_id`, limpia `telegram_link_token`
  y `telegram_link_token_expires_at` a NULL, responde «✅ Account linked successfully.»
  y no realiza ninguna petición HTTP cuya URL empiece por `APP_BASE_URL` (incluso cuando
  `APP_BASE_URL` apunta a un host que rechaza la conexión con `httpx.ConnectError`).
- Token inexistente, caducado, sin fecha de expiración, vacío o reutilizado: no modifica
  ninguna cuenta y responde «❌ Invalid or expired token.».
- Retirada del endpoint `POST /api/telegram/link-account`: responde 404 o 405 sin
  modificar ninguna cuenta.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx
import pytest

import main
from models.schemas import TelegramMessage
from routes import telegram_routes
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase, _Query


UNREACHABLE_APP_BASE_URL = "https://sociallab.unreachable.ts.net"


class _ProjectingQuery(_Query):
    """Proyecta columnas en SELECT para detectar consultas incompletas sobre instagram_accounts."""

    def __init__(self, store, table):
        super().__init__(store, table)
        self._select_cols = None

    def select(self, *args, **kwargs):
        if args and isinstance(args[0], str) and args[0].strip() != "*":
            self._select_cols = [c.strip() for c in args[0].split(",") if c.strip()]
        return super().select(*args, **kwargs)

    def execute(self):
        res = super().execute()
        if self.op == "select" and self._select_cols is not None and isinstance(res.data, list):
            res.data = [{k: row[k] for k in self._select_cols if k in row} for row in res.data]
        return res


class _ProjectingSupabase(FakeSupabase):
    def table(self, name: str):
        return _ProjectingQuery(self.store, name)


def _make_telegram_message(chat_id: int, text: str, message_id: int = 100) -> TelegramMessage:
    return TelegramMessage(
        message_id=message_id,
        chat={"id": chat_id, "type": "private"},
        date=1700000000,
        text=text,
    )


def _make_post_stub(app_base_url: str, recorded_calls: list):
    async def _fake_post(self, url: str, *args, **kwargs):
        recorded_calls.append((url, kwargs))
        if url.startswith(app_base_url):
            raise httpx.ConnectError(f"All connection attempts failed to {url}")
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '{"ok": true}'
        resp.json.return_value = {"ok": True}
        return resp

    return _fake_post


def _send_message_calls(recorded_calls: list) -> list:
    return [(url, kwargs) for url, kwargs in recorded_calls if "sendMessage" in url]


def _setup_env(monkeypatch):
    monkeypatch.setenv("APP_BASE_URL", UNREACHABLE_APP_BASE_URL)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:TEST_BOT_TOKEN")


@pytest.mark.asyncio
async def test_start_valid_token_links_account_clears_token_and_avoids_app_base_url(monkeypatch):
    _setup_env(monkeypatch)
    future_expiry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    other_expiry = (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat()

    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": "user-1",
                    "telegram_chat_id": None,
                    "telegram_link_token": "tok-valid-123",
                    "telegram_link_token_expires_at": future_expiry,
                },
                {
                    "id": 20,
                    "user_id": "user-2",
                    "telegram_chat_id": "other-chat",
                    "telegram_link_token": "tok-other",
                    "telegram_link_token_expires_at": other_expiry,
                },
            ]
        }
    )
    recorded_calls = []

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post", new=_make_post_stub(UNREACHABLE_APP_BASE_URL, recorded_calls)
        ),
    ):
        await TelegramService().handle_message(_make_telegram_message(999, "/start tok-valid-123"))

    acc1, acc2 = db.store["instagram_accounts"]
    assert acc1["telegram_chat_id"] == "999"
    assert acc1["telegram_link_token"] is None
    assert acc1["telegram_link_token_expires_at"] is None

    # Aislamiento: la cuenta de otro usuario no se toca
    assert acc2["telegram_chat_id"] == "other-chat"
    assert acc2["telegram_link_token"] == "tok-other"
    assert acc2["telegram_link_token_expires_at"] == other_expiry

    assert not any(url.startswith(UNREACHABLE_APP_BASE_URL) for url, _ in recorded_calls)
    sm_calls = _send_message_calls(recorded_calls)
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["chat_id"] == "999"
    assert sm_calls[0][1]["json"]["text"] == "✅ Account linked successfully."


@pytest.mark.asyncio
async def test_start_valid_token_with_z_expiry_and_whitespace_succeeds_when_app_base_url_unreachable(
    monkeypatch,
):
    _setup_env(monkeypatch)
    future_z = (datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 11,
                    "user_id": "user-1",
                    "telegram_chat_id": None,
                    "telegram_link_token": "tok-z-123",
                    "telegram_link_token_expires_at": future_z,
                },
            ]
        }
    )
    recorded_calls = []

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post", new=_make_post_stub(UNREACHABLE_APP_BASE_URL, recorded_calls)
        ),
    ):
        await TelegramService().handle_message(_make_telegram_message(555, "/start   tok-z-123  "))

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] == "555"
    assert acc["telegram_link_token"] is None
    assert acc["telegram_link_token_expires_at"] is None

    assert not any(url.startswith(UNREACHABLE_APP_BASE_URL) for url, _ in recorded_calls)
    sm_calls = _send_message_calls(recorded_calls)
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["chat_id"] == "555"
    assert sm_calls[0][1]["json"]["text"] == "✅ Account linked successfully."


@pytest.mark.asyncio
async def test_start_nonexistent_token_leaves_db_untouched_and_replies_invalid(monkeypatch):
    _setup_env(monkeypatch)
    future_expiry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()

    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": "user-1",
                    "telegram_chat_id": None,
                    "telegram_link_token": "tok-real",
                    "telegram_link_token_expires_at": future_expiry,
                },
            ]
        }
    )
    recorded_calls = []

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post", new=_make_post_stub(UNREACHABLE_APP_BASE_URL, recorded_calls)
        ),
    ):
        await TelegramService().handle_message(
            _make_telegram_message(999, "/start tok-inexistente")
        )

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] is None
    assert acc["telegram_link_token"] == "tok-real"
    assert acc["telegram_link_token_expires_at"] == future_expiry

    assert not any(url.startswith(UNREACHABLE_APP_BASE_URL) for url, _ in recorded_calls)
    sm_calls = _send_message_calls(recorded_calls)
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["chat_id"] == "999"
    assert sm_calls[0][1]["json"]["text"] == "❌ Invalid or expired token."


@pytest.mark.asyncio
async def test_start_expired_token_leaves_db_untouched_and_replies_invalid(monkeypatch):
    _setup_env(monkeypatch)
    past_expiry = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()

    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": "user-1",
                    "telegram_chat_id": "prev-chat",
                    "telegram_link_token": "tok-expired",
                    "telegram_link_token_expires_at": past_expiry,
                },
            ]
        }
    )
    recorded_calls = []

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post", new=_make_post_stub(UNREACHABLE_APP_BASE_URL, recorded_calls)
        ),
    ):
        await TelegramService().handle_message(_make_telegram_message(999, "/start tok-expired"))

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] == "prev-chat"
    assert acc["telegram_link_token"] == "tok-expired"
    assert acc["telegram_link_token_expires_at"] == past_expiry

    assert not any(url.startswith(UNREACHABLE_APP_BASE_URL) for url, _ in recorded_calls)
    sm_calls = _send_message_calls(recorded_calls)
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["chat_id"] == "999"
    assert sm_calls[0][1]["json"]["text"] == "❌ Invalid or expired token."


@pytest.mark.asyncio
async def test_start_token_without_expiration_leaves_db_untouched_and_replies_invalid(monkeypatch):
    _setup_env(monkeypatch)

    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": "user-1",
                    "telegram_chat_id": None,
                    "telegram_link_token": "tok-no-exp",
                    "telegram_link_token_expires_at": None,
                },
            ]
        }
    )
    recorded_calls = []

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post", new=_make_post_stub(UNREACHABLE_APP_BASE_URL, recorded_calls)
        ),
    ):
        await TelegramService().handle_message(_make_telegram_message(999, "/start tok-no-exp"))

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] is None
    assert acc["telegram_link_token"] == "tok-no-exp"
    assert acc["telegram_link_token_expires_at"] is None

    assert not any(url.startswith(UNREACHABLE_APP_BASE_URL) for url, _ in recorded_calls)
    sm_calls = _send_message_calls(recorded_calls)
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["chat_id"] == "999"
    assert sm_calls[0][1]["json"]["text"] == "❌ Invalid or expired token."


@pytest.mark.asyncio
async def test_start_reused_token_second_attempt_rejected_and_preserves_linked_chat(monkeypatch):
    _setup_env(monkeypatch)
    future_expiry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()

    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": "user-1",
                    "telegram_chat_id": None,
                    "telegram_link_token": "tok-once",
                    "telegram_link_token_expires_at": future_expiry,
                },
            ]
        }
    )
    recorded_calls = []

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post", new=_make_post_stub(UNREACHABLE_APP_BASE_URL, recorded_calls)
        ),
    ):
        service = TelegramService()
        await service.handle_message(_make_telegram_message(999, "/start tok-once", message_id=1))
        await service.handle_message(_make_telegram_message(888, "/start tok-once", message_id=2))

    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] == "999"
    assert acc["telegram_link_token"] is None
    assert acc["telegram_link_token_expires_at"] is None

    sm_calls = _send_message_calls(recorded_calls)
    assert len(sm_calls) == 2
    assert sm_calls[0][1]["json"] == {"chat_id": "999", "text": "✅ Account linked successfully."}
    assert sm_calls[1][1]["json"] == {"chat_id": "888", "text": "❌ Invalid or expired token."}


@pytest.mark.asyncio
async def test_start_empty_token_leaves_db_untouched_and_replies_invalid(monkeypatch):
    _setup_env(monkeypatch)
    future_expiry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()

    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": "user-1",
                    "telegram_chat_id": None,
                    "telegram_link_token": "",
                    "telegram_link_token_expires_at": future_expiry,
                },
                {
                    "id": 20,
                    "user_id": "user-2",
                    "telegram_chat_id": None,
                    "telegram_link_token": "tok-real",
                    "telegram_link_token_expires_at": future_expiry,
                },
            ]
        }
    )
    recorded_calls = []

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post", new=_make_post_stub(UNREACHABLE_APP_BASE_URL, recorded_calls)
        ),
    ):
        await TelegramService().handle_message(_make_telegram_message(999, "/start   "))

    acc1, acc2 = db.store["instagram_accounts"]
    assert acc1["telegram_chat_id"] is None
    assert acc1["telegram_link_token"] == ""
    assert acc2["telegram_chat_id"] is None
    assert acc2["telegram_link_token"] == "tok-real"

    assert not any(url.startswith(UNREACHABLE_APP_BASE_URL) for url, _ in recorded_calls)
    sm_calls = _send_message_calls(recorded_calls)
    assert len(sm_calls) == 1
    assert sm_calls[0][1]["json"]["chat_id"] == "999"
    assert sm_calls[0][1]["json"]["text"] == "❌ Invalid or expired token."


def test_link_account_endpoint_removed_and_leaves_db_untouched():
    future_expiry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    db = _ProjectingSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": "user-1",
                    "telegram_chat_id": None,
                    "telegram_link_token": "tok-valid",
                    "telegram_link_token_expires_at": future_expiry,
                },
            ]
        }
    )

    client = TestClient(main.app)
    with patch.object(telegram_routes, "admin_supabase", db):
        response = client.post(
            "/api/telegram/link-account",
            json={"link_token": "tok-valid", "telegram_chat_id": "999"},
        )

    assert response.status_code in (404, 405)
    acc = db.store["instagram_accounts"][0]
    assert acc["telegram_chat_id"] is None
    assert acc["telegram_link_token"] == "tok-valid"
    assert acc["telegram_link_token_expires_at"] == future_expiry
