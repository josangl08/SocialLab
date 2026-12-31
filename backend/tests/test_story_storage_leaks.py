"""Tests adversariales para fugas de ficheros `stories/{post_id}/` en Storage (bloque 27.1).

Contrato (`story-sequences` / tarea 27.1):
Con una secuencia en borrador que tiene ficheros en `stories/{post_id}/` (originales,
pintados, vídeo y portada, también en subcarpetas y sobrantes no referenciados):
- (a) regenerar en el taller Stories no deja ningún fichero del borrador sustituido
      (`workshop_service.py` `_delete_draft_posts` / `request_substep_run`);
- (b) descartar o pausar el taller, tampoco (`discard_session`, `_pause` tras descarte);
- (c) «Omitir» de una publicación con la hora pasada (`lp:{id}:sk`, `telegram_service.py`
      `_handle_late_post`), tampoco;
- (d) si la publicación ya no está en borrador, no se borra ni la fila ni ningún fichero;
- (e) si Storage falla, la fila se conserva (como `delete_post`) y se puede reintentar;
      el usuario no recibe un «borrado» falso;
- (f) repetir la acción no da error, y no se toca ningún fichero de otra publicación ni
      de otro usuario.
"""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.hermes.workshops import workshop_service
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

USER_A = "user-leak-271-a"
USER_B = "user-leak-271-b"
ACCOUNT_A = 12
ACCOUNT_B = 99
CHAT_ID = "777001"
STORAGE_PREFIX = "https://storage.test/posts/"


class _ListableStorageDB(FakeSupabase):
    """FakeSupabase con Storage que soporta `list` (incluidas subcarpetas) y `remove`,
    y permite simular fallos de Storage para verificar la conservación de la fila."""

    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.storage_files: Dict[str, bytes] = {}
        self.removed_paths: List[str] = []
        self.fail_storage_on_remove: bool = False
        self.fail_storage_on_list: bool = False

    @property
    def storage(self):
        db = self

        class _Bucket:
            def list(self, path: str = "", options: dict | None = None) -> List[Dict[str, Any]]:
                if db.fail_storage_on_list:
                    raise RuntimeError("Storage list unavailable")
                norm = path.strip("/")
                prefix = f"{norm}/" if norm else ""
                children: Dict[str, Dict[str, Any]] = {}
                for full in db.storage_files:
                    if not full.startswith(prefix):
                        continue
                    rel = full[len(prefix) :]
                    name, _, rest = rel.partition("/")
                    if not name:
                        continue
                    if rest:
                        children.setdefault(name, {"name": name, "id": None})
                    else:
                        children[name] = {"name": name, "id": full}
                items = sorted(children.values(), key=lambda it: it["name"])
                opts = options or {}
                offset = int(opts.get("offset", 0))
                limit = int(opts.get("limit", 100))
                return items[offset : offset + limit]

            def remove(self, paths: List[str]):
                if db.fail_storage_on_remove:
                    raise RuntimeError("Storage remove unavailable")
                for p in paths:
                    db.removed_paths.append(p)
                    db.storage_files.pop(p, None)
                return {"removed": paths}

        class _Storage:
            def from_(self, _bucket: str):
                return _Bucket()

        return _Storage()


def _sequence_post(
    post_id: int,
    *,
    user_id: str = USER_A,
    account_id: int = ACCOUNT_A,
    status: str = "draft",
) -> Dict[str, Any]:
    past_iso = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": account_id,
        "content": "Secuencia de Stories de prueba",
        "media_url": f"{STORAGE_PREFIX}stories/{post_id}/v2/1.jpg",
        "media_thumbnail_url": f"{STORAGE_PREFIX}stories/{post_id}/v2/2_cover.jpg",
        "post_type": "STORIES",
        "content_format": "story",
        "status": status,
        "scheduled_at": past_iso,
        "publication_date": None,
        "created_at": past_iso,
        "instagram_post_id": None,
        "content_structure": {
            "topic": "Mercado de Satok",
            "delivery": "instagram",
            "frames": [
                {
                    "index": 1,
                    "role": "hook",
                    "text": "Primera pantalla",
                    "media_type": "image",
                    "source_path": f"stories/{post_id}/v2/1_src.jpg",
                    "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v2/1.jpg",
                    "state": "pending",
                },
                {
                    "index": 2,
                    "role": "cta",
                    "text": "Segunda pantalla en vídeo",
                    "media_type": "video",
                    "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v2/2.mp4",
                    "cover_url": f"{STORAGE_PREFIX}stories/{post_id}/v2/2_cover.jpg",
                    "state": "pending",
                },
            ],
        },
    }


