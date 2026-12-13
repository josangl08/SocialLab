"""
Tests desde spec (performance-learning: "Descartar una lección", "Activado con evidencia parcial")
con adversarial-tests (AD-12, Bloque G, tarea 1.1):
1. Descartar una lección la deja status = 'discarded' y guarda metrics_payload.dismissed_delta_sign.
2. Lecciones descartadas quedan fuera de list_active_insights, de los prompts (get_active_performance_insights)
   y de las influencias (_decision_influences), así como del endpoint GET /performance-insights.
3. El recálculo diario (re-ejecutado varias veces) no la revive aunque se siga cumpliendo (mantiene discarded).
4. Sí vuelve si su Δ cambia de signo (de "+40 %" a "−35 %"), volviendo a status = 'approved'.
5. Descartar dos veces es idempotente.
6. POST /performance-insights/{id}/dismiss sobre una algorithm_directive devuelve 409 (se retira desde el Radar).
7. POST /performance-insights/{id}/dismiss sobre cuenta ajena devuelve 403.
8. Auto-tuning de mezcla con evidencia parcial (lección >= 0.8 solo para un formato) solo cambia ese formato
   y deja el resto como estaba (nunca pone a 0 un formato sin lección que lo respalde).
9. Con varias lecciones de soporte cambia solo los formatos respaldados.
10. previous_value almacena la mezcla exacta previa y "Revertir" restaura la mezcla exacta sin conflicto 409.
11. Si tras filtrar formatos no queda ningún cambio respaldado, se registra como sugerencia y no auto-aplica.
"""

import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from services.analytics.performance_insights import (
    list_active_insights,
    refresh_performance_insights,
)
from services.hermes.memory import (
    _decision_influences,
    get_active_performance_insights,
)
from services.hermes.orchestrator import _maybe_record_schedule_mix_suggestions
from tests.fake_supabase import FakeSupabase

NOW = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
CURRENT_USER = User(id="user-owner-1", email="owner@example.com")
OTHER_USER = User(id="user-other-2", email="other@example.com")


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


def _post(post_id: int, fmt="IMAGE", likes=100, days_ago=10, hour=18, account_id=7, **extra):
    published = (NOW - timedelta(days=days_ago)).replace(
        hour=hour, minute=0, second=0, microsecond=0
    )
    return {
        "id": post_id,
        "instagram_account_id": account_id,
        "status": "published",
        "post_type": fmt,
        "content_format": None,
        "publication_date": published.isoformat(),
        "instagram_post_id": f"ig_{post_id}",
        "is_collaboration": False,
        "post_performance": {
            "likes": likes,
            "comments": 0,
            "shares": 0,
            "saves": 0,
            "total_interactions": likes,
        },
        **extra,
    }


def _base_db(insights=None, accounts=None, posts=None, decisions=None):
    accs = accounts or [
        {
            "id": 7,
            "user_id": "user-owner-1",
            "primary_timezone": "UTC",
            "detected_timezone": None,
            "best_times": [],
            "content_type_mix": {"post": 2, "reel": 3, "carousel": 1},
            "auto_tuning_enabled": True,
        },
        {
            "id": 8,
            "user_id": "user-other-2",
            "primary_timezone": "UTC",
            "detected_timezone": None,
            "best_times": [],
            "content_type_mix": {"post": 2, "reel": 2},
            "auto_tuning_enabled": True,
        },
    ]
    return FakeSupabase(
        {
            "instagram_accounts": accs,
            "posts": posts or [],
            "account_performance_insights": list(insights or []),
            "agent_decisions": list(decisions or []),
        }
    )


def test_dismiss_lesson_sets_discarded_and_stores_delta_sign(client):
    db = _base_db(
        insights=[
            {
                "id": 10,
                "account_id": 7,
                "insight_type": "format_traction",
                "insight_key": "reel",
                "title": "Los reels rinden +40 % frente a tu mediana",
                "summary": "Tus reels logran mayor interacción",
                "status": "approved",
                "metrics_payload": {
                    "delta_pct": 40.0,
                    "group_median": 140,
                    "account_median": 100,
                    "group_posts": 3,
                    "sample_size": 10,
                },
                "confidence_score": 0.8,
                "expires_at": (NOW + timedelta(days=14)).isoformat(),
            }
        ]
    )
    with (
        patch("routes.agent_routes.admin_supabase", db),
        patch("services.analytics.performance_insights.get_supabase_admin_client", return_value=db),
    ):
        res = client.post("/api/agent/performance-insights/10/dismiss")

    assert res.status_code == 200
    assert res.json() == {"dismissed": True}
    row = db.store["account_performance_insights"][0]
    assert row["status"] == "discarded"
    assert row["metrics_payload"].get("dismissed_delta_sign") == "+"


