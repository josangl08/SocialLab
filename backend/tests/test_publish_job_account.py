"""
Tests adversariales desde spec (`specs/instagram-publish/spec.md` — «Publicación programada con la cuenta del post»)
para la selección de cuenta de Instagram en `publish_post_job` (AD-1).
"""

import contextlib
from unittest.mock import AsyncMock, MagicMock, patch

from services.scheduler.post_scheduler import publish_post_job
from tests.fake_supabase import FakeSupabase, _Query

USER_A = "user-a"
USER_B = "user-b"


class _PostgrestSingleQuery(_Query):
    """Imita PostgREST en `.single()`: falla cuando hay más de una fila."""

    def execute(self):
        if getattr(self, "_single", False) and self.op == "select":
            rows = self.store.setdefault(self.table, [])
            matched = [r for r in rows if self._match(r)]
            if len(matched) > 1:
                raise RuntimeError("JSON object requested, multiple rows returned")
        return super().execute()


class _PostgrestDB(FakeSupabase):
    def table(self, name: str) -> _PostgrestSingleQuery:
        return _PostgrestSingleQuery(self.store, name)


def _mock_publisher(ig_post_id: str = "ig-published-1") -> MagicMock:
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.return_value = {
        "id": ig_post_id,
        "permalink": f"https://instagram.com/p/{ig_post_id}",
    }
    return publisher


def _run_job(db: FakeSupabase, post_id: int, publisher: MagicMock) -> None:
    mock_scheduler_inst = MagicMock()
    mock_scheduler_inst.scheduler = MagicMock()
    mock_telegram = MagicMock()
    mock_telegram.send_status_notification = AsyncMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler_inst),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
        patch("services.post_cleanup.PostCleanupService"),
    ):
        publish_post_job(post_id)


def test_two_active_accounts_same_user_each_post_publishes_to_its_account():
    """Un usuario con dos cuentas activas publica cada post programado en su propia cuenta."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": USER_A,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": None,
                },
                {
                    "id": 20,
                    "user_id": USER_A,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": None,
                },
            ],
            "posts": [
                {
                    "id": 101,
                    "user_id": USER_A,
                    "status": "scheduled",
                    "content": "Post cuenta 10",
                    "media_url": "https://cdn.example.com/101.jpg",
                    "post_type": "post",
                    "instagram_account_id": 10,
                    "instagram_post_id": None,
                },
                {
                    "id": 102,
                    "user_id": USER_A,
                    "status": "scheduled",
                    "content": "Post cuenta 20",
                    "media_url": "https://cdn.example.com/102.jpg",
                    "post_type": "post",
                    "instagram_account_id": 20,
                    "instagram_post_id": None,
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 101, "status": "pending", "retry_count": 0, "max_retries": 3},
                {"id": 2, "post_id": 102, "status": "pending", "retry_count": 0, "max_retries": 3},
            ],
            "content_proposals": [],
        }
    )
    publisher = _mock_publisher()

    _run_job(db, 101, publisher)
    _run_job(db, 102, publisher)

    assert publisher.publish_post.call_count == 2
    called_accounts = [
        call.kwargs["instagram_account_id"] for call in publisher.publish_post.call_args_list
    ]
    assert called_accounts == [10, 20]

    posts_by_id = {p["id"]: p for p in db.store["posts"]}
    assert posts_by_id[101]["status"] == "published"
    assert posts_by_id[102]["status"] == "published"


def test_post_pointing_to_other_users_account_does_not_publish():
    """Si la cuenta del post pertenece a otro usuario, no publica aunque el autor tenga otra cuenta activa."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": USER_A,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": None,
                },
                {
                    "id": 99,
                    "user_id": USER_B,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": None,
                },
            ],
            "posts": [
                {
                    "id": 201,
                    "user_id": USER_A,
                    "status": "scheduled",
                    "content": "Post con cuenta ajena",
                    "media_url": "https://cdn.example.com/201.jpg",
                    "post_type": "post",
                    "instagram_account_id": 99,
                    "instagram_post_id": None,
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 201, "status": "pending", "retry_count": 0, "max_retries": 3},
            ],
            "content_proposals": [],
        }
    )
    publisher = _mock_publisher()

    # publish_post_job relanza tras registrar error/reintento para APScheduler
    try:
        _run_job(db, 201, publisher)
    except Exception:
        pass

    publisher.publish_post.assert_not_called()
    assert db.store["posts"][0]["status"] != "published"


