"""Tests adversariales desde specs/story-insights/spec.md: rendimiento de publicaciones y Reels."""

from typing import Any, Dict, List
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-owner", email="owner@example.com")
OTHER = User(id="user-other", email="other@example.com")


class _SpySupabase(FakeSupabase):
    """FakeSupabase que registra qué tablas se consultan (p. ej. admin_supabase)."""

    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.queried_tables: List[str] = []

    def table(self, name: str):
        self.queried_tables.append(name)
        return super().table(name)


def _make_post(post_id: int = 10, user_id: str = OWNER.id, **overrides: Any) -> Dict[str, Any]:
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": 12,
        "content": "Pieza de prueba",
        "media_url": "https://cdn.example.test/post.jpg",
        "post_type": "IMAGE",
        "content_format": "post",
        "status": "published",
        "scheduled_at": None,
        "publication_date": "2026-12-10T10:00:00Z",
        "created_at": "2026-12-09T10:00:00Z",
        "content_structure": None,
        **overrides,
    }


def _client_for(user_db: FakeSupabase, user: User = OWNER):
    async def _user():
        return user

    prev_u = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_user_supabase_client] = lambda: user_db
    return TestClient(app), (prev_u, prev_db)


def _restore(prev):
    prev_u, prev_db = prev
    for dep, val in ((get_current_user, prev_u), (get_user_supabase_client, prev_db)):
        if val is None:
            app.dependency_overrides.pop(dep, None)
        else:
            app.dependency_overrides[dep] = val


@pytest.mark.parametrize(
    "post_type,content_format,skip_rate",
    [
        ("IMAGE", "post", None),
        ("CAROUSEL_ALBUM", "carousel", None),
        ("VIDEO", "reel", 38.5),
    ],
)
def test_published_non_story_post_returns_post_metrics_via_service_role(
    post_type: str, content_format: str, skip_rate: float | None
) -> None:
    """Publicación de feed, carrusel o Reel publicada devuelve post_metrics leído con service role."""
    post = _make_post(
        post_id=10, post_type=post_type, content_format=content_format, status="published"
    )
    perf_row = {
        "post_id": 10,
        "impressions": 1420,
        "reach": 1105,
        "likes": 89,
        "comments": 12,
        "saves": 34,
        "shares": 9,
        "reels_skip_rate": skip_rate,
    }
    user_db = _SpySupabase({"posts": [post]})
    admin_db = _SpySupabase({"post_performance": [perf_row]})

    client, prev = _client_for(user_db, OWNER)
    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            res = client.get("/api/posts/10")
    finally:
        _restore(prev)

    assert res.status_code == 200
    body = res.json()
    assert "post_metrics" in body
    pm = body["post_metrics"]
    assert pm["impressions"] == 1420
    assert pm["reach"] == 1105
    assert pm["likes"] == 89
    assert pm["comments"] == 12
    assert pm["saves"] == 34
    assert pm["shares"] == 9
    assert pm["reels_skip_rate"] == skip_rate
    assert "story_metrics" not in body
    assert "sequence_metrics" not in body
    assert "post_performance" in admin_db.queried_tables
    assert "post_performance" not in user_db.queried_tables


def test_unknown_metrics_stay_none_and_are_not_coerced_to_zero() -> None:
    """Una métrica no recibida de Instagram (None) no se convierte en 0; un 0 real sí se conserva."""
    post = _make_post(post_id=11, post_type="VIDEO", content_format="reel", status="published")
    perf_row = {
        "post_id": 11,
        "impressions": 500,
        "reach": None,
        "likes": 0,
        "comments": None,
        "saves": None,
        "shares": 3,
        "reels_skip_rate": None,
    }
    user_db = _SpySupabase({"posts": [post]})
    admin_db = _SpySupabase({"post_performance": [perf_row]})

    client, prev = _client_for(user_db, OWNER)
    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            res = client.get("/api/posts/11")
    finally:
        _restore(prev)

    assert res.status_code == 200
    pm = res.json()["post_metrics"]
    assert pm["impressions"] == 500
    assert pm["reach"] is None
    assert pm["likes"] == 0
    assert pm["comments"] is None
    assert pm["saves"] is None
    assert pm["shares"] == 3
    assert pm["reels_skip_rate"] is None


def test_published_post_without_performance_row_returns_post_metrics_null() -> None:
    """Publicada sin fila en post_performance devuelve post_metrics: null."""
    post = _make_post(post_id=12, post_type="post", content_format="post", status="published")
    user_db = _SpySupabase({"posts": [post]})
    admin_db = _SpySupabase({"post_performance": []})

    client, prev = _client_for(user_db, OWNER)
    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            res = client.get("/api/posts/12")
    finally:
        _restore(prev)

    assert res.status_code == 200
    body = res.json()
    assert "post_metrics" in body
    assert body["post_metrics"] is None


