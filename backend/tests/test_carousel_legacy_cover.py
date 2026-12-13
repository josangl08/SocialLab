"""Tests adversariales desde specs/carousel-multiphoto/spec.md para carruseles antiguos con portada.

Spec (carousel-multiphoto):
- Requirement: Publicación como carrusel
  - Scenario: Láminas sin imagen:
    WHEN el carrusel tiene menos de 2 láminas con imagen
    THEN la publicación falla con un mensaje claro y no se publica nada (sin excepción para legados)
  - Scenario: Reintento del trabajo:
    WHEN el trabajo de publicación se ejecuta de nuevo sobre un carrusel ya publicado
    THEN no se publica un duplicado
- Requirement: Publicar todas las láminas:
  - Scenario: Carrusel con láminas sin imagen (portada en drive_file_id del post):
    WHEN un post carrusel tiene drive_file_id en el post, sin media_url y láminas solo de texto
    THEN materialize_drive_media y schedule_post suben la portada (media_url válido),
         pero publish_post_job falla con un mensaje claro y nunca degrada a una foto suelta.
  - Láminas que no son dict (incluida la lámina 0) no rompen materialize_drive_media.
  - Deshacer la aprobación de una propuesta con un post ya publicado y volver a aprobarla no lo
    publica otra vez (guarda instagram_post_id).
"""

import copy
import io
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from services import post_media
from services.scheduler.post_scheduler import PostScheduler, publish_post_job
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase


def _jpeg_bytes() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (800, 1000), (30, 40, 50)).save(out, format="JPEG")
    return out.getvalue()


@pytest.fixture
def drive_mock():
    drive = MagicMock()
    drive.service.files.return_value.get.return_value.execute.return_value = {
        "name": "cover.jpg",
        "mimeType": "image/jpeg",
    }
    drive.download_file_bytes.return_value = _jpeg_bytes()
    drive.archive_to_published.return_value = None
    return drive


@pytest.fixture
def fake_admin_storage():
    storage = MagicMock()
    storage.get_public_url.side_effect = lambda path: f"https://storage.test/{path}"
    return storage


# ---------------------------------------------------------------------------
# 1. Post carrusel con portada en Drive y láminas solo de texto
# ---------------------------------------------------------------------------


def test_materialize_drive_media_sube_portada_cuando_laminas_son_solo_texto(
    drive_mock, fake_admin_storage
):
    """
    WHEN un carrusel tiene drive_file_id en el post, media_url=None y láminas solo de texto
         (ninguna lámina tiene drive_file_id ni media_url)
    THEN materialize_drive_media descarga y sube la portada del post a Storage,
         guarda posts.media_url y devuelve la URL (nunca vacío ni None).
    """
    post = {
        "id": 101,
        "user_id": "user-uuid-1",
        "content_format": "carousel",
        "post_type": "post",
        "drive_file_id": "drive_cover_file_123",
        "media_url": None,
        "content_structure": {
            "slides": [
                {"index": 1, "role": "cover", "text": "Título del carrusel"},
                {"index": 2, "role": "body", "text": "Punto 1 de texto"},
                {"index": 3, "role": "cta", "text": "Llamada a la acción"},
            ]
        },
    }
    fake_db = FakeSupabase({"posts": [copy.deepcopy(post)]})
    admin = MagicMock()
    admin.table.side_effect = fake_db.table
    admin.storage.from_.return_value = fake_admin_storage

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
    ):
        assert post_media.needs_media_materialize(post) is True
        uploaded_url = post_media.materialize_drive_media(post)

    assert uploaded_url and uploaded_url.startswith("https://storage.test/"), (
        "debe devolver URL válida de Storage"
    )
    # Debe haber subido la portada
    paths = [c.args[0] for c in fake_admin_storage.upload.call_args_list]
    assert any("drive_cover_file_123" in p for p in paths)
    # posts.media_url debe estar guardado en BD
    updated_post = fake_db.table("posts").select("*").eq("id", 101).execute().data[0]
    assert updated_post["media_url"] == uploaded_url


