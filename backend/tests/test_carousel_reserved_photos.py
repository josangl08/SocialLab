"""
Tests adversariales desde specs/carousel-multiphoto/spec.md y design.md (AD-1, AD-2)
para la reserva de fotos de carrusel (láminas 2 a 5).

Escenarios cubiertos:
- Foto de una lámina secundaria (2-5) en post draft/scheduled/published no se ofrece en _filter_unavailable_drive_files.
- Foto de lámina en post rejected o borrado vuelve a estar libre.
- Aislamiento por instagram_account_id: la reserva en cuenta B no bloquea la foto en cuenta A.
- content_structure ausente o malformado no rompe el filtrado.
- Helper puro slide_drive_ids en services.post_media.
- _regenerate_plan_slot excluye fotos de carousel_photos y slides de otros slots del plan.
- _regenerate_plan_slot para un slot carrusel pide mantener 2-5 fotos y conserva carousel_photos.
"""

import copy
import json
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.hermes.orchestrator import _filter_unavailable_drive_files
from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from tests.fake_supabase import FakeSupabase, _Query


class _NotProxy:
    def __init__(self, query: "_FakeQueryWithNot"):
        self._query = query

    def is_(self, col: str, val: Any) -> "_FakeQueryWithNot":
        if val == "null":
            self._query.filters.append(lambda r: r.get(col) is not None)
        else:
            self._query.filters.append(lambda r: r.get(col) != val)
        return self._query


class _FakeQueryWithNot(_Query):
    @property
    def not_(self) -> _NotProxy:
        return _NotProxy(self)


class _FakeSupabaseWithNot(FakeSupabase):
    def table(self, name: str) -> _FakeQueryWithNot:
        return _FakeQueryWithNot(self.store, name)


# ---------------------------------------------------------------------------
# 1. Helper puro slide_drive_ids (AD-1)
# ---------------------------------------------------------------------------


def test_slide_drive_ids_extracts_valid_ids_and_handles_malformed_inputs():
    from services.post_media import slide_drive_ids

    structure = {
        "slides": [
            {"index": 0, "drive_file_id": "cover-1"},
            {"index": 1, "drive_file_id": "slide-2"},
            {"index": 2, "media_url": "https://storage.test/slide_3.jpg"},
            {"index": 3, "drive_file_id": ""},
            {"index": 4, "drive_file_id": None},
            None,
            "invalid-slide",
            {"index": 5, "drive_file_id": "slide-5"},
        ]
    }
    assert slide_drive_ids(structure) == {"cover-1", "slide-2", "slide-5"}
    assert slide_drive_ids(None) == set()
    assert slide_drive_ids({}) == set()
    assert slide_drive_ids({"slides": None}) == set()
    assert slide_drive_ids({"slides": "not-a-list"}) == set()
    assert slide_drive_ids("not-a-dict") == set()


def test_slide_drive_ids_reads_image_id_and_source_drive_id():
    """
    Scenario: Lámina guardada desde la Sala de revisión
    WHEN una lámina identifica su foto con image_id o source_drive_id en vez de drive_file_id
    THEN esa foto cuenta como usada y no se ofrece para otro post.
    """
    from services.post_media import slide_drive_ids

    structure = {
        "slides": [
            {"index": 0, "drive_file_id": "cover-1", "image_id": "ignored"},
            {"index": 1, "image_id": "slide-2"},
            {"index": 2, "source_drive_id": "slide-3"},
            {"index": 3, "drive_file_id": "", "image_id": "slide-4"},
        ]
    }
    assert slide_drive_ids(structure) == {"cover-1", "slide-2", "slide-3", "slide-4"}


# ---------------------------------------------------------------------------
# 2. _filter_unavailable_drive_files reserva fotos 2-5 de láminas (AD-1)
# ---------------------------------------------------------------------------


