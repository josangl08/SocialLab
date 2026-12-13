"""
Smoke 2026-11-13 (3): las decisiones de Plan, Panel y Producción del Editorial no traen
`related_proposal_id`, y al borrar un borrador `related_post_id` pasa a nulo (FK
`ON DELETE SET NULL`). `enrich_decisions` resuelve la propuesta desde el subpaso
(`substep_id` → sesión → `metadata.proposal_id`), como se guardan en producción.
"""

from typing import Any, Dict, List

from services.hermes.workshops.mind_service import enrich_decisions
from tests.fake_supabase import FakeSupabase

PROPOSAL_ID = "prop-week-1"
SESSION_ID = "sess-week-1"


def _db(posts: List[Dict[str, Any]]) -> FakeSupabase:
    return FakeSupabase(
        {
            "posts": posts,
            "content_proposals": [
                {
                    "id": PROPOSAL_ID,
                    "account_id": 1,
                    "week_start": "2026-11-16",
                    "slots": [{"post_id": 902, "post_type": "story", "theme": "Mercados locales"}],
                }
            ],
            "workshop_substeps": [
                {"id": 124, "session_id": SESSION_ID, "step_key": "plan"},
                {"id": 126, "session_id": SESSION_ID, "step_key": "produce"},
                {"id": 999, "session_id": "sess-sin-propuesta", "step_key": "produce"},
            ],
            "workshop_sessions": [
                {"id": SESSION_ID, "metadata": {"proposal_id": PROPOSAL_ID}},
                {"id": "sess-sin-propuesta", "metadata": {}},
            ],
            "instagram_accounts": [
                {"id": 1, "primary_timezone": "Asia/Kuala_Lumpur", "detected_timezone": None}
            ],
            "monthly_campaigns": [],
        }
    )


def test_production_decision_with_live_post_gets_week_and_slot_title_from_substep() -> None:
    db = _db(
        [
            {
                "id": 902,
                "post_type": "story",
                "content_format": "story",
                "scheduled_at": "2026-11-17T13:00:00Z",
                "instagram_account_id": 1,
            }
        ]
    )
    decisions = [
        {
            "id": 1,
            "account_id": 1,
            "decision_type": "supabase_create_post",
            "related_post_id": 902,
            "related_proposal_id": None,
            "substep_id": 126,
        }
    ]

    enriched = enrich_decisions(db, decisions)

    assert enriched[0]["proposal_week_start"] == "2026-11-16"
    assert "mar, 17 nov" in enriched[0]["target_label"]
    assert "Mercados locales" in enriched[0]["target_label"]


def test_production_decision_whose_post_was_deleted_reads_pieza_descartada() -> None:
    db = _db([])
    # Tras borrar el post la FK deja `related_post_id` a nulo
    decisions = [
        {
            "id": 2,
            "account_id": 1,
            "decision_type": "supabase_create_post",
            "related_post_id": None,
            "related_proposal_id": None,
            "substep_id": 126,
        }
    ]

    enriched = enrich_decisions(db, decisions)

    assert enriched[0]["target_label"] == "Pieza descartada"
    assert enriched[0]["proposal_week_start"] == "2026-11-16"


def test_plan_and_panel_decisions_group_under_the_week_without_claiming_a_piece() -> None:
    db = _db([])
    decisions = [
        {
            "id": 3,
            "account_id": 1,
            "decision_type": "editorial_plan_slot",
            "related_post_id": None,
            "related_proposal_id": None,
            "substep_id": 124,
        },
        {
            "id": 4,
            "account_id": 1,
            "decision_type": "editorial_panel",
            "related_post_id": None,
            "related_proposal_id": None,
            "substep_id": 124,
        },
    ]

    enriched = enrich_decisions(db, decisions)

    assert [d["proposal_week_start"] for d in enriched] == ["2026-11-16", "2026-11-16"]
    assert all(d["target_label"] != "Pieza descartada" for d in enriched)


def test_decision_whose_session_has_no_proposal_stays_unlabeled() -> None:
    db = _db([])
    decisions = [
        {
            "id": 5,
            "account_id": 1,
            "decision_type": "supabase_create_post",
            "related_post_id": None,
            "related_proposal_id": None,
            "substep_id": 999,
        }
    ]

    enriched = enrich_decisions(db, decisions)

    assert enriched[0]["target_label"] is None
    assert enriched[0]["proposal_week_start"] is None


def test_explicit_related_proposal_id_wins_over_substep() -> None:
    db = _db([])
    decisions = [
        {
            "id": 6,
            "account_id": 1,
            "decision_type": "supabase_create_proposal",
            "related_post_id": None,
            "related_proposal_id": PROPOSAL_ID,
            "substep_id": 999,
        }
    ]

    enriched = enrich_decisions(db, decisions)

    assert enriched[0]["target_label"] == "Propuesta semanal"
    assert enriched[0]["proposal_week_start"] == "2026-11-16"
