"""
Tests desde spec.md y design.md (adversarial-tests) para shot_list de campaña mensual
(backend/tests/test_campaign_shot_list.py).

Contratos cubiertos (AD-7, AD-9, spec «Lista de producción por semana»):
- normalize_shot_list(raw, strategy_mode)
- supabase_create_monthly_campaign con shot_list (insert, reemplazo de rejected, idempotencia)
- GET/POST /api/agent/campaign (preservación sin campo, normalización, ida y vuelta, filas viejas)
"""

import copy
import logging
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase


@pytest.fixture
def client():
    orig_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, email="test@example.com")
    try:
        yield TestClient(app)
    finally:
        if orig_user is not None:
            app.dependency_overrides[get_current_user] = orig_user
        else:
            app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_user_supabase_client, None)


def _seed_db(campaigns=None) -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 12, "user_id": USER_ID, "username": "cuenta_test"},
                {"id": 99, "user_id": "otro-usuario", "username": "ajena"},
            ],
            "monthly_campaigns": campaigns or [],
        }
    )


# ---------------------------------------------------------------------------
# 1. normalize_shot_list (AD-7)
# ---------------------------------------------------------------------------


def test_normalize_shot_list_rekeys_valid_weeks_and_drops_invalid(caplog):
    from services.campaign_shot_list import normalize_shot_list

    raw = {
        "semana 2": [{"format": "post", "brief": "Café en barra"}],
        "telemetry_3": [{"format": "story", "brief": "Detrás de cámaras"}],
        "0": [{"format": "post", "brief": "Semana cero"}],
        "week_5": [{"format": "post", "brief": "Semana cinco"}],
        "intro": [{"format": "post", "brief": "Sin número"}],
    }

    with caplog.at_level(logging.WARNING):
        result = normalize_shot_list(raw, "commercial_campaign")

    assert result == {
        "2": [{"format": "post", "brief": "Café en barra"}],
        "3": [{"format": "story", "brief": "Detrás de cámaras"}],
    }
    assert len(caplog.records) >= 3


def test_normalize_shot_list_lowercases_and_strips_formats():
    from services.campaign_shot_list import normalize_shot_list

    raw = {
        "1": [
            {"format": "Carousel ", "brief": "  Producto en mesa  "},
            {"format": "REEL", "brief": "Preparación rápida"},
        ]
    }

    result = normalize_shot_list(raw, "commercial_campaign")

    assert result == {
        "1": [
            {"format": "carousel", "brief": "Producto en mesa"},
            {"format": "reel", "brief": "Preparación rápida"},
        ]
    }


def test_normalize_shot_list_drops_bad_items_and_truncates_brief(caplog):
    from services.campaign_shot_list import normalize_shot_list

    long_brief = "x" * 250
    raw = {
        "1": [
            {"format": "video", "brief": "Formato no válido"},
            {"format": "post", "brief": "   "},
            "no es un dict",
            123,
            {"format": "post", "brief": long_brief},
        ]
    }

    with caplog.at_level(logging.WARNING):
        result = normalize_shot_list(raw, "commercial_campaign")

    assert result == {"1": [{"format": "post", "brief": "x" * 200}]}
    assert len(result["1"][0]["brief"]) == 200
    assert len(caplog.records) >= 4


def test_normalize_shot_list_is_idempotent():
    from services.campaign_shot_list import normalize_shot_list

    raw = {
        "semana 1": [
            {"format": "POST ", "brief": "  Foto 1  "},
            {"format": "REEL", "brief": "Clip 2"},
            {"format": "bad", "brief": "Descartada"},
        ],
        "4": [{"format": "story", "brief": "Cierre"}],
    }

    once = normalize_shot_list(raw, "commercial_campaign")
    twice = normalize_shot_list(once, "commercial_campaign")
    assert twice == once


def test_normalize_shot_list_is_idempotent_when_truncation_lands_on_space():
    from services.campaign_shot_list import normalize_shot_list

    brief_with_space_at_200 = ("a" * 199) + " " + ("b" * 20)
    raw = {"1": [{"format": "post", "brief": brief_with_space_at_200}]}

    once = normalize_shot_list(raw, "commercial_campaign")
    twice = normalize_shot_list(once, "commercial_campaign")

    saved_brief = once["1"][0]["brief"]
    assert not saved_brief.endswith(" ")
    assert len(saved_brief) <= 200
    assert twice == once


def test_normalize_shot_list_caps_by_strategy_mode():
    from services.campaign_shot_list import normalize_shot_list

    items = [
        {"format": "post", "brief": "Item 1"},
        {"format": "carousel", "brief": "Item 2"},
        {"format": "story", "brief": "Item 3"},
        {"format": "reel", "brief": "Item 4"},
    ]

    commercial = normalize_shot_list({"1": items}, "commercial_campaign")
    assert [it["brief"] for it in commercial["1"]] == ["Item 1", "Item 2", "Item 3"]

    personal = normalize_shot_list({"1": items}, "personal_storyline")
    assert [it["brief"] for it in personal["1"]] == ["Item 1"]


