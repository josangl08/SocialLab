"""Tests adversariales de la tercera pasada de verify (2026-11-15), segunda parte.

Specs:
- telegram-factory-routing › "Fábrica con tema de supergrupo": las respuestas a los botones de la
  tarjeta (fecha/hora, formato, recorte manual, avisos) y a los mensajes del usuario llegan al tema.
- carousel-multiphoto › "Recortar una lámina" / telegram-weekly-card › "Lámina que no cabe":
  el recorte manual de la lámina k (responder con la foto) cambia solo esa lámina.
"""

import io
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from models.schemas import TelegramCallbackQuery, TelegramMessage
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

THREAD_ID = 42
CHAT_ID = -100555
PROPOSAL_UUID = "4ab20cfc-18f0-4e06-84bc-886fd9d0647c"


def _jpeg(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, format="JPEG")
    return buf.getvalue()


def _client() -> MagicMock:
    client = MagicMock()
    client.post = AsyncMock(
        return_value=MagicMock(status_code=200, json=MagicMock(return_value={"result": {}}))
    )
    return client


def _proposal_db() -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [{"id": 10, "user_id": "usr-10", "drive_folder_id": None}],
            "posts": [
                {
                    "id": 2,
                    "user_id": "usr-10",
                    "content_format": "carousel",
                    "post_type": "carousel",
                    "media_url": "https://storage.test/c0.jpg",
                    "content_structure": {
                        "slides": [
                            {
                                "index": 0,
                                "role": "photo",
                                "media_url": "https://storage.test/c0.jpg",
                            },
                            {
                                "index": 1,
                                "role": "photo",
                                "drive_file_id": "d1",
                                "media_url": "https://storage.test/c1.jpg",
                            },
                            {"index": 2, "role": "photo", "drive_file_id": "d2"},
                        ]
                    },
                }
            ],
            "content_proposals": [
                {
                    "id": PROPOSAL_UUID,
                    "account_id": 10,
                    "status": "pending_approval",
                    "slots": [
                        {
                            "day": "Tuesday",
                            "post_id": 2,
                            "post_type": "carousel",
                            "media_url": "https://storage.test/c0.jpg",
                        }
                    ],
                }
            ],
        }
    )


# ---------------------------------------------------------------------------
# Botones de la tarjeta pulsados en un tema
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pulsar_un_boton_de_dia_en_un_tema_pasa_el_tema_al_manejador():
    cq = TelegramCallbackQuery.model_validate(
        {
            "id": "1",
            "data": f"slot:{PROPOSAL_UUID}:0:request_time",
            "from": {"id": 7, "is_bot": False, "first_name": "x"},
            "message": {
                "message_id": 500,
                "message_thread_id": THREAD_ID,
                "chat": {"id": CHAT_ID, "type": "supergroup"},
                "date": 1,
            },
        }
    )
    svc = TelegramService()
    with (
        patch.object(svc, "_verify_proposal_owner", new=AsyncMock(return_value=True)),
        patch.object(svc, "_handle_slot_callback", new=AsyncMock()) as handler,
        patch("httpx.AsyncClient.post", new=AsyncMock()),
    ):
        await svc.handle_callback_query(cq)

    assert handler.await_args.kwargs.get("thread_id") == THREAD_ID


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["request_time", "change_type", "swap", "skip"])
async def test_respuestas_de_los_botones_del_dia_llegan_al_tema(action):
    svc = TelegramService()
    client = _client()
    with patch("services.telegram_service.get_supabase_admin_client", return_value=_proposal_db()):
        await svc._handle_slot_callback(
            client, PROPOSAL_UUID, 0, action, str(CHAT_ID), 500, thread_id=THREAD_ID
        )

    sends = [c for c in client.post.call_args_list if "sendMessage" in c.args[0]]
    assert sends and all(c.kwargs["json"].get("message_thread_id") == THREAD_ID for c in sends)


@pytest.mark.asyncio
async def test_cambiar_formato_desde_un_tema_confirma_en_el_tema():
    svc = TelegramService()
    client = _client()
    with patch("services.telegram_service.get_supabase_admin_client", return_value=_proposal_db()):
        await svc._handle_slot_type(
            client, PROPOSAL_UUID, 0, "reel", str(CHAT_ID), 500, thread_id=THREAD_ID
        )

    assert client.post.call_args.kwargs["json"].get("message_thread_id") == THREAD_ID


@pytest.mark.asyncio
async def test_recorte_manual_de_una_lamina_desde_un_tema_envia_el_original_al_tema():
    svc = TelegramService()
    db = _proposal_db()
    proposal = db.store["content_proposals"][0]
    with (
        patch.object(svc, "_slot_drive_original", new=AsyncMock(return_value=_jpeg(400, 1000))),
        patch.object(svc, "_send_original_for_manual_crop", new=AsyncMock()) as manual,
    ):
        await svc._handle_crop_action(
            _client(),
            db,
            proposal,
            PROPOSAL_UUID,
            0,
            "crop_manual:50:2",
            str(CHAT_ID),
            500,
            thread_id=THREAD_ID,
        )

    assert manual.await_args.kwargs.get("thread_id") == THREAD_ID
    assert manual.await_args.kwargs.get("slide") == 2


# ---------------------------------------------------------------------------
# Respuestas del usuario (force_reply) dentro de un tema
# ---------------------------------------------------------------------------