def test_dismissed_lesson_excluded_from_active_insights_prompts_and_influences(client):
    db = _base_db(
        insights=[
            {
                "id": 10,
                "account_id": 7,
                "insight_type": "format_traction",
                "insight_key": "reel",
                "title": "Los reels rinden +40 %",
                "summary": "Tus reels rinden +40 % frente a tu mediana",
                "status": "discarded",
                "confidence_score": 0.9,
                "metrics_payload": {"delta_pct": 40.0, "dismissed_delta_sign": "+"},
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
            },
            {
                "id": 20,
                "account_id": 7,
                "insight_type": "schedule_peak",
                "insight_key": "18:00",
                "title": "Publicar a las 18:00 rinde +50 %",
                "summary": "Lo publicado a las 18:00 rinde +50 %",
                "status": "approved",
                "confidence_score": 0.8,
                "metrics_payload": {"delta_pct": 50.0},
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
            },
        ]
    )
    with (
        patch("routes.agent_routes.admin_supabase", db),
        patch("services.analytics.performance_insights.get_supabase_admin_client", return_value=db),
        patch("services.hermes.memory.get_supabase_admin_client", return_value=db),
    ):
        active = list_active_insights(7, now=NOW)
        prompts_insights = get_active_performance_insights(7)
        influences = _decision_influences(7)
        res = client.get("/api/agent/performance-insights?account_id=7")

    assert [r["id"] for r in active] == [20]
    assert [r["id"] for r in prompts_insights] == [20]
    lesson_ids_in_influences = [r["id"] for r in influences.get("lessons", [])]
    assert lesson_ids_in_influences == [20]
    assert [r["id"] for r in res.json()] == [20]


def test_daily_refresh_does_not_revive_discarded_lesson_across_multiple_runs():
    posts = [_post(i, "IMAGE", likes=100, days_ago=5 + i) for i in range(1, 5)] + [
        _post(5, "VIDEO", likes=140, days_ago=9),
        _post(6, "VIDEO", likes=140, days_ago=10),
        _post(7, "VIDEO", likes=140, days_ago=11),
    ]
    db = _base_db(
        posts=posts,
        insights=[
            {
                "id": 10,
                "account_id": 7,
                "insight_type": "format_traction",
                "insight_key": "reel",
                "title": "Los reels rinden +40 % frente a tu mediana",
                "summary": "Tus reels rinden +40 %",
                "status": "discarded",
                "metrics_payload": {"delta_pct": 40.0, "dismissed_delta_sign": "+"},
                "confidence_score": 0.8,
                "expires_at": (NOW + timedelta(days=14)).isoformat(),
            }
        ],
    )
    with patch(
        "services.analytics.performance_insights.get_supabase_admin_client", return_value=db
    ):
        refresh_performance_insights(7, now=NOW)
        row = db.store["account_performance_insights"][0]
        assert row["status"] == "discarded"

        # Re-ejecutar varias veces no la revive aunque se siga cumpliendo
        refresh_performance_insights(7, now=NOW + timedelta(hours=6))
        refresh_performance_insights(7, now=NOW + timedelta(days=1))
        row = db.store["account_performance_insights"][0]
        assert row["status"] == "discarded"
        assert list_active_insights(7, now=NOW + timedelta(days=1)) == []


def test_daily_refresh_revives_discarded_lesson_if_delta_changes_sign():
    # El estado inicial: lección descartada cuando los reels rendían +40%
    # Con los nuevos posts, los reels rinden 65 frente a la mediana 100 (-35%)
    posts = [_post(i, "IMAGE", likes=100, days_ago=5 + i) for i in range(1, 5)] + [
        _post(5, "VIDEO", likes=65, days_ago=9),
        _post(6, "VIDEO", likes=65, days_ago=10),
        _post(7, "VIDEO", likes=65, days_ago=11),
    ]
    db = _base_db(
        posts=posts,
        insights=[
            {
                "id": 10,
                "account_id": 7,
                "insight_type": "format_traction",
                "insight_key": "reel",
                "title": "Los reels rinden +40 % frente a tu mediana",
                "summary": "Tus reels rinden +40 %",
                "status": "discarded",
                "metrics_payload": {"delta_pct": 40.0, "dismissed_delta_sign": "+"},
                "confidence_score": 0.8,
                "expires_at": (NOW + timedelta(days=14)).isoformat(),
            }
        ],
    )
    with patch(
        "services.analytics.performance_insights.get_supabase_admin_client", return_value=db
    ):
        refresh_performance_insights(7, now=NOW)

    row = [r for r in db.store["account_performance_insights"] if r["insight_key"] == "reel"][0]
    assert row["status"] == "approved"
    assert row["metrics_payload"]["delta_pct"] == -35.0
    with patch(
        "services.analytics.performance_insights.get_supabase_admin_client", return_value=db
    ):
        active = list_active_insights(7, now=NOW)
    assert any(r["insight_key"] == "reel" and r["status"] == "approved" for r in active)


