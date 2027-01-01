"""Secuencias de Stories: varias pantallas en una sola fila de `posts` (AD-6, AD-8, AD-9).

Todo el estado de la secuencia vive en `content_structure` (`topic`, `delivery`, `frames[]`).
`deliver()` publica o envía las pantallas pendientes en orden, guardando el estado de cada
una antes de seguir: una pantalla publicada no se repite nunca.
"""

import asyncio
import copy
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List
from urllib.parse import urlparse

import httpx

from services.post_publish_service import PUBLISH_UNCERTAIN, _mark_post
from services.publisher.instagram_publisher import InstagramPublishUncertain

logger = logging.getLogger(__name__)

SEQUENCE_DONE = "sequence_done"
SENT_TO_TELEGRAM = "sent_to_telegram"
# Bot API: un bot no envía ficheros de más de 50 MB; mayores van como enlace
TELEGRAM_FILE_MAX_BYTES = 50 * 1024 * 1024
_VIDEO_EXTENSIONS = (".mp4", ".mov")
_STICKER_LABELS = {
    "poll": "Encuesta",
    "question": "Pregunta",
    "link": "Enlace",
    "dm_cta": "Mensaje directo",
}


def frames_of(post: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Pantallas de la secuencia ordenadas por `index`."""
    structure = post.get("content_structure")
    frames = structure.get("frames") if isinstance(structure, dict) else None
    if not isinstance(frames, list):
        return []
    return sorted(
        (f for f in frames if isinstance(f, dict)),
        key=lambda f: f.get("index") or 0,
    )


def is_sequence(post: Dict[str, Any]) -> bool:
    """Una Story con dos o más pantallas; no depende de `delivery` (AD-6)."""
    kind = (post.get("content_format") or post.get("post_type") or "").lower()
    return kind in ("story", "stories") and len(frames_of(post)) >= 2


def delivery_of(post: Dict[str, Any]) -> str:
    structure = post.get("content_structure")
    value = structure.get("delivery") if isinstance(structure, dict) else None
    return "telegram" if value == "telegram" else "instagram"


def missing_frames(post: Dict[str, Any]) -> List[Any]:
    """Índices de las pantallas sin imagen o vídeo listo (`rendered_url`)."""
    return [f.get("index") for f in frames_of(post) if not f.get("rendered_url")]


def pending_frames(post: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Pantallas que aún no han salido (ni publicadas ni enviadas)."""
    return [f for f in frames_of(post) if f.get("state") not in ("published", "sent")]


def failure_summary(post: Dict[str, Any]) -> str:
    """«Salieron 2 de 4» para el aviso de un fallo definitivo."""
    frames = frames_of(post)
    done = sum(1 for f in frames if f.get("state") in ("published", "sent"))
    return f"Salieron {done} de {len(frames)}"


def _is_video(frame: Dict[str, Any]) -> bool:
    url = frame.get("rendered_url") or ""
    return frame.get("media_type") == "video" or urlparse(url).path.lower().endswith(
        _VIDEO_EXTENSIONS
    )


STORIES_BUCKET = "posts"


def frame_storage_paths(post_id: int, index: int, version: str = "") -> Dict[str, str]:
    """Rutas en Storage de una pantalla: foto pintada, original, vídeo (mp4/mov) y portada.

    Cada subida lleva su `version` para no sobrescribir lo que la fila apunta; sin ella salen
    las rutas fijas de las secuencias guardadas antes.
    """
    folder = f"stories/{post_id}/{version}" if version else f"stories/{post_id}"
    base = f"{folder}/{index}"
    return {
        "rendered": f"{base}.jpg",
        "source": f"{base}_src.jpg",
        "mp4": f"{base}.mp4",
        "mov": f"{base}.mov",
        "cover": f"{base}_cover.jpg",
    }


def frame_files(post_id: int, frame: Dict[str, Any]) -> List[str]:
    """Ficheros de Storage a los que apunta la pantalla, solo los de esta secuencia."""
    prefix = f"stories/{post_id}/"
    paths: List[str] = []
    for key in ("source_path", "rendered_url", "cover_url"):
        path = urlparse(frame.get(key) or "").path
        if prefix in path:
            paths.append(path[path.index(prefix) :])
    return paths


def all_storage_paths(post: Dict[str, Any]) -> List[str]:
    """Todos los ficheros posibles de una secuencia, para borrarlos con ella."""
    paths: List[str] = []
    for frame in frames_of(post):
        paths.extend(frame_storage_paths(post["id"], frame.get("index") or 0).values())
        paths.extend(frame_files(post["id"], frame))
    return list(dict.fromkeys(paths))


def folder_files(bucket: Any, folder: str) -> List[str]:
    """Todos los ficheros bajo `folder`, subcarpetas incluidas (Storage lista un solo nivel)."""
    paths: List[str] = []
    offset, limit = 0, 100
    while True:
        items = bucket.list(folder, {"limit": limit, "offset": offset})
        for item in items:
            path = f"{folder}/{item['name']}"
            # Una subcarpeta llega sin `id`
            paths.extend(folder_files(bucket, path) if item.get("id") is None else [path])
        if len(items) < limit:
            return paths
        offset += limit


def sequence_files(supabase: Any, post: Dict[str, Any]) -> List[str]:
    """Todo `stories/{id}/`, también lo que la fila ya no apunta (AD-7)."""
    bucket = supabase.storage.from_(STORIES_BUCKET)
    paths = all_storage_paths(post) + folder_files(bucket, f"stories/{post['id']}")
    return list(dict.fromkeys(paths))


def remove_sequence_files(supabase: Any, post: Dict[str, Any]) -> None:
    supabase.storage.from_(STORIES_BUCKET).remove(sequence_files(supabase, post))


def delete_draft_post(supabase: Any, post: Dict[str, Any]) -> bool:
    """Borra un borrador y, si es una secuencia, antes sus ficheros; False si ya no lo era.
    Si Storage falla, lanza y la fila se conserva para reintentar."""
    if is_sequence(post):
        paths = sequence_files(supabase, post)
        # Listar tarda: se relee justo antes de borrar, por si ya la han programado
        still = supabase.table("posts").select("id").eq("id", post["id"]).eq("status", "draft")
        if not still.execute().data:
            return False
        supabase.storage.from_(STORIES_BUCKET).remove(paths)
    deleted = supabase.table("posts").delete().eq("id", post["id"]).eq("status", "draft").execute()
    return bool(deleted.data)


def update_frame(supabase: Any, post_id: int, index: int, changes: Dict[str, Any]) -> bool:
    """Relee la fila y mezcla `changes` solo en esa pantalla: nunca escribe una copia antigua
    del JSON (otra edición puede haber cambiado texto, tema o el resto de pantallas).
    Reintenta la escritura una vez; False si ambas fallan."""
    for _ in range(2):
        try:
            row = supabase.table("posts").select("content_structure").eq("id", post_id).single()
            structure = copy.deepcopy((row.execute().data or {}).get("content_structure") or {})
            for frame in structure.get("frames") or []:
                if isinstance(frame, dict) and frame.get("index") == index:
                    frame.update(changes)
            supabase.table("posts").update({"content_structure": structure}).eq(
                "id", post_id
            ).execute()
            return True
        except Exception as e:  # noqa: BLE001 - cualquier fallo de BD se reintenta una vez
            logger.error(f"Post {post_id}: no se pudo guardar la pantalla {index}: {e}")
    return False


def _sticker_line(frame: Dict[str, Any]) -> str:
    sticker = frame.get("sticker")
    if not sticker or sticker == "none":
        return ""
    payload = frame.get("sticker_payload") or {}
    text = next(
        (str(payload[k]) for k in ("question", "prompt", "text", "label", "url") if payload.get(k)),
        "",
    )
    options = payload.get("options")
    if isinstance(options, list) and options:
        text = (
            f"{text} ({' / '.join(str(o) for o in options)})"
            if text
            else " / ".join(map(str, options))
        )
    label = _STICKER_LABELS.get(sticker, str(sticker))
    return f"{label}: {text}" if text else label


def telegram_caption(frame: Dict[str, Any], total: int) -> str:
    """Pie de cada envío: el orden y el sticker con su contenido («2 de 4. Encuesta: …»)."""
    caption = f"{frame.get('index')} de {total}"
    sticker = _sticker_line(frame)
    if sticker:
        caption += f". {sticker}"
    text = (frame.get("text") or "").strip()
    if text:
        caption += f"\n{text}"
    return caption[:1024]


def _remote_size(url: str) -> int | None:
    try:
        head = httpx.head(url, follow_redirects=True, timeout=15)
        value = head.headers.get("content-length")
        return int(value) if value is not None else None
    except (httpx.HTTPError, ValueError):
        return None


def _send_frame_to_telegram(chat_id: str, frame: Dict[str, Any], total: int) -> None:
    """Una pantalla como documento (sin recompresión) o, si pesa más de 50 MB, como enlace."""
    from services.telegram_service import TelegramService

    url = frame["rendered_url"]
    caption = telegram_caption(frame, total)
    telegram = TelegramService()
    size = _remote_size(url)
    content = b""
    if size is None or size <= TELEGRAM_FILE_MAX_BYTES:
        response = httpx.get(url, follow_redirects=True, timeout=120)
        if response.status_code != 200:
            raise RuntimeError(f"No se pudo descargar la pantalla {frame.get('index')}")
        content = response.content
        size = len(content)  # el servidor no siempre anuncia el tamaño
    if size > TELEGRAM_FILE_MAX_BYTES:
        result = asyncio.run(
            telegram._make_request("sendMessage", {"chat_id": chat_id, "text": f"{caption}\n{url}"})
        )
    else:
        name = urlparse(url).path.rsplit("/", 1)[-1] or f"{frame.get('index')}.jpg"
        result = asyncio.run(
            telegram._make_request(
                "sendDocument",
                {"chat_id": chat_id, "caption": caption},
                files={"document": (name, content)},
            )
        )
    if not result.get("ok"):
        raise RuntimeError(f"Telegram no aceptó la pantalla {frame.get('index')}")


def _send_done_button(chat_id: str, post_id: int, total: int) -> None:
    from services.telegram_service import TelegramService

    payload = {
        "chat_id": chat_id,
        "text": f"Las {total} pantallas están enviadas. Súbelas a Instagram en este orden.",
        "reply_markup": {
            "inline_keyboard": [
                [{"text": "Ya las he subido", "callback_data": f"st:{post_id}:done"}]
            ]
        },
    }
    asyncio.run(TelegramService()._make_request("sendMessage", payload))


def deliver(supabase: Any, publisher: Any, post: Dict[str, Any]) -> None:
    """Publica (o envía por Telegram) las pantallas pendientes, en orden.

    Pantalla con error → vuelve a `pending` y se relanza el error (reintento del job).
    Resultado incierto, o no poder guardar `published` → `InstagramPublishUncertain`: ni se
    sigue ni se repite. Con todas hechas solo cambia el estado del post (idempotente)."""
    post_id = post["id"]
    account_id = post.get("instagram_account_id")
    telegram = delivery_of(post) == "telegram"
    done_state = "sent" if telegram else "published"

    chat_id = None
    if telegram:
        account = (
            supabase.table("instagram_accounts")
            .select("telegram_chat_id")
            .eq("id", account_id)
            .single()
            .execute()
            .data
            or {}
        )
        chat_id = account.get("telegram_chat_id")
        if not chat_id:
            raise ValueError(
                "TELEGRAM_NOT_LINKED: la cuenta no tiene un chat de Telegram vinculado"
            )

    frames = frames_of(post)
    total = len(frames)
    if any(f.get("state") == "publishing" for f in frames):
        raise InstagramPublishUncertain(
            f"Post {post_id}: una pantalla quedó publicándose sin confirmar"
        )

    for frame in [f for f in frames if f.get("state") not in ("published", "sent")]:
        index = frame["index"]
        if not frame.get("rendered_url"):
            raise ValueError(f"La pantalla {index} no tiene imagen")
        if not update_frame(supabase, post_id, index, {"state": "publishing"}):
            raise RuntimeError(f"No se pudo reservar la pantalla {index}")
        try:
            if telegram:
                _send_frame_to_telegram(str(chat_id), frame, total)
                result: Dict[str, Any] = {}
            else:
                url = frame["rendered_url"]
                result = publisher.publish_post(
                    media_url=url,
                    caption="",
                    instagram_account_id=account_id,
                    post_type="STORY",
                    video_url=url if _is_video(frame) else None,
                )
        except InstagramPublishUncertain:
            raise
        except Exception:
            update_frame(supabase, post_id, index, {"state": "pending"})
            raise

        changes: Dict[str, Any] = {"state": done_state}
        if not telegram:
            changes["instagram_post_id"] = result.get("id")
            changes["published_at"] = datetime.now(timezone.utc).isoformat()
        if not update_frame(supabase, post_id, index, changes):
            raise InstagramPublishUncertain(
                f"Post {post_id}: pantalla {index} entregada pero no se pudo guardar"
            )

    final = SENT_TO_TELEGRAM if telegram else SEQUENCE_DONE
    fields: Dict[str, Any] = {"status": final}
    if not telegram:
        fields["publication_date"] = datetime.now(timezone.utc).isoformat()
    if not _mark_post(supabase, post_id, fields):
        raise RuntimeError(f"Post {post_id}: pantallas entregadas pero no se pudo cerrar el post")
    if telegram:
        _send_done_button(str(chat_id), post_id, total)


def resolve_uncertain_frames(
    structure: Dict[str, Any], published: bool
) -> tuple[Dict[str, Any], str]:
    """Tras confirmar un incierto: «Se publicó» marca `published` la pantalla en `publishing`;
    «No se publicó» la devuelve a `pending`. Devuelve la estructura nueva y el estado del post:
    `sequence_done` si no queda ninguna pendiente, `draft` si quedan (la pestaña ofrece
    «Publicar las que faltan»)."""
    structure = copy.deepcopy(structure or {})
    frames = [f for f in structure.get("frames") or [] if isinstance(f, dict)]
    for frame in frames:
        if frame.get("state") == "publishing":
            if published:
                frame["state"] = "published"
                frame["published_at"] = datetime.now(timezone.utc).isoformat()
            else:
                frame["state"] = "pending"
    remaining = [f for f in frames if f.get("state") not in ("published", "sent")]
    return structure, "draft" if remaining else SEQUENCE_DONE


__all__ = [
    "PUBLISH_UNCERTAIN",
    "deliver",
    "delivery_of",
    "failure_summary",
    "frames_of",
    "is_sequence",
    "missing_frames",
    "pending_frames",
    "resolve_uncertain_frames",
    "telegram_caption",
    "update_frame",
]
