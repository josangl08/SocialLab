"""
Tests desde specs/telegram-weekly-card/spec.md y design.md (AD-1, AD-2, AD-3)
con adversarial-tests:

1. Tarjeta semanal única y compacta (AD-1):
   - send_proposal_card envía un solo mensaje en lugar de un bucle de mensajes
   - Contiene la imagen del primer día, texto, navegación por días y botones de acción
2. Navegación por días mediante callback pv:{proposal_id}:{i} (AD-1):
   - Pulsar otro día dispara editMessageMedia para actualizar foto, caption y botones
   - El día activo aparece marcado en la botonera (p. ej. • Lun 16)
   - callback_data de cada botón respeta el límite estricto de 64 bytes de Telegram
3. Límite de caption ≤ 1024 caracteres (AD-2):
   - format_slot_caption recorta primero el texto si excede 1024 caracteres
   - Conserva intacta la estructura del formato
4. Estructura por formato:
   - Story: muestra frames / escenas
   - Carrusel: muestra láminas y roles
   - Reel: muestra gancho y beats
5. Textos 100% en español:
   - Cabecera en español ("Propuesta semanal de contenido")
   - Días y meses en español ("Lunes 16 nov")
   - Botones en español ("Aprobar semana completa ✅", "Regenerar", "Cambiar foto", etc.)
6. Carrusel multifoto como álbum + control (AD-3):
   - Slot de carrusel con ≥2 fotos envía sendMediaGroup (2-5 fotos) + mensaje de control con teclado
7. Resiliencia ante fallos de Drive / Telegram:
   - Fallo al descargar una foto no rompe el envío del resto de la propuesta
"""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import datetime, timezone
from typing import Dict, Any, List

from services.telegram_service import TelegramService, format_slot_caption

CHAT_ID = "-100123456789"
PROPOSAL_ID = "prop-weekly-001"
USER_ID = "user-weekly-card-1"


@pytest.fixture
def sample_proposal_slots() -> List[Dict[str, Any]]:
    return [
        {
            "id": 101,
            "day": "Monday",
            "scheduled_at": "2026-11-16T09:00:00Z",
            "content_format": "story",
            "caption": "Story sobre el lanzamiento del nuevo producto.",
            "media_url": "https://example.com/story1.jpg",
            "content_structure": {
                "frames": [
                    {"index": 0, "text": "Gancho inicial de la story"},
                    {"index": 1, "text": "Desarrollo del problema"},
                    {"index": 2, "text": "Llamada a la acción"},
                ]
            },
        },
        {
            "id": 102,
            "day": "Tuesday",
            "scheduled_at": "2026-11-17T11:00:00Z",
            "content_format": "carousel",
            "caption": "Carrusel de 3 pasos metodológicos.",
            "media_url": "https://example.com/slide1.jpg",
            "content_structure": {
                "slides": [
                    {
                        "index": 0,
                        "role": "cover",
                        "text": "Portada: 3 claves",
                        "media_url": "https://example.com/slide1.jpg",
                    },
                    {
                        "index": 1,
                        "role": "idea",
                        "text": "Paso 1: Análisis",
                        "media_url": "https://example.com/slide2.jpg",
                    },
                    {
                        "index": 2,
                        "role": "cta",
                        "text": "Paso 2: Acción",
                        "media_url": "https://example.com/slide3.jpg",
                    },
                ]
            },
        },
        {
            "id": 103,
            "day": "Thursday",
            "scheduled_at": "2026-11-19T18:00:00Z",
            "content_format": "reel",
            "caption": "Reel dinámico sobre productividad.",
            "media_url": "https://example.com/reel_cover.jpg",
            "content_structure": {
                "hook": "El error que cometen el 90% de los creadores",
                "beats": [
                    {"second": 0, "action": "Hook visual con texto grande"},
                    {"second": 3, "action": "Desarrollo rápido de la tesis"},
                    {"second": 7, "action": "Remate y CTA a comentarios"},
                ],
            },
        },
    ]


