"""
Tests desde spec.md y design.md (adversarial-tests) para el resumen del cajón
y el borrado de recortes de Storage al descartar.

Fichero bajo prueba:
- backend/services/hermes/workshops/review_slot_service.py (recalcula review_issues, borra recorte en discard_post_slot)
- backend/services/hermes/workshops/workshop_service.py (_summary con concordancia)
- backend/services/hermes/workshops/editorial_workshop.py (_retire_proposal borra recortes de Storage)
"""

from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest

from services.hermes.workshops.editorial_workshop import _retire_proposal
from services.hermes.workshops.review_slot_service import (
    crop_post,
    discard_post_slot,
)
from services.hermes.workshops.workshop_service import _summary
from tests.fake_supabase import FakeSupabase


class StorageMockBucket:
    def __init__(self):
        self.uploaded: Dict[str, bytes] = {}
        self.removed: List[List[str]] = []
        self.fail_on_remove = False

    def upload(self, path: str, data: bytes, options: Any = None):
        self.uploaded[path] = data
        return {"Key": path}

    def remove(self, paths: List[str]):
        if self.fail_on_remove:
            raise RuntimeError("Storage network failure")
        self.removed.append(list(paths))
        return [{"name": p} for p in paths]

    def get_public_url(self, path: str) -> str:
        return f"https://storage.test/{path}"


