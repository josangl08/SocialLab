"""Tests adversariales para limpieza completa en Storage al eliminar una secuencia (bloque 26.2b).

Contrato (AD-7 / `story-sequences` / tarea 26.2b):
- Eliminar una secuencia no deja ningún fichero suyo en Storage bajo `stories/{post_id}/`,
  aunque antes haya fallado un guardado o un borrado de ficheros (subdirectorios versionados
  huérfanos, ficheros sin referenciar en `content_structure`, o rutas planas heredadas).
- No borra ficheros de otras secuencias (`stories/{otro_id}/`, incluida colisión de prefijo
  `stories/{post_id}0/`).
- Aislamiento por `user_id`: otro usuario recibe 404 y no borra ningún fichero.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List
from unittest.mock import patch

from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.fake_supabase import FakeSupabase, _Query

OWNER = User(id="user-owner-262", email="owner262@example.com")
OTHER = User(id="user-other-262", email="other262@example.com")
ACCOUNT_ID = 12
STORAGE_PREFIX = "https://storage.test/posts/"


class _StorageCleanupQuery(_Query):
    def lt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self


class _ListableStorageDB(FakeSupabase):
    """FakeSupabase cuyo Storage soporta `list(path, options)` además de `remove`."""

    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.storage_files: Dict[str, bytes] = {}
        self.removed_paths: List[str] = []

    def table(self, name: str) -> _StorageCleanupQuery:
        return _StorageCleanupQuery(self.store, name)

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

            def list(self, path: str = "", options: dict | None = None) -> List[Dict[str, Any]]:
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
                        # Subcarpeta en Supabase Storage (id=None)
                        children.setdefault(name, {"name": name, "id": None})
                    else:
                        children[name] = {"name": name, "id": full}
                items = sorted(children.values(), key=lambda it: it["name"])
                opts = options or {}
                offset = int(opts.get("offset", 0))
                limit = int(opts.get("limit", 100))
                return items[offset : offset + limit]

            def remove(self, paths: List[str]):
                for p in paths:
                    db.removed_paths.append(p)
                    db.storage_files.pop(p, None)
                return {"removed": paths}

        class _Storage:
            def from_(self, _bucket: str):
                return _Bucket()

        return _Storage()


def _client(db: _ListableStorageDB, user: User = OWNER) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    return TestClient(app)


def _seq_row(
    post_id: int, frames: List[Dict[str, Any]], *, status: str = "draft"
) -> Dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "id": post_id,
        "user_id": OWNER.id,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Secuencia de prueba",
        "media_url": frames[0].get("rendered_url") if frames else None,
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
            "topic": "Limpieza de Storage",
            "delivery": "instagram",
            "frames": frames,
        },
    }


def test_delete_sequence_removes_orphaned_files_from_failed_saves_and_deletions() -> None:
    """Al eliminar una secuencia se borran TODOS los ficheros bajo `stories/{post_id}/`,
    incluidas versiones huérfanas de guardados o borrados fallidos anteriores,
    sin tocar ficheros de otras secuencias (ni siquiera con prefijo numérico compartido)."""
    post_id = 801
    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Primera pantalla vigente",
            "media_type": "image",
            "source_path": f"stories/{post_id}/v2/1_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v2/1.jpg?v=2",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "cta",
            "text": "Segunda pantalla vigente",
            "media_type": "image",
            "source_path": f"stories/{post_id}/v2/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v2/2.jpg?v=2",
            "state": "pending",
        },
    ]
    db = _ListableStorageDB(
        {
            "posts": [_seq_row(post_id, frames)],
            "scheduled_jobs": [],
        }
    )

    # Ficheros actuales referenciados en la fila
    db.storage_files[f"stories/{post_id}/v2/1_src.jpg"] = b"src-v2-1"
    db.storage_files[f"stories/{post_id}/v2/1.jpg"] = b"ren-v2-1"
    db.storage_files[f"stories/{post_id}/v2/2_src.jpg"] = b"src-v2-2"
    db.storage_files[f"stories/{post_id}/v2/2.jpg"] = b"ren-v2-2"

    # Ficheros huérfanos de una versión anterior cuyo borrado falló
    db.storage_files[f"stories/{post_id}/v1/1_src.jpg"] = b"orphan-v1-src"
    db.storage_files[f"stories/{post_id}/v1/1.jpg"] = b"orphan-v1-ren"

    # Ficheros huérfanos de una subida de vídeo cuyo guardado en BD falló antes de referenciarlos
    db.storage_files[f"stories/{post_id}/v3-aborted/2.mp4"] = b"orphan-v3-mp4"
    db.storage_files[f"stories/{post_id}/v3-aborted/2_cover.jpg"] = b"orphan-v3-cover"

    # Fichero heredado en ruta plana
    db.storage_files[f"stories/{post_id}/1.jpg"] = b"legacy-flat"

    # Ficheros de OTRAS secuencias (incluyendo colisión de prefijo 8010) que NO deben tocarse
    other_seq_file = "stories/802/v1/1.jpg"
    prefix_collision_file = "stories/8010/v1/1.jpg"
    db.storage_files[other_seq_file] = b"other-seq"
    db.storage_files[prefix_collision_file] = b"prefix-collision"

    client = _client(db)
    with patch("routes.posts_routes.admin_supabase", db):
        resp = client.delete(f"/api/posts/{post_id}")

    assert resp.status_code in (200, 204), resp.text

    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == [], f"Quedaron ficheros huérfanos en Storage: {remaining_own}"
    assert db.storage_files.get(other_seq_file) == b"other-seq"
    assert db.storage_files.get(prefix_collision_file) == b"prefix-collision"


def test_delete_sequence_without_referenced_paths_still_cleans_storage_folder() -> None:
    """Si una secuencia tiene pantallas sin URLs/rutas (p. ej. todas las subidas fallaron al guardar),
    eliminarla borra igualmente todo lo que quedó bajo `stories/{post_id}/`."""
    post_id = 805
    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Sin guardar",
            "media_type": None,
            "rendered_url": None,
            "state": "pending",
        },
        {
            "index": 2,
            "role": "cta",
            "text": "Sin guardar 2",
            "media_type": None,
            "rendered_url": None,
            "state": "pending",
        },
    ]
    db = _ListableStorageDB(
        {
            "posts": [_seq_row(post_id, frames)],
            "scheduled_jobs": [],
        }
    )
    db.storage_files[f"stories/{post_id}/aborted-run/1_src.jpg"] = b"aborted-src"
    db.storage_files[f"stories/{post_id}/aborted-run/1.jpg"] = b"aborted-ren"

    client = _client(db)
    with patch("routes.posts_routes.admin_supabase", db):
        resp = client.delete(f"/api/posts/{post_id}")

    assert resp.status_code in (200, 204), resp.text
    remaining_own = [p for p in db.storage_files if p.startswith(f"stories/{post_id}/")]
    assert remaining_own == [], f"Quedaron ficheros en Storage: {remaining_own}"


def test_delete_sequence_by_other_user_returns_404_and_keeps_storage_files() -> None:
    """Aislamiento por user_id: otro usuario no puede eliminar la secuencia ni borrar sus ficheros."""
    post_id = 809
    frames = [
        {
            "index": 1,
            "role": "hook",
            "text": "Propia",
            "media_type": "image",
            "source_path": f"stories/{post_id}/v1/1_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v1/1.jpg",
            "state": "pending",
        },
        {
            "index": 2,
            "role": "cta",
            "text": "Propia 2",
            "media_type": "image",
            "source_path": f"stories/{post_id}/v1/2_src.jpg",
            "rendered_url": f"{STORAGE_PREFIX}stories/{post_id}/v1/2.jpg",
            "state": "pending",
        },
    ]
    db = _ListableStorageDB(
        {
            "posts": [_seq_row(post_id, frames)],
            "scheduled_jobs": [],
        }
    )
    db.storage_files[f"stories/{post_id}/v1/1.jpg"] = b"keep-1"
    db.storage_files[f"stories/{post_id}/orphan/old.jpg"] = b"keep-orphan"

    client = _client(db, user=OTHER)
    with patch("routes.posts_routes.admin_supabase", db):
        resp = client.delete(f"/api/posts/{post_id}")

    assert resp.status_code == 404
    assert f"stories/{post_id}/v1/1.jpg" in db.storage_files
    assert f"stories/{post_id}/orphan/old.jpg" in db.storage_files
