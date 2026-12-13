"""Tests adversariales desde specs/telegram-weekly-card/spec.md (bloque K - backend).

Spec:
- Requirement: Aviso de conflicto de horario:
  The system SHALL avisar cuando la configuración manual de días de la cuenta contradice
  el número de piezas del plan, y SHALL prevalecer la configuración manual.
- Scenario: Modo fijo con menos días que piezas:
  WHEN la cuenta está en modo fijo con un solo día preferido y el plan prevé 2 piezas
  THEN la Entrada del Editorial y la propuesta muestran un aviso de conflicto en español
  AND el plan no se modifica: prevalece la configuración manual

Requisitos específicos de la tarea:
- En backend/tests/test_schedule_conflict_in_proposal.py:
  la tarjeta semanal de Telegram de la propuesta muestra el aviso de conflicto en español
  y el plan no cambia (se conservan todas las piezas).
"""

import copy
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.hermes.prompts import schedule_conflict_warning
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase


@pytest.fixture
def conflict_account():
    return {
        "id": 20,
        "user_id": "usr-20",
        "telegram_chat_id": "987654",
        "account_type": "personal",
        "scheduling_mode": "fixed",
        "preferred_days": ["Thursday"],
    }


@pytest.fixture
def flexible_account():
    return {
        "id": 21,
        "user_id": "usr-21",
        "telegram_chat_id": "987654",
        "account_type": "personal",
        "scheduling_mode": "flexible",
        "preferred_days": ["Thursday"],
    }


# ---------------------------------------------------------------------------
# 1. Propuesta con conflicto muestra el aviso en la tarjeta de Telegram
#    y conserva el plan intacto
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tarjeta_telegram_propuesta_con_conflicto_horario_muestra_aviso_en_espanol_y_conserva_plan(
    conflict_account,
):
    """
    WHEN la cuenta tiene modo fijo en un día (Jueves) y la propuesta tiene 2 piezas
    THEN la tarjeta de Telegram (send_proposal_card / _render_slot) incluye el aviso de
         conflicto en español ('Aviso de conflicto en la programación: ...')
    AND el plan no se modifica: los 2 slots se conservan intactos en la propuesta.
    """
    svc = TelegramService()
    captured_messages = []

    async def mock_send_card_message(
        method, payload, files=None, thread_id=None, fallback_chat_id=None
    ):
        captured_messages.append((method, payload))
        return {"ok": True, "result": {"message_id": 5001}}

    svc._send_card_message = mock_send_card_message
    svc._make_request = mock_send_card_message

    slots = [
        {"day": "Thursday", "post_id": 201, "topic": "Tema jueves"},
        {"day": "Friday", "post_id": 202, "topic": "Tema viernes"},
    ]
    posts = [
        {
            "id": 201,
            "user_id": "usr-20",
            "media_url": "https://storage.test/p201.jpg",
            "content_structure": {},
        },
        {
            "id": 202,
            "user_id": "usr-20",
            "media_url": "https://storage.test/p202.jpg",
            "content_structure": {},
        },
    ]
    proposal = {
        "id": "prop-conflict-1",
        "account_id": conflict_account["id"],
        "week_start": "2026-11-16",
        "slots": copy.deepcopy(slots),
        "status": "pending_approval",
        "telegram_message_id": None,
    }

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [conflict_account],
            "posts": posts,
            "content_proposals": [copy.deepcopy(proposal)],
        }
    )

    expected_warning = schedule_conflict_warning(conflict_account, len(slots))
    assert expected_warning is not None, (
        "Debe existir un aviso de conflicto calculado para 1 día y 2 piezas"
    )
    assert "Aviso de conflicto en la programación" in expected_warning
    assert "Jueves" in expected_warning

    with patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db):
        await svc.send_proposal_card("987654", "prop-conflict-1", slots, user_id="usr-20")

    # 1. Comprobar que en algún mensaje enviado (o en su caption/text) aparece el aviso de conflicto
    all_texts = []
    for _method, payload in captured_messages:
        text = payload.get("caption") or payload.get("text") or ""
        if text:
            all_texts.append(text)

    combined_text = "\n".join(all_texts)
    assert "Aviso de conflicto en la programación" in combined_text, (
        f"Se esperaba el aviso de conflicto en la tarjeta de Telegram, pero se envió:\n{combined_text}"
    )
    assert "Prevalece la configuración manual" in combined_text, (
        f"El aviso debe indicar que prevalece la configuración manual:\n{combined_text}"
    )

    # 2. El plan no cambia: la propuesta sigue teniendo exactamente 2 slots
    current_prop = fake_db.store["content_proposals"][0]
    assert len(current_prop["slots"]) == 2, "El plan no se debe modificar aunque exista conflicto"
    assert current_prop["slots"][0]["post_id"] == 201
    assert current_prop["slots"][1]["post_id"] == 202


