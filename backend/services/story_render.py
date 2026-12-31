"""Pintado del texto de una pantalla de Story sobre su foto (AD-7, AD-17).

Función pura: foto + texto + estilo → JPEG 1080×1920 ≤ 8 MB, dentro de la zona segura.
"""

import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from services.post_media import INSTAGRAM_IMAGE_MAX_BYTES, open_image, to_jpeg

WIDTH, HEIGHT = 1080, 1920
# Zona segura de Stories: Instagram tapa ~8 % arriba y ~8 % abajo, y quedan márgenes laterales.
SAFE_LEFT, SAFE_RIGHT = 32, 1048
SAFE_TOP, SAFE_BOTTOM = 154, 1766

VALID_LAYOUTS = ("auto", "title", "labels", "framed")
APPLIED_LAYOUTS = ("title", "labels", "framed")
TITLE_RATIO_THRESHOLD = 1.7

TEXT_COLOR = (255, 255, 255, 255)
SUB_COLOR = (214, 218, 228, 255)
DARK_INK = (13, 16, 22, 255)
SHADE_RGB = (6, 8, 16)
SHADE_START_Y = 900
SHADE_END_Y = 1650
SHADE_MAX_ALPHA = round(255 * 0.96)

TITLE_X = 72
TITLE_BOTTOM = 1640
LABELS_X = 72
LABELS_BOTTOM = 1600
FRAMED_X = 64
FRAMED_CARD_W = 960
FRAMED_CARD_TOP = 190
FRAMED_CARD_RADIUS = 32
FRAMED_GAP = 56
FRAMED_MIN_CARD_H = 280

FONT_PATH = (
    Path(__file__).resolve().parent.parent / "assets" / "fonts" / "PlusJakartaSans[wght].ttf"
)

_SENTENCE_SPLIT = re.compile(r"\r?\n|(?<=[.!?])\s+")

_EMOJI = re.compile(
    "["
    "\U0001f000-\U0001faff"  # pictogramas, emoticonos, banderas, símbolos suplementarios
    "←-⇿⌀-⏿■-➿⤀-⥿⬀-⯿"
    "‍︎️⃣"
    "\U000e0020-\U000e007f"
    "]"
)


def sanitize_story_text(text: str) -> tuple[str, bool]:
    """Texto sin emojis (la fuente no los tiene) y si se omitió alguno."""
    clean = _EMOJI.sub("", text or "")
    return clean, clean != (text or "")


def split_story_text(text: str) -> tuple[str, str]:
    """Separa titular y subtítulo en el primer salto de línea o `. ` / `! ` / `? `."""
    cleaned = (text or "").strip()
    if not cleaned:
        return "", ""
    match = _SENTENCE_SPLIT.search(cleaned)
    if not match:
        return cleaned, ""
    title = cleaned[: match.start()].strip()
    subtitle = cleaned[match.end() :].strip()
    if not title:
        return split_story_text(subtitle)
    return title, subtitle


def resolve_layout(photo: bytes | Image.Image, layout: str = "auto") -> str:
    """Devuelve el estilo real (`title`, `labels` o `framed`)."""
    if layout not in VALID_LAYOUTS:
        raise ValueError(f"Estilo desconocido: {layout}")
    if layout != "auto":
        return layout
    if isinstance(photo, Image.Image):
        img = photo
    else:
        try:
            img = open_image(photo)
        except Exception as e:
            raise ValueError("No se pudo leer la imagen.") from e
    ratio = img.height / img.width if img.width else 0.0
    return "title" if ratio >= TITLE_RATIO_THRESHOLD else "framed"


@lru_cache(maxsize=64)
def _font(size: int, weight: str = "Bold") -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT_PATH), size)
    font.set_variation_by_name(weight)
    return font


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """Líneas que caben en max_width; una palabra más ancha se parte por caracteres."""
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        current = ""
        for word in paragraph.split():
            candidate = f"{current} {word}".strip()
            if font.getlength(candidate) <= max_width:
                current = candidate
                continue
            if current:
                lines.append(current)
                current = ""
            while font.getlength(word) > max_width:
                cut = len(word) - 1
                while cut > 1 and font.getlength(word[:cut]) > max_width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            current = word
        if current:
            lines.append(current)
    return lines


