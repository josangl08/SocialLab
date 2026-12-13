# ABOUTME: Test suite for TelegramService functionalities including daily briefings.

import pytest
import os
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import date, datetime, timezone
from services.telegram_service import TelegramService

# Set dummy env vars for testing
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "mock-bot-token")
os.environ.setdefault("TELEGRAM_WEBHOOK_URL", "https://mock.webhook.url")


@pytest.fixture
def mock_service_supabase():
    with patch("services.telegram_service.get_supabase_admin_client") as mock_get_sup:
        mock_sup = MagicMock()
        mock_get_sup.return_value = mock_sup
        yield mock_sup


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_send_daily_briefing_no_posts(mock_post_client, mock_service_supabase):
    # Mock empty select response
    mock_select = MagicMock()
    mock_select.execute.return_value = MagicMock(data=[])

    mock_service_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.gte.return_value.lte.return_value.order.return_value = mock_select
    # Cuenta sin zonas → UTC
    mock_service_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[]
    )

    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post_client.return_value = mock_response

    service = TelegramService()
    await service.send_daily_briefing(account_id=123, chat_id="chat-999")

    # Assert sendMessage was called once
    args, kwargs = mock_post_client.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == "chat-999"
    assert "Sin publicaciones programadas" in payload["text"]


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_send_daily_briefing_with_posts(mock_post_client, mock_service_supabase):
    today_str = datetime.now(timezone.utc).date().isoformat()
    mock_posts = [
        {
            "id": 10,
            "content": "Contenido del post programado para la mañana",
            "post_type": "post",
            "scheduled_at": f"{today_str}T09:30:00+00:00",
        },
        {
            "id": 11,
            "content": "Reel de la tarde",
            "post_type": "reel",
            "scheduled_at": f"{today_str}T18:45:00Z",
        },
    ]

    # Mock select response with posts
    mock_select = MagicMock()
    mock_select.execute.return_value = MagicMock(data=mock_posts)

    mock_service_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.gte.return_value.lte.return_value.order.return_value = mock_select
    # Cuenta sin zonas → UTC
    mock_service_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[]
    )

    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post_client.return_value = mock_response

    service = TelegramService()
    await service.send_daily_briefing(account_id=123, chat_id="chat-999")

    # Assert sendMessage was called once
    args, kwargs = mock_post_client.call_args
    assert "sendMessage" in args[0]
    payload = kwargs["json"]
    assert payload["chat_id"] == "chat-999"
    assert f"Publicaciones de hoy ({today_str})" in payload["text"]
    assert "09:30" in payload["text"]
    assert "18:45" in payload["text"]
    assert "[post]" in payload["text"]
    assert "[reel]" in payload["text"]
    assert "Contenido del post" in payload["text"]
    assert "Reel de la tarde" in payload["text"]


def _mock_response(message_id: int = 555):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"result": {"message_id": message_id}}
    return resp


@pytest.mark.asyncio
@patch("services.telegram_service.run_edit_session", new_callable=AsyncMock)
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_run_edit_session_with_progress_sends_placeholder_and_edits(mock_post, mock_run_edit):
    import asyncio
    from services.hermes.orchestrator import EditSessionResult

    fake_now = [10.0]

    async def fake_run_edit_session(**kwargs):
        on_progress = kwargs["on_progress"]
        await on_progress({"type": "tool_call", "tool": "drive_list_files"})
        # Advance the patched clock past the debounce (~700ms) so the tool_result edit isn't swallowed.
        fake_now[0] += 0.75
        await on_progress({"type": "tool_result", "tool": "drive_list_files", "ok": True})
        return EditSessionResult(resolved=True, message="Listo")

    mock_run_edit.side_effect = fake_run_edit_session
    mock_post.return_value = _mock_response()

    service = TelegramService()
    with patch.object(asyncio.get_running_loop(), "time", side_effect=lambda: fake_now[0]):
        result = await service._run_edit_session_with_progress(
            chat_id="999",
            account_id=7,
            edit_type="IMAGE_SELECT",
            context={"proposal_id": "p1", "slot_index": 0},
            user_message="la segunda",
        )

    assert result.resolved is True

    calls = mock_post.call_args_list
    # First call is the placeholder sendMessage
    assert "sendMessage" in calls[0][0][0]
    assert calls[0][1]["json"]["text"] == "🤖 Procesando…"

    edit_calls = [c for c in calls if "editMessageText" in c[0][0]]
    assert any("Buscando imágenes en Drive…" in c[1]["json"]["text"] for c in edit_calls)
    assert any(
        "Buscando imágenes en Drive" in c[1]["json"]["text"] and "✅" in c[1]["json"]["text"]
        for c in edit_calls
    )
    # Final collapse message
    assert edit_calls[-1][1]["json"]["text"] == "✅ Listo"
    assert all(c[1]["json"]["message_id"] == 555 for c in edit_calls)


