"""Tests adversariales AD-13.2, AD-13.5 y AD-13.6 desde specs/publicaciones-atrasadas/spec.md.

Invariantes:
- `publish_post_job` marca `scheduled_jobs.status = 'running'` desde 'pending',
  'retrying' y 'deferred_quota' mientras publica.
- Al arrancar en modo activo, cualquier job `running` con post `scheduled` deja el
  post en `publish_uncertain`, cierra el job como `failed`, avisa por Telegram y
  nunca vuelve a publicar ni a restaurar el job; en modo pasivo no se resuelve nada.
- `sweep_overdue_posts` ignora posts cuyo job está `running` y nunca reinicia su `retry_count`.
- Si falla el envío de Telegram al avisar de un post atrasado, el job queda con
  `error_message='OVERDUE_UNNOTIFIED'` y el barrido siguiente reintenta hasta lograrlo
  una sola vez (volviendo a `'OVERDUE'`).
- Un post atrasado sin archivo pasa a `failed` y el aviso indica el motivo.
- Pulsar «Reprogramar» (`ov:<id>:rs`) quita el teclado del aviso antes de pedir la fecha.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from apscheduler.jobstores.base import JobLookupError

from models.schemas import TelegramCallbackQuery
from services.scheduler import post_scheduler as ps_mod
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase, _Query

ACCOUNT_ID = 1
CHAT_ID = "999"


class _Not:
    def __init__(self, query: "_SweepQuery"):
        self.query = query

    def is_(self, col, val):
        self.query.filters.append(
            lambda r: r.get(col) is not None if val == "null" else r.get(col) != val
        )
        return self.query

    def in_(self, col, vals):
        self.query.filters.append(lambda r: r.get(col) not in vals)
        return self.query


class _SweepQuery(_Query):
    def lt(self, col, val):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col, val):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self

    @property
    def not_(self):
        return _Not(self)


class _SweepDB(FakeSupabase):
    def table(self, name: str):
        return _SweepQuery(self.store, name)


class _FakeAPScheduler:
    def __init__(self, live_ids=()):
        self.jobs: Dict[str, MagicMock] = {jid: MagicMock(id=jid) for jid in live_ids}
        self.added: List[str] = []

    def add_job(self, func=None, trigger=None, args=None, id=None, **_kw):
        job = MagicMock(id=id)
        self.jobs[id] = job
        self.added.append(id)
        return job

    def get_job(self, job_id, *_a, **_kw):
        return self.jobs.get(job_id)

    def remove_job(self, job_id, *_a, **_kw):
        if job_id not in self.jobs:
            raise JobLookupError(job_id)
        del self.jobs[job_id]

    def start(self):
        pass

    def add_listener(self, *_a, **_kw):
        pass


def _ago(minutes: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def _in(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _db(posts, jobs=None) -> _SweepDB:
    return _SweepDB(
        {
            "posts": posts,
            "scheduled_jobs": jobs or [],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": "user-1",
                    "telegram_chat_id": CHAT_ID,
                    "primary_timezone": "UTC",
                    "telegram_settings": None,
                    "is_active": True,
                }
            ],
            "content_proposals": [],
        }
    )


def _post(
    post_id: int, scheduled_at: str, status: str = "scheduled", media: bool = True
) -> Dict[str, Any]:
    return {
        "id": post_id,
        "user_id": "user-1",
        "status": status,
        "scheduled_at": scheduled_at,
        "media_url": f"https://cdn.test/{post_id}.jpg" if media else None,
        "drive_file_id": None,
        "content": f"Post {post_id}",
        "post_type": "post",
        "instagram_account_id": ACCOUNT_ID,
    }


def _http_resp(status_code: int, payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = str(payload)
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            f"HTTP {status_code}", request=MagicMock(), response=resp
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


def _build_scheduler_no_restore(
    monkeypatch, db: _SweepDB, aps: Optional[_FakeAPScheduler] = None, active: bool = True
):
    monkeypatch.setenv("SCHEDULER_ENABLED", "true" if active else "false")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")
    aps = aps or _FakeAPScheduler()
    with (
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=aps),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
    ):
        scheduler = ps_mod.PostScheduler()
    if active:
        scheduler.scheduler = aps
    scheduler.supabase = db
    return scheduler, aps


# --- AD-13.2: publish_post_job marca running desde pending/retrying/deferred_quota ---


@pytest.mark.parametrize("initial_status", ["pending", "retrying", "deferred_quota"])
def test_publish_post_job_marks_running_from_all_active_statuses(initial_status):
    post_id = 701
    db = _db(
        [_post(post_id, _ago(1))],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": initial_status,
                "retry_count": 1 if initial_status == "retrying" else 0,
                "max_retries": 3,
                "scheduled_time": _ago(1),
            }
        ],
    )
    observed_status_during_publish = []

    def fake_publish(**_kw):
        job_row = next(j for j in db.store["scheduled_jobs"] if j["post_id"] == post_id)
        observed_status_during_publish.append(job_row["status"])
        return {"id": "ig-701", "permalink": "https://instagram.com/p/701"}

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = fake_publish
    tg = MagicMock()
    tg.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.telegram_service.TelegramService", return_value=tg),
        patch("services.post_cleanup.PostCleanupService"),
    ):
        ps_mod.publish_post_job(post_id)

    assert observed_status_during_publish == ["running"], (
        f"Durante publish_post el job debe estar 'running' desde {initial_status!r}; "
        f"fue {observed_status_during_publish}"
    )
    assert db.store["scheduled_jobs"][0]["status"] == "completed"


# --- AD-13.2: arranque con job running -> publish_uncertain, sin republicar ---


@pytest.mark.parametrize("scheduled_at", [_ago(10), _in(30)], ids=["pasado", "futuro"])
def test_startup_resolves_running_job_to_publish_uncertain_before_restore(
    monkeypatch, scheduled_at
):
    """Al arrancar (activo), un job `running` con post `scheduled` pasa a `publish_uncertain`
    con aviso y sin restaurar ni republicar el job (aunque scheduled_at sea futuro)."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")

    post_id = 702
    db = _db(
        [_post(post_id, scheduled_at, status="scheduled")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "running",
                "scheduled_time": scheduled_at,
                "retry_count": 0,
                "max_retries": 3,
            }
        ],
    )
    aps = _FakeAPScheduler()
    tg = MagicMock()
    tg.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=aps),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.telegram_service.TelegramService", return_value=tg),
    ):
        ps_mod.PostScheduler()

    post = db.store["posts"][0]
    job = db.store["scheduled_jobs"][0]
    assert post["status"] == "publish_uncertain"
    assert job["status"] == "failed"
    assert f"post_{post_id}" not in aps.jobs
    assert aps.added == []
    tg.send_status_notification.assert_awaited_once()
    call = tg.send_status_notification.await_args
    status_arg = call.args[2] if len(call.args) >= 3 else call.kwargs.get("status")
    assert status_arg == "publish_uncertain"


