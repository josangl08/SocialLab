"""Tests adversariales desde specs/carousel-multiphoto/spec.md para subida parcial de láminas.

Spec (Requirement: Publicar todas las láminas):
- Scenario: Carrusel solo con fotos de Drive:
  - Cada lámina con foto de Drive se sube a Storage antes de publicar.
  - Si la subida de una lámina falla a mitad de proceso, las láminas ya subidas
    conservan su media_url guardado en la base de datos (posts.content_structure).
  - El reintento de subida solo procesa las láminas pendientes (sin duplicar subidas).
- Scenario: Lámina sin subir:
  - Si una lámina con foto de Drive no tiene media_url al publicar, publish_post_job
    debe fallar el trabajo sin publicar en Instagram ni degradar a FEED de una sola foto.
"""

import copy
import io
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from services import post_media
from services.publisher.instagram_publisher import InstagramPublisher, resolve_publish_type
from services.scheduler.post_scheduler import publish_post_job
from tests.fake_supabase import FakeSupabase


def _jpeg_bytes() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (800, 1000), (40, 50, 60)).save(out, format="JPEG")
    return out.getvalue()


def _make_carousel_post(post_id: int = 701, num_slides: int = 3, **extra) -> dict:
    slides = [
        {
            "index": i + 1,
            "role": "photo",
            "text": f"Lámina {i + 1}",
            "drive_file_id": f"drive_file_{i}",
            "media_url": None,
        }
        for i in range(num_slides)
    ]
    post = {
        "id": post_id,
        "user_id": "user-uuid-carousel",
        "content_format": "carousel",
        "post_type": "post",
        "status": "scheduled",
        "drive_file_id": "drive_file_0",
        "media_url": None,
        "content": "Carrusel de prueba",
        "content_structure": {"slides": slides},
    }
    post.update(extra)
    return post


@pytest.fixture
def drive_mock():
    drive = MagicMock()
    drive.service.files.return_value.get.return_value.execute.return_value = {
        "name": "foto.jpg",
        "mimeType": "image/jpeg",
    }
    drive.download_file_bytes.return_value = _jpeg_bytes()
    return drive


@pytest.fixture
def fake_admin_storage():
    storage = MagicMock()
    storage.get_public_url.side_effect = lambda path: f"https://storage.test/{path}"
    return storage


# ---------------------------------------------------------------------------
# 1. Fallo en la lámina N de materialize_drive_media conserva media_url guardado
# ---------------------------------------------------------------------------


def test_materialize_drive_media_partial_failure_saves_already_uploaded_slides(
    drive_mock, fake_admin_storage
):
    """
    WHEN falla la lámina N durante materialize_drive_media (ej. lámina 3 de 3),
    THEN las láminas ya subidas (1 y 2) conservan su media_url guardado en la base de datos
    (content_structure y media_url de portada si es la lámina 0) tras cada subida,
    no solo al final del bucle.
    """
    post_data = _make_carousel_post(post_id=701, num_slides=3)
    fake_db = FakeSupabase({"posts": [copy.deepcopy(post_data)]})

    admin = MagicMock()
    admin.table.side_effect = fake_db.table
    admin.storage.from_.return_value = fake_admin_storage

    # Falla al descargar la tercera lámina (drive_file_2)
    def _download_side_effect(file_id: str):
        if file_id == "drive_file_2":
            raise ValueError("Error de red descargando lámina 3 de Drive")
        return _jpeg_bytes()

    drive_mock.download_file_bytes.side_effect = _download_side_effect

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
    ):
        with pytest.raises(ValueError, match="Error de red descargando lámina 3 de Drive"):
            post_media.materialize_drive_media(post_data)

    # 1. Se intentó subir a Storage las láminas 0 y 1
    uploaded_paths = [c.args[0] for c in fake_admin_storage.upload.call_args_list]
    assert len(uploaded_paths) == 2, (
        f"Debieron subirse exactamente 2 láminas a Storage, se subieron: {uploaded_paths}"
    )
    assert "drive/701_slide0_drive_file_0.jpg" in uploaded_paths[0]
    assert "drive/701_slide1_drive_file_1.jpg" in uploaded_paths[1]

    # 2. La base de datos DEBE haber guardado content_structure con las láminas ya subidas tras cada una
    db_post = fake_db.store["posts"][0]
    saved_slides = (db_post.get("content_structure") or {}).get("slides") or []
    assert len(saved_slides) == 3

    assert (
        saved_slides[0].get("media_url") == "https://storage.test/drive/701_slide0_drive_file_0.jpg"
    ), "La lámina 0 debe tener su media_url guardado en DB tras su subida"
    assert (
        saved_slides[1].get("media_url") == "https://storage.test/drive/701_slide1_drive_file_1.jpg"
    ), "La lámina 1 debe tener su media_url guardado en DB tras su subida"
    assert saved_slides[2].get("media_url") is None, "La lámina 2 falló y no debe tener media_url"

    # La portada del post también debe haberse persistido en DB al subir la lámina 0
    assert db_post.get("media_url") == "https://storage.test/drive/701_slide0_drive_file_0.jpg", (
        "El media_url de portada del post debe haberse guardado en DB con la lámina 0"
    )