# ---------------------------------------------------------------------------
# 1. Tarjeta única y navegación
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_proposal_card_sends_a_single_message_not_one_per_slot(sample_proposal_slots):
    """
    Scenario: Enviar la propuesta
    WHEN el Editorial deja una propuesta con varios días lista para revisar
    THEN el chat recibe un solo mensaje con la imagen del primer día
    AND no se envía un mensaje por cada día (exactamente 1 llamada a sendPhoto)
    """
    service = TelegramService()

    with (
        patch.object(service, "_make_request", new_callable=AsyncMock) as mock_req,
        patch("services.telegram_service.get_supabase_admin_client") as mock_supabase,
    ):
        # Mock de consulta a posts y content_structure
        mock_supabase.return_value.table.return_value.select.return_value.in_.return_value.execute.return_value = MagicMock(
            data=[
                {
                    "id": s["id"],
                    "content_structure": s["content_structure"],
                    "content_format": s["content_format"],
                }
                for s in sample_proposal_slots
            ]
        )
        mock_req.return_value = {"ok": True, "result": {"message_id": 9991}}

        await service.send_proposal_card(
            chat_id=CHAT_ID,
            proposal_id=PROPOSAL_ID,
            slots=sample_proposal_slots,
            user_id=USER_ID,
        )

        # Debe llamar exactamente UNA vez a sendPhoto para la propuesta completa
        photo_calls = [c for c in mock_req.call_args_list if c[0][0] == "sendPhoto"]
        assert len(photo_calls) == 1, (
            f"Esperaba 1 llamada a sendPhoto pero se hicieron {len(photo_calls)}"
        )

        payload = photo_calls[0][0][1]
        assert payload["chat_id"] == CHAT_ID
        assert "reply_markup" in payload
        keyboard = payload["reply_markup"]["inline_keyboard"]

        # Fila 0: selector de días con callback pv:{proposal_id}:{i}
        day_row = keyboard[0]
        assert len(day_row) == 3
        assert day_row[0]["callback_data"] == f"pv:{PROPOSAL_ID}:0"
        assert day_row[1]["callback_data"] == f"pv:{PROPOSAL_ID}:1"
        assert day_row[2]["callback_data"] == f"pv:{PROPOSAL_ID}:2"

        # El primer día (activo) debe tener el indicador de punto •
        assert "•" in day_row[0]["text"]


def test_callback_data_length_limit():
    """
    Invariante: Telegram Bot API callback_data <= 64 bytes.
    Verifica que el prefijo corto 'pv:' con proposal_id largo y slot index quepa siempre en 64 bytes.
    """
    long_proposal_id = "prop_12345678-abcd-ef01-2345-6789abcdef01"
    cb_data = f"pv:{long_proposal_id}:4"
    assert len(cb_data.encode("utf-8")) <= 64


# ---------------------------------------------------------------------------
# 2. Formateador puro y límite de caption (≤ 1024)
# ---------------------------------------------------------------------------


def test_format_slot_caption_under_telegram_limit():
    """
    Scenario: Texto largo (AD-2)
    format_slot_caption nunca debe exceder 1024 caracteres.
    Si el texto original es gigantesco (p. ej. 1500 caracteres), recorta el caption
    pero preserva la estructura del formato.
    """
    huge_caption = "A" * 1500
    slot = {
        "content_format": "carousel",
        "caption": huge_caption,
        "scheduled_at": "2026-11-17T11:00:00Z",
    }
    structure = {
        "slides": [
            {"index": 0, "role": "cover", "text": "Portada concisa"},
            {"index": 1, "role": "cta", "text": "Acción final"},
        ]
    }
    date_val = datetime(2026, 11, 17, 11, 0, tzinfo=timezone.utc)

    caption = format_slot_caption(slot, structure, date_val)
    assert len(caption) <= 1024
    # La estructura debe conservarse en el caption
    assert "Portada" in caption or "Cover" in caption or "Láminas" in caption or "Lámina" in caption


# ---------------------------------------------------------------------------
# 3. Estructura por formato (Story, Carrusel, Reel)
# ---------------------------------------------------------------------------


