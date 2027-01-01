"""Tests adversariales para `carousel_children` en colaboraciones (AD-20, tarea 21.11).

Contrato verificado desde `openspec/changes/interfaz-planner/design.md` (AD-20),
`specs/calendar-image-previews/spec.md` y la tarea 21.11:
- Un carrusel en el que la cuenta es colaboradora (`is_collaboration=True`) recibe
  `carousel_children` (lista ordenada con `thumbnail_base` y `media_type`).
- Instagram no devuelve hijos en `collaborative_media` ni al pedir el nodo por id (400).
- Los hijos se obtienen con `business_discovery.username(<autor>)` usando el `username`
  del autor tomado de `collaborative_media`, paginando `media` hasta encontrar el
  `permalink` exacto (caso real 58240: autor `ballersbangkok`, página 2, 3 hijos).
- Hijo `VIDEO` entra con su portada (`thumbnail_url`) y nunca con el `.mp4`.
- Nunca se guarda una URL de Instagram en la lista.
- No encontrado o cuenta no profesional (400) → se queda sin lista y el sync sigue.
- Límite de páginas en `business_discovery` (nunca pagina sin fin).
- Solo se consulta si la fila aún no tiene `carousel_children`.
- Parada por uso (`X-Business-Use-Case-Usage` >= 80 %).
- Idempotente: una segunda pasada no vuelve a llamar a `business_discovery`.
- Aislamiento por `user_id` y coincidencia exacta de `permalink`.
"""

import io
import json
from typing import Any
from unittest.mock import MagicMock, patch

from PIL import Image
import pytest

from services import instagram_insights
from services.instagram_insights import InstagramInsightsService
from tests.fake_supabase import FakeSupabase

OWNER_ID = "user-a"
OTHER_ID = "user-b"
IG_CDN_HOSTS = ("cdninstagram", "fbcdn", "cdn.test", "instagram.com")


def _tiny_jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 80), (30, 120, 190)).save(out, format="JPEG")
    return out.getvalue()


def _make_storage_admin(db: FakeSupabase) -> MagicMock:
    admin = MagicMock()
    admin.table.side_effect = db.table
    bucket = MagicMock()
    bucket.upload.side_effect = lambda path, _data, _opts=None: {"path": path}
    bucket.get_public_url.side_effect = lambda path: (
        f"https://storage.local/storage/v1/object/public/thumbnails/{path}"
    )
    bucket.list.return_value = []
    admin.storage.from_.return_value = bucket
    return admin