class MockClientWithStorage(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.bucket = StorageMockBucket()

    @property
    def storage(self):
        m = MagicMock()
        m.from_.return_value = self.bucket
        return m


# --- 1. Concordancia en _summary (Hub) ---


def test_hub_summary_concordance():
    """El resumen del hub debe decir:
    - 'Listo para revisar' si no hay incidencias
    - '1 incidencia' con exactamente 1 incidencia (concordancia en singular)
    - 'N incidencias' con 2 o más incidencias
    """
    review_session_0 = {"status": "review", "metadata": {"review_issues": []}}
    review_session_none = {"status": "review", "metadata": {}}
    review_session_1 = {
        "status": "review",
        "metadata": {"review_issues": ["Post 1: La foto no cabe en el feed"]},
    }
    review_session_3 = {"status": "review", "metadata": {"review_issues": ["i1", "i2", "i3"]}}

    assert _summary(review_session_0) == "Listo para revisar"
    assert _summary(review_session_none) == "Listo para revisar"
    assert _summary(review_session_1) == "1 incidencia"
    assert _summary(review_session_3) == "3 incidencias"


# --- 2. Recalcular metadata.review_issues al recortar ---


@pytest.mark.asyncio
async def test_crop_post_updates_session_review_issues():
    """Recortar una pieza con incidencia de tamaño quita la incidencia del subpaso
    control y baja en 1 las review_issues del metadata de la sesión."""
    session_id = "sess-crop-summary-1"
    proposal_id = "prop-crop-summary-1"
    post_id = 101

    fake_db = MockClientWithStorage(
        {
            "workshop_sessions": [
                {
                    "id": session_id,
                    "status": "review",
                    "metadata": {
                        "review_issues": [
                            f"Post {post_id}: La foto no cabe en el feed: recórtala a 4:5",
                            "Post 102: Texto demasiado largo",
                        ]
                    },
                }
            ],
            "content_proposals": [
                {
                    "id": proposal_id,
                    "slots": [
                        {"post_id": post_id, "image_id": "drive-img-101", "post_type": "post"},
                        {"post_id": 102, "image_id": "drive-img-102", "post_type": "post"},
                    ],
                }
            ],
            "posts": [
                {
                    "id": post_id,
                    "user_id": "user-1",
                    "status": "draft",
                    "post_type": "post",
                    "drive_file_id": "drive-img-101",
                },
                {
                    "id": 102,
                    "status": "draft",
                    "post_type": "post",
                    "drive_file_id": "drive-img-102",
                },
            ],
            "workshop_substeps": [
                {
                    "id": "substep-control-1",
                    "session_id": session_id,
                    "step_key": "control",
                    "payload": {
                        "issues": [
                            f"Post {post_id}: La foto no cabe en el feed: recórtala a 4:5",
                            "Post 102: Texto demasiado largo",
                        ],
                        "pieces": [
                            {
                                "post_id": post_id,
                                "issues": ["La foto no cabe en el feed: recórtala a 4:5"],
                            },
                            {
                                "post_id": 102,
                                "issues": ["Texto demasiado largo"],
                            },
                        ],
                    },
                }
            ],
        }
    )

    with (
        patch(
            "services.hermes.workshops.review_slot_service.TelegramService._download_drive_image",
            return_value=b"fake-image-bytes",
        ),
        patch(
            "services.hermes.workshops.review_slot_service.crop_to_feed",
            return_value=b"fake-cropped-bytes",
        ),
        patch(
            "services.hermes.workshops.review_slot_service.apply_slot_image",
            return_value="https://storage.test/telegram/prop-crop-summary-1_101.jpg",
        ),
    ):
        res = await crop_post(
            fake_db, session_id, proposal_id, post_id, anchor=0.5, user_id="user-1"
        )
        assert "media_url" in res

    # Comprobar que en workshop_sessions se actualizó metadata.review_issues
    sess_row = fake_db.table("workshop_sessions").select("*").eq("id", session_id).execute().data[0]
    issues = sess_row.get("metadata", {}).get("review_issues", [])
    assert len(issues) == 1
    assert "Texto demasiado largo" in issues[0]
    assert not any("no cabe en el feed" in i for i in issues)


# --- 3. Recalcular metadata.review_issues al descartar un slot ---


def test_discard_post_slot_updates_session_review_issues():
    """Descartar una pieza quita sus incidencias de metadata.review_issues de la sesión,
    dejando intactas las de los demás slots."""
    session_id = "sess-disc-summary-1"
    proposal_id = "prop-disc-summary-1"
    post_id = 201

    fake_db = MockClientWithStorage(
        {
            "workshop_sessions": [
                {
                    "id": session_id,
                    "status": "review",
                    "metadata": {
                        "review_issues": [
                            f"Post {post_id}: Error en gancho",
                            f"Post {post_id}: Sin hora de publicación",
                            "Post 202: Otra incidencia",
                        ]
                    },
                }
            ],
            "content_proposals": [
                {
                    "id": proposal_id,
                    "status": "proposed",
                    "slots": [
                        {
                            "post_id": post_id,
                            "media_url": f"https://storage.test/telegram/{proposal_id}_{post_id}.jpg",
                        },
                        {"post_id": 202, "media_url": None},
                    ],
                }
            ],
            "posts": [
                {"id": post_id, "status": "draft"},
                {"id": 202, "status": "draft"},
            ],
            "workshop_substeps": [
                {
                    "id": "substep-prod-1",
                    "session_id": session_id,
                    "step_key": "produce",
                    "payload": {
                        "post_ids": [post_id, 202],
                        "slots": [{"post_id": post_id}, {"post_id": 202}],
                    },
                },
                {
                    "id": "substep-control-1",
                    "session_id": session_id,
                    "step_key": "control",
                    "payload": {
                        "issues": [
                            f"Post {post_id}: Error en gancho",
                            f"Post {post_id}: Sin hora de publicación",
                            "Post 202: Otra incidencia",
                        ],
                        "pieces": [
                            {
                                "post_id": post_id,
                                "issues": ["Error en gancho", "Sin hora de publicación"],
                            },
                            {"post_id": 202, "issues": ["Otra incidencia"]},
                        ],
                    },
                },
            ],
        }
    )

    res = discard_post_slot(fake_db, session_id, proposal_id, post_id)
    assert res["remaining_slots"] == 1

    sess_row = fake_db.table("workshop_sessions").select("*").eq("id", session_id).execute().data[0]
    issues = sess_row.get("metadata", {}).get("review_issues", [])
    assert issues == ["Post 202: Otra incidencia"]


# --- 4. Borrado de recorte de Storage al descartar pieza ---


def test_discard_post_slot_deletes_cropped_storage_file():
    """Descartar una pieza recortada borra telegram/<proposal>_<post_id>.jpg de Storage ('posts')."""
    session_id = "sess-disc-stor-1"
    proposal_id = "prop-disc-stor-1"
    post_id = 301
    expected_path = f"telegram/{proposal_id}_{post_id}.jpg"

    fake_db = MockClientWithStorage(
        {
            "workshop_sessions": [{"id": session_id, "status": "review", "metadata": {}}],
            "content_proposals": [
                {
                    "id": proposal_id,
                    "status": "proposed",
                    "slots": [
                        {
                            "post_id": post_id,
                            "media_url": f"https://storage.test/{expected_path}",
                            "source_drive_id": "drive-img-301",
                        },
                        {"post_id": 302, "media_url": None},
                    ],
                }
            ],
            "posts": [
                {
                    "id": post_id,
                    "status": "draft",
                    "media_url": f"https://storage.test/{expected_path}",
                },
                {"id": 302, "status": "draft", "media_url": None},
            ],
            "workshop_substeps": [
                {
                    "id": "substep-prod-1",
                    "session_id": session_id,
                    "step_key": "produce",
                    "payload": {
                        "post_ids": [post_id, 302],
                        "slots": [{"post_id": post_id}, {"post_id": 302}],
                    },
                }
            ],
        }
    )

    discard_post_slot(fake_db, session_id, proposal_id, post_id)

    # Debe haber llamado a remove con la ruta del recorte
    assert [expected_path] in fake_db.bucket.removed


def test_discard_post_slot_without_crop_does_not_call_storage_remove():
    """Descartar un slot sin recorte (sin fichero en telegram/...) no debe llamar a Storage."""
    session_id = "sess-disc-stor-2"
    proposal_id = "prop-disc-stor-2"
    post_id = 302

    fake_db = MockClientWithStorage(
        {
            "workshop_sessions": [{"id": session_id, "status": "review", "metadata": {}}],
            "content_proposals": [
                {
                    "id": proposal_id,
                    "status": "proposed",
                    "slots": [{"post_id": post_id, "image_id": "drive-302", "media_url": None}],
                }
            ],
            "posts": [{"id": post_id, "status": "draft", "media_url": None}],
            "workshop_substeps": [],
        }
    )

    discard_post_slot(fake_db, session_id, proposal_id, post_id)
    assert len(fake_db.bucket.removed) == 0


def test_discard_post_slot_storage_error_does_not_raise():
    """Si Storage falla al borrar el recorte, el descarte no lanza excepción y responde normalmente."""
    session_id = "sess-disc-stor-err"
    proposal_id = "prop-disc-stor-err"
    post_id = 303
    expected_path = f"telegram/{proposal_id}_{post_id}.jpg"

    fake_db = MockClientWithStorage(
        {
            "workshop_sessions": [{"id": session_id, "status": "review", "metadata": {}}],
            "content_proposals": [
                {
                    "id": proposal_id,
                    "status": "proposed",
                    "slots": [
                        {"post_id": post_id, "media_url": f"https://storage.test/{expected_path}"}
                    ],
                }
            ],
            "posts": [
                {
                    "id": post_id,
                    "status": "draft",
                    "media_url": f"https://storage.test/{expected_path}",
                }
            ],
            "workshop_substeps": [],
        }
    )
    fake_db.bucket.fail_on_remove = True

    res = discard_post_slot(fake_db, session_id, proposal_id, post_id)
    assert res["remaining_slots"] == 0


# --- 5. Borrado de recortes al descartar propuesta (_retire_proposal) ---


def test_retire_proposal_deletes_all_cropped_storage_files():
    """_retire_proposal borra los recortes de todos sus posts en borrador, pero
    no borra ni toca recortes de posts que ya estén scheduled o published."""
    proposal_id = "prop-retire-storage-1"

    crop_path_draft_1 = f"telegram/{proposal_id}_401.jpg"
    crop_path_draft_2 = f"telegram/{proposal_id}_402.jpg"
    crop_path_sched = f"telegram/{proposal_id}_403.jpg"

    fake_db = MockClientWithStorage(
        {
            "content_proposals": [
                {
                    "id": proposal_id,
                    "status": "proposed",
                    "slots": [
                        {"post_id": 401, "media_url": f"https://storage.test/{crop_path_draft_1}"},
                        {"post_id": 402, "media_url": f"https://storage.test/{crop_path_draft_2}"},
                        {"post_id": 403, "media_url": f"https://storage.test/{crop_path_sched}"},
                        {"post_id": 404, "media_url": None},  # sin recorte
                    ],
                }
            ],
            "posts": [
                {
                    "id": 401,
                    "status": "draft",
                    "media_url": f"https://storage.test/{crop_path_draft_1}",
                },
                {
                    "id": 402,
                    "status": "draft",
                    "media_url": f"https://storage.test/{crop_path_draft_2}",
                },
                {
                    "id": 403,
                    "status": "scheduled",
                    "media_url": f"https://storage.test/{crop_path_sched}",
                },
                {"id": 404, "status": "draft", "media_url": None},
            ],
        }
    )

    _retire_proposal(proposal_id, client=fake_db)

    # Post 403 (scheduled) no debe haberse eliminado
    posts_rem = fake_db.table("posts").select("*").execute().data
    rem_ids = [p["id"] for p in posts_rem]
    assert 403 in rem_ids
    assert 401 not in rem_ids
    assert 402 not in rem_ids

    # Storage debe haber eliminado los recortes de 401 y 402, pero NUNCA el de 403
    flattened_removed = [p for sub in fake_db.bucket.removed for p in sub]
    assert crop_path_draft_1 in flattened_removed
    assert crop_path_draft_2 in flattened_removed
    assert crop_path_sched not in flattened_removed


def test_retire_proposal_storage_error_does_not_raise():
    """Si Storage falla al borrar, _retire_proposal no lanza excepción."""
    proposal_id = "prop-retire-err-1"
    crop_path = f"telegram/{proposal_id}_405.jpg"

    fake_db = MockClientWithStorage(
        {
            "content_proposals": [
                {
                    "id": proposal_id,
                    "status": "proposed",
                    "slots": [{"post_id": 405, "media_url": f"https://storage.test/{crop_path}"}],
                }
            ],
            "posts": [
                {"id": 405, "status": "draft", "media_url": f"https://storage.test/{crop_path}"}
            ],
        }
    )
    fake_db.bucket.fail_on_remove = True

    _retire_proposal(proposal_id, client=fake_db)
    prop = fake_db.table("content_proposals").select("*").eq("id", proposal_id).execute().data[0]
    assert prop["status"] == "rejected"
