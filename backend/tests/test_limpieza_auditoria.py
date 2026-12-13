"""Tests adversariales desde specs/exposicion-produccion/spec.md y specs/servidores-mcp-locales/spec.md.

Cubren:
- 7 rutas retiradas -> 404 (con y sin usuario autenticado), sin consultas a BD ni llamadas a Instagram/Gemini
- 3 rutas vecinas que siguen vivas -> status != 404 y != 405
- mcp.run_servers -> SCHEDULER_ENABLED=false por defecto al importar los 6 servidores,
  respeto de SCHEDULER_ENABLED previo, listado de los 6 servidores (--list / sin args / sin tools),
  arranque con --server analytics / skills y rechazo de --server desconocido
"""

from copy import deepcopy
import importlib
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
from auth.dependencies import get_current_user, get_user_supabase_client
from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase


class TrackingFakeSupabase(FakeSupabase):
    """FakeSupabase que registra todas las tablas consultadas para verificar ausencia de queries."""

    def __init__(self, tables):
        super().__init__(tables)
        self.calls: list[str] = []

    def table(self, name: str):
        self.calls.append(name)
        return super().table(name)


def _seed_tables():
    return {
        "instagram_accounts": [
            {
                "id": 1,
                "user_id": USER_ID,
                "username": "test_acc",
                "is_active": True,
                "long_lived_access_token": "enc-token",
                "instagram_business_account_id": "ig-biz-1",
                "login_type": "instagram",
            }
        ],
        "posts": [
            {
                "id": 1,
                "user_id": USER_ID,
                "account_id": 1,
                "status": "scheduled",
                "content": "hello",
            }
        ],
        "scheduled_jobs": [],
        "content_proposals": [],
        "monthly_campaigns": [],
        "agent_decisions": [],
        "agent_rules": [],
        "strategy_configs": [],
    }


def _clear_overrides():
    saved = dict(main.app.dependency_overrides)
    main.app.dependency_overrides.clear()
    return saved


def _restore_overrides(saved):
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides.update(saved)


RETIRED_ROUTES = [
    ("GET", "/instagram/scheduled-posts"),
    ("GET", "/api/scheduler/posts/1/status"),
    ("GET", "/api/analytics/profile/insights"),
    ("GET", "/api/analytics/posts/recent"),
    ("GET", "/api/agent/context-graph?account_id=1"),
    ("GET", "/api/agent/capabilities"),
    ("POST", "/api/analytics/sync"),
]


# ---------------------------------------------------------------------------
# 1. Sin rutas sin consumidor (exposicion-produccion)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method,path", RETIRED_ROUTES)
def test_retired_routes_return_404_authenticated_without_db_or_external_calls(method, path):
    saved = _clear_overrides()
    db = TrackingFakeSupabase(_seed_tables())
    snapshot = deepcopy(db.store)
    try:
        main.app.dependency_overrides[get_current_user] = lambda: User(
            id=USER_ID, email="test@example.com"
        )
        main.app.dependency_overrides[get_user_supabase_client] = lambda: db
        client = TestClient(main.app)

        with (
            patch("database.supabase_client.get_supabase_client", return_value=db),
            patch("database.supabase_client.get_supabase_admin_client", return_value=db),
            patch("routes.analytics_routes.get_supabase_admin_client", return_value=db),
            patch("routes.analytics_routes.supabase", db),
            patch("routes.instagram_routes.supabase", db),
            patch("routes.instagram_routes.admin_supabase", db),
            patch("routes.agent_routes.admin_supabase", db),
            patch("services.instagram_insights.InstagramInsightsService") as ig_svc_cls,
            patch("routes.analytics_routes.InstagramInsightsService") as ig_analytics_cls,
            patch("routes.instagram_routes.InstagramInsightsService") as ig_insta_cls,
            patch("services.gemini_service.generate_gemini_content") as gemini_mock,
        ):
            res = client.request(method, path)

        assert res.status_code == 404, f"Expected 404 for {method} {path}, got {res.status_code}"
        assert db.calls == [], f"Unexpected DB queries on retired route {method} {path}: {db.calls}"
        assert db.store == snapshot
        assert ig_svc_cls.call_count == 0
        assert ig_analytics_cls.call_count == 0
        assert ig_insta_cls.call_count == 0
        assert gemini_mock.call_count == 0
    finally:
        _restore_overrides(saved)


