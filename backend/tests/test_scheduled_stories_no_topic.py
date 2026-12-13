"""
Tests para Stories Diarias programada sin tema (AD-4, AD-10):
- Stories programada sin tema y sin ningún post con texto entre los 10 últimos →
  falla con "Falta el tema de las stories del día"
- No inspecciona más allá de los 10 últimos posts publicados
- Los posts con solo espacios o saltos de línea se tratan como vacíos
- Si alguno de los 10 últimos tiene texto, se usa como tema y no falla
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from models.schemas import WorkshopType
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from services.hermes.workshops.base_workshop import WorkshopContext, WorkshopStepError
from services.hermes.workshops.stories_workshop import StoriesWorkshop
from tests.test_workshops import WorkshopFakeSupabase, _init_db


@pytest.fixture
def fake_db() -> WorkshopFakeSupabase:
    fake = _init_db(1, studio_autorun={"daily_stories": True})
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": "user-1",
            "primary_timezone": "Europe/Madrid",
            "is_active": True,
        }
    )
    return fake


def _make_context(input_data: dict = None, payloads: dict = None) -> WorkshopContext:
    return WorkshopContext(
        session_id="s_stories_1",
        account_id=1,
        account={"default_language": "es"},
        trigger="scheduled",
        input=input_data or {},
        metadata={},
        payloads=payloads or {},
    )


class TestScheduledStoriesNoTopic:
    @pytest.mark.asyncio
    async def test_step_story_without_topic_and_no_published_posts_raises_missing_topic_error(self):
        """Si la cuenta no tiene ningún post publicado, step_story falla con 'Falta el tema de las stories del día'."""
        ctx = _make_context(input_data={})
        supabase = MagicMock()
        query = supabase.table.return_value.select.return_value.eq.return_value.eq.return_value
        query.order.return_value.limit.return_value.execute.return_value.data = []

        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=supabase,
            ),
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_generate,
        ):
            with pytest.raises(WorkshopStepError, match="Falta el tema de las stories del día"):
                await StoriesWorkshop().step_story(ctx)
            mock_generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_step_story_without_topic_when_last_10_posts_have_empty_or_whitespace_caption_raises_missing_topic_error(
        self,
    ):
        """Si los 10 últimos posts publicados tienen caption vacío, None o solo espacios en blanco, falla."""
        ctx = _make_context(input_data={})
        supabase = MagicMock()
        query = supabase.table.return_value.select.return_value.eq.return_value.eq.return_value
        empty_rows = [
            {"content": ""},
            {"content": "   "},
            {"content": None},
            {"content": "\n\t  \n"},
            {"content": ""},
            {"content": " "},
            {"content": None},
            {"content": ""},
            {"content": "\t"},
            {"content": ""},
        ]
        query.order.return_value.limit.return_value.execute.return_value.data = empty_rows

        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=supabase,
            ),
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_generate,
        ):
            with pytest.raises(WorkshopStepError, match="Falta el tema de las stories del día"):
                await StoriesWorkshop().step_story(ctx)
            mock_generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_scheduled_stories_does_not_inspect_beyond_10_recent_posts(self, fake_db):
        """Si los 10 últimos posts publicados están vacíos pero el 11.º tiene texto,
        la consulta limit(10) no debe alcanzar el post 11 y debe fallar con 'Falta el tema de las stories del día'."""
        base_time = datetime.now(timezone.utc)
        posts = []
        # 10 posts recientes con contenido vacío
        for i in range(10):
            posts.append(
                {
                    "id": i + 1,
                    "instagram_account_id": 1,
                    "status": "published",
                    "content": "",
                    "publication_date": (base_time - timedelta(hours=i)).isoformat(),
                }
            )
        # El post 11 (más antiguo) sí tiene texto
        posts.append(
            {
                "id": 11,
                "instagram_account_id": 1,
                "status": "published",
                "content": "Texto antiguo del post 11 que no debe usarse",
                "publication_date": (base_time - timedelta(hours=20)).isoformat(),
            }
        )
        fake_db.store["posts"] = posts

        with (
            patch.object(ws, "get_supabase_admin_client", return_value=fake_db),
            patch.object(dest, "get_supabase_admin_client", return_value=fake_db),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=fake_db,
            ),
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
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_generate,
        ):
            session = await ws.start_session(1, "daily_stories", {}, trigger="scheduled")
            assert session["status"] == "failed"
            substeps = [
                s for s in fake_db.store["workshop_substeps"] if s["session_id"] == session["id"]
            ]
            story_substep = next(s for s in substeps if s["step_key"] == "story")
            assert story_substep["status"] == "error"
            assert story_substep["payload"].get("error") == "Falta el tema de las stories del día"
            failure = session["metadata"].get("failure") or {}
            assert failure.get("message") == "Falta el tema de las stories del día"
            mock_generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_scheduled_stories_line_fails_when_no_text_among_10_recent_posts(self, fake_db):
        """En ejecución programada sin tema y sin texto en los últimos 10 posts,
        la sesión queda failed, el subpaso story en error y no se crean borradores en posts."""
        fake_db.store["posts"] = [
            {"id": i + 1, "instagram_account_id": 1, "status": "published", "content": ""}
            for i in range(5)
        ]

        with (
            patch.object(ws, "get_supabase_admin_client", return_value=fake_db),
            patch.object(dest, "get_supabase_admin_client", return_value=fake_db),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=fake_db,
            ),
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
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_generate,
        ):
            session = await ws.start_session(1, "daily_stories", {}, trigger="scheduled")
            assert session["status"] == "failed"
            assert (session["metadata"].get("failure") or {}).get(
                "message"
            ) == "Falta el tema de las stories del día"
            drafts = [p for p in fake_db.store["posts"] if p.get("status") == "draft"]
            assert len(drafts) == 0
            mock_generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_scheduled_stories_succeeds_when_text_present_in_one_of_10_recent_posts(self):
        """Si alguno de los 10 últimos posts tiene texto, se usa como tema sin lanzar error."""
        ctx = _make_context(
            input_data={},
            payloads={"context": {"lessons": [], "directives": [], "rules": []}},
        )
        supabase = MagicMock()
        query = supabase.table.return_value.select.return_value.eq.return_value.eq.return_value
        query.order.return_value.limit.return_value.execute.return_value.data = [
            {"content": ""},
            {"content": "  "},
            {"content": "Claves para optimizar tu rutina de entrenamiento"},
            {"content": ""},
        ]
        story_mock = MagicMock(
            frames=[MagicMock(text="Frame 1", sticker="quiz")] * 3,
            model_dump=lambda: {"frames": [{"text": "Frame 1", "sticker": "quiz"}] * 3},
        )

        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=supabase,
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 99},
            ),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story",
                AsyncMock(return_value=story_mock),
            ) as mock_generate,
        ):
            res = await StoriesWorkshop().step_story(ctx)
            assert res is not None
            mock_generate.assert_awaited_once()
            call_topic = mock_generate.call_args.kwargs["topic"]
            assert call_topic.startswith("Claves para optimizar tu rutina de entrenamiento")
