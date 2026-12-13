"""
Tests del motor de talleres de Hermes Studio (AD-2, AD-3, AD-6, AD-7, AD-13).

Cubre:
1. Puertas por taller (avanza en auto, para en review, on_issue solo con incidencia).
2. Continue (en puertas, con stale, en Sala de revisión, validación de estados).
3. Invalidación (edición de subpaso marca stale hacia delante y pausa).
4. Fallo con reintento (error legible, metadata de fallo, reserva y reejecución).
5. Presupuesto de llamadas por taller y por regeneración.
6. Panel de audiencia (simulación 3 personas, weak < 5.0, agregación, resumen).
7. Ejemplos de referencia (filtrado, exclusión colaboraciones, orden outlier descendente).
8. Editorial programado no se para en el plan (GateMode.AUTO vs REVIEW).
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.schemas import GateMode, ReviewMode, WorkshopType
from services.hermes.workshops.audience_panel import (
    panel_summary,
    run_audience_panel,
)
from services.hermes.workshops.base_workshop import (
    BLOCKING_LINT_CODES,
    LOW_CONFIDENCE,
    WORKSHOPS,
    BaseWorkshop,
    StepResult,
    Substep,
    WorkshopContext,
    WorkshopStepError,
    caption_control,
    get_workshop,
    register_workshop,
)
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from services.hermes.workshops.radar_workshop import RadarWorkshop
from services.hermes.workshops.rapid_reaction_workshop import RapidReactionWorkshop
from services.hermes.workshops.reference_examples import get_reference_examples
from services.hermes.workshops.repurposing_workshop import RepurposingWorkshop
from services.hermes.workshops.stories_workshop import StoriesWorkshop
from services.hermes.workshops.workshop_service import (
    STALE_MESSAGE,
    WorkshopConflict,
    WorkshopNotFound,
    continue_session,
    create_session,
    discard_session,
    execute_substep,
    get_hub,
    get_session,
    patch_substep,
    request_substep_run,
    run_line,
    start_session,
)
from tests.fake_supabase import FakeSupabase, _Query


@pytest.fixture(autouse=True)
def restore_workshops():
    """Aisla el registro de talleres entre tests para evitar contaminación."""
    original = dict(WORKSHOPS)
    yield
    WORKSHOPS.clear()
    WORKSHOPS.update(original)


# --- FakeSupabase adaptado con comparación flexible para IDs numéricos/strings ---


class _WorkshopQuery(_Query):
    def eq(self, col, val):
        if "->>" in col:
            return super().eq(col, val)

        def _match(r):
            curr = r.get(col)
            if curr == val:
                return True
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) == str(val)
            return False

        self.filters.append(_match)
        return self

    def neq(self, col, val):
        def _match(r):
            curr = r.get(col)
            if curr == val:
                return False
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) != str(val)
            return True

        self.filters.append(_match)
        return self


class WorkshopFakeSupabase(FakeSupabase):
    def table(self, name: str) -> _WorkshopQuery:
        return _WorkshopQuery(self.store, name)


def _init_db(
    account_id: int = 1,
    posts: Optional[List[Dict[str, Any]]] = None,
    studio_autorun: Optional[Dict[str, bool]] = None,
) -> WorkshopFakeSupabase:
    return WorkshopFakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": account_id,
                    "username": "sociallab_test",
                    "sector": "Marketing Digital",
                    "target_audience": "Emprendedores y creadores de contenido",
                    "default_language": "es",
                    "timezone": "Europe/Madrid",
                    "banned_phrases": ["palabra_prohibida"],
                    "studio_autorun": studio_autorun or {},
                }
            ],
            "workshop_sessions": [],
            "workshop_substeps": [],
            "workshop_review_comments": [],
            "content_proposals": [],
            "posts": posts or [],
            "account_performance_insights": [],
            "account_brand_rules": [],
            "agent_decisions": [],
        }
    )


# ==============================================================================
# 1. PUERTAS POR TALLER (AUTO, REVIEW, ON_ISSUE)
# ==============================================================================


class TestWorkshopGates:
    @pytest.mark.asyncio
    async def test_gate_auto_advances_without_stopping(self):
        """Un taller con solo puertas AUTO y sin incidencias avanza todos los pasos de corrido."""
        db = _init_db(1)

        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_brand_rules", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_story,
        ):
            mock_story.return_value = MagicMock(
                frames=[
                    MagicMock(text="Frame 1 corto", sticker="quiz"),
                    MagicMock(text="Frame 2 corta", sticker="link"),
                    MagicMock(text="Frame 3 cta", sticker="poll"),
                ],
                model_dump=lambda: {
                    "frames": [
                        {"text": "Frame 1 corto", "sticker": "quiz"},
                        {"text": "Frame 2 corta", "sticker": "link"},
                        {"text": "Frame 3 cta", "sticker": "poll"},
                    ]
                },
            )

            created = create_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Consejo de hoy"}
            )
            session_id = str(created["id"])

            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "ready"
            assert session["stage"] == "destination"
            for step in session["substeps"]:
                assert step["status"] == "done"

    @pytest.mark.asyncio
    async def test_gate_review_pauses_session_and_sets_substep_review(self):
        """Reacción Rápida tiene puerta REVIEW en 'panel'; la línea se detiene en seco."""
        db = _init_db(1)

        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 101},
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel"
            ) as mock_panel,
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content"
            ) as mock_gemini,
        ):
            mock_gemini.side_effect = [
                '{"excerpt": "La IA no sustituye tu criterio"}',
                '{"angles": [{"index": 0, "angle": "Ángulo 1", "format": "reel", "rationale": "r", "confidence": 0.85}, {"index": 1, "angle": "Ángulo 2", "format": "carousel", "rationale": "r2", "confidence": 0.8}, {"index": 2, "angle": "Ángulo 3", "format": "post", "rationale": "r3", "confidence": 0.9}]}',
            ]
            mock_panel.return_value = {
                "personas": [],
                "opinions": [{"index": 0, "score": 8.0, "weak": False, "votes": []}],
                "best": [{"format": "reel", "angle": "Ángulo 1", "panel": {"score": 8.0}}],
            }

            created = create_session(
                1, WorkshopType.RAPID_REACTION.value, {"topic": "Noticia de IA"}
            )
            session_id = str(created["id"])

            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "paused"
            assert session["stage"] == "fabrication"
            assert session["metadata"]["gate"]["step_key"] == "panel"
            assert (
                "Revisa «Panel de audiencia» y pulsa Continuar"
                in session["metadata"]["gate"]["reason"]
            )

            substeps = {s["step_key"]: s for s in session["substeps"]}
            assert substeps["extract"]["status"] == "done"
            assert substeps["angles"]["status"] == "done"
            assert substeps["panel"]["status"] == "review"
            assert substeps["piece"]["status"] == "pending"
            assert substeps["control"]["status"] == "pending"

    @pytest.mark.asyncio
    async def test_gate_on_issue_advances_when_clean(self):
        """Una puerta ON_ISSUE sin incidencias y con confianza >= 0.6 avanza automáticamente."""

        class CleanDummyWorkshop(BaseWorkshop):
            TYPE = WorkshopType.DAILY_STORIES
            SUBSTEPS = (
                Substep("step1", "Paso 1", GateMode.ON_ISSUE),
                Substep("step2", "Paso 2", GateMode.AUTO),
            )
            REVIEW_MODE = ReviewMode.NONE
            DESTINATIONS = ("save_draft",)

            async def step_step1(self, ctx):
                return StepResult(payload={"ok": True}, issues=[], confidence=0.85)

            async def step_step2(self, ctx):
                return StepResult(payload={"finished": True})

        register_workshop(CleanDummyWorkshop)

        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {})
            session_id = str(created["id"])
            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "ready"
            assert all(s["status"] == "done" for s in session["substeps"])

    @pytest.mark.asyncio
    async def test_gate_on_issue_pauses_when_issues_present(self):
        """Una puerta ON_ISSUE se detiene si el resultado tiene incidencias."""

        class IssueDummyWorkshop(BaseWorkshop):
            TYPE = WorkshopType.DAILY_STORIES
            SUBSTEPS = (
                Substep("step1", "Paso 1", GateMode.ON_ISSUE),
                Substep("step2", "Paso 2", GateMode.AUTO),
            )
            REVIEW_MODE = ReviewMode.NONE
            DESTINATIONS = ("save_draft",)

            async def step_step1(self, ctx):
                return StepResult(
                    payload={"draft": "x"}, issues=["Gancho débil", "Demasiados hashtags"]
                )

            async def step_step2(self, ctx):
                return StepResult(payload={"done": True})

        register_workshop(IssueDummyWorkshop)

        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {})
            session_id = str(created["id"])
            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "paused"
            assert session["metadata"]["gate"]["step_key"] == "step1"
            assert "Gancho débil; Demasiados hashtags" == session["metadata"]["gate"]["reason"]
            assert session["substeps"][0]["status"] == "review"
            assert session["substeps"][1]["status"] == "pending"

    @pytest.mark.asyncio
    async def test_gate_on_issue_pauses_when_confidence_is_low(self):
        """Una puerta ON_ISSUE se detiene si la confianza es inferior a LOW_CONFIDENCE (0.6)."""

        class LowConfidenceDummyWorkshop(BaseWorkshop):
            TYPE = WorkshopType.DAILY_STORIES
            SUBSTEPS = (
                Substep("step1", "Paso 1", GateMode.ON_ISSUE),
                Substep("step2", "Paso 2", GateMode.AUTO),
            )
            REVIEW_MODE = ReviewMode.NONE
            DESTINATIONS = ("save_draft",)

            async def step_step1(self, ctx):
                return StepResult(payload={"data": 123}, confidence=0.45)

            async def step_step2(self, ctx):
                return StepResult(payload={"done": True})

        register_workshop(LowConfidenceDummyWorkshop)

        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {})
            session_id = str(created["id"])
            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "paused"
            assert (
                "Hermes tiene poca confianza en este paso (0.45)"
                in session["metadata"]["gate"]["reason"]
            )

    @pytest.mark.asyncio
    async def test_review_mode_always_enters_review_room(self):
        """EditorialWorkshop tiene REVIEW_MODE = ALWAYS; siempre termina en stage 'review'."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {})
            session_id = str(created["id"])

            for s in db.store["workshop_substeps"]:
                s["status"] = "done"
                s["payload"] = {"issues": []}

            session = db.store["workshop_sessions"][0]
            session["status"] = "running"

            await run_line(session_id)

            updated = get_session(session_id)
            assert updated["status"] == "review"
            assert updated["stage"] == "review"


# ==============================================================================
# 2. REANUDACIÓN (CONTINUE)
# ==============================================================================