@pytest.mark.parametrize("method,path", RETIRED_ROUTES)
def test_retired_routes_return_404_without_auth(method, path):
    saved = _clear_overrides()
    db = TrackingFakeSupabase(_seed_tables())
    try:
        client = TestClient(main.app)
        with (
            patch("database.supabase_client.get_supabase_client", return_value=db),
            patch("database.supabase_client.get_supabase_admin_client", return_value=db),
            patch("routes.analytics_routes.get_supabase_admin_client", return_value=db),
            patch("routes.agent_routes.admin_supabase", db),
        ):
            res = client.request(method, path)

        assert res.status_code == 404, (
            f"Expected 404 without auth for {method} {path}, got {res.status_code}"
        )
        assert db.calls == []
    finally:
        _restore_overrides(saved)


def test_neighboring_routes_remain_alive(monkeypatch):
    saved = _clear_overrides()
    try:
        main.app.dependency_overrides[get_current_user] = lambda: User(
            id=USER_ID, email="test@example.com"
        )
        client = TestClient(main.app)

        # 1. POST /api/analytics/sync/{id}
        sync_db = FakeSupabase(_seed_tables())
        with (
            patch("routes.analytics_routes.get_supabase_admin_client", return_value=sync_db),
            patch("routes.analytics_routes.decrypt_token", return_value="plain-token"),
            patch("routes.analytics_routes.InstagramInsightsService"),
            patch("routes.analytics_routes.full_sync_account"),
        ):
            res_sync = client.post("/api/analytics/sync/1")
        assert res_sync.status_code not in (404, 405)
        assert res_sync.status_code == 200

        # 2. POST /api/agent/visual-analyses/backfill?account_id=1
        backfill_db = FakeSupabase(_seed_tables())
        with (
            patch("routes.agent_routes.admin_supabase", backfill_db),
            patch(
                "services.hermes.visual_backfill.backfill_visual_scores",
                new=AsyncMock(return_value={"processed": 0, "remaining": 0}),
            ),
        ):
            res_backfill = client.post("/api/agent/visual-analyses/backfill?account_id=1")
        assert res_backfill.status_code not in (404, 405)
        assert res_backfill.status_code == 200

        # 3. GET /api/drive/sync
        monkeypatch.setenv("GOOGLE_DRIVE_PROJECT1_FOLDER_ID", "folder-123")
        drive_mock = MagicMock()
        drive_mock.list_project1_exports.return_value = []
        with patch("routes.drive_routes.get_drive_connector", return_value=drive_mock):
            res_drive = client.get("/api/drive/sync")
        assert res_drive.status_code not in (404, 405)
        assert res_drive.status_code == 200
    finally:
        _restore_overrides(saved)


# ---------------------------------------------------------------------------
# 2. Servidores MCP locales (servidores-mcp-locales)
# ---------------------------------------------------------------------------


def test_run_servers_sets_scheduler_enabled_false_when_absent_and_imports_all_six():
    env = {k: v for k, v in os.environ.items() if k != "SCHEDULER_ENABLED"}
    backend_dir = str(Path(__file__).resolve().parents[1])
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import os, sys, mcp.run_servers; "
                "print(os.environ.get('SCHEDULER_ENABLED', '')); "
                "print('mcp.analytics_server' in sys.modules); "
                "print('mcp.skills_server' in sys.modules)"
            ),
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    lines = proc.stdout.strip().splitlines()
    assert lines[0] == "false"
    assert lines[1] == "True"
    assert lines[2] == "True"


