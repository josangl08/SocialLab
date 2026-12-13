"""
Tests desde specs/telegram-factory-routing/spec.md y design.md (AD-4, AD-5, AD-6)
con adversarial-tests:

1. normalize_settings / merge_settings:
   - Claves nuevas aditivas: destinations y notify_failures
   - Compatibilidad hacia atrás: cuentas antiguas sin estas claves devuelven dicts vacíos
   - Merge parcial conserva destinations y notify_failures existentes
2. destination_for(settings, account, factory):
   - Fábrica con chat_id y thread_id configurados devuelve (chat_id, thread_id)
   - Fábrica sin destino configurado devuelve (account.telegram_chat_id, None)
   - Resolución de alias canónicos (p. ej. editorial_planner -> editorial)
   - Sin telegram_chat_id devuelve (None, None)
3. message_thread_id en el envío y fallback tras 400:
   - Envío a fábrica con tema incluye message_thread_id en la llamada a Telegram Bot API
   - Si Telegram devuelve 400 Bad Request (tema no existe o inválido), reintento inmediato al chat principal sin thread_id
4. _chat_owns con destinos:
   - Acepta el telegram_chat_id principal de la cuenta
   - Acepta cualquier chat_id configurado en destinations de esa cuenta
   - Rechaza chats ajenos que no pertenecen a la cuenta
5. Modo 'none' con notify_failures activo:
   - Aviso normal de revisión se ignora
   - Aviso de fallo (status='failed') sí se entrega
6. Aislamiento por user_id:
   - Los destinos configurados en la cuenta de un usuario nunca se consultan ni aplican a cuentas de otro usuario
"""

import copy
import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from typing import Dict, Any
from fastapi.testclient import TestClient

from main import app
from auth.dependencies import get_current_user
from models.schemas import User, TelegramSettings, TelegramSettingsPatch
from services.telegram_review import (
    normalize_settings,
    merge_settings,
    destination_for,
    _chat_owns,
    notify_review,
)

USER_1 = "user-factory-routing-1"
USER_2 = "user-factory-routing-2"


# ---------------------------------------------------------------------------
# 1. normalize_settings & merge_settings
# ---------------------------------------------------------------------------


def test_normalize_settings_defaults_when_empty_or_none():
    """
    Spec: Sin destino configurado / Ajustes antiguos siguen funcionando
    normalize_settings sobre None o dict vacío debe inicializar destinations y notify_failures a dicts vacíos.
    """
    settings = normalize_settings(None)
    assert hasattr(settings, "destinations"), "TelegramSettings debe tener campo destinations"
    assert hasattr(settings, "notify_failures"), "TelegramSettings debe tener campo notify_failures"
    assert settings.destinations == {}
    assert settings.notify_failures == {}


def test_normalize_settings_preserves_custom_destinations_and_notify_failures():
    """
    Spec: Fábrica con tema de supergrupo / Silenciar con aviso de fallo
    Valida que normalize_settings preserve destinations y notify_failures provistos.
    """
    raw = {
        "destinations": {
            "editorial": {"chat_id": "-100123456789", "thread_id": 42, "label": "#editorial"},
            "stories": {"chat_id": "-100987654321", "thread_id": None, "label": "Grupo Stories"},
        },
        "notify_failures": {
            "editorial": False,
            "stories": True,
        },
    }
    settings = normalize_settings(raw)
    assert settings.destinations["editorial"]["chat_id"] == "-100123456789"
    assert settings.destinations["editorial"]["thread_id"] == 42
    assert settings.destinations["editorial"]["label"] == "#editorial"
    assert settings.destinations["stories"]["chat_id"] == "-100987654321"
    assert settings.destinations["stories"]["thread_id"] is None
    assert settings.notify_failures["stories"] is True
    assert settings.notify_failures["editorial"] is False


def test_normalize_settings_backward_compatibility_old_keys():
    """
    Spec: Ajustes antiguos siguen funcionando
    Ajustes antiguos que solo tenían briefing y review_mode no deben fallar y deben recibir defaults.
    """
    raw = {
        "briefing": {"enabled": True, "hour": 9},
        "review_mode": {"editorial": "review", "quick_reaction": "none"},
    }
    settings = normalize_settings(raw)
    assert settings.destinations == {}
    assert settings.notify_failures == {}
    assert settings.review_mode["editorial"] == "review"


