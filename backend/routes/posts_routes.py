import asyncio
import json
import uuid
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form, BackgroundTasks
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi import status as http_status
from pydantic import BaseModel, Field

from auth.dependencies import (
    get_current_user,
    get_user_supabase_client,
)
from database.supabase_client import ThreadLocalClient, get_supabase_admin_client
from models.schemas import User, Post
from services.carousel_children import save_slides_children, slide_images_changed
from services.media_thumbnails import (
    DEFAULT_THUMBNAIL_SIZE,
    IMAGE_CACHE_HEADERS,
    THUMBNAIL_MEDIA_TYPE,
    ThumbnailSize,
    is_storage_video,
    render_all_sizes,
)
from services.post_media import normalize_upload
from utils.collaborators import normalize_collaborators
from utils.pagination import fetch_all
from utils.upload_limits import max_upload_bytes, read_upload_bounded_sync
from services.thumbnail_store import generate_once, save_in_background
from services.publisher.instagram_publisher import REEL_TYPES, STORY_POST_TYPES
from services.post_publish_service import (
    _ALREADY_PUBLISHING,
    is_publishing,
    publish_post_now,
    require_not_publishing,
    resolve_uncertain_post,
    sequence_conflict_response,
)
from services.story_sequence_service import (
    frames_of,
    is_sequence,
    remove_sequence_files,
)
from services.scheduler.post_scheduler import (
    PublicationInProgress,
    SchedulingDisabledError,
    require_scheduling_enabled,
)
from services.analytics.analytics_service import AnalyticsService
from supabase import Client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/posts", tags=["posts"])

admin_supabase = ThreadLocalClient(get_supabase_admin_client)


CONTENT_FORMATS = ("post", "reel", "carousel", "story")
TRIAL_GRADUATIONS = ("MANUAL", "SS_PERFORMANCE")


def _scheduling_disabled_response(e: SchedulingDisabledError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(e), "code": "scheduling_disabled"})


def _structure_fields(content_format: Optional[str], content_structure: Optional[str]) -> dict:
    """Valida `content_format` y `content_structure` (JSON con slides | beats | frames) del formulario.
    Solo devuelve los campos enviados, para no borrar la estructura de un post al editar otros campos."""
    fields: dict = {}
    if content_format is not None:
        if content_format not in CONTENT_FORMATS:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"content_format debe ser uno de {', '.join(CONTENT_FORMATS)}.",
            )
        fields["content_format"] = content_format
    if content_structure is not None:
        try:
            parsed = json.loads(content_structure)
        except json.JSONDecodeError:
            parsed = None
        if not isinstance(parsed, dict):
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="content_structure debe ser un objeto JSON.",
            )
        fields["content_structure"] = parsed
    return fields


def _require_caption(content: str, post_type: str, content_format: Optional[str]) -> None:
    """Solo una Story se puede guardar sin caption: Instagram no lo publica (AD-11)."""
    if content:
        return
    if any((kind or "").upper() in STORY_POST_TYPES for kind in (post_type, content_format)):
        return
    raise HTTPException(
        status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="El texto de la publicación es obligatorio.",
    )


def _format_for_type(post_type: Optional[str]) -> str:
    """`post_type` (Studio, Hermes o sync) → valor de `content_format`."""
    kind = (post_type or "").upper()
    if kind in REEL_TYPES:
        return "reel"
    if kind in STORY_POST_TYPES:
        return "story"
    if kind in ("CAROUSEL", "CAROUSEL_ALBUM"):
        return "carousel"
    return "post"


class PublishPostRequest(BaseModel):
    # Sin valor se usa el tipo guardado en el post (resolve_publish_type)
    post_type: Optional[str] = Field(default=None)


class PublishPostResponse(BaseModel):
    success: bool
    message: str
    instagram_post_id: Optional[str] = None
    permalink: Optional[str] = None
    published_at: Optional[datetime] = None


class ResolveUncertainRequest(BaseModel):
    # True: salió en Instagram; False: vuelve a borrador
    published: bool


