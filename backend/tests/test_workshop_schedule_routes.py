"""
Tests desde specs/programacion-fabricas/spec.md y design.md ("API Changes", AD-7, AD-8)
para `PATCH /api/workshops/schedule`, `PATCH /api/workshops/autorun` y `GET /api/workshops` (`get_hub`).
"""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from models.schemas import User
from routes import workshop_routes
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from tests.conftest import USER_ID
from tests.test_workshops import WorkshopFakeSupabase, _WorkshopQuery, _init_db

CURRENT_USER = User(id=USER_ID, email="user1@example.com")
OTHER_USER = User(id="user-2", email="user2@example.com")


class _ScheduleRouteQuery(_WorkshopQuery):
    pass


class _ScheduleRouteFakeSupabase(WorkshopFakeSupabase):
    def table(self, name: str) -> _ScheduleRouteQuery:
        return _ScheduleRouteQuery(self.store, name)


@pytest.fixture
def db():
    base = _init_db(1)
    fake = _ScheduleRouteFakeSupabase(base.store)
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": CURRENT_USER.id,
            "primary_timezone": "Asia/Kuching",
            "detected_timezone": None,
            "studio_autorun": {"daily_stories": True, "editorial_planner": False},
            "studio_schedule": {
                "editorial_planner": {
                    "freq": "weekly",
                    "day": 6,
                    "hour": 22,
                    "last_skip_notice": "2026-11-15T22:00:00+08:00",
                }
            },
        }
    )
    fake.store["instagram_accounts"].append(
        {
            "id": 2,
            "user_id": OTHER_USER.id,
            "username": "other_account",
            "sector": "Tech",
            "target_audience": "Devs",
            "default_language": "es",
            "primary_timezone": "UTC",
            "studio_autorun": {},
            "studio_schedule": {},
        }
    )

    with (
        patch.object(workshop_routes, "admin_supabase", fake),
        patch.object(workshop_routes, "get_supabase_admin_client", return_value=fake),
        patch.object(ws, "get_supabase_admin_client", return_value=fake),
        patch.object(dest, "get_supabase_admin_client", return_value=fake),
    ):
        yield fake


# ==============================================================================
# 1. PATCH /api/workshops/schedule
# ==============================================================================


def test_patch_schedule_saves_and_returns_next_run_and_editorial_plans_week(client, db):
    """
    Spec: Guardar un horario válido (Editorial semanal viernes 18:00)
    - Guarda en studio_schedule con armed_at y borra last_skip_notice
    - Devuelve next_run (ISO UTC) y plans_week_of (YYYY-MM-DD, lunes)
    """
    res = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "freq": "weekly",
            "day": 4,  # viernes
            "hour": 18,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["workshop_type"] == "editorial_planner"
    assert data["schedule"]["freq"] == "weekly"
    assert data["schedule"]["day"] == 4
    assert data["schedule"]["hour"] == 18
    assert data["next_run"]
    assert datetime.fromisoformat(data["next_run"].replace("Z", "+00:00")) > datetime.now(
        timezone.utc
    )
    assert data["plans_week_of"]
    assert datetime.strptime(data["plans_week_of"], "%Y-%m-%d").weekday() == 0  # lunes

    saved = db.store["instagram_accounts"][0]["studio_schedule"]["editorial_planner"]
    assert saved["freq"] == "weekly"
    assert saved["day"] == 4
    assert saved["hour"] == 18
    assert saved.get("armed_at")
    assert not saved.get("last_skip_notice")


def test_patch_schedule_daily_stories_allows_omitting_day(client, db):
    res = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 1,
            "workshop_type": "daily_stories",
            "freq": "daily",
            "hour": 8,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["schedule"]["freq"] == "daily"
    assert data["schedule"]["hour"] == 8
    assert data.get("plans_week_of") is None


@pytest.mark.parametrize(
    "workshop_type,freq",
    [
        ("editorial_planner", "daily"),
        ("repurposing_evergreen", "daily"),
        ("radar_intelligence", "daily"),
        ("daily_stories", "biweekly"),
    ],
)
def test_patch_schedule_422_on_disallowed_frequency_without_mutating(
    client, db, workshop_type, freq
):
    """Spec: Frecuencia no permitida para la fábrica -> 422 y no modifica lo guardado."""
    before = dict(db.store["instagram_accounts"][0]["studio_schedule"])
    res = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 1,
            "workshop_type": workshop_type,
            "freq": freq,
            "day": 0,
            "hour": 9,
        },
    )
    assert res.status_code == 422
    assert db.store["instagram_accounts"][0]["studio_schedule"] == before


@pytest.mark.parametrize("workshop_type", ["rapid_reaction", "learning", "telegram"])
def test_patch_schedule_422_on_factory_without_schedule(client, db, workshop_type):
    """Spec: Fábrica sin horario -> 422."""
    res = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 1,
            "workshop_type": workshop_type,
            "freq": "weekly",
            "day": 0,
            "hour": 9,
        },
    )
    assert res.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "freq": "weekly",
            "hour": 18,
        },  # day ausente
        {
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "freq": "weekly",
            "day": -1,
            "hour": 18,
        },
        {
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "freq": "weekly",
            "day": 7,
            "hour": 18,
        },
        {"account_id": 1, "workshop_type": "daily_stories", "freq": "daily", "hour": -1},
        {"account_id": 1, "workshop_type": "daily_stories", "freq": "daily", "hour": 24},
    ],
)
def test_patch_schedule_422_on_missing_day_or_invalid_ranges(client, db, payload):
    res = client.patch("/api/workshops/schedule", json=payload)
    assert res.status_code == 422


