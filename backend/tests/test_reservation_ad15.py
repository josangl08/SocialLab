"""Tests adversariales AD-15 desde specs/publicaciones-atrasadas/spec.md.

Invariantes:
- (a) Si la fila de `scheduled_jobs` pasa a `running` por «Publicar ahora» después de que
  `publish_post_job` empiece y antes de su reserva, el job aborta sin llamar a Instagram,
  sin cambiar el post ni la fila `running` (una sola publicación en total).
- (b) Un post antiguo sin fila en `scheduled_jobs` sigue publicándose normalmente en
  `publish_post_job`.
- (c) Una reserva `running` que aparece durante `materialize_drive_media` de
  `schedule_post` sobrevive (no se borra ni se sustituye por `pending`), no se crea job
  en APScheduler y se lanza `PublicationInProgress`.
- (d) `PUT /api/posts/{id}` con `status=scheduled` cuando `schedule_post` lanza
  `PublicationInProgress` tras guardar responde 409 (no 500 ni 200).
- (e) Importar `mcp.run_servers` sin `SCHEDULER_ENABLED` en el entorno deja la
  programación desactivada (`scheduling_enabled() is False`).
"""

import os
import sys
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from apscheduler.jobstores.base import JobLookupError
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.post_publish_service import publish_post_now
from services.scheduler import post_scheduler as ps_mod
from tests.fake_supabase import FakeSupabase, _Query

ACCOUNT_ID = 7
USER_ID = "user-ad15"
USER = User(id=USER_ID, email="ad15@example.com")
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


def _db(posts: List[Dict[str, Any]], jobs: Optional[List[Dict[str, Any]]] = None) -> _ReservationDB:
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
                    "drive_folder_id": None,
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
    media_url: Optional[str] = None,
    drive_file_id: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "id": post_id,
        "user_id": USER_ID,
        "status": status,
        "scheduled_at": scheduled_at,
        "media_url": media_url,
        "drive_file_id": drive_file_id,
        "content": f"Contenido {post_id}",
        "post_type": "post",
        "content_format": "post",
        "instagram_account_id": ACCOUNT_ID,
        "created_at": "2026-12-01T10:00:00",
    }