def test_filter_unavailable_drive_files_reserves_carousel_slide_photos_across_statuses():
    """
    Scenario: Foto de una lámina secundaria
    WHEN un carrusel en draft, scheduled o published usa fotos 2-5 en content_structure.slides
    THEN ninguna de esas fotos se ofrece para planificar otra semana u otro post.
    """
    db = _FakeSupabaseWithNot(
        {
            "posts": [
                {
                    "id": 1,
                    "instagram_account_id": 1,
                    "status": "draft",
                    "drive_file_id": "cover-draft",
                    "content_structure": {
                        "slides": [
                            {"index": 0, "drive_file_id": "cover-draft"},
                            {"index": 1, "drive_file_id": "slide-draft-2"},
                            {"index": 2, "drive_file_id": "slide-draft-3"},
                        ]
                    },
                },
                {
                    # Post carrusel sin drive_file_id en cabecera: solo en slides
                    "id": 2,
                    "instagram_account_id": 1,
                    "status": "scheduled",
                    "drive_file_id": None,
                    "content_structure": {
                        "slides": [
                            {"index": 0, "drive_file_id": "slide-sched-1"},
                            {"index": 1, "drive_file_id": "slide-sched-2"},
                            {"index": 2, "drive_file_id": "slide-sched-3"},
                            {"index": 3, "drive_file_id": "slide-sched-4"},
                            {"index": 4, "drive_file_id": "slide-sched-5"},
                        ]
                    },
                },
                {
                    "id": 3,
                    "instagram_account_id": 1,
                    "status": "published",
                    "drive_file_id": "cover-pub",
                    "content_structure": {
                        "slides": [
                            {"index": 0, "drive_file_id": "cover-pub"},
                            {"index": 1, "drive_file_id": "slide-pub-2"},
                        ]
                    },
                },
            ],
            "content_proposals": [],
        }
    )

    candidate_ids = [
        "cover-draft",
        "slide-draft-2",
        "slide-draft-3",
        "slide-sched-1",
        "slide-sched-2",
        "slide-sched-3",
        "slide-sched-4",
        "slide-sched-5",
        "cover-pub",
        "slide-pub-2",
        "file-free",
    ]
    files = [{"id": fid, "name": f"{fid}.jpg"} for fid in candidate_ids]

    with patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db):
        result = _filter_unavailable_drive_files(files, account_id=1)

    assert [f["id"] for f in result] == ["file-free"]


def test_filter_unavailable_drive_files_releases_rejected_and_deleted_post_slides():
    """
    Invariante: las fotos de láminas de un post rejected o borrado vuelven a estar libres.
    """
    db = _FakeSupabaseWithNot(
        {
            "posts": [
                {
                    "id": 10,
                    "instagram_account_id": 1,
                    "status": "rejected",
                    "drive_file_id": "cover-rej",
                    "content_structure": {
                        "slides": [
                            {"index": 0, "drive_file_id": "cover-rej"},
                            {"index": 1, "drive_file_id": "slide-rej-2"},
                            {"index": 2, "drive_file_id": "slide-rej-3"},
                        ]
                    },
                },
                {
                    "id": 11,
                    "instagram_account_id": 1,
                    "status": "draft",
                    "drive_file_id": "cover-active",
                    "content_structure": {
                        "slides": [
                            {"index": 0, "drive_file_id": "cover-active"},
                            {"index": 1, "drive_file_id": "slide-active-2"},
                        ]
                    },
                },
            ],
            "content_proposals": [],
        }
    )

    files = [
        {"id": "cover-rej"},
        {"id": "slide-rej-2"},
        {"id": "slide-rej-3"},
        {"id": "slide-deleted-2"},
        {"id": "cover-active"},
        {"id": "slide-active-2"},
    ]

    with patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db):
        result = _filter_unavailable_drive_files(files, account_id=1)

    result_ids = [f["id"] for f in result]
    assert result_ids == ["cover-rej", "slide-rej-2", "slide-rej-3", "slide-deleted-2"]

    # Simular borrado del post activo: sus fotos también quedan libres
    db.store["posts"] = [p for p in db.store["posts"] if p["id"] != 11]
    with patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db):
        after_delete = _filter_unavailable_drive_files(files, account_id=1)

    assert "slide-active-2" in [f["id"] for f in after_delete]


def test_filter_unavailable_drive_files_isolates_by_account_id():
    """
    Aislamiento: un carrusel de otra cuenta no reserva fotos para la cuenta actual.
    """
    db = _FakeSupabaseWithNot(
        {
            "posts": [
                {
                    "id": 20,
                    "instagram_account_id": 99,
                    "status": "draft",
                    "drive_file_id": "other-cover",
                    "content_structure": {
                        "slides": [
                            {"index": 0, "drive_file_id": "other-cover"},
                            {"index": 1, "drive_file_id": "other-slide-2"},
                        ]
                    },
                },
            ],
            "content_proposals": [],
        }
    )

    files = [{"id": "other-cover"}, {"id": "other-slide-2"}, {"id": "mine-free"}]
    with patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db):
        result = _filter_unavailable_drive_files(files, account_id=1)

    assert [f["id"] for f in result] == ["other-cover", "other-slide-2", "mine-free"]