def _parse_collaborators(raw: Optional[str]) -> Optional[list]:
    """Form → lista normalizada; None si el campo no viaja. 400 si no valida (AD-7)."""
    if raw is None:
        return None
    try:
        value = json.loads(raw)
        if not isinstance(value, list):
            raise ValueError("collaborators debe ser una lista de usernames")
        return normalize_collaborators(value)
    except ValueError as e:  # incluye JSONDecodeError
        raise HTTPException(status_code=400, detail=str(e))


@router.post("", response_model=Post)
def create_post(
    background_tasks: BackgroundTasks,
    content: str = Form(""),
    post_type: str = Form(...),
    status: str = Form(...),
    scheduled_at: Optional[datetime] = Form(None),
    media_file: Optional[UploadFile] = File(None),
    instagram_account_id: Optional[int] = Form(None),
    notify_telegram: bool = Form(True),
    content_format: Optional[str] = Form(None),
    content_structure: Optional[str] = Form(None),
    trial_graduation: Optional[str] = Form(None),
    collaborators: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
):
    _require_caption(content, post_type, content_format)
    structure_fields = _structure_fields(content_format, content_structure)
    collaborators_list = _parse_collaborators(collaborators)
    # AD-13: una secuencia solo se programa desde la pestaña Stories (un borrador sí se crea)
    if status == "scheduled" and is_sequence(
        {
            "content_format": content_format or post_type,
            "post_type": post_type,
            "content_structure": structure_fields.get("content_structure"),
        }
    ):
        return sequence_conflict_response()
    if trial_graduation is not None and trial_graduation not in TRIAL_GRADUATIONS:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"trial_graduation debe ser uno de {', '.join(TRIAL_GRADUATIONS)}.",
        )
    # Trial Reels (AD-10): solo los Reels se publican como prueba; en otros formatos se ignora
    if content_format != "reel":
        trial_graduation = None
    # AD-11: un post que pide revisión por Telegram nunca nace programado (todos los entornos)
    if notify_telegram and status == "scheduled":
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Para revisarlo por Telegram, crea la publicación como borrador.",
        )
    # AD-2: en un entorno pasivo ningún post queda en 'scheduled'
    if status == "scheduled":
        try:
            require_scheduling_enabled()
        except SchedulingDisabledError as e:
            return _scheduling_disabled_response(e)
    if not notify_telegram and status == "scheduled":
        if not scheduled_at:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Se requiere scheduled_at futuro para programar la publicación.",
            )
        now = datetime.now(timezone.utc)
        sched_dt = (
            scheduled_at
            if scheduled_at.tzinfo is not None
            else scheduled_at.replace(tzinfo=timezone.utc)
        )
        if sched_dt <= now:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="La fecha scheduled_at debe ser en el futuro.",
            )
        if not media_file:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Se requiere una imagen o vídeo para programar la publicación.",
            )

    if instagram_account_id is not None:
        account_check = (
            admin_supabase.table("instagram_accounts")
            .select("id")
            .eq("id", instagram_account_id)
            .eq("user_id", current_user.id)
            .execute()
        )
        if not account_check.data:
            raise HTTPException(
                status_code=403, detail="No tienes permiso para usar esta cuenta de Instagram."
            )

    media_url = None
    if media_file:
        try:
            file_content = read_upload_bounded_sync(
                media_file, max_upload_bytes(media_file.content_type)
            )
            try:
                file_content, file_extension, content_type = normalize_upload(
                    file_content, media_file.filename or "", media_file.content_type
                )
            except ValueError:
                raise HTTPException(
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="No se pudo leer la imagen.",
                )
            folder_map = {"draft": "drafts", "scheduled": "scheduled", "published": "published"}
            folder = folder_map.get(status, "drafts")
            unique_filename = f"{folder}/{uuid.uuid4()}.{file_extension}"
            admin_supabase.storage.from_("posts").upload(
                unique_filename, file_content, {"content-type": content_type}
            )
            media_url = admin_supabase.storage.from_("posts").get_public_url(unique_filename)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Error al procesar archivo multimedia: {str(e)}"
            )

    try:
        response = (
            supabase.table("posts")
            .insert(
                {
                    "user_id": current_user.id,
                    "content": content,
                    "media_url": media_url,
                    "post_type": post_type,
                    "status": status,
                    "scheduled_at": scheduled_at.isoformat() if scheduled_at else None,
                    "instagram_account_id": instagram_account_id,
                    "trial_graduation": trial_graduation,
                    **(
                        {"collaborators": collaborators_list}
                        if collaborators_list is not None
                        else {}
                    ),
                    **structure_fields,
                }
            )
            .execute()
        )

        if response.data:
            post = response.data[0]
            post["carousel_children"] = save_slides_children(supabase, post)
            if not notify_telegram and status == "scheduled" and scheduled_at:
                from services.scheduler.post_scheduler import PostScheduler

                try:
                    PostScheduler().schedule_post(post["id"], scheduled_at)
                except Exception as e:
                    logger.warning(f"No se pudo crear APScheduler job para post {post['id']}: {e}")
            elif notify_telegram and instagram_account_id:
                account_res = (
                    admin_supabase.table("instagram_accounts")
                    .select("telegram_chat_id")
                    .eq("id", instagram_account_id)
                    .execute()
                )
                if account_res.data and account_res.data[0].get("telegram_chat_id"):
                    from services.telegram_service import TelegramService

                    chat_id = account_res.data[0]["telegram_chat_id"]
                    background_tasks.add_task(
                        TelegramService().send_approval_message, post["id"], chat_id, post
                    )
            return post
        raise HTTPException(status_code=500, detail="No se pudo crear la publicación.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al crear la publicación: {str(e)}")


