"""Tests desde specs/colaboradores-post/spec.md y AD-7 (colaboradores de un post).

Invariantes:
- Los colaboradores viajan como `collaborators` (JSON array) en Feed, Reels y el contenedor
  padre del carrusel, y NUNCA en Stories ni en los hijos del carrusel.
- Sin colaboradores el payload a Instagram es idéntico al de antes de la función.
- Normalización única: sin `@`, minúsculas, sin duplicados, máx. 3, `^[a-z0-9._]{1,30}$`.
- Más de 3 o un username inválido se rechaza (400) y no se guarda nada.
- Hermes solo toca posts de la cuenta indicada y nunca uno ya publicado.
"""

import json
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
import requests
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.publisher.instagram_publisher import InstagramPublisher
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase
from utils.collaborators import normalize_collaborators

ACCOUNT = {
    "access_token": "mock-token-xyz",
    "instagram_user_id": "17841400000000",
    "base_url": "https://graph.facebook.com/v26.0",
}
CAROUSEL_URLS = ["https://x/1.jpg", "https://x/2.jpg", "https://x/3.jpg"]


# --- normalize_collaborators ---------------------------------------------------


def test_normalize_strips_at_lowercases_and_deduplicates():
    assert normalize_collaborators(["@Ana.Foto", "ana.foto"]) == ["ana.foto"]


def test_normalize_keeps_first_seen_order_and_trims_spaces():
    assert normalize_collaborators([" @Luis_99 ", "ana.foto", "LUIS_99"]) == ["luis_99", "ana.foto"]


def test_normalize_empty_list_is_empty():
    assert normalize_collaborators([]) == []


def test_normalize_accepts_exactly_three():
    assert normalize_collaborators(["a1", "b2", "c3"]) == ["a1", "b2", "c3"]


def test_normalize_four_distinct_is_rejected():
    with pytest.raises(ValueError):
        normalize_collaborators(["a1", "b2", "c3", "d4"])


def test_normalize_four_with_a_duplicate_is_accepted():
    """El límite cuenta cuentas distintas, no entradas escritas."""
    assert normalize_collaborators(["a1", "@A1", "b2", "c3"]) == ["a1", "b2", "c3"]


@pytest.mark.parametrize(
    "bad", ["ana foto", "ana$", "ana-foto", "ñandú", "", "@", "a" * 31, "ana@foto"]
)
def test_normalize_invalid_username_is_rejected(bad):
    with pytest.raises(ValueError):
        normalize_collaborators(["ok.user", bad])


# --- Publicador: dónde viajan los colaboradores --------------------------------


@pytest.fixture
def publisher():
    with patch("services.publisher.instagram_publisher.get_supabase_admin_client"):
        return InstagramPublisher()


def _resp(body: Dict[str, Any]) -> requests.Response:
    r = requests.Response()
    r.status_code = 200
    r._content = json.dumps(body).encode()
    return r


def _run_publish(publisher, **kwargs) -> List[Dict[str, Any]]:
    """Publica con Instagram simulado y devuelve el `data` de cada petición de creación de contenedor."""
    created: List[Dict[str, Any]] = []
    counter = {"n": 0}

    def fake_post(url, data=None, **_kw):
        if url.endswith("/media_publish"):
            return _resp({"id": "media-1"})
        counter["n"] += 1
        created.append(dict(data or {}))
        return _resp({"id": f"container-{counter['n']}"})

    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch.object(publisher, "_wait_for_container"),
        patch.object(publisher, "_publish_container", return_value="media-1"),
        patch.object(
            publisher, "_get_media_info", return_value={"permalink": "https://instagram.com/p/x"}
        ),
        patch("services.publisher.instagram_publisher.time.sleep"),
        patch("services.publisher.instagram_publisher.requests.post", side_effect=fake_post),
    ):
        publisher.publish_post(instagram_account_id=1, caption="Texto", **kwargs)
    return created


def _collab(payload: Dict[str, Any]) -> Any:
    return json.loads(payload["collaborators"]) if "collaborators" in payload else None


def test_feed_post_sends_both_collaborators(publisher):
    created = _run_publish(
        publisher,
        media_url="https://x/a.jpg",
        post_type="FEED",
        collaborators=["ana.foto", "luis_99"],
    )
    assert len(created) == 1
    assert _collab(created[0]) == ["ana.foto", "luis_99"]


def test_reel_sends_collaborators(publisher):
    created = _run_publish(
        publisher,
        media_url="https://x/v.mp4",
        video_url="https://x/v.mp4",
        post_type="REELS",
        collaborators=["ana.foto"],
    )
    assert created[0]["media_type"] == "REELS"
    assert _collab(created[0]) == ["ana.foto"]


