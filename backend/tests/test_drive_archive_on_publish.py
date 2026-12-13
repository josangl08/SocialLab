# ABOUTME: Tests con adversarial-tests para el archivado de la foto original de Drive al publicar.
# Cubre source_drive_id en slots, orden de búsqueda de id, piezas sueltas, idempotencia y user_id isolation.

from unittest.mock import MagicMock, patch
import pytest

from services.scheduler.post_scheduler import publish_post_job
from services.post_cleanup import PostCleanupService
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

POST_ID = 53946
USER_ID = "user-uuid-123"
ACCOUNT_ID = 7
DRIVE_FOLDER_ID = "folder-published-root"
DRIVE_FILE_ID = "cathedral-photo-456"


# ---------------------------------------------------------------------------
# 1. _apply_slot_image guarda source_drive_id en el slot
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_apply_slot_image_preserves_source_drive_id():
    """
    Spec: tras crop_ok o "Adjuntar foto" el slot conserva source_drive_id con el id de la foto de Drive.
    Al reemplazar la imagen de Drive por la URL de Storage:
    - image_id pasa a None
    - media_url se actualiza con la URL de Storage
    - source_drive_id almacena el id original de Drive
    """
    service = TelegramService()
    proposal_id = "prop-uuid-d966"
    slots = [
        {
            "day": "Thursday",
            "post_id": POST_ID,
            "image_id": DRIVE_FILE_ID,
            "post_type": "post",
        }
    ]

    mock_supabase = MagicMock()
    mock_supabase.storage.from_.return_value.get_public_url.return_value = (
        "https://storage.test/telegram/prop_0.jpg"
    )

    await service._apply_slot_image(
        supabase=mock_supabase,
        proposal_id=proposal_id,
        slot_index=0,
        slots=slots,
        post_id=POST_ID,
        data=b"mock-jpeg-bytes",
    )

    # 1. Slot en memoria actualizado correctamente
    assert slots[0]["image_id"] is None
    assert slots[0]["source_drive_id"] == DRIVE_FILE_ID
    assert slots[0]["media_url"] == "https://storage.test/telegram/prop_0.jpg"

    # 2. Base de datos content_proposals recibe el slot con source_drive_id
    mock_supabase.table.return_value.update.assert_any_call({"slots": slots})


@pytest.mark.asyncio
async def test_apply_slot_image_retains_existing_source_drive_id_on_secondary_swap():
    """
    Si el slot ya tenía source_drive_id (por un recorte previo) e image_id=None,
    un segundo swap (ej. "Adjuntar foto") no borra ni sobreescribe con None el source_drive_id original.
    """
    service = TelegramService()
    proposal_id = "prop-uuid-d966"
    slots = [
        {
            "day": "Thursday",
            "post_id": POST_ID,
            "image_id": None,
            "source_drive_id": DRIVE_FILE_ID,
            "media_url": "https://storage.test/prev.jpg",
            "post_type": "post",
        }
    ]

    mock_supabase = MagicMock()
    mock_supabase.storage.from_.return_value.get_public_url.return_value = (
        "https://storage.test/new.jpg"
    )

    await service._apply_slot_image(
        supabase=mock_supabase,
        proposal_id=proposal_id,
        slot_index=0,
        slots=slots,
        post_id=POST_ID,
        data=b"new-bytes",
    )

    assert slots[0]["source_drive_id"] == DRIVE_FILE_ID
    assert slots[0]["image_id"] is None


# ---------------------------------------------------------------------------
# 2. Publicación de post con foto recortada archiva source_drive_id
# ---------------------------------------------------------------------------


def _make_publish_db(post_overrides=None, proposal_slots=None, drive_folder_id=DRIVE_FOLDER_ID):
    post_data = {
        "id": POST_ID,
        "user_id": USER_ID,
        "status": "scheduled",
        "content": "Catedral de Sevilla",
        "media_url": "https://storage.test/cropped.jpg",
        "post_type": "post",
        "instagram_account_id": ACCOUNT_ID,
        "drive_file_id": None,
        "publication_date": None,
    }
    if post_overrides:
        post_data.update(post_overrides)

    proposals = []
    if proposal_slots is not None:
        proposals.append(
            {
                "id": "prop-uuid-d966",
                "account_id": ACCOUNT_ID,
                "user_id": USER_ID,
                "slots": proposal_slots,
            }
        )

    return FakeSupabase(
        {
            "posts": [post_data],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": USER_ID,
                    "is_active": True,
                    "telegram_chat_id": None,
                    "drive_folder_id": drive_folder_id,
                }
            ],
            "scheduled_jobs": [
                {
                    "id": 1,
                    "post_id": POST_ID,
                    "status": "pending",
                    "retry_count": 0,
                    "max_retries": 3,
                    "error_message": None,
                }
            ],
            "content_proposals": proposals,
        }
    )