@pytest.mark.asyncio
@patch("services.telegram_service.run_edit_session", new_callable=AsyncMock)
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_run_edit_session_with_progress_debounces_duplicate_text(mock_post, mock_run_edit):
    from services.hermes.orchestrator import EditSessionResult

    async def fake_run_edit_session(**kwargs):
        on_progress = kwargs["on_progress"]
        # Two tool_call events for the *same* tool produce identical accumulated
        # text ("🔎 Buscando imágenes en Drive…") — the second must be suppressed.
        await on_progress({"type": "tool_call", "tool": "drive_list_files"})
        await on_progress({"type": "tool_call", "tool": "drive_list_files"})
        return EditSessionResult(resolved=False, message="No se pudo completar")

    mock_run_edit.side_effect = fake_run_edit_session
    mock_post.return_value = _mock_response()

    service = TelegramService()
    await service._run_edit_session_with_progress(
        chat_id="999",
        account_id=7,
        edit_type="TIME",
        context={"proposal_id": "p1", "slot_index": 0},
        user_message="mañana",
    )

    edit_calls = [c for c in mock_post.call_args_list if "editMessageText" in c[0][0]]
    progress_edits = [c for c in edit_calls if c[1]["json"]["text"] != "⚠️ No pude completarlo"]
    assert len(progress_edits) == 1


@pytest.mark.asyncio
@patch("services.telegram_service.run_edit_session", new_callable=AsyncMock)
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_run_edit_session_with_progress_skips_edits_if_placeholder_failed(
    mock_post, mock_run_edit
):
    from services.hermes.orchestrator import EditSessionResult

    async def fake_run_edit_session(**kwargs):
        on_progress = kwargs["on_progress"]
        await on_progress({"type": "tool_call", "tool": "drive_list_files"})
        return EditSessionResult(resolved=True, message="Listo")

    mock_run_edit.side_effect = fake_run_edit_session
    failed_resp = MagicMock()
    failed_resp.status_code = 400
    mock_post.return_value = failed_resp

    service = TelegramService()
    result = await service._run_edit_session_with_progress(
        chat_id="999",
        account_id=7,
        edit_type="CAMPAIGN_CHAT",
        context={"campaign_id": "c1"},
        user_message="ajusta esto",
    )

    assert result.resolved is True
    edit_calls = [c for c in mock_post.call_args_list if "editMessageText" in c[0][0]]
    assert edit_calls == []


# --- Vista previa de imágenes en la tarjeta de propuesta ---


def _jpeg_bytes(width: int, height: int) -> bytes:
    import io
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), (120, 80, 40)).save(out, format="JPEG", quality=95)
    return out.getvalue()


def test_prepare_telegram_photo_downscales_large_image():
    import io
    from PIL import Image

    original = _jpeg_bytes(8000, 2400)  # ancho + alto > 10000: sendPhoto lo rechaza

    result = TelegramService._prepare_telegram_photo(original)

    with Image.open(io.BytesIO(result)) as img:
        assert img.format == "JPEG"
        assert max(img.size) == 2560
        assert sum(img.size) <= 10000
    assert len(result) < 10 * 1024 * 1024