def test_patch_schedule_403_and_404_ownership_guards(client, db):
    """Spec: Horario de una cuenta ajena -> 403 sin modificar; inexistente -> 404."""
    res_403 = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 2,
            "workshop_type": "daily_stories",
            "freq": "daily",
            "hour": 9,
        },
    )
    assert res_403.status_code == 403
    assert db.store["instagram_accounts"][1]["studio_schedule"] == {}

    res_404 = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 999,
            "workshop_type": "daily_stories",
            "freq": "daily",
            "hour": 9,
        },
    )
    assert res_404.status_code == 404


# ==============================================================================
# 2. PATCH /api/workshops/autorun FIJA ARMED_AT
# ==============================================================================


def test_patch_autorun_enabled_true_sets_armed_at(client, db):
    """AD-8: activar el interruptor fija armed_at = now (UTC) en la entrada de la fábrica."""
    res = client.patch(
        "/api/workshops/autorun",
        json={
            "account_id": 1,
            "workshop_type": "radar_intelligence",
            "enabled": True,
        },
    )
    assert res.status_code == 200
    assert res.json() == {"workshop_type": "radar_intelligence", "enabled": True}

    sched_entry = (
        db.store["instagram_accounts"][0]["studio_schedule"].get("radar_intelligence") or {}
    )
    assert sched_entry.get("armed_at")
    assert datetime.fromisoformat(sched_entry["armed_at"].replace("Z", "+00:00")).tzinfo is not None


# ==============================================================================
# 3. GET /api/workshops (get_hub)
# ==============================================================================


def test_get_hub_returns_schedule_next_run_and_plans_week(client, db):
    """
    Design API Changes:
    - Fábricas con horario: devuelven schedule {freq, day, hour, timezone}.
    - Con interruptor activo: next_run != null (y Editorial incluye plans_week_of).
    - Con interruptor apagado: schedule sigue presente para precargar el popover, next_run es null.
    - Fábricas sin horario (rapid_reaction): schedule, next_run y plans_week_of son null.
    """
    res = client.get("/api/workshops?account_id=1")
    assert res.status_code == 200
    by_type = {item["workshop_type"]: item for item in res.json()}

    # Stories: autorun=True, default daily 07:00 en Asia/Kuching
    stories = by_type["daily_stories"]
    assert stories["autorun"] is True
    assert stories["schedule"]["freq"] == "daily"
    assert stories["schedule"]["hour"] == 7
    assert stories["schedule"]["timezone"] == "Asia/Kuching"
    assert stories["next_run"] is not None
    assert stories["plans_week_of"] is None

    # Editorial: autorun=False, schedule guardado devuelto, next_run=None
    editorial = by_type["editorial_planner"]
    assert editorial["autorun"] is False
    assert editorial["schedule"]["freq"] == "weekly"
    assert editorial["schedule"]["day"] == 6
    assert editorial["schedule"]["hour"] == 22
    assert editorial["schedule"]["timezone"] == "Asia/Kuching"
    assert editorial["next_run"] is None

    # Editorial con autorun=True sí devuelve next_run y plans_week_of
    db.store["instagram_accounts"][0]["studio_autorun"]["editorial_planner"] = True
    res_ed_on = client.get("/api/workshops?account_id=1")
    assert res_ed_on.status_code == 200
    ed_on = next(i for i in res_ed_on.json() if i["workshop_type"] == "editorial_planner")
    assert ed_on["next_run"] is not None
    assert ed_on["plans_week_of"] is not None
    assert datetime.strptime(ed_on["plans_week_of"], "%Y-%m-%d").weekday() == 0

    # Reacción Rápida: sin horario
    rapid = by_type["rapid_reaction"]
    assert rapid["schedule"] is None
    assert rapid["next_run"] is None
    assert rapid["plans_week_of"] is None


# ==============================================================================
# 4. AD-9: EDITORIAL EN LUNES LIMITADO A 00:00-06:00 EN PATCH /schedule
# ==============================================================================


def test_patch_schedule_editorial_monday_06_ok_and_07_23_rejected(client, db):
    """Spec (Editorial en lunes): lunes 06:00 -> 200; 07:00 y 23:00 -> 422 sin mutar."""
    res_ok = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "freq": "weekly",
            "day": 0,
            "hour": 6,
        },
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["schedule"]["day"] == 0
    assert res_ok.json()["schedule"]["hour"] == 6

    before = dict(db.store["instagram_accounts"][0]["studio_schedule"]["editorial_planner"])
    for bad_hour in (7, 23):
        res_bad = client.patch(
            "/api/workshops/schedule",
            json={
                "account_id": 1,
                "workshop_type": "editorial_planner",
                "freq": "weekly",
                "day": 0,
                "hour": bad_hour,
            },
        )
        assert res_bad.status_code == 422
        assert db.store["instagram_accounts"][0]["studio_schedule"]["editorial_planner"] == before

    # Otros días del Editorial y otras fábricas en lunes siguen permitiendo >= 7
    res_tue = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "freq": "weekly",
            "day": 1,
            "hour": 23,
        },
    )
    assert res_tue.status_code == 200

    res_radar = client.patch(
        "/api/workshops/schedule",
        json={
            "account_id": 1,
            "workshop_type": "radar_intelligence",
            "freq": "weekly",
            "day": 0,
            "hour": 23,
        },
    )
    assert res_radar.status_code == 200
