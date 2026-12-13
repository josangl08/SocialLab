"""Tests adversariales desde spec (`specs/instagram-account-management/spec.md` y
`specs/instagram-account-connection/spec.md`) para botones antiguos de Telegram
tras desconectar una cuenta:
- «Desconectar una cuenta»: tras desconectar, un `callback_query` de una propuesta
  de esa cuenta desde su antiguo `chat_id` se rechaza y no cambia nada.
- «Drive y Telegram tras reconectar»: si se reconecta sin volver a vincular Telegram,
  los botones antiguos siguen rechazándose.
"""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
import database.supabase_client as supabase_client_mod
from main import app
from models.schemas import TelegramCallbackQuery, User
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

USER_A = "user-tg-disconnect-a"
FORMER_CHAT_ID = 999
OTHER_CHAT_ID = 888
PROPOSAL_ID = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
OTHER_PROPOSAL_ID = "b2c3d4e5-f6a7-8901-bcde-f12345678901"


@pytest.fixture
def client_user_a():
    orig = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_A, email="a@example.com")
    try:
        yield TestClient(app)
    finally:
        if orig is not None:
            app.dependency_overrides[get_current_user] = orig
        else:
            app.dependency_overrides.pop(get_current_user, None)


def _future(days: int = 3) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


def _ok_tg_response(message_id: int = 501) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.text = "{}"
    resp.json.return_value = {"ok": True, "result": {"message_id": message_id}}
    return resp


def _cb(data: str, chat_id: int = FORMER_CHAT_ID) -> TelegramCallbackQuery:
    return TelegramCallbackQuery.model_validate(
        {
            "id": "cb-old-btn-1",
            "from": {"id": chat_id, "is_bot": False, "first_name": "Test"},
            "message": {
                "message_id": 100,
                "chat": {"id": chat_id, "type": "private"},
                "date": 1700000000,
                "text": "Propuesta semanal",
            },
            "data": data,
        }
    )


def _non_ack_calls(mock_post: MagicMock) -> list:
    out = []
    for call in mock_post.call_args_list:
        url = str(call.args[0]) if call.args else ""
        if "answerCallbackQuery" in url:
            continue
        payload = call.kwargs.get("json") or call.kwargs.get("data") or {}
        if isinstance(payload, dict):
            parsed = dict(payload)
            if isinstance(parsed.get("reply_markup"), str):
                try:
                    parsed["reply_markup"] = json.loads(parsed["reply_markup"])
                except ValueError:
                    pass
            out.append((url, parsed))
    return out


