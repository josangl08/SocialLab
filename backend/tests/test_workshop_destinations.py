"""
Tests de la Fase 3 de Hermes Studio: Sala de revisión (AD-5), Destino (AD-8),
encadenamiento (AD-9), cola de Reciclaje y almacén automático (AD-10) e
influencias de las decisiones.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.responses import JSONResponse

from models.schemas import User, WorkshopType
from services.hermes import memory
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from services.hermes.workshops.workshop_service import (
    WorkshopConflict,
    WorkshopInvalid,
    add_review_comment,
    continue_session,
    create_session,
    get_session,
    patch_recycling_queue,
    piece_target,
    refresh_recycling_queue,
    request_piece_regeneration,
    run_next_in_queue,
)
from tests.test_workshops import WorkshopFakeSupabase, _init_db

USER = User(id="user-1", email="a@b.c")


@pytest.fixture
def db() -> WorkshopFakeSupabase:
    fake = _init_db(1)
    fake.store["instagram_accounts"][0].update(
        {"user_id": "user-1", "primary_timezone": "Asia/Kuching"}
    )
    with (
        patch.object(ws, "get_supabase_admin_client", return_value=fake),
        patch.object(dest, "get_supabase_admin_client", return_value=fake),
    ):
        yield fake


def _session(
    db: WorkshopFakeSupabase,
    workshop_type: str,
    payloads: Dict[str, Dict[str, Any]],
    status: str = "ready",
    metadata: Optional[Dict[str, Any]] = None,
    trigger: str = "manual",
) -> str:
    created = create_session(1, workshop_type, {"topic": "Tema"}, trigger, metadata)
    for substep in db.store["workshop_substeps"]:
        if str(substep["session_id"]) == str(created["id"]):
            substep.update(status="done", payload=payloads.get(substep["step_key"], {}))
    session = next(s for s in db.store["workshop_sessions"] if s["id"] == created["id"])
    session.update(status=status, stage="destination" if status == "ready" else "review")
    return str(created["id"])


RAPID_PIECE = {
    "piece": {
        "format": "carousel",
        "caption": "Gancho potente\nCuerpo",
        "angle": "Explica la noticia",
        "piece": {"slides": [{"index": 1, "role": "cover", "text": "Portada"}]},
    }
}


# --- Destino ---


class TestDispatch:
    def test_save_draft_creates_visible_posts_once(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)

        result = dest.dispatch_session(session_id, "save_draft", USER)

        assert result == {"dispatched": True, "posts_count": 1, "status": "stored"}
        post = db.store["posts"][0]
        assert post["user_id"] == "user-1"
        assert post["instagram_account_id"] == 1
        assert post["status"] == "draft"
        assert post["content_format"] == "carousel"
        assert post["content_structure"] == {
            "slides": [{"index": 1, "role": "cover", "text": "Portada"}]
        }
        assert get_session(session_id)["metadata"]["post_ids"] == [post["id"]]

    def test_double_dispatch_is_409_without_duplicates(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)
        dest.dispatch_session(session_id, "save_draft", USER)

        with pytest.raises(WorkshopConflict):
            dest.dispatch_session(session_id, "save_draft", USER)
        assert len(db.store["posts"]) == 1

    def test_review_must_be_approved_first(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE, status="review")

        with pytest.raises(WorkshopConflict, match="Aprueba"):
            dest.dispatch_session(session_id, "save_draft", USER)

    def test_batch_workshops_reject_publish_now(self, db):
        session_id = _session(
            db, "daily_stories", {"story": {"story": {"frames": [{"index": 1, "text": "Hola"}]}}}
        )

        with pytest.raises(WorkshopInvalid):
            dest.dispatch_session(session_id, "publish_now", USER)

    def test_calendar_without_media_is_rejected_and_keeps_drafts(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)

        with patch("services.scheduler.post_scheduler.PostScheduler") as scheduler:
            with pytest.raises(dest.WorkshopMediaRequired) as error:
                dest.dispatch_session(session_id, "calendar", USER)

        post = db.store["posts"][0]
        assert error.value.post_ids == [post["id"]]
        assert post["status"] == "draft" and post.get("scheduled_at") is None
        assert get_session(session_id)["status"] == "ready"
        scheduler.return_value.schedule_post.assert_not_called()

    def test_calendar_after_adding_media_schedules_in_best_slot(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)
        slot = datetime.now(timezone.utc) + timedelta(days=1)
        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "calendar", USER)
        db.store["posts"][0]["media_url"] = "https://cdn/imagen.jpg"

        with (
            patch.object(dest, "next_best_slots", return_value=[slot]) as slots,
            patch("services.scheduler.post_scheduler.PostScheduler") as scheduler,
        ):
            result = dest.dispatch_session(session_id, "calendar", USER)

        assert result["status"] == "dispatched"
        slots.assert_called_once()
        assert len(db.store["posts"]) == 1
        post = db.store["posts"][0]
        assert (post["status"], post["scheduled_at"]) == ("scheduled", slot.isoformat())
        scheduler.return_value.schedule_post.assert_called_once_with(post["id"], slot)

    def test_in_2h_without_media_is_rejected(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)

        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "in_2h", USER)
        assert db.store["posts"][0]["status"] == "draft"

    def test_in_2h_after_adding_media_schedules_with_job(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)
        target = datetime(2026, 4, 1, 14, 15, tzinfo=timezone.utc)
        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "in_2h", USER)
        db.store["posts"][0]["media_url"] = "https://cdn/imagen.jpg"

        with (
            patch.object(dest, "_in_two_hours", return_value=target) as in_two_hours,
            patch("services.scheduler.post_scheduler.PostScheduler") as scheduler,
        ):
            result = dest.dispatch_session(session_id, "in_2h", USER)

        assert result["status"] == "dispatched"
        in_two_hours.assert_called_once()
        assert len(db.store["posts"]) == 1
        post = db.store["posts"][0]
        assert (post["status"], post["scheduled_at"]) == ("scheduled", target.isoformat())
        scheduler.return_value.schedule_post.assert_called_once_with(post["id"], target)

    def test_in_2h_rounds_to_quarter_hour(self, db):
        target = dest._in_two_hours()

        assert target >= datetime.now(timezone.utc) + timedelta(hours=2) - timedelta(seconds=1)
        assert target.minute % 15 == 0 and target.second == 0

    def test_publish_now_without_media_is_rejected_before_publishing(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)

        with patch.object(dest, "publish_post_now") as publisher:
            with pytest.raises(dest.WorkshopMediaRequired) as error:
                dest.dispatch_session(session_id, "publish_now", USER)

        post = db.store["posts"][0]
        assert error.value.post_ids == [post["id"]]
        assert post["status"] == "draft"
        assert get_session(session_id)["status"] == "ready"
        publisher.assert_not_called()

    def test_publish_now_with_drive_photo_materializes_it_first(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)
        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "publish_now", USER)
        post = db.store["posts"][0]
        post["drive_file_id"] = "drive-1"

        def materialize(row):
            db.store["posts"][0]["media_url"] = "https://cdn/drive.jpg"

        with (
            patch(
                "services.post_media.materialize_drive_media", side_effect=materialize
            ) as materializer,
            patch.object(
                dest, "publish_post_now", return_value=MagicMock(instagram_post_id="ig-1")
            ) as publisher,
        ):
            result = dest.dispatch_session(session_id, "publish_now", USER)

        assert result["status"] == "dispatched"
        assert materializer.call_args.args[0]["id"] == post["id"]
        publisher.assert_called_once_with(post["id"], USER, db)

    def test_publish_now_drive_error_is_invalid_and_releases_session(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)
        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "publish_now", USER)
        db.store["posts"][0]["drive_file_id"] = "drive-1"

        with (
            patch(
                "services.post_media.materialize_drive_media", side_effect=ValueError("recortar")
            ),
            patch.object(dest, "publish_post_now") as publisher,
        ):
            with pytest.raises(WorkshopInvalid, match="recortar"):
                dest.dispatch_session(session_id, "publish_now", USER)

        assert get_session(session_id)["status"] == "ready"
        publisher.assert_not_called()

    def test_publish_now_quota_releases_session_and_keeps_posts(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)
        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "publish_now", USER)
        db.store["posts"][0]["media_url"] = "https://cdn/imagen.jpg"
        quota = JSONResponse(status_code=429, content={"detail": "cupo"})

        with patch.object(dest, "publish_post_now", return_value=quota):
            with pytest.raises(dest.WorkshopQuotaExceeded):
                dest.dispatch_session(session_id, "publish_now", USER)
            with pytest.raises(dest.WorkshopQuotaExceeded):
                dest.dispatch_session(session_id, "publish_now", USER)

        assert get_session(session_id)["status"] == "ready"
        assert len(db.store["posts"]) == 1

    def test_publish_now_success_dispatches_session_and_calls_publisher(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)
        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "publish_now", USER)
        db.store["posts"][0]["media_url"] = "https://cdn/imagen.jpg"

        with patch.object(
            dest, "publish_post_now", return_value=MagicMock(instagram_post_id="ig-123")
        ) as publisher:
            result = dest.dispatch_session(session_id, "publish_now", USER)

        assert result == {"dispatched": True, "posts_count": 1, "status": "dispatched"}
        assert get_session(session_id)["status"] == "dispatched"
        assert len(db.store["posts"]) == 1
        post = db.store["posts"][0]
        publisher.assert_called_once_with(post["id"], USER, db)

    def test_media_required_then_regenerate_then_dispatch(self, db):
        session_id = _session(db, "rapid_reaction", RAPID_PIECE)
        # 1. Intentar despachar al calendario sin imagen -> 422 MEDIA_REQUIRED
        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "calendar", USER)
        assert len(db.store["posts"]) == 1
        assert db.store["posts"][0]["content"] == "Gancho potente\nCuerpo"
        assert get_session(session_id)["metadata"].get("post_ids") == [db.store["posts"][0]["id"]]

        # 2. El usuario pide regenerar la pieza con un nuevo texto
        regenerated_piece = {
            "piece": {
                "format": "carousel",
                "caption": "Nuevo caption regenerado",
                "angle": "Explica la noticia",
                "piece": {"slides": [{"index": 1, "role": "cover", "text": "Portada 2"}]},
            }
        }
        with patch.object(ws, "run_line", new_callable=AsyncMock):
            ws.request_piece_regeneration(session_id, "piece")
            # El borrador viejo se limpió y post_ids se invalidó en metadata
            assert len(db.store["posts"]) == 0
            assert "post_ids" not in get_session(session_id)["metadata"]

            # Simular que termina la regeneración
            substep = next(
                s
                for s in db.store["workshop_substeps"]
                if s["step_key"] == "piece" and str(s["session_id"]) == str(session_id)
            )
            substep.update(status="done", payload=regenerated_piece["piece"])
            next(
                s for s in db.store["workshop_sessions"] if str(s["id"]) == str(session_id)
            ).update(status="ready", stage="destination")

        # 3. Despachar de nuevo: primero falla por media pero crea el borrador con el nuevo caption
        with pytest.raises(dest.WorkshopMediaRequired):
            dest.dispatch_session(session_id, "calendar", USER)
        assert len(db.store["posts"]) == 1
        assert db.store["posts"][0]["content"] == "Nuevo caption regenerado"

        # Añadimos media y despachamos
        db.store["posts"][0]["media_url"] = "https://cdn/foto.jpg"
        slot = datetime.now(timezone.utc) + timedelta(days=1)
        with (
            patch.object(dest, "next_best_slots", return_value=[slot]),
            patch("services.scheduler.post_scheduler.PostScheduler"),
        ):
            result = dest.dispatch_session(session_id, "calendar", USER)

        assert result["status"] == "dispatched"
        assert db.store["posts"][0]["status"] == "scheduled"
        assert db.store["posts"][0]["content"] == "Nuevo caption regenerado"

    def test_editorial_calendar_approves_proposal(self, db):
        # La aprobación única (AD-11) programa los posts de los huecos de la propuesta
        db.store["content_proposals"].append(
            {
                "id": "p1",
                "status": "pending_approval",
                "slots": [{"day": "Wednesday", "post_id": 7}],
            }
        )
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        db.store["posts"].append(
            {"id": 7, "status": "draft", "scheduled_at": future, "drive_file_id": "d1"}
        )
        session_id = _session(
            db,
            "editorial_planner",
            {"produce": {"post_ids": [7], "proposal_id": "p1"}},
            metadata={"proposal_id": "p1"},
        )

        with patch("services.scheduler.post_scheduler.PostScheduler") as scheduler:
            dest.dispatch_session(session_id, "calendar", USER)

        assert db.store["content_proposals"][0]["status"] == "approved"
        assert db.store["posts"][0]["status"] == "scheduled"
        scheduler.return_value.schedule_post.assert_called_once()

    def test_editorial_calendar_rejects_already_resolved_proposal(self, db):
        db.store["content_proposals"].append({"id": "p1", "status": "approved", "slots": []})
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        db.store["posts"].append(
            {"id": 7, "status": "draft", "scheduled_at": future, "drive_file_id": "d1"}
        )
        session_id = _session(
            db,
            "editorial_planner",
            {"produce": {"post_ids": [7], "proposal_id": "p1"}},
            metadata={"proposal_id": "p1"},
        )

        with pytest.raises(WorkshopConflict, match="no está pendiente"):
            dest.dispatch_session(session_id, "calendar", USER)

        session = get_session(session_id)
        assert session["status"] == "dispatched"
        assert session["stage"] == "destination"

    def test_editorial_calendar_rejects_already_rejected_proposal_discards_session(self, db):
        db.store["content_proposals"].append({"id": "p1", "status": "rejected", "slots": []})
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        db.store["posts"].append(
            {"id": 7, "status": "draft", "scheduled_at": future, "drive_file_id": "d1"}
        )
        session_id = _session(
            db,
            "editorial_planner",
            {"produce": {"post_ids": [7], "proposal_id": "p1"}},
            metadata={"proposal_id": "p1"},
        )

        with pytest.raises(WorkshopConflict, match="no está pendiente"):
            dest.dispatch_session(session_id, "calendar", USER)

        session = get_session(session_id)
        assert session["status"] == "discarded"

    def test_editorial_calendar_resolved_proposal_without_media_closes_session(self, db):
        db.store["content_proposals"].append({"id": "p1", "status": "approved", "slots": []})
        db.store["posts"].append({"id": 7, "status": "draft"})
        session_id = _session(
            db,
            "editorial_planner",
            {"produce": {"post_ids": [7], "proposal_id": "p1"}},
            metadata={"proposal_id": "p1"},
        )

        with pytest.raises(WorkshopConflict, match="no está pendiente"):
            dest.dispatch_session(session_id, "calendar", USER)

        assert get_session(session_id)["status"] == "dispatched"

    def test_sync_only_touches_the_session_of_that_proposal(self, db):
        target = _session(
            db, "editorial_planner", {}, status="review", metadata={"proposal_id": "p1"}
        )
        other = _session(
            db, "editorial_planner", {}, status="review", metadata={"proposal_id": "p2"}
        )

        dest.sync_proposal_workshop_session("p1", "reject", 1)

        assert get_session(target)["status"] == "discarded"
        assert get_session(other)["status"] == "review"

    def test_sync_never_raises_when_the_update_fails(self, db):
        client = MagicMock()
        client.table.return_value.update.side_effect = RuntimeError("db caída")
        client.table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
            {"id": "s1", "status": "review"}
        ]

        dest.sync_proposal_workshop_session("p1", "approve", 1, client=client)

    def test_telegram_action_closes_editorial_workshop_session(self, db):
        db.store["content_proposals"].append(
            {"id": "p1", "status": "pending_approval", "slots": []}
        )
        session_id = _session(
            db,
            "editorial_planner",
            {"produce": {"post_ids": [], "proposal_id": "p1"}},
            status="review",
            metadata={"proposal_id": "p1"},
        )

        from services.telegram_service import TelegramService

        service = TelegramService()
        callback = MagicMock()
        callback.from_user.id = 1
        callback.message.message_id = 123
        callback.data = "prop:approve:p1"
        with (
            patch.object(
                service, "_bot_url", return_value="https://api.telegram.org/bot123/editMessageText"
            ),
            patch("services.telegram_service.get_supabase_admin_client", return_value=db),
            patch("httpx.AsyncClient.post", new_callable=AsyncMock),
        ):
            import asyncio

            asyncio.run(service._handle_proposal_callback(callback))

        session = get_session(session_id)
        assert session["status"] == "dispatched"
        assert session["stage"] == "destination"

    def test_telegram_reject_action_discards_editorial_workshop_session(self, db):
        db.store["content_proposals"].append(
            {"id": "p1", "status": "pending_approval", "slots": []}
        )
        session_id = _session(
            db,
            "editorial_planner",
            {"produce": {"post_ids": [], "proposal_id": "p1"}},
            status="review",
            metadata={"proposal_id": "p1"},
        )

        from services.telegram_service import TelegramService

        service = TelegramService()
        callback = MagicMock()
        callback.from_user.id = 1
        callback.message.message_id = 123
        callback.data = "prop:reject:p1"
        with (
            patch.object(
                service, "_bot_url", return_value="https://api.telegram.org/bot123/editMessageText"
            ),
            patch("services.telegram_service.get_supabase_admin_client", return_value=db),
            patch("httpx.AsyncClient.post", new_callable=AsyncMock),
        ):
            import asyncio

            asyncio.run(service._handle_proposal_callback(callback))

        session = get_session(session_id)
        assert session["status"] == "discarded"


class TestBestSlots:
    def test_uses_weekday_hour_in_account_timezone_and_skips_busy_days(self, db):
        account = db.store["instagram_accounts"][0]
        tomorrow = dest.local_today("Asia/Kuching") + timedelta(days=1)
        busy = dest.local_to_utc(
            datetime.combine(tomorrow, datetime.min.time().replace(hour=12)), "Asia/Kuching"
        )
        db.store["posts"].append(
            {
                "id": 1,
                "instagram_account_id": 1,
                "status": "scheduled",
                "scheduled_at": busy.isoformat(),
            }
        )
        empirical = {"best_times_by_weekday": {d: "19:00" for d in range(7)}, "top_times": []}

        with patch.object(dest, "AnalyticsService") as analytics:
            analytics.return_value.get_empirical_scheduling_data.return_value = empirical
            slots = dest.next_best_slots(account, 2)

        local = [dest.to_local(s, "Asia/Kuching") for s in slots]
        assert all(s.hour == 19 for s in local)
        assert tomorrow not in [s.date() for s in local]
        assert len({s.date() for s in local}) == 2


# --- Encadenamiento ---

RADAR = {"synthesis": {"directives": [{"title": "Reels cortos", "summary": "Menos de 15 s"}]}}


class TestChain:
    def test_radar_to_rapid_reaction_loads_trend(self, db):
        source_id = _session(db, "radar_intelligence", RADAR, status="dispatched")
        before = dict(next(s for s in db.store["workshop_sessions"] if str(s["id"]) == source_id))

        created = dest.chain_session(source_id, "rapid_reaction")

        assert created["trigger"] == "chained"
        assert created["status"] == "running"
        assert created["input"]["topic"] == "Reels cortos: Menos de 15 s"
        assert created["metadata"]["source_session_id"] == source_id
        assert next(s for s in db.store["workshop_sessions"] if str(s["id"]) == source_id) == before

    def test_radar_to_editorial_passes_brief(self, db):
        source_id = _session(db, "radar_intelligence", RADAR, status="dispatched")

        created = dest.chain_session(source_id, "editorial_planner")

        assert "Reels cortos" in created["input"]["brief"]

    def test_outside_matrix_is_invalid(self, db):
        source_id = _session(db, "daily_stories", {})

        with pytest.raises(WorkshopInvalid):
            dest.chain_session(source_id, "rapid_reaction")

    def test_unfinished_source_is_conflict(self, db):
        source_id = _session(db, "rapid_reaction", RAPID_PIECE, status="paused")

        with pytest.raises(WorkshopConflict):
            dest.chain_session(source_id, "daily_stories")

    def test_rapid_to_stories_loads_angle_and_hook(self, db):
        source_id = _session(db, "rapid_reaction", RAPID_PIECE)

        created = dest.chain_session(source_id, "daily_stories")

        assert created["input"]["topic"] == "Explica la noticia. Gancho: Gancho potente"

    def test_repurposing_to_editorial_stores_suggested_draft(self, db):
        source_id = _session(db, "repurposing_evergreen", {"repurpose": RAPID_PIECE["piece"]})
        gap = datetime.now(timezone.utc) + timedelta(days=3)

        with patch.object(dest, "next_best_slots", return_value=[gap]):
            created = dest.chain_session(source_id, "editorial_planner")

        assert created["status"] == "stored"
        assert created["stage"] == "destination"
        post = db.store["posts"][0]
        assert post["status"] == "draft" and post["user_id"] == "user-1"
        assert post["ai_metadata"]["suggested_gap"] == gap.isoformat()
        assert created["metadata"]["post_ids"] == [post["id"]]

    def test_editorial_to_stories_loads_post_and_keeps_source_intact(self, db):
        db.store["posts"].extend(
            [
                {
                    "id": 10,
                    "instagram_account_id": 1,
                    "user_id": "user-1",
                    "content": "Post 1 para amplificar\nLínea 2",
                    "content_format": "post",
                },
                {
                    "id": 20,
                    "instagram_account_id": 1,
                    "user_id": "user-1",
                    "content": "Post 2 para reciclar\nLínea 2",
                    "post_type": "CAROUSEL_ALBUM",
                },
            ]
        )
        source_id = _session(
            db, "editorial_planner", {"produce": {"post_ids": [10, 20]}}, status="ready"
        )
        before = dict(next(s for s in db.store["workshop_sessions"] if str(s["id"]) == source_id))

        created = dest.chain_session(source_id, "daily_stories", index=0)

        assert created["trigger"] == "chained"
        assert created["workshop_type"] == "daily_stories"
        assert created["input"]["topic"] == "Amplifica el post: Post 1 para amplificar"
        assert created["input"]["source_post_id"] == 10
        assert created["metadata"]["source_session_id"] == source_id
        assert next(s for s in db.store["workshop_sessions"] if str(s["id"]) == source_id) == before

    def test_editorial_to_repurposing_loads_post_and_keeps_source_intact(self, db):
        db.store["posts"].extend(
            [
                {
                    "id": 10,
                    "instagram_account_id": 1,
                    "user_id": "user-1",
                    "content": "Post 1 para amplificar\nLínea 2",
                    "content_format": "post",
                },
                {
                    "id": 20,
                    "instagram_account_id": 1,
                    "user_id": "user-1",
                    "content": "Post 2 para reciclar\nLínea 2",
                    "post_type": "CAROUSEL_ALBUM",
                },
            ]
        )
        source_id = _session(
            db, "editorial_planner", {"produce": {"post_ids": [10, 20]}}, status="ready"
        )
        before = dict(next(s for s in db.store["workshop_sessions"] if str(s["id"]) == source_id))

        created = dest.chain_session(source_id, "repurposing_evergreen", index=1)

        assert created["trigger"] == "chained"
        assert created["workshop_type"] == "repurposing_evergreen"
        assert created["input"]["source_post"] == "Post 2 para reciclar\nLínea 2"
        assert created["input"]["original_post_type"] == "carousel"
        assert created["input"]["source_post_id"] == 20
        assert created["metadata"]["source_session_id"] == source_id
        assert next(s for s in db.store["workshop_sessions"] if str(s["id"]) == source_id) == before


# --- Sala de revisión ---


class TestReviewRoom:
    def test_comment_learns_rule_for_its_workshop(self, db):
        session_id = _session(db, "daily_stories", {}, status="review")

        def _append(account_id, edit_type, body, resolution, workshop_type=None):
            db.store["account_brand_rules"].append(
                {
                    "id": 9,
                    "account_id": account_id,
                    "source_correction_id": 5,
                    "workshop_type": workshop_type,
                }
            )
            return {"id": 5}

        with patch.object(ws, "append_correction", side_effect=_append) as append:
            result = add_review_comment(
                session_id,
                "story",
                "Ganchos más cortos",
                author_user_id="user-1",
                author_name="jose",
            )

        assert append.call_args.kwargs["workshop_type"] == "daily_stories"
        assert result["rule"]["workshop_type"] == "daily_stories"
        comment = db.store["workshop_review_comments"][0]
        assert (comment["body"], comment["correction_id"], comment["rule_id"]) == (
            "Ganchos más cortos",
            5,
            9,
        )
        assert (comment["author_user_id"], comment["author_name"]) == ("user-1", "jose")

    def test_comment_outside_review_is_conflict(self, db):
        session_id = _session(db, "daily_stories", {}, status="paused")

        with pytest.raises(WorkshopConflict):
            add_review_comment(session_id, "story", "x")

    def test_piece_ref_must_be_the_workshop_piece(self, db):
        session_id = _session(db, "editorial_planner", {}, status="review")

        assert piece_target(session_id, "produce:2") == ("produce", 2)
        with pytest.raises(WorkshopInvalid):
            piece_target(session_id, "plan")
        with pytest.raises(WorkshopInvalid):
            piece_target(session_id, "produce:x")

    @pytest.mark.asyncio
    async def test_regenerate_with_comment_reruns_control_and_returns_to_review(self, db):
        session_id = _session(
            db, "daily_stories", {"story": {"story": {"frames": []}}}, status="review"
        )
        frames = [{"index": i, "text": "Corto", "sticker": "poll"} for i in range(1, 4)]
        story = MagicMock(frames=frames, model_dump=lambda: {"frames": frames})

        key, slot = request_piece_regeneration(session_id, "story")
        with (
            patch(
                "services.hermes.workshops.stories_workshop.generate_story", return_value=story
            ) as gen,
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 3},
            ),
        ):
            await ws.execute_substep(
                session_id, key, slot, custom_instructions="Más corto", refresh_after=True
            )

        assert "Más corto" in gen.call_args.kwargs["topic"]
        session = get_session(session_id)
        control = next(s for s in session["substeps"] if s["step_key"] == "control")
        assert control["status"] == "done" and not control["payload"].get("stale")
        assert session["status"] == "ready"  # sin incidencias, on_issue → Destino

    @pytest.mark.asyncio
    async def test_regenerated_scheduled_piece_waits_in_destination_instead_of_auto_store(self, db):
        """Una programada rehecha desde la Sala de revisión no va sola al Almacén."""
        session_id = _session(
            db,
            "daily_stories",
            {"story": {"story": {"frames": []}}},
            status="review",
            trigger="scheduled",
        )
        frames = [{"index": i, "text": "Corto", "sticker": "poll"} for i in range(1, 4)]
        story = MagicMock(frames=frames, model_dump=lambda: {"frames": frames})

        key, slot = request_piece_regeneration(session_id, "story")
        with (
            patch("services.hermes.workshops.stories_workshop.generate_story", return_value=story),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 3},
            ),
        ):
            await ws.execute_substep(
                session_id, key, slot, custom_instructions="Más corto", refresh_after=True
            )

        session = get_session(session_id)
        assert session["status"] == "ready"
        assert db.store["posts"] == []
        assert "review_refresh" not in session["metadata"]


# --- Almacén automático ---


class TestAutoStore:
    @pytest.mark.asyncio
    async def test_scheduled_stories_without_issues_are_stored_as_drafts(self, db):
        frames = [{"index": i, "text": "Corto", "sticker": "poll"} for i in range(1, 4)]
        story = MagicMock(frames=frames, model_dump=lambda: {"frames": frames, "caption": "Hoy"})

        with (
            patch("services.hermes.workshops.stories_workshop.generate_story", return_value=story),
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
                return_value={"id": 3},
            ),
        ):
            session = await ws.start_session(1, "daily_stories", {"topic": "Tema"}, "scheduled")

        assert session["status"] == "stored"
        post = db.store["posts"][0]
        assert (post["status"], post["content_format"], post["user_id"]) == (
            "draft",
            "story",
            "user-1",
        )
        assert post["content_structure"] == {"topic": "Tema", "frames": frames}
        assert session["metadata"]["post_ids"] == [post["id"]]

    @pytest.mark.asyncio
    async def test_continue_from_queue_starts_fabrication(self, db):
        ids = [
            str(
                create_session(
                    1, "repurposing_evergreen", {"source_post_id": i}, "queue", status="queued"
                )["id"]
            )
            for i in range(3)
        ]
        ws._renumber(ws._open_queue(1))

        # Continuar sobre el candidato del medio (posición 2)
        session = continue_session(ids[1])

        assert (session["status"], session["stage"]) == ("running", "fabrication")
        assert session.get("queue_position") is None

        # Los candidatos restantes quedan renumerados 1..N sin huecos
        remaining = ws._open_queue(1)
        assert [(str(q["id"]), q["queue_position"]) for q in remaining] == [
            (ids[0], 1),
            (ids[2], 2),
        ]


# --- Cola de Reciclaje ---


def _published(
    post_id: int, impressions: int, days_ago: int, post_type: str = "IMAGE", collab: bool = False
):
    return {
        "id": post_id,
        "instagram_account_id": 1,
        "status": "published",
        "is_collaboration": collab,
        "content": f"Post {post_id}",
        "post_type": post_type,
        "publication_date": (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(),
        "post_performance": [{"impressions": impressions}],
    }


class TestRecyclingQueue:
    def test_queue_picks_old_outliers_not_used_recently(self, db):
        db.store["posts"] = [
            _published(1, 100, 100),
            _published(2, 100, 100),
            _published(3, 100, 100),
            _published(4, 500, 100, "CAROUSEL_ALBUM"),  # outlier
            _published(5, 900, 10),  # reciente
            _published(6, 400, 100),  # ya reciclado
            _published(7, 600, 100, collab=True),
        ]
        db.store["workshop_sessions"].append(
            {
                "id": "old",
                "account_id": 1,
                "workshop_type": "repurposing_evergreen",
                "trigger": "manual",
                "status": "dispatched",
                "input": {"source_post_id": 6},
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        )

        queue = refresh_recycling_queue(1)

        assert [q["input"]["source_post_id"] for q in queue] == [4]
        assert queue[0]["input"]["original_post_type"] == "carousel"
        assert queue[0]["queue_position"] == 1
        assert refresh_recycling_queue(1)[0]["id"] == queue[0]["id"]  # idempotente

    def test_queue_is_capped_at_five(self, db):
        db.store["posts"] = [_published(i, 100, 100) for i in range(1, 11)] + [
            _published(100 + i, 1000, 100) for i in range(7)
        ]

        assert len(refresh_recycling_queue(1)) == 5

    def test_reorder_and_remove(self, db):
        ids = [
            str(
                create_session(
                    1, "repurposing_evergreen", {"source_post_id": i}, "queue", status="queued"
                )["id"]
            )
            for i in range(3)
        ]
        ws._renumber(ws._open_queue(1))

        reordered = patch_recycling_queue(ids[2], position=1)
        assert [str(q["id"]) for q in reordered] == [ids[2], ids[0], ids[1]]

        remaining = patch_recycling_queue(ids[0], remove=True)
        assert [(str(q["id"]), q["queue_position"]) for q in remaining] == [
            (ids[2], 1),
            (ids[1], 2),
        ]

    @pytest.mark.asyncio
    async def test_weekly_run_consumes_first_candidate(self, db):
        db.store["posts"] = [
            _published(1, 100, 100),
            _published(2, 100, 100),
            _published(3, 500, 100),
        ]

        with patch.object(ws, "run_line") as run_line:
            session = await run_next_in_queue(1)

        run_line.assert_awaited_once()
        assert session["trigger"] == "scheduled"
        assert session["input"]["source_post_id"] == 3
        assert ws._open_queue(1) == []

    def test_remove_candidate_already_started_returns_409(self, db):
        session_id = str(
            create_session(
                1, "repurposing_evergreen", {"source_post_id": 1}, "queue", status="queued"
            )["id"]
        )
        orig_update = ws._update_session

        def start_then_update(session, *args, **kwargs):
            if kwargs.get("status") == "discarded":
                continue_session(session_id)  # "Continuar" entre la lectura y la escritura
            return orig_update(session, *args, **kwargs)

        with patch.object(ws, "_update_session", side_effect=start_then_update):
            with pytest.raises(WorkshopConflict):
                patch_recycling_queue(session_id, remove=True)

        assert get_session(session_id)["status"] == "running"

    @pytest.mark.asyncio
    async def test_weekly_run_skips_candidate_started_by_user(self, db):
        db.store["posts"] = [
            _published(1, 100, 100),
            _published(2, 100, 100),
            _published(3, 100, 100),
            _published(4, 900, 100),
            _published(5, 500, 100),
        ]
        queue = refresh_recycling_queue(1)
        started_id = str(queue[0]["id"])
        orig_update = ws._update_session
        started = []

        def start_then_update(session, *args, **kwargs):
            if kwargs.get("status") == "discarded" and not started:
                started.append(True)
                continue_session(started_id)
            return orig_update(session, *args, **kwargs)

        with (
            patch.object(ws, "_update_session", side_effect=start_then_update),
            patch.object(ws, "run_line", AsyncMock()),
        ):
            session = await run_next_in_queue(1)

        assert get_session(started_id)["status"] == "running"
        assert session["input"]["source_post_id"] == 5
        assert ws._open_queue(1) == []

    @pytest.mark.asyncio
    async def test_weekly_run_without_candidates(self, db):
        assert await run_next_in_queue(1) is None


# --- Influencias de las decisiones ---


class TestDecisionInfluences:
    def test_active_decision_records_lessons_directives_and_workshop_rules(self):
        fake = WorkshopFakeSupabase(
            {
                "account_brand_rules": [
                    {
                        "id": 1,
                        "account_id": 1,
                        "is_active": True,
                        "rule_type": "tone",
                        "workshop_type": None,
                    },
                    {
                        "id": 2,
                        "account_id": 1,
                        "is_active": True,
                        "rule_type": "hooks",
                        "workshop_type": "daily_stories",
                    },
                    {
                        "id": 3,
                        "account_id": 1,
                        "is_active": True,
                        "rule_type": "cta",
                        "workshop_type": "rapid_reaction",
                    },
                ],
                "agent_decisions": [],
                # Solo las recomendaciones aprobadas del Radar influyen (AD-18)
                "account_performance_insights": [
                    {
                        "id": 11,
                        "account_id": 1,
                        "insight_type": "algorithm_directive",
                        "status": "approved",
                        "title": "Reels cortos",
                    },
                    {
                        "id": 12,
                        "account_id": 1,
                        "insight_type": "algorithm_directive",
                        "status": "pending",
                        "title": "Pendiente",
                    },
                ],
            }
        )
        insights = [{"id": 10, "insight_type": "format_traction", "title": "Reels +40 %"}]
        with (
            patch.object(memory, "get_supabase_admin_client", return_value=fake),
            patch.object(memory, "list_active_insights", return_value=insights),
        ):
            decision = memory.record_agent_decision(
                1,
                None,
                "stories_sequence",
                tool_args={"frames": 3},
                rationale="r",
                confidence_score=0.8,
                workshop_type="daily_stories",
            )

        assert decision["applied_rule_ids"] == [1, 2]
        assert decision["tool_args"]["influences"] == {
            "lessons": [{"id": 10, "title": "Reels +40 %"}],
            "directives": [{"id": 11, "title": "Reels cortos"}],
        }
        assert decision["tool_args"]["frames"] == 3

    def test_suggestions_do_not_record_influences(self):
        fake = WorkshopFakeSupabase({"account_brand_rules": [], "agent_decisions": []})
        with (
            patch.object(memory, "get_supabase_admin_client", return_value=fake),
            patch.object(
                memory,
                "list_active_insights",
                return_value=[{"id": 1, "insight_type": "schedule_peak", "title": "t"}],
            ),
        ):
            decision = memory.record_agent_decision(
                1,
                None,
                "schedule_suggestion",
                tool_args={"x": 1},
                status="suggested",
                rationale="r",
                confidence_score=0.7,
            )

        assert decision["tool_args"] == {"x": 1}


def test_dispatch_route_returns_media_required_code():
    import json
    from models.schemas import WorkshopDispatchRequest
    from routes import workshop_routes

    with (
        patch.object(workshop_routes, "_owned_session", return_value={}),
        patch.object(
            workshop_routes, "dispatch_session", side_effect=dest.WorkshopMediaRequired([4, 5])
        ),
    ):
        response = workshop_routes.dispatch_workshop(
            "s1", WorkshopDispatchRequest(dispatch_action="calendar"), USER
        )

    assert response.status_code == 422
    assert json.loads(response.body) == {
        "detail": "Añade una imagen a las publicaciones antes de programarlas",
        "code": "MEDIA_REQUIRED",
        "post_ids": [4, 5],
    }
