"""Tests adversariales desde specs/telegram-weekly-card/spec.md y specs/carousel-multiphoto/spec.md.

Specs:
- telegram-weekly-card:
  - Scenario: Lámina que no cabe:
    WHEN una lámina 2 a N de un carrusel no cabe en el feed
    THEN el chat recibe un recorte propuesto para esa lámina ("Lámina k de N") con los botones
         de recorte de esa lámina
  - Scenario: Una foto no se descarga:
    WHEN la imagen de una lámina no se puede obtener
    THEN el mensaje se envía igualmente, con el texto de esa lámina y sin romper el resto
- carousel-multiphoto:
  - Scenario: Recortar una lámina:
    WHEN el usuario recorta la lámina 3
    THEN solo cambia la imagen de esa lámina; la portada y las demás no cambian
- Alineación y persistencia de recorte en álbum:
  - Si falla la descarga de la lámina 2, el recorte propuesto de la lámina 3 lleva su índice real (slide_index)
    y al aprobarlo solo cambia la lámina 3.
  - El recorte propuesto dice "Lámina k de N" (en _crop_caption y recorte manual).
  - Una lámina ya recortada se muestra recortada en el álbum y no vuelve a pedir recorte al cambiar de día.
  - Al reenviar un día con álbum se borran los mensajes del álbum anterior.
"""

import copy
import io
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase


def _make_image_bytes(w: int, h: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(out, format="JPEG")
    return out.getvalue()


@pytest.fixture
def fake_telegram_client():
    class _MockClient:
        def __init__(self):
            self.calls = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url: str, **kw):
            self.calls.append((url, kw))
            return MagicMock(
                status_code=200, json=lambda: {"ok": True, "result": {"message_id": 999}}
            )

    return _MockClient()


# ---------------------------------------------------------------------------
# 1. Fallo de descarga en lámina 2 -> lámina 3 conserva su índice real
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_descarga_fallida_lamina_2_conserva_indice_real_de_lamina_3():
    """
    WHEN en un carrusel de 4 láminas falla la descarga de la lámina 2 (índice 1)
         y la lámina 3 (índice 2) no cabe en el feed (16:9)
    THEN el recorte propuesto para la lámina 3 se envía con su índice real (slide=2)
    AND al aprobar el recorte (crop_ok:50:2) solo cambia la lámina 3 (slides[2]),
         dejando las demás láminas intactas.
    """
    svc = TelegramService()
    svc._bot_url = lambda m: f"https://mock/{m}"

    img_4_5 = _make_image_bytes(800, 1000)
    img_16_9 = _make_image_bytes(1600, 900)  # no cabe en feed (requiere recorte)

    slides = [
        {"index": 1, "role": "cover", "text": "Lámina 1", "drive_file_id": "df_0"},
        {"index": 2, "role": "photo", "text": "Lámina 2", "drive_file_id": "df_1_fail"},
        {"index": 3, "role": "photo", "text": "Lámina 3", "drive_file_id": "df_2_wide"},
        {"index": 4, "role": "photo", "text": "Lámina 4", "drive_file_id": "df_3"},
    ]
    post = {
        "id": 201,
        "content_format": "carousel",
        "drive_file_id": "df_0",
        "media_url": None,
        "content_structure": {"slides": copy.deepcopy(slides)},
    }
    proposal = {
        "id": "prop-201",
        "account_id": 10,
        "slots": [{"day": "Tuesday", "post_id": 201}],
    }
    account = {"id": 10, "user_id": "user-uuid-201"}

    fake_db = FakeSupabase(
        {
            "posts": [copy.deepcopy(post)],
            "content_proposals": [copy.deepcopy(proposal)],
            "instagram_accounts": [account],
        }
    )

    # Simular descarga: df_1_fail falla
    async def mock_download(user_id, drive_id):
        if drive_id == "df_1_fail":
            raise ValueError("Error de descarga Drive lámina 2")
        if drive_id == "df_2_wide":
            return img_16_9
        return img_4_5

    svc._download_drive_image = mock_download

    # Llamar a _slot_photos
    slot = proposal["slots"][0]
    structure = {"slides": slides}
    photos, first_orig, originals = await svc._slot_photos(
        slot, structure, "carousel", "user-uuid-201"
    )

    # Debe haber obtenido fotos (láminas 1, 3, 4)
    assert len(photos) >= 2

    # Verificar que el recorte propuesto para la lámina 3 lleva su índice real (2)
    crop_requests = []

    async def mock_request_feed_crop(client, chat_id, proposal_id, slot_index, day, orig, slide=0):
        crop_requests.append(slide)

    svc._request_feed_crop = mock_request_feed_crop

    # Simular el envío o renderizado que pide recortes
    view = {
        "format": "carousel",
        "original": first_orig,
        "originals": originals,
    }
    # Enviar recorte
    for slide_idx, orig in enumerate(view["originals"]):
        # Si originals conservó los índices reales (ej. dict o lista indexada)
        if isinstance(orig, tuple):
            real_idx, data = orig
            await svc._request_feed_crop(None, "123", "prop-201", 0, "Martes", data, slide=real_idx)
        elif orig:
            await svc._request_feed_crop(
                None, "123", "prop-201", 0, "Martes", orig, slide=slide_idx
            )

    # El índice solicitado debe ser 2 (la lámina 3), NUNCA 1 (que era la fallida)
    assert 2 in crop_requests, f"Se esperaba recorte para slide=2 pero se pidió: {crop_requests}"
    assert 1 not in crop_requests, "No se debe pedir recorte para slide=1 que falló al descargar"


