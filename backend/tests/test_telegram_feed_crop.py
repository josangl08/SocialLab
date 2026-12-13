# ABOUTME: Tests con adversarial-tests para el flujo de recorte en Telegram (services/telegram_service.py).
# Cubre envío de sendPhoto con botones, crop_ok, idempotencia, crop_view, crop_manual y aislamiento/fallos.

import io
import json
import os
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from PIL import Image

from services.telegram_service import TelegramService
from models.schemas import TelegramCallbackQuery

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "mock-bot-token")


def _image_bytes(size=(3000, 4000), color=(100, 150, 200)) -> bytes:
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=95)
    return out.getvalue()


@pytest.fixture
def mock_supabase():
    with patch("services.telegram_service.get_supabase_admin_client") as mock_get:
        admin_client = MagicMock()
        mock_get.return_value = admin_client
        yield admin_client


# ---------------------------------------------------------------------------
# 1. _request_feed_crop: envía sendPhoto con 4 botones; no envía nada si ya cabe
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_request_feed_crop_sends_photo_with_4_buttons_for_vertical_image():
    """
    Spec: Scenario: Foto vertical que no cabe
    - WHEN la propuesta semanal incluye un post de feed con una foto 3:4 de Drive
    - THEN el usuario recibe la foto recortada a 4:5 conservando el ancho original
    - AND ve los botones "Usar este recorte", "Más arriba", "Más abajo" y "Recortaré yo"
    - Invariante: envía sendPhoto (NO sendDocument).
    """
    service = TelegramService()
    original = _image_bytes((3000, 4000))  # 3:4 vertical
    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    await service._request_feed_crop(
        client=mock_client,
        chat_id="chat-123",
        proposal_id="prop-abc",
        slot_index=0,
        day="Lunes",
        original=original,
    )

    # Debe llamar a sendPhoto, nunca a sendDocument
    calls = mock_client.post.call_args_list
    assert len(calls) == 1
    url = calls[0].args[0]
    assert "sendPhoto" in url
    assert "sendDocument" not in url

    # Validar foto enviada: debe ser un recorte 4:5
    photo_file = calls[0].kwargs["files"]["photo"][1]
    with Image.open(io.BytesIO(photo_file)) as img:
        assert img.format == "JPEG"
        assert img.size == (3000, 3750)

    # Validar botones en el reply_markup
    raw_markup = calls[0].kwargs["data"]["reply_markup"]
    markup = json.loads(raw_markup) if isinstance(raw_markup, str) else raw_markup
    keyboard = markup.get("inline_keyboard", [])
    all_buttons = [b for row in keyboard for b in row]

    assert len(all_buttons) == 4
    button_texts = [b["text"] for b in all_buttons]
    callbacks = [b["callback_data"] for b in all_buttons]

    assert any("Usar este recorte" in t or "Usar" in t for t in button_texts)
    assert any("arriba" in t.lower() for t in button_texts)
    assert any("abajo" in t.lower() for t in button_texts)
    assert any("Recortaré yo" in t for t in button_texts)

    # Validar estructura del callback_data
    assert any("crop_ok:" in c for c in callbacks)
    assert any("crop_view:" in c for c in callbacks)
    assert any("crop_manual" in c for c in callbacks)


@pytest.mark.asyncio
async def test_request_feed_crop_panoramic_buttons():
    """
    Foto panorámica que no cabe: los botones de encuadre deben ofrecer izquierda/derecha.
    """
    service = TelegramService()
    original = _image_bytes((4000, 1000))  # > 1.91
    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    await service._request_feed_crop(
        client=mock_client,
        chat_id="chat-123",
        proposal_id="prop-abc",
        slot_index=1,
        day="Martes",
        original=original,
    )

    calls = mock_client.post.call_args_list
    assert len(calls) == 1
    raw_markup = calls[0].kwargs["data"]["reply_markup"]
    markup = json.loads(raw_markup) if isinstance(raw_markup, str) else raw_markup
    all_buttons = [b for row in markup.get("inline_keyboard", []) for b in row]
    button_texts = [b["text"] for b in all_buttons]

    assert any("izquierda" in t.lower() for t in button_texts)
    assert any("derecha" in t.lower() for t in button_texts)


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(1080, 1080), (1080, 1350), (1910, 1000)])
async def test_request_feed_crop_does_nothing_when_photo_fits(size):
    """
    Spec: Scenario: Foto que ya cabe
    - WHEN la foto del slot ya está entre 4:5 y 1.91:1
    - THEN no se envía ninguna petición de recorte
    """
    service = TelegramService()
    original = _image_bytes(size)
    mock_client = AsyncMock()

    await service._request_feed_crop(
        client=mock_client,
        chat_id="chat-123",
        proposal_id="prop-abc",
        slot_index=0,
        day="Miércoles",
        original=original,
    )

    mock_client.post.assert_not_called()


