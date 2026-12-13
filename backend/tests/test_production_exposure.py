"""Tests adversariales desde specs/exposicion-produccion/spec.md (AD-3, AD-4, AD-5).

Cubren:
- GET /health -> 200 {"status": "ok"} sin auth y con Supabase fallando
- 6 rutas retiradas -> 404 sin tocar datos
- Rutas autenticadas que se mantienen (reschedule) -> exigen auth (401) y funcionan con auth
- /docs, /redoc, /openapi.json -> 404 con API_DOCS_ENABLED=false; disponibles por defecto
- _cors_origins() con espacios, '/' final, duplicados, '*' y FRONTEND_URL
- Preflight real (OPTIONS) con TestClient desde origen permitido vs ajeno
- Redirects del callback de Instagram usando FRONTEND_URL
"""

from datetime import datetime, timedelta, timezone
import importlib
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import main
from auth.dependencies import get_current_user, get_user_supabase_client
from models.schemas import User
from services.instagram_token import NoLinkedInstagramAccountError
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase
from utils.oauth_state import generate_state_token


def _clear_overrides():
    saved = dict(main.app.dependency_overrides)
    main.app.dependency_overrides.clear()
    return saved


def _restore_overrides(saved):
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides.update(saved)


# ---------------------------------------------------------------------------
# 1. Comprobación de salud (GET /health)
# ---------------------------------------------------------------------------


def test_health_returns_200_without_auth_even_when_supabase_fails():
    saved = _clear_overrides()
    try:
        failing_client = MagicMock()
        failing_client.table.side_effect = RuntimeError("Supabase unreachable")
        with (
            patch(
                "database.supabase_client.get_supabase_client",
                side_effect=RuntimeError("Supabase down"),
            ),
            patch(
                "database.supabase_client.get_supabase_admin_client",
                side_effect=RuntimeError("Supabase down"),
            ),
            patch("main.supabase", failing_client),
            patch("main.admin_supabase", failing_client),
        ):
            client = TestClient(main.app)
            res = client.get("/health")

        assert res.status_code == 200
        assert res.json() == {"status": "ok"}
    finally:
        _restore_overrides(saved)


# ---------------------------------------------------------------------------
# 2. Sin rutas de programación anónimas
# ---------------------------------------------------------------------------


def test_anonymous_scheduler_and_legacy_routes_return_404():
    saved = _clear_overrides()
    try:
        client = TestClient(main.app)
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

        responses = [
            client.post("/api/scheduler/schedule", json={"post_id": 1, "scheduled_time": future}),
            client.delete("/api/scheduler/cancel/1"),
            client.get("/api/scheduler/jobs"),
            client.get("/api/scheduler/jobs/post_1"),
            client.post("/api/scheduler/test"),
            client.post(f"/instagram/schedule/1?scheduled_time={future}"),
        ]

        for res in responses:
            assert res.status_code == 404, (
                f"Expected 404, got {res.status_code} for {res.request.method} {res.request.url}"
            )
    finally:
        _restore_overrides(saved)


def test_kept_scheduler_routes_require_auth_and_work_when_authenticated():
    saved = _clear_overrides()
    try:
        client = TestClient(main.app)
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()

        # Sin token -> 401
        res_reschedule_anon = client.put(
            "/api/scheduler/reschedule/1", json={"new_scheduled_time": future}
        )
        assert res_reschedule_anon.status_code == 401

        # Con usuario autenticado -> funcionan
        db = FakeSupabase(
            {
                "posts": [
                    {
                        "id": 1,
                        "user_id": USER_ID,
                        "status": "draft",
                        "media_url": None,
                        "scheduled_at": None,
                    }
                ],
                "content_proposals": [],
                "scheduled_jobs": [],
            }
        )
        main.app.dependency_overrides[get_current_user] = lambda: User(
            id=USER_ID, email="test@example.com"
        )
        main.app.dependency_overrides[get_user_supabase_client] = lambda: db

        res_reschedule = client.put(
            "/api/scheduler/reschedule/1", json={"new_scheduled_time": future}
        )

        assert res_reschedule.status_code == 200
    finally:
        _restore_overrides(saved)


# ---------------------------------------------------------------------------
# 3. Documentación de la API desactivable
# ---------------------------------------------------------------------------


