"""Tests adversariales para carousel_children (AD-20, spec calendar-image-previews, tarea 19.1).

Contrato verificado desde `specs/calendar-image-previews/spec.md` y AD-20:
- La sincronización guarda `carousel_children` (lista ordenada de dicts con
  `thumbnail_base` y `media_type`) para un carrusel sin lista.
- Segunda pasada del sync sobre un carrusel con lista: idempotente, no vuelve a
  llamar a Instagram para `children` ni altera la lista.
- Un hijo vídeo (`VIDEO`) entra con su portada (`thumbnail_url`) y `media_type="VIDEO"`.
- Con el uso de Instagram en el 80 % no se llama a `children` y el carrusel queda sin lista.
- Un error de Instagram o una respuesta sin hijos deja el carrusel como estaba y el sync
  continúa con el siguiente carrusel.
- Nunca se guarda una URL de Instagram (`cdninstagram`, `fbcdn`, `cdn.test`) en la lista.
- Un carrusel creado o publicado desde SocialLab guarda su lista con la misma forma.
- Aislamiento por `user_id`: los hijos de un usuario nunca se escriben en la fila de otro.
"""

import io
import json
from typing import Any
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services import instagram_insights
from services.instagram_insights import InstagramInsightsService
from services.post_publish_service import publish_post_now
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-a", email="a@example.com")
OTHER = User(id="user-b", email="b@example.com")

IG_CDN_HOSTS = ("cdninstagram", "fbcdn", "cdn.test", "instagram.com")


def _tiny_jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 80), (40, 110, 180)).save(out, format="JPEG")
    return out.getvalue()


def _make_storage_admin(db: FakeSupabase) -> tuple[MagicMock, list[str]]:
    """Simula Supabase admin: las escrituras a `posts` van a `db` y Storage devuelve URLs propias."""
    uploaded_paths: list[str] = []
    admin = MagicMock()
    admin.table.side_effect = db.table

    bucket = MagicMock()

    def _upload(path: str, _data: bytes, _opts: dict | None = None):
        uploaded_paths.append(path)
        return {"path": path}

    bucket.upload.side_effect = _upload
    bucket.get_public_url.side_effect = lambda path: (
        f"https://storage.local/storage/v1/object/public/thumbnails/{path}"
    )
    bucket.list.return_value = []
    admin.storage.from_.return_value = bucket
    return admin, uploaded_paths


def _carousel_media(ig_id: str, ts: str = "2026-12-10T10:00:00+0000") -> dict[str, Any]:
    return {
        "id": ig_id,
        "media_type": "CAROUSEL_ALBUM",
        "media_url": f"https://cdn.test/{ig_id}-cover.jpg",
        "caption": f"Carrusel {ig_id}",
        "timestamp": ts,
    }


