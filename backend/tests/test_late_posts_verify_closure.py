"""Tests adversariales de cierre (Bloque B10) desde spec.md y AD-11..AD-15.

Cubren:
- W1: en Telegram, «Omitir» de un día (`slot:<uuid>:<idx>:skip`) borra el borrador y deja `post_id` e `image_id` a null en el hueco
- W2: botones de publicación suelta pasada (`lp:<post>:<acción>`) sobre un post ya no en `draft` (`scheduled` o `published`) no cambian estado ni fecha y responden que ya está resuelta
- W3: aprobar en Telegram una publicación suelta sin `scheduled_at` la publica al momento sin botones de decisión
- W4: dos aprobaciones simultáneas de la misma propuesta → una 200 y la segunda 409 sin programar nada extra
"""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import TelegramCallbackQuery, User, WorkshopType
from routes.agent_routes import get_user_supabase_client
from services.telegram_service import TelegramService
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase, _Query

PROPOSAL_UUID = "b2c3d4e5-f6a7-8901-bcde-f12345678901"


def _future(days: int = 3) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


def _past(hours: int = 3) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(microsecond=0).isoformat()


def _ok_resp(message_id: int = 601):
    resp = MagicMock()
    resp.status_code = 200
    resp.text = "{}"
    resp.json.return_value = {"ok": True, "result": {"message_id": message_id}}
    return resp


def _sent_payloads(mock_post) -> list:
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
                except Exception:
                    pass
            out.append((url, parsed))
    return out


def _all_buttons(sent: list) -> list:
    btns = []
    for _url, payload in sent:
        kb = (payload.get("reply_markup") or {}).get("inline_keyboard") or []
        for row in kb:
            for btn in row:
                btns.append(btn)
    return btns


def _cb(data: str, chat_id: int = 999) -> TelegramCallbackQuery:
    return TelegramCallbackQuery.model_validate(
        {
            "id": "cb-b10",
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


def _setup_db(posts=None, slots=None, proposal_status="pending_approval"):
    posts = posts if posts is not None else []
    slots = slots if slots is not None else []
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": USER_ID,
                    "telegram_chat_id": "999",
                    "primary_timezone": "UTC",
                    "best_times": ["10:00", "18:00"],
                    "scheduling_mode": "flexible",
                    "preferred_days": [],
                }
            ],
            "content_proposals": [
                {
                    "id": PROPOSAL_UUID,
                    "account_id": 7,
                    "week_start": "2026-12-07",
                    "status": proposal_status,
                    "slots": slots,
                }
            ],
            "posts": posts,
            "workshop_sessions": [
                {
                    "id": "ws-b10-1",
                    "account_id": 7,
                    "workshop_type": WorkshopType.EDITORIAL_PLANNER.value,
                    "status": "review",
                    "stage": "review",
                    "trigger": "manual",
                    "input": {},
                    "metadata": {"proposal_id": PROPOSAL_UUID},
                    "created_at": _past(5),
                    "updated_at": _past(1),
                }
            ],
            "workshop_substeps": [],
            "post_analytics": [],
            "media_assets": [],
        }
    )


# ---------------------------------------------------------------------------
# W1: slot:<proposal_id>:<idx>:skip borra borrador y deja post_id e image_id a None
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_slot_skip_borra_borrador_y_limpia_post_id_e_image_id():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _future(2),
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _future(4),
                "drive_file_id": "d2",
            },
        ],
        slots=[
            {
                "day": "Monday",
                "post_id": 101,
                "image_id": "d1",
                "theme": "T1",
                "caption": "C1",
                "late_action": "publish_now",
            },
            {"day": "Thursday", "post_id": 102, "image_id": "d2", "theme": "T2", "caption": "C2"},
        ],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(f"slot:{PROPOSAL_UUID}:0:skip"))

    assert [p["id"] for p in db.store["posts"]] == [102]
    slot0 = db.store["content_proposals"][0]["slots"][0]
    assert slot0["post_id"] is None
    assert slot0["image_id"] is None
    assert "late_action" not in slot0

    # El otro hueco no se altera
    slot1 = db.store["content_proposals"][0]["slots"][1]
    assert slot1["post_id"] == 102
    assert slot1["image_id"] == "d2"

    sent_texts = " ".join((p.get("text") or "").lower() for _u, p in _sent_payloads(mock_post))
    assert "omitid" in sent_texts


@pytest.mark.asyncio
async def test_telegram_slot_skip_chat_ajeno_no_borra_ni_limpia():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _future(2),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()),
    ):
        await svc.handle_callback_query(_cb(f"slot:{PROPOSAL_UUID}:0:skip", chat_id=12345))

    assert len(db.store["posts"]) == 1
    assert db.store["content_proposals"][0]["slots"][0]["post_id"] == 101
    assert db.store["content_proposals"][0]["slots"][0]["image_id"] == "d1"


