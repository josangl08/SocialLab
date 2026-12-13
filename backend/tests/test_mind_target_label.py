"""
Tests desde spec.md y design.md (adversarial-tests) para target_label en español
en enrich_decisions de la Mente (backend/services/hermes/workshops/mind_service.py).

Contrato acordado (spec.md / design.md / tasks.md):
- Decisión con post existente: día en español y fecha en la zona de la cuenta,
  formato en español y título del slot de la propuesta si lo hay
  (ejemplo: "vie, 20 nov · Story · Sabores locales").
- Post ya borrado pero con related_proposal_id: "Pieza descartada" (antes decía "Propuesta semanal" o nada).
- Decisión sin post ni propuesta: target_label es None (nulo).
"""

from typing import Any, Dict, List
import pytest

from services.hermes.workshops.mind_service import enrich_decisions
from tests.fake_supabase import FakeSupabase


def test_target_label_existing_post_with_proposal_slot():
    """Con post existente y propuesta, target_label muestra día en español, fecha local, formato y título del slot."""
    post_id = 901
    proposal_id = "prop-mind-1"

    # En UTC es jueves 2026-11-19 a las 20:00:00Z.
    # En Asia/Kuala_Lumpur (+08:00) pasa a ser viernes 2026-11-20 a las 04:00:00.
    fake_db = FakeSupabase(
        {
            "posts": [
                {
                    "id": post_id,
                    "post_type": "story",
                    "content_format": "story",
                    "scheduled_at": "2026-11-19T20:00:00Z",
                    "instagram_account_id": 1,
                }
            ],
            "content_proposals": [
                {
                    "id": proposal_id,
                    "account_id": 1,
                    "week_start": "2026-11-16",
                    "slots": [
                        {
                            "post_id": post_id,
                            "post_type": "story",
                            "topic": "Sabores locales",
                            "theme": "Sabores locales",
                        },
                    ],
                }
            ],
            "instagram_accounts": [
                {
                    "id": 1,
                    "primary_timezone": "Asia/Kuala_Lumpur",
                    "detected_timezone": None,
                }
            ],
            "monthly_campaigns": [],
        }
    )

    decisions = [
        {
            "id": 1,
            "account_id": 1,
            "related_post_id": post_id,
            "related_proposal_id": proposal_id,
        }
    ]

    enriched = enrich_decisions(fake_db, decisions)
    target = enriched[0].get("target_label")
    assert target is not None

    # Debe contener día en español abreviado con fecha (vie, 20 nov) gracias a la conversión horaria
    assert "vie" in target.lower()
    assert "20 nov" in target.lower()

    # Debe contener formato en español capitalizado (Story)
    assert "Story" in target

    # Debe contener el título/tema del slot
    assert "Sabores locales" in target

    # La semana de la propuesta llega aparte para agrupar en la Mente (no se lee del texto)
    assert enriched[0].get("proposal_week_start") == "2026-11-16"


def test_target_label_deleted_post_with_proposal():
    """Si el post fue borrado pero tiene related_proposal_id, target_label es 'Pieza descartada'."""
    proposal_id = "prop-mind-2"

    fake_db = FakeSupabase(
        {
            "posts": [],  # El post ya no existe en la tabla posts
            "content_proposals": [
                {
                    "id": proposal_id,
                    "week_start": "2026-11-23",
                    "slots": [],
                }
            ],
            "instagram_accounts": [
                {
                    "id": 1,
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                }
            ],
            "monthly_campaigns": [],
        }
    )

    decisions = [
        {
            "id": 2,
            "account_id": 1,
            "related_post_id": 999,  # Post borrado
            "related_proposal_id": proposal_id,
        }
    ]

    enriched = enrich_decisions(fake_db, decisions)
    assert enriched[0].get("target_label") == "Pieza descartada"
    # Aunque el post se haya borrado, la decisión sigue agrupándose en la semana de su propuesta
    assert enriched[0].get("proposal_week_start") == "2026-11-23"


def test_target_label_no_post_no_proposal():
    """Decisión general sin post ni propuesta asociada tiene target_label nulo."""
    fake_db = FakeSupabase(
        {
            "posts": [],
            "content_proposals": [],
            "instagram_accounts": [
                {
                    "id": 1,
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": None,
                }
            ],
            "monthly_campaigns": [],
        }
    )

    decisions = [
        {
            "id": 3,
            "account_id": 1,
            "related_post_id": None,
            "related_proposal_id": None,
        }
    ]

    enriched = enrich_decisions(fake_db, decisions)
    assert enriched[0].get("target_label") is None
    assert enriched[0].get("proposal_week_start") is None
