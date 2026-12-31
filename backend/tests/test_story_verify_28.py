"""Tests adversariales del bloque 28.1 (W1 y W2 de /opsx-verify, 2026-12-30).

- (a) W1: publicación que empieza y termina mientras se guarda un cambio en una pantalla
  (foto, vídeo, texto o estilo) → 409, pantalla publicada intacta y sin ficheros nuevos sueltos.
- (b) W1: publicación que falla a mitad y queda en `retrying` con esa pantalla ya publicada →
  mismo invariante.
- (c) W2: `cancel_scheduled_post` devuelve `False` → `DELETE /api/stories/{id}/schedule`
  responde error, no pasa la secuencia a `draft` y deja el job intacto.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase, _Query

OWNER = User(id="user-owner-281", email="owner281@example.com")
ACCOUNT_ID = 12
STORAGE_PREFIX = "https://storage.test/posts/"


class _Verify28Query(_Query):
    def lt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self


class _Verify28DB(FakeSupabase):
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

    def table(self, name: str) -> _Verify28Query:
        return _Verify28Query(self.store, name)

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


def _jpeg_bytes(
    color: tuple[int, int, int] = (210, 180, 150), size: tuple[int, int] = (600, 900)
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def _mp4_bytes(tag: bytes = b"OLD_VIDEO") -> bytes:
    return b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + tag + b"\x00" * 64


def _client(db: _Verify28DB, user: User = OWNER) -> TestClient:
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
        "content": "Secuencia de prueba 28.1",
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
            "topic": "Desayuno en Satok",
            "delivery": "instagram",
            "frames": frames,
        },
    }


def _complete_publication_during_upload(
    db_holder: Dict[str, _Verify28DB], post_id: int
) -> Callable[[str], None]:
    """Simula que la publicación empieza y TERMINA mientras el usuario guarda el cambio."""
    fired = {"done": False}

    def _cb(_path: str) -> None:
        if fired["done"]:
            return
        fired["done"] = True
        db = db_holder["db"]
        now_iso = datetime.now(timezone.utc).isoformat()
        post = next(p for p in db.store["posts"] if p["id"] == post_id)
        post["status"] = "sequence_done"
        post["publication_date"] = now_iso
        for f in post["content_structure"]["frames"]:
            f["state"] = "published"
            f["instagram_post_id"] = f"ig-published-{f['index']}"
            f["published_at"] = now_iso
        # El job ya terminó: no está en `running`, sino en `completed`
        db.store["scheduled_jobs"] = [{"id": 1, "post_id": post_id, "status": "completed"}]

    return _cb


def _partial_fail_retrying_during_upload(
    db_holder: Dict[str, _Verify28DB], post_id: int
) -> Callable[[str], None]:
    """Simula que la pantalla 1 se publica, la 2 falla y el job queda en `retrying`."""
    fired = {"done": False}

    def _cb(_path: str) -> None:
        if fired["done"]:
            return
        fired["done"] = True
        db = db_holder["db"]
        now_iso = datetime.now(timezone.utc).isoformat()
        post = next(p for p in db.store["posts"] if p["id"] == post_id)
        frame1 = post["content_structure"]["frames"][0]
        frame1["state"] = "published"
        frame1["instagram_post_id"] = "ig-published-1"
        frame1["published_at"] = now_iso
        # El job está en `retrying` (no en `running`)
        db.store["scheduled_jobs"] = [{"id": 1, "post_id": post_id, "status": "retrying"}]

    return _cb


def _seed_photo_sequence(
    post_id: int,
    race_factory: Callable[[Dict[str, _Verify28DB], int], Callable[[str], None]],
) -> tuple[_Verify28DB, Dict[str, bytes], str, str]:
    old_src_path = f"stories/{post_id}/v1/1_src.jpg"
    old_rendered_path = f"stories/{post_id}/v1/1.jpg"
    frame2_src = f"stories/{post_id}/v1/2_src.jpg"
    frame2_ren = f"stories/{post_id}/v1/2.jpg"
    old_src_bytes = _jpeg_bytes(color=(220, 40, 40))
    old_rendered_bytes = _jpeg_bytes(color=(200, 30, 30))
    f2_bytes = _jpeg_bytes(color=(100, 100, 200))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Texto original de la pantalla 1",
            "layout": "auto",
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
            "layout": "auto",
            "applied_layout": "title",
            "media_type": "image",
            "source_path": frame2_src,
            "rendered_url": f"{STORAGE_PREFIX}{frame2_ren}?v=old",
            "state": "pending",
        },
    ]
    db_holder: Dict[str, _Verify28DB] = {}
    db = _Verify28DB(
        {
            "posts": [_seq_row(post_id, frames, status="scheduled")],
            "scheduled_jobs": [{"id": 1, "post_id": post_id, "status": "pending"}],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=race_factory(db_holder, post_id),
    )
    db_holder["db"] = db
    original_files = {
        old_src_path: old_src_bytes,
        old_rendered_path: old_rendered_bytes,
        frame2_src: f2_bytes,
        frame2_ren: f2_bytes,
    }
    db.storage_files.update(original_files)
    return db, original_files, old_src_path, old_rendered_path


def _seed_video_sequence(
    post_id: int,
    race_factory: Callable[[Dict[str, _Verify28DB], int], Callable[[str], None]],
) -> tuple[_Verify28DB, Dict[str, bytes], str, str]:
    old_video_path = f"stories/{post_id}/v1/1.mp4"
    old_cover_path = f"stories/{post_id}/v1/1_cover.jpg"
    old_video_bytes = _mp4_bytes(b"ORIGINAL_VIDEO_BYTES")
    old_cover_bytes = _jpeg_bytes(color=(180, 90, 40))

    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Guía original del vídeo",
            "media_type": "video",
            "source_path": None,
            "rendered_url": f"{STORAGE_PREFIX}{old_video_path}?v=old",
            "cover_url": f"{STORAGE_PREFIX}{old_cover_path}?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Segunda pantalla",
            "media_type": "image",
            "source_path": f"stories/{post_id}/v1/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v1/2.jpg?v=old",
            "state": "pending",
        },
    ]
    db_holder: Dict[str, _Verify28DB] = {}
    db = _Verify28DB(
        {
            "posts": [
                _seq_row(
                    post_id,
                    frames,
                    status="scheduled",
                    media_thumbnail_url=f"{STORAGE_PREFIX}{old_cover_path}?v=old",
                )
            ],
            "scheduled_jobs": [{"id": 1, "post_id": post_id, "status": "pending"}],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=race_factory(db_holder, post_id),
    )
    db_holder["db"] = db
    original_files = {
        old_video_path: old_video_bytes,
        old_cover_path: old_cover_bytes,
    }
    db.storage_files.update(original_files)
    return db, original_files, old_video_path, old_cover_path


def _assert_storage_unchanged(db: _Verify28DB, original_files: Dict[str, bytes]) -> None:
    assert set(db.storage_files.keys()) == set(original_files.keys()), (
        f"Quedaron ficheros nuevos sueltos o faltan originales: "
        f"extra={set(db.storage_files.keys()) - set(original_files.keys())}, "
        f"faltan={set(original_files.keys()) - set(db.storage_files.keys())}"
    )
    for path, expected_bytes in original_files.items():
        assert db.storage_files[path] == expected_bytes, f"Los bytes de {path} cambiaron"


# --- 28.1 (a) W1: publicación empieza y TERMINA mientras se guarda un cambio ---


@pytest.mark.parametrize(
    "race_name,race_factory,expected_post_status",
    [
        ("completed", _complete_publication_during_upload, "sequence_done"),
        ("retrying", _partial_fail_retrying_during_upload, "scheduled"),
    ],
)
def test_w1_photo_upload_rejected_when_frame_published_during_save(
    race_name: str,
    race_factory: Callable[[Dict[str, _Verify28DB], int], Callable[[str], None]],
    expected_post_status: str,
) -> None:
    """28.1(a)/(b): subir foto mientras la pantalla se publica (terminada o en retrying)
    responde 409, conserva rendered_url y ficheros originales, y no deja ficheros sueltos."""
    post_id = 810 if race_name == "completed" else 811
    db, original_files, old_src, old_ren = _seed_photo_sequence(post_id, race_factory)

    new_photo = _jpeg_bytes(color=(30, 210, 80))
    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={"file": ("nueva.jpg", new_photo, "image/jpeg")},
        )

    assert res.status_code == 409
    post = db.store["posts"][0]
    frame = post["content_structure"]["frames"][0]
    assert post["status"] == expected_post_status
    assert frame["state"] == "published"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_ren}?v=old"
    assert frame["source_path"] == old_src
    assert post["media_url"] == f"{STORAGE_PREFIX}{old_ren}?v=old"
    _assert_storage_unchanged(db, original_files)


@pytest.mark.parametrize(
    "race_name,race_factory,expected_post_status",
    [
        ("completed", _complete_publication_during_upload, "sequence_done"),
        ("retrying", _partial_fail_retrying_during_upload, "scheduled"),
    ],
)
def test_w1_video_upload_rejected_when_frame_published_during_save(
    race_name: str,
    race_factory: Callable[[Dict[str, _Verify28DB], int], Callable[[str], None]],
    expected_post_status: str,
) -> None:
    """28.1(a)/(b): subir vídeo mientras la pantalla se publica (terminada o en retrying)
    responde 409, conserva rendered_url/cover_url y ficheros, y no deja ficheros sueltos."""
    post_id = 812 if race_name == "completed" else 813
    db, original_files, old_vid, old_cover = _seed_video_sequence(post_id, race_factory)

    new_video = _mp4_bytes(b"NEW_VIDEO_BYTES")
    new_cover = _jpeg_bytes(color=(20, 180, 220))
    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={
                "file": ("nuevo.mp4", new_video, "video/mp4"),
                "cover": ("cover.jpg", new_cover, "image/jpeg"),
            },
        )

    assert res.status_code == 409
    post = db.store["posts"][0]
    frame = post["content_structure"]["frames"][0]
    assert post["status"] == expected_post_status
    assert frame["state"] == "published"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_vid}?v=old"
    assert frame["cover_url"] == f"{STORAGE_PREFIX}{old_cover}?v=old"
    assert post["media_url"] == f"{STORAGE_PREFIX}{old_vid}?v=old"
    _assert_storage_unchanged(db, original_files)


@pytest.mark.parametrize(
    "race_name,race_factory,expected_post_status",
    [
        ("completed", _complete_publication_during_upload, "sequence_done"),
        ("retrying", _partial_fail_retrying_during_upload, "scheduled"),
    ],
)
def test_w1_text_patch_rejected_when_frame_published_during_save(
    race_name: str,
    race_factory: Callable[[Dict[str, _Verify28DB], int], Callable[[str], None]],
    expected_post_status: str,
) -> None:
    """28.1(a)/(b): cambiar el texto de una pantalla con foto mientras se publica
    (terminada o en retrying) responde 409, conserva texto y rendered_url, y sin huérfanos."""
    post_id = 814 if race_name == "completed" else 815
    db, original_files, old_src, old_ren = _seed_photo_sequence(post_id, race_factory)

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"text": "Texto nuevo que no debe pisar lo publicado"},
        )

    assert res.status_code == 409
    post = db.store["posts"][0]
    frame = post["content_structure"]["frames"][0]
    assert post["status"] == expected_post_status
    assert frame["state"] == "published"
    assert frame["text"] == "Texto original de la pantalla 1"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_ren}?v=old"
    assert frame["source_path"] == old_src
    _assert_storage_unchanged(db, original_files)


@pytest.mark.parametrize(
    "race_name,race_factory,expected_post_status",
    [
        ("completed", _complete_publication_during_upload, "sequence_done"),
        ("retrying", _partial_fail_retrying_during_upload, "scheduled"),
    ],
)
def test_w1_layout_patch_rejected_when_frame_published_during_save(
    race_name: str,
    race_factory: Callable[[Dict[str, _Verify28DB], int], Callable[[str], None]],
    expected_post_status: str,
) -> None:
    """28.1(a)/(b): cambiar el estilo de una pantalla mientras se publica
    (terminada o en retrying) responde 409, conserva estilo y rendered_url, y sin huérfanos."""
    post_id = 816 if race_name == "completed" else 817
    db, original_files, old_src, old_ren = _seed_photo_sequence(post_id, race_factory)

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"layout": "framed"},
        )

    assert res.status_code == 409
    post = db.store["posts"][0]
    frame = post["content_structure"]["frames"][0]
    assert post["status"] == expected_post_status
    assert frame["state"] == "published"
    assert frame["layout"] == "auto"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_ren}?v=old"
    assert frame["source_path"] == old_src
    _assert_storage_unchanged(db, original_files)


# --- 28.1 (c) W2: DELETE /api/stories/{id}/schedule cuando cancel_scheduled_post devuelve False ---


@pytest.mark.parametrize(
    "job_status",
    ["running", "pending"],
)
def test_w2_unschedule_returns_error_and_keeps_scheduled_when_cancel_returns_false(
    job_status: str,
) -> None:
    """28.1(c): si cancel_scheduled_post devuelve False (publicación en marcha o error de BD),
    DELETE /api/stories/{id}/schedule responde error, no escribe `draft` y deja el job intacto."""
    post_id = 820 if job_status == "running" else 821
    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Primera pantalla",
            "media_type": "image",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v1/1.jpg?v=1",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "cta",
            "text": "Segunda pantalla",
            "media_type": "image",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v1/2.jpg?v=1",
            "state": "pending",
        },
    ]
    post_row = _seq_row(post_id, frames, status="scheduled")
    original_scheduled_at = post_row["scheduled_at"]
    # El job inicialmente está `pending` para pasar `_require_not_publishing`; en el caso `running`
    # pasa a `running` justo durante `cancel_scheduled_post`, devolviendo False.
    db = _Verify28DB(
        {
            "posts": [post_row],
            "scheduled_jobs": [{"id": 99, "post_id": post_id, "status": "pending"}],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        }
    )

    scheduler = MagicMock()

    def _cancel_returns_false(_pid: int) -> bool:
        if job_status == "running":
            db.store["scheduled_jobs"][0]["status"] = "running"
        return False

    scheduler.cancel_scheduled_post.side_effect = _cancel_returns_false

    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.story_routes.get_scheduler", return_value=scheduler),
    ):
        res = _client(db).delete(f"/api/stories/{post_id}/schedule")

    scheduler.cancel_scheduled_post.assert_called_once_with(post_id)
    assert res.status_code >= 400 and res.status_code != 404, (
        f"Se esperaba error HTTP distinto de 404, llegó {res.status_code}: {res.text}"
    )
    assert db.store["posts"][0]["status"] == "scheduled"
    assert db.store["posts"][0]["scheduled_at"] == original_scheduled_at
    assert db.store["scheduled_jobs"][0]["status"] == job_status
