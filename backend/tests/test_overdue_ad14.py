"""Tests adversariales AD-14.1, AD-14.5, AD-14.6 y AD-14.7 desde specs/publicaciones-atrasadas/spec.md.

Invariantes:
- «Publicar ahora» reserva el post en `scheduled_jobs` (`status='running'`) antes de
  llamar a Instagram, de modo que un barrido concurrente no lo reprograma y una
  segunda petición simultánea recibe 409.
- Al terminar «Publicar ahora»: éxito → `completed`; incierto → `failed` (sin fila
  `running`); error normal o cupo → vuelve a su estado y job anteriores (o `failed` si
  no existía fila), reponiendo el job en APScheduler si su hora es futura.
- `PostScheduler` llamado durante su propia inicialización (`scheduler.start()`) no
  vuelve a inicializarse ni resuelve publicaciones que acaban de empezar.
- Un aviso `OVERDUE_UNNOTIFIED` deja de reintentarse pasadas 24 h desde `completed_at`
  y pasa a `OVERDUE` manteniendo el post en `failed`.
- `startup_event` construye `PostScheduler` fuera del hilo del event loop.
"""

import asyncio
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from apscheduler.jobstores.base import JobLookupError
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app, startup_event
from models.schemas import User
from services.post_publish_service import PublishedButNotSaved, publish_post_now
from services.publisher.instagram_publisher import InstagramPublishError, InstagramPublishUncertain
from services.scheduler import post_scheduler as ps_mod
from tests.fake_supabase import FakeSupabase, _Query

ACCOUNT_ID = 1
USER_ID = "user-ad14-1"
USER = User(id=USER_ID, email="ad14@example.com")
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


def _db(posts, jobs=None) -> _SweepDB:
    return _SweepDB(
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
    scheduled_at: Optional[str],
    status: str = "scheduled",
) -> Dict[str, Any]:
    return {
        "id": post_id,
        "user_id": USER_ID,
        "status": status,
        "scheduled_at": scheduled_at,
        "media_url": f"https://cdn.test/{post_id}.jpg",
        "drive_file_id": None,
        "content": f"Post {post_id}",
        "post_type": "post",
        "content_format": "post",
        "instagram_account_id": ACCOUNT_ID,
    }


def _build_scheduler_no_restore(
    monkeypatch,
    db: _SweepDB,
    aps: Optional[_FakeAPScheduler] = None,
    active: bool = True,
):
    monkeypatch.setenv("SCHEDULER_ENABLED", "true" if active else "false")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")
    aps = aps or _FakeAPScheduler()
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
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


# --- AD-14.1: Reserva en «Publicar ahora» ----------------------------------------


def test_sweep_during_publish_now_does_not_schedule_or_double_publish(monkeypatch):
    """El barrido que pasa mientras «Publicar ahora» está enviando no programa el post."""
    post_id = 801
    db = _db(
        [_post(post_id, _ago(40), status="scheduled")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "pending",
                "scheduled_time": _ago(40),
                "retry_count": 0,
                "max_retries": 3,
            }
        ],
    )
    # Sin job vivo en APScheduler (escenario típico de post atrasado tras reinicio)
    scheduler, aps = _build_scheduler_no_restore(monkeypatch, db, aps=_FakeAPScheduler())

    observed_job_statuses: List[str] = []

    def fake_publish(**_kw):
        rows = [j for j in db.store["scheduled_jobs"] if j["post_id"] == post_id]
        observed_job_statuses.extend(r["status"] for r in rows)
        with (
            patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
            patch("services.telegram_service.TelegramService"),
        ):
            scheduler.sweep_overdue_posts()
        return {"id": "ig-801", "permalink": "https://instagram.com/p/801"}

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = fake_publish

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        res = publish_post_now(post_id, USER, db)

    assert res.instagram_post_id == "ig-801"
    assert observed_job_statuses == ["running"]
    assert publisher.publish_post.call_count == 1
    assert aps.added == []
    assert db.store["posts"][0]["status"] == "published"
    assert all(j["status"] != "running" for j in db.store["scheduled_jobs"])
    assert db.store["scheduled_jobs"][0]["status"] == "completed"


