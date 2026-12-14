"""
Tests desde spec.md y design.md (adversarial-tests) para el endpoint input-preview
del Editorial Planner (backend/tests/test_editorial_input_preview.py).

Contrato acordado (spec.md / design.md / tasks.md):
- GET /api/workshops/editorial_planner/input-preview?account_id=
- Devuelve la semana que planificaría (lunes–domingo en la zona de la cuenta, la misma que usa el paso Plan),
  piezas por semana, mezcla de formatos, días, huecos libres del calendario en esa semana y número de fotos candidatas de Drive.
- Cuenta de otro usuario → 404 (o 403).
- Drive caído o sin vincular → drive_candidates: null y el resto responde con 200 (sin 500).
- 0 llamadas a Gemini.
"""

import copy
from datetime import datetime, timedelta
from typing import Any, Dict
from unittest.mock import patch, MagicMock
import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase

CURRENT_USER = User(id="user-input-prev-1", email="user1@example.com")
OTHER_USER = User(id="user-input-prev-2", email="user2@example.com")


@pytest.fixture
def client():
    orig_override = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: CURRENT_USER
    try:
        yield TestClient(app)
    finally:
        if orig_override is not None:
            app.dependency_overrides[get_current_user] = orig_override
        else:
            app.dependency_overrides.pop(get_current_user, None)


def _setup_db(user_id: str = "user-input-prev-1") -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": user_id,
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "drive_folder_id": "drive-folder-123",
                    "posts_per_week": 4,
                    "content_type_mix": {"post": 3, "reel": 1},
                    "preferred_days": ["Monday", "Wednesday", "Friday", "Sunday"],
                    "scheduling_mode": "flexible",
                }
            ],
            "content_proposals": [],
            "posts": [],
        }
    )


def test_input_preview_returns_planned_week_and_strategy(client):
    """GET input-preview devuelve la semana (lun-dom), piezas, mezcla, huecos libres y fotos candidatas."""
    fake_db = _setup_db()

    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": "file-1", "name": "foto1.jpg"},
        {"id": "file-2", "name": "foto2.jpg"},
        {"id": "file-3", "name": "foto3.jpg"},
    ]

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch("services.gemini_service.generate_gemini_content") as mock_gemini,
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()

    # Comprobar que week_start es lunes y week_end es domingo (+6 días)
    assert "week_start" in data
    assert "week_end" in data
    start_dt = datetime.fromisoformat(data["week_start"])
    end_dt = datetime.fromisoformat(data["week_end"])
    assert start_dt.weekday() == 0, f"week_start {data['week_start']} debe ser lunes"
    assert end_dt.weekday() == 6, f"week_end {data['week_end']} debe ser domingo"
    assert end_dt.date() == start_dt.date() + timedelta(days=6)

    # Estrategia y recursos
    assert data["pieces_per_week"] == 4
    assert data["drive_candidates"] == 3
    assert "free_slots" in data
    assert "mix" in data
    assert "days" in data

    # Invariante crítico: 0 llamadas a Gemini
    mock_gemini.assert_not_called()


def test_input_preview_account_of_other_user_returns_403(client):
    """Cuenta de otro usuario responde 403 sin modificar la BD."""
    fake_db = _setup_db(user_id="user-input-prev-2")
    before = copy.deepcopy(fake_db.store)

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 403
    assert fake_db.store == before


def test_input_preview_drive_error_returns_null_candidates(client):
    """Si Drive está caído o sin vincular, drive_candidates es null y responde 200 sin 500."""
    fake_db = _setup_db()

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.google_drive_connector.get_drive_connector",
            side_effect=Exception("Drive token expired"),
        ),
        patch("services.gemini_service.generate_gemini_content") as mock_gemini,
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["drive_candidates"] is None
    assert "week_start" in data
    assert data["pieces_per_week"] == 4
    mock_gemini.assert_not_called()


# ---------------------------------------------------------------------------
# Cobertura semanal y shot_list en input-preview (AD-2, AD-5, AD-6)
# ---------------------------------------------------------------------------


def _setup_coverage_db(
    *,
    mix: dict | None = None,
    drive_folder_id: str | None = "drive-folder-123",
    posts: list | None = None,
    proposals: list | None = None,
    campaigns: list | None = None,
) -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": CURRENT_USER.id,
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                    "drive_folder_id": drive_folder_id,
                    "posts_per_week": 5,
                    "content_type_mix": mix
                    if mix is not None
                    else {"post": 2, "carousel": 1, "story": 1, "reel": 1},
                    "preferred_days": ["Monday", "Tuesday", "Wednesday", "Friday", "Sunday"],
                    "scheduling_mode": "flexible",
                }
            ],
            "content_proposals": proposals or [],
            "posts": posts or [],
            "monthly_campaigns": campaigns or [],
        }
    )


