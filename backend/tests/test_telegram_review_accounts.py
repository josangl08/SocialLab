"""
Tests desde spec («Varias cuentas en el mismo chat», «Ya resuelto») con adversarial-tests
en backend/tests/test_telegram_review_accounts.py (AD-20 «Correcciones 12»).

Casos cubiertos:
1. Varias cuentas en el mismo chat:
   - Chat vinculado a las cuentas A y B (chat_id = "9999").
   - Los botones `ws:` (aprobar, elegir ángulo) sobre un elemento de B actúan sobre B.
   - Los botones `rec:` (aprobar, descartar) sobre una recomendación de B actúan sobre B.
   - Los botones `sug:` (aceptar, descartar, revertir) sobre una decisión de B actúan sobre B (sin tocar A).
   - La respuesta a «Comentar» de un elemento de B añade el comentario al taller de B y ofrece regenerar.
2. Aislamiento de cuentas / chat ajeno:
   - Un chat que no es el de la cuenta del elemento (chat_id = "8888") no cambia nada.
3. Elemento inexistente:
   - Callback sobre sesión, recomendación o sugerencia que no existe en la app → «Ya está resuelto en la app».
4. Notificación de estado de publicación (`send_status_notification`):
   - Post de B con `notify_status` apagado en B y encendido en A → no envía nada.
   - Post de A con `notify_status` encendido en A → sí envía.
5. «Ya resuelto» en sugerencias y ajustes de estrategia:
   - Aceptar o descartar una sugerencia que ya no está `suggested` → «Ya está resuelto en la app» sin escribir nada.
   - Revertir un ajuste que ya no está `auto_applied` o cuya configuración cambió después → «Ya está resuelto en la app» sin escribir nada.
6. Manejo de `WorkshopInvalid`:
   - Aprobar una recomendación que lanza `WorkshopInvalid` → mensaje legible en Telegram, sin excepción no capturada.
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

import database.supabase_client as dsc
from models.schemas import TelegramCallbackQuery, TelegramMessage
from services.hermes.workshops.workshop_service import WorkshopInvalid
from services.telegram_service import TelegramService
from tests.test_workshops import WorkshopFakeSupabase, _init_db


CHAT_SHARED = "9999"
CHAT_STRANGER = "8888"
ACCOUNT_A_ID = 101
ACCOUNT_B_ID = 102


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> WorkshopFakeSupabase:
    """Configura FakeSupabase con dos cuentas (A y B) vinculadas al mismo chat (9999)."""
    db = _init_db(account_id=ACCOUNT_A_ID, posts=[], studio_autorun={})
    account_a = db.store["instagram_accounts"][0]
    account_a.update(
        {
            "username": "cuenta_a",
            "user_id": "user-uuid-a",
            "telegram_chat_id": CHAT_SHARED,
            "telegram_settings": {
                "notify_status": True,
                "review_mode": {
                    "rapid_reaction": "review",
                    "radar_intelligence": "review",
                    "learning": "review",
                },
            },
            "content_type_mix": {"post": 2, "reel": 2, "carousel": 1, "story": 0},
            "best_times": ["09:00", "18:00"],
        }
    )

    account_b = {
        "id": ACCOUNT_B_ID,
        "username": "cuenta_b",
        "user_id": "user-uuid-b",
        "sector": "E-commerce",
        "target_audience": "Clientes B2C",
        "default_language": "es",
        "timezone": "Europe/Madrid",
        "banned_phrases": [],
        "studio_autorun": {},
        "telegram_chat_id": CHAT_SHARED,
        "telegram_settings": {
            "notify_status": False,
            "review_mode": {
                "rapid_reaction": "review",
                "radar_intelligence": "review",
                "learning": "review",
            },
        },
        "content_type_mix": {"post": 1, "reel": 1, "carousel": 0, "story": 0},
        "best_times": ["12:00"],
    }
    db.store["instagram_accounts"].append(account_b)

    monkeypatch.setattr(dsc, "_supabase_admin_client", db)
    monkeypatch.setattr(dsc, "get_supabase_admin_client", lambda: db)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-bot-token")
    monkeypatch.setenv("FRONTEND_URL", "https://app.sociallab.com")
    return db


@pytest.fixture
def telegram_posts(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
    """Captura todas las llamadas salientes HTTP a Telegram Bot API."""
    recorded_calls: List[Dict[str, Any]] = []

    async def fake_post(self, url: str, *args: Any, **kwargs: Any) -> MagicMock:
        json_payload = kwargs.get("json") or {}
        recorded_calls.append({"url": str(url), "json": json_payload})
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"ok": True, "result": {"message_id": 1000 + len(recorded_calls)}}
        return resp

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)
    return recorded_calls


def _make_callback_query(chat_id: str, data: str) -> TelegramCallbackQuery:
    num_chat_id = int(chat_id) if chat_id.isdigit() else 9999
    return TelegramCallbackQuery.model_validate(
        {
            "id": f"cb-{uuid4()}",
            "from": {"id": num_chat_id, "is_bot": False, "first_name": "TestUser"},
            "message": {
                "message_id": 100,
                "chat": {"id": num_chat_id, "type": "private"},
                "date": 1700000000,
                "text": "Review Card",
            },
            "data": data,
        }
    )


def _make_reply_message(chat_id: str, text: str, reply_to_text: str) -> TelegramMessage:
    num_chat_id = int(chat_id) if chat_id.isdigit() else 9999
    return TelegramMessage.model_validate(
        {
            "message_id": 200,
            "chat": {"id": num_chat_id, "type": "private"},
            "date": 1700000000,
            "text": text,
            "reply_to_message": {
                "message_id": 100,
                "chat": {"id": num_chat_id, "type": "private"},
                "date": 1699999990,
                "text": reply_to_text,
            },
        }
    )


# ==============================================================================
# 1. VARIAS CUENTAS EN EL MISMO CHAT: ELEMENTOS DE B ACTÚAN SOBRE B
# ==============================================================================


@pytest.mark.asyncio
async def test_multi_account_ws_button_approves_account_b_session(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Varias cuentas en el mismo chat» / «Revisar en el chat» (AD-20)
    Con chat compartido 9999 vinculado a A y B, el botón ws:appr:<session_id_b>
    actúa sobre la cuenta B (102), continúa su sesión y confirma la aprobación.
    """
    session_id_b = str(uuid4())
    fake_db.store["workshop_sessions"].append(
        {
            "id": session_id_b,
            "account_id": ACCOUNT_B_ID,
            "workshop_type": "rapid_reaction",
            "status": "review",
            "stage": "review",
            "metadata": {},
        }
    )

    cb = _make_callback_query(CHAT_SHARED, f"ws:appr:{session_id_b}")

    with patch(
        "services.hermes.workshops.workshop_service.continue_session", new_callable=AsyncMock
    ) as mock_continue:
        mock_continue.return_value = {"id": session_id_b, "status": "ready"}
        service = TelegramService()
        await service.handle_callback_query(cb)

        # Debe invocar continue_session sobre la sesión de B
        mock_continue.assert_awaited_once_with(session_id_b)

        # Debe enviar mensaje de aprobación, NO 'Ya está resuelto en la app'
        texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
        assert any("Aprobado" in t for t in texts)
        assert not any("Ya está resuelto en la app" in t for t in texts)


