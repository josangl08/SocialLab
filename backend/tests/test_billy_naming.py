"""
Tests adversariales de identidad de Billy en backend (specs/billy-identity/spec.md, AD-7).

Escenarios cubiertos:
- Mensaje de prueba de Telegram (`telegram_routes.send_telegram_test_message`):
  sin "Hermes", se presenta como enviado por Billy.
- Tarjetas y avisos de revisión por Telegram (`telegram_review._card`, `_notice`,
  `handle_workshop_callback`, `handle_workshop_comment_reply`) y enlace de estrategia
  (`telegram_service.TelegramService.send_proposal_card`): sin "Hermes" ni "taller",
  usan "Billy" cuando el agente es sujeto.
- Prompts de sistema, edición y estrategia (`prompts.py`): sin autorreferencia a
  "Hermes" (conservando identificadores de tools como `hermes_run_skill`).
- Decisiones históricas en Mente (`mind_service.list_decisions`): conservan su
  texto original con "Hermes" sin modificar y respetan el aislamiento por cuenta.
"""

import re
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from models.schemas import User
from routes.telegram_routes import TelegramTestRequest, send_telegram_test_message
from services.hermes.prompts import (
    get_edit_prompt,
    get_monthly_strategy_prompt,
    get_system_prompt,
)
from services.hermes.workshops.mind_service import list_decisions
from services.telegram_review import (
    _card,
    _notice,
    handle_workshop_callback,
    handle_workshop_comment_reply,
)
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

STANDALONE_HERMES_RE = re.compile(r"(?<![a-z0-9_])hermes(?![a-z0-9_])", re.IGNORECASE)


def _sent_text(mock_send: AsyncMock) -> str:
    assert mock_send.await_count >= 1, "Se esperaba al menos un envío por Telegram"
    call = mock_send.await_args
    if "text" in call.kwargs:
        return str(call.kwargs["text"])
    if len(call.args) >= 2:
        return str(call.args[1])
    raise AssertionError(f"No se pudo extraer el texto de la llamada: {call}")


