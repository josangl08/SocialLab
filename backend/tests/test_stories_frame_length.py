"""
Tests adversariales (21.2) sobre el límite de lectura de 7 s (~20 palabras)
en las pantallas generadas por StoriesWorkshop (`specs/story-sequences/spec.md`,
`review.md` «RV de cierre» hallazgo 4).
"""

from unittest.mock import AsyncMock, patch

import pytest

from models.schemas import StoryFrame, StoryOut
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.stories_workshop import MAX_WORDS_PER_FRAME, StoriesWorkshop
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


def _story(texts: list[str], caption: str | None = None) -> StoryOut:
    stickers = ["none", "poll", "question"]
    return StoryOut(
        frames=[
            StoryFrame(
                index=i + 1,
                role="hook" if i == 0 else "cta" if i == len(texts) - 1 else "body",
                text=text,
                sticker=stickers[i % len(stickers)],  # type: ignore[arg-type]
                sticker_payload={"question": "¿Laksa o kolo mee?"} if i == 1 else None,
            )
            for i, text in enumerate(texts)
        ],
        caption=caption,
    )


def _assert_no_split_words(new_text: str, original_text: str) -> None:
    original_tokens = set(original_text.split())
    for token in new_text.split():
        assert token in original_tokens, f"Palabra partida o alterada: {token!r} en {new_text!r}"


def _session_patches(fake: WorkshopFakeSupabase, mock_generate: AsyncMock):
    return (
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
            return_value={"id": 99},
        ),
        patch("services.telegram_review.notify_session", AsyncMock()),
        patch("services.hermes.workshops.stories_workshop.generate_story", mock_generate),
    )