def _http_response(
    *,
    json_data: dict | None = None,
    content: bytes | None = None,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    if json_data is not None:
        resp.json.return_value = json_data
    if content is not None:
        resp.content = content
        resp.iter_content.return_value = [content]
    resp.raise_for_status.return_value = None
    return resp


def _assert_no_ig_urls(children: list[dict[str, Any]]) -> None:
    for child in children:
        base = str(child.get("thumbnail_base") or "")
        assert base, f"Cada hijo debe tener thumbnail_base persistente: {child}"
        for host in IG_CDN_HOSTS:
            assert host not in base, (
                f"Nunca debe guardarse una URL de Instagram en la lista: {base}"
            )
        assert "/thumbnails/" in base, f"thumbnail_base debe apuntar al bucket thumbnails: {base}"


@pytest.fixture(autouse=True)
def _reset_ig_pauses():
    instagram_insights._PAUSED_UNTIL.clear()
    yield
    instagram_insights._PAUSED_UNTIL.clear()


def test_sync_saves_ordered_carousel_children_and_is_idempotent():
    """Un carrusel sin lista guarda carousel_children en orden; una segunda pasada no vuelve a pedir hijos."""
    jpeg = _tiny_jpeg()
    db = FakeSupabase({"posts": []})
    admin, _ = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-1", "facebook")
    media = [_carousel_media("ig-car-1")]

    children_payload = {
        "data": [
            {"id": "c1", "media_type": "IMAGE", "media_url": "https://cdninstagram.com/c1.jpg"},
            {"id": "c2", "media_type": "IMAGE", "media_url": "https://cdninstagram.com/c2.jpg"},
            {"id": "c3", "media_type": "IMAGE", "media_url": "https://cdninstagram.com/c3.jpg"},
        ]
    }
    child_calls: list[str] = []

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        if "collaborative_media" in url:
            return _http_response(json_data={"data": []})
        if "ig-car-1" in url and "children" in str(params or url):
            child_calls.append(url)
            return _http_response(json_data=children_payload)
        if url.startswith("https://cdninstagram.com/") or url.startswith("https://cdn.test/"):
            return _http_response(content=jpeg, headers={"content-type": "image/jpeg"})
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=media),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER.id, instagram_account_id_db=7)

    rows = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-car-1"]
    assert len(rows) == 1
    children = rows[0].get("carousel_children")
    assert isinstance(children, list) and len(children) == 3
    assert [c["media_type"] for c in children] == ["IMAGE", "IMAGE", "IMAGE"]
    _assert_no_ig_urls(children)
    # Orden estable: las tres bases corresponden a los 3 hijos en orden y son distintas.
    bases = [c["thumbnail_base"] for c in children]
    assert len(set(bases)) == 3
    assert len(child_calls) == 1

    # Segunda pasada: idempotente, no vuelve a pedir children ni cambia la lista.
    child_calls.clear()
    with (
        patch.object(svc, "_get_all_media_paginated", return_value=media),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER.id, instagram_account_id_db=7)

    assert child_calls == [], (
        "Un carrusel que ya tiene carousel_children no debe volver a llamar a Instagram"
    )
    row_after = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-car-1"][0]
    assert row_after["carousel_children"] == children


def test_sync_carousel_video_child_uses_cover_thumbnail():
    """Un hijo VIDEO entra con su portada (`thumbnail_url`) y media_type='VIDEO', y cuenta en la lista."""
    jpeg = _tiny_jpeg()
    db = FakeSupabase({"posts": []})
    admin, _ = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-2", "facebook")
    media = [_carousel_media("ig-car-vid")]
    downloaded_urls: list[str] = []

    children_payload = {
        "data": [
            {"id": "c1", "media_type": "IMAGE", "media_url": "https://cdninstagram.com/c1.jpg"},
            {
                "id": "c2",
                "media_type": "VIDEO",
                "media_url": "https://cdninstagram.com/c2.mp4",
                "thumbnail_url": "https://cdninstagram.com/c2-cover.jpg",
            },
        ]
    }

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        if "collaborative_media" in url:
            return _http_response(json_data={"data": []})
        if "ig-car-vid" in url and "children" in str(params or url):
            return _http_response(json_data=children_payload)
        if url.startswith("https://cdninstagram.com/") or url.startswith("https://cdn.test/"):
            downloaded_urls.append(url)
            return _http_response(content=jpeg, headers={"content-type": "image/jpeg"})
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=media),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER.id, instagram_account_id_db=7)

    row = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-car-vid"][0]
    children = row.get("carousel_children")
    assert isinstance(children, list) and len(children) == 2
    assert [c["media_type"] for c in children] == ["IMAGE", "VIDEO"]
    _assert_no_ig_urls(children)
    assert "https://cdninstagram.com/c2-cover.jpg" in downloaded_urls
    assert "https://cdninstagram.com/c2.mp4" not in downloaded_urls


def test_sync_stops_children_calls_at_80_percent_usage():
    """Con X-Business-Use-Case-Usage >= 80 % no pide children y el carrusel queda sin lista."""
    db = FakeSupabase({"posts": []})
    admin, _ = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-budget", "facebook")
    media = [_carousel_media("ig-car-budget")]
    child_calls: list[str] = []

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        if "collaborative_media" in url:
            usage = json.dumps(
                {"ig-budget": [{"call_count": 80, "total_cputime": 10, "total_time": 10}]}
            )
            return _http_response(
                json_data={"data": []},
                headers={"X-Business-Use-Case-Usage": usage},
            )
        if "ig-car-budget" in url and "children" in str(params or url):
            child_calls.append(url)
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=media),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER.id, instagram_account_id_db=7)

    assert child_calls == [], "Con el uso en >= 80 % no debe llamarse a children"
    row = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-car-budget"][0]
    assert row.get("carousel_children") is None