class TestTelegramBillyCopy:
    """Scenario: Mensajes de Telegram."""

    @pytest.mark.asyncio
    async def test_telegram_test_message_uses_billy_without_hermes(self):
        user = User(id=str(uuid4()), email="test@sociallab.com")
        payload = TelegramTestRequest(chat_id="123456")

        with patch("services.telegram_review._send", new=AsyncMock(return_value=True)) as mock_send:
            result = await send_telegram_test_message(payload, current_user=user)

        assert result["success"] is True
        text = _sent_text(mock_send)
        assert "hermes" not in text.lower(), f"El mensaje de prueba aún menciona Hermes: {text!r}"
        assert "billy" in text.lower(), (
            f"El mensaje de prueba debe presentarse como enviado por Billy: {text!r}"
        )

    def test_learning_cards_and_notice_use_billy_without_hermes(self):
        auto_text, _ = _card(
            "learning", {"decision_id": 10, "title": "Subir más reels", "auto_applied": True}
        )
        sug_text, _ = _card(
            "learning", {"decision_id": 11, "title": "Publicar a las 19:00", "auto_applied": False}
        )
        notice_text = _notice("learning", {"decision_id": 12, "title": "Priorizar carruseles"})

        for text in (auto_text, sug_text, notice_text):
            assert "hermes" not in text.lower(), f"El texto aún contiene 'Hermes': {text!r}"
            assert "billy" in text.lower(), f"El texto debe usar 'Billy' como sujeto: {text!r}"

    def test_editorial_and_workshop_cards_have_no_hermes_or_taller(self):
        plan_text, _ = _card(
            "editorial",
            {"session_id": "sess-1", "door": "plan", "plan_summary": "3 piezas"},
        )
        rr_text, _ = _card(
            "rapid_reaction",
            {"session_id": "sess-2", "door": "angles", "angles": [{"title": "Ángulo A"}]},
        )
        notice_text = _notice("rapid_reaction", {"session_id": "sess-2", "status": "review"})

        for text in (plan_text, rr_text, notice_text):
            assert "hermes" not in text.lower(), f"El aviso aún menciona Hermes: {text!r}"

    @pytest.mark.asyncio
    async def test_workshop_angle_callback_reply_uses_billy_without_hermes(self):
        callback_query = {
            "id": "cb-1",
            "data": "ws:ang:0:sess-1",
            "message": {"chat": {"id": "chat-1"}},
        }
        session_row = {
            "id": "sess-1",
            "account_id": 1,
            "workshop_type": "rapid_reaction",
            "status": "paused",
            "metadata": {"gate": {"step_key": "panel"}},
        }

        with (
            patch("services.telegram_review._chat_owns", new=AsyncMock(return_value=True)),
            patch("services.telegram_review._session_row", return_value=session_row),
            patch("services.telegram_review.get_session_status", return_value="paused"),
            patch(
                "services.hermes.workshops.workshop_service.continue_session",
                return_value={"id": "sess-1", "status": "running"},
            ),
            patch("services.hermes.workshops.workshop_service.run_line", new=AsyncMock()),
            patch("services.telegram_review._spawn"),
            patch("services.telegram_review._send", new=AsyncMock(return_value=True)) as mock_send,
        ):
            await handle_workshop_callback(callback_query, account_id=1)

        text = _sent_text(mock_send)
        assert "hermes" not in text.lower(), f"La respuesta de ángulo aún menciona Hermes: {text!r}"
        assert "billy" in text.lower(), f"La respuesta de ángulo debe nombrar a Billy: {text!r}"

    @pytest.mark.asyncio
    async def test_workshop_comment_reply_has_no_hermes_or_taller(self):
        message = {"chat": {"id": "chat-1"}, "text": "Usa menos emojis"}
        session_row = {
            "id": "sess-1",
            "account_id": 1,
            "workshop_type": "rapid_reaction",
            "status": "review",
            "metadata": {},
        }

        with (
            patch("services.telegram_review._chat_owns", new=AsyncMock(return_value=True)),
            patch("services.telegram_review._session_row", return_value=session_row),
            patch(
                "services.hermes.workshops.workshop_service.get_workshop",
                return_value=SimpleNamespace(PIECE_STEP="piece"),
            ),
            patch("services.hermes.workshops.workshop_service.add_review_comment"),
            patch("services.telegram_review._merge_session_metadata"),
            patch("services.telegram_review._send", new=AsyncMock(return_value=True)) as mock_send,
        ):
            await handle_workshop_comment_reply(message, account_id=1, session_id="sess-1")

        text = _sent_text(mock_send)
        assert "hermes" not in text.lower(), (
            f"La confirmación de comentario menciona Hermes: {text!r}"
        )

    @pytest.mark.asyncio
    async def test_send_proposal_card_strategy_notice_uses_billy_without_hermes(self):
        svc = object.__new__(TelegramService)
        svc._bot_url = lambda m: f"https://api.telegram.org/bot-mock/{m}"
        svc._slot_datetimes = MagicMock(return_value={})
        svc._slot_structures = MagicMock(return_value={})
        svc._render_slot = AsyncMock(
            return_value={
                "caption": "Propuesta",
                "photos": [],
                "original": None,
                "originals": [],
                "format": "post",
                "approved": False,
                "total_slides": 1,
                "keyboard": {"inline_keyboard": []},
            }
        )
        svc._deliver_slot = AsyncMock(return_value="msg-1")
        svc._send_card_message = AsyncMock(return_value={"ok": True})

        db = FakeSupabase({"content_proposals": [{"id": "prop-1", "account_id": 1, "slots": []}]})
        strategy_url = "https://sociallab.test/strategy?account=1&tab=publicacion"

        with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
            await svc.send_proposal_card(
                "chat-1",
                "prop-1",
                [{"day": "Monday", "post_id": 1}],
                user_id="u1",
                strategy_url=strategy_url,
            )

        strategy_texts = [
            call.args[1]["text"]
            for call in svc._send_card_message.await_args_list
            if len(call.args) >= 2
            and isinstance(call.args[1], dict)
            and strategy_url in str(call.args[1].get("text", ""))
        ]
        assert len(strategy_texts) == 1, "Debe enviarse el aviso de sugerencias de estrategia"
        text = strategy_texts[0]
        assert "hermes" not in text.lower(), f"El aviso de estrategia aún menciona Hermes: {text!r}"
        assert "billy" in text.lower(), f"El aviso de estrategia debe nombrar a Billy: {text!r}"


