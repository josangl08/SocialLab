"""Rutas de las secuencias de Stories (AD-6, AD-7, AD-10, AD-13).

Una secuencia es una sola fila de `posts`; su estado vive en `content_structure.frames`.
Las lecturas y la propiedad se comprueban con el cliente del usuario (RLS) y, además, con
`user_id` explícito. Storage y las métricas usan el cliente de servicio.
"""

import functools
import hashlib
import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from supabase import Client

from auth.dependencies import get_current_user, get_user_supabase_client
from database.supabase_client import ThreadLocalClient, get_supabase_admin_client
from models.schemas import StoryFramePatch, StoryScheduleRequest, User
from services.analytics.analytics_service import AnalyticsService
from services.google_drive_connector import get_drive_connector
from services.media_thumbnails import is_storage_video
from services.post_media import normalize_upload, open_image, to_jpeg
from services.post_publish_service import is_publishing
from services.scheduler.post_scheduler import (
    PostScheduler,
    PublicationInProgress,
    SchedulingDisabledError,
    scheduling_enabled,
)
from services.story_render import render_frame, resolve_layout
from services.story_sequence_service import (
    STORIES_BUCKET,
    delivery_of,
    frame_files,
    frame_storage_paths,
    frames_of,
    is_sequence,
    missing_frames,
)
from utils.pagination import fetch_all
from utils.timezones import effective_timezone
from utils.upload_limits import IMAGE_MAX_BYTES, read_upload_bounded_sync

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/stories", tags=["stories"])

admin_supabase = ThreadLocalClient(get_supabase_admin_client)

# Tope de Meta para vídeos de Stories (el de la app es 150 MB)
STORY_VIDEO_MAX_BYTES = 100 * 1024 * 1024
COVER_MAX_BYTES = 8 * 1024 * 1024
ACTIVE_WINDOW = timedelta(hours=24)
EDITABLE_POST_STATUSES = ("draft", "scheduled", "failed")
SCHEDULABLE_POST_STATUSES = ("draft", "scheduled", "failed")
_STORY_KINDS = ("story", "stories")


class ApiError(Exception):
    """Error con código: el cuerpo lleva `detail` (texto) y `code`, como el resto de la API."""

    def __init__(self, status: int, code: str, detail: str, **extra: Any):
        super().__init__(detail)
        self.status, self.code, self.detail, self.extra = status, code, detail, extra