class TestWorkshopContinue:
    def test_continue_from_gate_merges_payload_and_resumes(self):
        """Al continuar en una puerta, se fusiona el payload del usuario y la sesión pasa a running."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.RAPID_REACTION.value, {"topic": "Tema"})
            session_id = str(created["id"])

            session = db.store["workshop_sessions"][0]
            session["status"] = "paused"
            session["metadata"] = {
                "gate": {"step_key": "panel", "position": 3, "reason": "Revisar"}
            }

            best = [{"format": "reel", "angle": "a"}, {"format": "post", "angle": "b"}]
            panel_step = next(s for s in db.store["workshop_substeps"] if s["step_key"] == "panel")
            panel_step["status"] = "review"
            panel_step["payload"] = {"best": best, "gate_reason": "Revisar"}

            res = continue_session(session_id, payload={"chosen": 1})

            assert res["status"] == "running"
            assert "gate" not in (res.get("metadata") or {})
            updated_step = next(s for s in res["substeps"] if s["step_key"] == "panel")
            assert updated_step["status"] == "done"
            assert updated_step["payload"]["chosen"] == 1
            assert updated_step["payload"]["best"] == best
            assert "gate_reason" not in updated_step["payload"]

    def test_continue_with_stale_substeps_resets_them_to_pending(self):
        """Subpasos marcados como stale pasan a pending al pulsar Continuar."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.RAPID_REACTION.value, {"topic": "Tema"})
            session_id = str(created["id"])

            session = db.store["workshop_sessions"][0]
            session["status"] = "paused"

            for s in db.store["workshop_substeps"]:
                if s["step_key"] in ("panel", "piece"):
                    s["status"] = "review"
                    s["payload"] = {"stale": True, "old_data": 42}

            res = continue_session(session_id)
            assert res["status"] == "running"

            substeps = {s["step_key"]: s for s in res["substeps"]}
            assert substeps["panel"]["status"] == "pending"
            assert substeps["panel"]["payload"] == {"old_data": 42}
            assert substeps["piece"]["status"] == "pending"
            assert substeps["piece"]["payload"] == {"old_data": 42}

    def test_continue_in_review_room_approves_to_destination(self):
        """Pulsar Continuar en la Sala de revisión aprueba y pasa a Destino (ready)."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {})
            session_id = str(created["id"])

            session = db.store["workshop_sessions"][0]
            session["status"] = "review"
            session["stage"] = "review"

            res = continue_session(session_id)
            assert res["status"] == "ready"
            assert res["stage"] == "destination"

    def test_continue_when_not_paused_or_review_raises_conflict(self):
        """Si la sesión está running o ready, continue_session lanza WorkshopConflict."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {})
            session_id = str(created["id"])

            with pytest.raises(
                WorkshopConflict, match="no está esperando en una puerta ni en revisión"
            ):
                continue_session(session_id)


# ==============================================================================
# 3. INVALIDACIÓN Y EDICIÓN
# ==============================================================================


class TestWorkshopInvalidation:
    def test_patch_substep_marks_forward_steps_stale_and_pauses(self):
        """Editar un subpaso marca stale los posteriores completados y pausa la sesión."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {})
            session_id = str(created["id"])

            session = db.store["workshop_sessions"][0]
            session["status"] = "paused"
            substeps = db.store["workshop_substeps"]
            substeps[0]["status"] = "done"  # context
            substeps[0]["payload"] = {"lessons": []}
            substeps[1]["status"] = "done"  # story
            substeps[1]["payload"] = {"story": {"frames": []}}
            substeps[2]["status"] = "done"  # control
            substeps[2]["payload"] = {"issues": []}

            res = patch_substep(session_id, "context", {"custom_context": "nueva marca"})

            substeps_by_key = {s["step_key"]: s for s in res["substeps"]}
            assert substeps_by_key["context"]["payload"]["custom_context"] == "nueva marca"
            assert substeps_by_key["context"]["payload"]["edited"] is True

            assert substeps_by_key["story"]["status"] == "review"
            assert substeps_by_key["story"]["payload"]["stale"] is True
            assert substeps_by_key["control"]["status"] == "review"
            assert substeps_by_key["control"]["payload"]["stale"] is True

            assert res["status"] == "paused"
            assert res["metadata"]["gate"]["reason"] == STALE_MESSAGE

    def test_ensure_idle_guards_against_concurrent_mutation(self):
        """No se puede editar ni reservar un subpaso mientras la línea o un subpaso estén running."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {})
            session_id = str(created["id"])

            session = db.store["workshop_sessions"][0]
            session["status"] = "running"

            with pytest.raises(WorkshopConflict, match="La línea está trabajando"):
                patch_substep(session_id, "context", {"edit": 1})

            with pytest.raises(WorkshopConflict, match="La línea está trabajando"):
                request_substep_run(session_id, "context")

            session["status"] = "discarded"
            with pytest.raises(WorkshopConflict, match="La sesión ya está cerrada"):
                patch_substep(session_id, "context", {"edit": 1})


# ==============================================================================
# 4. FALLO CON REINTENTO
# ==============================================================================


class TestWorkshopFailureAndRetry:
    @pytest.mark.asyncio
    async def test_step_failure_sets_error_and_failed_session_status(self):
        """Un fallo controlado deja el subpaso en 'error' y la sesión en 'failed' con progreso."""

        class FailingDummyWorkshop(BaseWorkshop):
            TYPE = WorkshopType.DAILY_STORIES
            SUBSTEPS = (
                Substep("step1", "Paso 1", GateMode.AUTO),
                Substep("step2", "Paso 2", GateMode.AUTO),
            )
            REVIEW_MODE = ReviewMode.NONE
            DESTINATIONS = ("save_draft",)

            async def step_step1(self, ctx):
                raise WorkshopStepError("Fallo de conexión simulado con Gemini")

            async def step_step2(self, ctx):
                return StepResult(payload={"ok": True})

        register_workshop(FailingDummyWorkshop)

        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {})
            session_id = str(created["id"])
            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "failed"
            assert session["stage"] == "fabrication"
            failure = session["metadata"]["failure"]
            assert failure["step_key"] == "step1"
            assert failure["position"] == 1
            assert failure["total"] == 2
            assert "Fallo de conexión simulado con Gemini" in failure["message"]

            step1 = session["substeps"][0]
            assert step1["status"] == "error"
            assert "Fallo de conexión" in step1["payload"]["error"]

    @pytest.mark.asyncio
    async def test_retry_failed_step_via_request_and_execute(self):
        """Reintentar un subpaso fallido reserva el paso y al ejecutarse recupera la línea."""
        should_fail = True

        class RetryDummyWorkshop(BaseWorkshop):
            TYPE = WorkshopType.DAILY_STORIES
            SUBSTEPS = (
                Substep("step1", "Paso 1", GateMode.AUTO),
                Substep("step2", "Paso 2", GateMode.AUTO),
            )
            REVIEW_MODE = ReviewMode.NONE
            DESTINATIONS = ("save_draft",)

            async def step_step1(self, ctx):
                nonlocal should_fail
                if should_fail:
                    raise WorkshopStepError("Error temporal")
                return StepResult(payload={"recovered": True})

            async def step_step2(self, ctx):
                return StepResult(payload={"done": True})

        register_workshop(RetryDummyWorkshop)

        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {})
            session_id = str(created["id"])
            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "failed"

            should_fail = False
            claimed = request_substep_run(session_id, "step1")
            assert claimed["status"] == "running"

            await execute_substep(session_id, "step1")

            updated = get_session(session_id)
            assert updated["status"] == "ready"
            assert "failure" not in updated["metadata"]
            assert all(s["status"] == "done" for s in updated["substeps"])


# ==============================================================================
# 5. PRESUPUESTO DE LLAMADAS POR TALLER Y POR REGENERACIÓN
# ==============================================================================


