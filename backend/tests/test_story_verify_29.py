"""Tests adversariales del bloque 29.2 (hallazgos de /opsx-verify, quinta pasada).

- (a) Si `cancel_scheduled_post` falla al escribir en la BD (tanto en la primera como tras la
  primera de las dos escrituras), devuelve `False`, el job sigue en el planificador y la
  publicación sigue programada.
- (b) Si la publicación empieza entre la última comprobación y la escritura de la pantalla
  (foto, vídeo, texto o estilo), lo publicado no se pisa, se responde 409 y no quedan
  ficheros nuevos sueltos.
"""

from __future__ import annotations

import copy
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
from services.scheduler.post_scheduler import PostScheduler
from tests.fake_supabase import FakeSupabase, _Query

OWNER = User(id="user-owner-292", email="owner292@example.com")
ACCOUNT_ID = 12
STORAGE_PREFIX = "https://storage.test/posts/"
INITIAL_UPDATED_AT = "2026-12-30T10:00:00+00:00"
RACED_UPDATED_AT = "2026-12-30T10:05:00+00:00"


# ---------------------------------------------------------------------------
# Helpers comunes
# ---------------------------------------------------------------------------


class _FakeAPScheduler:
    """Planificador en memoria que refleja si el job sigue programado."""

    def __init__(self, initial_jobs: List[str]):
        self.jobs: Dict[str, Dict[str, Any]] = {jid: {"id": jid} for jid in initial_jobs}
        self.removed: List[str] = []

    def get_job(self, job_id: str) -> Dict[str, Any] | None:
        return self.jobs.get(job_id)

    def remove_job(self, job_id: str) -> None:
        if job_id not in self.jobs:
            raise KeyError(job_id)
        self.removed.append(job_id)
        del self.jobs[job_id]


class _FailingWriteQuery(_Query):
    def __init__(
        self,
        store: Dict[str, List[Dict[str, Any]]],
        table: str,
        db: "_FailingWriteDB",
    ):
        super().__init__(store, table)
        self._db = db

    def execute(self):
        if self.op in ("update", "delete", "upsert"):
            self._db.write_count += 1
            if self._db.fail_on_write == self._db.write_count:
                raise RuntimeError(
                    f"Simulated DB failure on write #{self._db.write_count} ({self.table})"
                )
        res = super().execute()
        if self.op == "select" and res.data is not None:
            res.data = copy.deepcopy(res.data)
        return res


class _FailingWriteDB(FakeSupabase):
    """FakeSupabase que falla en la escritura N-ésima (1 o 2) para probar fallos parciales."""

    def __init__(
        self,
        tables: Dict[str, List[Dict[str, Any]]],
        *,
        fail_on_write: int | None = None,
    ):
        super().__init__(tables)
        self.fail_on_write = fail_on_write
        self.write_count = 0

    def table(self, name: str) -> _FailingWriteQuery:
        return _FailingWriteQuery(self.store, name, self)


def _make_scheduler(db: FakeSupabase, apscheduler: _FakeAPScheduler) -> PostScheduler:
    scheduler = object.__new__(PostScheduler)
    scheduler.supabase = db
    scheduler.scheduler = apscheduler
    scheduler.publisher = MagicMock()
    return scheduler


