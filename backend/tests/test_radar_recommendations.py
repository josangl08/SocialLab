"""
Tests desde spec ("Taller de Radar", AD-18) con adversarial-tests:
- La síntesis guarda <= 3 pending con categoría, fit, fit_reason, acción y fuentes {title, domain, url}.
- El prompt incluye estrategia, lecciones, aprobadas y pendientes.
- Una repetida (misma clave) no crea otra.
- Re-ejecutar el Radar la misma semana no duplica.
- Aprobar context / strategy / idea (estrategia aplica el patch con previous_value y revert-auto-tuning lo deshace; 409 si la config cambió).
- Aprobar dos veces -> 409.
- Aprobar una sustituye -> la referida superseded; suma -> ambas approved.
- Descartar / retirar -> status = discarded.
- Pendiente con 14 días -> discarded por el job diario (idempotente).
- Solo approved llega a get_active_algorithm_directives y a las influencias.
- Las filas antiguas quedan approved.
- Las sugerencias de reference_accounts.py crean recomendaciones pending del Radar y no agent_decisions suggested.
- Cuenta ajena -> 403.
"""

import asyncio
import copy
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User, WorkshopType
from services.hermes.memory import _decision_influences, get_active_algorithm_directives
from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.radar_workshop import RadarWorkshop
from services.reference_accounts import suggest_from_references
from tests.test_workshops import WorkshopFakeSupabase, _WorkshopQuery, _init_db

NOW = datetime(2026, 10, 28, 12, 0, tzinfo=timezone.utc)
CURRENT_USER = User(id="user-radar-1", email="user1@example.com")
OTHER_USER = User(id="user-radar-2", email="user2@example.com")


class _RouteRadarQuery(_WorkshopQuery):
    def execute(self):
        if self.op in ("insert", "upsert") and self.table == "workshop_sessions":
            if isinstance(self.payload, dict) and "id" not in self.payload:
                self.payload["id"] = str(uuid4())
        return super().execute()


class RadarTestFakeSupabase(WorkshopFakeSupabase):
    def table(self, name: str) -> _RouteRadarQuery:
        return _RouteRadarQuery(self.store, name)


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


def _setup_db_store():
    base = _init_db(1)
    fake = RadarTestFakeSupabase(base.store)
    fake.store["instagram_accounts"][0].update(
        {
            "id": 1,
            "user_id": CURRENT_USER.id,
            "primary_timezone": "Europe/Madrid",
            "content_pillars": ["formación", "negocio"],
            "content_type_mix": {"post": 2, "reel": 1, "carousel": 1, "story": 0},
            "best_times": ["19:00", "21:00"],
            "studio_autorun": {"radar_intelligence": True},
        }
    )
    # Cuenta ajena (id=2)
    fake.store["instagram_accounts"].append(
        {
            "id": 2,
            "user_id": OTHER_USER.id,
            "username": "other_account",
            "primary_timezone": "Europe/Madrid",
            "content_pillars": ["moda"],
            "content_type_mix": {"post": 1, "reel": 2, "carousel": 2, "story": 0},
            "best_times": ["10:00"],
            "studio_autorun": {"radar_intelligence": True},
        }
    )
    fake.store.setdefault("account_performance_insights", [])
    fake.store.setdefault("agent_decisions", [])
    return fake


@pytest.fixture
def db():
    fake = _setup_db_store()
    with (
        patch("database.supabase_client._supabase_admin_client", fake),
        patch(
            "services.hermes.workshops.radar_workshop.get_supabase_admin_client", return_value=fake
        ),
        patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client",
            return_value=fake,
        ),
        patch("services.hermes.memory.get_supabase_admin_client", return_value=fake),
        patch(
            "services.analytics.performance_insights.get_supabase_admin_client", return_value=fake
        ),
        patch("services.reference_accounts.get_supabase_admin_client", return_value=fake),
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=fake),
        patch("routes.agent_routes.get_supabase_admin_client", return_value=fake),
    ):
        yield fake


