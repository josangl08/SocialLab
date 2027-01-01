"""Tests adversariales para rutas de Stories (/api/stories), filtros de /api/posts y Drive (AD-6..AD-13)."""

import io
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pillow_heif
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from mcp.supabase_server import supabase_update_post_collaborators
from models.schemas import User
from services.account_lifecycle import get_account_summary
from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.stories_workshop import StoriesWorkshop
from tests.fake_supabase import FakeSupabase, _Query

pillow_heif.register_heif_opener()

OWNER = User(id="user-owner", email="owner@example.com")
OTHER = User(id="user-other", email="other@example.com")
ACCOUNT_ID = 12
OTHER_ACCOUNT_ID = 99


class _RoutesQuery(_Query):
    def lt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self


class RoutesDB(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.storage_files: Dict[str, bytes] = {}
        self.removed_paths: List[str] = []

    def table(self, name: str):
        return _RoutesQuery(self.store, name)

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


def _heic_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (600, 900), (180, 200, 220)).save(buf, format="HEIF")
    return buf.getvalue()


def _mp4_bytes(size: int | None = None) -> bytes:
    header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    if size is None:
        return header + b"\x00" * 64
    assert size >= len(header)
    return header + b"\x00" * (size - len(header))


def _mov_bytes() -> bytes:
    return b"\x00\x00\x00\x14ftypqt  \x00\x00\x02\x00qt  " + b"\x00" * 64


def _seq_row(
    post_id: int = 101,
    user_id: str = OWNER.id,
    account_id: int = ACCOUNT_ID,
    status: str = "draft",
    delivery: str | None = "instagram",
    with_media: bool = True,
    created_at: str | None = None,
    scheduled_at: str | None = None,
    frames_override: List[Dict[str, Any]] | None = None,
    include_topic: bool = True,
) -> Dict[str, Any]:
    frames = frames_override or [
        {
            "index": 1,
            "role": "hook",
            "text": "Pantalla 1",
            "sticker": None,
            "media_type": "image" if with_media else None,
            "source_path": f"stories/{post_id}/1_src.jpg" if with_media else None,
            "rendered_url": f"https://storage.test/posts/stories/{post_id}/1.jpg?v=1"
            if with_media
            else None,
            "state": "published" if status == "sequence_done" else "pending",
            **({"instagram_post_id": f"ig-seq-{post_id}-1"} if status == "sequence_done" else {}),
        },
        {
            "index": 2,
            "role": "body",
            "text": "Pantalla 2",
            "sticker": "poll",
            "sticker_payload": {"question": "A / B"},
            "media_type": "image" if with_media else None,
            "source_path": f"stories/{post_id}/2_src.jpg" if with_media else None,
            "rendered_url": f"https://storage.test/posts/stories/{post_id}/2.jpg?v=1"
            if with_media
            else None,
            "state": "published" if status == "sequence_done" else "pending",
            **({"instagram_post_id": f"ig-seq-{post_id}-2"} if status == "sequence_done" else {}),
        },
    ]
    cs: Dict[str, Any] = {"frames": frames}
    if include_topic:
        cs["topic"] = "Satok"
    if delivery is not None:
        cs["delivery"] = delivery
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": account_id,
        "content": "Pantalla 1",
        "media_url": frames[0].get("rendered_url"),
        "media_thumbnail_url": None,
        "thumbnail_url_base": "https://storage.test/thumbnails/base",
        "post_type": "STORIES",
        "content_format": "story",
        "status": status,
        "scheduled_at": scheduled_at,
        "publication_date": None,
        "instagram_post_id": None,
        "created_at": created_at or datetime.now(timezone.utc).isoformat(),
        "content_structure": cs,
    }


def _make_client(db: RoutesDB, user: User = OWNER):
    async def _user():
        return user

    prev_u = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app), (prev_u, prev_db)


def _restore_client(prev):
    prev_u, prev_db = prev
    for dep, val in ((get_current_user, prev_u), (get_user_supabase_client, prev_db)):
        if val is None:
            app.dependency_overrides.pop(dep, None)
        else:
            app.dependency_overrides[dep] = val