def test_merge_settings_partial_update_destinations_and_notify_failures():
    """
    merge_settings debe permitir actualizar únicamente destinations y notify_failures
    sin sobreescribir briefing ni review_mode existentes.
    """
    raw = {
        "briefing": {"enabled": False, "hour": 10},
        "review_mode": {"editorial": "notify"},
        "destinations": {
            "editorial": {"chat_id": "-100111", "thread_id": 5, "label": "Old"},
        },
        "notify_failures": {"editorial": False},
    }
    patch_obj = TelegramSettingsPatch(
        destinations={
            "editorial": {"chat_id": "-100111", "thread_id": 99, "label": "New Topic"},
            "radar": {"chat_id": "-100222", "thread_id": None, "label": "Radar Group"},
        },
        notify_failures={"editorial": True},
    )
    merged = merge_settings(raw, patch_obj)
    assert merged.briefing.enabled is False
    assert merged.briefing.hour == 10
    assert merged.review_mode["editorial"] == "notify"
    assert merged.destinations["editorial"]["thread_id"] == 99
    assert merged.destinations["radar"]["chat_id"] == "-100222"
    assert merged.notify_failures["editorial"] is True


# ---------------------------------------------------------------------------
# 2. destination_for(settings, account, factory)
# ---------------------------------------------------------------------------


def test_destination_for_configured_factory_with_supergroup_topic():
    """
    Scenario: Fábrica con tema de supergrupo
    WHEN una fábrica tiene un chat y un tema configurados
    THEN sus avisos llegan a ese tema (devuelve chat_id y thread_id)
    """
    account = {"id": 1, "telegram_chat_id": "main-chat-123"}
    settings = {
        "destinations": {
            "editorial": {"chat_id": "-100999888", "thread_id": 777, "label": "#editorial-topic"},
        }
    }
    chat_id, thread_id = destination_for(settings, account, "editorial")
    assert chat_id == "-100999888"
    assert thread_id == 777


def test_destination_for_unconfigured_factory_falls_back_to_main_account_chat():
    """
    Scenario: Sin destino configurado
    WHEN una fábrica no tiene destino
    THEN sus avisos llegan al chat principal, como antes
    """
    account = {"id": 1, "telegram_chat_id": "main-chat-123"}
    settings = {
        "destinations": {
            "editorial": {"chat_id": "-100999888", "thread_id": 777, "label": "#editorial"},
        }
    }
    chat_id, thread_id = destination_for(settings, account, "quick_reaction")
    assert chat_id == "main-chat-123"
    assert thread_id is None


def test_destination_for_resolves_canonical_factory_aliases():
    """
    Verifica que llamadas con nombres alias (p. ej. editorial_planner, daily_stories, radar_intelligence)
    resuelvan a la misma fábrica canónica.
    """
    account = {"id": 1, "telegram_chat_id": "main-chat-123"}
    settings = {
        "destinations": {
            "editorial": {"chat_id": "-100111", "thread_id": 10, "label": "#editorial"},
            "stories": {"chat_id": "-100222", "thread_id": 20, "label": "#stories"},
        }
    }
    assert destination_for(settings, account, "editorial_planner") == ("-100111", 10)
    assert destination_for(settings, account, "daily_stories") == ("-100222", 20)


def test_destination_for_account_without_telegram_chat_id():
    """
    Si la cuenta no tiene telegram_chat_id y la fábrica no tiene destino, devuelve (None, None).
    """
    account = {"id": 1, "telegram_chat_id": None}
    chat_id, thread_id = destination_for({}, account, "editorial")
    assert chat_id is None
    assert thread_id is None