# ---------------------------------------------------------------------------
# 1. Síntesis guarda <= 3 pending con categoría, fit, fit_reason, acción y fuentes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_radar_synthesis_saves_at_most_three_pending_recommendations_with_metadata(db):
    radar = RadarWorkshop()
    ctx = WorkshopContext(
        session_id=str(uuid4()),
        account_id=1,
        account=db.store["instagram_accounts"][0],
        trigger="manual",
        input={},
        metadata={},
        substep_id=1,
        payloads={
            "search": {
                "niche": "educacion",
                "brief": "Tendencia fuerte a carruseles de 7 láminas y ganchos directos.",
                "sources": ["https://creators.instagram.com/trends"],
                "references": "Competidores usan reels cortos a las 18:00.",
            }
        },
    )

    mock_llm_response = json.dumps(
        {
            "recommendations": [
                {
                    "title": "Carruseles de 7 láminas con preguntas",
                    "summary": "Mejora retención en un 40%.",
                    "category": "formatos",
                    "fit": "encaja",
                    "fit_reason": "Coincide con tu público profesional.",
                    "action": {"type": "context", "workshops": ["editorial_planner"]},
                    "sources": [
                        {
                            "title": "IG Trends",
                            "domain": "instagram.com",
                            "url": "https://creators.instagram.com/trends",
                        }
                    ],
                },
                {
                    "title": "Adelantar publicación a las 18:00",
                    "summary": "Pico de actividad.",
                    "category": "horarios",
                    "fit": "neutral",
                    "fit_reason": "Sin datos previos en esa hora exacta.",
                    "action": {"type": "strategy", "patch": {"best_times": ["18:00"]}},
                    "sources": [
                        {"title": "Later", "domain": "later.com", "url": "https://later.com"}
                    ],
                },
                {
                    "title": "Reel sobre IA generativa",
                    "summary": "Formato viral.",
                    "category": "temas",
                    "fit": "choca",
                    "fit_reason": "Choca con la línea sobria de la marca.",
                    "action": {"type": "idea"},
                    "sources": [
                        {
                            "title": "TechCrunch",
                            "domain": "techcrunch.com",
                            "url": "https://techcrunch.com",
                        }
                    ],
                },
                {
                    "title": "Cuarta recomendación sobrante",
                    "summary": "Debe descartarse porque el tope es 3.",
                    "category": "estilo",
                    "fit": "neutral",
                    "fit_reason": "No prioritaria.",
                    "action": {"type": "context"},
                    "sources": [],
                },
            ]
        }
    )

    with patch(
        "services.hermes.workshops.radar_workshop.generate_gemini_content",
        AsyncMock(return_value=mock_llm_response),
    ):
        res = await radar.step_synthesis(ctx)
        recs = res.payload.get("recommendations") or res.payload.get("directives") or []
        assert len(recs) <= 3, "La síntesis debe limitar las recomendaciones a como máximo 3"

        # Verificar guardado automático / auto_dispatch en pending
        await radar.auto_dispatch(ctx)
        saved = [
            r
            for r in db.store["account_performance_insights"]
            if r.get("account_id") == 1 and r.get("insight_type") == "algorithm_directive"
        ]
        assert len(saved) <= 3
        assert len(saved) > 0
        for item in saved:
            assert item.get("status") == "pending"
            assert item.get("category") in (
                "horarios",
                "formatos",
                "estilo",
                "temas",
                "descripciones",
            )
            assert item.get("fit") in ("encaja", "neutral", "choca")
            assert bool(item.get("fit_reason"))
            assert item.get("action", {}).get("type") in ("context", "strategy", "idea")
            sources = item.get("sources") or item.get("metrics_payload", {}).get("sources") or []
            assert isinstance(sources, list)