def test_startup_ignores_running_job_if_post_already_published(monkeypatch):
    """Si el post ya quedó `published` antes del reinicio, no se degrada a `publish_uncertain`."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")

    post_id = 703
    db = _db(
        [_post(post_id, _ago(10), status="published")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "running",
                "scheduled_time": _ago(10),
            }
        ],
    )
    aps = _FakeAPScheduler()
    tg = MagicMock()
    tg.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=aps),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.telegram_service.TelegramService", return_value=tg),
    ):
        ps_mod.PostScheduler()

    assert db.store["posts"][0]["status"] == "published"
    tg.send_status_notification.assert_not_awaited()


def test_passive_startup_does_not_resolve_running_jobs(monkeypatch):
    """En modo pasivo (SCHEDULER_ENABLED=false), no se resuelve ningún job running."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")

    post_id = 704
    db = _db(
        [_post(post_id, _ago(10), status="scheduled")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "running",
                "scheduled_time": _ago(10),
            }
        ],
    )
    tg = MagicMock()
    tg.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.telegram_service.TelegramService", return_value=tg),
    ):
        ps_mod.PostScheduler()

    assert db.store["posts"][0]["status"] == "scheduled"
    assert db.store["scheduled_jobs"][0]["status"] == "running"
    tg.send_status_notification.assert_not_awaited()


# --- AD-13.2: barrido ignora jobs running y conserva retry_count -----------------


@pytest.mark.parametrize("minutes_late", [40, 300])
def test_sweep_ignores_post_with_running_job_and_preserves_retry_count(monkeypatch, minutes_late):
    """Mientras `publish_post_job` corre, APScheduler ya no tiene el DateTrigger; el barrido
    no debe reprogramarlo ni marcarlo fallido ni reiniciar `retry_count`."""
    post_id = 705
    db = _db(
        [_post(post_id, _ago(minutes_late), status="scheduled")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "running",
                "scheduled_time": _ago(minutes_late),
                "retry_count": 2,
                "max_retries": 3,
            }
        ],
    )
    scheduler, aps = _build_scheduler_no_restore(monkeypatch, db)
    tg = MagicMock()
    tg.send_overdue_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.TelegramService", return_value=tg),
        patch.object(ps_mod.PostScheduler, "schedule_post") as spy_schedule,
    ):
        scheduler.sweep_overdue_posts()

    spy_schedule.assert_not_called()
    assert db.store["posts"][0]["status"] == "scheduled"
    assert db.store["scheduled_jobs"][0]["status"] == "running"
    assert db.store["scheduled_jobs"][0]["retry_count"] == 2
    assert aps.added == []
    tg.send_overdue_notification.assert_not_awaited()


# --- AD-13.5: fallo de Telegram -> OVERDUE_UNNOTIFIED y reenvío único ----------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_response",
    [
        _http_resp(502, {"ok": False, "description": "Bad Gateway"}),
        _http_resp(200, {"ok": False, "description": "Forbidden: bot was blocked"}),
    ],
)
async def test_send_overdue_notification_fails_when_telegram_rejects(bad_response):
    db = _db([_post(706, _ago(300), status="failed")])
    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=bad_response),
    ):
        raised = False
        result = None
        try:
            result = await TelegramService().send_overdue_notification(
                CHAT_ID, 706, "10/12 08:00", 5.0
            )
        except Exception:
            raised = True

    assert raised or result is False


