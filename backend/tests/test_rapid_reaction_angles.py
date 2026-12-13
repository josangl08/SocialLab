"""
Tests adversariales desde spec.md para ángulos y puerta panel en el Taller de Reacción Rápida.
Spec hermes-studio:
  "WHEN el usuario aporta un enlace o texto
   THEN la línea se detiene con tres propuestas (carrusel explicativo, guion de Reel
   de opinión de unos 45 segundos y post de debate), cada una con la opinión del panel de audiencia"
Tarea:
  "Tests de Reacción Rápida con ángulos de un solo formato (Gemini devuelve 6 reels):
   la puerta panel sigue ofreciendo 3 propuestas (carrusel, Reel y post) o el paso
   falla con un error legible para reintentar, nunca 1 sola propuesta"
"""

import json
from unittest.mock import AsyncMock, patch

import pytest

from services.hermes.workshops.base_workshop import WorkshopContext, WorkshopStepError
from services.hermes.workshops.rapid_reaction_workshop import RapidReactionWorkshop

_ACCOUNT = {
    "id": 1,
    "default_language": "es",
    "target_audience": "Emprendedores digitales y creadores de contenido",
    "sector": "Marketing y negocios",
    "banned_phrases": [],
}

_EXTRACT_PAYLOAD = {
    "extract": {
        "excerpt": "Instagram anuncia cambios en el algoritmo priorizando contenido original y creadores pequeños.",
        "source": "https://example.com/news",
    }
}


def _make_panel_mock(num_opinions: int):
    """Genera opiniones simuladas del panel de audiencia con puntuaciones diferenciadas."""
    return {
        "personas": ["Ana (Estratega)", "Carlos (Creador)", "Lucía (Emprendedora)"],
        "opinions": [
            {
                "index": i,
                "score": round(6.0 + (i * 0.5), 1),
                "weak": False,
                "votes": [
                    {"persona": "Ana", "score": 7.0, "comment": f"Ángulo {i} interesante"},
                    {"persona": "Carlos", "score": 6.5, "comment": f"Enfoque {i} viable"},
                ],
            }
            for i in range(num_opinions)
        ],
    }


