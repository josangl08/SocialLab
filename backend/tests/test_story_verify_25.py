"""Tests adversariales de backend para el bloque 25.2 (W2, W4, W5, W6, S2, S4)."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.hermes.orchestrator import _filter_unavailable_drive_files
from services.post_media import committed_drive_ids
from tests.fake_supabase import FakeSupabase, _Query

OWNER = User(id="user-owner-25", email="owner25@example.com")
OTHER = User(id="user-other-25", email="other25@example.com")
ACCOUNT_ID = 12
POSTGREST_MAX_ROWS = 1000


class _CappedRoutesQuery(_Query):
    def __init__(self, store: Dict[str, List[Dict[str, Any]]], table: str, cap: int | None = None):
        super().__init__(store, table)
        self._orders: List[tuple[str, bool]] = []
        self._range: tuple[int, int] | None = None
        self._cap = cap

    def lt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self

    def order(self, col: str, desc: bool = False, *_a: Any, **_kw: Any):
        self._orders.append((col, desc))
        return self

    def range(self, start: int, end: int):
        self._range = (start, end)
        return self

    def execute(self):
        # Aplicar múltiples order() como PostgREST antes del slice/cap
        if self.op == "select":
            saved_order = getattr(self, "_order_by", None)
            if hasattr(self, "_order_by"):
                delattr(self, "_order_by")
            resp = super().execute()
            if saved_order is not None:
                self._order_by = saved_order
            if isinstance(resp.data, list):
                rows = list(resp.data)
                for col, desc in reversed(self._orders):
                    # PostgreSQL: DESC pone NULLS FIRST por defecto; ASC pone NULLS LAST
                    rows.sort(
                        key=lambda r, c=col: (r.get(c) is None, str(r.get(c) or "")),
                        reverse=desc,
                    )
                if self._range is not None:
                    start, end = self._range
                    rows = rows[start : end + 1]
                if self._cap is not None and len(rows) > self._cap:
                    rows = rows[: self._cap]
                resp.data = rows
            return resp
        return super().execute()


class _RoutesDB(FakeSupabase):
    def __init__(
        self,
        tables: Dict[str, List[Dict[str, Any]]],
        *,
        cap: int | None = None,
        on_upload: Callable[[str], None] | None = None,
    ):
        super().__init__(tables)
        self.storage_files: Dict[str, bytes] = {}
        self.removed_paths: List[str] = []
        self._cap = cap
        self._on_upload = on_upload

    def table(self, name: str) -> _CappedRoutesQuery:
        return _CappedRoutesQuery(self.store, name, cap=self._cap)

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
                return f"https://storage.test/posts/{path}"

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


def _jpeg_bytes(color=(210, 180, 150)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (600, 900), color).save(buf, format="JPEG")
    return buf.getvalue()


def _mp4_bytes() -> bytes:
    return b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64


def _seq_row(
    post_id: int = 101,
    user_id: str = OWNER.id,
    account_id: int = ACCOUNT_ID,
    status: str = "draft",
    delivery: str | None = "instagram",
    frames: List[Dict[str, Any]] | None = None,
    created_at: str | None = None,
) -> Dict[str, Any]:
    now_iso = created_at or datetime.now(timezone.utc).isoformat()
    default_frames = frames or [
        {
            "index": 1,
            "role": "hook",
            "text": "Pantalla 1",
            "media_type": "image",
            "source_path": f"stories/{post_id}/1_src.jpg",
            "rendered_url": f"https://storage.test/posts/stories/{post_id}/1.jpg?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Pantalla 2",
            "media_type": "image",
            "source_path": f"stories/{post_id}/2_src.jpg",
            "rendered_url": f"https://storage.test/posts/stories/{post_id}/2.jpg?v=old",
            "state": "pending",
        },
    ]
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": account_id,
        "content": "Guion de secuencia",
        "media_url": default_frames[0].get("rendered_url"),
        "media_thumbnail_url": None,
        "thumbnail_url_base": None,
        "post_type": "STORIES",
        "content_format": "story",
        "status": status,
        "scheduled_at": None,
        "publication_date": None,
        "created_at": now_iso,
        "instagram_post_id": None,
        "content_structure": {
            "topic": "Mercado de Satok",
            "delivery": delivery,
            "frames": default_frames,
        },
    }


def _client(db: _RoutesDB, user: User = OWNER) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app)


# --- (a) W2: carrera de publicación durante la subida de foto o vídeo ---


def test_w2_upload_photo_job_turns_running_mid_upload_returns_409_and_keeps_previous_files() -> (
    None
):
    """AD-8: si el job pasa a running durante la subida de una foto, responde 409 PUBLISH_IN_PROGRESS,
    la pantalla no cambia y los ficheros anteriores (p. ej. un vídeo previo) siguen en Storage."""
    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Pantalla 1",
            "media_type": "video",
            "rendered_url": "https://storage.test/posts/stories/101/1.mp4?v=old",
            "cover_url": "https://storage.test/posts/stories/101/1_cover.jpg?v=old",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Pantalla 2",
            "media_type": "image",
            "rendered_url": "https://storage.test/posts/stories/101/2.jpg?v=old",
            "state": "pending",
        },
    ]
    post = _seq_row(post_id=101, status="scheduled", frames=frames)
    db: _RoutesDB

    def _start_job_during_upload(_path: str) -> None:
        if not any(
            j["post_id"] == 101 and j["status"] == "running" for j in db.store["scheduled_jobs"]
        ):
            db.store["scheduled_jobs"].append({"id": 1, "post_id": 101, "status": "running"})

    db = _RoutesDB(
        {
            "posts": [post],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=_start_job_during_upload,
    )
    db.storage_files["stories/101/1.mp4"] = _mp4_bytes()
    db.storage_files["stories/101/1_cover.jpg"] = _jpeg_bytes()

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            "/api/stories/101/frames/1/media",
            files={"file": ("foto.jpg", _jpeg_bytes(), "image/jpeg")},
        )

    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"
    # La pantalla en BD no cambió
    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert saved_frame["media_type"] == "video"
    assert saved_frame["rendered_url"] == "https://storage.test/posts/stories/101/1.mp4?v=old"
    # Los ficheros anteriores siguen intactos en Storage
    assert "stories/101/1.mp4" in db.storage_files
    assert "stories/101/1_cover.jpg" in db.storage_files
    assert "stories/101/1.mp4" not in db.removed_paths
    assert "stories/101/1_cover.jpg" not in db.removed_paths


def test_w2_upload_video_job_turns_running_mid_upload_returns_409_and_keeps_previous_files() -> (
    None
):
    """AD-8: si el job pasa a running durante la subida de un vídeo, responde 409 PUBLISH_IN_PROGRESS,
    la pantalla no cambia y la foto anterior y su original siguen en Storage."""
    post = _seq_row(post_id=102, status="scheduled")
    db: _RoutesDB

    def _start_job_during_upload(_path: str) -> None:
        if not any(
            j["post_id"] == 102 and j["status"] == "running" for j in db.store["scheduled_jobs"]
        ):
            db.store["scheduled_jobs"].append({"id": 2, "post_id": 102, "status": "running"})

    db = _RoutesDB(
        {
            "posts": [post],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "Asia/Kuala_Lumpur"}
            ],
        },
        on_upload=_start_job_during_upload,
    )
    db.storage_files["stories/102/1.jpg"] = _jpeg_bytes()
    db.storage_files["stories/102/1_src.jpg"] = _jpeg_bytes()

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).post(
            "/api/stories/102/frames/1/media",
            files={"file": ("clip.mp4", _mp4_bytes(), "video/mp4")},
        )

    assert res.status_code == 409
    assert res.json().get("code") == "PUBLISH_IN_PROGRESS"
    saved_frame = db.store["posts"][0]["content_structure"]["frames"][0]
    assert saved_frame["media_type"] == "image"
    assert saved_frame["rendered_url"] == "https://storage.test/posts/stories/102/1.jpg?v=old"
    assert "stories/102/1.jpg" in db.storage_files
    assert "stories/102/1_src.jpg" in db.storage_files
    assert "stories/102/1.jpg" not in db.removed_paths
    assert "stories/102/1_src.jpg" not in db.removed_paths


# --- (c) W4: fotos usadas en secuencias fallidas o inciertas a medias ---


def test_w4_partial_failed_or_uncertain_sequences_count_as_used_while_simple_failed_post_does_not() -> (
    None
):
    """Spec «Secuencia a medias»: las fotos/vídeos de una secuencia en failed o publish_uncertain
    con alguna pantalla published/sent/publishing cuentan como usadas en committed_drive_ids y en
    _filter_unavailable_drive_files; un post simple en failed sigue sin contar."""
    seq_failed_pub = _seq_row(
        post_id=11,
        status="failed",
        frames=[
            {"index": 1, "text": "A", "drive_file_id": "drv-fp-1", "state": "published"},
            {"index": 2, "text": "B", "drive_file_id": "drv-fp-2", "state": "pending"},
        ],
    )
    seq_failed_sent = _seq_row(
        post_id=12,
        status="failed",
        delivery="telegram",
        frames=[
            {"index": 1, "text": "A", "drive_file_id": "drv-fs-1", "state": "sent"},
            {"index": 2, "text": "B", "drive_file_id": "drv-fs-2", "state": "pending"},
        ],
    )
    seq_uncertain = _seq_row(
        post_id=13,
        status="publish_uncertain",
        frames=[
            {"index": 1, "text": "A", "drive_file_id": "drv-unc-1", "state": "publishing"},
            {"index": 2, "text": "B", "drive_file_id": "drv-unc-2", "state": "pending"},
        ],
    )
    simple_failed = {
        "id": 14,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Post simple fallido",
        "post_type": "post",
        "content_format": "post",
        "status": "failed",
        "drive_file_id": "drv-simple-failed",
        "content_structure": None,
    }
    db = _RoutesDB({"posts": [seq_failed_pub, seq_failed_sent, seq_uncertain, simple_failed]})

    used = committed_drive_ids(db, ACCOUNT_ID)
    for drv_id in ("drv-fp-1", "drv-fp-2", "drv-fs-1", "drv-fs-2", "drv-unc-1", "drv-unc-2"):
        assert drv_id in used, f"{drv_id} debe contar como usada en committed_drive_ids"
    assert "drv-simple-failed" not in used

    drive_files = [
        {"id": "drv-fp-1", "name": "fp1.jpg"},
        {"id": "drv-fp-2", "name": "fp2.jpg"},
        {"id": "drv-fs-1", "name": "fs1.jpg"},
        {"id": "drv-unc-1", "name": "unc1.jpg"},
        {"id": "drv-simple-failed", "name": "simple.jpg"},
        {"id": "drv-free", "name": "free.jpg"},
    ]
    with patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db):
        available = _filter_unavailable_drive_files(drive_files, ACCOUNT_ID)

    assert [f["id"] for f in available] == ["drv-simple-failed", "drv-free"]


# --- (d) W5: eliminar una secuencia mientras se publica ---


def test_w5_delete_sequence_while_job_running_returns_409_and_preserves_row_and_storage() -> None:
    """AD-8 / «Eliminar mientras se publica»: DELETE /api/posts/{id} con job running responde
    409 PUBLISH_IN_PROGRESS y no borra ni la fila ni los ficheros en Storage."""
    post = _seq_row(post_id=201, status="scheduled")
    db = _RoutesDB(
        {
            "posts": [post],
            "scheduled_jobs": [{"id": 10, "post_id": 201, "status": "running"}],
        }
    )
    db.storage_files["stories/201/1.jpg"] = _jpeg_bytes()
    db.storage_files["stories/201/1_src.jpg"] = _jpeg_bytes()
    db.storage_files["stories/201/2.jpg"] = _jpeg_bytes()
    db.storage_files["stories/201/2_src.jpg"] = _jpeg_bytes()

    with (
        patch("routes.posts_routes.admin_supabase", db),
        patch("routes.story_routes.admin_supabase", db),
    ):
        res = _client(db).delete("/api/posts/201")

    assert res.status_code == 409
    body = res.json()
    assert body.get("code") == "PUBLISH_IN_PROGRESS"
    assert body.get("detail")
    assert len(db.store["posts"]) == 1
    assert set(db.storage_files.keys()) == {
        "stories/201/1.jpg",
        "stories/201/1_src.jpg",
        "stories/201/2.jpg",
        "stories/201/2_src.jpg",
    }
    assert db.removed_paths == []


def test_w5_delete_sequence_without_running_job_deletes_row_and_files() -> None:
    """Sin job en ejecución, DELETE /api/posts/{id} elimina la secuencia y sus ficheros."""
    post = _seq_row(post_id=202, status="draft")
    db = _RoutesDB(
        {
            "posts": [post],
            "scheduled_jobs": [{"id": 11, "post_id": 202, "status": "failed"}],
        }
    )
    db.storage_files["stories/202/1.jpg"] = _jpeg_bytes()
    db.storage_files["stories/202/1_src.jpg"] = _jpeg_bytes()

    with (
        patch("routes.posts_routes.admin_supabase", db),
        patch("routes.story_routes.admin_supabase", db),
    ):
        res = _client(db).delete("/api/posts/202")

    assert res.status_code == 204
    assert db.store["posts"] == []
    assert "stories/202/1.jpg" not in db.storage_files
    assert "stories/202/1_src.jpg" not in db.storage_files


# --- (e) W6: secuencia mixta (parte en Instagram, resto a mano) sin duplicar ni ocultar ---


def test_w6_mixed_instagram_and_manual_sequence_keeps_synced_instagram_story_in_get_posts() -> None:
    """Spec «Parte en Instagram y parte a mano»: tras confirmar la subida manual del resto,
    GET /api/posts muestra la Story sincronizada de la pantalla publicada en Instagram y las
    sincronizadas del resto, cada una una sola vez, y no muestra la secuencia duplicada."""
    now_iso = datetime.now(timezone.utc).isoformat()
    mixed_seq = _seq_row(
        post_id=301,
        status="sequence_done",
        delivery="telegram",
        created_at=now_iso,
        frames=[
            {
                "index": 1,
                "role": "hook",
                "text": "Pantalla 1",
                "media_type": "image",
                "rendered_url": "https://storage.test/posts/stories/301/1.jpg",
                "state": "published",
                "instagram_post_id": "ig-synced-1",
            },
            {
                "index": 2,
                "role": "body",
                "text": "Pantalla 2",
                "media_type": "image",
                "rendered_url": "https://storage.test/posts/stories/301/2.jpg",
                "state": "sent",
            },
            {
                "index": 3,
                "role": "cta",
                "text": "Pantalla 3",
                "media_type": "image",
                "rendered_url": "https://storage.test/posts/stories/301/3.jpg",
                "state": "sent",
            },
        ],
    )
    synced_stories = [
        {
            "id": 401,
            "user_id": OWNER.id,
            "instagram_account_id": ACCOUNT_ID,
            "content": "Story 1 sincronizada",
            "media_url": "https://cdn.test/1.jpg",
            "post_type": "STORIES",
            "content_format": "story",
            "status": "published",
            "publication_date": now_iso,
            "created_at": now_iso,
            "instagram_post_id": "ig-synced-1",
        },
        {
            "id": 402,
            "user_id": OWNER.id,
            "instagram_account_id": ACCOUNT_ID,
            "content": "Story 2 sincronizada",
            "media_url": "https://cdn.test/2.jpg",
            "post_type": "STORIES",
            "content_format": "story",
            "status": "published",
            "publication_date": now_iso,
            "created_at": now_iso,
            "instagram_post_id": "ig-synced-2",
        },
        {
            "id": 403,
            "user_id": OWNER.id,
            "instagram_account_id": ACCOUNT_ID,
            "content": "Story 3 sincronizada",
            "media_url": "https://cdn.test/3.jpg",
            "post_type": "STORIES",
            "content_format": "story",
            "status": "published",
            "publication_date": now_iso,
            "created_at": now_iso,
            "instagram_post_id": "ig-synced-3",
        },
    ]
    db = _RoutesDB({"posts": [mixed_seq, *synced_stories]})

    res = _client(db).get("/api/posts")
    assert res.status_code == 200
    returned_ids = [p["id"] for p in res.json()]

    assert 301 not in returned_ids
    assert sorted(returned_ids) == [401, 402, 403]


# --- (i) S2: paginación >1000 filas en GET /api/posts y GET /api/stories ---


def test_s2_get_posts_returns_all_1001_rows_in_stable_order_without_duplicates_or_other_users() -> (
    None
):
    """Spec «Más de mil publicaciones»: con 1001 filas del usuario y un fake que corta en 1000,
    GET /api/posts devuelve las 1001, sin duplicar, en el mismo orden estable y sin filas ajenas."""
    base = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    posts: List[Dict[str, Any]] = []
    for i in range(1, 1002):
        # Empates deliberados cada 5 filas para comprobar orden estable sin huecos ni duplicados
        ts = (base + timedelta(minutes=i // 5)).isoformat()
        posts.append(
            {
                "id": i,
                "user_id": OWNER.id,
                "instagram_account_id": ACCOUNT_ID,
                "content": f"Post {i}",
                "media_url": None,
                "post_type": "post",
                "content_format": "post",
                "status": "published",
                "publication_date": ts,
                "created_at": ts,
            }
        )
    # Filas de otro usuario que nunca deben aparecer
    for j in range(2001, 2006):
        ts = (base + timedelta(days=50)).isoformat()
        posts.append(
            {
                "id": j,
                "user_id": OTHER.id,
                "instagram_account_id": 99,
                "content": f"Ajeno {j}",
                "media_url": None,
                "post_type": "post",
                "content_format": "post",
                "status": "published",
                "publication_date": ts,
                "created_at": ts,
            }
        )

    db = _RoutesDB({"posts": posts}, cap=POSTGREST_MAX_ROWS)
    res = _client(db).get("/api/posts")
    assert res.status_code == 200
    data = res.json()

    ids = [p["id"] for p in data]
    assert len(ids) == 1001
    assert len(set(ids)) == 1001
    assert all(p["user_id"] == OWNER.id for p in data)
    # Orden descendente por publication_date (y estable)
    pub_dates = [p["publication_date"] for p in data]
    assert pub_dates == sorted(pub_dates, reverse=True)


def test_s2_get_stories_accounts_for_all_1001_rows_without_duplicates_or_other_users() -> None:
    """Spec «Más de mil publicaciones»: con 1001 filas y tope de 1000 en PostgREST,
    GET /api/stories incluye activas, secuencias y resumen semanal más allá de la fila 1000."""
    now = datetime.now(timezone.utc)
    older_base = now - timedelta(days=30)
    posts: List[Dict[str, Any]] = []

    # 999 Stories antiguas (de hace un mes) con fechas recientes en la tabla
    for i in range(1, 1000):
        old_ts = (older_base - timedelta(minutes=i)).isoformat()
        posts.append(
            {
                "id": i,
                "user_id": OWNER.id,
                "instagram_account_id": ACCOUNT_ID,
                "content": f"Story vieja {i}",
                "media_url": f"https://cdn.test/{i}.jpg",
                "post_type": "STORIES",
                "content_format": "story",
                "status": "published",
                "publication_date": old_ts,
                "created_at": old_ts,
                "instagram_post_id": f"ig-old-{i}",
            }
        )

    # Fila 1000: Story activa (publicada hace 2 h) con created_at antiguo para quedar tras el corte de 1000 si no se pagina
    active_story = {
        "id": 1000,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Story activa más allá del corte",
        "media_url": "https://cdn.test/active.jpg",
        "post_type": "STORIES",
        "content_format": "story",
        "status": "published",
        "publication_date": (now - timedelta(hours=2)).isoformat(),
        "created_at": (older_base - timedelta(days=60)).isoformat(),
        "instagram_post_id": "ig-active-1000",
    }
    # Fila 1001: secuencia en borrador con created_at muy antiguo (quedaría fuera del corte de 1000)
    draft_seq = _seq_row(
        post_id=1001,
        status="draft",
        created_at=(older_base - timedelta(days=90)).isoformat(),
    )
    # Fila de otro usuario (nunca debe aparecer)
    other_seq = _seq_row(
        post_id=2001,
        user_id=OTHER.id,
        account_id=ACCOUNT_ID,
        status="draft",
        created_at=now.isoformat(),
    )
    posts.extend([active_story, draft_seq, other_seq])

    db = _RoutesDB(
        {
            "posts": posts,
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": OWNER.id, "primary_timezone": "UTC"}
            ],
            "post_performance": [],
        },
        cap=POSTGREST_MAX_ROWS,
    )

    with patch("routes.story_routes.admin_supabase", db):
        res = _client(db).get(f"/api/stories?account_id={ACCOUNT_ID}")

    assert res.status_code == 200
    body = res.json()
    active_ids = [a["id"] for a in body["active"]]
    seq_ids = [s["id"] for s in body["sequences"]]

    assert active_ids == [1000]
    assert seq_ids == [1001]
    assert 2001 not in seq_ids
    # La semana cuenta la Story publicada hoy (id 1000)
    assert sum(d["published"] for d in body["week"]) == 1


# --- (j) S4: 409 TELEGRAM_NOT_LINKED manda al Studio, no a Ajustes ---


def test_s4_schedule_telegram_without_chat_returns_409_directing_to_studio_not_ajustes() -> None:
    """Spec «Sin Telegram»: el 409 TELEGRAM_NOT_LINKED indica vincular Telegram en Studio, no en Ajustes."""
    post = _seq_row(post_id=501, status="draft")
    db = _RoutesDB(
        {
            "posts": [post],
            "scheduled_jobs": [],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": OWNER.id,
                    "primary_timezone": "Asia/Kuala_Lumpur",
                    "telegram_chat_id": None,
                }
            ],
        }
    )
    future_iso = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()

    with (
        patch("routes.story_routes.admin_supabase", db),
        patch("routes.story_routes.scheduling_enabled", return_value=True),
    ):
        res = _client(db).put(
            "/api/stories/501/schedule",
            json={"delivery": "telegram", "scheduled_at": future_iso},
        )

    assert res.status_code == 409
    body = res.json()
    assert body.get("code") == "TELEGRAM_NOT_LINKED"
    detail = body.get("detail", "")
    assert "studio" in detail.lower()
    assert "ajustes" not in detail.lower()