def _fit_pair(
    title: str,
    subtitle: str,
    max_w: int,
    max_h: int,
    title_size: int,
    title_lh: float,
    sub_size: int,
    sub_lh: float,
    sub_weight: str,
    gap: int,
    extra_h: int = 0,
    min_title: int = 24,
) -> tuple[
    ImageFont.FreeTypeFont,
    list[str],
    int,
    ImageFont.FreeTypeFont,
    list[str],
    int,
    int,
]:
    """Escala titular y subtítulo juntos hasta caber en (max_w, max_h)."""
    scale = 1.0
    while True:
        t_sz = max(min_title, round(title_size * scale))
        s_sz = max(16, round(sub_size * scale))
        t_font = _font(t_sz, "ExtraBold")
        s_font = _font(s_sz, sub_weight)
        t_lines = _wrap(title, t_font, max_w) if title else []
        s_lines = _wrap(subtitle, s_font, max_w) if subtitle else []
        t_step = max(t_sz + 4, round(t_sz * title_lh))
        s_step = max(s_sz + 4, round(s_sz * sub_lh))
        cur_gap = round(gap * scale) if (t_lines and s_lines) else 0
        total_h = extra_h + len(t_lines) * t_step + cur_gap + len(s_lines) * s_step
        if total_h <= max_h or t_sz <= min_title:
            break
        scale *= 0.9

    if total_h > max_h:
        avail = max(0, max_h - extra_h)
        kept_t: list[str] = []
        used = 0
        for line in t_lines:
            if used + t_step > avail:
                break
            kept_t.append(line)
            used += t_step
        t_lines = kept_t
        kept_s: list[str] = []
        rem = avail - used - (cur_gap if (t_lines and s_lines) else 0)
        for line in s_lines:
            if rem < s_step:
                break
            kept_s.append(line)
            rem -= s_step
        s_lines = kept_s
        if not (t_lines and s_lines):
            cur_gap = 0
    return t_font, t_lines, t_step, s_font, s_lines, s_step, cur_gap


def _cover(img: Image.Image) -> Image.Image:
    """Recorta por el centro a 9:16 y escala a 1080×1920."""
    scale = max(WIDTH / img.width, HEIGHT / img.height)
    resized = img.resize(
        (max(WIDTH, round(img.width * scale)), max(HEIGHT, round(img.height * scale))),
        Image.LANCZOS,
    )
    left = (resized.width - WIDTH) // 2
    top = (resized.height - HEIGHT) // 2
    return resized.crop((left, top, left + WIDTH, top + HEIGHT))


def _render_title(img: Image.Image, title: str, subtitle: str) -> Image.Image:
    canvas = _cover(img).convert("RGBA")
    if not title and not subtitle:
        return canvas.convert("RGB")

    # Degradado inferior #060810 desde y=900 hasta y=1650 (opaco al 96 %) y continuo abajo
    grad = Image.new("RGBA", (1, HEIGHT), (0, 0, 0, 0))
    span = SHADE_END_Y - SHADE_START_Y
    for y in range(SHADE_START_Y, HEIGHT):
        alpha = (
            SHADE_MAX_ALPHA
            if y >= SHADE_END_Y
            else round(SHADE_MAX_ALPHA * (y - SHADE_START_Y) / span)
        )
        grad.putpixel((0, y), SHADE_RGB + (alpha,))
    shade = grad.resize((WIDTH, HEIGHT), Image.NEAREST)
    canvas = Image.alpha_composite(canvas, shade)

    max_w = WIDTH - 2 * TITLE_X
    bar_h, bar_gap = 12, 24
    max_h = TITLE_BOTTOM - SAFE_TOP
    t_font, t_lines, t_step, s_font, s_lines, s_step, gap = _fit_pair(
        title=title,
        subtitle=subtitle,
        max_w=max_w,
        max_h=max_h,
        title_size=76,
        title_lh=88 / 76,
        sub_size=40,
        sub_lh=56 / 40,
        sub_weight="Medium",
        gap=16,
        extra_h=bar_h + bar_gap,
    )
    block_h = bar_h + bar_gap + len(t_lines) * t_step + gap + len(s_lines) * s_step
    y = max(SAFE_TOP, TITLE_BOTTOM - block_h)

    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((TITLE_X, y, TITLE_X + 96, y + bar_h), radius=4, fill=TEXT_COLOR)
    y += bar_h + bar_gap
    for line in t_lines:
        draw.text((TITLE_X, y), line, font=t_font, fill=TEXT_COLOR)
        y += t_step
    y += gap
    for line in s_lines:
        draw.text((TITLE_X, y), line, font=s_font, fill=SUB_COLOR)
        y += s_step
    return canvas.convert("RGB")