def _without_duplicated_stories(rows: list[dict]) -> list[dict]:
    """AD-10: una Story no aparece dos veces. Se omiten las filas que el sync dio de alta para
    pantallas de una secuencia y las secuencias subidas a mano, cuyo registro son las Stories
    sincronizadas."""
    sequences = [r for r in rows if is_sequence(r)]
    manual_ids = {
        seq["id"]
        for seq in sequences
        if seq.get("status") == "sequence_done"
        and (seq.get("content_structure") or {}).get("delivery") == "telegram"
    }
    # Una secuencia oculta no tapa las Stories sincronizadas de sus pantallas
    frame_ids = {
        f["instagram_post_id"]
        for seq in sequences
        if seq["id"] not in manual_ids
        for f in frames_of(seq)
        if f.get("instagram_post_id")
    }
    return [
        r
        for r in rows
        if r["id"] not in manual_ids
        and (
            is_sequence(r)
            or not r.get("instagram_post_id")
            or r["instagram_post_id"] not in frame_ids
        )
    ]


@router.get("", response_model=list[Post])
def get_posts(
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
):
    try:
        rows = fetch_all(
            lambda: (
                supabase.table("posts")
                .select("*")
                .eq("user_id", current_user.id)
                .order("publication_date", desc=True)
                .order("created_at", desc=True)
                .order("id", desc=True)
            )
        )
        return _without_duplicated_stories(rows)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al obtener las publicaciones: {str(e)}")