@pytest.fixture
def env():
    db = RoutesDB(
        {
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": OWNER.id,
                    "username": "casa.kuching",
                    "is_active": True,
                    "primary_timezone": "Asia/Kuala_Lumpur",
                    "telegram_chat_id": "tg-12",
                    "drive_folder_id": "drv-folder",
                },
                {
                    "id": OTHER_ACCOUNT_ID,
                    "user_id": OTHER.id,
                    "username": "ajena",
                    "is_active": True,
                    "primary_timezone": "UTC",
                    "telegram_chat_id": "tg-99",
                },
            ],
            "posts": [
                _seq_row(post_id=101, user_id=OWNER.id, account_id=ACCOUNT_ID),
                _seq_row(post_id=202, user_id=OTHER.id, account_id=OTHER_ACCOUNT_ID),
            ],
            "scheduled_jobs": [],
        }
    )
    db.storage_files["stories/101/1_src.jpg"] = _jpeg_bytes()
    db.storage_files["stories/101/1.jpg"] = _jpeg_bytes()
    db.storage_files["stories/101/2_src.jpg"] = _jpeg_bytes()
    db.storage_files["stories/101/2.jpg"] = _jpeg_bytes()
    client, prev = _make_client(db, OWNER)
    try:
        yield client, db
    finally:
        _restore_client(prev)


def test_user_isolation_returns_404_and_writes_nothing(env) -> None:
    client, db = env
    before = json.dumps(db.store["posts"][1], sort_keys=True)

    assert client.get(f"/api/stories?account_id={OTHER_ACCOUNT_ID}").status_code == 404
    assert client.patch("/api/stories/202/frames/1", json={"text": "hack"}).status_code == 404
    assert (
        client.post(
            "/api/stories/202/frames/1/media",
            files={"file": ("a.jpg", _jpeg_bytes(), "image/jpeg")},
        ).status_code
        == 404
    )
    assert (
        client.put(
            "/api/stories/202/schedule", json={"delivery": "instagram", "scheduled_at": None}
        ).status_code
        == 404
    )
    assert client.delete("/api/stories/202/schedule").status_code == 404
    assert client.post("/api/stories/202/confirm-manual").status_code == 404

    assert json.dumps(db.store["posts"][1], sort_keys=True) == before


def test_get_stories_active_24h_boundary_synced_dedup_utc8_week_and_legacy_drafts(env) -> None:
    client, db = env
    now = datetime(2026, 12, 14, 16, 30, 0, tzinfo=timezone.utc)  # 2026-12-15 00:30 +08:00 (martes)

    alive = {
        "id": 301,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Story 23h59m",
        "media_url": "https://cdn.test/301.jpg",
        "post_type": "STORIES",
        "content_format": "story",
        "status": "published",
        "instagram_post_id": "ig-live-301",
        "publication_date": (now - timedelta(hours=23, minutes=59)).isoformat(),
        "created_at": (now - timedelta(hours=23, minutes=59)).isoformat(),
        "story_metrics": {"views": 88},
    }
    expired = {
        "id": 302,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Story 24h",
        "media_url": "https://cdn.test/302.jpg",
        "post_type": "STORIES",
        "content_format": "story",
        "status": "published",
        "instagram_post_id": "ig-exp-302",
        "publication_date": (now - timedelta(hours=24)).isoformat(),
        "created_at": (now - timedelta(hours=24)).isoformat(),
    }
    # Secuencia con pantalla 1 ya sincronizada (ig-live-301) y pantalla 2 aún sin sincronizar
    seq_done = _seq_row(
        post_id=303, status="sequence_done", created_at=(now - timedelta(hours=5)).isoformat()
    )
    seq_done["content_structure"]["frames"][0]["instagram_post_id"] = "ig-live-301"
    seq_done["content_structure"]["frames"][0]["published_at"] = (
        now - timedelta(hours=2)
    ).isoformat()
    seq_done["content_structure"]["frames"][1]["instagram_post_id"] = "ig-unsynced-2"
    seq_done["content_structure"]["frames"][1]["published_at"] = (
        now - timedelta(hours=2)
    ).isoformat()

    # Borrador antiguo sin topic ni delivery, creado en UTC+8 el martes 15 dic
    legacy = _seq_row(
        post_id=304,
        status="draft",
        delivery=None,
        with_media=False,
        include_topic=False,
        created_at=now.isoformat(),
    )
    db.store["posts"] = [alive, expired, seq_done, legacy]

    with patch("routes.story_routes.datetime") as dt_mock:
        dt_mock.now.return_value = now
        dt_mock.fromisoformat = datetime.fromisoformat
        resp = client.get(f"/api/stories?account_id={ACCOUNT_ID}")

    assert resp.status_code == 200, resp.text
    data = resp.json()
    active_ids = [a.get("instagram_post_id") or a.get("id") for a in data["active"]]
    assert "ig-exp-302" not in active_ids
    # La pantalla 1 aparece una sola vez (no duplicada), y la pantalla 2 sin sincronizar también aparece
    assert (
        len(
            [
                a
                for a in data["active"]
                if a.get("instagram_post_id") == "ig-live-301" or a.get("id") == 301
            ]
        )
        == 1
    )
    assert any("ig-unsynced-2" in str(a) or "Pantalla 2" in str(a) for a in data["active"])

    # Semana en UTC+8: hoy es martes 2026-12-15
    tuesday = next(d for d in data["week"] if d["date"] == "2026-12-15")
    assert tuesday["is_today"] is True
    assert tuesday["missing"] >= 2
    assert any(s["id"] == 304 for s in data["sequences"])


