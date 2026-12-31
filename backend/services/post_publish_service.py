"""
Publishing service for "Publish now" (AD-8).

The body of POST /api/posts/{id}/publish lives here so other flows (like the
Hermes Studio workshop destinations) can publish a post without going through
the HTTP route. Raises HTTPException exactly like the route did.
"""

import logging
from datetime import datetime, timezone

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from postgrest.exceptions import APIError
from supabase import Client

from models.schemas import User
from services.publisher.instagram_publisher import (
    InstagramPublisher,
    InstagramPublishError,
    InstagramPublishUncertain,
    resolve_publish_type,
)
from utils.timezones import utc_now_naive

logger = logging.getLogger(__name__)

# Estado de un post cuyo media_publish quedó sin respuesta: el usuario confirma si salió
PUBLISH_UNCERTAIN = "publish_uncertain"


class PublishPostResult:
    def __init__(self, instagram_post_id: str, permalink, published_at):
        self.instagram_post_id = instagram_post_id
        self.permalink = permalink
        self.published_at = published_at


class PublishedButNotSaved(HTTPException):
    """500 after Instagram accepted the post (or may have: `instagram_post_id` None) but its
    row was not updated."""

    def __init__(self, instagram_post_id: str | None, detail: str):
        super().__init__(status_code=500, detail=detail)
        self.instagram_post_id = instagram_post_id


def _mark_post(supabase: Client, post_id: int, data: dict) -> bool:
    """Best effort tras publicar (o posiblemente publicar): False si la escritura falla."""
    try:
        supabase.table("posts").update(data).eq("id", post_id).execute()
        return True
    except Exception as e:
        logger.error(f"Post {post_id}: could not mark as {data}: {e}")
        return False


_ALREADY_PUBLISHING = "Este post ya se está publicando"
SEQUENCE_DETAIL = (
    "Una secuencia de Stories se programa y se publica desde la pestaña Stories del Planner."
)


def sequence_conflict_response() -> JSONResponse:
    """409 `STORY_SEQUENCE`: mismo cuerpo que el resto de errores con código (`detail` + `code`)."""
    return JSONResponse(
        status_code=409, content={"detail": SEQUENCE_DETAIL, "code": "STORY_SEQUENCE"}
    )


def is_publishing(supabase: Client, post_id: int) -> bool:
    """True si el post tiene una publicación en curso (fila `running`)."""
    rows = (
        supabase.table("scheduled_jobs").select("status").eq("post_id", post_id).execute().data
        or []
    )
    return any(row.get("status") == "running" for row in rows)


def require_not_publishing(supabase: Client, post_id: int) -> None:
    """409 si el post se está publicando (AD-14.9)."""
    if is_publishing(supabase, post_id):
        raise HTTPException(status_code=409, detail=_ALREADY_PUBLISHING)


def _publication_job(supabase: Client, post_id: int) -> dict | None:
    """Fila de `scheduled_jobs` del post; 409 si ya hay una publicación en curso."""
    rows = (
        supabase.table("scheduled_jobs")
        .select("status, scheduled_time")
        .eq("post_id", post_id)
        .execute()
        .data
        or []
    )
    if any(row["status"] == "running" for row in rows):
        raise HTTPException(status_code=409, detail=_ALREADY_PUBLISHING)
    return rows[0] if rows else None


def _reserve_publication(supabase: Client, post_id: int, previous: dict | None) -> None:
    """Marca el post como publicándose para que ni el barrido ni otra petición lo envíen
    (AD-14.1) y quita su job de APScheduler."""
    if previous:
        # Condicionado: de dos peticiones a la vez solo una cambia la fila
        claimed = (
            supabase.table("scheduled_jobs")
            .update({"status": "running"})
            .eq("post_id", post_id)
            .neq("status", "running")
            .execute()
            .data
        )
        if not claimed:
            raise HTTPException(status_code=409, detail=_ALREADY_PUBLISHING)
    else:
        try:
            supabase.table("scheduled_jobs").insert(
                {
                    "job_id": f"post_{post_id}",
                    "job_type": "publish_post",
                    "post_id": post_id,
                    "scheduled_time": datetime.now(timezone.utc).isoformat(),
                    "status": "running",
                }
            ).execute()
        except Exception as e:
            if getattr(e, "code", None) == "23505":  # job_id único: otra petición llegó antes
                raise HTTPException(status_code=409, detail=_ALREADY_PUBLISHING)
            raise

    scheduler = _live_scheduler()
    if scheduler and scheduler.get_job(f"post_{post_id}"):
        try:
            scheduler.remove_job(f"post_{post_id}")
        except Exception as e:
            logger.warning(f"Post {post_id}: could not remove its scheduled job: {e}")