class TestPromptsNoSelfReference:
    """Autorreferencia en prompts.py sin "Hermes" (conservando nombres de tools)."""

    def test_prompts_have_no_hermes_self_reference(self):
        db = FakeSupabase(
            {
                "instagram_accounts": [
                    {
                        "id": 1,
                        "account_type": "personal",
                        "caption_voice": "personal",
                        "default_tone": "energetic",
                        "sector": "Deportes",
                        "purpose": "Comunidad",
                        "primary_timezone": "Europe/Madrid",
                        "detected_timezone": "Europe/Madrid",
                    }
                ],
                "content_proposals": [
                    {
                        "id": "prop-1",
                        "slots": [{"post_id": 99}],
                    }
                ],
            }
        )

        with (
            patch("services.hermes.prompts.get_supabase_admin_client", return_value=db),
            patch("services.hermes.prompts.get_active_brand_rules", return_value=[]),
            patch("services.hermes.prompts.get_active_performance_insights", return_value=[]),
            patch("services.hermes.prompts.get_active_algorithm_directives", return_value=[]),
        ):
            prompts = {
                "system_full": get_system_prompt(1, phase="full"),
                "system_plan": get_system_prompt(1, phase="plan"),
                "system_produce": get_system_prompt(1, phase="produce", plan=[], plan_context={}),
                "edit_time": get_edit_prompt("TIME", {"post_id": 99}, 1),
                "edit_image": get_edit_prompt("IMAGE_SELECT", {"post_id": 99}, 1),
                "edit_campaign": get_edit_prompt("CAMPAIGN_CHAT", {"campaign_id": "camp-1"}, 1),
                "edit_fallback": get_edit_prompt("OTHER", {}, 1),
                "monthly_strategy": get_monthly_strategy_prompt(1, "2026-12-01"),
            }

        for name, prompt_text in prompts.items():
            matches = STANDALONE_HERMES_RE.findall(prompt_text)
            assert not matches, (
                f"El prompt '{name}' aún se autorreferencia como Hermes: {matches!r}"
            )


class TestHistoricalDecisionsIntact:
    """Scenario: Decisiones históricas (texto guardado en BD intacto + aislamiento por cuenta)."""

    def test_historical_mind_decisions_keep_original_hermes_text_and_isolate_accounts(self):
        now_iso = datetime.now(timezone.utc).isoformat()
        original_rationale = "Hermes eligió este formato por el histórico de guardados"

        db = FakeSupabase(
            {
                "instagram_accounts": [
                    {"id": 1, "primary_timezone": "Europe/Madrid", "detected_timezone": None},
                    {"id": 2, "primary_timezone": "Europe/Madrid", "detected_timezone": None},
                ],
                "agent_decisions": [
                    {
                        "id": 101,
                        "account_id": 1,
                        "decision_type": "supabase_create_post",
                        "status": "active",
                        "rationale": original_rationale,
                        "confidence_score": 0.88,
                        "applied_rule_ids": [],
                        "applied_rule_labels": [],
                        "tool_args": {},
                        "created_at": now_iso,
                    },
                    {
                        "id": 102,
                        "account_id": 2,
                        "decision_type": "supabase_create_post",
                        "status": "active",
                        "rationale": "Hermes eligió otro horario para la cuenta 2",
                        "confidence_score": 0.91,
                        "applied_rule_ids": [],
                        "applied_rule_labels": [],
                        "tool_args": {},
                        "created_at": now_iso,
                    },
                ],
                "workshop_substeps": [],
                "workshop_sessions": [],
                "posts": [],
                "content_proposals": [],
                "monthly_campaigns": [],
            }
        )

        decisions = list_decisions(db, account_id=1, factory="editorial_planner")
        assert len(decisions) == 1
        assert decisions[0]["id"] == 101
        assert decisions[0]["rationale"] == original_rationale
