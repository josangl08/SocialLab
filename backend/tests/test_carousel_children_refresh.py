"""Tests adversariales para refresco y guardado de `carousel_children` (bloque 22.1b, W2).

Contrato desde `specs/calendar-image-previews/spec.md` («Carousel Images Are Kept»):
- `PUT /api/posts/{id}` de 3 a 4 láminas, reordenando o sustituyendo la foto de una lámina
  recalcula y guarda `carousel_children`.
- Si una lámina falla al calcular la lista, `carousel_children` queda vacía (nunca desfasada).
- Si las láminas no cambian, no se recalcula.
- Una pieza publicada no cambia `carousel_children`.
- `create_draft_posts` (taller) y `supabase_create_post` (MCP) guardan la lista con `user_id`.
- `review_slot_service.set_slide_image` y `crop_post(..., slide_index=...)` refrescan la lista.
- `publish_post_job` guarda la lista si falta; un fallo al guardarla no impide publicar.
- Aislamiento por `user_id`: un usuario ajeno no puede escribir `carousel_children`.
"""

import io
import json
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.hermes.workshops import destination_service, review_slot_service
from services.scheduler.post_scheduler import publish_post_job
from tests.fake_supabase import FakeSupabase, _Query

OWNER = User(id="user-car-owner", email="owner@example.com")
OTHER = User(id="user-car-other", email="other@example.com")
ACCOUNT_ID = 7


class _InsertWithCreatedAtQuery(_Query):
    def execute(self):
        if self.op == "insert":
            rows = self.payload if isinstance(self.payload, list) else [self.payload]
            for r in rows:
                r.setdefault("created_at", "2026-12-15T10:00:00+00:00")
        return super().execute()


class _CarouselDB(FakeSupabase):
    def __init__(self, tables: dict[str, list[dict[str, Any]]]):
        super().__init__(tables)
        self.storage_files: dict[str, bytes] = {}

    def table(self, name: str):
        return _InsertWithCreatedAtQuery(self.store, name)

    @property
    def storage(self):
        db = self

        class _Bucket:
            def upload(self, path: str, data: bytes, file_options: dict | None = None):
                db.storage_files[path] = data
                return {"path": path}

            def get_public_url(self, path: str) -> str:
                return f"https://storage.local/storage/v1/object/public/thumbnails/{path}"

        class _Storage:
            def from_(self, _bucket: str):
                return _Bucket()

        return _Storage()


def _tiny_jpeg(color: tuple[int, int, int] = (40, 110, 180)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 80), color).save(out, format="JPEG")
    return out.getvalue()


def _slides(urls: list[str]) -> list[dict[str, Any]]:
    return [{"index": i + 1, "role": "idea", "media_url": u} for i, u in enumerate(urls)]


def _children_for(urls: list[str]) -> list[dict[str, str]]:
    """Convierte cada URL de lámina en un hijo determinista para distinguir orden y cambios."""
    return [
        {
            "thumbnail_base": f"https://storage.local/thumb/{u.rsplit('/', 1)[-1]}",
            "media_type": "IMAGE",
        }
        for u in urls
    ]


def _fake_children_from_slides(_user_id: str, _post_id: int, structure: Any):
    slides = structure.get("slides") if isinstance(structure, dict) else None
    if not isinstance(slides, list) or len(slides) < 2:
        return None
    urls = [s.get("media_url") for s in slides]
    if any(not u for u in urls):
        return None
    return _children_for(urls)


def _base_carousel_post(
    post_id: int = 500,
    *,
    status: str = "draft",
    urls: list[str] | None = None,
    children: list[dict[str, str]] | None = None,
    user_id: str = OWNER.id,
) -> dict[str, Any]:
    urls = urls or [
        "https://storage.local/posts/500/a.jpg",
        "https://storage.local/posts/500/b.jpg",
        "https://storage.local/posts/500/c.jpg",
    ]
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Carrusel de prueba",
        "post_type": "carousel",
        "content_format": "carousel",
        "status": status,
        "media_url": urls[0],
        "scheduled_at": None,
        "publication_date": "2026-12-10T10:00:00+00:00" if status == "published" else None,
        "created_at": "2026-12-01T10:00:00+00:00",
        "content_structure": {"slides": _slides(urls)},
        "carousel_children": _children_for(urls) if children is None else children,
    }


def _client(db: _CarouselDB, user: User = OWNER) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app)


@pytest.fixture(autouse=True)
def _cleanup_overrides():
    yield
    app.dependency_overrides.clear()


