"""Tests adversariales para paginación (>1000 filas, límite PostgREST) en la
limpieza de miniaturas huérfanas (`cleanup_orphan_thumbnails` / `_cleanup`).

Usa un doble de Supabase basado en `FakeSupabase` que recorta cualquier `select`
a 1000 filas por llamada (igual que PostgREST en producción), de modo que una
consulta sin paginar ni trocear pierda posts vigentes y borre sus fotos.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from services.thumbnail_store import cleanup_orphan_thumbnails
from tests.fake_supabase import FakeSupabase, _Query

USER_A = "u-page-a"
USER_B = "u-page-b"
PUBLIC = "https://p.supabase.co/storage/v1/object/public/thumbnails"
POSTGREST_MAX_ROWS = 1000
OLD = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()


class _IndexedFakeBucket:
    """Bucket de Storage en memoria indexado por carpeta para tests con >1000 posts."""

    def __init__(self) -> None:
        self.objects: dict[str, dict] = {}
        self._children: dict[str, dict[str, dict]] = defaultdict(dict)
        self.removed: list[str] = []

    def _index(self, path: str, created_at: str) -> None:
        parts = path.split("/")
        for depth in range(len(parts) - 1):
            parent = "/".join(parts[:depth])
            self._children[parent][parts[depth]] = {"name": parts[depth], "id": None}
        leaf_parent = "/".join(parts[:-1])
        self._children[leaf_parent][parts[-1]] = {
            "name": parts[-1],
            "id": path,
            "created_at": created_at,
        }

    def put(self, path: str, created_at: str) -> None:
        self.objects[path] = {"data": b"x", "options": {}, "created_at": created_at}
        self._index(path, created_at)

    def put_old(self, path: str) -> None:
        self.put(path, OLD)

    def put_recent(self, path: str) -> None:
        self.put(path, datetime.now(timezone.utc).isoformat())

    def get_public_url(self, path: str) -> str:
        return f"{PUBLIC}/{path}"

    def list(self, path: str, options: dict) -> list[dict]:
        items = sorted(self._children.get(path, {}).values(), key=lambda item: item["name"])
        offset = options["offset"]
        return items[offset : offset + options["limit"]]

    def remove(self, paths: list[str]) -> None:
        self.removed.extend(paths)
        for path in paths:
            self.objects.pop(path, None)
            parts = path.split("/")
            leaf_parent = "/".join(parts[:-1])
            self._children.get(leaf_parent, {}).pop(parts[-1], None)


class _CappedQuery(_Query):
    def range(self, start: int, end: int):
        self._range = (start, end)
        return self

    def execute(self):
        resp = super().execute()
        if self.op == "select" and isinstance(resp.data, list):
            rng = getattr(self, "_range", None)
            if rng is not None:
                start, end = rng
                resp.data = resp.data[start : end + 1]
            if len(resp.data) > POSTGREST_MAX_ROWS:
                resp.data = resp.data[:POSTGREST_MAX_ROWS]
        return resp


class _CappedAdminFake(FakeSupabase):
    """FakeSupabase con tope duro de 1000 filas por SELECT y bucket en memoria."""

    def __init__(self, posts: list[dict]) -> None:
        super().__init__({"posts": posts})
        self.bucket = _IndexedFakeBucket()
        self.storage = SimpleNamespace(from_=lambda _: self.bucket)

    def table(self, name: str) -> _CappedQuery:
        return _CappedQuery(self.store, name)


def _seed_post(
    posts: list[dict],
    bucket: _IndexedFakeBucket,
    user_id: str,
    post_id: int,
    *,
    key: str = "keep",
    carousel_children: list[dict] | None = None,
) -> str:
    base = f"{PUBLIC}/{user_id}/{post_id}/{key}"
    posts.append(
        {
            "id": post_id,
            "user_id": user_id,
            "thumbnail_url_base": base,
            "carousel_children": carousel_children,
        }
    )
    path = f"{user_id}/{post_id}/{key}_160.webp"
    bucket.put_old(path)
    return path


def _make_admin(posts: list[dict], bucket: _IndexedFakeBucket) -> _CappedAdminFake:
    admin = _CappedAdminFake(posts)
    admin.bucket = bucket
    admin.storage = SimpleNamespace(from_=lambda _: bucket)
    return admin


def test_cleanup_keeps_all_current_thumbnails_with_more_than_1000_posts():
    """Con 1250 posts (huecos de id incluidos), ninguna foto vigente se borra y las viejas sí."""
    bucket = _IndexedFakeBucket()
    posts: list[dict] = []
    kept: set[str] = set()

    post_ids = [10 + i * 2 for i in range(1250)]
    for pid in post_ids:
        kept.add(_seed_post(posts, bucket, USER_A, pid))

    stale_paths = [
        f"{USER_A}/{post_ids[0]}/old_160.webp",
        f"{USER_A}/{post_ids[999]}/old_160.webp",
        f"{USER_A}/{post_ids[1000]}/old_160.webp",
        f"{USER_A}/{post_ids[-1]}/old_160.webp",
        f"{USER_A}/99999/gone_160.webp",  # post borrado
    ]
    for path in stale_paths:
        bucket.put_old(path)

    admin = _make_admin(posts, bucket)
    with patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin):
        first_removed = cleanup_orphan_thumbnails()
        second_removed = cleanup_orphan_thumbnails()

    assert set(bucket.objects) == kept
    assert first_removed == len(stale_paths)
    assert second_removed == 0


def test_cleanup_boundary_1001_posts_keeps_current_and_carousel_children():
    """Frontera exacta de 1001 posts: el post 1001 conserva su miniatura y sus láminas vigentes."""
    bucket = _IndexedFakeBucket()
    posts: list[dict] = []
    kept: set[str] = set()

    for pid in range(1, 1002):
        children = None
        if pid in (1, 1001):
            c_dir = f"{USER_A}/{pid}/children"
            children = [{"thumbnail_base": f"{PUBLIC}/{c_dir}/c_keep", "media_type": "IMAGE"}]
            kept_child = f"{c_dir}/c_keep_160.webp"
            bucket.put_old(kept_child)
            kept.add(kept_child)
            bucket.put_old(f"{c_dir}/c_old_160.webp")
        kept.add(_seed_post(posts, bucket, USER_A, pid, carousel_children=children))

    admin = _make_admin(posts, bucket)
    with patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin):
        first_removed = cleanup_orphan_thumbnails()
        second_removed = cleanup_orphan_thumbnails()

    assert f"{USER_A}/1001/keep_160.webp" in bucket.objects
    assert f"{USER_A}/1001/children/c_keep_160.webp" in bucket.objects
    assert set(bucket.objects) == kept
    assert first_removed == 2
    assert second_removed == 0


def test_cleanup_respects_user_isolation_beyond_1000_posts():
    """Con >1000 posts de USER_A, un post de USER_B bajo la carpeta de USER_A se elimina sin tocar USER_B."""
    bucket = _IndexedFakeBucket()
    posts: list[dict] = []
    kept: set[str] = set()

    for pid in range(1, 1006):
        kept.add(_seed_post(posts, bucket, USER_A, pid))

    kept.add(_seed_post(posts, bucket, USER_B, 5000))
    foreign = f"{USER_A}/5000/foreign_160.webp"
    bucket.put_old(foreign)

    admin = _make_admin(posts, bucket)
    with patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin):
        removed = cleanup_orphan_thumbnails()

    assert removed == 1
    assert foreign not in bucket.objects
    assert f"{USER_B}/5000/keep_160.webp" in bucket.objects
    assert set(bucket.objects) == kept


def test_cleanup_keeps_valid_thumbnails_beyond_1000_posts_with_recent_object_grace():
    """Objetos recientes (<10 min) en un post >1000 no se borran ni provocan falsos borrados."""
    bucket = _IndexedFakeBucket()
    posts: list[dict] = []
    kept: set[str] = set()

    for pid in range(1, 1051):
        kept.add(_seed_post(posts, bucket, USER_A, pid))

    recent = f"{USER_A}/1050/inprogress_160.webp"
    bucket.put_recent(recent)
    kept.add(recent)

    admin = _make_admin(posts, bucket)
    with patch("services.thumbnail_store.get_supabase_admin_client", return_value=admin):
        removed = cleanup_orphan_thumbnails()

    assert removed == 0
    assert set(bucket.objects) == kept