def test_sync_continues_after_children_error_or_empty_response():
    """Un error de Instagram o una lista vacía dejan ese carrusel sin lista y el sync sigue con el siguiente."""
    jpeg = _tiny_jpeg()
    db = FakeSupabase({"posts": []})
    admin, _ = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-err", "facebook")
    media = [
        _carousel_media("ig-car-fail", "2026-12-10T10:00:00+0000"),
        _carousel_media("ig-car-empty", "2026-12-11T10:00:00+0000"),
        _carousel_media("ig-car-ok", "2026-12-12T10:00:00+0000"),
    ]

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        if "collaborative_media" in url:
            return _http_response(json_data={"data": []})
        if "ig-car-fail" in url and "children" in str(params or url):
            raise RuntimeError("Instagram devolvió 500")
        if "ig-car-empty" in url and "children" in str(params or url):
            return _http_response(json_data={"data": []})
        if "ig-car-ok" in url and "children" in str(params or url):
            return _http_response(
                json_data={
                    "data": [
                        {
                            "id": "ok1",
                            "media_type": "IMAGE",
                            "media_url": "https://cdninstagram.com/ok1.jpg",
                        },
                        {
                            "id": "ok2",
                            "media_type": "IMAGE",
                            "media_url": "https://cdninstagram.com/ok2.jpg",
                        },
                    ]
                }
            )
        if url.startswith("https://cdninstagram.com/") or url.startswith("https://cdn.test/"):
            return _http_response(content=jpeg, headers={"content-type": "image/jpeg"})
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=media),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER.id, instagram_account_id_db=7)

    by_id = {r["instagram_post_id"]: r for r in db.store["posts"]}
    assert by_id["ig-car-fail"].get("carousel_children") is None
    assert by_id["ig-car-empty"].get("carousel_children") is None
    ok_children = by_id["ig-car-ok"].get("carousel_children")
    assert isinstance(ok_children, list) and len(ok_children) == 2
    _assert_no_ig_urls(ok_children)


def test_sync_isolates_carousel_children_by_user_id():
    """Un hijo sincronizado para user-a nunca se escribe en una fila perteneciente a user-b."""
    jpeg = _tiny_jpeg()
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 100,
                    "user_id": OTHER.id,
                    "instagram_account_id": 7,
                    "instagram_post_id": "ig-other-user",
                    "content": "Carrusel de otro usuario",
                    "media_url": "https://cdn.test/other.jpg",
                    "post_type": "CAROUSEL_ALBUM",
                    "status": "published",
                    "carousel_children": None,
                },
                {
                    "id": 101,
                    "user_id": OWNER.id,
                    "instagram_account_id": 7,
                    "instagram_post_id": "ig-owner-car",
                    "content": "Carrusel propio",
                    "media_url": "https://cdn.test/owner.jpg",
                    "post_type": "CAROUSEL_ALBUM",
                    "status": "published",
                    "carousel_children": None,
                },
            ]
        }
    )
    admin, _ = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-iso", "facebook")
    media = [_carousel_media("ig-owner-car")]

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        if "collaborative_media" in url:
            return _http_response(json_data={"data": []})
        if "ig-owner-car" in url and "children" in str(params or url):
            return _http_response(
                json_data={
                    "data": [
                        {
                            "id": "o1",
                            "media_type": "IMAGE",
                            "media_url": "https://cdninstagram.com/o1.jpg",
                        },
                        {
                            "id": "o2",
                            "media_type": "IMAGE",
                            "media_url": "https://cdninstagram.com/o2.jpg",
                        },
                    ]
                }
            )
        if url.startswith("https://cdninstagram.com/") or url.startswith("https://cdn.test/"):
            return _http_response(content=jpeg, headers={"content-type": "image/jpeg"})
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=media),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER.id, instagram_account_id_db=7)

    other_row = [r for r in db.store["posts"] if r["id"] == 100][0]
    owner_row = [r for r in db.store["posts"] if r["id"] == 101][0]
    assert other_row["carousel_children"] is None
    assert isinstance(owner_row.get("carousel_children"), list)
    assert len(owner_row["carousel_children"]) == 2
    _assert_no_ig_urls(owner_row["carousel_children"])