def test_prepare_telegram_photo_unreadable_returns_none():
    assert TelegramService._prepare_telegram_photo(b"not an image") is None


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_card_sends_reduced_copy_and_keeps_original(
    mock_post, mock_service_supabase
):
    import io
    from PIL import Image

    original = _jpeg_bytes(8000, 2400)
    mock_post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"ok": True, "result": {"message_id": 1}})
    )
    slots = [
        {
            "day": "Thursday",
            "theme": "Dron",
            "caption": "Caption",
            "image_id": "drive-1",
            "post_type": "post",
        }
    ]
    service = TelegramService()

    with patch.object(service, "_download_drive_image", new=AsyncMock(return_value=original)):
        await service.send_proposal_card("chat-1", "prop-1", slots, user_id="user-1")

    # La panorámica 8000x2400 tampoco cabe en el feed: además de la copia reducida de la tarjeta
    # única se envía el recorte propuesto (segundo sendPhoto)
    photo_calls = [c for c in mock_post.call_args_list if "sendPhoto" in c.args[0]]
    assert len(photo_calls) == 2
    sent_bytes = photo_calls[0].kwargs["files"]["photo"][1]
    with Image.open(io.BytesIO(sent_bytes)) as img:
        assert max(img.size) == 2560
    assert slots[0]["image_id"] == "drive-1"  # el slot sigue apuntando al original de Drive
    mock_service_supabase.table.return_value.update.assert_called_once_with(
        {"telegram_message_id": "1"}
    )


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_card_falls_back_to_text_when_telegram_rejects_photo(
    mock_post, mock_service_supabase
):
    ok = MagicMock(
        status_code=200, json=MagicMock(return_value={"ok": True, "result": {"message_id": 1}})
    )
    rejected = MagicMock(
        status_code=400, text='{"ok":false,"description":"PHOTO_INVALID_DIMENSIONS"}'
    )
    mock_post.side_effect = lambda url, **kw: rejected if "sendPhoto" in url else ok
    slots = [
        {
            "day": "Thursday",
            "theme": "Dron",
            "caption": "Caption",
            "image_id": "drive-1",
            "post_type": "post",
        }
    ]
    service = TelegramService()

    with patch.object(
        service, "_download_drive_image", new=AsyncMock(return_value=_jpeg_bytes(100, 100))
    ):
        await service.send_proposal_card("chat-1", "prop-1", slots, user_id="user-1")

    urls = [c.args[0] for c in mock_post.call_args_list]
    assert sum("sendPhoto" in u for u in urls) == 1
    assert sum("sendMessage" in u for u in urls) == 1  # tarjeta única en texto


# --- Adjuntar foto a un slot de la propuesta ---

PROPOSAL_UUID = "4ab20cfc-18f0-4e06-84bc-886fd9d0647c"


def _swap_message(**extra):
    from models.schemas import TelegramMessage

    return TelegramMessage(
        **{
            "message_id": 2,
            "chat": {"id": 555, "type": "private"},
            "date": 0,
            "reply_to_message": {
                "message_id": 1,
                "chat": {"id": 555, "type": "private"},
                "date": 0,
                "text": f"📸 Responde con la nueva foto\n#slot_swap_{PROPOSAL_UUID}_0",
            },
            **extra,
        }
    )


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_card_has_attach_photo_button(mock_post, mock_service_supabase):
    mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"result": {}}))
    slots = [
        {"day": "Thursday", "theme": "t", "caption": "c", "image_id": None, "post_type": "post"}
    ]

    await TelegramService().send_proposal_card("chat-1", PROPOSAL_UUID, slots)

    slot_call = mock_post.call_args_list[-1]
    buttons = [
        b["callback_data"]
        for row in slot_call.kwargs["json"]["reply_markup"]["inline_keyboard"]
        for b in row
    ]
    assert f"slot:{PROPOSAL_UUID}:0:swap" in buttons


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra, expected",
    [
        (
            {
                "photo": [
                    {
                        "file_id": "small",
                        "file_unique_id": "s",
                        "width": 90,
                        "height": 90,
                        "file_size": 10,
                    },
                    {
                        "file_id": "big",
                        "file_unique_id": "b",
                        "width": 1280,
                        "height": 960,
                        "file_size": 900,
                    },
                ]
            },
            ("big", "image/jpeg", True),
        ),
        (
            {
                "document": {
                    "file_id": "doc-1",
                    "file_unique_id": "d",
                    "file_name": "IMG.HEIC",
                    "mime_type": "image/heic",
                }
            },
            ("doc-1", "image/heic", False),
        ),
    ],
)
async def test_swap_reply_with_uuid_proposal_routes_attachment(extra, expected):
    service = TelegramService()
    with (
        patch.object(service, "_verify_proposal_owner", new=AsyncMock(return_value=True)),
        patch.object(service, "_handle_photo_swap_reply", new=AsyncMock()) as swap,
    ):
        await service.handle_message(_swap_message(**extra))

    swap.assert_awaited_once_with("555", PROPOSAL_UUID, 0, *expected)


@pytest.mark.asyncio
async def test_swap_reply_ignores_non_image_document():
    service = TelegramService()
    msg = _swap_message(
        document={"file_id": "pdf", "file_unique_id": "p", "mime_type": "application/pdf"}
    )
    with (
        patch.object(service, "_verify_proposal_owner", new=AsyncMock(return_value=True)),
        patch.object(service, "_handle_photo_swap_reply", new=AsyncMock()) as swap,
    ):
        await service.handle_message(msg)

    swap.assert_not_called()