def _http_response(
    *,
    json_data: dict[str, Any] | None = None,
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
    if status_code >= 400:
        import requests

        err = requests.exceptions.HTTPError(f"{status_code} Client Error")
        err.response = resp
        resp.raise_for_status.side_effect = err
    else:
        resp.raise_for_status.return_value = None
    return resp


def _is_business_discovery(url: str, params: dict[str, Any] | None) -> bool:
    fields = str((params or {}).get("fields") or "")
    return "business_discovery" in url or "business_discovery" in fields


def _assert_no_ig_urls(children: list[dict[str, Any]]) -> None:
    for child in children:
        base = str(child.get("thumbnail_base") or "")
        assert base, f"Cada hijo debe tener thumbnail_base persistente: {child}"
        for host in IG_CDN_HOSTS:
            assert host not in base, f"Nunca guardar URL de Instagram: {base}"
        assert "/thumbnails/" in base, f"Debe apuntar al bucket thumbnails: {base}"


@pytest.fixture(autouse=True)
def _reset_ig_pauses():
    instagram_insights._PAUSED_UNTIL.clear()
    yield
    instagram_insights._PAUSED_UNTIL.clear()


def _own_media_stub() -> list[dict[str, Any]]:
    # Al menos un post propio para que sync_posts_to_database no retorne pronto
    return [
        {
            "id": "ig-own-1",
            "media_type": "IMAGE",
            "media_url": "https://cdn.test/own1.jpg",
            "caption": "Post propio",
            "timestamp": "2026-12-10T10:00:00+0000",
        }
    ]


def test_sync_collaborative_carousel_fetches_children_via_business_discovery_paginated():
    """Caso 58240: autor ballersbangkok, página 2, 3 hijos (2 fotos + 1 vídeo); idempotente en 2.ª pasada."""
    jpeg = _tiny_jpeg()
    db = FakeSupabase({"posts": []})
    admin = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-7", "facebook")
    target_permalink = "https://www.instagram.com/p/D58240/"

    collab_item = {
        "id": "ig-collab-58240",
        "media_type": "CAROUSEL_ALBUM",
        "media_url": "https://cdn.test/58240-cover.jpg",
        "caption": "Bienvenida",
        "permalink": target_permalink,
        "username": "ballersbangkok",
        "timestamp": "2025-05-13T10:00:00+0000",
    }

    bd_calls: list[tuple[str, str]] = []
    downloaded_urls: list[str] = []

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        params = params or {}
        if "collaborative_media" in url:
            return _http_response(json_data={"data": [collab_item]})
        # Llamada directa por id: Instagram devuelve 400 en colaboraciones
        if url.endswith("/ig-collab-58240") and "children" in str(params.get("fields", "")):
            return _http_response(
                status_code=400,
                json_data={"error": {"message": "Unsupported get request", "code": 100}},
            )
        if _is_business_discovery(url, params):
            fields = str(params.get("fields") or "")
            bd_calls.append((url, fields))
            assert "ballersbangkok" in fields or "ballersbangkok" in url
            # Página 1: sin el permalink objetivo; devuelve cursor hacia página 2
            if "cursor-p2" not in fields and params.get("after") != "cursor-p2":
                return _http_response(
                    json_data={
                        "business_discovery": {
                            "media": {
                                "data": [
                                    {
                                        "id": "other-1",
                                        "permalink": "https://www.instagram.com/p/D58240_extra/",
                                        "media_type": "CAROUSEL_ALBUM",
                                        "children": {"data": []},
                                    }
                                ],
                                "paging": {"cursors": {"after": "cursor-p2"}},
                            }
                        }
                    }
                )
            # Página 2: contiene el carrusel 58240 con 3 hijos (2 IMAGE + 1 VIDEO)
            return _http_response(
                json_data={
                    "business_discovery": {
                        "media": {
                            "data": [
                                {
                                    "id": "bd-58240",
                                    "permalink": target_permalink,
                                    "media_type": "CAROUSEL_ALBUM",
                                    "children": {
                                        "data": [
                                            {
                                                "id": "c1",
                                                "media_type": "IMAGE",
                                                "media_url": "https://cdninstagram.com/b1.jpg",
                                            },
                                            {
                                                "id": "c2",
                                                "media_type": "VIDEO",
                                                "media_url": "https://cdninstagram.com/b2.mp4",
                                                "thumbnail_url": "https://cdninstagram.com/b2-cover.jpg",
                                            },
                                            {
                                                "id": "c3",
                                                "media_type": "IMAGE",
                                                "media_url": "https://cdninstagram.com/b3.jpg",
                                            },
                                        ]
                                    },
                                }
                            ],
                            "paging": {},
                        }
                    }
                }
            )
        if url.startswith("https://cdninstagram.com/") or url.startswith("https://cdn.test/"):
            downloaded_urls.append(url)
            return _http_response(content=jpeg, headers={"content-type": "image/jpeg"})
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=_own_media_stub()),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER_ID, instagram_account_id_db=7)

    rows = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-collab-58240"]
    assert len(rows) == 1
    assert rows[0]["is_collaboration"] is True
    children = rows[0].get("carousel_children")
    assert isinstance(children, list) and len(children) == 3, (
        f"El carrusel colaborativo 58240 debe recibir 3 hijos vía business_discovery, obtenido: {children}"
    )
    assert [c["media_type"] for c in children] == ["IMAGE", "VIDEO", "IMAGE"]
    _assert_no_ig_urls(children)
    assert "https://cdninstagram.com/b2-cover.jpg" in downloaded_urls
    assert "https://cdninstagram.com/b2.mp4" not in downloaded_urls
    assert len(bd_calls) == 2

    # Segunda pasada: idempotente, no vuelve a llamar a business_discovery ni altera la lista
    bd_calls.clear()
    with (
        patch.object(svc, "_get_all_media_paginated", return_value=_own_media_stub()),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER_ID, instagram_account_id_db=7)

    assert bd_calls == [], (
        "Si el carrusel colaborativo ya tiene lista no debe volver a consultar business_discovery"
    )
    row_after = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-collab-58240"][0]
    assert row_after["carousel_children"] == children


