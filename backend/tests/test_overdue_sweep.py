"""Tests adversariales desde specs/publicaciones-atrasadas/spec.md (AD-5) para
PostScheduler.sweep_overdue_posts.

Invariantes:
- Un post atrasado se publica como mucho una vez: nunca se toca un post con trabajo vivo
  (job en APScheduler o scheduled_jobs en 'retrying'/'deferred_quota' con hora futura).
- Retraso <= 3 h (y > 15 min) → schedule_post(post_id, ahora); > 3 h → 'failed' + un solo aviso.
- Re-ejecutar el barrido (o dos ejecuciones a la vez) deja el mismo estado y no repite avisos.
- En modo pasivo (SCHEDULER_ENABLED=false) el barrido no hace nada.
- Cada aviso va al chat de Telegram de la cuenta del post.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from apscheduler.jobstores.base import JobLookupError

from services.scheduler import post_scheduler as ps_mod
from tests.fake_supabase import FakeSupabase, _Query

ACCOUNT_A = 1
ACCOUNT_B = 2
CHAT_A = "chat-a"
CHAT_B = "chat-b"


# --- Supabase falso con los filtros que puede usar el barrido -------------------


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

    def gte(self, col, val):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) >= str(val))
        return self

    def lte(self, col, val):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) <= str(val))
        return self

    @property
    def not_(self):
        return _Not(self)


class SweepDB(FakeSupabase):
    def __init__(self, tables):
        super().__init__(tables)
        self.before_execute = None  # gancho opcional (query) -> None

    def table(self, name: str):
        query = _SweepQuery(self.store, name)
        original = query.execute

        def execute():
            if self.before_execute is not None:
                self.before_execute(query)
            return original()

        query.execute = execute
        return query


# --- Utilidades ---------------------------------------------------------------


def _ago(minutes: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def _in(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _post(
    post_id: int, minutes_late: float, account: int = ACCOUNT_A, media: bool = True, **extra
) -> Dict[str, Any]:
    row = {
        "id": post_id,
        "user_id": "user-1",
        "status": "scheduled",
        "scheduled_at": _ago(minutes_late),
        "media_url": f"https://cdn.test/{post_id}.jpg" if media else None,
        "drive_file_id": None,
        "content": f"Post {post_id}",
        "post_type": "post",
        "instagram_account_id": account,
    }
    row.update(extra)
    return row


def _accounts(tz_a: str = "UTC") -> List[Dict[str, Any]]:
    return [
        {
            "id": ACCOUNT_A,
            "user_id": "user-1",
            "telegram_chat_id": CHAT_A,
            "primary_timezone": tz_a,
            "telegram_settings": None,
            "is_active": True,
        },
        {
            "id": ACCOUNT_B,
            "user_id": "user-2",
            "telegram_chat_id": CHAT_B,
            "primary_timezone": "UTC",
            "telegram_settings": None,
            "is_active": True,
        },
    ]


def _db(posts, jobs=None, tz_a: str = "UTC") -> SweepDB:
    return SweepDB(
        {
            "posts": posts,
            "scheduled_jobs": jobs or [],
            "instagram_accounts": _accounts(tz_a),
            "content_proposals": [],
        }
    )


class FakeAPScheduler:
    """APScheduler en memoria: add_job/get_job/remove_job coherentes entre sí."""

    def __init__(self, live_ids=()):
        self.jobs: Dict[str, MagicMock] = {job_id: MagicMock(id=job_id) for job_id in live_ids}
        self.added: List[Tuple[str, Any]] = []

    def add_job(self, func=None, trigger=None, args=None, id=None, **_kw):
        job = MagicMock(id=id)
        self.jobs[id] = job
        self.added.append((id, trigger))
        return job

    def get_job(self, job_id, *_a, **_kw):
        return self.jobs.get(job_id)

    def remove_job(self, job_id, *_a, **_kw):
        if job_id not in self.jobs:
            raise JobLookupError(job_id)
        del self.jobs[job_id]


def _build_scheduler(
    monkeypatch, db: SweepDB, aps: Optional[FakeAPScheduler] = None, active: bool = True
):
    monkeypatch.setenv("SCHEDULER_ENABLED", "true" if active else "false")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")
    aps = aps or FakeAPScheduler()
    with (
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=MagicMock()),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
    ):
        scheduler = ps_mod.PostScheduler()
    if active:
        scheduler.scheduler = MagicMock(wraps=aps)
        scheduler.scheduler.add_job.side_effect = aps.add_job
        scheduler.scheduler.get_job.side_effect = aps.get_job
        scheduler.scheduler.remove_job.side_effect = aps.remove_job
    return scheduler, aps


def _telegram() -> MagicMock:
    tg = MagicMock()
    tg.send_overdue_notification = AsyncMock()
    tg.send_status_notification = AsyncMock()
    return tg


def _sweep(scheduler, db: SweepDB, tg: MagicMock, runs: int = 1):
    """Ejecuta el barrido con schedule_post real espiado (añade el job y la fila pending)."""
    real_schedule = ps_mod.PostScheduler.schedule_post
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.TelegramService", return_value=tg),
        patch.object(
            ps_mod.PostScheduler, "schedule_post", autospec=True, side_effect=real_schedule
        ) as spy,
    ):
        scheduler.supabase = db
        for _ in range(runs):
            scheduler.sweep_overdue_posts()
    return spy


def _scheduled_ids(spy) -> List[int]:
    return [c.args[1] if len(c.args) > 1 else c.kwargs.get("post_id") for c in spy.call_args_list]


def _overdue_notices(tg: MagicMock) -> List[Tuple[str, int, Any]]:
    out = []
    for c in tg.send_overdue_notification.await_args_list:
        args, kw = list(c.args), c.kwargs
        chat = kw.get("chat_id", args[0] if args else None)
        post_id = kw.get("post_id", args[1] if len(args) > 1 else None)
        out.append((str(chat), post_id, c))
    return out


def _row(db: SweepDB, table: str, **match) -> Dict[str, Any]:
    return next(r for r in db.store[table] if all(r.get(k) == v for k, v in match.items()))


# --- Constantes -----------------------------------------------------------------


def test_overdue_constants():
    assert ps_mod.OVERDUE_GRACE == timedelta(minutes=15)
    assert ps_mod.OVERDUE_PUBLISH_MAX_HOURS == 3


# --- Retraso corto: se publica sola ---------------------------------------------


def test_post_40_minutes_late_is_published_through_schedule_post(monkeypatch):
    db = _db([_post(10, 40)])
    scheduler, aps = _build_scheduler(monkeypatch, db)
    tg = _telegram()

    spy = _sweep(scheduler, db, tg)

    assert _scheduled_ids(spy) == [10]
    run_at = (
        spy.call_args.args[2]
        if len(spy.call_args.args) > 2
        else spy.call_args.kwargs.get("scheduled_time")
    )
    assert abs((run_at - datetime.now(timezone.utc)).total_seconds()) < 120, (
        "Se programa para ahora"
    )
    assert "post_10" in aps.jobs
    assert _row(db, "posts", id=10)["status"] == "scheduled"
    assert _overdue_notices(tg) == []


def test_boundaries_2h59_publishes_and_3h01_fails(monkeypatch):
    db = _db([_post(11, 179), _post(12, 181)])
    scheduler, _ = _build_scheduler(monkeypatch, db)
    tg = _telegram()

    spy = _sweep(scheduler, db, tg)

    assert _scheduled_ids(spy) == [11]
    assert _row(db, "posts", id=11)["status"] == "scheduled"
    assert _row(db, "posts", id=12)["status"] == "failed"
    assert [(chat, pid) for chat, pid, _ in _overdue_notices(tg)] == [(CHAT_A, 12)]


def test_post_less_than_15_minutes_late_is_not_touched(monkeypatch):
    original = _post(13, 10)
    db = _db([dict(original)])
    scheduler, aps = _build_scheduler(monkeypatch, db)
    tg = _telegram()

    spy = _sweep(scheduler, db, tg)

    assert spy.call_count == 0
    assert _row(db, "posts", id=13) == original
    assert aps.added == []
    assert _overdue_notices(tg) == []


# --- Trabajo vivo: nunca se toca --------------------------------------------------


@pytest.mark.parametrize("job_status", ["retrying", "deferred_quota"])
@pytest.mark.parametrize("minutes_late", [40, 300])
def test_post_with_pending_retry_or_quota_deferral_is_not_touched(
    monkeypatch, job_status, minutes_late
):
    db = _db(
        [_post(14, minutes_late)],
        jobs=[
            {
                "id": 1,
                "job_id": "post_14",
                "post_id": 14,
                "status": job_status,
                "scheduled_time": _in(10),
                "retry_count": 1,
                "max_retries": 3,
            }
        ],
    )
    scheduler, aps = _build_scheduler(monkeypatch, db)
    tg = _telegram()

    spy = _sweep(scheduler, db, tg)

    assert spy.call_count == 0
    assert _row(db, "posts", id=14)["status"] == "scheduled"
    assert _row(db, "scheduled_jobs", post_id=14)["status"] == job_status
    assert aps.added == []
    assert _overdue_notices(tg) == []


def test_stale_retry_row_in_the_past_does_not_protect_the_post(monkeypatch):
    """Un reintento cuya hora ya pasó (job perdido) no es trabajo vivo: el post se recupera."""
    db = _db(
        [_post(15, 40)],
        jobs=[
            {
                "id": 1,
                "job_id": "post_15",
                "post_id": 15,
                "status": "retrying",
                "scheduled_time": _ago(30),
                "retry_count": 1,
                "max_retries": 3,
            }
        ],
    )
    scheduler, _ = _build_scheduler(monkeypatch, db)

    spy = _sweep(scheduler, db, _telegram())

    assert _scheduled_ids(spy) == [15]


@pytest.mark.parametrize("minutes_late", [40, 300])
def test_post_with_live_apscheduler_job_is_not_touched(monkeypatch, minutes_late):
    db = _db([_post(16, minutes_late)])
    scheduler, aps = _build_scheduler(monkeypatch, db, FakeAPScheduler(live_ids=["post_16"]))
    tg = _telegram()

    spy = _sweep(scheduler, db, tg)

    assert spy.call_count == 0
    assert _row(db, "posts", id=16)["status"] == "scheduled"
    assert "post_16" in aps.jobs
    assert _overdue_notices(tg) == []


# --- Muy atrasados: failed + aviso único -----------------------------------------


def test_very_late_post_fails_marks_job_and_notifies_once_in_account_zone(monkeypatch):
    scheduled = datetime.now(timezone.utc) - timedelta(hours=4)
    post = _post(17, 0)
    post["scheduled_at"] = scheduled.isoformat()
    db = _db(
        [post],
        jobs=[
            {
                "id": 1,
                "job_id": "post_17",
                "post_id": 17,
                "status": "pending",
                "scheduled_time": scheduled.isoformat(),
                "retry_count": 0,
                "max_retries": 3,
            }
        ],
        tz_a="Europe/Madrid",
    )
    scheduler, aps = _build_scheduler(monkeypatch, db)
    tg = _telegram()

    spy = _sweep(scheduler, db, tg)

    assert spy.call_count == 0
    assert _row(db, "posts", id=17)["status"] == "failed"
    job = _row(db, "scheduled_jobs", post_id=17)
    assert job["status"] == "failed"
    assert job["error_message"] == "OVERDUE"
    assert aps.added == []

    notices = _overdue_notices(tg)
    assert [(chat, pid) for chat, pid, _ in notices] == [(CHAT_A, 17)]
    call = notices[0][2]
    args, kw = list(call.args), call.kwargs
    when_label = kw.get("when_label", args[2] if len(args) > 2 else None)
    hours_late = kw.get("hours_late", args[3] if len(args) > 3 else None)
    local_hhmm = scheduled.astimezone(ZoneInfo("Europe/Madrid")).strftime("%H:%M")
    assert local_hhmm in str(when_label), (
        f"La hora va en la zona de la cuenta ({local_hhmm}): {when_label!r}"
    )
    assert 4 <= float(hours_late) < 5


def test_second_run_does_not_repeat_notice_or_change_anything(monkeypatch):
    db = _db([_post(18, 40), _post(19, 300)])
    scheduler, aps = _build_scheduler(monkeypatch, db)
    tg = _telegram()

    spy_first = _sweep(scheduler, db, tg)
    snapshot = {t: [dict(r) for r in rows] for t, rows in db.store.items()}
    jobs_after_first = set(aps.jobs)
    spy_second = _sweep(scheduler, db, tg)

    assert _scheduled_ids(spy_first) == [18]
    assert spy_second.call_count == 0
    assert db.store == snapshot
    assert set(aps.jobs) == jobs_after_first
    assert len(_overdue_notices(tg)) == 1


def test_two_concurrent_runs_notify_only_once(monkeypatch):
    """Otra ejecución marca el post 'failed' justo antes que nosotros: la transición
    condicionada (status='scheduled') no devuelve fila y no se avisa otra vez."""
    db = _db([_post(20, 300)])
    scheduler, _ = _build_scheduler(monkeypatch, db)
    tg = _telegram()
    state = {"inner_done": False}

    def concurrent_sweep(query):
        is_fail_transition = (
            query.table == "posts"
            and query.op == "update"
            and isinstance(query.payload, dict)
            and query.payload.get("status") == "failed"
        )
        if is_fail_transition and not state["inner_done"]:
            state["inner_done"] = True
            scheduler.sweep_overdue_posts()  # la otra ejecución gana la carrera

    db.before_execute = concurrent_sweep
    _sweep(scheduler, db, tg)

    assert state["inner_done"], "El barrido debe marcar 'failed' con un UPDATE sobre posts"
    assert _row(db, "posts", id=20)["status"] == "failed"
    assert len(_overdue_notices(tg)) == 1


def test_passive_mode_does_nothing(monkeypatch):
    original = [_post(21, 40), _post(22, 300)]
    db = _db([dict(p) for p in original])
    scheduler, _ = _build_scheduler(monkeypatch, db, active=False)
    tg = _telegram()

    spy = _sweep(scheduler, db, tg)

    assert spy.call_count == 0
    assert db.store["posts"] == original
    assert _overdue_notices(tg) == []
    tg.send_status_notification.assert_not_awaited()


def test_short_delay_post_without_media_fails_with_notice(monkeypatch):
    db = _db([_post(23, 40, media=False)])
    scheduler, aps = _build_scheduler(monkeypatch, db)
    tg = _telegram()

    _sweep(scheduler, db, tg)

    assert _row(db, "posts", id=23)["status"] == "failed"
    assert "post_23" not in aps.jobs
    assert [(chat, pid) for chat, pid, _ in _overdue_notices(tg)] == [(CHAT_A, 23)]


def test_posts_of_several_accounts_notify_their_own_chat(monkeypatch):
    db = _db([_post(24, 300, account=ACCOUNT_A), _post(25, 300, account=ACCOUNT_B)])
    scheduler, _ = _build_scheduler(monkeypatch, db)
    tg = _telegram()

    _sweep(scheduler, db, tg)

    assert sorted((chat, pid) for chat, pid, _ in _overdue_notices(tg)) == [
        (CHAT_A, 24),
        (CHAT_B, 25),
    ]


# --- Registro del job (main.py) --------------------------------------------------


def _sweep_jobs(add_job_mock) -> list:
    found = []
    for c in add_job_mock.call_args_list:
        func = c.kwargs.get("func", c.args[0] if c.args else None)
        if getattr(func, "__name__", "") == "sweep_overdue_posts":
            found.append(c)
    return found


def test_cron_registration_adds_sweep_every_15_minutes(monkeypatch):
    import main

    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_cls:
        main._register_cron_jobs()

    jobs = _sweep_jobs(mock_cls.return_value.scheduler.add_job)
    assert len(jobs) == 1, "Debe registrarse un único job de barrido"
    trigger = jobs[0].kwargs.get("trigger")
    assert "minute='*/15'" in str(trigger), f"Cadencia */15 esperada; trigger: {trigger}"
    assert jobs[0].kwargs.get("replace_existing") is True


@pytest.mark.asyncio
async def test_active_startup_runs_one_sweep_pass(monkeypatch):
    import main

    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    with (
        patch("services.scheduler.post_scheduler.PostScheduler") as mock_cls,
        patch("services.telegram_service.TelegramService") as mock_tg,
    ):
        mock_tg.return_value.register_webhook = AsyncMock()
        await main.startup_event()
        if getattr(main, "_cron_registration_task", None) is not None:
            await main._cron_registration_task

    instance = mock_cls.return_value
    immediate_job = [
        c
        for c in _sweep_jobs(instance.scheduler.add_job)
        if c.kwargs.get("next_run_time") is not None
    ]
    assert instance.sweep_overdue_posts.called or immediate_job, (
        "Al arrancar con el scheduler activo hay una pasada de barrido"
    )
