"""
Tests desde spec.md y design.md (adversarial-tests) para huecos sin foto en el plan
del Editorial y error detallado con 0 fotos (backend/tests/test_editorial_plan_gaps.py).

Contratos cubiertos (AD-3, AD-4, AD-10, spec «Huecos sin foto en el plan semanal»
y «Sin fotos nuevas, el Editorial se detiene con detalle»):
- step_plan calcula payload["gaps"] y metadata["plan_gaps"] fuera de slots
- step_panel y step_produce nunca reciben huecos en slots
- 0 fotos con mix -> WorkshopStepError(code="missing_input") con mensaje exacto
- 0 fotos sin mix -> mensaje actual sin cambios
- _regenerate_plan_slot recalcula huecos y siempre devuelve metadata["plan_gaps"]
- plan sin huecos -> metadata["plan_gaps"] == []
- ctx.scheduled=True -> gate_for("panel") sigue AUTO y plan_gaps en metadata
- _capture_plan_context guarda mime_type
- _PLAN_PHASE_INSTRUCTIONS contiene instrucciones AD-10
"""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from models.schemas import GateMode
from services.hermes.orchestrator import HermesSessionResult, _capture_plan_context
from services.hermes.prompts import _PLAN_PHASE_INSTRUCTIONS
from services.hermes.workshops.base_workshop import WorkshopContext, WorkshopStepError
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from tests.fake_supabase import FakeSupabase


# Lunes futuro respecto a NOW_UTC para que _avoid_past_slots no mueva slots
NOW_UTC = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)
WEEK_START = "2026-12-21"


def _make_ctx(
    *,
    mix: dict | None = None,
    trigger: str = "manual",
    payloads: dict | None = None,
    metadata: dict | None = None,
    slot_index: int | None = None,
    custom_instructions: str | None = None,
) -> WorkshopContext:
    account = {
        "id": 7,
        "user_id": "user-gaps-1",
        "primary_timezone": "UTC",
        "default_language": "es",
        "scheduling_mode": "flexible",
        "preferred_days": ["Monday", "Tuesday", "Wednesday", "Friday", "Sunday"],
        "content_type_mix": mix if mix is not None else {},
    }
    return WorkshopContext(
        session_id="ws-gaps-1",
        account_id=7,
        account=account,
        trigger=trigger,
        input={},
        metadata=metadata or {},
        payloads=payloads or {},
        substep_id=10,
        slot_index=slot_index,
        custom_instructions=custom_instructions,
    )


def _db_with_campaign(shots_week3: list | None = None) -> FakeSupabase:
    campaigns = []
    if shots_week3 is not None:
        campaigns.append(
            {
                "id": "camp-dec",
                "account_id": 7,
                "month_date": "2026-12-01",
                "status": "approved",
                "shot_list": {"3": shots_week3},
            }
        )
    return FakeSupabase(
        {
            "instagram_accounts": [{"id": 7, "user_id": "user-gaps-1", "primary_timezone": "UTC"}],
            "monthly_campaigns": campaigns,
            "agent_decisions": [],
            "account_performance_insights": [],
            "account_brand_rules": [],
            "workshop_sessions": [],
        }
    )