def _job(
    post_id: int,
    status: str,
    scheduled_time: str,
    retry_count: int = 0,
) -> Dict[str, Any]:
    return {
        "id": 1,
        "job_id": f"post_{post_id}",
        "job_type": "publish_post",
        "post_id": post_id,
        "status": status,
        "scheduled_time": scheduled_time,
        "retry_count": retry_count,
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


# --- (a) Carrera entre publish_post_job y «Publicar ahora» --------------------


@pytest.mark.parametrize("initial_status", ["pending", "retrying", "deferred_quota"])
def test_publish_post_job_aborts_when_publish_now_reserves_before_job_claim(
    monkeypatch, initial_status
):
    """Si «Publicar ahora» pasa la fila a `running` después de que `publish_post_job`
    empiece y antes de su reserva, el job no llama a Instagram ni toca el post ni la fila."""
    post_id = 951
    sched_time = _ago(5)
    db = _db(
        [
            _post(
                post_id,
                status="scheduled",
                scheduled_at=sched_time,
                media_url=f"https://cdn.test/{post_id}.jpg",
            )
        ],
        jobs=[_job(post_id, status=initial_status, scheduled_time=sched_time, retry_count=1)],
    )
    _build_scheduler(monkeypatch, db)

    now_in_flight = threading.Event()
    release_now = threading.Event()
    now_errors: List[BaseException] = []

    now_publisher = MagicMock()
    now_publisher.get_publishing_quota.return_value = None

    def _now_publish(**_kw):
        now_in_flight.set()
        assert release_now.wait(timeout=5), "Timeout esperando a que termine publish_post_job"
        return {"id": f"ig-now-{post_id}", "permalink": f"https://instagram.com/p/now-{post_id}"}

    now_publisher.publish_post.side_effect = _now_publish

    job_publisher = MagicMock()
    job_publisher.get_publishing_quota.return_value = None
    job_publisher.publish_post.return_value = {
        "id": f"ig-job-{post_id}",
        "permalink": f"https://instagram.com/p/job-{post_id}",
    }

    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    def _run_publish_now():
        try:
            publish_post_now(post_id, USER, db)
        except BaseException as exc:  # pragma: no cover - recogido en assert
            now_errors.append(exc)

    now_thread = threading.Thread(target=_run_publish_now, daemon=True)

    def _job_publisher_factory():
        # Se dispara cuando publish_post_job ya empezó, justo antes de su update a `running`
        now_thread.start()
        assert now_in_flight.wait(timeout=5), "publish_post_now no llegó a reservar el post"
        return job_publisher

    post_after_job: Dict[str, Any] = {}
    job_after_job: Dict[str, Any] = {}

    try:
        with (
            patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
            patch(
                "services.scheduler.post_scheduler.InstagramPublisher",
                side_effect=_job_publisher_factory,
            ),
            patch("services.post_publish_service.InstagramPublisher", return_value=now_publisher),
            patch("database.supabase_client.get_supabase_admin_client", return_value=db),
            patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        ):
            ps_mod.publish_post_job(post_id)
            post_after_job = dict(db.store["posts"][0])
            job_after_job = dict(db.store["scheduled_jobs"][0])
    finally:
        release_now.set()
        now_thread.join(timeout=5)

    assert not now_errors, f"publish_post_now falló inesperadamente: {now_errors}"
    # El job no debió llamar a Instagram ni tocar el post ni la fila mientras corría «Publicar ahora»
    job_publisher.publish_post.assert_not_called()
    assert post_after_job["status"] == "scheduled"
    assert post_after_job.get("instagram_post_id") is None
    assert job_after_job["status"] == "running"
    assert len(db.store["scheduled_jobs"]) == 1

    # Solo una publicación en total (la de «Publicar ahora»)
    assert now_publisher.publish_post.call_count == 1
    assert db.store["posts"][0]["status"] == "published"
    assert db.store["posts"][0]["instagram_post_id"] == f"ig-now-{post_id}"
    assert db.store["scheduled_jobs"][0]["status"] == "completed"


# --- (b) Post sin fila en scheduled_jobs --------------------------------------


def test_publish_post_job_without_scheduled_jobs_row_publishes_normally(monkeypatch):
    """Sin fila previa en `scheduled_jobs` (posts antiguos), `publish_post_job` publica
    como antes sin requerir reserva previa."""
    post_id = 952
    db = _db(
        [
            _post(
                post_id,
                status="scheduled",
                scheduled_at=_ago(2),
                media_url=f"https://cdn.test/{post_id}.jpg",
            )
        ],
        jobs=[],
    )
    _build_scheduler(monkeypatch, db)

    job_publisher = MagicMock()
    job_publisher.get_publishing_quota.return_value = None
    job_publisher.publish_post.return_value = {
        "id": "ig-legacy-952",
        "permalink": "https://instagram.com/p/legacy-952",
    }
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=job_publisher),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
    ):
        ps_mod.publish_post_job(post_id)

    assert job_publisher.publish_post.call_count == 1
    assert db.store["posts"][0]["status"] == "published"
    assert db.store["posts"][0]["instagram_post_id"] == "ig-legacy-952"
    assert db.store["scheduled_jobs"] == []


# --- (c) Reserva `running` que aparece durante materialize_drive_media --------


