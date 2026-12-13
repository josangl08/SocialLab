"""Tests adversariales desde specs/telegram-factory-routing/spec.md para avisos de fallo de fábrica.

Spec (telegram-factory-routing):
- Requirement: Nivel de supervisión por fábrica
  - Scenario: Silenciar con aviso de fallo:
    WHEN una fábrica está silenciada "solo si falla" (review_mode='none' + notify_failures=True) y falla
    THEN llega un aviso del fallo con el error
    AND en el resto de casos (sin notify_failures), nada
  - En review o notify, el fallo también envía aviso.
  - El mismo fallo notificado dos veces no se duplica (idempotencia por marker).
"""

import copy
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.schemas import User
from services.hermes.workshops.base_workshop import BaseWorkshop, WorkshopStepError
from services.hermes.workshops import workshop_service as ws
from services.telegram_review import notify_session
from tests.test_workshops import WorkshopFakeSupabase, _init_db

USER = User(id="user-failure-1", email="user@test.com")


@pytest.fixture
def workshop_db() -> WorkshopFakeSupabase:
    fake = _init_db(1)
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": "user-failure-1",
            "telegram_chat_id": "chat-main-12345",
            "telegram_settings": {
                "review_mode": {
                    "rapid_reaction": "none",
                    "editorial": "review",
                    "editorial_planner": "review",
                    "radar_intelligence": "notify",
                },
                "notify_failures": {
                    "rapid_reaction": True,
                },
                "destinations": {
                    "rapid_reaction": {"chat_id": "chat-rr-999", "thread_id": None, "label": "RR"},
                    "editorial": {"chat_id": "chat-ed-888", "thread_id": None, "label": "Ed"},
                },
            },
        }
    )
    with (
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake),
        patch.object(ws, "get_supabase_admin_client", return_value=fake),
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=fake),
    ):
        yield fake


# ---------------------------------------------------------------------------
# 1. Sesión que pasa a failed en fábrica en 'none' con notify_failures=True
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sesion_failed_en_fabrica_none_con_notify_failures_envia_aviso_con_error(workshop_db):
    """
    WHEN una sesión de una fábrica con review_mode='none' y notify_failures=True pasa a 'failed'
    THEN se emite un aviso a Telegram con el mensaje del error y enlace a la sesión.
    """
    sent_messages = []

    async def mock_post(method: str, payload: dict):
        if method == "sendMessage":
            sent_messages.append(payload)
        return MagicMock(status_code=200)

    session = ws.create_session(1, "rapid_reaction", {"topic": "Noticia de última hora"}, "manual")
    session_id = str(session["id"])

    async def mock_failing_step(*args, **kwargs):
        raise WorkshopStepError("cuota de API agotada")

    with (
        patch("services.telegram_review._post", side_effect=mock_post),
        patch.object(BaseWorkshop, "run_substep", side_effect=mock_failing_step),
    ):
        await ws.run_line(session_id)

    # La sesión debe haber quedado en 'failed'
    failed_session = next(
        s for s in workshop_db.store["workshop_sessions"] if str(s["id"]) == session_id
    )
    assert failed_session["status"] == "failed"

    # Se debe haber enviado aviso a Telegram con el error
    assert len(sent_messages) == 1, (
        f"Se esperaba 1 aviso a Telegram pero se enviaron: {len(sent_messages)}"
    )
    msg = sent_messages[0]
    assert msg["chat_id"] == "chat-rr-999"
    assert "ha fallado" in msg["text"]
    assert "cuota de API agotada" in msg["text"]


