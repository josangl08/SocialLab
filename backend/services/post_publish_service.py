"""
Publishing service for "Publish now" (AD-8).

The body of POST /api/posts/{id}/publish lives here so other flows (like the
Hermes Studio workshop destinations) can publish a post without going through
the HTTP route. Raises HTTPException exactly like the route did.
"""
import logging

from fastapi import HTTPException
from fastapi.responses import JSONResponse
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
PUBLISH_UNCERTAIN = 'publish_uncertain'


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
        supabase.table('posts').update(data).eq('id', post_id).execute()
        return True
    except Exception as e:
        logger.error(f"Post {post_id}: could not mark as {data}: {e}")
        return False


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

        post_result = supabase.table('posts')\
            .select('*, instagram_accounts(long_lived_access_token, instagram_business_account_id)')\
            .eq('id', post_id).single().execute()

        if not post_result.data:
            raise HTTPException(status_code=404, detail=f"Post {post_id} not found")

        post = post_result.data

        if post['user_id'] != current_user.id:
            raise HTTPException(status_code=403, detail="You don't have permission to publish this post")

        # Fotos de Drive (portada o láminas de carrusel) se suben a Storage antes de publicar,
        # como al programar; nunca se publica un subconjunto de las láminas
        from services.post_media import materialize_drive_media, needs_media_materialize
        if post['status'] != 'published' and needs_media_materialize(post):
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
                **supabase.table('posts').select('*').eq('id', post_id).single().execute().data,
            }

        if not post.get('media_url'):
            raise HTTPException(status_code=400, detail="Post must have a media_url to be published")

        if post['status'] == 'published':
            raise HTTPException(status_code=400, detail="Post is already published")

        if post['status'] == PUBLISH_UNCERTAIN:
            raise HTTPException(
                status_code=409,
                detail="No se sabe si este post llegó a publicarse: confirma en Instagram antes de reintentar",
            )

        instagram_account_id = post.get('instagram_account_id')
        if not instagram_account_id:
            raise HTTPException(status_code=400, detail="Post must be associated with an Instagram account")

        publisher = InstagramPublisher()
        # Cupo de Instagram (100 posts/24 h); si no se puede consultar se publica igual
        quota = publisher.get_publishing_quota(instagram_account_id)
        if quota and quota['quota_usage'] >= quota['quota_total']:
            return JSONResponse(status_code=429, content={
                "detail": "Se ha alcanzado el límite diario de publicaciones de Instagram (100 en 24 h). Inténtalo más tarde.",
                "code": "PUBLISH_QUOTA_EXCEEDED",
            })

        try:
            publish_type = resolve_publish_type(
                {**post, 'content_format': None, 'post_type': post_type} if post_type else post
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        try:
            result = publisher.publish_post(
                media_url=post['media_url'],
                caption=post.get('content', ''),
                instagram_account_id=instagram_account_id,
                **publish_type,
                trial_graduation=post.get('trial_graduation')
            )
        except InstagramPublishUncertain as e:
            logger.error(f"Post {post_id}: uncertain publish result: {e}")
            _mark_post(supabase, post_id, {'status': PUBLISH_UNCERTAIN})
            raise PublishedButNotSaved(None, f"Instagram API error: {str(e)}")

        published_at = utc_now_naive()
        try:
            supabase.table('posts').update({
                'status': 'published',
                'instagram_post_id': result['id'],
                'publication_date': published_at.isoformat(),
            }).eq('id', post_id).execute()
        except Exception as e:
            # Ya está en Instagram: quien reintente no debe volver a publicarlo
            logger.error(
                f"Post {post_id} published as {result['id']} but saving it failed: {e}", exc_info=True
            )
            # Best effort: con el id el sync lo enlaza; sin él, al menos deja de ser republicable
            if not _mark_post(supabase, post_id, {'status': 'published', 'instagram_post_id': result['id']}):
                _mark_post(supabase, post_id, {'status': 'published'})
            raise PublishedButNotSaved(result['id'], f"Failed to publish post: {str(e)}")

        return PublishPostResult(
            instagram_post_id=result['id'],
            permalink=result.get('permalink'),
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


def resolve_uncertain_post(post_id: int, published: bool, current_user: User, supabase: Client) -> dict:
    """El usuario confirma si un post `publish_uncertain` salió en Instagram: `published` (el sync
    lo enlaza por caption, sin instagram_post_id) o vuelta a `draft` para publicarlo de nuevo.
    Nunca llama a Instagram."""
    found = supabase.table('posts').select('id, user_id, status')\
        .eq('id', post_id).eq('user_id', current_user.id).limit(1).execute()
    if not found.data:
        raise HTTPException(status_code=404, detail=f"Post {post_id} not found")
    if found.data[0]['status'] != PUBLISH_UNCERTAIN:
        raise HTTPException(status_code=409, detail="El post no está pendiente de confirmar su publicación")

    data = (
        {'status': 'published', 'publication_date': utc_now_naive().isoformat()}
        if published else {'status': 'draft'}
    )
    # Condicionado al estado: dos confirmaciones a la vez no se pisan
    updated = supabase.table('posts').update(data)\
        .eq('id', post_id).eq('status', PUBLISH_UNCERTAIN).execute()
    if not updated.data:
        raise HTTPException(status_code=409, detail="El post no está pendiente de confirmar su publicación")
    return updated.data[0]