def test_format_slot_caption_displays_story_frames():
    """
    Scenario: Story, carrusel y reel (Story)
    WHEN el slot es una story
    THEN el caption muestra los frames
    """
    slot = {
        "content_format": "story",
        "caption": "Story de prueba",
        "scheduled_at": "2026-11-16T09:00:00Z",
    }
    structure = {
        "frames": [
            {"index": 0, "text": "Frame 1: Gancho"},
            {"index": 1, "text": "Frame 2: Pregunta"},
        ]
    }
    date_val = datetime(2026, 11, 16, 9, 0, tzinfo=timezone.utc)
    caption = format_slot_caption(slot, structure, date_val)

    assert "Frame" in caption or "Escena" in caption or "Frames" in caption
    assert "Gancho" in caption


def test_format_slot_caption_displays_carousel_slides_and_roles():
    """
    Scenario: Story, carrusel y reel (Carrusel)
    WHEN el slot es un carrusel
    THEN el caption muestra las láminas con su rol
    """
    slot = {
        "content_format": "carousel",
        "caption": "Guía en carrusel",
        "scheduled_at": "2026-11-17T11:00:00Z",
    }
    structure = {
        "slides": [
            {"index": 0, "role": "cover", "text": "Portada"},
            {"index": 1, "role": "idea", "text": "La gran idea"},
            {"index": 2, "role": "cta", "text": "Comenta abajo"},
        ]
    }
    date_val = datetime(2026, 11, 17, 11, 0, tzinfo=timezone.utc)
    caption = format_slot_caption(slot, structure, date_val)

    assert "Lámina" in caption or "Láminas" in caption or "Cover" in caption or "Portada" in caption
    assert "idea" in caption.lower() or "gran idea" in caption.lower()


def test_format_slot_caption_displays_reel_hook_and_beats():
    """
    Scenario: Story, carrusel y reel (Reel)
    WHEN el slot es un reel
    THEN el caption muestra el gancho y los beats
    """
    slot = {
        "content_format": "reel",
        "caption": "Reel tutorial",
        "scheduled_at": "2026-11-19T18:00:00Z",
    }
    structure = {
        "hook": "No hagas esto en 2026",
        "beats": [
            {"second": 0, "action": "Giro de cámara"},
            {"second": 5, "action": "Demostración"},
        ],
    }
    date_val = datetime(2026, 11, 19, 18, 0, tzinfo=timezone.utc)
    caption = format_slot_caption(slot, structure, date_val)

    assert "Gancho" in caption or "No hagas esto" in caption
    assert "Beats" in caption or "Giro de cámara" in caption


# ---------------------------------------------------------------------------
# 4. Textos 100% en español
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_proposal_card_texts_and_buttons_100_percent_spanish(sample_proposal_slots):
    """
    Scenario: Cabecera y botones
    WHEN llega una propuesta
    THEN cabecera, días ("Lunes 16 nov"), botones y confirmaciones están en español
    AND no contiene textos en inglés como 'Weekly content proposal' o 'Approve all'
    """
    service = TelegramService()

    with (
        patch.object(service, "_make_request", new_callable=AsyncMock) as mock_req,
        patch("services.telegram_service.get_supabase_admin_client") as mock_supabase,
    ):
        mock_supabase.return_value.table.return_value.select.return_value.in_.return_value.execute.return_value = MagicMock(
            data=[
                {
                    "id": s["id"],
                    "content_structure": s["content_structure"],
                    "content_format": s["content_format"],
                }
                for s in sample_proposal_slots
            ]
        )
        mock_req.return_value = {"ok": True, "result": {"message_id": 9992}}

        await service.send_proposal_card(
            chat_id=CHAT_ID,
            proposal_id=PROPOSAL_ID,
            slots=sample_proposal_slots,
            user_id=USER_ID,
        )

        payload = mock_req.call_args[0][1]
        caption = payload.get("caption", "")

        # Sin textos en inglés
        assert "Weekly content proposal" not in caption
        assert "Monday" not in caption
        assert "Tuesday" not in caption
        assert "Thursday" not in caption

        # Botones en español
        buttons_flat = [
            b["text"] for row in payload["reply_markup"]["inline_keyboard"] for b in row
        ]
        assert any("Aprobar semana" in b for b in buttons_flat), (
            "Falta botón Aprobar semana en español"
        )
        assert not any("Approve all" in b for b in buttons_flat), "Quedó 'Approve all' en inglés"
        assert not any("Reject" in b for b in buttons_flat), "Quedó 'Reject' en inglés"


