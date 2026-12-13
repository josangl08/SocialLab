"""
Tests desde specs/carousel-multiphoto/spec.md y design.md (AD-8, AD-9, AD-10)
con adversarial-tests:

1. _structure_for_format en backend/mcp/supabase_server.py:
   - Para formato 'carousel', conserva drive_file_id, media_url y crop_anchor en cada elemento de slides
   - Rechaza carruseles con >5 láminas (límite duro de 5 fotos) con error claro
   - Rechaza carruseles con <2 láminas (carrusel requiere 2 a 5 láminas)
2. resolve_publish_type en backend/services/publisher/instagram_publisher.py:
   - content_format == 'carousel' con ≥2 láminas con imagen devuelve is_carousel=True y carousel_children con URLs en orden
   - content_format == 'carousel' con <2 láminas con imagen falla con ValueError claro (sin degradar)
3. Publicación idempotente:
   - Re-ejecutar publish_post_job sobre un carrusel ya publicado no genera duplicado en Instagram
4. Recorte por slide_index (AD-10):
   - crop_post / crop_post_image con slide_index recorta solo la lámina correspondiente en content_structure.slides
   - Conserva intacta la portada y las demás láminas
   - slide_index fuera de rango (índice negativo o >= len(slides)) devuelve 422
   - Ruta en Storage idempotente: posts/{post_id}/slide_{idx}.jpg (sobrescribe en lugar de acumular)
"""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from typing import Dict, Any, List

from mcp.supabase_server import _structure_for_format
from services.publisher.instagram_publisher import resolve_publish_type
from services.scheduler.post_scheduler import publish_post_job


# ---------------------------------------------------------------------------
# 1. _structure_for_format (persistencia de recursos en slides y validación 2-5)
# ---------------------------------------------------------------------------


def test_structure_for_format_carousel_preserves_drive_file_id_media_url_and_anchor():
    """
    Scenario: Voz profesional / Voz personal (AD-8)
    _structure_for_format debe conservar drive_file_id, media_url y crop_anchor
    en cada una de las láminas de slides.
    """
    input_structure = {
        "slides": [
            {
                "index": 0,
                "role": "cover",
                "text": "Portada del carrusel",
                "drive_file_id": "drive-file-001",
                "media_url": "https://storage.example.com/slide_0.jpg",
                "crop_anchor": 0.5,
            },
            {
                "index": 1,
                "role": "idea",
                "text": "Segunda lámina explicativa",
                "drive_file_id": "drive-file-002",
                "media_url": "https://storage.example.com/slide_1.jpg",
                "crop_anchor": 0.7,
            },
            {
                "index": 2,
                "role": "cta",
                "text": "Llamada a la acción",
                "drive_file_id": "drive-file-003",
                "media_url": "https://storage.example.com/slide_2.jpg",
                "crop_anchor": 0.3,
            },
        ]
    }

    result = _structure_for_format("carousel", input_structure)
    assert result is not None
    slides = result.get("slides")
    assert len(slides) == 3

    assert slides[0]["drive_file_id"] == "drive-file-001"
    assert slides[0]["media_url"] == "https://storage.example.com/slide_0.jpg"
    assert slides[0]["crop_anchor"] == 0.5

    assert slides[1]["drive_file_id"] == "drive-file-002"
    assert slides[1]["media_url"] == "https://storage.example.com/slide_1.jpg"

    assert slides[2]["drive_file_id"] == "drive-file-003"
    assert slides[2]["media_url"] == "https://storage.example.com/slide_2.jpg"


def test_structure_for_format_carousel_rejects_more_than_5_slides():
    """
    Scenario: Más de 5 fotos
    WHEN se intenta guardar un carrusel con más de 5 fotos
    THEN se rechaza con un error claro (límite duro de 5 fotos).
    """
    too_many_slides = {
        "slides": [
            {"index": i, "role": "idea", "text": f"Lámina {i}", "drive_file_id": f"drive-{i}"}
            for i in range(6)  # 6 láminas > 5
        ]
    }
    with pytest.raises(ValueError) as exc_info:
        _structure_for_format("carousel", too_many_slides)
    assert (
        "5" in str(exc_info.value)
        or "máximo" in str(exc_info.value).lower()
        or "limit" in str(exc_info.value).lower()
    )


def test_structure_for_format_carousel_rejects_fewer_than_2_slides():
    """
    Invariante: Un carrusel requiere entre 2 y 5 láminas.
    """
    too_few_slides = {
        "slides": [
            {"index": 0, "role": "cover", "text": "Única lámina", "drive_file_id": "drive-0"}
        ]
    }
    with pytest.raises(ValueError):
        _structure_for_format("carousel", too_few_slides)


# ---------------------------------------------------------------------------
# 2. resolve_publish_type para carruseles
# ---------------------------------------------------------------------------