# ---------------------------------------------------------------------------
# 1. step_plan con déficit calcula payload.gaps y metadata.plan_gaps fuera de slots
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_step_plan_partial_media_sets_gaps_in_payload_and_metadata_without_touching_slots():
    mix = {"post": 2, "carousel": 1, "story": 1, "reel": 1}
    drive_files = [
        {"id": "img-1", "name": "f1.jpg", "mime_type": "image/jpeg"},
        {"id": "img-2", "name": "f2.jpg", "mime_type": "image/jpeg"},
        {"id": "img-3", "name": "f3.jpg", "mime_type": "image/jpeg"},
        {"id": "img-4", "name": "f4.jpg", "mime_type": "image/jpeg"},
    ]
    slots = [
        {
            "day": "Monday",
            "time": "10:00",
            "topic": "Post 1",
            "pillar": "Cocina",
            "content_type": "post",
            "matrix_role": "authority",
            "drive_file_id": "img-1",
            "rationale": "r1",
            "confidence": 0.9,
        },
        {
            "day": "Wednesday",
            "time": "10:00",
            "topic": "Post 2",
            "pillar": "Cocina",
            "content_type": "post",
            "matrix_role": "authority",
            "drive_file_id": "img-2",
            "rationale": "r2",
            "confidence": 0.85,
        },
        {
            "day": "Friday",
            "time": "10:00",
            "topic": "Story 1",
            "pillar": "Cocina",
            "content_type": "story",
            "matrix_role": "connection",
            "drive_file_id": "img-3",
            "rationale": "r3",
            "confidence": 0.8,
        },
    ]
    session_result = HermesSessionResult(
        plan={"week_start": WEEK_START, "slots": slots},
        plan_context={"week_start": WEEK_START, "drive_files": drive_files, "campaign": {}},
        decision_ids=[1],
    )
    db = _db_with_campaign(
        shots_week3=[
            {"format": "carousel", "brief": "Despensa abierta"},
            {"format": "reel", "brief": "Manos montando la mesa"},
        ]
    )

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.run_session",
            new=AsyncMock(return_value=session_result),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch("utils.timezones.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = NOW_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        res = await EditorialWorkshop().step_plan(_make_ctx(mix=mix))

    # slots no contiene huecos
    assert len(res.payload["slots"]) == 3
    assert all(s.get("drive_file_id") for s in res.payload["slots"])

    # payload.gaps y metadata.plan_gaps son idénticos
    gaps = res.payload["gaps"]
    assert res.metadata["plan_gaps"] == gaps
    assert len(gaps) == 2
    assert gaps[0] == {
        "content_type": "carousel",
        "photos_needed": 3,
        "videos_needed": 0,
        "photos_available": 1,
        "brief": "Despensa abierta",
    }
    assert gaps[1]["content_type"] == "reel"
    assert gaps[1]["photos_needed"] == 0
    assert gaps[1]["videos_needed"] == 1
    assert gaps[1]["brief"] == "Manos montando la mesa"


# ---------------------------------------------------------------------------
# 2. Los huecos nunca llegan a step_panel ni a run_session(phase="produce")
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gaps_never_enter_slots_through_panel_and_produce():
    mix = {"post": 2, "carousel": 1, "reel": 1}
    drive_files = [
        {"id": "img-1", "name": "f1.jpg", "mime_type": "image/jpeg"},
        {"id": "img-2", "name": "f2.jpg", "mime_type": "image/jpeg"},
    ]
    plan_slots = [
        {
            "day": "Monday",
            "time": "10:00",
            "topic": "Post 1",
            "pillar": "Cocina",
            "content_type": "post",
            "matrix_role": "authority",
            "drive_file_id": "img-1",
            "confidence": 0.9,
        },
        {
            "day": "Wednesday",
            "time": "10:00",
            "topic": "Post 2",
            "pillar": "Cocina",
            "content_type": "post",
            "matrix_role": "authority",
            "drive_file_id": "img-2",
            "confidence": 0.85,
        },
    ]
    plan_res = HermesSessionResult(
        plan={"week_start": WEEK_START, "slots": plan_slots},
        plan_context={"week_start": WEEK_START, "drive_files": drive_files, "campaign": {}},
    )
    produce_mock = AsyncMock(
        return_value=HermesSessionResult(proposal_id="prop-123", posts_drafted=2, decision_ids=[2])
    )
    db = _db_with_campaign()
    ws = EditorialWorkshop()

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.run_session",
            new=AsyncMock(return_value=plan_res),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch("utils.timezones.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = NOW_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        step1 = await ws.step_plan(_make_ctx(mix=mix))

    assert len(step1.payload["gaps"]) == 2
    assert len(step1.payload["slots"]) == 2

    panel_opinion = {
        "personas": [{"name": "Ana", "role": "Chef"}],
        "opinions": [
            {"score": 8.0, "weak": False, "votes": []},
            {"score": 7.5, "weak": False, "votes": []},
        ],
    }
    with (
        patch(
            "services.hermes.workshops.editorial_workshop.run_audience_panel",
            new=AsyncMock(return_value=panel_opinion),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.record_agent_decision",
            return_value={"id": 99},
        ),
    ):
        step2 = await ws.step_panel(_make_ctx(mix=mix, payloads={"plan": step1.payload}))

    assert len(step2.payload["slots"]) == 2

    with (
        patch("services.hermes.workshops.editorial_workshop.run_session", new=produce_mock),
        patch(
            "services.hermes.workshops.editorial_workshop._load_proposal_slots",
            return_value=[{"post_id": 1}, {"post_id": 2}],
        ),
        patch("services.hermes.workshops.editorial_workshop._schedule_conflict", return_value=None),
        patch(
            "services.hermes.workshops.editorial_workshop._produce_payload",
            return_value={"proposal_id": "prop-123", "slots": []},
        ),
    ):
        await ws.step_produce(
            _make_ctx(mix=mix, payloads={"plan": step1.payload, "panel": step2.payload})
        )

    produce_mock.assert_awaited_once()
    sent_plan = produce_mock.call_args.kwargs["plan"]
    assert len(sent_plan) == 2
    assert all(slot.get("drive_file_id") for slot in sent_plan)


# ---------------------------------------------------------------------------
# 3. Slots vacíos: con mix detalla lo que falta; sin mix mantiene el mensaje actual
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_step_plan_empty_slots_with_mix_raises_detailed_missing_input():
    mix = {"post": 2, "carousel": 1, "story": 1, "reel": 1}
    empty_res = HermesSessionResult(
        plan={"week_start": WEEK_START, "slots": []},
        plan_context={"week_start": WEEK_START, "drive_files": [], "campaign": {}},
    )
    db = _db_with_campaign()

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.run_session",
            new=AsyncMock(return_value=empty_res),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
    ):
        with pytest.raises(WorkshopStepError) as exc:
            await EditorialWorkshop().step_plan(_make_ctx(mix=mix))

    assert exc.value.code == "missing_input"
    assert (
        str(exc.value)
        == "No hay fotos nuevas en la carpeta de Drive. Faltan 6 fotos (2 posts, 1 carrusel de ~3, 1 story) y 1 vídeo."
    )


@pytest.mark.asyncio
async def test_step_plan_empty_slots_without_mix_keeps_legacy_message():
    empty_res = HermesSessionResult(
        plan={"week_start": WEEK_START, "slots": []},
        plan_context={"week_start": WEEK_START, "drive_files": [], "campaign": {}},
    )
    db = _db_with_campaign()

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.run_session",
            new=AsyncMock(return_value=empty_res),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
    ):
        with pytest.raises(WorkshopStepError) as exc:
            await EditorialWorkshop().step_plan(_make_ctx(mix={}))

    assert exc.value.code == "missing_input"
    assert str(exc.value) == "No hay fotos nuevas en la carpeta de Drive para planificar la semana."