def test_normalize_shot_list_drops_empty_weeks_and_non_dict_inputs():
    from services.campaign_shot_list import normalize_shot_list

    assert normalize_shot_list(None, "commercial_campaign") == {}
    assert normalize_shot_list(["post"], "commercial_campaign") == {}
    assert (
        normalize_shot_list(
            {
                "1": [],
                "2": [{"format": "unknown", "brief": "algo"}],
                "3": [{"format": "post", "brief": "Válido"}],
            },
            "commercial_campaign",
        )
        == {"3": [{"format": "post", "brief": "Válido"}]}
    )


# ---------------------------------------------------------------------------
# 2. supabase_create_monthly_campaign con FakeSupabase (AD-7)
# ---------------------------------------------------------------------------


def test_mcp_create_monthly_campaign_saves_normalized_shot_list_on_insert():
    from mcp.supabase_server import supabase_create_monthly_campaign

    fake_db = _seed_db()
    raw_shot_list = {
        "semana 1": [
            {"format": "Carousel ", "brief": "Foto 1"},
            {"format": "REEL", "brief": "Clip 2"},
            {"format": "post", "brief": "Foto 3"},
            {"format": "story", "brief": "Sobra en comercial"},
        ],
        "9": [{"format": "post", "brief": "Semana inválida"}],
    }

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=fake_db):
        res = supabase_create_monthly_campaign(
            instagram_account_id=12,
            month_date="2026-11-01",
            strategy_mode="commercial_campaign",
            title="Campaña Noviembre",
            weekly_focus={"1": "Arranque"},
            shot_list=raw_shot_list,
        )

    assert res["created"] is True
    expected = {
        "1": [
            {"format": "carousel", "brief": "Foto 1"},
            {"format": "reel", "brief": "Clip 2"},
            {"format": "post", "brief": "Foto 3"},
        ]
    }
    assert res["campaign"]["shot_list"] == expected
    assert fake_db.store["monthly_campaigns"][0]["shot_list"] == expected


def test_mcp_create_monthly_campaign_replaces_rejected_with_new_shot_list():
    from mcp.supabase_server import supabase_create_monthly_campaign

    fake_db = _seed_db(
        campaigns=[
            {
                "id": "old-rejected",
                "account_id": 12,
                "month_date": "2026-11-01",
                "strategy_mode": "commercial_campaign",
                "title": "Rechazada",
                "status": "rejected",
                "shot_list": {"1": [{"format": "post", "brief": "Vieja"}]},
            }
        ]
    )

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=fake_db):
        res = supabase_create_monthly_campaign(
            instagram_account_id=12,
            month_date="2026-11-01",
            strategy_mode="personal_storyline",
            title="Nueva historia",
            shot_list={
                "2": [
                    {"format": "story", "brief": "Sugerencia 1"},
                    {"format": "post", "brief": "Sugerencia 2 sobrante"},
                ]
            },
        )

    assert res["created"] is True
    expected = {"2": [{"format": "story", "brief": "Sugerencia 1"}]}
    assert res["campaign"]["shot_list"] == expected
    assert fake_db.store["monthly_campaigns"][0]["shot_list"] == expected


def test_mcp_create_monthly_campaign_defaults_shot_list_to_empty_dict():
    from mcp.supabase_server import supabase_create_monthly_campaign

    fake_db = _seed_db()

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=fake_db):
        res = supabase_create_monthly_campaign(
            instagram_account_id=12,
            month_date="2026-11-01",
            strategy_mode="commercial_campaign",
            title="Sin déficit",
        )

    assert res["created"] is True
    assert res["campaign"]["shot_list"] == {}
    assert fake_db.store["monthly_campaigns"][0]["shot_list"] == {}


def test_mcp_create_monthly_campaign_pending_keeps_existing_shot_list():
    from mcp.supabase_server import supabase_create_monthly_campaign

    existing_shot_list = {"1": [{"format": "post", "brief": "Original"}]}
    fake_db = _seed_db(
        campaigns=[
            {
                "id": "pending-1",
                "account_id": 12,
                "month_date": "2026-11-01",
                "strategy_mode": "commercial_campaign",
                "title": "Pendiente",
                "status": "pending_approval",
                "shot_list": copy.deepcopy(existing_shot_list),
            }
        ]
    )

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=fake_db):
        res = supabase_create_monthly_campaign(
            instagram_account_id=12,
            month_date="2026-11-01",
            strategy_mode="commercial_campaign",
            title="Intento duplicado",
            shot_list={"1": [{"format": "reel", "brief": "No debe sobreescribir"}]},
        )

    assert res["created"] is False
    assert res["campaign"]["shot_list"] == existing_shot_list
    assert fake_db.store["monthly_campaigns"][0]["shot_list"] == existing_shot_list