def test_sociallab_carousel_created_and_published_stores_children():
    """Un carrusel creado o publicado desde SocialLab guarda carousel_children con thumbnail_base y media_type."""
    jpeg = _tiny_jpeg()
    slides = [
        {"index": 1, "role": "cover", "text": "1", "media_url": "https://storage.local/s1.jpg"},
        {"index": 2, "role": "body", "text": "2", "media_url": "https://storage.local/s2.jpg"},
        {"index": 3, "role": "cta", "text": "3", "media_url": "https://storage.local/s3.jpg"},
    ]
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 200,
                    "user_id": OWNER.id,
                    "instagram_account_id": 7,
                    "content": "Carrusel de SocialLab",
                    "media_url": "https://storage.local/s1.jpg",
                    "post_type": "carousel",
                    "content_format": "carousel",
                    "status": "draft",
                    "content_structure": {"slides": slides},
                    "carousel_children": None,
                    "instagram_accounts": {
                        "long_lived_access_token": "tok-enc",
                        "instagram_business_account_id": "ig-7",
                        "expires_at": "2027-12-01T00:00:00+00:00",
                    },
                }
            ],
            "scheduled_jobs": [],
        }
    )
    admin, _ = _make_storage_admin(db)

    # 1. Publicado desde SocialLab via publish_post_now
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = {"quota_usage": 0, "quota_total": 100}
    publisher.publish_post.return_value = {
        "id": "ig-pub-car-200",
        "permalink": "https://instagram.com/p/abc",
        "published_at": "2026-12-10T10:00:00+00:00",
    }

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=publisher),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
        patch("requests.get", return_value=_http_response(content=jpeg)),
    ):
        publish_post_now(200, OWNER, db)

    pub_row = [r for r in db.store["posts"] if r["id"] == 200][0]
    pub_children = pub_row.get("carousel_children")
    assert isinstance(pub_children, list) and len(pub_children) == 3
    assert [c["media_type"] for c in pub_children] == ["IMAGE", "IMAGE", "IMAGE"]
    _assert_no_ig_urls(pub_children)

    # 2. Creado desde SocialLab via POST /api/posts
    async def _mock_user():
        return OWNER

    prev_u = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = _mock_user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        client = TestClient(app)
        with (
            patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
            patch("services.post_media.get_supabase_admin_client", return_value=admin),
            patch("routes.posts_routes.admin_supabase", admin),
            patch("requests.get", return_value=_http_response(content=jpeg)),
        ):
            db.store["instagram_accounts"] = [{"id": 7, "user_id": OWNER.id}]
            # FakeSupabase no rellena `created_at`, que el modelo `Post` exige en la respuesta
            fake_table = db.table

            def _table_with_created_at(name: str):
                query = fake_table(name)
                fake_insert = query.insert
                query.insert = lambda data: fake_insert(
                    {"created_at": "2026-12-01T00:00:00+00:00", **data}
                )
                return query

            db.table = _table_with_created_at
            res = client.post(
                "/api/posts",
                data={
                    "content": "Nuevo carrusel",
                    "post_type": "carousel",
                    "content_format": "carousel",
                    "status": "draft",
                    "instagram_account_id": "7",
                    "content_structure": json.dumps({"slides": slides}),
                },
            )
    finally:
        for dep, val in ((get_current_user, prev_u), (get_user_supabase_client, prev_db)):
            if val is None:
                app.dependency_overrides.pop(dep, None)
            else:
                app.dependency_overrides[dep] = val

    assert res.status_code in (200, 201), res.text
    created = res.json()
    created_children = created.get("carousel_children")
    assert isinstance(created_children, list) and len(created_children) == 3
    assert [c["media_type"] for c in created_children] == ["IMAGE", "IMAGE", "IMAGE"]
    _assert_no_ig_urls(created_children)