# ---------------------------------------------------------------------------
# 4. _regenerate_plan_slot recalcula huecos y siempre devuelve metadata["plan_gaps"]
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_regenerate_plan_slot_recalculates_gaps_when_post_becomes_carousel():
    mix = {"post": 1, "carousel": 1}
    drive_files = [
        {"id": "img-1", "name": "f1.jpg", "mime_type": "image/jpeg"},
        {"id": "img-2", "name": "f2.jpg", "mime_type": "image/jpeg"},
    ]
    previous_plan = {
        "week_start": WEEK_START,
        "slots": [
            {
                "day": "Monday",
                "time": "10:00",
                "topic": "Post inicial",
                "pillar": "Cocina",
                "content_type": "post",
                "matrix_role": "authority",
                "drive_file_id": "img-1",
                "confidence": 0.8,
            }
        ],
        "plan_context": {"week_start": WEEK_START, "drive_files": drive_files, "campaign": {}},
        "gaps": [
            {
                "content_type": "carousel",
                "photos_needed": 3,
                "videos_needed": 0,
                "photos_available": 1,
                "brief": None,
            }
        ],
    }
    new_slot = {
        "day": "Monday",
        "time": "10:00",
        "topic": "Carrusel nuevo",
        "pillar": "Cocina",
        "content_type": "carousel",
        "matrix_role": "authority",
        "drive_file_id": "img-1",
        "carousel_photos": ["img-1", "img-2"],
        "rationale": "Ahora es carrusel",
        "confidence": 0.9,
    }
    db = _db_with_campaign()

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
            new=AsyncMock(return_value=json.dumps(new_slot)),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.record_agent_decision",
            return_value={"id": 10},
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch("utils.timezones.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = NOW_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        res = await EditorialWorkshop().step_plan(
            _make_ctx(mix=mix, payloads={"plan": previous_plan}, slot_index=0)
        )

    # El carrusel ya está cubierto (usa img-1 e img-2); ahora falta el post con 0 fotos libres
    assert [g["content_type"] for g in res.payload["gaps"]] == ["post"]
    assert res.metadata["plan_gaps"] == res.payload["gaps"]