# ---------------------------------------------------------------------------
# 29.2 (a): cancel_scheduled_post ante fallo de BD
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fail_on_write", [1, 2])
def test_cancel_scheduled_post_db_failure_keeps_job_and_scheduled_status(
    fail_on_write: int,
) -> None:
    """Si falla la primera o la segunda escritura en BD, cancel_scheduled_post devuelve False,
    el job sigue en APScheduler y la publicación sigue programada."""
    post_id = 900 + fail_on_write
    original_scheduled_at = "2026-12-31T18:00:00+00:00"
    job_id = f"post_{post_id}"

    db = _FailingWriteDB(
        {
            "posts": [
                {
                    "id": post_id,
                    "user_id": OWNER.id,
                    "instagram_account_id": ACCOUNT_ID,
                    "status": "scheduled",
                    "scheduled_at": original_scheduled_at,
                }
            ],
            "scheduled_jobs": [
                {
                    "id": 50 + fail_on_write,
                    "post_id": post_id,
                    "job_id": job_id,
                    "status": "pending",
                }
            ],
        },
        fail_on_write=fail_on_write,
    )
    apscheduler = _FakeAPScheduler([job_id])
    scheduler = _make_scheduler(db, apscheduler)

    ok = scheduler.cancel_scheduled_post(post_id)

    assert ok is False, f"Debía devolver False al fallar la escritura #{fail_on_write}"
    assert apscheduler.get_job(job_id) is not None, (
        "El job no debe quitarse del planificador si falla la escritura en BD"
    )
    assert db.store["posts"][0]["status"] == "scheduled", (
        "La publicación debe seguir en estado 'scheduled' si la cancelación falla"
    )
    assert db.store["posts"][0]["scheduled_at"] == original_scheduled_at


def test_cancel_scheduled_post_succeeds_when_db_writes_succeed() -> None:
    """Control positivo: sin fallos de BD, cancel_scheduled_post devuelve True,
    quita el job y pasa la publicación a draft."""
    post_id = 909
    job_id = f"post_{post_id}"

    db = _FailingWriteDB(
        {
            "posts": [
                {
                    "id": post_id,
                    "user_id": OWNER.id,
                    "instagram_account_id": ACCOUNT_ID,
                    "status": "scheduled",
                    "scheduled_at": "2026-12-31T18:00:00+00:00",
                }
            ],
            "scheduled_jobs": [
                {
                    "id": 59,
                    "post_id": post_id,
                    "job_id": job_id,
                    "status": "pending",
                }
            ],
        },
        fail_on_write=None,
    )
    apscheduler = _FakeAPScheduler([job_id])
    scheduler = _make_scheduler(db, apscheduler)

    ok = scheduler.cancel_scheduled_post(post_id)

    assert ok is True
    assert apscheduler.get_job(job_id) is None
    assert db.store["posts"][0]["status"] == "draft"


# ---------------------------------------------------------------------------
# 29.2 (b): carrera entre la última comprobación y el UPDATE de `posts`
# ---------------------------------------------------------------------------


class _Verify29Query(_Query):
    def __init__(
        self,
        store: Dict[str, List[Dict[str, Any]]],
        table: str,
        db: "_Verify29DB",
    ):
        super().__init__(store, table)
        self._db = db

    def lt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self

    def execute(self):
        if self.table == "posts" and self.op == "update" and self._db._on_before_posts_update:
            self._db._on_before_posts_update()
        res = super().execute()
        if self.op == "select" and res.data is not None:
            res.data = copy.deepcopy(res.data)
        return res


class _Verify29DB(FakeSupabase):
    def __init__(
        self,
        tables: Dict[str, List[Dict[str, Any]]],
        *,
        on_before_posts_update: Callable[[], None] | None = None,
    ):
        super().__init__(tables)
        self.storage_files: Dict[str, bytes] = {}
        self.removed_paths: List[str] = []
        self._on_before_posts_update = on_before_posts_update

    def table(self, name: str) -> _Verify29Query:
        return _Verify29Query(self.store, name, self)

    @property
    def storage(self):
        db = self

        class _Bucket:
            def upload(self, path: str, data: bytes, file_options: dict | None = None):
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


def _client(db: _Verify29DB, user: User = OWNER) -> TestClient:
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
        "content": "Secuencia de prueba 29.2",
        "media_url": frames[0].get("rendered_url"),
        "media_thumbnail_url": media_thumbnail_url,
        "thumbnail_url_base": None,
        "post_type": "STORIES",
        "content_format": "story",
        "status": status,
        "scheduled_at": now_iso if status == "scheduled" else None,
        "publication_date": None,
        "created_at": now_iso,
        "updated_at": INITIAL_UPDATED_AT,
        "instagram_post_id": None,
        "content_structure": {
            "topic": "Desayuno en Satok",
            "delivery": "instagram",
            "frames": frames,
        },
    }