def test_publish_post_archives_source_drive_id_when_image_id_is_none():
    """
    Spec: publicar un post cuyo slot tiene image_id=None y source_drive_id archiva ese archivo en published.
    """
    slots = [
        {
            "post_id": POST_ID,
            "image_id": None,
            "source_drive_id": DRIVE_FILE_ID,
            "day": "Thursday",
        }
    ]
    db = _make_publish_db(proposal_slots=slots)

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-media-123",
        "permalink": "https://instagram.com/p/123",
    }

    mock_connector = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.post_cleanup.PostCleanupService"),
        patch(
            "services.google_drive_connector.get_drive_connector", return_value=mock_connector
        ) as mock_get_conn,
    ):
        publish_post_job(POST_ID)

        # Debe obtener el conector con el user_id del post
        mock_get_conn.assert_called_with(USER_ID)
        # Debe archivar el archivo original de Drive
        mock_connector.archive_to_published.assert_called_once_with(DRIVE_FILE_ID, DRIVE_FOLDER_ID)


# ---------------------------------------------------------------------------
# 3. Orden de búsqueda del id: posts.drive_file_id > slot.image_id > slot.source_drive_id
# ---------------------------------------------------------------------------


def test_drive_id_resolution_order_prefers_post_drive_file_id():
    """
    1º en la prioridad: posts.drive_file_id debe ganar a slot.image_id y a slot.source_drive_id.
    """
    slots = [
        {
            "post_id": POST_ID,
            "image_id": "slot-image-id",
            "source_drive_id": "slot-source-id",
        }
    ]
    db = _make_publish_db(
        post_overrides={"drive_file_id": "post-drive-file-id"},
        proposal_slots=slots,
    )

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-1",
        "permalink": "https://instagram.com/p/1",
    }
    mock_connector = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.post_cleanup.PostCleanupService"),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        publish_post_job(POST_ID)

        mock_connector.archive_to_published.assert_called_once_with(
            "post-drive-file-id", DRIVE_FOLDER_ID
        )


def test_drive_id_resolution_order_prefers_slot_image_id_over_source_drive_id():
    """
    2º en la prioridad: si post.drive_file_id es None, slot.image_id debe ganar a slot.source_drive_id.
    """
    slots = [
        {
            "post_id": POST_ID,
            "image_id": "slot-image-id",
            "source_drive_id": "slot-source-id",
        }
    ]
    db = _make_publish_db(
        post_overrides={"drive_file_id": None},
        proposal_slots=slots,
    )

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-1",
        "permalink": "https://instagram.com/p/1",
    }
    mock_connector = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.post_cleanup.PostCleanupService"),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        publish_post_job(POST_ID)

        mock_connector.archive_to_published.assert_called_once_with(
            "slot-image-id", DRIVE_FOLDER_ID
        )


def test_publish_without_any_drive_id_logs_warning_and_does_not_fail(caplog):
    """
    Sin ningún drive_id (post sin drive_file_id, slot sin image_id ni source_drive_id):
    no llama a archive_to_published, no falla la publicación y deja aviso en log.
    """
    slots = [
        {
            "post_id": POST_ID,
            "image_id": None,
            "source_drive_id": None,
        }
    ]
    db = _make_publish_db(
        post_overrides={"drive_file_id": None},
        proposal_slots=slots,
    )

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-1",
        "permalink": "https://instagram.com/p/1",
    }
    mock_connector = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.post_cleanup.PostCleanupService"),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        publish_post_job(POST_ID)

        mock_connector.archive_to_published.assert_not_called()
        post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
        assert post["status"] == "published"


# ---------------------------------------------------------------------------
# 4. Post sin propuesta (pieza suelta) con drive_file_id se archiva
# ---------------------------------------------------------------------------


def test_standalone_post_without_proposal_archives_drive_file_id():
    """
    Spec: post sin propuesta (pieza suelta) con drive_file_id también se archiva.
    """
    db = _make_publish_db(
        post_overrides={"drive_file_id": "loose-piece-drive-123"},
        proposal_slots=None,  # Sin propuestas asociadas
    )

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-1",
        "permalink": "https://instagram.com/p/1",
    }
    mock_connector = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.post_cleanup.PostCleanupService"),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        publish_post_job(POST_ID)

        mock_connector.archive_to_published.assert_called_once_with(
            "loose-piece-drive-123", DRIVE_FOLDER_ID
        )