class TestStoriesFrameLength:
    @pytest.mark.asyncio
    async def test_long_frames_are_shortened_or_retried_before_review_preserving_hashtags(self):
        fake = _account_db(7)
        caption = "Un domingo en Satok antes de abrir los puestos. #kuching #satok"
        # 27, 30 y 35 palabras — como en la RV de cierre
        long_texts = [
            "Son las seis de la mañana en Satok y el mercado ya está lleno. Los primeros puestos preparan café caliente mientras llega la gente del barrio buscando desayunar temprano.",
            "Caminamos entre mesas con verduras frescas, especias y fruta recién llegada del interior. Aquí cada vendedor conoce tu nombre, te recomienda el mejor corte y te regala una sonrisa sincera.",
            "Al final nos sentamos frente al río con un cuenco de laksa humeante y mucho silencio. Si alguna vez visitas Kuching en domingo, ven temprano, pregunta por el puesto del fondo y cuéntame qué te pareció.",
        ]
        short_texts = [
            "Son las seis y Satok ya está lleno. El primer café del domingo.",
            "Verduras frescas, especias y mesas donde cada vendedor te conoce por tu nombre.",
            "Terminamos con laksa frente al río. Si vienes a Kuching, ¿madrugas o duermes?",
        ]
        assert all(len(t.split()) > MAX_WORDS_PER_FRAME for t in long_texts)
        assert all(len(t.split()) <= MAX_WORDS_PER_FRAME for t in short_texts)

        mock_generate = AsyncMock(
            side_effect=[_story(long_texts, caption), _story(short_texts, caption)]
        )

        p = _session_patches(fake, mock_generate)
        with p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9]:
            session = await ws.start_session(
                7, "daily_stories", {"topic": "El mercado de Satok"}, trigger="manual"
            )

        assert session["status"] in ("ready", "completed"), (
            f"La secuencia no debe llegar a revisión si los frames largos se acortan/reintentan: "
            f"status={session['status']}"
        )
        assert mock_generate.await_count <= 2, "Como máximo un reintento a Gemini"
        story_substep = next(s for s in session["substeps"] if s["step_key"] == "story")
        stored_story = story_substep["payload"]["story"]
        frames = stored_story["frames"]
        assert len(frames) == 3

        for i, frame in enumerate(frames):
            words = len(frame["text"].split())
            assert 1 <= words <= MAX_WORDS_PER_FRAME, (
                f"Frame {frame['index']} sigue excediendo {MAX_WORDS_PER_FRAME} palabras ({words})"
            )
            # Si se recortó (1 llamada) no debe partir palabras del original.
            if mock_generate.await_count == 1:
                _assert_no_split_words(frame["text"], long_texts[i])
        # Si se reintentó (2 llamadas), el reintento no debe reutilizar caché vieja.
        if mock_generate.await_count == 2:
            assert mock_generate.call_args_list[1].kwargs.get("use_cache") is False

        assert "#kuching" in (stored_story.get("caption") or "")
        assert "#satok" in (stored_story.get("caption") or "")

        ctx = WorkshopContext(
            session_id=session["id"],
            account_id=7,
            account={"default_language": "es"},
            trigger="manual",
            input={"topic": "El mercado de Satok"},
            metadata={},
            payloads={"story": {"story": stored_story}},
        )
        drafts = StoriesWorkshop().drafts(ctx)
        assert "#kuching" in drafts[0]["content"]
        assert "#satok" in drafts[0]["content"]

    @pytest.mark.asyncio
    async def test_still_too_long_after_retry_goes_to_review_without_splitting_words(self):
        fake = _account_db(7)
        caption = "Crónica del mercado local. #kuching #desayuno"
        unbreakable_long = (
            "Esta única frase interminable sin punto ni salto de línea sigue contando cosas "
            "del mercado de Satok durante demasiados segundos para poder leerla cómodamente "
            "en una pantalla vertical"
        )
        assert len(unbreakable_long.split()) > MAX_WORDS_PER_FRAME
        long_story = _story([unbreakable_long, "Texto corto.", "Otro texto corto."], caption)

        mock_generate = AsyncMock(side_effect=[long_story, long_story])

        p = _session_patches(fake, mock_generate)
        with p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9]:
            session = await ws.start_session(
                7, "daily_stories", {"topic": "El mercado de Satok"}, trigger="manual"
            )

        assert session["status"] == "review"
        assert mock_generate.await_count <= 2, "Como máximo un reintento a Gemini"
        control_substep = next(s for s in session["substeps"] if s["step_key"] == "control")
        assert any(
            "demasiado largo para 7 s" in issue
            for issue in (control_substep.get("payload") or {}).get("issues") or []
        )

        story_substep = next(s for s in session["substeps"] if s["step_key"] == "story")
        stored_story = story_substep["payload"]["story"]
        _assert_no_split_words(stored_story["frames"][0]["text"], unbreakable_long)
        assert "#kuching" in (stored_story.get("caption") or "")
        assert "#desayuno" in (stored_story.get("caption") or "")

    @pytest.mark.asyncio
    async def test_short_frames_including_exact_limit_are_untouched_with_single_gemini_call(self):
        fake = _account_db(7)
        caption = "Domingo en Kuching. #kuching #sarawak"
        exact_20 = " ".join(f"p{i}" for i in range(1, MAX_WORDS_PER_FRAME + 1))
        assert len(exact_20.split()) == MAX_WORDS_PER_FRAME
        texts = [
            "Buenos días desde el mercado.",
            exact_20,
            "¿Qué desayunas hoy?",
        ]
        mock_generate = AsyncMock(return_value=_story(texts, caption))

        p = _session_patches(fake, mock_generate)
        with p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9]:
            session = await ws.start_session(
                7, "daily_stories", {"topic": "El mercado de Satok"}, trigger="manual"
            )

        assert session["status"] in ("ready", "completed")
        assert mock_generate.await_count == 1, (
            "No debe llamar de más a Gemini cuando ya cabe en 7 s"
        )
        story_substep = next(s for s in session["substeps"] if s["step_key"] == "story")
        stored_story = story_substep["payload"]["story"]
        assert [f["text"] for f in stored_story["frames"]] == texts
        assert stored_story["caption"] == caption

    @pytest.mark.asyncio
    async def test_mixed_sequence_keeps_short_frames_and_hashtags_when_fixing_long_frame(self):
        fake = _account_db(7)
        caption = "Tres momentos del domingo. #kuching #cafe"
        short_hook = "Abrimos temprano el domingo."
        long_body = (
            "Primero preparamos la mesa junto a la ventana y revisamos el café recién tostado. "
            "Después llegaron los primeros vecinos con ganas de charlar largo rato sobre la semana entera."
        )
        short_cta = "¿Nos vemos el próximo domingo?"
        fixed_body = "Mesa junto a la ventana y café recién tostado para los primeros vecinos."
        assert len(long_body.split()) > MAX_WORDS_PER_FRAME
        assert len(fixed_body.split()) <= MAX_WORDS_PER_FRAME

        mock_generate = AsyncMock(
            side_effect=[
                _story([short_hook, long_body, short_cta], caption),
                _story([short_hook, fixed_body, short_cta], caption),
            ]
        )

        p = _session_patches(fake, mock_generate)
        with p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9]:
            session = await ws.start_session(
                7, "daily_stories", {"topic": "Café del domingo"}, trigger="manual"
            )

        assert session["status"] in ("ready", "completed")
        assert mock_generate.await_count <= 2
        story_substep = next(s for s in session["substeps"] if s["step_key"] == "story")
        stored_story = story_substep["payload"]["story"]
        frames = stored_story["frames"]
        assert frames[0]["text"] == short_hook
        assert frames[2]["text"] == short_cta
        assert len(frames[1]["text"].split()) <= MAX_WORDS_PER_FRAME
        if mock_generate.await_count == 1:
            _assert_no_split_words(frames[1]["text"], long_body)
        assert frames[1]["sticker"] == "poll"
        assert "#kuching" in (stored_story.get("caption") or "")
        assert "#cafe" in (stored_story.get("caption") or "")