def test_materialize_drive_media_preserves_existing_cover_and_saves_intermediate_slides(
    drive_mock, fake_admin_storage
):
    """
    WHEN la portada ya tiene media_url (recortada o subida) y la lámina 2 falla,
    THEN la portada se conserva intacta y la lámina 1 conserva su media_url guardado en DB.
    """
    post_data = _make_carousel_post(post_id=706, num_slides=3)
    existing_cover = "https://storage.test/crops/cover_crop.jpg"
    post_data["media_url"] = existing_cover
    post_data["content_structure"]["slides"][0]["media_url"] = existing_cover

    fake_db = FakeSupabase({"posts": [copy.deepcopy(post_data)]})
    admin = MagicMock()
    admin.table.side_effect = fake_db.table
    admin.storage.from_.return_value = fake_admin_storage

    def _download_side_effect(file_id: str):
        if file_id == "drive_file_2":
            raise ValueError("Error de red descargando lámina 2")
        return _jpeg_bytes()

    drive_mock.download_file_bytes.side_effect = _download_side_effect

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
    ):
        with pytest.raises(ValueError, match="Error de red descargando lámina 2"):
            post_media.materialize_drive_media(post_data)

    db_post = fake_db.store["posts"][0]
    # La portada original se conserva
    assert db_post.get("media_url") == existing_cover
    saved_slides = (db_post.get("content_structure") or {}).get("slides") or []
    assert saved_slides[0].get("media_url") == existing_cover
    # La lámina 1 se subió y debe estar guardada en BD
    assert (
        saved_slides[1].get("media_url") == "https://storage.test/drive/706_slide1_drive_file_1.jpg"
    ), "La lámina 1 debe haberse guardado en DB a pesar de que la lámina 2 falló"


# ---------------------------------------------------------------------------
# 2. Reintento tras fallo parcial solo sube las láminas pendientes (sin duplicados)
# ---------------------------------------------------------------------------


def test_materialize_drive_media_retry_only_uploads_pending_slides(drive_mock, fake_admin_storage):
    """
    WHEN se reintenta materialize_drive_media sobre un post con láminas ya subidas,
    THEN el reintento solo sube a Storage las láminas pendientes y no duplica las ya existentes.
    """
    # Post con láminas 0 y 1 ya materializadas en DB, lámina 2 pendiente
    post_data = _make_carousel_post(post_id=702, num_slides=3)
    post_data["media_url"] = "https://storage.test/drive/702_slide0_drive_file_0.jpg"
    post_data["content_structure"]["slides"][0]["media_url"] = (
        "https://storage.test/drive/702_slide0_drive_file_0.jpg"
    )
    post_data["content_structure"]["slides"][1]["media_url"] = (
        "https://storage.test/drive/702_slide1_drive_file_1.jpg"
    )
    # Lámina 2 no tiene media_url
    assert post_data["content_structure"]["slides"][2].get("media_url") is None

    fake_db = FakeSupabase({"posts": [copy.deepcopy(post_data)]})

    admin = MagicMock()
    admin.table.side_effect = fake_db.table
    admin.storage.from_.return_value = fake_admin_storage

    # En este reintento, todas las descargas tienen éxito
    drive_mock.download_file_bytes.return_value = _jpeg_bytes()

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
    ):
        post_media.materialize_drive_media(post_data)

    # Solo debe haberse subido la lámina 2 (1 subida en total)
    uploaded_paths = [c.args[0] for c in fake_admin_storage.upload.call_args_list]
    assert len(uploaded_paths) == 1, (
        f"El reintento solo debió subir la lámina 2, subió: {uploaded_paths}"
    )
    assert "drive/702_slide2_drive_file_2.jpg" in uploaded_paths[0]

    # No se debió volver a descargar ni subir drive_file_0 ni drive_file_1
    downloaded_files = [c.args[0] for c in drive_mock.download_file_bytes.call_args_list]
    assert downloaded_files == ["drive_file_2"]

    # El post en BD ahora tiene las 3 láminas completas
    db_post = fake_db.store["posts"][0]
    final_slides = (db_post.get("content_structure") or {}).get("slides") or []
    assert all(s.get("media_url") for s in final_slides), (
        "Todas las láminas deben tener media_url tras el reintento"
    )