def test_post_without_account_and_single_active_account_publishes():
    """Un post sin instagram_account_id y una sola cuenta activa del autor se publica en ella."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": USER_A,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": None,
                },
            ],
            "posts": [
                {
                    "id": 301,
                    "user_id": USER_A,
                    "status": "scheduled",
                    "content": "Post sin cuenta",
                    "media_url": "https://cdn.example.com/301.jpg",
                    "post_type": "post",
                    "instagram_account_id": None,
                    "instagram_post_id": None,
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 301, "status": "pending", "retry_count": 0, "max_retries": 3},
            ],
            "content_proposals": [],
        }
    )
    publisher = _mock_publisher()

    _run_job(db, 301, publisher)

    publisher.publish_post.assert_called_once()
    assert publisher.publish_post.call_args.kwargs["instagram_account_id"] == 10
    assert db.store["posts"][0]["status"] == "published"


def test_post_without_account_and_multiple_active_accounts_does_not_publish():
    """Un post sin cuenta y varias cuentas activas no elige una cuenta al azar: no publica."""
    db = _PostgrestDB(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": USER_A,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": None,
                },
                {
                    "id": 20,
                    "user_id": USER_A,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": None,
                },
            ],
            "posts": [
                {
                    "id": 401,
                    "user_id": USER_A,
                    "status": "scheduled",
                    "content": "Post ambiguo",
                    "media_url": "https://cdn.example.com/401.jpg",
                    "post_type": "post",
                    "instagram_account_id": None,
                    "instagram_post_id": None,
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 401, "status": "pending", "retry_count": 0, "max_retries": 3},
            ],
            "content_proposals": [],
        }
    )
    publisher = _mock_publisher()

    # publish_post_job relanza tras registrar error/reintento para APScheduler
    try:
        _run_job(db, 401, publisher)
    except Exception:
        pass

    publisher.publish_post.assert_not_called()
    assert db.store["posts"][0]["status"] != "published"


def test_repeating_job_on_already_published_post_does_not_republish():
    """Re-ejecutar publish_post_job sobre un post ya published no vuelve a publicar."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": USER_A,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": None,
                },
            ],
            "posts": [
                {
                    "id": 501,
                    "user_id": USER_A,
                    "status": "published",
                    "content": "Ya publicado",
                    "media_url": "https://cdn.example.com/501.jpg",
                    "post_type": "post",
                    "instagram_account_id": 10,
                    "instagram_post_id": "ig-already-1",
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 501, "status": "pending", "retry_count": 0, "max_retries": 3},
            ],
            "content_proposals": [],
        }
    )
    publisher = _mock_publisher()

    _run_job(db, 501, publisher)

    publisher.publish_post.assert_not_called()
    assert db.store["posts"][0]["instagram_post_id"] == "ig-already-1"


def test_scheduled_post_of_disconnected_account_does_not_publish():
    """Si un post sigue en scheduled apuntando a una cuenta desconectada (is_active=False,
    token_invalid=True), publish_post_job no publica."""
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 10,
                    "user_id": USER_A,
                    "is_active": False,
                    "token_invalid": True,
                    "long_lived_access_token": "",
                    "telegram_chat_id": None,
                    "drive_folder_id": "folder-10",
                },
            ],
            "posts": [
                {
                    "id": 601,
                    "user_id": USER_A,
                    "status": "scheduled",
                    "content": "Post de cuenta desconectada",
                    "media_url": "https://cdn.example.com/601.jpg",
                    "post_type": "post",
                    "instagram_account_id": 10,
                    "instagram_post_id": None,
                },
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 601, "status": "pending", "retry_count": 0, "max_retries": 3},
            ],
            "content_proposals": [],
        }
    )
    publisher = _mock_publisher()

    with contextlib.suppress(Exception):
        _run_job(db, 601, publisher)

    publisher.publish_post.assert_not_called()
    assert db.store["posts"][0]["status"] != "published"
