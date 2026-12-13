# ABOUTME: Tests con adversarial-tests para sustituciones encadenadas y conservación de source_drive_id.
# Cubre recorte previo y posterior "Adjuntar foto", retención del id de Drive original y archivado al publicar.

from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from services.scheduler.post_scheduler import publish_post_job
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

POST_ID = 53946
USER_ID = "user-uuid-chained"
ACCOUNT_ID = 7
DRIVE_FOLDER_ID = "folder-published-root"
ORIGINAL_DRIVE_ID = "cathedral-photo-original-789"


def _make_chained_db(
    slots, post_overrides=None, account_user_id=USER_ID, drive_folder_id=DRIVE_FOLDER_ID
):
    user_id = post_overrides.get("user_id", USER_ID) if post_overrides else account_user_id
    post_data = {
        "id": POST_ID,
        "user_id": user_id,
        "status": "scheduled",
        "content": "Catedral con foto recortada y luego re-adjuntada",
        "media_url": "https://storage.test/final.jpg",
        "post_type": "post",
        "instagram_account_id": ACCOUNT_ID,
        "drive_file_id": None,
        "publication_date": None,
    }
    if post_overrides:
        post_data.update(post_overrides)

    return FakeSupabase(
        {
            "posts": [post_data],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": user_id,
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
            "content_proposals": [
                {
                    "id": "prop-chained-uuid",
                    "account_id": ACCOUNT_ID,
                    "user_id": user_id,
                    "slots": slots,
                }
            ],
        }
    )


# ---------------------------------------------------------------------------
# 1. Cadena: recorte previo y luego "Adjuntar foto" (swap) conserva source_drive_id
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chained_substitution_crop_then_swap_preserves_original_drive_id():
    """
    Spec: Scenario: Publicar un post con foto recortada y sustituciones encadenadas
    - 1. Slot inicia con foto de Drive: image_id = ORIGINAL_DRIVE_ID
    - 2. Usuario pulsa "Usar este recorte" -> _apply_slot_image fija source_drive_id e image_id=None
    - 3. Usuario responde con "Adjuntar foto" -> nuevo swap en el mismo slot
    - THEN source_drive_id no se pierde ni se sobrescribe con None
    - AND media_url refleja la última foto adjuntada
    """
    service = TelegramService()
    proposal_id = "prop-chained-uuid"
    slots = [
        {
            "day": "Jueves",
            "post_id": POST_ID,
            "image_id": ORIGINAL_DRIVE_ID,
            "post_type": "post",
        }
    ]

    mock_supabase = MagicMock()
    mock_storage = mock_supabase.storage.from_.return_value

    # Paso 1: Primer swap (recorte automático aceptado por el usuario)
    mock_storage.get_public_url.return_value = "https://storage.test/crop_1.jpg"
    await service._apply_slot_image(
        supabase=mock_supabase,
        proposal_id=proposal_id,
        slot_index=0,
        slots=slots,
        post_id=POST_ID,
        data=b"crop-jpeg-bytes",
    )

    # Invariante tras primer swap
    assert slots[0]["image_id"] is None
    assert slots[0]["source_drive_id"] == ORIGINAL_DRIVE_ID
    assert slots[0]["media_url"] == "https://storage.test/crop_1.jpg"

    # Paso 2: Segundo swap encadenado ("Adjuntar foto" con un archivo del usuario)
    mock_storage.get_public_url.return_value = "https://storage.test/attached_2.jpg"
    await service._apply_slot_image(
        supabase=mock_supabase,
        proposal_id=proposal_id,
        slot_index=0,
        slots=slots,
        post_id=POST_ID,
        data=b"attached-jpeg-bytes",
    )

    # Invariante crítico: source_drive_id sigue siendo el ORIGINAL de Drive, NO None
    assert slots[0]["image_id"] is None
    assert slots[0]["source_drive_id"] == ORIGINAL_DRIVE_ID
    assert slots[0]["media_url"] == "https://storage.test/attached_2.jpg"


# ---------------------------------------------------------------------------
# 2. Publicación tras sustituciones encadenadas archiva la foto original de Drive
# ---------------------------------------------------------------------------


def test_publish_after_chained_substitutions_archives_original_drive_file():
    """
    Spec: publicar un post cuyo slot sufrió recorte y luego sustitución por archivo:
    - posts.drive_file_id es None
    - slot.image_id es None
    - slot.source_drive_id contiene el ID de Drive original
    - Al publicar, el job localiza source_drive_id y lo archiva en published/
    """
    slots = [
        {
            "day": "Jueves",
            "post_id": POST_ID,
            "image_id": None,
            "source_drive_id": ORIGINAL_DRIVE_ID,
            "media_url": "https://storage.test/final_attachment.jpg",
            "post_type": "post",
        }
    ]
    db = _make_chained_db(slots=slots)

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-chained-media-1",
        "permalink": "https://instagram.com/p/chained1",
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

        # Debe usar el conector del usuario dueño del post
        mock_get_conn.assert_called_with(USER_ID)
        # Invariante clave: archiva el ID original en published/
        mock_connector.archive_to_published.assert_called_once_with(
            ORIGINAL_DRIVE_ID, DRIVE_FOLDER_ID
        )


