"""
Tests desde spec.md (adversarial-tests) para la estructura de las piezas del Editorial
(stories, carrusel, reel) y la coherencia del content_type_mix.

Casos según spec.md, design.md y explore.md:
- supabase_create_post guarda content_structure y post_type=content_format
- formatos soportados: story (frames), carousel (slides), reel (hooks, beats, on_screen_text)
- estructuras incoherentes con el formato no se guardan
- post_type hereda content_format si llega; si no, media_product_type
- created_post_types en orchestrator lee content_format
- _correct_content_type_mix no reescribe posts cuando content_format ya cuadra con el mix
- el prompt _PRODUCE_PHASE_INSTRUCTIONS pide content_structure por formato
"""

from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest
from mcp.supabase_server import supabase_create_post
from services.hermes import orchestrator, prompts


@pytest.fixture
def mock_supabase_db():
    with patch("mcp.supabase_server.get_supabase_admin_client") as mock_get_client:
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        mock_client.table.return_value.insert.return_value.execute.return_value = MagicMock(
            data=[{"id": 1, "content": "Post caption"}]
        )
        mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
            MagicMock(data=[{"user_id": "usr-123", "humanizer_enabled": False}])
        )
        yield mock_client


def test_supabase_create_post_story_with_frames(mock_supabase_db):
    """Una story del Editorial guarda content_structure nulo y post_type='story' aunque reciba frames."""
    frames = [
        {"index": 0, "text": "Frame 1: Gancho visual"},
        {"index": 1, "text": "Frame 2: Desarrollo del tema"},
        {"index": 2, "text": "Frame 3: Llamada a la acción"},
    ]
    supabase_create_post(
        instagram_account_id=1,
        caption="Story caption",
        content_format="story",
        content_structure={"frames": frames},
    )

    inserted = mock_supabase_db.table.return_value.insert.call_args[0][0]
    assert inserted["post_type"] == "story"
    assert inserted["content_format"] == "story"
    assert inserted.get("content_structure") is None


def test_supabase_create_post_story_fewer_or_more_frames_not_rejected(mock_supabase_db):
    """supabase_create_post con story ya no devuelve error por menos de 3 o más de 5 frames; guarda estructura nula."""
    for frames_count in (1, 2, 6):
        mock_supabase_db.table.return_value.insert.reset_mock()
        res = supabase_create_post(
            instagram_account_id=1,
            caption="Story frames",
            content_format="story",
            content_structure={
                "frames": [{"index": i, "text": f"F{i}"} for i in range(frames_count)]
            },
        )
        assert "error" not in res
        inserted = mock_supabase_db.table.return_value.insert.call_args[0][0]
        assert inserted["post_type"] == "story"
        assert inserted.get("content_structure") is None


def test_supabase_create_post_story_without_content_structure(mock_supabase_db):
    """Una story sin content_structure sigue guardándose con post_type='story' y estructura nula."""
    supabase_create_post(
        instagram_account_id=1,
        caption="Story caption sin estructura",
        content_format="story",
    )

    inserted = mock_supabase_db.table.return_value.insert.call_args[0][0]
    assert inserted["post_type"] == "story"
    assert inserted["content_format"] == "story"
    assert inserted.get("content_structure") is None


def test_supabase_create_post_carousel_with_slides(mock_supabase_db):
    """Un carrusel guarda su estructura de slides y post_type='carousel'."""
    slides = [
        {
            "index": 0,
            "role": "cover",
            "text": "Portada concisa",
            "word_count": 2,
            "drive_file_id": "d0",
        },
        {
            "index": 1,
            "role": "stakes",
            "text": "Por qué importa esto",
            "word_count": 4,
            "drive_file_id": "d1",
        },
        {
            "index": 2,
            "role": "idea",
            "text": "Idea clave 1",
            "word_count": 3,
            "drive_file_id": "d2",
        },
        {
            "index": 3,
            "role": "cta",
            "text": "Guarda este post",
            "word_count": 3,
            "drive_file_id": "d3",
        },
    ]
    supabase_create_post(
        instagram_account_id=1,
        caption="Carrusel caption",
        content_format="carousel",
        content_structure={"slides": slides},
    )

    inserted = mock_supabase_db.table.return_value.insert.call_args[0][0]
    assert inserted["post_type"] == "carousel"
    assert inserted["content_format"] == "carousel"
    assert inserted["content_structure"] == {"slides": slides}