def test_schedule_post_con_carrusel_de_portada_sube_media_url(drive_mock, fake_admin_storage):
    """
    WHEN se programa un post carrusel con portada en Drive y láminas solo de texto
    THEN schedule_post materializa la portada y programa el trabajo con media_url válido.
    """
    post = {
        "id": 102,
        "user_id": "user-uuid-1",
        "content_format": "carousel",
        "post_type": "post",
        "status": "draft",
        "drive_file_id": "drive_cover_file_456",
        "media_url": None,
        "content_structure": {
            "slides": [
                {"index": 1, "role": "cover", "text": "Portada"},
                {"index": 2, "role": "body", "text": "Texto sin imagen"},
            ]
        },
    }
    fake_db = FakeSupabase({"posts": [copy.deepcopy(post)], "scheduled_jobs": []})
    scheduler = object.__new__(PostScheduler)
    scheduler.supabase = fake_db
    mock_job = MagicMock()
    mock_job.id = "post_102"
    scheduler.scheduler = MagicMock()
    scheduler.scheduler.add_job.return_value = mock_job

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client") as mock_admin,
    ):
        admin = MagicMock()
        admin.table.side_effect = fake_db.table
        admin.storage.from_.return_value = fake_admin_storage
        mock_admin.return_value = admin

        job_id = scheduler.schedule_post(102, datetime.now(timezone.utc))

    assert job_id == "post_102"
    saved = fake_db.table("posts").select("*").eq("id", 102).execute().data[0]
    assert saved["media_url"] is not None
    assert saved["media_url"].startswith("https://storage.test/")


def test_publish_post_job_carrusel_portada_sin_laminas_con_imagen_falla_sin_publicar(
    drive_mock, fake_admin_storage
):
    """
    WHEN publish_post_job ejecuta un post carrusel con portada en Drive y láminas solo de texto (<2 imágenes)
    THEN no publica nada en Instagram, marca el post como 'failed' y deja el motivo en el job.
    """
    post = {
        "id": 103,
        "user_id": "user-uuid-1",
        "content_format": "carousel",
        "post_type": "post",
        "status": "scheduled",
        "drive_file_id": "drive_cover_file_789",
        "media_url": None,
        "content": "Carrusel texto",
        "content_structure": {
            "slides": [
                {"index": 1, "text": "Lámina 1"},
                {"index": 2, "text": "Lámina 2"},
            ]
        },
    }
    account = {
        "id": 10,
        "user_id": "user-uuid-1",
        "is_active": True,
        "telegram_chat_id": "12345",
    }
    fake_db = FakeSupabase(
        {
            "posts": [copy.deepcopy(post)],
            "instagram_accounts": [account],
            "scheduled_jobs": [
                {
                    "job_id": "post_103",
                    "post_id": 103,
                    "status": "pending",
                    "retry_count": 0,
                    "max_retries": 3,
                }
            ],
            "content_proposals": [],
        }
    )

    admin = MagicMock()
    admin.table.side_effect = fake_db.table
    admin.storage.from_.return_value = fake_admin_storage

    publisher_mock = MagicMock()
    publisher_mock.get_publishing_quota.return_value = {"quota_usage": 0, "quota_total": 100}
    publisher_mock.publish_post.return_value = {"id": "ig_post_103"}
    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=admin),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher_mock),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler),
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
        patch("services.scheduler.post_scheduler._notify_status"),
    ):
        try:
            publish_post_job(103)
        except Exception:
            pass

    publisher_mock.publish_post.assert_not_called()
    mock_scheduler.scheduler.add_job.assert_not_called()
    saved_post = fake_db.table("posts").select("*").eq("id", 103).execute().data[0]
    saved_job = fake_db.table("scheduled_jobs").select("*").eq("post_id", 103).execute().data[0]
    assert saved_post["status"] == "failed"
    assert saved_job["status"] == "failed"
    err = (saved_job.get("error_message") or "").lower()
    assert "carrusel" in err and "2" in err and "5" in err


# ---------------------------------------------------------------------------
# 2. Láminas que no son dict no rompen materialize_drive_media
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "invalid_slides",
    [
        ["Lámina en string 1", "Lámina en string 2"],
        [None, {"index": 2, "text": "Texto sin imagen"}],
        [123, 456],
    ],
)
def test_materialize_drive_media_tolera_laminas_no_dict(
    drive_mock, fake_admin_storage, invalid_slides
):
    """
    WHEN content_structure.slides contiene elementos que no son dicts (incluida la lámina 0)
    THEN materialize_drive_media no lanza AttributeError ni rompe el proceso,
         y sube la portada de Drive si el post la tiene.
    """
    post = {
        "id": 104,
        "user_id": "user-uuid-1",
        "content_format": "carousel",
        "drive_file_id": "drive_cover_non_dict",
        "media_url": None,
        "content_structure": {"slides": invalid_slides},
    }
    fake_db = FakeSupabase({"posts": [copy.deepcopy(post)]})
    admin = MagicMock()
    admin.table.side_effect = fake_db.table
    admin.storage.from_.return_value = fake_admin_storage

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
    ):
        url = post_media.materialize_drive_media(post)

    assert url and url.startswith("https://storage.test/")


