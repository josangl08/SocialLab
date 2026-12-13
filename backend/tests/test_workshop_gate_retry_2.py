"""
Tests adversariales desde spec.md para:
1. "Reformulación": generate_repurpose sin candidatos del formato de destino
   → el paso falla con error legible para reintentar, nunca devuelve una pieza
   del formato original (carrusel→solo carruseles, reel→solo reels).
2. "Puerta de control": regenerar panel del Editorial manual desde review y
   desde done (con produce hecho) deja la sesión paused en panel, produce stale,
   sin llamar a produce ni crear propuesta.
3. Limpieza de metadata.regen obsoleto en request_substep_run.

Spec hermes-studio:
  - Reformulación: "WHEN el taller fabrica el primer candidato de la cola
    THEN produce la misma idea central con un gancho actualizado en un formato
    distinto al original, sin obligar al usuario a confirmar el candidato"
  - Puerta de control: "WHEN la línea llega a un paso que en ese taller requiere
    decisión del usuario THEN se detiene, el taller aparece como «requiere revisión»
    e indica qué hay que decidir AND al pulsar «Continuar» la línea sigue sola"
  - Editar un paso ya fabricado: "WHEN el usuario edita o regenera un paso que tiene
    pasos posteriores terminados THEN esos pasos pasan a «requiere revisión» con el
    aviso «El concepto ha cambiado; pulsa refrescar para sincronizar»"

Detectado en revisión, fase 2 bis.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.schemas import WorkshopType
from services.hermes.workshops.base_workshop import StepResult, WorkshopContext, WorkshopStepError
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from services.hermes.workshops.repurposing_workshop import RepurposingWorkshop
from services.hermes.workshops.workshop_service import (
    continue_session,
    create_session,
    execute_substep,
    get_session,
    request_substep_run,
    run_line,
)
from tests.test_workshops import _init_db


# ==============================================================================
# 1. REFORMULACIÓN: SIN CANDIDATOS DEL FORMATO DE DESTINO
# ==============================================================================


class TestRepurposingDestinationFormatCandidates:
    """Verifica que step_repurpose nunca caiga al formato original si Hermes no
    devuelve candidatos del formato opuesto de destino, y falle con error legible
    para reintentar."""

    @pytest.fixture
    def mock_carousel_item(self):
        c = MagicMock()
        c.caption = "Carrusel reformulado con gancho fresco"
        c.model_dump.return_value = {"caption": c.caption}
        return c

    @pytest.fixture
    def mock_reel_item(self):
        r = MagicMock()
        r.caption = "Reel reformulado con gancho enérgico"
        r.model_dump.return_value = {"caption": r.caption}
        return r

    @pytest.mark.asyncio
    @pytest.mark.parametrize("carousel_type", ["carousel", "CAROUSEL_ALBUM"])
    async def test_carousel_to_reel_without_reel_candidates_fails_with_retryable_error_and_never_returns_carousel(
        self, carousel_type: str, mock_carousel_item
    ):
        """Si el post original es un carrusel, el formato destino debe ser 'reel'.
        Si generate_repurpose solo devuelve carruseles (reels vacío), step_repurpose
        DEBE fallar con WorkshopStepError legible para reintentar y NUNCA devolver
        una pieza en formato carrusel (que sería el formato original)."""
        workshop = RepurposingWorkshop()
        ctx = WorkshopContext(
            session_id="s-rep-no-reels",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={"original_post_type": carousel_type, "source_post": "Post original en carrusel"},
            metadata={},
            payloads={"thesis": {"thesis": "Tesis original comprobada"}},
        )

        # Hermes devuelve carruseles pero NINGÚN reel
        gen_result = MagicMock(reels=[], carousels=[mock_carousel_item])

        with (
            patch(
                "services.hermes.workshops.repurposing_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.generate_repurpose",
                AsyncMock(return_value=gen_result),
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.record_agent_decision"
            ) as mock_record_decision,
        ):
            with pytest.raises(WorkshopStepError) as exc_info:
                await workshop.step_repurpose(ctx)

            err_msg = str(exc_info.value).lower()
            assert any(
                word in err_msg for word in ("reintenta", "reformulación", "reel", "formato")
            ), f"El error debe ser legible para reintentar, pero fue: '{exc_info.value}'"
            # Nunca debe haberse registrado una decisión con el formato original
            mock_record_decision.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("reel_type", ["reel", "VIDEO"])
    async def test_reel_to_carousel_without_carousel_candidates_fails_with_retryable_error_and_never_returns_reel(
        self, reel_type: str, mock_reel_item
    ):
        """Si el post original es un reel o vídeo, el formato destino debe ser 'carousel'.
        Si generate_repurpose solo devuelve reels (carousels vacío), step_repurpose
        DEBE fallar con WorkshopStepError legible para reintentar y NUNCA devolver
        una pieza en formato reel (que sería el formato original)."""
        workshop = RepurposingWorkshop()
        ctx = WorkshopContext(
            session_id="s-rep-no-carousels",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={"original_post_type": reel_type, "source_post": "Post original en reel"},
            metadata={},
            payloads={"thesis": {"thesis": "Tesis original comprobada"}},
        )

        # Hermes devuelve reels pero NINGÚN carrusel
        gen_result = MagicMock(reels=[mock_reel_item], carousels=[])

        with (
            patch(
                "services.hermes.workshops.repurposing_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.generate_repurpose",
                AsyncMock(return_value=gen_result),
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.record_agent_decision"
            ) as mock_record_decision,
        ):
            with pytest.raises(WorkshopStepError) as exc_info:
                await workshop.step_repurpose(ctx)

            err_msg = str(exc_info.value).lower()
            assert any(
                word in err_msg
                for word in ("reintenta", "reformulación", "carrusel", "carousel", "formato")
            ), f"El error debe ser legible para reintentar, pero fue: '{exc_info.value}'"
            mock_record_decision.assert_not_called()

    @pytest.mark.asyncio
    async def test_repurpose_without_any_candidates_fails_with_retryable_error(self):
        """Si generate_repurpose devuelve ambos vacíos, step_repurpose debe fallar para reintentar."""
        workshop = RepurposingWorkshop()
        ctx = WorkshopContext(
            session_id="s-rep-empty",
            account_id=1,
            account={"default_language": "es"},
            trigger="manual",
            input={"original_post_type": "carousel", "source_post": "Post original"},
            metadata={},
            payloads={"thesis": {"thesis": "Tesis original"}},
        )

        gen_result = MagicMock(reels=[], carousels=[])

        with (
            patch(
                "services.hermes.workshops.repurposing_workshop.build_workshop_context",
                return_value="",
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.get_reference_examples",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.repurposing_workshop.generate_repurpose",
                AsyncMock(return_value=gen_result),
            ),
            patch("services.hermes.workshops.repurposing_workshop.record_agent_decision"),
        ):
            with pytest.raises(WorkshopStepError) as exc_info:
                await workshop.step_repurpose(ctx)

            assert exc_info.value.code == "unreadable"


# ==============================================================================
# 2. PUERTA DE CONTROL: REGENERAR PANEL DEL EDITORIAL MANUAL (DESDE REVIEW Y DONE)
# ==============================================================================


class TestManualEditorialRegeneratePanelGate:
    """Verifica que regenerar el subpaso 'panel' del Editorial manual tanto desde
    la puerta (review) como tras haber completado la producción (done) deje la sesión
    pausada en 'panel', marque 'produce' como stale y no ejecute 'produce' ni genere
    propuestas de contenido."""

    @pytest.mark.asyncio
    async def test_manual_editorial_regenerate_panel_from_review_pauses_at_panel_without_calling_produce(
        self,
    ):
        """Desde la puerta (panel en review, produce pending), regenerar panel
        ejecuta panel y se detiene en la puerta (status=paused, panel=review),
        sin invocar produce ni crear propuestas."""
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
            patch("services.telegram_review._db.get_supabase_admin_client", return_value=db),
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

            # 1. Arrancar Editorial manual: avanza hasta la puerta panel
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {}, trigger="manual")
            session_id = str(created["id"])
            await run_line(session_id)

            s_initial = get_session(session_id)
            assert s_initial["status"] == "paused"
            substeps_init = {s["step_key"]: s for s in s_initial["substeps"]}
            assert substeps_init["panel"]["status"] == "review"
            assert substeps_init["produce"]["status"] == "pending"
            assert mock_produce.call_count == 0

            # 2. Regenerar panel desde review
            claimed = request_substep_run(session_id, "panel")
            assert claimed["status"] == "running"

            await execute_substep(session_id, "panel")

            # 3. La sesión debe volver a quedar pausada en la puerta panel
            session_after = get_session(session_id)
            assert session_after["status"] == "paused", (
                f"La sesión debe quedar pausada en la puerta tras regenerar panel, pero está '{session_after['status']}'"
            )
            assert session_after["stage"] == "fabrication"
            assert session_after.get("metadata", {}).get("gate", {}).get("step_key") == "panel"

            substeps_after = {s["step_key"]: s for s in session_after["substeps"]}
            assert substeps_after["panel"]["status"] == "review"
            assert bool(substeps_after["panel"].get("payload", {}).get("gate_reason"))
            assert substeps_after["produce"]["status"] == "pending"
            assert mock_produce.call_count == 0
            assert len(db.store["content_proposals"]) == 0

    @pytest.mark.asyncio
    async def test_manual_editorial_regenerate_panel_from_done_with_produce_completed_pauses_at_panel_and_marks_produce_stale(
        self,
    ):
        """Desde un estado avanzado donde panel y produce ya se fabricaron (done),
        regenerar panel debe:
        - Detener la sesión en panel (paused, stage=fabrication, gate=panel)
        - Dejar panel en review con gate_reason
        - Marcar produce como stale (status=review, stale=True)
        - NO llamar a step_produce nuevamente
        - NO crear propuestas de contenido colaterales."""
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
            patch("services.telegram_review._db.get_supabase_admin_client", return_value=db),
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
                AsyncMock(
                    return_value=StepResult(payload={"posts": [{"id": 999, "caption": "Post 1"}]})
                ),
            ) as mock_produce,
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

            # 1. Crear sesión y avanzar hasta panel (puerta)
            created = create_session(1, WorkshopType.EDITORIAL_PLANNER.value, {}, trigger="manual")
            session_id = str(created["id"])
            await run_line(session_id)

            # 2. El usuario continúa la sesión a través de la puerta panel: produce se ejecuta
            continue_session(session_id)
            await run_line(session_id)

            s_produced = get_session(session_id)
            substeps_produced = {s["step_key"]: s for s in s_produced["substeps"]}
            assert substeps_produced["panel"]["status"] == "done"
            assert substeps_produced["produce"]["status"] == "done"
            assert mock_produce.call_count == 1
            initial_proposals_count = len(db.store["content_proposals"])

            # 3. El usuario regenera panel (que estaba en 'done' con 'produce' completado)
            claimed = request_substep_run(session_id, "panel")
            assert claimed["status"] == "running"

            await execute_substep(session_id, "panel")

            # 4. Verificaciones según spec ("Editar un paso ya fabricado" y "Puerta de control"):
            session_after = get_session(session_id)
            assert session_after["status"] == "paused", (
                f"La sesión debe detenerse en la puerta (paused) tras regenerar panel desde done, pero está '{session_after['status']}'"
            )
            assert session_after["stage"] == "fabrication"
            assert session_after.get("metadata", {}).get("gate", {}).get("step_key") == "panel"

            substeps_after = {s["step_key"]: s for s in session_after["substeps"]}
            assert substeps_after["panel"]["status"] == "review", (
                f"El subpaso 'panel' debe quedar en 'review', pero está '{substeps_after['panel']['status']}'"
            )
            assert bool(substeps_after["panel"].get("payload", {}).get("gate_reason")), (
                "El payload de 'panel' debe incluir 'gate_reason'"
            )

            # produce debe haber pasado a stale (review con stale=True)
            assert substeps_after["produce"]["status"] == "review", (
                f"El subpaso 'produce' posterior debe pasar a 'review' (stale), pero está '{substeps_after['produce']['status']}'"
            )
            assert substeps_after["produce"].get("payload", {}).get("stale") is True, (
                "El payload de 'produce' debe tener 'stale'=True al regenerarse un paso previo"
            )

            # No se debe haber llamado a produce nuevamente ni creado propuestas adicionales
            assert mock_produce.call_count == 1, (
                f"step_produce NO debe ejecutarse al regenerar panel; llamadas={mock_produce.call_count}"
            )
            assert len(db.store["content_proposals"]) == initial_proposals_count

    @pytest.mark.asyncio
    async def test_request_substep_run_does_not_persist_obsolete_regen_in_session_metadata(self):
        """request_substep_run no debe persistir 'regen' en session.metadata (2.5),
        ya que la puerta la decide el taller con gate_for y no el estado previo."""
        db = _init_db(1)

        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            created = create_session(
                1, WorkshopType.EDITORIAL_PLANNER.value, {}, trigger="manual", status="paused"
            )
            session_id = str(created["id"])

            request_substep_run(session_id, "panel")

            session = get_session(session_id)
            assert "regen" not in (session.get("metadata") or {}), (
                "session.metadata no debe incluir la clave obsoleta 'regen'"
            )