class TestCallBudget:
    @pytest.mark.asyncio
    async def test_stories_workshop_call_budget_is_one(self):
        """Stories Diarias gasta exactamente 1 llamada a Gemini (generate_story)."""
        db = _init_db(1)
        workshop = StoriesWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={"topic": "Consejo"},
            metadata={},
            payloads={},
        )

        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_brand_rules", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch("services.hermes.workshops.stories_workshop.generate_story") as mock_story,
        ):
            mock_story.return_value = MagicMock(
                frames=[
                    MagicMock(text="Corto", sticker="quiz"),
                    MagicMock(text="Corta", sticker="poll"),
                    MagicMock(text="Cta", sticker="none"),
                ],
                model_dump=lambda: {
                    "frames": [
                        {"text": "Corto", "sticker": "quiz"},
                        {"text": "Corta", "sticker": "poll"},
                        {"text": "Cta", "sticker": "none"},
                    ]
                },
            )

            res_context = await workshop.step_context(ctx)
            assert res_context.payload == {
                "lessons": [],
                "directives": [],
                "rules": [],
                "context_blocks": [],
            }
            assert mock_story.call_count == 0

            res_story = await workshop.step_story(ctx)
            assert mock_story.call_count == 1
            ctx.payloads["story"] = res_story.payload

            res_control = await workshop.step_control(ctx)
            assert mock_story.call_count == 1
            assert isinstance(res_control.issues, list)

    @pytest.mark.asyncio
    async def test_repurposing_workshop_call_budget_is_two(self):
        """Reciclaje Evergreen gasta 2 llamadas: tesis (1) + reformulación (1)."""
        db = _init_db(1)
        workshop = RepurposingWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={"source_post": "Post original con mucho valor"},
            metadata={},
            payloads={},
        )

        with (
            patch(
                "services.hermes.workshops.repurposing_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.generate_gemini_content"
            ) as mock_gemini,
            patch(
                "services.hermes.workshops.repurposing_workshop.generate_repurpose"
            ) as mock_repurpose,
            patch(
                "services.hermes.workshops.repurposing_workshop.get_supabase_admin_client",
                return_value=db,
            ),
        ):
            mock_gemini.return_value = '{"thesis": "La consistencia vence al talento"}'
            mock_piece = MagicMock()
            mock_piece.caption = "Texto reformulado con gancho"
            mock_piece.model_dump.return_value = {"caption": "Texto reformulado con gancho"}
            mock_repurpose.return_value = MagicMock(reels=[], carousels=[mock_piece])

            res_thesis = await workshop.step_thesis(ctx)
            assert mock_gemini.call_count == 1
            assert mock_repurpose.call_count == 0
            ctx.payloads["thesis"] = res_thesis.payload

            res_rep = await workshop.step_repurpose(ctx)
            assert mock_gemini.call_count == 1
            assert mock_repurpose.call_count == 1
            ctx.payloads["repurpose"] = res_rep.payload

            res_ctrl = await workshop.step_control(ctx)
            assert mock_gemini.call_count == 1
            assert mock_repurpose.call_count == 1
            assert isinstance(res_ctrl.issues, list)

    @pytest.mark.asyncio
    async def test_rapid_reaction_workshop_call_budget_is_four(self):
        """Reacción Rápida gasta 4 llamadas: extract (1), angles (1), panel (1), piece (1)."""
        db = _init_db(1)
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es", "sector": "tech", "target_audience": "devs"},
            trigger="manual",
            input={"topic": "Noticia urgente"},
            metadata={},
            payloads={},
        )

        with (
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content"
            ) as mock_gemini,
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel"
            ) as mock_panel,
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.content_formats.generate_reel"
            ) as mock_reel,
        ):
            mock_gemini.side_effect = [
                '{"excerpt": "Extracto potente"}',
                '{"angles": [{"index": 0, "angle": "A1", "format": "reel", "rationale": "r", "confidence": 0.8}, {"index": 1, "angle": "A2", "format": "carousel", "rationale": "r", "confidence": 0.8}, {"index": 2, "angle": "A3", "format": "post", "rationale": "r", "confidence": 0.8}]}',
            ]
            mock_panel.return_value = {
                "personas": [],
                "opinions": [{"index": 0, "score": 8.0, "weak": False, "votes": []}],
                "best": [{"format": "reel", "angle": "A1", "panel": {"score": 8.0}}],
            }
            mock_piece = MagicMock()
            mock_piece.caption = "Texto final del reel con gancho"
            mock_piece.model_dump.return_value = {"caption": "Texto final del reel con gancho"}
            mock_reel.return_value = mock_piece

            r_ext = await workshop.step_extract(ctx)
            ctx.payloads["extract"] = r_ext.payload
            assert mock_gemini.call_count == 1

            r_ang = await workshop.step_angles(ctx)
            ctx.payloads["angles"] = r_ang.payload
            assert mock_gemini.call_count == 2

            r_pan = await workshop.step_panel(ctx)
            ctx.payloads["panel"] = r_pan.payload
            assert mock_panel.call_count == 1

            r_pie = await workshop.step_piece(ctx)
            ctx.payloads["piece"] = r_pie.payload
            assert mock_reel.call_count == 1

    @pytest.mark.asyncio
    async def test_rapid_reaction_debate_post_uses_own_generator(self):
        """Un ángulo de tipo post usa el generador propio, no generate_reel."""
        db = _init_db(1)
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es", "sector": "tech", "target_audience": "devs"},
            trigger="manual",
            input={"topic": "Noticia urgente"},
            metadata={},
            payloads={},
        )
        ctx.payloads["extract"] = {"excerpt": "Extracto potente"}
        with (
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content"
            ) as mock_gemini,
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.content_formats.generate_reel"
            ) as mock_reel,
        ):
            mock_gemini.side_effect = [
                '{"angles": [{"angle": "A1", "format": "reel"}, {"angle": "A2", "format": "carousel"}, {"angle": "A3", "format": "post"}]}',
                '{"caption": "Post de debate con pregunta final"}',
            ]
            r_ang = await workshop.step_angles(ctx)
            ctx.payloads["angles"] = r_ang.payload
            ctx.payloads["panel"] = {
                "best": [{**a, "panel": {"score": 6.0}} for a in r_ang.payload["angles"]],
                "chosen": 2,
            }
            r_pie = await workshop.step_piece(ctx)
            assert r_pie.payload["format"] == "post"
            assert r_pie.payload["caption"] == "Post de debate con pregunta final"
            assert mock_reel.call_count == 0
            assert mock_gemini.call_count == 2

            r_ctrl = await workshop.step_control(ctx)
            assert mock_gemini.call_count == 2
            assert mock_reel.call_count == 0

    @pytest.mark.asyncio
    async def test_radar_workshop_call_budget_is_two(self):
        """Radar & Tendencias gasta 2 llamadas: búsqueda (1 grounding) + síntesis (1 recomendaciones)."""
        db = _init_db(1)
        workshop = RadarWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={
                "default_language": "es",
                "sector": "tech",
                "purpose": "educar",
                "target_audience": "devs",
            },
            trigger="manual",
            input={},
            metadata={},
            payloads={},
        )

        with (
            patch(
                "services.hermes.workshops.radar_workshop.run_niche_research_skill"
            ) as mock_research,
            patch(
                "services.hermes.workshops.radar_workshop.get_niche_insight",
                return_value={"sources": []},
            ),
            patch(
                "services.hermes.workshops.radar_workshop.reference_context",
                return_value={"status": "ok", "summary": "ref", "note": None},
            ),
            patch(
                "services.hermes.workshops.radar_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.radar_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.radar_recommendations.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.radar_workshop.record_agent_decision", return_value={}
            ),
            patch(
                "services.hermes.workshops.radar_workshop.generate_gemini_content"
            ) as mock_gemini,
        ):
            mock_research.return_value = {"regenerated": True, "brief": "Búsqueda con grounding"}
            mock_gemini.return_value = '{"recommendations": [{"title": "Usa audio en tendencia", "summary": "s", "category": "formatos", "fit": "encaja", "fit_reason": "r", "action": {"type": "context"}, "sources": []}]}'

            res_search = await workshop.step_search(ctx)
            assert mock_research.call_count == 1
            assert mock_gemini.call_count == 0
            ctx.payloads["search"] = res_search.payload

            res_synth = await workshop.step_synthesis(ctx)
            assert mock_research.call_count == 1
            assert mock_gemini.call_count == 1
            assert len(res_synth.payload["directives"]) == 1

    @pytest.mark.asyncio
    async def test_regeneration_call_budget_is_at_most_one(self):
        """Regenerar un solo slot del plan Editorial gasta exactamente 1 llamada a Gemini."""
        db = _init_db(1)
        workshop = EditorialWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={},
            metadata={},
            payloads={
                "plan": {
                    "slots": [
                        {"day": "Lunes", "topic": "Tema original", "confidence": 0.8},
                        {"day": "Miércoles", "topic": "Tema 2", "confidence": 0.9},
                    ],
                    "plan_context": {"drive_files": [], "campaign": {}},
                }
            },
            slot_index=0,
        )

        with (
            patch(
                "services.hermes.workshops.editorial_workshop.generate_gemini_content"
            ) as mock_gemini,
            patch(
                "services.hermes.workshops.editorial_workshop.build_workshop_context",
                return_value="\n\nREGLAS DEL TALLER",
            ) as mock_ctx,
            patch(
                "services.hermes.workshops.editorial_workshop.record_agent_decision",
                return_value={"id": 50},
            ),
        ):
            mock_gemini.return_value = '{"day": "Lunes", "topic": "Tema replanteado", "confidence": 0.85, "rationale": "r"}'

            res = await workshop.step_plan(ctx)
            assert mock_gemini.call_count == 1
            assert res.payload["slots"][0]["topic"] == "Tema replanteado"
            mock_ctx.assert_called_once_with(1, "editorial_planner")
            assert "REGLAS DEL TALLER" in mock_gemini.call_args.args[0]


# ==============================================================================
# 5b. CASOS LÍMITE (revisión, fase 2)
# ==============================================================================


