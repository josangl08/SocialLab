"""
Tests adversariales (20.1b) para daily_stories sin tema y sin captions recientes
y con topic explícito (specs/story-sequences/spec.md + review.md «Revisión del usuario»).
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from services.hermes.workshops.base_workshop import WorkshopContext, WorkshopStepError
from services.hermes.workshops.stories_workshop import StoriesWorkshop
from tests.test_workshops import WorkshopFakeSupabase, _init_db


def _account_db(account_id: int = 7) -> WorkshopFakeSupabase:
    fake = _init_db(account_id, studio_autorun={"daily_stories": False})
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": "user-7",
            "primary_timezone": "Asia/Kuching",
            "is_active": True,
        }
    )
    return fake


def _empty_caption_posts(account_id: int, count: int = 10) -> list[dict]:
    base = datetime(2026, 12, 29, 8, 0, tzinfo=timezone.utc)
    return [
        {
            "id": i + 1,
            "instagram_account_id": account_id,
            "status": "published",
            "content": "" if i % 2 == 0 else None,
            "publication_date": (base - timedelta(days=i)).isoformat(),
        }
        for i in range(count)
    ]


def _story_output(topic_label: str) -> MagicMock:
    frames = [
        {"index": 1, "role": "hook", "text": f"Hook {topic_label}", "sticker": "none"},
        {"index": 2, "role": "body", "text": "Desarrollo corto", "sticker": "poll"},
        {"index": 3, "role": "cta", "text": "Cierre directo", "sticker": "none"},
    ]
    return MagicMock(
        frames=[MagicMock(**f) for f in frames],
        model_dump=lambda: {"frames": frames, "caption": f"Stories {topic_label}"},
    )


class TestStoriesEmptyTopic:
    @pytest.mark.asyncio
    async def test_step_story_without_topic_and_empty_recent_posts_raises_missing_input_code(self):
        ctx = WorkshopContext(
            session_id="s-empty-1",
            account_id=7,
            account={"default_language": "es"},
            trigger="manual",
            input={},
            metadata={},
            payloads={"context": {"lessons": [], "directives": [], "rules": []}},
        )
        supabase = MagicMock()
        query = supabase.table.return_value.select.return_value.eq.return_value.eq.return_value
        query.order.return_value.limit.return_value.execute.return_value.data = [
            {"content": ""},
            {"content": None},
            {"content": "   \n\t "},
        ]

        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=supabase,
            ),
            patch("services.telegram_review.notify_session", AsyncMock()),
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_generate,
        ):
            with pytest.raises(WorkshopStepError) as exc_info:
                await StoriesWorkshop().step_story(ctx)

        assert exc_info.value.code == "missing_input"
        assert "Falta el tema" in str(exc_info.value)
        mock_generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_start_session_without_topic_and_10_empty_posts_returns_missing_input(self):
        fake = _account_db(7)
        fake.store["posts"] = _empty_caption_posts(7, 10)

        with (
            patch.object(ws, "get_supabase_admin_client", return_value=fake),
            patch.object(dest, "get_supabase_admin_client", return_value=fake),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=fake,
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
                "services.hermes.workshops.stories_workshop.get_active_brand_rules",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples",
                return_value=[],
            ),
            patch("services.telegram_review.notify_session", AsyncMock()),
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_generate,
        ):
            session = await ws.start_session(7, "daily_stories", {}, trigger="manual")

        assert session["status"] == "failed"
        failure = session["metadata"].get("failure") or {}
        assert failure.get("code") == "missing_input"
        assert "Falta el tema" in (failure.get("message") or "")
        mock_generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_start_session_with_whitespace_topic_and_empty_posts_returns_missing_input(self):
        fake = _account_db(7)
        fake.store["posts"] = _empty_caption_posts(7, 10)

        with (
            patch.object(ws, "get_supabase_admin_client", return_value=fake),
            patch.object(dest, "get_supabase_admin_client", return_value=fake),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=fake,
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
                "services.hermes.workshops.stories_workshop.get_active_brand_rules",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples",
                return_value=[],
            ),
            patch("services.telegram_review.notify_session", AsyncMock()),
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_generate,
        ):
            session = await ws.start_session(
                7, "daily_stories", {"topic": "   \n  "}, trigger="manual"
            )

        assert session["status"] == "failed"
        assert (session["metadata"].get("failure") or {}).get("code") == "missing_input"
        mock_generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_start_session_with_topic_generates_even_when_account_has_no_captioned_posts(
        self,
    ):
        fake = _account_db(7)
        fake.store["posts"] = _empty_caption_posts(7, 10)
        story = _story_output("El mercado de Satok")

        with (
            patch.object(ws, "get_supabase_admin_client", return_value=fake),
            patch.object(dest, "get_supabase_admin_client", return_value=fake),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=fake,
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
                "services.hermes.workshops.stories_workshop.get_active_brand_rules",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 42},
            ),
            patch("services.telegram_review.notify_session", AsyncMock()),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story",
                AsyncMock(return_value=story),
            ) as mock_generate,
        ):
            session = await ws.start_session(
                7,
                "daily_stories",
                {"topic": "El mercado de Satok"},
                trigger="manual",
            )

        assert session["status"] in ("ready", "completed")
        assert (session["metadata"].get("failure") or {}) == {}
        mock_generate.assert_awaited_once()
        assert mock_generate.call_args.kwargs["topic"].startswith("El mercado de Satok")

        ctx = WorkshopContext(
            session_id=session["id"],
            account_id=7,
            account={"default_language": "es"},
            trigger="manual",
            input={"topic": "El mercado de Satok"},
            metadata={},
            payloads={"story": {"story": story.model_dump()}},
        )
        drafts = StoriesWorkshop().drafts(ctx)
        assert len(drafts) == 1
        assert drafts[0]["content_structure"]["topic"] == "El mercado de Satok"

    @pytest.mark.asyncio
    async def test_other_account_captions_are_not_used_as_fallback_topic(self):
        fake = _account_db(7)
        fake.store["posts"] = _empty_caption_posts(7, 10) + [
            {
                "id": 999,
                "instagram_account_id": 99,
                "status": "published",
                "content": "Caption privado de otra cuenta",
                "publication_date": datetime(2026, 12, 29, 9, 0, tzinfo=timezone.utc).isoformat(),
            }
        ]

        with (
            patch.object(ws, "get_supabase_admin_client", return_value=fake),
            patch.object(dest, "get_supabase_admin_client", return_value=fake),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=fake,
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
                "services.hermes.workshops.stories_workshop.get_active_brand_rules",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples",
                return_value=[],
            ),
            patch("services.telegram_review.notify_session", AsyncMock()),
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_generate,
        ):
            session = await ws.start_session(7, "daily_stories", {}, trigger="manual")

        assert session["status"] == "failed"
        assert (session["metadata"].get("failure") or {}).get("code") == "missing_input"
        mock_generate.assert_not_called()