def _reply(marker: str, **extra: Any) -> TelegramMessage:
    return TelegramMessage(
        **{
            "message_id": 3,
            "message_thread_id": THREAD_ID,
            "chat": {"id": CHAT_ID, "type": "supergroup"},
            "date": 0,
            "reply_to_message": {
                "message_id": 2,
                "chat": {"id": CHAT_ID, "type": "supergroup"},
                "date": 0,
                "caption": marker,
            },
            **extra,
        }
    )


DOC = {"document": {"file_id": "crop-1", "file_unique_id": "c", "mime_type": "image/jpeg"}}


@pytest.mark.asyncio
async def test_responder_el_recorte_manual_de_la_lamina_2_llega_con_su_lamina_y_su_tema():
    svc = TelegramService()
    msg = _reply(f"✂️ Lámina 3 de 3\n#slot_swap_{PROPOSAL_UUID}_0_2", **DOC)
    with (
        patch.object(svc, "_verify_proposal_owner", new=AsyncMock(return_value=True)) as owner,
        patch.object(svc, "_handle_photo_swap_reply", new=AsyncMock()) as swap,
    ):
        await svc.handle_message(msg)

    owner.assert_awaited_once_with(PROPOSAL_UUID, str(CHAT_ID))
    swap.assert_awaited_once_with(
        str(CHAT_ID),
        PROPOSAL_UUID,
        0,
        "crop-1",
        "image/jpeg",
        False,
        slide=2,
        thread_id=THREAD_ID,
    )


@pytest.mark.asyncio
async def test_responder_la_fecha_desde_un_tema_contesta_en_el_tema():
    svc = TelegramService()
    msg = _reply(f"🕐 Nueva fecha\n#timeedit_{PROPOSAL_UUID}_0", text="18/11 20:00")
    with (
        patch.object(svc, "_verify_proposal_owner", new=AsyncMock(return_value=True)),
        patch.object(svc, "_handle_timeedit_reply", new=AsyncMock()) as handler,
    ):
        await svc.handle_message(msg)

    assert handler.await_args.kwargs.get("thread_id") == THREAD_ID


@pytest.mark.asyncio
async def test_resultado_de_hermes_y_progreso_se_envian_al_tema():
    svc = TelegramService()
    result = MagicMock(resolved=True, message="Hecho")
    with patch("httpx.AsyncClient.post", new=AsyncMock()) as post:
        await svc._reply_edit_session_result(str(CHAT_ID), result, thread_id=THREAD_ID)
    assert post.call_args.kwargs["json"].get("message_thread_id") == THREAD_ID

    ok = MagicMock(status_code=200, json=MagicMock(return_value={"result": {"message_id": 9}}))
    with (
        patch("httpx.AsyncClient.post", new=AsyncMock(return_value=ok)) as post,
        patch("services.telegram_service.run_edit_session", new=AsyncMock(return_value=result)),
    ):
        await svc._run_edit_session_with_progress(
            str(CHAT_ID), 10, "TIME", {}, "x", thread_id=THREAD_ID
        )
    first = post.call_args_list[0]
    assert (
        "sendMessage" in first.args[0]
        and first.kwargs["json"].get("message_thread_id") == THREAD_ID
    )


# ---------------------------------------------------------------------------
# Recorte manual de una lámina: solo cambia esa lámina
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_foto_recortada_de_la_lamina_2_sustituye_solo_esa_lamina():
    svc = TelegramService()
    db = _proposal_db()
    uploads: List[str] = []
    storage = MagicMock()
    storage.upload.side_effect = lambda path, data, opts: uploads.append(path)
    storage.get_public_url.side_effect = lambda path: f"https://storage.test/{path}"
    db.storage = MagicMock(from_=MagicMock(return_value=storage))

    get_file = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {"file_path": "documents/f.jpg"}})
    )
    download = MagicMock(status_code=200, content=_jpeg(800, 1000))
    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch.object(svc, "_apply_slot_image", new=AsyncMock()) as cover,
        patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[get_file, download])),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as post,
    ):
        await svc._handle_photo_swap_reply(
            str(CHAT_ID),
            PROPOSAL_UUID,
            0,
            "crop-1",
            "image/jpeg",
            False,
            slide=2,
            thread_id=THREAD_ID,
        )

    cover.assert_not_called()
    slides = db.store["posts"][0]["content_structure"]["slides"]
    assert uploads == ["posts/2/slide_2.jpg"]
    assert slides[2]["media_url"] == "https://storage.test/posts/2/slide_2.jpg"
    assert slides[0]["media_url"] == "https://storage.test/c0.jpg"
    assert slides[1]["media_url"] == "https://storage.test/c1.jpg"
    assert db.store["posts"][0]["media_url"] == "https://storage.test/c0.jpg"
    assert post.call_args.kwargs["json"].get("message_thread_id") == THREAD_ID


@pytest.mark.asyncio
async def test_foto_de_la_lamina_2_que_sigue_sin_caber_pide_de_nuevo_el_recorte_de_esa_lamina():
    svc = TelegramService()
    db = _proposal_db()
    get_file = MagicMock(
        status_code=200, json=MagicMock(return_value={"result": {"file_path": "documents/f.jpg"}})
    )
    download = MagicMock(status_code=200, content=_jpeg(300, 400))
    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[get_file, download])),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as post,
    ):
        await svc._handle_photo_swap_reply(
            str(CHAT_ID), PROPOSAL_UUID, 0, "crop-1", "image/jpeg", slide=2
        )

    text = post.call_args.kwargs["json"]["text"]
    assert f"#slot_swap_{PROPOSAL_UUID}_0_2" in text
    assert "media_url" not in db.store["posts"][0]["content_structure"]["slides"][2]
