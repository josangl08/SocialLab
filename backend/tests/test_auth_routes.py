"""
Tests desde specs (`specs/backend-responsiveness` § Autenticación sin Bloquear y
`specs/application-security` § Valid Registration Data) y design.md (AD-7, AD-8):
regresión de auth_routes, validación de UserRegister y no bloqueo del event loop.
"""
import asyncio
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User

client = TestClient(app)

CURRENT_USER = User(id="user-auth-1", email="usuario@example.com")


@pytest.fixture
def mock_auth_supabase():
    mock_sup = MagicMock()
    with patch("routes.auth_routes.supabase", mock_sup):
        yield mock_sup


@pytest.fixture
def authenticated_user():
    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: CURRENT_USER
    try:
        yield CURRENT_USER
    finally:
        if prev is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = prev


# --- Regresión de rutas de auth ----------------------------------------------

def test_register_success_returns_user(mock_auth_supabase):
    mock_auth_supabase.auth.sign_up.return_value = SimpleNamespace(
        user=SimpleNamespace(id="u-new", email="nuevo@example.com", created_at="2026-12-12T00:00:00Z")
    )
    res = client.post("/register", json={"email": "nuevo@example.com", "password": "Password123"})
    assert res.status_code == 200
    body = res.json()
    assert body["id"] == "u-new"
    assert body["email"] == "nuevo@example.com"


def test_register_supabase_failure_returns_400(mock_auth_supabase):
    mock_auth_supabase.auth.sign_up.side_effect = RuntimeError("User already registered")
    res = client.post("/register", json={"email": "nuevo@example.com", "password": "Password123"})
    assert res.status_code == 400


def test_register_without_user_in_response_returns_400(mock_auth_supabase):
    mock_auth_supabase.auth.sign_up.return_value = SimpleNamespace(user=None)
    res = client.post("/register", json={"email": "nuevo@example.com", "password": "Password123"})
    assert res.status_code == 400


def test_token_success_returns_access_token(mock_auth_supabase):
    mock_auth_supabase.auth.sign_in_with_password.return_value = SimpleNamespace(
        session=SimpleNamespace(access_token="jwt-token-valido")
    )
    res = client.post("/token", data={"username": "usuario@example.com", "password": "Password123"})
    assert res.status_code == 200
    assert res.json() == {"access_token": "jwt-token-valido", "token_type": "bearer"}


def test_token_bad_credentials_returns_400_without_token(mock_auth_supabase):
    mock_auth_supabase.auth.sign_in_with_password.return_value = SimpleNamespace(session=None)
    res = client.post("/token", data={"username": "usuario@example.com", "password": "wrong"})
    assert res.status_code == 400
    assert "access_token" not in res.json()


def test_users_me_without_auth_header_returns_401():
    prev = app.dependency_overrides.pop(get_current_user, None)
    try:
        res = client.get("/users/me")
        assert res.status_code == 401
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_send_password_reset_success_returns_200(mock_auth_supabase, authenticated_user):
    res = client.post("/users/me/send-password-reset")
    assert res.status_code == 200
    mock_auth_supabase.auth.reset_password_for_email.assert_called_once_with(CURRENT_USER.email)


def test_send_password_reset_failure_returns_500(mock_auth_supabase, authenticated_user):
    mock_auth_supabase.auth.reset_password_for_email.side_effect = RuntimeError("SMTP down")
    res = client.post("/users/me/send-password-reset")
    assert res.status_code == 500


# --- Validación de UserRegister ----------------------------------------------

@pytest.mark.parametrize("bad_email", [
    "sin-arroba.com",
    "sin-dominio@",
    "con espacios@example.com",
    "usuario@sinpunto",
])
def test_register_invalid_email_returns_422_without_calling_signup(mock_auth_supabase, bad_email):
    res = client.post("/register", json={"email": bad_email, "password": "Password123"})
    assert res.status_code == 422
    mock_auth_supabase.auth.sign_up.assert_not_called()


@pytest.mark.parametrize("bad_password", [
    "1234567",      # 7 caracteres (< 8)
    "a" * 129,      # 129 caracteres (> 128)
])
def test_register_invalid_password_length_returns_422_without_calling_signup(mock_auth_supabase, bad_password):
    res = client.post("/register", json={"email": "valido@example.com", "password": bad_password})
    assert res.status_code == 422
    mock_auth_supabase.auth.sign_up.assert_not_called()


def test_register_8_char_password_passes_validation(mock_auth_supabase):
    mock_auth_supabase.auth.sign_up.return_value = SimpleNamespace(
        user=SimpleNamespace(id="u-8", email="valido@example.com", created_at=None)
    )
    res = client.post("/register", json={"email": "valido@example.com", "password": "12345678"})
    assert res.status_code == 200
    mock_auth_supabase.auth.sign_up.assert_called_once()


# --- No bloqueo del event loop -----------------------------------------------

def test_login_does_not_block_health_endpoint(mock_auth_supabase):
    def slow_login(_creds):
        time.sleep(1.0)
        return SimpleNamespace(session=SimpleNamespace(access_token="tok"))

    mock_auth_supabase.auth.sign_in_with_password.side_effect = slow_login

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            t0 = time.perf_counter()

            async def delayed_health():
                await asyncio.sleep(0.05)
                resp = await ac.get("/health")
                return resp, time.perf_counter() - t0

            login_res, (health_res, health_elapsed) = await asyncio.gather(
                ac.post("/token", data={"username": "u@example.com", "password": "Password123"}),
                delayed_health(),
            )
            return login_res, health_res, health_elapsed

    login_res, health_res, health_elapsed = asyncio.run(run())
    assert login_res.status_code == 200
    assert health_res.status_code == 200
    assert health_elapsed < 0.5


def test_register_does_not_block_health_endpoint(mock_auth_supabase):
    def slow_signup(_creds):
        time.sleep(1.0)
        return SimpleNamespace(user=SimpleNamespace(id="u-1", email="u@example.com", created_at=None))

    mock_auth_supabase.auth.sign_up.side_effect = slow_signup

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            t0 = time.perf_counter()

            async def delayed_health():
                await asyncio.sleep(0.05)
                resp = await ac.get("/health")
                return resp, time.perf_counter() - t0

            reg_res, (health_res, health_elapsed) = await asyncio.gather(
                ac.post("/register", json={"email": "u@example.com", "password": "Password123"}),
                delayed_health(),
            )
            return reg_res, health_res, health_elapsed

    reg_res, health_res, health_elapsed = asyncio.run(run())
    assert reg_res.status_code == 200
    assert health_res.status_code == 200
    assert health_elapsed < 0.5


def test_send_password_reset_does_not_block_health_endpoint(mock_auth_supabase, authenticated_user):
    def slow_reset(_email):
        time.sleep(1.0)

    mock_auth_supabase.auth.reset_password_for_email.side_effect = slow_reset

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            t0 = time.perf_counter()

            async def delayed_health():
                await asyncio.sleep(0.05)
                resp = await ac.get("/health")
                return resp, time.perf_counter() - t0

            reset_res, (health_res, health_elapsed) = await asyncio.gather(
                ac.post("/users/me/send-password-reset"),
                delayed_health(),
            )
            return reset_res, health_res, health_elapsed

    reset_res, health_res, health_elapsed = asyncio.run(run())
    assert reset_res.status_code == 200
    assert health_res.status_code == 200
    assert health_elapsed < 0.5
