"""Tests adversariales desde specs/publicaciones-pasadas/spec.md, AD-10 y AD-16.

Cubren:
- AD-10: El Editorial no planifica huecos en el pasado (tras _parse_plan y al regenerar un slot):
  - Mueve un hueco pasado al siguiente día libre futuro de la misma semana (a la misma hora)
  - Respeta fixed_days si la cuenta tiene scheduling_mode='fixed'
  - Descarta el hueco (liberando su foto) si no hay día futuro libre en la semana
  - Falla con error claro si no queda ningún hueco
  - Guarda el aviso informativo en metadata (`schedule_conflict_warning`) y lo muestra la tarjeta de Telegram
- AD-16: Rechazo de fechas pasadas al editar:
  - `supabase_update_post_schedule` devuelve error y no actualiza la fecha si la nueva fecha es pasada
  - `PUT /api/posts/{id}` responde 422 si `scheduled_at` cambia a una fecha pasada
  - `PUT /api/posts/{id}` permite editar el texto de un post vencido si `scheduled_at` no cambia
"""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from mcp.supabase_server import supabase_update_post_schedule
from models.schemas import User, WorkshopType
from services.hermes.workshops.base_workshop import WorkshopContext, WorkshopStepError
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from services.telegram_service import TelegramService
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase

client = TestClient(app)


def _mock_response(text: str = "", function_call=None):
    resp = MagicMock()
    part = MagicMock()
    part.function_call = function_call
    part.text = text
    cand = MagicMock()
    cand.content.parts = [part]
    resp.candidates = [cand]
    resp.text = text
    return resp


def _fn_call(name: str, args: dict):
    fc = MagicMock()
    fc.name = name
    fc.args = args
    return fc


def _editorial_ctx(account_extra=None, payloads=None, slot_index=None) -> WorkshopContext:
    account = {
        "id": 7,
        "user_id": USER_ID,
        "primary_timezone": "UTC",
        "default_language": "es",
        "scheduling_mode": "flexible",
        "preferred_days": [],
        **(account_extra or {}),
    }
    return WorkshopContext(
        session_id="ws-plan-1",
        account_id=7,
        account=account,
        trigger="manual",
        input={},
        metadata={},
        payloads=payloads or {},
        substep_id=5,
        slot_index=slot_index,
    )


def _fake_bridge(week_start: str, files: list):
    results = {
        "supabase_get_next_planning_week": week_start,
        "supabase_get_campaign": {
            "has_campaign": False,
            "campaign_id": None,
            "context_text": "",
            "milestones_in_range": [],
        },
        "drive_list_files": files,
    }
    bridge = MagicMock()
    bridge.discover_tools = AsyncMock(return_value=[])
    bridge.dispatch = AsyncMock(side_effect=lambda name, _args, _acc: results.get(name, {}))
    return bridge


async def _run_plan_with_mocks(ctx: WorkshopContext, mock_client, bridge, db, now_utc: datetime):
    with (
        patch("services.hermes.orchestrator.get_gemini_client", return_value=mock_client),
        patch("services.hermes.orchestrator.ToolBridge", return_value=bridge),
        patch("services.hermes.orchestrator.append_turn"),
        patch("services.hermes.orchestrator.record_agent_decision", return_value={"id": 1}),
        patch("services.hermes.orchestrator._maybe_refresh_memory_summary", new_callable=AsyncMock),
        patch("services.hermes.orchestrator.run_niche_research_for_account", return_value=None),
        patch("services.hermes.orchestrator.run_visual_performance_skill", return_value=None),
        patch("services.hermes.orchestrator.reference_summary_for_prompt", return_value=None),
        patch("services.hermes.orchestrator.get_system_prompt", return_value="System prompt"),
        patch(
            "services.hermes.orchestrator._filter_unavailable_drive_files",
            side_effect=lambda f, _a: f,
        ),
        patch("services.hermes.orchestrator._rank_drive_files", side_effect=lambda f, _t, _a: f),
        patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch("utils.timezones.datetime") as mock_tz_dt,
    ):
        mock_tz_dt.now.return_value = now_utc
        mock_tz_dt.combine = datetime.combine
        mock_tz_dt.fromisoformat = datetime.fromisoformat
        return await EditorialWorkshop().step_plan(ctx)