def test_run_servers_respects_existing_scheduler_enabled():
    env = {**os.environ, "SCHEDULER_ENABLED": "true"}
    backend_dir = str(Path(__file__).resolve().parents[1])
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, mcp.run_servers; print(os.environ.get('SCHEDULER_ENABLED', ''))",
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == "true"


def test_run_servers_list_all_tools_prints_all_six_servers(capsys):
    import mcp.run_servers as run_servers

    run_servers.list_all_tools()
    out = capsys.readouterr().out

    headers = [line for line in out.splitlines() if line.startswith("=== ")]
    assert len(headers) == 6, f"Expected 6 server blocks, got {len(headers)}: {headers}"
    assert "analytics_get_empirical_scheduling_data" in out
    assert "hermes_run_skill" in out


@pytest.mark.parametrize("argv", [["run_servers.py"], ["run_servers.py", "--list"]])
def test_run_servers_main_lists_six_servers_with_no_args_or_list_flag(argv, capsys, monkeypatch):
    import mcp.run_servers as run_servers

    monkeypatch.setattr(sys, "argv", argv)
    run_servers.main()
    out = capsys.readouterr().out

    headers = [line for line in out.splitlines() if line.startswith("=== ")]
    assert len(headers) == 6, f"Expected 6 server blocks for {argv}, got {len(headers)}: {headers}"


def test_run_servers_list_all_tools_handles_server_with_no_tools(capsys, monkeypatch):
    import mcp.analytics_server as analytics_server
    import mcp.run_servers as run_servers

    monkeypatch.setattr(analytics_server.mcp, "list_tools", AsyncMock(return_value=[]))
    run_servers.list_all_tools()
    out = capsys.readouterr().out

    assert "No tools registered." in out


@pytest.mark.parametrize(
    "server_name,target_module_name",
    [
        ("drive", "mcp.drive_server"),
        ("supabase", "mcp.supabase_server"),
        ("instagram", "mcp.instagram_server"),
        ("vision", "mcp.vision_server"),
        ("analytics", "mcp.analytics_server"),
        ("skills", "mcp.skills_server"),
    ],
)
def test_run_servers_cli_starts_selected_server_including_analytics_and_skills(
    server_name, target_module_name, monkeypatch
):
    import mcp.run_servers as run_servers

    module_names = [
        "mcp.drive_server",
        "mcp.supabase_server",
        "mcp.instagram_server",
        "mcp.vision_server",
        "mcp.analytics_server",
        "mcp.skills_server",
    ]
    mocks = {}
    for mod_name in module_names:
        mod = importlib.import_module(mod_name)
        m = MagicMock()
        monkeypatch.setattr(mod.mcp, "run", m)
        mocks[mod_name] = m

    monkeypatch.setattr(sys, "argv", ["run_servers.py", "--server", server_name])
    run_servers.main()

    assert mocks[target_module_name].call_count == 1
    for mod_name, m in mocks.items():
        if mod_name != target_module_name:
            assert m.call_count == 0


def test_run_servers_cli_rejects_unknown_server(monkeypatch):
    import mcp.run_servers as run_servers

    module_names = [
        "mcp.drive_server",
        "mcp.supabase_server",
        "mcp.instagram_server",
        "mcp.vision_server",
        "mcp.analytics_server",
        "mcp.skills_server",
    ]
    mocks = []
    for mod_name in module_names:
        mod = importlib.import_module(mod_name)
        m = MagicMock()
        monkeypatch.setattr(mod.mcp, "run", m)
        mocks.append(m)

    monkeypatch.setattr(sys, "argv", ["run_servers.py", "--server", "nope"])
    with pytest.raises(SystemExit) as exc_info:
        run_servers.main()

    assert exc_info.value.code != 0
    assert all(m.call_count == 0 for m in mocks)
