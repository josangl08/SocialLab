# ABOUTME: Tests con adversarial-tests para crop_manual con fotos HEIC (services/telegram_service.py).
# Verifica conversión de original HEIC a .jpg, envío como sendDocument con force_reply, tags y manejo de fallos.

import io
import json
import os
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from PIL import Image

from services.telegram_service import TelegramService
from models.schemas import TelegramCallbackQuery

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "mock-bot-token")


def _heic_image_bytes(size=(3000, 4000), color=(120, 180, 240)) -> bytes:
    """Genera bytes de una imagen en formato HEIF/HEIC."""
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="HEIF")
    return buf.getvalue()


@pytest.fixture
def mock_supabase():
    with patch("services.telegram_service.get_supabase_admin_client") as mock_get:
        admin_client = MagicMock()
        mock_get.return_value = admin_client
        yield admin_client


# ---------------------------------------------------------------------------
# 1. crop_manual con HEIC vertical: envía original convertido a .jpg con force_reply
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_manual_heic_vertical_converted_to_jpg_with_force_reply(mock_supabase):
    """
    Spec: Scenario: Recortar a mano
    - WHEN el usuario pulsa "Recortaré yo" (crop_manual) sobre un slot con foto HEIC de iPhone
    - THEN recibe la foto original convertida a .jpg visible en Telegram con force_reply
    - AND el caption contiene el tag #slot_swap_<proposal>_<i> y la sugerencia de proporción 4:5
    - AND el archivo enviado es un JPEG válido (no HEIC ni MPO)
    """
    service = TelegramService()
    proposal_id = "prop-heic-001"
    slots = [{"day": "Lunes", "post_id": 53577, "image_id": "drive-heic-123", "post_type": "post"}]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    original_heic = _heic_image_bytes((3000, 4000))
    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_slot_drive_original", new=AsyncMock(return_value=original_heic)):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_manual",
            chat_id="chat-123",
            message_id=777,
        )

    # Debe llamar a sendDocument (no a sendPhoto ni sendMessage)
    doc_calls = [c for c in mock_client.post.call_args_list if "sendDocument" in c.args[0]]
    assert len(doc_calls) == 1

    # Comprobar nombre del archivo y tipo MIME en multipart files
    files = doc_calls[0].kwargs["files"]
    filename, file_bytes, mime_type = files["document"]
    assert filename == "original_Lunes.jpg"
    assert mime_type == "image/jpeg"

    # Invariante crítico: los bytes deben ser un JPEG real y reproducible por Telegram
    with Image.open(io.BytesIO(file_bytes)) as img:
        assert img.format == "JPEG"
        assert img.size == (3000, 4000)

    # Caption debe contener el tag de swap y la sugerencia de recorte 4:5
    caption = doc_calls[0].kwargs["data"]["caption"]
    assert f"#slot_swap_{proposal_id}_0" in caption
    assert "4:5" in caption
    assert "3000x3750" in caption

    # Reply markup debe obligar a responder al mensaje (force_reply)
    raw_markup = doc_calls[0].kwargs["data"]["reply_markup"]
    markup = json.loads(raw_markup) if isinstance(raw_markup, str) else raw_markup
    assert markup.get("force_reply") is True
    assert markup.get("selective") is True


# ---------------------------------------------------------------------------
# 2. crop_manual con HEIC panorámico: sugiere 1.91:1 y envía .jpg
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_manual_heic_panoramic_converted_to_jpg_with_target_ratio(mock_supabase):
    """
    Foto panorámica HEIC (> 1.91:1): envía archivo .jpg y caption con proporción 1.91:1.
    """
    service = TelegramService()
    proposal_id = "prop-heic-002"
    slots = [{"day": "Martes", "post_id": 53578, "image_id": "drive-heic-456", "post_type": "post"}]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    original_heic = _heic_image_bytes((4000, 1000))  # 4:1 panorámica
    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_slot_drive_original", new=AsyncMock(return_value=original_heic)):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_manual",
            chat_id="chat-123",
            message_id=888,
        )

    doc_calls = [c for c in mock_client.post.call_args_list if "sendDocument" in c.args[0]]
    assert len(doc_calls) == 1

    filename, file_bytes, mime_type = doc_calls[0].kwargs["files"]["document"]
    assert filename == "original_Martes.jpg"
    assert mime_type == "image/jpeg"

    with Image.open(io.BytesIO(file_bytes)) as img:
        assert img.format == "JPEG"
        assert img.size == (4000, 1000)

    caption = doc_calls[0].kwargs["data"]["caption"]
    assert "1.91:1" in caption
    assert "1910x1000" in caption