def _seed_sequence_storage(db: _ListableStorageDB, post_id: int) -> List[str]:
    """Siembra originales, pintados, vídeo, portada, subcarpeta y sobrantes no referenciados."""
    files = {
        f"stories/{post_id}/v2/1_src.jpg": b"orig-img-1",
        f"stories/{post_id}/v2/1.jpg": b"rendered-img-1",
        f"stories/{post_id}/v2/2.mp4": b"video-2",
        f"stories/{post_id}/v2/2_cover.jpg": b"cover-2",
        f"stories/{post_id}/v1/1_src.jpg": b"orphan-prev-src",
        f"stories/{post_id}/v1/1.jpg": b"orphan-prev-ren",
        f"stories/{post_id}/nested/sub/leftover.jpg": b"orphan-nested",
        f"stories/{post_id}/unreferenced.jpg": b"orphan-flat",
    }
    db.storage_files.update(files)
    return list(files.keys())


def _seed_unrelated_storage(db: _ListableStorageDB, post_id: int) -> Dict[str, bytes]:
    """Siembra ficheros de otra publicación (incl. colisión de prefijo) y de otro usuario."""
    unrelated = {
        f"stories/{post_id + 1}/v1/1.jpg": b"other-post-same-user",
        f"stories/{post_id}0/v1/1.jpg": b"prefix-collision-post",
        "stories/9999/v1/1.jpg": b"other-user-post",
    }
    db.storage_files.update(unrelated)
    return unrelated


def _stories_session(
    session_id: str,
    post_ids: List[int],
    *,
    status: str = "review",
) -> Dict[str, Any]:
    return {
        "id": session_id,
        "user_id": USER_A,
        "account_id": ACCOUNT_A,
        "workshop_type": "daily_stories",
        "status": status,
        "stage": "review" if status == "review" else "fabrication",
        "metadata": {"post_ids": post_ids},
    }


def _substep_row(session_id: str, key: str = "script", status: str = "done") -> Dict[str, Any]:
    return {
        "id": f"sub-{session_id}-{key}",
        "session_id": session_id,
        "step_key": key,
        "position": 1,
        "status": status,
        "payload": {},
        "decision_ids": [],
    }


def _account_row(account_id: int = ACCOUNT_A, user_id: str = USER_A) -> Dict[str, Any]:
    return {
        "id": account_id,
        "user_id": user_id,
        "username": f"cuenta_{account_id}",
        "is_active": True,
        "telegram_chat_id": CHAT_ID,
        "primary_timezone": "Asia/Kuala_Lumpur",
    }


# ---------------------------------------------------------------------------
# (a) Regenerar en el taller Stories no deja ningún fichero del borrador sustituido
# ---------------------------------------------------------------------------


def test_workshop_regenerate_cleans_all_story_storage_files() -> None:
    """Al regenerar en el taller Stories (`request_substep_run` -> `_delete_draft_posts`),
    se borran la fila en borrador y todos los ficheros bajo `stories/{post_id}/`,
    sin tocar ficheros de otras publicaciones ni de otros usuarios."""
    post_id = 2701
    session_id = "sess-regen-2701"
    other_post_id = post_id + 1
    other_user_post_id = 9999

    db = _ListableStorageDB(
        {
            "posts": [
                _sequence_post(post_id, user_id=USER_A, account_id=ACCOUNT_A, status="draft"),
                _sequence_post(other_post_id, user_id=USER_A, account_id=ACCOUNT_A, status="draft"),
                _sequence_post(
                    other_user_post_id, user_id=USER_B, account_id=ACCOUNT_B, status="draft"
                ),
            ],
            "workshop_sessions": [_stories_session(session_id, [post_id], status="review")],
            "workshop_substeps": [_substep_row(session_id, key="script", status="done")],
        }
    )
    _seed_sequence_storage(db, post_id)
    unrelated = _seed_unrelated_storage(db, post_id)

    with patch.object(workshop_service, "get_supabase_admin_client", return_value=db):
        workshop_service.request_substep_run(session_id, "script")

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == [], f"Quedaron ficheros en Storage tras regenerar: {remaining_own}"
    assert all(r["id"] != post_id for r in db.store["posts"])
    for path, content in unrelated.items():
        assert db.storage_files.get(path) == content
    assert any(r["id"] == other_post_id for r in db.store["posts"])
    assert any(r["id"] == other_user_post_id for r in db.store["posts"])