# ---------------------------------------------------------------------------
# 3. Flujo completo: fallo parcial -> estado en BD -> reintento sin duplicados
# ---------------------------------------------------------------------------


def test_materialize_drive_media_lifecycle_failure_then_retry(drive_mock, fake_admin_storage):
    """
    Flujo adversarial completo:
    1. materialize_drive_media falla en lámina 2 -> láminas 0 y 1 quedan guardadas en BD.
    2. Reintento leyendo el post de BD -> solo sube la lámina 2, sin duplicar láminas 0 y 1.
    """
    post_data = _make_carousel_post(post_id=705, num_slides=3)
    fake_db = FakeSupabase({"posts": [copy.deepcopy(post_data)]})

    admin = MagicMock()
    admin.table.side_effect = fake_db.table
    admin.storage.from_.return_value = fake_admin_storage

    # Paso 1: Falla en lámina 2
    drive_mock.download_file_bytes.side_effect = lambda fid: (
        _jpeg_bytes()
        if fid != "drive_file_2"
        else (_ for _ in ()).throw(ValueError("Drive error f2"))
    )

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
    ):
        with pytest.raises(ValueError, match="Drive error f2"):
            post_media.materialize_drive_media(post_data)

    # Verificamos que BD tiene las láminas 0 y 1 guardadas
    db_post_after_failure = fake_db.store["posts"][0]
    slides_after_failure = (db_post_after_failure.get("content_structure") or {}).get(
        "slides"
    ) or []
    assert slides_after_failure[0].get("media_url") is not None, "Lámina 0 debe estar en BD"
    assert slides_after_failure[1].get("media_url") is not None, "Lámina 1 debe estar en BD"
    assert slides_after_failure[2].get("media_url") is None, "Lámina 2 no debe estar en BD"

    # Paso 2: Reintento con el post tal como quedó en BD
    fake_admin_storage.upload.reset_mock()
    drive_mock.download_file_bytes.side_effect = None
    drive_mock.download_file_bytes.return_value = _jpeg_bytes()

    post_for_retry = copy.deepcopy(db_post_after_failure)

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
    ):
        post_media.materialize_drive_media(post_for_retry)

    # Solo subió la lámina 2
    uploaded = [c.args[0] for c in fake_admin_storage.upload.call_args_list]
    assert len(uploaded) == 1, (
        f"El reintento solo debió subir 1 lámina pendiente, subió: {uploaded}"
    )
    assert "drive/705_slide2_drive_file_2.jpg" in uploaded[0]


# ---------------------------------------------------------------------------
# 4. publish_post_job con lámina drive_file_id sin media_url falla sin publicar ni degradar a FEED
# ---------------------------------------------------------------------------