# ---------------------------------------------------------------------------
# 2. Sesión que pasa a failed en fábrica en 'none' sin notify_failures -> nada
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sesion_failed_en_fabrica_none_sin_notify_failures_no_envia_nada(workshop_db):
    """
    WHEN una fábrica está en review_mode='none' y notify_failures=False (o ausente) y la sesión falla
    THEN NO se envía ningún mensaje a Telegram.
    """
    # Desactivar notify_failures para rapid_reaction
    account = workshop_db.store["instagram_accounts"][0]
    account["telegram_settings"]["notify_failures"]["rapid_reaction"] = False

    sent_messages = []

    async def mock_post(method: str, payload: dict):
        sent_messages.append(payload)
        return MagicMock(status_code=200)

    session = ws.create_session(1, "rapid_reaction", {"topic": "Noticia silenciosa"}, "manual")
    session_id = str(session["id"])

    async def mock_failing_step(*args, **kwargs):
        raise WorkshopStepError("Error en fábrica silenciosa")

    with (
        patch("services.telegram_review._post", side_effect=mock_post),
        patch.object(BaseWorkshop, "run_substep", side_effect=mock_failing_step),
    ):
        await ws.run_line(session_id)

    failed_session = next(
        s for s in workshop_db.store["workshop_sessions"] if str(s["id"]) == session_id
    )
    assert failed_session["status"] == "failed"
    assert len(sent_messages) == 0, f"No debía enviar avisos, pero envió: {sent_messages}"


# ---------------------------------------------------------------------------
# 3. Sesión que pasa a failed en fábrica en 'review' o 'notify' -> aviso
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sesion_failed_en_fabrica_review_o_notify_envia_aviso_con_error(workshop_db):
    """
    WHEN una fábrica en review_mode='review' o 'notify' (ej. editorial_planner) falla
    THEN siempre envía aviso del fallo con el mensaje de error.
    """
    sent_messages = []

    async def mock_post(method: str, payload: dict):
        if method == "sendMessage":
            sent_messages.append(payload)
        return MagicMock(status_code=200)

    session = ws.create_session(1, "editorial_planner", {"topic": "Plan editorial roto"}, "manual")
    session_id = str(session["id"])

    async def mock_failing_step(*args, **kwargs):
        raise WorkshopStepError("Error en paso de redacción editorial")

    with (
        patch("services.telegram_review._post", side_effect=mock_post),
        patch.object(BaseWorkshop, "run_substep", side_effect=mock_failing_step),
    ):
        await ws.run_line(session_id)

    failed_session = next(
        s for s in workshop_db.store["workshop_sessions"] if str(s["id"]) == session_id
    )
    assert failed_session["status"] == "failed"

    assert len(sent_messages) == 1, (
        f"Se esperaba 1 aviso a Telegram pero se enviaron: {len(sent_messages)}"
    )
    assert "ha fallado" in sent_messages[0]["text"]
    assert "Error en paso de redacción editorial" in sent_messages[0]["text"]


# ---------------------------------------------------------------------------
# 4. El mismo fallo notificado dos veces no se duplica
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mismo_fallo_notificado_dos_veces_no_se_duplica(workshop_db):
    """
    WHEN se llama a notify_session para una sesión en 'failed' dos veces consecutivas
    THEN solo se envía un mensaje a Telegram (el marcador telegram_notified evita duplicados).
    """
    sent_messages = []

    async def mock_post(method: str, payload: dict):
        if method == "sendMessage":
            sent_messages.append(payload)
        return MagicMock(status_code=200)

    session_data = {
        "id": "session-fail-dup-1",
        "account_id": 1,
        "workshop_type": "rapid_reaction",
        "status": "failed",
        "metadata": {
            "failure": {"message": "Fallo duplicado test"},
        },
    }
    workshop_db.store["workshop_sessions"].append(copy.deepcopy(session_data))

    with patch("services.telegram_review._post", side_effect=mock_post):
        # Primera notificación
        await notify_session(session_data, "failed")
        # Segunda notificación con los mismos datos
        fresh = next(
            s for s in workshop_db.store["workshop_sessions"] if s["id"] == "session-fail-dup-1"
        )
        await notify_session(fresh, "failed")

    assert len(sent_messages) == 1, (
        f"Se esperaba exactamente 1 aviso, pero se enviaron: {len(sent_messages)}"
    )
    assert "ha fallado" in sent_messages[0]["text"]
    assert "Fallo duplicado test" in sent_messages[0]["text"]