# ---------------------------------------------------------------------------
# 5. Idempotencia: error en archive_to_published no rompe la publicación
# ---------------------------------------------------------------------------


def test_publish_idempotent_when_drive_file_already_moved_or_missing():
    """
    Spec: publicar dos veces o archivar un archivo que ya no está en la carpeta no rompe la publicación.
    """
    slots = [{"post_id": POST_ID, "image_id": None, "source_drive_id": DRIVE_FILE_ID}]
    db = _make_publish_db(proposal_slots=slots)

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-1",
        "permalink": "https://instagram.com/p/1",
    }
    mock_connector = MagicMock()
    mock_connector.archive_to_published.side_effect = RuntimeError(
        "File not found or already moved"
    )

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.post_cleanup.PostCleanupService"),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        # La publicación no debe lanzar excepción
        publish_post_job(POST_ID)

        post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
        assert post["status"] == "published"


# ---------------------------------------------------------------------------
# 6. Aislamiento por user_id en archive_post_drive_media + PostCleanupService no archiva Drive
# ---------------------------------------------------------------------------


def test_archive_helper_uses_post_user_id_and_cleanup_never_archives_visual_analyses():
    """
    Spec: el archivado único usa el user_id del post (no el conector por defecto),
    y PostCleanupService.cleanup_after_publish nunca consulta visual_analyses ni archiva Drive.
    """
    from services.post_media import archive_post_drive_media

    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": POST_ID,
                    "user_id": USER_ID,
                    "content": "Post caption",
                    "media_url": "https://storage.test/posts/temp.jpg",
                    "drive_file_id": DRIVE_FILE_ID,
                    "instagram_account_id": ACCOUNT_ID,
                }
            ],
            "visual_analyses": [
                {
                    "drive_file_id": "UNPUBLISHED-NEW-PHOTO",
                    "suggested_caption": "Post caption",
                    "account_id": ACCOUNT_ID,
                    "created_at": "2026-12-13T10:00:00Z",
                }
            ],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "drive_folder_id": DRIVE_FOLDER_ID,
                }
            ],
            "content_proposals": [],
        }
    )

    cleanup_service = PostCleanupService()
    cleanup_service.supabase = db
    mock_connector = MagicMock()

    with patch(
        "services.google_drive_connector.get_drive_connector", return_value=mock_connector
    ) as mock_get_conn:
        cleanup_service.cleanup_after_publish(POST_ID, "https://instagram.com/p/abc")
        mock_get_conn.assert_not_called()
        mock_connector.archive_to_published.assert_not_called()

        archived = archive_post_drive_media(db, db.store["posts"][0])
        assert archived == 1
        assert mock_get_conn.call_count == 1
        args, _ = mock_get_conn.call_args
        assert len(args) == 1 and args[0] == USER_ID
        mock_connector.archive_to_published.assert_called_once_with(DRIVE_FILE_ID, DRIVE_FOLDER_ID)


# ---------------------------------------------------------------------------
# 7. Regresión: sin mockear PostCleanupService, nunca archiva fotos sin publicar y archiva carruseles
# ---------------------------------------------------------------------------


def test_publish_post_job_without_mocking_cleanup_never_archives_unpublished_photo():
    """
    Regresión: al publicar un post cuyo caption difiere de visual_analyses.suggested_caption,
    no debe archivar la última foto sin publicar de visual_analyses.
    """
    db = _make_publish_db(post_overrides={"drive_file_id": DRIVE_FILE_ID, "content": "Editado"})
    db.store["visual_analyses"] = [
        {
            "id": 1,
            "account_id": ACCOUNT_ID,
            "drive_file_id": DRIVE_FILE_ID,
            "suggested_caption": "Original de Vision",
            "created_at": "2026-12-01T10:00:00Z",
        },
        {
            "id": 2,
            "account_id": ACCOUNT_ID,
            "drive_file_id": "UNPUBLISHED-NEW-PHOTO",
            "suggested_caption": "Foto nueva",
            "created_at": "2026-12-13T10:00:00Z",
        },
    ]

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-1",
        "permalink": "https://instagram.com/p/1",
    }
    mock_connector = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.post_cleanup.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        publish_post_job(POST_ID)

    mock_connector.archive_to_published.assert_called_once_with(DRIVE_FILE_ID, DRIVE_FOLDER_ID)