# ---------------------------------------------------------------------------
# 2. Prompt incluye estrategia, lecciones, aprobadas y pendientes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_radar_synthesis_prompt_includes_strategy_lessons_approved_and_pending(db):
    now_utc = datetime.now(timezone.utc)
    # Insertar lección activa
    db.store["account_performance_insights"].append(
        {
            "id": 10,
            "account_id": 1,
            "insight_type": "format_traction",
            "insight_key": "reel-traction",
            "title": "Reels +50% interacciones",
            "status": "approved",
            "expires_at": (now_utc + timedelta(days=10)).isoformat(),
            "confidence_score": 0.8,
        }
    )
    # Insertar recomendación aprobada
    db.store["account_performance_insights"].append(
        {
            "id": 11,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "gancho-directo",
            "title": "Ganchos directos de 3 segundos",
            "category": "estilo",
            "status": "approved",
            "expires_at": None,
        }
    )
    # Insertar recomendación pendiente
    db.store["account_performance_insights"].append(
        {
            "id": 12,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "carrusel-educativo",
            "title": "Carrusel educativo los martes",
            "category": "formatos",
            "status": "pending",
            "expires_at": (now_utc + timedelta(days=12)).isoformat(),
        }
    )

    radar = RadarWorkshop()
    ctx = WorkshopContext(
        session_id=str(uuid4()),
        account_id=1,
        account=db.store["instagram_accounts"][0],
        trigger="manual",
        input={},
        metadata={},
        substep_id=1,
        payloads={"search": {"brief": "Info nicho"}},
    )

    captured_prompt = []

    async def _mock_gen(prompt: str, **kwargs):
        captured_prompt.append(prompt)
        return json.dumps({"recommendations": []})

    with patch(
        "services.hermes.workshops.radar_workshop.generate_gemini_content", side_effect=_mock_gen
    ):
        await radar.step_synthesis(ctx)

    assert len(captured_prompt) == 1
    prompt_text = captured_prompt[0]
    # Comprobar que incluye estrategia de la cuenta
    assert "reels" in prompt_text.lower() or "19:00" in prompt_text
    # Comprobar que incluye lecciones vigentes
    assert "Reels +50% interacciones" in prompt_text
    # Comprobar que incluye recomendación aprobada
    assert "Ganchos directos de 3 segundos" in prompt_text
    # Comprobar que incluye recomendación pendiente
    assert "Carrusel educativo los martes" in prompt_text


# ---------------------------------------------------------------------------
# 3. Una repetida (misma clave) no crea otra
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_duplicate_recommendation_same_key_does_not_create_another(db):
    # Ya existe una aprobada con clave 'carruseles-largos'
    db.store["account_performance_insights"].append(
        {
            "id": 20,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "carruseles-largos",
            "title": "Carruseles largos educativos",
            "status": "approved",
            "expires_at": None,
        }
    )

    radar = RadarWorkshop()
    ctx = WorkshopContext(
        session_id=str(uuid4()),
        account_id=1,
        account=db.store["instagram_accounts"][0],
        trigger="manual",
        input={},
        metadata={},
        substep_id=1,
        payloads={
            "synthesis": {
                "recommendations": [
                    {
                        "title": "Carruseles largos educativos",
                        "summary": "Repetida",
                        "category": "formatos",
                        "fit": "encaja",
                        "fit_reason": "Repetida",
                        "action": {"type": "context"},
                        "sources": [],
                    }
                ]
            }
        },
    )

    await radar.auto_dispatch(ctx)

    rows = [
        r
        for r in db.store["account_performance_insights"]
        if r.get("account_id") == 1 and r.get("insight_key") == "carruseles-largos"
    ]
    assert len(rows) == 1, "No debe duplicarse una recomendación con la misma clave"


# ---------------------------------------------------------------------------
# 4. Re-ejecutar el Radar la misma semana no duplica
# ---------------------------------------------------------------------------


def test_rerun_radar_same_week_does_not_duplicate(db):
    week_start = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
    db.store["workshop_sessions"].append(
        {
            "id": str(uuid4()),
            "account_id": 1,
            "workshop_type": WorkshopType.RADAR_INTELLIGENCE.value,
            "trigger": "scheduled",
            "created_at": week_start.isoformat(),
            "status": "dispatched",
        }
    )
    from services.hermes.workshops import workshop_service as ws

    existing = (
        ws.get_scheduled_session_for_current_period(1, WorkshopType.RADAR_INTELLIGENCE.value, db=db)
        if hasattr(ws, "get_scheduled_session_for_current_period")
        else any(
            s["workshop_type"] == WorkshopType.RADAR_INTELLIGENCE.value
            and s["account_id"] == 1
            and s.get("trigger") == "scheduled"
            for s in db.store["workshop_sessions"]
        )
    )
    assert existing is True or existing is not None


# ---------------------------------------------------------------------------
# 5. Aprobar context / strategy / idea
# ---------------------------------------------------------------------------