@pytest.mark.asyncio
async def test_photo_swap_stores_attachment_and_replaces_drive_image(mock_service_supabase):
    proposal = {
        "id": PROPOSAL_UUID,
        "slots": [{"day": "Thursday", "post_id": 53577, "image_id": "drive-1"}],
    }
    mock_service_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[proposal]
    )
    storage = mock_service_supabase.storage.from_.return_value
    storage.get_public_url.return_value = "https://storage.test/telegram/x.jpg"
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30)).save(buf, format="HEIF")
    heic = buf.getvalue()

    get_file = MagicMock(
        status_code=200,
        json=MagicMock(return_value={"result": {"file_path": "documents/file_1.heic"}}),
    )
    download = MagicMock(status_code=200, content=heic)
    with (
        patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[get_file, download])),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as mock_post,
    ):
        await TelegramService()._handle_photo_swap_reply(
            "555", PROPOSAL_UUID, 0, "doc-1", "image/heic"
        )

    path, data, options = storage.upload.call_args.args
    assert path == f"telegram/{PROPOSAL_UUID}_53577.jpg"
    assert options == {"content-type": "image/jpeg", "upsert": "true"}
    assert Image.open(io.BytesIO(data)).format == "JPEG"  # HEIC → JPEG para Instagram
    mock_service_supabase.table.return_value.update.assert_any_call(
        {"media_url": "https://storage.test/telegram/x.jpg", "drive_file_id": None}
    )
    mock_service_supabase.table.return_value.update.assert_any_call(
        {
            "slots": [
                {
                    "day": "Thursday",
                    "post_id": 53577,
                    "image_id": None,
                    "source_drive_id": "drive-1",
                    "media_url": "https://storage.test/telegram/x.jpg",
                }
            ]
        }
    )
    assert "actualizada" in mock_post.call_args.kwargs["json"]["text"]


@pytest.mark.asyncio
async def test_photo_swap_too_big_for_bot_api_tells_user(mock_service_supabase):
    proposal = {
        "id": PROPOSAL_UUID,
        "slots": [{"day": "Thursday", "post_id": 53577, "image_id": "drive-1"}],
    }
    mock_service_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[proposal]
    )
    too_big = MagicMock(
        status_code=400,
        json=MagicMock(return_value={"ok": False, "description": "file is too big"}),
    )

    with (
        patch("httpx.AsyncClient.get", new=AsyncMock(return_value=too_big)),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as mock_post,
    ):
        await TelegramService()._handle_photo_swap_reply(
            "555", PROPOSAL_UUID, 0, "doc-1", "image/jpeg"
        )

    mock_service_supabase.storage.from_.return_value.upload.assert_not_called()
    mock_service_supabase.table.return_value.update.assert_not_called()
    assert "20 MB" in mock_post.call_args.kwargs["json"]["text"]


# --- Recorte para el feed ---


def _slot(post_type="post"):
    return [
        {
            "day": "Thursday",
            "theme": "t",
            "caption": "c",
            "image_id": "drive-1",
            "post_type": post_type,
        }
    ]


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_card_sends_proposed_crop_for_vertical_feed_photo(
    mock_post, mock_service_supabase
):
    import io
    from PIL import Image

    mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"result": {}}))
    original = _jpeg_bytes(3024, 4032)
    service = TelegramService()

    with patch.object(service, "_download_drive_image", new=AsyncMock(return_value=original)):
        await service.send_proposal_card("chat-1", PROPOSAL_UUID, _slot("post"), user_id="user-1")

    assert not [c for c in mock_post.call_args_list if "sendDocument" in c.args[0]]
    crop_calls = [
        c
        for c in mock_post.call_args_list
        if "sendPhoto" in c.args[0] and "recorte_" in c.kwargs["files"]["photo"][0]
    ]
    assert len(crop_calls) == 1
    assert "4:5" in crop_calls[0].kwargs["data"]["caption"]
    with Image.open(io.BytesIO(crop_calls[0].kwargs["files"]["photo"][1])) as img:
        assert img.size == (3024, 3780)  # ancho original, 4:5


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "post_type, size", [("reel", (3024, 4032)), ("story", (3024, 4032)), ("post", (4032, 3024))]
)
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_card_no_crop_request_when_not_needed(
    mock_post, post_type, size, mock_service_supabase
):
    mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"result": {}}))
    service = TelegramService()

    with patch.object(
        service, "_download_drive_image", new=AsyncMock(return_value=_jpeg_bytes(*size))
    ):
        await service.send_proposal_card(
            "chat-1", PROPOSAL_UUID, _slot(post_type), user_id="user-1"
        )

    assert not any("sendDocument" in c.args[0] for c in mock_post.call_args_list)


