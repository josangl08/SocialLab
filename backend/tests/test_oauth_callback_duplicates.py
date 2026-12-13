"""El navegador puede repetir la navegación al callback OAuth con el mismo `code` (visto en Safari:
dos peticiones idénticas con ~0,6 s de diferencia). El código solo se canjea una vez; la petición
repetida debe recibir la misma respuesta que la original, no un error de «código ya usado»."""

import sys
import threading
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from main import app
from tests.conftest import USER_ID
from utils.oauth_state import generate_state_token
from utils.single_flight import SingleFlight

client = TestClient(app)


# --- SingleFlight -----------------------------------------------------------


def test_single_flight_runs_once_for_concurrent_calls_with_same_key():
    sf = SingleFlight(ttl_seconds=60)
    calls = []
    started = threading.Event()
    release = threading.Event()

    def slow():
        calls.append(1)
        started.set()
        release.wait(5)
        return "ok"

    results = []
    t1 = threading.Thread(target=lambda: results.append(sf.run("k", slow)))
    t1.start()
    started.wait(5)

    # Libera la original solo cuando la repetida ya está esperando su resultado
    waiting = threading.Event()
    done = next(iter(sf._entries.values())).done
    original_wait = done.wait

    def spy_wait(timeout=None):
        waiting.set()
        return original_wait(timeout)

    done.wait = spy_wait
    t2 = threading.Thread(target=lambda: results.append(sf.run("k", slow)))
    t2.start()
    assert waiting.wait(5)
    release.set()
    t1.join(5)
    t2.join(5)

    assert calls == [1]
    assert results == ["ok", "ok"]


def test_single_flight_repeats_result_for_a_later_call_within_ttl():
    sf = SingleFlight(ttl_seconds=60)
    fn = MagicMock(return_value="url")

    assert sf.run("k", fn) == "url"
    assert sf.run("k", fn) == "url"
    fn.assert_called_once()


def test_single_flight_repeats_the_exception_to_the_duplicate():
    sf = SingleFlight(ttl_seconds=60)
    fn = MagicMock(side_effect=HTTPException(status_code=500, detail="fallo"))

    for _ in range(2):
        with pytest.raises(HTTPException) as exc:
            sf.run("k", fn)
        assert exc.value.status_code == 500
    fn.assert_called_once()


def test_single_flight_different_keys_run_independently():
    sf = SingleFlight(ttl_seconds=60)
    fn = MagicMock(side_effect=["a", "b"])

    assert sf.run("k1", fn) == "a"
    assert sf.run("k2", fn) == "b"
    assert fn.call_count == 2


def test_single_flight_runs_again_after_ttl():
    now = [1000.0]
    sf = SingleFlight(ttl_seconds=60, clock=lambda: now[0])
    fn = MagicMock(side_effect=["a", "b"])

    assert sf.run("k", fn) == "a"
    now[0] += 61
    assert sf.run("k", fn) == "b"


def test_single_flight_does_not_store_the_code_in_clear():
    sf = SingleFlight(ttl_seconds=60)
    sf.run("secret-code", lambda: "ok")

    assert all("secret-code" not in str(k) for k in sf._entries)


# --- Callbacks --------------------------------------------------------------


def test_instagram_callback_repeated_code_exchanges_once_and_both_redirect_to_dashboard(
    monkeypatch,
):
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_ID", "ig-app-id")
    monkeypatch.setenv("INSTAGRAM_LOGIN_APP_SECRET", "ig-app-secret")
    monkeypatch.setenv("INSTAGRAM_REDIRECT_URI", "http://localhost:8000/callback/instagram")
    state = generate_state_token(USER_ID)

    with patch("routes.instagram_routes.exchange_code_for_account") as exchange:
        first = client.get(f"/callback/instagram?code=dup-ig&state={state}", follow_redirects=False)
        second = client.get(
            f"/callback/instagram?code=dup-ig&state={state}", follow_redirects=False
        )

    exchange.assert_called_once()
    for response in (first, second):
        assert response.status_code == 307
        assert "instagram_connected=true" in response.headers["location"]


def test_drive_callback_repeated_code_fetches_token_once_and_both_redirect(monkeypatch):
    service = MagicMock()
    flow = MagicMock()
    service.build_flow.return_value = flow
    module = MagicMock()
    module.DriveOAuthService.return_value = service
    monkeypatch.setitem(sys.modules, "services.drive_oauth_service", module)
    state = generate_state_token(USER_ID)

    first = client.get(
        f"/api/drive/callback/google?code=dup-drive&state={state}", follow_redirects=False
    )
    second = client.get(
        f"/api/drive/callback/google?code=dup-drive&state={state}", follow_redirects=False
    )

    flow.fetch_token.assert_called_once_with(code="dup-drive")
    service.save_credentials.assert_called_once()
    for response in (first, second):
        assert response.status_code == 307
        assert "drive_connected=true" in response.headers["location"]