@pytest.mark.parametrize("status", ["draft", "scheduled", "failed", "publish_uncertain"])
def test_non_published_post_omits_post_metrics_and_skips_performance_query(status: str) -> None:
    """Borrador, programada, fallida o sin confirmar no devuelven post_metrics ni consultan post_performance."""
    post = _make_post(
        post_id=13,
        post_type="post",
        content_format="post",
        status=status,
        publication_date=None,
    )
    user_db = _SpySupabase({"posts": [post]})
    admin_db = _SpySupabase(
        {
            "post_performance": [
                {
                    "post_id": 13,
                    "impressions": 999,
                    "reach": 888,
                    "likes": 77,
                    "comments": 6,
                    "saves": 5,
                    "shares": 4,
                    "reels_skip_rate": None,
                }
            ]
        }
    )

    client, prev = _client_for(user_db, OWNER)
    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            res = client.get("/api/posts/13")
    finally:
        _restore(prev)

    assert res.status_code == 200
    assert "post_metrics" not in res.json()
    assert "post_performance" not in admin_db.queried_tables


@pytest.mark.parametrize(
    "post_type,content_format",
    [
        ("STORIES", "story"),
        ("story", "story"),
        ("IMAGE", "story"),
    ],
)
def test_published_story_omits_post_metrics(post_type: str, content_format: str) -> None:
    """Una Story publicada usa story_metrics y nunca incluye post_metrics."""
    post = _make_post(
        post_id=14, post_type=post_type, content_format=content_format, status="published"
    )
    user_db = _SpySupabase({"posts": [post]})
    admin_db = _SpySupabase(
        {
            "post_performance": [
                {"post_id": 14, "views": 212, "reach": 190, "likes": 14, "replies": 3}
            ]
        }
    )

    client, prev = _client_for(user_db, OWNER)
    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            res = client.get("/api/posts/14")
    finally:
        _restore(prev)

    assert res.status_code == 200
    body = res.json()
    assert "post_metrics" not in body
    if post_type.upper() in ("STORY", "STORIES"):
        assert "story_metrics" in body


def test_published_story_sequence_omits_post_metrics() -> None:
    """Una secuencia de Stories usa sequence_metrics y nunca incluye post_metrics."""
    seq = _make_post(
        post_id=15,
        post_type="STORIES",
        content_format="story",
        status="sequence_done",
        content_structure={
            "delivery": "instagram",
            "frames": [
                {"index": 1, "text": "F1", "state": "published", "instagram_post_id": "ig-1"},
                {"index": 2, "text": "F2", "state": "published", "instagram_post_id": "ig-2"},
            ],
        },
    )
    user_db = _SpySupabase({"posts": [seq]})
    admin_db = _SpySupabase({"post_performance": []})

    client, prev = _client_for(user_db, OWNER)
    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            res = client.get("/api/posts/15")
    finally:
        _restore(prev)

    assert res.status_code == 200
    body = res.json()
    assert "post_metrics" not in body
    assert "sequence_metrics" in body


def test_other_users_post_returns_403_and_does_not_leak_post_or_metrics() -> None:
    """Un usuario no recibe ni la publicación ni las métricas de otro usuario."""
    owners_post = _make_post(post_id=20, user_id=OWNER.id, status="published")
    user_db = _SpySupabase({"posts": [owners_post]})
    admin_db = _SpySupabase(
        {
            "post_performance": [
                {
                    "post_id": 20,
                    "impressions": 5000,
                    "reach": 4200,
                    "likes": 300,
                    "comments": 25,
                    "saves": 80,
                    "shares": 15,
                    "reels_skip_rate": None,
                }
            ]
        }
    )

    client, prev = _client_for(user_db, OTHER)
    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            res = client.get("/api/posts/20")
    finally:
        _restore(prev)

    assert res.status_code in (403, 404)
    assert "post_metrics" not in res.json()
    assert "post_performance" not in admin_db.queried_tables


def test_rls_hidden_post_returns_404_and_skips_performance_query() -> None:
    """Si RLS oculta la fila ajena (sin datos), responde 404 sin consultar post_performance."""
    user_db = _SpySupabase({"posts": []})
    admin_db = _SpySupabase(
        {"post_performance": [{"post_id": 21, "impressions": 5000, "reach": 4200}]}
    )

    client, prev = _client_for(user_db, OTHER)
    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            res = client.get("/api/posts/21")
    finally:
        _restore(prev)

    assert res.status_code == 404
    assert "post_metrics" not in res.json()
    assert "post_performance" not in admin_db.queried_tables