def test_carousel_sends_collaborators_only_on_parent(publisher):
    created = _run_publish(
        publisher,
        media_url=CAROUSEL_URLS[0],
        post_type="FEED",
        is_carousel=True,
        carousel_children=CAROUSEL_URLS,
        collaborators=["ana.foto"],
    )
    parents = [p for p in created if p.get("media_type") == "CAROUSEL"]
    children = [p for p in created if p.get("is_carousel_item")]
    assert len(parents) == 1 and len(children) == 3
    assert _collab(parents[0]) == ["ana.foto"]
    assert all("collaborators" not in c for c in children), "Los hijos nunca llevan colaboradores"


def test_story_never_sends_collaborators_even_if_saved(publisher):
    created = _run_publish(
        publisher, media_url="https://x/s.jpg", post_type="STORY", collaborators=["ana.foto"]
    )
    assert created and all("collaborators" not in p for p in created)


@pytest.mark.parametrize("collaborators", [None, []])
@pytest.mark.parametrize("kind", ["feed", "reel", "carousel", "story"])
def test_without_collaborators_payload_has_no_collaborators_key(publisher, kind, collaborators):
    kwargs = {
        "feed": dict(media_url="https://x/a.jpg", post_type="FEED"),
        "reel": dict(media_url="https://x/v.mp4", video_url="https://x/v.mp4", post_type="REELS"),
        "carousel": dict(
            media_url=CAROUSEL_URLS[0],
            post_type="FEED",
            is_carousel=True,
            carousel_children=CAROUSEL_URLS,
        ),
        "story": dict(media_url="https://x/s.jpg", post_type="STORY"),
    }[kind]
    with_arg = _run_publish(publisher, collaborators=collaborators, **kwargs)
    without_arg = _run_publish(publisher, **kwargs)
    assert with_arg == without_arg, "Mismo payload que antes de la función"
    assert all("collaborators" not in p for p in with_arg)


def test_instagram_rejecting_a_collaborator_is_explained_and_nothing_is_published(publisher):
    """Colaborador no válido: la creación del contenedor falla y el error llega legible."""
    from services.publisher.instagram_publisher import InstagramPublishError

    bad = requests.Response()
    bad.status_code = 400
    bad._content = json.dumps(
        {
            "error": {
                "message": "Invalid parameter",
                "type": "OAuthException",
                "code": 100,
                "error_subcode": 2207013,
                "error_user_msg": "collaborator not allowed",
            }
        }
    ).encode()
    published = []

    def fake_post(url, data=None, **_kw):
        if url.endswith("/media_publish"):
            published.append(url)
        return bad

    with (
        patch.object(publisher, "_get_instagram_account", return_value=ACCOUNT),
        patch.object(publisher, "verify_media_url_accessibility", return_value=True),
        patch("services.publisher.instagram_publisher.requests.post", side_effect=fake_post),
    ):
        with pytest.raises(InstagramPublishError):
            publisher.publish_post(
                media_url="https://x/a.jpg",
                caption="T",
                instagram_account_id=1,
                post_type="FEED",
                collaborators=["no.existe"],
            )
    assert published == []


# --- API: POST / PUT /api/posts -------------------------------------------------


@pytest.fixture
def api():
    async def user():
        return User(id=USER_ID, email="t@example.com")

    sup = MagicMock()
    app.dependency_overrides[get_current_user] = user
    app.dependency_overrides[get_user_supabase_client] = lambda: sup
    with patch("routes.posts_routes.admin_supabase"):
        yield TestClient(app), sup
    app.dependency_overrides.pop(get_user_supabase_client, None)


def _row(**extra) -> Dict[str, Any]:
    return {
        "id": 1,
        "user_id": USER_ID,
        "content": "C",
        "post_type": "post",
        "status": "draft",
        "created_at": "2026-06-27T12:00:00",
        **extra,
    }


def test_create_post_saves_and_returns_normalized_collaborators(api):
    client, sup = api
    sup.table.return_value.insert.return_value.execute.return_value = MagicMock(
        data=[_row(collaborators=["ana.foto", "luis"])]
    )

    resp = client.post(
        "/api/posts",
        data={
            "content": "C",
            "post_type": "post",
            "status": "draft",
            "notify_telegram": False,
            "collaborators": json.dumps(["@Ana.Foto", "ana.foto", "Luis"]),
        },
    )

    assert resp.status_code == 200, resp.text
    assert sup.table.return_value.insert.call_args[0][0]["collaborators"] == ["ana.foto", "luis"]
    assert resp.json()["collaborators"] == ["ana.foto", "luis"]


def test_create_post_without_collaborators_does_not_send_the_column(api):
    client, sup = api
    sup.table.return_value.insert.return_value.execute.return_value = MagicMock(data=[_row()])

    resp = client.post(
        "/api/posts",
        data={"content": "C", "post_type": "post", "status": "draft", "notify_telegram": False},
    )

    assert resp.status_code == 200
    assert "collaborators" not in sup.table.return_value.insert.call_args[0][0]
    assert resp.json()["collaborators"] is None