class TestFase2EdgeCases:
    @pytest.mark.asyncio
    async def test_discard_session_rejects_dispatched(self):
        """Descartar una sesión ya enviada a su destino lanza conflicto."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"})
            db.store["workshop_sessions"][0]["status"] = "dispatched"
            with pytest.raises(WorkshopConflict):
                discard_session(str(created["id"]))

    @pytest.mark.asyncio
    async def test_discard_session_marks_status_discarded(self):
        """Descartar una sesión activa o en pausa actualiza su estado a 'discarded'."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"})
            res = discard_session(str(created["id"]))
            assert res == {"status": "discarded"}
            assert db.store["workshop_sessions"][0]["status"] == "discarded"

    @pytest.mark.asyncio
    async def test_discard_session_after_media_required_cleans_draft_posts(self):
        """Descartar tras MEDIA_REQUIRED limpia los borradores creados y no deja publicaciones huérfanas."""
        db = _init_db(
            1,
            posts=[
                {"id": 10, "status": "draft", "content": "Post 1", "instagram_account_id": 1},
                {"id": 11, "status": "draft", "content": "Post 2", "instagram_account_id": 1},
                {
                    "id": 99,
                    "status": "published",
                    "content": "Publicado previo",
                    "instagram_account_id": 1,
                },
            ],
        )
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.RAPID_REACTION.value, {"news": "Noticia"})
            db.store["workshop_sessions"][0]["metadata"] = {"post_ids": [10, 11]}
            db.store["workshop_sessions"][0]["status"] = "ready"
            res = discard_session(str(created["id"]))
            assert res == {"status": "discarded"}
            assert db.store["workshop_sessions"][0]["status"] == "discarded"
            remaining_ids = [p["id"] for p in db.store["posts"]]
            assert 10 not in remaining_ids
            assert 11 not in remaining_ids
            assert 99 in remaining_ids

    @pytest.mark.asyncio
    async def test_discard_editorial_session_in_review_retires_proposal_and_cleans_drafts(self):
        """Descartar Editorial en revisión retira su propuesta (rejected) y borra sus posts en borrador."""
        db = _init_db(
            1,
            posts=[
                {"id": 20, "status": "draft", "content": "Slot 1", "instagram_account_id": 1},
                {"id": 21, "status": "draft", "content": "Slot 2", "instagram_account_id": 1},
                {
                    "id": 99,
                    "status": "published",
                    "content": "Otro post",
                    "instagram_account_id": 1,
                },
            ],
        )
        db.store["content_proposals"].append(
            {
                "id": "prop_1",
                "account_id": 1,
                "status": "pending_approval",
                "slots": [{"post_id": 20}, {"post_id": 21}],
            }
        )
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {})
            db.store["workshop_sessions"][0]["status"] = "review"
            db.store["workshop_sessions"][0]["stage"] = "review"
            db.store["workshop_sessions"][0]["metadata"] = {
                "proposal_id": "prop_1",
                "post_ids": [20, 21],
            }
            res = discard_session(str(created["id"]))
            assert res == {"status": "discarded"}
            assert db.store["workshop_sessions"][0]["status"] == "discarded"
            proposal = db.store["content_proposals"][0]
            assert proposal["status"] == "rejected"
            assert proposal.get("resolved_at") is not None
            remaining_ids = [p["id"] for p in db.store["posts"]]
            assert 20 not in remaining_ids
            assert 21 not in remaining_ids
            assert 99 in remaining_ids

    @pytest.mark.asyncio
    async def test_discard_editorial_session_does_not_reject_already_resolved_proposal(self):
        """Descartar una sesión Editorial no modifica una propuesta que ya estaba aprobada."""
        db = _init_db(
            1,
            posts=[
                {
                    "id": 30,
                    "status": "scheduled",
                    "content": "Slot ya programado",
                    "instagram_account_id": 1,
                },
            ],
        )
        db.store["content_proposals"].append(
            {
                "id": "prop_approved",
                "account_id": 1,
                "status": "approved",
                "slots": [{"post_id": 30}],
            }
        )
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {})
            db.store["workshop_sessions"][0]["status"] = "ready"
            db.store["workshop_sessions"][0]["metadata"] = {
                "proposal_id": "prop_approved",
                "post_ids": [30],
            }
            res = discard_session(str(created["id"]))
            assert res == {"status": "discarded"}
            assert db.store["workshop_sessions"][0]["status"] == "discarded"
            assert db.store["content_proposals"][0]["status"] == "approved"
            assert len(db.store["posts"]) == 1

    @pytest.mark.asyncio
    async def test_discard_during_last_step_of_scheduled_stories_does_not_create_drafts_or_store(
        self,
    ):
        """Si la sesión de Stories programada se descarta durante el último paso (control),
        run_line no pasa a stored ni crea borradores en posts."""
        db = _init_db(1, studio_autorun={"daily_stories": True})
        db.store["instagram_accounts"][0]["user_id"] = "user-1"
        clean_frames = [
            {"index": 1, "text": "Gancho limpio", "sticker": "quiz"},
            {"index": 2, "text": "Contenido educativo", "sticker": "poll"},
            {"index": 3, "text": "Llamada a la acción", "sticker": "link"},
        ]
        story_obj = MagicMock(
            frames=[MagicMock(text=f["text"], sticker=f["sticker"]) for f in clean_frames],
            model_dump=lambda: {"frames": clean_frames},
        )

        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.destination_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_brand_rules", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story", return_value=story_obj
            ),
        ):
            created = create_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"}, trigger="scheduled"
            )
            session_id = str(created["id"])

            orig_step_control = StoriesWorkshop.step_control

            async def mock_step_control(self_ws, ctx):
                discard_session(session_id)
                return await orig_step_control(self_ws, ctx)

            with patch.object(StoriesWorkshop, "step_control", mock_step_control):
                await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert session["stage"] != "destination"
            assert len(db.store["posts"]) == 0
            assert "post_ids" not in (session.get("metadata") or {})

    @pytest.mark.asyncio
    async def test_discard_during_editorial_produce_retires_proposal_and_cleans_drafts(self):
        """Descartar durante el paso 'produce' del Editorial retira la propuesta creada y no deja borradores."""
        db = _init_db(1)
        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
                return_value=db,
            ),
        ):
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {})
            session_id = str(created["id"])

            for s in db.store["workshop_substeps"]:
                if s["step_key"] in ("context", "plan", "panel"):
                    s["status"] = "done"
                    if s["step_key"] == "panel":
                        s["payload"] = {
                            "slots": [
                                {
                                    "day": "Lunes",
                                    "topic": "Tema 1",
                                    "pillar": "Edu",
                                    "content_type": "post",
                                }
                            ]
                        }

            async def mock_run_session(*args, **kwargs):
                db.store["posts"].append(
                    {"id": 55, "status": "draft", "content": "Post slot", "instagram_account_id": 1}
                )
                db.store["content_proposals"].append(
                    {
                        "id": "prop_during_run",
                        "account_id": 1,
                        "status": "pending_approval",
                        "slots": [{"post_id": 55, "day": "Lunes", "topic": "Tema 1"}],
                    }
                )
                discard_session(session_id)
                res = MagicMock()
                res.proposal_id = "prop_during_run"
                res.posts_drafted = 1
                res.decision_ids = []
                res.error = None
                return res

            with (
                patch("services.hermes.workshops.editorial_workshop.run_session", mock_run_session),
                patch(
                    "services.hermes.workshops.editorial_workshop._load_proposal_slots",
                    return_value=[{"post_id": 55, "day": "Lunes", "topic": "Tema 1"}],
                ),
            ):
                await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert session["stage"] != "review"
            proposal = next(
                p for p in db.store["content_proposals"] if p["id"] == "prop_during_run"
            )
            assert proposal["status"] == "rejected"
            assert not any(p["id"] == 55 for p in db.store["posts"])

    @pytest.mark.asyncio
    async def test_discard_during_editorial_produce_in_execute_substep_retires_proposal(self):
        """execute_substep sobre 'produce' de Editorial retira la propuesta si se descarta en marcha."""
        db = _init_db(1)
        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
                return_value=db,
            ),
        ):
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {})
            session_id = str(created["id"])
            for s in db.store["workshop_substeps"]:
                if s["step_key"] == "panel":
                    s["payload"] = {
                        "slots": [
                            {
                                "day": "Martes",
                                "topic": "Tema 2",
                                "pillar": "Edu",
                                "content_type": "post",
                            }
                        ]
                    }

            async def mock_run_session(*args, **kwargs):
                db.store["posts"].append(
                    {"id": 77, "status": "draft", "content": "Post 77", "instagram_account_id": 1}
                )
                db.store["content_proposals"].append(
                    {
                        "id": "prop_substep_run",
                        "account_id": 1,
                        "status": "pending_approval",
                        "slots": [{"post_id": 77, "day": "Martes", "topic": "Tema 2"}],
                    }
                )
                discard_session(session_id)
                res = MagicMock()
                res.proposal_id = "prop_substep_run"
                res.posts_drafted = 1
                res.decision_ids = []
                res.error = None
                return res

            with (
                patch("services.hermes.workshops.editorial_workshop.run_session", mock_run_session),
                patch(
                    "services.hermes.workshops.editorial_workshop._load_proposal_slots",
                    return_value=[{"post_id": 77, "day": "Martes", "topic": "Tema 2"}],
                ),
            ):
                await execute_substep(session_id, "produce")

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert session["stage"] != "review"
            proposal = next(
                p for p in db.store["content_proposals"] if p["id"] == "prop_substep_run"
            )
            assert proposal["status"] == "rejected"
            assert not any(p["id"] == 77 for p in db.store["posts"])

    @pytest.mark.asyncio
    async def test_execute_does_not_overwrite_discarded_with_failed_on_error(self):
        """Si un paso falla después de descartarse la sesión, _execute no pisa 'discarded' con 'failed'."""
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"})
            session_id = str(created["id"])

            async def mock_step_context(self_ws, ctx):
                discard_session(session_id)
                raise WorkshopStepError("Fallo de API")

            with patch.object(StoriesWorkshop, "step_context", mock_step_context):
                await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert "failure" not in (session.get("metadata") or {})

    @pytest.mark.asyncio
    async def test_discard_between_check_and_write_in_finish_stored_cleans_drafts(self):
        """Si la sesión se descarta entre el check y la escritura de 'stored', el update condicionado no afecta filas y limpia los borradores."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.destination_service.get_supabase_admin_client",
                return_value=db,
            ),
        ):
            created = create_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Stories"}, trigger="scheduled"
            )
            session_id = str(created["id"])
            clean_story_frames = [
                {"index": 1, "text": "Frame 1", "layout": "full", "media_suggestion": "foto"}
            ]
            for s in db.store["workshop_substeps"]:
                if s["step_key"] in ("context", "story"):
                    s["status"] = "done"
                    if s["step_key"] == "story":
                        s["payload"] = {"frames": clean_story_frames}

            def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                if fields.get("status") == "stored":
                    discard_session(session_id)
                return orig_update(
                    session, *args, not_status=not_status, expected_status=expected_status, **fields
                )

            with (
                patch.object(
                    StoriesWorkshop,
                    "step_control",
                    AsyncMock(return_value=StepResult(payload={}, issues=[])),
                ),
                patch(
                    "services.hermes.workshops.workshop_service._update_session",
                    side_effect=hook_update,
                ),
            ):
                await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert not any(p.get("status") == "draft" for p in db.store["posts"])

    @pytest.mark.asyncio
    async def test_discard_between_check_and_write_in_pause(self):
        """Si la sesión se descarta justo antes de escribir 'paused', el update condicionado no sobreescribe 'discarded'."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {})
            session_id = str(created["id"])
            for s in db.store["workshop_substeps"]:
                if s["step_key"] == "context":
                    s["status"] = "done"

            def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                if fields.get("status") == "paused":
                    discard_session(session_id)
                return orig_update(
                    session, *args, not_status=not_status, expected_status=expected_status, **fields
                )

            with (
                patch.object(
                    EditorialWorkshop,
                    "step_plan",
                    AsyncMock(return_value=StepResult(payload={"plan": []})),
                ),
                patch(
                    "services.hermes.workshops.workshop_service._update_session",
                    side_effect=hook_update,
                ),
            ):
                await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert "gate" not in (session.get("metadata") or {})

    @pytest.mark.asyncio
    async def test_discard_between_check_and_write_in_finish_review(self):
        """Si la sesión se descarta justo antes de escribir 'review', no pasa a 'review'."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {})
            session_id = str(created["id"])
            for s in db.store["workshop_substeps"]:
                s["status"] = "done"

            def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                if fields.get("status") == "review":
                    discard_session(session_id)
                return orig_update(
                    session, *args, not_status=not_status, expected_status=expected_status, **fields
                )

            with patch(
                "services.hermes.workshops.workshop_service._update_session",
                side_effect=hook_update,
            ):
                await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert session["stage"] != "review"

    @pytest.mark.asyncio
    async def test_discard_between_check_and_write_in_execute_error(self):
        """Si la sesión se descarta justo antes de escribir 'failed', no pasa a 'failed' ni guarda failure."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"})
            session_id = str(created["id"])

            def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                if fields.get("status") == "failed":
                    discard_session(session_id)
                return orig_update(
                    session, *args, not_status=not_status, expected_status=expected_status, **fields
                )

            with (
                patch.object(
                    StoriesWorkshop,
                    "step_context",
                    AsyncMock(side_effect=WorkshopStepError("Error simulado")),
                ),
                patch(
                    "services.hermes.workshops.workshop_service._update_session",
                    side_effect=hook_update,
                ),
            ):
                await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert "failure" not in (session.get("metadata") or {})

    @pytest.mark.asyncio
    async def test_discard_closes_session_before_cleaning(self):
        """Descartar cierra la sesión antes de limpiar: una línea que escriba `stored`
        entre medias falla y limpia sus borradores, no los deja huérfanos."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_clean = ws_mod._clean_session_resources
        status_at_clean: List[str] = []

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"}, trigger="scheduled"
            )
            session_id = str(created["id"])

            def hook_clean(session):
                status_at_clean.append(ws_mod._load_session(session_id)["status"])
                # La línea intenta pasar a almacén con sus borradores recién creados
                stored = ws_mod._update_session(
                    {"id": session["id"]},
                    not_status="discarded",
                    status="stored",
                    metadata={"post_ids": [99]},
                )
                assert stored is False
                return orig_clean(session)

            with patch(
                "services.hermes.workshops.workshop_service._clean_session_resources",
                side_effect=hook_clean,
            ):
                discard_session(session_id)

            assert status_at_clean == ["discarded"]
            assert get_session(session_id)["status"] == "discarded"

    @pytest.mark.asyncio
    async def test_discard_already_dispatched_between_read_and_write_returns_409(self):
        """Si la sesión se despacha entre la lectura y el cierre, descartar da 409 y no la marca descartada."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"}, status="stored"
            )
            session_id = str(created["id"])

            def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                if fields.get("status") == "discarded":
                    db.store["workshop_sessions"][0]["status"] = "dispatched"
                return orig_update(
                    session, *args, not_status=not_status, expected_status=expected_status, **fields
                )

            with patch(
                "services.hermes.workshops.workshop_service._update_session",
                side_effect=hook_update,
            ):
                with pytest.raises(WorkshopConflict):
                    discard_session(session_id)

            assert get_session(session_id)["status"] == "dispatched"

    @pytest.mark.asyncio
    async def test_discard_between_read_and_write_in_continue_session(self):
        """Un descarte entre la lectura y la escritura de "Continuar" no se deshace: 409."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            for status in ("paused", "review", "queued"):
                created = create_session(
                    1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"}, status=status
                )
                session_id = str(created["id"])

                def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                    if expected_status is not None:
                        discard_session(session_id)  # noqa: B023 (solo corre en esta iteración)
                    return orig_update(
                        session,
                        *args,
                        not_status=not_status,
                        expected_status=expected_status,
                        **fields,
                    )

                with patch(
                    "services.hermes.workshops.workshop_service._update_session",
                    side_effect=hook_update,
                ):
                    with pytest.raises(WorkshopConflict):
                        continue_session(session_id)

                assert get_session(session_id)["status"] == "discarded"

    @pytest.mark.asyncio
    async def test_discard_between_read_and_write_in_request_substep_run(self):
        """Un descarte mientras se reserva una regeneración no vuelve a `running` la
        sesión: 409 y el subpaso recupera su estado."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"}, status="review"
            )
            session_id = str(created["id"])
            for s in db.store["workshop_substeps"]:
                s["status"] = "done"

            def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                if expected_status is not None:
                    discard_session(session_id)
                return orig_update(
                    session, *args, not_status=not_status, expected_status=expected_status, **fields
                )

            with patch(
                "services.hermes.workshops.workshop_service._update_session",
                side_effect=hook_update,
            ):
                with pytest.raises(WorkshopConflict):
                    request_substep_run(session_id, "story")

            session = get_session(session_id)
            assert session["status"] == "discarded"
            assert (
                next(s for s in session["substeps"] if s["step_key"] == "story")["status"] == "done"
            )

    @pytest.mark.asyncio
    async def test_discard_between_read_and_write_in_continue_session_keeps_substeps(self):
        """Un "Continuar" que llega tarde a una sesión descartada no toca sus subpasos."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"}, status="paused"
            )
            session_id = str(created["id"])
            story = next(s for s in db.store["workshop_substeps"] if s["step_key"] == "story")
            story.update(status="review", payload={"gate_reason": "Revisa"})

            def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                if expected_status is not None:
                    discard_session(session_id)
                return orig_update(
                    session, *args, not_status=not_status, expected_status=expected_status, **fields
                )

            with patch(
                "services.hermes.workshops.workshop_service._update_session",
                side_effect=hook_update,
            ):
                with pytest.raises(WorkshopConflict):
                    continue_session(session_id, {"chosen": 1})

            assert story["status"] == "review"
            assert "chosen" not in story["payload"]

    @pytest.mark.asyncio
    async def test_discard_between_read_and_write_in_patch_substep(self):
        """Editar un subpaso de una sesión descartada entretanto: 409 y nada cambia."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            for with_forward_steps in (True, False):
                created = create_session(
                    1, WorkshopType.DAILY_STORIES.value, {"topic": "Tema"}, status="ready"
                )
                session_id = str(created["id"])
                own = [
                    s for s in db.store["workshop_substeps"] if str(s["session_id"]) == session_id
                ]
                for s in own:
                    s["status"] = (
                        "done" if with_forward_steps or s["step_key"] == "context" else "pending"
                    )

                def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                    if expected_status is not None:
                        discard_session(session_id)  # noqa: B023 (solo corre en esta iteración)
                    return orig_update(
                        session,
                        *args,
                        not_status=not_status,
                        expected_status=expected_status,
                        **fields,
                    )

                with patch(
                    "services.hermes.workshops.workshop_service._update_session",
                    side_effect=hook_update,
                ):
                    with pytest.raises(WorkshopConflict):
                        patch_substep(session_id, "context", {"custom_context": "x"})

                assert get_session(session_id)["status"] == "discarded"
                context = next(s for s in own if s["step_key"] == "context")
                assert "edited" not in (context.get("payload") or {})
                assert all(s["status"] != "review" for s in own)

    @pytest.mark.asyncio
    async def test_discard_after_regeneration_does_not_resume_line(self):
        """Si la sesión se descarta tras regenerar el subpaso, no se marca hecho ni sigue la línea."""
        db = _init_db(1)
        import services.hermes.workshops.workshop_service as ws_mod

        orig_update = ws_mod._update_session

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(
                1,
                WorkshopType.DAILY_STORIES.value,
                {"topic": "Tema"},
                metadata={"regen": {"step_key": "story", "status": "done", "stale": False}},
            )
            session_id = str(created["id"])
            story = next(s for s in db.store["workshop_substeps"] if s["step_key"] == "story")
            story["status"] = "running"

            def hook_update(session, *args, not_status=None, expected_status=None, **fields):
                if not_status == "discarded" and "status" not in fields:
                    discard_session(session_id)
                return orig_update(
                    session, *args, not_status=not_status, expected_status=expected_status, **fields
                )

            with (
                patch(
                    "services.hermes.workshops.workshop_service._update_session",
                    side_effect=hook_update,
                ),
                patch.object(ws_mod, "_execute", AsyncMock(return_value=StepResult(payload={}))),
                patch.object(ws_mod, "run_line", AsyncMock()) as run_line_mock,
            ):
                await execute_substep(session_id, "story")

            assert get_session(session_id)["status"] == "discarded"
            assert story["status"] == "running"
            run_line_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_discard_radar_during_auto_dispatch_discards_its_pending_recommendations(self):
        """Un Radar descartado mientras termina retira sus recomendaciones pendientes (AD-18);
        las de otras sesiones y las que el usuario ya aprobó no se tocan."""
        db = _init_db(1)
        orig_dispatch = RadarWorkshop.auto_dispatch

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(1, WorkshopType.RADAR_INTELLIGENCE.value, {})
            session_id = str(created["id"])
            for s in db.store["workshop_substeps"]:
                s["status"] = "done"
            db.store["account_performance_insights"].extend(
                [
                    {
                        "id": 500,
                        "account_id": 1,
                        "insight_type": "algorithm_directive",
                        "insight_key": "otra",
                        "status": "pending",
                        "metrics_payload": {"session_id": "otra-sesion"},
                    },
                    {
                        "id": 501,
                        "account_id": 1,
                        "insight_type": "algorithm_directive",
                        "insight_key": "propia",
                        "status": "pending",
                        "metrics_payload": {"session_id": session_id},
                    },
                    {
                        "id": 502,
                        "account_id": 1,
                        "insight_type": "algorithm_directive",
                        "insight_key": "aprobada",
                        "status": "approved",
                        "metrics_payload": {"session_id": session_id},
                    },
                ]
            )

            async def dispatch_then_discard(self, ctx):
                result = await orig_dispatch(self, ctx)
                discard_session(session_id)
                return result

            with patch.object(RadarWorkshop, "auto_dispatch", dispatch_then_discard):
                await run_line(session_id)

            assert get_session(session_id)["status"] == "discarded"
        status = {r["insight_key"]: r["status"] for r in db.store["account_performance_insights"]}
        assert status == {"otra": "pending", "propia": "discarded", "aprobada": "approved"}

    @pytest.mark.asyncio
    async def test_stories_control_flags_empty_frames(self):
        """Una secuencia sin frames genera incidencia de control."""
        workshop = StoriesWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es", "banned_phrases": []},
            trigger="manual",
            input={},
            metadata={},
            payloads={"story": {}},
        )
        res = await workshop.step_control(ctx)
        assert "La secuencia no tiene frames" in res.issues

    @pytest.mark.asyncio
    async def test_rapid_control_flags_unsourced_numbers(self):
        """Cifras sin fuente citada en Reacción Rápida generan incidencia."""
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es", "banned_phrases": []},
            trigger="manual",
            input={},
            metadata={},
            payloads={"piece": {"caption": "Las ventas crecieron un 35% el último trimestre"}},
        )
        res = await workshop.step_control(ctx)
        assert "Cifras sin fuente citada" in res.issues

    @pytest.mark.asyncio
    async def test_stories_control_flags_long_frame_and_no_sticker(self):
        """Un frame de más de 20 palabras y ninguno con sticker generan incidencias."""
        workshop = StoriesWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es", "banned_phrases": []},
            trigger="manual",
            input={},
            metadata={},
            payloads={
                "story": {
                    "story": {
                        "frames": [
                            {"index": 1, "text": " ".join(["palabra"] * 25), "sticker": "none"},
                            {"index": 2, "text": "Segunda frase", "sticker": "none"},
                        ]
                    }
                }
            },
        )
        res = await workshop.step_control(ctx)
        assert any("demasiado largo" in i for i in res.issues)
        assert any("sticker" in i for i in res.issues)

    @pytest.mark.asyncio
    async def test_repurposing_control_flags_recent_overlap(self):
        """Solapar con un post publicado en los últimos 20 días genera canibalización."""
        db = _init_db(
            1,
            posts=[
                {
                    "id": 9,
                    "instagram_account_id": 1,
                    "content": "Consistencia diaria gana a la constancia cuando publicas",
                    "status": "published",
                    "publication_date": (
                        datetime.now(timezone.utc) - timedelta(days=5)
                    ).isoformat(),
                }
            ],
        )
        workshop = RepurposingWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es", "banned_phrases": []},
            trigger="manual",
            input={},
            metadata={},
            payloads={
                "repurpose": {
                    "caption": "La consistencia diaria gana a la constancia cuando publicas"
                }
            },
        )
        with patch(
            "services.hermes.workshops.repurposing_workshop.get_supabase_admin_client",
            return_value=db,
        ):
            res = await workshop.step_control(ctx)
        assert any("Canibalización" in i for i in res.issues)

    @pytest.mark.asyncio
    async def test_radar_auto_dispatch_applies_nothing(self):
        """El destino automático del Radar no guarda ni aplica nada: las recomendaciones
        ya esperan pendientes en la bandeja desde la síntesis (AD-18)."""
        db = _init_db(1)
        workshop = RadarWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={},
            metadata={},
            payloads={
                "synthesis": {
                    "directives": [
                        {
                            "title": "Usa audio en tendencia",
                            "summary": "s",
                            "sources": ["https://x.com"],
                        }
                    ]
                }
            },
        )
        with patch(
            "services.hermes.workshops.radar_workshop.get_supabase_admin_client", return_value=db
        ):
            result = await workshop.auto_dispatch(ctx)
        assert result == "dispatched"
        assert db.store["account_performance_insights"] == []


