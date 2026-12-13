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