def test_schedule_validation_guards(env) -> None:
    client, db = env
    # 1. Faltan fotos -> 422 MEDIA_REQUIRED
    incomplete = _seq_row(post_id=105, with_media=False)
    db.store["posts"].append(incomplete)
    r1 = client.put(
        "/api/stories/105/schedule", json={"delivery": "instagram", "scheduled_at": None}
    )
    assert r1.status_code == 422
    assert "MEDIA_REQUIRED" in r1.text

    # 2. Hora pasada -> 422 y no cambia
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    r2 = client.put(
        "/api/stories/101/schedule", json={"delivery": "instagram", "scheduled_at": past}
    )
    assert r2.status_code == 422
    assert db.store["posts"][0]["status"] == "draft"

    # 3. Sin Telegram -> 409 TELEGRAM_NOT_LINKED
    db.store["instagram_accounts"][0]["telegram_chat_id"] = None
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    r3 = client.put(
        "/api/stories/101/schedule", json={"delivery": "telegram", "scheduled_at": future}
    )
    assert r3.status_code == 409
    assert "TELEGRAM_NOT_LINKED" in r3.text
    db.store["instagram_accounts"][0]["telegram_chat_id"] = "tg-12"

    # 4. Modo pasivo -> 409 scheduling_disabled
    with patch("routes.story_routes.scheduling_enabled", return_value=False):
        r4 = client.put(
            "/api/stories/101/schedule", json={"delivery": "instagram", "scheduled_at": future}
        )
        assert r4.status_code == 409

    # 5. Publicación en curso -> 409 PUBLISH_IN_PROGRESS
    db.store["scheduled_jobs"] = [{"id": 1, "post_id": 101, "status": "running"}]
    r5 = client.put(
        "/api/stories/101/schedule", json={"delivery": "instagram", "scheduled_at": None}
    )
    assert r5.status_code == 409
    assert "PUBLISH_IN_PROGRESS" in r5.text
    db.store["scheduled_jobs"] = []

    # 6. scheduled_at=None ("ahora") programa
    with patch("routes.story_routes.get_scheduler") as sched_fn:
        r6 = client.put(
            "/api/stories/101/schedule", json={"delivery": "instagram", "scheduled_at": None}
        )
    assert r6.status_code == 200
    assert r6.json()["status"] == "scheduled"
    sched_fn.return_value.schedule_post.assert_called_once()