# ---------------------------------------------------------------------------
# 3. GET / POST /api/agent/campaign (AD-9)
# ---------------------------------------------------------------------------


def test_post_campaign_without_shot_list_preserves_existing_in_db(client):
    saved_shot_list = {"1": [{"format": "carousel", "brief": "Mesa de trabajo"}]}
    fake_db = _seed_db(
        campaigns=[
            {
                "id": "camp-1",
                "account_id": 12,
                "month_date": "2026-11-01",
                "strategy_mode": "commercial_campaign",
                "title": "Original",
                "description": "Desc",
                "milestones": [],
                "weekly_focus": {"1": "Foco 1"},
                "shot_list": copy.deepcopy(saved_shot_list),
                "status": "pending_approval",
                "generated_by": "hermes",
                "resolved_at": None,
            }
        ]
    )
    app.dependency_overrides[get_user_supabase_client] = lambda: fake_db

    with patch("routes.agent_routes.admin_supabase", fake_db):
        resp = client.post(
            "/api/agent/campaign",
            json={
                "id": "camp-1",
                "account_id": 12,
                "month_date": "2026-11-01",
                "strategy_mode": "commercial_campaign",
                "title": "Título editado desde la web",
                "description": "Desc",
                "milestones": [],
                "weekly_focus": {"1": "Foco 1"},
            },
        )

    assert resp.status_code == 200
    assert resp.json()["shot_list"] == saved_shot_list
    assert fake_db.store["monthly_campaigns"][0]["shot_list"] == saved_shot_list


def test_post_campaign_with_shot_list_normalizes_and_persists(client):
    fake_db = _seed_db()
    app.dependency_overrides[get_user_supabase_client] = lambda: fake_db

    with patch("routes.agent_routes.admin_supabase", fake_db):
        resp = client.post(
            "/api/agent/campaign",
            json={
                "account_id": 12,
                "month_date": "2026-11-01",
                "strategy_mode": "personal_storyline",
                "title": "Mi diario",
                "shot_list": {
                    "semana 2": [
                        {"format": "REEL", "brief": "Paseo"},
                        {"format": "post", "brief": "Segunda sobrante en personal"},
                    ],
                    "0": [{"format": "post", "brief": "Fuera de rango"}],
                },
            },
        )

    assert resp.status_code == 200
    expected = {"2": [{"format": "reel", "brief": "Paseo"}]}
    assert resp.json()["shot_list"] == expected
    assert fake_db.store["monthly_campaigns"][0]["shot_list"] == expected


def test_get_then_post_campaign_roundtrip_keeps_shot_list_identical(client):
    initial_shot_list = {
        "1": [{"format": "post", "brief": "Detalle producto"}],
        "3": [{"format": "reel", "brief": "Proceso completo"}],
    }
    fake_db = _seed_db(
        campaigns=[
            {
                "id": "camp-rt",
                "account_id": 12,
                "month_date": "2026-11-01",
                "strategy_mode": "commercial_campaign",
                "title": "Roundtrip",
                "description": "Desc",
                "milestones": [],
                "weekly_focus": {"1": "F1"},
                "shot_list": copy.deepcopy(initial_shot_list),
                "status": "approved",
                "generated_by": "hermes",
                "resolved_at": None,
            }
        ]
    )
    app.dependency_overrides[get_user_supabase_client] = lambda: fake_db

    with patch("routes.agent_routes.admin_supabase", fake_db):
        get_resp = client.get("/api/agent/campaign?account_id=12&month_date=2026-11-01")
        assert get_resp.status_code == 200
        campaign_payload = get_resp.json()
        assert campaign_payload["shot_list"] == initial_shot_list

        post_resp = client.post("/api/agent/campaign", json=campaign_payload)

    assert post_resp.status_code == 200
    assert post_resp.json()["shot_list"] == initial_shot_list
    assert fake_db.store["monthly_campaigns"][0]["shot_list"] == initial_shot_list


def test_get_legacy_campaign_without_shot_list_column_returns_empty_dict(client):
    fake_db = _seed_db(
        campaigns=[
            {
                "id": "camp-legacy",
                "account_id": 12,
                "month_date": "2026-09-01",
                "strategy_mode": "commercial_campaign",
                "title": "Antigua",
                "description": None,
                "milestones": [],
                "weekly_focus": {},
            }
        ]
    )
    app.dependency_overrides[get_user_supabase_client] = lambda: fake_db

    with patch("routes.agent_routes.admin_supabase", fake_db):
        resp = client.get("/api/agent/campaign?account_id=12&month_date=2026-09-01")

    assert resp.status_code == 200
    assert resp.json()["shot_list"] == {}
