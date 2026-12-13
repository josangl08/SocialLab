"""
Tests adversariales desde specs/carousel-multiphoto/spec.md y design.md (AD-3)
para el control del Editorial en carruseles (editorial_workshop.step_control y _feed_size_issues).

Escenarios cubiertos:
- Carrusel con 1 lámina con foto -> incidencia «necesita entre 2 y 5» (aviso, no bloqueo).
- Carrusel con 6 láminas con foto -> incidencia «necesita entre 2 y 5».
- Carrusel válido (2-5 láminas con foto y proporción válida) -> sin incidencias de carrusel.
- Lámina 3 que no cabe en el feed (Drive simulado 4:5 y 1.91:1) -> incidencia nombra lámina 3 y tamaño.
- Lámina que ya tiene media_url no consulta metadatos de Drive.
- Drive caído -> no lanza excepción ni añade incidencia de tamaño.
- Posts no-carrusel (post, reel, story) mantienen el comportamiento actual sin cambios.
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
        session_id="sess-carousel-control",
        account_id=account_id,
        account={
            "id": account_id,
            "user_id": user_id,
            "default_language": "es",
            "primary_timezone": "Europe/Madrid",
        },
        trigger="manual",
        input={},
        metadata={"proposal_id": "prop-ctrl-1"},
        payloads={"produce": {"post_ids": post_ids}},
    )


def _setup_mock_drive(metadata_map: Dict[str, Optional[Dict[str, Any]]]):
    mock_files = MagicMock()

    def _get_call(fileId: str, fields: str = "", **kwargs):
        req = MagicMock()
        assert "imageMediaMetadata" in fields
        metadata = metadata_map.get(fileId)
        if metadata is None:
            req.execute.side_effect = RuntimeError("Drive API error")
        else:
            req.execute.return_value = {"imageMediaMetadata": metadata}
        return req

    mock_files.get.side_effect = _get_call
    mock_connector = MagicMock()
    mock_connector.service.files.return_value = mock_files
    return mock_connector, mock_files


@pytest.mark.asyncio
async def test_control_carousel_with_1_photo_slide_flags_count_issue():
    """
    Scenario: Carrusel con una sola foto
    WHEN el control revisa un carrusel con una sola lámina con foto
    THEN marca la pieza con la incidencia «necesita entre 2 y 5 fotos» (sin bloquear).
    """
    post_id = 301
    posts = [
        {
            "id": post_id,
            "content": "Caption válida para el carrusel de prueba",
            "post_type": "carousel",
            "content_format": "carousel",
            "scheduled_at": "2026-11-25T10:00:00Z",
            "drive_file_id": "d-1",
            "media_url": None,
            "content_structure": {
                "slides": [
                    {"index": 0, "role": "cover", "drive_file_id": "d-1", "text": "Portada"},
                    {"index": 1, "role": "idea", "text": "Solo texto sin foto"},
                    {"index": 2, "role": "cta", "text": "Otra sin foto"},
                ]
            },
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    mock_connector, _ = _setup_mock_drive({"d-1": {"width": 1080, "height": 1080, "rotation": 0}})

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        res = await EditorialWorkshop().step_control(_make_context([post_id]))

    piece = res.payload["pieces"][0]
    assert any("necesita entre 2 y 5" in i.lower() for i in piece["issues"])
    assert any("1" in i and "necesita entre 2 y 5" in i.lower() for i in piece["issues"])
    assert any(str(post_id) in i and "necesita entre 2 y 5" in i.lower() for i in res.issues)


@pytest.mark.asyncio
async def test_control_carousel_with_6_photo_slides_flags_count_issue():
    """
    Invariante: un carrusel con más de 5 láminas con foto también genera incidencia.
    """
    post_id = 302
    slides = [
        {"index": i, "role": "idea", "drive_file_id": f"d-{i}", "text": f"Lámina {i + 1}"}
        for i in range(6)
    ]
    posts = [
        {
            "id": post_id,
            "content": "Caption válida para carrusel largo",
            "post_type": "carousel",
            "content_format": "carousel",
            "scheduled_at": "2026-11-25T10:00:00Z",
            "drive_file_id": "d-0",
            "media_url": None,
            "content_structure": {"slides": slides},
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    meta = {f"d-{i}": {"width": 1080, "height": 1080, "rotation": 0} for i in range(6)}
    mock_connector, _ = _setup_mock_drive(meta)

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        res = await EditorialWorkshop().step_control(_make_context([post_id]))

    piece = res.payload["pieces"][0]
    assert any("6" in i and "necesita entre 2 y 5" in i.lower() for i in piece["issues"])


@pytest.mark.asyncio
async def test_control_carousel_with_3_valid_photos_has_no_carousel_or_size_issues():
    """
    Carrusel con 3 láminas con foto válidas (1080x1080) no genera incidencias de cantidad ni tamaño.
    """
    post_id = 303
    posts = [
        {
            "id": post_id,
            "content": "Caption válida para carrusel correcto",
            "post_type": "carousel",
            "content_format": "carousel",
            "scheduled_at": "2026-11-25T10:00:00Z",
            "drive_file_id": "ok-1",
            "media_url": None,
            "content_structure": {
                "slides": [
                    {"index": 0, "drive_file_id": "ok-1"},
                    {"index": 1, "drive_file_id": "ok-2"},
                    {"index": 2, "media_url": "https://storage.test/ok3.jpg"},
                ]
            },
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    mock_connector, mock_files = _setup_mock_drive(
        {
            "ok-1": {"width": 1080, "height": 1080, "rotation": 0},
            "ok-2": {"width": 1080, "height": 1350, "rotation": 0},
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
        res = await EditorialWorkshop().step_control(_make_context([post_id]))

    piece = res.payload["pieces"][0]
    assert not any("necesita entre 2 y 5" in i.lower() for i in piece["issues"])
    assert not any("no cabe en el feed" in i.lower() for i in piece["issues"])
    # Lámina 3 ya tiene media_url: no se consulta Drive para ella
    queried_ids = {call.kwargs["fileId"] for call in mock_files.get.call_args_list}
    assert "ok-2" in queried_ids
    assert len(queried_ids) <= 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "dims,expected_ratio",
    [
        ({"width": 3000, "height": 4000, "rotation": 0}, "4:5"),
        ({"width": 2500, "height": 1000, "rotation": 0}, "1.91:1"),
    ],
)
async def test_control_carousel_slide_3_out_of_feed_ratio_names_slide_and_target(
    dims, expected_ratio
):
    """
    Scenario: Lámina que no cabe en el feed
    WHEN la foto de la lámina 3 no está entre 4:5 y 1.91:1
    THEN la incidencia nombra la lámina 3 y el tamaño al que recortarla.
    """
    post_id = 304
    posts = [
        {
            "id": post_id,
            "content": "Caption válida para carrusel con lámina 3 fuera de ratio",
            "post_type": "carousel",
            "content_format": "carousel",
            "scheduled_at": "2026-11-25T10:00:00Z",
            "drive_file_id": "s-1",
            "media_url": None,
            "content_structure": {
                "slides": [
                    {"index": 0, "drive_file_id": "s-1"},
                    {"index": 1, "drive_file_id": "s-2"},
                    {"index": 2, "drive_file_id": "s-3"},
                ]
            },
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    mock_connector, _ = _setup_mock_drive(
        {
            "s-1": {"width": 1080, "height": 1080, "rotation": 0},
            "s-2": {"width": 1080, "height": 1080, "rotation": 0},
            "s-3": dims,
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
        res = await EditorialWorkshop().step_control(_make_context([post_id]))

    piece = res.payload["pieces"][0]
    slide_issues = [i for i in piece["issues"] if "lámina 3" in i.lower()]
    assert slide_issues, (
        f"Debe haber una incidencia nombrando 'lámina 3'; recibidas: {piece['issues']}"
    )
    assert any(expected_ratio in i and "no cabe en el feed" in i.lower() for i in slide_issues)


@pytest.mark.asyncio
async def test_control_carousel_skips_drive_for_slides_with_media_url():
    """
    Si una lámina ya tiene media_url (recortada/subida), no se consulta Drive por ella.
    """
    post_id = 305
    posts = [
        {
            "id": post_id,
            "content": "Caption válida para carrusel con lámina ya recortada",
            "post_type": "carousel",
            "content_format": "carousel",
            "scheduled_at": "2026-11-25T10:00:00Z",
            "drive_file_id": "s-1",
            "media_url": "https://storage.test/cover.jpg",
            "content_structure": {
                "slides": [
                    {
                        "index": 0,
                        "drive_file_id": "s-1",
                        "media_url": "https://storage.test/slide_0.jpg",
                    },
                    {
                        "index": 1,
                        "drive_file_id": "s-2",
                        "media_url": None,
                    },
                ]
            },
        }
    ]
    fake_db = FakeSupabase({"posts": posts})
    mock_connector, mock_files = _setup_mock_drive(
        {
            "s-2": {"width": 1080, "height": 1080, "rotation": 0},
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
        res = await EditorialWorkshop().step_control(_make_context([post_id]))

    queried_ids = [call.kwargs["fileId"] for call in mock_files.get.call_args_list]
    assert queried_ids == ["s-2"]
    assert not any("no cabe en el feed" in i.lower() for i in res.payload["pieces"][0]["issues"])


@pytest.mark.asyncio
async def test_control_carousel_when_drive_is_down_returns_without_size_issue():
    """
    Si Drive está caído al consultar las láminas, el control termina sin lanzar
    y sin generar incidencia de tamaño.
    """
    post_id = 306
    posts = [
        {
            "id": post_id,
            "content": "Caption válida cuando Drive falla",
            "post_type": "carousel",
            "content_format": "carousel",
            "scheduled_at": "2026-11-25T10:00:00Z",
            "drive_file_id": "d-1",
            "media_url": None,
            "content_structure": {
                "slides": [
                    {"index": 0, "drive_file_id": "d-1"},
                    {"index": 1, "drive_file_id": "d-2"},
                ]
            },
        }
    ]
    fake_db = FakeSupabase({"posts": posts})

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.google_drive_connector.get_drive_connector",
            side_effect=RuntimeError("Drive unavailable"),
        ),
    ):
        res = await EditorialWorkshop().step_control(_make_context([post_id]))

    piece = res.payload["pieces"][0]
    assert not any("no cabe en el feed" in i.lower() for i in piece["issues"])
    assert not any("necesita entre 2 y 5" in i.lower() for i in piece["issues"])


@pytest.mark.asyncio
async def test_control_non_carousel_posts_preserve_existing_behavior():
    """
    Posts no-carrusel (post, reel, story) mantienen exactamente el comportamiento previo.
    """
    posts = [
        {
            "id": 307,
            "content": "Caption válida de post normal",
            "post_type": "post",
            "content_format": "post",
            "scheduled_at": "2026-11-25T10:00:00Z",
            "drive_file_id": "feed-tall",
            "media_url": None,
        },
        {
            "id": 308,
            "content": "Caption válida de reel",
            "post_type": "reel",
            "content_format": "reel",
            "scheduled_at": "2026-11-26T10:00:00Z",
            "drive_file_id": "reel-tall",
            "media_url": None,
        },
        {
            "id": 309,
            "content": "Caption válida de story",
            "post_type": "story",
            "content_format": "story",
            "scheduled_at": "2026-11-27T10:00:00Z",
            "drive_file_id": "story-tall",
            "media_url": None,
        },
    ]
    fake_db = FakeSupabase({"posts": posts})
    mock_connector, mock_files = _setup_mock_drive(
        {
            "feed-tall": {"width": 3000, "height": 4000, "rotation": 0},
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
        res = await EditorialWorkshop().step_control(_make_context([307, 308, 309]))

    by_id = {p["post_id"]: p for p in res.payload["pieces"]}
    assert any("La foto no cabe en el feed: recórtala a 4:5" in i for i in by_id[307]["issues"])
    assert not any("necesita entre 2 y 5" in i.lower() for i in by_id[307]["issues"])
    assert not any("no cabe en el feed" in i.lower() for i in by_id[308]["issues"])
    assert not any("no cabe en el feed" in i.lower() for i in by_id[309]["issues"])
    assert [call.kwargs["fileId"] for call in mock_files.get.call_args_list] == ["feed-tall"]