@pytest.mark.asyncio
async def test_multi_account_ws_button_chooses_angle_for_account_b(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Varias cuentas en el mismo chat» / «Revisar en el chat» (AD-20)
    El botón ws:ang:<n>:<session_id_b> sobre una sesión pausada en panel de B
    actúa sobre B y continúa la sesión con el ángulo seleccionado.
    """
    session_id_b = str(uuid4())
    fake_db.store["workshop_sessions"].append(
        {
            "id": session_id_b,
            "account_id": ACCOUNT_B_ID,
            "workshop_type": "rapid_reaction",
            "status": "paused",
            "stage": "fabrication",
            "metadata": {"gate": {"step_key": "panel"}},
        }
    )

    cb = _make_callback_query(CHAT_SHARED, f"ws:ang:2:{session_id_b}")

    with patch(
        "services.hermes.workshops.workshop_service.continue_session", new_callable=AsyncMock
    ) as mock_continue:
        mock_continue.return_value = {"id": session_id_b, "status": "running"}
        service = TelegramService()
        await service.handle_callback_query(cb)

        mock_continue.assert_awaited_once_with(session_id_b, {"chosen": 2})
        texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
        assert any("Ángulo elegido" in t for t in texts)
        assert not any("Ya está resuelto en la app" in t for t in texts)


@pytest.mark.asyncio
async def test_multi_account_rec_buttons_approve_and_discard_account_b_recommendation(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Varias cuentas en el mismo chat» / «Revisar en el chat» (AD-20)
    Los botones rec:appr y rec:disc sobre recomendaciones de la cuenta B actúan sobre B.
    """
    rec_b_1 = {
        "id": 201,
        "account_id": ACCOUNT_B_ID,
        "insight_type": "algorithm_directive",
        "insight_key": "radar-rec-1",
        "title": "Rec 1 B",
        "summary": "Resumen B1",
        "status": "pending",
        "confidence_score": 0.8,
        "category": "formatos",
        "fit": "encaja",
        "fit_reason": "Razón",
        "action": {"type": "context", "workshops": ["rapid_reaction"]},
    }
    rec_b_2 = {
        "id": 202,
        "account_id": ACCOUNT_B_ID,
        "insight_type": "algorithm_directive",
        "insight_key": "radar-rec-2",
        "title": "Rec 2 B",
        "summary": "Resumen B2",
        "status": "pending",
        "confidence_score": 0.7,
        "category": "horarios",
        "fit": "neutral",
        "fit_reason": "Razón 2",
        "action": {"type": "context"},
    }
    fake_db.store["account_performance_insights"].extend([rec_b_1, rec_b_2])

    service = TelegramService()

    # Aprobar recomendación de B
    cb_appr = _make_callback_query(CHAT_SHARED, "rec:appr:201")
    await service.handle_callback_query(cb_appr)

    assert rec_b_1["status"] == "approved"
    texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Recomendación aprobada" in t for t in texts)
    assert not any("Ya está resuelto en la app" in t for t in texts)

    # Descartar recomendación de B
    telegram_posts.clear()
    cb_disc = _make_callback_query(CHAT_SHARED, "rec:disc:202")
    await service.handle_callback_query(cb_disc)

    assert rec_b_2["status"] == "discarded"
    texts2 = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Recomendación descartada" in t for t in texts2)
    assert not any("Ya está resuelto en la app" in t for t in texts2)


@pytest.mark.asyncio
async def test_multi_account_sug_buttons_act_on_account_b(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Varias cuentas en el mismo chat» / «Revisar en el chat» (AD-20)
    Los botones sug:acc, sug:dis y sug:rev sobre decisiones de B actúan sobre B
    y modifican la configuración de B sin alterar la cuenta A.
    """
    account_a = fake_db.store["instagram_accounts"][0]
    account_b = fake_db.store["instagram_accounts"][1]

    # 1. Aceptar sugerencia de B (sug:acc)
    dec_acc = {
        "id": 301,
        "account_id": ACCOUNT_B_ID,
        "decision_type": "suggest_mix_change",
        "status": "suggested",
        "tool_args": {
            "suggested_content_type_mix": {"post": 3, "reel": 2, "carousel": 1, "story": 0}
        },
    }
    fake_db.store["agent_decisions"].append(dec_acc)

    service = TelegramService()
    cb_acc = _make_callback_query(CHAT_SHARED, "sug:acc:301")
    await service.handle_callback_query(cb_acc)

    # Cuenta B actualizada, cuenta A intacta
    assert account_b["content_type_mix"] == {"post": 3, "reel": 2, "carousel": 1, "story": 0}
    assert account_a["content_type_mix"] == {"post": 2, "reel": 2, "carousel": 1, "story": 0}
    assert dec_acc["status"] == "accepted"
    texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Sugerencia aceptada" in t for t in texts)

    # 2. Descartar sugerencia de B (sug:dis)
    telegram_posts.clear()
    dec_dis = {
        "id": 302,
        "account_id": ACCOUNT_B_ID,
        "decision_type": "suggest_schedule_change",
        "status": "suggested",
        "tool_args": {"suggested_best_times": ["15:00"]},
    }
    fake_db.store["agent_decisions"].append(dec_dis)

    cb_dis = _make_callback_query(CHAT_SHARED, "sug:dis:302")
    await service.handle_callback_query(cb_dis)

    assert dec_dis["status"] == "dismissed"
    assert account_b["best_times"] == ["12:00"]
    texts2 = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Sugerencia descartada" in t for t in texts2)

    # 3. Revertir auto-tuning en B (sug:rev)
    telegram_posts.clear()
    dec_rev = {
        "id": 303,
        "account_id": ACCOUNT_B_ID,
        "decision_type": "suggest_mix_change",
        "status": "auto_applied",
        "previous_value": {"content_type_mix": {"post": 1, "reel": 1, "carousel": 0, "story": 0}},
        "tool_args": {
            "suggested_content_type_mix": {"post": 3, "reel": 2, "carousel": 1, "story": 0}
        },
    }
    fake_db.store["agent_decisions"].append(dec_rev)

    cb_rev = _make_callback_query(CHAT_SHARED, "sug:rev:303")
    await service.handle_callback_query(cb_rev)

    # Configuración de B restaurada al previous_value
    assert account_b["content_type_mix"] == {"post": 1, "reel": 1, "carousel": 0, "story": 0}
    assert account_a["content_type_mix"] == {"post": 2, "reel": 2, "carousel": 1, "story": 0}
    assert dec_rev["status"] == "overridden"
    texts3 = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Ajuste revertido" in t for t in texts3)


@pytest.mark.asyncio
async def test_multi_account_comment_reply_acts_on_account_b(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Varias cuentas en el mismo chat» / «Revisar en el chat» (AD-20)
    La respuesta a «Comentar» de una sesión de B en el chat compartido
    añade la regla de la fábrica sobre la sesión de B y ofrece regenerar.
    """
    session_id_b = str(uuid4())
    fake_db.store["workshop_sessions"].append(
        {
            "id": session_id_b,
            "account_id": ACCOUNT_B_ID,
            "workshop_type": "rapid_reaction",
            "status": "review",
            "metadata": {},
        }
    )

    reply_msg = _make_reply_message(
        CHAT_SHARED,
        "Hacer el gancho más conciso y evitar tecnicismos",
        f"Revisión de Reacción Rápida [session:{session_id_b}]",
    )

    with patch("services.hermes.workshops.workshop_service.add_review_comment") as mock_add_comment:
        service = TelegramService()
        await service.handle_message(reply_msg)

        # Regla añadida a la sesión de B
        mock_add_comment.assert_called_once_with(
            session_id_b, "piece", "Hacer el gancho más conciso y evitar tecnicismos"
        )

        # Telegram responde ofreciendo regenerar
        texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
        assert any("Comentario guardado como regla de la fábrica" in t for t in texts)
        buttons = [
            btn["text"]
            for c in telegram_posts
            for row in c.get("json", {}).get("reply_markup", {}).get("inline_keyboard", [])
            for btn in row
        ]
        assert any("Regenerar con el comentario" in b for b in buttons)


# ==============================================================================
# 2. AISLAMIENTO DE CUENTAS / CHAT AJENO: NADA CAMBIA
# ==============================================================================


@pytest.mark.asyncio
async def test_unauthorized_chat_cannot_act_on_element_of_another_account(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Varias cuentas en el mismo chat» (AD-20)
    Un chat que no es el de la cuenta del elemento (CHAT_STRANGER = "8888")
    no cambia nada: ni sesiones, ni recomendaciones, ni sugerencias, ni comentarios.
    """
    session_id_b = str(uuid4())
    fake_db.store["workshop_sessions"].append(
        {
            "id": session_id_b,
            "account_id": ACCOUNT_B_ID,
            "workshop_type": "rapid_reaction",
            "status": "review",
            "metadata": {},
        }
    )
    rec_b = {
        "id": 205,
        "account_id": ACCOUNT_B_ID,
        "insight_type": "algorithm_directive",
        "title": "Rec B",
        "status": "pending",
        "action": {"type": "context"},
    }
    fake_db.store["account_performance_insights"].append(rec_b)
    dec_b = {
        "id": 305,
        "account_id": ACCOUNT_B_ID,
        "decision_type": "suggest_mix_change",
        "status": "suggested",
        "tool_args": {"suggested_content_type_mix": {"reel": 4}},
    }
    fake_db.store["agent_decisions"].append(dec_b)

    service = TelegramService()

    with (
        patch(
            "services.hermes.workshops.workshop_service.continue_session", new_callable=AsyncMock
        ) as mock_continue,
        patch("services.hermes.workshops.workshop_service.add_review_comment") as mock_add_comment,
    ):
        # 1. ws:appr desde chat ajeno
        cb_ws = _make_callback_query(CHAT_STRANGER, f"ws:appr:{session_id_b}")
        await service.handle_callback_query(cb_ws)
        mock_continue.assert_not_called()

        # 2. rec:appr desde chat ajeno
        cb_rec = _make_callback_query(CHAT_STRANGER, "rec:appr:205")
        await service.handle_callback_query(cb_rec)
        assert rec_b["status"] == "pending"

        # 3. sug:acc desde chat ajeno
        cb_sug = _make_callback_query(CHAT_STRANGER, "sug:acc:305")
        await service.handle_callback_query(cb_sug)
        assert dec_b["status"] == "suggested"

        # 4. reply de comentario desde chat ajeno
        msg_cmt = _make_reply_message(
            CHAT_STRANGER, "Texto hacker", f"Revisión [session:{session_id_b}]"
        )
        await service.handle_message(msg_cmt)
        mock_add_comment.assert_not_called()


# ==============================================================================
# 3. ELEMENTO INEXISTENTE: «YA ESTÁ RESUELTO EN LA APP»
# ==============================================================================


@pytest.mark.asyncio
async def test_non_existent_element_returns_already_resolved(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Ya resuelto» (AD-20)
    Pulsar un botón de Telegram sobre un elemento que ya no existe (o nunca existió)
    responde «Ya está resuelto en la app» sin lanzar excepciones.
    """
    service = TelegramService()

    # Sesión inexistente
    fake_sid = str(uuid4())
    cb_ws = _make_callback_query(CHAT_SHARED, f"ws:appr:{fake_sid}")
    await service.handle_callback_query(cb_ws)
    texts_ws = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Ya está resuelto en la app" in t for t in texts_ws)

    # Recomendación inexistente
    telegram_posts.clear()
    cb_rec = _make_callback_query(CHAT_SHARED, "rec:appr:999999")
    await service.handle_callback_query(cb_rec)
    texts_rec = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Ya está resuelto en la app" in t for t in texts_rec)

    # Decisión/sugerencia inexistente
    telegram_posts.clear()
    cb_sug = _make_callback_query(CHAT_SHARED, "sug:acc:888888")
    await service.handle_callback_query(cb_sug)
    texts_sug = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Ya está resuelto en la app" in t for t in texts_sug)


# ==============================================================================
# 4. NOTIFICACIÓN DE ESTADO: AJUSTES DE LA CUENTA DEL POST
# ==============================================================================


@pytest.mark.asyncio
async def test_send_status_notification_multi_account_respects_post_account_setting(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Varias cuentas en el mismo chat» (AD-20)
    send_status_notification de un post de B con notify_status apagado en B
    y encendido en A (mismo chat_id) no envía; un post de A sí envía.
    """
    post_b = {"id": 501, "instagram_account_id": ACCOUNT_B_ID, "status": "scheduled"}
    post_a = {"id": 502, "instagram_account_id": ACCOUNT_A_ID, "status": "scheduled"}
    fake_db.store["posts"].extend([post_b, post_a])

    service = TelegramService()

    # Post de B (notify_status = False en B) -> no envía
    await service.send_status_notification(CHAT_SHARED, post_id=501, status="published")
    assert len(telegram_posts) == 0

    # Post de A (notify_status = True en A) -> sí envía
    await service.send_status_notification(CHAT_SHARED, post_id=502, status="published")
    assert len(telegram_posts) == 1
    assert "Post #502 published successfully" in telegram_posts[0]["json"].get("text", "")


# ==============================================================================
# 5. «YA RESUELTO» EN SUGERENCIAS Y AJUSTES DE ESTRATEGIA (SIN ESCRITURAS)
# ==============================================================================


@pytest.mark.asyncio
async def test_suggestion_not_suggested_returns_already_resolved_without_writes(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Ya resuelto» (AD-20)
    Aceptar / descartar una sugerencia que ya no está `suggested` (ej. ya está `accepted`
    o `dismissed`) → «Ya está resuelto en la app» sin escribir nada en DB.
    """
    account_b = fake_db.store["instagram_accounts"][1]
    initial_mix = dict(account_b["content_type_mix"])

    dec_accepted = {
        "id": 310,
        "account_id": ACCOUNT_B_ID,
        "decision_type": "suggest_mix_change",
        "status": "accepted",
        "tool_args": {"suggested_content_type_mix": {"reel": 4}},
    }
    dec_dismissed = {
        "id": 311,
        "account_id": ACCOUNT_B_ID,
        "decision_type": "suggest_schedule_change",
        "status": "dismissed",
        "tool_args": {"suggested_best_times": ["21:00"]},
    }
    fake_db.store["agent_decisions"].extend([dec_accepted, dec_dismissed])

    service = TelegramService()

    # Intentar aceptar una sugerencia que ya no está pending/suggested
    cb_acc = _make_callback_query(CHAT_SHARED, "sug:acc:310")
    await service.handle_callback_query(cb_acc)

    texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Ya está resuelto en la app" in t for t in texts)
    assert account_b["content_type_mix"] == initial_mix

    # Intentar descartar una sugerencia ya descartada
    telegram_posts.clear()
    cb_dis = _make_callback_query(CHAT_SHARED, "sug:dis:311")
    await service.handle_callback_query(cb_dis)

    texts2 = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Ya está resuelto en la app" in t for t in texts2)
    assert dec_dismissed["status"] == "dismissed"


@pytest.mark.asyncio
async def test_revert_auto_tuning_when_config_changed_returns_already_resolved(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Ya resuelto» (AD-20)
    Revertir un ajuste cuya configuración cambió después en la app
    (el valor actual de la cuenta no coincide con lo sugerido por Hermes)
    → «Ya está resuelto en la app» sin pisar la configuración del usuario.
    """
    account_b = fake_db.store["instagram_accounts"][1]
    # El usuario modificó manualmente la mezcla a algo diferente después del auto-tuning
    account_b["content_type_mix"] = {"post": 5, "reel": 0, "carousel": 0, "story": 0}

    dec_rev = {
        "id": 312,
        "account_id": ACCOUNT_B_ID,
        "decision_type": "suggest_mix_change",
        "status": "auto_applied",
        "previous_value": {"content_type_mix": {"post": 1, "reel": 1, "carousel": 0, "story": 0}},
        "tool_args": {
            "suggested_content_type_mix": {"post": 3, "reel": 2, "carousel": 1, "story": 0}
        },
    }
    fake_db.store["agent_decisions"].append(dec_rev)

    service = TelegramService()
    cb_rev = _make_callback_query(CHAT_SHARED, "sug:rev:312")
    await service.handle_callback_query(cb_rev)

    texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Ya está resuelto en la app" in t for t in texts)
    # La configuración del usuario se mantiene intacta
    assert account_b["content_type_mix"] == {"post": 5, "reel": 0, "carousel": 0, "story": 0}
    # La decisión no se marca como revertida/overridden
    assert dec_rev["status"] == "auto_applied"


@pytest.mark.asyncio
async def test_revert_auto_tuning_when_already_overridden_returns_already_resolved(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Ya resuelto» (AD-20)
    Revertir un ajuste que ya fue revertido (status != auto_applied)
    → «Ya está resuelto en la app».
    """
    dec_rev = {
        "id": 313,
        "account_id": ACCOUNT_B_ID,
        "decision_type": "suggest_mix_change",
        "status": "overridden",
        "previous_value": {"content_type_mix": {"post": 1, "reel": 1}},
        "tool_args": {"suggested_content_type_mix": {"post": 3, "reel": 2}},
    }
    fake_db.store["agent_decisions"].append(dec_rev)

    service = TelegramService()
    cb_rev = _make_callback_query(CHAT_SHARED, "sug:rev:313")
    await service.handle_callback_query(cb_rev)

    texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
    assert any("Ya está resuelto en la app" in t for t in texts)


# ==============================================================================
# 6. MANEJO DE WORKSHOPINVALID: MENSAJE LEGIBLE, SIN EXCEPCIÓN
# ==============================================================================


@pytest.mark.asyncio
async def test_approve_recommendation_raising_workshop_invalid_returns_readable_message(
    fake_db: WorkshopFakeSupabase, telegram_posts: List[Dict[str, Any]]
) -> None:
    """
    Spec: «Revisar en el chat» / AD-20
    Aprobar una recomendación que lanza WorkshopInvalid (p. ej. estrategia sin patch aplicable)
    responde con un mensaje legible en Telegram, sin propagar una excepción no capturada.
    """
    rec_invalid = {
        "id": 250,
        "account_id": ACCOUNT_B_ID,
        "insight_type": "algorithm_directive",
        "insight_key": "rec-invalid",
        "title": "Ajuste sin patch",
        "status": "pending",
        # action de tipo strategy sin patch válido lanza WorkshopInvalid en approve()
        "action": {"type": "strategy"},
    }
    fake_db.store["account_performance_insights"].append(rec_invalid)

    service = TelegramService()
    cb = _make_callback_query(CHAT_SHARED, "rec:appr:250")

    # No debe propagar WorkshopInvalid ni ninguna excepción
    try:
        await service.handle_callback_query(cb)
    except WorkshopInvalid:
        pytest.fail("WorkshopInvalid fue propagada en lugar de capturarse y responder legiblemente")

    texts = [c.get("json", {}).get("text", "") for c in telegram_posts]
    # Debe haber enviado un mensaje legible explicando la incidencia
    assert any(
        "Esta recomendación no trae un cambio de estrategia aplicable" in t
        or "No se pudo aplicar" in t
        for t in texts
    )