class TestRapidReactionAnglesAdversarial:
    """Verifica que la generación de ángulos y la puerta panel garanticen siempre
    las 3 propuestas de formato (carrusel, reel y post) requeridas por la spec,
    o fallen con un error legible de reintento ante respuestas degeneradas de Gemini."""

    @pytest.mark.asyncio
    async def test_angles_all_single_format_reels_offers_three_proposals_or_fails_with_retry_error(
        self,
    ):
        """Si Gemini devuelve 6 ángulos todos de formato Reel, la puerta panel debe
        seguir ofreciendo 3 propuestas (carrusel, reel, post) o fallar con error legible
        para reintentar, pero NUNCA devolver 1 sola propuesta."""
        gemini_response = json.dumps(
            {
                "angles": [
                    {"format": "reel", "angle": f"Reel de opinión {i}: impacto del nuevo algoritmo"}
                    for i in range(1, 7)
                ]
            }
        )
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="session-rr-1",
            account_id=1,
            account=_ACCOUNT,
            trigger="manual",
            input={"topic": "Cambios de algoritmo"},
            metadata={},
            payloads=dict(_EXTRACT_PAYLOAD),
        )

        with (
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content",
                AsyncMock(return_value=gemini_response),
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel",
                AsyncMock(side_effect=lambda acc, items: _make_panel_mock(len(items))),
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 10},
            ),
        ):
            try:
                res_angles = await workshop.step_angles(ctx)
                ctx.payloads["angles"] = res_angles.payload
                res_panel = await workshop.step_panel(ctx)
            except WorkshopStepError as e:
                # El paso falló con un error legible para reintentar
                msg = str(e).lower()
                assert any(
                    w in msg for w in ("reintenta", "formato", "formatos", "ángulo", "ángulos")
                ), f"El mensaje de error debe ser legible para reintentar: '{e}'"
                return

        best = res_panel.payload.get("best") or []
        assert len(best) != 1, (
            "La puerta panel devolvió exactamente 1 sola propuesta; debe ofrecer 3 propuestas (carrusel, reel, post)"
        )
        assert len(best) == 3, (
            f"Se esperaban 3 propuestas de formatos distintos (carrusel, reel, post), se obtuvieron {len(best)}: {best}"
        )
        formats = {b.get("format") for b in best}
        assert formats == {"carousel", "reel", "post"}, (
            f"Los formatos ofrecidos deben ser carrusel, reel y post, pero se obtuvieron: {formats}"
        )

    @pytest.mark.asyncio
    async def test_step_panel_directly_rejects_single_format_only_payload(self):
        """step_panel con un payload de ángulos que solo contiene Reels nunca debe producir best con 1 solo formato."""
        angles = [
            {"format": "reel", "angle": f"Ángulo reel {i} sobre el algoritmo"} for i in range(6)
        ]
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="session-rr-2",
            account_id=1,
            account=_ACCOUNT,
            trigger="manual",
            input={},
            metadata={},
            payloads={"angles": {"angles": angles}},
        )

        with (
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel",
                AsyncMock(return_value=_make_panel_mock(6)),
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 11},
            ),
        ):
            try:
                res = await workshop.step_panel(ctx)
            except WorkshopStepError as e:
                msg = str(e).lower()
                assert "reintenta" in msg or "formato" in msg, (
                    f"Error legible esperado, obtenido: {e}"
                )
                return

        best = res.payload.get("best") or []
        assert len(best) != 1, (
            "step_panel nunca debe entregar una única propuesta cuando faltan formatos"
        )
        assert len(best) == 3, (
            f"step_panel debe garantizar 3 formatos (carrusel, reel, post), obtuvo {len(best)}"
        )

    @pytest.mark.asyncio
    async def test_angles_missing_one_format_offers_three_or_fails_with_retry_error(self):
        """Si Gemini devuelve solo 2 formatos (ej. 3 reels y 3 carruseles, 0 posts),
        la puerta panel debe ofrecer las 3 propuestas o fallar para reintentar, nunca 2."""
        gemini_response = json.dumps(
            {
                "angles": [{"format": "reel", "angle": f"Reel {i}"} for i in range(1, 4)]
                + [{"format": "carousel", "angle": f"Carrusel {i}"} for i in range(1, 4)]
            }
        )
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="session-rr-3",
            account_id=1,
            account=_ACCOUNT,
            trigger="manual",
            input={"topic": "Novedad"},
            metadata={},
            payloads=dict(_EXTRACT_PAYLOAD),
        )

        with (
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content",
                AsyncMock(return_value=gemini_response),
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel",
                AsyncMock(side_effect=lambda acc, items: _make_panel_mock(len(items))),
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 12},
            ),
        ):
            try:
                res_angles = await workshop.step_angles(ctx)
                ctx.payloads["angles"] = res_angles.payload
                res_panel = await workshop.step_panel(ctx)
            except WorkshopStepError as e:
                msg = str(e).lower()
                assert any(w in msg for w in ("reintenta", "formato", "formatos")), (
                    f"Error de reintento legible esperado: '{e}'"
                )
                return

        best = res_panel.payload.get("best") or []
        assert len(best) == 3, (
            f"Falta un formato: deben ser 3 propuestas (carrusel, reel y post), se obtuvieron {len(best)}: {best}"
        )
        assert {b.get("format") for b in best} == {"carousel", "reel", "post"}

    @pytest.mark.asyncio
    async def test_happy_path_balanced_formats_provides_three_proposals_with_opinions(self):
        """Camino feliz: 2 reels, 2 carruseles y 2 posts ofrecen 3 propuestas con la mejor de cada formato."""
        gemini_response = json.dumps(
            {
                "angles": [
                    {"format": "reel", "angle": "Reel 1 opinión rápida"},
                    {"format": "reel", "angle": "Reel 2 análisis técnico"},
                    {"format": "carousel", "angle": "Carrusel 1 guía paso a paso"},
                    {"format": "carousel", "angle": "Carrusel 2 desglose en 5 láminas"},
                    {"format": "post", "angle": "Post 1 debate abierto"},
                    {"format": "post", "angle": "Post 2 reflexión estratégica"},
                ]
            }
        )
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="session-rr-4",
            account_id=1,
            account=_ACCOUNT,
            trigger="manual",
            input={"topic": "Novedad"},
            metadata={},
            payloads=dict(_EXTRACT_PAYLOAD),
        )

        with (
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content",
                AsyncMock(return_value=gemini_response),
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel",
                AsyncMock(side_effect=lambda acc, items: _make_panel_mock(len(items))),
            ),
            patch(
                "services.hermes.workshops.rapid_reaction_workshop.record_agent_decision",
                return_value={"id": 13},
            ),
        ):
            res_angles = await workshop.step_angles(ctx)
            ctx.payloads["angles"] = res_angles.payload
            res_panel = await workshop.step_panel(ctx)

        best = res_panel.payload.get("best") or []
        assert len(best) == 3
        assert {b["format"] for b in best} == {"carousel", "reel", "post"}
        for proposal in best:
            assert "panel" in proposal
            assert proposal["panel"].get("score", 0) > 0

    @pytest.mark.asyncio
    async def test_angles_insufficient_count_raises_retry_error(self):
        """Si Gemini devuelve menos de 3 ángulos, step_angles falla con error de reintento."""
        gemini_response = json.dumps({"angles": [{"format": "reel", "angle": "Ángulo único"}]})
        workshop = RapidReactionWorkshop()
        ctx = WorkshopContext(
            session_id="session-rr-5",
            account_id=1,
            account=_ACCOUNT,
            trigger="manual",
            input={"topic": "Novedad"},
            metadata={},
            payloads=dict(_EXTRACT_PAYLOAD),
        )

        with patch(
            "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content",
            AsyncMock(return_value=gemini_response),
        ):
            with pytest.raises(WorkshopStepError) as exc_info:
                await workshop.step_angles(ctx)

        assert exc_info.value.code == "unreadable"
