"""Contexto de rendimiento del borrador mensual (AD-6)."""

from unittest.mock import MagicMock, patch

from services.hermes import monthly_strategy
from services.hermes.prompts import get_monthly_strategy_prompt


def _prompt(**context) -> str:
    with (
        patch("services.hermes.prompts.get_supabase_admin_client") as mock_get_client,
        patch("services.hermes.prompts.get_active_brand_rules", return_value=[]),
    ):
        mock_get_client.return_value.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
            data=[{"id": 7}]
        )
        return get_monthly_strategy_prompt(7, "2026-11-01", **context)


def test_prompt_with_all_sources():
    prompt = _prompt(
        niche_brief="Reels cortos",
        outliers_summary='- "Hook"',
        audit_summary="- Bio sin CTA",
        references_summary="- @chef: 3 posts/semana",
    )
    assert (
        "Cuentas de referencia (qué publican y qué les funciona):\n- @chef: 3 posts/semana"
        in prompt
    )
    assert "Tendencias del nicho:\nReels cortos" in prompt
    assert "Publicaciones que más destacaron el último mes:" in prompt
    assert "Puntos pendientes de la auditoría del perfil:\n- Bio sin CTA" in prompt


def test_prompt_without_sources_has_no_empty_blocks():
    prompt = _prompt()
    assert "Contexto de rendimiento" not in prompt
    assert "Tendencias del nicho" not in prompt
    assert "Material disponible en Drive" not in prompt


def test_gather_context_survives_failing_source():
    with (
        patch.object(
            monthly_strategy, "run_niche_research_for_account", side_effect=RuntimeError("boom")
        ),
        patch.object(
            monthly_strategy,
            "_monthly_outliers_summary",
            return_value='- "Hook" (x, 3.2x la mediana)',
        ),
        patch.object(monthly_strategy, "_monthly_audit_summary", return_value=""),
        patch.object(
            monthly_strategy,
            "reference_summary_for_prompt",
            return_value="- @chef: 1000 seguidores",
        ),
        patch.object(
            monthly_strategy,
            "build_performance_learning_context",
            return_value="",
            create=True,
        ),
        patch.object(
            monthly_strategy,
            "run_visual_performance_skill",
            return_value={"summary": "No hay suficientes", "sufficient": False},
            create=True,
        ),
        patch.object(
            monthly_strategy,
            "_monthly_inventory_summary",
            return_value=None,
            create=True,
        ),
    ):
        context = monthly_strategy._gather_monthly_context(7)
    assert context == {
        "niche_brief": None,
        "outliers_summary": '- "Hook" (x, 3.2x la mediana)',
        "audit_summary": None,
        "references_summary": "- @chef: 1000 seguidores",
        "learning_summary": None,
        "visual_perf_summary": None,
        "inventory_summary": None,
    }


def test_outliers_summary_top5_with_multiple():
    items = [
        {"hook_text": f"Hook {i}", "formula_name": "Curiosidad", "outlier_multiple": 5 - i}
        for i in range(6)
    ]
    items.append({"hook_text": "Sin datos", "formula_name": None, "outlier_multiple": None})
    with (
        patch.object(monthly_strategy, "get_supabase_admin_client"),
        patch.object(monthly_strategy, "AnalyticsService") as mock_service,
    ):
        mock_service.return_value.get_swipe_file.return_value = {"items": items}
        summary = monthly_strategy._monthly_outliers_summary(7)
        mock_service.return_value.get_swipe_file.assert_called_once_with(7, days=30)
    assert summary.count("\n") == 4
    assert "Hook 0" in summary and "Hook 5" not in summary and "Sin datos" not in summary


def test_audit_summary_lists_failed_items_only():
    with (
        patch.object(monthly_strategy, "get_supabase_admin_client") as mock_get_client,
        patch.object(
            monthly_strategy,
            "audit_profile",
            return_value={
                "score": 50,
                "items": [
                    {"label": "Bio con CTA", "weight": 10, "tip": "Añade un CTA", "passed": False},
                    {"label": "Foto", "weight": 5, "tip": "x", "passed": True},
                ],
            },
        ),
    ):
        mock_get_client.return_value.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(
            data=[{"id": 7}]
        )
        summary = monthly_strategy._monthly_audit_summary(7)
    assert summary == "- Bio con CTA (peso 10): Añade un CTA"


