# ABOUTME: Tests con adversarial-tests para crop_ok cuando el original de Drive ya no existe (borrado o archivado).
# Cubre fallos de descarga de Drive, mensajes claros de error al usuario, invariancia de slots y posts, e idempotencia.

import json
import os
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from services.telegram_service import TelegramService
from models.schemas import TelegramCallbackQuery

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "mock-bot-token")


@pytest.fixture
def mock_supabase():
    with patch("services.telegram_service.get_supabase_admin_client") as mock_get:
        admin_client = MagicMock()
        mock_get.return_value = admin_client
        yield admin_client


# ---------------------------------------------------------------------------
# 1. crop_ok con original de Drive borrado / no encontrado (_download devuelve None)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_ok_missing_drive_file_shows_clear_error_and_leaves_slot_intact(mock_supabase):
    """
    Spec: Scenario: crop_ok con el original de Drive ya archivado o borrado entre la propuesta y el toque
    - WHEN el usuario pulsa "Usar este recorte" pero el archivo original en Drive fue borrado o archivado (download devuelve None)
    - THEN el bot responde con un mensaje claro de error
    - AND el slot en la propuesta permanece intacto con su image_id original
    - AND posts no se actualiza ni se sube nada a Storage
    """
    service = TelegramService()
    proposal_id = "prop-missing-001"
    original_file_id = "drive-missing-404"
    slots = [{"day": "Lunes", "post_id": 53577, "image_id": original_file_id, "post_type": "post"}]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    # Supabase devuelve la propuesta y los datos de la cuenta
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    # _download_drive_image devuelve None (archivo no encontrado en Drive)
    with patch.object(service, "_download_drive_image", new=AsyncMock(return_value=None)):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_ok:50",
            chat_id="chat-123",
            message_id=777,
        )

    # 1. No se sube nada a Storage
    mock_supabase.storage.from_.return_value.upload.assert_not_called()

    # 2. No se actualiza la tabla posts
    mock_supabase.table.return_value.update.assert_not_called()

    # 3. El slot en memoria permanece intacto
    assert slots[0]["image_id"] == original_file_id
    assert "media_url" not in slots[0]
    assert "source_drive_id" not in slots[0]

    # 4. Mensaje claro de error enviado a Telegram
    msg_calls = [c for c in mock_client.post.call_args_list if "sendMessage" in c.args[0]]
    assert len(msg_calls) == 1
    error_text = msg_calls[0].kwargs["json"]["text"]
    assert "❌" in error_text
    assert "Drive" in error_text


# ---------------------------------------------------------------------------
# 2. crop_ok cuando el conector de Drive lanza FileNotFoundError o RuntimeError
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_ok_drive_raises_exception_shows_clear_error_and_preserves_slot(mock_supabase):
    """
    Si la API de Google Drive lanza un error (404 File Not Found, 403 o timeout de red):
    - Se captura de forma segura sin propagar 500
    - Se envía un mensaje claro de error indicando comprobar la conexión de Drive
    - El post y el slot quedan inalterados
    """
    service = TelegramService()
    proposal_id = "prop-missing-002"
    original_file_id = "drive-error-500"
    slots = [{"day": "Martes", "post_id": 53578, "image_id": original_file_id, "post_type": "post"}]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(
        service,
        "_download_drive_image",
        new=AsyncMock(side_effect=FileNotFoundError("File not found on Drive")),
    ):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_ok:50",
            chat_id="chat-123",
            message_id=888,
        )

    # Invariantes de seguridad
    mock_supabase.storage.from_.return_value.upload.assert_not_called()
    mock_supabase.table.return_value.update.assert_not_called()
    assert slots[0]["image_id"] == original_file_id
    assert "media_url" not in slots[0]

    # Mensaje de error al usuario
    msg_calls = [c for c in mock_client.post.call_args_list if "sendMessage" in c.args[0]]
    assert len(msg_calls) == 1
    assert "❌ No se pudo leer la foto de Drive" in msg_calls[0].kwargs["json"]["text"]