# ==============================================================================
# 6. PANEL DE AUDIENCIA
# ==============================================================================


class TestAudiencePanel:
    @pytest.mark.asyncio
    async def test_run_audience_panel_aggregates_scores_and_detects_weak(self):
        """Agrega opiniones de 3 personas por candidato y marca weak < 5.0."""
        account = {"target_audience": "Diseñadores UX", "sector": "Diseño"}
        candidates = [
            {"topic": "Figma tricks"},
            {"topic": "Cómo cobrar a clientes"},
        ]

        fake_response = {
            "personas": [
                {"name": "Ana", "profile": "Junior"},
                {"name": "Carlos", "profile": "Senior"},
                {"name": "Beatriz", "profile": "Freelance"},
            ],
            "votes": [
                {"index": 0, "persona": "Ana", "score": 8, "comment": "Muy útil"},
                {"index": 0, "persona": "Carlos", "score": 9, "comment": "Buen nivel"},
                {"index": 0, "persona": "Beatriz", "score": 7, "comment": "Lo guardo"},
                {"index": 1, "persona": "Ana", "score": 4, "comment": "Demasiado básico"},
                {"index": 1, "persona": "Carlos", "score": 3, "comment": "Visto mil veces"},
                {"index": 1, "persona": "Beatriz", "score": 5, "comment": "Pasable"},
            ],
        }

        with patch(
            "services.hermes.workshops.audience_panel.generate_gemini_content"
        ) as mock_gemini:
            mock_gemini.return_value = json.dumps(fake_response)

            res = await run_audience_panel(account, candidates)

            assert len(res["personas"]) == 3
            opinions = res["opinions"]
            assert len(opinions) == 2

            assert opinions[0]["score"] == 8.0
            assert opinions[0]["weak"] is False
            assert len(opinions[0]["votes"]) == 3

            assert opinions[1]["score"] == 4.0
            assert opinions[1]["weak"] is True

    @pytest.mark.asyncio
    async def test_run_audience_panel_empty_candidates_zero_calls(self):
        """Con 0 candidatos no realiza ninguna llamada a Gemini."""
        with patch(
            "services.hermes.workshops.audience_panel.generate_gemini_content"
        ) as mock_gemini:
            res = await run_audience_panel({"sector": "test"}, [])
            assert res == {"personas": [], "opinions": []}
            assert mock_gemini.call_count == 0

    def test_panel_summary_formatting(self):
        """panel_summary genera el formato legible en una línea o mensaje por defecto."""
        opinion = {
            "score": 7.5,
            "votes": [{"comment": "Me gusta el gancho"}, {"comment": "Muy visual"}],
        }
        assert panel_summary(opinion) == "Panel 7.5/10: Me gusta el gancho / Muy visual"
        assert panel_summary({}) == "Sin opinión del panel."
        assert panel_summary({"score": None}) == "Sin opinión del panel."

    @pytest.mark.asyncio
    async def test_run_audience_panel_raises_on_unparseable_response(self):
        """Si Gemini devuelve contenido corrupto o no JSON, lanza WorkshopStepError."""
        with patch(
            "services.hermes.workshops.audience_panel.generate_gemini_content",
            return_value="no-json",
        ):
            with pytest.raises(
                WorkshopStepError, match="El panel de audiencia devolvió una respuesta ilegible"
            ):
                await run_audience_panel({"sector": "tech"}, [{"topic": "t"}])


# ==============================================================================
# 7. EJEMPLOS DE REFERENCIA
# ==============================================================================