def _patch_base_monthly_sources(
    *,
    learning: str = "",
    visual_res: dict | None = None,
    inventory: str | None = None,
    learning_exc: Exception | None = None,
    visual_exc: Exception | None = None,
    inventory_exc: Exception | None = None,
):
    return (
        patch.object(
            monthly_strategy, "run_niche_research_for_account", return_value={"brief": ""}
        ),
        patch.object(monthly_strategy, "_monthly_outliers_summary", return_value=""),
        patch.object(monthly_strategy, "_monthly_audit_summary", return_value=""),
        patch.object(monthly_strategy, "reference_summary_for_prompt", return_value=""),
        patch.object(
            monthly_strategy,
            "build_performance_learning_context",
            side_effect=learning_exc if learning_exc else None,
            return_value=learning,
            create=True,
        ),
        patch.object(
            monthly_strategy,
            "run_visual_performance_skill",
            side_effect=visual_exc if visual_exc else None,
            return_value=visual_res or {"summary": "", "sufficient": False},
            create=True,
        ),
        patch.object(
            monthly_strategy,
            "_monthly_inventory_summary",
            side_effect=inventory_exc if inventory_exc else None,
            return_value=inventory,
            create=True,
        ),
    )


def test_gather_context_strips_learning_summary_and_passes_inventory():
    patches = _patch_base_monthly_sources(
        learning="\n\nLecciones de rendimiento:\n- Carruseles educativos +40%",
        visual_res={"summary": "Fotos luminosas rinden 2x.", "sufficient": True},
        inventory="- Fotos analizadas y sin usar en Drive (aprox.): 14",
    )
    with (
        patches[0],
        patches[1],
        patches[2],
        patches[3],
        patches[4],
        patches[5],
        patches[6],
    ):
        context = monthly_strategy._gather_monthly_context(7)

    assert context["learning_summary"] == "Lecciones de rendimiento:\n- Carruseles educativos +40%"
    assert context["visual_perf_summary"] == "Fotos luminosas rinden 2x."
    assert context["inventory_summary"] == "- Fotos analizadas y sin usar en Drive (aprox.): 14"


def test_gather_context_omits_visual_summary_when_not_sufficient():
    patches = _patch_base_monthly_sources(
        visual_res={
            "summary": "Todavía no hay suficientes posts publicados con análisis visual.",
            "sufficient": False,
        },
        inventory="- Fotos analizadas y sin usar en Drive (aprox.): 8",
    )
    with (
        patches[0],
        patches[1],
        patches[2],
        patches[3],
        patches[4],
        patches[5],
        patches[6],
    ):
        context = monthly_strategy._gather_monthly_context(7)

    assert context["visual_perf_summary"] is None
    assert context["inventory_summary"] == "- Fotos analizadas y sin usar en Drive (aprox.): 8"


def test_gather_context_survives_failing_new_source():
    patches = _patch_base_monthly_sources(
        learning="\n\nDirectiva de Radar: priorizar behind the scenes",
        visual_res={"summary": "Planos detalle rinden mejor.", "sufficient": True},
        inventory_exc=RuntimeError("db timeout"),
    )
    with (
        patches[0],
        patches[1],
        patches[2],
        patches[3],
        patches[4],
        patches[5],
        patches[6],
    ):
        context = monthly_strategy._gather_monthly_context(7)

    assert context["inventory_summary"] is None
    assert context["learning_summary"] == "Directiva de Radar: priorizar behind the scenes"
    assert context["visual_perf_summary"] == "Planos detalle rinden mejor."


def test_prompt_with_learning_visual_and_inventory_blocks():
    prompt = _prompt(
        learning_summary="Directivas de Radar:\n- Mostrar proceso",
        visual_perf_summary="Las fotos de estudio superan la mediana.",
        inventory_summary="- Fotos analizadas y sin usar en Drive (aprox.): 14\n- Déficit estimado: 6 fotos",
    )

    assert "Contexto de rendimiento de la cuenta:" in prompt
    assert "Directivas de Radar:\n- Mostrar proceso" in prompt
    assert "Las fotos de estudio superan la mediana." in prompt
    assert (
        "Material disponible en Drive:\n- Fotos analizadas y sin usar en Drive (aprox.): 14"
        in prompt
    )


def test_prompt_instructs_shot_list_format_and_personal_storyline_limit():
    prompt = _prompt()

    assert "supabase_create_monthly_campaign" in prompt
    assert "shot_list" in prompt
    assert "format" in prompt
    assert "brief" in prompt
    for fmt in ("post", "carousel", "story", "reel"):
        assert fmt in prompt
    assert "personal_storyline" in prompt
    lower = prompt.lower()
    assert "sugerencia" in lower or "como mucho 1" in lower or "máximo 1" in lower


def test_gather_context_whitespace_learning_summary_becomes_none():
    patches = _patch_base_monthly_sources(learning="\n\n   \n")
    with (
        patches[0],
        patches[1],
        patches[2],
        patches[3],
        patches[4],
        patches[5],
        patches[6],
    ):
        context = monthly_strategy._gather_monthly_context(7)

    assert context["learning_summary"] is None
