# ABOUTME: Tests con adversarial-tests para crop_to_feed en services/post_media.py.
# Verifica recorte exacto al feed (4:5 a 1.91:1), anchors, límites, EXIF/MPO y resolución.

import io
import os
import pytest
from PIL import Image

from services import post_media


def _solid_image_bytes(fmt: str, size=(3000, 4000), color=(100, 150, 200)) -> bytes:
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    img.save(out, format=fmt, quality=95) if fmt == "JPEG" else img.save(out, format=fmt)
    return out.getvalue()


# ---------------------------------------------------------------------------
# 1. Proporción del feed y conservación de la máxima resolución
# ---------------------------------------------------------------------------


def test_crop_to_feed_vertical_keeps_original_width_and_ratio_4_5():
    """
    Foto 3:4 (ej. 3000x4000) recortada a 4:5 debe conservar el ancho original intacto
    (3000 px) y recortar la altura sobrante a 3750 px (3000 * 5 / 4).
    """
    original = _solid_image_bytes("JPEG", size=(3000, 4000))
    result = post_media.crop_to_feed(original, anchor=0.5)

    assert result is not None
    assert isinstance(result, bytes)
    with Image.open(io.BytesIO(result)) as img:
        assert img.format == "JPEG"
        assert img.size == (3000, 3750)
        assert img.size[0] == 3000


def test_crop_to_feed_panoramic_keeps_original_height_and_ratio_1_91_1():
    """
    Foto panorámica (ej. 3820x1000, ratio 3.82) debe recortarse a 1.91:1 conservando
    la altura original intacta (1000 px) y recortando el ancho sobrante a 1910 px.
    """
    original = _solid_image_bytes("JPEG", size=(3820, 1000))
    result = post_media.crop_to_feed(original, anchor=0.5)

    assert result is not None
    with Image.open(io.BytesIO(result)) as img:
        assert img.format == "JPEG"
        assert img.size == (1910, 1000)
        assert img.size[1] == 1000


# ---------------------------------------------------------------------------
# 2. Desplazamiento por anchor (0 = arriba/izq, 0.5 = centro, 1 = abajo/der)
# ---------------------------------------------------------------------------


def test_crop_to_feed_anchor_vertical_bands():
    """
    Comprobar píxeles de una imagen con bandas horizontales al desplazar anchor:
    - Altura total 4000, ancho 3000. Recorte a 3750 px (sobran 250 px).
    - Banda superior [0:250] es ROJA (255, 0, 0).
    - Banda intermedia [250:3750] es BLANCA (255, 255, 255).
    - Banda inferior [3750:4000] es AZUL (0, 0, 255).

    Con anchor 0 (arriba): se conservan [0:3750] -> la fila y=0 es ROJA y la fila inferior es BLANCA (se recortó el azul).
    Con anchor 1 (abajo): se conservan [250:4000] -> la fila y=0 es BLANCA (se recortó el rojo) y la última fila es AZUL.
    """
    img = Image.new("RGB", (3000, 4000), (255, 255, 255))
    # Pintar banda superior roja y banda inferior azul
    for y in range(250):
        for x in range(3000):
            img.putpixel((x, y), (255, 0, 0))
    for y in range(3750, 4000):
        for x in range(3000):
            img.putpixel((x, y), (0, 0, 255))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=100)
    data = buf.getvalue()

    # Anchor 0 -> arriba
    top_crop = post_media.crop_to_feed(data, anchor=0.0)
    assert top_crop is not None
    with Image.open(io.BytesIO(top_crop)) as cropped:
        assert cropped.size == (3000, 3750)
        # Fila superior debe ser roja
        r, g, b = cropped.getpixel((1500, 0))
        assert r > 200 and g < 50 and b < 50
        # Fila inferior debe ser blanca (no azul)
        r_bot, g_bot, b_bot = cropped.getpixel((1500, 3749))
        assert r_bot > 200 and g_bot > 200 and b_bot > 200

    # Anchor 1 -> abajo
    bottom_crop = post_media.crop_to_feed(data, anchor=1.0)
    assert bottom_crop is not None
    with Image.open(io.BytesIO(bottom_crop)) as cropped:
        assert cropped.size == (3000, 3750)
        # Fila superior debe ser blanca (se recortó la banda roja)
        r, g, b = cropped.getpixel((1500, 0))
        assert r > 200 and g > 200 and b > 200
        # Fila inferior debe ser azul
        r_bot, g_bot, b_bot = cropped.getpixel((1500, 3749))
        assert r_bot < 50 and g_bot < 50 and b_bot > 200