def test_patch_frame_errors_drive_failure_and_text_only_rerender_without_drive(env) -> None:
    client, db = env
    # Pantalla inexistente -> 404
    assert client.patch("/api/stories/101/frames/99", json={"text": "x"}).status_code == 404

    # Pantalla ya publicada -> 409
    db.store["posts"][0]["content_structure"]["frames"][0]["state"] = "published"
    assert client.patch("/api/stories/101/frames/1", json={"text": "x"}).status_code == 409
    db.store["posts"][0]["content_structure"]["frames"][0]["state"] = "pending"

    # Drive caído -> 502 y conserva la imagen anterior
    prev_url = db.store["posts"][0]["content_structure"]["frames"][0]["rendered_url"]
    with patch("routes.story_routes.get_drive_connector") as drv_fn:
        drv_fn.return_value.get_image_bytes.side_effect = RuntimeError("Drive 503")
        r_drv = client.patch("/api/stories/101/frames/1", json={"drive_file_id": "drv-new"})
    assert r_drv.status_code == 502
    assert db.store["posts"][0]["content_structure"]["frames"][0]["rendered_url"] == prev_url

    # Solo texto: no vuelve a descargar de Drive, pinta desde Storage y borra thumbnail_url_base en pantalla 1
    with (
        patch("routes.story_routes.get_drive_connector") as drv_fn,
        patch("routes.story_routes.admin_supabase", db),
    ):
        r_txt = client.patch("/api/stories/101/frames/1", json={"text": "Texto nuevo en frame 1"})
    assert r_txt.status_code == 200, r_txt.text
    drv_fn.return_value.get_image_bytes.assert_not_called()
    assert db.store["posts"][0]["thumbnail_url_base"] is None
    assert r_txt.json()["rendered_url"] != prev_url

    # Cambiar pantalla 2 NO vacía thumbnail_url_base si estaba presente
    db.store["posts"][0]["thumbnail_url_base"] = "https://storage.test/keep-base"
    with patch("routes.story_routes.admin_supabase", db):
        r_f2 = client.patch("/api/stories/101/frames/2", json={"text": "Texto nuevo en frame 2"})
    assert r_f2.status_code == 200
    assert db.store["posts"][0]["thumbnail_url_base"] == "https://storage.test/keep-base"


def test_patch_concurrency_guard_before_and_during_render(env) -> None:
    client, db = env
    # 1. Job running al entrar -> 409 y nada escrito
    db.store["scheduled_jobs"] = [{"id": 1, "post_id": 101, "status": "running"}]
    r1 = client.patch("/api/stories/101/frames/1", json={"text": "No debe guardarse"})
    assert r1.status_code == 409
    assert "PUBLISH_IN_PROGRESS" in r1.text
    assert db.store["posts"][0]["content_structure"]["frames"][0]["text"] == "Pantalla 1"

    # 2. Job pasa a running mientras se pinta -> 409 y nada escrito
    db.store["scheduled_jobs"] = [{"id": 1, "post_id": 101, "status": "pending"}]

    def flip_running(*_args, **_kwargs):
        db.store["scheduled_jobs"][0]["status"] = "running"
        return b"fake-jpeg"

    with (
        patch("routes.story_routes.render_frame", side_effect=flip_running),
        patch("routes.story_routes.admin_supabase", db),
    ):
        r2 = client.patch("/api/stories/101/frames/1", json={"text": "Carrera"})
    assert r2.status_code == 409
    assert db.store["posts"][0]["content_structure"]["frames"][0]["text"] == "Pantalla 1"