def test_resolve_publish_type_carousel_with_two_or_more_images():
    """
    Scenario: Publicar (AD-9)
    WHEN llega la hora de un carrusel con 2 o más láminas con imagen
    THEN resolve_publish_type devuelve is_carousel=True y carousel_children con las URLs en orden
    """
    post_data = {
        "content_format": "carousel",
        "caption": "Carrusel de fotos",
        "media_url": "https://storage.example.com/cover.jpg",
        "content_structure": {
            "slides": [
                {"index": 0, "media_url": "https://storage.example.com/slide_0.jpg"},
                {"index": 1, "media_url": "https://storage.example.com/slide_1.jpg"},
                {"index": 2, "media_url": "https://storage.example.com/slide_2.jpg"},
            ]
        },
    }

    publish_args = resolve_publish_type(post_data)
    assert publish_args.get("is_carousel") is True
    children = publish_args.get("carousel_children")
    assert isinstance(children, list)
    assert len(children) == 3
    assert children[0] == "https://storage.example.com/slide_0.jpg"
    assert children[1] == "https://storage.example.com/slide_1.jpg"
    assert children[2] == "https://storage.example.com/slide_2.jpg"


def test_resolve_publish_type_carousel_with_fewer_than_two_images_raises_error():
    """
    Scenario: Láminas sin imagen (AD-5)
    WHEN el carrusel tiene menos de 2 láminas con imagen
    THEN resolve_publish_type falla con ValueError claro (no degrada a FEED).
    """
    post_data = {
        "content_format": "carousel",
        "caption": "Carrusel con solo texto y una portada",
        "media_url": "https://storage.example.com/cover.jpg",
        "content_structure": {
            "slides": [
                {"index": 0, "media_url": "https://storage.example.com/slide_0.jpg"},
                {"index": 1, "media_url": None, "text": "Lámina solo texto"},
                {"index": 2, "media_url": None, "text": "Otra lámina sin foto"},
            ]
        },
    }

    with pytest.raises(ValueError) as exc_info:
        resolve_publish_type(post_data)

    msg = str(exc_info.value).lower()
    assert "carrusel" in msg
    assert "2" in msg and "5" in msg


# ---------------------------------------------------------------------------
# 3. Publicación idempotente al re-ejecutar el trabajo
# ---------------------------------------------------------------------------


