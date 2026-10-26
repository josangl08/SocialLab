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
    resolve_publish_type,
)
from utils.timezones import utc_now_naive

logger = logging.getLogger(__name__)


class PublishPostResult:
    def __init__(self, instagram_post_id: str, permalink, published_at):
        self.instagram_post_id = instagram_post_id
        self.permalink = permalink
        self.published_at = published_at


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

        if not post.get('media_url'):
            raise HTTPException(status_code=400, detail="Post must have a media_url to be published")

        if post['status'] == 'published':
            raise HTTPException(status_code=400, detail="Post is already published")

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

        publish_type = resolve_publish_type(
            {**post, 'content_format': None, 'post_type': post_type} if post_type else post
        )

        result = publisher.publish_post(
            media_url=post['media_url'],
            caption=post.get('content', ''),
            instagram_account_id=instagram_account_id,
            **publish_type,
            trial_graduation=post.get('trial_graduation')
        )

        published_at = utc_now_naive()
        supabase.table('posts').update({
            'status': 'published',
            'instagram_post_id': result['id'],
            'publication_date': published_at.isoformat(),
        }).eq('id', post_id).execute()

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
