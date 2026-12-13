"""Tests adversariales para escrituras de Storage por service-role y migración 053."""

import io
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import database.supabase_client as supabase_client
from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase


def _make_large_png_bytes() -> bytes:
    img = Image.new("RGBA", (400, 400), (10, 20, 30, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


LARGE_PNG = _make_large_png_bytes()


class _RecordingBucket:
    def __init__(self, bucket_name: str, calls: list, fail_upload: bool = False):
        self._bucket = bucket_name
        self._calls = calls
        self._fail_upload = fail_upload

    def upload(self, path, data, opts=None):
        self._calls.append(("upload", self._bucket, path))
        if self._fail_upload:
            raise RuntimeError("already exists")
        return {"Key": path}

    def update(self, path, data, opts=None):
        self._calls.append(("update", self._bucket, path))
        return {"Key": path}

    def get_public_url(self, path):
        self._calls.append(("get_public_url", self._bucket, path))
        return f"https://admin.storage.test/{self._bucket}/{path}"

    def remove(self, paths):
        self._calls.append(("remove", self._bucket, list(paths)))
        return []


class _RecordingStorage:
    def __init__(self, fail_upload: bool = False):
        self.calls: list = []
        self._fail_upload = fail_upload

    def from_(self, bucket: str):
        return _RecordingBucket(bucket, self.calls, fail_upload=self._fail_upload)


class _ForbiddenStorage:
    def from_(self, bucket: str):
        raise AssertionError(
            f"El cliente del usuario no debe escribir/acceder a Storage ({bucket}); usar service-role"
        )


class _UserFakeSupabase(FakeSupabase):
    def __init__(self, tables):
        super().__init__(tables)
        self.storage = _ForbiddenStorage()


class _AdminFakeSupabase(FakeSupabase):
    def __init__(self, tables=None, fail_upload: bool = False):
        super().__init__(tables or {})
        self.storage = _RecordingStorage(fail_upload=fail_upload)


def test_upload_template_image_uses_admin_storage_and_user_db(monkeypatch):
    user_db = _UserFakeSupabase(
        {
            "templates": [{"id": 1, "user_id": USER_ID, "name": "t1.png", "image_url": None}],
        }
    )
    admin_db = _AdminFakeSupabase()

    monkeypatch.setattr(supabase_client, "_supabase_admin_client", admin_db)

    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, email="owner@example.com")
    app.dependency_overrides[get_user_supabase_client] = lambda: user_db

    try:
        client = TestClient(app)
        resp = client.post(
            "/templates/1/upload-image",
            files={"file": ("tpl.png", LARGE_PNG, "image/png")},
        )
    finally:
        if prev_user is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = prev_user
        if prev_db is None:
            app.dependency_overrides.pop(get_user_supabase_client, None)
        else:
            app.dependency_overrides[get_user_supabase_client] = prev_db

    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    expected_path = f"templates/{USER_ID}/1.png"
    assert ("upload", "templates", expected_path) in admin_db.storage.calls
    assert ("get_public_url", "templates", expected_path) in admin_db.storage.calls
    assert user_db.store["templates"][0]["image_url"] == body["image_url"]


def test_upload_template_image_foreign_template_returns_404_without_storage_write(monkeypatch):
    user_db = _UserFakeSupabase(
        {
            "templates": [
                {"id": 99, "user_id": "other-user-id", "name": "ajeno.png", "image_url": None}
            ],
        }
    )
    admin_db = _AdminFakeSupabase()

    monkeypatch.setattr(supabase_client, "_supabase_admin_client", admin_db)

    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = lambda: User(
        id=USER_ID, email="attacker@example.com"
    )
    app.dependency_overrides[get_user_supabase_client] = lambda: user_db

    try:
        client = TestClient(app)
        resp = client.post(
            "/templates/99/upload-image",
            files={"file": ("hack.png", LARGE_PNG, "image/png")},
        )
    finally:
        if prev_user is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = prev_user
        if prev_db is None:
            app.dependency_overrides.pop(get_user_supabase_client, None)
        else:
            app.dependency_overrides[get_user_supabase_client] = prev_db

    assert resp.status_code == 404
    assert admin_db.storage.calls == []
    assert user_db.store["templates"][0]["image_url"] is None


def test_template_sync_service_uses_admin_storage_and_injected_table_client(monkeypatch):
    from services.template_sync import TemplateSyncService

    user_db = _UserFakeSupabase({"templates": []})
    admin_db = _AdminFakeSupabase()
    monkeypatch.setattr(supabase_client, "_supabase_admin_client", admin_db)

    fake_drive = MagicMock()

    def _download(file_id, tmp_path):
        Path(tmp_path).write_bytes(LARGE_PNG)

    fake_drive.download_file.side_effect = _download

    with patch("services.template_sync.get_drive_connector", return_value=fake_drive):
        svc = TemplateSyncService(supabase_client=user_db)
        res = svc._sync_single_template(
            {"id": "drv-1", "name": "card.png", "mimeType": "image/png"},
            USER_ID,
        )

    assert res["success"] is True
    assert ("upload", "templates", f"{USER_ID}/card.png") in admin_db.storage.calls
    assert ("get_public_url", "templates", f"{USER_ID}/card.png") in admin_db.storage.calls
    assert len(user_db.store["templates"]) == 1
    assert user_db.store["templates"][0]["user_id"] == USER_ID

    # Fallback a update cuando upload lanza excepción también debe ir por admin
    admin_db_retry = _AdminFakeSupabase(fail_upload=True)
    monkeypatch.setattr(supabase_client, "_supabase_admin_client", admin_db_retry)
    with patch("services.template_sync.get_drive_connector", return_value=fake_drive):
        svc_retry = TemplateSyncService(supabase_client=user_db)
        res_retry = svc_retry._sync_single_template(
            {"id": "drv-1", "name": "card.png", "mimeType": "image/png"},
            USER_ID,
        )

    assert res_retry["success"] is True
    assert ("update", "templates", f"{USER_ID}/card.png") in admin_db_retry.storage.calls
    assert ("get_public_url", "templates", f"{USER_ID}/card.png") in admin_db_retry.storage.calls

    # Borrado de storage también usa admin y tabla del cliente inyectado
    deleted = svc_retry.delete_template_from_storage(1, USER_ID)
    assert deleted is True
    assert ("remove", "templates", [f"{USER_ID}/card.png"]) in admin_db_retry.storage.calls


def test_migration_053_drops_write_policies_keeps_public_select_and_fixes_search_path():
    migration_path = (
        Path(__file__).resolve().parents[1] / "migrations" / "053_seguridad_storage_search_path.sql"
    )
    assert migration_path.exists(), (
        "Debe existir backend/migrations/053_seguridad_storage_search_path.sql"
    )

    full_sql = migration_path.read_text(encoding="utf-8")
    assert "-- DOWN" in full_sql, "La migración debe incluir sección -- DOWN"
    up_sql = full_sql.split("-- DOWN", 1)[0]

    expected_dropped_policies = [
        "Usuarios autenticados pueden subir a posts",
        "Usuarios autenticados pueden actualizar en posts",
        "Usuarios autenticados pueden eliminar en posts",
        "Allow authenticated uploads to templates wrvard_0",
        "Allow authenticated update to templates",
        "Allow authenticated delete from templates",
    ]
    for policy in expected_dropped_policies:
        pattern = rf'DROP\s+POLICY\s+IF\s+EXISTS\s+"{re.escape(policy)}"\s+ON\s+storage\.objects'
        assert re.search(pattern, up_sql, re.IGNORECASE), (
            f"Falta DROP POLICY IF EXISTS para: {policy}"
        )

    # No debe eliminar las políticas públicas SELECT
    for public_select in (
        "Todos pueden leer archivos de posts",
        "Allow public read access to templates",
    ):
        assert not re.search(
            rf'DROP\s+POLICY[^;]*"{re.escape(public_select)}"',
            up_sql,
            re.IGNORECASE,
        ), f"No debe eliminar la política SELECT pública: {public_select}"

    # Bloque DO de verificación
    assert re.search(r"\bDO\s*\$\$.*RAISE\s+EXCEPTION.*\$\$", up_sql, re.IGNORECASE | re.DOTALL), (
        "La migración debe incluir un bloque DO $$ ... RAISE EXCEPTION ... $$ de verificación"
    )

    # 4 funciones trigger con search_path = ''
    for fn_name in (
        "update_updated_at_column",
        "calculate_engagement_rate",
        "update_scheduled_jobs_updated_at",
        "posts_invalidate_thumbnail",
    ):
        fn_pattern = rf"ALTER\s+FUNCTION\s+public\.{fn_name}\(\)\s+SET\s+search_path\s*=\s*''"
        assert re.search(fn_pattern, up_sql, re.IGNORECASE), (
            f"Falta SET search_path = '' para {fn_name}"
        )
