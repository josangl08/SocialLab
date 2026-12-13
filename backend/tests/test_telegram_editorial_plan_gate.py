"""
Tests desde specs/telegram-weekly-card/spec.md (puerta del plan) y design.md (AD-7)
con adversarial-tests:

1. Interactividad de la puerta del plan (AD-7):
   - _has_chat_review devuelve True para door == "plan" con status == "paused"
   - _card muestra el resumen del plan, la puntuación del panel de audiencia y el botón "Aprobar plan ✅"
2. Aprobación del plan desde Telegram:
   - handle_workshop_callback acepta status == "paused" cuando door == "plan"
   - Reanuda la sesión con continue_session y relanza la línea
3. Idempotencia ante doble pulsación o resolución previa en app:
   - Segundo click en ws:appr:{sid} o sesión ya resuelta responde "Ya está resuelto en la app"
   - No reanuda la sesión por segunda vez
"""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock

from services.telegram_review import (
    _has_chat_review,
    _card,
    handle_workshop_callback,
    send_already_resolved,
)

SESSION_ID = "sess-editorial-gate-1"
ACCOUNT_ID = 55
CHAT_ID = "-100123456789"


# ---------------------------------------------------------------------------
# 1. Puerta del plan interactiva (AD-7)
# ---------------------------------------------------------------------------


def test_has_chat_review_true_for_editorial_plan_door():
    """
    Scenario: Aprobar el plan desde Telegram (AD-7)
    WHEN el Editorial se detiene en la puerta del plan (status='paused', door='plan')
    THEN _has_chat_review devuelve True (se considera interactiva con botones en el chat)
    """
    ref = {
        "session_id": SESSION_ID,
        "status": "paused",
        "door": "plan",
    }
    assert _has_chat_review(ref) is True


def test_card_for_editorial_plan_door_contains_summary_score_and_approval_button():
    """
    Scenario: Aprobar el plan
    WHEN el Editorial está en la puerta del plan
    THEN la tarjeta muestra el resumen del plan, la puntuación del panel y el botón 'Aprobar plan ✅'
    con callback ws:appr:{sid}
    """
    ref = {
        "session_id": SESSION_ID,
        "status": "paused",
        "door": "plan",
        "plan_summary": "5 piezas: 3 carruseles, 1 reel, 1 story",
        "panel_score": 8.5,
    }
    text, keyboard = _card("editorial", ref)

    # Texto con resumen y puntuación
    assert "plan" in text.lower()
    assert "8.5" in text or "panel" in text.lower()

    # Teclado con botón Aprobar plan
    buttons_flat = [b for row in keyboard for b in row]
    appr_button = next(
        (b for b in buttons_flat if b["callback_data"] == f"ws:appr:{SESSION_ID}"), None
    )
    assert appr_button is not None, f"No se encontró botón con callback ws:appr:{SESSION_ID}"
    assert "Aprobar plan" in appr_button["text"]


# ---------------------------------------------------------------------------
# 2. handle_workshop_callback aceptando puerta del plan en paused
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_handle_workshop_callback_approves_paused_plan_door():
    """
    WHEN el usuario pulsa 'Aprobar plan' (ws:appr:{sid}) en una sesión en status='paused' con door='plan'
    THEN handle_workshop_callback acepta el estado, continúa la sesión y relanza la línea.
    """
    callback_query = {
        "id": "cb-999",
        "data": f"ws:appr:{SESSION_ID}",
        "message": {"chat": {"id": CHAT_ID}, "message_id": 1234},
    }

    session_row = {
        "id": SESSION_ID,
        "account_id": ACCOUNT_ID,
        "workshop_type": "editorial_planner",
        "status": "paused",
        "metadata": {
            "gate": {"step_key": "panel", "door": "plan"},
        },
    }

    with (
        patch("services.telegram_review._chat_owns", new_callable=AsyncMock, return_value=True),
        patch("services.telegram_review._session_row", return_value=session_row),
        patch("services.telegram_review.get_session_status", return_value="paused"),
        patch("services.hermes.workshops.workshop_service.continue_session") as mock_continue,
        patch("services.telegram_review._spawn") as mock_spawn,
        patch("services.telegram_review._send", new_callable=AsyncMock) as mock_send,
    ):
        mock_send.return_value = True

        await handle_workshop_callback(callback_query, ACCOUNT_ID)

        # Debe llamar a continue_session
        assert mock_continue.called, (
            "continue_session no fue invocado para puerta de plan en paused"
        )
        # Debe enviar confirmación de aprobación en lugar de 'Ya está resuelto'
        mock_send.assert_awaited()
        sent_text = mock_send.call_args[0][1]
        assert "Ya está resuelto" not in sent_text


# ---------------------------------------------------------------------------
# 3. Idempotencia ante doble pulsación o resolución previa
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_handle_workshop_callback_idempotent_on_double_click_or_resolved():
    """
    Scenario: Doble pulsación o ya resuelto en la app
    WHEN el plan ya fue aprobado (sesión ya en 'working' o 'ready') o el botón se pulsa dos veces
    THEN el usuario recibe 'Ya está resuelto en la app' y la sesión no se reanuda otra vez
    """
    callback_query = {
        "id": "cb-1000",
        "data": f"ws:appr:{SESSION_ID}",
        "message": {"chat": {"id": CHAT_ID}, "message_id": 1235},
    }

    # Sesión ya avanzada (working)
    session_row = {
        "id": SESSION_ID,
        "account_id": ACCOUNT_ID,
        "workshop_type": "editorial_planner",
        "status": "working",
        "metadata": {"gate": {"step_key": "panel", "door": "plan"}},
    }

    with (
        patch("services.telegram_review._chat_owns", new_callable=AsyncMock, return_value=True),
        patch("services.telegram_review._session_row", return_value=session_row),
        patch("services.telegram_review.get_session_status", return_value="working"),
        patch("services.hermes.workshops.workshop_service.continue_session") as mock_continue,
        patch(
            "services.telegram_review.send_already_resolved", new_callable=AsyncMock
        ) as mock_resolved,
    ):
        await handle_workshop_callback(callback_query, ACCOUNT_ID)

        # NO debe reanudar la sesión
        assert not mock_continue.called
        # Debe enviar aviso de ya resuelto
        mock_resolved.assert_awaited_once_with(str(CHAT_ID))