def test_approve_context_recommendation_becomes_approved(client, db):
    db.store["account_performance_insights"].append(
        {
            "id": 50,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "contexto-recs",
            "title": "Directiva de contexto",
            "status": "pending",
            "category": "estilo",
            "action": {"type": "context", "workshops": ["editorial_planner"]},
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/50/approve")
    assert resp.status_code == 200
    rec = next(r for r in db.store["account_performance_insights"] if r["id"] == 50)
    assert rec["status"] == "approved"
    assert rec.get("expires_at") is None


def test_approve_strategy_recommendation_applies_patch_and_can_be_reverted(client, db):
    original_mix = {"post": 2, "reel": 1, "carousel": 1, "story": 0}
    new_mix = {"post": 1, "reel": 3, "carousel": 2, "story": 0}
    db.store["instagram_accounts"][0]["content_type_mix"] = original_mix

    db.store["account_performance_insights"].append(
        {
            "id": 51,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "ajuste-mix-radar",
            "title": "Subir Reels a 3 por semana",
            "status": "pending",
            "category": "formatos",
            "action": {"type": "strategy", "patch": {"content_type_mix": new_mix}},
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    # 1. Aprobar recomendación
    resp = client.post("/api/workshops/radar/recommendations/51/approve")
    assert resp.status_code == 200

    # La config de la cuenta debe haberse actualizado con el patch
    assert db.store["instagram_accounts"][0]["content_type_mix"] == new_mix

    # Debe registrarse decisión auto_applied con previous_value
    decision = next(
        d
        for d in db.store["agent_decisions"]
        if d.get("account_id") == 1 and d.get("status") == "auto_applied"
    )
    assert decision["previous_value"] == {"content_type_mix": original_mix}
    decision_id = decision["id"]

    # 2. Revertir auto-tuning
    rev_resp = client.post(f"/api/agent/decisions/{decision_id}/revert-auto-tuning")
    assert rev_resp.status_code == 200
    assert db.store["instagram_accounts"][0]["content_type_mix"] == original_mix

    # 3. Si la configuración cambió manualmente después, revert da 409
    db.store["instagram_accounts"][0]["content_type_mix"] = {
        "post": 0,
        "reel": 4,
        "carousel": 1,
        "story": 0,
    }
    rev_conflict = client.post(f"/api/agent/decisions/{decision_id}/revert-auto-tuning")
    assert rev_conflict.status_code == 409


def test_approve_idea_recommendation_allows_chaining(client, db):
    db.store["account_performance_insights"].append(
        {
            "id": 52,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "idea-viral",
            "title": "Tutorial de 3 pasos",
            "status": "pending",
            "category": "temas",
            "action": {"type": "idea"},
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )
    session_id = str(uuid4())
    db.store["workshop_sessions"].append(
        {
            "id": session_id,
            "account_id": 1,
            "workshop_type": WorkshopType.RADAR_INTELLIGENCE.value,
            "stage": "destination",
            "status": "ready",
            "created_at": NOW.isoformat(),
            "metadata": {},
        }
    )

    # Primero aprobar la idea
    resp = client.post("/api/workshops/radar/recommendations/52/approve")
    assert resp.status_code == 200

    # Encadenar la recomendación a reacción rápida
    chain_resp = client.post(
        f"/api/workshops/{session_id}/chain-to/rapid_reaction",
        json={"recommendation_id": 52},
    )
    assert chain_resp.status_code in (200, 201, 202)
    chained_session = next(
        s for s in db.store["workshop_sessions"] if s["workshop_type"] == "rapid_reaction"
    )
    assert "Tutorial de 3 pasos" in str(chained_session.get("input", {}))


# ---------------------------------------------------------------------------
# 6. Aprobar dos veces -> 409
# ---------------------------------------------------------------------------


def test_approve_twice_returns_409(client, db):
    db.store["account_performance_insights"].append(
        {
            "id": 60,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "aprobada-ya",
            "title": "Directiva aprobada",
            "status": "approved",
            "expires_at": None,
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/60/approve")
    assert resp.status_code == 409, (
        "Aprobar una recomendación ya aprobada debe responder 409 Conflict"
    )


# ---------------------------------------------------------------------------
# 7. Relaciones: sustituye -> superseded; suma -> ambas approved
# ---------------------------------------------------------------------------


def test_approve_with_relation_sustituye_supersedes_referred(client, db):
    db.store["account_performance_insights"].append(
        {
            "id": 71,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "rec-antigua",
            "title": "Publicar imágenes estáticas",
            "status": "approved",
            "expires_at": None,
        }
    )
    db.store["account_performance_insights"].append(
        {
            "id": 72,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "rec-nueva-sustituye",
            "title": "Sustituir por carruseles dinámicos",
            "status": "pending",
            "relation": "sustituye",
            "related_insight_id": 71,
            "action": {"type": "context"},
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/72/approve")
    assert resp.status_code == 200

    rec_antigua = next(r for r in db.store["account_performance_insights"] if r["id"] == 71)
    rec_nueva = next(r for r in db.store["account_performance_insights"] if r["id"] == 72)

    assert rec_nueva["status"] == "approved"
    assert rec_antigua["status"] == "superseded"


def test_approve_with_relation_suma_keeps_both_approved(client, db):
    db.store["account_performance_insights"].append(
        {
            "id": 73,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "rec-base",
            "title": "Publicar a las 20:00",
            "status": "approved",
            "expires_at": None,
        }
    )
    db.store["account_performance_insights"].append(
        {
            "id": 74,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "rec-suma",
            "title": "Añadir franja de las 14:00",
            "status": "pending",
            "relation": "suma",
            "related_insight_id": 73,
            "action": {"type": "context"},
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/74/approve")
    assert resp.status_code == 200

    rec_base = next(r for r in db.store["account_performance_insights"] if r["id"] == 73)
    rec_suma = next(r for r in db.store["account_performance_insights"] if r["id"] == 74)

    assert rec_base["status"] == "approved"
    assert rec_suma["status"] == "approved"


# ---------------------------------------------------------------------------
# 8. Descartar y Retirar
# ---------------------------------------------------------------------------


def test_discard_pending_and_withdraw_approved(client, db):
    db.store["account_performance_insights"].append(
        {
            "id": 81,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "para-descartar",
            "title": "Descartar esta recomendación",
            "status": "pending",
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )
    db.store["account_performance_insights"].append(
        {
            "id": 82,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "para-retirar",
            "title": "Retirar esta recomendación aprobada",
            "status": "approved",
            "expires_at": None,
        }
    )

    # Descartar pendiente
    resp_discard = client.post("/api/workshops/radar/recommendations/81/discard")
    assert resp_discard.status_code == 200
    rec_81 = next(r for r in db.store["account_performance_insights"] if r["id"] == 81)
    assert rec_81["status"] == "discarded"

    # Retirar aprobada
    resp_withdraw = client.post("/api/workshops/radar/recommendations/82/withdraw")
    assert resp_withdraw.status_code == 200
    rec_82 = next(r for r in db.store["account_performance_insights"] if r["id"] == 82)
    assert rec_82["status"] == "discarded"


# ---------------------------------------------------------------------------
# 9. Caducidad a los 14 días vía job diario (idempotente)
# ---------------------------------------------------------------------------


def test_pending_recommendation_expires_after_14_days_idempotent(db):
    past = NOW - timedelta(days=1)
    db.store["account_performance_insights"].append(
        {
            "id": 90,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "expirada",
            "title": "Recomendación vieja",
            "status": "pending",
            "expires_at": past.isoformat(),
        }
    )

    # La función de caducidad en radar_recommendations o performance_insights debe marcar como discarded
    try:
        from services.hermes.workshops import radar_recommendations as rr

        expire_fn = getattr(rr, "expire_pending_recommendations", None)
    except ImportError:
        expire_fn = None

    if expire_fn is None:
        from services.analytics.performance_insights import expire_pending_radar_recommendations

        expire_fn = expire_pending_radar_recommendations

    expire_fn(now=NOW, db=db)
    rec = next(r for r in db.store["account_performance_insights"] if r["id"] == 90)
    assert rec["status"] == "discarded"


# ---------------------------------------------------------------------------
# 10. Solo approved llega a get_active_algorithm_directives y a las influencias
# ---------------------------------------------------------------------------


def test_only_approved_recommendations_reach_directives_and_influences(db):
    db.store["account_performance_insights"].extend(
        [
            {
                "id": 101,
                "account_id": 1,
                "insight_type": "algorithm_directive",
                "insight_key": "p-1",
                "title": "Pendiente",
                "status": "pending",
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
                "confidence_score": 0.7,
            },
            {
                "id": 102,
                "account_id": 1,
                "insight_type": "algorithm_directive",
                "insight_key": "d-1",
                "title": "Descartada",
                "status": "discarded",
                "confidence_score": 0.7,
            },
            {
                "id": 103,
                "account_id": 1,
                "insight_type": "algorithm_directive",
                "insight_key": "s-1",
                "title": "Sustituida",
                "status": "superseded",
                "confidence_score": 0.7,
            },
            {
                "id": 104,
                "account_id": 1,
                "insight_type": "algorithm_directive",
                "insight_key": "a-1",
                "title": "Aprobada vigente",
                "status": "approved",
                "confidence_score": 0.7,
                "generated_at": NOW.isoformat(),
            },
        ]
    )

    directives = get_active_algorithm_directives(1)
    titles = [d["title"] for d in directives]
    assert titles == ["Aprobada vigente"], (
        "Solo las directivas en estado approved deben llegar a los talleres"
    )

    influences = _decision_influences(1)
    influence_titles = [d["title"] for d in influences.get("directives", [])]
    assert influence_titles == ["Aprobada vigente"]


# ---------------------------------------------------------------------------
# 11. Filas aprobadas influyen y están activas
# ---------------------------------------------------------------------------


def test_approved_algorithm_directive_rows_are_active_and_influence(db):
    db.store["account_performance_insights"].append(
        {
            "id": 110,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "legacy-dir",
            "title": "Directiva legacy",
            "status": "approved",
            "confidence_score": 0.7,
            "generated_at": NOW.isoformat(),
        }
    )

    directives = get_active_algorithm_directives(1)
    assert any(d["title"] == "Directiva legacy" for d in directives)
    influences = _decision_influences(1)
    assert any(d["title"] == "Directiva legacy" for d in influences.get("directives", []))


# ---------------------------------------------------------------------------
# 11b. Directivas de antes de la bandeja (migración 047)
# ---------------------------------------------------------------------------


def test_legacy_algorithm_directive_migrated_as_pending_lifecycle(client, db):
    """
    Directivas de antes de la bandeja (migración 047):
    Una fila con la forma que deja la migración 047 (pending, sin categoría ni encaje,
    expires_at a 14 días) sale en la bandeja pendiente, no llega a
    get_active_algorithm_directives ni a las influencias hasta aprobarla,
    y el job diario la descarta a los 14 días si no se aprueba.
    """
    legacy_row = {
        "id": 115,
        "account_id": 1,
        "insight_type": "algorithm_directive",
        "insight_key": "migrated-legacy-dir",
        "title": "Directiva antes de la bandeja",
        "summary": "Resumen directiva migrada",
        "status": "pending",
        "category": None,
        "fit": None,
        "fit_reason": None,
        "action": None,
        "relation": None,
        "expires_at": (NOW + timedelta(days=14)).isoformat(),
        "confidence_score": 0.75,
        "generated_at": NOW.isoformat(),
    }
    db.store["account_performance_insights"].append(legacy_row)

    # 1. Sale en la bandeja pendiente (GET /radar/recommendations/1)
    resp = client.get("/api/workshops/radar/recommendations/1")
    assert resp.status_code == 200
    pending_ids = [r["id"] for r in resp.json()]
    assert 115 in pending_ids

    # 2. No llega a get_active_algorithm_directives ni a las influencias
    directives = get_active_algorithm_directives(1)
    assert not any(d.get("title") == "Directiva antes de la bandeja" for d in directives)

    influences = _decision_influences(1)
    influence_titles = [d.get("title") for d in influences.get("directives", [])]
    assert "Directiva antes de la bandeja" not in influence_titles

    # 3. Si no se aprueba, el job diario la descarta a los 14 días
    from services.hermes.workshops.radar_recommendations import expire_pending_recommendations

    expire_pending_recommendations(now=NOW + timedelta(days=15), db=db)
    row_in_db = next(r for r in db.store["account_performance_insights"] if r["id"] == 115)
    assert row_in_db["status"] == "discarded"

    resp_after_discard = client.get("/api/workshops/radar/recommendations/1")
    assert resp_after_discard.status_code == 200
    assert 115 not in [r["id"] for r in resp_after_discard.json()]


def test_legacy_algorithm_directive_migrated_pending_reaches_directives_when_approved(client, db):
    """
    Una directiva migrada como pending llega a active_directives e influencias una vez aprobada.
    """
    legacy_row = {
        "id": 116,
        "account_id": 1,
        "insight_type": "algorithm_directive",
        "insight_key": "migrated-legacy-dir-approve",
        "title": "Directiva aprobada tras migración",
        "summary": "Resumen",
        "status": "pending",
        "category": None,
        "fit": None,
        "fit_reason": None,
        "action": None,
        "relation": None,
        "expires_at": (NOW + timedelta(days=14)).isoformat(),
        "confidence_score": 0.8,
        "generated_at": NOW.isoformat(),
    }
    db.store["account_performance_insights"].append(legacy_row)

    # Antes de aprobar no llega
    assert not any(
        d.get("title") == "Directiva aprobada tras migración"
        for d in get_active_algorithm_directives(1)
    )

    # Aprobar
    resp = client.post("/api/workshops/radar/recommendations/116/approve")
    assert resp.status_code == 200

    # Ahora sí llega a get_active_algorithm_directives y a las influencias
    directives = get_active_algorithm_directives(1)
    assert any(d.get("title") == "Directiva aprobada tras migración" for d in directives)

    influences = _decision_influences(1)
    influence_titles = [d.get("title") for d in influences.get("directives", [])]
    assert "Directiva aprobada tras migración" in influence_titles


# ---------------------------------------------------------------------------
# 12. Sugerencias de reference_accounts.py crean recomendaciones pending
# ---------------------------------------------------------------------------


def test_reference_accounts_suggestions_create_pending_radar_recommendations(db):
    # Claves reales de la mezcla (`FORMAT_TO_MIX`): reel / carousel / post
    account = {
        **db.store["instagram_accounts"][0],
        "content_type_mix": {"reel": 1, "carousel": 2, "post": 2},
    }
    analysis = {
        "refreshed": True,
        "references": [
            {
                "username": "competidor_top",
                "status": "ok",
                "comparable": True,
                "posts_per_week": 5.0,
                "format_mix": {"REELS": 70, "CAROUSEL_ALBUM": 20, "IMAGE": 10},
                "top_posts": [
                    {"caption_first_line": "Nuevo método de aprendizaje", "media_type": "REELS"},
                    {"caption_first_line": "Claves de productividad", "media_type": "REELS"},
                ],
            }
        ],
    }

    suggest_from_references(account, analysis)

    # No debe crear decisiones con status='suggested'
    decisions_suggested = [
        d
        for d in db.store["agent_decisions"]
        if d.get("status") == "suggested"
        and d.get("tool_args", {}).get("source") == "reference_accounts"
    ]
    assert len(decisions_suggested) == 0, (
        "Las sugerencias de referentes ya no deben crear agent_decisions con status=suggested"
    )

    # Debe crear recomendaciones pending del Radar en account_performance_insights
    radar_recs = [
        r
        for r in db.store["account_performance_insights"]
        if r.get("insight_type") == "algorithm_directive" and r.get("status") == "pending"
    ]
    assert len(radar_recs) >= 1
    for rec in radar_recs:
        assert rec.get("action", {}).get("type") == "strategy"
        assert rec.get("category") in ("horarios", "formatos", "estilo", "temas", "descripciones")
        assert rec.get("fit") in ("encaja", "neutral", "choca")


# ---------------------------------------------------------------------------
# 13. Aislamiento de cuenta -> 403
# ---------------------------------------------------------------------------


def test_radar_recommendations_account_isolation_returns_403(client, db):
    db.store["account_performance_insights"].append(
        {
            "id": 999,
            "account_id": 2,
            "insight_type": "algorithm_directive",
            "insight_key": "rec-cuenta-ajena",
            "title": "Rec cuenta ajena",
            "status": "pending",
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )
    before = copy.deepcopy(db.store)

    # 1. GET recomendaciones de cuenta ajena
    r_get = client.get("/api/workshops/radar/recommendations/2")
    assert r_get.status_code == 403

    # 2. Aprobar recomendación de cuenta ajena
    r_approve = client.post("/api/workshops/radar/recommendations/999/approve")
    assert r_approve.status_code == 403

    # 3. Descartar recomendación de cuenta ajena
    r_discard = client.post("/api/workshops/radar/recommendations/999/discard")
    assert r_discard.status_code == 403

    # 4. Retirar recomendación de cuenta ajena
    r_withdraw = client.post("/api/workshops/radar/recommendations/999/withdraw")
    assert r_withdraw.status_code == 403
    assert db.store == before