def test_filter_unavailable_drive_files_tolerates_malformed_content_structure():
    """
    content_structure nulo o malformado en BD no rompe el filtro y sigue filtrando láminas válidas.
    """
    db = _FakeSupabaseWithNot(
        {
            "posts": [
                {
                    "id": 30,
                    "instagram_account_id": 1,
                    "status": "draft",
                    "drive_file_id": None,
                    "content_structure": None,
                },
                {
                    "id": 31,
                    "instagram_account_id": 1,
                    "status": "draft",
                    "drive_file_id": None,
                    "content_structure": {"slides": "corrupto"},
                },
                {
                    "id": 32,
                    "instagram_account_id": 1,
                    "status": "draft",
                    "drive_file_id": None,
                    "content_structure": {
                        "slides": [None, "texto", {"index": 1, "drive_file_id": "valid-slide-2"}]
                    },
                },
            ],
            "content_proposals": [],
        }
    )

    files = [{"id": "valid-slide-2"}, {"id": "free-1"}]
    with patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db):
        result = _filter_unavailable_drive_files(files, account_id=1)

    assert [f["id"] for f in result] == ["free-1"]


# ---------------------------------------------------------------------------
# 3. _regenerate_plan_slot excluye carousel_photos y slides de otros slots (AD-2)
# ---------------------------------------------------------------------------


def _extract_available_file_ids_from_decision(mock_decision_call) -> List[str]:
    context_blocks = mock_decision_call.kwargs.get("context") or []
    for block in context_blocks:
        title = (
            block.get("title") or block.get("label")
            if isinstance(block, dict)
            else getattr(block, "title", None)
        )
        if title == "Fotos disponibles":
            raw = (
                block.get("text") or block.get("content")
                if isinstance(block, dict)
                else getattr(block, "text", None)
            )
            parsed = json.loads(raw)
            return [item["id"] for item in parsed]
    raise AssertionError("No se encontró el bloque 'Fotos disponibles' en context")


@pytest.mark.asyncio
async def test_regenerate_plan_slot_excludes_other_slots_carousel_photos_and_slides():
    """
    Scenario: Regenerar un slot
    WHEN el usuario regenera un slot del plan
    THEN no se ofrecen al slot fotos usadas por drive_file_id, carousel_photos ni slides de otros slots.
    """
    drive_files = [
        {"id": "slot0-old", "name": "old.jpg"},
        {"id": "c1-cover", "name": "c1_cover.jpg"},
        {"id": "c1-slide-2", "name": "c1_2.jpg"},
        {"id": "c1-slide-3", "name": "c1_3.jpg"},
        {"id": "c2-cover", "name": "c2_cover.jpg"},
        {"id": "c2-slide-2", "name": "c2_2.jpg"},
        {"id": "free-photo-1", "name": "free1.jpg"},
        {"id": "free-photo-2", "name": "free2.jpg"},
    ]
    previous = {
        "slots": [
            {
                "day": "Lunes",
                "topic": "Post a replantear",
                "content_type": "post",
                "drive_file_id": "slot0-old",
            },
            {
                "day": "Miércoles",
                "topic": "Carrusel del plan",
                "content_type": "carousel",
                "drive_file_id": "c1-cover",
                "carousel_photos": ["c1-cover", "c1-slide-2", "c1-slide-3"],
            },
            {
                "day": "Viernes",
                "topic": "Carrusel ya producido",
                "content_type": "carousel",
                "drive_file_id": "c2-cover",
                "content_structure": {
                    "slides": [
                        {"index": 0, "drive_file_id": "c2-cover"},
                        {"index": 1, "drive_file_id": "c2-slide-2"},
                    ]
                },
            },
        ],
        "plan_context": {"drive_files": drive_files, "campaign": {}},
    }
    ctx = WorkshopContext(
        session_id="sess-regen-1",
        account_id=1,
        account={"id": 1, "user_id": "user-1", "default_language": "es"},
        trigger="manual",
        input={},
        metadata={},
        payloads={"plan": copy.deepcopy(previous)},
        slot_index=0,
    )

    workshop = EditorialWorkshop()
    with (
        patch(
            "services.hermes.workshops.editorial_workshop.generate_gemini_content",
            new_callable=AsyncMock,
        ) as mock_gemini,
        patch(
            "services.hermes.workshops.editorial_workshop.build_workshop_context", return_value=""
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.workshop_context_blocks", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop._build_strategy_context",
            return_value="Perfil",
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.record_agent_decision",
            return_value={"id": 10},
        ) as mock_decision,
    ):
        mock_gemini.return_value = json.dumps(
            {
                "day": "Lunes",
                "topic": "Nuevo tema",
                "content_type": "post",
                "drive_file_id": "free-photo-1",
                "rationale": "r",
                "confidence": 0.9,
            }
        )

        res = await workshop.step_plan(ctx)

    available_ids = _extract_available_file_ids_from_decision(mock_decision.call_args)
    for forbidden in ("c1-cover", "c1-slide-2", "c1-slide-3", "c2-cover", "c2-slide-2"):
        assert forbidden not in available_ids, (
            f"{forbidden} ya está en uso en otro slot y no debe ofrecerse"
        )
    assert "free-photo-1" in available_ids
    assert "free-photo-2" in available_ids

    # También en el prompt enviado a Gemini la línea "Fotos disponibles:" no contiene fotos ocupadas
    prompt_sent = mock_gemini.call_args.args[0]
    avail_line = next(
        line for line in prompt_sent.splitlines() if line.startswith("Fotos disponibles:")
    )
    avail_prompt_ids = [
        f["id"] for f in json.loads(avail_line.split("Fotos disponibles:", 1)[1].strip())
    ]
    assert set(avail_prompt_ids) == {"slot0-old", "free-photo-1", "free-photo-2"}
    assert res.payload["slots"][0]["drive_file_id"] == "free-photo-1"


