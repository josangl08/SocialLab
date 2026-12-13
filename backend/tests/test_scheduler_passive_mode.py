"""Tests adversariales desde specs/modo-pasivo-local/spec.md y specs/telegram-approval-flow/spec.md (AD-1, AD-2, AD-11).

Cubren:
- Detección de modo (scheduling_enabled) con valores ausentes, inválidos y pasivos con espacios/mayúsculas
- PostScheduler en modo pasivo: sin BackgroundScheduler, sin SQLAlchemyJobStore/DATABASE_URL, sin _restore_pending_jobs
- startup_event / shutdown_event en modo pasivo y activo
- Todos los caminos del inventario AD-2 en modo pasivo: ningún post queda en 'scheduled'
- Regresión en modo activo (SCHEDULER_ENABLED=true)
- AD-11 en modo activo (y orden de guardas AD-11 -> AD-2 confirmado): scheduled + notify_telegram=true -> 422
"""

from datetime import datetime, timedelta, timezone
import logging
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import pytest

import main
from auth.dependencies import get_current_user, get_user_supabase_client
from mcp.supabase_server import supabase_update_post_schedule
from models.schemas import TelegramCallbackQuery, User
from services.hermes.workshops import approval_service, destination_service, workshop_service
from services.scheduler import post_scheduler as ps_mod
from services.telegram_service import TelegramService
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase, _Query
from tests.test_workshops import _init_db


class _PostsQuery(_Query):
    def execute(self):
        if self.op == "insert" and self.table == "posts" and isinstance(self.payload, dict):
            self.payload = {"created_at": datetime.now(timezone.utc).isoformat(), **self.payload}
        return super().execute()


class _PostsDB(FakeSupabase):
    def table(self, name: str):
        return _PostsQuery(self.store, name)


def _future_iso(days: int = 3) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


def _with_overrides(db: FakeSupabase, fn):
    saved = dict(main.app.dependency_overrides)
    main.app.dependency_overrides[get_current_user] = lambda: User(
        id=USER_ID, email="test@example.com"
    )
    main.app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        return fn()
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(saved)


def _mock_admin_storage() -> MagicMock:
    admin_db = MagicMock()
    admin_db.storage.from_.return_value.get_public_url.return_value = "https://cdn.test/img.png"
    admin_db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        {"telegram_chat_id": "999"}
    ]
    return admin_db


def _tg_ok_resp(message_id: int = 501):
    resp = MagicMock()
    resp.status_code = 200
    resp.text = "{}"
    resp.json.return_value = {"ok": True, "result": {"message_id": message_id}}
    return resp


def _tg_cb(data: str, chat_id: int = 999) -> TelegramCallbackQuery:
    return TelegramCallbackQuery.model_validate(
        {
            "id": "cb-passive-1",
            "from": {"id": chat_id, "is_bot": False, "first_name": "Test"},
            "message": {
                "message_id": 100,
                "chat": {"id": chat_id, "type": "private"},
                "date": 1700000000,
                "text": "Tarjeta",
            },
            "data": data,
        }
    )


def _tg_texts(mock_post) -> str:
    texts = []
    for call in mock_post.call_args_list:
        url = str(call.args[0]) if call.args else ""
        if "answerCallbackQuery" in url:
            continue
        payload = call.kwargs.get("json") or call.kwargs.get("data") or {}
        if isinstance(payload, dict) and payload.get("text"):
            texts.append(str(payload["text"]))
    return "\n".join(texts).lower()


# ---------------------------------------------------------------------------
# 1. Detección del modo (scheduling_enabled)
# ---------------------------------------------------------------------------


def test_scheduling_enabled_env_variants(monkeypatch):
    monkeypatch.delenv("SCHEDULER_ENABLED", raising=False)
    assert ps_mod.scheduling_enabled() is True

    for active_val in ("true", "TRUE", "flase", "maybe", "1", "yes"):
        monkeypatch.setenv("SCHEDULER_ENABLED", active_val)
        assert ps_mod.scheduling_enabled() is True, f"Expected active for {active_val!r}"

    for passive_val in ("false", " False ", "OFF", "off", "0", "no", " NO "):
        monkeypatch.setenv("SCHEDULER_ENABLED", passive_val)
        assert ps_mod.scheduling_enabled() is False, f"Expected passive for {passive_val!r}"