class TestReferenceExamples:
    def test_get_reference_examples_filters_collabs_and_ranks_outliers(self):
        """Excluye colaboraciones, otros formatos y posts de hace > 90 días; solo
        devuelve outliers (múltiplo ≥ 1.5) ordenados descendente."""
        recent = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        old = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()

        def _post(post_id, content, impressions, post_type="reel", collab=False, date=recent):
            return {
                "id": post_id,
                "instagram_account_id": 10,
                "status": "published",
                "is_collaboration": collab,
                "post_type": post_type,
                "publication_date": date,
                "content": content,
                "post_performance": {"impressions": impressions},
            }

        posts = [
            _post(1, "Gancho Reel Normal\nCuerpo del post...", 200),
            _post(2, "Gancho Viral\nEste reel explotó en visitas...", 1000),
            _post(3, "Colaboración con marca\nTexto...", 5000, collab=True),
            _post(4, "Carrusel de prueba\nTexto...", 3000, post_type="carousel"),
            _post(5, "Gancho Reel Modesto\nTexto...", 100),
            _post(6, "Gancho Bueno\nTexto...", 600),
            _post(7, "Gancho Antiguo\nTexto...", 9000, date=old),
        ]

        db = _init_db(10, posts=posts)
        with patch(
            "services.hermes.workshops.reference_examples.get_supabase_admin_client",
            return_value=db,
        ):
            examples = get_reference_examples(10, "reel", limit=3)

        # Mediana de los reels propios recientes [100, 200, 600, 1000] = 400
        assert [e["id"] for e in examples] == [2, 6]
        assert examples[0]["hook"] == "Gancho Viral"
        assert examples[0]["outlier_multiple"] == 2.5
        assert examples[1]["outlier_multiple"] == 1.5

    def test_get_reference_examples_normalizes_synced_post_types(self):
        """Los posts sincronizados traen post_type IMAGE/VIDEO/CAROUSEL_ALBUM y
        content_format nulo; se normalizan a post/reel/carousel."""
        recent = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()

        def _post(post_id, impressions, post_type, content_format=None):
            return {
                "id": post_id,
                "instagram_account_id": 10,
                "status": "published",
                "is_collaboration": False,
                "post_type": post_type,
                "content_format": content_format,
                "publication_date": recent,
                "content": f"Gancho {post_id}\nTexto",
                "post_performance": {"impressions": impressions},
            }

        posts = [
            _post(1, 100, "VIDEO"),
            _post(2, 200, "VIDEO"),
            _post(3, 900, "VIDEO"),
            _post(4, 5000, "CAROUSEL_ALBUM"),
            _post(5, 100, "CAROUSEL_ALBUM"),
            _post(6, 100, "CAROUSEL_ALBUM"),
            _post(7, 9000, "IMAGE", content_format="reel"),
        ]
        db = _init_db(10, posts=posts)
        with patch(
            "services.hermes.workshops.reference_examples.get_supabase_admin_client",
            return_value=db,
        ):
            reels = get_reference_examples(10, "reel")
            carousels = get_reference_examples(10, "carousel")

        # content_format manda sobre post_type: el 7 cuenta como reel
        assert [e["id"] for e in reels] == [7, 3]
        assert [e["id"] for e in carousels] == [4]

    def test_get_reference_examples_zero_impressions_returns_empty(self):
        """Si no hay impresiones o la mediana es <= 0, devuelve lista vacía."""
        posts = [
            {
                "id": 1,
                "instagram_account_id": 10,
                "status": "published",
                "is_collaboration": False,
                "post_type": "reel",
                "content": "Texto",
                "post_performance": {"impressions": 0},
            }
        ]
        db = _init_db(10, posts=posts)
        with patch(
            "services.hermes.workshops.reference_examples.get_supabase_admin_client",
            return_value=db,
        ):
            assert get_reference_examples(10, "reel") == []

    @pytest.mark.asyncio
    async def test_workshops_request_reference_examples_for_target_format(self):
        """Editorial pide reel/carousel/post; Reacción Rápida el formato elegido y
        Reciclaje el formato de destino en el subpaso repurpose."""
        calls = []

        def _examples(account_id, content_format, limit=3):
            calls.append((account_id, content_format))
            return []

        editorial_plan = MagicMock()
        editorial_plan.plan = {"slots": [{}]}
        editorial_plan.plan_context = {}
        editorial_plan.decision_ids = []
        editorial_plan.error = None

        editorial_ctx = _rr_ctx()
        with (
            patch(
                "services.hermes.workshops.editorial_workshop.run_session",
                return_value=editorial_plan,
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.get_reference_examples",
                side_effect=_examples,
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.get_reference_examples",
                side_effect=_examples,
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.content_formats.generate_carousel",
                AsyncMock(return_value=_piece_mock()),
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.get_reference_examples",
                side_effect=_examples,
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.generate_repurpose",
                AsyncMock(return_value=MagicMock(reels=[], carousels=[_piece_mock()])),
            ),
        ):
            await EditorialWorkshop().step_plan(editorial_ctx)
            await RapidReactionWorkshop().step_piece(
                _rr_ctx(panel={"best": [{"format": "carousel", "angle": "A2"}]})
            )
            await RepurposingWorkshop().step_repurpose(
                _rr_ctx(thesis={"thesis": "Tesis"}, original_post_type="carousel")
            )
            await RepurposingWorkshop().step_repurpose(
                _rr_ctx(thesis={"thesis": "Tesis"}, original_post_type="reel")
            )

        assert calls == [
            (1, "reel"),
            (1, "carousel"),
            (1, "post"),
            (1, "carousel"),
            (1, "carousel"),
            (1, "carousel"),
        ]


# ==============================================================================
# 8. EDITORIAL PROGRAMADO NO SE PARA EN EL PLAN
# ==============================================================================


class TestEditorialScheduled:
    def test_gate_for_panel_differs_by_trigger(self):
        """El subpaso panel es REVIEW en ejecución manual pero AUTO en ejecución programada (scheduled)."""
        workshop = EditorialWorkshop()
        ctx_manual = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={},
            trigger="manual",
            input={},
            metadata={},
            payloads={},
        )
        ctx_scheduled = WorkshopContext(
            session_id="s2",
            account_id=1,
            account={},
            trigger="scheduled",
            input={},
            metadata={},
            payloads={},
        )

        assert workshop.gate_for("panel", ctx_manual) == GateMode.REVIEW
        assert workshop.gate_for("panel", ctx_scheduled) == GateMode.AUTO

    @pytest.mark.asyncio
    async def test_scheduled_editorial_runs_through_plan_to_review_room(self):
        """Editorial con trigger='scheduled' no se detiene en el plan y llega hasta la Sala de revisión."""
        db = _init_db(1)

        plan_slots = [
            {
                "day": "Lunes",
                "topic": "Tema Lunes",
                "pillar": "Educación",
                "content_type": "carousel",
                "confidence": 0.85,
            }
        ]

        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.get_active_brand_rules",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.get_reference_examples",
                return_value=[],
            ),
            patch("services.hermes.workshops.editorial_workshop.run_session") as mock_session,
            patch("services.hermes.workshops.editorial_workshop.run_audience_panel") as mock_panel,
        ):
            plan_res = MagicMock()
            plan_res.plan = {"slots": plan_slots}
            plan_res.plan_context = {"drive_files": []}
            plan_res.decision_ids = [1]
            plan_res.error = None

            produce_res = MagicMock()
            produce_res.proposal_id = "prop-123"
            produce_res.posts_drafted = 1
            produce_res.decision_ids = [2]
            produce_res.error = None

            mock_session.side_effect = [plan_res, produce_res]

            mock_panel.return_value = {
                "personas": [],
                "opinions": [{"index": 0, "score": 8.0, "weak": False, "votes": []}],
            }

            db.store["content_proposals"] = [
                {"id": "prop-123", "slots": [{"day": "Lunes", "post_id": 99}]}
            ]
            db.store["posts"] = [
                {
                    "id": 99,
                    "instagram_account_id": 1,
                    "content": "Gancho potente para captar atencion sin ningun dealbreaker.\nCuerpo del post informativo.",
                    "post_type": "carousel",
                    "scheduled_at": "2026-10-26T10:00:00Z",
                }
            ]

            created = create_session(
                1, WorkshopType.EDITORIAL_PLANNER.value, {}, trigger="scheduled"
            )
            session_id = str(created["id"])

            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "review"
            assert session["stage"] == "review"

            substeps = {s["step_key"]: s["status"] for s in session["substeps"]}
            assert substeps["context"] == "done"
            assert substeps["plan"] == "done"
            assert substeps["panel"] == "done"
            assert substeps["produce"] == "done"
            assert substeps["control"] == "done"