def _handles_errors(func: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except ApiError as e:
            return JSONResponse(
                status_code=e.status, content={"detail": e.detail, "code": e.code, **e.extra}
            )
        except HTTPException as e:
            return JSONResponse(status_code=e.status_code, content={"detail": e.detail})

    return wrapper


def get_scheduler() -> PostScheduler:
    return PostScheduler()


# --- Lectura de la secuencia y comprobaciones comunes ---


def _owned_sequence(supabase: Client, user: User, post_id: int) -> Dict[str, Any]:
    rows = (
        supabase.table("posts").select("*").eq("id", post_id).eq("user_id", user.id).execute().data
        or []
    )
    if not rows or not is_sequence(rows[0]):
        raise ApiError(404, "NOT_FOUND", "Secuencia no encontrada")
    return rows[0]


def _owned_account(supabase: Client, user: User, account_id: int) -> Dict[str, Any]:
    rows = (
        supabase.table("instagram_accounts")
        .select("*")
        .eq("id", account_id)
        .eq("user_id", user.id)
        .execute()
        .data
        or []
    )
    if not rows:
        raise ApiError(404, "NOT_FOUND", "Cuenta no encontrada")
    return rows[0]


def _require_not_publishing(supabase: Client, post_id: int) -> None:
    if is_publishing(supabase, post_id):
        raise ApiError(
            409, "PUBLISH_IN_PROGRESS", "La secuencia se está publicando: espera a que termine."
        )


def _find_frame(post: Dict[str, Any], index: int) -> Dict[str, Any]:
    frame = next((f for f in frames_of(post) if f.get("index") == index), None)
    if frame is None:
        raise ApiError(404, "NOT_FOUND", "Pantalla no encontrada")
    return frame


def _require_unlocked(post: Dict[str, Any], frame: Dict[str, Any]) -> None:
    if frame.get("state") in ("published", "sent") or post.get("status") not in (
        EDITABLE_POST_STATUSES
    ):
        raise ApiError(409, "FRAME_LOCKED", "Esa pantalla ya salió: no se puede cambiar.")


def _require_still_editable(supabase: Client, post_id: int, index: int) -> None:
    """Antes de guardar: una publicación pudo empezar, terminar o fallar a medias (AD-8)."""
    # La reserva se mira antes de leer la fila: al revés, un job corto se cuela entre las dos
    _require_not_publishing(supabase, post_id)
    post = supabase.table("posts").select("*").eq("id", post_id).single().execute().data or {}
    _require_unlocked(post, _find_frame(post, index))


def _editable_frame(
    supabase: Client, user: User, post_id: int, index: int
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(post, pantalla) listos para editar; todas las negativas llegan antes de tocar Storage o Drive."""
    post = _owned_sequence(supabase, user, post_id)
    frame = _find_frame(post, index)
    _require_unlocked(post, frame)
    _require_not_publishing(supabase, post_id)
    return post, frame


def _set_post_fields(supabase: Client, post_id: int, fields: Dict[str, Any]) -> None:
    supabase.table("posts").update(fields).eq("id", post_id).execute()


def _set_structure_keys(supabase: Client, post_id: int, keys: Dict[str, Any]) -> None:
    """Mezcla claves de primer nivel sobre la estructura recién leída (nunca una copia vieja)."""
    row = supabase.table("posts").select("content_structure").eq("id", post_id).single().execute()
    structure = dict((row.data or {}).get("content_structure") or {})
    structure.update(keys)
    _set_post_fields(supabase, post_id, {"content_structure": structure})


def _with_source_url(frame: Dict[str, Any], client: Optional[Client] = None) -> Dict[str, Any]:
    """Expone la URL pública del original en Storage para las miniaturas de estilo (AD-17)."""
    source_path = frame.get("source_path")
    if source_path and not frame.get("source_url"):
        storage = client.storage.from_(STORIES_BUCKET) if client is not None else _storage()
        return {**frame, "source_url": storage.get_public_url(source_path)}
    return frame


def _frame_of(supabase: Client, post_id: int, index: int) -> Dict[str, Any]:
    row = supabase.table("posts").select("*").eq("id", post_id).single().execute().data or {}
    frame = next((f for f in frames_of(row) if f.get("index") == index), {})
    return _with_source_url(frame) if frame else frame


# --- Storage y pintado ---


def _storage() -> Any:
    return admin_supabase.storage.from_(STORIES_BUCKET)


def _version(*parts: Any) -> str:
    digest = hashlib.sha1(usedforsecurity=False)
    for part in parts:
        digest.update(part if isinstance(part, bytes) else str(part).encode())
    return digest.hexdigest()[:10]


def _upload(path: str, data: bytes, content_type: str) -> str:
    storage = _storage()
    storage.upload(path, data, {"content-type": content_type, "upsert": "true"})
    return storage.get_public_url(path)


def _remove(paths: List[str]) -> None:
    if not paths:
        return
    try:
        _storage().remove(paths)
    except Exception as e:  # noqa: BLE001 - un fichero huérfano no debe romper la edición
        logger.warning(f"No se pudieron borrar {paths} de Storage: {e}")


@contextmanager
def _new_files() -> Iterator[List[str]]:
    """Si algo falla antes de guardar, borra lo subido: ninguna fila llega a apuntarlo."""
    uploaded: List[str] = []
    try:
        yield uploaded
    except Exception as e:
        # Un guardado sin respuesta pudo llegar a la BD: sus ficheros no se tocan
        if not (isinstance(e, ApiError) and e.code == "SAVE_FAILED"):
            _remove(uploaded)
        raise


def _write_frame(
    supabase: Client, post_id: int, index: int, fields: Dict[str, Any], post_fields: Dict[str, Any]
) -> Tuple[Dict[str, Any], bool]:
    """Un UPDATE condicionado a la fila leída; devuelve la pantalla anterior y si se escribió."""
    row = supabase.table("posts").select("*").eq("id", post_id).single().execute().data or {}
    # La reserva se mira después: lo que publique entre ambas cambia un `state` y no casa
    _require_not_publishing(supabase, post_id)
    before = _find_frame(row, index)
    _require_unlocked(row, before)
    structure = dict(row["content_structure"])
    structure["frames"] = [
        {**f, **fields} if f.get("index") == index else f for f in structure["frames"]
    ]
    query = (
        supabase.table("posts")
        .update({"content_structure": structure, **post_fields})
        .eq("id", post_id)
        .in_("status", list(EDITABLE_POST_STATUSES))
    )
    # Publicar o enviar siempre cambia el `state` de alguna pantalla
    for position, frame in enumerate(row["content_structure"]["frames"]):
        path = f"content_structure->frames->{position}->>state"
        state = frame.get("state")
        query = query.is_(path, "null") if state is None else query.eq(path, state)
    return before, bool(query.execute().data)


def _save_frame(
    supabase: Client,
    post_id: int,
    index: int,
    fields: Dict[str, Any],
    post_fields: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Guarda la pantalla y devuelve los ficheros que dejan de usarse (se borran después, AD-8)."""
    failed = ApiError(500, "SAVE_FAILED", "No se pudo guardar la pantalla.")
    unsure = False  # un intento sin respuesta pudo escribir
    for _ in range(2):
        try:
            before, saved = _write_frame(supabase, post_id, index, fields, post_fields or {})
            if not saved:
                raise ApiError(
                    409,
                    "PUBLISH_IN_PROGRESS",
                    "La secuencia se está publicando: espera a que termine.",
                )
            break
        except ApiError as e:
            # Con la escritura en duda, `SAVE_FAILED` conserva los ficheros subidos
            if unsure:
                raise failed from e
            raise
        except Exception as e:  # noqa: BLE001 - cualquier fallo de BD se reintenta una vez
            unsure = True
            logger.error(f"Post {post_id}: no se pudo guardar la pantalla {index}: {e}")
    else:
        raise failed
    kept = set(frame_files(post_id, {**before, **fields}))
    return [path for path in frame_files(post_id, before) if path not in kept]


def _remove_replaced(supabase: Client, post_id: int, paths: List[str]) -> None:
    """Un job recién reservado puede estar leyendo aún la URL antigua: entonces no se borra."""
    if paths and not is_publishing(supabase, post_id):
        _remove(paths)


def _sniff_video(data: bytes) -> Optional[str]:
    """«mp4» o «mov» según la cabecera `ftyp`; None si no es un vídeo MP4/MOV."""
    if len(data) < 12 or data[4:8] != b"ftyp":
        return None
    return "mov" if data[8:12] == b"qt  " else "mp4"


def _download_source(source_path: str) -> bytes:
    try:
        data = _storage().download(source_path)
    except Exception as e:  # noqa: BLE001
        logger.error(f"No se pudo leer el original {source_path}: {e}")
        raise ApiError(502, "STORAGE_ERROR", "No se pudo leer la foto original.") from e
    return data


def _render(photo: bytes, text: str, layout: str = "auto") -> bytes:
    try:
        return render_frame(photo, text, layout=layout)
    except ValueError as e:
        raise ApiError(422, "INVALID_IMAGE", "No se pudo leer la imagen.") from e


def _cover_from(data: Optional[bytes]) -> Optional[bytes]:
    """Portada JPEG de un fotograma; None si no se puede leer (el vídeo se guarda igual)."""
    if not data:
        return None
    try:
        return to_jpeg(open_image(data), COVER_MAX_BYTES)
    except Exception:  # noqa: BLE001 - cualquier formato ilegible
        return None


def _commit_photo(
    supabase: Client, post: Dict[str, Any], frame: Dict[str, Any], source: bytes, changes: Dict
) -> Dict[str, Any]:
    """Pinta `source` con el texto y estilo de la pantalla y lo guarda; devuelve la pantalla nueva."""
    post_id, index = post["id"], frame["index"]
    text = changes.get("text", frame.get("text") or "")
    layout_choice = changes.get("layout", frame.get("layout") or "auto")
    try:
        applied = resolve_layout(source, layout_choice)
    except ValueError as e:
        raise ApiError(422, "INVALID_IMAGE", "No se pudo leer la imagen.") from e
    rendered = _render(source, text, layout_choice)
    # Pintar tarda segundos: el job pudo arrancar mientras tanto (AD-8)
    _require_not_publishing(supabase, post_id)
    paths = frame_storage_paths(post_id, index, uuid.uuid4().hex[:12])
    new_source = "source_bytes" in changes
    with _new_files() as uploaded:
        if new_source:
            _upload(paths["source"], source, "image/jpeg")
            uploaded.append(paths["source"])
        url = _upload(paths["rendered"], rendered, "image/jpeg")
        uploaded.append(paths["rendered"])
        # La subida también tarda: se guarda dentro del bloque para borrar lo subido si no entra
        fields = {
            **{k: v for k, v in changes.items() if k != "source_bytes"},
            "media_type": "image",
            # Al cambiar solo texto o estilo no se toca: otra edición pudo cambiar la foto
            **({"source_path": paths["source"]} if new_source else {}),
            "layout": layout_choice,
            "applied_layout": applied,
            "rendered_url": f"{url}?v={_version(source, text, layout_choice, applied)}",
            "cover_url": None,
        }
        post_fields = {
            "media_url": fields["rendered_url"],
            "thumbnail_url_base": None,
            "media_thumbnail_url": None,
        }
        replaced = _save_frame(
            supabase, post_id, index, fields, post_fields if index == 1 else None
        )
    _remove_replaced(supabase, post_id, replaced)
    return _frame_of(supabase, post_id, index)


def _commit_video(
    supabase: Client,
    post: Dict[str, Any],
    frame: Dict[str, Any],
    data: bytes,
    ext: str,
    cover: Optional[bytes],
    changes: Dict,
) -> Dict[str, Any]:
    post_id, index = post["id"], frame["index"]
    _require_not_publishing(supabase, post_id)
    paths = frame_storage_paths(post_id, index, uuid.uuid4().hex[:12])
    with _new_files() as uploaded:
        url = _upload(paths[ext], data, "video/quicktime" if ext == "mov" else "video/mp4")
        uploaded.append(paths[ext])
        cover_url = None
        if cover:
            cover_url = _upload(paths["cover"], cover, "image/jpeg")
            uploaded.append(paths["cover"])
        fields = {
            **changes,
            "media_type": "video",
            "source_path": None,
            "rendered_url": f"{url}?v={_version(data[:4096], len(data))}",
            "cover_url": f"{cover_url}?v={_version(cover)}" if cover_url and cover else None,
        }
        post_fields = {
            "media_url": fields["rendered_url"],
            "thumbnail_url_base": None,
            "media_thumbnail_url": fields["cover_url"],
        }
        replaced = _save_frame(
            supabase, post_id, index, fields, post_fields if index == 1 else None
        )
    _remove_replaced(supabase, post_id, replaced)
    return _frame_of(supabase, post_id, index)


# --- PATCH de una pantalla ---


@router.patch("/{post_id}/frames/{index}")
@_handles_errors
def patch_frame(
    post_id: int,
    index: int,
    body: StoryFramePatch,
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
) -> Any:
    post, frame = _editable_frame(supabase, current_user, post_id, index)
    changes: Dict[str, Any] = {}
    if body.text is not None:
        changes["text"] = body.text.strip()
    if body.layout is not None:
        changes["layout"] = body.layout

    if body.drive_file_id:
        too_large = ApiError(413, "TOO_LARGE", "El vídeo supera los 100 MB que admite Instagram.")
        try:
            drive = get_drive_connector(str(current_user.id))
            # El tamaño se consulta antes: un vídeo enorme no llega a descargarse
            meta = drive.get_file_metadata(body.drive_file_id)
            oversized = (
                str(meta.get("mimeType")).startswith("video/")
                and int(meta.get("size") or 0) > STORY_VIDEO_MAX_BYTES
            )
            data = b"" if oversized else drive.get_image_bytes(body.drive_file_id)[0]
        except Exception as e:  # noqa: BLE001 - Drive caído o sin permiso: la pantalla no cambia
            logger.error(f"Drive no devolvió {body.drive_file_id} para la secuencia {post_id}: {e}")
            raise ApiError(502, "DRIVE_ERROR", "No se pudo descargar el archivo de Drive.") from e
        if oversized:
            raise too_large
        changes["drive_file_id"] = body.drive_file_id
        ext = _sniff_video(data)
        if ext:
            if len(data) > STORY_VIDEO_MAX_BYTES:
                raise too_large
            cover = None
            try:
                cover = _cover_from(
                    get_drive_connector(str(current_user.id)).get_thumbnail_bytes(
                        body.drive_file_id, 1080
                    )
                )
            except Exception as e:  # noqa: BLE001 - sin portada se ve el icono de vídeo
                logger.warning(f"Sin portada para el vídeo {body.drive_file_id}: {e}")
            return _commit_video(supabase, post, frame, data, ext, cover, changes)
        try:
            normalized, _ext, _ctype = normalize_upload(data, "drive.jpg", "image/jpeg")
        except ValueError as e:
            raise ApiError(422, "INVALID_IMAGE", "No se pudo leer la imagen de Drive.") from e
        return _commit_photo(
            supabase, post, frame, normalized, {**changes, "source_bytes": normalized}
        )

    # Solo texto
    if frame.get("media_type") == "video" or not frame.get("source_path"):
        if changes:
            _save_frame(supabase, post_id, index, changes)
        else:
            _require_still_editable(supabase, post_id, index)
        return _frame_of(supabase, post_id, index)
    source = _download_source(frame["source_path"])
    return _commit_photo(supabase, post, frame, source, changes)


# --- Subida desde el dispositivo ---


@router.post("/{post_id}/frames/{index}/media")
@_handles_errors
def upload_frame_media(
    post_id: int,
    index: int,
    file: UploadFile = File(...),
    cover: Optional[UploadFile] = File(None),
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
) -> Any:
    post, frame = _editable_frame(supabase, current_user, post_id, index)
    name = (file.filename or "").lower()
    declared_video = (file.content_type or "").lower().startswith("video/") or name.endswith(
        (".mp4", ".mov")
    )
    data = read_upload_bounded_sync(
        file, STORY_VIDEO_MAX_BYTES if declared_video else IMAGE_MAX_BYTES
    )

    if declared_video:
        ext = _sniff_video(data)
        if ext is None:
            raise ApiError(422, "INVALID_VIDEO", "El vídeo debe ser un MP4 o un MOV válido.")
        cover_bytes = None
        if cover is not None:
            try:
                cover_bytes = _cover_from(read_upload_bounded_sync(cover, COVER_MAX_BYTES))
            except HTTPException:
                cover_bytes = None
        return _commit_video(supabase, post, frame, data, ext, cover_bytes, {"drive_file_id": None})

    try:
        normalized, _ext, _ctype = normalize_upload(data, file.filename or "", file.content_type)
    except ValueError as e:
        raise ApiError(422, "INVALID_IMAGE", "No se pudo leer la imagen.") from e
    return _commit_photo(
        supabase, post, frame, normalized, {"drive_file_id": None, "source_bytes": normalized}
    )


# --- Programar, desprogramar y confirmar ---


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


@router.put("/{post_id}/schedule")
@_handles_errors
def schedule_sequence(
    post_id: int,
    body: StoryScheduleRequest,
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
) -> Any:
    post = _owned_sequence(supabase, current_user, post_id)
    if not scheduling_enabled():
        raise ApiError(
            409, "scheduling_disabled", "Programación desactivada en este entorno (local)."
        )
    _require_not_publishing(supabase, post_id)
    if post.get("status") not in SCHEDULABLE_POST_STATUSES:
        raise ApiError(409, "INVALID_STATE", "La secuencia no se puede programar en este estado.")
    if body.delivery == "instagram" and any(f.get("state") == "sent" for f in frames_of(post)):
        raise ApiError(
            409,
            "MIXED_DELIVERY",
            "Parte de la secuencia ya se envió a Telegram: pide allí las que faltan.",
        )
    missing = missing_frames(post)
    if missing:
        raise ApiError(
            422,
            "MEDIA_REQUIRED",
            f"Faltan imagen o vídeo en las pantallas {', '.join(map(str, missing))}.",
            missing=missing,
        )
    now = datetime.now(timezone.utc)
    when = _utc(body.scheduled_at) if body.scheduled_at else now
    if body.scheduled_at and when <= now:
        raise ApiError(422, "PAST_DATE", "La hora de publicación debe ser futura.")
    if body.delivery == "telegram":
        account = _owned_account(supabase, current_user, post["instagram_account_id"])
        if not account.get("telegram_chat_id"):
            raise ApiError(
                409,
                "TELEGRAM_NOT_LINKED",
                "Vincula Telegram en el Studio para recibirlas en el móvil.",
            )

    previous = {"status": post.get("status"), "scheduled_at": post.get("scheduled_at")}
    _set_structure_keys(supabase, post_id, {"delivery": body.delivery})
    _set_post_fields(supabase, post_id, {"status": "scheduled", "scheduled_at": when.isoformat()})
    try:
        get_scheduler().schedule_post(post_id, when)
    except PublicationInProgress as e:
        _set_post_fields(supabase, post_id, previous)
        raise ApiError(
            409, "PUBLISH_IN_PROGRESS", "La secuencia se está publicando: espera a que termine."
        ) from e
    except SchedulingDisabledError as e:
        _set_post_fields(supabase, post_id, previous)
        raise ApiError(409, "scheduling_disabled", str(e)) from e
    except ValueError as e:
        _set_post_fields(supabase, post_id, previous)
        raise ApiError(422, "MEDIA_REQUIRED", str(e), missing=missing) from e
    except Exception:
        _set_post_fields(supabase, post_id, previous)
        raise
    return _owned_sequence(supabase, current_user, post_id)


@router.delete("/{post_id}/schedule")
@_handles_errors
def unschedule_sequence(
    post_id: int,
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
) -> Any:
    post = _owned_sequence(supabase, current_user, post_id)
    _require_not_publishing(supabase, post_id)
    if post.get("status") != "scheduled":
        raise ApiError(409, "INVALID_STATE", "La secuencia no está programada.")
    if not get_scheduler().cancel_scheduled_post(post_id):
        _require_not_publishing(supabase, post_id)
        raise ApiError(500, "CANCEL_FAILED", "No se pudo desprogramar la secuencia.")
    _set_post_fields(supabase, post_id, {"status": "draft"})
    return _owned_sequence(supabase, current_user, post_id)


@router.post("/{post_id}/confirm-manual")
@_handles_errors
def confirm_manual(
    post_id: int,
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
) -> Any:
    post = _owned_sequence(supabase, current_user, post_id)
    if post.get("status") == "sequence_done" and delivery_of(post) == "telegram":
        return post  # repetido: inocuo
    if post.get("status") != "sent_to_telegram":
        raise ApiError(409, "INVALID_STATE", "Solo se confirma una secuencia enviada a Telegram.")
    supabase.table("posts").update(
        {"status": "sequence_done", "publication_date": datetime.now(timezone.utc).isoformat()}
    ).eq("id", post_id).eq("status", "sent_to_telegram").execute()
    return _owned_sequence(supabase, current_user, post_id)


# --- Lectura de la pestaña ---


def _parse_ts(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return _utc(datetime.fromisoformat(value))
    except ValueError:
        return None


def _image_url(url: Optional[str], known_video: bool) -> Optional[str]:
    """La URL si es una imagen; None si es un vídeo, para que la interfaz pinte el icono."""
    return None if known_video or not url or is_storage_video(url) else url


def _is_story(row: Dict[str, Any]) -> bool:
    kind = (row.get("content_format") or row.get("post_type") or "").lower()
    return kind in _STORY_KINDS


def _views(metrics_by_post: Dict[int, Dict[str, Any]], post_id: Any) -> Optional[int]:
    return (metrics_by_post.get(post_id) or {}).get("views")


def _story_views(post_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Métricas guardadas de varias Stories (post_performance no tiene RLS: cliente de servicio)."""
    out: Dict[int, Dict[str, Any]] = {}
    if not post_ids:
        return out
    try:
        service = AnalyticsService(admin_supabase)
        for post_id in post_ids:
            metrics = service.get_story_metrics(post_id)
            if metrics:
                out[post_id] = metrics
    except Exception as e:  # noqa: BLE001 - sin métricas la pestaña sigue funcionando
        logger.warning(f"No se pudieron leer las métricas de Stories: {e}")
    return out


@router.get("")
@_handles_errors
def get_stories(
    account_id: int,
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
) -> Any:
    account = _owned_account(supabase, current_user, account_id)
    zone = ZoneInfo(effective_timezone(account))
    now = datetime.now(timezone.utc)
    now_local = now.astimezone(zone)

    rows = fetch_all(
        lambda: (
            supabase.table("posts")
            .select("*")
            .eq("user_id", current_user.id)
            .eq("instagram_account_id", account_id)
            .order("id")
        )
    )
    stories = [r for r in rows if _is_story(r)]
    sequences = [r for r in stories if is_sequence(r)]
    singles = [r for r in stories if not is_sequence(r)]

    # Ids de pantallas ya publicadas: su fila sincronizada y la pantalla son la misma Story
    synced_ids = {r.get("instagram_post_id") for r in singles if r.get("instagram_post_id")}

    active: List[Dict[str, Any]] = []
    for row in singles:
        if row.get("status") != "published":
            continue
        published = _parse_ts(row.get("publication_date")) or _parse_ts(row.get("created_at"))
        if published is None or now - published >= ACTIVE_WINDOW:
            continue
        active.append(
            {
                "id": row["id"],
                "instagram_post_id": row.get("instagram_post_id"),
                "text": row.get("content"),
                "media_url": row.get("media_thumbnail_url")
                or _image_url(row.get("media_url"), row.get("post_type") == "VIDEO"),
                "published_at": published.isoformat(),
                "expires_at": (published + ACTIVE_WINDOW).isoformat(),
                "sequence_id": None,
                "frame_index": None,
            }
        )
    for seq in sequences:
        for frame in frames_of(seq):
            ig_id = frame.get("instagram_post_id")
            if frame.get("state") != "published" or ig_id in synced_ids:
                continue
            published = _parse_ts(frame.get("published_at"))
            if published is None or now - published >= ACTIVE_WINDOW:
                continue
            active.append(
                {
                    "id": seq["id"],
                    "instagram_post_id": ig_id,
                    "text": frame.get("text"),
                    "media_url": frame.get("cover_url")
                    or _image_url(frame.get("rendered_url"), frame.get("media_type") == "video"),
                    "published_at": published.isoformat(),
                    "expires_at": (published + ACTIVE_WINDOW).isoformat(),
                    "sequence_id": seq["id"],
                    "frame_index": frame.get("index"),
                }
            )
    metrics = _story_views([a["id"] for a in active if a["sequence_id"] is None])
    for entry in active:
        entry["views"] = _views(metrics, entry["id"]) if entry["sequence_id"] is None else None
    active.sort(key=lambda a: a["published_at"], reverse=True)

    pending = sorted(
        (s for s in sequences if s.get("status") != "sequence_done"),
        key=lambda s: s.get("created_at") or "",
        reverse=True,
    )
    # La interfaz lee cada secuencia como un `Post`: las pantallas van en `content_structure`
    sequence_out = []
    for s in pending:
        enriched_frames = [_with_source_url(f, supabase) for f in frames_of(s)]
        sequence_out.append(
            {
                **s,
                "content_structure": {
                    **(s.get("content_structure") or {}),
                    "frames": enriched_frames,
                },
                "topic": (s.get("content_structure") or {}).get("topic"),
                "delivery": delivery_of(s),
                "frames": enriched_frames,
                "missing": missing_frames(s),
            }
        )

    def local_date(value: Any) -> Optional[str]:
        ts = _parse_ts(value)
        return ts.astimezone(zone).date().isoformat() if ts else None

    monday = now_local - timedelta(days=now_local.weekday())
    week: list[dict[str, Any]] = []
    for offset in range(7):
        iso = (monday + timedelta(days=offset)).date().isoformat()
        week.append(
            {
                "date": iso,
                "is_today": iso == now_local.date().isoformat(),
                "published": 0,
                "scheduled": 0,
                "missing": 0,
            }
        )
    by_day = {d["date"]: d for d in week}
    # La semana cuenta todo lo publicado, también lo que ya caducó (no solo `active`)
    published_at = [
        row.get("publication_date") or row.get("created_at")
        for row in singles
        if row.get("status") == "published"
    ] + [
        frame.get("published_at")
        for seq in sequences
        for frame in frames_of(seq)
        if frame.get("state") == "published" and frame.get("instagram_post_id") not in synced_ids
    ]
    for value in published_at:
        day = by_day.get(local_date(value) or "")
        if day:
            day["published"] += 1
    for seq in pending:
        if seq.get("status") == "scheduled":
            day = by_day.get(local_date(seq.get("scheduled_at")) or "")
            if day:
                day["scheduled"] += 1
        day = by_day.get(local_date(seq.get("created_at")) or "")
        if day:
            day["missing"] += len(missing_frames(seq))

    return {"active": active, "sequences": sequence_out, "week": week}
