"""
Tests desde spec ("Revisión por Telegram", AD-20) con adversarial-tests:
1. Modos de aviso y revisión por fábrica:
   - Modo 'none': no se envía nada (en particular, Editorial con 'none' no envía tarjeta de propuesta)
   - Sin chat vinculado: no se envía nada
   - Modo 'notify': envía resumen con enlace '?workshop=...&station=...&session=...' sin botones de revisión
   - Modo 'review': envía tarjeta con botones según tabla AD-20
2. Botones según fábrica (AD-20):
   - Editorial: tarjeta de propuesta
   - Reacción Rápida: en puerta -> elegir ángulo 1/2/3; en revisión -> Aprobar, Comentar
   - Stories / Reciclaje: en revisión -> Aprobar, Comentar
   - Radar: Aprobar / Descartar por recomendación
   - Aprendizaje: Aceptar / Descartar sugerencia; Revertir ajuste
3. Idempotencia y anti-duplicación:
   - metadata.telegram_notified registra el estado avisado
   - Repetir el paso, el polling o re-ejecutar no duplica mensajes
4. Límite de Telegram Bot API:
   - Invariante: callback_data <= 64 bytes para todos los botones generados
5. Manejo de callbacks:
   - Elegir ángulo -> continue_session({'chosen': ...})
   - Aprobar -> aprobación de sesión / recomendación
   - Comentar -> solicita respuesta; al recibirla, add_review_comment + ofrece 'Regenerar con el comentario'
   - Aprobar / Descartar recomendación y sugerencia
6. Seguridad y concurrencia:
   - Chat que no es dueño de la cuenta -> rechazo (unauthorized)
   - Estado ya resuelto en la app -> responde 'Ya está resuelto en la app' sin tocar nada
"""

import pytest
import os
import json
from unittest.mock import patch, MagicMock, AsyncMock
from uuid import uuid4

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "mock-bot-token")
os.environ.setdefault("FRONTEND_URL", "https://app.sociallab.com")


@pytest.fixture
def mock_supabase():
    with patch("database.supabase_client.get_supabase_admin_client") as mock_get_admin:
        admin_client = MagicMock()
        mock_get_admin.return_value = admin_client
        yield admin_client