def test_concurrent_publish_now_gets_409_and_does_not_call_instagram_twice(monkeypatch):
    """Un segundo «Publicar ahora» simultáneo recibe 409 y solo publica una vez."""
    post_id = 802
    db = _db([_post(post_id, None, status="draft")])
    _build_scheduler_no_restore(monkeypatch, db, aps=_FakeAPScheduler())

    second_error: List[HTTPException] = []
    calls = 0

    def fake_publish(**_kw):
        nonlocal calls
        calls += 1
        # Segunda petición concurrente mientras la primera sigue enviando
        if calls == 1:
            try:
                publish_post_now(post_id, USER, db)
            except HTTPException as exc:
                second_error.append(exc)
        return {"id": "ig-802", "permalink": "https://instagram.com/p/802"}

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = fake_publish

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        res = publish_post_now(post_id, USER, db)

    assert res.instagram_post_id == "ig-802"
    assert len(second_error) == 1
    assert second_error[0].status_code == 409
    assert publisher.publish_post.call_count == 1
    assert all(j["status"] != "running" for j in db.store["scheduled_jobs"])


def test_publish_now_route_returns_409_when_job_is_already_running(monkeypatch):
    """Si ya existe una fila `running`, POST /api/posts/{id}/publish responde 409 sin publicar."""
    post_id = 803
    db = _db([_post(post_id, _in(30), status="scheduled")])
    _build_scheduler_no_restore(monkeypatch, db)
    db.store["scheduled_jobs"].append(
        {
            "id": 1,
            "job_id": f"post_{post_id}",
            "post_id": post_id,
            "status": "running",
            "scheduled_time": _in(30),
        }
    )

    async def _user():
        return USER

    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        publisher = MagicMock()
        publisher.get_publishing_quota.return_value = None
        publisher.publish_post.return_value = {
            "id": "ig-803",
            "permalink": "https://instagram.com/p/803",
        }
        with (
            patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
            patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        ):
            resp = TestClient(app).post(f"/api/posts/{post_id}/publish")
        assert resp.status_code == 409
        publisher.get_publishing_quota.assert_not_called()
        publisher.publish_post.assert_not_called()
        assert db.store["scheduled_jobs"][0]["status"] == "running"
    finally:
        for dep, prev in ((get_current_user, prev_user), (get_user_supabase_client, prev_db)):
            if prev is None:
                app.dependency_overrides.pop(dep, None)
            else:
                app.dependency_overrides[dep] = prev


@pytest.mark.parametrize("prev_status", ["pending", "retrying", "deferred_quota"])
def test_publish_now_normal_error_restores_previous_job_and_future_apscheduler_job(
    monkeypatch, prev_status
):
    """Tras un error normal de Instagram, el post y su job vuelven al estado anterior y se
    repone el job en APScheduler si la hora programada es futura."""
    post_id = 804
    future = _in(45)
    db = _db(
        [_post(post_id, future, status="scheduled")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": prev_status,
                "scheduled_time": future,
                "retry_count": 1 if prev_status == "retrying" else 0,
                "max_retries": 3,
            }
        ],
    )
    aps = _FakeAPScheduler(live_ids=[f"post_{post_id}"])
    _build_scheduler_no_restore(monkeypatch, db, aps=aps)

    saw_aps_removed = []

    def fake_publish(**_kw):
        saw_aps_removed.append(aps.get_job(f"post_{post_id}") is None)
        raise InstagramPublishError("Error temporal de Instagram")

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = fake_publish

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        with pytest.raises(HTTPException) as exc_info:
            publish_post_now(post_id, USER, db)

    assert exc_info.value.status_code == 502
    assert saw_aps_removed == [True]
    assert db.store["posts"][0]["status"] == "scheduled"
    assert db.store["scheduled_jobs"][0]["status"] == prev_status
    assert aps.get_job(f"post_{post_id}") is not None