def _start_publish_before_update(
    db_holder: Dict[str, _Verify29DB], post_id: int, *, finish_frame: bool
) -> Callable[[], None]:
    """Simula que la publicación empieza (o publica la pantalla 1) justo entre la última
    comprobación de la ruta y el UPDATE de `posts`."""
    fired = {"done": False}

    def _cb() -> None:
        if fired["done"]:
            return
        fired["done"] = True
        db = db_holder["db"]
        now_iso = datetime.now(timezone.utc).isoformat()
        post = next(p for p in db.store["posts"] if p["id"] == post_id)
        new_cs = copy.deepcopy(post["content_structure"])
        frame1 = new_cs["frames"][0]
        if finish_frame:
            frame1["state"] = "published"
            frame1["instagram_post_id"] = "ig-raced-1"
            frame1["published_at"] = now_iso
        else:
            frame1["state"] = "publishing"
        post["content_structure"] = new_cs
        post["updated_at"] = RACED_UPDATED_AT
        db.store["scheduled_jobs"] = [{"id": 1, "post_id": post_id, "status": "running"}]

    return _cb


def _assert_storage_unchanged(db: _Verify29DB, original_files: Dict[str, bytes]) -> None:
    assert set(db.storage_files.keys()) == set(original_files.keys()), (
        f"Quedaron ficheros nuevos sueltos o faltan originales: "
        f"extra={set(db.storage_files.keys()) - set(original_files.keys())}, "
        f"faltan={set(original_files.keys()) - set(db.storage_files.keys())}"
    )
    for path, expected_bytes in original_files.items():
        assert db.storage_files[path] == expected_bytes, f"Los bytes de {path} cambiaron"


def _seed_photo_sequence(
    post_id: int, *, finish_frame: bool
) -> tuple[_Verify29DB, Dict[str, bytes], str, str]:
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
    db_holder: Dict[str, _Verify29DB] = {}
    db = _Verify29DB(
        {
            "posts": [_seq_row(post_id, frames, status="scheduled")],
            "scheduled_jobs": [{"id": 1, "post_id": post_id, "status": "pending"}],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_before_posts_update=_start_publish_before_update(
            db_holder, post_id, finish_frame=finish_frame
        ),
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
    post_id: int, *, finish_frame: bool
) -> tuple[_Verify29DB, Dict[str, bytes], str, str]:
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
    db_holder: Dict[str, _Verify29DB] = {}
    db = _Verify29DB(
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
        on_before_posts_update=_start_publish_before_update(
            db_holder, post_id, finish_frame=finish_frame
        ),
    )
    db_holder["db"] = db
    original_files = {
        old_video_path: old_video_bytes,
        old_cover_path: old_cover_bytes,
    }
    db.storage_files.update(original_files)
    return db, original_files, old_video_path, old_cover_path


@pytest.mark.parametrize("finish_frame", [False, True], ids=["publishing", "published"])
def test_toctou_photo_upload_returns_409_preserves_state_and_cleans_new_files(
    finish_frame: bool,
) -> None:
    """29.2(b) foto (upload): publicación que empieza justo antes del UPDATE → 409,
    estado publicado/en curso intacto y sin ficheros nuevos sueltos."""
    post_id = 911 if finish_frame else 910
    db, original_files, old_src, old_ren = _seed_photo_sequence(post_id, finish_frame=finish_frame)

    new_photo = _jpeg_bytes(color=(30, 210, 80))
    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            f"/api/stories/{post_id}/frames/1/media",
            files={"file": ("nueva.jpg", new_photo, "image/jpeg")},
        )

    assert res.status_code == 409
    frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert frame["state"] == ("published" if finish_frame else "publishing")
    if finish_frame:
        assert frame["instagram_post_id"] == "ig-raced-1"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_ren}?v=old"
    assert frame["source_path"] == old_src
    assert db.store["posts"][0]["media_url"] == f"{STORAGE_PREFIX}{old_ren}?v=old"
    _assert_storage_unchanged(db, original_files)