def _live_scheduler():
    """APScheduler ya arrancado, o None (modo pasivo o sin inicializar). No lo construye."""
    from services.scheduler.post_scheduler import PostScheduler  # import circular

    return getattr(PostScheduler._instance, "scheduler", None)


def _close_reservation(supabase: Client, post_id: int, status: str) -> None:
    """Best effort: el resultado de la publicación no depende de esta escritura."""
    try:
        supabase.table("scheduled_jobs").update(
            {
                "status": status,
                "completed_at": datetime.now(timezone.utc).isoformat(),
            }
        ).eq("post_id", post_id).eq("status", "running").execute()
    except Exception as e:
        logger.error(f"Post {post_id}: could not close its publication job as {status}: {e}")


def _restore_reservation(supabase: Client, post_id: int, previous: dict | None) -> None:
    """No se publicó: la fila vuelve a su estado anterior y se repone el job si es futuro."""
    if not previous:
        _close_reservation(supabase, post_id, "failed")
        return
    try:
        supabase.table("scheduled_jobs").update({"status": previous["status"]}).eq(
            "post_id", post_id
        ).eq("status", "running").execute()
        scheduler = _live_scheduler()
        if not scheduler or previous["status"] not in ("pending", "retrying", "deferred_quota"):
            return
        run_at = datetime.fromisoformat(previous["scheduled_time"].replace("Z", "+00:00"))
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=timezone.utc)
        if run_at > datetime.now(timezone.utc):
            from apscheduler.triggers.date import DateTrigger
            from services.scheduler.post_scheduler import publish_post_job

            scheduler.add_job(
                func=publish_post_job,
                trigger=DateTrigger(run_date=run_at),
                args=[post_id],
                id=f"post_{post_id}",
                name=f"Publish post {post_id}",
                replace_existing=True,
            )
    except Exception as e:
        logger.error(f"Post {post_id}: could not restore its publication job: {e}")