@pytest.mark.asyncio
async def test_regenerate_plan_slot_closing_all_gaps_sets_empty_plan_gaps_in_merged_metadata():
    mix = {"carousel": 1}
    drive_files = [
        {"id": "img-1", "name": "f1.jpg", "mime_type": "image/jpeg"},
        {"id": "img-2", "name": "f2.jpg", "mime_type": "image/jpeg"},
    ]
    previous_plan = {
        "week_start": WEEK_START,
        "slots": [
            {
                "day": "Monday",
                "time": "10:00",
                "topic": "Post que se cambia a carrusel",
                "pillar": "Cocina",
                "content_type": "post",
                "matrix_role": "authority",
                "drive_file_id": "img-1",
                "confidence": 0.8,
            }
        ],
        "plan_context": {"week_start": WEEK_START, "drive_files": drive_files, "campaign": {}},
        "gaps": [
            {
                "content_type": "carousel",
                "photos_needed": 3,
                "videos_needed": 0,
                "photos_available": 1,
                "brief": None,
            }
        ],
    }
    closing_slot = {
        "day": "Monday",
        "time": "10:00",
        "topic": "Carrusel completo",
        "pillar": "Cocina",
        "content_type": "carousel",
        "matrix_role": "authority",
        "drive_file_id": "img-1",
        "carousel_photos": ["img-1", "img-2"],
        "rationale": "Cierra el hueco",
        "confidence": 0.9,
    }
    existing_session_metadata = {
        "plan_gaps": [
            {
                "content_type": "carousel",
                "photos_needed": 3,
                "videos_needed": 0,
                "photos_available": 1,
                "brief": None,
            }
        ]
    }
    db = _db_with_campaign()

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
            new=AsyncMock(return_value=json.dumps(closing_slot)),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.record_agent_decision",
            return_value={"id": 11},
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch("utils.timezones.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = NOW_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        res = await EditorialWorkshop().step_plan(
            _make_ctx(
                mix=mix,
                payloads={"plan": previous_plan},
                metadata=existing_session_metadata,
                slot_index=0,
            )
        )

    assert res.payload["gaps"] == []
    assert "plan_gaps" in res.metadata
    assert res.metadata["plan_gaps"] == []
    merged_metadata = {**existing_session_metadata, **res.metadata}
    assert merged_metadata["plan_gaps"] == []


