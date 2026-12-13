"""
Instagram Publisher Service

Handles publishing content to Instagram using the Graph API.
Supports Feed posts, Reels, and Stories with a 2-step process:
1. Create media container
2. Publish media container

Author: SocialLab
Date: 2025-01-16
"""

import json
import time
import logging
from typing import Dict, Optional, List, Any
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests
from requests.exceptions import RequestException

from database.supabase_client import get_supabase_admin_client
from utils.encryption import decrypt_token
from utils.graph_api import (
    InstagramTokenInvalid as GraphTokenInvalid,
    graph_base_url,
    graph_error_code,
)

logger = logging.getLogger(__name__)

REEL_TYPES = {'REEL', 'REELS', 'VIDEO'}
STORY_POST_TYPES = {'STORY', 'STORIES'}
_STORY_VIDEO_EXTENSIONS = ('.mp4', '.mov')


def resolve_publish_type(post: Dict) -> Dict[str, Any]:
    """
    Traduce el tipo guardado en `posts` a los argumentos de publish_post.

    `post_type` llega en varias convenciones: el Studio guarda 'reel'/'story'/'post',
    Hermes 'REELS'/'STORIES'/'FEED' y el sync de Instagram 'VIDEO'/'IMAGE'. `content_format`
    manda si existe. `posts` no tiene columna de vídeo: el vídeo de un Reel es su media_url.
    """
    kind = (post.get('content_format') or post.get('post_type') or 'FEED').upper()
    if kind in REEL_TYPES:
        return {'post_type': 'REELS', 'video_url': post.get('video_url') or post.get('media_url')}
    if kind in STORY_POST_TYPES:
        return {'post_type': 'STORY', 'video_url': None}
    if kind == 'CAROUSEL':
        content_structure = post.get('content_structure') or {}
        slides = content_structure.get('slides') or []
        sorted_slides = sorted(slides, key=lambda s: s.get('index', 0)) if isinstance(slides, list) else []
        for s in sorted_slides:
            if isinstance(s, dict) and s.get('drive_file_id') and not s.get('media_url'):
                raise ValueError(f"Lámina {s.get('index')} con archivo de Drive sin subir a Storage")
        image_urls = [s.get('media_url') for s in sorted_slides if isinstance(s, dict) and s.get('media_url')]
        if len(image_urls) >= 2:
            return {
                'post_type': 'FEED',
                'video_url': None,
                'is_carousel': True,
                'carousel_children': image_urls,
            }
        raise ValueError(f"Carrusel con {len(image_urls)} foto(s): necesita entre 2 y 5")
    return {'post_type': 'FEED', 'video_url': None}


# Textos en español de errores conocidos de la Graph API. Clave (code, subcode);
# (code, None) es el fallback por código y (None, subcode) el de solo subcódigo.
INSTAGRAM_ERROR_MESSAGES: Dict[tuple, str] = {
    (190, None): "El token de acceso de Instagram ha caducado o no es válido: reconecta la cuenta",
    (9, 2207042): "Se ha alcanzado el límite diario de publicaciones por API de la cuenta",
    (4, 2207051): "Instagram ha restringido la acción de la cuenta por comportamiento sospechoso",
    (36003, None): "La relación de aspecto del medio está fuera del rango permitido por Instagram",
    (None, 2207009): "La relación de aspecto del medio está fuera del rango permitido por Instagram",
    (36001, 2207005): "El formato de imagen no es compatible con Instagram: conviértela a JPEG",
}


def _translate_instagram_error(code: Any, subcode: Any) -> Optional[str]:
    """Texto en español para un error conocido, o None si no está en el mapa."""
    for key in ((code, subcode), (code, None), (None, subcode)):
        if key in INSTAGRAM_ERROR_MESSAGES:
            return INSTAGRAM_ERROR_MESSAGES[key]
    return None


class InstagramPublishError(Exception):
    """Custom exception for Instagram publishing errors."""
    pass