# ---------------------------------------------------------------------------
# 3. message_thread_id en el envío y fallback tras 400
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_review_sends_with_message_thread_id():
    """
    WHEN una fábrica tiene destino con thread_id
    THEN el envío a Telegram incluye message_thread_id en el payload.
    """
    account_row = {
        "id": 10,
        "user_id": USER_1,
        "telegram_chat_id": "main-chat-10",
        "telegram_settings": {
            "review_mode": {"editorial": "notify"},
            "destinations": {
                "editorial": {"chat_id": "-100777", "thread_id": 88, "label": "#editorial"},
            },
        },
    }

    with (
        patch("services.telegram_review._account_row", return_value=account_row),
        patch("services.telegram_review._session_row", return_value=None),
        patch("services.telegram_review._merge_session_metadata"),
        patch("services.telegram_review._post", new_callable=AsyncMock) as mock_post,
    ):
        mock_response = MagicMock(status_code=200)
        mock_post.return_value = mock_response

        ref = {"session_id": "sess-test-1", "status": "review"}
        sent = await notify_review(10, "editorial", ref)

        assert sent is True
        assert mock_post.called
        payload = mock_post.call_args[0][1]
        assert payload.get("chat_id") == "-100777"
        assert payload.get("message_thread_id") == 88


@pytest.mark.asyncio
async def test_notify_review_fallback_on_400_topic_rejected():
    """
    Scenario: El tema ya no existe (AD-5)
    WHEN Telegram rechaza el tema (código 400 Bad Request)
    THEN el aviso se reintenta y entrega en el chat principal sin message_thread_id
    """
    account_row = {
        "id": 10,
        "user_id": USER_1,
        "telegram_chat_id": "main-chat-fallback",
        "telegram_settings": {
            "review_mode": {"editorial": "notify"},
            "destinations": {
                "editorial": {
                    "chat_id": "-100777",
                    "thread_id": 999,
                    "label": "#editorial-deleted",
                },
            },
        },
    }

    with (
        patch("services.telegram_review._account_row", return_value=account_row),
        patch("services.telegram_review._session_row", return_value=None),
        patch("services.telegram_review._merge_session_metadata"),
        patch("services.telegram_review._post", new_callable=AsyncMock) as mock_post,
    ):
        # Primera llamada (con topic 999): falla con 400 Bad Request
        resp_400 = MagicMock(
            status_code=400, text='{"description": "Bad Request: message thread not found"}'
        )
        # Segunda llamada (reintento a chat principal): 200 OK
        resp_200 = MagicMock(status_code=200, text='{"ok": true}')
        mock_post.side_effect = [resp_400, resp_200]

        ref = {"session_id": "sess-test-2", "status": "review"}
        sent = await notify_review(10, "editorial", ref)

        assert sent is True
        assert mock_post.call_count == 2

        # Primera llamada intentó con el tema
        first_call_payload = mock_post.call_args_list[0][0][1]
        assert first_call_payload.get("chat_id") == "-100777"
        assert first_call_payload.get("message_thread_id") == 999

        # Segunda llamada reintentó al chat principal de la cuenta sin message_thread_id
        second_call_payload = mock_post.call_args_list[1][0][1]
        assert second_call_payload.get("chat_id") == "main-chat-fallback"
        assert second_call_payload.get("message_thread_id") is None


# ---------------------------------------------------------------------------
# 4. _chat_owns con destinos (AD-6)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chat_owns_accepts_main_chat_id():
    """
    _chat_owns acepta el telegram_chat_id principal de la cuenta.
    """
    account_row = {
        "id": 20,
        "user_id": USER_1,
        "telegram_chat_id": "main-chat-20",
        "telegram_settings": None,
    }
    with patch("services.telegram_review._account_row", return_value=account_row):
        assert await _chat_owns(20, "main-chat-20") is True


@pytest.mark.asyncio
async def test_chat_owns_accepts_any_configured_destination_chat_id():
    """
    Scenario: Pulsar en un grupo configurado (AD-6)
    WHEN alguien pulsa un botón en un destino configurado de la cuenta (grupo o supergrupo)
    THEN la acción se considera autorizada (_chat_owns devuelve True)
    """
    account_row = {
        "id": 20,
        "user_id": USER_1,
        "telegram_chat_id": "main-chat-20",
        "telegram_settings": {
            "destinations": {
                "editorial": {"chat_id": "-100555", "thread_id": 12, "label": "#editorial"},
                "stories": {"chat_id": "-100666", "thread_id": None, "label": "Grupo Stories"},
            }
        },
    }
    with patch("services.telegram_review._account_row", return_value=account_row):
        assert await _chat_owns(20, "-100555") is True
        assert await _chat_owns(20, "-100666") is True
        assert await _chat_owns(20, "main-chat-20") is True


