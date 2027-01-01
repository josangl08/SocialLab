"""
Media de los posts: abrir imágenes en cualquier formato (incluido HEIC) y subir a
Storage el original de Drive de un post aprobado para que el publisher tenga media_url.
"""

import io
import logging
import math
from typing import Any, Dict, List, Optional, Set, Tuple

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from database.supabase_client import get_supabase_admin_client

logger = logging.getLogger(__name__)

register_heif_opener()

# Graph API: las imágenes deben ser JPEG de 8 MB como máximo
INSTAGRAM_IMAGE_MAX_BYTES = 8 * 1024 * 1024
# Graph API: proporción de las imágenes del feed entre 4:5 y 1.91:1
FEED_MIN_RATIO, FEED_MAX_RATIO = 4 / 5, 1.91
FEED_FORMATS = {"post", "carousel", "feed", "image"}
STORAGE_BUCKET = "posts"
# Orientaciones EXIF que giran la imagen 90°
_EXIF_ROTATED = {5, 6, 7, 8}
_HEIC_EXTENSIONS = {"heic", "heif"}


def open_image(data: bytes) -> Image.Image:
    """Abre cualquier formato soportado por Pillow o pillow-heif, orientado según EXIF y en RGB."""
    with Image.open(io.BytesIO(data)) as img:
        transposed = ImageOps.exif_transpose(img)
        has_alpha = transposed.mode in ("RGBA", "LA", "PA") or (
            transposed.mode == "P"
            and ("transparency" in transposed.info or "transparency" in img.info)
        )
        if has_alpha:
            rgba = transposed.convert("RGBA")
            white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            return Image.alpha_composite(white, rgba).convert("RGB")
        return transposed.convert("RGB")


def image_size(data: bytes) -> Tuple[int, int]:
    """(ancho, alto) tal como se ve la imagen (orientación EXIF aplicada), sin decodificarla."""
    with Image.open(io.BytesIO(data)) as img:
        width, height = img.size
        if img.getexif().get(0x0112) in _EXIF_ROTATED:
            width, height = height, width
    return width, height


def image_extension(data: bytes) -> str:
    """Extensión real de la imagen (para enviar el original con su formato)."""
    with Image.open(io.BytesIO(data)) as img:
        fmt = (img.format or "JPEG").upper()
    return {"JPEG": "jpg", "MPO": "jpg", "HEIF": "heic"}.get(fmt, fmt.lower())


def is_feed_post(post: Dict[str, Any]) -> bool:
    fmt = (post.get("content_format") or post.get("post_type") or "post").lower()
    return fmt in FEED_FORMATS


def slide_drive_id_list(content_structure: Any) -> List[str]:
    """IDs de Drive de `content_structure.slides[]` en orden, sin duplicados. Por lámina vale
    el primero no vacío de drive_file_id, image_id o source_drive_id."""
    if not isinstance(content_structure, dict):
        return []
    slides = content_structure.get("slides")
    if not isinstance(slides, list):
        return []
    ids: List[str] = []
    for slide in slides:
        if not isinstance(slide, dict):
            continue
        slide_id = (
            slide.get("drive_file_id") or slide.get("image_id") or slide.get("source_drive_id")
        )
        if isinstance(slide_id, str) and slide_id and slide_id not in ids:
            ids.append(slide_id)
    return ids


def slide_drive_ids(content_structure: Any) -> Set[str]:
    """IDs de Drive presentes en `content_structure.slides[]`."""
    return set(slide_drive_id_list(content_structure))


def frame_drive_ids(content_structure: Any) -> Set[str]:
    """IDs de Drive de las pantallas de una secuencia de Stories (`content_structure.frames[]`)."""
    if not isinstance(content_structure, dict):
        return set()
    frames = content_structure.get("frames")
    if not isinstance(frames, list):
        return set()
    return {
        f["drive_file_id"]
        for f in frames
        if isinstance(f, dict) and isinstance(f.get("drive_file_id"), str) and f["drive_file_id"]
    }


def structure_drive_ids(content_structure: Any) -> Set[str]:
    """Todos los IDs de Drive de un `content_structure`: láminas de carrusel y pantallas de Stories."""
    return slide_drive_ids(content_structure) | frame_drive_ids(content_structure)