def test_put_post_3_to_4_slides_updates_carousel_children():
    """Al pasar de 3 a 4 láminas en PUT /api/posts/{id}, carousel_children pasa a 4 elementos."""
    post = _base_carousel_post()
    new_urls = [
        "https://storage.local/posts/500/a.jpg",
        "https://storage.local/posts/500/b.jpg",
        "https://storage.local/posts/500/c.jpg",
        "https://storage.local/posts/500/d.jpg",
    ]
    db = _CarouselDB(
        {
            "posts": [post],
            "instagram_accounts": [{"id": ACCOUNT_ID, "user_id": OWNER.id, "is_active": True}],
        }
    )
    client = _client(db)
    with patch(
        "services.carousel_children.children_from_slides",
        side_effect=_fake_children_from_slides,
    ):
        resp = client.put(
            f"/api/posts/{post['id']}",
            data={
                "content": "Carrusel actualizado",
                "post_type": "carousel",
                "status": "draft",
                "content_format": "carousel",
                "content_structure": json.dumps({"slides": _slides(new_urls)}),
            },
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["carousel_children"] == _children_for(new_urls)
    assert db.store["posts"][0]["carousel_children"] == _children_for(new_urls)


def test_put_post_reordered_slides_updates_carousel_children():
    """Reordenar las láminas en PUT /api/posts/{id} reordena carousel_children."""
    post = _base_carousel_post()
    reordered = [
        "https://storage.local/posts/500/c.jpg",
        "https://storage.local/posts/500/a.jpg",
        "https://storage.local/posts/500/b.jpg",
    ]
    db = _CarouselDB({"posts": [post]})
    client = _client(db)
    with patch(
        "services.carousel_children.children_from_slides",
        side_effect=_fake_children_from_slides,
    ):
        resp = client.put(
            f"/api/posts/{post['id']}",
            data={
                "content": "Carrusel reordenado",
                "post_type": "carousel",
                "status": "draft",
                "content_format": "carousel",
                "content_structure": json.dumps({"slides": _slides(reordered)}),
            },
        )

    assert resp.status_code == 200, resp.text
    assert db.store["posts"][0]["carousel_children"] == _children_for(reordered)


def test_put_post_replaced_slide_photo_updates_carousel_children():
    """Cambiar la foto de una lámina actualiza la lista carousel_children."""
    post = _base_carousel_post()
    replaced = [
        "https://storage.local/posts/500/a.jpg",
        "https://storage.local/posts/500/b_new.jpg",
        "https://storage.local/posts/500/c.jpg",
    ]
    db = _CarouselDB({"posts": [post]})
    client = _client(db)
    with patch(
        "services.carousel_children.children_from_slides",
        side_effect=_fake_children_from_slides,
    ):
        resp = client.put(
            f"/api/posts/{post['id']}",
            data={
                "content": "Foto sustituida",
                "post_type": "carousel",
                "status": "draft",
                "content_format": "carousel",
                "content_structure": json.dumps({"slides": _slides(replaced)}),
            },
        )

    assert resp.status_code == 200, resp.text
    assert db.store["posts"][0]["carousel_children"] == _children_for(replaced)


def test_put_post_slide_failure_clears_carousel_children():
    """Si una lámina falla al calcular la lista, carousel_children queda vacía (no con datos viejos)."""
    post = _base_carousel_post()
    new_urls = [
        "https://storage.local/posts/500/a.jpg",
        "https://storage.local/posts/500/b.jpg",
        "https://storage.local/posts/500/c.jpg",
        "https://storage.local/posts/500/broken.jpg",
    ]
    db = _CarouselDB({"posts": [post]})
    client = _client(db)
    with patch("services.carousel_children.children_from_slides", return_value=None):
        resp = client.put(
            f"/api/posts/{post['id']}",
            data={
                "content": "Lámina rota",
                "post_type": "carousel",
                "status": "draft",
                "content_format": "carousel",
                "content_structure": json.dumps({"slides": _slides(new_urls)}),
            },
        )

    assert resp.status_code == 200, resp.text
    assert not db.store["posts"][0].get("carousel_children"), (
        "Si falla una lámina, carousel_children debe quedar vacía y no conservar la lista antigua"
    )


def test_put_post_unchanged_slides_does_not_recompute_children():
    """Editar solo el texto sin cambiar las láminas no recalcula carousel_children."""
    post = _base_carousel_post()
    original_children = list(post["carousel_children"])
    same_urls = [s["media_url"] for s in post["content_structure"]["slides"]]
    db = _CarouselDB({"posts": [post]})
    client = _client(db)
    with patch("services.carousel_children.children_from_slides") as mock_calc:
        resp = client.put(
            f"/api/posts/{post['id']}",
            data={
                "content": "Solo cambia el texto",
                "post_type": "carousel",
                "status": "draft",
                "content_format": "carousel",
                "content_structure": json.dumps({"slides": _slides(same_urls)}),
            },
        )

    assert resp.status_code == 200, resp.text
    assert mock_calc.call_count == 0
    assert db.store["posts"][0]["carousel_children"] == original_children


def test_put_post_published_carousel_preserves_carousel_children():
    """Una publicación ya publicada en Instagram conserva su carousel_children original."""
    post = _base_carousel_post(status="published")
    original_children = list(post["carousel_children"])
    changed_urls = [
        "https://storage.local/posts/500/a.jpg",
        "https://storage.local/posts/500/b.jpg",
        "https://storage.local/posts/500/c.jpg",
        "https://storage.local/posts/500/d.jpg",
    ]
    db = _CarouselDB({"posts": [post]})
    client = _client(db)
    with patch("services.carousel_children.children_from_slides") as mock_calc:
        resp = client.put(
            f"/api/posts/{post['id']}",
            data={
                "content": "Texto corregido tras publicar",
                "post_type": "carousel",
                "status": "published",
                "content_format": "carousel",
                "content_structure": json.dumps({"slides": _slides(changed_urls)}),
            },
        )

    assert resp.status_code == 200, resp.text
    assert mock_calc.call_count == 0
    assert db.store["posts"][0]["carousel_children"] == original_children


def test_create_draft_posts_saves_carousel_children():
    """Un borrador de carrusel creado desde un taller guarda carousel_children con user_id."""
    urls = [
        "https://storage.local/posts/d/1.jpg",
        "https://storage.local/posts/d/2.jpg",
    ]
    db = _CarouselDB({"posts": []})
    account = {"id": ACCOUNT_ID, "user_id": OWNER.id}
    draft = {
        "content": "Borrador taller",
        "post_type": "carousel",
        "content_format": "carousel",
        "media_url": urls[0],
        "content_structure": {"slides": _slides(urls)},
    }
    with (
        patch.object(destination_service, "get_supabase_admin_client", return_value=db),
        patch(
            "services.carousel_children.children_from_slides",
            side_effect=_fake_children_from_slides,
        ),
    ):
        ids = destination_service.create_draft_posts(account, [draft])

    assert len(ids) == 1
    row = db.store["posts"][0]
    assert row["user_id"] == OWNER.id
    assert row.get("carousel_children") == _children_for(urls)


def test_mcp_create_post_saves_carousel_children():
    """supabase_create_post (MCP) guarda carousel_children en un carrusel con láminas."""
    from mcp import supabase_server

    urls = [
        "https://storage.local/posts/mcp/1.jpg",
        "https://storage.local/posts/mcp/2.jpg",
        "https://storage.local/posts/mcp/3.jpg",
    ]
    db = _CarouselDB(
        {
            "posts": [],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": OWNER.id,
                    "username": "demo",
                    "humanize_captions": False,
                }
            ],
        }
    )
    with (
        patch.object(supabase_server, "get_supabase_admin_client", return_value=db),
        patch(
            "services.carousel_children.children_from_slides",
            side_effect=_fake_children_from_slides,
        ),
    ):
        result = supabase_server.supabase_create_post(
            instagram_account_id=ACCOUNT_ID,
            caption="Carrusel MCP",
            media_url=urls[0],
            content_format="carousel",
            content_structure={"slides": _slides(urls)},
        )

    assert "id" in result or db.store["posts"]
    row = db.store["posts"][0]
    assert row["user_id"] == OWNER.id
    assert row.get("carousel_children") == _children_for(urls)


