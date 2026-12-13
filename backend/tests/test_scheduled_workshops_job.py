"""
Tests desde specs/programacion-fabricas/spec.md y specs/weekly-agent-execution/spec.md
para el job horario único `run_scheduled_workshops` y el registro/limpieza en `_register_cron_jobs`.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from apscheduler.jobstores.base import JobLookupError

import main
from tests.fake_supabase import FakeSupabase, _Query


class _FlexibleQuery(_Query):
    def eq(self, col, val):
        if "->>" in col:
            return super().eq(col, val)

        def _match(r):
            curr = r.get(col)
            if curr == val:
                return True
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) == str(val)
            return False

        self.filters.append(_match)
        return self


class _JobFakeSupabase(FakeSupabase):
    def table(self, name: str) -> _FlexibleQuery:
        return _FlexibleQuery(self.store, name)


def _make_db(accounts, sessions=None, proposals=None):
    return _JobFakeSupabase(
        {
            "instagram_accounts": accounts,
            "workshop_sessions": sessions or [],
            "content_proposals": proposals or [],
        }
    )


def _run_job_at(
    db, now_utc: datetime, start_side_effect=None, queue_side_effect=None, skip_mock=None
):
    start_mock = (
        AsyncMock(side_effect=start_side_effect)
        if start_side_effect
        else AsyncMock(return_value={"id": "new-sess", "status": "stored"})
    )
    queue_mock = (
        AsyncMock(side_effect=queue_side_effect)
        if queue_side_effect
        else AsyncMock(return_value={"id": "rec-sess", "status": "stored"})
    )
    skip_notice = skip_mock or AsyncMock(return_value=True)

    with (
        patch.object(main, "admin_supabase", db),
        patch.object(main, "get_supabase_admin_client", return_value=db),
        patch(
            "utils.timezones.to_local", side_effect=lambda _dt, tz: now_utc.astimezone(ZoneInfo(tz))
        ),
        patch("services.hermes.workshops.workshop_service.start_session", start_mock),
        patch("services.hermes.workshops.workshop_service.run_next_in_queue", queue_mock),
        patch("services.telegram_review.notify_schedule_skipped", skip_notice),
    ):
        main.run_scheduled_workshops()

    return start_mock, queue_mock, skip_notice


# ==============================================================================
# 1. ARRANQUE EN LA OCURRENCIA, INTERRUPTOR Y CUENTA INACTIVA
# ==============================================================================


def test_job_launches_active_factory_at_occurrence():
    """Spec: Llega la hora -> arranca una sesión programada."""
    # Lunes 2026-11-23 07:10 UTC (Stories default: daily 07:00; Radar default: lun 07:00)
    now_utc = datetime(2026, 11, 23, 7, 10, tzinfo=timezone.utc)
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"daily_stories": True},
                "studio_schedule": {},
            }
        ]
    )

    start_mock, _, skip_notice = _run_job_at(db, now_utc)

    start_mock.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")
    skip_notice.assert_not_called()


def test_job_skips_when_autorun_disabled_and_editorial_off_by_default():
    """Spec: Interruptor apagado y Editorial solo donde se activa."""
    # Domingo 2026-11-22 22:05 UTC (hora default del Editorial)
    now_utc = datetime(2026, 11, 22, 22, 5, tzinfo=timezone.utc)
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"editorial_planner": False, "daily_stories": False},
                "studio_schedule": {},
            }
        ]
    )

    start_mock, queue_mock, _ = _run_job_at(db, now_utc)

    start_mock.assert_not_called()
    queue_mock.assert_not_called()


def test_job_skips_inactive_accounts():
    """Spec: Cuentas inactivas."""
    now_utc = datetime(2026, 11, 23, 7, 10, tzinfo=timezone.utc)
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": False,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {
                    "daily_stories": True,
                    "radar_intelligence": True,
                    "editorial_planner": True,
                },
                "studio_schedule": {},
            }
        ]
    )

    start_mock, _, _ = _run_job_at(db, now_utc)

    start_mock.assert_not_called()


# ==============================================================================
# 2. IDEMPOTENCIA, VENTANA 6H, ARMED_AT Y ZONA UTC+8
# ==============================================================================


def test_job_rerun_same_occurrence_does_not_duplicate():
    """Spec: Comprobación repetida dentro de la misma ocurrencia no duplica."""
    now_utc = datetime(2026, 11, 23, 7, 10, tzinfo=timezone.utc)
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"daily_stories": True},
                "studio_schedule": {},
            }
        ]
    )

    async def fake_start(account_id, workshop_type, input_data, trigger):
        db.store["workshop_sessions"].append(
            {
                "id": "sess-1",
                "account_id": account_id,
                "workshop_type": workshop_type,
                "trigger": trigger,
                "status": "stored",
                "created_at": now_utc.isoformat(),
            }
        )
        return {"id": "sess-1", "status": "stored"}

    start1, _, _ = _run_job_at(db, now_utc, start_side_effect=fake_start)
    assert start1.await_count == 1

    start2, _, _ = _run_job_at(db, now_utc + timedelta(hours=1), start_side_effect=fake_start)
    start2.assert_not_called()


def test_job_recovers_within_6h_grace_and_skips_at_6h05():
    """Spec: Servidor caído — hasta 6 h + margen (< 6 h 5 min) recupera; >= 6 h 5 min no lanza."""
    occ_utc = datetime(2026, 11, 23, 7, 0, tzinfo=timezone.utc)
    account = {
        "id": 1,
        "is_active": True,
        "primary_timezone": "UTC",
        "detected_timezone": None,
        "studio_autorun": {"daily_stories": True},
        "studio_schedule": {},
    }

    # 6:05 después -> no lanza
    db_expired = _make_db([dict(account)])
    start_late, _, _ = _run_job_at(db_expired, occ_utc + timedelta(hours=6, minutes=5))
    start_late.assert_not_called()

    # 5:59 después -> sí recupera
    db_within = _make_db([dict(account)])
    start_ok, _, _ = _run_job_at(db_within, occ_utc + timedelta(hours=5, minutes=59))
    start_ok.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")

    # 6:00 exactas después -> sí recupera (margen de 5 min)
    db_at_6h = _make_db([dict(account)])
    start_6h, _, _ = _run_job_at(db_at_6h, occ_utc + timedelta(hours=6))
    start_6h.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")

    # 6:00:30 después -> sí recupera (margen de 5 min)
    db_at_6h30s = _make_db([dict(account)])
    start_6h30s, _, _ = _run_job_at(db_at_6h30s, occ_utc + timedelta(hours=6, seconds=30))
    start_6h30s.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")


def test_job_armed_at_does_not_launch_past_occurrence():
    """Spec: Activar o guardar después de la hora de hoy no lanza la ocurrencia ya pasada."""
    occ_utc = datetime(2026, 11, 23, 7, 0, tzinfo=timezone.utc)
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"daily_stories": True},
                "studio_schedule": {
                    "daily_stories": {
                        "freq": "daily",
                        "day": 0,
                        "hour": 7,
                        "armed_at": (occ_utc + timedelta(minutes=15)).isoformat(),
                    }
                },
            }
        ]
    )

    start_mock, _, _ = _run_job_at(db, occ_utc + timedelta(hours=1))
    start_mock.assert_not_called()


def test_job_evaluates_in_utc_plus_8_timezone():
    """Spec: Zona horaria de la cuenta (UTC+8 lunes 07:10 = domingo 23:10 UTC)."""
    now_utc = datetime(
        2026, 11, 22, 23, 10, tzinfo=timezone.utc
    )  # lunes 23 nov 07:10 en Asia/Kuching
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "Asia/Kuching",
                "detected_timezone": None,
                "studio_autorun": {"radar_intelligence": True},
                "studio_schedule": {"radar_intelligence": {"freq": "weekly", "day": 0, "hour": 7}},
            },
            {
                "id": 2,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"radar_intelligence": True},
                "studio_schedule": {"radar_intelligence": {"freq": "weekly", "day": 0, "hour": 7}},
            },
        ]
    )

    start_mock, _, _ = _run_job_at(db, now_utc)

    # Cuenta 1 (UTC+8, lunes 07:10) sí arranca; cuenta 2 (UTC, domingo 23:10) no
    start_mock.assert_awaited_once_with(1, "radar_intelligence", {}, "scheduled")


# ==============================================================================
# 3. RECICLAJE SIN CANDIDATOS, CONTRAPRESIÓN, SECUENCIALIDAD Y AISLAMIENTO
# ==============================================================================


def test_job_recycling_uses_run_next_in_queue_and_no_candidates_no_notice():
    """Reciclaje usa run_next_in_queue; si devuelve None, no crea sesión ni avisa."""
    now_utc = datetime(2026, 11, 23, 6, 10, tzinfo=timezone.utc)  # lunes 06:10 UTC
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"repurposing_evergreen": True},
                "studio_schedule": {},
            }
        ]
    )

    start_mock, queue_mock, skip_notice = _run_job_at(
        db, now_utc, queue_side_effect=AsyncMock(return_value=None)
    )

    queue_mock.assert_awaited_once_with(1)
    start_mock.assert_not_called()
    skip_notice.assert_not_called()


def test_job_blocked_by_pending_session_skips_and_notifies_once():
    """Spec: Sesión sin revisar -> no lanza y llama a notify_schedule_skipped una vez."""
    occ_utc = datetime(2026, 11, 23, 7, 0, tzinfo=timezone.utc)
    now_utc = occ_utc + timedelta(minutes=10)
    db = _make_db(
        accounts=[
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"daily_stories": True},
                "studio_schedule": {},
            }
        ],
        sessions=[
            {
                "id": "pending-1",
                "account_id": 1,
                "workshop_type": "daily_stories",
                "trigger": "manual",
                "status": "review",
                "created_at": (occ_utc - timedelta(hours=3)).isoformat(),
            }
        ],
    )

    start_mock, _, skip_notice = _run_job_at(db, now_utc)

    start_mock.assert_not_called()
    skip_notice.assert_awaited_once()
    args = skip_notice.await_args.args
    assert args[0] == 1
    assert args[1] == "daily_stories"
    assert datetime.fromisoformat(args[2]) == occ_utc


def test_job_editorial_blocked_by_pending_approval_proposal():
    """Spec: Editorial con propuesta pendiente -> no lanza y avisa."""
    occ_utc = datetime(2026, 11, 22, 22, 0, tzinfo=timezone.utc)  # domingo 22:00
    now_utc = occ_utc + timedelta(minutes=10)
    db = _make_db(
        accounts=[
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"editorial_planner": True},
                "studio_schedule": {},
            }
        ],
        proposals=[
            {
                "id": "prop-1",
                "account_id": 1,
                "status": "pending_approval",
            }
        ],
    )

    start_mock, _, skip_notice = _run_job_at(db, now_utc)

    start_mock.assert_not_called()
    skip_notice.assert_awaited_once()
    assert skip_notice.await_args.args[1] == "editorial_planner"


def test_job_recycling_no_candidates_marks_handled_occurrence_and_skips_rerun():
    """Reciclaje sin candidatos guarda handled_occurrence y una segunda comprobación no llama a run_next_in_queue."""
    occ_utc = datetime(2026, 11, 23, 6, 0, tzinfo=timezone.utc)  # lunes 06:00 UTC
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"repurposing_evergreen": True},
                "studio_schedule": {},
            }
        ]
    )

    start1, queue1, skip1 = _run_job_at(
        db, occ_utc + timedelta(minutes=10), queue_side_effect=AsyncMock(return_value=None)
    )
    queue1.assert_awaited_once_with(1)
    start1.assert_not_called()
    skip1.assert_not_called()

    saved_entry = (db.store["instagram_accounts"][0].get("studio_schedule") or {}).get(
        "repurposing_evergreen"
    ) or {}
    assert saved_entry.get("handled_occurrence")
    assert datetime.fromisoformat(saved_entry["handled_occurrence"]) == occ_utc

    # 1 hora después (misma ocurrencia): no vuelve a consultar run_next_in_queue
    start2, queue2, _ = _run_job_at(
        db, occ_utc + timedelta(hours=1, minutes=10), queue_side_effect=AsyncMock(return_value=None)
    )
    queue2.assert_not_called()
    start2.assert_not_called()

    # Ocurrencia de la semana siguiente: sí vuelve a comprobar
    _, queue3, _ = _run_job_at(
        db, occ_utc + timedelta(days=7, minutes=10), queue_side_effect=AsyncMock(return_value=None)
    )
    queue3.assert_awaited_once_with(1)


def test_job_blocked_then_resolved_within_6h_grace_launches_once_and_at_6h05_skips():
    """
    Spec: Ocurrencia bloqueada y resuelta dentro de 6 h + margen (incluidas 6:00 y 6:00:30)
    arranca en la siguiente comprobación y una sola vez; resuelta a las 6:05 o más no arranca.
    """
    occ_utc = datetime(2026, 11, 23, 7, 0, tzinfo=timezone.utc)
    db = _make_db(
        accounts=[
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"daily_stories": True},
                "studio_schedule": {},
            }
        ],
        sessions=[
            {
                "id": "pending-1",
                "account_id": 1,
                "workshop_type": "daily_stories",
                "trigger": "manual",
                "status": "review",
                "created_at": (occ_utc - timedelta(hours=2)).isoformat(),
            }
        ],
    )

    # 1) A su hora está bloqueada -> no arranca y avisa
    start1, _, skip1 = _run_job_at(db, occ_utc + timedelta(minutes=10))
    start1.assert_not_called()
    skip1.assert_awaited_once()

    # Simulamos que el aviso dejó last_skip_notice y el usuario resuelve lo pendiente antes de 6 h
    db.store["instagram_accounts"][0]["studio_schedule"] = {
        "daily_stories": {
            "freq": "daily",
            "day": None,
            "hour": 7,
            "last_skip_notice": occ_utc.isoformat(),
        }
    }
    db.store["workshop_sessions"][0]["status"] = "stored"

    async def fake_start(account_id, workshop_type, input_data, trigger):
        db.store["workshop_sessions"].append(
            {
                "id": "sched-1",
                "account_id": account_id,
                "workshop_type": workshop_type,
                "trigger": trigger,
                "status": "stored",
                "created_at": (occ_utc + timedelta(hours=5)).isoformat(),
            }
        )
        return {"id": "sched-1", "status": "stored"}

    # 2) Resuelta a las 5:00 -> arranca una sola vez
    start2, _, _ = _run_job_at(db, occ_utc + timedelta(hours=5), start_side_effect=fake_start)
    start2.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")

    # 3) Comprobación posterior dentro de la ventana -> no duplica
    start3, _, _ = _run_job_at(
        db, occ_utc + timedelta(hours=5, minutes=30), start_side_effect=fake_start
    )
    start3.assert_not_called()

    # 4) Resuelta a las 6:00 exactas y 6:00:30 -> sí arranca (margen de 5 min)
    for account_id, delta in ((2, timedelta(hours=6)), (3, timedelta(hours=6, seconds=30))):
        db_at_limit = _make_db(
            accounts=[
                {
                    "id": account_id,
                    "is_active": True,
                    "primary_timezone": "UTC",
                    "detected_timezone": None,
                    "studio_autorun": {"daily_stories": True},
                    "studio_schedule": {},
                }
            ],
            sessions=[
                {
                    "id": f"pending-{account_id}",
                    "account_id": account_id,
                    "workshop_type": "daily_stories",
                    "trigger": "manual",
                    "status": "stored",
                    "created_at": (occ_utc - timedelta(hours=2)).isoformat(),
                }
            ],
        )
        start_limit, _, _ = _run_job_at(db_at_limit, occ_utc + delta)
        start_limit.assert_awaited_once_with(account_id, "daily_stories", {}, "scheduled")

    # 5) Resuelta a las 6:05 o más -> no arranca
    db_expired = _make_db(
        accounts=[
            {
                "id": 4,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"daily_stories": True},
                "studio_schedule": {},
            }
        ],
        sessions=[
            {
                "id": "pending-4",
                "account_id": 4,
                "workshop_type": "daily_stories",
                "trigger": "manual",
                "status": "stored",
                "created_at": (occ_utc - timedelta(hours=2)).isoformat(),
            }
        ],
    )
    start_late, _, _ = _run_job_at(db_expired, occ_utc + timedelta(hours=6, minutes=5))
    start_late.assert_not_called()


def test_job_editorial_blocked_then_resolved_respects_planning_week():
    """
    Spec (opción A): Editorial bloqueado solo recupera < 6 h si sigue en la misma semana de planificación
    (lunes 22:00 resuelto el martes 01:00 no arranca; resuelto el mismo lunes sí).
    """
    occ_mon = datetime(2026, 11, 23, 22, 0, tzinfo=timezone.utc)  # lunes 22:00 UTC

    # Caso A: bloqueado el lunes 22:00 y resuelto el martes 01:00 (< 6 h, cambia semana) -> NO arranca
    db_tuesday = _make_db(
        accounts=[
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"editorial_planner": True},
                "studio_schedule": {"editorial_planner": {"freq": "weekly", "day": 0, "hour": 22}},
            }
        ],
        proposals=[{"id": "prop-1", "account_id": 1, "status": "pending_approval"}],
    )
    start_b, _, skip_b = _run_job_at(db_tuesday, occ_mon + timedelta(minutes=10))
    start_b.assert_not_called()
    skip_b.assert_awaited_once()

    db_tuesday.store["content_proposals"][0]["status"] = "approved"
    start_tue, _, _ = _run_job_at(db_tuesday, occ_mon + timedelta(hours=3))  # martes 01:00 UTC
    start_tue.assert_not_called()

    # Caso B: bloqueado el lunes 22:00 y resuelto el mismo lunes 23:30 (< 6 h, misma semana) -> SÍ arranca
    db_monday = _make_db(
        accounts=[
            {
                "id": 2,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"editorial_planner": True},
                "studio_schedule": {"editorial_planner": {"freq": "weekly", "day": 0, "hour": 22}},
            }
        ],
        proposals=[{"id": "prop-2", "account_id": 2, "status": "pending_approval"}],
    )
    _run_job_at(db_monday, occ_mon + timedelta(minutes=10))
    db_monday.store["content_proposals"][0]["status"] = "approved"
    start_mon, _, _ = _run_job_at(
        db_monday, occ_mon + timedelta(hours=1, minutes=30)
    )  # lunes 23:30 UTC
    start_mon.assert_awaited_once_with(2, "editorial_planner", {}, "scheduled")


def test_job_isolates_errors_across_accounts_and_runs_sequentially():
    """
    Spec weekly-agent-execution: Fallo en una cuenta no corta el resto;
    varias fábricas/cuentas coincidentes se ejecutan de forma secuencial (max concurrent == 1).
    """
    now_utc = datetime(2026, 11, 23, 7, 10, tzinfo=timezone.utc)
    db = _make_db(
        [
            {
                "id": 1,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"daily_stories": True},
                "studio_schedule": {},
            },
            {
                "id": 2,
                "is_active": True,
                "primary_timezone": "UTC",
                "detected_timezone": None,
                "studio_autorun": {"daily_stories": True, "radar_intelligence": True},
                "studio_schedule": {},
            },
        ]
    )

    active = 0
    max_active = 0
    calls = []

    async def tracked_start(account_id, workshop_type, input_data, trigger):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.01)
        calls.append((account_id, workshop_type))
        active -= 1
        if account_id == 1:
            raise RuntimeError("boom cuenta 1")
        return {"id": f"s-{account_id}-{workshop_type}", "status": "stored"}

    _run_job_at(db, now_utc, start_side_effect=tracked_start)

    assert max_active == 1
    assert (1, "daily_stories") in calls
    assert (2, "daily_stories") in calls
    assert (2, "radar_intelligence") in calls


# ==============================================================================
# 4. REGISTRO EN SCHEDULER Y LIMPIEZA DEL JOBSTORE PERSISTENTE (AD-6)
# ==============================================================================


def test_register_cron_jobs_adds_run_scheduled_workshops_and_removes_legacy_ids():
    """
    Spec weekly-agent-execution:
    - Registra `run_scheduled_workshops` cada hora, función síncrona, max_instances=1.
    - Llama `remove_job` de los 4 ids antiguos tolerando `JobLookupError`.
    """
    mock_inner_scheduler = MagicMock()

    def remove_side_effect(job_id):
        if job_id in ("run_daily_stories", "run_weekly_radar"):
            raise JobLookupError(job_id)

    mock_inner_scheduler.remove_job.side_effect = remove_side_effect
    mock_post_scheduler = MagicMock()
    mock_post_scheduler.scheduler = mock_inner_scheduler

    with patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_post_scheduler):
        main._register_cron_jobs()

    added = {
        call.kwargs["id"]: call
        for call in mock_inner_scheduler.add_job.call_args_list
        if "id" in call.kwargs
    }
    assert "run_scheduled_workshops" in added
    reg = added["run_scheduled_workshops"]
    assert reg.args[0] is main.run_scheduled_workshops
    assert not asyncio.iscoroutinefunction(reg.args[0])
    assert reg.kwargs["max_instances"] == 1
    assert "minute=0" in str(reg.kwargs["trigger"]) or "minute='0'" in str(reg.kwargs["trigger"])

    for legacy_id in (
        "run_weekly_agents",
        "run_daily_stories",
        "run_weekly_recycling",
        "run_weekly_radar",
    ):
        assert legacy_id not in added
        mock_inner_scheduler.remove_job.assert_any_call(legacy_id)