def _render_labels(img: Image.Image, title: str, subtitle: str) -> Image.Image:
    canvas = _cover(img).convert("RGBA")
    if not title and not subtitle:
        return canvas.convert("RGB")

    pad_x, pad_y = 24, 10
    line_gap = 10
    max_h = LABELS_BOTTOM - SAFE_TOP

    scale = 1.0
    while True:
        t_sz = max(24, round(58 * scale))
        s_sz = max(18, round(38 * scale))
        cur_pad_x = max(10, round(pad_x * scale))
        cur_pad_y = max(5, round(pad_y * scale))
        cur_gap = max(6, round(line_gap * scale))
        section_gap = max(8, round(16 * scale)) if (title and subtitle) else 0
        avail_w = min(WIDTH - 2 * LABELS_X, SAFE_RIGHT - LABELS_X) - 2 * cur_pad_x
        t_font = _font(t_sz, "ExtraBold")
        s_font = _font(s_sz, "SemiBold")
        t_lines = _wrap(title, t_font, avail_w) if title else []
        s_lines = _wrap(subtitle, s_font, avail_w) if subtitle else []
        t_box_h = round(t_sz * 1.18) + 2 * cur_pad_y
        s_box_h = round(s_sz * 1.22) + 2 * cur_pad_y
        total_h = (
            len(t_lines) * t_box_h
            + max(0, len(t_lines) - 1) * cur_gap
            + (section_gap if (t_lines and s_lines) else 0)
            + len(s_lines) * s_box_h
            + max(0, len(s_lines) - 1) * cur_gap
        )
        if total_h <= max_h or t_sz <= 24:
            break
        scale *= 0.9

    if total_h > max_h:
        kept_t: list[str] = []
        used = 0
        for line in t_lines:
            step = t_box_h + (cur_gap if kept_t else 0)
            if used + step > max_h:
                break
            kept_t.append(line)
            used += step
        t_lines = kept_t
        kept_s: list[str] = []
        for line in s_lines:
            step = s_box_h + (cur_gap if kept_s else (section_gap if t_lines else 0))
            if used + step > max_h:
                break
            kept_s.append(line)
            used += step
        s_lines = kept_s
        total_h = used

    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    y = max(SAFE_TOP, LABELS_BOTTOM - total_h)
    radius = max(6, round(12 * scale))

    for i, line in enumerate(t_lines):
        w = min(SAFE_RIGHT - LABELS_X, int(t_font.getlength(line)) + 2 * cur_pad_x)
        draw.rounded_rectangle(
            (LABELS_X, y, LABELS_X + w, y + t_box_h), radius=radius, fill=TEXT_COLOR
        )
        bbox = t_font.getbbox(line)
        text_y = y + (t_box_h - (bbox[3] - bbox[1])) // 2 - bbox[1]
        draw.text((LABELS_X + cur_pad_x, text_y), line, font=t_font, fill=DARK_INK)
        y += t_box_h + (cur_gap if i < len(t_lines) - 1 else 0)

    if t_lines and s_lines:
        y += section_gap

    for i, line in enumerate(s_lines):
        w = min(SAFE_RIGHT - LABELS_X, int(s_font.getlength(line)) + 2 * cur_pad_x)
        draw.rounded_rectangle(
            (LABELS_X, y, LABELS_X + w, y + s_box_h), radius=radius, fill=DARK_INK
        )
        bbox = s_font.getbbox(line)
        text_y = y + (s_box_h - (bbox[3] - bbox[1])) // 2 - bbox[1]
        draw.text((LABELS_X + cur_pad_x, text_y), line, font=s_font, fill=TEXT_COLOR)
        y += s_box_h + (cur_gap if i < len(s_lines) - 1 else 0)

    return Image.alpha_composite(canvas, overlay).convert("RGB")