@pytest.mark.asyncio
async def test_reply_to_crop_request_document_caption_is_routed():
    from models.schemas import TelegramMessage

    msg = TelegramMessage(
        **{
            "message_id": 3,
            "chat": {"id": 555, "type": "private"},
            "date": 0,
            "document": {"file_id": "crop-1", "file_unique_id": "c", "mime_type": "image/jpeg"},
            "reply_to_message": {
                "message_id": 2,
                "chat": {"id": 555, "type": "private"},
                "date": 0,
                "caption": f"✂️ Recórtala a 4:5\n#slot_swap_{PROPOSAL_UUID}_0",
            },
        }
    )
    service = TelegramService()
    with (
        patch.object(service, "_verify_proposal_owner", new=AsyncMock(return_value=True)),
        patch.object(service, "_handle_photo_swap_reply", new=AsyncMock()) as swap,
    ):
        await service.handle_message(msg)

    swap.assert_awaited_once_with("555", PROPOSAL_UUID, 0, "crop-1", "image/jpeg", False)


@pytest.mark.asyncio
async def test_photo_swap_with_wrong_ratio_asks_crop_again(mock_service_supabase):
    proposal = {
        "id": PROPOSAL_UUID,
        "slots": [
            {"day": "Thursday", "post_id": 53577, "image_id": "drive-1", "post_type": "post"}
        ],
    }
    mock_service_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[proposal]
    )
    get_file = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {"file_path": "documents/f.jpg"}})
    )
    download = MagicMock(status_code=200, content=_jpeg_bytes(300, 400))

    with (
        patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[get_file, download])),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as mock_post,
    ):
        await TelegramService()._handle_photo_swap_reply(
            "555", PROPOSAL_UUID, 0, "doc-1", "image/jpeg"
        )

    mock_service_supabase.storage.from_.return_value.upload.assert_not_called()
    mock_service_supabase.table.return_value.update.assert_not_called()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert "4:5" in text and "300x375" in text and f"#slot_swap_{PROPOSAL_UUID}_0" in text


@pytest.mark.asyncio
async def test_photo_swap_compressed_photo_warns_about_resolution(mock_service_supabase):
    proposal = {
        "id": PROPOSAL_UUID,
        "slots": [
            {"day": "Thursday", "post_id": 53577, "image_id": "drive-1", "post_type": "post"}
        ],
    }
    mock_service_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[proposal]
    )
    mock_service_supabase.storage.from_.return_value.get_public_url.return_value = (
        "https://storage.test/x.jpg"
    )
    get_file = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {"file_path": "photos/f.jpg"}})
    )
    download = MagicMock(status_code=200, content=_jpeg_bytes(1280, 1024))

    with (
        patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[get_file, download])),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as mock_post,
    ):
        await TelegramService()._handle_photo_swap_reply(
            "555", PROPOSAL_UUID, 0, "ph-1", "image/jpeg", True
        )

    mock_service_supabase.storage.from_.return_value.upload.assert_called_once()
    assert "1280x1024" in mock_post.call_args.kwargs["json"]["text"]


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_send_daily_briefing_formats_in_account_timezone(
    mock_post_client, mock_service_supabase
):
    # Mock account con primary_timezone y secondary_timezone
    mock_acc_exec = MagicMock()
    mock_acc_exec.execute.return_value = MagicMock(
        data=[
            {
                "id": 123,
                "primary_timezone": "Europe/Madrid",
                "secondary_timezone": "Asia/Kuching",
            }
        ]
    )

    # Post a las 18:00 UTC (20:00 en Madrid CEST, 02:00 en Kuching el día siguiente)
    mock_posts_exec = MagicMock()
    mock_posts_exec.execute.return_value = MagicMock(
        data=[
            {
                "id": 53946,
                "content": "Publicación de la tarde",
                "post_type": "post",
                "scheduled_at": "2026-10-14T18:00:00Z",
            }
        ]
    )

    def table_router(name):
        t = MagicMock()
        if name == "instagram_accounts":
            t.select.return_value.eq.return_value = mock_acc_exec
        elif name == "posts":
            t.select.return_value.eq.return_value.eq.return_value.gte.return_value.lte.return_value.order.return_value = mock_posts_exec
        return t

    mock_service_supabase.table.side_effect = table_router

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"ok": True}
    mock_post_client.return_value = mock_response

    service = TelegramService()
    await service.send_daily_briefing(account_id=123, chat_id="chat-999")

    args, kwargs = mock_post_client.call_args
    text = kwargs["json"]["text"]
    # AD-12: hora en la zona efectiva (20:00 Madrid) y equivalencia en la secundaria
    assert "20:00" in text
    assert "(02:00 Kuching)" in text


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_status_notification_publish_uncertain_asks_to_confirm(
    mock_post, mock_service_supabase
):
    """Publicación incierta: texto propio que pide confirmar, no 'failed to publish'."""
    mock_service_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": 1, "telegram_settings": None}]
    )

    await TelegramService().send_status_notification("chat-1", 555, "publish_uncertain")

    text = mock_post.call_args.kwargs["json"]["text"]
    assert "confirm" in text and "failed" not in text


