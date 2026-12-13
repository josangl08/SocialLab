"""
Tests adversariales desde spec.md para canibalización en el Taller de Reciclaje.
Spec hermes-studio:
  "WHEN la cuenta ya habló de ese tema en los últimos 20 días
   THEN la línea se detiene en la sala de revisión avisando de canibalización"
Tarea:
  "Tests de canibalización de Reciclaje con captions recientes cortas o de palabras
   comunes ('Buenos días', 'Lo mejor de hoy'): no deben marcar canibalización;
   sí la marca una pieza que repite el tema de un post reciente de longitud normal"
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.repurposing_workshop import (
    CANIBALIZATION_DAYS,
    RepurposingWorkshop,
    _overlap,
)
from tests.fake_supabase import FakeSupabase


def _make_db(posts):
    return FakeSupabase({"posts": [dict(p) for p in posts]})


def _make_ctx(caption: str, account_id: int = 1) -> WorkshopContext:
    return WorkshopContext(
        session_id="session-rep-1",
        account_id=account_id,
        account={"id": account_id, "default_language": "es", "banned_phrases": []},
        trigger="manual",
        input={"source_post": "Tesis original"},
        metadata={},
        payloads={"repurpose": {"caption": caption, "format": "carousel"}},
    )


class TestRepurposingCannibalizationAdversarial:
    """Verifica que el cálculo de solapamiento y la detección de canibalización
    no disparen falsos positivos con saludos o frases comunes breves,
    pero sí detecten duplicación temática real en la ventana de 20 días."""

    def test_overlap_short_greeting_buenos_dias_below_threshold(self):
        """Un post reciente de saludo corto ('Buenos días') no debe superar el umbral de canibalización (0.5)."""
        recycled_caption = (
            "Buenos días a todos. Hoy analizamos las tres métricas clave "
            "para auditar tu embudo de ventas en Instagram sin perder tiempo."
        )
        recent_caption = "Buenos días"
        score = _overlap(recycled_caption, recent_caption)
        assert score <= 0.5, f"Esperado <= 0.5 para 'Buenos días', obtenido {score}"

    def test_overlap_common_phrase_lo_mejor_de_hoy_below_threshold(self):
        """Un post reciente de frase común ('Lo mejor de hoy') no debe superar el umbral de canibalización."""
        recycled_caption = (
            "Descubre lo mejor de hoy en estrategias orgánicas para captar clientes "
            "cualificados con carruseles educativos de alto impacto."
        )
        recent_caption = "Lo mejor de hoy"
        score = _overlap(recycled_caption, recent_caption)
        assert score <= 0.5, f"Esperado <= 0.5 para 'Lo mejor de hoy', obtenido {score}"

    def test_overlap_substantive_normal_length_repetition_above_threshold(self):
        """Dos posts de longitud normal que repiten el mismo tema específico deben superar el umbral."""
        post_a = (
            "Cinco errores críticos al planificar tu calendario editorial en Instagram "
            "que destruyen tu alcance orgánico y cómo evitarlos paso a paso."
        )
        post_b = (
            "Los cinco errores críticos al diseñar tu calendario editorial en Instagram "
            "que frenan tu alcance orgánico y la forma de resolverlos paso a paso."
        )
        score = _overlap(post_a, post_b)
        assert score > 0.5, (
            f"Esperado > 0.5 para posts con el mismo tema sustantivo, obtenido {score}"
        )

    def test_overlap_empty_or_whitespace_strings(self):
        """Cadenas vacías o con espacios devuelven 0.0 de solapamiento."""
        assert _overlap("", "Buenos días") == 0.0
        assert _overlap("Texto de prueba", "") == 0.0
        assert _overlap("", "") == 0.0
        assert _overlap("   ", "   ") == 0.0

    def test_overlap_different_topics_with_shared_stopwords(self):
        """Textos con temas totalmente distintos que comparten conectores y stopwords no superan el umbral."""
        post_a = (
            "La guía completa sobre la iluminación en vídeos para creadores de contenido digital"
        )
        post_b = (
            "El método de fijación de precios para servicios de consultoría estratégica en línea"
        )
        assert _overlap(post_a, post_b) <= 0.5

    @pytest.mark.asyncio
    async def test_step_control_ignores_short_greeting_buenos_dias(self):
        """Un post publicado hace 3 días con 'Buenos días' no debe detener el taller por canibalización."""
        recent_date = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        db = _make_db(
            [
                {
                    "id": 101,
                    "instagram_account_id": 1,
                    "content": "Buenos días",
                    "status": "published",
                    "publication_date": recent_date,
                }
            ]
        )
        workshop = RepurposingWorkshop()
        ctx = _make_ctx(
            "Buenos días a todos. Hoy compartimos una guía paso a paso para optimizar tus reels."
        )
        with patch(
            "services.hermes.workshops.repurposing_workshop.get_supabase_admin_client",
            return_value=db,
        ):
            res = await workshop.step_control(ctx)

        cannibalization_issues = [i for i in res.issues if "Canibalización" in i]
        assert not cannibalization_issues, (
            f"Falso positivo de canibalización detectado: {cannibalization_issues}"
        )

    @pytest.mark.asyncio
    async def test_step_control_ignores_common_phrase_lo_mejor_de_hoy(self):
        """Un post publicado hace 5 días con 'Lo mejor de hoy' no debe marcar canibalización."""
        recent_date = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
        db = _make_db(
            [
                {
                    "id": 102,
                    "instagram_account_id": 1,
                    "content": "Lo mejor de hoy",
                    "status": "published",
                    "publication_date": recent_date,
                }
            ]
        )
        workshop = RepurposingWorkshop()
        ctx = _make_ctx(
            "Lo mejor de hoy en automatización de contenidos con herramientas modernas de IA."
        )
        with patch(
            "services.hermes.workshops.repurposing_workshop.get_supabase_admin_client",
            return_value=db,
        ):
            res = await workshop.step_control(ctx)

        cannibalization_issues = [i for i in res.issues if "Canibalización" in i]
        assert not cannibalization_issues, (
            f"Falso positivo de canibalización detectado: {cannibalization_issues}"
        )

    @pytest.mark.asyncio
    async def test_step_control_flags_normal_length_substantive_overlap(self):
        """Una pieza que repite el tema de un post normal publicado hace 7 días sí debe marcar canibalización."""
        recent_date = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        db = _make_db(
            [
                {
                    "id": 201,
                    "instagram_account_id": 1,
                    "content": (
                        "Estrategias avanzadas de retención para reels educativos de Instagram: "
                        "cómo estructurar los primeros tres segundos y aumentar el tiempo de reproducción."
                    ),
                    "status": "published",
                    "publication_date": recent_date,
                }
            ]
        )
        workshop = RepurposingWorkshop()
        ctx = _make_ctx(
            "Estrategias avanzadas de retención para reels educativos en Instagram: "
            "estructura de los tres primeros segundos para disparar el tiempo de reproducción."
        )
        with patch(
            "services.hermes.workshops.repurposing_workshop.get_supabase_admin_client",
            return_value=db,
        ):
            res = await workshop.step_control(ctx)

        cannibalization_issues = [i for i in res.issues if "Canibalización" in i]
        assert len(cannibalization_issues) >= 1, (
            "Debe marcar canibalización ante repetición sustantiva de post reciente"
        )
        assert f"post 201 de los últimos {CANIBALIZATION_DAYS} días" in cannibalization_issues[0]

    @pytest.mark.asyncio
    async def test_step_control_ignores_post_older_than_20_days(self):
        """Un post con el mismo tema publicado hace 25 días (> 20 días) no debe generar canibalización."""
        old_date = (datetime.now(timezone.utc) - timedelta(days=25)).isoformat()
        db = _make_db(
            [
                {
                    "id": 301,
                    "instagram_account_id": 1,
                    "content": "Estrategias de retención para reels educativos en Instagram y tiempo de reproducción.",
                    "status": "published",
                    "publication_date": old_date,
                }
            ]
        )
        workshop = RepurposingWorkshop()
        ctx = _make_ctx(
            "Estrategias de retención para reels educativos en Instagram y tiempo de reproducción."
        )
        with patch(
            "services.hermes.workshops.repurposing_workshop.get_supabase_admin_client",
            return_value=db,
        ):
            res = await workshop.step_control(ctx)

        cannibalization_issues = [i for i in res.issues if "Canibalización" in i]
        assert not cannibalization_issues, (
            "No debe marcar canibalización si el post tiene más de 20 días"
        )

    @pytest.mark.asyncio
    async def test_step_control_ignores_other_account_posts(self):
        """Un post idéntico de otra cuenta (aislamiento por account_id) no debe generar canibalización."""
        recent_date = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        db = _make_db(
            [
                {
                    "id": 401,
                    "instagram_account_id": 999,  # Otra cuenta
                    "content": "Estrategias de retención para reels educativos en Instagram y tiempo de reproducción.",
                    "status": "published",
                    "publication_date": recent_date,
                }
            ]
        )
        workshop = RepurposingWorkshop()
        ctx = _make_ctx(
            "Estrategias de retención para reels educativos en Instagram y tiempo de reproducción.",
            account_id=1,
        )
        with patch(
            "services.hermes.workshops.repurposing_workshop.get_supabase_admin_client",
            return_value=db,
        ):
            res = await workshop.step_control(ctx)

        cannibalization_issues = [i for i in res.issues if "Canibalización" in i]
        assert not cannibalization_issues, (
            "Aislamiento por account_id: no debe solapar con posts de otra cuenta"
        )