def test_media_upload_formats_size_limits_cleanup_and_video_cover(env) -> None:
    client, db = env
    with patch("routes.story_routes.admin_supabase", db):
        # HEIC y JPEG válidos
        r_heic = client.post(
            "/api/stories/101/frames/1/media",
            files={"file": ("foto.heic", _heic_bytes(), "image/heic")},
        )
        assert r_heic.status_code == 200, r_heic.text

        # Foto > 20 MB -> 413
        r_big_img = client.post(
            "/api/stories/101/frames/1/media",
            files={
                "file": ("big.jpg", b"\xff\xd8\xff" + b"\x00" * (20 * 1024 * 1024), "image/jpeg")
            },
        )
        assert r_big_img.status_code == 413

        # Formato falso con extensión .mp4 -> 422
        r_fake_mp4 = client.post(
            "/api/stories/101/frames/1/media",
            files={"file": ("malicioso.mp4", b"esto no es un video mp4", "video/mp4")},
        )
        assert r_fake_mp4.status_code == 422

        # Vídeo > 100 MB -> 413
        r_big_vid = client.post(
            "/api/stories/101/frames/1/media",
            files={"file": ("big.mp4", _mp4_bytes(100 * 1024 * 1024 + 1), "video/mp4")},
        )
        assert r_big_vid.status_code == 413

        # Vídeo 100 MB exactos con portada -> borra foto anterior y fija media_thumbnail_url
        db.removed_paths.clear()
        r_exact_vid = client.post(
            "/api/stories/101/frames/1/media",
            files={
                "file": ("clip.mp4", _mp4_bytes(100 * 1024 * 1024), "video/mp4"),
                "cover": ("cover.jpg", _jpeg_bytes(), "image/jpeg"),
            },
        )
        assert r_exact_vid.status_code == 200, r_exact_vid.text
        assert db.store["posts"][0]["media_thumbnail_url"] is not None
        assert any("1.jpg" in p or "1_src.jpg" in p for p in db.removed_paths)

        # Cambiar texto de un vídeo no toca el vídeo
        vid_url = db.store["posts"][0]["content_structure"]["frames"][0]["rendered_url"]
        r_vid_txt = client.patch("/api/stories/101/frames/1", json={"text": "Guía para vídeo"})
        assert r_vid_txt.status_code == 200
        assert r_vid_txt.json()["rendered_url"] == vid_url

        # Vídeo MOV con portada ilegible: el vídeo se guarda igual (cover_url=None)
        r_mov_bad_cover = client.post(
            "/api/stories/101/frames/1/media",
            files={
                "file": ("clip.mov", _mov_bytes(), "video/quicktime"),
                "cover": ("bad.jpg", b"not-an-image", "image/jpeg"),
            },
        )
        assert r_mov_bad_cover.status_code == 200
        assert r_mov_bad_cover.json()["cover_url"] is None

        # Volver de vídeo a foto vacía media_thumbnail_url y borra el vídeo anterior
        db.removed_paths.clear()
        r_back_img = client.post(
            "/api/stories/101/frames/1/media",
            files={"file": ("foto.jpg", _jpeg_bytes(), "image/jpeg")},
        )
        assert r_back_img.status_code == 200
        assert db.store["posts"][0]["media_thumbnail_url"] is None
        assert any(p.endswith(".mov") or p.endswith(".mp4") for p in db.removed_paths)


def test_drive_video_on_frame_1_saves_thumbnail_and_drive_list_include_videos(env) -> None:
    client, db = env
    drive = MagicMock()
    drive.list_files.return_value = [
        {"id": "img-1", "name": "foto.jpg", "mimeType": "image/jpeg"},
        {
            "id": "vid-1",
            "name": "clip.mp4",
            "mimeType": "video/mp4",
            "videoMediaMetadata": {"durationMillis": "15000"},
        },
    ]
    drive.get_image_bytes.return_value = (_mp4_bytes(), "video/mp4")
    drive.get_thumbnail_bytes.return_value = _jpeg_bytes()

    with (
        patch("routes.drive_routes.get_drive_connector", return_value=drive),
        patch("routes.story_routes.get_drive_connector", return_value=drive),
        patch("routes.story_routes.admin_supabase", db),
    ):
        # Sin include_videos: comportamiento actual
        r_imgs = client.get(f"/api/drive/images?account_id={ACCOUNT_ID}")
        assert r_imgs.status_code == 200
        assert r_imgs.json() == [{"id": "img-1", "name": "foto.jpg"}]

        # Con include_videos=true: incluye vídeos y mime_type
        r_all = client.get(f"/api/drive/images?account_id={ACCOUNT_ID}&include_videos=true")
        assert r_all.status_code == 200
        assert any(f["id"] == "vid-1" and f["mime_type"] == "video/mp4" for f in r_all.json())

        # Elegir vídeo de Drive en pantalla 1 guarda portada en media_thumbnail_url
        r_patch = client.patch("/api/stories/101/frames/1", json={"drive_file_id": "vid-1"})
        assert r_patch.status_code == 200, r_patch.text
        assert r_patch.json()["cover_url"] is not None
        assert db.store["posts"][0]["media_thumbnail_url"] is not None


