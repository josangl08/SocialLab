"""Tests adversariales del resumen semanal de Stories (block 13.1)."""

from datetime import datetime, timezone
from typing import Any, Dict
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-owner", email="owner@example.com")
OTHER = User(id="user-other", email="other@example.com")
ACCOUNT_ID = 12
OTHER_ACCOUNT_ID = 99


def _client_for(db: FakeSupabase, user: User = OWNER) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _get_week_on(db: FakeSupabase, fake_now: datetime) -> Dict[str, Dict[str, Any]]:
    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.story_routes.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = fake_now
        mock_dt.fromisoformat.side_effect = datetime.fromisoformat
        res = _client_for(db).get(f"/api/stories?account_id={ACCOUNT_ID}")
    assert res.status_code == 200
    return {day["date"]: day for day in res.json()["week"]}


def test_monday_story_counts_on_monday_when_viewing_thursday() -> None:
    # Jueves 17 dic 2026 a las 12:00 UTC+8 (04:00 UTC)
    now = datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc)
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
            "posts": [
                {
                    "id": 1,
                    "user_id": OWNER.id,
                    "instagram_account_id": ACCOUNT_ID,
                    "post_type": "STORIES",
                    "content_format": "story",
                    "status": "published",
                    "instagram_post_id": "ig-mon",
                    "content": "Story del lunes (ya caducada)",
                    "publication_date": "2026-12-14T02:00:00+00:00",  # lun 14 dic 10:00 UTC+8
                    "created_at": "2026-12-14T02:00:00+00:00",
                }
            ],
        }
    )
    by_day = _get_week_on(db, now)
    assert by_day["2026-12-14"]["published"] == 1
    assert by_day["2026-12-17"]["is_today"] is True


def test_sequence_frame_counts_once_whether_synced_or_not() -> None:
    now = datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc)
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
            "posts": [
                # Secuencia con dos pantallas publicadas el martes: una sincronizada y otra aún no
                {
                    "id": 10,
                    "user_id": OWNER.id,
                    "instagram_account_id": ACCOUNT_ID,
                    "post_type": "STORIES",
                    "content_format": "story",
                    "status": "sequence_done",
                    "instagram_post_id": None,
                    "created_at": "2026-12-15T01:00:00+00:00",
                    "content_structure": {
                        "frames": [
                            {
                                "index": 1,
                                "state": "published",
                                "instagram_post_id": "ig-f1",
                                "published_at": "2026-12-15T03:00:00+00:00",
                                "rendered_url": "https://cdn.test/1.jpg",
                            },
                            {
                                "index": 2,
                                "state": "published",
                                "instagram_post_id": "ig-f2",
                                "published_at": "2026-12-15T03:01:00+00:00",
                                "rendered_url": "https://cdn.test/2.jpg",
                            },
                        ]
                    },
                },
                # Fila sincronizada correspondiente a la pantalla 1
                {
                    "id": 11,
                    "user_id": OWNER.id,
                    "instagram_account_id": ACCOUNT_ID,
                    "post_type": "STORIES",
                    "content_format": "story",
                    "status": "published",
                    "instagram_post_id": "ig-f1",
                    "publication_date": "2026-12-15T03:00:00+00:00",
                    "created_at": "2026-12-15T03:05:00+00:00",
                },
            ],
        }
    )
    by_day = _get_week_on(db, now)
    assert by_day["2026-12-15"]["published"] == 2


def test_week_boundaries_respect_account_timezone_and_isolation() -> None:
    # Jueves 17 dic 2026 a las 12:00 UTC+8 (04:00 UTC)
    now = datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc)
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
            "posts": [
                # Domingo anterior 23:59 UTC+8 -> fuera de la semana
                {
                    "id": 20,
                    "user_id": OWNER.id,
                    "instagram_account_id": ACCOUNT_ID,
                    "post_type": "STORIES",
                    "content_format": "story",
                    "status": "published",
                    "instagram_post_id": "ig-prev-sun",
                    "publication_date": "2026-12-13T15:59:00+00:00",
                    "created_at": "2026-12-13T15:59:00+00:00",
                },
                # Lunes 00:01 UTC+8 (todavía domingo 16:01 en UTC) -> cuenta en el lunes
                {
                    "id": 21,
                    "user_id": OWNER.id,
                    "instagram_account_id": ACCOUNT_ID,
                    "post_type": "STORIES",
                    "content_format": "story",
                    "status": "published",
                    "instagram_post_id": "ig-mon-start",
                    "publication_date": "2026-12-13T16:01:00+00:00",
                    "created_at": "2026-12-13T16:01:00+00:00",
                },
                # Story de otro usuario o cuenta -> nunca cuenta
                {
                    "id": 22,
                    "user_id": OTHER.id,
                    "instagram_account_id": ACCOUNT_ID,
                    "post_type": "STORIES",
                    "content_format": "story",
                    "status": "published",
                    "instagram_post_id": "ig-other-user",
                    "publication_date": "2026-12-16T05:00:00+00:00",
                    "created_at": "2026-12-16T05:00:00+00:00",
                },
                {
                    "id": 23,
                    "user_id": OWNER.id,
                    "instagram_account_id": OTHER_ACCOUNT_ID,
                    "post_type": "STORIES",
                    "content_format": "story",
                    "status": "published",
                    "instagram_post_id": "ig-other-acc",
                    "publication_date": "2026-12-16T05:00:00+00:00",
                    "created_at": "2026-12-16T05:00:00+00:00",
                },
            ],
        }
    )
    by_day = _get_week_on(db, now)
    assert by_day["2026-12-14"]["published"] == 1
    assert by_day["2026-12-16"]["published"] == 0
    assert sum(d["published"] for d in by_day.values()) == 1