# ---------------------------------------------------------------------------
# (b) Descartar o pausar el taller tampoco deja ficheros en Storage
# ---------------------------------------------------------------------------


def test_workshop_discard_cleans_all_story_storage_files() -> None:
    """Al descartar el taller Stories (`discard_session`), se eliminan la fila en borrador
    y todos los ficheros bajo `stories/{post_id}/`."""
    post_id = 2702
    session_id = "sess-discard-2702"
    db = _ListableStorageDB(
        {
            "posts": [_sequence_post(post_id, status="draft")],
            "workshop_sessions": [_stories_session(session_id, [post_id], status="review")],
        }
    )
    _seed_sequence_storage(db, post_id)
    unrelated = _seed_unrelated_storage(db, post_id)

    with patch.object(workshop_service, "get_supabase_admin_client", return_value=db):
        workshop_service.discard_session(session_id)

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == [], f"Quedaron ficheros en Storage tras descartar: {remaining_own}"
    assert all(r["id"] != post_id for r in db.store["posts"])
    for path, content in unrelated.items():
        assert db.storage_files.get(path) == content


@pytest.mark.asyncio
async def test_workshop_pause_on_discarded_session_cleans_all_story_storage_files() -> None:
    """Si `_pause` encuentra la sesión ya descartada y limpia sus recursos, también borra
    todos los ficheros bajo `stories/{post_id}/`."""
    post_id = 2703
    session_id = "sess-pause-2703"
    session_before = _stories_session(session_id, [post_id], status="running")
    # En BD la sesión ya figura como discarded para forzar la rama de limpieza en `_pause`
    session_discarded = _stories_session(session_id, [post_id], status="discarded")
    substep = _substep_row(session_id, key="script", status="done")

    db = _ListableStorageDB(
        {
            "posts": [_sequence_post(post_id, status="draft")],
            "workshop_sessions": [session_discarded],
            "workshop_substeps": [substep],
        }
    )
    _seed_sequence_storage(db, post_id)
    unrelated = _seed_unrelated_storage(db, post_id)

    with (
        patch.object(workshop_service, "get_supabase_admin_client", return_value=db),
        patch.object(workshop_service, "_notify_telegram", new=AsyncMock()),
    ):
        await workshop_service._pause(session_before, substep, "Pausa de prueba")

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == [], f"Quedaron ficheros en Storage tras pausar: {remaining_own}"
    assert all(r["id"] != post_id for r in db.store["posts"])
    for path, content in unrelated.items():
        assert db.storage_files.get(path) == content


# ---------------------------------------------------------------------------
# (c) «Omitir» de una publicación con la hora pasada (`lp:{id}:sk`) tampoco deja ficheros
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_late_post_skip_cleans_all_story_storage_files() -> None:
    """Al pulsar «Omitir» (`lp:{id}:sk`) en Telegram sobre una secuencia en borrador con
    hora pasada, se eliminan la fila y todos los ficheros bajo `stories/{post_id}/`,
    sin tocar otras publicaciones ni otros usuarios."""
    post_id = 2704
    db = _ListableStorageDB(
        {
            "posts": [
                _sequence_post(post_id, user_id=USER_A, account_id=ACCOUNT_A, status="draft"),
                _sequence_post(post_id + 1, user_id=USER_A, account_id=ACCOUNT_A, status="draft"),
                _sequence_post(9999, user_id=USER_B, account_id=ACCOUNT_B, status="draft"),
            ],
            "instagram_accounts": [_account_row(ACCOUNT_A, USER_A)],
        }
    )
    _seed_sequence_storage(db, post_id)
    unrelated = _seed_unrelated_storage(db, post_id)

    svc = TelegramService()
    late_done = AsyncMock()
    http_client = MagicMock()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch.object(svc, "_late_done", new=late_done),
    ):
        await svc._handle_late_post(http_client, post_id, "sk", None, CHAT_ID, 42)

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == [], f"Quedaron ficheros en Storage tras lp:sk: {remaining_own}"
    assert all(r["id"] != post_id for r in db.store["posts"])
    for path, content in unrelated.items():
        assert db.storage_files.get(path) == content
    late_done.assert_awaited_once()