# ---------------------------------------------------------------------------
# AD-10: Planificación sin horas pasadas
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_editorial_mueve_hueco_pasado_al_siguiente_dia_libre_de_la_semana():
    """WHEN es lunes 15:00 UTC y Billy propone lunes 10:00 (pasado) y martes 12:00 (ocupado)
    THEN el hueco pasado se mueve al miércoles 10:00 y queda aviso en metadata."""
    monday_afternoon = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    plan_json = json.dumps(
        {
            "week_start": "2026-12-07",
            "slots": [
                {
                    "day": "Monday",
                    "time": "10:00",
                    "topic": "Pasado",
                    "pillar": "Edu",
                    "content_type": "post",
                    "drive_file_id": "f1",
                    "confidence": 0.9,
                },
                {
                    "day": "Tuesday",
                    "time": "12:00",
                    "topic": "Futuro",
                    "pillar": "Edu",
                    "content_type": "reel",
                    "drive_file_id": "f2",
                    "confidence": 0.9,
                },
            ],
        }
    )
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        _mock_response(function_call=_fn_call("supabase_get_next_planning_week", {})),
        _mock_response(function_call=_fn_call("drive_list_files", {})),
        _mock_response(text=plan_json),
    ]
    bridge = _fake_bridge(
        "2026-12-07", [{"id": "f1", "name": "1.jpg"}, {"id": "f2", "name": "2.jpg"}]
    )

    db = FakeSupabase(
        {
            "instagram_accounts": [_editorial_ctx().account],
            "agent_decisions": [],
            "performance_insights": [],
            "algorithm_directives": [],
            "brand_rules": [],
            "reference_examples": [],
        }
    )

    res = await _run_plan_with_mocks(_editorial_ctx(), mock_client, bridge, db, monday_afternoon)

    days = [s["day"] for s in res.payload["slots"]]
    assert "Monday" not in days
    assert days == ["Wednesday", "Tuesday"] or set(days) == {"Tuesday", "Wednesday"}
    moved = next(s for s in res.payload["slots"] if s["topic"] == "Pasado")
    assert moved["time"] == "10:00"
    warning = (res.metadata or {}).get("schedule_conflict_warning") or ""
    assert "pasada" in warning.lower() or "movi" in warning.lower()


@pytest.mark.asyncio
async def test_editorial_respeta_fixed_days_al_mover_hueco_pasado():
    """Con scheduling_mode='fixed' en [Monday, Wednesday, Friday] y Wednesday ocupado, Monday pasado pasa a Friday."""
    monday_afternoon = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    plan_json = json.dumps(
        {
            "week_start": "2026-12-07",
            "slots": [
                {
                    "day": "Monday",
                    "time": "09:00",
                    "topic": "Pasado fijo",
                    "pillar": "Edu",
                    "content_type": "post",
                    "drive_file_id": "f1",
                    "confidence": 0.9,
                },
                {
                    "day": "Wednesday",
                    "time": "12:00",
                    "topic": "Miércoles ocupado",
                    "pillar": "Edu",
                    "content_type": "post",
                    "drive_file_id": "f2",
                    "confidence": 0.9,
                },
            ],
        }
    )
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        _mock_response(function_call=_fn_call("supabase_get_next_planning_week", {})),
        _mock_response(function_call=_fn_call("drive_list_files", {})),
        _mock_response(text=plan_json),
    ]
    bridge = _fake_bridge(
        "2026-12-07", [{"id": "f1", "name": "1.jpg"}, {"id": "f2", "name": "2.jpg"}]
    )
    ctx = _editorial_ctx(
        account_extra={
            "scheduling_mode": "fixed",
            "preferred_days": ["Monday", "Wednesday", "Friday"],
        }
    )

    db = FakeSupabase(
        {
            "instagram_accounts": [ctx.account],
            "agent_decisions": [],
            "performance_insights": [],
            "algorithm_directives": [],
            "brand_rules": [],
            "reference_examples": [],
        }
    )

    res = await _run_plan_with_mocks(ctx, mock_client, bridge, db, monday_afternoon)

    moved = next(s for s in res.payload["slots"] if s["topic"] == "Pasado fijo")
    assert moved["day"] == "Friday"


