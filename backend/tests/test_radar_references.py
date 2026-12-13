"""
Tests desde spec ("Radar sin referentes", "Radar con referentes", "Referentes sin Facebook Login", AD-18)
con adversarial-tests:
- reference_context -> none sin llamadas a la Graph API
- ok con caché fresca y 0 llamadas
- solo los caducados se consultan
- uno con error -> partial con note y el Radar sigue
- todos con error -> partial sin summary
- Instagram Login -> unavailable sin llamadas
- excepción del análisis -> partial (no rompe step_search)
- step_search guarda references_status / references_note
- el prompt y el rationale de radar_synthesis no mencionan referentes con none
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from models.schemas import WorkshopType
from services import reference_accounts as ra
from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.radar_workshop import RadarWorkshop
from tests.fake_supabase import FakeSupabase

NOW = datetime.now(timezone.utc)


def _media(
    days_ago: int, likes: int, comments: int = 0, kind: str = "IMAGE", caption: str = "Hola"
):
    return {
        "caption": caption,
        "media_type": "VIDEO" if kind == "REELS" else kind,
        "media_product_type": "REELS" if kind == "REELS" else "FEED",
        "like_count": likes,
        "comments_count": comments,
        "timestamp": (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S+0000"),
        "permalink": f"https://instagram.com/p/{days_ago}{likes}",
    }


def _discovery_payload(username: str):
    return {
        "username": username,
        "followers_count": 2500,
        "media_count": 50,
        "media": {
            "data": [
                _media(1, 120, 15, "REELS", f"Gancho viral de @{username}\nContenido de prueba"),
                _media(3, 80, 5, "CAROUSEL_ALBUM", f"Consejo práctico de @{username}"),
                _media(5, 40, 2, "IMAGE", f"Post estándar de @{username}"),
            ]
        },
    }


def _ok_response(payload):
    resp = MagicMock(ok=True, status_code=200, content=b"{}")
    resp.json.return_value = {"business_discovery": payload, "id": "1"}
    return resp


def _error_response(code: int, subcode=None, message="error"):
    resp = MagicMock(ok=False, status_code=400, content=b"{}")
    resp.json.return_value = {"error": {"code": code, "error_subcode": subcode, "message": message}}
    return resp


def _build_fake_db(
    account_id: int = 7,
    refs: Optional[List[str]] = None,
    snapshots: Optional[List[Dict[str, Any]]] = None,
    login_type: str = "facebook",
    token: Optional[str] = "enc_token",
):
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": account_id,
                    "user_id": "user-radar-ref",
                    "username": "my_account",
                    "sector": "Marketing",
                    "purpose": "Aprender tácticas de contenido",
                    "target_audience": "Creadores y marcas",
                    "reference_accounts": refs if refs is not None else [],
                    "content_pillars": ["marketing", "estrategia"],
                    "content_type_mix": {"post": 1, "reel": 2, "carousel": 1, "story": 0},
                    "best_times": ["19:00", "21:00"],
                    "instagram_business_account_id": "17841400000000000",
                    "long_lived_access_token": token,
                    "login_type": login_type,
                    "followers_count": 1000,
                }
            ],
            "reference_account_snapshots": snapshots or [],
            "account_performance_insights": [],
            "agent_decisions": [],
            "niche_insights": [
                {
                    "niche_key": "marketing_aprender_tacticas_de_contenido",
                    "sources": [
                        {
                            "title": "Instagram Trends",
                            "domain": "creators.instagram.com",
                            "url": "https://creators.instagram.com/trends",
                        }
                    ],
                }
            ],
        }
    )


# ---------------------------------------------------------------------------
# 1. reference_context -> none sin llamadas a la Graph API
# ---------------------------------------------------------------------------


def test_reference_context_none_when_no_reference_accounts():
    fake = _build_fake_db(refs=[])
    with (
        patch.object(ra, "get_supabase_admin_client", return_value=fake),
        patch.object(ra.requests, "get") as mock_get,
    ):
        ctx = ra.reference_context(7)
        assert ctx["status"] == "none"
        assert not ctx.get("summary")
        mock_get.assert_not_called()


def test_reference_context_none_when_reference_accounts_none():
    fake = _build_fake_db(refs=None)
    with (
        patch.object(ra, "get_supabase_admin_client", return_value=fake),
        patch.object(ra.requests, "get") as mock_get,
    ):
        ctx = ra.reference_context(7)
        assert ctx["status"] == "none"
        mock_get.assert_not_called()


# ---------------------------------------------------------------------------
# 2. ok con caché fresca y 0 llamadas
# ---------------------------------------------------------------------------


def test_reference_context_ok_with_fresh_cache_zero_calls():
    fresh_snapshot = {
        "id": 10,
        "account_id": 7,
        "username": "competidor_top",
        "status": "ok",
        "fetched_at": (NOW - timedelta(days=2)).isoformat(),
        "error_message": None,
        "payload": {
            "followers": 2500,
            "posts_per_week": 4.0,
            "format_mix": {"reel": 50, "carousel": 30, "post": 20},
            "hook_formulas": ["pregunta_directa"],
            "top_posts": [
                {"caption_first_line": "Gancho top de competidor", "engagement_rate": 5.2}
            ],
        },
    }
    fake = _build_fake_db(
        refs=["competidor_top"], snapshots=[fresh_snapshot], login_type="facebook"
    )
    with (
        patch.object(ra, "get_supabase_admin_client", return_value=fake),
        patch.object(ra, "decrypt_token", return_value="decrypted-token"),
        patch.object(ra.requests, "get") as mock_get,
    ):
        ctx = ra.reference_context(7)
        assert ctx["status"] == "ok"
        assert ctx.get("summary") and "@competidor_top" in ctx["summary"]
        assert not ctx.get("note")
        mock_get.assert_not_called()


# ---------------------------------------------------------------------------
# 3. solo los caducados se consultan
# ---------------------------------------------------------------------------


def test_reference_context_queries_only_stale_references():
    fresh_snapshot = {
        "id": 11,
        "account_id": 7,
        "username": "fresco",
        "status": "ok",
        "fetched_at": (NOW - timedelta(days=1)).isoformat(),
        "error_message": None,
        "payload": {
            "followers": 3000,
            "posts_per_week": 3.0,
            "format_mix": {"reel": 60, "post": 40},
            "hook_formulas": [],
            "top_posts": [],
        },
    }
    stale_snapshot = {
        "id": 12,
        "account_id": 7,
        "username": "caducado",
        "status": "ok",
        "fetched_at": (NOW - timedelta(days=10)).isoformat(),
        "error_message": None,
        "payload": None,
    }
    fake = _build_fake_db(
        refs=["fresco", "caducado"],
        snapshots=[fresh_snapshot, stale_snapshot],
        login_type="facebook",
    )
    mock_get = MagicMock(return_value=_ok_response(_discovery_payload("caducado")))

    with (
        patch.object(ra, "get_supabase_admin_client", return_value=fake),
        patch.object(ra, "decrypt_token", return_value="decrypted-token"),
        patch.object(ra.requests, "get", mock_get),
    ):
        ctx = ra.reference_context(7)
        assert ctx["status"] == "ok"
        assert mock_get.call_count == 1
        called_url = mock_get.call_args[0][0] if mock_get.call_args[0] else ""
        called_params = mock_get.call_args[1].get("params", {})
        assert "caducado" in str(called_params) or "caducado" in str(called_url)
        assert "fresco" not in str(called_params)


# ---------------------------------------------------------------------------
# 4. uno con error -> partial con note y el Radar sigue
# ---------------------------------------------------------------------------


def test_reference_context_one_error_yields_partial_with_note():
    fake = _build_fake_db(refs=["bueno", "malo"], snapshots=[], login_type="facebook")

    def side_effect(url, params=None, **kwargs):
        p_str = str(params or "")
        if "bueno" in p_str:
            return _ok_response(_discovery_payload("bueno"))
        return _error_response(100, message="malo no es una cuenta profesional")

    with (
        patch.object(ra, "get_supabase_admin_client", return_value=fake),
        patch.object(ra, "decrypt_token", return_value="decrypted-token"),
        patch.object(ra.requests, "get", side_effect=side_effect),
    ):
        ctx = ra.reference_context(7)
        assert ctx["status"] == "partial"
        assert "@bueno" in (ctx.get("summary") or "")
        assert ctx.get("note") and "@malo" in ctx["note"]


# ---------------------------------------------------------------------------
# 5. todos con error -> partial sin summary
# ---------------------------------------------------------------------------


def test_reference_context_all_errors_yields_partial_without_summary():
    fake = _build_fake_db(refs=["fallo1", "fallo2"], snapshots=[], login_type="facebook")

    def side_effect(url, params=None, **kwargs):
        return _error_response(100, message="No es una cuenta profesional")

    with (
        patch.object(ra, "get_supabase_admin_client", return_value=fake),
        patch.object(ra, "decrypt_token", return_value="decrypted-token"),
        patch.object(ra.requests, "get", side_effect=side_effect),
    ):
        ctx = ra.reference_context(7)
        assert ctx["status"] == "partial"
        assert not ctx.get("summary")
        assert ctx.get("note") and ("@fallo1" in ctx["note"] or "@fallo2" in ctx["note"])


# ---------------------------------------------------------------------------
# 6. Instagram Login -> unavailable sin llamadas
# ---------------------------------------------------------------------------


def test_reference_context_unavailable_on_instagram_login():
    fake = _build_fake_db(refs=["referente_ig"], snapshots=[], login_type="instagram")
    with (
        patch.object(ra, "get_supabase_admin_client", return_value=fake),
        patch.object(ra, "decrypt_token", return_value="decrypted-token"),
        patch.object(ra.requests, "get") as mock_get,
    ):
        ctx = ra.reference_context(7)
        assert ctx["status"] == "unavailable"
        assert not ctx.get("summary")
        assert ctx.get("note") and "Facebook Login" in ctx["note"]
        mock_get.assert_not_called()


# ---------------------------------------------------------------------------
# 7. excepción del análisis -> partial (no rompe step_search)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reference_context_exception_yields_partial_and_does_not_break_step_search():
    fake = _build_fake_db(refs=["alguno"], login_type="facebook")
    radar = RadarWorkshop()
    ctx = WorkshopContext(
        session_id=str(uuid4()),
        account_id=7,
        account=fake.store["instagram_accounts"][0],
        trigger="manual",
        input={},
        metadata={},
        substep_id=1,
    )

    with (
        patch(
            "services.hermes.workshops.radar_workshop.get_supabase_admin_client", return_value=fake
        ),
        patch(
            "services.hermes.workshops.radar_workshop.run_niche_research_skill",
            return_value={"regenerated": True, "brief": "Investigación nicho"},
        ),
        patch(
            "services.hermes.workshops.radar_workshop.get_niche_insight",
            return_value={"sources": []},
        ),
        patch(
            "services.hermes.workshops.radar_workshop.reference_context",
            side_effect=RuntimeError("Fallo inesperado de red"),
        ),
    ):
        result = await radar.step_search(ctx)
        assert result.payload.get("references_status") == "partial"
        assert result.payload.get("references_note")
        assert "brief" in result.payload


# ---------------------------------------------------------------------------
# 8. step_search guarda references_status / references_note
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_step_search_saves_references_status_and_note():
    fake = _build_fake_db(refs=["ref_test"], login_type="facebook")
    radar = RadarWorkshop()
    ctx = WorkshopContext(
        session_id=str(uuid4()),
        account_id=7,
        account=fake.store["instagram_accounts"][0],
        trigger="manual",
        input={},
        metadata={},
        substep_id=1,
    )

    mock_ref_ctx = {
        "status": "partial",
        "summary": "Resumen parcial de referentes",
        "note": "@ref_test no es una cuenta profesional",
    }

    with (
        patch(
            "services.hermes.workshops.radar_workshop.get_supabase_admin_client", return_value=fake
        ),
        patch(
            "services.hermes.workshops.radar_workshop.run_niche_research_skill",
            return_value={"regenerated": True, "brief": "Brief de nicho"},
        ),
        patch(
            "services.hermes.workshops.radar_workshop.get_niche_insight",
            return_value={"sources": [{"title": "Trend", "url": "https://trend.com"}]},
        ),
        patch(
            "services.hermes.workshops.radar_workshop.reference_context", return_value=mock_ref_ctx
        ),
    ):
        result = await radar.step_search(ctx)
        assert result.payload.get("references_status") == "partial"
        assert result.payload.get("references_note") == "@ref_test no es una cuenta profesional"
        assert result.payload.get("references") == "Resumen parcial de referentes"


# ---------------------------------------------------------------------------
# 9. prompt y rationale de radar_synthesis no mencionan referentes con none
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_radar_synthesis_does_not_mention_references_when_status_is_none():
    fake = _build_fake_db(refs=[])
    radar = RadarWorkshop()
    ctx = WorkshopContext(
        session_id=str(uuid4()),
        account_id=7,
        account=fake.store["instagram_accounts"][0],
        trigger="manual",
        input={},
        metadata={},
        substep_id=2,
        payloads={
            "search": {
                "niche": "marketing_aprender_tacticas_de_contenido",
                "brief": "Brief del nicho de marketing",
                "sources": [{"title": "Trend", "url": "https://trend.com"}],
                "references": "",
                "references_status": "none",
                "references_note": None,
            }
        },
    )

    mock_llm_json = json.dumps(
        {
            "recommendations": [
                {
                    "title": "Publicar carruseles prácticos",
                    "summary": "Buena retención.",
                    "category": "formatos",
                    "fit": "encaja",
                    "fit_reason": "Encaja con los creadores de contenido.",
                    "action": {"type": "context", "workshops": ["editorial_planner"]},
                    "sources": [{"title": "Trend", "url": "https://trend.com"}],
                }
            ]
        }
    )

    captured_prompt: List[str] = []

    async def mock_generate(prompt: str, **kwargs):
        captured_prompt.append(prompt)
        return mock_llm_json

    recorded_decisions: List[Dict[str, Any]] = []

    def mock_record_decision(**kwargs):
        recorded_decisions.append(kwargs)
        return {"id": 999}

    with (
        patch(
            "services.hermes.workshops.radar_workshop.get_supabase_admin_client", return_value=fake
        ),
        patch(
            "services.hermes.workshops.radar_workshop.get_active_performance_insights",
            return_value=[],
        ),
        patch("services.hermes.workshops.radar_workshop.list_recommendations", return_value=[]),
        patch("services.hermes.workshops.radar_workshop.save_pending", return_value=True),
        patch(
            "services.hermes.workshops.radar_workshop.generate_gemini_content",
            side_effect=mock_generate,
        ),
        patch(
            "services.hermes.workshops.radar_workshop.record_agent_decision",
            side_effect=mock_record_decision,
        ),
    ):
        result = await radar.step_synthesis(ctx)
        assert len(result.payload.get("directives", [])) == 1

        assert len(captured_prompt) == 1
        prompt = captured_prompt[0]
        # El prompt no menciona referentes con status none
        assert "Cuentas de referencia" not in prompt or "sin referentes" in prompt.lower()
        assert "los referentes" not in prompt.lower()

        assert len(recorded_decisions) == 1
        rationale = recorded_decisions[0].get("rationale", "")
        # El rationale no menciona referentes con none
        assert "referentes" not in rationale.lower()