@pytest.mark.asyncio
async def test_review_slot_set_slide_image_refreshes_carousel_children():
    """Cambiar la imagen de una lámina en revisión actualiza carousel_children."""
    post = _base_carousel_post(post_id=601)
    db = _CarouselDB({"posts": [post]})
    with patch(
        "services.carousel_children.children_from_slides",
        side_effect=_fake_children_from_slides,
    ):
        new_url = await review_slot_service.set_slide_image(
            db, 601, 1, _tiny_jpeg((200, 40, 40)), user_id=OWNER.id
        )

    updated = db.store["posts"][0]
    expected_urls = [s["media_url"] for s in updated["content_structure"]["slides"]]
    assert expected_urls[1] == new_url
    assert updated["carousel_children"] == _children_for(expected_urls)


@pytest.mark.asyncio
async def test_review_slot_crop_post_slide_refreshes_carousel_children():
    """Recortar una lámina en revisión actualiza carousel_children."""
    urls = [
        "https://storage.local/posts/602/s0.jpg",
        "https://storage.local/posts/602/s1.jpg",
    ]
    post = _base_carousel_post(post_id=602, urls=urls)
    post["content_structure"]["slides"][1]["drive_file_id"] = "drv-s1"
    db = _CarouselDB({"posts": [post]})

    fake_tg = MagicMock()
    fake_tg._download_drive_image = AsyncMock(return_value=_tiny_jpeg((10, 180, 90)))

    with (
        patch.object(review_slot_service, "TelegramService", return_value=fake_tg),
        patch(
            "services.carousel_children.children_from_slides",
            side_effect=_fake_children_from_slides,
        ),
    ):
        res = await review_slot_service.crop_post(
            db,
            session_id="sess-1",
            proposal_id="prop-1",
            post_id=602,
            anchor=0.25,
            user_id=OWNER.id,
            slide_index=1,
        )

    updated = db.store["posts"][0]
    expected_urls = [s["media_url"] for s in updated["content_structure"]["slides"]]
    assert expected_urls[1] == res["media_url"]
    assert updated["carousel_children"] == _children_for(expected_urls)


