"""Tests adversariales desde specs/exposicion-produccion/spec.md y D2.

Cubren:
- GET /health/scheduler funcionando (200 {"status": "running"}) sin autenticación ni I/O
- PostScheduler que falla al construirse y al llamar a start() (503 {"status": "not_running"},
  /health sigue en 200 {"status": "ok"} y no se filtra el motivo del fallo)
- Tareas periódicas aún en curso de registro o cuyo registro falla (503 {"status": "not_running"})
- Recuperación cuando el primer intento falla y el planificador arranca después (503 -> 200)
- Estado vivo: si el planificador se detiene tras arrancar, vuelve a 503
- Modo pasivo (SCHEDULER_ENABLED apagado): 200 {"status": "disabled"} sin construir PostScheduler
- Consulta sin efectos: GET /health/scheduler nunca construye PostScheduler ni lee BD/jobstore
- SQLAlchemyJobStore con esquema postgresql:// carga el driver psycopg2 sin conectar
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any
from unittest.mock import MagicMock, patch

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from fastapi.testclient import TestClient
import pytest

import main
from services.scheduler import post_scheduler as ps_mod
from tests.fake_supabase import FakeSupabase


class _FakeBackgroundScheduler:
    """Doble mínimo de BackgroundScheduler para pruebas sin hilos ni jobstore real."""

    def __init__(
        self,
        *,
        start_error: Exception | None = None,
        add_job_side_effect: Any = None,
    ) -> None:
        self.running = False
        self._start_error = start_error
        self._add_job_side_effect = add_job_side_effect
        self.added_jobs: list[str] = []

    def add_listener(self, *args: Any, **kwargs: Any) -> None:
        pass

    def start(self) -> None:
        if self._start_error is not None:
            raise self._start_error
        self.running = True

    def add_job(self, *args: Any, **kwargs: Any) -> None:
        if self._add_job_side_effect is not None:
            self._add_job_side_effect(*args, **kwargs)
        job_id = kwargs.get("id")
        if isinstance(job_id, str):
            self.added_jobs.append(job_id)

    def remove_job(self, job_id: str) -> None:
        pass

    def get_jobs(self) -> list[Any]:
        raise AssertionError("GET /health/scheduler no debe consultar el jobstore")

    def shutdown(self, wait: bool = True) -> None:
        self.running = False


@pytest.fixture(autouse=True)
def _reset_scheduler_state(monkeypatch: pytest.MonkeyPatch):
    """Aísla el singleton de PostScheduler y el estado de cron jobs entre tests."""
    saved_instance = ps_mod.PostScheduler._instance
    saved_task = main._cron_registration_task
    has_cron_flag = hasattr(main, "_cron_jobs_registered")
    saved_cron_flag = getattr(main, "_cron_jobs_registered", False)

    ps_mod.PostScheduler._instance = None
    main._cron_registration_task = None
    if has_cron_flag:
        main._cron_jobs_registered = False

    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@127.0.0.1:1/testdb")
    monkeypatch.delenv("TELEGRAM_WEBHOOK_URL", raising=False)

    yield

    ps_mod.PostScheduler._instance = saved_instance
    main._cron_registration_task = saved_task
    if has_cron_flag:
        main._cron_jobs_registered = saved_cron_flag


def _fake_db() -> FakeSupabase:
    return FakeSupabase({"posts": [], "scheduled_jobs": []})


# ---------------------------------------------------------------------------
# 1. Scenario: Funcionando
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_health_scheduler_running_after_startup_and_crons_without_auth() -> None:
    fake_sched = _FakeBackgroundScheduler()
    client = TestClient(main.app)

    with (
        patch(
            "services.scheduler.post_scheduler.get_supabase_admin_client", return_value=_fake_db()
        ),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=fake_sched),
        patch.object(ps_mod.PostScheduler, "_resolve_interrupted_publications"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
        patch.object(ps_mod.PostScheduler, "sweep_overdue_posts"),
    ):
        await main.startup_event()
        assert main._cron_registration_task is not None
        await main._cron_registration_task

    # Sin cabecera Authorization y sin parchear Supabase (StrictSupabaseDouble activo):
    # además fake_sched.get_jobs() falla si se invoca.
    res = client.get("/health/scheduler")
    assert res.status_code == 200
    assert res.json() == {"status": "running"}


@pytest.mark.asyncio
async def test_health_scheduler_reflects_live_state_when_scheduler_stops() -> None:
    fake_sched = _FakeBackgroundScheduler()
    client = TestClient(main.app)

    with (
        patch(
            "services.scheduler.post_scheduler.get_supabase_admin_client", return_value=_fake_db()
        ),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=fake_sched),
        patch.object(ps_mod.PostScheduler, "_resolve_interrupted_publications"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
        patch.object(ps_mod.PostScheduler, "sweep_overdue_posts"),
    ):
        await main.startup_event()
        assert main._cron_registration_task is not None
        await main._cron_registration_task

    assert client.get("/health/scheduler").status_code == 200

    # El planificador se detiene en vivo: /health/scheduler debe reflejarlo al instante
    fake_sched.running = False
    res = client.get("/health/scheduler")
    assert res.status_code == 503
    assert res.json() == {"status": "not_running"}


# ---------------------------------------------------------------------------
# 2. Scenario: No arrancó (fallo al construirse y fallo en start())
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_health_scheduler_503_when_constructor_fails_and_health_stays_200() -> None:
    secret_reason = "sqlalchemy-driver-boom-secret-dsn"
    client = TestClient(main.app)

    with (
        patch(
            "services.scheduler.post_scheduler.get_supabase_admin_client", return_value=_fake_db()
        ),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch(
            "services.scheduler.post_scheduler.SQLAlchemyJobStore",
            side_effect=RuntimeError(secret_reason),
        ),
    ):
        await main.startup_event()
        assert main._cron_registration_task is not None
        await main._cron_registration_task

    # PostScheduler._instance quedó a medio construir (sin atributo .scheduler)
    res_sched = client.get("/health/scheduler")
    assert res_sched.status_code == 503
    assert res_sched.json() == {"status": "not_running"}
    assert secret_reason not in res_sched.text

    res_health = client.get("/health")
    assert res_health.status_code == 200
    assert res_health.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_health_scheduler_503_when_start_fails_and_health_stays_200() -> None:
    secret_reason = "apscheduler-start-failed-secret"
    fake_sched = _FakeBackgroundScheduler(start_error=RuntimeError(secret_reason))
    client = TestClient(main.app)

    with (
        patch(
            "services.scheduler.post_scheduler.get_supabase_admin_client", return_value=_fake_db()
        ),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=fake_sched),
        patch.object(ps_mod.PostScheduler, "_resolve_interrupted_publications"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
    ):
        await main.startup_event()
        assert main._cron_registration_task is not None
        await main._cron_registration_task

    res_sched = client.get("/health/scheduler")
    assert res_sched.status_code == 503
    assert res_sched.json() == {"status": "not_running"}
    assert secret_reason not in res_sched.text

    res_health = client.get("/health")
    assert res_health.status_code == 200
    assert res_health.json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# 3. Scenario: Tareas periódicas sin registrar (en curso y con fallo)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_health_scheduler_503_while_cron_registration_is_in_progress() -> None:
    entered = threading.Event()
    allow_finish = threading.Event()
    calls = 0

    def slow_add_job(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            assert allow_finish.wait(timeout=5)

    fake_sched = _FakeBackgroundScheduler(add_job_side_effect=slow_add_job)
    client = TestClient(main.app)

    with (
        patch(
            "services.scheduler.post_scheduler.get_supabase_admin_client", return_value=_fake_db()
        ),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=fake_sched),
        patch.object(ps_mod.PostScheduler, "_resolve_interrupted_publications"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
        patch.object(ps_mod.PostScheduler, "sweep_overdue_posts"),
    ):
        await main.startup_event()
        try:
            assert await asyncio.to_thread(entered.wait, 5)

            # Planificador en marcha, pero el alta de cron jobs no ha terminado
            res_mid = client.get("/health/scheduler")
            assert res_mid.status_code == 503
            assert res_mid.json() == {"status": "not_running"}
        finally:
            allow_finish.set()
            if main._cron_registration_task is not None:
                await main._cron_registration_task

    res_done = client.get("/health/scheduler")
    assert res_done.status_code == 200
    assert res_done.json() == {"status": "running"}


@pytest.mark.asyncio
async def test_health_scheduler_503_when_cron_registration_fails() -> None:
    secret_reason = "jobstore-write-timeout-secret"

    def fail_on_add_job(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError(secret_reason)

    fake_sched = _FakeBackgroundScheduler(add_job_side_effect=fail_on_add_job)
    client = TestClient(main.app)

    with (
        patch(
            "services.scheduler.post_scheduler.get_supabase_admin_client", return_value=_fake_db()
        ),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore"),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=fake_sched),
        patch.object(ps_mod.PostScheduler, "_resolve_interrupted_publications"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
        patch.object(ps_mod.PostScheduler, "sweep_overdue_posts"),
    ):
        await main.startup_event()
        assert main._cron_registration_task is not None
        await main._cron_registration_task

    assert fake_sched.running is True
    res = client.get("/health/scheduler")
    assert res.status_code == 503
    assert res.json() == {"status": "not_running"}
    assert secret_reason not in res.text


# ---------------------------------------------------------------------------
# 4. Scenario: Recuperado
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_health_scheduler_recovers_after_initial_startup_failure() -> None:
    """Primer intento en startup_event falla; _register_cron_jobs reintenta PostScheduler() y arranca."""
    allow_recovery = threading.Event()
    jobstore_calls = 0

    def flaky_jobstore(*args: Any, **kwargs: Any) -> MagicMock:
        nonlocal jobstore_calls
        jobstore_calls += 1
        if jobstore_calls == 1:
            raise RuntimeError("transient-db-hiccup")
        assert allow_recovery.wait(timeout=5)
        return MagicMock()

    fake_sched = _FakeBackgroundScheduler()
    client = TestClient(main.app)

    with (
        patch(
            "services.scheduler.post_scheduler.get_supabase_admin_client", return_value=_fake_db()
        ),
        patch("services.scheduler.post_scheduler.InstagramPublisher"),
        patch("services.scheduler.post_scheduler.SQLAlchemyJobStore", side_effect=flaky_jobstore),
        patch("services.scheduler.post_scheduler.BackgroundScheduler", return_value=fake_sched),
        patch.object(ps_mod.PostScheduler, "_resolve_interrupted_publications"),
        patch.object(ps_mod.PostScheduler, "_restore_pending_jobs"),
        patch.object(ps_mod.PostScheduler, "sweep_overdue_posts"),
    ):
        await main.startup_event()
        try:
            # Tras el primer fallo, todavía no está operativo
            res_before = client.get("/health/scheduler")
            assert res_before.status_code == 503
            assert res_before.json() == {"status": "not_running"}
        finally:
            allow_recovery.set()
            if main._cron_registration_task is not None:
                await main._cron_registration_task

    res_after = client.get("/health/scheduler")
    assert res_after.status_code == 200
    assert res_after.json() == {"status": "running"}


# ---------------------------------------------------------------------------
# 5. Scenario: Entorno pasivo
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("env_value", ["false", "0", "off", " False "])
def test_health_scheduler_disabled_in_passive_mode(
    monkeypatch: pytest.MonkeyPatch, env_value: str
) -> None:
    monkeypatch.setenv("SCHEDULER_ENABLED", env_value)
    client = TestClient(main.app)

    with patch.object(
        ps_mod.PostScheduler,
        "__new__",
        side_effect=AssertionError("GET /health/scheduler no debe construir PostScheduler"),
    ):
        res = client.get("/health/scheduler")

    assert res.status_code == 200
    assert res.json() == {"status": "disabled"}
    assert ps_mod.PostScheduler._instance is None

    res_health = client.get("/health")
    assert res_health.status_code == 200
    assert res_health.json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# 6. Scenario: Consulta sin efectos
# ---------------------------------------------------------------------------


def test_health_scheduler_get_does_not_construct_scheduler() -> None:
    assert ps_mod.PostScheduler._instance is None
    client = TestClient(main.app)

    with patch.object(
        ps_mod.PostScheduler,
        "__new__",
        side_effect=AssertionError("GET /health/scheduler no debe construir PostScheduler"),
    ):
        res = client.get("/health/scheduler")

    assert res.status_code == 503
    assert res.json() == {"status": "not_running"}
    assert ps_mod.PostScheduler._instance is None


# ---------------------------------------------------------------------------
# 7. SQLAlchemyJobStore con postgresql:// carga su driver sin conectar
# ---------------------------------------------------------------------------


def test_sqlalchemy_jobstore_postgresql_loads_driver_without_connecting() -> None:
    """Este test debe pasar ya antes de implementar /health/scheduler (garantiza driver psycopg2)."""
    store = SQLAlchemyJobStore(url="postgresql://user:pass@127.0.0.1:1/nonexistent_db")
    try:
        assert store.engine.dialect.name == "postgresql"
        assert store.engine.driver == "psycopg2"
    finally:
        store.engine.dispose()