@pytest.mark.parametrize("had_prior_job", [False, True])
def test_schedule_post_preserves_running_row_created_during_materialize(monkeypatch, had_prior_job):
    """Si aparece una reserva `running` durante `materialize_drive_media` de `schedule_post`,
    la reserva sobrevive, no se crea job en APScheduler ni fila `pending`, y se lanza
    `PublicationInProgress`."""
    post_id = 953
    prior_jobs = [_job(post_id, status="failed", scheduled_time=_ago(60))] if had_prior_job else []
    db = _db(
        [
            _post(
                post_id,
                status="draft",
                scheduled_at=None,
                media_url=None,
                drive_file_id="drive-953",
            )
        ],
        jobs=prior_jobs,
    )
    aps = _FakeAPScheduler()
    scheduler, _ = _build_scheduler(monkeypatch, db, aps=aps)

    def _materialize_while_publish_now_starts(post_dict):
        db.store["posts"][0]["media_url"] = f"https://cdn.test/posts/{post_id}.jpg"
        if db.store["scheduled_jobs"]:
            db.store["scheduled_jobs"][0]["status"] = "running"
        else:
            db.store["scheduled_jobs"].append(
                _job(post_id, status="running", scheduled_time=_ago(0))
            )

    future_time = datetime.now(timezone.utc) + timedelta(hours=2)
    with patch(
        "services.post_media.materialize_drive_media",
        side_effect=_materialize_while_publish_now_starts,
    ):
        with pytest.raises(ps_mod.PublicationInProgress):
            scheduler.schedule_post(post_id, future_time)

    assert len(db.store["scheduled_jobs"]) == 1
    assert db.store["scheduled_jobs"][0]["status"] == "running"
    assert aps.added == []
    assert aps.get_job(f"post_{post_id}") is None
    assert db.store["posts"][0]["status"] == "draft"
    assert db.store["posts"][0]["scheduled_at"] is None


# --- (d) PUT /api/posts con PublicationInProgress tras guardar → 409 ----------


def test_put_posts_scheduled_returns_409_when_schedule_post_raises_publication_in_progress(
    monkeypatch,
):
    """`PUT /api/posts/{id}` con `status=scheduled` cuando `schedule_post` lanza
    `PublicationInProgress` tras guardar debe responder 409, nunca 500 ni 200."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    post_id = 954
    db = _db(
        [
            _post(
                post_id,
                status="draft",
                scheduled_at=None,
                media_url=f"https://cdn.test/{post_id}.jpg",
            )
        ]
    )

    fake_admin = MagicMock()
    fake_admin.table.side_effect = db.table

    async def _user():
        return USER

    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_user_supabase_client] = lambda: db

    scheduler_mock = MagicMock()
    scheduler_mock.schedule_post.side_effect = ps_mod.PublicationInProgress(post_id)

    future_iso = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    try:
        with (
            patch("routes.posts_routes.admin_supabase", fake_admin),
            patch("services.scheduler.post_scheduler.PostScheduler", return_value=scheduler_mock),
        ):
            resp = TestClient(app).put(
                f"/api/posts/{post_id}",
                data={
                    "content": "Programar mientras publica",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": future_iso,
                    "instagram_account_id": str(ACCOUNT_ID),
                },
            )
    finally:
        for dep, prev in ((get_current_user, prev_user), (get_user_supabase_client, prev_db)):
            if prev is None:
                app.dependency_overrides.pop(dep, None)
            else:
                app.dependency_overrides[dep] = prev

    assert resp.status_code == 409, f"Esperado 409, recibido {resp.status_code}: {resp.text}"
    assert "publicando" in resp.json()["detail"].lower()


# --- (e) mcp/run_servers.py sin SCHEDULER_ENABLED desactiva programación ------


def test_import_mcp_run_servers_without_scheduler_enabled_disables_scheduling(monkeypatch):
    """Importar `mcp/run_servers.py` sin `SCHEDULER_ENABLED` en el entorno deja la
    programación desactivada (`scheduling_enabled() is False`)."""
    monkeypatch.delenv("SCHEDULER_ENABLED", raising=False)
    monkeypatch.delitem(sys.modules, "mcp.run_servers", raising=False)

    import mcp.run_servers  # noqa: F401

    assert os.environ.get("SCHEDULER_ENABLED", "").lower() == "false"
    assert ps_mod.scheduling_enabled() is False


def test_import_mcp_run_servers_keeps_explicit_scheduler_enabled(monkeypatch):
    """Si `SCHEDULER_ENABLED` ya estaba fijado antes de importar `mcp/run_servers.py`,
    `setdefault` respeta el valor existente."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.delitem(sys.modules, "mcp.run_servers", raising=False)

    import mcp.run_servers  # noqa: F401

    assert os.environ.get("SCHEDULER_ENABLED") == "true"
    assert ps_mod.scheduling_enabled() is True