def test_failed_telegram_sets_overdue_unnotified_and_resends_once_on_next_sweep(monkeypatch):
    """Falla Telegram en el primer barrido → OVERDUE_UNNOTIFIED; en el segundo se envía
    una sola vez y pasa a OVERDUE; el tercero no reenvía."""
    post_id = 707
    db = _db(
        [_post(post_id, _ago(300), status="scheduled")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "pending",
                "scheduled_time": _ago(300),
                "retry_count": 0,
                "max_retries": 3,
            }
        ],
    )
    scheduler, _ = _build_scheduler_no_restore(monkeypatch, db)

    responses = iter(
        [
            _http_resp(500, {"ok": False, "description": "Internal Server Error"}),
            _http_resp(200, {"ok": True, "result": {"message_id": 1}}),
        ]
    )

    async def fake_post(*_a, **_kw):
        return next(responses)

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("httpx.AsyncClient.post", side_effect=fake_post) as mock_post,
    ):
        # 1er barrido: Telegram falla
        scheduler.sweep_overdue_posts()
        assert db.store["posts"][0]["status"] == "failed"
        assert db.store["scheduled_jobs"][0]["error_message"] == "OVERDUE_UNNOTIFIED"
        assert mock_post.call_count == 1

        # 2o barrido: Telegram responde ok → pasa a OVERDUE
        scheduler.sweep_overdue_posts()
        assert db.store["scheduled_jobs"][0]["error_message"] == "OVERDUE"
        assert mock_post.call_count == 2

        # 3er barrido: ya notificado, no vuelve a enviar
        scheduler.sweep_overdue_posts()
        assert mock_post.call_count == 2


def test_overdue_unnotified_does_not_resend_if_user_already_resolved_post(monkeypatch):
    post_id = 708
    db = _db(
        [_post(post_id, _ago(300), status="draft")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "failed",
                "error_message": "OVERDUE_UNNOTIFIED",
                "scheduled_time": _ago(300),
            }
        ],
    )
    scheduler, _ = _build_scheduler_no_restore(monkeypatch, db)

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post,
    ):
        scheduler.sweep_overdue_posts()

    mock_post.assert_not_called()


# --- AD-13.5: post sin media -> el aviso indica el motivo ----------------------


def test_overdue_post_without_media_sends_notice_with_missing_media_reason(monkeypatch):
    post_id = 709
    db = _db([_post(post_id, _ago(40), status="scheduled", media=False)])
    scheduler, _ = _build_scheduler_no_restore(monkeypatch, db)

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            return_value=_http_resp(200, {"ok": True}),
        ) as mock_post,
    ):
        scheduler.sweep_overdue_posts()

    assert db.store["posts"][0]["status"] == "failed"
    assert mock_post.call_count == 1
    sent_text = (mock_post.call_args.kwargs.get("json") or {}).get("text", "").lower()
    assert any(
        word in sent_text for word in ("archivo", "media", "imagen", "vídeo", "video", "foto")
    ), f"El aviso de post sin media debe indicar el motivo; texto recibido: {sent_text!r}"


# --- AD-13.6: «Reprogramar» quita el teclado antes de pedir la fecha ------------


@pytest.mark.asyncio
async def test_reschedule_button_removes_keyboard_before_asking_for_date():
    post_id = 710
    db = _db([_post(post_id, _ago(300), status="failed")])
    cb = TelegramCallbackQuery.model_validate(
        {
            "id": "cb-rs",
            "from": {"id": int(CHAT_ID), "is_bot": False, "first_name": "T"},
            "message": {
                "message_id": 100,
                "chat": {"id": int(CHAT_ID), "type": "private"},
                "date": 1700000000,
                "text": "Aviso",
            },
            "data": f"ov:{post_id}:rs",
        }
    )

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch(
            "httpx.AsyncClient.post",
            new_callable=AsyncMock,
            return_value=_http_resp(200, {"ok": True}),
        ) as mock_post,
    ):
        await TelegramService().handle_callback_query(cb)

    calls = [
        (str(c.args[0]), c.kwargs.get("json") or {})
        for c in mock_post.call_args_list
        if "answerCallbackQuery" not in str(c.args[0])
    ]
    edit_indices = [
        i
        for i, (url, payload) in enumerate(calls)
        if ("editMessageText" in url or "editMessageReplyMarkup" in url)
        and payload.get("message_id") == 100
        and not (payload.get("reply_markup") or {}).get("inline_keyboard")
    ]
    ask_indices = [
        i
        for i, (url, payload) in enumerate(calls)
        if "sendMessage" in url and f"#ovdate_{post_id}" in (payload.get("text") or "")
    ]
    assert edit_indices, f"Debe quitar el teclado del mensaje 100; llamadas: {calls}"
    assert ask_indices, f"Debe pedir la fecha con #ovdate_{post_id}; llamadas: {calls}"
    assert edit_indices[0] < ask_indices[0], "El teclado debe quitarse antes de pedir la fecha"
    assert db.store["posts"][0]["status"] == "failed"