class TestEditorialProduceIdempotency:
    def _ctx(
        self, topic: str, metadata: Dict[str, Any], regenerating: bool = False
    ) -> WorkshopContext:
        return WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={},
            metadata=metadata,
            payloads={
                "plan": {"plan_context": {"drive_files": []}},
                "panel": {"slots": [{"day": "Lunes", "topic": topic, "panel": {"score": 8.0}}]},
            },
            regenerating=regenerating,
        )

    def _produce_result(self, proposal_id: str) -> MagicMock:
        res = MagicMock()
        res.proposal_id = proposal_id
        res.posts_drafted = 1
        res.decision_ids = [7]
        res.error = None
        return res

    def _db(self) -> WorkshopFakeSupabase:
        db = _init_db(1, posts=[{"id": 99, "status": "draft", "instagram_account_id": 1}])
        db.store["content_proposals"] = [
            {
                "id": "prop-old",
                "status": "pending_approval",
                "slots": [{"day": "Lunes", "post_id": 99}],
            },
            {
                "id": "prop-new",
                "status": "pending_approval",
                "slots": [{"day": "Lunes", "post_id": 100}],
            },
        ]
        return db

    @pytest.mark.asyncio
    async def test_produce_reuses_proposal_when_plan_is_unchanged(self):
        """Re-ejecutar `produce` con el mismo plan reutiliza la propuesta de la sesión."""
        db = self._db()
        workshop = EditorialWorkshop()

        with (
            patch(
                "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch("services.hermes.workshops.editorial_workshop.run_session") as mock_session,
        ):
            mock_session.return_value = self._produce_result("prop-old")
            first = await workshop.step_produce(self._ctx("Tema", {}))
            again = await workshop.step_produce(
                self._ctx("Tema", {"proposal_id": "prop-old", **first.metadata})
            )

        assert mock_session.call_count == 1
        assert again.payload["proposal_id"] == "prop-old"
        assert db.store["content_proposals"][0]["status"] == "pending_approval"

    @pytest.mark.asyncio
    async def test_produce_redoes_proposal_when_plan_changed(self):
        """Si el plan cambió tras producir, se retira la propuesta anterior y se produce otra."""
        db = self._db()
        workshop = EditorialWorkshop()

        with (
            patch(
                "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch("services.hermes.workshops.editorial_workshop.run_session") as mock_session,
        ):
            mock_session.side_effect = [
                self._produce_result("prop-old"),
                self._produce_result("prop-new"),
            ]
            first = await workshop.step_produce(self._ctx("Tema", {}))
            redone = await workshop.step_produce(
                self._ctx("Tema editado", {"proposal_id": "prop-old", **first.metadata})
            )

        assert mock_session.call_count == 2
        assert mock_session.call_args.kwargs["plan"][0]["topic"] == "Tema editado"
        assert redone.metadata["proposal_id"] == "prop-new"
        assert redone.metadata["produced_plan"] != first.metadata["produced_plan"]
        assert db.store["content_proposals"][0]["status"] == "rejected"
        assert db.store["posts"] == []

    @pytest.mark.asyncio
    async def test_produce_regeneration_redoes_proposal_with_same_plan(self):
        """Regenerar `produce` entero rehace la propuesta aunque el plan no haya cambiado."""
        db = self._db()
        workshop = EditorialWorkshop()

        with (
            patch(
                "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch("services.hermes.workshops.editorial_workshop.run_session") as mock_session,
        ):
            mock_session.side_effect = [
                self._produce_result("prop-old"),
                self._produce_result("prop-new"),
            ]
            first = await workshop.step_produce(self._ctx("Tema", {}))
            redone = await workshop.step_produce(
                self._ctx("Tema", {"proposal_id": "prop-old", **first.metadata}, regenerating=True)
            )

        assert mock_session.call_count == 2
        assert redone.metadata["proposal_id"] == "prop-new"
        assert db.store["content_proposals"][0]["status"] == "rejected"


class TestWorkshopRegistry:
    def test_all_five_workshops_are_registered(self):
        """Importar el paquete registra los 5 talleres."""
        import services.hermes.workshops as workshops_pkg

        assert set(workshops_pkg.WORKSHOPS) == {w.value for w in WorkshopType}


class TestEditorialSlotCaptionRegeneration:
    @pytest.mark.asyncio
    async def test_regenerate_slot_caption_updates_only_that_post(self):
        """Regenerar un slot de la producción (produce + slot_index) reescribe solo ese caption."""
        db = _init_db(
            1,
            posts=[
                {
                    "id": 99,
                    "status": "draft",
                    "instagram_account_id": 1,
                    "content": "Caption antiguo uno",
                },
                {
                    "id": 100,
                    "status": "draft",
                    "instagram_account_id": 1,
                    "content": "Caption antiguo dos",
                },
            ],
        )
        db.store["content_proposals"] = [
            {
                "id": "prop-1",
                "status": "pending_approval",
                "slots": [
                    {
                        "day": "Lunes",
                        "post_id": 99,
                        "caption": "Caption antiguo uno",
                        "theme": "Tema 1",
                    },
                    {
                        "day": "Martes",
                        "post_id": 100,
                        "caption": "Caption antiguo dos",
                        "theme": "Tema 2",
                    },
                ],
            }
        ]
        workshop = EditorialWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={},
            metadata={"proposal_id": "prop-1"},
            payloads={},
            regenerating=True,
            slot_index=1,
            custom_instructions="Añade humor",
        )

        with (
            patch(
                "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.build_workshop_context",
                return_value="\n\nREGLAS DEL TALLER",
            ) as mock_ctx,
            patch(
                "services.hermes.workshops.editorial_workshop.record_agent_decision",
                return_value={"id": 77},
            ) as mock_decision,
            patch(
                "services.hermes.workshops.editorial_workshop.regenerate_slot_caption",
                AsyncMock(return_value="Nuevo caption del martes"),
            ) as mock_regen,
        ):
            res = await workshop.step_produce(ctx)

        mock_ctx.assert_called_once_with(1, "editorial_planner")
        assert mock_regen.await_args.kwargs["theme"] == "Tema 2. Indicaciones: Añade humor"
        # Lo aprendido y, desde el bloque K, el perfil de la cuenta que el paso declara haber recibido
        assert mock_regen.await_args.kwargs["extra_context"].startswith(
            "\n\nREGLAS DEL TALLER\n\nPerfil de la cuenta:"
        )
        decision = mock_decision.call_args.kwargs
        assert decision["decision_type"] == "editorial_slot_caption"
        assert decision["related_post_id"] == 100
        assert decision["tool_args"]["caption"] == "Nuevo caption del martes"
        assert res.decision_ids == [77]
        proposal = db.store["content_proposals"][0]
        assert proposal["slots"][0]["caption"] == "Caption antiguo uno"
        assert proposal["slots"][1]["caption"] == "Nuevo caption del martes"
        assert db.store["posts"][1]["content"] == "Nuevo caption del martes"
        assert res.payload["proposal_id"] == "prop-1"


class TestRegenerationSkipsCache:
    @pytest.mark.asyncio
    async def test_execute_substep_runs_with_regenerating_context(self):
        """`execute_substep` fabrica con `regenerating=True`; la línea normal no."""
        seen: List[bool] = []

        class CacheDummyWorkshop(BaseWorkshop):
            TYPE = WorkshopType.DAILY_STORIES
            SUBSTEPS = (Substep("only", "Único", GateMode.AUTO),)
            REVIEW_MODE = ReviewMode.NONE
            DESTINATIONS = ("save_draft",)

            async def step_only(self, ctx):
                seen.append(ctx.regenerating)
                return StepResult(payload={})

        register_workshop(CacheDummyWorkshop)
        db = _init_db(1)
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            session_id = str(create_session(1, WorkshopType.DAILY_STORIES.value, {})["id"])
            await run_line(session_id)
            request_substep_run(session_id, "only")
            await execute_substep(session_id, "only")

        assert seen == [False, True]

    @pytest.mark.asyncio
    async def test_regenerating_story_calls_gemini_again(self):
        """Regenerar la secuencia de Stories no devuelve el resultado cacheado de `content_formats`."""
        from services import content_formats

        content_formats.clear_formats_cache()
        workshop = StoriesWorkshop()
        ctx = WorkshopContext(
            session_id="s1",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={"topic": "Consejo"},
            metadata={},
            payloads={},
        )
        response = (
            '{"frames": ['
            '{"index": 1, "role": "hook", "text": "Hola", "sticker": "poll"},'
            '{"index": 2, "role": "story", "text": "Punto", "sticker": "none"},'
            '{"index": 3, "role": "cta", "text": "Cta", "sticker": "quiz"}'
            "]}"
        )

        with (
            patch(
                "services.content_formats.resolve_strategy_mode",
                AsyncMock(return_value="personal_storyline"),
            ),
            patch(
                "services.content_formats.generate_gemini_content", AsyncMock(return_value=response)
            ) as mock_gemini,
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
        ):
            await workshop.step_story(ctx)
            await workshop.step_story(ctx)
            assert mock_gemini.call_count == 1
            ctx.regenerating = True
            await workshop.step_story(ctx)

        content_formats.clear_formats_cache()
        assert mock_gemini.call_count == 2


# ==============================================================================
# 9. PLANTA (HUB)
# ==============================================================================


class TestWorkshopHub:
    def test_get_hub_reports_state_and_autorun(self):
        """get_hub reporta todos los talleres con su estado, progreso y autorun."""
        db = _init_db(1, studio_autorun={"daily_stories": True, "editorial_planner": False})

        db.store["workshop_sessions"].append(
            {
                "id": "sess-stories",
                "account_id": 1,
                "workshop_type": WorkshopType.DAILY_STORIES.value,
                "status": "running",
                "stage": "fabrication",
                "metadata": {"progress": {"position": 2, "total": 3}},
                "updated_at": "2026-10-25T12:00:00",
            }
        )

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            hub = get_hub(1)
            assert len(hub) == len(WorkshopType)

            hub_by_type = {item["workshop_type"]: item for item in hub}

            stories = hub_by_type[WorkshopType.DAILY_STORIES.value]
            assert stories["autorun"] is True
            assert stories["state"] == "working"
            assert stories["substep_progress"] == "paso 2 de 3"

            editorial = hub_by_type[WorkshopType.EDITORIAL_PLANNER.value]
            assert editorial["autorun"] is False
            assert editorial["state"] == "idle"

    def test_stored_count_only_counts_posts_still_in_draft(self):
        """El almacén cuenta los borradores vivos: los programados o borrados salen."""
        db = _init_db(1)
        db.store.setdefault("posts", []).extend(
            [
                {"id": 11, "status": "draft"},
                {"id": 12, "status": "scheduled"},
                {"id": 13, "status": "draft"},
            ]
        )
        for session_id, post_ids in (("s-1", [11, 12]), ("s-2", [13, 14])):
            db.store["workshop_sessions"].append(
                {
                    "id": session_id,
                    "account_id": 1,
                    "workshop_type": WorkshopType.DAILY_STORIES.value,
                    "status": "stored",
                    "stage": "destination",
                    "metadata": {"post_ids": post_ids},
                    "updated_at": "2026-10-25T12:00:00",
                }
            )

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            stories = next(
                i for i in get_hub(1) if i["workshop_type"] == WorkshopType.DAILY_STORIES.value
            )
            assert (stories["state"], stories["stored_count"]) == ("stored", 2)

            for post in db.store["posts"]:
                post["status"] = "scheduled"
            stories = next(
                i for i in get_hub(1) if i["workshop_type"] == WorkshopType.DAILY_STORIES.value
            )
            assert (stories["state"], stories["stored_count"]) == ("idle", 0)


# ==============================================================================
# 10. FASE 2 BIS (revisión): elección del ángulo, aprendizaje y decisiones
# ==============================================================================

RR = "services.hermes.workshops.rapid_reaction_workshop"
_ANGLES_JSON = (
    '{"angles": [{"angle": "A1", "format": "reel"}, {"angle": "A2", "format": "carousel"}, '
    '{"angle": "A3", "format": "post"}]}'
)
_PANEL_3 = {
    "personas": [],
    "opinions": [
        {
            "index": 0,
            "score": 9.0,
            "weak": False,
            "votes": [{"persona": "Ana", "score": 9.0, "comment": "Me para el scroll"}],
        },
        {"index": 1, "score": 6.0, "weak": False, "votes": []},
        {"index": 2, "score": 4.0, "weak": True, "votes": []},
    ],
}


def _rr_ctx(**payloads: Any) -> WorkshopContext:
    return WorkshopContext(
        session_id="s1",
        account_id=1,
        account={"default_language": "es"},
        trigger="manual",
        input={"topic": "Noticia"},
        metadata={},
        payloads=dict(payloads),
    )


def _piece_mock(caption: str = "Gancho potente para captar atencion hoy.\nCuerpo.") -> MagicMock:
    piece = MagicMock()
    piece.caption = caption
    piece.model_dump.return_value = {"caption": caption}
    return piece


class TestRapidReactionChoice:
    @pytest.mark.asyncio
    async def test_chosen_proposal_reaches_piece_through_continue_session(self):
        """La propuesta elegida en la puerta del panel (índice en `best`) es la que se fabrica,
        aunque el panel puntúe más otra."""
        db = _init_db(1)
        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(f"{RR}.get_reference_examples", return_value=[]),
            patch(f"{RR}.record_agent_decision", return_value={"id": 1}),
            patch(f"{RR}.build_workshop_context", return_value=""),
            patch(f"{RR}.run_audience_panel", AsyncMock(return_value=_PANEL_3)),
            patch(
                f"{RR}.generate_gemini_content",
                side_effect=['{"excerpt": "Extracto"}', _ANGLES_JSON],
            ),
            patch(f"{RR}.content_formats.generate_reel") as mock_reel,
            patch(
                f"{RR}.content_formats.generate_carousel", AsyncMock(return_value=_piece_mock())
            ) as mock_carousel,
        ):
            session_id = str(
                create_session(1, WorkshopType.RAPID_REACTION.value, {"topic": "Noticia"})["id"]
            )
            await run_line(session_id)
            panel = next(s for s in get_session(session_id)["substeps"] if s["step_key"] == "panel")
            assert [b["format"] for b in panel["payload"]["best"]] == ["reel", "carousel", "post"]

            continue_session(session_id, payload={"chosen": 1})
            await run_line(session_id)
            piece = next(s for s in get_session(session_id)["substeps"] if s["step_key"] == "piece")

        assert piece["payload"]["format"] == "carousel"
        assert piece["payload"]["angle"] == "A2"
        assert mock_carousel.call_count == 1
        assert mock_reel.call_count == 0

    @pytest.mark.asyncio
    async def test_without_choice_piece_uses_best_scored_proposal(self):
        best = [
            {"format": "reel", "angle": "A1", "panel": {"score": 5.0}},
            {"format": "post", "angle": "A3", "panel": {"score": 8.0}},
        ]
        with (
            patch(f"{RR}.record_agent_decision", return_value={"id": 1}),
            patch(f"{RR}.build_workshop_context", return_value=""),
            patch(f"{RR}.get_reference_examples", return_value=[]),
            patch(f"{RR}.generate_gemini_content", return_value='{"caption": "Debate"}'),
        ):
            res = await RapidReactionWorkshop().step_piece(_rr_ctx(panel={"best": best}))
        assert res.payload["angle"] == "A3"


class TestLearnedContextInjection:
    @pytest.mark.asyncio
    async def test_rapid_piece_receives_rules_lessons_and_directives(self):
        best = [{"format": "carousel", "angle": "A2", "panel": {"score": 7.0}}]
        with (
            patch(f"{RR}.record_agent_decision", return_value={"id": 1}),
            patch(f"{RR}.build_workshop_context", return_value="\n\nREGLAS DEL TALLER") as mock_ctx,
            patch(f"{RR}.get_reference_examples", return_value=[]),
            patch(
                f"{RR}.content_formats.generate_carousel", AsyncMock(return_value=_piece_mock())
            ) as mock_carousel,
        ):
            await RapidReactionWorkshop().step_piece(_rr_ctx(panel={"best": best, "chosen": 0}))
        mock_ctx.assert_called_once_with(1, "rapid_reaction")
        assert mock_carousel.call_args.kwargs["extra_context"].startswith("\n\nREGLAS DEL TALLER")

    @pytest.mark.asyncio
    async def test_debate_post_prompt_includes_learned_context(self):
        best = [{"format": "post", "angle": "A3", "panel": {"score": 7.0}}]
        with (
            patch(f"{RR}.record_agent_decision", return_value={"id": 1}),
            patch(f"{RR}.build_workshop_context", return_value="\n\nREGLAS DEL TALLER"),
            patch(f"{RR}.get_reference_examples", return_value=[]),
            patch(
                f"{RR}.generate_gemini_content", return_value='{"caption": "Debate"}'
            ) as mock_gemini,
        ):
            await RapidReactionWorkshop().step_piece(_rr_ctx(panel={"best": best}))
        assert "REGLAS DEL TALLER" in mock_gemini.call_args.args[0]

    @pytest.mark.asyncio
    async def test_repurpose_receives_learned_context(self):
        ctx = _rr_ctx(thesis={"thesis": "Tesis"})
        result = MagicMock(reels=[], carousels=[_piece_mock()])
        with (
            patch(
                "services.hermes.workshops.repurposing_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.build_workshop_context",
                return_value="\n\nAPRENDIDO",
            ) as mock_ctx,
            patch(
                "services.hermes.workshops.repurposing_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.generate_repurpose",
                AsyncMock(return_value=result),
            ) as mock_rep,
        ):
            await RepurposingWorkshop().step_repurpose(ctx)
        mock_ctx.assert_called_once_with(1, "repurposing_evergreen")
        assert mock_rep.call_args.kwargs["extra_context"].startswith("\n\nAPRENDIDO")

    @pytest.mark.asyncio
    async def test_stories_include_radar_directives(self):
        story = MagicMock(frames=[MagicMock()] * 3, model_dump=lambda: {"frames": []})
        ctx = _rr_ctx(
            context={"lessons": [], "directives": ["Usa audio en tendencia"], "rules": []}
        )
        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story",
                AsyncMock(return_value=story),
            ) as mock_story,
        ):
            await StoriesWorkshop().step_story(ctx)
        assert "Directivas de Radar: Usa audio en tendencia" in mock_story.call_args.kwargs["topic"]

    def test_build_workshop_context_uses_global_and_workshop_rules(self):
        from services.hermes.prompts import build_workshop_context

        with (
            patch(
                "services.hermes.prompts.get_active_performance_insights",
                return_value=[{"title": "Reels +40%", "confidence_score": 0.9}],
            ),
            patch(
                "services.hermes.prompts.get_active_algorithm_directives",
                return_value=[{"title": "Usa audio"}],
            ),
            patch(
                "services.hermes.prompts.get_active_brand_rules",
                return_value=[{"rule_text": "Sin emojis"}],
            ) as mock_rules,
        ):
            text = build_workshop_context(1, "rapid_reaction")
        mock_rules.assert_called_once_with(1, "rapid_reaction")
        assert "Reels +40%" in text and "Usa audio" in text and "Sin emojis" in text

    @pytest.mark.asyncio
    async def test_extra_context_reaches_prompt_and_cache_key(self):
        from services import content_formats

        content_formats.clear_formats_cache()
        response = '{"frames": [{"index": 1, "text": "Hola", "sticker": "poll"}]}'
        with (
            patch(
                "services.content_formats.resolve_strategy_mode",
                AsyncMock(return_value="personal_storyline"),
            ),
            patch(
                "services.content_formats.generate_gemini_content", AsyncMock(return_value=response)
            ) as mock_gemini,
        ):
            await content_formats.generate_story(1, topic="Tema", extra_context="\n\nA")
            await content_formats.generate_story(1, topic="Tema", extra_context="\n\nB")
        content_formats.clear_formats_cache()
        assert mock_gemini.call_count == 2
        assert mock_gemini.call_args.args[0].endswith("\n\nB")