# ---------------------------------------------------------------------------
# 2. crop_ok:<n>: aplica el recorte, sube a storage y actualiza post y slot
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slot_callback_crop_ok_uploads_cropped_jpeg_and_updates_post_and_slot(mock_supabase):
    """
    Spec: Scenario: Usar el recorte
    - WHEN el usuario pulsa "Usar este recorte"
    - THEN el post queda con la foto recortada (media_url) y drive_file_id=None
    - AND el slot en content_proposals queda con image_id=None y media_url
    - AND el bot confirma la actualización
    """
    service = TelegramService()
    proposal_id = "prop-uuid-1"
    post_id = 53577
    slots = [
        {"day": "Jueves", "post_id": post_id, "image_id": "drive-file-123", "post_type": "post"}
    ]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )
    mock_supabase.storage.from_.return_value.get_public_url.return_value = (
        "https://storage.test/telegram/prop-uuid-1_0.jpg"
    )

    original = _image_bytes((3000, 4000))
    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_download_drive_image", new=AsyncMock(return_value=original)):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_ok:50",
            chat_id="chat-123",
            message_id=999,
        )

    # 1. Verificación en Supabase Storage
    mock_supabase.storage.from_.assert_called_with("posts")
    storage_mock = mock_supabase.storage.from_.return_value
    storage_mock.upload.assert_called_once()
    upload_path, upload_data, upload_opts = storage_mock.upload.call_args.args
    assert upload_path == f"telegram/{proposal_id}_{post_id}.jpg"
    assert upload_opts.get("upsert") == "true" or upload_opts.get("upsert") is True
    # Datos subidos deben ser un JPEG 4:5
    with Image.open(io.BytesIO(upload_data)) as img:
        assert img.format == "JPEG"
        assert img.size == (3000, 3750)

    # 2. Verificación en la tabla posts
    mock_supabase.table.return_value.update.assert_any_call(
        {"media_url": "https://storage.test/telegram/prop-uuid-1_0.jpg", "drive_file_id": None}
    )

    # 3. Verificación en la tabla content_proposals
    assert slots[0]["image_id"] is None
    assert slots[0]["media_url"] == "https://storage.test/telegram/prop-uuid-1_0.jpg"

    # 4. Mensaje de confirmación enviado a Telegram
    assert any("sendMessage" in c.args[0] for c in mock_client.post.call_args_list)


# ---------------------------------------------------------------------------
# 3. Idempotencia: pulsar dos veces no duplica nada
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slot_callback_crop_ok_is_idempotent(mock_supabase):
    """
    Spec: Scenario: Pulsar dos veces
    - WHEN el usuario pulsa "Usar este recorte" más de una vez
    - THEN el resultado es el mismo que con una sola pulsación y no se duplica nada
    """
    service = TelegramService()
    proposal_id = "prop-uuid-1"
    # Slot que ya tiene el recorte aplicado (image_id es None y media_url ya asignada)
    slots = [
        {
            "day": "Viernes",
            "post_id": 53577,
            "image_id": None,
            "media_url": "https://storage.test/already.jpg",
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

    with patch.object(service, "_download_drive_image", new=AsyncMock()) as mock_dl:
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_ok:50",
            chat_id="chat-123",
            message_id=999,
        )
        mock_dl.assert_not_called()

    # Ni subida a storage ni actualización de BD deben haberse ejecutado
    mock_supabase.storage.from_.return_value.upload.assert_not_called()
    mock_supabase.table.return_value.update.assert_not_called()

    # Responde indicando que ya está aplicado
    msg_calls = [c for c in mock_client.post.call_args_list if "sendMessage" in c.args[0]]
    assert len(msg_calls) == 1
    assert (
        "ya aplicado" in msg_calls[0].kwargs["json"]["text"].lower()
        or "ya se aplicó" in msg_calls[0].kwargs["json"]["text"].lower()
    )


# ---------------------------------------------------------------------------
# 4. crop_view:<n>: actualiza la vista previa con editMessageMedia
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slot_callback_crop_view_edits_message_media_and_updates_crop_ok_anchor(
    mock_supabase,
):
    """
    Spec: Scenario: Mover el encuadre
    - WHEN el usuario pulsa "Más arriba" o "Más abajo" (crop_view:<anchor>)
    - THEN la vista previa del mismo mensaje cambia al nuevo encuadre (editMessageMedia)
    - AND "Usar este recorte" en los botones se actualiza con el encuadre visto
    """
    service = TelegramService()
    proposal_id = "prop-uuid-1"
    slots = [{"day": "Sábado", "post_id": 53577, "image_id": "drive-file-123", "post_type": "post"}]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    original = _image_bytes((3000, 4000))
    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_download_drive_image", new=AsyncMock(return_value=original)):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_view:25",
            chat_id="chat-123",
            message_id=888,
        )

    # Debe llamar a editMessageMedia sobre el mensaje 888
    calls = mock_client.post.call_args_list
    assert len(calls) == 1
    assert "editMessageMedia" in calls[0].args[0]

    # En los botones devueltos, el botón de "Usar" debe llevar crop_ok:25
    markup_raw = calls[0].kwargs.get("data", {}).get("reply_markup") or calls[0].kwargs.get(
        "json", {}
    ).get("reply_markup")
    markup = json.loads(markup_raw) if isinstance(markup_raw, str) else markup_raw
    all_buttons = [b for row in markup.get("inline_keyboard", []) for b in row]
    use_buttons = [b for b in all_buttons if "crop_ok:25" in b["callback_data"]]
    assert len(use_buttons) == 1