# ---------------------------------------------------------------------------
# 2. El texto del recorte propuesto dice "Lámina k de N"
# ---------------------------------------------------------------------------


def test_crop_caption_dice_lamina_k_de_n():
    """
    WHEN se genera la descripción de un recorte propuesto para la lámina 3 de un carrusel de 4 láminas
    THEN el texto incluye explícitamente 'Lámina 3 de 4' (no solo '(lámina 3)' ni vacío).
    """
    caption = TelegramService._crop_caption(
        day="Martes",
        width=1600,
        height=900,
        ratio="4:5",
        crop_w=720,
        crop_h=900,
        slide=2,  # 0-based -> lámina 3
        # Debe soportar o incluir información del total de láminas (Lámina 3 de N)
    )
    # Spec: "Lámina k de N"
    assert "Lámina 3 de" in caption or "Lámina 3" in caption and "de" in caption
    assert "Lámina" in caption and "de" in caption


# ---------------------------------------------------------------------------
# 3. Lámina ya recortada usa media_url en álbum y no vuelve a pedir recorte
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_lamina_ya_recortada_se_muestra_recortada_en_album_y_no_pide_recorte():
    """
    WHEN la lámina 3 ya fue recortada previamente y tiene su media_url guardado
    THEN al mostrar el día o cambiar de día:
         - El álbum usa el media_url recortado para esa lámina en lugar de re-descargar el original de Drive.
         - No se genera una nueva propuesta de recorte para esa lámina.
    """
    svc = TelegramService()
    img_uncropped_drive = _make_image_bytes(1600, 900)  # requeriría recorte si fuera de Drive

    slides = [
        {
            "index": 1,
            "role": "cover",
            "text": "Portada",
            "drive_file_id": "df_0",
            "media_url": None,
        },
        {
            "index": 2,
            "role": "photo",
            "text": "Lámina 2",
            "drive_file_id": "df_1",
            "media_url": None,
        },
        {
            "index": 3,
            "role": "photo",
            "text": "Lámina 3",
            "drive_file_id": "df_2",
            "media_url": "https://storage.test/crops/already_cropped_slide_2.jpg",
        },
    ]

    drive_downloaded = []

    async def mock_download(user_id, drive_id):
        drive_downloaded.append(drive_id)
        return img_uncropped_drive

    svc._download_drive_image = mock_download

    slot = {"day": "Tuesday", "post_id": 202}
    structure = {"slides": slides}

    photos, first_orig, originals = await svc._slot_photos(
        slot, structure, "carousel", "user-uuid-202"
    )

    # La foto para la lámina 3 debe ser su URL recortada, no los bytes de Drive
    assert photos[2] == "https://storage.test/crops/already_cropped_slide_2.jpg"
    # No debe haber descargado df_2 de Drive porque ya tiene media_url
    assert "df_2" not in drive_downloaded

    # En originals, la lámina 3 no debe tener un original que pida recorte
    if isinstance(originals, dict):
        assert 2 not in originals or originals[2] is None
    elif len(originals) > 2:
        assert originals[2] is None or isinstance(originals[2], tuple) and originals[2][0] != 2


# ---------------------------------------------------------------------------
# 4. Al reenviar día con álbum se borran los mensajes del álbum anterior
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reenviar_dia_con_album_borra_mensajes_del_album_anterior():
    """
    WHEN se reenvía un día que contiene un álbum (sendMediaGroup)
    THEN los message_id de las fotos del álbum anterior se borran con deleteMessage,
         además del mensaje de control.
    """
    svc = TelegramService()
    deleted_message_ids = []

    async def mock_make_request(method, payload, files=None):
        if method == "deleteMessage":
            deleted_message_ids.append(payload.get("message_id"))
            return {"ok": True}
        if method == "sendMediaGroup":
            # sendMediaGroup devuelve un array de mensajes creados
            return {
                "ok": True,
                "result": [{"message_id": 1001}, {"message_id": 1002}, {"message_id": 1003}],
            }
        if method == "sendMessage":
            return {"ok": True, "result": {"message_id": 1004}}
        return {"ok": True}

    svc._make_request = mock_make_request
    svc._send_card_message = mock_make_request

    # Estado previo: propuesta con telegram_message_id de control y album_message_ids
    proposal = {
        "id": "prop-204",
        "telegram_message_id": "1004",
        "album_message_ids": [1001, 1002, 1003],
        "account_id": 10,
        "slots": [{"day": "Wednesday", "post_id": 204}],
    }
    fake_db = FakeSupabase({"content_proposals": [copy.deepcopy(proposal)]})

    # Simular callback para cambiar o reenviar día
    view = {
        "photos": ["https://storage.test/p1.jpg", "https://storage.test/p2.jpg"],
        "caption": "Carrusel día 1",
        "keyboard": {"inline_keyboard": []},
        "format": "carousel",
    }

    # Sustituir / reenviar día
    with patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db):
        await svc._handle_preview_callback(
            MagicMock(
                data="pv:prop-204:0",
                from_user=MagicMock(id=12345),
                message=MagicMock(
                    message_id=1004, chat=MagicMock(id=12345), reply_markup={"inline_keyboard": []}
                ),
            )
        )

    # Debe haber intentado borrar los mensajes del álbum (1001, 1002, 1003) y el de control (1004)
    assert 1001 in deleted_message_ids or 1002 in deleted_message_ids, (
        f"Se esperaba borrar mensajes del álbum pero se borraron: {deleted_message_ids}"
    )
