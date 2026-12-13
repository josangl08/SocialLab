"""Publicación de carruseles multifoto: cada lámina con foto de Drive llega a Storage antes de publicar.

Spec (carousel-multiphoto, Ajuste del smoke 2026-11-14):
- Un carrusel de 2 a 5 láminas solo con `drive_file_id` se materializa lámina a lámina en
  Storage (`drive/<post>_slide<i>_<file>.<ext>`, ruta fija: re-ejecutar no acumula).
- La portada recortada (posts.media_url) se reutiliza en la lámina 0; no se pisan láminas ya recortadas.
- `needs_media_materialize` decide si hay que subir (portada o alguna lámina sin media_url).
- `resolve_publish_type` nunca publica un subconjunto: una lámina con foto de Drive sin media_url falla.
"""

import io
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from services import post_media
from services.publisher.instagram_publisher import resolve_publish_type


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (800, 1000), (10, 20, 30)).save(out, format="JPEG")
    return out.getvalue()


@pytest.fixture
def drive_and_storage():
    drive = MagicMock()
    drive.service.files.return_value.get.return_value.execute.return_value = {
        "name": "a.jpg",
        "mimeType": "image/jpeg",
    }
    drive.download_file_bytes.return_value = _jpeg()
    admin = MagicMock()
    storage = admin.storage.from_.return_value
    storage.get_public_url.side_effect = lambda path: f"https://storage.test/{path}"
    with (
        patch("services.google_drive_connector.get_drive_connector", return_value=drive),
        patch("services.post_media.get_supabase_admin_client", return_value=admin),
    ):
        yield drive, admin, storage


def _carousel(n: int, **extra) -> dict:
    return {
        "id": 7,
        "user_id": "u1",
        "content_format": "carousel",
        "drive_file_id": "f0",
        "media_url": None,
        "content_structure": {
            "slides": [
                {"index": i + 1, "role": "photo", "text": "", "drive_file_id": f"f{i}"}
                for i in range(n)
            ]
        },
        **extra,
    }


@pytest.mark.parametrize("n", [2, 3, 5])
def test_materialize_sube_cada_lamina_y_guarda_su_media_url(drive_and_storage, n):
    _, admin, storage = drive_and_storage
    post = _carousel(n)

    post_media.materialize_drive_media(post)

    paths = [c.args[0] for c in storage.upload.call_args_list]
    assert len(paths) == len(set(paths)) == n
    assert all(p.startswith("drive/7_slide") for p in paths)
    saved = [
        c.args[0]
        for c in admin.table.return_value.update.call_args_list
        if "content_structure" in c.args[0]
    ]
    assert saved, "no se guardó content_structure con las media_url"
    slides = saved[-1]["content_structure"]["slides"]
    assert [s["media_url"] for s in slides] == [f"https://storage.test/{p}" for p in paths]


def test_materialize_es_idempotente_misma_ruta(drive_and_storage):
    _, _, storage = drive_and_storage
    post_media.materialize_drive_media(_carousel(3))
    first = [c.args[0] for c in storage.upload.call_args_list]
    storage.upload.reset_mock()
    post_media.materialize_drive_media(_carousel(3))
    assert [c.args[0] for c in storage.upload.call_args_list] == first


def test_portada_recortada_se_reutiliza_en_la_lamina_0(drive_and_storage):
    _, _, storage = drive_and_storage
    post = _carousel(3, drive_file_id=None, media_url="https://storage.test/crops/cover.jpg")

    post_media.materialize_drive_media(post)

    paths = [c.args[0] for c in storage.upload.call_args_list]
    assert len(paths) == 2  # solo las láminas 2 y 3
    assert not any("slide0" in p or "_f0." in p for p in paths)


def test_no_pisa_laminas_ya_recortadas(drive_and_storage):
    _, _, storage = drive_and_storage
    post = _carousel(3)
    post["content_structure"]["slides"][1]["media_url"] = "https://storage.test/crops/slide_1.jpg"

    post_media.materialize_drive_media(post)

    assert len(storage.upload.call_args_list) == 2
    assert (
        post["content_structure"]["slides"][1]["media_url"]
        == "https://storage.test/crops/slide_1.jpg"
    )


def test_needs_media_materialize():
    assert post_media.needs_media_materialize(_carousel(3)) is True
    # portada subida pero láminas sin subir: sigue pendiente
    assert post_media.needs_media_materialize(_carousel(3, media_url="https://x/c.jpg")) is True
    done = _carousel(3, media_url="https://x/c.jpg")
    for s in done["content_structure"]["slides"]:
        s["media_url"] = "https://x/s.jpg"
    assert post_media.needs_media_materialize(done) is False
    # post de una foto: solo importa la portada
    assert (
        post_media.needs_media_materialize({"id": 1, "drive_file_id": "f", "media_url": None})
        is True
    )
    assert (
        post_media.needs_media_materialize(
            {"id": 1, "drive_file_id": "f", "media_url": "https://x"}
        )
        is False
    )


def test_resolve_publish_type_falla_si_una_lamina_con_foto_no_esta_subida():
    post = _carousel(3, media_url="https://x/c.jpg")
    post["content_structure"]["slides"][0]["media_url"] = "https://x/s0.jpg"
    post["content_structure"]["slides"][1]["media_url"] = (
        "https://x/s1.jpg"  # la 3 sigue solo en Drive
    )

    with pytest.raises(ValueError):
        resolve_publish_type(post)