@router.put("/{post_id}", response_model=Post)
def update_post(
    post_id: int,
    content: str = Form(""),
    post_type: str = Form(...),
    status: str = Form(...),
    scheduled_at: Optional[datetime] = Form(None),
    media_file: Optional[UploadFile] = File(None),
    instagram_account_id: Optional[int] = Form(None),
    content_format: Optional[str] = Form(None),
    content_structure: Optional[str] = Form(None),
    collaborators: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
):
    _require_caption(content, post_type, content_format)
    structure_fields = _structure_fields(content_format, content_structure)
    collaborators_list = _parse_collaborators(collaborators)
    response = (
        supabase.table("posts")
        .select(
            "id, media_url, scheduled_at, status, post_type, content_format, collaborators, "
            "content_structure"
        )
        .eq("id", post_id)
        .eq("user_id", current_user.id)
        .execute()
    )
    if not response.data:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Publicación no encontrada"
        )
    stored = response.data[0]
    # AD-13: el formulario sobrescribiría las pantallas; también en borrador
    if is_sequence(stored):
        return sequence_conflict_response()
    # Lo publicado ya está en Instagram: se puede editar el texto, no cambiar el estado
    if stored.get("status") == "published" and status != "published":
        raise HTTPException(
            status_code=409,
            detail="Esta publicación ya está publicada y no puede volver a otro estado.",
        )

    # AD-14.3: Instagram no permite cambiar los colaboradores de algo ya publicado
    if (
        stored.get("status") == "published"
        and collaborators_list is not None
        and collaborators_list != (stored.get("collaborators") or [])
    ):
        raise HTTPException(
            status_code=400,
            detail="No se pueden cambiar los colaboradores de una publicación ya publicada.",
        )

    # AD-14.2: `content_format` manda al publicar, así que sigue al tipo cuando este cambia
    if content_format is None and stored.get("content_format"):
        new_format = _format_for_type(post_type)
        if new_format != _format_for_type(stored.get("post_type")):
            structure_fields["content_format"] = new_format

    # AD-2: en un entorno pasivo no se escribe un post en 'scheduled' (ni se edita uno ya programado)
    if status == "scheduled":
        try:
            require_scheduling_enabled()
        except SchedulingDisabledError as e:
            return _scheduling_disabled_response(e)
        # AD-14.9: antes de escribir o tocar Storage
        require_not_publishing(supabase, post_id)

    # AD-16: solo se rechaza si la fecha cambia a una pasada (editar el texto de un
    # post vencido, p. ej. aplazado por cupo, sigue permitido)
    if scheduled_at is not None:
        new_when = (
            scheduled_at if scheduled_at.tzinfo else scheduled_at.replace(tzinfo=timezone.utc)
        )
        current_raw = response.data[0].get("scheduled_at")
        current_when = None
        if current_raw:
            current_when = datetime.fromisoformat(str(current_raw).replace("Z", "+00:00"))
            current_when = (
                current_when if current_when.tzinfo else current_when.replace(tzinfo=timezone.utc)
            )
        # Al minuto: un formulario que devuelve la fecha sin segundos no cuenta como cambio
        same = current_when is not None and new_when.replace(
            second=0, microsecond=0
        ) == current_when.replace(second=0, microsecond=0)
        if not same and new_when <= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=422,
                detail="Esa fecha ya ha pasado: elige una fecha y hora futuras. La publicación conserva su fecha.",
            )

    if instagram_account_id is not None:
        account_check = (
            admin_supabase.table("instagram_accounts")
            .select("id")
            .eq("id", instagram_account_id)
            .eq("user_id", current_user.id)
            .execute()
        )
        if not account_check.data:
            raise HTTPException(
                status_code=403, detail="No tienes permiso para usar esta cuenta de Instagram."
            )

    existing_media_url = response.data[0].get("media_url")
    media_url = existing_media_url

    if media_file:
        try:
            file_content = read_upload_bounded_sync(
                media_file, max_upload_bytes(media_file.content_type)
            )
            try:
                file_content, file_extension, content_type = normalize_upload(
                    file_content, media_file.filename or "", media_file.content_type
                )
            except ValueError:
                raise HTTPException(
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="No se pudo leer la imagen.",
                )
            if existing_media_url:
                old_file_path = (
                    existing_media_url.split("/posts/")[-1]
                    if "/posts/" in existing_media_url
                    else existing_media_url.split("/")[-1]
                )
                admin_supabase.storage.from_("posts").remove([old_file_path])
            folder_map = {"draft": "drafts", "scheduled": "scheduled", "published": "published"}
            folder = folder_map.get(status, "drafts")
            unique_filename = f"{folder}/{uuid.uuid4()}.{file_extension}"
            admin_supabase.storage.from_("posts").upload(
                unique_filename, file_content, {"content-type": content_type}
            )
            media_url = admin_supabase.storage.from_("posts").get_public_url(unique_filename)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Error al procesar archivo multimedia: {str(e)}"
            )

    # AD-20: la lista de fotos sigue a las láminas; la de una publicada no se toca
    slides_changed = (
        "content_structure" in structure_fields
        and stored.get("status") != "published"
        and slide_images_changed(
            stored.get("content_structure"), structure_fields["content_structure"]
        )
    )

    try:
        update_data = {
            "content": content,
            "media_url": media_url,
            "post_type": post_type,
            "status": status,
            "scheduled_at": scheduled_at.isoformat() if scheduled_at else None,
            "instagram_account_id": instagram_account_id,
            **structure_fields,
        }
        if collaborators_list is not None:
            update_data["collaborators"] = collaborators_list
        if slides_changed:
            # Vacía en la misma escritura: si luego falla el cálculo, no queda la lista antigua
            update_data["carousel_children"] = None
        response = supabase.table("posts").update(update_data).eq("id", post_id).execute()
        if response.data:
            if status == "scheduled" and scheduled_at:
                from services.scheduler.post_scheduler import PostScheduler

                try:
                    PostScheduler().schedule_post(post_id, scheduled_at)
                except PublicationInProgress:
                    raise HTTPException(status_code=409, detail=_ALREADY_PUBLISHING)
                except Exception as e:
                    logger.warning(f"No se pudo crear APScheduler job para post {post_id}: {e}")
            updated = response.data[0]
            if slides_changed:
                updated["carousel_children"] = save_slides_children(supabase, updated)
            return updated
        raise HTTPException(status_code=500, detail="No se pudo actualizar la publicación.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al actualizar la publicación: {str(e)}")