# ---------------------------------------------------------------------------
# 3. Múltiples sustituciones encadenadas consecutivas (triple swap)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_triple_swap_retains_original_source_drive_id_and_archives_on_publish():
    """
    Múltiples sustituciones consecutivas (recorte -> foto adjunta 1 -> foto adjunta 2):
    El ID de Drive original persiste en todo el ciclo y es archivado al publicar.
    """
    service = TelegramService()
    proposal_id = "prop-chained-uuid"
    slots = [
        {
            "day": "Viernes",
            "post_id": POST_ID,
            "image_id": ORIGINAL_DRIVE_ID,
            "post_type": "post",
        }
    ]

    mock_supabase = MagicMock()
    mock_storage = mock_supabase.storage.from_.return_value

    # 1. Recorte
    mock_storage.get_public_url.return_value = "https://storage.test/crop.jpg"
    await service._apply_slot_image(mock_supabase, proposal_id, 0, slots, POST_ID, b"crop")

    # 2. Swap 1
    mock_storage.get_public_url.return_value = "https://storage.test/swap1.jpg"
    await service._apply_slot_image(mock_supabase, proposal_id, 0, slots, POST_ID, b"swap1")

    # 3. Swap 2
    mock_storage.get_public_url.return_value = "https://storage.test/swap2.jpg"
    await service._apply_slot_image(mock_supabase, proposal_id, 0, slots, POST_ID, b"swap2")

    assert slots[0]["source_drive_id"] == ORIGINAL_DRIVE_ID
    assert slots[0]["image_id"] is None
    assert slots[0]["media_url"] == "https://storage.test/swap2.jpg"

    # Al publicar
    db = _make_chained_db(slots=slots)
    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-chained-2",
        "permalink": "https://instagram.com/p/c2",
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
            ORIGINAL_DRIVE_ID, DRIVE_FOLDER_ID
        )


# ---------------------------------------------------------------------------
# 4. Fallo parcial: si el archivado de Drive falla, la publicación NO se rompe
# ---------------------------------------------------------------------------


def test_chained_substitution_archive_failure_does_not_break_publish():
    """
    Resiliencia a fallos parciales: si el archivo original ya fue borrado de Drive
    o archive_to_published lanza una excepción, la publicación en Instagram se completa
    y el job se marca como completado (idempotencia y tolerancia a fallos).
    """
    slots = [
        {
            "day": "Jueves",
            "post_id": POST_ID,
            "image_id": None,
            "source_drive_id": ORIGINAL_DRIVE_ID,
            "media_url": "https://storage.test/final.jpg",
            "post_type": "post",
        }
    ]
    db = _make_chained_db(slots=slots)

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-chained-media-ok",
        "permalink": "https://instagram.com/p/ok",
    }

    mock_connector = MagicMock()
    mock_connector.archive_to_published.side_effect = RuntimeError(
        "Drive folder not found or already archived"
    )

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.post_cleanup.PostCleanupService"),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_connector),
    ):
        # No debe lanzar excepción
        publish_post_job(POST_ID)

        # El job queda marcado como completed a pesar del fallo de archivado
        jobs = db.table("scheduled_jobs").select("*").eq("post_id", POST_ID).execute().data
        assert jobs[0]["status"] == "completed"


# ---------------------------------------------------------------------------
# 5. Aislamiento por usuario en archivado de Drive
# ---------------------------------------------------------------------------


def test_chained_substitution_uses_post_user_id_for_connector():
    """
    Aislamiento por usuario: un post perteneciente a other_user nunca debe usar
    las credenciales de Drive de otro usuario para archivar la foto.
    """
    other_user = "user-uuid-isolated-999"
    slots = [
        {
            "day": "Viernes",
            "post_id": POST_ID,
            "image_id": None,
            "source_drive_id": ORIGINAL_DRIVE_ID,
            "media_url": "https://storage.test/final.jpg",
            "post_type": "post",
        }
    ]
    db = _make_chained_db(
        slots=slots, post_overrides={"user_id": other_user}, account_user_id=other_user
    )

    mock_publisher = MagicMock()
    mock_publisher.get_publishing_quota.return_value = None
    mock_publisher.publish_post.return_value = {
        "id": "ig-isolated",
        "permalink": "https://instagram.com/p/iso",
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

        # Debe pedir conector de other_user
        mock_get_conn.assert_called_once_with(other_user)