# ---------------------------------------------------------------------------
# (d) Si la publicación ya no está en borrador, no se borra ni la fila ni ningún fichero
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "non_draft_status", ["scheduled", "published", "sent_to_telegram", "failed"]
)
def test_workshop_delete_draft_posts_skips_non_draft_row_and_storage(
    non_draft_status: str,
) -> None:
    """Si la secuencia ya no está en `draft`, `_delete_draft_posts` no borra ni la fila
    ni ningún fichero de `stories/{post_id}/`."""
    post_id = 2705
    db = _ListableStorageDB(
        {
            "posts": [_sequence_post(post_id, status=non_draft_status)],
        }
    )
    seeded = _seed_sequence_storage(db, post_id)
    session = _stories_session("sess-nondraft-2705", [post_id], status="review")

    with patch.object(workshop_service, "get_supabase_admin_client", return_value=db):
        workshop_service._delete_draft_posts(session)

    assert any(r["id"] == post_id and r["status"] == non_draft_status for r in db.store["posts"])
    for path in seeded:
        assert path in db.storage_files, (
            f"Se borró indebidamente {path} con estado {non_draft_status}"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "non_draft_status", ["scheduled", "published", "sent_to_telegram", "failed"]
)
async def test_telegram_late_post_skip_skips_non_draft_row_and_storage(
    non_draft_status: str,
) -> None:
    """Si la secuencia ya no está en `draft`, `lp:{id}:sk` no borra ni la fila ni ningún
    fichero en `stories/{post_id}/`."""
    post_id = 2706
    db = _ListableStorageDB(
        {
            "posts": [_sequence_post(post_id, status=non_draft_status)],
            "instagram_accounts": [_account_row(ACCOUNT_A, USER_A)],
        }
    )
    seeded = _seed_sequence_storage(db, post_id)

    svc = TelegramService()
    late_done = AsyncMock()
    http_client = MagicMock()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch.object(svc, "_late_done", new=late_done),
    ):
        await svc._handle_late_post(http_client, post_id, "sk", None, CHAT_ID, 42)

    assert any(r["id"] == post_id and r["status"] == non_draft_status for r in db.store["posts"])
    for path in seeded:
        assert path in db.storage_files, (
            f"Se borró indebidamente {path} con estado {non_draft_status}"
        )