# ---------------------------------------------------------------------------
# W2: lp:<post>:<accion> sobre post ya no en draft -> sin cambios y avisa resuelta
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["scheduled", "published"])
@pytest.mark.parametrize("action", ["sk", "nx", "mf", "pn"])
async def test_telegram_lp_sobre_post_resuelto_no_cambia_ni_programa_y_responde_resuelta(
    status, action
):
    original_ts = _past(2) if status == "published" else _future(2)
    db = _setup_db(
        posts=[
            {
                "id": 77,
                "instagram_account_id": 7,
                "status": status,
                "scheduled_at": original_ts,
                "media_url": "https://cdn/1.jpg",
                "content": "Post ya resuelto",
            }
        ],
    )
    svc = TelegramService()

    future_minutes = int((datetime.now(timezone.utc) + timedelta(days=3)).timestamp() // 60)
    cb_data = f"lp:77:{action}:{future_minutes}" if action == "nx" else f"lp:77:{action}"

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(cb_data))

    assert len(db.store["posts"]) == 1
    assert db.store["posts"][0]["status"] == status
    assert db.store["posts"][0]["scheduled_at"] == original_ts
    mock_sched_cls.return_value.schedule_post.assert_not_called()

    sent = _sent_payloads(mock_post)
    assert sent, "Debe responder informando que la publicación ya está resuelta"
    assert not any((p.get("reply_markup") or {}).get("force_reply") for _u, p in sent)
    texts = " ".join((p.get("text") or "").lower() for _u, p in sent)
    assert "resuelta" in texts


# ---------------------------------------------------------------------------
# W3: approve:<post_id> sin scheduled_at publica al momento sin botones de decisión
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_aprobar_publicacion_suelta_sin_fecha_publica_al_momento_sin_botones():
    db = _setup_db(
        posts=[
            {
                "id": 88,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": None,
                "media_url": "https://cdn/1.jpg",
                "content": "Publicación suelta sin fecha",
            }
        ],
    )
    svc = TelegramService()
    before = datetime.now(timezone.utc)

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb("approve:88"))

    after = datetime.now(timezone.utc)
    mock_sched_cls.return_value.schedule_post.assert_called_once()
    call_post_id, call_when = mock_sched_cls.return_value.schedule_post.call_args.args[:2]
    assert call_post_id == 88
    assert before - timedelta(seconds=5) <= call_when <= after + timedelta(seconds=5)

    sent = _sent_payloads(mock_post)
    assert _all_buttons(sent) == []
    assert not any("lp:88:" in json.dumps(p) for _u, p in sent)


# ---------------------------------------------------------------------------
# W4: Dos aprobaciones simultáneas de la misma propuesta -> segunda 409 sin programar
# ---------------------------------------------------------------------------


class _LockedConcurrentSupabase(FakeSupabase):
    """Emula atomicidad de fila en PostgreSQL + sincroniza dos lecturas simultáneas."""

    def __init__(self, tables, barrier: threading.Barrier):
        super().__init__(tables)
        self._lock = threading.Lock()
        self._barrier = barrier
        self._posts_reads = 0

    def table(self, name: str):
        outer = self

        class _SyncQuery(_Query):
            def execute(self_q):
                wait_for_race = False
                with outer._lock:
                    if self_q.table == "posts" and self_q.op == "select" and outer._posts_reads < 2:
                        outer._posts_reads += 1
                        wait_for_race = True
                    res = super().execute()
                if wait_for_race:
                    outer._barrier.wait(timeout=3)
                return res

        return _SyncQuery(self.store, name)


def test_dos_aprobaciones_simultaneas_segunda_409_sin_programar_nada():
    barrier = threading.Barrier(2)
    db = _LockedConcurrentSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": USER_ID,
                    "primary_timezone": "UTC",
                    "best_times": ["10:00", "18:00"],
                    "scheduling_mode": "flexible",
                    "preferred_days": [],
                }
            ],
            "content_proposals": [
                {
                    "id": PROPOSAL_UUID,
                    "account_id": 7,
                    "week_start": "2026-12-07",
                    "status": "pending_approval",
                    "slots": [
                        {
                            "day": "Friday",
                            "post_id": 101,
                            "image_id": "d1",
                            "theme": "T1",
                            "caption": "C1",
                        }
                    ],
                }
            ],
            "posts": [
                {
                    "id": 101,
                    "instagram_account_id": 7,
                    "status": "draft",
                    "scheduled_at": _future(3),
                    "drive_file_id": "d1",
                }
            ],
            "workshop_sessions": [
                {
                    "id": "ws-b10-conc",
                    "account_id": 7,
                    "workshop_type": "editorial_planner",
                    "status": "ready",
                    "stage": "destination",
                    "trigger": "manual",
                    "input": {},
                    "metadata": {"proposal_id": PROPOSAL_UUID, "post_ids": [101]},
                    "created_at": _past(5),
                    "updated_at": _past(1),
                }
            ],
            "workshop_substeps": [],
            "post_analytics": [],
            "media_assets": [],
        },
        barrier=barrier,
    )

    orig_user = app.dependency_overrides.get(get_current_user)
    orig_sup = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, email="test@example.com")
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        with (
            patch("routes.agent_routes.admin_supabase", db),
            patch(
                "services.hermes.workshops.destination_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch("services.account_timezone.get_supabase_admin_client", return_value=db),
            patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls,
        ):

            def _approve_once():
                return TestClient(app).post(f"/api/agent/proposals/{PROPOSAL_UUID}/approve")

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(_approve_once), pool.submit(_approve_once)]
                responses = [f.result(timeout=5) for f in futures]
    finally:
        if orig_sup is not None:
            app.dependency_overrides[get_user_supabase_client] = orig_sup
        else:
            app.dependency_overrides.pop(get_user_supabase_client, None)
        if orig_user is not None:
            app.dependency_overrides[get_current_user] = orig_user
        else:
            app.dependency_overrides.pop(get_current_user, None)

    assert sorted(r.status_code for r in responses) == [200, 409]
    assert db.store["content_proposals"][0]["status"] == "approved"
    assert db.store["posts"][0]["status"] == "scheduled"
    mock_sched_cls.return_value.schedule_post.assert_called_once()