def test_sync_collaborative_carousel_not_found_or_non_professional_leaves_unchanged():
    """Autor no profesional (400), permalink no encontrado o sin username dejan el post sin lista y el sync continúa."""
    jpeg = _tiny_jpeg()
    db = FakeSupabase({"posts": []})
    admin = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-7", "facebook")

    collabs = [
        {
            "id": "ig-collab-private",
            "media_type": "CAROUSEL_ALBUM",
            "media_url": "https://cdn.test/priv.jpg",
            "caption": "Cuenta personal",
            "permalink": "https://www.instagram.com/p/PRIV/",
            "username": "personal_user",
            "timestamp": "2025-05-10T10:00:00+0000",
        },
        {
            "id": "ig-collab-missing",
            "media_type": "CAROUSEL_ALBUM",
            "media_url": "https://cdn.test/miss.jpg",
            "caption": "No encontrado",
            "permalink": "https://www.instagram.com/p/MISS/",
            "username": "pro_missing",
            "timestamp": "2025-05-11T10:00:00+0000",
        },
        {
            "id": "ig-collab-no-user",
            "media_type": "CAROUSEL_ALBUM",
            "media_url": "https://cdn.test/nouser.jpg",
            "caption": "Sin autor",
            "permalink": "https://www.instagram.com/p/NOUSER/",
            "timestamp": "2025-05-11T12:00:00+0000",
        },
        {
            "id": "ig-collab-ok",
            "media_type": "CAROUSEL_ALBUM",
            "media_url": "https://cdn.test/ok.jpg",
            "caption": "Válido",
            "permalink": "https://www.instagram.com/p/OK/",
            "username": "pro_ok",
            "timestamp": "2025-05-12T10:00:00+0000",
        },
    ]

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        params = params or {}
        if "collaborative_media" in url:
            return _http_response(json_data={"data": collabs})
        if _is_business_discovery(url, params):
            fields = str(params.get("fields") or "")
            if "personal_user" in fields:
                return _http_response(
                    status_code=400,
                    json_data={"error": {"message": "Invalid user id", "code": 110}},
                )
            if "pro_missing" in fields:
                return _http_response(
                    json_data={
                        "business_discovery": {
                            "media": {
                                "data": [
                                    {
                                        "id": "unrelated",
                                        "permalink": "https://www.instagram.com/p/OTHER/",
                                        "media_type": "CAROUSEL_ALBUM",
                                    }
                                ],
                                "paging": {},
                            }
                        }
                    }
                )
            if "pro_ok" in fields:
                return _http_response(
                    json_data={
                        "business_discovery": {
                            "media": {
                                "data": [
                                    {
                                        "id": "bd-ok",
                                        "permalink": "https://www.instagram.com/p/OK/",
                                        "media_type": "CAROUSEL_ALBUM",
                                        "children": {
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
                                        },
                                    }
                                ],
                                "paging": {},
                            }
                        }
                    }
                )
        if url.startswith("https://cdninstagram.com/") or url.startswith("https://cdn.test/"):
            return _http_response(content=jpeg, headers={"content-type": "image/jpeg"})
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=_own_media_stub()),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER_ID, instagram_account_id_db=7)

    by_id = {r["instagram_post_id"]: r for r in db.store["posts"]}
    assert by_id["ig-collab-private"].get("carousel_children") is None
    assert by_id["ig-collab-missing"].get("carousel_children") is None
    assert by_id["ig-collab-no-user"].get("carousel_children") is None
    ok_children = by_id["ig-collab-ok"].get("carousel_children")
    assert isinstance(ok_children, list) and len(ok_children) == 2
    _assert_no_ig_urls(ok_children)