def _build_db(
    *, account_active: bool = True, chat_id: str | None = str(FORMER_CHAT_ID)
) -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": USER_A,
                    "instagram_business_account_id": "ig-7",
                    "username": "cuenta_7",
                    "account_name": "Cuenta 7",
                    "is_active": account_active,
                    "token_invalid": not account_active,
                    "long_lived_access_token": "enc:tok-7" if account_active else "",
                    "expires_at": _future(30),
                    "telegram_chat_id": chat_id,
                    "telegram_link_token": "tok-link-7" if chat_id else None,
                    "telegram_link_token_expires_at": _future(1) if chat_id else None,
                    "telegram_settings": {"daily_briefing": True},
                    "drive_folder_id": "drive-7",
                    "primary_timezone": "UTC",
                },
                {
                    "id": 8,
                    "user_id": USER_A,
                    "instagram_business_account_id": "ig-8",
                    "username": "cuenta_8",
                    "account_name": "Cuenta 8",
                    "is_active": True,
                    "token_invalid": False,
                    "long_lived_access_token": "enc:tok-8",
                    "expires_at": _future(30),
                    "telegram_chat_id": str(OTHER_CHAT_ID),
                    "telegram_settings": {"daily_briefing": True},
                    "drive_folder_id": "drive-8",
                    "primary_timezone": "UTC",
                },
            ],
            "posts": [
                {
                    "id": 101,
                    "user_id": USER_A,
                    "instagram_account_id": 7,
                    "status": "draft",
                    "content": "Propuesta pendiente",
                    "media_url": "https://cdn.example.com/101.jpg",
                    "scheduled_at": _future(2),
                    "drive_file_id": "d101",
                },
                {
                    "id": 201,
                    "user_id": USER_A,
                    "instagram_account_id": 8,
                    "status": "draft",
                    "content": "Propuesta otra cuenta",
                    "media_url": "https://cdn.example.com/201.jpg",
                    "scheduled_at": _future(2),
                    "drive_file_id": "d201",
                },
            ],
            "content_proposals": [
                {
                    "id": PROPOSAL_ID,
                    "account_id": 7,
                    "user_id": USER_A,
                    "status": "pending_approval",
                    "slots": [
                        {
                            "day": "Monday",
                            "post_id": 101,
                            "image_id": "d101",
                            "theme": "Tema 1",
                            "caption": "Caption 1",
                            "scheduled_at": _future(2),
                        }
                    ],
                },
                {
                    "id": OTHER_PROPOSAL_ID,
                    "account_id": 8,
                    "user_id": USER_A,
                    "status": "pending_approval",
                    "slots": [
                        {
                            "day": "Tuesday",
                            "post_id": 201,
                            "image_id": "d201",
                            "theme": "Tema 2",
                            "caption": "Caption 2",
                            "scheduled_at": _future(2),
                        }
                    ],
                },
            ],
            "scheduled_jobs": [],
            "drive_watch_channels": [],
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "callback_data",
    [
        f"proposal:approve:{PROPOSAL_ID}",
        f"proposal:unapprove:{PROPOSAL_ID}",
        f"slot:{PROPOSAL_ID}:0:approve",
        f"pv:{PROPOSAL_ID}:0",
        f"slot_type:{PROPOSAL_ID}:0:post",
    ],
)
async def test_old_telegram_proposal_buttons_rejected_after_disconnect(
    client_user_a, monkeypatch, callback_data: str
):
    """Tras desconectar una cuenta, pulsar un botón antiguo de una propuesta suya
    desde su antiguo chat_id se rechaza y no cambia propuesta, posts ni envíos."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-bot-token")
    db = _build_db(account_active=True, chat_id=str(FORMER_CHAT_ID))

    with (
        patch("routes.instagram_routes.admin_supabase", db),
        patch.object(supabase_client_mod, "_supabase_admin_client", db),
    ):
        res = client_user_a.delete("/instagram/accounts/7/connection")

    assert res.status_code == 200
    acc7 = next(a for a in db.store["instagram_accounts"] if a["id"] == 7)
    assert acc7["is_active"] is False
    assert acc7["telegram_chat_id"] is None

    svc = TelegramService()
    with (
        patch.object(supabase_client_mod, "_supabase_admin_client", db),
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_tg_response()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(callback_data, chat_id=FORMER_CHAT_ID))

    prop7 = next(p for p in db.store["content_proposals"] if p["id"] == PROPOSAL_ID)
    post101 = next(p for p in db.store["posts"] if p["id"] == 101)
    assert prop7["status"] == "pending_approval"
    assert post101["status"] == "draft"
    assert db.store["scheduled_jobs"] == []
    mock_sched_cls.return_value.schedule_post.assert_not_called()
    assert _non_ack_calls(mock_post) == []


@pytest.mark.asyncio
async def test_old_telegram_button_rejected_even_after_reconnect_until_relinked(monkeypatch):
    """Tras reconectar sin volver a vincular Telegram (`telegram_chat_id=None`),
    los botones antiguos del antiguo chat_id siguen rechazándose."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-bot-token")
    db = _build_db(account_active=True, chat_id=None)

    svc = TelegramService()
    with (
        patch.object(supabase_client_mod, "_supabase_admin_client", db),
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_tg_response()
        ) as mock_post,
    ):
        await svc.handle_callback_query(
            _cb(f"proposal:approve:{PROPOSAL_ID}", chat_id=FORMER_CHAT_ID)
        )

    prop7 = next(p for p in db.store["content_proposals"] if p["id"] == PROPOSAL_ID)
    post101 = next(p for p in db.store["posts"] if p["id"] == 101)
    assert prop7["status"] == "pending_approval"
    assert post101["status"] == "draft"
    mock_sched_cls.return_value.schedule_post.assert_not_called()
    assert _non_ack_calls(mock_post) == []