# ---------------------------------------------------------------------------
# 2. PostScheduler en modo pasivo
# ---------------------------------------------------------------------------


def test_passive_scheduler_init_skips_apscheduler_jobstore_and_restore(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db = FakeSupabase({"posts": [], "scheduled_jobs": []})

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.BackgroundScheduler") as mock_bg,
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore") as mock_store,
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs") as mock_restore,
    ):
        scheduler = ps_mod.PostScheduler()

    mock_bg.assert_not_called()
    mock_store.assert_not_called()
    mock_restore.assert_not_called()
    assert scheduler.scheduler is None


def test_passive_scheduler_schedule_and_reschedule_raise_before_db_writes(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    orig_ts = _future_iso(2)
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "status": "draft",
                    "scheduled_at": orig_ts,
                    "media_url": "https://cdn/1.jpg",
                }
            ],
            "scheduled_jobs": [],
        }
    )

    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db):
        scheduler = ps_mod.PostScheduler()
        new_dt = datetime.now(timezone.utc) + timedelta(days=5)

        with pytest.raises(ps_mod.SchedulingDisabledError):
            scheduler.schedule_post(10, new_dt)

        with pytest.raises(ps_mod.SchedulingDisabledError):
            scheduler.reschedule_post(10, new_dt)

    assert db.store["posts"][0]["status"] == "draft"
    assert db.store["posts"][0]["scheduled_at"] == orig_ts
    assert db.store["scheduled_jobs"] == []


def test_passive_scheduler_cancel_updates_db_only_and_queries_are_safe(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db = FakeSupabase(
        {
            "posts": [{"id": 11, "status": "scheduled", "scheduled_at": _future_iso(2)}],
            "scheduled_jobs": [{"id": 1, "post_id": 11, "job_id": "post_11", "status": "pending"}],
        }
    )

    with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db):
        scheduler = ps_mod.PostScheduler()
        assert scheduler.cancel_scheduled_post(11) is True
        scheduler.shutdown()

    assert db.store["posts"][0]["status"] == "draft"
    assert db.store["scheduled_jobs"][0]["status"] == "cancelled"


# ---------------------------------------------------------------------------
# 3. startup_event / shutdown_event
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_startup_and_shutdown_passive_skip_scheduler_and_crons_and_log(monkeypatch, caplog):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    caplog.set_level(logging.INFO)

    with (
        patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched,
        patch("services.telegram_service.TelegramService") as mock_tg,
        patch("main._register_cron_jobs") as mock_crons,
    ):
        mock_tg.return_value.register_webhook = AsyncMock()

        await main.startup_event()
        await main.shutdown_event()

    mock_sched.assert_not_called()
    mock_crons.assert_not_called()
    assert "desactivado" in caplog.text.lower()