def test_sync_collaborative_carousel_respects_page_limit():
    """Si el autor tiene decenas de páginas sin el permalink, deja de paginar en un tope acotado."""
    db = FakeSupabase({"posts": []})
    admin = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-7", "facebook")

    collab_item = {
        "id": "ig-collab-deep",
        "media_type": "CAROUSEL_ALBUM",
        "media_url": "https://cdn.test/deep.jpg",
        "caption": "Muy antiguo",
        "permalink": "https://www.instagram.com/p/DEEP/",
        "username": "busy_creator",
        "timestamp": "2023-01-01T10:00:00+0000",
    }

    page_count = 0

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        nonlocal page_count
        params = params or {}
        if "collaborative_media" in url:
            return _http_response(json_data={"data": [collab_item]})
        if _is_business_discovery(url, params):
            page_count += 1
            if page_count >= 50:
                return _http_response(
                    json_data={"business_discovery": {"media": {"data": [], "paging": {}}}}
                )
            return _http_response(
                json_data={
                    "business_discovery": {
                        "media": {
                            "data": [
                                {
                                    "id": f"m-{page_count}",
                                    "permalink": f"https://www.instagram.com/p/OTHER-{page_count}/",
                                    "media_type": "IMAGE",
                                }
                            ],
                            "paging": {"cursors": {"after": f"cur-{page_count + 1}"}},
                        }
                    }
                }
            )
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=_own_media_stub()),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER_ID, instagram_account_id_db=7)

    assert page_count > 0, "Debe consultar business_discovery para intentar encontrar el carrusel"
    assert page_count <= 10, f"Debe respetar un límite de páginas (llamó {page_count} veces)"
    row = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-collab-deep"][0]
    assert row.get("carousel_children") is None


def test_sync_collaborative_carousel_only_requests_when_missing_list():
    """No llama a business_discovery para un carrusel colaborativo que ya tiene carousel_children."""
    existing_children = [
        {
            "thumbnail_base": "https://storage.local/storage/v1/object/public/thumbnails/u/1/a",
            "media_type": "IMAGE",
        },
        {
            "thumbnail_base": "https://storage.local/storage/v1/object/public/thumbnails/u/1/b",
            "media_type": "IMAGE",
        },
    ]
    jpeg = _tiny_jpeg()
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 500,
                    "user_id": OWNER_ID,
                    "instagram_account_id": 7,
                    "instagram_post_id": "ig-collab-done",
                    "content": "Ya tiene lista",
                    "media_url": "https://cdn.test/done.jpg",
                    "post_type": "CAROUSEL_ALBUM",
                    "status": "published",
                    "is_collaboration": True,
                    "carousel_children": existing_children,
                }
            ]
        }
    )
    admin = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-7", "facebook")

    collabs = [
        {
            "id": "ig-collab-done",
            "media_type": "CAROUSEL_ALBUM",
            "media_url": "https://cdn.test/done.jpg",
            "caption": "Ya tiene lista",
            "permalink": "https://www.instagram.com/p/DONE/",
            "username": "already_done_author",
            "timestamp": "2025-05-01T10:00:00+0000",
        },
        {
            "id": "ig-collab-pending",
            "media_type": "CAROUSEL_ALBUM",
            "media_url": "https://cdn.test/pending.jpg",
            "caption": "Sin lista",
            "permalink": "https://www.instagram.com/p/PENDING/",
            "username": "pending_author",
            "timestamp": "2025-05-02T10:00:00+0000",
        },
    ]

    bd_fields: list[str] = []

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        params = params or {}
        if "collaborative_media" in url:
            return _http_response(json_data={"data": collabs})
        if _is_business_discovery(url, params):
            fields = str(params.get("fields") or "")
            bd_fields.append(fields)
            return _http_response(
                json_data={
                    "business_discovery": {
                        "media": {
                            "data": [
                                {
                                    "id": "bd-p",
                                    "permalink": "https://www.instagram.com/p/PENDING/",
                                    "media_type": "CAROUSEL_ALBUM",
                                    "children": {
                                        "data": [
                                            {
                                                "id": "p1",
                                                "media_type": "IMAGE",
                                                "media_url": "https://cdninstagram.com/p1.jpg",
                                            },
                                            {
                                                "id": "p2",
                                                "media_type": "IMAGE",
                                                "media_url": "https://cdninstagram.com/p2.jpg",
                                            },
                                        ]
                                    },
                                }
                            ],
                            "paging": {},
                        }
                    }
                }
            )
        if url.startswith("https://cdninstagram.com/") or url.startswith("https://cdn.test/"):
            return _http_response(content=jpeg, headers={"content-type": "image/jpeg"})
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=_own_media_stub()),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER_ID, instagram_account_id_db=7)

    assert len(bd_fields) == 1, (
        f"Solo debe consultar business_discovery para el carrusel sin lista: {bd_fields}"
    )
    assert "already_done_author" not in bd_fields[0]
    assert "pending_author" in bd_fields[0]
    by_id = {r["instagram_post_id"]: r for r in db.store["posts"]}
    assert by_id["ig-collab-done"]["carousel_children"] == existing_children
    assert len(by_id["ig-collab-pending"]["carousel_children"]) == 2