class InstagramPublishUncertain(InstagramPublishError):
    """media_publish se envió y no hubo respuesta (timeout o corte): Instagram pudo publicar."""
    pass


class InstagramTokenInvalid(InstagramPublishError, GraphTokenInvalid):
    """Instagram rechazó el token (OAuth 190): sin reintentos ni sonda."""
    pass


class PublishQuotaExceeded(Exception):
    """La cuenta ha agotado el cupo de publicaciones de Instagram de las últimas 24 h."""
    pass


def fetch_publishing_quota(
    ig_user_id: str,
    access_token: str,
    base_url: str
) -> Optional[Dict[str, int]]:
    """
    Cupo de publicación de las últimas 24 h (límite de Instagram: 100 posts por API).

    Returns:
        {'quota_usage': int, 'quota_total': int}, o None si no se puede consultar
        (quien llama publica igualmente: fail-open)
    """
    try:
        response = requests.get(
            f"{base_url}/{ig_user_id}/content_publishing_limit",
            params={'fields': 'config,quota_usage', 'access_token': access_token},
            timeout=10
        )
        response.raise_for_status()
        data = response.json()['data'][0]
        return {
            'quota_usage': int(data.get('quota_usage', 0)),
            'quota_total': int(data['config']['quota_total'])
        }
    except Exception as e:
        logger.warning(f"No se pudo consultar el cupo de publicación de {ig_user_id}: {e}")
        return None