@router.delete("/{post_id}", status_code=http_status.HTTP_204_NO_CONTENT)
def delete_post(
    post_id: int,
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
):
    response = (
        supabase.table("posts")
        .select("id, media_url, content_format, post_type, content_structure")
        .eq("id", post_id)
        .eq("user_id", current_user.id)
        .execute()
    )
    if not response.data:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Publicación no encontrada"
        )

    if is_sequence(response.data[0]) and is_publishing(supabase, post_id):
        return JSONResponse(
            status_code=409,
            content={
                "detail": "La secuencia se está publicando: espera a que termine para eliminarla.",
                "code": "PUBLISH_IN_PROGRESS",
            },
        )

    existing_media_url = response.data[0].get("media_url")
    try:
        if is_sequence(response.data[0]):
            remove_sequence_files(admin_supabase, response.data[0])
        elif existing_media_url:
            file_path = (
                existing_media_url.split("/posts/")[-1]
                if "/posts/" in existing_media_url
                else existing_media_url.split("/")[-1]
            )
            admin_supabase.storage.from_("posts").remove([file_path])
        supabase.table("posts").delete().eq("id", post_id).execute()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al eliminar la publicación: {str(e)}")


@router.post("/{post_id}/publish", response_model=PublishPostResponse)
def publish_post_route(
    post_id: int,
    request: PublishPostRequest = PublishPostRequest(),
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
):
    result = publish_post_now(post_id, current_user, supabase, request.post_type)
    if isinstance(result, JSONResponse):
        return result
    return PublishPostResponse(
        success=True,
        message="Post published successfully to Instagram",
        instagram_post_id=result.instagram_post_id,
        permalink=result.permalink,
        published_at=result.published_at,
    )


@router.post("/{post_id}/resolve-uncertain")
def resolve_uncertain_route(
    post_id: int,
    request: ResolveUncertainRequest,
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
):
    post = resolve_uncertain_post(supabase, post_id, current_user.id, request.published)
    return {"success": True, "status": post["status"]}