@pytest.mark.asyncio
async def test_editorial_descarta_hueco_pasado_sin_dia_libre_y_falla_si_no_queda_ninguno():
    """Si no hay ningún día futuro libre en la semana, los huecos pasados se descartan; si quedan 0 huecos, la sesión falla."""
    sunday_night = datetime(2026, 12, 13, 22, 0, tzinfo=timezone.utc)
    plan_json = json.dumps(
        {
            "week_start": "2026-12-07",
            "slots": [
                {
                    "day": "Sunday",
                    "time": "10:00",
                    "topic": "Único pasado",
                    "pillar": "Edu",
                    "content_type": "post",
                    "drive_file_id": "f1",
                    "confidence": 0.9,
                },
            ],
        }
    )
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        _mock_response(function_call=_fn_call("supabase_get_next_planning_week", {})),
        _mock_response(function_call=_fn_call("drive_list_files", {})),
        _mock_response(text=plan_json),
    ]
    bridge = _fake_bridge("2026-12-07", [{"id": "f1", "name": "1.jpg"}])
    ctx = _editorial_ctx()
    db = FakeSupabase(
        {
            "instagram_accounts": [ctx.account],
            "agent_decisions": [],
            "performance_insights": [],
            "algorithm_directives": [],
            "brand_rules": [],
            "reference_examples": [],
        }
    )

    with pytest.raises(WorkshopStepError):
        await _run_plan_with_mocks(ctx, mock_client, bridge, db, sunday_night)


@pytest.mark.asyncio
async def test_editorial_regenerar_hueco_tambien_evita_fecha_pasada():
    """Al regenerar un slot, tampoco puede quedarse en una fecha/hora pasada."""
    monday_afternoon = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    ctx = _editorial_ctx(
        payloads={
            "plan": {
                "week_start": "2026-12-07",
                "slots": [
                    {
                        "day": "Monday",
                        "time": "10:00",
                        "topic": "Antes",
                        "pillar": "Edu",
                        "content_type": "post",
                        "drive_file_id": "f1",
                    },
                ],
                "plan_context": {"drive_files": [{"id": "f1", "name": "1.jpg"}]},
            }
        },
        slot_index=0,
    )
    regen_json = json.dumps(
        {
            "day": "Monday",
            "time": "09:00",
            "topic": "Nuevo",
            "pillar": "Edu",
            "content_type": "post",
            "drive_file_id": "f1",
            "rationale": "ok",
            "confidence": 0.8,
        }
    )
    db = FakeSupabase({"instagram_accounts": [ctx.account], "agent_decisions": []})

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.build_workshop_context", return_value=""
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.workshop_context_blocks", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop._build_strategy_context", return_value=""
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.generate_gemini_content",
            new_callable=AsyncMock,
            return_value=regen_json,
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.record_agent_decision",
            return_value={"id": 2},
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch("utils.timezones.datetime") as mock_tz_dt,
    ):
        mock_tz_dt.now.return_value = monday_afternoon
        mock_tz_dt.combine = datetime.combine
        mock_tz_dt.fromisoformat = datetime.fromisoformat
        res = await EditorialWorkshop().step_plan(ctx)

    assert res.payload["slots"][0]["day"] != "Monday"


@pytest.mark.asyncio
async def test_tarjeta_telegram_muestra_aviso_de_hueco_movido_desde_sesion():
    """WHEN la sesión Editorial tiene schedule_conflict_warning por hueco movido
    THEN la tarjeta semanal de Telegram incluye ese aviso informativo."""
    warning_text = "Se movió al siguiente hueco porque se propuso una fecha pasada."
    slots = [{"day": "Thursday", "post_id": 201, "topic": "Tema jueves"}]
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": USER_ID,
                    "telegram_chat_id": "999",
                    "scheduling_mode": "flexible",
                }
            ],
            "posts": [
                {
                    "id": 201,
                    "user_id": USER_ID,
                    "media_url": "https://storage.test/p.jpg",
                    "content_structure": {},
                }
            ],
            "content_proposals": [
                {
                    "id": "prop-moved-1",
                    "account_id": 7,
                    "week_start": "2026-12-07",
                    "slots": slots,
                    "status": "pending_approval",
                    "telegram_message_id": None,
                }
            ],
            "workshop_sessions": [
                {
                    "id": "ws-moved-1",
                    "account_id": 7,
                    "workshop_type": WorkshopType.EDITORIAL_PLANNER.value,
                    "status": "review",
                    "metadata": {
                        "proposal_id": "prop-moved-1",
                        "schedule_conflict_warning": warning_text,
                    },
                }
            ],
        }
    )
    svc = TelegramService()
    captured = []

    async def fake_send(method, payload, files=None, thread_id=None, fallback_chat_id=None):
        captured.append(payload)
        return {"ok": True, "result": {"message_id": 5001}}

    svc._send_card_message = fake_send
    svc._make_request = fake_send

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await svc.send_proposal_card("999", "prop-moved-1", slots, user_id=USER_ID)

    combined = "\n".join((p.get("caption") or p.get("text") or "") for p in captured)
    assert "fecha pasada" in combined.lower() or "siguiente hueco" in combined.lower()