# Estados en los que un post ya tiene comprometidas sus fotos (AD-11)
COMMITTED_POST_STATUSES = ["draft", "scheduled", "published", "sent_to_telegram", "sequence_done"]


def released_sequence_drive_ids(client: Any, account_id: int) -> Set[str]:
    """Fotos y vídeos de las secuencias fallidas o sin confirmar de las que ya salió alguna
    pantalla: siguen comprometidas aunque el post no esté en un estado comprometido."""
    rows = (
        client.table("posts")
        .select("content_structure")
        .eq("instagram_account_id", account_id)
        .in_("status", ["failed", "publish_uncertain"])
        .execute()
        .data
        or []
    )
    used: Set[str] = set()
    for row in rows:
        structure = row.get("content_structure")
        frames = structure.get("frames") if isinstance(structure, dict) else None
        if any(
            isinstance(f, dict) and f.get("state") in ("published", "sent", "publishing")
            for f in frames or []
        ):
            used |= frame_drive_ids(structure)
    return used


def committed_drive_ids(client: Any, account_id: int) -> Set[str]:
    """IDs de Drive comprometidos en posts (draft/scheduled/published) o en propuestas
    activas (pending_approval/approved), incluyendo láminas de carrusel y campos legacy."""
    used = released_sequence_drive_ids(client, account_id)

    posts = (
        client.table("posts")
        .select("drive_file_id, content_structure")
        .eq("instagram_account_id", account_id)
        .in_("status", COMMITTED_POST_STATUSES)
        .execute()
        .data
        or []
    )
    for row in posts:
        drive_id = row.get("drive_file_id")
        if isinstance(drive_id, str) and drive_id:
            used.add(drive_id)
        used.update(structure_drive_ids(row.get("content_structure")))

    proposals = (
        client.table("content_proposals")
        .select("slots")
        .eq("account_id", account_id)
        .in_("status", ["pending_approval", "approved"])
        .execute()
        .data
        or []
    )
    for prop in proposals:
        for slot in prop.get("slots") or []:
            if not isinstance(slot, dict):
                continue
            for key in ("image_id", "drive_file_id", "source_drive_id"):
                val = slot.get(key)
                if isinstance(val, str) and val:
                    used.add(val)
            for photo_id in slot.get("carousel_photos") or []:
                if isinstance(photo_id, str) and photo_id:
                    used.add(photo_id)
            used.update(slide_drive_ids(slot.get("content_structure")))

    return used


def feed_crop_target(width: int, height: int) -> Optional[Tuple[str, int, int]]:
    """Recorte necesario para el feed, a la máxima resolución posible: (proporción, ancho, alto).
    None si la imagen ya está entre 4:5 y 1.91:1."""
    ratio = width / height
    if ratio < FEED_MIN_RATIO:
        return "4:5", width, math.floor(width * 5 / 4)
    if ratio > FEED_MAX_RATIO:
        return "1.91:1", math.floor(height * FEED_MAX_RATIO), height
    return None


# Drive: imageMediaMetadata.rotation en giros de 90° (1, 3) o en grados (90, 270)
_DRIVE_ROTATED = {1, 3, 90, 270}


def drive_image_size(drive: Any, file_id: str) -> Optional[Tuple[int, int]]:
    """(ancho, alto) tal como se ve una foto de Drive, solo con sus metadatos (no la descarga).
    None si Drive no devuelve medidas."""
    meta = (
        drive.service.files()
        .get(fileId=file_id, fields="imageMediaMetadata(width,height,rotation)")
        .execute()
    )
    image = meta.get("imageMediaMetadata") or {}
    width, height = image.get("width"), image.get("height")
    if not width or not height:
        return None
    if image.get("rotation") in _DRIVE_ROTATED:
        width, height = height, width
    return int(width), int(height)


def to_jpeg(img: Image.Image, max_bytes: int, quality: int = 95) -> bytes:
    """JPEG que quepa en max_bytes conservando la resolución original: baja la calidad hasta 50
    y solo si no basta reduce las dimensiones."""
    while True:
        for q in range(quality, 49, -5):
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=q)
            if out.tell() <= max_bytes:
                return out.getvalue()
        img = img.resize((int(img.width * 0.85), int(img.height * 0.85)), Image.LANCZOS)


