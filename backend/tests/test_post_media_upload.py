# ABOUTME: Tests desde spec.md para la normalización de imágenes al crear y editar posts
# desde el Planner (HEIC/HEIF, PNG, transparencia, JPEG > 8 MB, vídeo e imágenes corruptas).

import functools
import hashlib
import io
import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pillow_heif import register_heif_opener

import main
from auth.dependencies import get_current_user, get_user_supabase_client
from models.schemas import User
from services import post_media
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase

register_heif_opener()

EIGHT_MB = 8 * 1024 * 1024


def _make_heic_bytes(
    size: tuple[int, int] = (80, 60), exif_orientation: int | None = None
) -> bytes:
    img = Image.new("RGB", size, (25, 65, 190))
    # Cuadrante superior izquierdo rojo para verificar orientación real de los píxeles
    quad_w = max(1, size[0] // 4)
    quad_h = max(1, size[1] // 4)
    img.paste((220, 30, 30), (0, 0, quad_w, quad_h))
    buf = io.BytesIO()
    if exif_orientation is not None:
        exif = img.getexif()
        exif[0x0112] = exif_orientation
        img.save(buf, format="HEIF", exif=exif.tobytes())
    else:
        img.save(buf, format="HEIF")
    return buf.getvalue()


def _make_png_bytes(size: tuple[int, int] = (80, 60), transparent: bool = False) -> bytes:
    if transparent:
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        # Mitad derecha opaca oscura para contrastar con la mitad izquierda transparente
        img.paste((20, 45, 90, 255), (size[0] // 2, 0, size[0], size[1]))
    else:
        img = Image.new("RGB", size, (40, 120, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_webp_bytes(size: tuple[int, int] = (80, 60)) -> bytes:
    img = Image.new("RGB", size, (90, 160, 50))
    buf = io.BytesIO()
    img.save(buf, format="WEBP")
    return buf.getvalue()


def _make_jpeg_bytes(
    size: tuple[int, int] = (80, 60), noise: bool = False, quality: int = 90
) -> bytes:
    if noise:
        img = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    else:
        img = Image.new("RGB", size, (70, 90, 110))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


@functools.lru_cache(maxsize=1)
def _oversized_valid_jpeg_bytes() -> bytes:
    """JPEG real > 8 MB (2600x2600 con ruido de alta entropía a calidad 98, ~10 MB)."""
    data = _make_jpeg_bytes(size=(2600, 2600), noise=True, quality=98)
    assert len(data) > EIGHT_MB
    return data


@functools.lru_cache(maxsize=1)
def _large_12mp_rotated_heic_bytes() -> bytes:
    """Foto HEIC de ~12 MP (4032x3024) con orientación EXIF 6 (90° horario -> 3024x4032)."""
    return _make_heic_bytes(size=(4032, 3024), exif_orientation=6)


@functools.lru_cache(maxsize=1)
def _exact_8mb_jpeg_payload() -> bytes:
    """Bloque de exactamente 8 MB con cabecera JPEG pero cuerpo sintético (falla si Pillow lo abre)."""
    data = b"\xff\xd8\xff\xe0HEAD8M" + (b"J" * (EIGHT_MB - 20)) + b"TAIL-8MB!!"
    assert len(data) == EIGHT_MB
    return data


class _RecordingStorageBucket:
    def __init__(self, uploads: list, removals: list, fail_upload: Exception | None = None):
        self._uploads = uploads
        self._removals = removals
        self._fail_upload = fail_upload

    def upload(self, path: str, data: bytes, file_options=None):
        if self._fail_upload is not None:
            raise self._fail_upload
        self._uploads.append({"path": path, "data": data, "options": file_options})
        return {"Key": path}

    def get_public_url(self, path: str) -> str:
        return f"https://mock.storage.test/posts/{path}"

    def remove(self, paths: list[str]):
        self._removals.extend(paths)
        return []


class _RecordingStorage:
    def __init__(self):
        self.uploads: list[dict] = []
        self.removals: list[str] = []
        self.fail_upload: Exception | None = None

    def from_(self, bucket: str) -> _RecordingStorageBucket:
        assert bucket == "posts"
        return _RecordingStorageBucket(self.uploads, self.removals, self.fail_upload)


class _PostsFakeSupabase(FakeSupabase):
    def __init__(self, tables: dict):
        super().__init__(tables)
        self.storage = _RecordingStorage()

    def table(self, name: str):
        query = super().table(name)
        orig_insert = query.insert

        def insert_with_defaults(data):
            payload = {"created_at": "2026-12-09T12:00:00+00:00", **data}
            return orig_insert(payload)

        query.insert = insert_with_defaults
        return query


@pytest.fixture
def planner_upload_env():
    saved_overrides = dict(main.app.dependency_overrides)
    user_db = _PostsFakeSupabase(
        {
            "posts": [
                {
                    "id": 10,
                    "user_id": USER_ID,
                    "content": "Borrador con imagen previa",
                    "media_url": "https://mock.storage.test/posts/drafts/old.jpg",
                    "post_type": "post",
                    "status": "draft",
                    "scheduled_at": None,
                    "instagram_account_id": 1,
                    "created_at": "2026-12-09T10:00:00+00:00",
                },
                {
                    "id": 11,
                    "user_id": USER_ID,
                    "content": "Borrador sin imagen",
                    "media_url": None,
                    "post_type": "post",
                    "status": "draft",
                    "scheduled_at": None,
                    "instagram_account_id": 1,
                    "created_at": "2026-12-09T10:05:00+00:00",
                },
                {
                    "id": 99,
                    "user_id": "other-user-uuid-9999",
                    "content": "Post de otro usuario",
                    "media_url": "https://mock.storage.test/posts/drafts/other.jpg",
                    "post_type": "post",
                    "status": "draft",
                    "scheduled_at": None,
                    "instagram_account_id": 2,
                    "created_at": "2026-12-09T10:00:00+00:00",
                },
            ]
        }
    )
    admin_db = _PostsFakeSupabase(
        {
            "instagram_accounts": [
                {"id": 1, "user_id": USER_ID, "telegram_chat_id": None},
                {"id": 2, "user_id": "other-user-uuid-9999", "telegram_chat_id": None},
            ]
        }
    )

    async def _fake_user() -> User:
        return User(id=USER_ID, email="planner@sociallab.test")

    main.app.dependency_overrides[get_current_user] = _fake_user
    main.app.dependency_overrides[get_user_supabase_client] = lambda: user_db

    try:
        with patch("routes.posts_routes.admin_supabase", admin_db):
            yield TestClient(main.app), user_db, admin_db
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(saved_overrides)


# ---------------------------------------------------------------------------
# 1. Unidad: post_media.normalize_upload
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fmt_builder, filename, content_type",
    [
        (_make_heic_bytes, "IMG_1042.heic", "image/heic"),
        (_make_heic_bytes, "IMG_1043.heif", "image/heif"),
        (_make_png_bytes, "design.final.png", "image/png"),
        (_make_webp_bytes, "banner.webp", "image/webp"),
    ],
)
def test_normalize_upload_converts_non_jpeg_images_to_jpeg(fmt_builder, filename, content_type):
    raw = fmt_builder()

    out_bytes, ext, out_mime = post_media.normalize_upload(raw, filename, content_type)

    assert ext == "jpg"
    assert out_mime == "image/jpeg"
    assert len(out_bytes) <= EIGHT_MB
    with Image.open(io.BytesIO(out_bytes)) as img:
        assert img.format == "JPEG"
        assert img.size == (80, 60)


@pytest.mark.parametrize(
    "filename, content_type",
    [
        ("IMG_2001.heic", "application/octet-stream"),
        ("IMG_2002.HEIC", "application/octet-stream"),
        ("IMG_2003.HEIC", ""),
        ("IMG_2004.heif", None),
        ("foto.vacaciones.HEIF", ""),
    ],
)
def test_normalize_upload_detects_heic_by_extension_without_image_mime(filename, content_type):
    heic = _make_heic_bytes(size=(64, 48))

    out_bytes, ext, out_mime = post_media.normalize_upload(heic, filename, content_type)

    assert ext == "jpg"
    assert out_mime == "image/jpeg"
    with Image.open(io.BytesIO(out_bytes)) as img:
        assert img.format == "JPEG"
        assert img.size == (64, 48)


def test_normalize_upload_12mp_heic_applies_exif_orientation_and_fits_8mb():
    out_bytes, ext, out_mime = post_media.normalize_upload(
        _large_12mp_rotated_heic_bytes(), "IMG_12MP.HEIC", "image/heic"
    )

    assert ext == "jpg"
    assert out_mime == "image/jpeg"
    assert len(out_bytes) <= EIGHT_MB
    with Image.open(io.BytesIO(out_bytes)) as img:
        assert img.format == "JPEG"
        # Original 4032x3024 con EXIF 6 (90° horario) queda vertical 3024x4032
        assert img.size == (3024, 4032)
        # El cuadrante rojo (antes arriba-izquierda) rota a arriba-derecha
        r_right, g_right, b_right = img.getpixel((2900, 100))
        assert r_right > 180 and g_right < 80 and b_right < 80
        r_left, _, b_left = img.getpixel((100, 100))
        assert b_left > 140 and r_left < 80


def test_normalize_upload_keeps_jpeg_up_to_8mb_exact_without_opening():
    expected_sha256 = hashlib.sha256(_exact_8mb_jpeg_payload()).hexdigest()

    with patch("PIL.Image.open", side_effect=AssertionError("No debe abrir un JPEG <= 8 MB")):
        out_bytes, ext, out_mime = post_media.normalize_upload(
            _exact_8mb_jpeg_payload(), "matchday.jpg", "image/jpeg"
        )

    assert len(out_bytes) == EIGHT_MB
    assert hashlib.sha256(out_bytes).hexdigest() == expected_sha256
    assert ext == "jpg"
    assert out_mime == "image/jpeg"


@pytest.mark.parametrize(
    "filename, content_type",
    [
        ("goal_clip.mp4", "video/mp4"),
        ("behind_scenes.mov", "video/quicktime"),
    ],
)
def test_normalize_upload_keeps_video_untouched_without_opening(filename, content_type):
    video_payload = b"\x00\x00\x00\x18ftypmp42" + b"V" * 4096
    expected_ext = filename.rsplit(".", 1)[-1]

    with patch("PIL.Image.open", side_effect=AssertionError("No debe abrir vídeos con Pillow")):
        out_bytes, ext, out_mime = post_media.normalize_upload(
            video_payload, filename, content_type
        )

    assert out_bytes == video_payload
    assert ext == expected_ext
    assert out_mime == content_type


def test_normalize_upload_shrinks_jpeg_over_8mb_preserving_resolution():
    out_bytes, ext, out_mime = post_media.normalize_upload(
        _oversized_valid_jpeg_bytes(), "stadium_raw.jpg", "image/jpeg"
    )

    assert ext == "jpg"
    assert out_mime == "image/jpeg"
    assert len(out_bytes) <= EIGHT_MB
    with Image.open(io.BytesIO(out_bytes)) as img:
        assert img.format == "JPEG"
        assert img.size == (2600, 2600)


def _corrupt_payload(kind: str) -> bytes:
    if kind == "heic":
        return b"not-a-valid-heic-stream"
    if kind == "heic_octet":
        return b"octet-corrupt-heic"
    if kind == "png":
        return b"\x89PNG\r\n\x1a\ntruncated"
    if kind == "empty":
        return b""
    if kind == "oversized_jpg":
        return b"not-a-jpeg-" + b"X" * EIGHT_MB
    raise ValueError(kind)


@pytest.mark.parametrize(
    "kind, filename, content_type",
    [
        ("heic", "corrupt.heic", "image/heic"),
        ("heic_octet", "corrupt.HEIC", "application/octet-stream"),
        ("png", "corrupt.png", "image/png"),
        ("empty", "empty.png", "image/png"),
        ("oversized_jpg", "oversized_corrupt.jpg", "image/jpeg"),
    ],
)
def test_normalize_upload_raises_value_error_on_unreadable_image(kind, filename, content_type):
    with pytest.raises(ValueError):
        post_media.normalize_upload(_corrupt_payload(kind), filename, content_type)


# ---------------------------------------------------------------------------
# 2. Rutas: POST /api/posts y PUT /api/posts/{post_id}
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "builder, filename, content_type",
    [
        (_make_heic_bytes, "IMG_3001.heic", "image/heic"),
        (_make_heic_bytes, "IMG_3002.HEIC", "application/octet-stream"),
        (_make_heic_bytes, "IMG_3003.heic", ""),
        (_make_png_bytes, "lineup.png", "image/png"),
    ],
)
def test_create_post_converts_heic_and_png_to_jpeg_in_storage(
    planner_upload_env, builder, filename, content_type
):
    client, user_db, admin_db = planner_upload_env
    raw_media = builder()

    response = client.post(
        "/api/posts",
        data={
            "content": "Nuevo post desde el Planner",
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
            "notify_telegram": "false",
        },
        files={"media_file": (filename, raw_media, content_type)},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["media_url"].endswith(".jpg")

    assert len(admin_db.storage.uploads) == 1
    upload = admin_db.storage.uploads[0]
    assert upload["path"].startswith("drafts/")
    assert upload["path"].endswith(".jpg")
    assert upload["options"] == {"content-type": "image/jpeg"}
    assert len(upload["data"]) <= EIGHT_MB
    with Image.open(io.BytesIO(upload["data"])) as saved_img:
        assert saved_img.format == "JPEG"
        assert saved_img.size == (80, 60)

    created = [r for r in user_db.store["posts"] if r["id"] not in (10, 11, 99)]
    assert len(created) == 1
    assert created[0]["media_url"] == body["media_url"]


@pytest.mark.parametrize(
    "builder, filename, content_type",
    [
        (_make_heic_bytes, "IMG_4001.heic", "image/heic"),
        (_make_heic_bytes, "IMG_4002.HEIC", "application/octet-stream"),
        (_make_png_bytes, "updated_lineup.png", "image/png"),
    ],
)
def test_update_post_replaces_previous_image_with_converted_jpeg(
    planner_upload_env, builder, filename, content_type
):
    client, user_db, admin_db = planner_upload_env
    raw_media = builder()

    response = client.put(
        "/api/posts/10",
        data={
            "content": "Post editado con nueva foto",
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
        },
        files={"media_file": (filename, raw_media, content_type)},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["media_url"].endswith(".jpg")
    assert body["media_url"] != "https://mock.storage.test/posts/drafts/old.jpg"

    assert admin_db.storage.removals == ["drafts/old.jpg"]
    assert len(admin_db.storage.uploads) == 1
    upload = admin_db.storage.uploads[0]
    assert upload["path"].endswith(".jpg")
    assert upload["options"] == {"content-type": "image/jpeg"}
    with Image.open(io.BytesIO(upload["data"])) as saved_img:
        assert saved_img.format == "JPEG"

    updated_row = next(r for r in user_db.store["posts"] if r["id"] == 10)
    assert updated_row["media_url"] == body["media_url"]


def test_create_post_flattens_transparent_png_onto_white_background(planner_upload_env):
    client, _, admin_db = planner_upload_env
    transparent_png = _make_png_bytes(size=(80, 60), transparent=True)

    response = client.post(
        "/api/posts",
        data={
            "content": "Escudo PNG con fondo transparente",
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
            "notify_telegram": "false",
        },
        files={"media_file": ("badge.png", transparent_png, "image/png")},
    )

    assert response.status_code == 200, response.text
    assert len(admin_db.storage.uploads) == 1
    saved_jpeg = admin_db.storage.uploads[0]["data"]
    with Image.open(io.BytesIO(saved_jpeg)) as img:
        assert img.format == "JPEG"
        # Mitad izquierda era alfa=0 -> blanco en el JPEG guardado (no negro)
        r_bg, g_bg, b_bg = img.getpixel((15, 30))
        assert r_bg >= 248 and g_bg >= 248 and b_bg >= 248
        # Mitad derecha era (20, 45, 90, 255) -> sigue oscura
        r_fg, g_fg, b_fg = img.getpixel((65, 30))
        assert r_fg < 40 and g_fg < 65 and 70 <= b_fg <= 110


@pytest.mark.parametrize(
    "kind, filename, content_type",
    [
        ("heic", "damaged.heic", "image/heic"),
        ("heic_octet", "damaged.HEIC", "application/octet-stream"),
        ("png", "damaged.png", "image/png"),
        ("oversized_jpg", "damaged_big.jpg", "image/jpeg"),
    ],
)
def test_create_post_rejects_corrupt_image_with_422_and_uploads_nothing(
    planner_upload_env, kind, filename, content_type
):
    client, user_db, admin_db = planner_upload_env
    initial_ids = [r["id"] for r in user_db.store["posts"]]

    response = client.post(
        "/api/posts",
        data={
            "content": "Intento con imagen dañada",
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
            "notify_telegram": "false",
        },
        files={"media_file": (filename, _corrupt_payload(kind), content_type)},
    )

    assert response.status_code == 422, response.text
    assert "No se pudo leer la imagen" in response.json()["detail"]
    assert admin_db.storage.uploads == []
    assert [r["id"] for r in user_db.store["posts"]] == initial_ids


@pytest.mark.parametrize(
    "kind, filename, content_type",
    [
        ("heic", "damaged.heic", "image/heic"),
        ("png", "damaged.png", "image/png"),
        ("oversized_jpg", "damaged_big.jpg", "image/jpeg"),
    ],
)
def test_update_post_rejects_corrupt_image_with_422_and_preserves_old_media(
    planner_upload_env, kind, filename, content_type
):
    client, user_db, admin_db = planner_upload_env

    response = client.put(
        "/api/posts/10",
        data={
            "content": "Edición fallida con imagen corrupta",
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
        },
        files={"media_file": (filename, _corrupt_payload(kind), content_type)},
    )

    assert response.status_code == 422, response.text
    assert "No se pudo leer la imagen" in response.json()["detail"]
    assert admin_db.storage.uploads == []
    assert admin_db.storage.removals == []

    post_row = next(r for r in user_db.store["posts"] if r["id"] == 10)
    assert post_row["media_url"] == "https://mock.storage.test/posts/drafts/old.jpg"
    assert post_row["content"] == "Borrador con imagen previa"


def test_create_and_update_keep_small_jpeg_and_video_byte_for_byte(planner_upload_env):
    client, _, admin_db = planner_upload_env
    small_jpeg = _make_jpeg_bytes(size=(64, 64))
    video_bytes = b"\x00\x00\x00\x18ftypmp42-planner-video-payload"

    with patch("PIL.Image.open", side_effect=AssertionError("No debe abrir JPEG <= 8 MB ni vídeo")):
        res_create = client.post(
            "/api/posts",
            data={
                "content": "Post con JPEG válido",
                "post_type": "post",
                "status": "draft",
                "instagram_account_id": "1",
                "notify_telegram": "false",
            },
            files={"media_file": ("valid.jpg", small_jpeg, "image/jpeg")},
        )
        res_update = client.put(
            "/api/posts/10",
            data={
                "content": "Post actualizado a vídeo",
                "post_type": "reel",
                "status": "draft",
                "instagram_account_id": "1",
            },
            files={"media_file": ("highlight.mp4", video_bytes, "video/mp4")},
        )

    assert res_create.status_code == 200, res_create.text
    assert res_update.status_code == 200, res_update.text
    assert len(admin_db.storage.uploads) == 2

    jpg_upload, video_upload = admin_db.storage.uploads
    assert jpg_upload["data"] == small_jpeg
    assert jpg_upload["path"].endswith(".jpg")
    assert jpg_upload["options"] == {"content-type": "image/jpeg"}

    assert video_upload["data"] == video_bytes
    assert video_upload["path"].endswith(".mp4")
    assert video_upload["options"] == {"content-type": "video/mp4"}


def test_create_and_update_recompress_oversized_jpeg_below_8mb(planner_upload_env):
    client, _, admin_db = planner_upload_env

    res_create = client.post(
        "/api/posts",
        data={
            "content": "JPEG grande al crear",
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
            "notify_telegram": "false",
        },
        files={"media_file": ("big_create.jpg", _oversized_valid_jpeg_bytes(), "image/jpeg")},
    )
    res_update = client.put(
        "/api/posts/11",
        data={
            "content": "JPEG grande al editar",
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
        },
        files={"media_file": ("big_update.jpg", _oversized_valid_jpeg_bytes(), "image/jpeg")},
    )

    assert res_create.status_code == 200, res_create.text
    assert res_update.status_code == 200, res_update.text
    assert len(admin_db.storage.uploads) == 2
    for idx in range(2):
        assert admin_db.storage.uploads[idx]["path"].endswith(".jpg")
        assert admin_db.storage.uploads[idx]["options"] == {"content-type": "image/jpeg"}
        assert len(admin_db.storage.uploads[idx]["data"]) <= EIGHT_MB
        with Image.open(io.BytesIO(admin_db.storage.uploads[idx]["data"])) as img:
            assert img.format == "JPEG"


def test_storage_failure_after_conversion_still_returns_500(planner_upload_env):
    client, _, admin_db = planner_upload_env
    admin_db.storage.fail_upload = RuntimeError("storage bucket unavailable")

    response = client.post(
        "/api/posts",
        data={
            "content": "Fallo de Storage con HEIC válido",
            "post_type": "post",
            "status": "draft",
            "instagram_account_id": "1",
            "notify_telegram": "false",
        },
        files={"media_file": ("IMG_5000.heic", _make_heic_bytes(), "image/heic")},
    )

    assert response.status_code == 500
    assert "Error al procesar archivo multimedia" in response.json()["detail"]


@pytest.mark.parametrize("valid_heic", [True, False])
def test_update_post_checks_user_ownership_before_converting_or_removing_media(
    planner_upload_env, valid_heic
):
    client, user_db, admin_db = planner_upload_env
    media_bytes = _make_heic_bytes() if valid_heic else b"corrupt-heic-on-foreign-post"

    response = client.put(
        "/api/posts/99",
        data={
            "content": "Intento de editar post ajeno con HEIC",
            "post_type": "post",
            "status": "draft",
        },
        files={"media_file": ("IMG_9999.heic", media_bytes, "image/heic")},
    )

    assert response.status_code == 404
    assert admin_db.storage.uploads == []
    assert admin_db.storage.removals == []
    foreign_row = next(r for r in user_db.store["posts"] if r["id"] == 99)
    assert foreign_row["media_url"] == "https://mock.storage.test/posts/drafts/other.jpg"
    assert foreign_row["content"] == "Post de otro usuario"