@pytest.mark.asyncio
async def test_crop_ok_confirms_slot_image_updated(mock_service_supabase):
    """Spec 'Usar el recorte': el bot confirma que la imagen del día quedó actualizada."""
    import io
    from PIL import Image

    slots = [{"day": "Jueves", "post_id": 53577, "image_id": "drive-file-123", "post_type": "post"}]
    mock_service_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": "prop-1", "account_id": 10, "user_id": "user-uuid", "slots": slots}]
    )
    mock_service_supabase.storage.from_.return_value.get_public_url.return_value = (
        "https://storage.test/telegram/prop-1_0.jpg"
    )
    buf = io.BytesIO()
    Image.new("RGB", (3000, 4000)).save(buf, format="JPEG")
    service = TelegramService()
    client = AsyncMock()
    client.post.return_value = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {}})
    )

    with patch.object(service, "_download_drive_image", new=AsyncMock(return_value=buf.getvalue())):
        await service._handle_slot_callback(
            client=client,
            proposal_id="prop-1",
            slot_index=0,
            action="crop_ok:50",
            chat_id="chat-1",
            message_id=999,
        )

    texts = [
        c.kwargs["json"]["text"] for c in client.post.call_args_list if "sendMessage" in c.args[0]
    ]
    assert any("Jueves" in t and "actualizada" in t for t in texts)


# ---------------------------------------------------------------------------
# Posts atrasados: aviso y botones ov:<id>:pn|sk|rs
# (specs/publicaciones-atrasadas/spec.md, AD-6)
# ---------------------------------------------------------------------------

import json as _json
from datetime import timedelta
from tests.fake_supabase import FakeSupabase
from models.schemas import TelegramCallbackQuery, TelegramMessage

_OV_CHAT = "999"
_OV_POST = 55


def _ov_ok_resp():
    resp = MagicMock()
    resp.status_code = 200
    resp.text = "{}"
    resp.json.return_value = {"ok": True, "result": {"message_id": 501}}
    return resp


def _ov_db(status: str = "failed", tz: str = "UTC", settings=None) -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": "u-1",
                    "telegram_chat_id": _OV_CHAT,
                    "primary_timezone": tz,
                    "telegram_settings": settings,
                }
            ],
            "posts": [
                {
                    "id": _OV_POST,
                    "instagram_account_id": 7,
                    "status": status,
                    "scheduled_at": (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat(),
                }
            ],
            "content_proposals": [],
        }
    )


def _ov_cb(data: str, chat_id: int = int(_OV_CHAT)) -> TelegramCallbackQuery:
    return TelegramCallbackQuery.model_validate(
        {
            "id": "cb-ov",
            "from": {"id": chat_id, "is_bot": False, "first_name": "T"},
            "message": {
                "message_id": 100,
                "chat": {"id": chat_id, "type": "private"},
                "date": 1700000000,
                "text": "Aviso",
            },
            "data": data,
        }
    )


def _ov_reply(text: str, prompt: str) -> TelegramMessage:
    return TelegramMessage.model_validate(
        {
            "message_id": 201,
            "chat": {"id": int(_OV_CHAT), "type": "private"},
            "date": 1700000100,
            "text": text,
            "reply_to_message": {
                "message_id": 200,
                "chat": {"id": int(_OV_CHAT), "type": "private"},
                "date": 1700000050,
                "text": prompt,
            },
        }
    )


def _ov_sent(mock_post) -> list:
    out = []
    for call in mock_post.call_args_list:
        url = str(call.args[0]) if call.args else ""
        if "answerCallbackQuery" in url:
            continue
        payload = call.kwargs.get("json") or {}
        out.append((url, payload))
    return out


def _ov_texts(mock_post) -> list:
    return [p.get("text") or "" for _u, p in _ov_sent(mock_post)]