def crop_to_feed(data: bytes, anchor: float = 0.5) -> Optional[bytes]:
    """Recorta la imagen a la proporción del feed (4:5 a 1.91:1) a máxima resolución y devuelve JPEG ≤ 8 MB.

    anchor ∈ [0, 1] desplaza la ventana en el eje sobrante (0 = arriba/izq, 1 = abajo/der).
    Devuelve None si la imagen ya cabe en el feed."""
    anchor = max(0.0, min(1.0, float(anchor)))
    img = open_image(data)
    target = feed_crop_target(img.width, img.height)
    if not target:
        return None

    _, target_w, target_h = target
    overflow_x = max(0, img.width - target_w)
    overflow_y = max(0, img.height - target_h)
    left = int(round(overflow_x * anchor))
    top = int(round(overflow_y * anchor))
    right = left + target_w
    bottom = top + target_h

    cropped = img.crop((left, top, right, bottom))
    return to_jpeg(cropped, INSTAGRAM_IMAGE_MAX_BYTES)


def create_crop_preview(data: bytes, anchor: float = 0.5) -> bytes:
    """Genera vista previa JPEG del recorte para el feed, lado máximo <= 1600 px."""
    cropped = crop_to_feed(data, anchor=anchor)
    if cropped is None:
        cropped = data
    img = open_image(cropped)
    if max(img.width, img.height) > 1600:
        scale = 1600.0 / max(img.width, img.height)
        new_w = max(1, int(round(img.width * scale)))
        new_h = max(1, int(round(img.height * scale)))
        img = img.resize((new_w, new_h), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85, comment=f"anchor:{anchor}".encode())
    return out.getvalue()


def crop_storage_path(proposal_id: str, key: Any) -> str:
    """Ruta fija en Storage del recorte de un slot (`key` = post_id, o `slot-<n>` sin post)."""
    return f"telegram/{proposal_id}_{key}.jpg"


def remove_deleted_post_crops(
    supabase: Any,
    proposal_id: str,
    slots: List[Dict[str, Any]],
    deleted_posts: List[Dict[str, Any]],
) -> None:
    """Borra de Storage el recorte de cada post ya borrado que lo tenía (en el post o en su slot).
    Un fallo de Storage se registra y no se propaga: el fichero huérfano no bloquea el descarte."""
    slot_urls = {s.get("post_id"): s.get("media_url") or "" for s in slots}
    paths = []
    for post in deleted_posts:
        path = crop_storage_path(proposal_id, post.get("id"))
        if path in (post.get("media_url") or "") or path in slot_urls.get(post.get("id"), ""):
            paths.append(path)
    if not paths:
        return
    try:
        supabase.storage.from_(STORAGE_BUCKET).remove(paths)
    except Exception as e:
        logger.warning(f"No se pudieron borrar los recortes {paths} de Storage: {e}")


def apply_slot_image(
    supabase: Any,
    proposal_id: str,
    slot_index: int,
    slots: list,
    post_id: Any,
    data: bytes,
) -> str:
    """Sube el JPEG a Storage y lo deja como imagen del post y del slot (sustituye a la de Drive).
    Idempotente: la ruta de Storage es fija por propuesta y post (la posición del slot cambia
    al descartar otro, así que no sirve de clave). Un slot sin post usa su posición."""
    storage_path = crop_storage_path(
        proposal_id, post_id if post_id is not None else f"slot-{slot_index}"
    )
    storage = supabase.storage.from_(STORAGE_BUCKET)
    storage.upload(storage_path, data, {"content-type": "image/jpeg", "upsert": "true"})
    media_url = storage.get_public_url(storage_path)
    updated: Any = None
    if post_id is not None:
        updated = (
            supabase.table("posts")
            .update({"media_url": media_url, "drive_file_id": None})
            .eq("id", post_id)
            .execute()
            .data
        )
    if 0 <= slot_index < len(slots):
        if slots[slot_index].get("image_id"):
            slots[slot_index]["source_drive_id"] = slots[slot_index]["image_id"]
        slots[slot_index]["image_id"] = None
        slots[slot_index]["media_url"] = media_url
        supabase.table("content_proposals").update({"slots": slots}).eq("id", proposal_id).execute()
    if isinstance(updated, list) and updated:
        # Import local: media_thumbnails importa este módulo
        from services.carousel_children import refresh_slides_children

        refresh_slides_children(supabase, updated[0])
    return media_url