@pytest.mark.asyncio
async def test_chat_owns_rejects_unrelated_chat():
    """
    Scenario: Chat ajeno
    WHEN se pulsa un botón desde un chat que no es de la cuenta ni está en destinos
    THEN _chat_owns devuelve False y la acción se ignora
    """
    account_row = {
        "id": 20,
        "user_id": USER_1,
        "telegram_chat_id": "main-chat-20",
        "telegram_settings": {
            "destinations": {
                "editorial": {"chat_id": "-100555", "thread_id": 12, "label": "#editorial"},
            }
        },
    }
    with patch("services.telegram_review._account_row", return_value=account_row):
        assert await _chat_owns(20, "attacker-chat-999") is False
        assert await _chat_owns(20, "-100999999") is False


# ---------------------------------------------------------------------------
# 5. Silenciar con aviso de fallo (notify_failures)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_review_mode_none_with_notify_failures_true():
    """
    Scenario: Silenciar con aviso de fallo
    WHEN una fábrica está silenciada (review_mode='none') y notify_failures[factory] es True:
    - En estados normales (p. ej. review o paused): NO se envía nada
    - Si falla (status='failed'): SÍ se entrega aviso de fallo
    """
    account_row = {
        "id": 30,
        "user_id": USER_1,
        "telegram_chat_id": "main-chat-30",
        "telegram_settings": {
            "review_mode": {"daily_stories": "none"},
            "notify_failures": {"daily_stories": True},
        },
    }

    with (
        patch("services.telegram_review._account_row", return_value=account_row),
        patch("services.telegram_review._session_row", return_value=None),
        patch("services.telegram_review._merge_session_metadata"),
        patch("services.telegram_review._send", new_callable=AsyncMock) as mock_send,
    ):
        mock_send.return_value = True

        # Estado normal de revisión: no debe enviar nada
        ref_normal = {"session_id": "sess-stories-1", "status": "review"}
        sent_normal = await notify_review(30, "daily_stories", ref_normal)
        assert sent_normal is False
        assert not mock_send.called

        # Estado de fallo: debe enviar aviso
        ref_failed = {
            "session_id": "sess-stories-2",
            "status": "failed",
            "error": "Fallo al generar frames",
        }
        sent_failed = await notify_review(30, "daily_stories", ref_failed)
        assert sent_failed is True
        assert mock_send.called


# ---------------------------------------------------------------------------
# 6. Aislamiento por user_id
# ---------------------------------------------------------------------------


def test_destination_routing_user_isolation():
    """
    Valida que los destinos configurados para la cuenta del Usuario A no puedan ser
    consultados o utilizados al evaluar destinos de una cuenta del Usuario B.
    """
    account_user_1 = {"id": 101, "user_id": USER_1, "telegram_chat_id": "chat-u1"}
    settings_user_1 = {
        "destinations": {"editorial": {"chat_id": "-100-user1", "thread_id": 1, "label": "#u1"}}
    }

    account_user_2 = {"id": 202, "user_id": USER_2, "telegram_chat_id": "chat-u2"}
    settings_user_2 = {
        "destinations": {"editorial": {"chat_id": "-100-user2", "thread_id": 2, "label": "#u2"}}
    }

    dest_1 = destination_for(settings_user_1, account_user_1, "editorial")
    dest_2 = destination_for(settings_user_2, account_user_2, "editorial")

    assert dest_1 == ("-100-user1", 1)
    assert dest_2 == ("-100-user2", 2)
    assert dest_1 != dest_2


# ---------------------------------------------------------------------------
# 7. Rutas GET/PATCH /api/telegram/settings/{account_id} y validación
# ---------------------------------------------------------------------------