@pytest.mark.asyncio
async def test_regenerate_plan_slot_for_carousel_requests_and_preserves_carousel_photos():
    """
    AD-2: al regenerar un slot de tipo carousel, el prompt pide mantener 2-5 fotos
    y devuelve carousel_photos sin invadir las fotos de otros slots.
    """
    drive_files = [
        {"id": "other-cover", "name": "oc.jpg"},
        {"id": "other-2", "name": "o2.jpg"},
        {"id": "free-1", "name": "f1.jpg"},
        {"id": "free-2", "name": "f2.jpg"},
        {"id": "free-3", "name": "f3.jpg"},
    ]
    previous = {
        "slots": [
            {
                "day": "Lunes",
                "topic": "Carrusel a replantear",
                "content_type": "carousel",
                "drive_file_id": "free-1",
                "carousel_photos": ["free-1", "free-2"],
            },
            {
                "day": "Jueves",
                "topic": "Otro carrusel",
                "content_type": "carousel",
                "drive_file_id": "other-cover",
                "carousel_photos": ["other-cover", "other-2"],
            },
        ],
        "plan_context": {"drive_files": drive_files, "campaign": {}},
    }
    ctx = WorkshopContext(
        session_id="sess-regen-2",
        account_id=1,
        account={"id": 1, "user_id": "user-1", "default_language": "es"},
        trigger="manual",
        input={},
        metadata={},
        payloads={"plan": copy.deepcopy(previous)},
        slot_index=0,
    )

    workshop = EditorialWorkshop()
    with (
        patch(
            "services.hermes.workshops.editorial_workshop.generate_gemini_content",
            new_callable=AsyncMock,
        ) as mock_gemini,
        patch(
            "services.hermes.workshops.editorial_workshop.build_workshop_context", return_value=""
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.workshop_context_blocks", return_value=[]
        ),
        patch(
            "services.hermes.workshops.editorial_workshop._build_strategy_context",
            return_value="Perfil",
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.record_agent_decision",
            return_value={"id": 11},
        ) as mock_decision,
    ):
        mock_gemini.return_value = json.dumps(
            {
                "day": "Lunes",
                "topic": "Carrusel replanteado",
                "content_type": "carousel",
                "drive_file_id": "free-1",
                "carousel_photos": ["free-1", "free-2", "free-3"],
                "rationale": "r",
                "confidence": 0.85,
            }
        )

        res = await workshop.step_plan(ctx)

    prompt_sent = mock_gemini.call_args.args[0]
    assert "carousel_photos" in prompt_sent
    assert "2" in prompt_sent and "5" in prompt_sent

    available_ids = _extract_available_file_ids_from_decision(mock_decision.call_args)
    assert "other-cover" not in available_ids
    assert "other-2" not in available_ids

    updated_slot = res.payload["slots"][0]
    assert updated_slot["carousel_photos"] == ["free-1", "free-2", "free-3"]