# ---------------------------------------------------------------------------
# 1. Modos de aviso: none, notify, review, sin chat vinculado
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_review_mode_none_sends_nothing(mock_supabase):
    """
    Spec: Revisión por Telegram / Elegir el modo
    Modo 'none' -> no envía mensaje ni tarjeta.
    """
    from services.telegram_review import notify_review

    account = {
        "id": 401,
        "telegram_chat_id": "chat-401",
        "telegram_settings": {"review_mode": {"rapid_reaction": "none"}},
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    with patch("httpx.AsyncClient.post") as mock_http_post:
        sent = await notify_review(
            account_id=401,
            factory="rapid_reaction",
            ref={"session_id": str(uuid4()), "status": "review"},
        )
        assert sent is False
        mock_http_post.assert_not_called()


@pytest.mark.asyncio
async def test_notify_review_editorial_mode_none_does_not_send_proposal_card(mock_supabase):
    """
    Spec: Revisión por Telegram / AD-20
    Editorial con modo 'none' no envía la tarjeta de propuesta semanal.
    """
    from services.telegram_review import notify_review

    account = {
        "id": 402,
        "telegram_chat_id": "chat-402",
        "telegram_settings": {"review_mode": {"editorial": "none"}},
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    with patch("httpx.AsyncClient.post") as mock_http_post:
        sent = await notify_review(
            account_id=402,
            factory="editorial",
            ref={"proposal_id": "prop-uuid-1", "session_id": str(uuid4()), "status": "review"},
        )
        assert sent is False
        mock_http_post.assert_not_called()


@pytest.mark.asyncio
async def test_notify_review_without_linked_chat_sends_nothing(mock_supabase):
    """
    Spec: Revisión por Telegram / Elegir el modo
    Sin chat de Telegram vinculado -> no intenta enviar nada.
    """
    from services.telegram_review import notify_review

    account = {
        "id": 403,
        "telegram_chat_id": None,
        "telegram_settings": {"review_mode": {"rapid_reaction": "review"}},
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    with patch("httpx.AsyncClient.post") as mock_http_post:
        sent = await notify_review(
            account_id=403,
            factory="rapid_reaction",
            ref={"session_id": str(uuid4()), "status": "review"},
        )
        assert sent is False
        mock_http_post.assert_not_called()


@pytest.mark.asyncio
async def test_notify_review_mode_notify_sends_link_without_review_buttons(mock_supabase):
    """
    Spec: Revisión por Telegram / Aviso / AD-20
    Modo 'notify': un único mensaje con resumen y enlace
    FRONTEND_URL/studio?workshop=...&station=...&session=... sin botones de revisión en el chat.
    """
    from services.telegram_review import notify_review

    account = {
        "id": 404,
        "telegram_chat_id": "chat-404",
        "telegram_settings": {"review_mode": {"rapid_reaction": "notify"}},
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    session_id = str(uuid4())
    mock_response = MagicMock(
        status_code=200, json=lambda: {"ok": True, "result": {"message_id": 901}}
    )

    with patch("httpx.AsyncClient.post", return_value=mock_response) as mock_http_post:
        await notify_review(
            account_id=404,
            factory="rapid_reaction",
            ref={"session_id": session_id, "station": "review", "status": "review"},
        )

        assert mock_http_post.called
        call_payload = mock_http_post.call_args[1]["json"]
        assert call_payload["chat_id"] == "chat-404"
        text = call_payload.get("text", "")
        # Debe contener enlace directo al taller, estación y sesión
        expected_query = f"?workshop=rapid_reaction&station=review&session={session_id}"
        assert expected_query in text
        # No debe contener botones de callback_data para aprobar/comentar
        inline_keyboard = call_payload.get("reply_markup", {}).get("inline_keyboard", [])
        callback_data_list = [
            btn["callback_data"] for row in inline_keyboard for btn in row if "callback_data" in btn
        ]
        assert not callback_data_list


# ---------------------------------------------------------------------------
# 2. Modo 'review': Botones según tabla AD-20 y callback_data <= 64 bytes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_review_rapid_reaction_gate_offers_angle_choices_under_64_bytes(mock_supabase):
    """
    Spec: Revisión por Telegram / Revisar en el chat / AD-20
    Reacción Rápida en puerta: ofrece botones para elegir ángulos 1, 2, 3.
    Invariante: callback_data <= 64 bytes.
    """
    from services.telegram_review import notify_review

    account = {
        "id": 405,
        "telegram_chat_id": "chat-405",
        "telegram_settings": {"review_mode": {"rapid_reaction": "review"}},
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    session_id = str(uuid4())
    mock_response = MagicMock(
        status_code=200, json=lambda: {"ok": True, "result": {"message_id": 902}}
    )

    with patch("httpx.AsyncClient.post", return_value=mock_response) as mock_http_post:
        await notify_review(
            account_id=405,
            factory="rapid_reaction",
            ref={
                "session_id": session_id,
                "status": "paused",
                "station": "fabrication",
                "door": "angles",
                "angles": [
                    {"id": 1, "title": "Ángulo 1"},
                    {"id": 2, "title": "Ángulo 2"},
                    {"id": 3, "title": "Ángulo 3"},
                ],
            },
        )

        assert mock_http_post.called
        call_payload = mock_http_post.call_args[1]["json"]
        inline_keyboard = call_payload.get("reply_markup", {}).get("inline_keyboard", [])

        all_callbacks = [
            btn["callback_data"] for row in inline_keyboard for btn in row if "callback_data" in btn
        ]
        assert len(all_callbacks) >= 3

        # Invariante Telegram: cada callback_data <= 64 bytes UTF-8
        for cb in all_callbacks:
            assert len(cb.encode("utf-8")) <= 64, f"callback_data excede 64 bytes: {cb}"


@pytest.mark.asyncio
async def test_notify_review_workshop_in_review_offers_approve_and_comment(mock_supabase):
    """
    Spec: Revisión por Telegram / Revisar en el chat / AD-20
    Reacción Rápida, Stories o Reciclaje en revisión: botones 'Aprobar' y 'Comentar'.
    Invariante: callback_data <= 64 bytes.
    """
    from services.telegram_review import notify_review

    account = {
        "id": 406,
        "telegram_chat_id": "chat-406",
        "telegram_settings": {"review_mode": {"daily_stories": "review"}},
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    session_id = str(uuid4())
    mock_response = MagicMock(
        status_code=200, json=lambda: {"ok": True, "result": {"message_id": 903}}
    )

    with patch("httpx.AsyncClient.post", return_value=mock_response) as mock_http_post:
        await notify_review(
            account_id=406,
            factory="daily_stories",
            ref={"session_id": session_id, "status": "review"},
        )

        assert mock_http_post.called
        call_payload = mock_http_post.call_args[1]["json"]
        inline_keyboard = call_payload.get("reply_markup", {}).get("inline_keyboard", [])

        buttons_text = [btn["text"] for row in inline_keyboard for btn in row]
        assert any("Aprobar" in t for t in buttons_text)
        assert any("Comentar" in t for t in buttons_text)

        for row in inline_keyboard:
            for btn in row:
                if "callback_data" in btn:
                    assert len(btn["callback_data"].encode("utf-8")) <= 64


@pytest.mark.asyncio
async def test_notify_review_radar_offers_approve_and_discard_recommendation(mock_supabase):
    """
    Spec: Revisión por Telegram / AD-20
    Radar con revisión: Aprobar / Descartar por recomendación pendiente.
    Invariante: callback_data <= 64 bytes.
    """
    from services.telegram_review import notify_review

    account = {
        "id": 407,
        "telegram_chat_id": "chat-407",
        "telegram_settings": {"review_mode": {"radar": "review"}},
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    rec_id = "rec-uuid-12345"
    mock_response = MagicMock(
        status_code=200, json=lambda: {"ok": True, "result": {"message_id": 904}}
    )

    with patch("httpx.AsyncClient.post", return_value=mock_response) as mock_http_post:
        await notify_review(
            account_id=407,
            factory="radar",
            ref={"recommendation_id": rec_id, "type": "strategy", "title": "Aumentar reels"},
        )

        assert mock_http_post.called
        call_payload = mock_http_post.call_args[1]["json"]
        inline_keyboard = call_payload.get("reply_markup", {}).get("inline_keyboard", [])

        buttons_text = [btn["text"] for row in inline_keyboard for btn in row]
        assert any("Aprobar" in t for t in buttons_text)
        assert any("Descartar" in t for t in buttons_text)

        for row in inline_keyboard:
            for btn in row:
                if "callback_data" in btn:
                    assert len(btn["callback_data"].encode("utf-8")) <= 64


# ---------------------------------------------------------------------------
# 3. Idempotencia: metadata.telegram_notified previene duplicados
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_review_idempotent_does_not_resend_when_already_notified(mock_supabase):
    """
    Spec: Revisión por Telegram / Aviso / AD-20
    Un aviso por (sesión, estado) (metadata.telegram_notified con el estado avisado):
    repetir el paso, el polling o un job re-ejecutado no duplica mensajes.
    """
    from services.telegram_review import notify_review

    session_id = str(uuid4())
    account = {
        "id": 408,
        "telegram_chat_id": "chat-408",
        "telegram_settings": {"review_mode": {"daily_stories": "review"}},
    }
    # Sesión ya notificada en el estado 'review'
    session_row = {
        "id": session_id,
        "account_id": 408,
        "status": "review",
        "metadata": {"telegram_notified": "review"},
    }

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    with patch("httpx.AsyncClient.post") as mock_http_post:
        sent = await notify_review(
            account_id=408,
            factory="daily_stories",
            ref={"session_id": session_id, "status": "review", "session_data": session_row},
        )

        assert sent is False
        mock_http_post.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Manejo de Callbacks
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_callback_choose_angle_calls_continue_session(mock_supabase):
    """
    Spec: Revisión por Telegram / Revisar en el chat
    Callback de elegir ángulo llama a continue_session con el ángulo seleccionado.
    """
    from services.telegram_review import handle_workshop_callback

    session_id = str(uuid4())
    account = {"id": 409, "telegram_chat_id": "chat-409"}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    with (
        patch(
            "services.hermes.workshops.workshop_service.continue_session", new_callable=AsyncMock
        ) as mock_continue,
        patch("httpx.AsyncClient.post") as mock_http_post,
    ):
        callback_query = {
            "id": "cb-1",
            "from": {"id": 12345},
            "message": {"chat": {"id": "chat-409"}, "message_id": 777},
            "data": f"ws:ang:2:{session_id}",
        }

        await handle_workshop_callback(callback_query, account_id=409)

        mock_continue.assert_awaited_once_with(session_id, {"chosen": 2})


@pytest.mark.asyncio
async def test_callback_comment_reply_adds_rule_and_offers_regenerate(mock_supabase):
    """
    Spec: Revisión por Telegram / Revisar en el chat
    'Comentar' pide respuesta: el texto entra por add_review_comment (regla del taller)
    y la tarjeta ofrece 'Regenerar con el comentario'.
    """
    from services.telegram_review import handle_workshop_comment_reply

    session_id = str(uuid4())
    account = {"id": 410, "telegram_chat_id": "chat-410"}
    session_row = {
        "id": session_id,
        "account_id": 410,
        "workshop_type": "rapid_reaction",
        "status": "review",
    }

    def table_mock(name: str):
        mock = MagicMock()
        if name == "workshop_sessions":
            mock.select.return_value.eq.return_value.execute.return_value = MagicMock(
                data=[session_row]
            )
        else:
            mock.select.return_value.eq.return_value.execute.return_value = MagicMock(
                data=[account]
            )
        return mock

    mock_supabase.table.side_effect = table_mock

    with (
        patch("services.hermes.workshops.workshop_service.add_review_comment") as mock_add_comment,
        patch("httpx.AsyncClient.post") as mock_http_post,
    ):
        mock_response = MagicMock(status_code=200, json=lambda: {"ok": True})
        mock_http_post.return_value = mock_response

        reply_message = {
            "message_id": 888,
            "chat": {"id": "chat-410"},
            "text": "Haz el tono más profesional y menos agresivo",
            "reply_to_message": {
                "message_id": 777,
                "text": f"Revisión de Reacción Rápida [session:{session_id}]",
            },
        }

        await handle_workshop_comment_reply(reply_message, account_id=410, session_id=session_id)

        # Añadida regla del taller vinculada a la pieza del taller
        mock_add_comment.assert_called_once_with(
            session_id, "piece", "Haz el tono más profesional y menos agresivo"
        )
        # Tarjeta que ofrece regenerar
        assert mock_http_post.called
        call_payload = mock_http_post.call_args[1]["json"]
        buttons_text = [
            btn["text"]
            for row in call_payload.get("reply_markup", {}).get("inline_keyboard", [])
            for btn in row
        ]
        assert any("Regenerar con el comentario" in t for t in buttons_text)


# ---------------------------------------------------------------------------
# 5. Seguridad y concurrencia
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_callback_from_unauthorized_chat_rejected(mock_supabase):
    """
    Invariante de seguridad: si el chat no es dueño de la cuenta, se rechaza la acción.
    """
    from services.telegram_review import handle_workshop_callback

    session_id = str(uuid4())
    # Cuenta pertenece al chat-legit
    account = {"id": 411, "telegram_chat_id": "chat-legit"}
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    with (
        patch(
            "services.hermes.workshops.workshop_service.continue_session", new_callable=AsyncMock
        ) as mock_continue,
        patch("httpx.AsyncClient.post") as mock_http_post,
    ):
        # Callback proviene de chat-attacker
        callback_query = {
            "id": "cb-bad",
            "from": {"id": 99999},
            "message": {"chat": {"id": "chat-attacker"}, "message_id": 777},
            "data": f"ws:appr:{session_id}",
        }

        await handle_workshop_callback(callback_query, account_id=411)

        # No debe ejecutarse la aprobación
        mock_continue.assert_not_awaited()


@pytest.mark.asyncio
async def test_callback_when_already_resolved_in_app_does_nothing(mock_supabase):
    """
    Spec: Revisión por Telegram / Ya resuelto
    Cuando el usuario pulsa un botón de Telegram de algo que ya resolvió en la app,
    Telegram responde que ya está resuelto y no cambia nada.
    """
    from services.telegram_review import handle_workshop_callback

    session_id = str(uuid4())
    account = {"id": 412, "telegram_chat_id": "chat-412"}

    # La sesión ya fue despachada o aprobada en la web app
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[account])
    )

    with (
        patch(
            "services.hermes.workshops.workshop_service.continue_session", new_callable=AsyncMock
        ) as mock_continue,
        patch("httpx.AsyncClient.post") as mock_http_post,
    ):
        mock_response = MagicMock(status_code=200, json=lambda: {"ok": True})
        mock_http_post.return_value = mock_response

        callback_query = {
            "id": "cb-resolved",
            "from": {"id": 12345},
            "message": {"chat": {"id": "chat-412"}, "message_id": 777},
            "data": f"ws:appr:{session_id}",
        }

        # Simulamos que la sesión ya no está en revisión (estado cambiado)
        with patch("services.telegram_review.get_session_status", return_value="dispatched"):
            await handle_workshop_callback(callback_query, account_id=412)

        # No debe intentar continuar la sesión
        mock_continue.assert_not_awaited()
        # Debe haber respondido al callback notificando que ya está resuelto
        assert mock_http_post.called
        answered_text = ""
        for call in mock_http_post.call_args_list:
            payload = call[1].get("json", {})
            if "text" in payload:
                answered_text += payload["text"]
        assert "Ya está resuelto en la app" in answered_text