def test_publish_post_job_idempotent_on_rerun_for_carousel():
    """
    Scenario: Reintento del trabajo
    WHEN el trabajo de publicación se ejecuta de nuevo sobre un carrusel ya publicado (o con instagram_post_id)
    THEN no se publica un duplicado en Instagram
    """
    post_id = 9988

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client") as mock_db,
        patch(
            "services.publisher.instagram_publisher.InstagramPublisher.publish_post",
            new_callable=AsyncMock,
        ) as mock_pub,
    ):
        # Simula post que ya tiene instagram_post_id
        mock_db.return_value.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value = MagicMock(
            data={
                "id": post_id,
                "status": "published",
                "instagram_post_id": "ig-post-already-published-12345",
                "content_format": "carousel",
                "caption": "Ya publicado",
                "instagram_account_id": 1,
            }
        )

        publish_post_job(post_id)

        # No debe haber llamado a la API de publicación de Instagram
        mock_pub.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Recorte por slide_index (AD-10)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crop_post_by_slide_index_modifies_only_target_slide():
    """
    Scenario: Recortar una lámina (AD-10)
    WHEN el usuario recorta la lámina 2 (0-indexed: la tercera lámina)
    THEN solo cambia la imagen de esa lámina; la portada y las demás láminas no cambian.
    """
    from services.hermes.workshops import review_slot_service

    post_id = 444
    session_id = "sess-crop-1"
    proposal_id = "prop-crop-1"
    user_id = "user-crop-1"

    original_slides = [
        {
            "index": 0,
            "role": "cover",
            "media_url": "https://storage.example.com/cover.jpg",
            "crop_anchor": 0.5,
        },
        {
            "index": 1,
            "role": "idea",
            "media_url": "https://storage.example.com/slide_1.jpg",
            "crop_anchor": 0.5,
        },
        {
            "index": 2,
            "role": "cta",
            "drive_file_id": "drive-slide-2",
            "media_url": "https://storage.example.com/slide_2.jpg",
            "crop_anchor": 0.5,
        },
    ]

    mock_supabase = MagicMock()
    mock_post_row = {
        "id": post_id,
        "user_id": user_id,
        "media_url": "https://storage.example.com/cover.jpg",
        "content_format": "carousel",
        "content_structure": {"slides": [dict(s) for s in original_slides]},
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[mock_post_row])
    )

    with (
        patch(
            "services.hermes.workshops.review_slot_service._apply_crop", new_callable=AsyncMock
        ) as mock_apply,
        patch(
            "services.hermes.workshops.review_slot_service._upload_crop_to_storage",
            new_callable=AsyncMock,
        ) as mock_upload,
        patch(
            "services.telegram_service.TelegramService._download_drive_image",
            new=AsyncMock(return_value=b"original-slide-2"),
        ) as mock_download,
    ):
        mock_apply.return_value = b"cropped_jpeg_bytes"
        mock_upload.return_value = f"https://storage.example.com/posts/{post_id}/slide_2.jpg"

        result = await review_slot_service.crop_post(
            mock_supabase,
            session_id=session_id,
            proposal_id=proposal_id,
            post_id=post_id,
            anchor=0.8,
            user_id=user_id,
            slide_index=2,
        )

        # La ruta en Storage debe ser fija e idempotente: posts/{post_id}/slide_2.jpg
        upload_path = mock_upload.call_args[0][1]
        assert f"posts/{post_id}/slide_2.jpg" in upload_path

        # La llamada a DB update debe actualizar solo la lámina 2
        update_calls = mock_supabase.table.return_value.update.call_args_list
        assert len(update_calls) > 0
        updated_structure = update_calls[0][0][0].get("content_structure")
        updated_slides = updated_structure.get("slides")

        # Portada y lámina 1 permanecen intactas
        assert updated_slides[0]["media_url"] == "https://storage.example.com/cover.jpg"
        assert updated_slides[1]["media_url"] == "https://storage.example.com/slide_1.jpg"

        # Lámina 2 fue actualizada
        assert (
            updated_slides[2]["media_url"]
            == f"https://storage.example.com/posts/{post_id}/slide_2.jpg"
        )
        assert updated_slides[2]["crop_anchor"] == 0.8

        # Se recorta el original de Drive de esa lámina, no unos bytes de relleno
        assert mock_download.await_args.args[-1] == "drive-slide-2"
        assert mock_apply.await_args.args[0] == b"original-slide-2"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "slide, download",
    [
        (
            {"index": 1, "role": "idea", "media_url": "https://storage.example.com/slide_1.jpg"},
            None,
        ),
        ({"index": 1, "role": "idea", "drive_file_id": "drive-roto"}, None),
    ],
)
async def test_crop_post_slide_without_drive_original_fails_clearly_without_uploading(
    slide, download
):
    """
    Scenario: Recortar una lámina sin foto original disponible
    WHEN la lámina no tiene original de Drive (o no se puede descargar)
    THEN el recorte falla con un error claro y no se sube ni se guarda nada
    (nunca se recortan bytes inventados).
    """
    from services.hermes.workshops import review_slot_service

    mock_supabase = MagicMock()
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(
            data=[
                {
                    "id": 446,
                    "content_format": "carousel",
                    "content_structure": {
                        "slides": [
                            {
                                "index": 0,
                                "role": "cover",
                                "media_url": "https://storage.example.com/cover.jpg",
                            },
                            dict(slide),
                        ]
                    },
                }
            ]
        )
    )

    with (
        patch(
            "services.hermes.workshops.review_slot_service._upload_crop_to_storage",
            new_callable=AsyncMock,
        ) as mock_upload,
        patch(
            "services.telegram_service.TelegramService._download_drive_image",
            new=AsyncMock(return_value=download),
        ),
    ):
        with pytest.raises(review_slot_service.SlotNotFound):
            await review_slot_service.crop_post(
                mock_supabase,
                session_id="s",
                proposal_id="p",
                post_id=446,
                anchor=0.5,
                user_id="u",
                slide_index=1,
            )

    mock_upload.assert_not_called()
    mock_supabase.table.return_value.update.assert_not_called()


@pytest.mark.asyncio
async def test_crop_post_with_slide_index_out_of_range_raises_error():
    """
    WHEN slide_index está fuera de rango (p. ej. índice 5 con solo 3 láminas)
    THEN la operación falla con error de validación (422 / BadRequest).
    """
    from services.hermes.workshops import review_slot_service

    post_id = 445
    mock_supabase = MagicMock()
    mock_post_row = {
        "id": post_id,
        "user_id": "user-crop-2",
        "content_format": "carousel",
        "content_structure": {
            "slides": [
                {"index": 0, "media_url": "https://example.com/0.jpg"},
                {"index": 1, "media_url": "https://example.com/1.jpg"},
            ]
        },
    }
    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[mock_post_row])
    )

    with pytest.raises(review_slot_service.SlotBadRequest):
        await review_slot_service.crop_post(
            mock_supabase,
            session_id="sess-crop-2",
            proposal_id="prop-crop-2",
            post_id=post_id,
            anchor=0.5,
            user_id="user-crop-2",
            slide_index=5,  # Fuera de rango
        )