def _ov_patches(db, scheduling: bool = True):
    from contextlib import ExitStack

    stack = ExitStack()
    stack.enter_context(
        patch("services.telegram_service.get_supabase_admin_client", return_value=db)
    )
    stack.enter_context(
        patch("services.account_timezone.get_supabase_admin_client", return_value=db)
    )
    stack.enter_context(
        patch("services.telegram_service.scheduling_enabled", return_value=scheduling)
    )
    sched_cls = stack.enter_context(patch("services.telegram_service.PostScheduler"))
    post = stack.enter_context(
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ov_ok_resp())
    )
    return stack, sched_cls, post


class TestOverduePost:
    @pytest.mark.asyncio
    async def test_notification_has_three_buttons_and_the_given_label(self):
        db = _ov_db()
        stack, _sched, post = _ov_patches(db)
        with stack:
            await TelegramService().send_overdue_notification(
                _OV_CHAT, _OV_POST, "lun 08/12 19:30", 5
            )

        sent = _ov_sent(post)
        assert len(sent) == 1
        url, payload = sent[0]
        assert "sendMessage" in url
        assert "lun 08/12 19:30" in payload["text"]
        keyboard = payload["reply_markup"]
        if isinstance(keyboard, str):
            keyboard = _json.loads(keyboard)
        data = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
        assert sorted(data) == sorted(
            [f"ov:{_OV_POST}:pn", f"ov:{_OV_POST}:sk", f"ov:{_OV_POST}:rs"]
        )
        assert all(len(d.encode()) <= 64 for d in data)

    @pytest.mark.asyncio
    async def test_notification_respects_notify_status_off(self):
        db = _ov_db(settings={"notify_status": False})
        stack, _sched, post = _ov_patches(db)
        with stack:
            await TelegramService().send_overdue_notification(
                _OV_CHAT, _OV_POST, "lun 08/12 19:30", 5
            )

        assert _ov_sent(post) == []

    @pytest.mark.asyncio
    async def test_publish_now_moves_failed_to_scheduled_and_schedules_now(self):
        db = _ov_db()
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_callback_query(_ov_cb(f"ov:{_OV_POST}:pn"))

        row = db.store["posts"][0]
        assert row["status"] == "scheduled"
        assert (
            abs(
                (
                    datetime.fromisoformat(str(row["scheduled_at"]).replace("Z", "+00:00"))
                    - datetime.now(timezone.utc)
                ).total_seconds()
            )
            < 120
        )
        sched = sched_cls.return_value.schedule_post
        sched.assert_called_once()
        assert sched.call_args.args[0] == _OV_POST
        # El mensaje se edita y deja de mostrar los botones
        edits = [p for u, p in _ov_sent(post) if "editMessageText" in u]
        assert edits and edits[0]["message_id"] == 100
        assert not edits[0].get("reply_markup", {}).get("inline_keyboard")

    @pytest.mark.asyncio
    async def test_publish_now_without_active_scheduler_changes_nothing(self):
        db = _ov_db()
        stack, sched_cls, post = _ov_patches(db, scheduling=False)
        with stack:
            await TelegramService().handle_callback_query(_ov_cb(f"ov:{_OV_POST}:pn"))

        assert db.store["posts"][0]["status"] == "failed"
        sched_cls.return_value.schedule_post.assert_not_called()
        assert any("desactivada" in t for t in _ov_texts(post))

    @pytest.mark.asyncio
    async def test_skip_moves_failed_to_draft_without_publishing(self):
        db = _ov_db()
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_callback_query(_ov_cb(f"ov:{_OV_POST}:sk"))

        assert db.store["posts"][0]["status"] == "draft"
        sched_cls.return_value.schedule_post.assert_not_called()

    @pytest.mark.asyncio
    async def test_reschedule_asks_for_date_and_keeps_post_failed(self):
        db = _ov_db()
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_callback_query(_ov_cb(f"ov:{_OV_POST}:rs"))

        assert db.store["posts"][0]["status"] == "failed"
        sched_cls.return_value.schedule_post.assert_not_called()
        asks = [
            p
            for u, p in _ov_sent(post)
            if "sendMessage" in u and f"#ovdate_{_OV_POST}" in (p.get("text") or "")
        ]
        assert asks and asks[0]["reply_markup"]["force_reply"] is True

    @pytest.mark.asyncio
    async def test_reschedule_with_valid_future_date_schedules_in_account_zone(self):
        db = _ov_db(tz="Asia/Kuala_Lumpur")  # UTC+8
        future_local = datetime.now(timezone.utc) + timedelta(hours=8) + timedelta(days=2)
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_message(
                _ov_reply(
                    future_local.strftime("%d/%m %H:%M"), f"Escribe la fecha\n\n#ovdate_{_OV_POST}"
                )
            )

        row = db.store["posts"][0]
        assert row["status"] == "scheduled"
        expected_utc = (future_local - timedelta(hours=8)).replace(second=0, microsecond=0)
        got = datetime.fromisoformat(str(row["scheduled_at"]).replace("Z", "+00:00"))
        assert abs((got - expected_utc).total_seconds()) < 120
        sched_cls.return_value.schedule_post.assert_called_once()
        assert sched_cls.return_value.schedule_post.call_args.args[0] == _OV_POST

    @pytest.mark.asyncio
    @pytest.mark.parametrize("reply", ["mañana por la tarde", "31/02 10:00", "ya mismo"])
    async def test_reschedule_with_unreadable_date_asks_again_and_post_stays_failed(self, reply):
        db = _ov_db()
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_message(
                _ov_reply(reply, f"Escribe la fecha\n\n#ovdate_{_OV_POST}")
            )

        assert db.store["posts"][0]["status"] == "failed"
        sched_cls.return_value.schedule_post.assert_not_called()
        assert any(f"#ovdate_{_OV_POST}" in t for t in _ov_texts(post)), "Vuelve a pedir la fecha"

    @pytest.mark.asyncio
    async def test_reschedule_with_past_date_asks_again_and_post_stays_failed(self):
        db = _ov_db()
        past_local = datetime.now(timezone.utc) - timedelta(hours=2)
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_message(
                _ov_reply(
                    past_local.strftime("%d/%m %H:%M"), f"Escribe la fecha\n\n#ovdate_{_OV_POST}"
                )
            )

        assert db.store["posts"][0]["status"] == "failed"
        sched_cls.return_value.schedule_post.assert_not_called()
        assert any(f"#ovdate_{_OV_POST}" in t for t in _ov_texts(post))

    @pytest.mark.asyncio
    async def test_double_press_answers_already_resolved_and_schedules_once(self):
        db = _ov_db()
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            svc = TelegramService()
            await svc.handle_callback_query(_ov_cb(f"ov:{_OV_POST}:pn"))
            post.reset_mock()
            await svc.handle_callback_query(_ov_cb(f"ov:{_OV_POST}:pn"))

        assert sched_cls.return_value.schedule_post.call_count == 1
        assert any("resuelt" in t.lower() for t in _ov_texts(post))

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", ["published", "draft", "scheduled"])
    @pytest.mark.parametrize("action", ["pn", "sk", "rs"])
    async def test_post_no_longer_failed_is_not_touched(self, status, action):
        db = _ov_db(status=status)
        before = dict(db.store["posts"][0])
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_callback_query(_ov_cb(f"ov:{_OV_POST}:{action}"))

        assert db.store["posts"][0] == before
        sched_cls.return_value.schedule_post.assert_not_called()
        assert any("resuelt" in t.lower() for t in _ov_texts(post))
        assert not any(f"#ovdate_{_OV_POST}" in t for t in _ov_texts(post))

    @pytest.mark.asyncio
    @pytest.mark.parametrize("action", ["pn", "sk", "rs"])
    async def test_foreign_chat_does_nothing(self, action):
        db = _ov_db()
        before = dict(db.store["posts"][0])
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_callback_query(
                _ov_cb(f"ov:{_OV_POST}:{action}", chat_id=111)
            )

        assert db.store["posts"][0] == before
        sched_cls.return_value.schedule_post.assert_not_called()
        assert [u for u, _p in _ov_sent(post) if "sendMessage" in u or "editMessageText" in u] == []

    @pytest.mark.asyncio
    async def test_foreign_chat_cannot_answer_the_date_prompt(self):
        db = _ov_db()
        future_local = datetime.now(timezone.utc) + timedelta(days=2)
        msg = TelegramMessage.model_validate(
            {
                "message_id": 201,
                "chat": {"id": 111, "type": "private"},
                "date": 1700000100,
                "text": future_local.strftime("%d/%m %H:%M"),
                "reply_to_message": {
                    "message_id": 200,
                    "chat": {"id": 111, "type": "private"},
                    "date": 1700000050,
                    "text": f"Fecha\n\n#ovdate_{_OV_POST}",
                },
            }
        )
        stack, sched_cls, post = _ov_patches(db)
        with stack:
            await TelegramService().handle_message(msg)

        assert db.store["posts"][0]["status"] == "failed"
        sched_cls.return_value.schedule_post.assert_not_called()
