"""
Tests adversariales desde spec.md para reintentos en puertas de taller,
panel con votos nulos y normalización de formatos en Swipe File y Reciclaje.

Spec hermes-studio:
  - Puerta de control: "WHEN la línea llega a un paso que en ese taller requiere
    decisión del usuario THEN se detiene, el taller aparece como «requiere revisión»
    e indica qué hay que decidir AND al pulsar «Continuar» la línea sigue sola"
  - Fallo: "WHEN un paso falla THEN el taller aparece como fallido indicando en qué paso,
    el usuario puede ver qué falló y reintentar AND los pasos anteriores conservan su contenido"
  - Panel de audiencia: "WHEN el Editorial planifica la semana o Reacción Rápida propone ángulos
    THEN tres personas simuladas del público objetivo puntúan y comentan cada propuesta"
  - Reformulación: "WHEN el taller fabrica el primer candidato de la cola THEN produce la misma
    idea central con un gancho actualizado en un formato distinto al original"

Detectado en revisión, fase 2 (WARNING 1, 2 y 3).
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.schemas import WorkshopType
from services.analytics.analytics_service import AnalyticsService
from services.hermes.workshops.base_workshop import StepResult, WorkshopContext, WorkshopStepError
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from services.hermes.workshops.rapid_reaction_workshop import RapidReactionWorkshop
from services.hermes.workshops.repurposing_workshop import RepurposingWorkshop
from services.hermes.workshops.workshop_service import (
    create_session,
    execute_substep,
    get_session,
    request_substep_run,
    run_line,
)
from tests.test_workshops import _init_db


# ==============================================================================
# 1. PUERTA DE CONTROL TRAS FALLO Y REINTENTO
# ==============================================================================


class TestWorkshopGateRetry:
    """Verifica que reintentar un subpaso que actúa como puerta de control (GateMode.REVIEW)
    detenga la línea en la puerta en lugar de marcarlo done y avanzar automáticamente."""

    @pytest.mark.asyncio
    async def test_manual_editorial_retry_after_panel_failure_pauses_at_gate_without_producing(
        self,
    ):
        """En el Editorial manual, si 'panel' falla y se reintenta (request_substep_run + execute_substep),
        la línea debe detenerse en la puerta (paused, panel en review con gate_reason),
        sin ejecutar produce ni crear propuesta ni publicaciones."""
        db = _init_db(1)
        panel_should_fail = True

        async def fake_step_panel(self, ctx):
            nonlocal panel_should_fail
            if panel_should_fail:
                raise WorkshopStepError("Fallo temporal de conectividad con el panel")
            return await orig_step_panel(self, ctx)

        orig_step_panel = EditorialWorkshop.step_panel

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
            patch("services.hermes.workshops.editorial_workshop.run_session") as mock_run_session,
            patch("services.hermes.workshops.editorial_workshop.run_audience_panel") as mock_panel,
            patch(
                "services.hermes.workshops.editorial_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch("services.telegram_review.notify_review", AsyncMock()),
            patch.object(
                EditorialWorkshop,
                "step_produce",
                AsyncMock(return_value=StepResult(payload={"posts": []})),
            ) as mock_produce,
            patch.object(EditorialWorkshop, "step_panel", fake_step_panel),
        ):
            plan_res = MagicMock()
            plan_res.plan = {
                "slots": [
                    {
                        "day": "Lunes",
                        "topic": "Tendencias",
                        "pillar": "Educación",
                        "content_type": "carousel",
                    }
                ]
            }
            plan_res.plan_context = {"drive_files": []}
            plan_res.decision_ids = [1]
            plan_res.error = None
            mock_run_session.return_value = plan_res

            mock_panel.return_value = {
                "personas": ["Ana"],
                "opinions": [{"index": 0, "score": 8.0, "weak": False, "votes": []}],
            }

            # 1. Arrancar Editorial manual
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {}, trigger="manual")
            session_id = str(created["id"])

            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "failed"
            substeps = {s["step_key"]: s for s in session["substeps"]}
            assert substeps["panel"]["status"] == "error"
            assert substeps["produce"]["status"] == "pending"
            assert mock_produce.call_count == 0

            # 2. El usuario reintenta el subpaso panel
            panel_should_fail = False
            claimed = request_substep_run(session_id, "panel")
            assert claimed["status"] == "running"

            await execute_substep(session_id, "panel")

            # 3. La sesión debe detenerse en la puerta (paused) y no seguir hasta produce
            session_after = get_session(session_id)
            assert session_after["status"] == "paused", (
                f"La sesión debe detenerse en la puerta (paused) tras reintentar 'panel', pero está '{session_after['status']}'"
            )
            assert session_after["stage"] == "fabrication"
            assert session_after.get("metadata", {}).get("gate", {}).get("step_key") == "panel"
            assert (
                "gate_reason" in session_after["metadata"]["gate"]["reason"].lower()
                or "revisa" in session_after["metadata"]["gate"]["reason"].lower()
            )

            substeps_after = {s["step_key"]: s for s in session_after["substeps"]}
            assert substeps_after["panel"]["status"] == "review", (
                f"El subpaso 'panel' debe quedar en 'review' tras el reintento, pero está '{substeps_after['panel']['status']}'"
            )
            assert bool(substeps_after["panel"].get("payload", {}).get("gate_reason")), (
                "El payload de 'panel' debe incluir 'gate_reason'"
            )
            assert substeps_after["produce"]["status"] == "pending", (
                "El subpaso 'produce' NO debe haberse ejecutado tras reintentar la puerta"
            )
            assert mock_produce.call_count == 0
            assert len(db.store["content_proposals"]) == 0
            assert len(db.store["posts"]) == 0

    @pytest.mark.asyncio
    async def test_rapid_reaction_retry_after_panel_failure_pauses_at_gate_without_calling_piece(
        self,
    ):
        """En Reacción Rápida, si 'panel' falla y se reintenta, la línea se detiene
        en la puerta (paused, panel en review) sin llamar a step_piece."""
        db = _init_db(1)
        panel_should_fail = True

        async def fake_step_panel(self, ctx):
            nonlocal panel_should_fail
            if panel_should_fail:
                raise WorkshopStepError("Error simulado de API en panel")
            return await orig_step_panel(self, ctx)

        orig_step_panel = RapidReactionWorkshop.step_panel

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
                return_value={"id": 1},
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel"
            ) as mock_panel,
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content"
            ) as mock_gemini,
            patch("services.telegram_review.notify_review", AsyncMock()),
            patch.object(
                RapidReactionWorkshop,
                "step_piece",
                AsyncMock(
                    return_value=StepResult(
                        payload={"piece": {"format": "reel", "caption": "Post fabricado"}}
                    )
                ),
            ) as mock_piece,
            patch.object(RapidReactionWorkshop, "step_panel", fake_step_panel),
        ):
            mock_gemini.side_effect = [
                '{"excerpt": "Novedad relevante de Instagram"}',
                '{"angles": [{"angle": "A1", "format": "reel"}, {"angle": "A2", "format": "carousel"}, {"angle": "A3", "format": "post"}]}',
            ]
            mock_panel.return_value = {
                "personas": ["Carlos"],
                "opinions": [
                    {"index": 0, "score": 8.0, "weak": False, "votes": []},
                    {"index": 1, "score": 7.5, "weak": False, "votes": []},
                    {"index": 2, "score": 7.0, "weak": False, "votes": []},
                ],
            }

            created = create_session(
                1, WorkshopType.RAPID_REACTION.value, {"topic": "Noticia urgente"}, trigger="manual"
            )
            session_id = str(created["id"])

            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "failed"
            substeps = {s["step_key"]: s for s in session["substeps"]}
            assert substeps["panel"]["status"] == "error"
            assert substeps["piece"]["status"] == "pending"
            assert mock_piece.call_count == 0

            # Reintentar panel
            panel_should_fail = False
            request_substep_run(session_id, "panel")
            await execute_substep(session_id, "panel")

            session_after = get_session(session_id)
            assert session_after["status"] == "paused", (
                f"Reacción Rápida debe pausarse en la puerta panel tras reintento, pero está '{session_after['status']}'"
            )
            assert session_after.get("metadata", {}).get("gate", {}).get("step_key") == "panel"
            substeps_after = {s["step_key"]: s for s in session_after["substeps"]}
            assert substeps_after["panel"]["status"] == "review"
            assert substeps_after["piece"]["status"] == "pending"
            assert mock_piece.call_count == 0

    @pytest.mark.asyncio
    async def test_scheduled_editorial_retry_after_panel_failure_advances_to_review_room(self):
        """En el Editorial programado, 'panel' es GateMode.AUTO: al reintentar tras fallo
        la línea sí continúa sola hasta la Sala de revisión (review)."""
        db = _init_db(1)
        panel_should_fail = True

        async def fake_step_panel(self, ctx):
            nonlocal panel_should_fail
            if panel_should_fail:
                raise WorkshopStepError("Error temporal de red en panel programado")
            return await orig_step_panel(self, ctx)

        orig_step_panel = EditorialWorkshop.step_panel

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
            patch(
                "services.hermes.workshops.editorial_workshop.generate_gemini_content"
            ) as mock_gemini,
            patch("services.hermes.workshops.editorial_workshop.run_audience_panel") as mock_panel,
            patch(
                "services.hermes.workshops.editorial_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
            patch("services.hermes.workshops.editorial_workshop.run_session") as mock_run_session,
            patch("services.telegram_review.notify_review", AsyncMock()),
            patch.object(EditorialWorkshop, "step_panel", fake_step_panel),
        ):
            mock_gemini.return_value = '{"slots": [{"day": "Lunes", "topic": "Plan semanal", "pillar": "Ventas", "content_type": "post"}]}'
            mock_panel.return_value = {
                "personas": ["Elena"],
                "opinions": [{"index": 0, "score": 9.0, "weak": False, "votes": []}],
            }
            # Simular propuesta generada en produce
            db.store["content_proposals"] = [
                {"id": "prop-sched-1", "slots": [{"day": "Lunes", "post_id": 10}]}
            ]
            db.store["posts"] = [
                {
                    "id": 10,
                    "instagram_account_id": 1,
                    "content": "Post editorial programado",
                    "post_type": "post",
                    "status": "draft",
                    "scheduled_at": "2026-11-02T10:00:00Z",
                }
            ]
            plan_res = MagicMock()
            plan_res.plan = {
                "slots": [
                    {
                        "day": "Lunes",
                        "topic": "Plan semanal",
                        "pillar": "Ventas",
                        "content_type": "post",
                    }
                ]
            }
            plan_res.plan_context = {"drive_files": []}
            plan_res.decision_ids = [1]
            plan_res.error = None

            produce_res = MagicMock()
            produce_res.proposal_id = "prop-sched-1"
            produce_res.posts_drafted = 1
            produce_res.decision_ids = [2]
            produce_res.error = None

            mock_run_session.side_effect = [plan_res, produce_res]

            created = create_session(
                1, WorkshopType.EDITORIAL_PLANNER.value, {}, trigger="scheduled"
            )
            session_id = str(created["id"])

            await run_line(session_id)

            session = get_session(session_id)
            assert session["status"] == "failed"

            # Reintentar panel
            panel_should_fail = False
            request_substep_run(session_id, "panel")
            await execute_substep(session_id, "panel")

            # Al ser programado, la puerta es AUTO y avanza hasta review
            session_after = get_session(session_id)
            assert session_after["status"] == "review", (
                f"El Editorial programado debe avanzar hasta la Sala de revisión (review), pero está '{session_after['status']}'"
            )
            assert session_after["stage"] == "review"
            substeps_after = {s["step_key"]: s for s in session_after["substeps"]}
            assert substeps_after["panel"]["status"] == "done"
            assert substeps_after["produce"]["status"] == "done"
            assert substeps_after["control"]["status"] == "done"


# ==============================================================================
# 2. PANEL DE AUDIENCIA CON VOTOS NULOS (SCORE NONE)
# ==============================================================================


class TestAudiencePanelScoreNone:
    """Verifica que el panel de audiencia tolere opiniones con score=None sin fallar
    con TypeError, y que 'best' elija la mejor puntuada del resto."""

    @pytest.mark.asyncio
    async def test_audience_panel_score_none_does_not_crash_and_picks_best_scored(self):
        """Si alguna propuesta no recibe votos suficientes y su score es None,
        step_panel no debe romper al comparar y debe elegir la propuesta con puntuación válida."""
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="s-panel-none",
            account_id=1,
            account={"id": 1, "default_language": "es"},
            trigger="manual",
            input={"topic": "Novedad"},
            metadata={},
            payloads={
                "angles": {
                    "angles": [
                        # Dos reels: el primero sin votos (score None), el segundo con 8.5
                        {"angle": "Reel sin votos", "format": "reel"},
                        {"angle": "Reel votado", "format": "reel"},
                        # Dos carruseles: el primero con 7.0, el segundo sin votos (score None)
                        {"angle": "Carrusel votado", "format": "carousel"},
                        {"angle": "Carrusel sin votos", "format": "carousel"},
                        # Un post votado
                        {"angle": "Post votado", "format": "post"},
                    ]
                }
            },
        )

        opinions = [
            {"index": 0, "score": None, "reason": "Sin votos suficientes", "votes": []},
            {"index": 1, "score": 8.5, "reason": "Muy buen enfoque", "votes": []},
            {"index": 2, "score": 7.0, "reason": "Interesante", "votes": []},
            {"index": 3, "score": None, "reason": "Muestra insuficiente", "votes": []},
            {"index": 4, "score": 9.0, "reason": "Excelente debate", "votes": []},
        ]

        with (
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel",
                AsyncMock(return_value={"personas": ["Ana"], "opinions": opinions}),
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 1},
            ),
        ):
            result = await workshop.step_panel(ctx)

        best_by_format = {item["format"]: item for item in result.payload.get("best", [])}
        assert "reel" in best_by_format
        assert best_by_format["reel"]["angle"] == "Reel votado"
        assert best_by_format["reel"]["panel"]["score"] == 8.5

        assert "carousel" in best_by_format
        assert best_by_format["carousel"]["angle"] == "Carrusel votado"
        assert best_by_format["carousel"]["panel"]["score"] == 7.0

        assert "post" in best_by_format
        assert best_by_format["post"]["angle"] == "Post votado"


# ==============================================================================
# 3. SWIPE FILE Y REFORMULACIÓN CON POST_TYPE
# ==============================================================================


class TestSwipeFileAndRepurposingFormat:
    """Verifica que Swipe File exponga post_type en posts propios (incluyendo CAROUSEL_ALBUM)
    y que Reciclaje normalice original_post_type a reel o carrusel según corresponda."""

    def test_swipe_file_own_items_selects_and_exposes_post_type(self):
        """_own_swipe_items debe incluir 'post_type' en el select a Supabase y exponerlo
        en cada item (p. ej. 'CAROUSEL_ALBUM'), no None."""
        captured_select = None

        class ProjectedQuery:
            def __init__(self, rows):
                self.rows = rows
                self.selected_fields = []

            def select(self, fields):
                nonlocal captured_select
                captured_select = fields
                self.selected_fields = [f.strip() for f in fields.split(",") if "(" not in f]
                return self

            def eq(self, *args, **kwargs):
                return self

            def gte(self, *args, **kwargs):
                return self

            def execute(self):
                # Simular PostgREST: solo proyecta los campos explícitamente pedidos en select()
                projected = []
                for r in self.rows:
                    row_data = {}
                    for field in self.selected_fields:
                        if field in r:
                            row_data[field] = r[field]
                    if "post_performance" in r:
                        row_data["post_performance"] = r["post_performance"]
                    projected.append(row_data)
                return MagicMock(data=projected)

        mock_db = MagicMock()
        mock_posts = [
            {
                "id": 101,
                "content": "Gancho de carrusel propio\nCuerpo del carrusel",
                "trial_graduation": None,
                "instagram_account_id": 1,
                "status": "published",
                "is_collaboration": False,
                "post_type": "CAROUSEL_ALBUM",
                "publication_date": "2026-10-25T10:00:00",
                "post_performance": [
                    {"impressions": 500, "reach": 400, "shares": 10, "reels_skip_rate": None}
                ],
            }
        ]
        mock_db.table.return_value = ProjectedQuery(mock_posts)

        service = AnalyticsService(db_client=mock_db)
        items = service._own_swipe_items(instagram_account_id=1, days=90)

        assert captured_select is not None, "Debe llamarse a .select() en la tabla posts"
        assert "post_type" in captured_select, (
            f"El select de posts en _own_swipe_items debe incluir 'post_type', pero fue: '{captured_select}'"
        )
        assert len(items) == 1
        assert items[0].get("post_type") == "CAROUSEL_ALBUM", (
            f"El item de Swipe File debe exponer post_type='CAROUSEL_ALBUM', pero fue: {items[0].get('post_type')}"
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "original_post_type,expected_destination_format",
        [
            ("CAROUSEL_ALBUM", "reel"),
            ("carousel", "reel"),
            ("VIDEO", "carousel"),
            ("reel", "carousel"),
        ],
    )
    async def test_repurposing_workshop_normalizes_original_post_type(
        self, original_post_type: str, expected_destination_format: str
    ):
        """step_repurpose debe normalizar original_post_type (p. ej. CAROUSEL_ALBUM → carousel → reel;
        VIDEO → reel → carousel) y pedir los ejemplos y candidatos del formato destino opuesto."""
        workshop = RepurposingWorkshop()
        ctx = WorkshopContext(
            session_id="s-rep-norm",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={"original_post_type": original_post_type, "source_post": "Post original"},
            metadata={},
            payloads={"thesis": {"thesis": "Idea central potente"}},
        )

        mock_reel = MagicMock()
        mock_reel.caption = "Reel reformulado"
        mock_reel.model_dump.return_value = {"caption": "Reel reformulado"}

        mock_carousel = MagicMock()
        mock_carousel.caption = "Carrusel reformulado"
        mock_carousel.model_dump.return_value = {"caption": "Carrusel reformulado"}

        mock_gen_result = MagicMock(reels=[mock_reel], carousels=[mock_carousel])

        with (
            patch(
                "services.hermes.workshops.repurposing_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.get_reference_examples",
                return_value=[],
            ) as mock_refs,
            patch(
                "services.hermes.workshops.repurposing_workshop.generate_repurpose",
                AsyncMock(return_value=mock_gen_result),
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.record_agent_decision",
                return_value={"id": 5},
            ),
        ):
            res = await workshop.step_repurpose(ctx)

        # Verificar qué formato se pidió a get_reference_examples
        mock_refs.assert_called_once_with(1, expected_destination_format)

        # Verificar qué formato se eligió en el payload
        if expected_destination_format == "reel":
            assert res.payload.get("format") == "reel", (
                f"Para original_post_type='{original_post_type}', el formato destino debe ser 'reel', pero fue '{res.payload.get('format')}'"
            )
            assert res.payload.get("caption") == "Reel reformulado"
        else:
            assert res.payload.get("format") == "carousel", (
                f"Para original_post_type='{original_post_type}', el formato destino debe ser 'carousel', pero fue '{res.payload.get('format')}'"
            )
            assert res.payload.get("caption") == "Carrusel reformulado"