def prepare_image_for_instagram(data: bytes, mime_type: str) -> bytes:
    """El original si Instagram lo acepta tal cual (JPEG ≤ 8 MB); si no, la conversión mínima."""
    if mime_type == "image/jpeg" and len(data) <= INSTAGRAM_IMAGE_MAX_BYTES:
        return data
    return to_jpeg(open_image(data), INSTAGRAM_IMAGE_MAX_BYTES)


def normalize_upload(
    data: bytes, filename: str, content_type: str | None
) -> tuple[bytes, str, str]:
    """(bytes, extensión, content-type) listos para Storage. Imagen no JPEG o JPEG > 8 MB → JPEG ≤ 8 MB; JPEG ≤ 8 MB y vídeo, intactos."""
    ext = filename.rsplit(".", 1)[-1] if "." in filename else ""
    mime = (content_type or "").strip().lower()
    is_image = mime.startswith("image/") or ext.lower() in _HEIC_EXTENSIONS
    if not is_image:
        return data, ext, content_type or ""
    if mime == "image/jpeg" and len(data) <= INSTAGRAM_IMAGE_MAX_BYTES:
        return data, ext or "jpg", "image/jpeg"
    try:
        img = open_image(data)
    except Exception as e:
        if isinstance(e, AssertionError):
            raise
        raise ValueError("No se pudo leer la imagen.") from e
    return to_jpeg(img, INSTAGRAM_IMAGE_MAX_BYTES), "jpg", "image/jpeg"


def needs_media_materialize(post: Dict[str, Any]) -> bool:
    """Indica si el post o alguna de sus láminas necesita descargarse de Drive y subirse a Storage."""
    content_structure = post.get("content_structure") or {}
    slides = content_structure.get("slides") if isinstance(content_structure, dict) else None
    if isinstance(slides, list) and slides:
        has_slide_drive = any(isinstance(s, dict) and s.get("drive_file_id") for s in slides)
        if not has_slide_drive:
            return bool(post.get("drive_file_id") and not post.get("media_url"))
        cover_url = post.get("media_url")
        if post.get("drive_file_id") and not cover_url:
            return True
        for i, s in enumerate(slides):
            if not isinstance(s, dict):
                continue
            slide_url = s.get("media_url")
            if i == 0 and not slide_url and cover_url:
                continue
            if s.get("drive_file_id") and not slide_url:
                return True
        return False
    return bool(post.get("drive_file_id") and not post.get("media_url"))