def test_input_preview_coverage_with_4_images_and_0_videos(client):
    """4 imágenes y 0 vídeos libres con mix 2 post, 1 carrusel, 1 story, 1 reel:
    coverage.missing_photos=2, missing_videos=1, drive_candidates=4 y claves previas intactas."""
    fake_db = _setup_coverage_db()
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": f"img-{i}", "name": f"foto{i}.jpg", "mimeType": "image/jpeg"} for i in range(4)
    ]

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch("services.gemini_service.generate_gemini_content") as mock_gemini,
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["drive_candidates"] == 4
    assert data["pieces_per_week"] == 5
    assert "week_start" in data and "week_end" in data
    assert "free_slots" in data and "mix" in data and "days" in data

    cov = data["coverage"]
    assert cov is not None
    assert cov["photos_needed"] == 6
    assert cov["videos_needed"] == 1
    assert cov["photos_available"] == 4
    assert cov["videos_available"] == 0
    assert cov["missing_photos"] == 2
    assert cov["missing_videos"] == 1
    mock_gemini.assert_not_called()


def test_input_preview_excludes_committed_carousel_slides_and_proposal_photos(client):
    """Lámina de carrusel en un post o carousel_photos de propuesta activa no cuentan como libres."""
    fake_db = _setup_coverage_db(
        posts=[
            {
                "id": 10,
                "instagram_account_id": 1,
                "status": "scheduled",
                "drive_file_id": None,
                "content_structure": {"slides": [{"drive_file_id": "used-slide-1"}]},
            }
        ],
        proposals=[
            {
                "id": "prop-1",
                "account_id": 1,
                "week_start": "2026-12-14",
                "status": "pending_approval",
                "slots": [{"carousel_photos": ["used-prop-1", "used-prop-2"]}],
            }
        ],
    )
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": "used-slide-1", "name": "s.jpg", "mimeType": "image/jpeg"},
        {"id": "used-prop-1", "name": "p1.jpg", "mimeType": "image/jpeg"},
        {"id": "used-prop-2", "name": "p2.jpg", "mimeType": "image/jpeg"},
        {"id": "free-img-1", "name": "f1.jpg", "mimeType": "image/jpeg"},
    ]

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["drive_candidates"] == 1
    assert data["coverage"]["photos_available"] == 1
    assert data["coverage"]["missing_photos"] == 5


def test_input_preview_counts_video_mp4_as_video_never_as_photo(client):
    """Un video/mp4 cuenta en videos_available, nunca en photos_available ni drive_candidates."""
    fake_db = _setup_coverage_db(mix={"post": 1, "reel": 1})
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": "vid-1", "name": "reel.mp4", "mimeType": "video/mp4"},
    ]

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["drive_candidates"] == 0
    assert data["coverage"]["photos_available"] == 0
    assert data["coverage"]["videos_available"] == 1
    assert data["coverage"]["missing_photos"] == 1
    assert data["coverage"]["missing_videos"] == 0


@pytest.mark.parametrize("drive_down", [False, True])
def test_input_preview_without_drive_or_drive_error_returns_null_availability(client, drive_down):
    """Sin drive_folder_id o si list_files lanza: drive_candidates=None y coverage con *_available=None."""
    fake_db = _setup_coverage_db(drive_folder_id="folder-1" if drive_down else None)
    mock_drive = MagicMock()
    mock_drive.list_files.side_effect = RuntimeError("Drive unavailable")

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["drive_candidates"] is None
    cov = data["coverage"]
    assert cov is not None
    assert cov["photos_needed"] == 6
    assert cov["videos_needed"] == 1
    assert cov["photos_available"] is None
    assert cov["videos_available"] is None
    assert cov["missing_photos"] is None
    assert cov["missing_videos"] is None


def test_input_preview_approved_campaign_returns_current_week_shot_list(client):
    """Campaña aprobada del mes con shot_list['3'] y week_start día 15 -> campaign_week=3 y shot_list."""
    week3_shots = [
        {"format": "reel", "brief": "Manos montando la mesa, 10 s"},
        {"format": "post", "brief": "Plato principal con luz natural"},
    ]
    fake_db = _setup_coverage_db(
        drive_folder_id=None,
        campaigns=[
            {
                "id": "camp-dec",
                "account_id": 1,
                "month_date": "2026-12-01",
                "status": "approved",
                "shot_list": {"1": [{"format": "post", "brief": "Semana 1"}], "3": week3_shots},
            }
        ],
    )

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.hermes.workshops.editorial_input_service.next_planning_week",
            return_value="2026-12-15",
        ),
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["campaign_week"] == 3
    assert data["shot_list"] == week3_shots


def test_input_preview_pending_campaign_hides_shot_list(client):
    """Campaña pending_approval -> shot_list=[] y campaign_week=None."""
    fake_db = _setup_coverage_db(
        drive_folder_id=None,
        campaigns=[
            {
                "id": "camp-pending",
                "account_id": 1,
                "month_date": "2026-12-01",
                "status": "pending_approval",
                "shot_list": {"3": [{"format": "reel", "brief": "No debe verse"}]},
            }
        ],
    )

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
        patch(
            "services.hermes.workshops.editorial_input_service.next_planning_week",
            return_value="2026-12-15",
        ),
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["campaign_week"] is None
    assert data["shot_list"] == []


def test_input_preview_empty_mix_returns_null_coverage(client):
    """Mix vacío -> coverage=None."""
    fake_db = _setup_coverage_db(mix={}, drive_folder_id=None)

    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake_db),
        patch("database.supabase_client.get_supabase_admin_client", return_value=fake_db),
    ):
        resp = client.get("/api/workshops/editorial_planner/input-preview?account_id=1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["coverage"] is None
