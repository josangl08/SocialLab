"""
Tests desde spec.md y design.md (adversarial-tests) para la comprobación de tamaño
en el control del Editorial (services/hermes/workshops/editorial_workshop.py).

Casos según spec.md, design.md y tasks.md:
1. Post de feed con foto de Drive 3:4 → incidencia con "4:5".
2. Panorámica más ancha que 1.91:1 → incidencia con "1.91:1".
3. Foto ya entre 4:5 y 1.91:1 → sin incidencia.
4. Rotación 90/270 en los metadatos intercambia ancho y alto.
5. Story y reel → no se comprueban; post ya recortado (media_url de Storage, drive_file_id nulo) → no se comprueba.
6. Drive falla o no devuelve medidas → el control termina sin esa incidencia (no lanza).
7. No descarga la imagen (solo metadatos) y hace una sola llamada a Drive por post de feed.
"""

from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from tests.fake_supabase import FakeSupabase


def _make_context(
    post_ids: List[int], user_id: str = "user-1", account_id: int = 1
) -> WorkshopContext:
    return WorkshopContext(
        session_id="sess-control-test",
        account_id=account_id,
        account={
            "id": account_id,
            "user_id": user_id,
            "default_language": "es",
            "primary_timezone": "Europe/Madrid",
        },
        trigger="manual",
        input={},
        metadata={"proposal_id": "prop-123"},
        payloads={
            "produce": {
                "post_ids": post_ids,
            }
        },
    )


def _setup_mock_drive(metadata_map: Dict[str, Optional[Dict[str, Any]]]):
    """Devuelve un mock de Drive cuya llamada files().get(...) devuelve metadatos por fileId."""
    mock_files = MagicMock()

    def _get_call(fileId: str, fields: str = "", **kwargs):
        req = MagicMock()
        # Verificar que solo pide metadatos y no descarga
        assert "imageMediaMetadata" in fields
        metadata = metadata_map.get(fileId)
        if metadata is None:
            req.execute.side_effect = RuntimeError("Drive API error / file not found")
        else:
            req.execute.return_value = {"imageMediaMetadata": metadata} if metadata else {}
        return req

    mock_files.get.side_effect = _get_call
    mock_connector = MagicMock()
    mock_connector.service.files.return_value = mock_files
    return mock_connector, mock_files