@pytest.mark.asyncio
async def test_startup_active_initializes_scheduler_and_crons(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")

    with (
        patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched,
        patch("services.telegram_service.TelegramService") as mock_tg,
        patch("main._register_cron_jobs") as mock_crons,
    ):
        mock_tg.return_value.register_webhook = AsyncMock()

        await main.startup_event()
        if getattr(main, "_cron_registration_task", None) is not None:
            await main._cron_registration_task

    mock_sched.assert_called_once()
    mock_crons.assert_called_once()


# ---------------------------------------------------------------------------
# 4. Inventario AD-2 en modo pasivo
# ---------------------------------------------------------------------------


def test_passive_create_post_scheduled_without_telegram_returns_409_no_insert_no_upload(
    monkeypatch,
):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    db = _PostsDB({"posts": [], "instagram_accounts": [{"id": 1, "telegram_chat_id": "999"}]})
    admin_db = _mock_admin_storage()

    client = TestClient(main.app)
    with patch("routes.posts_routes.admin_supabase", admin_db):
        res = _with_overrides(
            db,
            lambda: client.post(
                "/api/posts",
                data={
                    "content": "Post programado",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": _future_iso(2),
                    "instagram_account_id": 1,
                    "notify_telegram": "false",
                },
                files={"media_file": ("pic.png", b"img-bytes", "image/png")},
            ),
        )

    assert res.status_code == 409
    assert res.json().get("code") == "scheduling_disabled"
    assert db.store["posts"] == []
    admin_db.storage.from_.return_value.upload.assert_not_called()


def test_passive_create_post_scheduled_with_telegram_returns_422_before_409(monkeypatch):
    """Confirmado por el usuario (AD-11 antes que AD-2): 422 en cualquier entorno si notify_telegram=true."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    db = _PostsDB({"posts": [], "instagram_accounts": [{"id": 1, "telegram_chat_id": "999"}]})
    admin_db = _mock_admin_storage()

    client = TestClient(main.app)
    with (
        patch("routes.posts_routes.admin_supabase", admin_db),
        patch("services.telegram_service.TelegramService") as mock_tg,
    ):
        mock_tg.return_value.send_approval_message = AsyncMock()
        res = _with_overrides(
            db,
            lambda: client.post(
                "/api/posts",
                data={
                    "content": "Post con telegram",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": _future_iso(2),
                    "instagram_account_id": 1,
                    "notify_telegram": "true",
                },
                files={"media_file": ("pic.png", b"img-bytes", "image/png")},
            ),
        )

    assert res.status_code == 422
    assert db.store["posts"] == []
    admin_db.storage.from_.return_value.upload.assert_not_called()
    mock_tg.return_value.send_approval_message.assert_not_called()


def test_passive_update_post_scheduled_returns_409_and_keeps_post_unchanged(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    orig_ts = _future_iso(2)
    db = _PostsDB(
        {
            "posts": [
                {
                    "id": 20,
                    "user_id": USER_ID,
                    "content": "Caption original",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": orig_ts,
                    "media_url": "https://cdn/orig.jpg",
                    "instagram_account_id": 1,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
            ],
        }
    )
    admin_db = _mock_admin_storage()
    client = TestClient(main.app)

    with patch("routes.posts_routes.admin_supabase", admin_db):
        res = _with_overrides(
            db,
            lambda: client.put(
                "/api/posts/20",
                data={
                    "content": "Caption editado",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": orig_ts,
                    "instagram_account_id": 1,
                },
                files={"media_file": ("new.png", b"new-bytes", "image/png")},
            ),
        )

    assert res.status_code == 409
    assert res.json().get("code") == "scheduling_disabled"
    assert db.store["posts"][0]["content"] == "Caption original"
    assert db.store["posts"][0]["status"] == "scheduled"
    admin_db.storage.from_.return_value.upload.assert_not_called()


def test_passive_reschedule_route_returns_409_without_changing_post(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    orig_ts = _future_iso(2)
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 21,
                    "user_id": USER_ID,
                    "status": "scheduled",
                    "scheduled_at": orig_ts,
                    "media_url": "https://cdn/21.jpg",
                }
            ],
            "content_proposals": [],
        }
    )
    client = TestClient(main.app)

    res = _with_overrides(
        db,
        lambda: client.put(
            "/api/scheduler/reschedule/21", json={"new_scheduled_time": _future_iso(4)}
        ),
    )

    assert res.status_code == 409
    assert res.json().get("code") == "scheduling_disabled"
    assert db.store["posts"][0]["scheduled_at"] == orig_ts


def test_passive_apply_approval_and_route_reject_before_any_write(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    future_ts = _future_iso(3)
    db = FakeSupabase(
        {
            "instagram_accounts": [{"id": 7, "user_id": USER_ID, "primary_timezone": "UTC"}],
            "content_proposals": [
                {
                    "id": "prop-1",
                    "account_id": 7,
                    "week_start": "2026-12-07",
                    "status": "pending_approval",
                    "slots": [
                        {
                            "day": "Tuesday",
                            "post_id": 31,
                            "image_id": "d1",
                            "theme": "T",
                            "caption": "C",
                        }
                    ],
                }
            ],
            "posts": [
                {
                    "id": 31,
                    "instagram_account_id": 7,
                    "status": "draft",
                    "scheduled_at": future_ts,
                    "drive_file_id": "d1",
                }
            ],
            "workshop_sessions": [],
            "scheduled_jobs": [],
        }
    )

    # 1) Servicio directo
    plan = approval_service.ApprovalPlan(
        proposal=db.store["content_proposals"][0],
        skip_ids=[],
        schedule={31: datetime.fromisoformat(future_ts)},
    )
    with pytest.raises(ps_mod.SchedulingDisabledError):
        approval_service.apply_approval(db, plan, ps_mod.PostScheduler)

    assert db.store["content_proposals"][0]["status"] == "pending_approval"
    assert db.store["posts"][0]["status"] == "draft"

    # 2) Ruta HTTP /api/agent/proposals/{id}/approve -> 409 scheduling_disabled
    client = TestClient(main.app)
    with (
        patch("routes.agent_routes.admin_supabase", db),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
    ):
        res = _with_overrides(db, lambda: client.post("/api/agent/proposals/prop-1/approve"))

    assert res.status_code == 409
    assert res.json().get("code") == "scheduling_disabled"
    assert db.store["content_proposals"][0]["status"] == "pending_approval"
    assert db.store["posts"][0]["status"] == "draft"


def test_passive_destination_service_schedule_blocks_leaving_posts_draft(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    fake = _init_db(1)
    fake.store["instagram_accounts"][0].update({"user_id": USER_ID, "primary_timezone": "UTC"})
    fake.store["posts"].append(
        {
            "id": 41,
            "user_id": USER_ID,
            "instagram_account_id": 1,
            "status": "draft",
            "media_url": "https://cdn/41.jpg",
            "scheduled_at": None,
        }
    )

    with (
        patch.object(workshop_service, "get_supabase_admin_client", return_value=fake),
        patch.object(destination_service, "get_supabase_admin_client", return_value=fake),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=fake),
    ):
        with pytest.raises(ps_mod.SchedulingDisabledError):
            destination_service._schedule([41], [datetime.now(timezone.utc) + timedelta(days=1)])

    assert fake.store["posts"][0]["status"] == "draft"


def test_passive_mcp_update_post_schedule_blocks_scheduled_and_allows_draft(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    old_scheduled = _future_iso(1)
    new_scheduled = _future_iso(4)
    new_draft_time = _future_iso(5)
    db = FakeSupabase(
        {
            "instagram_accounts": [{"id": 7, "primary_timezone": "UTC"}],
            "posts": [
                {
                    "id": 51,
                    "instagram_account_id": 7,
                    "status": "scheduled",
                    "scheduled_at": old_scheduled,
                    "media_url": "https://cdn/51.jpg",
                },
                {
                    "id": 52,
                    "instagram_account_id": 7,
                    "status": "draft",
                    "scheduled_at": old_scheduled,
                    "media_url": "https://cdn/52.jpg",
                },
            ],
        }
    )

    with (
        patch("mcp.supabase_server.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        res_sched = supabase_update_post_schedule(7, 51, new_scheduled)
        res_draft = supabase_update_post_schedule(7, 52, new_draft_time)

    assert "error" in res_sched
    assert db.store["posts"][0]["scheduled_at"] == old_scheduled
    assert db.store["posts"][0]["status"] == "scheduled"
    assert "error" not in res_draft
    assert db.store["posts"][1]["status"] == "draft"
    assert db.store["posts"][1]["scheduled_at"] != old_scheduled


@pytest.mark.asyncio
async def test_passive_telegram_actions_keep_posts_draft_and_notify(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    prop_uuid = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 7, "user_id": USER_ID, "telegram_chat_id": "999", "primary_timezone": "UTC"}
            ],
            "content_proposals": [
                {
                    "id": prop_uuid,
                    "account_id": 7,
                    "week_start": "2026-12-07",
                    "status": "pending_approval",
                    "slots": [
                        {
                            "day": "Tuesday",
                            "post_id": 62,
                            "image_id": "d1",
                            "theme": "T",
                            "caption": "C",
                        }
                    ],
                }
            ],
            "posts": [
                {
                    "id": 61,
                    "instagram_account_id": 7,
                    "status": "draft",
                    "scheduled_at": _future_iso(2),
                    "media_url": "https://cdn/61.jpg",
                },
                {
                    "id": 62,
                    "instagram_account_id": 7,
                    "status": "draft",
                    "scheduled_at": _future_iso(3),
                    "drive_file_id": "d1",
                },
            ],
            "scheduled_jobs": [],
        }
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_tg_ok_resp()
        ) as mock_post,
    ):
        # 1) Acción pn (publicar ahora un post pasado)
        await svc.handle_callback_query(_tg_cb("lp:61:pn"))
        assert "desactivada" in _tg_texts(mock_post)
        assert db.store["posts"][0]["status"] == "draft"

        # 2) Aprobar publicación suelta
        mock_post.reset_mock()
        await svc.handle_callback_query(_tg_cb("approve:61"))
        assert "desactivada" in _tg_texts(mock_post)
        assert db.store["posts"][0]["status"] == "draft"

        # 3) Aprobar día de propuesta
        mock_post.reset_mock()
        await svc.handle_callback_query(_tg_cb(f"slot:{prop_uuid}:0:approve"))
        assert "desactivada" in _tg_texts(mock_post)
        assert db.store["posts"][1]["status"] == "draft"

        # 4) Aprobar propuesta completa
        mock_post.reset_mock()
        await svc.handle_callback_query(_tg_cb(f"proposal:approve:{prop_uuid}"))
        assert "desactivada" in _tg_texts(mock_post)
        assert db.store["posts"][1]["status"] == "draft"
        assert db.store["content_proposals"][0]["status"] == "pending_approval"


# ---------------------------------------------------------------------------
# 5. Regresión con SCHEDULER_ENABLED=true y AD-11
# ---------------------------------------------------------------------------


def test_active_mode_create_post_ad11_rules_and_regression(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")

    # 1) AD-11: scheduled + notify_telegram=True -> 422 sin insert, sin upload, sin Telegram
    db = _PostsDB({"posts": []})
    admin_db = _mock_admin_storage()
    client = TestClient(main.app)

    with (
        patch("routes.posts_routes.admin_supabase", admin_db),
        patch("services.telegram_service.TelegramService") as mock_tg,
    ):
        mock_tg.return_value.send_approval_message = AsyncMock()
        res_explicit = _with_overrides(
            db,
            lambda: client.post(
                "/api/posts",
                data={
                    "content": "No permitido",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": _future_iso(2),
                    "instagram_account_id": 1,
                    "notify_telegram": "true",
                },
                files={"media_file": ("pic.png", b"img-bytes", "image/png")},
            ),
        )
        res_default = _with_overrides(
            db,
            lambda: client.post(
                "/api/posts",
                data={
                    "content": "Default notify_telegram",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": _future_iso(2),
                    "instagram_account_id": 1,
                },
                files={"media_file": ("pic.png", b"img-bytes", "image/png")},
            ),
        )

    assert res_explicit.status_code == 422
    assert res_default.status_code == 422
    assert db.store["posts"] == []
    admin_db.storage.from_.return_value.upload.assert_not_called()
    mock_tg.return_value.send_approval_message.assert_not_called()

    # 2) Regresión: scheduled + notify_telegram=False -> 200 y programa
    admin_db.reset_mock()
    admin_db.storage.from_.return_value.get_public_url.return_value = "https://cdn/ok.png"
    with (
        patch("routes.posts_routes.admin_supabase", admin_db),
        patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls,
    ):
        res_sched = _with_overrides(
            db,
            lambda: client.post(
                "/api/posts",
                data={
                    "content": "Programado OK",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": _future_iso(2),
                    "instagram_account_id": 1,
                    "notify_telegram": "false",
                },
                files={"media_file": ("pic.jpg", b"img-bytes", "image/jpeg")},
            ),
        )

    assert res_sched.status_code == 200
    assert res_sched.json()["status"] == "scheduled"
    mock_sched_cls.return_value.schedule_post.assert_called_once()

    # 3) Regresión: draft + notify_telegram=True -> 200 y envía tarjeta Telegram
    admin_db.reset_mock()
    admin_db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        {"telegram_chat_id": "chat-42"}
    ]
    with (
        patch("routes.posts_routes.admin_supabase", admin_db),
        patch("services.telegram_service.TelegramService") as mock_tg,
    ):
        mock_tg.return_value.send_approval_message = AsyncMock()
        res_draft = _with_overrides(
            db,
            lambda: client.post(
                "/api/posts",
                data={
                    "content": "Borrador para Telegram",
                    "post_type": "post",
                    "status": "draft",
                    "instagram_account_id": 1,
                    "notify_telegram": "true",
                },
            ),
        )

    assert res_draft.status_code == 200
    assert res_draft.json()["status"] == "draft"
    mock_tg.return_value.send_approval_message.assert_awaited_once()