# ---------------------------------------------------------------------------
# 3. Deshacer y volver a aprobar propuesta con post ya publicado no lo duplica
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deshacer_y_reaprobar_propuesta_no_publica_post_ya_publicado():
    """
    WHEN una propuesta contiene un post ya publicado (status='published', instagram_post_id='ig_already_published'),
         el usuario deshace la aprobación y luego vuelve a aprobar la propuesta
    THEN el post conserva su instagram_post_id
    AND al ejecutarse el job de publicación no se publica de nuevo en Instagram (reintento idempotente).
    """
    from models.schemas import TelegramCallbackQuery

    post_published = {
        "id": 105,
        "user_id": "user-uuid-1",
        "content_format": "carousel",
        "status": "published",
        "instagram_post_id": "ig_already_published_105",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        "media_url": "https://storage.test/already_uploaded.jpg",
        "content": "Carrusel ya publicado",
    }
    proposal = {
        "id": "prop-105",
        "account_id": 10,
        "status": "approved",
        "slots": [{"day": "Monday", "post_id": 105}],
    }
    account = {
        "id": 10,
        "user_id": "user-uuid-1",
        "is_active": True,
        "telegram_chat_id": "12345",
    }
    fake_db = FakeSupabase(
        {
            "posts": [copy.deepcopy(post_published)],
            "content_proposals": [copy.deepcopy(proposal)],
            "instagram_accounts": [account],
            "scheduled_jobs": [],
        }
    )

    svc = TelegramService()
    svc._make_request = AsyncMock(return_value={"ok": True})
    svc._bot_url = lambda m: f"https://mock/{m}"

    class _MockHttpxClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kw):
            return MagicMock(status_code=200)

    # 1. Callback de deshacer aprobación (unapprove)
    cq_unapprove = TelegramCallbackQuery.model_validate(
        {
            "id": "cq1",
            "data": "proposal:unapprove:prop-105",
            "from": {"id": 12345, "is_bot": False, "first_name": "User"},
            "message": {"message_id": 50, "chat": {"id": 12345, "type": "private"}, "date": 1},
        }
    )

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db),
        patch("services.telegram_service.httpx.AsyncClient", return_value=_MockHttpxClient()),
        patch("services.telegram_service.sync_proposal_workshop_session"),
    ):
        await svc._handle_proposal_callback(cq_unapprove)

    # El post ya publicado no debe perder su instagram_post_id ni pasar a draft
    post_after_unapprove = fake_db.table("posts").select("*").eq("id", 105).execute().data[0]
    assert post_after_unapprove["instagram_post_id"] == "ig_already_published_105"

    # 2. Callback de volver a aprobar (approve)
    cq_approve = TelegramCallbackQuery.model_validate(
        {
            "id": "cq2",
            "data": "proposal:approve:prop-105",
            "from": {"id": 12345, "is_bot": False, "first_name": "User"},
            "message": {"message_id": 50, "chat": {"id": 12345, "type": "private"}, "date": 2},
        }
    )

    mock_scheduler_instance = MagicMock()
    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db),
        patch("services.telegram_service.httpx.AsyncClient", return_value=_MockHttpxClient()),
        patch("services.telegram_service.sync_proposal_workshop_session"),
        patch("services.telegram_service.PostScheduler", return_value=mock_scheduler_instance),
    ):
        await svc._handle_proposal_callback(cq_approve)

    # El post conserva su instagram_post_id
    post_after_approve = fake_db.table("posts").select("*").eq("id", 105).execute().data[0]
    assert post_after_approve["instagram_post_id"] == "ig_already_published_105"

    # 3. Si publish_post_job se ejecuta para este post, NUNCA debe publicar en Instagram
    publisher_mock = MagicMock()
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=fake_db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher_mock),
        patch("services.scheduler.post_scheduler._notify_status"),
    ):
        publish_post_job(105)

    publisher_mock.publish_post.assert_not_called()