def test_crop_to_feed_anchor_horizontal_bands():
    """
    Comprobar desplazamiento horizontal en imagen panorámica:
    - Ancho 4000, alto 1000. Recorte a 1910x1000 (sobran 2090 px en el ancho).
    - Banda izquierda [0:1000] es ROJA (255, 0, 0).
    - Banda intermedia [1000:3000] es BLANCA (255, 255, 255).
    - Banda derecha [3000:4000] es AZUL (0, 0, 255).

    Con anchor 0 (izquierda): se conservan [0:1910] -> x=0 es ROJO, x=1909 es BLANCO.
    Con anchor 1 (derecha): se conservan [2090:4000] -> x=0 es BLANCO, x=1909 es AZUL.
    """
    img = Image.new("RGB", (4000, 1000), (255, 255, 255))
    for x in range(1000):
        for y in range(1000):
            img.putpixel((x, y), (255, 0, 0))
    for x in range(3000, 4000):
        for y in range(1000):
            img.putpixel((x, y), (0, 0, 255))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=100)
    data = buf.getvalue()

    # Anchor 0 -> izquierda
    left_crop = post_media.crop_to_feed(data, anchor=0.0)
    assert left_crop is not None
    with Image.open(io.BytesIO(left_crop)) as cropped:
        assert cropped.size == (1910, 1000)
        r, g, b = cropped.getpixel((0, 500))
        assert r > 200 and g < 50 and b < 50
        r_end, g_end, b_end = cropped.getpixel((1909, 500))
        assert r_end > 200 and g_end > 200 and b_end > 200

    # Anchor 1 -> derecha
    right_crop = post_media.crop_to_feed(data, anchor=1.0)
    assert right_crop is not None
    with Image.open(io.BytesIO(right_crop)) as cropped:
        assert cropped.size == (1910, 1000)
        r, g, b = cropped.getpixel((0, 500))
        assert r > 200 and g > 200 and b > 200
        r_end, g_end, b_end = cropped.getpixel((1909, 500))
        assert r_end < 50 and g_end < 50 and b_end > 200


# ---------------------------------------------------------------------------
# 3. Imagen que ya cabe -> None
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "size",
    [
        (1000, 1000),  # 1:1 cuadrado
        (800, 1000),  # 4:5 vertical exacto
        (1910, 1000),  # 1.91:1 horizontal exacto
        (1600, 1000),  # 1.6:1 intermedio
        (1080, 1350),  # 4:5 típico de Instagram
    ],
)
def test_crop_to_feed_returns_none_when_already_in_ratio(size):
    original = _solid_image_bytes("JPEG", size=size)
    assert post_media.crop_to_feed(original) is None


# ---------------------------------------------------------------------------
# 4. Límites de anchor fuera de [0, 1] y tamaño ≤ 8 MB
# ---------------------------------------------------------------------------


def test_crop_to_feed_clamps_anchor_outside_bounds():
    original = _solid_image_bytes("JPEG", size=(3000, 4000))
    crop_neg = post_media.crop_to_feed(original, anchor=-0.5)
    crop_zero = post_media.crop_to_feed(original, anchor=0.0)
    crop_excess = post_media.crop_to_feed(original, anchor=1.75)
    crop_one = post_media.crop_to_feed(original, anchor=1.0)

    assert crop_neg == crop_zero
    assert crop_excess == crop_one


def test_crop_to_feed_result_fits_within_8mb_limit():
    # Imagen con ruido de alta frecuencia para forzar peso
    raw = Image.frombytes("RGB", (3000, 4000), os.urandom(3000 * 4000 * 3))
    buf = io.BytesIO()
    raw.save(buf, format="JPEG", quality=100)
    data = buf.getvalue()

    result = post_media.crop_to_feed(data, anchor=0.5)
    assert result is not None
    assert len(result) <= post_media.INSTAGRAM_IMAGE_MAX_BYTES
    with Image.open(io.BytesIO(result)) as img:
        assert img.format == "JPEG"


# ---------------------------------------------------------------------------
# 5. Formatos MPO y HEIC / EXIF con orientación
# ---------------------------------------------------------------------------


def test_crop_to_feed_handles_mpo_format():
    """
    Las fotos de iPhone retrato en formato MPO deben ser recortadas a JPEG feed
    sin fallar por multi-frame.
    """
    img1 = Image.new("RGB", (300, 400), (30, 60, 90))
    img2 = Image.new("RGB", (300, 400), (10, 20, 30))
    buf = io.BytesIO()
    img1.save(buf, format="MPO", save_all=True, append_images=[img2])
    data = buf.getvalue()

    result = post_media.crop_to_feed(data, anchor=0.5)
    assert result is not None
    with Image.open(io.BytesIO(result)) as out_img:
        assert out_img.format == "JPEG"
        assert out_img.size == (300, 375)


def test_crop_to_feed_handles_heic():
    """
    Imágenes HEIC deben convertirse a JPEG recortado a 4:5.
    """
    original_heic = _solid_image_bytes("HEIF", size=(300, 400))
    result = post_media.crop_to_feed(original_heic, anchor=0.5)

    assert result is not None
    with Image.open(io.BytesIO(result)) as img:
        assert img.format == "JPEG"
        assert img.size == (300, 375)


def test_crop_to_feed_applies_exif_rotation():
    """
    Una imagen con orientación EXIF 6 (90° en sentido horario) con dimensiones físicas 400x300
    se visualiza vertical como 300x400 (3:4). El recorte al feed debe resultar en 300x375 (4:5)
    en JPEG con la orientación ya normalizada.
    """
    img = Image.new("RGB", (400, 300), (50, 100, 150))
    exif = img.getexif()
    exif[0x0112] = 6  # 90° CW
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    data = buf.getvalue()

    result = post_media.crop_to_feed(data, anchor=0.5)
    assert result is not None
    with Image.open(io.BytesIO(result)) as out_img:
        assert out_img.format == "JPEG"
        assert out_img.size == (300, 375)