@pytest.mark.parametrize("finish_frame", [False, True], ids=["publishing", "published"])
def test_toctou_video_upload_returns_409_preserves_state_and_cleans_new_files(
    finish_frame: bool,
) -> None:
    """29.2(b) vídeo: publicación que empieza justo antes del UPDATE → 409,
    estado publicado/en curso intacto y sin ficheros nuevos sueltos."""
    post_id = 913 if finish_frame else 912
    db, original_files, old_vid, old_cover = _seed_video_sequence(
        post_id, finish_frame=finish_frame
    )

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
    frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert frame["state"] == ("published" if finish_frame else "publishing")
    if finish_frame:
        assert frame["instagram_post_id"] == "ig-raced-1"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_vid}?v=old"
    assert frame["cover_url"] == f"{STORAGE_PREFIX}{old_cover}?v=old"
    assert db.store["posts"][0]["media_url"] == f"{STORAGE_PREFIX}{old_vid}?v=old"
    _assert_storage_unchanged(db, original_files)


@pytest.mark.parametrize("finish_frame", [False, True], ids=["publishing", "published"])
def test_toctou_text_patch_on_photo_returns_409_preserves_state_and_cleans_new_files(
    finish_frame: bool,
) -> None:
    """29.2(b) texto sobre foto: publicación que empieza justo antes del UPDATE → 409,
    texto y estado intactos y sin ficheros nuevos sueltos."""
    post_id = 915 if finish_frame else 914
    db, original_files, old_src, old_ren = _seed_photo_sequence(post_id, finish_frame=finish_frame)

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"text": "Texto tardío que no debe pisar lo publicado"},
        )

    assert res.status_code == 409
    frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert frame["state"] == ("published" if finish_frame else "publishing")
    if finish_frame:
        assert frame["instagram_post_id"] == "ig-raced-1"
    assert frame["text"] == "Texto original de la pantalla 1"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_ren}?v=old"
    assert frame["source_path"] == old_src
    _assert_storage_unchanged(db, original_files)


@pytest.mark.parametrize("finish_frame", [False, True], ids=["publishing", "published"])
def test_toctou_text_only_patch_on_video_returns_409_and_preserves_state(
    finish_frame: bool,
) -> None:
    """29.2(b) solo texto (rama sin repintado, p. ej. texto guía de vídeo):
    publicación que empieza justo antes del UPDATE → 409 y estado intacto."""
    post_id = 917 if finish_frame else 916
    db, original_files, old_vid, old_cover = _seed_video_sequence(
        post_id, finish_frame=finish_frame
    )

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"text": "Guía tardía que no debe pisar lo publicado"},
        )

    assert res.status_code == 409
    frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert frame["state"] == ("published" if finish_frame else "publishing")
    if finish_frame:
        assert frame["instagram_post_id"] == "ig-raced-1"
    assert frame["text"] == "Guía original del vídeo"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_vid}?v=old"
    assert frame["cover_url"] == f"{STORAGE_PREFIX}{old_cover}?v=old"
    _assert_storage_unchanged(db, original_files)


@pytest.mark.parametrize("finish_frame", [False, True], ids=["publishing", "published"])
def test_toctou_layout_patch_returns_409_preserves_state_and_cleans_new_files(
    finish_frame: bool,
) -> None:
    """29.2(b) estilo: publicación que empieza justo antes del UPDATE → 409,
    estilo y estado intactos y sin ficheros nuevos sueltos."""
    post_id = 919 if finish_frame else 918
    db, original_files, old_src, old_ren = _seed_photo_sequence(post_id, finish_frame=finish_frame)

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).patch(
            f"/api/stories/{post_id}/frames/1",
            json={"layout": "framed"},
        )

    assert res.status_code == 409
    frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert frame["state"] == ("published" if finish_frame else "publishing")
    if finish_frame:
        assert frame["instagram_post_id"] == "ig-raced-1"
    assert frame["layout"] == "auto"
    assert frame["rendered_url"] == f"{STORAGE_PREFIX}{old_ren}?v=old"
    assert frame["source_path"] == old_src
    _assert_storage_unchanged(db, original_files)