# ---------------------------------------------------------------------------
# 3. crop_manual con HEIC dentro del límite de 20 MB de Telegram
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_manual_heic_respects_document_max_bytes_limit(mock_supabase):
    """
    La Bot API de Telegram solo permite enviar documentos de hasta 20 MB.
    La conversión de HEIC a JPEG garantiza que el tamaño del archivo no exceda dicho límite.
    """
    service = TelegramService()
    proposal_id = "prop-heic-003"
    slots = [
        {"day": "Miércoles", "post_id": 53579, "image_id": "drive-heic-789", "post_type": "post"}
    ]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    original_heic = _heic_image_bytes((3000, 4000))
    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_slot_drive_original", new=AsyncMock(return_value=original_heic)):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_manual",
            chat_id="chat-123",
            message_id=999,
        )

    doc_calls = [c for c in mock_client.post.call_args_list if "sendDocument" in c.args[0]]
    assert len(doc_calls) == 1

    _, file_bytes, _ = doc_calls[0].kwargs["files"]["document"]
    assert len(file_bytes) <= 20 * 1024 * 1024


# ---------------------------------------------------------------------------
# 4. Fallback si Telegram rechaza sendDocument: envía sendMessage con force_reply
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_manual_fallback_when_send_document_rejected(mock_supabase):
    """
    Si Telegram rechaza sendDocument (ej. HTTP 400 o límite de red), el bot hace fallback
    a sendMessage para no dejar al usuario colgado, manteniendo el tag #slot_swap y force_reply.
    """
    service = TelegramService()
    proposal_id = "prop-heic-004"
    slots = [{"day": "Jueves", "post_id": 53580, "image_id": "drive-heic-999", "post_type": "post"}]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    original_heic = _heic_image_bytes((3000, 4000))
    mock_client = AsyncMock()
    # sendDocument devuelve 400, sendMessage devuelve 200
    mock_client.post.side_effect = [
        MagicMock(status_code=400, text="Bad Request: file too large"),
        MagicMock(status_code=200, json=MagicMock(return_value={"result": {}})),
    ]

    with patch.object(service, "_slot_drive_original", new=AsyncMock(return_value=original_heic)):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_manual",
            chat_id="chat-123",
            message_id=111,
        )

    # Llamó a sendDocument primero, falló y luego llamó a sendMessage
    assert mock_client.post.call_count == 2
    assert "sendDocument" in mock_client.post.call_args_list[0].args[0]
    assert "sendMessage" in mock_client.post.call_args_list[1].args[0]

    msg_payload = mock_client.post.call_args_list[1].kwargs["json"]
    assert f"#slot_swap_{proposal_id}_0" in msg_payload["text"]
    assert msg_payload["reply_markup"]["force_reply"] is True


# ---------------------------------------------------------------------------
# 5. Aislamiento por usuario: chat_id no autorizado es rechazado antes de procesar
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_manual_heic_rejected_for_unauthorized_user():
    """
    Aislamiento por usuario: un usuario no autorizado no puede pedir crop_manual
    sobre una propuesta ajena.
    """
    service = TelegramService()
    cb_data = {
        "id": "cb-attacker-1",
        "from": {"id": 99999, "is_bot": False, "first_name": "Attacker"},
        "data": "slot:prop-heic-005:0:crop_manual",
        "message": {
            "message_id": 555,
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

    # Nunca debe llamar al handler de slots ni enviar ningún sendDocument
    mock_slot_handler.assert_not_called()
    doc_calls = [c for c in mock_client.post.call_args_list if "sendDocument" in c.args[0]]
    assert len(doc_calls) == 0
