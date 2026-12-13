"""Tests del marcador de fallo para hermes-telegram-fabrica.

Especificación y diseño:
- design.md: marcador del aviso `failed:<paso>:<updated_at>`
- tasks.md:
  - reintentar una sesión fallida y volver a fallar en el mismo paso envía un segundo aviso
  - releer la misma sesión fallida no reenvía
  - añadir a tests.lock
"""

import copy
from unittest.mock import MagicMock, patch

import pytest

from models.schemas import User
from services.hermes.workshops.base_workshop import BaseWorkshop, WorkshopStepError
from services.hermes.workshops import workshop_service as ws
from services.telegram_review import notify_session, notify_review
from tests.test_workshops import WorkshopFakeSupabase, _init_db

USER = User(id="user-failure-marker-1", email="user@test.com")


@pytest.fixture
def workshop_db() -> WorkshopFakeSupabase:
    fake = _init_db(1)
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": "user-failure-marker-1",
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
# 1. Reintentar una sesión fallida y volver a fallar en el mismo paso envía
#    un segundo aviso (marcador con updated_at actualizado).
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reintentar_sesion_fallida_y_volver_a_fallar_en_mismo_paso_envia_segundo_aviso(
    workshop_db,
):
    """
    WHEN una sesión falla en un subpaso, se avisa a Telegram con el marcador failed:<paso>:<t1>.
    AND el usuario reintenta el subpaso (request_substep_run + execute_substep) y vuelve a fallar
    THEN se emite un SEGUNDO aviso a Telegram (marcador nuevo failed:<paso>:<t2>).
    """
    sent_messages = []

    async def mock_post(method: str, payload: dict):
        if method == "sendMessage":
            sent_messages.append(payload)
        return MagicMock(status_code=200)

    session = ws.create_session(1, "rapid_reaction", {"topic": "Noticia de prueba"}, "manual")
    session_id = str(session["id"])

    # Fallo en el paso
    fail_count = 0

    async def mock_failing_step(*args, **kwargs):
        nonlocal fail_count
        fail_count += 1
        raise WorkshopStepError(f"Error intento #{fail_count}")

    with (
        patch("services.telegram_review._post", side_effect=mock_post),
        patch.object(BaseWorkshop, "run_substep", side_effect=mock_failing_step),
    ):
        # 1. Primer intento que falla
        await ws.run_line(session_id)

        failed_1 = ws.get_session(session_id)
        assert failed_1["status"] == "failed"
        assert len(sent_messages) == 1, "Debe enviar exactamente 1 aviso en el primer fallo"
        assert "Error intento #1" in sent_messages[0]["text"]

        substeps = ws._load_substeps(session_id)
        failed_substep = next(s for s in substeps if s["status"] == "error")
        failed_key = failed_substep["step_key"]

        marker_1 = (failed_1.get("metadata") or {}).get("telegram_notified")
        assert marker_1 is not None
        assert marker_1 == f"failed:{failed_key}:{failed_1['updated_at']}"

        # 2. Reintento del subpaso que falló

        ws.request_substep_run(session_id, failed_key)
        await ws.execute_substep(session_id, failed_key)

        failed_2 = ws.get_session(session_id)
        assert failed_2["status"] == "failed"
        assert len(sent_messages) == 2, (
            f"El reintento fallido debe enviar un segundo aviso a Telegram. "
            f"Enviados: {len(sent_messages)}"
        )
        assert "Error intento #2" in sent_messages[1]["text"]

        marker_2 = (failed_2.get("metadata") or {}).get("telegram_notified")
        assert marker_2 is not None
        assert marker_2.startswith(f"failed:{failed_key}:")
        assert marker_2 != marker_1, "El marcador debe actualizarse con el nuevo timestamp de fallo"


# ---------------------------------------------------------------------------
# 2. Releer la misma sesión fallida no reenvía aviso (idempotencia por marcador)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_releer_misma_sesion_fallida_no_reenvia(workshop_db):
    """
    WHEN una sesión ya falló y se envió el aviso a Telegram
    AND un proceso en segundo plano o reintento de sincronización relee la misma
        sesión fallida de la base de datos y llama a notify_session
    THEN NO se envía un aviso duplicado (se descarta por coincidencia de marcador).
    """
    sent_messages = []

    async def mock_post(method: str, payload: dict):
        if method == "sendMessage":
            sent_messages.append(payload)
        return MagicMock(status_code=200)

    session = ws.create_session(1, "rapid_reaction", {"topic": "Noticia releer"}, "manual")
    session_id = str(session["id"])

    async def mock_failing_step(*args, **kwargs):
        raise WorkshopStepError("Fallo permanente de conexión")

    with (
        patch("services.telegram_review._post", side_effect=mock_post),
        patch.object(BaseWorkshop, "run_substep", side_effect=mock_failing_step),
    ):
        # Falla la línea y envía el primer aviso
        await ws.run_line(session_id)

    assert len(sent_messages) == 1

    # Releer la misma sesión desde la base de datos
    reloaded_session = ws.get_session(session_id)
    assert reloaded_session["status"] == "failed"
    marker = (reloaded_session.get("metadata") or {}).get("telegram_notified")
    assert marker and marker.startswith("failed:")

    # Reintentar notificar la sesión releída
    with patch("services.telegram_review._post", side_effect=mock_post):
        await notify_session(reloaded_session, "failed")

    assert len(sent_messages) == 1, (
        "Releer la misma sesión fallida no debe enviar avisos adicionales"
    )


