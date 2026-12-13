"""
Tests adversariales desde spec (`specs/instagram-account-management/spec.md` y
`specs/instagram-account-connection/spec.md`) para el ciclo de vida de cuentas:
- Bloque 1: Desconexión (Account Disconnection), listado y estado.
- Bloque 2: Resumen y eliminación (Account Deletion).
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from apscheduler.jobstores.base import JobLookupError
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
import database.supabase_client as supabase_client_mod
from main import app
from models.schemas import User
from services.scheduler.post_scheduler import PostScheduler, publish_post_job
from tests.fake_supabase import FakeSupabase

USER_A = "user-lifecycle-a"
USER_B = "user-lifecycle-b"


@pytest.fixture
def client_user_a():
    orig = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_A, email="a@example.com")
    try:
        yield TestClient(app)
    finally:
        if orig is not None:
            app.dependency_overrides[get_current_user] = orig
        else:
            app.dependency_overrides.pop(get_current_user, None)


def _patch_admin_db(db: FakeSupabase):
    return (
        patch("routes.instagram_routes.admin_supabase", db),
        patch.object(supabase_client_mod, "_supabase_admin_client", db),
    )


def _account_row(
    account_id: int,
    user_id: str = USER_A,
    *,
    is_active: bool | None = True,
    token_invalid: bool = False,
    token: str = "enc:long-token",
    telegram_chat_id: str | None = "chat-111",
    drive_folder_id: str | None = "drive-folder-1",
    days_until_expiry: int = 30,
) -> dict:
    return {
        "id": account_id,
        "user_id": user_id,
        "instagram_business_account_id": f"ig-biz-{account_id}",
        "username": f"user_{account_id}",
        "account_name": f"Cuenta {account_id}",
        "followers_count": 1200,
        "profile_picture_url": f"https://img.example.com/{account_id}.jpg",
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=days_until_expiry)).isoformat(),
        "is_active": is_active,
        "token_invalid": token_invalid,
        "long_lived_access_token": token,
        "telegram_chat_id": telegram_chat_id,
        "telegram_link_token": "link-tok-1" if telegram_chat_id else None,
        "telegram_link_token_expires_at": (
            (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
            if telegram_chat_id
            else None
        ),
        "telegram_settings": {"daily_briefing": True},
        "drive_folder_id": drive_folder_id,
        "login_type": "facebook",
        "sector": "cerámica",
        "primary_timezone": "Europe/Madrid",
        "secondary_timezone": None,
        "detected_timezone": None,
    }


# ===========================================================================
# Bloque 1: Account Disconnection, listado y estado
# ===========================================================================


def test_disconnect_preserves_posts_and_config_clears_auth_telegram_drive_and_reverts_scheduled(
    client_user_a, monkeypatch
):
    """Desconectar desactiva la cuenta, limpia token/Telegram/Drive, devuelve programados a borrador
    (incluso en modo pasivo) y publish_post_job ya no los publica después."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    db = FakeSupabase(
        {
            "instagram_accounts": [
                _account_row(
                    1, USER_A, is_active=True, telegram_chat_id="chat-1", drive_folder_id="folder-1"
                ),
                _account_row(
                    2, USER_A, is_active=True, telegram_chat_id="chat-2", drive_folder_id="folder-2"
                ),
            ],
            "posts": [
                {
                    "id": 101,
                    "user_id": USER_A,
                    "instagram_account_id": 1,
                    "status": "published",
                    "content": "Publicado",
                    "media_url": "https://cdn.example.com/101.jpg",
                    "post_type": "post",
                },
                {
                    "id": 102,
                    "user_id": USER_A,
                    "instagram_account_id": 1,
                    "status": "draft",
                    "content": "Borrador",
                    "media_url": "https://cdn.example.com/102.jpg",
                    "post_type": "post",
                },
                {
                    "id": 103,
                    "user_id": USER_A,
                    "instagram_account_id": 1,
                    "status": "scheduled",
                    "content": "Programado 1",
                    "media_url": "https://cdn.example.com/103.jpg",
                    "post_type": "post",
                },
                {
                    "id": 104,
                    "user_id": USER_A,
                    "instagram_account_id": 1,
                    "status": "scheduled",
                    "content": "Programado 2",
                    "media_url": "https://cdn.example.com/104.jpg",
                    "post_type": "post",
                },
                {
                    "id": 201,
                    "user_id": USER_A,
                    "instagram_account_id": 2,
                    "status": "scheduled",
                    "content": "Otra cuenta",
                    "media_url": "https://cdn.example.com/201.jpg",
                    "post_type": "post",
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 103, "job_id": "post_103", "status": "pending"},
                {"id": 2, "post_id": 104, "job_id": "post_104", "status": "pending"},
                {"id": 3, "post_id": 201, "job_id": "post_201", "status": "pending"},
            ],
            "drive_watch_channels": [
                {"id": 1, "account_id": 1, "channel_id": "ch-1"},
                {"id": 2, "account_id": 2, "channel_id": "ch-2"},
            ],
            "content_proposals": [],
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        response = client_user_a.delete("/instagram/accounts/1/connection")

    assert response.status_code == 200
    assert response.json() == {"data": {"cancelled_posts": 2, "not_cancelled_posts": 0}}

    acc1 = next(a for a in db.store["instagram_accounts"] if a["id"] == 1)
    assert acc1["is_active"] is False
    assert acc1["token_invalid"] is True
    assert acc1["long_lived_access_token"] == ""
    assert acc1["telegram_chat_id"] is None
    assert acc1["telegram_link_token"] is None
    assert acc1["telegram_link_token_expires_at"] is None
    # Configuración conservada
    assert acc1["telegram_settings"] == {"daily_briefing": True}
    assert acc1["drive_folder_id"] == "folder-1"

    # Todos los posts de la cuenta 1 siguen existiendo
    acc1_posts = {p["id"]: p for p in db.store["posts"] if p["instagram_account_id"] == 1}
    assert set(acc1_posts.keys()) == {101, 102, 103, 104}
    assert acc1_posts[101]["status"] == "published"
    assert acc1_posts[102]["status"] == "draft"
    assert acc1_posts[103]["status"] == "draft"
    assert acc1_posts[104]["status"] == "draft"

    # scheduled_jobs cancelados para cuenta 1; cuenta 2 intacta
    jobs_by_id = {j["job_id"]: j for j in db.store["scheduled_jobs"]}
    assert jobs_by_id["post_103"]["status"] == "cancelled"
    assert jobs_by_id["post_104"]["status"] == "cancelled"
    assert jobs_by_id["post_201"]["status"] == "pending"

    # Drive watch channels borrados solo para cuenta 1
    assert [c["account_id"] for c in db.store["drive_watch_channels"]] == [2]
    acc2 = next(a for a in db.store["instagram_accounts"] if a["id"] == 2)
    assert acc2["is_active"] is True
    assert acc2["telegram_chat_id"] == "chat-2"

    # Garantía real (decisión 4): incluso si quedó el job pendiente en modo pasivo,
    # ejecutar publish_post_job sobre 103 NO publica.
    publisher = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()
    with (
        patch.object(supabase_client_mod, "_supabase_admin_client", db),
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        patch("services.post_cleanup.PostCleanupService"),
    ):
        publish_post_job(103)

    publisher.publish_post.assert_not_called()
    assert acc1_posts[103]["status"] == "draft"


def test_disconnect_does_not_cancel_running_post_and_counts_not_cancelled(
    client_user_a, monkeypatch
):
    """Un post en publicación (running) no se cancela y suma en not_cancelled_posts."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    db = FakeSupabase(
        {
            "instagram_accounts": [_account_row(1, USER_A, is_active=True)],
            "posts": [
                {
                    "id": 101,
                    "user_id": USER_A,
                    "instagram_account_id": 1,
                    "status": "scheduled",
                    "content": "Pendiente",
                },
                {
                    "id": 102,
                    "user_id": USER_A,
                    "instagram_account_id": 1,
                    "status": "scheduled",
                    "content": "Publicándose",
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 101, "job_id": "post_101", "status": "pending"},
                {"id": 2, "post_id": 102, "job_id": "post_102", "status": "running"},
            ],
            "drive_watch_channels": [],
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        response = client_user_a.delete("/instagram/accounts/1/connection")

    assert response.status_code == 200
    assert response.json() == {"data": {"cancelled_posts": 1, "not_cancelled_posts": 1}}

    posts_by_id = {p["id"]: p for p in db.store["posts"]}
    assert posts_by_id[101]["status"] == "draft"
    assert posts_by_id[102]["status"] == "scheduled"


def test_disconnect_is_idempotent_returns_200_twice(client_user_a, monkeypatch):
    """Desconectar dos veces seguidas devuelve 200 y deja exactamente el mismo estado."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    db = FakeSupabase(
        {
            "instagram_accounts": [_account_row(1, USER_A, is_active=True)],
            "posts": [
                {
                    "id": 101,
                    "user_id": USER_A,
                    "instagram_account_id": 1,
                    "status": "scheduled",
                    "content": "P1",
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 101, "job_id": "post_101", "status": "pending"},
            ],
            "drive_watch_channels": [{"id": 1, "account_id": 1, "channel_id": "ch-1"}],
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        first = client_user_a.delete("/instagram/accounts/1/connection")
        snapshot_after_first = dict(db.store["instagram_accounts"][0])
        second = client_user_a.delete("/instagram/accounts/1/connection")

    assert first.status_code == 200
    assert first.json() == {"data": {"cancelled_posts": 1, "not_cancelled_posts": 0}}
    assert second.status_code == 200
    assert second.json() == {"data": {"cancelled_posts": 0, "not_cancelled_posts": 0}}
    assert db.store["instagram_accounts"][0] == snapshot_after_first
    assert len(db.store["posts"]) == 1


def test_disconnect_other_users_account_returns_404_and_modifies_nothing(
    client_user_a, monkeypatch
):
    """Un usuario no puede desconectar la cuenta de otro usuario."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    db = FakeSupabase(
        {
            "instagram_accounts": [
                _account_row(
                    99, USER_B, is_active=True, telegram_chat_id="chat-b", drive_folder_id="dir-b"
                )
            ],
            "posts": [
                {
                    "id": 901,
                    "user_id": USER_B,
                    "instagram_account_id": 99,
                    "status": "scheduled",
                    "content": "Post ajeno",
                }
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 901, "job_id": "post_901", "status": "pending"},
            ],
            "drive_watch_channels": [{"id": 1, "account_id": 99, "channel_id": "ch-b"}],
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        response = client_user_a.delete("/instagram/accounts/99/connection")

    assert response.status_code == 404
    assert response.json()["detail"] == "Cuenta no encontrada"
    acc = db.store["instagram_accounts"][0]
    assert acc["is_active"] is True
    assert acc["telegram_chat_id"] == "chat-b"
    assert db.store["posts"][0]["status"] == "scheduled"
    assert len(db.store["drive_watch_channels"]) == 1


def test_cancel_scheduled_post_tolerates_missing_apscheduler_job_job_lookup_error():
    """Si el job no está en APScheduler (JobLookupError), cancel_scheduled_post igualmente
    marca scheduled_jobs como cancelled y devuelve el post a borrador."""
    db = FakeSupabase(
        {
            "posts": [{"id": 101, "status": "scheduled"}],
            "scheduled_jobs": [
                {"id": 1, "post_id": 101, "job_id": "post_101", "status": "pending"}
            ],
        }
    )
    scheduler = object.__new__(PostScheduler)
    scheduler._initialized = True
    scheduler.supabase = db
    scheduler.publisher = MagicMock()
    scheduler.scheduler = MagicMock()
    scheduler.scheduler.remove_job.side_effect = JobLookupError("post_101")

    result = scheduler.cancel_scheduled_post(101)

    assert result is True
    assert db.store["posts"][0]["status"] == "draft"
    assert db.store["scheduled_jobs"][0]["status"] == "cancelled"


def test_get_instagram_accounts_excludes_inactive_unless_include_inactive_true(client_user_a):
    """GET /instagram/accounts excluye is_active=false por defecto; con ?include_inactive=true
    devuelve todas las cuentas del usuario (y null cuenta como activa)."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                _account_row(1, USER_A, is_active=True),
                _account_row(2, USER_A, is_active=None),
                _account_row(3, USER_A, is_active=False),
                _account_row(4, USER_B, is_active=True),
            ]
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        default_res = client_user_a.get("/instagram/accounts")
        false_res = client_user_a.get("/instagram/accounts?include_inactive=false")
        all_res = client_user_a.get("/instagram/accounts?include_inactive=true")

    assert default_res.status_code == 200
    assert [a["id"] for a in default_res.json()] == [1, 2]
    assert false_res.status_code == 200
    assert [a["id"] for a in false_res.json()] == [1, 2]
    assert all_res.status_code == 200
    assert [a["id"] for a in all_res.json()] == [1, 2, 3]


def test_instagram_status_marks_disconnected_account_connected_false(client_user_a):
    """GET /instagram/status devuelve connected=False si is_active es False aunque expires_at sea futuro."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                _account_row(1, USER_A, is_active=True, days_until_expiry=30),
                _account_row(2, USER_A, is_active=False, days_until_expiry=30),
                _account_row(3, USER_A, is_active=None, days_until_expiry=30),
            ]
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2, patch("routes.instagram_routes.get_supabase_admin_client", return_value=db):
        res = client_user_a.get("/instagram/status")

    assert res.status_code == 200
    by_id = {a["id"]: a for a in res.json()}
    assert by_id[1]["connected"] is True
    assert by_id[2]["connected"] is False
    assert by_id[3]["connected"] is True


# ===========================================================================
# Bloque 2: Account Deletion y resumen
# ===========================================================================


def test_delete_active_account_returns_409_account_active_and_preserves_data(
    client_user_a, monkeypatch
):
    """Eliminar una cuenta activa (is_active=True o is_active=None) devuelve 409 con
    code=ACCOUNT_ACTIVE y no borra la cuenta ni sus posts."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    db = FakeSupabase(
        {
            "instagram_accounts": [
                _account_row(1, USER_A, is_active=True),
                _account_row(2, USER_A, is_active=None),
            ],
            "posts": [
                {"id": 101, "user_id": USER_A, "instagram_account_id": 1, "status": "published"},
                {"id": 201, "user_id": USER_A, "instagram_account_id": 2, "status": "draft"},
            ],
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        res1 = client_user_a.delete("/instagram/accounts/1")
        res2 = client_user_a.delete("/instagram/accounts/2")

    for res in (res1, res2):
        assert res.status_code == 409
        body = res.json()
        assert body["detail"] == "Desconecta la cuenta antes de eliminarla."
        assert body["code"] == "ACCOUNT_ACTIVE"

    assert [a["id"] for a in db.store["instagram_accounts"]] == [1, 2]
    assert [p["id"] for p in db.store["posts"]] == [101, 201]


def test_delete_disconnected_account_returns_204_and_removes_apscheduler_jobs_before_delete(
    client_user_a,
):
    """Eliminar una cuenta desconectada quita los jobs post_<id> del planificador (tolerando
    JobLookupError), borra la fila de instagram_accounts y devuelve 204 sin cuerpo."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                _account_row(1, USER_A, is_active=False, token_invalid=True, token=""),
                _account_row(2, USER_A, is_active=True),
            ],
            "posts": [
                {"id": 101, "user_id": USER_A, "instagram_account_id": 1, "status": "published"},
                {"id": 102, "user_id": USER_A, "instagram_account_id": 1, "status": "draft"},
                {"id": 201, "user_id": USER_A, "instagram_account_id": 2, "status": "scheduled"},
            ],
        }
    )

    events = []
    orig_table = db.table

    def tracking_table(name: str):
        q = orig_table(name)
        if name == "instagram_accounts":
            orig_delete = q.delete

            def tracked_delete():
                events.append(("db_delete", "instagram_accounts"))
                return orig_delete()

            q.delete = tracked_delete
        return q

    db.table = tracking_table  # type: ignore[method-assign]

    scheduler = object.__new__(PostScheduler)
    scheduler._initialized = True
    scheduler.supabase = db
    scheduler.publisher = MagicMock()
    scheduler.scheduler = MagicMock()

    def fake_remove_job(job_id: str):
        events.append(("remove_job", job_id))
        if job_id == "post_102":
            raise JobLookupError(job_id)

    scheduler.scheduler.remove_job.side_effect = fake_remove_job
    PostScheduler._instance = scheduler

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        res = client_user_a.delete("/instagram/accounts/1")

    assert res.status_code == 204
    assert res.content == b""
    assert [a["id"] for a in db.store["instagram_accounts"]] == [2]

    removed_jobs = [e[1] for e in events if e[0] == "remove_job"]
    assert set(removed_jobs) == {"post_101", "post_102"}
    delete_idx = next(i for i, e in enumerate(events) if e == ("db_delete", "instagram_accounts"))
    last_remove_idx = max(i for i, e in enumerate(events) if e[0] == "remove_job")
    assert last_remove_idx < delete_idx


def test_get_account_summary_counts_posts_by_status(client_user_a):
    """GET /instagram/accounts/{id}/summary cuenta published, scheduled, draft (el resto) y total."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                _account_row(1, USER_A, is_active=False),
                _account_row(2, USER_A, is_active=True),
                _account_row(3, USER_A, is_active=False),
            ],
            "posts": [
                {"id": 1, "user_id": USER_A, "instagram_account_id": 1, "status": "published"},
                {"id": 2, "user_id": USER_A, "instagram_account_id": 1, "status": "published"},
                {"id": 3, "user_id": USER_A, "instagram_account_id": 1, "status": "scheduled"},
                {"id": 4, "user_id": USER_A, "instagram_account_id": 1, "status": "scheduled"},
                {"id": 5, "user_id": USER_A, "instagram_account_id": 1, "status": "scheduled"},
                {"id": 6, "user_id": USER_A, "instagram_account_id": 1, "status": "draft"},
                {"id": 7, "user_id": USER_A, "instagram_account_id": 1, "status": "failed"},
                {
                    "id": 8,
                    "user_id": USER_A,
                    "instagram_account_id": 1,
                    "status": "publish_uncertain",
                },
                # Otra cuenta del mismo usuario: no debe contarse en la 1
                {"id": 9, "user_id": USER_A, "instagram_account_id": 2, "status": "published"},
            ],
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        res1 = client_user_a.get("/instagram/accounts/1/summary")
        res3 = client_user_a.get("/instagram/accounts/3/summary")

    assert res1.status_code == 200
    assert res1.json() == {"data": {"published": 2, "scheduled": 3, "draft": 3, "total": 8}}
    assert res3.status_code == 200
    assert res3.json() == {"data": {"published": 0, "scheduled": 0, "draft": 0, "total": 0}}


def test_summary_and_delete_other_users_account_return_404(client_user_a, monkeypatch):
    """Un usuario no puede consultar el resumen ni eliminar la cuenta de otro usuario (404)."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    db = FakeSupabase(
        {
            "instagram_accounts": [_account_row(99, USER_B, is_active=False)],
            "posts": [
                {"id": 901, "user_id": USER_B, "instagram_account_id": 99, "status": "published"}
            ],
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        summary_res = client_user_a.get("/instagram/accounts/99/summary")
        delete_res = client_user_a.delete("/instagram/accounts/99")
        missing_summary = client_user_a.get("/instagram/accounts/9999/summary")
        missing_delete = client_user_a.delete("/instagram/accounts/9999")

    for res in (summary_res, delete_res, missing_summary, missing_delete):
        assert res.status_code == 404
        assert res.json()["detail"] == "Cuenta no encontrada"

    assert len(db.store["instagram_accounts"]) == 1
    assert len(db.store["posts"]) == 1