# ---------------------------------------------------------------------------
# 2. Propuesta sin conflicto no incluye el aviso en Telegram
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tarjeta_telegram_propuesta_sin_conflicto_no_muestra_aviso(flexible_account):
    """
    WHEN la cuenta tiene modo flexible (o suficientes días para las piezas)
    THEN la tarjeta de Telegram no contiene el aviso de conflicto.
    """
    svc = TelegramService()
    captured_messages = []

    async def mock_send_card_message(
        method, payload, files=None, thread_id=None, fallback_chat_id=None
    ):
        captured_messages.append((method, payload))
        return {"ok": True, "result": {"message_id": 5002}}

    svc._send_card_message = mock_send_card_message
    svc._make_request = mock_send_card_message

    slots = [
        {"day": "Thursday", "post_id": 201, "topic": "Tema jueves"},
        {"day": "Friday", "post_id": 202, "topic": "Tema viernes"},
    ]
    posts = [
        {
            "id": 201,
            "user_id": "usr-21",
            "media_url": "https://storage.test/p201.jpg",
            "content_structure": {},
        },
        {
            "id": 202,
            "user_id": "usr-21",
            "media_url": "https://storage.test/p202.jpg",
            "content_structure": {},
        },
    ]
    proposal = {
        "id": "prop-no-conflict",
        "account_id": flexible_account["id"],
        "week_start": "2026-11-16",
        "slots": copy.deepcopy(slots),
        "status": "pending_approval",
        "telegram_message_id": None,
    }

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [flexible_account],
            "posts": posts,
            "content_proposals": [copy.deepcopy(proposal)],
        }
    )

    with patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db):
        await svc.send_proposal_card("987654", "prop-no-conflict", slots, user_id="usr-21")

    all_texts = []
    for _method, payload in captured_messages:
        text = payload.get("caption") or payload.get("text") or ""
        if text:
            all_texts.append(text)

    combined_text = "\n".join(all_texts)
    assert "Aviso de conflicto en la programación" not in combined_text, (
        f"No se esperaba aviso de conflicto en modo flexible:\n{combined_text}"
    )


# ---------------------------------------------------------------------------
# 3. Navegar o refrescar la tarjeta conserva el aviso de conflicto
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tarjeta_telegram_refresh_card_conserva_aviso_de_conflicto(conflict_account):
    """
    WHEN se refresca o navega un slot de la tarjeta para una cuenta con conflicto
    THEN el aviso de conflicto se mantiene visible en el caption actualizado.
    """
    svc = TelegramService()
    edited_captions = []

    async def mock_make_request(method, payload, files=None):
        if method in ("editMessageCaption", "editMessageText"):
            text = payload.get("caption") or payload.get("text") or ""
            edited_captions.append(text)
            return {"ok": True}
        return {"ok": True}

    svc._make_request = mock_make_request

    slots = [
        {"day": "Thursday", "post_id": 201},
        {"day": "Friday", "post_id": 202},
    ]
    posts = [
        {
            "id": 201,
            "user_id": "usr-20",
            "media_url": "https://storage.test/p201.jpg",
            "content_structure": {},
        },
        {
            "id": 202,
            "user_id": "usr-20",
            "media_url": "https://storage.test/p202.jpg",
            "content_structure": {},
        },
    ]
    proposal = {
        "id": "prop-refresh-conflict",
        "account_id": conflict_account["id"],
        "week_start": "2026-11-16",
        "slots": slots,
        "status": "pending_approval",
        "telegram_message_id": "5003",
    }

    fake_db = FakeSupabase(
        {
            "instagram_accounts": [conflict_account],
            "posts": posts,
            "content_proposals": [copy.deepcopy(proposal)],
        }
    )

    with patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db):
        await svc._refresh_card(fake_db, "prop-refresh-conflict", 0, "987654", 5003)

    combined_edited = "\n".join(edited_captions)
    assert "Aviso de conflicto en la programación" in combined_edited, (
        f"El refresco de tarjeta debe conservar el aviso de conflicto:\n{combined_edited}"
    )