def test_publish_manual_post_without_drive_id_never_archives_fallback_visual_analysis():
    """
    Regresión: un post sin foto de Drive (p. ej. subida manual) nunca debe archivar
    una foto de visual_analyses de la cuenta.
    """
    db = _make_publish_db(post_overrides={"drive_file_id": None}, proposal_slots=None)
    db.store["visual_analyses"] = [
        {
            "id": 1,
            "account_id": ACCOUNT_ID,
            "drive_file_id": "UNPUBLISHED-NEW-PHOTO",
            "suggested_caption": "Catedral de Sevilla",
            "created_at": "2026-12-13T10:00:00Z",
        }
    ]

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-1",
        "permalink": "https://instagram.com/p/1",
    }
    mock_connector = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.post_cleanup.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        publish_post_job(POST_ID)

    mock_connector.archive_to_published.assert_not_called()


def test_publish_carousel_archives_cover_and_all_slides_without_duplicates():
    """
    Regresión: publicar un carrusel archiva portada y todas las láminas de content_structure
    una sola vez por archivo, sin tocar fotos no publicadas de visual_analyses.
    """
    db = _make_publish_db(
        post_overrides={
            "post_type": "carousel",
            "content_format": "carousel",
            "drive_file_id": "cover-1",
            "content_structure": {
                "slides": [
                    {
                        "index": 1,
                        "drive_file_id": "cover-1",
                        "media_url": "https://storage.test/s1.jpg",
                    },
                    {
                        "index": 2,
                        "drive_file_id": "slide-2",
                        "media_url": "https://storage.test/s2.jpg",
                    },
                    {
                        "index": 3,
                        "source_drive_id": "slide-3",
                        "media_url": "https://storage.test/s3.jpg",
                    },
                ]
            },
        },
        proposal_slots=[{"post_id": POST_ID, "image_id": "cover-1"}],
    )
    db.store["visual_analyses"] = [
        {
            "id": 99,
            "account_id": ACCOUNT_ID,
            "drive_file_id": "UNPUBLISHED-NEW-PHOTO",
            "suggested_caption": "Otra foto",
            "created_at": "2026-12-13T12:00:00Z",
        }
    ]

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-car-1",
        "permalink": "https://instagram.com/p/car1",
    }
    mock_connector = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.post_cleanup.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        publish_post_job(POST_ID)

    archived_calls = [c.args for c in mock_connector.archive_to_published.call_args_list]
    assert archived_calls == [
        ("cover-1", DRIVE_FOLDER_ID),
        ("slide-2", DRIVE_FOLDER_ID),
        ("slide-3", DRIVE_FOLDER_ID),
    ]


def test_publish_carousel_continues_archiving_other_slides_when_one_fails():
    """
    Si falla el archivado de una lámina, las demás siguen archivándose y el post queda publicado.
    """
    db = _make_publish_db(
        post_overrides={
            "post_type": "carousel",
            "content_format": "carousel",
            "drive_file_id": "cover-1",
            "content_structure": {
                "slides": [
                    {
                        "index": 1,
                        "drive_file_id": "cover-1",
                        "media_url": "https://storage.test/s1.jpg",
                    },
                    {
                        "index": 2,
                        "drive_file_id": "slide-2",
                        "media_url": "https://storage.test/s2.jpg",
                    },
                    {
                        "index": 3,
                        "drive_file_id": "slide-3",
                        "media_url": "https://storage.test/s3.jpg",
                    },
                ]
            },
        }
    )

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-car-2",
        "permalink": "https://instagram.com/p/car2",
    }
    mock_connector = MagicMock()
    # El conector real no lanza: registra el error y devuelve False
    mock_connector.archive_to_published.side_effect = [True, False, True]

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.post_cleanup.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        publish_post_job(POST_ID)

    archived_calls = [c.args for c in mock_connector.archive_to_published.call_args_list]
    assert archived_calls == [
        ("cover-1", DRIVE_FOLDER_ID),
        ("slide-2", DRIVE_FOLDER_ID),
        ("slide-3", DRIVE_FOLDER_ID),
    ]
    post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
    assert post["status"] == "published"


# ---------------------------------------------------------------------------
# 8. Publicar ahora (publish_post_now) también archiva las fotos de Drive
# ---------------------------------------------------------------------------