class InstagramPublisher:
    """
    Publishes content to Instagram using Graph API.

    Supports:
    - Feed posts (single image)
    - Reels (video content)
    - Stories (ephemeral content)
    - Carousel albums (2-10 images)
    - URL accessibility verification
    - Retry logic with exponential backoff
    """

    def __init__(self):
        self.supabase = get_supabase_admin_client()
        self.container_check_interval = 5  # seconds
        self.max_container_checks = 12  # 60 seconds total

    def verify_media_url_accessibility(
        self,
        url: str,
        timeout: int = 10
    ) -> bool:
        """
        Verifica que una URL de media sea públicamente accesible.

        Args:
            url: URL de la imagen o video a verificar
            timeout: Timeout en segundos para la petición (default: 10s)

        Returns:
            bool: True si la URL es accesible, False en caso contrario

        Raises:
            InstagramPublishError: Si la URL no es accesible o no es válida
        """
        try:
            # Hacer HEAD request para verificar accesibilidad sin descargar
            response = requests.head(url, timeout=timeout, allow_redirects=True)

            # Verificar status code 200
            if response.status_code != 200:
                raise InstagramPublishError(
                    f"URL no accesible. Status code: {response.status_code}"
                )

            # Verificar content-type (debe ser imagen o video)
            content_type = response.headers.get('Content-Type', '').lower()
            valid_types = ['image/', 'video/']

            if not any(content_type.startswith(t) for t in valid_types):
                raise InstagramPublishError(
                    f"Content-Type inválido: {content_type}. "
                    f"Debe ser imagen o video."
                )

            logger.info(
                f"URL verificada exitosamente: {url} "
                f"(Content-Type: {content_type})"
            )
            return True

        except requests.Timeout:
            raise InstagramPublishError(
                f"Timeout al verificar URL: {url}. "
                f"La URL tardó más de {timeout}s en responder."
            )
        except RequestException as e:
            raise InstagramPublishError(
                f"Error al verificar URL: {url}. Error: {str(e)}"
            )

    def publish_post(
        self,
        media_url: str,
        caption: str,
        instagram_account_id: int,
        post_type: str = 'FEED',
        video_url: Optional[str] = None,
        cover_url: Optional[str] = None,
        is_carousel: bool = False,
        carousel_children: Optional[List[str]] = None,
        trial_graduation: Optional[str] = None,
        collaborators: Optional[List[str]] = None
    ) -> Dict:
        """
        Publishes a post to Instagram.

        Args:
            media_url: Public URL of the image (for images)
            caption: Caption text for the post
            instagram_account_id: Internal DB ID of Instagram account
            post_type: FEED, REELS, or STORY
            video_url: Public URL of video (for Reels)
            cover_url: Cover image URL (for Reels)
            is_carousel: If True, publish as carousel album
            carousel_children: List of image URLs for carousel (2-10 images)
            collaborators: Usernames invitados (máx. 3); no se envían en Stories

        Returns:
            {
                'id': Instagram media ID,
                'permalink': URL of the post on Instagram
            }

        Raises:
            InstagramPublishError: If publication fails
        """
        try:
            # Get Instagram account credentials
            account = self._get_instagram_account(instagram_account_id)

            if not account:
                raise InstagramPublishError(
                    f"Instagram account {instagram_account_id} not found"
                )

            access_token = account['access_token']
            ig_user_id = account['instagram_user_id']
            base_url = account['base_url']

            # Verify media URLs are publicly accessible
            if is_carousel:
                # Verify all carousel images
                if not carousel_children or len(carousel_children) < 2:
                    raise InstagramPublishError(
                        "Carousel requires at least 2 images"
                    )
                if len(carousel_children) > 10:
                    raise InstagramPublishError(
                        "Carousel supports maximum 10 images"
                    )
                for image_url in carousel_children:
                    self.verify_media_url_accessibility(image_url)
            elif post_type == 'REELS':
                # Verify video URL
                self.verify_media_url_accessibility(video_url)
                # Verify cover URL if provided
                if cover_url:
                    self.verify_media_url_accessibility(cover_url)
            else:
                # Verify media URL for FEED and STORY
                self.verify_media_url_accessibility(media_url)

            # Route to appropriate publishing method
            if is_carousel:
                return self._publish_carousel(
                    base_url,
                    ig_user_id,
                    access_token,
                    carousel_children,
                    caption,
                    collaborators=collaborators
                )
            elif post_type == 'REELS':
                if not video_url:
                    raise InstagramPublishError(
                        "video_url required for REELS"
                    )
                return self._publish_reel(
                    base_url,
                    ig_user_id,
                    access_token,
                    video_url,
                    caption,
                    cover_url,
                    trial_graduation=trial_graduation,
                    collaborators=collaborators
                )
            elif post_type == 'STORY':
                return self._publish_story(
                    base_url,
                    ig_user_id,
                    access_token,
                    media_url
                )
            else:  # FEED
                return self._publish_feed_post(
                    base_url,
                    ig_user_id,
                    access_token,
                    media_url,
                    caption,
                    collaborators=collaborators
                )

        except InstagramPublishError:
            raise
        except Exception as e:
            logger.error(f"Unexpected error publishing post: {e}")
            raise InstagramPublishError(
                f"Failed to publish post: {str(e)}"
            )

    def _publish_feed_post(
        self,
        base_url: str,
        ig_user_id: str,
        access_token: str,
        image_url: str,
        caption: str,
        collaborators: Optional[List[str]] = None
    ) -> Dict:
        """
        Publishes a feed post (2-step process).

        Step 1: Create media container
        Step 2: Publish media container

        Args:
            ig_user_id: Instagram Business Account ID
            access_token: Instagram API access token
            image_url: Public URL of the image
            caption: Caption text

        Returns:
            Dict with 'id' and 'permalink'
        """
        logger.info(f"Publishing feed post to IG user {ig_user_id}")

        # Step 1: Create media container
        container_id = self._create_media_container(
            base_url,
            ig_user_id,
            access_token,
            image_url,
            caption,
            media_type='IMAGE',
            collaborators=collaborators
        )

        # Step 2: Wait for container to be ready
        self._wait_for_container(base_url, container_id, access_token)

        # Step 3: Publish container
        media_id = self._publish_container(
            base_url,
            ig_user_id,
            access_token,
            container_id,
            caption=caption
        )

        # Step 4: Get media details
        media_info = self._get_media_info(base_url, media_id, access_token)

        logger.info(
            f"Successfully published feed post: {media_info.get('permalink')}"
        )

        return {
            'id': media_id,
            'permalink': media_info.get('permalink', ''),
            'media_type': 'IMAGE'
        }

    def _publish_reel(
        self,
        base_url: str,
        ig_user_id: str,
        access_token: str,
        video_url: str,
        caption: str,
        cover_url: Optional[str] = None,
        trial_graduation: Optional[str] = None,
        collaborators: Optional[List[str]] = None
    ) -> Dict:
        """
        Publishes a Reel (video content).

        Args:
            ig_user_id: Instagram Business Account ID
            access_token: Instagram API access token
            video_url: Public URL of the video
            caption: Caption text
            cover_url: Optional cover image URL
            trial_graduation: Optional trial graduation strategy (MANUAL or SS_PERFORMANCE)

        Returns:
            Dict with 'id' and 'permalink'
        """
        logger.info(f"Publishing reel to IG user {ig_user_id}")

        # Create reel container
        container_id = self._create_media_container(
            base_url,
            ig_user_id,
            access_token,
            video_url,
            caption,
            media_type='REELS',
            cover_url=cover_url,
            trial_graduation=trial_graduation,
            collaborators=collaborators
        )

        # Reels take longer to process
        self._wait_for_container(
            base_url,
            container_id,
            access_token,
            max_checks=24  # 2 minutes for video processing
        )

        # Publish container
        media_id = self._publish_container(
            base_url,
            ig_user_id,
            access_token,
            container_id,
            caption=caption
        )

        # Get media details
        media_info = self._get_media_info(base_url, media_id, access_token)

        logger.info(
            f"Successfully published reel: {media_info.get('permalink')}"
        )

        return {
            'id': media_id,
            'permalink': media_info.get('permalink', ''),
            'media_type': 'REELS'
        }

    def _publish_story(
        self,
        base_url: str,
        ig_user_id: str,
        access_token: str,
        media_url: str
    ) -> Dict:
        """
        Publishes a Story (foto o vídeo según la extensión del archivo, sin caption).

        Args:
            ig_user_id: Instagram Business Account ID
            access_token: Instagram API access token
            media_url: Public URL of the image/video

        Returns:
            Dict with 'id'
        """
        logger.info(f"Publishing story to IG user {ig_user_id}")

        # Stories use a simplified process
        url = f"{base_url}/{ig_user_id}/media"

        # La extensión se mira en la ruta: la query de la URL no cuenta (AD-11)
        is_video = urlparse(media_url).path.lower().endswith(_STORY_VIDEO_EXTENSIONS)

        payload = {
            'video_url' if is_video else 'image_url': media_url,
            'media_type': 'STORIES',
            'access_token': access_token
        }

        response = requests.post(url, data=payload, timeout=30)
        response.raise_for_status()

        container_id = response.json()['id']

        # Publicar antes de que Instagram procese el contenedor falla de forma intermitente
        # El vídeo tarda en procesarse como un Reel; la foto usa el margen por defecto
        wait_options = {'max_checks': 24} if is_video else {}
        self._wait_for_container(base_url, container_id, access_token, **wait_options)

        # 'stories': si hay que recuperar el id, /media no devuelve Stories (AD-13.3)
        media_id = self._publish_container(
            base_url,
            ig_user_id,
            access_token,
            container_id,
            None,
            'stories'
        )

        logger.info(f"Successfully published story: {media_id}")

        return {
            'id': media_id,
            'media_type': 'STORIES'
        }

    def _publish_carousel(
        self,
        base_url: str,
        ig_user_id: str,
        access_token: str,
        image_urls: List[str],
        caption: str,
        collaborators: Optional[List[str]] = None
    ) -> Dict:
        """
        Publishes a carousel album (multiple images).

        Args:
            ig_user_id: Instagram Business Account ID
            access_token: Instagram API access token
            image_urls: List of public URLs for carousel images (2-10)
            caption: Caption text for the carousel

        Returns:
            Dict with 'id' and 'permalink'
        """
        logger.info(
            f"Publishing carousel to IG user {ig_user_id} "
            f"with {len(image_urls)} images"
        )

        # Step 1: Create containers for each image
        children_ids = []

        for idx, image_url in enumerate(image_urls):
            container_url = f"{base_url}/{ig_user_id}/media"

            params = {
                'image_url': image_url,
                'is_carousel_item': True,
                'access_token': access_token
            }

            logger.info(f"Creating carousel item {idx + 1}/{len(image_urls)}")
            response = requests.post(container_url, data=params, timeout=30)
            response.raise_for_status()
            child_id = response.json()['id']
            children_ids.append(child_id)
            # Un hijo en ERROR falla el carrusel entero antes de crear el padre
            self._wait_for_container(base_url, child_id, access_token)

        logger.info(f"Created {len(children_ids)} carousel items")

        # Step 2: Create carousel container
        carousel_url = f"{base_url}/{ig_user_id}/media"

        carousel_params = {
            'media_type': 'CAROUSEL',
            'caption': caption,
            'children': ','.join(children_ids),
            'access_token': access_token
        }
        if collaborators:
            carousel_params['collaborators'] = json.dumps(collaborators)

        logger.info("Creating carousel container")
        try:
            response = requests.post(carousel_url, data=carousel_params, timeout=30)
            response.raise_for_status()
        except RequestException as e:
            self._raise_if_token_invalid(e.response, "Failed to create media container")
            if not collaborators:
                raise
            error_msg = self._add_collaborators_hint(e.response, self._parse_error_response(e.response))
            raise InstagramPublishError(f"Failed to create media container: {error_msg}")
        carousel_id = response.json()['id']

        # Step 3: Publish carousel once the parent container is processed
        self._wait_for_container(base_url, carousel_id, access_token)

        media_id = self._publish_container(
            base_url,
            ig_user_id,
            access_token,
            carousel_id,
            caption=caption
        )

        logger.info(f"Successfully published carousel: {media_id}")

        # Get permalink
        media_info = self._get_media_info(base_url, media_id, access_token)
        permalink = media_info.get('permalink', '')

        return {
            'id': media_id,
            'permalink': permalink
        }

    def _create_media_container(
        self,
        base_url: str,
        ig_user_id: str,
        access_token: str,
        media_url: str,
        caption: str,
        media_type: str = 'IMAGE',
        cover_url: Optional[str] = None,
        trial_graduation: Optional[str] = None,
        collaborators: Optional[List[str]] = None
    ) -> str:
        """
        Creates a media container (Step 1 of publishing).

        Args:
            ig_user_id: Instagram Business Account ID
            access_token: Instagram API access token
            media_url: Public URL of media
            caption: Caption text
            media_type: IMAGE, REELS, or STORIES
            cover_url: Optional cover image for videos
            trial_graduation: Optional trial graduation strategy (MANUAL or SS_PERFORMANCE)

        Returns:
            Container ID

        Raises:
            InstagramPublishError: If container creation fails
        """
        url = f"{base_url}/{ig_user_id}/media"

        payload = {
            'access_token': access_token,
            'caption': caption
        }

        # Set appropriate URL field based on media type
        if media_type == 'REELS':
            payload['media_type'] = 'REELS'
            payload['video_url'] = media_url
            if cover_url:
                payload['cover_url'] = cover_url
            if trial_graduation:
                payload['trial_params'] = json.dumps({'graduation_strategy': trial_graduation})
        elif media_type == 'STORIES':
            payload['media_type'] = 'STORIES'
            payload['image_url'] = media_url
        else:  # IMAGE
            payload['image_url'] = media_url

        # Las Stories no admiten colaboradores
        if collaborators and media_type != 'STORIES':
            payload['collaborators'] = json.dumps(collaborators)

        try:
            response = requests.post(url, data=payload, timeout=30)
            response.raise_for_status()

            container_id = response.json()['id']
            logger.info(f"Created media container: {container_id}")

            return container_id

        except RequestException as e:
            self._raise_if_token_invalid(e.response, "Failed to create media container")
            error_msg = self._parse_error_response(e.response)
            if 'collaborators' in payload:
                error_msg = self._add_collaborators_hint(e.response, error_msg)
            logger.error(f"Failed to create container: {error_msg}")
            raise InstagramPublishError(
                f"Failed to create media container: {error_msg}"
            )

    def _wait_for_container(
        self,
        base_url: str,
        container_id: str,
        access_token: str,
        max_checks: int = 12
    ) -> None:
        """
        Waits for container to be ready for publishing.

        Instagram needs time to process the media before it can be published.

        Args:
            container_id: The container ID to check
            access_token: Instagram API access token
            max_checks: Maximum number of status checks

        Raises:
            InstagramPublishError: If container fails or times out
        """
        url = f"{base_url}/{container_id}"
        params = {
            'fields': 'status_code,status',
            'access_token': access_token
        }

        for attempt in range(max_checks):
            try:
                response = requests.get(url, params=params, timeout=10)
                response.raise_for_status()

                data = response.json()
                status = data.get('status_code')

                if status == 'FINISHED':
                    logger.info(f"Container {container_id} ready")
                    return
                elif status == 'ERROR':
                    error_msg = data.get('status', 'Unknown error')
                    raise InstagramPublishError(
                        f"Container processing failed: {error_msg}"
                    )
                elif status == 'IN_PROGRESS':
                    logger.debug(
                        f"Container {container_id} still processing "
                        f"(attempt {attempt + 1}/{max_checks})"
                    )
                    time.sleep(self.container_check_interval)
                else:
                    logger.warning(
                        f"Unknown container status: {status}"
                    )
                    time.sleep(self.container_check_interval)

            except RequestException as e:
                self._raise_if_token_invalid(e.response, "Error checking container status")
                logger.error(f"Error checking container status: {e}")
                time.sleep(self.container_check_interval)

        raise InstagramPublishError(
            f"Container {container_id} timed out after "
            f"{max_checks * self.container_check_interval} seconds"
        )

    def _publish_container(
        self,
        base_url: str,
        ig_user_id: str,
        access_token: str,
        container_id: str,
        caption: Optional[str] = None,
        media_edge: str = 'media'
    ) -> str:
        """
        Publishes a media container (Step 2 of publishing).

        Si media_publish falla, sonda el contenedor antes de decidir (AD-1): si Instagram
        ya lo publicó se recupera el media id; solo un "no se publicó" seguro es error normal.

        Args:
            ig_user_id: Instagram Business Account ID
            access_token: Instagram API access token
            container_id: Container ID from step 1
            caption: Texto del post, para identificar el media id si hay que recuperarlo
            media_edge: Lista de la cuenta donde buscar ese id ('stories' para una Story)

        Returns:
            Published media ID

        Raises:
            InstagramPublishError: If publishing fails (seguro: no se publicó)
            InstagramPublishUncertain: If it cannot be known whether it was published
        """
        url = f"{base_url}/{ig_user_id}/media_publish"

        payload = {
            'creation_id': container_id,
            'access_token': access_token
        }

        started_at = datetime.now(timezone.utc)

        try:
            response = requests.post(url, data=payload, timeout=30)
            response.raise_for_status()

            media_id = response.json()['id']
            logger.info(f"Published container {container_id} as {media_id}")

            return media_id

        except RequestException as e:
            self._raise_if_token_invalid(e.response, "Failed to publish container")
            error_msg = self._parse_error_response(e.response)
            logger.error(f"Failed to publish container: {error_msg}")
            # ConnectTimeout: la petición no salió, no hay nada que sondar
            if isinstance(e, requests.exceptions.ConnectTimeout):
                raise InstagramPublishError(f"Failed to publish container: {error_msg}")

            # Sin respuesta, Instagram puede estar aún publicando: solo ERROR/EXPIRED
            # descartan la publicación, y un 4xx de la sonda no dice nada (AD-13.1)
            no_response = e.response is None
            try:
                status = self._probe_container(base_url, container_id, access_token)
            except InstagramPublishError:
                if not no_response:
                    raise
                status = None
            if status == 'PUBLISHED':
                media_id = self._find_published_media_id(
                    base_url, ig_user_id, access_token, started_at, caption, media_edge
                )
                logger.warning(
                    f"media_publish falló pero el contenedor {container_id} está PUBLISHED: "
                    f"recuperado {media_id}"
                )
                return media_id
            not_published = ('ERROR', 'EXPIRED') if no_response else ('FINISHED', 'ERROR', 'EXPIRED')
            if status in not_published:
                raise InstagramPublishError(
                    f"Failed to publish container: {error_msg}"
                )
            raise InstagramPublishUncertain(
                f"Uncertain result publishing container {container_id}: {error_msg}"
            )

    def _probe_container(
        self,
        base_url: str,
        container_id: str,
        access_token: str,
        max_checks: int = 3,
        interval: int = 2
    ) -> Optional[str]:
        """
        Consulta `status_code` del contenedor tras un error de media_publish.

        Returns:
            El status_code (IN_PROGRESS si no cambia tras max_checks), o None si la
            sonda no obtuvo respuesta (red, timeout, 5xx, cuerpo ilegible).

        Raises:
            InstagramPublishError: La API contesta con un 4xx: definitivo.
        """
        url = f"{base_url}/{container_id}"
        params = {'fields': 'status_code', 'access_token': access_token}
        status: Optional[str] = None

        for attempt in range(max_checks):
            try:
                response = requests.get(url, params=params, timeout=10)
            except RequestException as e:
                logger.warning(f"Sonda del contenedor {container_id} sin respuesta: {e}")
                return None

            if 400 <= response.status_code < 500:
                self._raise_if_token_invalid(response, "Failed to publish container")
                raise InstagramPublishError(
                    f"Failed to publish container: {self._parse_error_response(response)}"
                )
            if response.status_code >= 500:
                return None

            try:
                body = response.json()
            except ValueError:
                body = None
            if not isinstance(body, dict):
                logger.warning(f"Sonda del contenedor {container_id} con respuesta ilegible")
                return None
            status = body.get('status_code')
            if status != 'IN_PROGRESS':
                return status
            if attempt < max_checks - 1:
                time.sleep(interval)

        return status

    def _find_published_media_id(
        self,
        base_url: str,
        ig_user_id: str,
        access_token: str,
        started_at: datetime,
        caption: Optional[str],
        media_edge: str = 'media'
    ) -> str:
        """
        Recupera el media id de un contenedor ya publicado (AD-2).

        Candidato único con timestamp >= inicio − 60 s y, si se conoce, el mismo caption.
        Nunca se elige "el último" a ciegas.

        Raises:
            InstagramPublishUncertain: 0 o más de 1 candidatos, o lista no accesible.
        """
        fields = 'id,timestamp' if media_edge == 'stories' else 'id,timestamp,caption'
        try:
            response = requests.get(
                f"{base_url}/{ig_user_id}/{media_edge}",
                params={'fields': fields, 'limit': 5, 'access_token': access_token},
                timeout=10
            )
            response.raise_for_status()
            items = response.json().get('data', [])
        except (RequestException, ValueError) as e:
            raise InstagramPublishUncertain(
                f"Container published but media id could not be read: {e}"
            )

        threshold = started_at - timedelta(seconds=60)
        candidates = []
        for item in items:
            try:
                published_at = datetime.strptime(item['timestamp'], '%Y-%m-%dT%H:%M:%S%z')
            except (KeyError, ValueError, TypeError):
                continue
            if published_at < threshold:
                continue
            if caption is not None and item.get('caption') != caption:
                continue
            candidates.append(item['id'])

        if len(candidates) != 1:
            raise InstagramPublishUncertain(
                f"Container published but media id is ambiguous ({len(candidates)} candidates)"
            )
        return candidates[0]

    def get_publishing_quota(
        self,
        instagram_account_id: int
    ) -> Optional[Dict[str, int]]:
        """Cupo de publicación de la cuenta (ID interno); None si no se puede consultar."""
        account = self._get_instagram_account(instagram_account_id)
        if not account:
            return None
        return fetch_publishing_quota(account['instagram_user_id'], account['access_token'], account['base_url'])

    def _get_media_info(
        self,
        base_url: str,
        media_id: str,
        access_token: str
    ) -> Dict:
        """
        Gets information about published media.

        Args:
            media_id: Instagram media ID
            access_token: Instagram API access token

        Returns:
            Dict with media information (permalink, timestamp, etc.)
        """
        url = f"{base_url}/{media_id}"
        params = {
            'fields': 'id,media_type,permalink,timestamp',
            'access_token': access_token
        }

        try:
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            return response.json()
        except RequestException as e:
            logger.error(f"Failed to get media info: {e}")
            return {}

    def _get_instagram_account(
        self,
        instagram_account_id: int
    ) -> Optional[Dict]:
        """
        Retrieves Instagram account credentials from database.

        Args:
            instagram_account_id: Internal DB ID

        Returns:
            Dict with access_token, instagram_user_id and base_url (host by login_type)
        """
        try:
            result = self.supabase.table('instagram_accounts')\
                .select(
                    'long_lived_access_token, '
                    'instagram_business_account_id, '
                    'login_type'
                )\
                .eq('id', instagram_account_id)\
                .single()\
                .execute()

            if result.data:
                # Map to expected field names for compatibility
                return {
                    'access_token': decrypt_token(result.data['long_lived_access_token']),
                    'instagram_user_id': result.data[
                        'instagram_business_account_id'
                    ],
                    'base_url': graph_base_url(result.data['login_type'])
                }

            return None

        except Exception as e:
            logger.error(
                f"Failed to get Instagram account {instagram_account_id}: {e}"
            )
            return None

    def _raise_if_token_invalid(self, response: Any, context: str) -> None:
        """Lanza InstagramTokenInvalid si la respuesta de Graph trae código 190."""
        if response is not None and graph_error_code(response) == 190:
            raise InstagramTokenInvalid(f"{context}: {self._parse_error_response(response)}")

    def _add_collaborators_hint(self, response, error_msg: str) -> str:
        """
        Instagram no tiene un código confirmado para un colaborador rechazado: si el error no
        está en el mapa, se antepone qué revisar sin perder el texto original (AD-13.4).
        """
        if response is None:
            return error_msg
        try:
            error = response.json().get('error', {})
        except ValueError:
            error = {}
        if _translate_instagram_error(error.get('code'), error.get('error_subcode')):
            return error_msg
        return f"Comprueba que los colaboradores existen y son públicos. {error_msg}"

    def _parse_error_response(self, response) -> str:
        """
        Parses error response from Instagram API.

        Args:
            response: Response object from requests

        Returns:
            Human-readable error message
        """
        # `is None`: un Response con error es falsy (__bool__ refleja .ok) y ocultaba el mensaje
        if response is None:
            return "No response from Instagram API"

        try:
            error_data = response.json()
            error = error_data.get('error', {})
            message = error.get('message', 'Unknown error')
            code = error.get('code', 'N/A')
            error_type = error.get('type', 'N/A')

            translated = _translate_instagram_error(error.get('code'), error.get('error_subcode'))
            if translated:
                return f"[{code}] {translated}"
            return f"[{code}] {error_type}: {message}"
        except Exception:
            return response.text or "Unknown error"