def test_delete_sequence_and_reschedule_and_state_guards(env) -> None:
    client, db = env
    # DELETE /schedule y confirm-manual fuera de estado -> 409
    assert client.delete("/api/stories/101/schedule").status_code == 409
    assert client.post("/api/stories/101/confirm-manual").status_code == 409

    # confirm-manual desde sent_to_telegram y repetido
    db.store["posts"][0]["status"] = "sent_to_telegram"
    db.store["posts"][0]["content_structure"]["delivery"] = "telegram"
    assert client.post("/api/stories/101/confirm-manual").status_code == 200
    assert db.store["posts"][0]["status"] == "sequence_done"
    assert client.post("/api/stories/101/confirm-manual").status_code == 200

    # Reprogramar por /api/scheduler/reschedule conserva frames
    db.store["posts"][0]["status"] = "scheduled"
    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    with patch("routes.scheduler_routes.get_scheduler"):
        r_resched = client.put("/api/scheduler/reschedule/101", json={"new_scheduled_time": future})
    assert r_resched.status_code == 200
    assert len(db.store["posts"][0]["content_structure"]["frames"]) == 2

    # Eliminar secuencia borra todos sus ficheros de Storage
    db.removed_paths.clear()
    with patch("routes.posts_routes.admin_supabase", db):
        r_del = client.delete("/api/posts/101")
    assert r_del.status_code in (200, 204)
    assert any("stories/101/" in p for p in db.removed_paths)