def materialize_drive_media(post: Dict[str, Any]) -> str:
    """Descarga el original de Drive del post, lo sube a Storage y guarda posts.media_url.

    Idempotente: la ruta en Storage es fija por post y archivo y se sobrescribe."""
    from services.google_drive_connector import get_drive_connector

    post_id, user_id = post["id"], post.get("user_id")
    if not user_id:
        raise ValueError(f"Post {post_id} has no user_id")

    drive = get_drive_connector(str(user_id))
    admin = get_supabase_admin_client()
    storage = admin.storage.from_(STORAGE_BUCKET)

    content_structure = post.get("content_structure") or {}
    slides = content_structure.get("slides") if isinstance(content_structure, dict) else None

    has_slide_drive = False
    if isinstance(slides, list):
        for s in slides:
            if isinstance(s, dict) and s.get("drive_file_id"):
                has_slide_drive = True
                break

    if isinstance(slides, list) and has_slide_drive:
        cover_url = post.get("media_url")
        if (
            cover_url
            and len(slides) > 0
            and isinstance(slides[0], dict)
            and not slides[0].get("media_url")
        ):
            slides[0]["media_url"] = cover_url

        if post.get("drive_file_id") and not post.get("media_url"):
            slide0_has_drive = bool(
                len(slides) > 0 and isinstance(slides[0], dict) and slides[0].get("drive_file_id")
            )
            if not slide0_has_drive:
                cover_file_id = post["drive_file_id"]
                cover_meta = (
                    drive.service.files()
                    .get(fileId=cover_file_id, fields="name, mimeType")
                    .execute()
                )
                cover_data = drive.download_file_bytes(cover_file_id)
                if not cover_data:
                    raise ValueError(
                        f"Could not download Drive file {cover_file_id} for cover of post {post_id}"
                    )

                cover_mime = cover_meta.get("mimeType", "")
                if cover_mime.startswith("image/"):
                    target = feed_crop_target(*image_size(cover_data))
                    if target:
                        anchor = (
                            slides[0].get("crop_anchor", 0.5)
                            if (len(slides) > 0 and isinstance(slides[0], dict))
                            else 0.5
                        )
                        cropped = crop_to_feed(cover_data, anchor=float(anchor))
                        if cropped:
                            cover_data = cropped
                    cover_data = prepare_image_for_instagram(cover_data, cover_mime)
                    content_type, ext = "image/jpeg", "jpg"
                else:
                    name = cover_meta.get("name", "")
                    ext = name.rsplit(".", 1)[-1].lower() if "." in name else "mp4"
                    content_type = cover_mime or "video/mp4"

                cover_path = f"drive/{post_id}_{cover_file_id}.{ext}"
                storage.upload(
                    cover_path, cover_data, {"content-type": content_type, "upsert": "true"}
                )
                cover_media_url = storage.get_public_url(cover_path)
                post["media_url"] = cover_media_url
                if len(slides) > 0 and isinstance(slides[0], dict):
                    slides[0]["media_url"] = cover_media_url

                update_payload = {
                    "content_structure": content_structure,
                    "media_url": cover_media_url,
                }
                admin.table("posts").update(update_payload).eq("id", post_id).execute()

        for i, slide in enumerate(slides):
            if not isinstance(slide, dict):
                continue
            if slide.get("media_url"):
                continue
            file_id = slide.get("drive_file_id")
            if not file_id:
                continue

            meta = drive.service.files().get(fileId=file_id, fields="name, mimeType").execute()
            data = drive.download_file_bytes(file_id)
            if not data:
                raise ValueError(
                    f"Could not download Drive file {file_id} for slide {i} of post {post_id}"
                )

            mime_type = meta.get("mimeType", "")
            if mime_type.startswith("image/"):
                target = feed_crop_target(*image_size(data))
                if target:
                    anchor = slide.get("crop_anchor", 0.5)
                    cropped = crop_to_feed(data, anchor=float(anchor))
                    if cropped:
                        data = cropped
                data = prepare_image_for_instagram(data, mime_type)
                content_type, ext = "image/jpeg", "jpg"
            else:
                name = meta.get("name", "")
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else "mp4"
                content_type = mime_type or "video/mp4"

            path = f"drive/{post_id}_slide{i}_{file_id}.{ext}"
            storage.upload(path, data, {"content-type": content_type, "upsert": "true"})
            media_url = storage.get_public_url(path)
            slide["media_url"] = media_url

            if i == 0 and not post.get("media_url"):
                post["media_url"] = media_url

            update_payload = {"content_structure": content_structure}
            if post.get("media_url"):
                update_payload["media_url"] = post["media_url"]
            admin.table("posts").update(update_payload).eq("id", post_id).execute()

        update_payload = {"content_structure": content_structure}
        if post.get("media_url"):
            update_payload["media_url"] = post["media_url"]
        admin.table("posts").update(update_payload).eq("id", post_id).execute()
        first_slide_url = (
            slides[0].get("media_url") if slides and isinstance(slides[0], dict) else ""
        )
        return post.get("media_url") or first_slide_url or ""

    file_id = post.get("drive_file_id")
    if not file_id:
        raise ValueError(f"Post {post_id} has no Drive image to publish")

    meta = drive.service.files().get(fileId=file_id, fields="name, mimeType").execute()
    data = drive.download_file_bytes(file_id)
    if not data:
        raise ValueError(f"Could not download Drive file {file_id} for post {post_id}")

    mime_type = meta.get("mimeType", "")
    if mime_type.startswith("image/") and is_feed_post(post):
        target = feed_crop_target(*image_size(data))
        if target:
            raise ValueError(
                f"Post {post_id}: la imagen debe recortarse a {target[0]} ({target[1]}x{target[2]} px) para el feed"
            )
    if mime_type.startswith("image/"):
        data, content_type, ext = prepare_image_for_instagram(data, mime_type), "image/jpeg", "jpg"
    else:
        name = meta.get("name", "")
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else "mp4"
        content_type = mime_type or "video/mp4"

    path = f"drive/{post_id}_{file_id}.{ext}"
    storage.upload(path, data, {"content-type": content_type, "upsert": "true"})
    media_url = storage.get_public_url(path)
    post["media_url"] = media_url

    admin.table("posts").update({"media_url": media_url}).eq("id", post_id).execute()
    logger.info(f"Post {post_id}: original de Drive {file_id} subido a Storage ({len(data)} bytes)")
    return media_url