@pytest.mark.parametrize(
    "value",
    [
        json.dumps(["a1", "b2", "c3", "d4"]),
        json.dumps(["ana foto"]),
        json.dumps(["ana$"]),
        "no es json",
        json.dumps({"a": 1}),
    ],
)
def test_create_post_invalid_collaborators_is_400_and_saves_nothing(api, value):
    client, sup = api
    resp = client.post(
        "/api/posts",
        data={
            "content": "C",
            "post_type": "post",
            "status": "draft",
            "notify_telegram": False,
            "collaborators": value,
        },
    )
    assert resp.status_code == 400, resp.text
    sup.table.return_value.insert.assert_not_called()


def _mock_update_chain(sup, row):
    sup.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[{"id": 1, "media_url": None}]
    )
    sup.table.return_value.update.return_value.eq.return_value.execute.return_value = MagicMock(
        data=[row]
    )


def test_update_post_saves_collaborators_only_when_sent(api):
    client, sup = api
    _mock_update_chain(sup, _row(collaborators=["ana.foto"]))
    update = sup.table.return_value.update

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "C",
            "post_type": "post",
            "status": "draft",
            "collaborators": json.dumps(["@Ana.Foto"]),
        },
    )
    assert resp.status_code == 200, resp.text
    assert update.call_args[0][0]["collaborators"] == ["ana.foto"]
    assert resp.json()["collaborators"] == ["ana.foto"]

    client.put("/api/posts/1", data={"content": "C", "post_type": "post", "status": "draft"})
    assert "collaborators" not in update.call_args[0][0], "Sin el campo no se pisan los guardados"


def test_update_post_with_four_collaborators_is_400_and_saves_nothing(api):
    client, sup = api
    _mock_update_chain(sup, _row())

    resp = client.put(
        "/api/posts/1",
        data={
            "content": "C",
            "post_type": "post",
            "status": "draft",
            "collaborators": json.dumps(["a1", "b2", "c3", "d4"]),
        },
    )

    assert resp.status_code == 400, resp.text
    sup.table.return_value.update.assert_not_called()


# --- Hermes: supabase_update_post_collaborators ----------------------------------


def _hermes_db(status: str = "draft", account: int = 5) -> FakeSupabase:
    return FakeSupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "instagram_account_id": account,
                    "status": status,
                    "collaborators": ["viejo"],
                },
            ]
        }
    )


def _call_tool(db: FakeSupabase, account_id: int, collaborators: List[str]):
    from mcp.supabase_server import supabase_update_post_collaborators

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=db):
        try:
            return supabase_update_post_collaborators(
                instagram_account_id=account_id, post_id=10, collaborators=collaborators
            )
        except ValueError as e:
            return {"error": str(e)}


def test_hermes_sets_normalized_collaborators_on_own_unpublished_post():
    db = _hermes_db()
    result = _call_tool(db, 5, ["@Ana.Foto", "ana.foto", "Luis"])
    assert db.store["posts"][0]["collaborators"] == ["ana.foto", "luis"]
    assert "error" not in result


def test_hermes_cannot_touch_post_of_another_account():
    db = _hermes_db(account=5)
    result = _call_tool(db, 6, ["ana.foto"])
    assert db.store["posts"][0]["collaborators"] == ["viejo"]
    assert result in ({}, None) or "error" in result
    assert not (isinstance(result, dict) and result.get("id") == 10)


def test_hermes_cannot_change_a_published_post():
    db = _hermes_db(status="published")
    result = _call_tool(db, 5, ["ana.foto"])
    assert db.store["posts"][0]["collaborators"] == ["viejo"]
    assert "error" in result


@pytest.mark.parametrize("collaborators", [["a1", "b2", "c3", "d4"], ["ana foto"]])
def test_hermes_invalid_collaborators_are_rejected_and_nothing_changes(collaborators):
    db = _hermes_db()
    result = _call_tool(db, 5, collaborators)
    assert db.store["posts"][0]["collaborators"] == ["viejo"]
    assert "error" in result


def test_instagram_mcp_publish_tool_forwards_collaborators():
    from mcp.instagram_server import instagram_publish_post

    with patch("mcp.instagram_server.InstagramPublisher") as cls:
        cls.return_value.publish_post.return_value = {"id": "1"}
        instagram_publish_post(
            media_url="https://x/a.jpg",
            caption="C",
            instagram_account_id=1,
            collaborators=["ana.foto"],
        )
    assert cls.return_value.publish_post.call_args.kwargs["collaborators"] == ["ana.foto"]