def test_get_posts_filtering_sequence_metrics_and_ad13_409_guards(env) -> None:
    client, db = env
    # Secuencia publicada por SocialLab (101) con ig-seq-101-1 y ig-seq-101-2
    seq_pub = _seq_row(post_id=101, status="sequence_done", delivery="instagram")
    # Filas sincronizadas desde Instagram para la secuencia 101 (del mismo usuario)
    synced_f1 = {
        "id": 501,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "post_type": "STORIES",
        "content_format": "story",
        "status": "published",
        "instagram_post_id": "ig-seq-101-1",
        "content": "Sync 1",
        "content_structure": None,
        "created_at": "2026-12-12T10:00:00Z",
    }
    # Fila ajena con mismo instagram_post_id (no debe filtrarse en métricas del dueño)
    other_synced = {
        "id": 502,
        "user_id": OTHER.id,
        "instagram_account_id": OTHER_ACCOUNT_ID,
        "post_type": "STORIES",
        "status": "published",
        "instagram_post_id": "ig-seq-101-2",
        "created_at": "2026-12-12T10:00:00Z",
    }
    # Secuencia subida a mano (telegram + sequence_done) -> omitida en GET /api/posts
    seq_manual = _seq_row(post_id=102, status="sequence_done", delivery="telegram")
    # Story suelta ajena a secuencias -> NO omitida
    standalone_story = {
        "id": 503,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "post_type": "STORIES",
        "content_format": "story",
        "status": "published",
        "instagram_post_id": "ig-standalone",
        "content": "Suelta",
        "content_structure": None,
        "created_at": "2026-12-12T10:00:00Z",
    }
    draft_seq = _seq_row(post_id=103, status="draft")
    db.store["posts"] = [seq_pub, synced_f1, other_synced, seq_manual, standalone_story, draft_seq]
    # Las métricas de una Story viven en post_performance, ligadas a la fila sincronizada
    db.store["post_performance"] = [
        {"post_id": 501, "views": 412, "reach": 388, "replies": 6},
        {"post_id": 502, "views": 999, "reach": 999, "replies": 99},
    ]

    r_list = client.get("/api/posts")
    assert r_list.status_code == 200
    returned_ids = {p["id"] for p in r_list.json()}
    assert 101 in returned_ids
    assert 501 not in returned_ids  # sincronizada de secuencia omitida
    assert 102 not in returned_ids  # secuencia subida a mano omitida
    assert 503 in returned_ids  # Story suelta conservada

    # GET /api/posts/101 incluye sequence_metrics por pantalla sin métricas de otro usuario
    with patch("routes.posts_routes.admin_supabase", db):
        r_detail = client.get("/api/posts/101")
    assert r_detail.status_code == 200
    sm = r_detail.json()["sequence_metrics"]
    assert sm[0]["views"] == 412
    assert sm[1] is None

    # AD-13: PUT, POST /publish y POST scheduled de secuencia -> 409 STORY_SEQUENCE (también borrador)
    r_put = client.put(
        "/api/posts/103", data={"content": "X", "post_type": "story", "status": "draft"}
    )
    assert r_put.status_code == 409
    assert "STORY_SEQUENCE" in r_put.text

    r_pub = client.post("/api/posts/103/publish")
    assert r_pub.status_code == 409
    assert "STORY_SEQUENCE" in r_pub.text

    r_sched_post = client.post(
        "/api/posts",
        data={
            "content": "S",
            "post_type": "story",
            "content_format": "story",
            "status": "scheduled",
            "scheduled_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
            "content_structure": json.dumps(
                {"frames": [{"index": 1, "text": "1"}, {"index": 2, "text": "2"}]}
            ),
        },
    )
    assert r_sched_post.status_code == 409
    assert "STORY_SEQUENCE" in r_sched_post.text

    # Crear borrador desde Studio (status=draft) y Story suelta programada siguen permitidos
    r_draft_post = client.post(
        "/api/posts",
        data={
            "content": "S",
            "post_type": "story",
            "content_format": "story",
            "status": "draft",
            "notify_telegram": "false",
            "content_structure": json.dumps(
                {"frames": [{"index": 1, "text": "1"}, {"index": 2, "text": "2"}]}
            ),
        },
    )
    # La respuesta no se valida con FakeSupabase (su insert no devuelve created_at): basta
    # con que no sea 409 y que el borrador se haya guardado
    assert r_draft_post.status_code != 409
    assert any(
        p.get("content") == "S" and p.get("status") == "draft" and p.get("user_id") == OWNER.id
        for p in db.store["posts"]
    )


def test_sequence_done_lifecycle_analytics_mcp_and_workshop_topic(env) -> None:
    _client, db = env
    db.store["posts"] = [
        _seq_row(post_id=101, status="sequence_done", delivery="instagram"),
        {
            "id": 102,
            "user_id": OWNER.id,
            "instagram_account_id": ACCOUNT_ID,
            "post_type": "IMAGE",
            "status": "published",
            "publication_date": "2026-12-10T10:00:00Z",
            "likes": 10,
            "comments": 2,
        },
    ]

    with patch("services.account_lifecycle.get_supabase_admin_client", return_value=db):
        summary = get_account_summary(ACCOUNT_ID)
    assert summary["published"] == 2
    assert summary["draft"] == 0

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=db):
        res = supabase_update_post_collaborators(ACCOUNT_ID, 101, ["ana"])
    assert "error" in res

    # StoriesWorkshop.drafts() incluye topic en content_structure
    ws = StoriesWorkshop()
    ctx = WorkshopContext(
        session_id="sess-1",
        account_id=ACCOUNT_ID,
        account={},
        trigger="manual",
        input={"topic": "el mercado de Satok"},
        metadata={},
        payloads={
            "story": {
                "story": {
                    "frames": [
                        {"index": 1, "role": "hook", "text": "Uno"},
                        {"index": 2, "role": "cta", "text": "Dos"},
                    ]
                }
            }
        },
    )
    drafts = ws.drafts(ctx)
    assert drafts and drafts[0]["content_structure"].get("topic") == "el mercado de Satok"