def test_publish_now_normal_error_without_prior_job_leaves_failed_not_running(monkeypatch):
    """Si el post no tenía fila en `scheduled_jobs`, tras un error normal la fila creada
    pasa a `failed` y nunca queda en `running`."""
    post_id = 805
    db = _db([_post(post_id, None, status="draft")])
    _build_scheduler_no_restore(monkeypatch, db)

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = InstagramPublishError("Fallo de prueba")

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        with pytest.raises(HTTPException) as exc_info:
            publish_post_now(post_id, USER, db)

    assert exc_info.value.status_code == 502
    assert db.store["posts"][0]["status"] == "draft"
    assert len(db.store["scheduled_jobs"]) == 1
    assert db.store["scheduled_jobs"][0]["job_id"] == f"post_{post_id}"
    assert db.store["scheduled_jobs"][0]["scheduled_time"] is not None
    assert db.store["scheduled_jobs"][0]["status"] == "failed"


def test_publish_now_quota_exceeded_leaves_no_running_row_and_preserves_prior_job(monkeypatch):
    """Si el cupo diario está agotado, no queda fila `running` y el job anterior se conserva."""
    post_id = 806
    future = _in(60)
    db = _db(
        [_post(post_id, future, status="scheduled")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "pending",
                "scheduled_time": future,
                "retry_count": 0,
                "max_retries": 3,
            }
        ],
    )
    aps = _FakeAPScheduler(live_ids=[f"post_{post_id}"])
    _build_scheduler_no_restore(monkeypatch, db, aps=aps)

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = {"quota_usage": 100, "quota_total": 100}

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        res = publish_post_now(post_id, USER, db)

    assert isinstance(res, JSONResponse)
    assert res.status_code == 429
    publisher.publish_post.assert_not_called()
    assert db.store["posts"][0]["status"] == "scheduled"
    assert db.store["scheduled_jobs"][0]["status"] == "pending"
    assert aps.get_job(f"post_{post_id}") is not None


@pytest.mark.parametrize("has_prior_job", [True, False])
@pytest.mark.parametrize("outcome", ["success", "uncertain"])
def test_publish_now_success_or_uncertain_never_leaves_running_row(
    monkeypatch, has_prior_job, outcome
):
    """Tras éxito (`completed`) o resultado incierto (`failed`), nunca queda una fila `running`."""
    post_id = 807
    future = _in(45)
    jobs = (
        [
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "pending",
                "scheduled_time": future,
                "retry_count": 0,
                "max_retries": 3,
            }
        ]
        if has_prior_job
        else []
    )
    db = _db(
        [
            _post(
                post_id,
                future if has_prior_job else None,
                status="scheduled" if has_prior_job else "draft",
            )
        ],
        jobs=jobs,
    )
    aps = _FakeAPScheduler(live_ids=[f"post_{post_id}"] if has_prior_job else ())
    _build_scheduler_no_restore(monkeypatch, db, aps=aps)

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    if outcome == "success":
        publisher.publish_post.return_value = {
            "id": "ig-807",
            "permalink": "https://instagram.com/p/807",
        }
    else:
        publisher.publish_post.side_effect = InstagramPublishUncertain("timeout")

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("database.supabase_client.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
    ):
        if outcome == "success":
            publish_post_now(post_id, USER, db)
        else:
            with pytest.raises(PublishedButNotSaved):
                publish_post_now(post_id, USER, db)

    assert len(db.store["scheduled_jobs"]) == 1
    row = db.store["scheduled_jobs"][0]
    assert row["job_id"] == f"post_{post_id}"
    assert row["scheduled_time"] is not None
    assert row["status"] != "running"
    if outcome == "success":
        assert db.store["posts"][0]["status"] == "published"
        assert row["status"] == "completed"
    else:
        assert db.store["posts"][0]["status"] == "publish_uncertain"
        assert row["status"] == "failed"
        assert aps.get_job(f"post_{post_id}") is None


# --- AD-14.6: Singleton sin reinicialización durante start() --------------------