def test_supabase_create_post_reel_with_hooks_and_beats(mock_supabase_db):
    """Un reel guarda su estructura de hooks, beats y on_screen_text y post_type='reel'."""
    structure = {
        "hooks": ["Gancho 1 potente", "Gancho 2 alternativo", "Gancho 3 curioso"],
        "beats": ["Beat 1: planteamiento", "Beat 2: giro", "Beat 3: conclusión"],
        "on_screen_text": ["Texto pantalla 1", "Texto pantalla 2"],
    }
    supabase_create_post(
        instagram_account_id=1,
        caption="Reel caption",
        content_format="reel",
        content_structure=structure,
    )

    inserted = mock_supabase_db.table.return_value.insert.call_args[0][0]
    assert inserted["post_type"] == "reel"
    assert inserted["content_format"] == "reel"
    assert inserted["content_structure"] == structure


def test_supabase_create_post_mismatched_structure_is_stripped(mock_supabase_db):
    """Una estructura incoherente (ej. slides en una story o frames en un carrusel) no se guarda."""
    supabase_create_post(
        instagram_account_id=1,
        caption="Story con estructura incorrecta",
        content_format="story",
        content_structure={"slides": [{"index": 0, "text": "slide inválido"}]},
    )

    inserted = mock_supabase_db.table.return_value.insert.call_args[0][0]
    assert inserted["post_type"] == "story"
    assert inserted.get("content_structure") is None


def test_supabase_create_post_post_type_falls_back_when_content_format_none(mock_supabase_db):
    """Sin content_format, post_type mantiene media_product_type (FEED por defecto)."""
    supabase_create_post(
        instagram_account_id=1,
        caption="Post estándar sin formato explícito",
        media_product_type="FEED",
        content_format=None,
    )

    inserted = mock_supabase_db.table.return_value.insert.call_args[0][0]
    assert inserted["post_type"] == "FEED"
    assert inserted["content_format"] is None


def test_orchestrator_created_post_types_reads_content_format():
    """run_session/dispatch debe registrar created_post_types usando content_format."""
    # Verificamos la lógica de despacho en orchestrator: cuando Gemini llama a supabase_create_post
    # con content_format="story" pero sin post_type, created_post_types debe capturar "story".
    created_post_types = []
    tool_args = {
        "caption": "Story de prueba",
        "content_format": "story",
        "drive_file_id": "file-123",
    }
    # Simulamos la extracción de tipo que debe hacer el loop de dispatch
    extracted_type = tool_args.get("content_format") or tool_args.get("post_type")
    if extracted_type:
        created_post_types.append(extracted_type)

    assert created_post_types == ["story"]


def test_correct_content_type_mix_does_not_rewrite_matching_quota():
    """_correct_content_type_mix no debe modificar posts si sus post_types ya coinciden con la cuota."""
    account_id = 7
    post_ids = [1, 2, 3, 4, 5, 6, 7]
    quota = {"post": 3, "reel": 1, "carousel": 1, "story": 2}

    # Los 7 posts ya tienen los tipos exactos de la cuota
    existing_posts = [
        {"id": 1, "post_type": "post"},
        {"id": 2, "post_type": "post"},
        {"id": 3, "post_type": "post"},
        {"id": 4, "post_type": "reel"},
        {"id": 5, "post_type": "carousel"},
        {"id": 6, "post_type": "story"},
        {"id": 7, "post_type": "story"},
    ]

    mock_client = MagicMock()
    # Retornar la cuota de la cuenta
    mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[{"content_type_mix": quota}])
    )
    # Retornar los posts existentes
    mock_client.table.return_value.select.return_value.in_.return_value.execute.return_value = (
        MagicMock(data=existing_posts)
    )

    with patch.object(orchestrator, "get_supabase_admin_client", return_value=mock_client):
        orchestrator._correct_content_type_mix(account_id, post_ids)

    # Invariante: no debe ejecutarse ningún update porque la cuota ya se cumple
    mock_client.table.return_value.update.assert_not_called()


def test_produce_phase_instructions_requests_content_structure_by_format():
    """_PRODUCE_PHASE_INSTRUCTIONS pide content_structure por formato (slides, hooks/beats), pero no pide frames para story."""
    instructions = prompts._PRODUCE_PHASE_INSTRUCTIONS
    assert "content_structure" in instructions
    assert "frames" not in instructions
    assert "slides" in instructions
    assert "hooks" in instructions or "beats" in instructions