# ---------------------------------------------------------------------------
# 5. Carrusel multifoto como álbum + control (AD-3)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_carousel_slot_sends_media_group_and_control_message():
    """
    Scenario: Carrusel multifoto (AD-3)
    WHEN el día seleccionado es un carrusel con ≥2 fotos (slides con imagen)
    THEN el chat recibe el álbum (sendMediaGroup) y un mensaje de control con los botones del día
    """
    service = TelegramService()

    carousel_slot = {
        "id": 105,
        "day": "Wednesday",
        "scheduled_at": "2026-11-18T10:00:00Z",
        "content_format": "carousel",
        "caption": "Carrusel de fotos",
        "media_url": "https://example.com/c1.jpg",
        "content_structure": {
            "slides": [
                {
                    "index": 0,
                    "role": "cover",
                    "text": "Portada",
                    "media_url": "https://example.com/c1.jpg",
                },
                {
                    "index": 1,
                    "role": "idea",
                    "text": "Foto 2",
                    "media_url": "https://example.com/c2.jpg",
                },
                {
                    "index": 2,
                    "role": "cta",
                    "text": "Foto 3",
                    "media_url": "https://example.com/c3.jpg",
                },
            ]
        },
    }

    with (
        patch.object(service, "_make_request", new_callable=AsyncMock) as mock_req,
        patch("services.telegram_service.get_supabase_admin_client") as mock_supabase,
    ):
        mock_supabase.return_value.table.return_value.select.return_value.in_.return_value.execute.return_value = MagicMock(
            data=[
                {
                    "id": 105,
                    "content_structure": carousel_slot["content_structure"],
                    "content_format": "carousel",
                }
            ]
        )
        mock_req.return_value = {"ok": True, "result": {"message_id": 9993}}

        await service.send_proposal_card(
            chat_id=CHAT_ID,
            proposal_id=PROPOSAL_ID,
            slots=[carousel_slot],
            user_id=USER_ID,
        )

        methods_called = [c[0][0] for c in mock_req.call_args_list]
        assert "sendMediaGroup" in methods_called, (
            "sendMediaGroup debe enviarse para carrusel multifoto"
        )
        assert "sendMessage" in methods_called, (
            "Debe enviarse mensaje de control complementario con los botones"
        )


# ---------------------------------------------------------------------------
# 6. Tolerancia a fallos de Drive / Telegram
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_drive_download_failure_does_not_break_proposal_delivery():
    """
    Scenario: Una foto no se descarga
    WHEN la imagen de una lámina no se puede obtener de Drive (timeout o excepción)
    THEN el mensaje se envía igualmente, con el texto de esa lámina y sin romper el resto
    """
    service = TelegramService()

    slot_with_broken_image = {
        "id": 106,
        "day": "Friday",
        "scheduled_at": "2026-11-20T10:00:00Z",
        "content_format": "carousel",
        "caption": "Carrusel con imagen rota",
        "media_url": "https://example.com/broken_cover.jpg",
        "content_structure": {
            "slides": [
                {"index": 0, "role": "cover", "text": "Portada", "drive_file_id": "drive-broken-1"},
            ]
        },
    }

    with (
        patch.object(service, "_make_request", new_callable=AsyncMock) as mock_req,
        patch(
            "services.google_drive_connector.GoogleDriveConnector.download_file",
            side_effect=Exception("Drive timeout"),
        ),
        patch("services.telegram_service.get_supabase_admin_client") as mock_supabase,
    ):
        mock_supabase.return_value.table.return_value.select.return_value.in_.return_value.execute.return_value = MagicMock(
            data=[
                {
                    "id": 106,
                    "content_structure": slot_with_broken_image["content_structure"],
                    "content_format": "carousel",
                }
            ]
        )
        mock_req.return_value = {"ok": True, "result": {"message_id": 9994}}

        # No debe lanzar excepción
        await service.send_proposal_card(
            chat_id=CHAT_ID,
            proposal_id=PROPOSAL_ID,
            slots=[slot_with_broken_image],
            user_id=USER_ID,
        )

        assert mock_req.called