@pytest.fixture
def api_client():
    current_user = User(id=USER_1, email="user1@example.com")
    app.dependency_overrides[get_current_user] = lambda: current_user
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_get_telegram_settings_includes_destinations_and_notify_failures(api_client):
    """
    Spec: telegram-factory-routing / AD-4
    GET /api/telegram/settings/{account_id} devuelve destinations y notify_failures (vacíos por defecto).
    """
    with patch("database.supabase_client.get_supabase_admin_client") as mock_get_admin:
        admin_client = MagicMock()
        mock_get_admin.return_value = admin_client
        admin_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
            MagicMock(
                data=[
                    {
                        "id": 101,
                        "user_id": USER_1,
                        "telegram_chat_id": "chat-101",
                        "telegram_settings": None,
                    }
                ]
            )
        )

        response = api_client.get("/api/telegram/settings/101")
        assert response.status_code == 200
        data = response.json()
        assert "destinations" in data
        assert data["destinations"] == {}
        assert "notify_failures" in data
        assert data["notify_failures"] == {}


def test_patch_telegram_settings_updates_destinations_and_notify_failures(api_client):
    """
    Spec: telegram-factory-routing / Guardar enrutamiento
    PATCH /api/telegram/settings/{account_id} guarda destinations y notify_failures.
    """
    with patch("database.supabase_client.get_supabase_admin_client") as mock_get_admin:
        admin_client = MagicMock()
        mock_get_admin.return_value = admin_client
        admin_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
            MagicMock(
                data=[
                    {
                        "id": 101,
                        "user_id": USER_1,
                        "telegram_chat_id": "chat-101",
                        "telegram_settings": {"review_mode": {"editorial": "review"}},
                    }
                ]
            )
        )
        admin_client.table.return_value.update.return_value.eq.return_value.execute.return_value = (
            MagicMock(data=[{"id": 101}])
        )

        patch_payload = {
            "destinations": {
                "editorial": {"chat_id": "-100123456789", "thread_id": 42, "label": "#editorial"},
            },
            "notify_failures": {
                "stories": True,
            },
        }
        response = api_client.patch("/api/telegram/settings/101", json=patch_payload)
        assert response.status_code == 200
        data = response.json()
        assert data["destinations"]["editorial"]["chat_id"] == "-100123456789"
        assert data["destinations"]["editorial"]["thread_id"] == 42
        assert data["notify_failures"]["stories"] is True


def test_patch_telegram_settings_validates_chat_id_and_thread_id(api_client):
    """
    Design: API Changes
    chat_id debe ser numérico (-?\\d+) y thread_id debe ser entero positivo (> 0).
    Valores inválidos devuelven 422 Unprocessable Entity.
    """
    with patch("database.supabase_client.get_supabase_admin_client") as mock_get_admin:
        admin_client = MagicMock()
        mock_get_admin.return_value = admin_client
        admin_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
            MagicMock(
                data=[
                    {
                        "id": 101,
                        "user_id": USER_1,
                        "telegram_chat_id": "chat-101",
                        "telegram_settings": None,
                    }
                ]
            )
        )

        # chat_id no numérico -> 422
        res_bad_chat = api_client.patch(
            "/api/telegram/settings/101",
            json={
                "destinations": {
                    "editorial": {"chat_id": "not-numeric-chat", "thread_id": None, "label": "Bad"}
                }
            },
        )
        assert res_bad_chat.status_code == 422

        # thread_id <= 0 -> 422
        res_bad_thread = api_client.patch(
            "/api/telegram/settings/101",
            json={
                "destinations": {
                    "editorial": {"chat_id": "-100123", "thread_id": 0, "label": "Bad"}
                }
            },
        )
        assert res_bad_thread.status_code == 422


def test_patch_telegram_settings_forbidden_for_other_user(api_client):
    """
    Validación de aislamiento por user_id en el endpoint de ajustes:
    Un usuario no puede modificar los destinos ni ajustes de otra cuenta (403 Forbidden).
    """
    from tests.fake_supabase import FakeSupabase

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 202,
                    "user_id": USER_2,  # Pertenece a USER_2, no a USER_1
                    "telegram_chat_id": "chat-202",
                    "telegram_settings": None,
                }
            ]
        }
    )
    before = copy.deepcopy(db.store)
    with patch("database.supabase_client.get_supabase_admin_client", return_value=db):
        response = api_client.patch(
            "/api/telegram/settings/202",
            json={
                "destinations": {
                    "editorial": {"chat_id": "-100999", "thread_id": None, "label": "Hack"}
                }
            },
        )
        assert response.status_code == 403
    assert db.store == before
