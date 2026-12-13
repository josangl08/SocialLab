"""
Tests desde specs/programacion-fabricas/spec.md y design.md (AD-1..AD-4, AD-8)
para la lógica pura de programación de fábricas (`schedule_service.py`).
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from services.hermes.workshops.schedule_service import (
    ALLOWED_FREQUENCIES,
    DEFAULT_SCHEDULES,
    is_blocked,
    is_due,
    last_occurrence,
    next_occurrence,
    resolve_schedule,
    validate_schedule,
)

UTC = timezone.utc
KUCHING = ZoneInfo("Asia/Kuching")  # UTC+8, sin horario de verano


# ==============================================================================
# 1. DEFAULTS Y RESOLUCIÓN POR FÁBRICA
# ==============================================================================


def test_default_schedules_match_spec():
    """
    Spec: Horario sin guardar
    Stories cada día 07:00; Reciclaje lunes 06:00; Radar lunes 07:00; Editorial domingo 22:00.
    """
    assert DEFAULT_SCHEDULES["daily_stories"]["freq"] == "daily"
    assert DEFAULT_SCHEDULES["daily_stories"]["hour"] == 7

    assert DEFAULT_SCHEDULES["repurposing_evergreen"]["freq"] == "weekly"
    assert DEFAULT_SCHEDULES["repurposing_evergreen"]["day"] == 0  # lunes
    assert DEFAULT_SCHEDULES["repurposing_evergreen"]["hour"] == 6

    assert DEFAULT_SCHEDULES["radar_intelligence"]["freq"] == "weekly"
    assert DEFAULT_SCHEDULES["radar_intelligence"]["day"] == 0  # lunes
    assert DEFAULT_SCHEDULES["radar_intelligence"]["hour"] == 7

    assert DEFAULT_SCHEDULES["editorial_planner"]["freq"] == "weekly"
    assert DEFAULT_SCHEDULES["editorial_planner"]["day"] == 6  # domingo
    assert DEFAULT_SCHEDULES["editorial_planner"]["hour"] == 22


def test_resolve_schedule_returns_default_copy_or_saved_and_none_for_non_programmable():
    default_stories = resolve_schedule(None, "daily_stories")
    assert default_stories is not None
    assert default_stories["freq"] == "daily"
    assert default_stories["hour"] == 7
    default_stories["hour"] = 19
    assert DEFAULT_SCHEDULES["daily_stories"]["hour"] == 7

    saved = {
        "editorial_planner": {
            "freq": "biweekly",
            "day": 4,
            "hour": 18,
            "armed_at": "2026-11-20T10:00:00+00:00",
        }
    }
    resolved = resolve_schedule(saved, "editorial_planner")
    assert resolved["freq"] == "biweekly"
    assert resolved["day"] == 4
    assert resolved["hour"] == 18
    assert resolved["armed_at"] == "2026-11-20T10:00:00+00:00"

    assert resolve_schedule({}, "rapid_reaction") is None
    assert resolve_schedule({}, "learning") is None
    assert resolve_schedule({}, "telegram") is None


# ==============================================================================
# 2. VALIDACIÓN DE FRECUENCIAS, DÍAS, RANGOS Y FÁBRICAS SIN HORARIO
# ==============================================================================


def test_allowed_frequencies_by_factory():
    assert set(ALLOWED_FREQUENCIES["editorial_planner"]) == {"weekly", "biweekly"}
    assert set(ALLOWED_FREQUENCIES["daily_stories"]) == {"daily", "weekly"}
    assert set(ALLOWED_FREQUENCIES["repurposing_evergreen"]) == {"weekly", "biweekly"}
    assert set(ALLOWED_FREQUENCIES["radar_intelligence"]) == {"weekly", "biweekly"}


@pytest.mark.parametrize(
    "factory", ["editorial_planner", "repurposing_evergreen", "radar_intelligence"]
)
def test_validate_schedule_rejects_daily_for_weekly_factories(factory):
    """Spec: Frecuencia no permitida para la fábrica (Editorial, Reciclaje, Radar)."""
    with pytest.raises(ValueError):
        validate_schedule(factory, "daily", None, 9)


def test_validate_schedule_rejects_biweekly_for_stories():
    with pytest.raises(ValueError):
        validate_schedule("daily_stories", "biweekly", 0, 7)


@pytest.mark.parametrize("factory", ["rapid_reaction", "learning", "telegram", "unknown_factory"])
def test_validate_schedule_rejects_factories_without_schedule(factory):
    """Spec: Fábrica sin horario."""
    with pytest.raises(ValueError):
        validate_schedule(factory, "weekly", 0, 9)


@pytest.mark.parametrize("freq", ["weekly", "biweekly"])
def test_validate_schedule_requires_day_unless_daily(freq):
    with pytest.raises(ValueError):
        validate_schedule("editorial_planner", freq, None, 18)


def test_validate_schedule_allows_missing_day_for_daily():
    validate_schedule("daily_stories", "daily", None, 7)


@pytest.mark.parametrize("bad_day", [-1, 7, 99])
def test_validate_schedule_rejects_out_of_range_day(bad_day):
    with pytest.raises(ValueError):
        validate_schedule("editorial_planner", "weekly", bad_day, 18)


@pytest.mark.parametrize("bad_hour", [-1, 24, 25])
def test_validate_schedule_rejects_out_of_range_hour(bad_hour):
    with pytest.raises(ValueError):
        validate_schedule("daily_stories", "daily", None, bad_hour)


def test_validate_schedule_accepts_valid_boundaries():
    validate_schedule("editorial_planner", "weekly", 0, 0)
    validate_schedule("editorial_planner", "biweekly", 6, 23)
    validate_schedule("daily_stories", "weekly", 4, 12)


# ==============================================================================
# 3. LAST_OCCURRENCE Y NEXT_OCCURRENCE (UTC Y UTC+8 CON CRUCE DE DÍA)
# ==============================================================================


def test_last_and_next_occurrence_daily_utc():
    # Exactamente a la hora -> last es esa hora, next es mañana
    exact = datetime(2026, 11, 24, 7, 0, tzinfo=UTC)
    assert last_occurrence(exact, "daily", 0, 7) == datetime(2026, 11, 24, 7, 0, tzinfo=UTC)
    assert next_occurrence(exact, "daily", 0, 7) == datetime(2026, 11, 25, 7, 0, tzinfo=UTC)

    # Antes de la hora -> last es ayer, next es hoy
    before = datetime(2026, 11, 24, 6, 59, tzinfo=UTC)
    assert last_occurrence(before, "daily", 0, 7) == datetime(2026, 11, 23, 7, 0, tzinfo=UTC)
    assert next_occurrence(before, "daily", 0, 7) == datetime(2026, 11, 24, 7, 0, tzinfo=UTC)


def test_last_and_next_occurrence_weekly_utc_and_utc8_day_crossing():
    # 2026-11-22 23:30 UTC es domingo en UTC, pero lunes 2026-11-23 07:30 en UTC+8
    utc_instant = datetime(2026, 11, 22, 23, 30, tzinfo=UTC)
    local_kuching = utc_instant.astimezone(KUCHING)
    assert local_kuching.weekday() == 0  # lunes

    # En UTC+8 (lunes 07:30), la última ocurrencia de lunes 07:00 es hoy lunes 23 a las 07:00+08:00
    assert last_occurrence(local_kuching, "weekly", 0, 7) == datetime(
        2026, 11, 23, 7, 0, tzinfo=KUCHING
    )
    assert next_occurrence(local_kuching, "weekly", 0, 7) == datetime(
        2026, 11, 30, 7, 0, tzinfo=KUCHING
    )

    # Si fuera lunes 06:45 UTC+8 (22:45 UTC domingo), la última de lunes 07:00 fue hace 7 días
    before_local = datetime(2026, 11, 22, 22, 45, tzinfo=UTC).astimezone(KUCHING)
    assert last_occurrence(before_local, "weekly", 0, 7) == datetime(
        2026, 11, 16, 7, 0, tzinfo=KUCHING
    )
    assert next_occurrence(before_local, "weekly", 0, 7) == datetime(
        2026, 11, 23, 7, 0, tzinfo=KUCHING
    )

    # En UTC puro a las 23:30 del domingo 22, la última de lunes 07:00 fue el lunes 16
    assert last_occurrence(utc_instant, "weekly", 0, 7) == datetime(2026, 11, 16, 7, 0, tzinfo=UTC)
    assert next_occurrence(utc_instant, "weekly", 0, 7) == datetime(2026, 11, 23, 7, 0, tzinfo=UTC)


def test_last_occurrence_daily_utc8_crosses_utc_midnight():
    # 2026-11-24 23:10 UTC = 2026-11-25 07:10+08:00
    local_kuching = datetime(2026, 11, 24, 23, 10, tzinfo=UTC).astimezone(KUCHING)
    assert last_occurrence(local_kuching, "daily", 0, 7) == datetime(
        2026, 11, 25, 7, 0, tzinfo=KUCHING
    )
    assert next_occurrence(local_kuching, "daily", 0, 7) == datetime(
        2026, 11, 26, 7, 0, tzinfo=KUCHING
    )


# ==============================================================================
# 4. IS_DUE: VENTANA 6H, ARMED_AT, HANDLED, EDITORIAL Y BIWEEKLY (13 vs 14 DÍAS)
# ==============================================================================


def test_is_due_6h_window_boundary():
    """Ventana de 6 h + margen de 5 min: 6:00 y 6:00:30 sí tocan; 6:05 o más no tocan."""
    sched = {"freq": "daily", "day": 0, "hour": 7}
    occ = datetime(2026, 11, 24, 7, 0, tzinfo=KUCHING)

    assert is_due(occ + timedelta(hours=5, minutes=59), sched, []) is True
    assert is_due(occ + timedelta(hours=6), sched, []) is True
    assert is_due(occ + timedelta(hours=6, seconds=30), sched, []) is True
    assert is_due(occ + timedelta(hours=6, minutes=5), sched, []) is False
    assert is_due(occ + timedelta(hours=6, minutes=10), sched, []) is False


def test_is_due_respects_armed_at():
    """Spec: Activar o guardar después de la ocurrencia no lanza la ocurrencia ya pasada."""
    occ = datetime(2026, 11, 24, 7, 0, tzinfo=KUCHING)
    now = occ + timedelta(hours=1)

    # armed_at posterior a la ocurrencia -> NO toca
    sched_after = {
        "freq": "daily",
        "day": 0,
        "hour": 7,
        "armed_at": (occ + timedelta(minutes=5)).astimezone(UTC).isoformat(),
    }
    assert is_due(now, sched_after, []) is False

    # armed_at exactamente igual a la ocurrencia -> tampoco (requiere occ > armed_at)
    sched_equal = {
        "freq": "daily",
        "day": 0,
        "hour": 7,
        "armed_at": occ.astimezone(UTC).isoformat(),
    }
    assert is_due(now, sched_equal, []) is False

    # armed_at anterior a la ocurrencia -> sí toca
    sched_before = {
        "freq": "daily",
        "day": 0,
        "hour": 7,
        "armed_at": (occ - timedelta(minutes=1)).astimezone(UTC).isoformat(),
    }
    assert is_due(now, sched_before, []) is True


def test_is_due_skips_when_scheduled_session_already_created_since_occurrence():
    occ = datetime(2026, 11, 24, 7, 0, tzinfo=KUCHING)
    now = occ + timedelta(hours=2)
    sched = {"freq": "daily", "day": 0, "hour": 7}

    # Sesión programada creada desde la ocurrencia -> ya no toca
    sessions = [
        {
            "trigger": "scheduled",
            "created_at": (occ + timedelta(minutes=2)).astimezone(UTC).isoformat(),
        }
    ]
    assert is_due(now, sched, sessions) is False

    # Una sesión manual posterior a occ NO satisface la ocurrencia programada
    manual_only = [
        {
            "trigger": "manual",
            "created_at": (occ + timedelta(minutes=2)).astimezone(UTC).isoformat(),
        }
    ]
    assert is_due(now, sched, manual_only) is True


def test_is_due_biweekly_13_vs_14_days():
    """Spec: Cada 2 semanas — última sesión de 13 días no lanza; de 14 días sí lanza."""
    occ = datetime(2026, 11, 23, 6, 0, tzinfo=KUCHING)  # lunes 06:00
    now = occ + timedelta(minutes=15)
    sched = {"freq": "biweekly", "day": 0, "hour": 6}

    # Sin sesiones previas -> toca
    assert is_due(now, sched, []) is True

    # Última sesión programada hace exactamente 13 días -> NO toca (> 13 días requerido)
    sess_13d = [
        {
            "trigger": "scheduled",
            "created_at": (now - timedelta(days=13)).astimezone(UTC).isoformat(),
        }
    ]
    assert is_due(now, sched, sess_13d) is False

    # Última sesión programada hace 14 días -> SÍ toca
    sess_14d = [
        {
            "trigger": "scheduled",
            "created_at": (now - timedelta(days=14)).astimezone(UTC).isoformat(),
        }
    ]
    assert is_due(now, sched, sess_14d) is True


def test_is_due_skips_handled_occurrence():
    """Reciclaje sin candidatos (u otra ocurrencia ya resuelta) marca handled_occurrence y no repite."""
    occ = datetime(2026, 11, 23, 6, 0, tzinfo=KUCHING)
    now = occ + timedelta(hours=2)

    sched_same = {"freq": "weekly", "day": 0, "hour": 6, "handled_occurrence": occ.isoformat()}
    assert is_due(now, sched_same, []) is False

    # Una ocurrencia anterior ya manejada no bloquea la ocurrencia actual
    sched_prev = {
        "freq": "weekly",
        "day": 0,
        "hour": 6,
        "handled_occurrence": (occ - timedelta(days=7)).isoformat(),
    }
    assert is_due(now, sched_prev, []) is True


def test_is_due_editorial_week_rule():
    """
    Spec (opción A, coherente con AD-7 / next_planning_week):
    En Editorial, solo arranca si primer lunes >= fecha local de occ == primer lunes >= fecha local de ahora.
    """
    # Lunes 2026-11-23 22:00 -> mismo lunes 23:30 (< 6 h): misma semana (2026-11-23) -> SÍ
    occ_mon = datetime(2026, 11, 23, 22, 0, tzinfo=KUCHING)
    sched_mon = {"freq": "weekly", "day": 0, "hour": 22}
    assert (
        is_due(
            occ_mon + timedelta(hours=1, minutes=30),
            sched_mon,
            [],
            workshop_type="editorial_planner",
        )
        is True
    )

    # Lunes 2026-11-23 22:00 -> martes 2026-11-24 01:00 (< 6 h): cambia de 2026-11-23 a 2026-11-30 -> NO
    assert (
        is_due(occ_mon + timedelta(hours=3), sched_mon, [], workshop_type="editorial_planner")
        is False
    )

    # Domingo 2026-11-22 22:00 -> domingo 23:30 y lunes 01:00 (< 6 h): ambos planifican 2026-11-23 -> SÍ
    occ_sun = datetime(2026, 11, 22, 22, 0, tzinfo=KUCHING)
    sched_sun = {"freq": "weekly", "day": 6, "hour": 22}
    assert (
        is_due(
            occ_sun + timedelta(hours=1, minutes=30),
            sched_sun,
            [],
            workshop_type="editorial_planner",
        )
        is True
    )
    assert (
        is_due(occ_sun + timedelta(hours=3), sched_sun, [], workshop_type="editorial_planner")
        is True
    )

    # La regla de semana no aplica al resto de fábricas
    assert (
        is_due(occ_mon + timedelta(hours=3), sched_mon, [], workshop_type="radar_intelligence")
        is True
    )


# ==============================================================================
# 5. IS_BLOCKED: ESTADOS BLOQUEANTES Y PROPUESTA DEL EDITORIAL
# ==============================================================================


@pytest.mark.parametrize("status", ["running", "paused", "review", "ready"])
def test_is_blocked_true_for_pending_session_statuses(status):
    assert is_blocked([{"status": status}], False) is True


@pytest.mark.parametrize("status", ["stored", "queued", "failed", "dispatched", "discarded"])
def test_is_blocked_false_for_non_blocking_statuses(status):
    """Spec: Estados que no bloquean."""
    assert is_blocked([{"status": status}], False) is False


def test_is_blocked_pending_proposal_only_for_editorial():
    """Spec: Editorial con propuesta pendiente; en el resto no bloquea."""
    assert is_blocked([], True, workshop_type="editorial_planner") is True
    assert is_blocked([], False, workshop_type="editorial_planner") is False

    for other in ("daily_stories", "repurposing_evergreen", "radar_intelligence"):
        assert is_blocked([], True, workshop_type=other) is False


# ==============================================================================
# 6. AD-9: EDITORIAL EN LUNES LIMITADO A 00:00-06:00
# ==============================================================================


def test_validate_schedule_editorial_monday_allows_00_to_06_and_rejects_07_to_23():
    """Spec (Editorial en lunes) + AD-9: lunes 06:00 sí; 07:00 y 23:00 no; resto sin cambio."""
    validate_schedule("editorial_planner", "weekly", 0, 0)
    validate_schedule("editorial_planner", "weekly", 0, 6)
    validate_schedule("editorial_planner", "biweekly", 0, 6)

    for bad_hour in (7, 23):
        with pytest.raises(ValueError):
            validate_schedule("editorial_planner", "weekly", 0, bad_hour)
        with pytest.raises(ValueError):
            validate_schedule("editorial_planner", "biweekly", 0, bad_hour)

    # Otros días del Editorial sin cambio
    validate_schedule("editorial_planner", "weekly", 1, 7)
    validate_schedule("editorial_planner", "weekly", 1, 23)
    validate_schedule("editorial_planner", "weekly", 6, 22)

    # Otras fábricas en lunes sin cambio
    validate_schedule("repurposing_evergreen", "weekly", 0, 7)
    validate_schedule("repurposing_evergreen", "weekly", 0, 23)
    validate_schedule("radar_intelligence", "weekly", 0, 7)
    validate_schedule("radar_intelligence", "weekly", 0, 23)
    validate_schedule("daily_stories", "weekly", 0, 23)
