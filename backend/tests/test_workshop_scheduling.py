"""
Tests para la programación y ejecución programada de los talleres (migrados a `run_scheduled_workshops`):
- Idempotencia por ocurrencia (Stories Diarias, Reciclaje y Radar)
- Comprobación de studio_autorun apagado o cuentas inactivas
- Sin incidencias → almacén automático (status="stored", borradores en posts)
- Con incidencias → sala de revisión (status="review", review_issues en metadata)
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

import main
from models.schemas import ReviewMode
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from tests.test_workshops import WorkshopFakeSupabase, _init_db

ACTIVE_ACCOUNT = {
    "id": 1,
    "is_active": True,
    "username": "brand_test",
    "primary_timezone": "Europe/Madrid",
    "detected_timezone": None,
    "default_language": "es",
    "banned_phrases": ["prohibido"],
    "studio_autorun": {
        "daily_stories": True,
        "repurposing_evergreen": True,
        "radar_intelligence": True,
    },
    "studio_schedule": {},
}


@pytest.fixture
def db() -> WorkshopFakeSupabase:
    fake = _init_db(1, studio_autorun=ACTIVE_ACCOUNT["studio_autorun"])
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": "user-1",
            "primary_timezone": "Europe/Madrid",
            "is_active": True,
            "banned_phrases": ["prohibido"],
            "studio_schedule": {},
        }
    )
    with (
        patch.object(ws, "get_supabase_admin_client", return_value=fake),
        patch.object(dest, "get_supabase_admin_client", return_value=fake),
        patch.object(main, "get_supabase_admin_client", return_value=fake),
        patch.object(main, "admin_supabase", fake),
    ):
        yield fake


# ==============================================================================
# 1. IDEMPOTENCIA POR OCURRENCIA
# ==============================================================================


class TestSchedulingIdempotency:
    def test_daily_stories_skips_when_session_already_ran_today(self, db):
        # Lunes 2026-10-26 10:00 Madrid (ocurrencia de hoy = 07:00 Madrid)
        tz = ZoneInfo("Europe/Madrid")
        local_now = datetime(2026, 10, 26, 10, 0, tzinfo=tz)
        occ_utc = datetime(2026, 10, 26, 7, 5, tzinfo=tz).astimezone(timezone.utc)
        db.store["instagram_accounts"][0]["studio_autorun"] = {"daily_stories": True}
        db.store["workshop_sessions"].append(
            {
                "id": "s-today",
                "account_id": 1,
                "workshop_type": "daily_stories",
                "trigger": "scheduled",
                "status": "stored",
                "created_at": occ_utc.isoformat(),
            }
        )
        start_mock = AsyncMock(return_value={"status": "stored"})

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.start_session", start_mock),
        ):
            main.run_scheduled_workshops()

        start_mock.assert_not_called()

    def test_daily_stories_runs_when_no_session_today(self, db):
        local_now = datetime(2026, 10, 26, 8, 30, tzinfo=ZoneInfo("Europe/Madrid"))
        db.store["instagram_accounts"][0]["studio_autorun"] = {"daily_stories": True}
        start_mock = AsyncMock(return_value={"status": "stored"})

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.start_session", start_mock),
        ):
            main.run_scheduled_workshops()

        start_mock.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")

    def test_weekly_recycling_skips_when_session_already_ran_this_week(self, db):
        tz = ZoneInfo("Europe/Madrid")
        local_now = datetime(2026, 10, 26, 8, 0, tzinfo=tz)  # lunes 08:00 Madrid
        ran_utc = datetime(2026, 10, 26, 6, 5, tzinfo=tz).astimezone(timezone.utc)
        db.store["instagram_accounts"][0]["studio_autorun"] = {"repurposing_evergreen": True}
        db.store["workshop_sessions"].append(
            {
                "id": "rec-mon",
                "account_id": 1,
                "workshop_type": "repurposing_evergreen",
                "trigger": "scheduled",
                "status": "stored",
                "created_at": ran_utc.isoformat(),
            }
        )
        run_next_mock = AsyncMock(return_value={"status": "stored"})

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.run_next_in_queue", run_next_mock),
        ):
            main.run_scheduled_workshops()

        run_next_mock.assert_not_called()

    def test_weekly_recycling_runs_when_no_session_this_week(self, db):
        local_now = datetime(2026, 10, 26, 6, 30, tzinfo=ZoneInfo("Europe/Madrid"))
        db.store["instagram_accounts"][0]["studio_autorun"] = {"repurposing_evergreen": True}
        run_next_mock = AsyncMock(return_value={"status": "stored"})

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.run_next_in_queue", run_next_mock),
        ):
            main.run_scheduled_workshops()

        run_next_mock.assert_awaited_once_with(1)

    def test_weekly_radar_skips_when_session_already_ran_this_week(self, db):
        tz = ZoneInfo("Europe/Madrid")
        local_now = datetime(2026, 10, 26, 8, 0, tzinfo=tz)
        ran_utc = datetime(2026, 10, 26, 7, 5, tzinfo=tz).astimezone(timezone.utc)
        db.store["instagram_accounts"][0]["studio_autorun"] = {"radar_intelligence": True}
        db.store["workshop_sessions"].append(
            {
                "id": "rad-mon",
                "account_id": 1,
                "workshop_type": "radar_intelligence",
                "trigger": "scheduled",
                "status": "dispatched",
                "created_at": ran_utc.isoformat(),
            }
        )
        start_mock = AsyncMock(return_value={"status": "dispatched"})

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.start_session", start_mock),
        ):
            main.run_scheduled_workshops()

        start_mock.assert_not_called()

    def test_weekly_radar_runs_when_no_session_this_week(self, db):
        local_now = datetime(2026, 10, 26, 7, 30, tzinfo=ZoneInfo("Europe/Madrid"))
        db.store["instagram_accounts"][0]["studio_autorun"] = {"radar_intelligence": True}
        start_mock = AsyncMock(return_value={"status": "dispatched"})

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.start_session", start_mock),
        ):
            main.run_scheduled_workshops()

        start_mock.assert_awaited_once_with(1, "radar_intelligence", {}, "scheduled")

    def test_manual_session_does_not_satisfy_scheduled_occurrence(self, db):
        tz = ZoneInfo("Europe/Madrid")
        local_now = datetime(2026, 10, 26, 7, 30, tzinfo=tz)
        manual_utc = datetime(2026, 10, 26, 7, 5, tzinfo=tz).astimezone(timezone.utc)
        db.store["instagram_accounts"][0]["studio_autorun"] = {"daily_stories": True}
        db.store["workshop_sessions"].append(
            {
                "id": "s-manual",
                "account_id": 1,
                "workshop_type": "daily_stories",
                "trigger": "manual",
                "status": "stored",
                "created_at": manual_utc.isoformat(),
            }
        )
        start_mock = AsyncMock(return_value={"status": "stored"})

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.start_session", start_mock),
        ):
            main.run_scheduled_workshops()

        start_mock.assert_awaited_once_with(1, "daily_stories", {}, "scheduled")


# ==============================================================================
# 2. STUDIO_AUTORUN APAGADO O INACTIVO
# ==============================================================================


class TestAutorunDisabled:
    def test_daily_stories_skips_when_autorun_disabled(self, db):
        local_now = datetime(2026, 10, 26, 7, 10, tzinfo=ZoneInfo("Europe/Madrid"))
        db.store["instagram_accounts"][0]["studio_autorun"] = {"daily_stories": False}
        start_mock = AsyncMock()

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.start_session", start_mock),
        ):
            main.run_scheduled_workshops()

        start_mock.assert_not_called()

    def test_weekly_recycling_skips_when_autorun_disabled(self, db):
        local_now = datetime(2026, 10, 26, 6, 10, tzinfo=ZoneInfo("Europe/Madrid"))
        db.store["instagram_accounts"][0]["studio_autorun"] = {"repurposing_evergreen": False}
        run_next_mock = AsyncMock()

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.run_next_in_queue", run_next_mock),
        ):
            main.run_scheduled_workshops()

        run_next_mock.assert_not_called()

    def test_weekly_radar_skips_when_autorun_disabled(self, db):
        local_now = datetime(2026, 10, 26, 7, 10, tzinfo=ZoneInfo("Europe/Madrid"))
        db.store["instagram_accounts"][0]["studio_autorun"] = {"radar_intelligence": False}
        start_mock = AsyncMock()

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.start_session", start_mock),
        ):
            main.run_scheduled_workshops()

        start_mock.assert_not_called()

    def test_all_jobs_skip_inactive_accounts_even_if_autorun_true(self, db):
        local_now = datetime(2026, 10, 26, 7, 10, tzinfo=ZoneInfo("Europe/Madrid"))
        db.store["instagram_accounts"][0]["is_active"] = False
        start_mock = AsyncMock()
        run_next_mock = AsyncMock()

        with (
            patch("utils.timezones.to_local", return_value=local_now),
            patch("services.hermes.workshops.workshop_service.start_session", start_mock),
            patch("services.hermes.workshops.workshop_service.run_next_in_queue", run_next_mock),
        ):
            main.run_scheduled_workshops()

        start_mock.assert_not_called()
        run_next_mock.assert_not_called()


# ==============================================================================
# 3. SIN INCIDENCIAS → ALMACÉN AUTOMÁTICO (STATUS="STORED")
# ==============================================================================


class TestScheduledWithoutIssuesGoesToStore:
    @pytest.mark.asyncio
    async def test_scheduled_stories_without_issues_transitions_to_stored_with_draft_posts(
        self, db
    ):
        """
        Una ejecución programada sin incidencias (ReviewMode.ON_ISSUE y 0 incidencias)
        deja sus piezas como borradores en 'posts' y la sesión en 'stored' (AD-8/AD-10).
        """
        created = ws.create_session(
            1, "daily_stories", {"topic": "Historias de éxito"}, trigger="scheduled"
        )
        session_id = str(created["id"])

        clean_frames = [
            {"index": 1, "text": "Gancho limpio y directo", "sticker": "quiz"},
            {"index": 2, "text": "Contenido educativo sin palabras prohibidas", "sticker": "poll"},
            {"index": 3, "text": "Llamada a la acción al final", "sticker": "link"},
        ]
        story_obj = MagicMock(
            frames=[MagicMock(text=f["text"], sticker=f["sticker"]) for f in clean_frames],
            model_dump=lambda: {"frames": clean_frames},
        )

        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_brand_rules", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story", return_value=story_obj
            ),
        ):
            await ws.run_line(session_id)

        session = ws.get_session(session_id)
        assert session["status"] == "stored"
        assert session["stage"] == "destination"

        post_ids = session["metadata"].get("post_ids") or []
        assert len(post_ids) == 1

        stored_post = next(p for p in db.store["posts"] if p["id"] == post_ids[0])
        assert stored_post["status"] == "draft"
        assert stored_post["content_format"] == "story"
        assert stored_post["instagram_account_id"] == 1
        assert stored_post["user_id"] == "user-1"


# ==============================================================================
# 4. CON INCIDENCIAS → SALA DE REVISIÓN (STATUS="REVIEW")
# ==============================================================================


class TestScheduledWithIssuesGoesToReview:
    @pytest.mark.asyncio
    async def test_scheduled_stories_with_issues_pauses_in_review_room(self, db):
        """
        Si la ejecución programada tiene incidencias (ReviewMode.ON_ISSUE con issues),
        no va a almacén: se detiene en 'review' para revisión humana con review_issues.
        """
        created = ws.create_session(
            1, "daily_stories", {"topic": "Historias de éxito"}, trigger="scheduled"
        )
        session_id = str(created["id"])

        flagged_frames = [
            {"index": 1, "text": "palabra " * 40, "sticker": "none"},
            {"index": 2, "text": "Texto normal", "sticker": "none"},
            {"index": 3, "text": "Cierre", "sticker": "none"},
        ]
        story_obj = MagicMock(
            frames=[MagicMock(text=f["text"], sticker=f["sticker"]) for f in flagged_frames],
            model_dump=lambda: {"frames": flagged_frames},
        )

        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_brand_rules", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story", return_value=story_obj
            ),
        ):
            await ws.run_line(session_id)

        session = ws.get_session(session_id)
        assert session["status"] == "review"
        assert session["stage"] == "review"
        assert "review_issues" in session["metadata"]
        assert any("demasiado largo" in issue for issue in session["metadata"]["review_issues"])
        assert any("sticker" in issue for issue in session["metadata"]["review_issues"])
        assert session["metadata"].get("post_ids") is None
        assert len(db.store["posts"]) == 0

    @pytest.mark.asyncio
    async def test_editorial_always_review_mode_stops_in_review_even_when_scheduled(self, db):
        """
        El taller Editorial tiene REVIEW_MODE = ReviewMode.ALWAYS.
        Incluso en ejecución programada ('scheduled'), al finalizar producción y control
        debe ir siempre a 'review', esperando que el usuario apruebe la propuesta.
        """
        from services.hermes.workshops.editorial_workshop import EditorialWorkshop

        workshop = EditorialWorkshop()
        assert workshop.REVIEW_MODE == ReviewMode.ALWAYS

        account = db.store["instagram_accounts"][0]
        session = {
            "id": "ed-session-1",
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "trigger": "scheduled",
            "stage": "fabrication",
            "status": "running",
            "metadata": {},
        }
        db.store["workshop_sessions"].append(session)
        substeps = [
            {"step_key": "context", "payload": {}},
            {"step_key": "plan", "payload": {"plan": {"slots": []}}},
            {"step_key": "panel", "payload": {}},
            {"step_key": "produce", "payload": {}},
            {"step_key": "control", "payload": {"issues": []}},
        ]

        await ws._finish(workshop, session, account, substeps)

        assert session["status"] == "review"
        assert session["stage"] == "review"
