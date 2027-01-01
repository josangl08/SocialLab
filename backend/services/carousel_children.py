"""
Lista de imágenes de cada carrusel (`posts.carousel_children`, interfaz-planner AD-20).

Forma: lista ordenada de `{"thumbnail_base": <URL pública del bucket thumbnails>, "media_type":
"IMAGE|VIDEO"}`. Las URLs de Instagram caducan, así que solo se guardan miniaturas propias; un hijo
vídeo entra con su portada. La lista es todo o nada: si una foto no se puede guardar no se
escribe ninguna, para que el número del carrusel nunca mienta.
"""

import logging
import uuid
from typing import Any, Optional

from services.media_thumbnails import _drive_all_sizes, _storage_all_sizes
from services.thumbnail_store import save_child_thumbnails

logger = logging.getLogger(__name__)


def _uncached(url: str) -> str:
    """La ruta de una lámina recortada es fija: sin esto la CDN podría devolver la foto anterior."""
    return f"{url}{'&' if '?' in url else '?'}t={uuid.uuid4().hex}"


def _child(user_id: str, post_id: int, sizes: Optional[dict[int, bytes]], kind: str) -> dict:
    if sizes is None:
        raise ValueError("sin imagen previsualizable")
    return {
        "thumbnail_base": save_child_thumbnails(user_id, post_id, sizes),
        "media_type": kind,
    }


def children_from_instagram(user_id: str, post_id: int, children: list[dict]) -> list[dict]:
    """Miniaturas de los hijos que devuelve Instagram, en orden. Lanza si alguna falla."""
    result: list[dict] = []
    for child in children:
        kind = "VIDEO" if child.get("media_type") == "VIDEO" else "IMAGE"
        source = child.get("thumbnail_url") if kind == "VIDEO" else child.get("media_url")
        if not source:
            raise ValueError(f"el hijo {child.get('id')} no trae imagen")
        result.append(_child(user_id, post_id, _storage_all_sizes(source), kind))
    return result


def children_from_slides(
    user_id: str, post_id: int, content_structure: Any
) -> Optional[list[dict]]:
    """Lista de un carrusel de SocialLab desde `content_structure.slides[]` (Storage o Drive).
    None si no es un carrusel, si tiene menos de dos láminas o si alguna no se puede guardar."""
    slides = content_structure.get("slides") if isinstance(content_structure, dict) else None
    if not isinstance(slides, list) or len(slides) < 2:
        return None
    try:
        result: list[dict] = []
        for slide in slides:
            if not isinstance(slide, dict):
                raise ValueError("lámina no válida")
            drive_id = (
                slide.get("drive_file_id") or slide.get("image_id") or slide.get("source_drive_id")
            )
            if slide.get("media_url"):
                sizes = _storage_all_sizes(_uncached(slide["media_url"]))
            elif drive_id:
                sizes = _drive_all_sizes(user_id, drive_id)
            else:
                raise ValueError("lámina sin imagen")
            result.append(_child(user_id, post_id, sizes, "IMAGE"))
        return result
    except Exception as e:  # noqa: BLE001 - la lista es todo o nada: cualquier fallo la descarta
        logger.warning(f"Post {post_id}: lista del carrusel no guardada: {e}")
        return None


def _slide_images(content_structure: Any) -> list[tuple]:
    slides = content_structure.get("slides") if isinstance(content_structure, dict) else None
    return [
        (
            s.get("media_url"),
            s.get("drive_file_id") or s.get("image_id") or s.get("source_drive_id"),
        )
        for s in (slides if isinstance(slides, list) else [])
        if isinstance(s, dict)
    ]


def slide_images_changed(before: Any, after: Any) -> bool:
    """True si entre dos `content_structure` cambian las fotos de las láminas, su número o su orden."""
    return _slide_images(before) != _slide_images(after)


def _with_cover(post: dict) -> Any:
    """`content_structure` con la portada del post en la lámina 1 si esta no tiene imagen propia,
    igual que al publicar (`materialize_drive_media`). No modifica el post."""
    structure = post.get("content_structure")
    if not isinstance(structure, dict):
        return structure
    slides = structure.get("slides")
    if (
        not post.get("media_url")
        or not isinstance(slides, list)
        or not slides
        or not isinstance(slides[0], dict)
        or slides[0].get("media_url")
    ):
        return structure
    return {**structure, "slides": [{**slides[0], "media_url": post["media_url"]}, *slides[1:]]}


def refresh_slides_children(client: Any, post: dict) -> None:
    """Rehace la lista de un carrusel sin publicar cuya portada ha cambiado; queda vacía si falla.
    Best effort: nunca lanza."""
    if post.get("status") == "published" or not _slide_images(post.get("content_structure")):
        return
    try:
        client.table("posts").update({"carousel_children": None}).eq("id", post["id"]).execute()
    except Exception as e:  # noqa: BLE001 - best effort: la portada ya está guardada
        logger.warning(f"Post {post['id']}: no se pudo vaciar carousel_children: {e}")
        return
    save_slides_children(client, {**post, "carousel_children": None})


def save_slides_children(client: Any, post: dict) -> Optional[list[dict]]:
    """Calcula y guarda `carousel_children` de un carrusel de SocialLab que no la tiene. Best
    effort: nunca lanza. Devuelve la lista guardada o None."""
    if post.get("carousel_children") or not post.get("user_id"):
        return None
    try:
        children = children_from_slides(str(post["user_id"]), post["id"], _with_cover(post))
        if not children:
            return None
        client.table("posts").update({"carousel_children": children}).eq("id", post["id"]).eq(
            "user_id", post["user_id"]
        ).execute()
    except Exception as e:  # noqa: BLE001 - best effort: nunca rompe la publicación ni el sync
        logger.warning(f"Post {post['id']}: no se pudo guardar carousel_children: {e}")
        return None
    return children