# ---------------------------------------------------------------------------
# AD-16: Rechazar fechas pasadas al editar
# ---------------------------------------------------------------------------


def test_supabase_update_post_schedule_rechaza_fecha_pasada():
    past_iso = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[{"primary_timezone": "UTC", "detected_timezone": None}])
    )

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=mock_client):
        try:
            result = supabase_update_post_schedule(
                instagram_account_id=7, post_id=10, scheduled_at=past_iso
            )
            assert isinstance(result, dict) and result.get("error")
        except ValueError:
            pass

    mock_client.table.return_value.update.assert_not_called()


def test_put_post_rechaza_422_si_cambia_scheduled_at_a_pasado():
    existing_future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    new_past = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "user_id": USER_ID,
                    "instagram_account_id": 7,
                    "content": "Texto original",
                    "media_url": "https://cdn/img.jpg",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": existing_future,
                    "created_at": "2026-12-01T10:00:00Z",
                }
            ],
            "instagram_accounts": [{"id": 7, "user_id": USER_ID}],
        }
    )
    from routes.posts_routes import get_user_supabase_client as posts_user_db

    orig_user = app.dependency_overrides.get(get_current_user)
    orig_sup = app.dependency_overrides.get(posts_user_db)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, email="test@example.com")
    app.dependency_overrides[posts_user_db] = lambda: db
    try:
        with (
            patch("routes.posts_routes.admin_supabase", db),
            patch("services.scheduler.post_scheduler.PostScheduler"),
        ):
            res = client.put(
                "/api/posts/10",
                data={
                    "content": "Texto editado",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": new_past,
                    "instagram_account_id": 7,
                },
            )
    finally:
        if orig_sup is not None:
            app.dependency_overrides[posts_user_db] = orig_sup
        else:
            app.dependency_overrides.pop(posts_user_db, None)
        if orig_user is not None:
            app.dependency_overrides[get_current_user] = orig_user
        else:
            app.dependency_overrides.pop(get_current_user, None)

    assert res.status_code == 422
    assert db.store["posts"][0]["scheduled_at"] == existing_future
    assert db.store["posts"][0]["content"] == "Texto original"


def test_put_post_permite_editar_texto_de_post_vencido_si_scheduled_at_no_cambia():
    past_ts = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "user_id": USER_ID,
                    "instagram_account_id": 7,
                    "content": "Texto original",
                    "media_url": "https://cdn/img.jpg",
                    "post_type": "post",
                    "status": "scheduled",
                    "deferred_reason": "daily_quota",
                    "scheduled_at": past_ts,
                    "created_at": "2026-12-01T10:00:00Z",
                }
            ],
            "instagram_accounts": [{"id": 7, "user_id": USER_ID}],
        }
    )
    from routes.posts_routes import get_user_supabase_client as posts_user_db

    orig_user = app.dependency_overrides.get(get_current_user)
    orig_sup = app.dependency_overrides.get(posts_user_db)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, email="test@example.com")
    app.dependency_overrides[posts_user_db] = lambda: db
    try:
        with (
            patch("routes.posts_routes.admin_supabase", db),
            patch("services.scheduler.post_scheduler.PostScheduler"),
        ):
            res = client.put(
                "/api/posts/10",
                data={
                    "content": "Texto corregido",
                    "post_type": "post",
                    "status": "scheduled",
                    "scheduled_at": past_ts,
                    "instagram_account_id": 7,
                },
            )
    finally:
        if orig_sup is not None:
            app.dependency_overrides[posts_user_db] = orig_sup
        else:
            app.dependency_overrides.pop(posts_user_db, None)
        if orig_user is not None:
            app.dependency_overrides[get_current_user] = orig_user
        else:
            app.dependency_overrides.pop(get_current_user, None)

    assert res.status_code == 200
    assert db.store["posts"][0]["content"] == "Texto corregido"