# ---------------------------------------------------------------------------
# 3. crop_ok en slot sin foto de Drive (image_id ausente o None)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_ok_slot_without_drive_image_id_reports_error(mock_supabase):
    """
    Si el slot no tiene image_id (o es None) y tampoco tiene media_url:
    - _slot_drive_original detecta que no hay foto de Drive y falla limpiamente
    - Se avisa al usuario sin corromper el slot
    """
    service = TelegramService()
    proposal_id = "prop-missing-003"
    slots = [{"day": "Miércoles", "post_id": 53579, "image_id": None, "post_type": "post"}]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_download_drive_image", new=AsyncMock()) as mock_download:
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_ok:50",
            chat_id="chat-123",
            message_id=999,
        )

    # Drive ni siquiera se intenta descargar
    mock_download.assert_not_called()
    mock_supabase.storage.from_.return_value.upload.assert_not_called()
    mock_supabase.table.return_value.update.assert_not_called()

    msg_calls = [c for c in mock_client.post.call_args_list if "sendMessage" in c.args[0]]
    assert len(msg_calls) == 1
    assert "❌ No se pudo leer la foto de Drive" in msg_calls[0].kwargs["json"]["text"]


# ---------------------------------------------------------------------------
# 4. Idempotencia: slot ya recortado (image_id=None, media_url presente) no consulta Drive
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_ok_already_applied_does_not_call_drive(mock_supabase):
    """
    Si el recorte ya fue aplicado (o la foto fue sustituida), image_id ya es None
    y media_url ya existe:
    - No intenta descargar nada de Drive (ni falla si el original ya no está)
    - Responde que ya está aplicado
    - No realiza escrituras redundantes
    """
    service = TelegramService()
    proposal_id = "prop-missing-004"
    slots = [
        {
            "day": "Jueves",
            "post_id": 53580,
            "image_id": None,
            "source_drive_id": "orig-already-archived",
            "media_url": "https://storage.test/telegram/prop_3.jpg",
            "post_type": "post",
        }
    ]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_download_drive_image", new=AsyncMock()) as mock_download:
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_ok:50",
            chat_id="chat-123",
            message_id=111,
        )

    # No debe tocar Drive ni Storage ni actualizar la BD
    mock_download.assert_not_called()
    mock_supabase.storage.from_.return_value.upload.assert_not_called()
    mock_supabase.table.return_value.update.assert_not_called()

    # Mensaje de idempotencia
    msg_calls = [c for c in mock_client.post.call_args_list if "sendMessage" in c.args[0]]
    assert len(msg_calls) == 1
    assert "ya aplicado" in msg_calls[0].kwargs["json"]["text"]


# ---------------------------------------------------------------------------
# 5. Aislamiento por usuario con archivo ausente
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_ok_missing_file_rejected_for_unauthorized_user():
    """
    Aislamiento por usuario: un usuario no autorizado que pulse crop_ok en un slot
    cuyo archivo ya no existe es bloqueado de inmediato por _verify_proposal_owner.
    """
    service = TelegramService()
    cb_data = {
        "id": "cb-attacker-missing",
        "from": {"id": 99999, "is_bot": False, "first_name": "Attacker"},
        "data": "slot:prop-missing-005:0:crop_ok:50",
        "message": {
            "message_id": 333,
            "chat": {"id": 99999, "type": "private"},
            "date": 1600000000,
            "text": "Card",
        },
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    mock_client = AsyncMock()
    with (
        patch("httpx.AsyncClient", return_value=mock_client),
        patch.object(service, "_verify_proposal_owner", new=AsyncMock(return_value=False)),
        patch.object(service, "_handle_slot_callback", new=AsyncMock()) as mock_slot_handler,
    ):
        await service.handle_callback_query(callback_query)

    mock_slot_handler.assert_not_called()