def test_docs_hidden_when_api_docs_disabled_false(monkeypatch):
    with monkeypatch.context() as mp:
        mp.setenv("API_DOCS_ENABLED", "false")
        try:
            reloaded = importlib.reload(main)
            client = TestClient(reloaded.app)
            assert client.get("/docs").status_code == 404
            assert client.get("/redoc").status_code == 404
            assert client.get("/openapi.json").status_code == 404
        finally:
            mp.undo()
            importlib.reload(main)


def test_docs_available_when_api_docs_enabled_unset(monkeypatch):
    with monkeypatch.context() as mp:
        mp.delenv("API_DOCS_ENABLED", raising=False)
        try:
            reloaded = importlib.reload(main)
            client = TestClient(reloaded.app)
            assert client.get("/docs").status_code == 200
            assert client.get("/openapi.json").status_code == 200
        finally:
            mp.undo()
            importlib.reload(main)


# ---------------------------------------------------------------------------
# 4. Orígenes permitidos (CORS)
# ---------------------------------------------------------------------------


def test_cors_origins_normalizes_deduplicates_and_ignores_wildcard(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "https://sociallab.pages.dev/")
    monkeypatch.setenv(
        "CORS_ORIGINS", " https://a.example/ ,https://b.example, https://a.example , * , "
    )

    origins = main._cors_origins()

    assert origins == [
        "http://localhost:5173",
        "http://localhost:5174",
        "https://sociallab.pages.dev",
        "https://a.example",
        "https://b.example",
    ]
    assert "*" not in origins
    assert "" not in origins


def test_cors_origins_wildcard_only_never_returns_star(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "")
    monkeypatch.setenv("CORS_ORIGINS", "*")

    origins = main._cors_origins()

    assert "*" not in origins
    assert origins == ["http://localhost:5173", "http://localhost:5174"]


def test_cors_preflight_allows_configured_origins_and_blocks_foreign(monkeypatch):
    with monkeypatch.context() as mp:
        mp.setenv("FRONTEND_URL", "https://sociallab.pages.dev")
        mp.setenv("CORS_ORIGINS", " https://a.example/ ,https://b.example,*")
        try:
            reloaded = importlib.reload(main)
            client = TestClient(reloaded.app)

            ok_frontend = client.options(
                "/health",
                headers={
                    "Origin": "https://sociallab.pages.dev",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert ok_frontend.status_code == 200
            assert (
                ok_frontend.headers.get("access-control-allow-origin")
                == "https://sociallab.pages.dev"
            )
            assert ok_frontend.headers.get("access-control-allow-credentials") == "true"

            ok_extra = client.options(
                "/health",
                headers={
                    "Origin": "https://a.example",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert ok_extra.status_code == 200
            assert ok_extra.headers.get("access-control-allow-origin") == "https://a.example"

            evil = client.options(
                "/health",
                headers={
                    "Origin": "https://evil.example",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert "access-control-allow-origin" not in evil.headers
        finally:
            mp.undo()
            importlib.reload(main)


# ---------------------------------------------------------------------------
# 5. Vuelta al frontend tras conectar Instagram
# ---------------------------------------------------------------------------


def test_instagram_callback_redirects_to_configured_frontend_url_on_success(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "https://sociallab.pages.dev")
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_ID", "ig-app-id")
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_SECRET", "ig-app-secret")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "https://api.example.ts.net/callback/instagram")

    state = generate_state_token(USER_ID, login_type="instagram")
    client = TestClient(main.app)

    with patch("routes.instagram_routes.exchange_code_for_account"):
        res = client.get(
            f"/callback/instagram?code=auth_code&state={state}", follow_redirects=False
        )

    assert res.status_code in (302, 307)
    assert (
        res.headers.get("location")
        == "https://sociallab.pages.dev/dashboard?instagram_connected=true"
    )


def test_instagram_callback_redirects_to_configured_frontend_url_on_no_linked_page(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "https://sociallab.pages.dev")
    monkeypatch.setenv("INSTAGRAM_APP_ID", "fb-app-id")
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", "fb-app-secret")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "https://api.example.ts.net/callback/instagram")

    state = generate_state_token(USER_ID, login_type="facebook")
    client = TestClient(main.app)

    with patch(
        "routes.instagram_routes.exchange_facebook_code_for_account",
        side_effect=NoLinkedInstagramAccountError("no linked page"),
    ):
        res = client.get(
            f"/callback/instagram?code=auth_code&state={state}", follow_redirects=False
        )

    assert res.status_code in (302, 307)
    assert (
        res.headers.get("location")
        == "https://sociallab.pages.dev/accounts?instagram_error=no_linked_page"
    )
