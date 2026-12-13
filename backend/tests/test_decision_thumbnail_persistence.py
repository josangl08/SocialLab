"""Tests adversariales de persistencia de la miniatura de una decisión (V3)."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from unittest.mock import patch
from uuid import uuid4

import database.supabase_client as supabase_client_module
from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase, _Query

NOW = datetime.now(timezone.utc)
CURRENT_USER = User(id=USER_ID, email="user1@example.com")


class _FlexQuery(_Query):
    def eq(self, col, val):
        if "->>" in col:
            return super().eq(col, val)

        def _match(row: Dict[str, Any]) -> bool:
            curr = row.get(col)
            if curr == val:
                return True
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) == str(val)
            return False

        self.filters.append(_match)
        return self

    def neq(self, col, val):
        def _match(row: Dict[str, Any]) -> bool:
            curr = row.get(col)
            if curr == val:
                return False
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) != str(val)
            return True

        self.filters.append(_match)
        return self


class _FakeStorageBucket:
    def __init__(self, bucket_name: str, store: Dict[str, Dict[str, bytes]]) -> None:
        self.bucket_name = bucket_name
        self.store = store.setdefault(bucket_name, {})

    def upload(self, path: str, data: bytes, _opts: Any = None) -> None:
        self.store[path] = data

    def remove(self, paths: List[str]) -> None:
        for path in paths:
            self.store.pop(path, None)

    def get_public_url(self, path: str) -> str:
        return f"https://mock.storage.test/storage/v1/object/public/{self.bucket_name}/{path}"

    def create_signed_url(self, path: str, _expires_in: int = 3600) -> Dict[str, str]:
        return {
            "signedURL": f"https://mock.storage.test/storage/v1/object/sign/{self.bucket_name}/{path}"
        }


class _FakeStorage:
    def __init__(self) -> None:
        self.buckets: Dict[str, Dict[str, bytes]] = {}

    def from_(self, bucket_name: str) -> _FakeStorageBucket:
        return _FakeStorageBucket(bucket_name, self.buckets)


class ThumbnailFakeSupabase(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.storage = _FakeStorage()

    def table(self, name: str) -> _FlexQuery:
        return _FlexQuery(self.store, name)


def _setup_db() -> ThumbnailFakeSupabase:
    return ThumbnailFakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": CURRENT_USER.id,
                    "username": "cuenta_uno",
                    "primary_timezone": "Europe/Madrid",
                    "is_active": True,
                },
            ],
            "workshop_sessions": [],
            "workshop_substeps": [],
            "content_proposals": [],
            "posts": [],
            "monthly_campaigns": [],
            "account_brand_rules": [],
            "account_performance_insights": [],
            "agent_memory": [],
            "agent_decisions": [],
            "decision_context_blocks": [],
        }
    )


@contextmanager
def _use_db(db: ThumbnailFakeSupabase):
    prev = supabase_client_module._supabase_admin_client
    supabase_client_module._supabase_admin_client = db
    with (
        patch("routes.workshop_routes.get_supabase_admin_client", return_value=db),
        patch("routes.workshop_routes.admin_supabase", db),
        patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ),
    ):
        try:
            yield db
        finally:
            supabase_client_module._supabase_admin_client = prev


def test_decision_thumbnail_persists_after_discarding_piece_and_deleting_post(client):
    db = _setup_db()
    sess_id = str(uuid4())
    thumb_path = "user-1/decisions/501_160.webp"
    db.storage.from_("thumbnails").upload(thumb_path, b"webp-bytes")

    db.store["workshop_sessions"].append(
        {
            "id": sess_id,
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "stage": "review",
            "status": "review",
            "metadata": {"proposal_id": "prop-1", "post_ids": [701]},
        }
    )
    db.store["workshop_substeps"].extend(
        [
            {
                "id": 11,
                "session_id": sess_id,
                "step_key": "produce",
                "position": 1,
                "payload": {"post_ids": [701], "slots": [{"day": "Monday", "post_id": 701}]},
            },
            {
                "id": 12,
                "session_id": sess_id,
                "step_key": "control",
                "position": 2,
                "payload": {"pieces": [], "issues": []},
            },
        ]
    )
    db.store["posts"].append(
        {
            "id": 701,
            "user_id": CURRENT_USER.id,
            "instagram_account_id": 1,
            "post_type": "post",
            "content_format": "post",
            "status": "draft",
            "media_url": "https://cdn.example.com/original-piece.jpg",
            "drive_file_id": "drive-file-1",
            "scheduled_at": (NOW + timedelta(days=1)).isoformat(),
        }
    )
    db.store["content_proposals"].append(
        {
            "id": "prop-1",
            "account_id": 1,
            "status": "pending_approval",
            "week_start": "2026-11-16",
            "slots": [{"day": "Monday", "post_id": 701, "theme": "Pieza editorial"}],
        }
    )
    db.store["agent_decisions"].append(
        {
            "id": 501,
            "account_id": 1,
            "substep_id": 11,
            "decision_type": "editorial_slot_caption",
            "related_post_id": 701,
            "related_proposal_id": "prop-1",
            "status": "active",
            "thumbnail_path": thumb_path,
            "created_at": NOW.isoformat(),
        }
    )

    with _use_db(db):
        before_resp = client.get("/api/workshops/mind/1/decisions?factory=editorial_planner")
        assert before_resp.status_code == 200
        initial_url = before_resp.json()["data"][0]["thumbnail_url"]
        assert initial_url is not None
        assert thumb_path in initial_url

        discard_resp = client.delete(f"/api/workshops/sessions/{sess_id}/posts/701")
        assert discard_resp.status_code == 200
        assert not any(p["id"] == 701 for p in db.store["posts"])

        after_discard_resp = client.get("/api/workshops/mind/1/decisions?factory=editorial_planner")
        assert after_discard_resp.status_code == 200
        dec_after_discard = after_discard_resp.json()["data"][0]
        assert dec_after_discard["thumbnail_url"] == initial_url
        assert dec_after_discard["outcome"] == "bad"
        assert thumb_path in db.storage.buckets["thumbnails"]

        # Simula FK ON DELETE SET NULL cuando se borra la fila de posts
        db.store["agent_decisions"][0]["related_post_id"] = None
        after_fk_null_resp = client.get("/api/workshops/mind/1/decisions?factory=editorial_planner")
        assert after_fk_null_resp.status_code == 200
        assert after_fk_null_resp.json()["data"][0]["thumbnail_url"] == initial_url


def test_decision_thumbnail_persists_after_discarding_workshop_session(client):
    db = _setup_db()
    sess_id = str(uuid4())
    thumb_path = "user-1/decisions/502_160.webp"
    db.storage.from_("thumbnails").upload(thumb_path, b"webp-bytes")

    db.store["workshop_sessions"].append(
        {
            "id": sess_id,
            "account_id": 1,
            "workshop_type": "rapid_reaction",
            "stage": "review",
            "status": "review",
            "metadata": {"post_ids": [702]},
        }
    )
    db.store["workshop_substeps"].append(
        {
            "id": 21,
            "session_id": sess_id,
            "step_key": "piece",
            "position": 1,
            "payload": {},
        }
    )
    db.store["posts"].append(
        {
            "id": 702,
            "user_id": CURRENT_USER.id,
            "instagram_account_id": 1,
            "post_type": "carousel",
            "content_format": "carousel",
            "status": "draft",
            "media_url": "https://cdn.example.com/rapid.jpg",
            "drive_file_id": None,
            "scheduled_at": (NOW + timedelta(days=1)).isoformat(),
        }
    )
    db.store["agent_decisions"].append(
        {
            "id": 502,
            "account_id": 1,
            "substep_id": 21,
            "decision_type": "rapid_piece",
            "related_post_id": 702,
            "status": "active",
            "thumbnail_path": thumb_path,
            "created_at": NOW.isoformat(),
        }
    )

    with _use_db(db):
        before = client.get("/api/workshops/mind/1/decisions?factory=rapid_reaction")
        assert before.status_code == 200
        initial_url = before.json()["data"][0]["thumbnail_url"]
        assert initial_url is not None
        assert thumb_path in initial_url

        discard_sess = client.post(f"/api/workshops/{sess_id}/discard")
        assert discard_sess.status_code == 200
        assert not any(p["id"] == 702 for p in db.store["posts"])

        after = client.get("/api/workshops/mind/1/decisions?factory=rapid_reaction")
        assert after.status_code == 200
        dec_after = after.json()["data"][0]
        assert dec_after["thumbnail_url"] == initial_url
        assert dec_after["outcome"] == "bad"
        assert thumb_path in db.storage.buckets["thumbnails"]


def test_decision_thumbnail_does_not_change_when_post_drive_file_id_or_media_url_changes(client):
    db = _setup_db()
    sess_id = str(uuid4())
    thumb_path = "user-1/decisions/503_160.webp"
    db.storage.from_("thumbnails").upload(thumb_path, b"webp-bytes")

    db.store["workshop_sessions"].append(
        {
            "id": sess_id,
            "account_id": 1,
            "workshop_type": "editorial_planner",
            "stage": "destination",
            "status": "dispatched",
            "metadata": {"proposal_id": "prop-3"},
        }
    )
    db.store["workshop_substeps"].append(
        {
            "id": 31,
            "session_id": sess_id,
            "step_key": "produce",
            "position": 1,
            "payload": {},
        }
    )
    db.store["posts"].append(
        {
            "id": 703,
            "user_id": CURRENT_USER.id,
            "instagram_account_id": 1,
            "post_type": "post",
            "content_format": "post",
            "status": "scheduled",
            "media_url": "https://cdn.example.com/foto-a.jpg",
            "drive_file_id": "drive-a",
            "scheduled_at": (NOW + timedelta(days=2)).isoformat(),
        }
    )
    db.store["content_proposals"].append(
        {
            "id": "prop-3",
            "account_id": 1,
            "status": "approved",
            "week_start": "2026-11-16",
            "slots": [{"day": "Tuesday", "post_id": 703, "theme": "Tema estable"}],
        }
    )
    db.store["agent_decisions"].append(
        {
            "id": 503,
            "account_id": 1,
            "substep_id": 31,
            "decision_type": "supabase_create_post",
            "related_post_id": 703,
            "related_proposal_id": "prop-3",
            "status": "active",
            "thumbnail_path": thumb_path,
            "created_at": NOW.isoformat(),
        }
    )

    with _use_db(db):
        resp_initial = client.get("/api/workshops/mind/1/decisions?factory=editorial_planner")
        assert resp_initial.status_code == 200
        d_initial = resp_initial.json()["data"][0]
        initial_url = d_initial["thumbnail_url"]
        assert initial_url is not None
        assert thumb_path in initial_url

        # Cambia la foto original del post (nuevo drive_file_id y media_url)
        db.store["posts"][0]["drive_file_id"] = "drive-b"
        db.store["posts"][0]["media_url"] = "https://cdn.example.com/foto-b.jpg"

        resp_changed = client.get("/api/workshops/mind/1/decisions?factory=editorial_planner")
        assert resp_changed.status_code == 200
        d_changed = resp_changed.json()["data"][0]
        assert d_changed["thumbnail_url"] == initial_url
        assert d_changed["drive_file_id"] == "drive-b"
        assert d_changed["media_url"] == "https://cdn.example.com/foto-b.jpg"

        # Incluso si la foto del post se quita por completo
        db.store["posts"][0]["drive_file_id"] = None
        db.store["posts"][0]["media_url"] = None

        resp_cleared = client.get("/api/workshops/mind/1/decisions?factory=editorial_planner")
        assert resp_cleared.status_code == 200
        d_cleared = resp_cleared.json()["data"][0]
        assert d_cleared["thumbnail_url"] == initial_url
