"""Tests adversariales AD-14.9 desde specs/publicaciones-atrasadas/spec.md
(escenario «Programar un post que se está publicando»).

Invariantes:
- Mientras un post tiene una fila `running` en `scheduled_jobs`:
  - `schedule_post` y `reschedule_post` lanzan `PublicationInProgress` (que NO hereda de
    `ValueError`), y ni `schedule_post`, ni `reschedule_post`, ni `cancel_scheduled_post`
    (que devuelve `False`) borran o modifican la fila, el post ni el job de APScheduler.
- Con «Publicar ahora» en vuelo:
  - Pulsar `ov:<id>:pn` o responder `#ovdate_<id>` con fecha válida contesta que el post se
    está publicando, no lo deja `scheduled` y el post se publica una sola vez.
  - `PUT /api/posts/{id}` con `status=scheduled` responde 409 antes de escribir en BD ni
    subir o borrar archivos en Storage, y el post se publica una sola vez.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from apscheduler.jobstores.base import JobLookupError
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import TelegramCallbackQuery, TelegramMessage, User
from services.post_publish_service import publish_post_now
from services.scheduler import post_scheduler as ps_mod
from services.telegram_service import TelegramService
from tests.conftest import PNG_BYTES
from tests.fake_supabase import FakeSupabase, _Query

ACCOUNT_ID = 7
USER_ID = "user-ad14-9"
USER = User(id=USER_ID, email="ad14_9@example.com")
CHAT_ID = "999"


class _SweepQuery(_Query):
    def lt(self, col, val):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col, val):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self


class _ReservationDB(FakeSupabase):
    def table(self, name: str):
        return _SweepQuery(self.store, name)


class _FakeAPScheduler:
    def __init__(self, live_ids=()):
        self.jobs: Dict[str, MagicMock] = {jid: MagicMock(id=jid) for jid in live_ids}
        self.added: List[str] = []
        self.removed: List[str] = []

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
        self.removed.append(job_id)
        del self.jobs[job_id]

    def start(self):
        pass

    def add_listener(self, *_a, **_kw):
        pass


def _ago(minutes: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def _in(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _db(posts, jobs=None) -> _ReservationDB:
    return _ReservationDB(
        {
            "posts": posts,
            "scheduled_jobs": jobs or [],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": USER_ID,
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
    post_id: int,
    status: str = "scheduled",
    scheduled_at: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "id": post_id,
        "user_id": USER_ID,
        "status": status,
        "scheduled_at": scheduled_at,
        "media_url": f"https://cdn.test/posts/{post_id}.jpg",
        "drive_file_id": None,
        "content": f"Contenido {post_id}",
        "post_type": "post",
        "content_format": "post",
        "instagram_account_id": ACCOUNT_ID,
        "created_at": "2026-12-01T10:00:00",
    }


def _running_job(post_id: int, scheduled_time: str) -> Dict[str, Any]:
    return {
        "id": 1,
        "job_id": f"post_{post_id}",
        "job_type": "publish_post",
        "post_id": post_id,
        "status": "running",
        "scheduled_time": scheduled_time,
        "retry_count": 0,
        "max_retries": 3,
    }


def _build_scheduler(monkeypatch, db: _ReservationDB, aps: Optional[_FakeAPScheduler] = None):
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")
    aps = aps or _FakeAPScheduler()
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=aps),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch.object(ps_mod.PostScheduler, "_resolve_interrupted_publications"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
    ):
        scheduler = ps_mod.PostScheduler()
    scheduler.scheduler = aps
    scheduler.supabase = db
    return scheduler, aps


def _tg_ok_resp() -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.text = "{}"
    resp.json.return_value = {"ok": True, "result": {"message_id": 501}}
    return resp


def _ov_cb(post_id: int, action: str) -> TelegramCallbackQuery:
    return TelegramCallbackQuery.model_validate(
        {
            "id": "cb-ad14-9",
            "from": {"id": int(CHAT_ID), "is_bot": False, "first_name": "T"},
            "message": {
                "message_id": 100,
                "chat": {"id": int(CHAT_ID), "type": "private"},
                "date": 1700000000,
                "text": "Aviso post atrasado",
            },
            "data": f"ov:{post_id}:{action}",
        }
    )


def _ov_reply(post_id: int, text: str) -> TelegramMessage:
    return TelegramMessage.model_validate(
        {
            "message_id": 201,
            "chat": {"id": int(CHAT_ID), "type": "private"},
            "date": 1700000100,
            "text": text,
            "reply_to_message": {
                "message_id": 200,
                "chat": {"id": int(CHAT_ID), "type": "private"},
                "date": 1700000050,
                "text": f"Escribe la fecha\n\n#ovdate_{post_id}",
            },
        }
    )


def _tg_texts(mock_post) -> List[str]:
    texts = []
    for call in mock_post.call_args_list:
        url = str(call.args[0]) if call.args else ""
        if "answerCallbackQuery" in url:
            continue
        payload = call.kwargs.get("json") or {}
        if payload.get("text"):
            texts.append(payload["text"])
    return texts


# --- Métodos de PostScheduler con una fila `running` ----------------------------


def test_schedule_post_raises_publication_in_progress_and_leaves_everything_untouched(monkeypatch):
    post_id = 901
    initial_time = _ago(30)
    db = _db(
        [_post(post_id, status="failed", scheduled_at=initial_time)],
        jobs=[_running_job(post_id, initial_time)],
    )
    aps = _FakeAPScheduler(live_ids=[f"post_{post_id}"])
    scheduler, _ = _build_scheduler(monkeypatch, db, aps=aps)

    exc_cls = getattr(ps_mod, "PublicationInProgress", None)
    assert exc_cls is not None and issubclass(exc_cls, Exception)
    assert not issubclass(exc_cls, ValueError), (
        "PublicationInProgress no debe heredar de ValueError (el barrido traduce ValueError a failed)"
    )

    new_time = datetime.now(timezone.utc) + timedelta(hours=2)
    with pytest.raises(exc_cls):
        scheduler.schedule_post(post_id, new_time)

    assert len(db.store["scheduled_jobs"]) == 1
    assert db.store["scheduled_jobs"][0]["status"] == "running"
    assert db.store["scheduled_jobs"][0]["scheduled_time"] == initial_time
    assert db.store["posts"][0]["status"] == "failed"
    assert db.store["posts"][0]["scheduled_at"] == initial_time
    assert aps.added == []
    assert aps.removed == []
    assert aps.get_job(f"post_{post_id}") is not None


@pytest.mark.parametrize("post_status", ["scheduled", "draft", "failed"])
def test_reschedule_post_raises_publication_in_progress_and_leaves_everything_untouched(
    monkeypatch, post_status
):
    post_id = 902
    initial_time = _in(20)
    db = _db(
        [_post(post_id, status=post_status, scheduled_at=initial_time)],
        jobs=[_running_job(post_id, initial_time)],
    )
    aps = _FakeAPScheduler(live_ids=[f"post_{post_id}"])
    scheduler, _ = _build_scheduler(monkeypatch, db, aps=aps)

    exc_cls = getattr(ps_mod, "PublicationInProgress", None)
    assert exc_cls is not None and issubclass(exc_cls, Exception)
    assert not issubclass(exc_cls, ValueError)

    new_time = datetime.now(timezone.utc) + timedelta(hours=4)
    with pytest.raises(exc_cls):
        scheduler.reschedule_post(post_id, new_time)

    assert len(db.store["scheduled_jobs"]) == 1
    assert db.store["scheduled_jobs"][0]["status"] == "running"
    assert db.store["scheduled_jobs"][0]["scheduled_time"] == initial_time
    assert db.store["posts"][0]["status"] == post_status
    assert db.store["posts"][0]["scheduled_at"] == initial_time
    assert aps.added == []
    assert aps.removed == []
    assert aps.get_job(f"post_{post_id}") is not None


@pytest.mark.parametrize("post_status", ["scheduled", "draft"])
def test_cancel_scheduled_post_returns_false_when_running_and_touches_nothing(
    monkeypatch, post_status
):
    post_id = 903
    initial_time = _in(20)
    db = _db(
        [_post(post_id, status=post_status, scheduled_at=initial_time)],
        jobs=[_running_job(post_id, initial_time)],
    )
    aps = _FakeAPScheduler(live_ids=[f"post_{post_id}"])
    scheduler, _ = _build_scheduler(monkeypatch, db, aps=aps)

    result = scheduler.cancel_scheduled_post(post_id)

    assert result is False
    assert len(db.store["scheduled_jobs"]) == 1
    assert db.store["scheduled_jobs"][0]["status"] == "running"
    assert db.store["posts"][0]["status"] == post_status
    assert aps.removed == []
    assert aps.get_job(f"post_{post_id}") is not None


# --- «Publicar ahora» en vuelo + Telegram ov:pn / #ovdate_ ------------------


def test_publish_now_in_flight_plus_telegram_ov_pn_replies_publishing_and_publishes_once(
    monkeypatch,
):
    post_id = 904
    overdue_at = _ago(300)
    db = _db([_post(post_id, status="failed", scheduled_at=overdue_at)])
    _, aps = _build_scheduler(monkeypatch, db)

    tg_post_mock = AsyncMock(return_value=_tg_ok_resp())
    observed_status_after_tg: List[str] = []

    def fake_publish(**_kw):
        with (
            patch("services.telegram_service.get_supabase_admin_client", return_value=db),
            patch("services.account_timezone.get_supabase_admin_client", return_value=db),
            patch("services.telegram_service.scheduling_enabled", return_value=True),
            patch("httpx.AsyncClient.post", tg_post_mock),
        ):
            asyncio.run(TelegramService().handle_callback_query(_ov_cb(post_id, "pn")))
        observed_status_after_tg.append(db.store["posts"][0]["status"])
        return {"id": "ig-904", "permalink": "https://instagram.com/p/904"}

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = fake_publish

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        res = publish_post_now(post_id, USER, db)

    assert res.instagram_post_id == "ig-904"
    assert publisher.publish_post.call_count == 1
    assert observed_status_after_tg == ["failed"]
    assert aps.added == []
    assert db.store["posts"][0]["status"] == "published"
    assert db.store["scheduled_jobs"][0]["status"] == "completed"
    texts = _tg_texts(tg_post_mock)
    assert texts and any("publicando" in t.lower() for t in texts), (
        f"Telegram debe avisar que el post se está publicando; textos: {texts}"
    )


def test_publish_now_in_flight_plus_telegram_ovdate_replies_publishing_and_publishes_once(
    monkeypatch,
):
    post_id = 905
    overdue_at = _ago(300)
    db = _db([_post(post_id, status="failed", scheduled_at=overdue_at)])
    _, aps = _build_scheduler(monkeypatch, db)

    tg_post_mock = AsyncMock(return_value=_tg_ok_resp())
    future_local = datetime.now(timezone.utc) + timedelta(days=2)
    observed_status_after_tg: List[str] = []
    observed_sched_after_tg: List[Optional[str]] = []

    def fake_publish(**_kw):
        with (
            patch("services.telegram_service.get_supabase_admin_client", return_value=db),
            patch("services.account_timezone.get_supabase_admin_client", return_value=db),
            patch("services.telegram_service.scheduling_enabled", return_value=True),
            patch("httpx.AsyncClient.post", tg_post_mock),
        ):
            asyncio.run(
                TelegramService().handle_message(
                    _ov_reply(post_id, future_local.strftime("%d/%m %H:%M"))
                )
            )
        observed_status_after_tg.append(db.store["posts"][0]["status"])
        observed_sched_after_tg.append(db.store["posts"][0]["scheduled_at"])
        return {"id": "ig-905", "permalink": "https://instagram.com/p/905"}

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = fake_publish

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        res = publish_post_now(post_id, USER, db)

    assert res.instagram_post_id == "ig-905"
    assert publisher.publish_post.call_count == 1
    assert observed_status_after_tg == ["failed"]
    assert observed_sched_after_tg == [overdue_at]
    assert aps.added == []
    assert db.store["posts"][0]["status"] == "published"
    assert db.store["scheduled_jobs"][0]["status"] == "completed"
    texts = _tg_texts(tg_post_mock)
    assert texts and any("publicando" in t.lower() for t in texts), (
        f"Telegram debe avisar que el post se está publicando; textos: {texts}"
    )


# --- «Publicar ahora» en vuelo + PUT /api/posts con status=scheduled --------


def test_publish_now_in_flight_plus_put_scheduled_returns_409_without_saving_or_uploading(
    monkeypatch,
):
    post_id = 906
    original_url = f"https://cdn.test/posts/{post_id}.jpg"
    db = _db([_post(post_id, status="draft", scheduled_at=None)])
    _, aps = _build_scheduler(monkeypatch, db)

    fake_admin = MagicMock()
    fake_admin.table.side_effect = db.table
    fake_admin.storage = MagicMock()
    fake_admin.storage.from_.return_value.get_public_url.return_value = (
        "https://cdn.test/posts/nuevo.jpg"
    )

    async def _user():
        return USER

    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_user_supabase_client] = lambda: db

    put_responses = []
    observed_mid_flight = []

    def fake_publish(**_kw):
        future_iso = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
        with (
            patch("routes.posts_routes.admin_supabase", fake_admin),
            patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        ):
            resp = TestClient(app).put(
                f"/api/posts/{post_id}",
                data={
                    "content": "Caption cambiado en vuelo",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": future_iso,
                    "instagram_account_id": str(ACCOUNT_ID),
                },
                files={"media_file": ("nuevo.jpg", PNG_BYTES, "image/jpeg")},
            )
        put_responses.append(resp)
        observed_mid_flight.append(dict(db.store["posts"][0]))
        return {"id": "ig-906", "permalink": "https://instagram.com/p/906"}

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = fake_publish

    try:
        with (
            patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
            patch("database.supabase_client.get_supabase_admin_client", return_value=db),
            patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        ):
            res = publish_post_now(post_id, USER, db)
    finally:
        for dep, prev in ((get_current_user, prev_user), (get_user_supabase_client, prev_db)):
            if prev is None:
                app.dependency_overrides.pop(dep, None)
            else:
                app.dependency_overrides[dep] = prev

    assert len(put_responses) == 1
    assert put_responses[0].status_code == 409, put_responses[0].text
    fake_admin.storage.from_.return_value.upload.assert_not_called()
    fake_admin.storage.from_.return_value.remove.assert_not_called()
    assert observed_mid_flight[0]["content"] == f"Contenido {post_id}"
    assert observed_mid_flight[0]["status"] == "draft"
    assert observed_mid_flight[0]["scheduled_at"] is None
    assert observed_mid_flight[0]["media_url"] == original_url
    assert aps.added == []
    assert publisher.publish_post.call_count == 1
    assert res.instagram_post_id == "ig-906"
    assert db.store["posts"][0]["status"] == "published"
    assert db.store["scheduled_jobs"][0]["status"] == "completed"
