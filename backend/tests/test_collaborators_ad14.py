"""Tests adversariales AD-14.3 desde specs/colaboradores-post/spec.md.

Invariantes:
- `PUT /api/posts/{id}` responde 400 y no guarda ningún cambio si el post guardado está
  en estado `published` y la lista de colaboradores enviada difiere de la guardada.
- Si se envía la misma lista de colaboradores (o no se envía el campo), el `PUT` sobre
  un post `published` no falla por colaboradores.
- En posts no publicados (`draft`), cambiar colaboradores sigue funcionando.
"""

import json
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase


@pytest.fixture
def api():
    async def user():
        return User(id=USER_ID, email="t@example.com")

    db = FakeSupabase({"posts": []})
    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        with patch("routes.posts_routes.admin_supabase"):
            yield TestClient(app), db
    finally:
        for dep, prev in ((get_current_user, prev_user), (get_user_supabase_client, prev_db)):
            if prev is None:
                app.dependency_overrides.pop(dep, None)
            else:
                app.dependency_overrides[dep] = prev


def _post_row(status: str, collaborators: Optional[List[str]]) -> Dict[str, Any]:
    return {
        "id": 1,
        "user_id": USER_ID,
        "content": "Caption original",
        "post_type": "post",
        "content_format": "post",
        "status": status,
        "collaborators": collaborators,
        "media_url": "https://cdn.test/1.jpg",
        "scheduled_at": None,
        "created_at": "2026-06-27T12:00:00",
    }


@pytest.mark.parametrize(
    "stored,sent",
    [
        (["ana.foto"], ["ana.foto", "luis"]),
        (["ana.foto"], ["otra.cuenta"]),
        (["ana.foto"], []),
        (None, ["ana.foto"]),
    ],
)
def test_put_published_post_changing_collaborators_returns_400_and_saves_nothing(api, stored, sent):
    client, db = api
    db.store["posts"] = [_post_row("published", stored)]

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "Caption modificado",
            "post_type": "post",
            "status": "published",
            "collaborators": json.dumps(sent),
        },
    )

    assert resp.status_code == 400, resp.text
    saved = db.store["posts"][0]
    assert saved["collaborators"] == stored
    assert saved["content"] == "Caption original"


@pytest.mark.parametrize(
    "stored,sent_form",
    [
        (["ana.foto", "luis"], json.dumps(["ana.foto", "luis"])),
        (["ana.foto"], json.dumps(["@Ana.Foto"])),
        ([], json.dumps([])),
        (["ana.foto"], None),
    ],
)
def test_put_published_post_with_same_collaborators_does_not_fail(api, stored, sent_form):
    client, db = api
    db.store["posts"] = [_post_row("published", stored)]

    data = {
        "content": "Caption actualizado",
        "post_type": "post",
        "status": "published",
    }
    if sent_form is not None:
        data["collaborators"] = sent_form

    resp = client.put("/api/posts/1", data=data)

    assert resp.status_code == 200, resp.text
    assert db.store["posts"][0]["collaborators"] == stored
    assert db.store["posts"][0]["content"] == "Caption actualizado"


def test_put_draft_post_can_change_collaborators(api):
    client, db = api
    db.store["posts"] = [_post_row("draft", ["ana.foto"])]

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "Caption actualizado",
            "post_type": "post",
            "status": "draft",
            "collaborators": json.dumps(["ana.foto", "luis"]),
        },
    )

    assert resp.status_code == 200, resp.text
    assert db.store["posts"][0]["collaborators"] == ["ana.foto", "luis"]
