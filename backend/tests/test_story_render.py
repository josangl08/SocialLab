"""Tests adversariales para el pintado de texto sobre fotos de Stories (AD-7, block 6)."""

import io

import pillow_heif
import pytest
from PIL import Image, ImageChops

from services.story_render import render_frame, sanitize_story_text

pillow_heif.register_heif_opener()

MAX_JPEG_BYTES = 8 * 1024 * 1024


def _make_image_bytes(
    size: tuple[int, int],
    color: tuple[int, int, int] = (255, 255, 255),
    fmt: str = "JPEG",
    exif_orientation: int | None = None,
) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    if exif_orientation is not None:
        exif = img.getexif()
        exif[0x0112] = exif_orientation
        img.save(buf, format=fmt, exif=exif)
    else:
        img.save(buf, format=fmt)
    return buf.getvalue()


def _open_result(data: bytes) -> Image.Image:
    assert isinstance(data, bytes)
    assert 0 < len(data) <= MAX_JPEG_BYTES
    img = Image.open(io.BytesIO(data))
    assert img.format == "JPEG"
    assert img.size == (1080, 1920)
    return img.convert("RGB")


def _min_channel_in_box(img: Image.Image, box: tuple[int, int, int, int]) -> int:
    crop = img.crop(box)
    extrema = crop.getextrema()
    return min(lo for lo, _hi in extrema)


def _has_dark_pixels_in_box(img: Image.Image, box: tuple[int, int, int, int]) -> bool:
    return _min_channel_in_box(img, box) < 120


@pytest.mark.parametrize(
    "photo_bytes",
    [
        _make_image_bytes((900, 1600), color=(240, 220, 200), fmt="JPEG"),
        _make_image_bytes((1920, 1080), color=(200, 220, 240), fmt="JPEG"),
        _make_image_bytes((1000, 1500), color=(220, 240, 220), fmt="HEIF"),
        _make_image_bytes((1600, 900), color=(230, 230, 230), fmt="JPEG", exif_orientation=6),
    ],
    ids=["vertical", "horizontal", "heic", "exif-rotated"],
)
def test_render_frame_outputs_1080x1920_jpeg_within_8mb(photo_bytes: bytes) -> None:
    out = render_frame(photo_bytes, "Desayuno en Satok")
    _open_result(out)


def test_exif_orientation_rotates_before_cropping() -> None:
    # Imagen asimétrica: mitad izquierda roja, mitad derecha azul, rotada EXIF 6 (90° CW)
    img = Image.new("RGB", (800, 400), (255, 0, 0))
    right = Image.new("RGB", (400, 400), (0, 0, 255))
    img.paste(right, (400, 0))
    exif = img.getexif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)

    out = _open_result(render_frame(buf.getvalue(), ""))
    top_px = out.getpixel((540, 100))
    bottom_px = out.getpixel((540, 1820))
    assert isinstance(top_px, tuple) and isinstance(bottom_px, tuple)
    # Tras rotar 90° en sentido horario, la mitad roja queda arriba y la azul abajo
    assert top_px[0] > 180 and top_px[2] < 80
    assert bottom_px[2] > 180 and bottom_px[0] < 80


def test_spanish_characters_render_visibly_without_missing_glyphs() -> None:
    white = _make_image_bytes((1080, 1920), color=(255, 255, 255))
    empty_out = _open_result(render_frame(white, ""))
    es_text = "¿Qué desayunas mañana, señor? ¡Árbol útil!"
    es_out = _open_result(render_frame(white, es_text))
    notdef_out = _open_result(render_frame(white, "\ufffd" * len(es_text)))

    # El texto español pinta algo distinto de la imagen vacía y distinto de caracteres ausentes
    assert ImageChops.difference(empty_out, es_out).getbbox() is not None
    assert ImageChops.difference(es_out, notdef_out).getbbox() is not None


def test_emojis_are_omitted_and_reported() -> None:
    white = _make_image_bytes((1080, 1920), color=(255, 255, 255))

    clean_only_emoji, omitted_only = sanitize_story_text("🎉🔥😀")
    assert omitted_only is True
    assert clean_only_emoji.strip() == ""

    # Texto solo de emojis produce la misma imagen que texto vacío (sin cuadrados vacíos)
    assert render_frame(white, "🎉🔥😀") == render_frame(white, "")

    clean_mixed, omitted_mixed = sanitize_story_text("Hola 😀 mundo")
    assert omitted_mixed is True
    assert "😀" not in clean_mixed
    assert "Hola" in clean_mixed and "mundo" in clean_mixed

    # Texto sin emojis no marca omisión
    plain, omitted_plain = sanitize_story_text("¿Café o té?")
    assert omitted_plain is False
    assert plain == "¿Café o té?"


@pytest.mark.parametrize(
    "text",
    [
        "",
        " ".join(["Mercado"] * 90),
        "A" * 120,
    ],
    ids=["empty", "very-long", "unbreakable-word"],
)
def test_text_stays_inside_story_safe_zone(text: str) -> None:
    white = _make_image_bytes((1080, 1920), color=(255, 255, 255))
    out = _open_result(render_frame(white, text))

    # Zona superior tapada por Instagram (8 % = ~154 px) libre de píxeles oscuros
    assert not _has_dark_pixels_in_box(out, (0, 0, 1080, 145))

    if not text:
        # Sin texto no se dibuja degradado ni barra en ninguna zona
        assert not _has_dark_pixels_in_box(out, (0, 145, 32, 1770))
        assert not _has_dark_pixels_in_box(out, (1048, 145, 1080, 1770))
        assert not _has_dark_pixels_in_box(out, (0, 1775, 1080, 1920))
        return

    # En estilo `title` (AD-17, default en 9:16), el degradado inferior empieza en y=900:
    # arriba del degradado los márgenes laterales siguen limpios
    assert not _has_dark_pixels_in_box(out, (0, 145, 32, 895))
    assert not _has_dark_pixels_in_box(out, (1048, 145, 1080, 895))
    # Dentro de la zona segura hay texto/degradado visible
    assert _has_dark_pixels_in_box(out, (32, 154, 1048, 1766))
    # Sobre la zona opaca del degradado (y >= 1650) no hay texto ni barra blanca desbordando
    for box in ((0, 1650, 32, 1920), (1048, 1650, 1080, 1920), (0, 1775, 1080, 1920)):
        extrema = out.crop(box).getextrema()
        assert max(hi for _lo, hi in extrema) < 120


def test_invalid_bytes_raise_value_error() -> None:
    with pytest.raises(ValueError):
        render_frame(b"esto no es una imagen valida", "Texto")


def test_deterministic_output_for_same_photo_and_text() -> None:
    photo = _make_image_bytes((1080, 1920), color=(180, 190, 200))
    out1 = render_frame(photo, "Son las seis de la mañana y Satok ya está lleno.")
    out2 = render_frame(photo, "Son las seis de la mañana y Satok ya está lleno.")
    assert out1 == out2
