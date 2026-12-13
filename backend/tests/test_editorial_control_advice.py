"""
Tests desde spec.md y design.md (adversarial-tests) para la separación de
consejos (advice) e incidencias bloqueantes (issues) en el control del Editorial.

Ficheros bajo prueba:
- backend/services/hermes/workshops/editorial_workshop.py (step_control)
- backend/services/hermes/workshops/base_workshop.py (caption_control no modificado)
- backend/services/hermes/workshops/workshop_service.py (_summary)
"""

from typing import Any, Dict, List
from unittest.mock import patch
import pytest

from services.hermes.workshops.base_workshop import WorkshopContext, caption_control
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from services.hermes.workshops.workshop_service import _summary
from tests.fake_supabase import FakeSupabase


def _make_context(
    session_id: str, post_ids: List[int], banned_phrases: List[str] = None
) -> WorkshopContext:
    return WorkshopContext(
        session_id=session_id,
        account_id=1,
        account={
            "id": 1,
            "user_id": "user-adv-1",
            "timezone": "Europe/Madrid",
            "default_language": "es",
            "banned_phrases": banned_phrases or [],
        },
        trigger="manual",
        input={},
        metadata={},
        payloads={"produce": {"post_ids": post_ids}},
    )


# --- 1. Gancho bajo es consejo (advice) en el Editorial, no incidencia ---


@pytest.mark.asyncio
async def test_editorial_step_control_separates_low_hook_to_advice():
    """En el Editorial, un gancho por debajo de 70 va a piece['advice'] y no a
    piece['issues'] ni al listado global StepResult.issues; hook_score se conserva."""
    post_id = 501
    # Caption sin frases prohibidas pero sin gancho potente (score < 70)
    weak_caption = "Hoy presentamos novedades en el local. Ven a conocerlas."

    fake_db = FakeSupabase(
        {
            "posts": [
                {
                    "id": post_id,
                    "status": "draft",
                    "content": weak_caption,
                    "post_type": "post",
                    "content_format": "post",
                    "scheduled_at": "2026-11-16T18:00:00Z",
                    "drive_file_id": None,
                    "media_url": "https://storage.test/img.jpg",
                }
            ],
        }
    )

    workshop = EditorialWorkshop()
    ctx = _make_context("sess-adv-1", [post_id])

    with patch(
        "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
        return_value=fake_db,
    ):
        res = await workshop.step_control(ctx)

    pieces = res.payload.get("pieces") or []
    assert len(pieces) == 1
    piece = pieces[0]

    # hook_score se conserva
    assert piece["hook_score"] < 70

    # piece['advice'] debe contener el consejo del gancho
    advice = piece.get("advice") or []
    assert len(advice) >= 1
    assert any("Gancho por debajo de 70" in str(a) for a in advice)

    # piece['issues'] NO debe contener el gancho bajo
    issues = piece.get("issues") or []
    assert not any("Gancho por debajo de 70" in str(i) for i in issues)
    assert len(issues) == 0

    # res.issues (global) tampoco debe contenerlo
    assert not any("Gancho por debajo de 70" in str(i) for i in res.issues)
    assert len(res.issues) == 0


# --- 2. Incidencias bloqueantes siguen siendo incidencias ---


