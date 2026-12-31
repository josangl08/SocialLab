"""Tests adversariales de verificación para despliegue-produccion (Bloque 6.1).

Escenarios cubiertos desde specs/modo-pasivo-local/spec.md y specs/exposicion-produccion/spec.md:
- Destino "programar" de una fábrica de Hermes en modo pasivo -> 409 scheduling_disabled, sin posts scheduled ni jobs
- Reprogramar desde el calendario un post sin media en modo pasivo -> actualiza solo scheduled_at y conserva el estado
- Inventario de escrituras de status='scheduled' en services/, routes/ y mcp/ limitado a la lista AD-2
- Documentación de la API desactivable con '0', ' Off ', 'NO' -> 404; con 'maybe' -> disponible
"""

from datetime import datetime, timedelta, timezone
import importlib
from pathlib import Path
import re
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

import main
from auth.dependencies import get_current_user, get_user_supabase_client
from models.schemas import User
from routes import workshop_routes
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from services.scheduler import post_scheduler as ps_mod
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase
from tests.test_workshop_routes import RouteTestFakeSupabase
from tests.test_workshops import _init_db


ALLOWED_SCHEDULED_WRITERS = {
    "services/telegram_service.py",
    "services/scheduler/post_scheduler.py",
    "services/hermes/workshops/approval_service.py",
    "services/hermes/workshops/destination_service.py",
    "routes/posts_routes.py",
    "routes/story_routes.py",
}

_STATUS_SCHEDULED_RE = re.compile(r"""['"]status['"]\s*:\s*['"]scheduled['"]""")


def _future_iso(days: int = 3) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# 1. Destino "programar" de una fábrica de Hermes en modo pasivo
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("dispatch_action", ["calendar", "in_2h"])
def test_dispatch_workshop_schedule_destination_in_passive_mode_returns_409(
    monkeypatch, dispatch_action: str
):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    ps_mod.PostScheduler._instance = None

    base = _init_db(1)
    fake = RouteTestFakeSupabase({**base.store, "scheduled_jobs": []})
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": USER_ID,
            "primary_timezone": "UTC",
        }
    )
    fake.store["posts"].append(
        {
            "id": 101,
            "user_id": USER_ID,
            "instagram_account_id": 1,
            "status": "draft",
            "media_url": "https://cdn.test/workshop-piece.jpg",
            "scheduled_at": None,
        }
    )

    saved = dict(main.app.dependency_overrides)
    main.app.dependency_overrides[get_current_user] = lambda: User(
        id=USER_ID, email="test@example.com"
    )
    try:
        with (
            patch.object(workshop_routes, "admin_supabase", fake),
            patch.object(workshop_routes, "get_supabase_admin_client", return_value=fake),
            patch.object(ws, "get_supabase_admin_client", return_value=fake),
            patch.object(dest, "get_supabase_admin_client", return_value=fake),
            patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=fake),
        ):
            session = ws.create_session(
                1,
                "rapid_reaction",
                {"topic": "Novedad"},
                trigger="manual",
                metadata={"post_ids": [101]},
            )
            session_id = str(session["id"])
            for row in fake.store["workshop_sessions"]:
                if str(row["id"]) == session_id:
                    row.update(status="ready", stage="destination")

            client = TestClient(main.app)
            res = client.post(
                f"/api/workshops/{session_id}/dispatch",
                json={"dispatch_action": dispatch_action},
            )
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(saved)
        ps_mod.PostScheduler._instance = None

    assert res.status_code == 409
    assert res.json().get("code") == "scheduling_disabled"
    assert all(p["status"] != "scheduled" for p in fake.store["posts"])
    assert fake.store["posts"][0]["status"] == "draft"
    assert fake.store["posts"][0]["scheduled_at"] is None
    assert fake.store["scheduled_jobs"] == []


# ---------------------------------------------------------------------------
# 2. Reprogramar desde el calendario un post sin media en modo pasivo
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("initial_status", "media_url"),
    [
        ("draft", None),
        ("pending_approval", ""),
    ],
)
def test_reschedule_post_without_media_in_passive_mode_keeps_status(
    monkeypatch, initial_status: str, media_url
):
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    ps_mod.PostScheduler._instance = None

    orig_ts = _future_iso(2)
    new_ts = _future_iso(5)
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 201,
                    "user_id": USER_ID,
                    "status": initial_status,
                    "media_url": media_url,
                    "scheduled_at": orig_ts,
                }
            ],
            "content_proposals": [],
            "scheduled_jobs": [],
        }
    )

    saved = dict(main.app.dependency_overrides)
    main.app.dependency_overrides[get_current_user] = lambda: User(
        id=USER_ID, email="test@example.com"
    )
    main.app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        client = TestClient(main.app)
        res = client.put("/api/scheduler/reschedule/201", json={"new_scheduled_time": new_ts})
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(saved)
        ps_mod.PostScheduler._instance = None

    assert res.status_code == 200
    assert db.store["posts"][0]["scheduled_at"] == new_ts
    assert db.store["posts"][0]["status"] == initial_status
    assert db.store["scheduled_jobs"] == []


# ---------------------------------------------------------------------------
# 3. Inventario de escrituras de status='scheduled' (AD-2)
# ---------------------------------------------------------------------------


def test_scheduled_status_writes_only_in_guarded_ad2_files():
    backend_root = Path(__file__).resolve().parents[1]
    matched_files: set[str] = set()

    for subdir in ("services", "routes", "mcp"):
        base = backend_root / subdir
        for py_file in base.rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            if _STATUS_SCHEDULED_RE.search(content):
                matched_files.add(py_file.relative_to(backend_root).as_posix())

    unexpected = sorted(matched_files - ALLOWED_SCHEDULED_WRITERS)
    assert not unexpected, (
        "Se encontraron escrituras de status='scheduled' fuera de los caminos con guarda AD-2: "
        f"{unexpected}"
    )


# ---------------------------------------------------------------------------
# 4. Documentación de la API desactivable (API_DOCS_ENABLED)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw_value", ["0", " Off ", "NO"])
def test_docs_hidden_when_api_docs_enabled_uses_falsy_variants(monkeypatch, raw_value: str):
    with monkeypatch.context() as mp:
        mp.setenv("API_DOCS_ENABLED", raw_value)
        try:
            reloaded = importlib.reload(main)
            client = TestClient(reloaded.app)
            assert client.get("/docs").status_code == 404
            assert client.get("/redoc").status_code == 404
            assert client.get("/openapi.json").status_code == 404
        finally:
            mp.undo()
            importlib.reload(main)


def test_docs_available_when_api_docs_enabled_is_unknown_value(monkeypatch):
    with monkeypatch.context() as mp:
        mp.setenv("API_DOCS_ENABLED", "maybe")
        try:
            reloaded = importlib.reload(main)
            client = TestClient(reloaded.app)
            assert client.get("/docs").status_code == 200
            assert client.get("/redoc").status_code == 200
            assert client.get("/openapi.json").status_code == 200
        finally:
            mp.undo()
            importlib.reload(main)