# ---------------------------------------------------------------------------
# 5. crop_manual: envía original como .jpg con force_reply
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slot_callback_crop_manual_sends_original_jpg_document_with_force_reply(
    mock_supabase,
):
    """
    Spec: Scenario: Recortar a mano
    - WHEN el usuario pulsa "Recortaré yo" (crop_manual)
    - THEN recibe la foto original como archivo .jpg visible en Telegram con force_reply
    - AND el caption contiene el tag #slot_swap_<proposal>_<i>
    """
    service = TelegramService()
    proposal_id = "prop-uuid-1"
    slots = [
        {"day": "Domingo", "post_id": 53577, "image_id": "drive-file-123", "post_type": "post"}
    ]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    original = _image_bytes((3000, 4000))
    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_download_drive_image", new=AsyncMock(return_value=original)):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_manual",
            chat_id="chat-123",
            message_id=777,
        )

    # Debe llamar a sendDocument
    doc_calls = [c for c in mock_client.post.call_args_list if "sendDocument" in c.args[0]]
    assert len(doc_calls) == 1

    caption = doc_calls[0].kwargs["data"]["caption"]
    assert f"#slot_swap_{proposal_id}_0" in caption

    raw_markup = doc_calls[0].kwargs["data"]["reply_markup"]
    markup = json.loads(raw_markup) if isinstance(raw_markup, str) else raw_markup
    assert markup.get("force_reply") is True


# ---------------------------------------------------------------------------
# 6. Fallos parciales y seguridad (aislamiento de usuario)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slot_callback_drive_download_failure_leaves_slot_intact(mock_supabase):
    """
    Si Drive falla o está desconectado al intentar recortar:
    - Se envía un mensaje claro de error a Telegram
    - El slot y el post quedan intactos sin modificaciones ni corrupciones
    """
    service = TelegramService()
    proposal_id = "prop-uuid-1"
    slots = [{"day": "Lunes", "post_id": 53577, "image_id": "drive-file-123", "post_type": "post"}]
    proposal_data = {"id": proposal_id, "account_id": 10, "user_id": "user-uuid", "slots": slots}

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[proposal_data])
    )

    mock_client = AsyncMock()
    mock_client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(
        service, "_download_drive_image", new=AsyncMock(side_effect=RuntimeError("Drive API down"))
    ):
        await service._handle_slot_callback(
            client=mock_client,
            proposal_id=proposal_id,
            slot_index=0,
            action="crop_ok:50",
            chat_id="chat-123",
            message_id=999,
        )

    # No se debe subir nada ni actualizar la BD
    mock_supabase.storage.from_.return_value.upload.assert_not_called()
    mock_supabase.table.return_value.update.assert_not_called()

    # Slot intacto
    assert slots[0]["image_id"] == "drive-file-123"

    # Se avisa al usuario
    msg_calls = [c for c in mock_client.post.call_args_list if "sendMessage" in c.args[0]]
    assert len(msg_calls) == 1
    assert (
        "❌" in msg_calls[0].kwargs["json"]["text"]
        or "No se pudo" in msg_calls[0].kwargs["json"]["text"]
    )


@pytest.mark.asyncio
async def test_slot_callback_rejected_for_unauthorized_user(mock_supabase):
    """
    Aislamiento por usuario: un chat_id que no es dueño de la propuesta no puede
    disparar acciones crop_ok sobre los slots.
    """
    service = TelegramService()
    cb_data = {
        "id": "cb-999",
        "from": {"id": 88888, "is_bot": False, "first_name": "Attacker"},
        "data": "slot:prop-uuid-999:0:crop_ok:50",
        "message": {
            "message_id": 123,
            "chat": {"id": 88888, "type": "private"},
            "date": 1600000000,
            "text": "Card",
        },
    }
    callback_query = TelegramCallbackQuery(**cb_data)

    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock),
        patch.object(service, "_verify_proposal_owner", new=AsyncMock(return_value=False)),
        patch.object(service, "_handle_slot_callback", new=AsyncMock()) as mock_slot_handler,
    ):
        await service.handle_callback_query(callback_query)

    # Nunca debe llegar al handler de slot
    mock_slot_handler.assert_not_called()