@router.get("/{post_id}/thumbnail")
async def get_post_thumbnail(
    post_id: int,
    background_tasks: BackgroundTasks,
    size: ThumbnailSize = DEFAULT_THUMBNAIL_SIZE,
    v: Optional[str] = None,  # versión de la imagen: invalida las cachés cuando cambia
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
):
    """Miniatura de la imagen del post (Storage o Drive), autenticada por cabecera Authorization.
    Si ya está guardada en Storage, redirige; si no, genera los 4 tamaños, devuelve el pedido
    y los guarda después de responder."""
    user_id = str(current_user.id)
    result = await asyncio.to_thread(
        lambda: (
            supabase.table("posts")
            .select("user_id, media_url, drive_file_id, media_thumbnail_url, thumbnail_url_base")
            .eq("id", post_id)
            .limit(1)
            .execute()
        )
    )
    if not result.data or str(result.data[0]["user_id"]) != user_id:
        raise HTTPException(status_code=404, detail=f"Post {post_id} not found")
    post = result.data[0]

    def stored(base: str) -> RedirectResponse:
        return RedirectResponse(
            f"{base}_{int(size)}.webp", status_code=302, headers=IMAGE_CACHE_HEADERS
        )

    if post.get("thumbnail_url_base"):
        return stored(post["thumbnail_url_base"])

    # Misma prioridad que al publicar: media_url antes que drive_file_id. Un vídeo de
    # Instagram (o uno sin media_url por copyright) usa su portada
    media_url = post.get("media_url")
    if post.get("media_thumbnail_url") and (not media_url or is_storage_video(media_url)):
        source, source_id = "storage", post["media_thumbnail_url"]
    elif media_url:
        source, source_id = "storage", post["media_url"]
    elif post.get("drive_file_id"):
        source, source_id = "drive", post["drive_file_id"]
    else:
        raise HTTPException(status_code=404, detail="El post no tiene imagen")

    try:
        base, sizes = await generate_once(
            post_id, lambda: render_all_sizes(source, source_id, user_id=user_id)
        )
    except Exception as e:
        logger.error(f"Thumbnail failed for post {post_id} ({source}): {e}")
        raise HTTPException(status_code=502, detail=f"Error obteniendo la miniatura: {str(e)}")
    if base:
        return stored(base)
    if sizes is None:
        raise HTTPException(status_code=404, detail="La media del post no tiene miniatura")
    # Subir a Storage tarda segundos: se hace después de enviar la imagen
    background_tasks.add_task(
        save_in_background,
        user_id,
        post_id,
        sizes,
        {
            "media_url": post.get("media_url"),
            "drive_file_id": post.get("drive_file_id"),
        },
    )
    return Response(
        content=sizes[int(size)], media_type=THUMBNAIL_MEDIA_TYPE, headers=IMAGE_CACHE_HEADERS
    )


def _sequence_metrics(supabase: Client, post: dict) -> list[dict | None]:
    """Métricas por pantalla, leídas de las filas sincronizadas del mismo usuario (AD-10);
    una pantalla sin sincronizar sale sin cifras."""
    frames = frames_of(post)
    ids = [f["instagram_post_id"] for f in frames if f.get("instagram_post_id")]
    synced: dict[str, int] = {}
    if ids:
        rows = (
            supabase.table("posts")
            .select("id, instagram_post_id")
            .eq("user_id", post["user_id"])
            .in_("instagram_post_id", ids)
            .execute()
            .data
            or []
        )
        synced = {r["instagram_post_id"]: r["id"] for r in rows}
    service = AnalyticsService(admin_supabase)
    out: list[dict | None] = []
    for frame in frames:
        row_id = synced.get(frame.get("instagram_post_id") or "")
        try:
            out.append(service.get_story_metrics(row_id) if row_id is not None else None)
        except Exception as e:  # noqa: BLE001 - sin métricas el detalle se sirve igual
            logger.warning(f"Sin métricas de la pantalla {frame.get('index')}: {e}")
            out.append(None)
    return out


@router.get("/{post_id}")
def get_post(
    post_id: int,
    current_user: User = Depends(get_current_user),
    supabase: Client = Depends(get_user_supabase_client),
):
    try:
        result = supabase.table("posts").select("*").eq("id", post_id).single().execute()

        if not result.data:
            raise HTTPException(status_code=404, detail=f"Post {post_id} not found")

        post = result.data
        if post["user_id"] != current_user.id:
            raise HTTPException(
                status_code=403, detail="You don't have permission to view this post"
            )

        if is_sequence(post):
            post["sequence_metrics"] = _sequence_metrics(supabase, post)
        elif (post.get("post_type") or "").upper() in STORY_POST_TYPES:
            # post_performance no tiene políticas RLS: se lee con service role tras validar el dueño
            post["story_metrics"] = AnalyticsService(admin_supabase).get_story_metrics(post_id)
        elif post.get("status") == "published" and post.get("content_format") != "story":
            post["post_metrics"] = AnalyticsService(admin_supabase).get_post_metrics(post_id)

        return post
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting post {post_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get post: {str(e)}")
