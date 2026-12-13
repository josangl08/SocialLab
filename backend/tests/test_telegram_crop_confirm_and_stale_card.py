"""Smoke 2026-11-14: bucket de recortes por lámina, confirmación en la propia tarjeta y tarjetas antiguas."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from services.telegram_service import TelegramService


def test_recorte_de_lamina_sube_al_bucket_existente():
    from services.hermes.workshops import review_slot_service as rss
    from services.post_media import STORAGE_BUCKET

    client = MagicMock()
    asyncio.run(rss._upload_crop_to_storage(client, "posts/1/slide_1.jpg", b"x"))
    client.storage.from_.assert_called_once_with(STORAGE_BUCKET)
    assert STORAGE_BUCKET == "posts"


def _crop_ok_env(edit_ok: bool):
    svc = object.__new__(TelegramService)
    svc._slot_drive_original = AsyncMock(return_value=b"orig")
    svc._apply_slot_image = AsyncMock(return_value="u")
    svc._bot_url = lambda m: "https://x/" + m
    calls = []

    async def fake(self, method, payload, files=None):
        calls.append((method, payload))
        return {"ok": edit_ok}

    client = MagicMock()
    client.post = AsyncMock()
    proposal = {"slots": [{"day": "Tuesday", "post_id": 1, "image_id": "d"}], "account_id": 7}
    return svc, fake, client, proposal, calls


def test_recorte_aprobado_edita_la_tarjeta_con_un_solo_boton():
    svc, fake, client, proposal, calls = _crop_ok_env(True)
    with (
        patch.object(TelegramService, "_make_request", fake),
        patch("services.telegram_service.crop_to_feed", return_value=b"c"),
    ):
        asyncio.run(
            svc._handle_crop_action(client, MagicMock(), proposal, "p", 0, "crop_ok:50:0", "1", 77)
        )
    method, payload = calls[0]
    assert method == "editMessageCaption" and payload["message_id"] == 77
    kb = payload["reply_markup"]["inline_keyboard"]
    assert (
        len(kb) == 1 and len(kb[0]) == 1 and kb[0][0]["callback_data"] == "slot:p:0:crop_view:50:0"
    )
    assert "actualizada con el recorte" in payload["caption"]
    client.post.assert_not_called()


def test_si_no_se_puede_editar_se_envia_mensaje():
    svc, fake, client, proposal, calls = _crop_ok_env(False)
    with (
        patch.object(TelegramService, "_make_request", fake),
        patch("services.telegram_service.crop_to_feed", return_value=b"c"),
    ):
        asyncio.run(
            svc._handle_crop_action(client, MagicMock(), proposal, "p", 0, "crop_ok:50:0", "1", 77)
        )
    client.post.assert_called_once()


def test_pulsacion_en_tarjeta_antigua_no_reenvia_el_dia():
    from models.schemas import TelegramCallbackQuery

    cq = TelegramCallbackQuery.model_validate(
        {
            "id": "1",
            "data": "pv:p:0",
            "from": {"id": 1, "is_bot": False, "first_name": "x"},
            "message": {"message_id": 5, "chat": {"id": 1, "type": "private"}, "date": 1},
        }
    )
    svc = object.__new__(TelegramService)
    svc._deliver_slot = AsyncMock()
    with patch("services.telegram_service.get_supabase_admin_client") as sb:
        sb.return_value.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            {"slots": [{"day": "Tuesday"}], "account_id": 7, "telegram_message_id": "9"}
        ]
        asyncio.run(svc._handle_preview_callback(cq))
    svc._deliver_slot.assert_not_called()