def test_dismiss_lesson_is_idempotent(client):
    db = _base_db(
        insights=[
            {
                "id": 10,
                "account_id": 7,
                "insight_type": "format_traction",
                "insight_key": "reel",
                "title": "Los reels rinden +40 %",
                "summary": "Tus reels rinden +40 %",
                "status": "discarded",
                "metrics_payload": {"delta_pct": 40.0, "dismissed_delta_sign": "+"},
                "expires_at": NOW.isoformat(),
            }
        ]
    )
    with patch("routes.agent_routes.admin_supabase", db):
        res1 = client.post("/api/agent/performance-insights/10/dismiss")
        res2 = client.post("/api/agent/performance-insights/10/dismiss")

    assert res1.status_code == 200
    assert res2.status_code == 200
    assert res2.json() == {"dismissed": True}
    assert db.store["account_performance_insights"][0]["status"] == "discarded"


def test_dismiss_algorithm_directive_returns_409(client):
    db = _base_db(
        insights=[
            {
                "id": 30,
                "account_id": 7,
                "insight_type": "algorithm_directive",
                "insight_key": "directive_hook_fast",
                "title": "Enganches en los primeros 3 segundos",
                "summary": "Directiva del Radar",
                "status": "approved",
                "expires_at": None,
            }
        ]
    )
    with patch("routes.agent_routes.admin_supabase", db):
        res = client.post("/api/agent/performance-insights/30/dismiss")

    assert res.status_code == 409
    assert "radar" in res.json()["detail"].lower()
    # La directiva permanece intacta en base de datos
    assert db.store["account_performance_insights"][0]["status"] == "approved"


def test_dismiss_other_user_account_returns_403(client):
    db = _base_db(
        insights=[
            {
                "id": 40,
                "account_id": 8,  # Pertenece a user-other-2
                "insight_type": "format_traction",
                "insight_key": "reel",
                "title": "Los reels rinden +40 %",
                "summary": "Tus reels rinden +40 %",
                "status": "approved",
                "metrics_payload": {"delta_pct": 40.0},
            }
        ]
    )
    before = copy.deepcopy(db.store)
    with patch("routes.agent_routes.admin_supabase", db):
        res = client.post("/api/agent/performance-insights/40/dismiss")

    assert res.status_code == 403
    assert db.store == before


def test_auto_tuning_mix_partial_evidence_only_changes_supported_format():
    # Configuración del usuario: post: 2, reel: 3, carousel: 1
    # Solo reel tiene lección de soporte (confianza 0.85 >= 0.8, delta +50%)
    # El modelo sugiere reel: 5, post: 0, carousel: 0
    # Auto-tuning DEBE actualizar solo reel a 5 y conservar post: 2 y carousel: 1
    db = _base_db(
        accounts=[
            {
                "id": 7,
                "user_id": "user-owner-1",
                "best_times": [],
                "content_type_mix": {"post": 2, "reel": 3, "carousel": 1},
                "auto_tuning_enabled": True,
            }
        ],
        insights=[
            {
                "id": 50,
                "account_id": 7,
                "insight_type": "format_traction",
                "insight_key": "reel",
                "title": "Los reels rinden +50 %",
                "summary": "Los reels rinden +50 %",
                "confidence_score": 0.85,
                "metrics_payload": {"delta_pct": 50.0},
                "status": "approved",
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
            }
        ],
    )
    mock_model = MagicMock()
    mock_model.generate_content.return_value = SimpleNamespace(
        text="SUGGEST_MIX: los reels logran mucho mejor rendimiento esta semana"
    )

    with (
        patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db),
        patch("services.hermes.memory.get_supabase_admin_client", return_value=db),
        patch("services.analytics.performance_insights.get_supabase_admin_client", return_value=db),
        patch("services.telegram_review.notify_review_sync"),
    ):
        _maybe_record_schedule_mix_suggestions(
            account_id=7,
            session_id=uuid4(),
            campaign_id=None,
            model=mock_model,
            created_post_types=["reel", "reel", "reel", "reel", "reel"],
        )

    account = db.store["instagram_accounts"][0]
    # post y carousel deben conservar su valor configurado, nunca ponerse a 0 sin lección de soporte
    assert account["content_type_mix"] == {"post": 2, "reel": 5, "carousel": 1}

    decisions = db.store["agent_decisions"]
    assert len(decisions) == 1
    dec = decisions[0]
    assert dec["status"] == "auto_applied"
    assert dec["previous_value"] == {"content_type_mix": {"post": 2, "reel": 3, "carousel": 1}}