def test_post_scheduler_called_during_init_does_not_reinitialize(monkeypatch):
    """Si un job vencido corre durante `scheduler.start()` y llama a `PostScheduler()`,
    no debe reinicializarse ni marcar su propio job `running` como interrumpido."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")

    post_id = 808
    db = _db(
        [_post(post_id, _ago(1), status="scheduled")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "pending",
                "scheduled_time": _ago(1),
            }
        ],
    )

    aps = _FakeAPScheduler()
    tg = MagicMock()
    tg.send_status_notification = AsyncMock()

    start_calls = 0

    def start_triggers_reentrant_job():
        nonlocal start_calls
        start_calls += 1
        if start_calls == 1:
            # Simula que APScheduler dispara el job vencido nada más arrancar y ese job
            # accede a PostScheduler() mientras marca su fila como `running`.
            db.store["scheduled_jobs"][0]["status"] = "running"
            ps_mod.PostScheduler()

    aps.start = start_triggers_reentrant_job

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=aps) as mock_bg,
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.telegram_service.TelegramService", return_value=tg),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs") as mock_restore,
    ):
        ps_mod.PostScheduler()

    assert mock_bg.call_count == 1
    assert mock_restore.call_count == 1
    assert db.store["posts"][0]["status"] == "scheduled"
    assert db.store["scheduled_jobs"][0]["status"] == "running"
    tg.send_status_notification.assert_not_awaited()


# --- AD-14.7: Límite de 24 h en el reenvío de OVERDUE_UNNOTIFIED ---------------


def test_overdue_unnotified_stops_retrying_after_24_hours(monkeypatch):
    """Pasadas 24 h desde `completed_at`, `OVERDUE_UNNOTIFIED` pasa a `OVERDUE` sin enviar
    aviso y el post sigue `failed`."""
    post_id = 809
    db = _db(
        [_post(post_id, _ago(300), status="failed")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "failed",
                "error_message": "OVERDUE_UNNOTIFIED",
                "scheduled_time": _ago(300),
                "completed_at": _ago(25 * 60),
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
    assert db.store["posts"][0]["status"] == "failed"
    assert db.store["scheduled_jobs"][0]["error_message"] == "OVERDUE"


def test_overdue_unnotified_still_retries_before_24_hours(monkeypatch):
    """Antes de cumplir 24 h desde `completed_at`, el aviso pendiente sigue reintentándose."""
    post_id = 810
    db = _db(
        [_post(post_id, _ago(300), status="failed")],
        jobs=[
            {
                "id": 1,
                "job_id": f"post_{post_id}",
                "post_id": post_id,
                "status": "failed",
                "error_message": "OVERDUE_UNNOTIFIED",
                "scheduled_time": _ago(300),
                "completed_at": _ago(23 * 60 + 50),
            }
        ],
    )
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

    assert mock_post.call_count == 1
    assert db.store["scheduled_jobs"][0]["error_message"] == "OVERDUE"


# --- AD-14.5: startup_event construye PostScheduler fuera del event loop -------


@pytest.mark.asyncio
async def test_startup_event_does_not_build_post_scheduler_on_event_loop_thread(monkeypatch):
    """`startup_event` debe construir `PostScheduler` en un hilo trabajador, nunca en el
    hilo del event loop."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.delenv("TELEGRAM_WEBHOOK_URL", raising=False)

    loop_thread_id = threading.get_ident()
    init_threads: List[int] = []

    def fake_scheduler_ctor():
        init_threads.append(threading.get_ident())
        return MagicMock()

    with (
        patch("services.scheduler.post_scheduler.PostScheduler", side_effect=fake_scheduler_ctor),
        patch("main._register_cron_jobs"),
        patch("main._startup_overdue_sweep"),
        patch("utils.graph_api.warn_if_outdated"),
    ):
        await startup_event()
        await asyncio.sleep(0)

    assert len(init_threads) == 1
    assert init_threads[0] != loop_thread_id, (
        "PostScheduler debe construirse con asyncio.to_thread fuera del hilo del event loop"
    )