def test_publish_post_job_saves_missing_carousel_children_and_survives_failure():
    """publish_post_job guarda carousel_children si falta; si falla, la publicación sigue igual."""
    urls = [
        "https://storage.local/posts/701/1.jpg",
        "https://storage.local/posts/701/2.jpg",
    ]
    when = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()

    for should_fail in (False, True):
        post = _base_carousel_post(
            post_id=701 if not should_fail else 702,
            status="scheduled",
            urls=urls,
            children=[],
        )
        post["scheduled_at"] = when
        db = _CarouselDB(
            {
                "posts": [post],
                "instagram_accounts": [
                    {
                        "id": ACCOUNT_ID,
                        "user_id": OWNER.id,
                        "is_active": True,
                        "telegram_chat_id": None,
                        "drive_folder_id": None,
                        "token_invalid": False,
                    }
                ],
                "scheduled_jobs": [{"post_id": post["id"], "status": "pending"}],
            }
        )
        fake_publisher = MagicMock()
        fake_publisher.get_publishing_quota.return_value = {"quota_total": 50, "quota_usage": 0}
        fake_publisher.publish_post.return_value = {
            "id": "ig-pub-701",
            "permalink": "https://instagram.com/p/701",
        }
        side_effect = RuntimeError("storage down") if should_fail else _fake_children_from_slides

        with (
            patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
            patch(
                "services.scheduler.post_scheduler.InstagramPublisher",
                return_value=fake_publisher,
            ),
            patch("services.carousel_children.children_from_slides", side_effect=side_effect),
            patch("services.post_cleanup.PostCleanupService"),
            patch("services.scheduler.post_scheduler._notify_status"),
        ):
            publish_post_job(post["id"])

        row = db.store["posts"][0]
        assert row["status"] == "published"
        assert row["instagram_post_id"] == "ig-pub-701"
        if should_fail:
            assert not row.get("carousel_children")
        else:
            assert row.get("carousel_children") == _children_for(urls)


@pytest.mark.asyncio
async def test_foreign_user_cannot_write_carousel_children():
    """Un user_id ajeno no puede alterar carousel_children ni por PUT ni por revisión."""
    post = _base_carousel_post(post_id=801, user_id=OWNER.id)
    original_children = list(post["carousel_children"])
    db = _CarouselDB({"posts": [post]})
    client = _client(db, user=OTHER)

    resp = client.put(
        f"/api/posts/{post['id']}",
        data={
            "content": "Intento ajeno",
            "post_type": "carousel",
            "status": "draft",
            "content_format": "carousel",
            "content_structure": json.dumps(
                {"slides": _slides(["https://evil/1.jpg", "https://evil/2.jpg"])}
            ),
        },
    )
    assert resp.status_code == 404
    assert db.store["posts"][0]["carousel_children"] == original_children

    with pytest.raises(review_slot_service.SlotNotFound):
        await review_slot_service.set_slide_image(db, post["id"], 0, _tiny_jpeg(), user_id=OTHER.id)
    assert db.store["posts"][0]["carousel_children"] == original_children

    with pytest.raises(review_slot_service.SlotNotFound):
        await review_slot_service.crop_post(
            db,
            session_id="s",
            proposal_id="p",
            post_id=post["id"],
            user_id=OTHER.id,
            slide_index=0,
        )
    assert db.store["posts"][0]["carousel_children"] == original_children