@pytest.mark.asyncio
async def test_editorial_step_control_retains_blocking_issues():
    """Siguen siendo incidencias bloqueantes:
    - Banned phrases (BLOCKING_LINT_CODES)
    - Sin hora de publicación
    - Dos publicaciones el mismo día
    - Foto que no cabe en el feed
    """
    p1 = 601  # Banned phrase
    p2 = 602  # Sin hora de publicación
    p3 = 603  # Mismo día que p1 (2026-11-16)

    banned = ["palabra_prohibida"]
    fake_db = FakeSupabase(
        {
            "posts": [
                {
                    "id": p1,
                    "status": "draft",
                    "content": "Texto con palabra_prohibida aquí.",
                    "post_type": "post",
                    "content_format": "post",
                    "scheduled_at": "2026-11-16T10:00:00Z",
                    "drive_file_id": None,
                    "media_url": "https://storage.test/img1.jpg",
                },
                {
                    "id": p2,
                    "status": "draft",
                    "content": "Texto normal pero sin hora de publicación.",
                    "post_type": "post",
                    "content_format": "post",
                    "scheduled_at": None,
                    "drive_file_id": None,
                    "media_url": "https://storage.test/img2.jpg",
                },
                {
                    "id": p3,
                    "status": "draft",
                    "content": "Otro post programado para el mismo día.",
                    "post_type": "post",
                    "content_format": "post",
                    "scheduled_at": "2026-11-16T19:00:00Z",
                    "drive_file_id": "drive-size-err",
                    "media_url": None,
                },
            ],
        }
    )

    workshop = EditorialWorkshop()
    ctx = _make_context("sess-adv-2", [p1, p2, p3], banned_phrases=banned)

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=fake_db,
        ),
        patch(
            "services.hermes.workshops.editorial_workshop._feed_size_issues",
            return_value={p3: "La foto no cabe en el feed: recórtala a 4:5"},
        ),
    ):
        res = await workshop.step_control(ctx)

    pieces_by_id = {p["post_id"]: p for p in res.payload.get("pieces") or []}

    # p1 tiene aviso por frase prohibida (SLOP_DETECTED) y dos publicaciones el mismo día
    p1_issues = pieces_by_id[p1].get("issues") or []
    assert any("expresiones con sonido a IA" in i for i in p1_issues)
    assert any("Dos publicaciones el mismo día" in i for i in p1_issues)

    # p2 tiene "Sin hora de publicación"
    p2_issues = pieces_by_id[p2].get("issues") or []
    assert any("Sin hora de publicación" in i for i in p2_issues)

    # p3 tiene foto que no cabe y dos publicaciones el mismo día
    p3_issues = pieces_by_id[p3].get("issues") or []
    assert any("no cabe en el feed" in i for i in p3_issues)
    assert any("Dos publicaciones el mismo día" in i for i in p3_issues)

    # El resultado global contiene todas las incidencias bloqueantes
    assert len(res.issues) >= 4


@pytest.mark.asyncio
async def test_editorial_step_control_empty_posts_is_issue():
    """Si producción no creó ninguna publicación, sigue siendo incidencia bloqueante."""
    fake_db = FakeSupabase({"posts": []})
    workshop = EditorialWorkshop()
    ctx = _make_context("sess-adv-empty", [])

    with patch(
        "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
        return_value=fake_db,
    ):
        res = await workshop.step_control(ctx)

    assert "La producción no creó ninguna publicación" in res.issues


# --- 3. caption_control (Reacción Rápida y Reciclaje) no cambia ---


def test_caption_control_keeps_low_hook_as_issue():
    """caption_control no se modifica: en los demás talleres (Reacción Rápida, Reciclaje),
    un gancho bajo sigue figurando en issues y activando la revisión."""
    weak_caption = "Hoy presentamos novedades en el local. Ven a conocerlas."
    res = caption_control(weak_caption, language="es")

    assert res["lint"]["hook"]["score"] < 70
    assert any("Gancho por debajo de 70" in str(i) for i in res["issues"])


# --- 4. Semana con solo consejos deja el resumen en 'Listo para revisar' ---


@pytest.mark.asyncio
async def test_week_with_only_advice_leaves_summary_ready():
    """Una semana con posts que solo tienen gancho bajo (consejo) y ninguna incidencia
    bloqueante genera 0 issues y el resumen de la sesión queda 'Listo para revisar'."""
    post_id = 701
    weak_caption = "Texto simple sin gancho espectacular pero sin fallos."

    fake_db = FakeSupabase(
        {
            "posts": [
                {
                    "id": post_id,
                    "status": "draft",
                    "content": weak_caption,
                    "post_type": "post",
                    "content_format": "post",
                    "scheduled_at": "2026-11-16T18:00:00Z",
                    "drive_file_id": None,
                    "media_url": "https://storage.test/img.jpg",
                }
            ],
        }
    )

    workshop = EditorialWorkshop()
    ctx = _make_context("sess-adv-ready", [post_id])

    with patch(
        "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
        return_value=fake_db,
    ):
        step_res = await workshop.step_control(ctx)

    assert len(step_res.issues) == 0

    session_data = {
        "status": "review",
        "metadata": {
            "review_issues": step_res.issues,
        },
    }
    assert _summary(session_data) == "Listo para revisar"