# ---------------------------------------------------------------------------
# 3. Notificación directa de fallo con mismo paso pero updated_at diferente
#    envía segundo aviso; con mismo updated_at se suprime.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_session_directo_mismo_paso_updated_at_distinto_envia_segundo_aviso(
    workshop_db,
):
    """
    WHEN notify_session se llama para una sesión con metadata.failure en step_key='draft' en t1
    THEN envía aviso 1.
    WHEN la sesión se actualiza con un nuevo fallo en el mismo step_key pero updated_at=t2
    THEN envía aviso 2.
    WHEN se llama de nuevo con updated_at=t2 sin cambios
    THEN no envía aviso 3.
    """
    sent_messages = []

    async def mock_post(method: str, payload: dict):
        if method == "sendMessage":
            sent_messages.append(payload)
        return MagicMock(status_code=200)

    session_id = "session-marker-test-direct"
    session_row = {
        "id": session_id,
        "account_id": 1,
        "workshop_type": "rapid_reaction",
        "status": "failed",
        "updated_at": "2026-11-15T10:00:00Z",
        "metadata": {
            "failure": {"step_key": "draft", "message": "Fallo en t1"},
        },
    }
    workshop_db.store["workshop_sessions"].append(copy.deepcopy(session_row))

    with patch("services.telegram_review._post", side_effect=mock_post):
        # 1. Primera notificación en t1
        await notify_session(copy.deepcopy(session_row), "failed")
        assert len(sent_messages) == 1
        assert "Fallo en t1" in sent_messages[0]["text"]

        # 2. Releer la misma sesión en t1 -> no envía
        row_in_db = next(s for s in workshop_db.store["workshop_sessions"] if s["id"] == session_id)
        assert row_in_db["metadata"]["telegram_notified"] == "failed:draft:2026-11-15T10:00:00Z"
        await notify_session(row_in_db, "failed")
        assert len(sent_messages) == 1

        # 3. La sesión sufre un segundo fallo en el mismo paso pero en t2
        session_row_t2 = copy.deepcopy(row_in_db)
        session_row_t2["updated_at"] = "2026-11-15T10:05:00Z"
        session_row_t2["metadata"]["failure"] = {"step_key": "draft", "message": "Fallo en t2"}
        # Actualizamos la BD
        row_in_db.update(session_row_t2)

        await notify_session(copy.deepcopy(session_row_t2), "failed")
        assert len(sent_messages) == 2, "Debe enviar segundo aviso al cambiar updated_at"
        assert "Fallo en t2" in sent_messages[1]["text"]

        # 4. Releer la sesión en t2 -> no envía aviso 3
        row_in_db_after = next(
            s for s in workshop_db.store["workshop_sessions"] if s["id"] == session_id
        )
        assert (
            row_in_db_after["metadata"]["telegram_notified"] == "failed:draft:2026-11-15T10:05:00Z"
        )
        await notify_session(row_in_db_after, "failed")
        assert len(sent_messages) == 2


# ---------------------------------------------------------------------------
# 4. Si el envío a Telegram falla, no persiste el marcador y permite reintento
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_si_envio_telegram_falla_no_persiste_marcador_y_permite_reintento(workshop_db):
    """
    WHEN Telegram responde con error en el envío del aviso de fallo
    THEN notify_review devuelve False y NO guarda telegram_notified en metadata,
         permitiendo que la siguiente llamada intente el envío nuevamente.
    """
    session_id = "session-marker-error-net"
    session_row = {
        "id": session_id,
        "account_id": 1,
        "workshop_type": "rapid_reaction",
        "status": "failed",
        "updated_at": "2026-11-15T10:00:00Z",
        "metadata": {
            "failure": {"step_key": "story", "message": "Fallo temporal de API"},
        },
    }
    workshop_db.store["workshop_sessions"].append(copy.deepcopy(session_row))

    call_count = 0

    async def mock_post_fail_first(method: str, payload: dict):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return MagicMock(status_code=500)
        return MagicMock(status_code=200)

    with patch("services.telegram_review._post", side_effect=mock_post_fail_first):
        # Primer intento falla por red
        await notify_session(copy.deepcopy(session_row), "failed")

        row_after_fail = next(
            s for s in workshop_db.store["workshop_sessions"] if s["id"] == session_id
        )
        assert (row_after_fail.get("metadata") or {}).get("telegram_notified") is None, (
            "Si el envío falló, no se debe haber guardado el marcador telegram_notified"
        )

        # Segundo intento tiene éxito
        await notify_session(copy.deepcopy(session_row), "failed")

        row_after_success = next(
            s for s in workshop_db.store["workshop_sessions"] if s["id"] == session_id
        )
        assert (row_after_success.get("metadata") or {}).get(
            "telegram_notified"
        ) == "failed:story:2026-11-15T10:00:00Z"