@pytest.mark.asyncio
async def test_feed_post_drive_3_4_generates_4_5_issue():
    """Post de feed con foto de Drive 3:4 (ratio 0.75 < 0.8) genera incidencia con '4:5'."""
    post_id = 201
    posts = [
        {
            "id": post_id,
            "content": "Caption válida para el post",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-16T10:00:00Z",
            "drive_file_id": "drive-file-3-4",
            "media_url": None,
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    ctx = _make_context([post_id])

    # 3000 x 4000 = ratio 0.75 -> requiere 4:5
    mock_connector, _ = _setup_mock_drive(
        {"drive-file-3-4": {"width": 3000, "height": 4000, "rotation": 0}}
    )

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        res = await EditorialWorkshop().step_control(ctx)

    pieces = res.payload.get("pieces") or []
    assert len(pieces) == 1
    piece = pieces[0]
    assert any("4:5" in i for i in piece["issues"])
    assert any("La foto no cabe en el feed" in i for i in piece["issues"])


@pytest.mark.asyncio
async def test_feed_post_panoramic_generates_1_91_1_issue():
    """Post de feed panorámico más ancho que 1.91:1 genera incidencia con '1.91:1'."""
    post_id = 202
    posts = [
        {
            "id": post_id,
            "content": "Caption válida para post panorámico",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-16T10:00:00Z",
            "drive_file_id": "drive-file-pano",
            "media_url": None,
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    ctx = _make_context([post_id])

    # 2500 x 1000 = ratio 2.5 > 1.91 -> requiere 1.91:1
    mock_connector, _ = _setup_mock_drive(
        {"drive-file-pano": {"width": 2500, "height": 1000, "rotation": 0}}
    )

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        res = await EditorialWorkshop().step_control(ctx)

    pieces = res.payload.get("pieces") or []
    piece = pieces[0]
    assert any("1.91:1" in i for i in piece["issues"])
    assert any("La foto no cabe en el feed" in i for i in piece["issues"])


@pytest.mark.asyncio
async def test_feed_post_already_compliant_no_size_issue():
    """Post de feed cuya foto ya está entre 4:5 y 1.91:1 no genera incidencia de tamaño."""
    post_id = 203
    posts = [
        {
            "id": post_id,
            "content": "Caption válida cuadrada",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-16T10:00:00Z",
            "drive_file_id": "drive-file-ok",
            "media_url": None,
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    ctx = _make_context([post_id])

    # 1080 x 1080 = 1:1 (entre 0.8 y 1.91)
    mock_connector, _ = _setup_mock_drive(
        {"drive-file-ok": {"width": 1080, "height": 1080, "rotation": 0}}
    )

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        res = await EditorialWorkshop().step_control(ctx)

    pieces = res.payload.get("pieces") or []
    piece = pieces[0]
    assert not any("no cabe en el feed" in i for i in piece["issues"])


@pytest.mark.asyncio
async def test_rotation_swaps_width_and_height():
    """Rotación 90 o 270 en los metadatos intercambia ancho y alto."""
    post_id_90 = 204
    post_id_270 = 205
    posts = [
        {
            "id": post_id_90,
            "content": "Post con foto rotada 90",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-16T10:00:00Z",
            "drive_file_id": "drive-rot-90",
            "media_url": None,
        },
        {
            "id": post_id_270,
            "content": "Post con foto rotada 270",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-17T10:00:00Z",
            "drive_file_id": "drive-rot-270",
            "media_url": None,
        },
    ]
    fake_db = FakeSupabase({"posts": posts})
    ctx = _make_context([post_id_90, post_id_270])

    # width 4000, height 3000 con rotación 90 -> orientada es 3000 x 4000 (ratio 0.75 -> 4:5)
    # width 1000, height 2500 con rotación 270 -> orientada es 2500 x 1000 (ratio 2.5 -> 1.91:1)
    mock_connector, _ = _setup_mock_drive(
        {
            "drive-rot-90": {"width": 4000, "height": 3000, "rotation": 90},
            "drive-rot-270": {"width": 1000, "height": 2500, "rotation": 270},
        }
    )

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        res = await EditorialWorkshop().step_control(ctx)

    pieces = res.payload.get("pieces") or []
    piece_90 = next(p for p in pieces if p["post_id"] == post_id_90)
    assert any("4:5" in i for i in piece_90["issues"])

    piece_270 = next(p for p in pieces if p["post_id"] == post_id_270)
    assert any("1.91:1" in i for i in piece_270["issues"])


@pytest.mark.asyncio
async def test_story_and_reel_are_not_checked_for_size():
    """Story y Reel no se comprueban para recorte de feed, incluso con fotos altas."""
    post_story = 206
    post_reel = 207
    posts = [
        {
            "id": post_story,
            "content": "Story frames",
            "post_type": "story",
            "content_format": "story",
            "scheduled_at": "2026-11-16T10:00:00Z",
            "drive_file_id": "drive-story",
            "media_url": None,
        },
        {
            "id": post_reel,
            "content": "Reel script",
            "post_type": "reel",
            "content_format": "reel",
            "scheduled_at": "2026-11-17T10:00:00Z",
            "drive_file_id": "drive-reel",
            "media_url": None,
        },
    ]
    fake_db = FakeSupabase({"posts": posts})
    ctx = _make_context([post_story, post_reel])

    mock_connector, mock_files = _setup_mock_drive({})

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        res = await EditorialWorkshop().step_control(ctx)

    pieces = res.payload.get("pieces") or []
    for piece in pieces:
        assert not any("no cabe en el feed" in i for i in piece["issues"])

    # No se hicieron llamadas a Drive para story ni reel
    assert mock_files.get.call_count == 0


@pytest.mark.asyncio
async def test_already_cropped_post_is_not_checked():
    """Post ya recortado (con media_url de Storage y drive_file_id nulo) no se comprueba."""
    post_id = 208
    posts = [
        {
            "id": post_id,
            "content": "Post ya recortado previamente",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-16T10:00:00Z",
            "drive_file_id": None,
            "media_url": "https://storage.supabase.co/v1/object/public/telegram/prop_0.jpg",
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    ctx = _make_context([post_id])

    mock_connector, mock_files = _setup_mock_drive({})

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        res = await EditorialWorkshop().step_control(ctx)

    pieces = res.payload.get("pieces") or []
    assert not any("no cabe en el feed" in i for i in pieces[0]["issues"])
    assert mock_files.get.call_count == 0


@pytest.mark.asyncio
async def test_drive_failure_or_missing_metadata_does_not_crash_control():
    """Si Drive falla o no devuelve medidas, el control termina sin esa incidencia (no lanza)."""
    post_id = 209
    posts = [
        {
            "id": post_id,
            "content": "Post con Drive caído",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-16T10:00:00Z",
            "drive_file_id": "drive-failing",
            "media_url": None,
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    ctx = _make_context([post_id])

    # Simular fallo de Drive
    mock_connector, _ = _setup_mock_drive({"drive-failing": None})

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        # No debe lanzar excepción
        res = await EditorialWorkshop().step_control(ctx)

    pieces = res.payload.get("pieces") or []
    assert len(pieces) == 1
    # Termina sin la incidencia de tamaño
    assert not any("no cabe en el feed" in i for i in pieces[0]["issues"])


@pytest.mark.asyncio
async def test_only_metadata_fetched_single_call_per_feed_post():
    """No descarga la imagen (solo metadatos) y hace exactamente una llamada a Drive por post de feed."""
    post_1 = 210
    post_2 = 211
    posts = [
        {
            "id": post_1,
            "content": "Post uno",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-16T10:00:00Z",
            "drive_file_id": "drive-1",
            "media_url": None,
        },
        {
            "id": post_2,
            "content": "Post dos",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-17T10:00:00Z",
            "drive_file_id": "drive-2",
            "media_url": None,
        },
    ]
    fake_db = FakeSupabase({"posts": posts})
    ctx = _make_context([post_1, post_2])

    mock_connector, mock_files = _setup_mock_drive(
        {
            "drive-1": {"width": 1080, "height": 1080, "rotation": 0},
            "drive-2": {"width": 1080, "height": 1350, "rotation": 0},
        }
    )

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        await EditorialWorkshop().step_control(ctx)

    # Exactamente una llamada por post de feed con foto de Drive
    assert mock_files.get.call_count == 2
    # Nunca llama a get_media ni métodos de descarga
    assert not hasattr(mock_files, "get_media") or mock_files.get_media.call_count == 0