# ---------------------------------------------------------------------------
# (e) Si Storage falla, la fila se conserva y se puede reintentar; sin «borrado» falso
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fail_op", ["list", "remove"])
def test_workshop_storage_failure_preserves_row_and_allows_retry(fail_op: str) -> None:
    """Si Storage falla durante `_delete_draft_posts`, la fila en `posts` se conserva
    (como `delete_post`) para poder reintentar; al recuperarse Storage, el reintento
    borra ficheros y fila."""
    post_id = 2707
    db = _ListableStorageDB(
        {
            "posts": [_sequence_post(post_id, status="draft")],
        }
    )
    seeded = _seed_sequence_storage(db, post_id)
    if fail_op == "list":
        db.fail_storage_on_list = True
    else:
        db.fail_storage_on_remove = True
    session = _stories_session("sess-fail-2707", [post_id], status="review")

    with patch.object(workshop_service, "get_supabase_admin_client", return_value=db):
        with suppress(RuntimeError):
            workshop_service._delete_draft_posts(session)

    # La fila debe seguir en BD mientras Storage no haya borrado los ficheros
    assert any(r["id"] == post_id for r in db.store["posts"]), (
        "Se borró la fila en BD pese a fallar Storage"
    )
    for path in seeded:
        assert path in db.storage_files

    # Al recuperarse Storage, reintentar borra ficheros y fila
    db.fail_storage_on_list = False
    db.fail_storage_on_remove = False
    with patch.object(workshop_service, "get_supabase_admin_client", return_value=db):
        workshop_service._delete_draft_posts(session)

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == []
    assert all(r["id"] != post_id for r in db.store["posts"])


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_op", ["list", "remove"])
async def test_telegram_late_post_skip_storage_failure_preserves_row_and_no_false_deleted(
    fail_op: str,
) -> None:
    """Si Storage falla durante `lp:{id}:sk`, la fila se conserva, el usuario NO recibe
    un mensaje de borrado/omisión falso, y al reintentar cuando Storage responde se borra todo."""
    post_id = 2708
    db = _ListableStorageDB(
        {
            "posts": [_sequence_post(post_id, status="draft")],
            "instagram_accounts": [_account_row(ACCOUNT_A, USER_A)],
        }
    )
    seeded = _seed_sequence_storage(db, post_id)
    if fail_op == "list":
        db.fail_storage_on_list = True
    else:
        db.fail_storage_on_remove = True

    svc = TelegramService()
    late_done = AsyncMock()
    http_client = MagicMock()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch.object(svc, "_late_done", new=late_done),
    ):
        with suppress(RuntimeError):
            await svc._handle_late_post(http_client, post_id, "sk", None, CHAT_ID, 42)

    assert any(r["id"] == post_id for r in db.store["posts"]), (
        "Se borró la fila en BD pese a fallar Storage"
    )
    for path in seeded:
        assert path in db.storage_files

    for call in late_done.await_args_list:
        msg = " ".join(str(a) for a in call.args).lower()
        assert "borrador borrado" not in msg, f"Mensaje de borrado falso enviado al usuario: {msg}"
        assert "publicación omitida" not in msg, (
            f"Mensaje de omisión falso enviado al usuario: {msg}"
        )

    # Reintento tras recuperarse Storage
    db.fail_storage_on_list = False
    db.fail_storage_on_remove = False
    late_done.reset_mock()
    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch.object(svc, "_late_done", new=late_done),
    ):
        await svc._handle_late_post(http_client, post_id, "sk", None, CHAT_ID, 42)

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == []
    assert all(r["id"] != post_id for r in db.store["posts"])


# ---------------------------------------------------------------------------
# (f) Repetir la acción es idempotente y no da error
# ---------------------------------------------------------------------------


def test_workshop_delete_draft_posts_is_idempotent_on_repeat() -> None:
    """Repetir `_delete_draft_posts` sobre una sesión ya limpiada no da error y respeta
    ficheros de otras publicaciones."""
    post_id = 2709
    db = _ListableStorageDB(
        {
            "posts": [_sequence_post(post_id, status="draft")],
        }
    )
    _seed_sequence_storage(db, post_id)
    unrelated = _seed_unrelated_storage(db, post_id)
    session = _stories_session("sess-repeat-2709", [post_id], status="review")

    with patch.object(workshop_service, "get_supabase_admin_client", return_value=db):
        workshop_service._delete_draft_posts(session)
        workshop_service._delete_draft_posts(session)

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == []
    assert all(r["id"] != post_id for r in db.store["posts"])
    for path, content in unrelated.items():
        assert db.storage_files.get(path) == content


@pytest.mark.asyncio
async def test_telegram_late_post_skip_is_idempotent_on_repeat() -> None:
    """Repetir `lp:{id}:sk` sobre una secuencia ya omitida no da error y respeta ficheros
    de otras publicaciones."""
    post_id = 2710
    db = _ListableStorageDB(
        {
            "posts": [_sequence_post(post_id, status="draft")],
            "instagram_accounts": [_account_row(ACCOUNT_A, USER_A)],
        }
    )
    _seed_sequence_storage(db, post_id)
    unrelated = _seed_unrelated_storage(db, post_id)

    svc = TelegramService()
    late_done = AsyncMock()
    http_client = MagicMock()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch.object(svc, "_late_done", new=late_done),
    ):
        await svc._handle_late_post(http_client, post_id, "sk", None, CHAT_ID, 42)
        await svc._handle_late_post(http_client, post_id, "sk", None, CHAT_ID, 42)

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == []
    assert all(r["id"] != post_id for r in db.store["posts"])
    for path, content in unrelated.items():
        assert db.storage_files.get(path) == content