def _render_framed(img: Image.Image, title: str, subtitle: str) -> Image.Image:
    # Fondo: foto a pantalla completa con desenfoque 48 y brillo 0.34
    bg = _cover(img).filter(ImageFilter.GaussianBlur(radius=48))
    bg = ImageEnhance.Brightness(bg).enhance(0.34).convert("RGBA")

    has_text = bool(title or subtitle)
    max_text_w = WIDTH - 2 * FRAMED_X
    natural_h = max(1, round(img.height * FRAMED_CARD_W / img.width))

    if has_text:
        total_budget = SAFE_BOTTOM - FRAMED_CARD_TOP - FRAMED_GAP
        # Primero intentamos con el tamaño base del texto (58/36)
        t_font, t_lines, t_step, s_font, s_lines, s_step, gap = _fit_pair(
            title=title,
            subtitle=subtitle,
            max_w=max_text_w,
            max_h=total_budget,
            title_size=58,
            title_lh=70 / 58,
            sub_size=36,
            sub_lh=50 / 36,
            sub_weight="Medium",
            gap=12,
        )
        text_h = len(t_lines) * t_step + gap + len(s_lines) * s_step
        avail_card_h = total_budget - text_h

        if avail_card_h < FRAMED_MIN_CARD_H:
            # Texto muy largo: encoger texto para dejar sitio visible a la foto entera
            min_card = min(natural_h, FRAMED_MIN_CARD_H)
            max_text_h = max(80, total_budget - min_card)
            t_font, t_lines, t_step, s_font, s_lines, s_step, gap = _fit_pair(
                title=title,
                subtitle=subtitle,
                max_w=max_text_w,
                max_h=max_text_h,
                title_size=58,
                title_lh=70 / 58,
                sub_size=36,
                sub_lh=50 / 36,
                sub_weight="Medium",
                gap=12,
            )
            text_h = len(t_lines) * t_step + gap + len(s_lines) * s_step
            avail_card_h = max(1, total_budget - text_h)

        if natural_h <= avail_card_h:
            card_w, card_h = FRAMED_CARD_W, natural_h
        else:
            card_h = avail_card_h
            card_w = max(1, min(FRAMED_CARD_W, round(img.width * card_h / img.height)))
    else:
        avail_card_h = SAFE_BOTTOM - FRAMED_CARD_TOP
        if natural_h <= avail_card_h:
            card_w, card_h = FRAMED_CARD_W, natural_h
        else:
            card_h = avail_card_h
            card_w = max(1, min(FRAMED_CARD_W, round(img.width * card_h / img.height)))

    card_x = (WIDTH - card_w) // 2
    card_y = FRAMED_CARD_TOP

    # Sombra suave bajo la foto enmarcada
    shadow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(shadow)
    sh_draw.rounded_rectangle(
        (card_x, card_y + 18, card_x + card_w, card_y + card_h + 24),
        radius=FRAMED_CARD_RADIUS,
        fill=(0, 0, 0, 128),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=28))
    bg = Image.alpha_composite(bg, shadow)

    # Foto entera sin recortar, con esquinas redondeadas de 32 px
    card = img.convert("RGB").resize((card_w, card_h), Image.LANCZOS)
    mask = Image.new("L", (card_w, card_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, card_w, card_h), radius=min(FRAMED_CARD_RADIUS, min(card_w, card_h) // 2), fill=255
    )
    bg.paste(card, (card_x, card_y), mask)

    if has_text:
        draw = ImageDraw.Draw(bg)
        y = card_y + card_h + FRAMED_GAP
        for line in t_lines:
            draw.text((FRAMED_X, y), line, font=t_font, fill=TEXT_COLOR)
            y += t_step
        y += gap
        for line in s_lines:
            draw.text((FRAMED_X, y), line, font=s_font, fill=SUB_COLOR)
            y += s_step

    return bg.convert("RGB")


def render_frame(photo: bytes, text: str, layout: str = "auto") -> bytes:
    """JPEG 1080×1920 ≤ 8 MB con el estilo pedido (`auto`, `title`, `labels` o `framed`)."""
    if layout not in VALID_LAYOUTS:
        raise ValueError(f"Estilo desconocido: {layout}")
    try:
        img = open_image(photo)
    except Exception as e:
        raise ValueError("No se pudo leer la imagen.") from e

    applied = resolve_layout(img, layout)
    clean, _ = sanitize_story_text(text)
    title, subtitle = split_story_text(clean)

    if applied == "title":
        out = _render_title(img, title, subtitle)
    elif applied == "labels":
        out = _render_labels(img, title, subtitle)
    else:
        out = _render_framed(img, title, subtitle)

    return to_jpeg(out, INSTAGRAM_IMAGE_MAX_BYTES)