def test_publish_post_job_with_unmaterialized_drive_slide_fails_without_publishing(
    drive_mock, fake_admin_storage
):
    """
    Scenario: Lámina sin subir
    WHEN publish_post_job se ejecuta sobre un carrusel donde una lámina con foto de Drive falla al materializarse,
    THEN el job falla (o programa reintento en scheduled_jobs) sin llamar a publisher.publish_post
    y NUNCA se degrada a FEED de una sola foto.
    """
    post_id = 703
    post_data = _make_carousel_post(post_id=post_id, num_slides=3)
    account_data = {
        "id": 1,
        "user_id": post_data["user_id"],
        "is_active": True,
        "telegram_chat_id": None,
        "drive_folder_id": None,
    }
    job_data = {
        "id": 100,
        "post_id": post_id,
        "status": "pending",
        "retry_count": 0,
        "max_retries": 3,
    }

    fake_db = FakeSupabase(
        {
            "posts": [copy.deepcopy(post_data)],
            "instagram_accounts": [account_data],
            "scheduled_jobs": [job_data],
        }
    )

    admin = MagicMock()
    admin.table.side_effect = fake_db.table
    admin.storage.from_.return_value = fake_admin_storage

    # La lámina 2 falla al descargarse de Drive durante el job
    def _download_side_effect(file_id: str):
        if file_id == "drive_file_2":
            raise ValueError("Fallo de descarga Drive en lámina 2 durante publish_post_job")
        return _jpeg_bytes()

    drive_mock.download_file_bytes.side_effect = _download_side_effect

    mock_publisher = MagicMock(spec=InstagramPublisher)
    mock_publisher.get_publishing_quota.return_value = None

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=admin),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.scheduler.post_scheduler.PostScheduler"),
    ):
        with pytest.raises(
            ValueError, match="Fallo de descarga Drive en lámina 2 durante publish_post_job"
        ):
            publish_post_job(post_id)

    # 1. El publicador de Instagram NUNCA debe llamarse (no publica ni degrada a FEED)
    mock_publisher.publish_post.assert_not_called()

    # 2. El post NO debe estar marcado como published
    db_post = fake_db.store["posts"][0]
    assert db_post.get("status") != "published", (
        "El post no debe marcarse como publicado si falló una lámina"
    )

    # 3. El job no debe estar completado (debe estar en retrying o failed)
    db_job = fake_db.store["scheduled_jobs"][0]
    assert db_job.get("status") in ("retrying", "failed"), (
        f"El job debe fallar o reprogramarse, estado: {db_job.get('status')}"
    )


def test_publish_post_job_refuses_to_degrade_carousel_when_drive_slide_missing_media_url():
    """
    Defensa en profundidad: si un carrusel llega a publish_post_job con una lámina con drive_file_id
    sin media_url (y por cualquier motivo no se materializó), el job falla sin llamar a publish_post
    y sin degradar a FEED.
    """
    post_id = 704
    post_data = _make_carousel_post(post_id=post_id, num_slides=3)
    # Lámina 0 tiene media_url, lámina 1 tiene media_url, lámina 2 solo tiene drive_file_id
    post_data["media_url"] = "https://storage.test/cover.jpg"
    post_data["content_structure"]["slides"][0]["media_url"] = "https://storage.test/cover.jpg"
    post_data["content_structure"]["slides"][1]["media_url"] = "https://storage.test/s1.jpg"
    post_data["content_structure"]["slides"][2]["media_url"] = None

    account_data = {
        "id": 1,
        "user_id": post_data["user_id"],
        "is_active": True,
        "telegram_chat_id": None,
        "drive_folder_id": None,
    }
    job_data = {
        "id": 101,
        "post_id": post_id,
        "status": "pending",
        "retry_count": 0,
        "max_retries": 3,
    }

    fake_db = FakeSupabase(
        {
            "posts": [copy.deepcopy(post_data)],
            "instagram_accounts": [account_data],
            "scheduled_jobs": [job_data],
        }
    )

    admin = MagicMock()
    admin.table.side_effect = fake_db.table

    mock_publisher = MagicMock(spec=InstagramPublisher)
    mock_publisher.get_publishing_quota.return_value = None

    # Forzamos que materialize_drive_media falle o no haga nada
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=admin),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=mock_publisher),
        patch(
            "services.post_media.materialize_drive_media",
            side_effect=ValueError("Drive no disponible"),
        ),
        patch("services.scheduler.post_scheduler.PostScheduler"),
    ):
        with pytest.raises(ValueError, match="Drive no disponible"):
            publish_post_job(post_id)

    # Nunca publica
    mock_publisher.publish_post.assert_not_called()

    # El post no es published
    db_post = fake_db.store["posts"][0]
    assert db_post.get("status") != "published"