class TestGenerativeStepDecisions:
    @pytest.mark.asyncio
    async def test_rapid_angles_and_panel_record_decisions(self):
        workshop = RapidReactionWorkshop()
        ctx = _rr_ctx(extract={"excerpt": "Extracto"})
        ctx.substep_id = 7
        with (
            patch(f"{RR}.record_agent_decision", return_value={"id": 11}) as mock_dec,
            patch(f"{RR}.generate_gemini_content", return_value=_ANGLES_JSON),
            patch(f"{RR}.run_audience_panel", AsyncMock(return_value=_PANEL_3)),
        ):
            r_ang = await workshop.step_angles(ctx)
            ctx.payloads["angles"] = r_ang.payload
            r_pan = await workshop.step_panel(ctx)
        assert r_ang.decision_ids == [11] and r_pan.decision_ids == [11]
        angles_call, panel_call = mock_dec.call_args_list
        assert angles_call.kwargs["decision_type"] == "rapid_angles"
        assert panel_call.kwargs["decision_type"] == "rapid_panel"
        assert panel_call.kwargs["substep_id"] == 7
        assert "Me para el scroll" in panel_call.kwargs["rationale"]
        assert panel_call.kwargs["confidence_score"] == 0.9

    @pytest.mark.asyncio
    async def test_rapid_angles_normalize_format(self):
        """ "Reel" / "CAROUSEL" / "reels" se normalizan; un formato desconocido cae en post."""
        raw = (
            '{"angles": [{"angle": "A1", "format": "Reel"}, {"angle": "A2", "format": "CAROUSEL"}, '
            '{"angle": "A3", "format": " reels "}, {"angle": "A4", "format": "story"}, {"angle": "A5"}]}'
        )
        with (
            patch(f"{RR}.record_agent_decision", return_value={"id": 1}),
            patch(f"{RR}.generate_gemini_content", return_value=raw),
        ):
            res = await RapidReactionWorkshop().step_angles(
                _rr_ctx(extract={"excerpt": "Extracto"})
            )
        assert [a["format"] for a in res.payload["angles"]] == [
            "reel",
            "carousel",
            "reel",
            "post",
            "post",
        ]

    @pytest.mark.asyncio
    async def test_editorial_panel_records_decision_with_panel_opinion(self):
        ctx = _rr_ctx(plan={"slots": [{"day": "Lunes", "topic": "T"}]})
        panel = {
            "personas": [],
            "opinions": [
                {
                    "index": 0,
                    "score": 7.0,
                    "weak": False,
                    "votes": [{"persona": "Ana", "score": 7.0, "comment": "Lo guardaría"}],
                }
            ],
        }
        with (
            patch(
                "services.hermes.workshops.editorial_workshop.run_audience_panel",
                AsyncMock(return_value=panel),
            ),
            patch(
                "services.hermes.workshops.editorial_workshop.record_agent_decision",
                return_value={"id": 21},
            ) as mock_dec,
        ):
            res = await EditorialWorkshop().step_panel(ctx)
        assert res.decision_ids == [21]
        assert mock_dec.call_args.kwargs["decision_type"] == "editorial_panel"
        assert "Lunes: Panel 7.0/10: Lo guardaría" in mock_dec.call_args.kwargs["rationale"]

    @pytest.mark.asyncio
    async def test_stories_sequence_records_decision(self):
        story = MagicMock(frames=[MagicMock()] * 3, model_dump=lambda: {"frames": []})
        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 31},
            ) as mock_dec,
            patch(
                "services.hermes.workshops.stories_workshop.generate_story",
                AsyncMock(return_value=story),
            ),
        ):
            res = await StoriesWorkshop().step_story(_rr_ctx())
        assert res.decision_ids == [31]
        assert mock_dec.call_args.kwargs["decision_type"] == "stories_sequence"

    @pytest.mark.asyncio
    async def test_scheduled_stories_skip_published_posts_without_caption(self):
        """Ejecución programada sin tema: los últimos posts sin caption no cuentan como tema."""
        story = MagicMock(frames=[MagicMock()] * 3, model_dump=lambda: {"frames": []})
        ctx = _rr_ctx()
        ctx.input = {}
        supabase = MagicMock()
        query = supabase.table.return_value.select.return_value.eq.return_value.eq.return_value
        query.order.return_value.limit.return_value.execute.return_value.data = [
            {"content": ""},
            {"content": None},
            {"content": "Palma y sus encantos"},
        ]
        with (
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=supabase,
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story",
                AsyncMock(return_value=story),
            ) as mock_story,
        ):
            await StoriesWorkshop().step_story(ctx)
        assert mock_story.call_args.kwargs["topic"].startswith("Palma y sus encantos")

    @pytest.mark.asyncio
    async def test_radar_synthesis_records_decision(self):
        ctx = _rr_ctx(search={"brief": "b"})
        with (
            patch(
                "services.hermes.workshops.radar_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch("services.hermes.workshops.radar_workshop.list_recommendations", return_value=[]),
            patch("services.hermes.workshops.radar_workshop.save_pending") as mock_save,
            patch("services.hermes.workshops.radar_workshop.get_supabase_admin_client"),
            patch(
                "services.hermes.workshops.radar_workshop.record_agent_decision",
                return_value={"id": 41},
            ) as mock_dec,
            patch(
                "services.hermes.workshops.radar_workshop.generate_gemini_content",
                return_value='{"recommendations": [{"title": "Usa audio", "summary": "s", "category": "formatos", "fit": "encaja", "fit_reason": "r", "action": {"type": "context"}, "sources": []}]}',
            ),
        ):
            res = await RadarWorkshop().step_synthesis(ctx)
        assert res.decision_ids == [41]
        assert mock_dec.call_args.kwargs["tool_args"] == {"directives": ["Usa audio"]}
        assert [r["title"] for r in mock_save.call_args.args[1]] == ["Usa audio"]