# ---------------------------------------------------------------------------
# 5. Plan sin huecos y ejecución programada
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_step_plan_without_gaps_still_includes_empty_plan_gaps_and_scheduled_gate():
    mix = {"post": 1}
    drive_files = [{"id": "img-1", "name": "f1.jpg", "mime_type": "image/jpeg"}]
    slots = [
        {
            "day": "Monday",
            "time": "10:00",
            "topic": "Post único",
            "pillar": "Cocina",
            "content_type": "post",
            "matrix_role": "authority",
            "drive_file_id": "img-1",
            "confidence": 0.9,
        }
    ]
    session_result = HermesSessionResult(
        plan={"week_start": WEEK_START, "slots": slots},
        plan_context={"week_start": WEEK_START, "drive_files": drive_files, "campaign": {}},
    )
    db = _db_with_campaign()
    ws = EditorialWorkshop()
    scheduled_ctx = _make_ctx(mix=mix, trigger="scheduled")

    assert ws.gate_for("panel", scheduled_ctx) == GateMode.AUTO

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.run_session",
            new=AsyncMock(return_value=session_result),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch("utils.timezones.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = NOW_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        res = await ws.step_plan(scheduled_ctx)

    assert res.payload["gaps"] == []
    assert "plan_gaps" in res.metadata
    assert res.metadata["plan_gaps"] == []


@pytest.mark.asyncio
async def test_scheduled_step_plan_with_deficit_keeps_auto_gate_and_stores_gaps():
    mix = {"post": 1, "reel": 1}
    drive_files = [{"id": "img-1", "name": "f1.jpg", "mime_type": "image/jpeg"}]
    slots = [
        {
            "day": "Monday",
            "time": "10:00",
            "topic": "Post único",
            "pillar": "Cocina",
            "content_type": "post",
            "matrix_role": "authority",
            "drive_file_id": "img-1",
            "confidence": 0.9,
        }
    ]
    session_result = HermesSessionResult(
        plan={"week_start": WEEK_START, "slots": slots},
        plan_context={"week_start": WEEK_START, "drive_files": drive_files, "campaign": {}},
    )
    db = _db_with_campaign()
    ws = EditorialWorkshop()
    scheduled_ctx = _make_ctx(mix=mix, trigger="scheduled")

    assert ws.gate_for("panel", scheduled_ctx) == GateMode.AUTO

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.run_session",
            new=AsyncMock(return_value=session_result),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch("utils.timezones.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = NOW_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        res = await ws.step_plan(scheduled_ctx)

    assert len(res.metadata["plan_gaps"]) == 1
    assert res.metadata["plan_gaps"][0]["content_type"] == "reel"


# ---------------------------------------------------------------------------
# 6. _capture_plan_context y prompt del plan (AD-3, AD-10)
# ---------------------------------------------------------------------------


def test_capture_plan_context_saves_mime_type_for_each_drive_file():
    ctx: dict = {}
    files = [
        {"id": "f1", "name": "foto.jpg", "mimeType": "image/jpeg"},
        {"id": "v1", "name": "reel.mp4", "mimeType": "video/mp4"},
    ]
    _capture_plan_context(ctx, "drive_list_files", files)

    assert ctx["drive_files"] == [
        {"id": "f1", "name": "foto.jpg", "mime_type": "image/jpeg"},
        {"id": "v1", "name": "reel.mp4", "mime_type": "video/mp4"},
    ]


def test_plan_phase_instructions_include_ad10_rules():
    assert "drive_list_files" in _PLAN_PHASE_INSTRUCTIONS
    assert "mime_type" in _PLAN_PHASE_INSTRUCTIONS
    assert "Nunca inventes un drive_file_id" in _PLAN_PHASE_INSTRUCTIONS
    assert "repitas una foto" in _PLAN_PHASE_INSTRUCTIONS
    assert "vídeo" in _PLAN_PHASE_INSTRUCTIONS
    assert "no planifiques reels" in _PLAN_PHASE_INSTRUCTIONS
