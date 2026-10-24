# ABOUTME: Test suite verifying unhandled server exceptions return 500 JSON with CORS headers and redacted logs.
# Auth: Antigravity CLI

import logging
import pytest
from fastapi.testclient import TestClient
from main import app

SECRET_URL = "https://graph.instagram.com/v26.0/1/media?access_token=IGAAsecret12345"


@pytest.fixture
def crash_route():
    """Ruta temporal que lanza una excepción no controlada; se retira al acabar el test."""
    def crash_endpoint():
        raise RuntimeError(f"Unexpected database crash with secret url: {SECRET_URL}")

    app.add_api_route("/__test_unhandled_crash", crash_endpoint, methods=["GET"])
    route = app.router.routes[-1]
    yield
    app.router.routes.remove(route)


def test_unhandled_exception_returns_500_with_cors_and_generic_body(caplog, crash_route):
    """An unhandled exception must return 500 JSON with CORS headers and generic message.

    Internal tracebacks or error messages must NOT be exposed to the client.
    The exception must be logged on the server with secret tokens redacted.
    """
    client = TestClient(app, raise_server_exceptions=False)

    with caplog.at_level(logging.ERROR):
        response = client.get(
            "/__test_unhandled_crash",
            headers={"Origin": "http://localhost:5173"}
        )

    # 1. Status 500
    assert response.status_code == 500

    # 2. CORS headers present on 500 response
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert response.headers.get("access-control-allow-credentials") == "true"

    # 3. Standard JSON error structure (no internal leakage)
    data = response.json()
    assert data == {
        "detail": "Error interno del servidor",
        "code": "INTERNAL_ERROR"
    }
    assert "Unexpected database crash" not in response.text
    assert "IGAAsecret12345" not in response.text

    # 4. Server log contains the traceback and redacted secrets
    assert len(caplog.records) > 0
    error_logs = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(error_logs) > 0

    log_text = " ".join(r.getMessage() for r in error_logs)
    assert "IGAAsecret12345" not in log_text
