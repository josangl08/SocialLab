"""Tests adversariales para estilos de pantalla de Stories (AD-17, block 12.1)."""

import io
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageChops

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.story_render import render_frame
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-owner", email="owner@example.com")
OTHER = User(id="user-other", email="other@example.com")
ACCOUNT_ID = 12
POST_ID = 301


class _LayoutDB(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.storage_files: Dict[str, bytes] = {}
        self.fail_download = False

    @property
    def storage(self):
        db = self

        class _Bucket:
            def upload(self, path: str, data: bytes, file_options: dict | None = None):
                db.storage_files[path] = data
                return {"path": path}

            def download(self, path: str) -> bytes:
                if db.fail_download:
                    raise RuntimeError("Storage unavailable")
                if path not in db.storage_files:
                    raise FileNotFoundError(path)
                return db.storage_files[path]

            def get_public_url(self, path: str) -> str:
                return f"https://storage.test/posts/{path}"

            def remove(self, paths: List[str]):
                for p in paths:
                    db.storage_files.pop(p, None)
                return {"removed": paths}

        class _Storage:
            def from_(self, _bucket: str):
                return _Bucket()

        return _Storage()


def _photo_bytes(
    size: tuple[int, int],
    color: tuple[int, int, int] = (230, 220, 200),
    border_color: tuple[int, int, int] | None = None,
    border: int = 24,
) -> bytes:
    img = Image.new("RGB", size, color)
    if border_color is not None:
        inner = Image.new(
            "RGB", (max(1, size[0] - 2 * border), max(1, size[1] - 2 * border)), color
        )
        bg = Image.new("RGB", size, border_color)
        bg.paste(inner, (border, border))
        img = bg
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def _open_jpeg(data: bytes) -> Image.Image:
    assert 0 < len(data) <= 8 * 1024 * 1024
    img = Image.open(io.BytesIO(data))
    assert img.format == "JPEG"
    assert img.size == (1080, 1920)
    return img.convert("RGB")


def _seq_post(
    post_id: int = POST_ID,
    user_id: str = OWNER.id,
    frame_state: str = "pending",
    layout: str | None = None,
    applied_layout: str | None = None,
    source_path: str | None = f"stories/{POST_ID}/1_src.jpg",
    rendered_url: str = f"https://storage.test/posts/stories/{POST_ID}/1.jpg?v=old",
    text: str = "Palma, de noche. Dos veces la misma catedral.",
) -> Dict[str, Any]:
    frame1: Dict[str, Any] = {
        "index": 1,
        "role": "hook",
        "text": text,
        "sticker": "poll",
        "sticker_payload": {"question": "¿Volverías?"},
        "media_type": "image",
        "drive_file_id": "drv-1",
        "source_path": source_path,
        "rendered_url": rendered_url,
        "state": frame_state,
    }
    if layout is not None:
        frame1["layout"] = layout
    if applied_layout is not None:
        frame1["applied_layout"] = applied_layout
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": ACCOUNT_ID,
        "content": text,
        "media_url": rendered_url,
        "post_type": "STORIES",
        "content_format": "story",
        "status": "draft",
        "created_at": "2026-12-16T08:00:00+00:00",
        "scheduled_at": None,
        "publication_date": None,
        "instagram_post_id": None,
        "content_structure": {
            "topic": "Palma",
            "delivery": "instagram",
            "frames": [
                frame1,
                {
                    "index": 2,
                    "role": "body",
                    "text": "Segunda pantalla intacta.",
                    "sticker": None,
                    "media_type": "image",
                    "source_path": f"stories/{post_id}/2_src.jpg",
                    "rendered_url": f"https://storage.test/posts/stories/{post_id}/2.jpg?v=f2",
                    "state": "pending",
                },
            ],
        },
    }