def publish_post_now(
    post_id: int,
    current_user: User,
    supabase: Client,
    post_type: str | None = None,
) -> PublishPostResult | JSONResponse:
    """Publishes `post_id` to Instagram immediately. Returns a PublishPostResult,
    or a 429 JSONResponse when the account's daily publishing quota is used up."""
    try:
        logger.info(f"User {current_user.id} attempting to publish post {post_id}")

        try:
            post_result = (
                supabase.table("posts")
                .select(
                    "*, instagram_accounts(long_lived_access_token, instagram_business_account_id, expires_at)"
                )
                .eq("id", post_id)
                .single()
                .execute()
            )
        except APIError as e:
            # PostgREST .single() sin filas (post inexistente o de otro usuario por RLS)
            if e.code == "PGRST116":
                raise HTTPException(status_code=404, detail=f"Post {post_id} not found")
            raise

        if not post_result.data:
            raise HTTPException(status_code=404, detail=f"Post {post_id} not found")

        post = post_result.data

        if post["user_id"] != current_user.id:
            raise HTTPException(
                status_code=403, detail="You don't have permission to publish this post"
            )

        # Una secuencia de Stories sale entera por su job: publicarla aquí enviaría una sola pantalla
        from services.story_sequence_service import is_sequence

        if is_sequence(post):
            return sequence_conflict_response()

        ig_account = post.get("instagram_accounts")
        expires_at_str = ig_account.get("expires_at") if isinstance(ig_account, dict) else None
        if expires_at_str:
            expires_at = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00"))
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= datetime.now(timezone.utc):
                raise HTTPException(
                    status_code=401,
                    detail="El token de Instagram ha expirado. Vuelve a conectar esta cuenta.",
                )

        # Fotos de Drive (portada o láminas de carrusel) se suben a Storage antes de publicar,
        # como al programar; nunca se publica un subconjunto de las láminas
        from services.post_media import materialize_drive_media, needs_media_materialize

        if post["status"] != "published" and needs_media_materialize(post):
            try:
                materialize_drive_media(post)
            except Exception as e:
                logger.error(f"Post {post_id}: could not upload Drive media before publishing: {e}")
                raise HTTPException(
                    status_code=400,
                    detail=f"No se pudieron subir las fotos de Drive del post antes de publicarlo: {e}",
                )
            post = {
                **post,
                **supabase.table("posts").select("*").eq("id", post_id).single().execute().data,
            }

        if not post.get("media_url"):
            raise HTTPException(
                status_code=400, detail="Post must have a media_url to be published"
            )

        if post["status"] == "published":
            raise HTTPException(status_code=400, detail="Post is already published")

        if post["status"] == PUBLISH_UNCERTAIN:
            raise HTTPException(
                status_code=409,
                detail="No se sabe si este post llegó a publicarse: confirma en Instagram antes de reintentar",
            )

        instagram_account_id = post.get("instagram_account_id")
        if not instagram_account_id:
            raise HTTPException(
                status_code=400, detail="Post must be associated with an Instagram account"
            )

        previous_job = _publication_job(supabase, post_id)

        publisher = InstagramPublisher()
        # Cupo de Instagram (100 posts/24 h); si no se puede consultar se publica igual
        quota = publisher.get_publishing_quota(instagram_account_id)
        if quota and quota["quota_usage"] >= quota["quota_total"]:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Se ha alcanzado el límite diario de publicaciones de Instagram (100 en 24 h). Inténtalo más tarde.",
                    "code": "PUBLISH_QUOTA_EXCEEDED",
                },
            )

        try:
            publish_type = resolve_publish_type(
                {**post, "content_format": None, "post_type": post_type} if post_type else post
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        _reserve_publication(supabase, post_id, previous_job)

        try:
            result = publisher.publish_post(
                media_url=post["media_url"],
                caption=post.get("content", ""),
                instagram_account_id=instagram_account_id,
                **publish_type,
                trial_graduation=post.get("trial_graduation"),
                collaborators=post.get("collaborators"),
            )
        except InstagramPublishUncertain as e:
            logger.error(f"Post {post_id}: uncertain publish result: {e}")
            _mark_post(supabase, post_id, {"status": PUBLISH_UNCERTAIN})
            _close_reservation(supabase, post_id, "failed")
            raise PublishedButNotSaved(None, f"Instagram API error: {str(e)}")

        except Exception:
            _restore_reservation(supabase, post_id, previous_job)
            raise

        published_at = utc_now_naive()
        try:
            supabase.table("posts").update(
                {
                    "status": "published",
                    "instagram_post_id": result["id"],
                    "publication_date": published_at.isoformat(),
                }
            ).eq("id", post_id).execute()
        except Exception as e:
            # Ya está en Instagram: quien reintente no debe volver a publicarlo
            logger.error(
                f"Post {post_id} published as {result['id']} but saving it failed: {e}",
                exc_info=True,
            )
            # Best effort: con el id el sync lo enlaza; sin él, al menos deja de ser republicable
            if not _mark_post(
                supabase, post_id, {"status": "published", "instagram_post_id": result["id"]}
            ):
                _mark_post(supabase, post_id, {"status": "published"})
            _close_reservation(supabase, post_id, "completed")
            raise PublishedButNotSaved(result["id"], f"Failed to publish post: {str(e)}")

        _close_reservation(supabase, post_id, "completed")
        from services.carousel_children import save_slides_children

        save_slides_children(supabase, post)
        try:
            from services.post_media import archive_post_drive_media

            archive_post_drive_media(supabase, post)
        except Exception as de:
            logger.warning(f"Drive archive skipped for post {post_id}: {de}")

        return PublishPostResult(
            instagram_post_id=result["id"],
            permalink=result.get("permalink"),
            published_at=published_at,
        )

    except InstagramPublishError as e:
        logger.error(f"Instagram API error publishing post {post_id}: {e}")
        raise HTTPException(status_code=502, detail=f"Instagram API error: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error publishing post {post_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to publish post: {str(e)}")


def resolve_uncertain_post(supabase: Client, post_id: int, user_id: str, published: bool) -> dict:
    """El usuario confirma si un post `publish_uncertain` salió en Instagram: `published` (el sync
    lo enlaza por caption, sin instagram_post_id) o vuelta a `draft` para publicarlo de nuevo.
    En una secuencia de Stories la confirmación vale para la pantalla que quedó a medias
    (AD-8). Nunca llama a Instagram."""
    from services import story_sequence_service as sequences

    found = (
        supabase.table("posts")
        .select("id, user_id, status, content_format, post_type, content_structure")
        .eq("id", post_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if not found.data:
        raise HTTPException(status_code=404, detail=f"Post {post_id} not found")
    post = found.data[0]
    if post["status"] != PUBLISH_UNCERTAIN:
        raise HTTPException(
            status_code=409, detail="El post no está pendiente de confirmar su publicación"
        )

    if sequences.is_sequence(post):
        structure, status = sequences.resolve_uncertain_frames(
            post.get("content_structure") or {}, published
        )
        data: dict = {"status": status, "content_structure": structure}
        if status == sequences.SEQUENCE_DONE:
            data["publication_date"] = utc_now_naive().isoformat()
    else:
        data = (
            {"status": "published", "publication_date": utc_now_naive().isoformat()}
            if published
            else {"status": "draft"}
        )
    # Condicionado al estado: dos confirmaciones a la vez no se pisan
    updated = (
        supabase.table("posts")
        .update(data)
        .eq("id", post_id)
        .eq("status", PUBLISH_UNCERTAIN)
        .execute()
    )
    if not updated.data:
        raise HTTPException(
            status_code=409, detail="El post no está pendiente de confirmar su publicación"
        )
    return updated.data[0]