def test_auto_tuning_mix_multiple_supported_formats_only_changes_supported():
    # Configuración del usuario: post: 3, reel: 2, carousel: 2
    # Lecciones:
    #   reel: confianza 0.9, delta +40% (apoya reel 2 -> 4)
    #   post: confianza 0.85, delta -35% (apoya post 3 -> 1)
    # Carousel: SIN lección de soporte (debe conservar su valor configurado 2)
    db = _base_db(
        accounts=[
            {
                "id": 7,
                "user_id": "user-owner-1",
                "best_times": [],
                "content_type_mix": {"post": 3, "reel": 2, "carousel": 2},
                "auto_tuning_enabled": True,
            }
        ],
        insights=[
            {
                "id": 51,
                "account_id": 7,
                "insight_type": "format_traction",
                "insight_key": "reel",
                "title": "Los reels rinden +40 %",
                "summary": "Los reels rinden +40 %",
                "confidence_score": 0.9,
                "metrics_payload": {"delta_pct": 40.0},
                "status": "approved",
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
            },
            {
                "id": 52,
                "account_id": 7,
                "insight_type": "format_traction",
                "insight_key": "post",
                "title": "Los posts rinden -35 %",
                "summary": "Los posts rinden -35 %",
                "confidence_score": 0.85,
                "metrics_payload": {"delta_pct": -35.0},
                "status": "approved",
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
            },
        ],
    )
    mock_model = MagicMock()
    mock_model.generate_content.return_value = SimpleNamespace(
        text="SUGGEST_MIX: ajustar mezcla reduciendo posts y aumentando reels"
    )

    with (
        patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db),
        patch("services.hermes.memory.get_supabase_admin_client", return_value=db),
        patch("services.analytics.performance_insights.get_supabase_admin_client", return_value=db),
        patch("services.telegram_review.notify_review_sync"),
    ):
        _maybe_record_schedule_mix_suggestions(
            account_id=7,
            session_id=uuid4(),
            campaign_id=None,
            model=mock_model,
            created_post_types=["reel", "reel", "reel", "reel", "post"],
        )

    account = db.store["instagram_accounts"][0]
    assert account["content_type_mix"] == {"post": 1, "reel": 4, "carousel": 2}
    dec = db.store["agent_decisions"][0]
    assert dec["status"] == "auto_applied"
    assert dec["previous_value"] == {"content_type_mix": {"post": 3, "reel": 2, "carousel": 2}}


def test_auto_tuning_mix_revert_restores_exact_previous_mix(client):
    configured_mix = {"post": 2, "reel": 3, "carousel": 1}
    applied_mix = {"post": 2, "reel": 5, "carousel": 1}
    db = _base_db(
        accounts=[
            {
                "id": 7,
                "user_id": "user-owner-1",
                "content_type_mix": dict(applied_mix),
                "auto_tuning_enabled": True,
            }
        ],
        decisions=[
            {
                "id": 99,
                "account_id": 7,
                "decision_type": "suggest_mix_change",
                "status": "auto_applied",
                "previous_value": {"content_type_mix": configured_mix},
                "tool_args": {
                    "configured_mix": configured_mix,
                    "suggested_content_type_mix": applied_mix,
                },
            }
        ],
    )
    with (
        patch("routes.agent_routes.admin_supabase", db),
        patch("routes.agent_routes.get_supabase_admin_client", return_value=db),
    ):
        res = client.post("/api/agent/decisions/99/revert-auto-tuning")

    assert res.status_code == 200
    assert res.json()["reverted"] is True
    assert res.json()["restored_value"] == configured_mix
    assert db.store["instagram_accounts"][0]["content_type_mix"] == configured_mix
    assert db.store["agent_decisions"][0]["status"] == "overridden"


def test_auto_tuning_mix_no_change_after_filtering_leaves_suggestion():
    db = _base_db(
        accounts=[
            {
                "id": 7,
                "user_id": "user-owner-1",
                "best_times": [],
                "content_type_mix": {"post": 2, "reel": 3},
                "auto_tuning_enabled": True,
            }
        ],
        insights=[],
    )
    mock_model = MagicMock()
    mock_model.generate_content.return_value = SimpleNamespace(
        text="SUGGEST_MIX: sugiero cambiar a solo reels"
    )

    with (
        patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db),
        patch("services.hermes.memory.get_supabase_admin_client", return_value=db),
        patch("services.analytics.performance_insights.get_supabase_admin_client", return_value=db),
        patch("services.telegram_review.notify_review_sync"),
    ):
        _maybe_record_schedule_mix_suggestions(
            account_id=7,
            session_id=uuid4(),
            campaign_id=None,
            model=mock_model,
            created_post_types=["reel", "reel", "reel"],
        )

    assert db.store["instagram_accounts"][0]["content_type_mix"] == {"post": 2, "reel": 3}
    decisions = db.store["agent_decisions"]
    assert len(decisions) == 1
    assert decisions[0]["status"] == "suggested"