def _collect_post_drive_ids(supabase: Any, post_data: Dict[str, Any]) -> List[str]:
    """Devuelve los drive_file_id únicos asociados al post (portada/slot y láminas de carrusel),
    sin consultar nunca visual_analyses."""
    post_id = post_data.get("id")
    primary_id: Optional[str] = post_data.get("drive_file_id") or None

    if not primary_id and post_id is not None and post_data.get("instagram_account_id") is not None:
        proposals_res = (
            supabase.table("content_proposals")
            .select("slots")
            .eq("account_id", post_data["instagram_account_id"])
            .execute()
        )
        for proposal in proposals_res.data or []:
            for slot in proposal.get("slots") or []:
                if isinstance(slot, dict) and slot.get("post_id") == post_id:
                    primary_id = slot.get("image_id") or slot.get("source_drive_id") or None
                    break
            if primary_id:
                break

    ids: List[str] = []
    if primary_id:
        ids.append(str(primary_id))

    for slide_id in slide_drive_id_list(post_data.get("content_structure")):
        if slide_id not in ids:
            ids.append(slide_id)
    for frame_id in sorted(frame_drive_ids(post_data.get("content_structure"))):
        if frame_id not in ids:
            ids.append(frame_id)

    return ids


def archive_post_drive_media(
    supabase: Any,
    post_data: Dict[str, Any],
    drive_folder_id: Optional[str] = None,
) -> int:
    """Mueve a /published/ en Drive las fotos originales del post ya publicado (portada/slot y
    láminas de carrusel). Idempotente por archivo; un archivo que Drive no mueve no corta el resto.
    Puede lanzar (BD o conector sin credenciales): el caller lo captura para no fallar la
    publicación ya hecha en Instagram."""
    post_id = post_data.get("id")
    if not drive_folder_id:
        acc_rel = post_data.get("instagram_accounts")
        if isinstance(acc_rel, dict):
            drive_folder_id = acc_rel.get("drive_folder_id")
        if not drive_folder_id and post_data.get("instagram_account_id") is not None:
            acc_res = (
                supabase.table("instagram_accounts")
                .select("drive_folder_id")
                .eq("id", post_data["instagram_account_id"])
                .execute()
            )
            drive_folder_id = (acc_res.data or [{}])[0].get("drive_folder_id")
    if not drive_folder_id:
        return 0

    drive_ids = _collect_post_drive_ids(supabase, post_data)
    if not drive_ids:
        logger.warning(f"Post {post_id}: sin foto de Drive conocida, no se archiva")
        return 0

    user_id = post_data.get("user_id")
    if not user_id:
        logger.warning(f"Post {post_id}: sin user_id, no se archiva en Drive")
        return 0

    from services.google_drive_connector import get_drive_connector

    connector = get_drive_connector(str(user_id))
    archived = 0
    for file_id in drive_ids:
        # archive_to_published registra el error y devuelve False: un fallo no corta el bucle
        if connector.archive_to_published(file_id, drive_folder_id):
            archived += 1
    return archived
