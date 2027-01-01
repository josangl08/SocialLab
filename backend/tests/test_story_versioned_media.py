"""Tests adversariales para rutas versionadas de Stories en Storage (bloque 25.7, AD-8 / W2)."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from PIL import Image

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.story_sequence_service import deliver
from tests.fake_supabase import FakeSupabase, _Query

OWNER = User(id="user-owner-257", email="owner257@example.com")
ACCOUNT_ID = 12
STORAGE_PREFIX = "https://storage.test/posts/"


class _VersionedQuery(_Query):
    def lt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self


class _VersionedDB(FakeSupabase):
    def __init__(
        self,
        tables: Dict[str, List[Dict[str, Any]]],
        *,
        on_upload: Callable[[str], None] | None = None,
    ):
        super().__init__(tables)
        self.storage_files: Dict[str, bytes] = {}
        self.removed_paths: List[str] = []
        self._on_upload = on_upload

    def table(self, name: str) -> _VersionedQuery:
        return _VersionedQuery(self.store, name)

    @property
    def storage(self):
        db = self

        class _Bucket:
            def upload(self, path: str, data: bytes, file_options: dict | None = None):
                if db._on_upload is not None:
                    db._on_upload(path)
                db.storage_files[path] = data
                return {"path": path}

            def download(self, path: str) -> bytes:
                if path not in db.storage_files:
                    raise FileNotFoundError(path)
                return db.storage_files[path]

            def get_public_url(self, path: str) -> str:
                return f"{STORAGE_PREFIX}{path}"

            def list(self, path: str = "", options: dict | None = None):
                prefix = f"{path.strip('/')}/"
                children: Dict[str, Any] = {}
                for full in db.storage_files:
                    if full.startswith(prefix):
                        name, _, rest = full[len(prefix) :].partition("/")
                        # Una subcarpeta llega sin `id`, como en Supabase Storage
                        children[name] = {"name": name, "id": None if rest else full}
                items = [children[name] for name in sorted(children)]
                offset = int((options or {}).get("offset", 0))
                return items[offset : offset + int((options or {}).get("limit", 100))]

            def remove(self, paths: List[str]):
                for p in paths:
                    db.removed_paths.append(p)
                    db.storage_files.pop(p, None)
                return {"removed": paths}

        class _Storage:
            def from_(self, _bucket: str):
                return _Bucket()

        return _Storage()


def _path_from_url(url: str | None) -> str:
    assert url is not None, "Se esperaba una URL de Storage, no None"
    assert url.startswith(STORAGE_PREFIX), f"URL inesperada: {url}"
    return url[len(STORAGE_PREFIX) :].split("?", 1)[0]


def _assert_same_bytes(actual: bytes, expected: bytes, path: str) -> None:
    if actual != expected:
        raise AssertionError(
            f"El contenido de {path} cambió ({len(actual)} bytes != {len(expected)} bytes esperados)"
        )


def _jpeg_bytes(
    color: tuple[int, int, int] = (210, 180, 150), size: tuple[int, int] = (600, 900)
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def _mp4_bytes(tag: bytes = b"OLD_VIDEO") -> bytes:
    return b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + tag + b"\x00" * 64


def _client(db: _VersionedDB, user: User = OWNER) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app)


def _seq_row(
    post_id: int,
    frames: List[Dict[str, Any]],
    *,
    status: str = "scheduled",
    media_thumbnail_url: str | None = None,
) -> Dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "id": post_id,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Secuencia de prueba",
        "media_url": frames[0].get("rendered_url"),
        "media_thumbnail_url": media_thumbnail_url,
        "thumbnail_url_base": None,
        "post_type": "STORIES",
        "content_format": "story",
        "status": status,
        "scheduled_at": now_iso if status == "scheduled" else None,
        "publication_date": None,
        "created_at": now_iso,
        "instagram_post_id": None,
        "content_structure": {
            "topic": "Mercado de Satok",
            "delivery": "instagram",
            "frames": frames,
        },
    }


def _flip_job_running(db_holder: Dict[str, _VersionedDB], post_id: int) -> Callable[[str], None]:
    def _cb(_path: str) -> None:
        db = db_holder["db"]
        if not any(
            j["post_id"] == post_id and j["status"] == "running" for j in db.store["scheduled_jobs"]
        ):
            db.store["scheduled_jobs"].append({"id": 1, "post_id": post_id, "status": "running"})

    return _cb


# --- (a) Carrera foto→foto y vídeo→vídeo de la misma extensión ---


def test_race_photo_to_photo_upload_returns_409_and_preserves_old_bytes() -> None:
    """Si el job pasa a running durante la subida foto→foto, 409 PUBLISH_IN_PROGRESS,
    la fila no cambia y los bytes originales de la foto y su render siguen intactos."""
    post_id = 701
    old_src_path = f"stories/{post_id}/1_src.jpg"
    old_rendered_path = f"stories/{post_id}/1.jpg"
    old_src_bytes = _jpeg_bytes(color=(220, 40, 40))
    old_rendered_bytes = _jpeg_bytes(color=(200, 30, 30))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Foto original",
            "media_type": "image",
            "source_path": old_src_path,
            "rendered_url": f"{STORAGE_PREFIX}{old_rendered_path}?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Segunda pantalla",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/2.jpg?v=old",
            "state": "pending",
        },
    ]
    db_holder: Dict[str, _VersionedDB] = {}
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="scheduled")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=_flip_job_running(db_holder, post_id),
    )
    db_holder["db"] = db
    db.storage_files[old_src_path] = old_src_bytes
    db.storage_files[old_rendered_path] = old_rendered_bytes

    new_photo_bytes = _jpeg_bytes(color=(30, 210, 80))
    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={"file": ("nueva.jpg", new_photo_bytes, "image/jpeg")},
        )

    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"

    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert saved_frame["rendered_url"] == f"{STORAGE_PREFIX}{old_rendered_path}?v=old"
    assert saved_frame["source_path"] == old_src_path
    assert db.store["posts"][0]["media_url"] == f"{STORAGE_PREFIX}{old_rendered_path}?v=old"

    # Los ficheros que apunta la fila conservan exactamente sus bytes anteriores
    _assert_same_bytes(db.storage_files[old_rendered_path], old_rendered_bytes, old_rendered_path)
    _assert_same_bytes(db.storage_files[old_src_path], old_src_bytes, old_src_path)


def test_race_photo_to_photo_drive_patch_returns_409_and_preserves_old_bytes() -> None:
    """Misma carrera foto→foto al elegir otra foto de Drive vía PATCH."""
    post_id = 702
    old_src_path = f"stories/{post_id}/1_src.jpg"
    old_rendered_path = f"stories/{post_id}/1.jpg"
    old_src_bytes = _jpeg_bytes(color=(210, 60, 60))
    old_rendered_bytes = _jpeg_bytes(color=(190, 50, 50))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Foto Drive original",
            "media_type": "image",
            "drive_file_id": "drv-old",
            "source_path": old_src_path,
            "rendered_url": f"{STORAGE_PREFIX}{old_rendered_path}?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Segunda pantalla",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/2.jpg?v=old",
            "state": "pending",
        },
    ]
    db_holder: Dict[str, _VersionedDB] = {}
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="scheduled")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=_flip_job_running(db_holder, post_id),
    )
    db_holder["db"] = db
    db.storage_files[old_src_path] = old_src_bytes
    db.storage_files[old_rendered_path] = old_rendered_bytes

    drive = MagicMock()
    drive.get_file_metadata.return_value = {"mimeType": "image/jpeg", "size": "10240"}
    drive.get_image_bytes.return_value = (_jpeg_bytes(color=(20, 180, 220)), "image/jpeg")

    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.story_routes.get_drive_connector", return_value=drive),
    ):
        res = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"drive_file_id": "drv-new"},
        )

    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"

    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert saved_frame["drive_file_id"] == "drv-old"
    assert saved_frame["rendered_url"] == f"{STORAGE_PREFIX}{old_rendered_path}?v=old"
    assert saved_frame["source_path"] == old_src_path

    _assert_same_bytes(db.storage_files[old_rendered_path], old_rendered_bytes, old_rendered_path)
    _assert_same_bytes(db.storage_files[old_src_path], old_src_bytes, old_src_path)


def test_race_video_to_video_same_ext_with_cover_returns_409_and_preserves_old_bytes() -> None:
    """Carrera vídeo→vídeo (.mp4→.mp4) con portada: 409 PUBLISH_IN_PROGRESS, fila intacta
    y tanto el vídeo como la portada anteriores conservan sus bytes."""
    post_id = 703
    old_vid_path = f"stories/{post_id}/1.mp4"
    old_cover_path = f"stories/{post_id}/1_cover.jpg"
    old_vid_bytes = _mp4_bytes(b"OLD_MP4_PAYLOAD")
    old_cover_bytes = _jpeg_bytes(color=(10, 20, 200))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Vídeo original",
            "media_type": "video",
            "rendered_url": f"{STORAGE_PREFIX}{old_vid_path}?v=old",
            "cover_url": f"{STORAGE_PREFIX}{old_cover_path}?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Segunda pantalla",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/2.jpg?v=old",
            "state": "pending",
        },
    ]
    db_holder: Dict[str, _VersionedDB] = {}
    db = _VersionedDB(
        {
            "posts": [
                _seq_row(
                    post_id,
                    frames,
                    status="scheduled",
                    media_thumbnail_url=f"{STORAGE_PREFIX}{old_cover_path}?v=old",
                )
            ],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=_flip_job_running(db_holder, post_id),
    )
    db_holder["db"] = db
    db.storage_files[old_vid_path] = old_vid_bytes
    db.storage_files[old_cover_path] = old_cover_bytes

    new_vid_bytes = _mp4_bytes(b"NEW_MP4_PAYLOAD")
    new_cover_bytes = _jpeg_bytes(color=(250, 220, 10))
    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={
                "file": ("nuevo.mp4", new_vid_bytes, "video/mp4"),
                "cover": ("nueva_portada.jpg", new_cover_bytes, "image/jpeg"),
            },
        )

    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"

    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert saved_frame["rendered_url"] == f"{STORAGE_PREFIX}{old_vid_path}?v=old"
    assert saved_frame["cover_url"] == f"{STORAGE_PREFIX}{old_cover_path}?v=old"
    assert db.store["posts"][0]["media_thumbnail_url"] == f"{STORAGE_PREFIX}{old_cover_path}?v=old"

    _assert_same_bytes(db.storage_files[old_vid_path], old_vid_bytes, old_vid_path)
    _assert_same_bytes(db.storage_files[old_cover_path], old_cover_bytes, old_cover_path)


def test_race_video_to_video_same_ext_without_cover_returns_409_and_preserves_old_bytes() -> None:
    """Carrera vídeo→vídeo (.mp4→.mp4) sin portada: 409 PUBLISH_IN_PROGRESS, fila intacta
    y el vídeo anterior conserva sus bytes."""
    post_id = 704
    old_vid_path = f"stories/{post_id}/1.mp4"
    old_vid_bytes = _mp4_bytes(b"OLD_MP4_NO_COVER")

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Vídeo sin portada",
            "media_type": "video",
            "rendered_url": f"{STORAGE_PREFIX}{old_vid_path}?v=old",
            "cover_url": None,
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Segunda pantalla",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/2.jpg?v=old",
            "state": "pending",
        },
    ]
    db_holder: Dict[str, _VersionedDB] = {}
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="scheduled")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=_flip_job_running(db_holder, post_id),
    )
    db_holder["db"] = db
    db.storage_files[old_vid_path] = old_vid_bytes

    new_vid_bytes = _mp4_bytes(b"NEW_MP4_NO_COVER")
    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={"file": ("nuevo.mp4", new_vid_bytes, "video/mp4")},
        )

    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"

    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert saved_frame["rendered_url"] == f"{STORAGE_PREFIX}{old_vid_path}?v=old"
    assert saved_frame["cover_url"] is None
    _assert_same_bytes(db.storage_files[old_vid_path], old_vid_bytes, old_vid_path)


# --- (b) Carrera al cambiar solo el texto o el estilo de una pantalla con foto ---


def test_race_text_only_patch_returns_409_and_preserves_old_rendered_bytes() -> None:
    """Al cambiar solo el texto de una pantalla con foto, si el job arranca durante la subida
    del nuevo render: 409 PUBLISH_IN_PROGRESS, fila intacta y bytes anteriores conservados."""
    post_id = 705
    old_src_path = f"stories/{post_id}/1_src.jpg"
    old_rendered_path = f"stories/{post_id}/1.jpg"
    old_src_bytes = _jpeg_bytes(color=(180, 120, 90))
    old_rendered_bytes = _jpeg_bytes(color=(170, 110, 80))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Texto original",
            "layout": "auto",
            "applied_layout": "framed",
            "media_type": "image",
            "source_path": old_src_path,
            "rendered_url": f"{STORAGE_PREFIX}{old_rendered_path}?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Segunda pantalla",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/2.jpg?v=old",
            "state": "pending",
        },
    ]
    db_holder: Dict[str, _VersionedDB] = {}
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="scheduled")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=_flip_job_running(db_holder, post_id),
    )
    db_holder["db"] = db
    db.storage_files[old_src_path] = old_src_bytes
    db.storage_files[old_rendered_path] = old_rendered_bytes

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"text": "Texto nuevo que no debe pisar el anterior"},
        )

    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"

    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert saved_frame["text"] == "Texto original"
    assert saved_frame["rendered_url"] == f"{STORAGE_PREFIX}{old_rendered_path}?v=old"
    assert saved_frame["source_path"] == old_src_path
    _assert_same_bytes(db.storage_files[old_rendered_path], old_rendered_bytes, old_rendered_path)
    _assert_same_bytes(db.storage_files[old_src_path], old_src_bytes, old_src_path)


def test_race_layout_only_patch_returns_409_and_preserves_old_rendered_bytes() -> None:
    """Al cambiar solo el estilo de una pantalla con foto, si el job arranca durante la subida
    del nuevo render: 409 PUBLISH_IN_PROGRESS, fila intacta y bytes anteriores conservados."""
    post_id = 706
    old_src_path = f"stories/{post_id}/1_src.jpg"
    old_rendered_path = f"stories/{post_id}/1.jpg"
    old_src_bytes = _jpeg_bytes(color=(120, 150, 200))
    old_rendered_bytes = _jpeg_bytes(color=(110, 140, 190))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Título de prueba",
            "layout": "title",
            "applied_layout": "title",
            "media_type": "image",
            "source_path": old_src_path,
            "rendered_url": f"{STORAGE_PREFIX}{old_rendered_path}?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Segunda pantalla",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/2.jpg?v=old",
            "state": "pending",
        },
    ]
    db_holder: Dict[str, _VersionedDB] = {}
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="scheduled")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=_flip_job_running(db_holder, post_id),
    )
    db_holder["db"] = db
    db.storage_files[old_src_path] = old_src_bytes
    db.storage_files[old_rendered_path] = old_rendered_bytes

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"layout": "framed"},
        )

    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"

    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert saved_frame["layout"] == "title"
    assert saved_frame["applied_layout"] == "title"
    assert saved_frame["rendered_url"] == f"{STORAGE_PREFIX}{old_rendered_path}?v=old"
    _assert_same_bytes(db.storage_files[old_rendered_path], old_rendered_bytes, old_rendered_path)
    _assert_same_bytes(db.storage_files[old_src_path], old_src_bytes, old_src_path)


# --- (c) Sin carrera: ficheros nuevos guardados y sustituidos borrados ---


def test_without_race_photo_to_photo_replaces_files_and_deletes_substituted_ones() -> None:
    """Sin carrera, sustituir foto→foto deja los ficheros nuevos en Storage (en rutas distintas)
    y borra los sustituidos, sin tocar los de otras pantallas."""
    post_id = 707
    old_src_path = f"stories/{post_id}/1_src.jpg"
    old_rendered_path = f"stories/{post_id}/1.jpg"
    frame2_src_path = f"stories/{post_id}/2_src.jpg"
    frame2_rendered_path = f"stories/{post_id}/2.jpg"
    old_src_bytes = _jpeg_bytes(color=(200, 50, 50))
    old_rendered_bytes = _jpeg_bytes(color=(190, 40, 40))
    frame2_bytes = _jpeg_bytes(color=(40, 40, 200))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Pantalla 1",
            "media_type": "image",
            "source_path": old_src_path,
            "rendered_url": f"{STORAGE_PREFIX}{old_rendered_path}?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Pantalla 2",
            "media_type": "image",
            "source_path": frame2_src_path,
            "rendered_url": f"{STORAGE_PREFIX}{frame2_rendered_path}?v=old",
            "state": "pending",
        },
    ]
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="draft")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        }
    )
    db.storage_files[old_src_path] = old_src_bytes
    db.storage_files[old_rendered_path] = old_rendered_bytes
    db.storage_files[frame2_src_path] = frame2_bytes
    db.storage_files[frame2_rendered_path] = frame2_bytes

    new_photo_bytes = _jpeg_bytes(color=(30, 200, 90))
    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={"file": ("foto2.jpg", new_photo_bytes, "image/jpeg")},
        )

    assert res.status_code == 200, res.text
    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    new_rendered_path = _path_from_url(saved_frame["rendered_url"])
    new_src_path = saved_frame["source_path"]

    assert new_rendered_path != old_rendered_path
    assert new_src_path != old_src_path
    assert new_rendered_path in db.storage_files
    assert new_src_path in db.storage_files
    assert db.storage_files[new_rendered_path] != old_rendered_bytes
    assert db.storage_files[new_src_path] != old_src_bytes

    # Los sustituidos se han borrado
    assert old_rendered_path not in db.storage_files
    assert old_src_path not in db.storage_files
    # La pantalla 2 no se toca
    assert db.storage_files[frame2_src_path] == frame2_bytes
    assert db.storage_files[frame2_rendered_path] == frame2_bytes


def test_without_race_video_to_video_replaces_files_and_deletes_substituted_ones() -> None:
    """Sin carrera, sustituir vídeo→vídeo con portada (y luego sin portada) guarda los nuevos
    en rutas nuevas y borra los ficheros sustituidos."""
    post_id = 708
    old_vid_path = f"stories/{post_id}/1.mp4"
    old_cover_path = f"stories/{post_id}/1_cover.jpg"
    old_vid_bytes = _mp4_bytes(b"VID_V1")
    old_cover_bytes = _jpeg_bytes(color=(10, 10, 180))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Vídeo 1",
            "media_type": "video",
            "rendered_url": f"{STORAGE_PREFIX}{old_vid_path}?v=1",
            "cover_url": f"{STORAGE_PREFIX}{old_cover_path}?v=1",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Pantalla 2",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/2.jpg?v=1",
            "state": "pending",
        },
    ]
    db = _VersionedDB(
        {
            "posts": [
                _seq_row(
                    post_id,
                    frames,
                    status="draft",
                    media_thumbnail_url=f"{STORAGE_PREFIX}{old_cover_path}?v=1",
                )
            ],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        }
    )
    db.storage_files[old_vid_path] = old_vid_bytes
    db.storage_files[old_cover_path] = old_cover_bytes

    vid_v2 = _mp4_bytes(b"VID_V2")
    cover_v2 = _jpeg_bytes(color=(220, 200, 10))
    with patch("routes.story_routes.admin_supabase", db):
        r1 = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={
                "file": ("v2.mp4", vid_v2, "video/mp4"),
                "cover": ("c2.jpg", cover_v2, "image/jpeg"),
            },
        )
    assert r1.status_code == 200, r1.text

    frame_after_v2 = db.store["posts"][0]["content_structure"]["frames"][0]
    v2_path = _path_from_url(frame_after_v2["rendered_url"])
    c2_path = _path_from_url(frame_after_v2["cover_url"])

    assert v2_path != old_vid_path
    assert c2_path != old_cover_path
    assert db.storage_files[v2_path] == vid_v2
    assert c2_path in db.storage_files
    assert old_vid_path not in db.storage_files
    assert old_cover_path not in db.storage_files

    # Ahora sustituir por otro vídeo sin portada: borra v2 y su portada
    vid_v3 = _mp4_bytes(b"VID_V3_NO_COVER")
    with patch("routes.story_routes.admin_supabase", db):
        r2 = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={"file": ("v3.mp4", vid_v3, "video/mp4")},
        )
    assert r2.status_code == 200, r2.text

    frame_after_v3 = db.store["posts"][0]["content_structure"]["frames"][0]
    v3_path = _path_from_url(frame_after_v3["rendered_url"])
    assert v3_path != v2_path
    assert db.storage_files[v3_path] == vid_v3
    assert frame_after_v3["cover_url"] is None
    assert v2_path not in db.storage_files
    assert c2_path not in db.storage_files


def test_without_race_text_and_layout_patch_replaces_rendered_and_deletes_old_render() -> None:
    """Sin carrera, cambiar texto o estilo guarda el render en ruta nueva, borra el render
    anterior y conserva el original (source_path)."""
    post_id = 709
    src_path = f"stories/{post_id}/1_src.jpg"
    old_rendered_path = f"stories/{post_id}/1.jpg"
    src_bytes = _jpeg_bytes(color=(150, 180, 210))
    old_rendered_bytes = _jpeg_bytes(color=(140, 170, 200))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Texto inicial",
            "layout": "title",
            "applied_layout": "title",
            "media_type": "image",
            "source_path": src_path,
            "rendered_url": f"{STORAGE_PREFIX}{old_rendered_path}?v=1",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Pantalla 2",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/2.jpg?v=1",
            "state": "pending",
        },
    ]
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="draft")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        }
    )
    db.storage_files[src_path] = src_bytes
    db.storage_files[old_rendered_path] = old_rendered_bytes

    with patch("routes.story_routes.admin_supabase", db):
        r_txt = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"text": "Texto cambiado"},
        )
    assert r_txt.status_code == 200, r_txt.text
    f_after_txt = db.store["posts"][0]["content_structure"]["frames"][0]
    txt_rendered_path = _path_from_url(f_after_txt["rendered_url"])
    assert txt_rendered_path != old_rendered_path
    assert txt_rendered_path in db.storage_files
    assert old_rendered_path not in db.storage_files
    assert db.storage_files[src_path] == src_bytes

    with patch("routes.story_routes.admin_supabase", db):
        r_lay = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"layout": "framed"},
        )
    assert r_lay.status_code == 200, r_lay.text
    f_after_lay = db.store["posts"][0]["content_structure"]["frames"][0]
    lay_rendered_path = _path_from_url(f_after_lay["rendered_url"])
    assert lay_rendered_path != txt_rendered_path
    assert lay_rendered_path in db.storage_files
    assert txt_rendered_path not in db.storage_files
    assert db.storage_files[src_path] == src_bytes


# --- (d) Eliminar la secuencia no deja ningún fichero suyo en Storage ---


def test_delete_sequence_leaves_zero_storage_files_after_versioned_edits() -> None:
    """Tras subir foto, repintar texto/estilo y subir vídeo con portada, eliminar la secuencia
    borra todos sus ficheros en Storage y deja intactos los de otras secuencias."""
    post_id = 710
    unrelated_path = "stories/999/1.jpg"
    unrelated_bytes = _jpeg_bytes(color=(90, 90, 90))

    frames = [
        {"index": 1, "role": "hook", "text": "Pantalla 1", "state": "pending"},
        {"index": 2, "role": "body", "text": "Pantalla 2", "state": "pending"},
    ]
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="draft")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        }
    )
    db.storage_files[unrelated_path] = unrelated_bytes

    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.posts_routes.admin_supabase", db),
    ):
        client = _client(db)
        assert (
            client.post(
                f"/api/stories/{post_id}/frames/1/media",
                files={"file": ("p1.jpg", _jpeg_bytes(color=(200, 100, 50)), "image/jpeg")},
            ).status_code
            == 200
        )
        assert (
            client.patch(
                f"/api/stories/{post_id}/frames/1",
                json={"text": "Nuevo texto", "layout": "labels"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/stories/{post_id}/frames/2/media",
                files={
                    "file": ("p2.mp4", _mp4_bytes(b"FRAME2_VID"), "video/mp4"),
                    "cover": ("p2_c.jpg", _jpeg_bytes(color=(50, 100, 200)), "image/jpeg"),
                },
            ).status_code
            == 200
        )
        # Antes de borrar hay ficheros de esta secuencia en Storage
        assert len(db.storage_files) > 1

        res_del = client.delete(f"/api/posts/{post_id}")

    assert res_del.status_code == 204
    assert db.store["posts"] == []
    assert set(db.storage_files.keys()) == {unrelated_path}
    assert db.storage_files[unrelated_path] == unrelated_bytes


# --- (e) Compatibilidad con secuencias guardadas con las rutas fijas de hoy ---


def test_legacy_fixed_paths_sequence_can_be_edited_and_deleted() -> None:
    """Una secuencia guardada con las rutas fijas actuales (stories/{id}/{i}.jpg, _src.jpg,
    .mp4, _cover.jpg) se puede editar y eliminar sin dejar residuos en Storage."""
    post_id = 711
    legacy_f1_render = f"stories/{post_id}/1.jpg"
    legacy_f1_src = f"stories/{post_id}/1_src.jpg"
    legacy_f2_vid = f"stories/{post_id}/2.mp4"
    legacy_f2_cover = f"stories/{post_id}/2_cover.jpg"

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Legado foto",
            "media_type": "image",
            "source_path": legacy_f1_src,
            "rendered_url": f"{STORAGE_PREFIX}{legacy_f1_render}?v=legacy",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Legado vídeo",
            "media_type": "video",
            "rendered_url": f"{STORAGE_PREFIX}{legacy_f2_vid}?v=legacy",
            "cover_url": f"{STORAGE_PREFIX}{legacy_f2_cover}?v=legacy",
            "state": "pending",
        },
    ]
    db = _VersionedDB(
        {
            "posts": [_seq_row(post_id, frames, status="draft")],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        }
    )
    db.storage_files[legacy_f1_render] = _jpeg_bytes(color=(100, 100, 100))
    db.storage_files[legacy_f1_src] = _jpeg_bytes(color=(120, 120, 120))
    db.storage_files[legacy_f2_vid] = _mp4_bytes(b"LEGACY_VID")
    db.storage_files[legacy_f2_cover] = _jpeg_bytes(color=(130, 130, 130))

    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.posts_routes.admin_supabase", db),
    ):
        client = _client(db)
        # Editar texto de pantalla 1 (foto legada)
        r_edit = client.patch(
            f"/api/stories/{post_id}/frames/1",
            json={"text": "Texto actualizado sobre foto legada"},
        )
        assert r_edit.status_code == 200, r_edit.text
        assert legacy_f1_render not in db.storage_files
        assert legacy_f1_src in db.storage_files

        # Eliminar secuencia: no debe quedar ningún fichero (ni nuevos ni legados)
        r_del = client.delete(f"/api/posts/{post_id}")
        assert r_del.status_code == 204

    assert db.storage_files == {}


def test_legacy_fixed_paths_sequence_can_be_published_and_deleted_directly() -> None:
    """Una secuencia con rutas fijas actuales se publica en orden con deliver() y,
    otra en borrador sin editar, se elimina borrando todos sus ficheros fijos."""
    post_id = 712
    legacy_f1_url = f"{STORAGE_PREFIX}stories/{post_id}/1.jpg?v=legacy"
    legacy_f2_url = f"{STORAGE_PREFIX}stories/{post_id}/2.mp4?v=legacy"
    frames_pub = [
        {
            "index": 1,
            "role": "hook",
            "text": "Legado 1",
            "media_type": "image",
            "source_path": f"stories/{post_id}/1_src.jpg",
            "rendered_url": legacy_f1_url,
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Legado 2",
            "media_type": "video",
            "rendered_url": legacy_f2_url,
            "cover_url": f"{STORAGE_PREFIX}stories/{post_id}/2_cover.jpg?v=legacy",
            "state": "pending",
        },
    ]
    post_pub = _seq_row(post_id, frames_pub, status="scheduled")

    draft_id = 713
    frames_del = [
        {
            "index": 1,
            "role": "hook",
            "text": "Borrador legado 1",
            "media_type": "image",
            "source_path": f"stories/{draft_id}/1_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{draft_id}/1.jpg?v=legacy",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Borrador legado 2",
            "media_type": "video",
            "rendered_url": f"{STORAGE_PREFIX}stories/{draft_id}/2.mp4?v=legacy",
            "cover_url": f"{STORAGE_PREFIX}stories/{draft_id}/2_cover.jpg?v=legacy",
            "state": "pending",
        },
    ]
    post_del = _seq_row(draft_id, frames_del, status="draft")

    db = _VersionedDB(
        {
            "posts": [post_pub, post_del],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        }
    )
    db.storage_files[f"stories/{draft_id}/1.jpg"] = _jpeg_bytes()
    db.storage_files[f"stories/{draft_id}/1_src.jpg"] = _jpeg_bytes()
    db.storage_files[f"stories/{draft_id}/2.mp4"] = _mp4_bytes()
    db.storage_files[f"stories/{draft_id}/2_cover.jpg"] = _jpeg_bytes()

    published_urls: List[str] = []
    publisher = MagicMock()
    publisher.publish_post.side_effect = lambda **kw: (
        published_urls.append(kw["media_url"])
        or {
            "id": f"ig-leg-{len(published_urls)}",
            "permalink": f"https://ig.test/{len(published_urls)}",
        }
    )

    deliver(db, publisher, post_pub)

    assert published_urls == [legacy_f1_url, legacy_f2_url]
    saved_pub = next(p for p in db.store["posts"] if p["id"] == post_id)
    assert saved_pub["status"] == "sequence_done"
    assert [f["state"] for f in saved_pub["content_structure"]["frames"]] == [
        "published",
        "published",
    ]

    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.posts_routes.admin_supabase", db),
    ):
        res_del = _client(db).delete(f"/api/posts/{draft_id}")

    assert res_del.status_code == 204
    assert db.storage_files == {}