def test_sync_collaborative_carousel_stops_at_80_percent_usage():
    """Con X-Business-Use-Case-Usage >= 80 % no llama a business_discovery y deja el carrusel sin lista."""
    db = FakeSupabase({"posts": []})
    admin = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-budget", "facebook")

    collab_item = {
        "id": "ig-collab-budget",
        "media_type": "CAROUSEL_ALBUM",
        "media_url": "https://cdn.test/budget.jpg",
        "caption": "Presupuesto agotado",
        "permalink": "https://www.instagram.com/p/BUDGET/",
        "username": "ballersbangkok",
        "timestamp": "2025-05-13T10:00:00+0000",
    }

    bd_calls: list[str] = []

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        params = params or {}
        if "collaborative_media" in url:
            usage = json.dumps(
                {"ig-budget": [{"call_count": 80, "total_cputime": 10, "total_time": 10}]}
            )
            return _http_response(
                json_data={"data": [collab_item]},
                headers={"X-Business-Use-Case-Usage": usage},
            )
        if _is_business_discovery(url, params):
            bd_calls.append(url)
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=_own_media_stub()),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER_ID, instagram_account_id_db=7)

    assert bd_calls == [], "Con uso >= 80 % no debe llamar a business_discovery"
    row = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-collab-budget"][0]
    assert row.get("carousel_children") is None


def test_sync_collaborative_carousel_isolates_user_id():
    """Los hijos de una colaboración de user-a nunca se escriben en la fila de user-b."""
    jpeg = _tiny_jpeg()
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 900,
                    "user_id": OTHER_ID,
                    "instagram_account_id": 7,
                    "instagram_post_id": "ig-collab-other-user",
                    "content": "De otro usuario",
                    "media_url": "https://cdn.test/other.jpg",
                    "post_type": "CAROUSEL_ALBUM",
                    "status": "published",
                    "is_collaboration": True,
                    "carousel_children": None,
                }
            ]
        }
    )
    admin = _make_storage_admin(db)
    svc = InstagramInsightsService("tok", "ig-7", "facebook")

    collab_item = {
        "id": "ig-collab-mine",
        "media_type": "CAROUSEL_ALBUM",
        "media_url": "https://cdn.test/mine.jpg",
        "caption": "Propia",
        "permalink": "https://www.instagram.com/p/MINE/",
        "username": "collab_partner",
        "timestamp": "2025-05-14T10:00:00+0000",
    }

    def _fake_get(url: str, params=None, timeout=30, **kwargs):
        params = params or {}
        if "collaborative_media" in url:
            return _http_response(json_data={"data": [collab_item]})
        if _is_business_discovery(url, params):
            return _http_response(
                json_data={
                    "business_discovery": {
                        "media": {
                            "data": [
                                {
                                    "id": "bd-mine",
                                    "permalink": "https://www.instagram.com/p/MINE/",
                                    "media_type": "CAROUSEL_ALBUM",
                                    "children": {
                                        "data": [
                                            {
                                                "id": "m1",
                                                "media_type": "IMAGE",
                                                "media_url": "https://cdninstagram.com/m1.jpg",
                                            },
                                            {
                                                "id": "m2",
                                                "media_type": "IMAGE",
                                                "media_url": "https://cdninstagram.com/m2.jpg",
                                            },
                                        ]
                                    },
                                }
                            ],
                            "paging": {},
                        }
                    }
                }
            )
        if url.startswith("https://cdninstagram.com/") or url.startswith("https://cdn.test/"):
            return _http_response(content=jpeg, headers={"content-type": "image/jpeg"})
        return _http_response(json_data={"data": []})

    with (
        patch.object(svc, "_get_all_media_paginated", return_value=_own_media_stub()),
        patch("services.instagram_insights.requests.get", side_effect=_fake_get),
        patch("services.instagram_insights.time.sleep"),
        patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin),
    ):
        svc.sync_posts_to_database(db, user_id=OWNER_ID, instagram_account_id_db=7)

    other_row = [r for r in db.store["posts"] if r["id"] == 900][0]
    mine_row = [r for r in db.store["posts"] if r.get("instagram_post_id") == "ig-collab-mine"][0]
    assert other_row["carousel_children"] is None
    assert isinstance(mine_row.get("carousel_children"), list)
    assert len(mine_row["carousel_children"]) == 2
    _assert_no_ig_urls(mine_row["carousel_children"])