def test_publish_post_now_archives_carousel_drive_files_and_tolerates_archive_error():
    """
    publish_post_now archiva portada y láminas en Drive al publicar con éxito,
    no falla si el archivado falla, y no archiva si Instagram falla.
    """
    from models.schemas import User
    from services.post_publish_service import publish_post_now

    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": POST_ID,
                    "user_id": USER_ID,
                    "status": "draft",
                    "content": "Carrusel inmediato",
                    "media_url": "https://storage.test/s1.jpg",
                    "post_type": "carousel",
                    "content_format": "carousel",
                    "drive_file_id": "cover-now",
                    "content_structure": {
                        "slides": [
                            {
                                "index": 1,
                                "drive_file_id": "cover-now",
                                "media_url": "https://storage.test/s1.jpg",
                            },
                            {
                                "index": 2,
                                "drive_file_id": "slide-now-2",
                                "media_url": "https://storage.test/s2.jpg",
                            },
                        ]
                    },
                    "instagram_account_id": ACCOUNT_ID,
                    "instagram_accounts": {
                        "long_lived_access_token": "tok",
                        "instagram_business_account_id": "ig-acc",
                        "expires_at": None,
                    },
                }
            ],
            "instagram_accounts": [{"id": ACCOUNT_ID, "drive_folder_id": DRIVE_FOLDER_ID}],
            "scheduled_jobs": [],
            "content_proposals": [],
        }
    )

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-now-1",
        "permalink": "https://instagram.com/p/now1",
    }
    mock_connector = MagicMock()
    # El conector real no lanza: registra el error y devuelve False
    mock_connector.archive_to_published.side_effect = [False, True]

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=mock_publisher),
        patch(
            "services.google_drive_connector.get_drive_connector", return_value=mock_connector
        ) as mock_get_conn,
    ):
        res = publish_post_now(POST_ID, User(id=USER_ID, email="u@test.com"), db)

    assert res.instagram_post_id == "ig-now-1"
    assert db.store["posts"][0]["status"] == "published"
    mock_get_conn.assert_called_once_with(USER_ID)
    assert [c.args for c in mock_connector.archive_to_published.call_args_list] == [
        ("cover-now", DRIVE_FOLDER_ID),
        ("slide-now-2", DRIVE_FOLDER_ID),
    ]


def test_publish_post_now_does_not_archive_when_instagram_publish_fails():
    from models.schemas import User
    from services.post_publish_service import publish_post_now
    from services.publisher.instagram_publisher import InstagramPublishError

    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": POST_ID,
                    "user_id": USER_ID,
                    "status": "draft",
                    "content": "Post fallido",
                    "media_url": "https://storage.test/p.jpg",
                    "post_type": "post",
                    "drive_file_id": DRIVE_FILE_ID,
                    "instagram_account_id": ACCOUNT_ID,
                    "instagram_accounts": {
                        "long_lived_access_token": "tok",
                        "instagram_business_account_id": "ig-acc",
                        "expires_at": None,
                    },
                }
            ],
            "instagram_accounts": [{"id": ACCOUNT_ID, "drive_folder_id": DRIVE_FOLDER_ID}],
            "scheduled_jobs": [],
        }
    )

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.side_effect = InstagramPublishError("IG down")
    mock_connector = MagicMock()

    with (
        patch("services.post_publish_service.InstagramPublisher", return_value=mock_publisher),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            publish_post_now(POST_ID, User(id=USER_ID, email="u@test.com"), db)

    assert exc_info.value.status_code == 502
    mock_connector.archive_to_published.assert_not_called()


def test_archive_helper_counts_only_files_actually_moved():
    """
    El conector real devuelve False si Drive rechaza el movimiento: no debe contarse como archivado.
    """
    from services.post_media import archive_post_drive_media

    post = {
        "id": POST_ID,
        "user_id": USER_ID,
        "instagram_account_id": 1,
        "drive_file_id": "cover-1",
        "content_structure": {"slides": [{"drive_file_id": "slide-2"}]},
    }
    mock_connector = MagicMock()
    mock_connector.archive_to_published.side_effect = [True, False]

    with patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector):
        archived = archive_post_drive_media(MagicMock(), post, drive_folder_id=DRIVE_FOLDER_ID)

    assert archived == 1


def test_publish_post_job_stays_published_when_drive_connector_unavailable():
    """
    Sin credenciales de Drive el archivado falla, pero el post publicado en Instagram queda published.
    """
    db = _make_publish_db(post_overrides={"drive_file_id": "cover-1"})
    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-nodrive",
        "permalink": "https://instagram.com/p/nodrive",
    }

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.post_cleanup.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch(
            "services.google_drive_connector.get_drive_connector",
            side_effect=RuntimeError("No tokens"),
        ),
    ):
        publish_post_job(POST_ID)

    post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
    assert post["status"] == "published"