def _client_for(db: _LayoutDB, user: User = OWNER) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("size", "expected_layout"),
    [
        ((1080, 1920), "title"),  # ratio 1.778 >= 1.7
        ((1000, 1700), "title"),  # ratio 1.70 exact boundary
        ((1000, 1690), "framed"),  # ratio 1.69 < 1.7
        ((1000, 1000), "framed"),  # square
        ((1600, 900), "framed"),  # landscape
    ],
    ids=["vertical-9-16", "boundary-1.7", "boundary-1.69", "square", "landscape"],
)
def test_auto_layout_chosen_by_photo_aspect_ratio(
    size: tuple[int, int], expected_layout: str
) -> None:
    db = _LayoutDB(
        {
            "posts": [_seq_post()],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Europe/Madrid"}
            ],
            "scheduled_jobs": [],
        }
    )
    db.storage_files[f"stories/{POST_ID}/1_src.jpg"] = _photo_bytes(size)
    with patch("routes.story_routes.admin_supabase", db):
        res = _client_for(db).patch(f"/api/stories/{POST_ID}/frames/1", json={"layout": "auto"})
    assert res.status_code == 200
    body = res.json()
    assert body["layout"] == "auto"
    assert body["applied_layout"] == expected_layout
    assert body["source_url"] == f"https://storage.test/posts/stories/{POST_ID}/1_src.jpg"


@pytest.mark.parametrize("layout", ["title", "labels", "framed"])
def test_render_frame_supports_all_three_layouts_and_empty_text_has_no_chrome(
    layout: str,
) -> None:
    photo = _photo_bytes((1080, 1920), color=(240, 240, 240))
    out_empty = _open_jpeg(render_frame(photo, "", layout=layout))
    out_text = _open_jpeg(
        render_frame(photo, "¿Qué desayunas mañana, señor? Te cuento el sitio.", layout=layout)
    )
    assert ImageChops.difference(out_empty, out_text).getbbox() is not None

    # En title y labels sin texto no queda degradado, barra ni etiqueta oscura
    if layout in ("title", "labels"):
        lo = min(c for c, _ in out_empty.getextrema())
        assert lo > 200


@pytest.mark.parametrize("layout", ["title", "labels", "framed"])
@pytest.mark.parametrize(
    "text",
    [
        " ".join(["Mercado"] * 90),
        "A" * 120,
    ],
    ids=["very-long", "unbreakable-word"],
)
def test_text_stays_within_safe_zone_for_all_layouts(layout: str, text: str) -> None:
    # Fondo claro para detectar píxeles de texto/etiquetas fuera de la zona segura
    photo = _photo_bytes((1080, 1920), color=(250, 250, 250))
    out = _open_jpeg(render_frame(photo, text, layout=layout))
    if layout != "framed":
        # Márgenes laterales (x < 32 y x >= 1048) sin letras ni etiquetas blancas/oscuras en x < 32
        left_strip = out.crop((0, 154, 32, 1766))
        right_strip = out.crop((1048, 154, 1080, 1766))
        # En title la parte superior de los márgenes no tiene nada; en labels nada en todo el alto
        if layout == "labels":
            assert min(lo for lo, _ in left_strip.getextrema()) > 200
            assert min(lo for lo, _ in right_strip.getextrema()) > 200


def test_framed_keeps_entire_landscape_photo_without_cropping_edges() -> None:
    # Borde rojo muy visible en los cuatro lados: si se recortara a 9:16 desaparecerían izquierda/derecha
    photo = _photo_bytes((1600, 900), color=(220, 230, 240), border_color=(255, 0, 0), border=40)
    out = _open_jpeg(render_frame(photo, "Atardecer en Kuching. Foto entera.", layout="framed"))
    # La tarjeta enmarcada es de 960 px centrada (x = 60..1020)
    card_row = [out.getpixel((x, 460)) for x in range(60, 1020)]
    red_left = any(r > 180 and g < 80 and b < 80 for r, g, b in card_row[:80])
    red_right = any(r > 180 and g < 80 and b < 80 for r, g, b in card_row[-80:])
    assert red_left and red_right

    # El fondo fuera de la tarjeta queda oscurecido (brillo ~0.34)
    corner = out.getpixel((10, 10))
    assert max(corner) < 130


def test_render_frame_rejects_unknown_layout() -> None:
    photo = _photo_bytes((1080, 1920))
    with pytest.raises(ValueError):
        render_frame(photo, "Hola", layout="neon")


