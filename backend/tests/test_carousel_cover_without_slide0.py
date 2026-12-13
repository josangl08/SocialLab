"""Tests adversariales desde specs/carousel-multiphoto/spec.md (bloque M).

Spec (carousel-multiphoto):
- Requirement: Publicar todas las láminas:
  The system SHALL subir a Storage cada lámina con foto de Drive antes de publicar
  y nunca publicar un subconjunto de las láminas.
- Scenario: Carrusel solo con fotos de Drive:
  WHEN se programa o publica un carrusel de 2 a 5 láminas con drive_file_id y sin media_url
  THEN cada lámina se sube a Storage con ruta fija y se publica el carrusel completo

Requisitos específicos de la tarea (SUGGESTION 2):
- Post con drive_file_id en el post, láminas 1..N con drive_file_id y lámina 0 sin él:
  materialize_drive_media sube también la portada (post.drive_file_id) a Storage
  cuando falte media_url y la lámina 0 no la aporte.
- needs_media_materialize(post) pasa a False después de la materialización completa.
"""

import copy
import io
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from services.post_media import materialize_drive_media, needs_media_materialize
from tests.fake_supabase import FakeSupabase


def _jpeg_bytes() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (800, 1000), (40, 50, 60)).save(out, format="JPEG")
    return out.getvalue()


@pytest.fixture
def drive_mock():
    drive = MagicMock()
    drive.service.files.return_value.get.return_value.execute.return_value = {
        "name": "photo.jpg",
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
# 1. Portada del post se sube cuando la lámina 0 no tiene drive_file_id
# ---------------------------------------------------------------------------


def test_materialize_sube_portada_cuando_lamina_0_no_tiene_drive_file_id(
    drive_mock, fake_admin_storage
):
    """
    WHEN un post carrusel tiene drive_file_id a nivel de post, media_url=None,
         láminas 1..N con drive_file_id pero la lámina 0 no tiene drive_file_id
    THEN materialize_drive_media descarga y sube también la portada (post.drive_file_id) a Storage
    AND post['media_url'] queda relleno con la URL de la portada
    AND needs_media_materialize(post) pasa a False tras finalizar la subida.
    """
    post = {
        "id": 301,
        "user_id": "usr-drive-301",
        "content_format": "carousel",
        "post_type": "post",
        "drive_file_id": "drive_cover_file_999",
        "media_url": None,
        "content_structure": {
            "slides": [
                {
                    "index": 0,
                    "role": "cover",
                    "text": "Portada sin drive_file_id propio (toma el del post)",
                },
                {
                    "index": 1,
                    "role": "idea",
                    "drive_file_id": "drive_slide_1_file",
                    "text": "Segunda lámina con foto propia",
                },
                {
                    "index": 2,
                    "role": "cta",
                    "drive_file_id": "drive_slide_2_file",
                    "text": "Tercera lámina con foto propia",
                },
            ]
        },
    }

    # Precondición: el post necesita materializarse
    assert needs_media_materialize(post) is True

    fake_db = FakeSupabase({"posts": [copy.deepcopy(post)]})
    fake_admin = MagicMock()
    fake_admin.storage.from_.return_value = fake_admin_storage
    fake_admin.table.side_effect = fake_db.table

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=fake_admin),
    ):
        result_url = materialize_drive_media(post)

    # 1. La portada debe haberse descargado y subido a Storage
    downloaded_ids = [call.args[0] for call in drive_mock.download_file_bytes.call_args_list]
    assert "drive_cover_file_999" in downloaded_ids, (
        f"Se esperaba descargar la portada 'drive_cover_file_999'. Descargados: {downloaded_ids}"
    )
    assert "drive_slide_1_file" in downloaded_ids
    assert "drive_slide_2_file" in downloaded_ids

    # 2. post['media_url'] debe quedar relleno y no vacío
    assert post.get("media_url") is not None and post.get("media_url") != "", (
        f"post['media_url'] debe quedar poblado tras materialize_drive_media: {post.get('media_url')}"
    )
    assert result_url == post["media_url"]

    # 3. La lámina 0 debe tener media_url (o tomar la portada) y las láminas 1 y 2 también
    slides = post["content_structure"]["slides"]
    assert slides[0].get("media_url") == post["media_url"]
    assert slides[1].get("media_url") is not None
    assert slides[2].get("media_url") is not None

    # 4. En base de datos, el post se actualizó con media_url
    updated_post = fake_db.store["posts"][0]
    assert updated_post.get("media_url") is not None

    # 5. Tras la subida completa, needs_media_materialize debe ser False
    assert needs_media_materialize(post) is False, (
        "needs_media_materialize(post) debe ser False una vez subida la portada y todas las láminas"
    )


# ---------------------------------------------------------------------------
# 2. Idempotencia: no vuelve a descargar si la portada ya tiene media_url
# ---------------------------------------------------------------------------


def test_materialize_con_portada_ya_subida_no_la_vuelve_a_descargar(drive_mock, fake_admin_storage):
    """
    WHEN la portada ya tiene media_url en post['media_url'], pero faltan láminas
    THEN solo se descargan y suben las láminas pendientes sin re-descargar la portada.
    """
    post = {
        "id": 302,
        "user_id": "usr-drive-302",
        "content_format": "carousel",
        "post_type": "post",
        "drive_file_id": "drive_cover_already_uploaded",
        "media_url": "https://storage.test/already_cover.jpg",
        "content_structure": {
            "slides": [
                {
                    "index": 0,
                    "role": "cover",
                    "media_url": "https://storage.test/already_cover.jpg",
                },
                {
                    "index": 1,
                    "role": "idea",
                    "drive_file_id": "drive_slide_pending",
                },
            ]
        },
    }

    assert needs_media_materialize(post) is True

    fake_db = FakeSupabase({"posts": [copy.deepcopy(post)]})
    fake_admin = MagicMock()
    fake_admin.storage.from_.return_value = fake_admin_storage
    fake_admin.table.side_effect = fake_db.table

    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive_mock),
        patch("services.post_media.get_supabase_admin_client", return_value=fake_admin),
    ):
        materialize_drive_media(post)

    downloaded_ids = [call.args[0] for call in drive_mock.download_file_bytes.call_args_list]
    assert "drive_cover_already_uploaded" not in downloaded_ids, (
        "No debe re-descargar la portada si ya tiene media_url"
    )
    assert "drive_slide_pending" in downloaded_ids
    assert needs_media_materialize(post) is False