def test_patch_layout_repaints_from_storage_without_drive_and_updates_version() -> None:
    db = _LayoutDB(
        {
            "posts": [_seq_post(layout="auto", applied_layout="title")],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Europe/Madrid"}
            ],
            "scheduled_jobs": [],
        }
    )
    db.storage_files[f"stories/{POST_ID}/1_src.jpg"] = _photo_bytes((1080, 1920))
    drive = MagicMock()
    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.story_routes.get_drive_connector", return_value=drive),
    ):
        res = _client_for(db).patch(f"/api/stories/{POST_ID}/frames/1", json={"layout": "labels"})
    assert res.status_code == 200
    body = res.json()
    assert body["layout"] == "labels"
    assert body["applied_layout"] == "labels"
    assert body["rendered_url"] != f"https://storage.test/posts/stories/{POST_ID}/1.jpg?v=old"
    assert body["text"] == "Palma, de noche. Dos veces la misma catedral."
    assert body["sticker"] == "poll"
    drive.get_image_bytes.assert_not_called()

    # La segunda pantalla no cambia
    post_row = db.store["posts"][0]
    frame2 = post_row["content_structure"]["frames"][1]
    assert frame2["text"] == "Segunda pantalla intacta."
    assert frame2["rendered_url"].endswith("?v=f2")


def test_patch_layout_other_owner_returns_404_and_no_changes() -> None:
    db = _LayoutDB(
        {
            "posts": [_seq_post(user_id=OWNER.id, layout="title", applied_layout="title")],
            "instagram_accounts": [],
            "scheduled_jobs": [],
        }
    )
    with patch("routes.story_routes.admin_supabase", db):
        res = _client_for(db, user=OTHER).patch(
            f"/api/stories/{POST_ID}/frames/1", json={"layout": "labels"}
        )
    assert res.status_code == 404
    assert db.store["posts"][0]["content_structure"]["frames"][0]["layout"] == "title"


@pytest.mark.parametrize("state", ["published", "sent"])
def test_patch_layout_on_delivered_frame_returns_409(state: str) -> None:
    db = _LayoutDB(
        {
            "posts": [_seq_post(frame_state=state, layout="title", applied_layout="title")],
            "instagram_accounts": [],
            "scheduled_jobs": [],
        }
    )
    with patch("routes.story_routes.admin_supabase", db):
        res = _client_for(db).patch(f"/api/stories/{POST_ID}/frames/1", json={"layout": "framed"})
    assert res.status_code == 409
    assert db.store["posts"][0]["content_structure"]["frames"][0]["layout"] == "title"


def test_patch_layout_while_publishing_returns_409() -> None:
    db = _LayoutDB(
        {
            "posts": [_seq_post(layout="title", applied_layout="title")],
            "instagram_accounts": [],
            "scheduled_jobs": [{"post_id": POST_ID, "status": "running"}],
        }
    )
    with patch("routes.story_routes.admin_supabase", db):
        res = _client_for(db).patch(f"/api/stories/{POST_ID}/frames/1", json={"layout": "labels"})
    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"


def test_patch_layout_storage_error_preserves_previous_layout_and_image() -> None:
    db = _LayoutDB(
        {
            "posts": [_seq_post(layout="title", applied_layout="title")],
            "instagram_accounts": [],
            "scheduled_jobs": [],
        }
    )
    db.fail_download = True
    with patch("routes.story_routes.admin_supabase", db):
        res = _client_for(db).patch(f"/api/stories/{POST_ID}/frames/1", json={"layout": "labels"})
    assert res.status_code == 502
    frame1 = db.store["posts"][0]["content_structure"]["frames"][0]
    assert frame1["layout"] == "title"
    assert frame1["applied_layout"] == "title"
    assert frame1["rendered_url"].endswith("?v=old")


def test_patch_layout_unknown_value_returns_422() -> None:
    db = _LayoutDB(
        {
            "posts": [_seq_post()],
            "instagram_accounts": [],
            "scheduled_jobs": [],
        }
    )
    with patch("routes.story_routes.admin_supabase", db):
        res = _client_for(db).patch(f"/api/stories/{POST_ID}/frames/1", json={"layout": "invalid"})
    assert res.status_code == 422


def test_get_stories_includes_source_url_on_frames() -> None:
    db = _LayoutDB(
        {
            "posts": [_seq_post(layout="auto", applied_layout="framed")],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Europe/Madrid"}
            ],
            "scheduled_jobs": [],
        }
    )
    with patch("routes.story_routes.admin_supabase", db):
        res = _client_for(db).get(f"/api/stories?account_id={ACCOUNT_ID}")
    assert res.status_code == 200
    frame1 = res.json()["sequences"][0]["content_structure"]["frames"][0]
    assert frame1["source_url"] == f"https://storage.test/posts/stories/{POST_ID}/1_src.jpg"
    assert frame1["applied_layout"] == "framed"
