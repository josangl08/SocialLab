"""
Post Scheduler Service

Manages scheduled post publishing using APScheduler.
Provides job persistence, retry logic, and automatic job restoration.

Author: SocialLab
Date: 2025-01-16
"""

import os
import threading
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_ERROR

from database.supabase_client import get_supabase_admin_client
from services.publisher.instagram_publisher import (
    InstagramPublisher,
    InstagramPublishUncertain,
    InstagramTokenInvalid,
    PublishQuotaExceeded,
    resolve_publish_type,
)
from services.post_publish_service import PUBLISH_UNCERTAIN, _mark_post, is_publishing
from services import story_sequence_service
import config

logger = logging.getLogger(__name__)


class SchedulingDisabledError(RuntimeError):
    """La programación está desactivada en este entorno (SCHEDULER_ENABLED=false)."""


class PublicationInProgress(Exception):
    """El post se está publicando: no se puede programar encima (AD-14.9). No es un
    ValueError, que el barrido traduce a 'failed'."""

    def __init__(self, post_id: int):
        super().__init__(f"El post {post_id} se está publicando")


def scheduling_enabled() -> bool:
    """Solo un valor pasivo explícito apaga el scheduler; ausente o desconocido = activo."""
    return not config.flag_off(config.SCHEDULER_ENABLED)


def require_scheduling_enabled() -> None:
    if not scheduling_enabled():
        raise SchedulingDisabledError("Programación desactivada en este entorno (local).")


# Aplazamientos de 1 h por falta de cupo antes de dar el post por fallido (≈ 24 h)
MAX_QUOTA_DEFERRALS = 24
QUOTA_DEFERRAL_MINUTES = 60


# Barrido de posts atrasados (AD-5): margen sobre un publish_post_job sano y límite
# de retraso hasta el que se publica sola; pasado el límite se pregunta al usuario
OVERDUE_GRACE = timedelta(minutes=15)
OVERDUE_PUBLISH_MAX_HOURS = 3
# Pasado este tiempo se deja de reintentar un aviso que Telegram no acepta (AD-14.7)
OVERDUE_NOTICE_RETRY_LIMIT = timedelta(hours=24)


def _notify_status(
    telegram_chat_id: Optional[str], post_id: int, status: str, detail: Optional[str] = None
) -> None:
    if not telegram_chat_id:
        return
    try:
        import asyncio
        from services.telegram_service import TelegramService

        asyncio.run(
            TelegramService().send_status_notification(telegram_chat_id, post_id, status, detail)
        )
    except Exception as te:
        logger.error(f"Telegram notification failed for post {post_id}: {te}")


def _defer_for_quota(supabase, post_id: int, telegram_chat_id: Optional[str]) -> None:
    """Sin cupo de publicación: reprograma +1 h sin consumir reintentos de error; al
    aplazamiento MAX_QUOTA_DEFERRALS marca el post como fallido. Avisa solo en el primero."""
    job_result = (
        supabase.table("scheduled_jobs")
        .select("quota_deferrals")
        .eq("post_id", post_id)
        .single()
        .execute()
    )
    deferrals = ((job_result.data or {}).get("quota_deferrals") or 0) + 1

    if deferrals >= MAX_QUOTA_DEFERRALS:
        supabase.table("scheduled_jobs").update(
            {
                "status": "failed",
                "quota_deferrals": deferrals,
                "error_message": "PUBLISH_QUOTA_EXCEEDED",
                "completed_at": datetime.now(timezone.utc).isoformat(),
            }
        ).eq("post_id", post_id).execute()
        supabase.table("posts").update({"status": "failed"}).eq("id", post_id).execute()
        logger.error(f"❌ Post {post_id} failed: no publishing quota after {deferrals} deferrals")
        _notify_status(telegram_chat_id, post_id, "failed", "PUBLISH_QUOTA_EXCEEDED")
        return

    run_at = datetime.now(timezone.utc) + timedelta(minutes=QUOTA_DEFERRAL_MINUTES)
    from services.scheduler.post_scheduler import PostScheduler

    PostScheduler().scheduler.add_job(
        func=publish_post_job,
        trigger=DateTrigger(run_date=run_at),
        args=[post_id],
        id=f"post_{post_id}",
        name=f"Publish post {post_id} (quota deferral {deferrals})",
        replace_existing=True,
    )
    supabase.table("scheduled_jobs").update(
        {
            "status": "deferred_quota",
            "quota_deferrals": deferrals,
            "scheduled_time": run_at.isoformat(),
        }
    ).eq("post_id", post_id).execute()
    logger.warning(
        f"⏳ Post {post_id} deferred to {run_at.isoformat()}: no publishing quota "
        f"({deferrals}/{MAX_QUOTA_DEFERRALS})"
    )
    if deferrals == 1:
        _notify_status(telegram_chat_id, post_id, "deferred_quota")


def _fail_token_invalid(
    supabase, post_id: int, account_id: Optional[int], telegram_chat_id: Optional[str], detail: str
) -> None:
    """Fallo definitivo por token 190: marca post y job como failed, invalida cuenta y avisa."""
    logger.error(f"Post {post_id}: token rejected by Instagram ({detail})")
    _mark_post(supabase, post_id, {"status": "failed"})
    supabase.table("scheduled_jobs").update(
        {
            "status": "failed",
            "error_message": f"TOKEN_INVALID: {detail}",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("post_id", post_id).execute()
    if account_id is not None:
        supabase.table("instagram_accounts").update({"token_invalid": True}).eq(
            "id", account_id
        ).execute()
    _notify_status(telegram_chat_id, post_id, "token_invalid")


def _fail_definitively(
    supabase, post_id: int, reason: str, telegram_chat_id: Optional[str], notify: bool = False
) -> None:
    """Fallo sin reintento posible (reintentar no lo arregla): post y job a `failed`."""
    logger.error(f"Post {post_id} cannot be published: {reason}")
    _mark_post(supabase, post_id, {"status": "failed"})
    supabase.table("scheduled_jobs").update(
        {
            "status": "failed",
            "error_message": reason,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("post_id", post_id).execute()
    if notify:
        _notify_status(telegram_chat_id, post_id, "failed", reason)


def publish_post_job(post_id: int) -> None:
    """
    Standalone function to publish a post (called by APScheduler).

    This function is independent of PostScheduler instance to avoid
    serialization issues with pickle.

    Args:
        post_id: ID of the post to publish
    """
    logger.info(f"⏰ Executing scheduled publication of post {post_id}")

    # Create fresh instances (no serialization issues)
    supabase = get_supabase_admin_client()
    publisher = InstagramPublisher()
    telegram_chat_id = None
    instagram_account_id = None
    sequence = False
    post_data: dict = {}

    try:
        # Update job status to running
        claimed = (
            supabase.table("scheduled_jobs")
            .update({"status": "running"})
            .eq("post_id", post_id)
            .in_("status", ["pending", "retrying", "deferred_quota"])
            .execute()
        )

        # Sin reserva propia y con una 'running' ajena: otra publicación va por delante (AD-15.1)
        if not claimed.data and is_publishing(supabase, post_id):
            logger.info(f"Post {post_id} is already being published — scheduled job skipped")
            return

        # Get post data
        post_result = supabase.table("posts").select("*").eq("id", post_id).single().execute()

        if not post_result.data:
            raise ValueError(f"Post {post_id} not found")

        post_data = post_result.data

        # Defense in depth: never publish a post that is not approved or already published
        if post_data.get("status") != "scheduled" or post_data.get("instagram_post_id"):
            supabase.table("scheduled_jobs").update(
                {"status": "cancelled", "completed_at": datetime.now(timezone.utc).isoformat()}
            ).eq("post_id", post_id).execute()
            logger.warning(
                f"Post {post_id} is '{post_data.get('status')}', not scheduled "
                f"— publish job cancelled"
            )
            return

        # Get Instagram account ID
        account_id = post_data.get("instagram_account_id")
        query = supabase.table("instagram_accounts").select(
            "id, telegram_chat_id, drive_folder_id, token_invalid"
        )
        if account_id:
            # La cuenta del post, y solo si es del mismo usuario
            query = query.eq("id", account_id).eq("user_id", post_data["user_id"])
        else:
            # Post sin cuenta (creación manual con Form(None)): la única activa del usuario
            query = query.eq("user_id", post_data["user_id"]).eq("is_active", True)
        instagram_result = query.single().execute()

        if not instagram_result.data:
            raise ValueError(f"No active Instagram account found for user {post_data['user_id']}")

        instagram_account_id = instagram_result.data["id"]
        telegram_chat_id = instagram_result.data.get("telegram_chat_id")

        # Secuencia de Stories (AD-8): un solo job publica todas sus pantallas, en orden
        sequence = story_sequence_service.is_sequence(post_data)
        via_telegram = sequence and story_sequence_service.delivery_of(post_data) == "telegram"

        if via_telegram and not telegram_chat_id:
            _fail_definitively(supabase, post_id, "TELEGRAM_NOT_LINKED", telegram_chat_id)
            return

        if not via_telegram and instagram_result.data.get("token_invalid") is True:
            _fail_token_invalid(
                supabase,
                post_id,
                instagram_account_id,
                telegram_chat_id,
                "Account token is already marked as invalid",
            )
            return

        # Cupo de Instagram (100 posts/24 h). None = no se pudo consultar: se publica igual
        # Una secuencia necesita hueco para todas sus pantallas pendientes
        needed = len(story_sequence_service.pending_frames(post_data)) if sequence else 1
        quota = None if via_telegram else publisher.get_publishing_quota(instagram_account_id)
        if quota and quota["quota_total"] - quota["quota_usage"] < max(needed, 1):
            raise PublishQuotaExceeded(
                f"{quota['quota_usage']}/{quota['quota_total']} posts in the last 24h"
            )

        if sequence:
            story_sequence_service.deliver(supabase, publisher, post_data)
            supabase.table("scheduled_jobs").update(
                {"status": "completed", "completed_at": datetime.now(timezone.utc).isoformat()}
            ).eq("post_id", post_id).execute()
            logger.info(f"✅ Story sequence {post_id} delivered")
            if not via_telegram:
                try:
                    from services.post_media import archive_post_drive_media

                    archive_post_drive_media(
                        supabase,
                        post_data,
                        drive_folder_id=instagram_result.data.get("drive_folder_id"),
                    )
                except Exception as de:  # noqa: BLE001 - ya publicada: un fallo de Drive no la deshace
                    logger.warning(f"Drive archive skipped for post {post_id}: {de}")
                _notify_status(telegram_chat_id, post_id, "published")
            return

        # Ensure media is materialized before publishing
        from services.post_media import materialize_drive_media, needs_media_materialize

        if needs_media_materialize(post_data):
            materialize_drive_media(post_data)
            post_result = supabase.table("posts").select("*").eq("id", post_id).single().execute()
            if post_result.data:
                post_data = post_result.data

        try:
            publish_type = resolve_publish_type(post_data)
        except ValueError as ve:
            # Post inválido (p. ej. carrusel con <2 fotos): reintentar no lo arregla
            logger.error(f"Post {post_id} cannot be published: {ve}")
            _mark_post(supabase, post_id, {"status": "failed"})
            supabase.table("scheduled_jobs").update(
                {
                    "status": "failed",
                    "error_message": str(ve),
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                }
            ).eq("post_id", post_id).execute()
            _notify_status(telegram_chat_id, post_id, "failed", str(ve))
            return

        # Publish to Instagram
        logger.info(f"📤 Publishing post {post_id} to Instagram...")
        result = publisher.publish_post(
            media_url=post_data["media_url"],
            caption=post_data.get("content", ""),
            instagram_account_id=instagram_account_id,
            **publish_type,
            trial_graduation=post_data.get("trial_graduation"),
            collaborators=post_data.get("collaborators"),
        )

        # Update post as published
        try:
            supabase.table("posts").update(
                {
                    "status": "published",
                    "instagram_post_id": result.get("id"),
                    "publication_date": datetime.now(timezone.utc).isoformat(),
                }
            ).eq("id", post_id).execute()
        except Exception as ue:
            # Ya está en Instagram: ningún reintento debe volver a publicarlo
            logger.error(
                f"Post {post_id} published as {result.get('id')} but saving it failed: {ue}"
            )
            if not _mark_post(
                supabase, post_id, {"status": "published", "instagram_post_id": result.get("id")}
            ):
                _mark_post(supabase, post_id, {"status": "published"})

        # Mark job as completed
        supabase.table("scheduled_jobs").update(
            {"status": "completed", "completed_at": datetime.now(timezone.utc).isoformat()}
        ).eq("post_id", post_id).execute()

        logger.info(f"✅ Post {post_id} published successfully")

        # Antes de la limpieza, que borra la imagen de Storage
        from services.carousel_children import save_slides_children

        save_slides_children(supabase, post_data)

        # Move Drive images (cover/slot + carousel slides) to published/ subfolder
        try:
            from services.post_media import archive_post_drive_media

            archive_post_drive_media(
                supabase, post_data, drive_folder_id=instagram_result.data.get("drive_folder_id")
            )
        except Exception as de:
            logger.warning(f"Drive archive skipped for post {post_id}: {de}")

        try:
            from services.post_cleanup import PostCleanupService

            PostCleanupService().cleanup_after_publish(post_id, result.get("permalink", ""))
        except Exception as ce:
            logger.warning(f"Cleanup after publish failed for post {post_id}: {ce}")

        if telegram_chat_id:
            try:
                import asyncio
                from services.telegram_service import TelegramService

                asyncio.run(
                    TelegramService().send_status_notification(
                        telegram_chat_id, post_id, "published", result.get("id")
                    )
                )
            except Exception as te:
                logger.error(f"Telegram notification failed for post {post_id}: {te}")

    except PublishQuotaExceeded as qe:
        logger.warning(f"Post {post_id}: publishing quota exceeded ({qe})")
        _defer_for_quota(supabase, post_id, telegram_chat_id)

    except InstagramPublishUncertain as ue:
        # Instagram pudo publicarlo: sin reintento, el usuario confirma si salió
        logger.error(f"Post {post_id}: uncertain publish result: {ue}")
        _mark_post(supabase, post_id, {"status": PUBLISH_UNCERTAIN})
        supabase.table("scheduled_jobs").update(
            {
                "status": "failed",
                "error_message": f"PUBLISH_UNCERTAIN: {ue}",
                "completed_at": datetime.now(timezone.utc).isoformat(),
            }
        ).eq("post_id", post_id).execute()
        if telegram_chat_id:
            try:
                import asyncio
                from services.telegram_service import TelegramService

                asyncio.run(
                    TelegramService().send_status_notification(
                        telegram_chat_id, post_id, PUBLISH_UNCERTAIN
                    )
                )
            except Exception as te:
                logger.error(f"Telegram notification failed for post {post_id}: {te}")

    except InstagramTokenInvalid as tie:
        _fail_token_invalid(
            supabase,
            post_id,
            instagram_account_id,
            telegram_chat_id,
            str(tie),
        )

    except Exception as e:
        logger.error(f"❌ Error publishing post {post_id}: {e}")
        if sequence:
            try:
                fresh = (
                    supabase.table("posts").select("*").eq("id", post_id).single().execute().data
                )
            except Exception:  # noqa: BLE001
                fresh = None  # el fallo original pudo ser la propia BD: el reintento sigue
            error_text = f"{story_sequence_service.failure_summary(fresh or post_data)}: {e}"
        else:
            error_text = str(e)

        # Update job status
        job_result = (
            supabase.table("scheduled_jobs")
            .select("retry_count, max_retries")
            .eq("post_id", post_id)
            .single()
            .execute()
        )

        if job_result.data:
            retry_count = job_result.data.get("retry_count", 0)
            max_retries = job_result.data.get("max_retries", 3)

            if retry_count < max_retries:
                # Calculate retry time (exponential backoff)
                # 1st retry: 5 min, 2nd: 10 min, 3rd: 20 min
                delay_minutes = 5 * (2**retry_count)
                retry_time = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)

                # Create singleton scheduler instance
                from services.scheduler.post_scheduler import PostScheduler

                scheduler_instance = PostScheduler()

                # Schedule retry job in APScheduler
                job_id = f"post_{post_id}"
                scheduler_instance.scheduler.add_job(
                    func=publish_post_job,
                    trigger=DateTrigger(run_date=retry_time),
                    args=[post_id],
                    id=job_id,
                    name=f"Publish post {post_id} (retry {retry_count + 1})",
                    replace_existing=True,
                )

                # Update job in database with new retry time and status
                supabase.table("scheduled_jobs").update(
                    {
                        "status": "retrying",
                        "retry_count": retry_count + 1,
                        "error_message": error_text,
                        "scheduled_time": retry_time.isoformat(),
                    }
                ).eq("post_id", post_id).execute()

                logger.info(
                    f"🔄 Scheduled retry {retry_count + 1}/{max_retries} "
                    f"for post {post_id} at {retry_time.isoformat()} "
                    f"(in {delay_minutes} minutes)"
                )
            else:
                # Max retries reached
                supabase.table("scheduled_jobs").update(
                    {
                        "status": "failed",
                        "error_message": error_text,
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                    }
                ).eq("post_id", post_id).execute()

                supabase.table("posts").update({"status": "failed"}).eq("id", post_id).execute()

                logger.error(f"❌ Post {post_id} failed after {max_retries} retries")

                if telegram_chat_id:
                    try:
                        import asyncio
                        from services.telegram_service import TelegramService

                        asyncio.run(
                            TelegramService().send_status_notification(
                                telegram_chat_id, post_id, "failed", error_text
                            )
                        )
                    except Exception as te:
                        logger.error(f"Telegram notification failed for post {post_id}: {te}")

        # La secuencia gestiona sus reintentos aquí: relanzar solo repetiría el aviso del listener
        if not sequence:
            raise


def sweep_overdue_posts() -> None:
    """Job cron del barrido de posts atrasados (PostScheduler.sweep_overdue_posts)."""
    PostScheduler().sweep_overdue_posts()


class PostScheduler:
    """
    Schedules and manages automated post publishing.

    Features:
    - Schedule posts for future publication
    - Persist jobs in PostgreSQL
    - Automatic retry on failure
    - Job cancellation and rescheduling
    - Restore pending jobs on restart
    """

    _instance = None  # Singleton instance

    def __new__(cls):
        """Implement singleton pattern to avoid multiple schedulers."""
        if cls._instance is None:
            cls._instance = super(PostScheduler, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        """Initialize the scheduler with PostgreSQL persistence."""
        if self._initialized:
            return

        self.supabase = get_supabase_admin_client()
        self.publisher = InstagramPublisher()

        if not scheduling_enabled():
            # Modo pasivo: sin BackgroundScheduler, sin job store y sin recuperar jobs
            self.scheduler = None
            self._initialized = True
            logger.info("PostScheduler en modo pasivo (SCHEDULER_ENABLED=false)")
            return

        # Configure job store with PostgreSQL
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            raise ValueError("DATABASE_URL not configured")

        jobstores = {"default": SQLAlchemyJobStore(url=database_url)}

        # Configure thread pool executor
        executors = {"default": ThreadPoolExecutor(max_workers=5)}

        # Configure job defaults
        job_defaults = {
            "coalesce": False,  # Run all missed jobs
            "max_instances": 1,  # One instance per job
            "misfire_grace_time": 300,  # 5 minutes grace period
        }

        # Create and start scheduler
        self.scheduler = BackgroundScheduler(
            jobstores=jobstores, executors=executors, job_defaults=job_defaults, timezone="UTC"
        )

        # Add event listeners
        self.scheduler.add_listener(self._job_executed_listener, EVENT_JOB_EXECUTED)
        self.scheduler.add_listener(self._job_error_listener, EVENT_JOB_ERROR)

        # Antes de start(): un job vencido del jobstore se ejecutaría y quedaría 'running'
        self._resolve_interrupted_publications()

        # Antes de start(): un job vencido que llame a PostScheduler() durante el arranque
        # no debe reinicializar ni dar por interrumpida su propia publicación (AD-14.6)
        self._initialized = True

        # Start scheduler
        try:
            self.scheduler.start()
        except Exception:
            self._initialized = False
            raise
        logger.info("PostScheduler initialized and started")

        # Restore pending jobs from database
        self._restore_pending_jobs()

    def schedule_post(
        self, post_id: int, scheduled_time: datetime, retry_on_failure: bool = True
    ) -> str:
        """
        Schedules a post for future publication.

        Args:
            post_id: ID of the post in the posts table
            scheduled_time: When to publish (UTC timezone)
            retry_on_failure: Whether to retry on failure

        Returns:
            job_id: ID of the created job

        Raises:
            ValueError: If post doesn't exist or is invalid
            SchedulingDisabledError: If this environment is passive
            PublicationInProgress: If the post is being published right now
        """
        require_scheduling_enabled()
        if is_publishing(self.supabase, post_id):
            raise PublicationInProgress(post_id)
        try:
            # Validate post exists and is in correct status
            post = self.supabase.table("posts").select("*").eq("id", post_id).single().execute()

            if not post.data:
                raise ValueError(f"Post {post_id} not found")

            from services.post_media import materialize_drive_media, needs_media_materialize

            if story_sequence_service.is_sequence(post.data):
                # Ninguna vía programa una secuencia incompleta (AD-6)
                missing = story_sequence_service.missing_frames(post.data)
                if missing:
                    raise ValueError(
                        f"Post {post_id}: faltan imagen o vídeo en las pantallas {missing}"
                    )
            elif needs_media_materialize(post.data):
                materialize_drive_media(post.data)
            elif not post.data.get("media_url") and not post.data.get("drive_file_id"):
                raise ValueError(f"Post {post_id} missing media_url")

            # Create job ID
            job_id = f"post_{post_id}"

            # Remove existing job from APScheduler if any
            try:
                self.scheduler.remove_job(job_id)
                logger.info(f"Removed existing job {job_id} from APScheduler")
            except Exception:
                pass  # Job doesn't exist, that's fine

            # Remove existing job from database if any (never a 'running' reservation)
            try:
                self.supabase.table("scheduled_jobs").delete().eq("job_id", job_id).neq(
                    "status", "running"
                ).execute()
                logger.info(f"Removed existing job {job_id} from database")
            except Exception:
                pass  # Job doesn't exist in DB, that's fine

            # Una reserva llegada durante materialize_drive_media sobrevive (AD-15.2)
            if is_publishing(self.supabase, post_id):
                raise PublicationInProgress(post_id)

            # Ensure scheduled_time is timezone-aware (UTC)
            if scheduled_time.tzinfo is None:
                # Naive datetime - assume it's already in UTC
                scheduled_time_aware = scheduled_time.replace(tzinfo=timezone.utc)
            else:
                # Already timezone-aware
                scheduled_time_aware = scheduled_time

            # Create new job in APScheduler with timezone-aware datetime
            job = self.scheduler.add_job(
                func=publish_post_job,
                trigger=DateTrigger(run_date=scheduled_time_aware),
                args=[post_id],
                id=job_id,
                name=f"Publish post {post_id}",
                replace_existing=True,
            )

            # Store in scheduled_jobs table (fresh insert)
            try:
                self.supabase.table("scheduled_jobs").insert(
                    {
                        "job_id": job.id,
                        "job_type": "publish_post",
                        "post_id": post_id,
                        "scheduled_time": scheduled_time.isoformat(),
                        "status": "pending",
                        "retry_count": 0,
                        "max_retries": 3 if retry_on_failure else 0,
                    }
                ).execute()
            except Exception:
                # Sin fila no hay job: no se deja uno huérfano en APScheduler
                try:
                    self.scheduler.remove_job(job.id)
                except Exception:
                    pass
                # job_id único: «Publicar ahora» reservó justo antes de este insert
                if is_publishing(self.supabase, post_id):
                    raise PublicationInProgress(post_id)
                raise

            # Update post status
            self.supabase.table("posts").update(
                {"status": "scheduled", "scheduled_at": scheduled_time.isoformat()}
            ).eq("id", post_id).execute()

            logger.info(f"Post {post_id} scheduled for {scheduled_time} (job_id: {job.id})")

            return job.id

        except Exception as e:
            logger.error(f"Error scheduling post {post_id}: {e}")
            raise

    def sweep_overdue_posts(self) -> None:
        """Recupera posts 'scheduled' cuya hora pasó hace más de OVERDUE_GRACE y que no
        tienen trabajo vivo. Retraso <= OVERDUE_PUBLISH_MAX_HOURS: se publican por
        schedule_post(ahora); más: pasan a 'failed' con un único aviso. Idempotente."""
        if not scheduling_enabled() or self.scheduler is None:
            return
        now = datetime.now(timezone.utc)
        cutoff = (now - OVERDUE_GRACE).isoformat()
        # Antes que los nuevos: un aviso que falle ahora se reintenta en la pasada siguiente
        self._resend_overdue_notices(now)
        try:
            candidates = (
                self.supabase.table("posts")
                .select("id, scheduled_at, instagram_account_id, media_url, drive_file_id")
                .eq("status", "scheduled")
                .lt("scheduled_at", cutoff)
                .execute()
                .data
                or []
            )
        except Exception as e:
            logger.error(f"Barrido de atrasados: no se pudieron leer los posts: {e}")
            return

        for post in candidates:
            try:
                self._handle_overdue_post(post, now)
            except Exception as e:
                logger.error(f"Barrido de atrasados: error con el post {post.get('id')}: {e}")

    def _has_live_work(self, post_id: int, now: datetime) -> bool:
        """Job en APScheduler, publicación en curso, o reintento/aplazamiento por cupo
        con hora futura."""
        if self.scheduler.get_job(f"post_{post_id}"):
            return True
        # Mientras se publica, APScheduler ya no lista el job (AD-13.2)
        if is_publishing(self.supabase, post_id):
            return True
        rows = (
            self.supabase.table("scheduled_jobs")
            .select("id")
            .eq("post_id", post_id)
            .in_("status", ["retrying", "deferred_quota"])
            .gte("scheduled_time", now.isoformat())
            .execute()
            .data
            or []
        )
        return bool(rows)

    def _handle_overdue_post(self, post: dict, now: datetime) -> None:
        post_id = post["id"]
        if self._has_live_work(post_id, now):
            return
        scheduled_at = datetime.fromisoformat(post["scheduled_at"])
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        hours_late = (now - scheduled_at).total_seconds() / 3600

        reason = None
        if hours_late <= OVERDUE_PUBLISH_MAX_HOURS:
            try:
                self.schedule_post(post_id, now)
                logger.warning(f"Post {post_id} atrasado {hours_late:.1f} h: programado para ahora")
                return
            except ValueError as e:
                logger.error(f"Post {post_id} atrasado y no publicable: {e}")
                reason = str(e)

        # Transición condicionada: solo la ejecución que cambia la fila avisa
        updated = (
            self.supabase.table("posts")
            .update({"status": "failed"})
            .eq("id", post_id)
            .eq("status", "scheduled")
            .execute()
            .data
        )
        if not updated:
            return
        job_rows = (
            self.supabase.table("scheduled_jobs")
            .update(
                {"status": "failed", "error_message": "OVERDUE", "completed_at": now.isoformat()}
            )
            .eq("post_id", post_id)
            .execute()
            .data
        )
        try:
            self.scheduler.remove_job(f"post_{post_id}")
        except Exception:
            pass
        logger.error(f"Post {post_id} atrasado {hours_late:.1f} h: marcado como failed")
        if self._notify_overdue(post, scheduled_at, hours_late, reason):
            return
        if job_rows:
            self._set_overdue_mark(post_id, "OVERDUE", "OVERDUE_UNNOTIFIED")
        else:
            # Sin fila no habría dónde apuntar que el aviso está pendiente
            self.supabase.table("scheduled_jobs").insert(
                {
                    "job_id": f"post_{post_id}",
                    "job_type": "publish_post",
                    "post_id": post_id,
                    "scheduled_time": scheduled_at.isoformat(),
                    "status": "failed",
                    "error_message": "OVERDUE_UNNOTIFIED",
                    "completed_at": now.isoformat(),
                }
            ).execute()

    def _set_overdue_mark(self, post_id: int, old: str, new: str) -> bool:
        """Cambio condicionado de la marca del aviso: True solo si esta llamada la cambió."""
        return bool(
            self.supabase.table("scheduled_jobs")
            .update({"error_message": new})
            .eq("post_id", post_id)
            .eq("error_message", old)
            .execute()
            .data
        )

    def _resend_overdue_notices(self, now: datetime) -> None:
        """Reenvía los avisos que Telegram no aceptó mientras el post siga 'failed' (AD-13.5)."""
        try:
            pending = (
                self.supabase.table("scheduled_jobs")
                .select("post_id, completed_at")
                .eq("error_message", "OVERDUE_UNNOTIFIED")
                .execute()
                .data
                or []
            )
        except Exception as e:
            logger.error(f"Barrido de atrasados: no se pudieron leer los avisos pendientes: {e}")
            return

        for job in pending:
            post_id = job["post_id"]
            try:
                if job.get("completed_at"):
                    failed_at = datetime.fromisoformat(job["completed_at"].replace("Z", "+00:00"))
                    if failed_at.tzinfo is None:
                        failed_at = failed_at.replace(tzinfo=timezone.utc)
                    if now - failed_at > OVERDUE_NOTICE_RETRY_LIMIT:
                        if self._set_overdue_mark(post_id, "OVERDUE_UNNOTIFIED", "OVERDUE"):
                            logger.error(
                                f"Post {post_id}: aviso de atraso abandonado tras 24 h sin enviarse"
                            )
                        continue
                rows = (
                    self.supabase.table("posts")
                    .select("id, scheduled_at, instagram_account_id, media_url, drive_file_id")
                    .eq("id", post_id)
                    .eq("status", "failed")
                    .execute()
                    .data
                    or []
                )
                # Se reclama antes de enviar: dos pasadas a la vez no avisan dos veces
                if not rows or not self._set_overdue_mark(post_id, "OVERDUE_UNNOTIFIED", "OVERDUE"):
                    continue
                scheduled_at = datetime.fromisoformat(rows[0]["scheduled_at"])
                if scheduled_at.tzinfo is None:
                    scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
                hours_late = (now - scheduled_at).total_seconds() / 3600
                if not self._notify_overdue(rows[0], scheduled_at, hours_late):
                    self._set_overdue_mark(post_id, "OVERDUE", "OVERDUE_UNNOTIFIED")
            except Exception as e:
                logger.error(
                    f"Barrido de atrasados: error al reenviar el aviso del post {post_id}: {e}"
                )

    def _notify_overdue(
        self, post: dict, scheduled_at: datetime, hours_late: float, reason: Optional[str] = None
    ) -> bool:
        """Aviso al chat de la cuenta del post, con la hora en la zona de la cuenta.
        False solo si había que enviarlo y falló."""
        if not post.get("media_url") and not post.get("drive_file_id"):
            reason = "le falta el archivo (imagen o vídeo)"
        try:
            account_id = post.get("instagram_account_id")
            rows = (
                self.supabase.table("instagram_accounts")
                .select("*")
                .eq("id", account_id)
                .execute()
                .data
                or []
            )
            account = rows[0] if rows else {}
            chat_id = account.get("telegram_chat_id")
            if not chat_id:
                return True
            import asyncio
            from services.telegram_service import TelegramService
            from utils.timezones import effective_timezone, to_local

            local = to_local(scheduled_at, effective_timezone(account))
            when_label = f"{local:%d/%m %H:%M}"
            extra = {"reason": reason} if reason else {}
            asyncio.run(
                TelegramService().send_overdue_notification(
                    chat_id, post["id"], when_label, hours_late, **extra
                )
            )
            return True
        except Exception as e:
            logger.error(f"Aviso de post atrasado {post.get('id')} falló: {e}")
            return False

    def cancel_scheduled_post(self, post_id: int) -> bool:
        """
        Cancels a scheduled post.

        Args:
            post_id: ID of the post to cancel

        Returns:
            True if cancelled successfully; False on error or while publishing
        """
        try:
            if is_publishing(self.supabase, post_id):
                logger.warning(f"Post {post_id} is being published: not cancelled")
                return False

            job_id = f"post_{post_id}"

            # La BD primero: si falla, el job sigue en APScheduler. Un job que salte entre las
            # dos escrituras ya ve `draft` y se cancela solo
            # Solo se desprograma lo programado: una publicada nunca vuelve a `draft`
            drafted = (
                self.supabase.table("posts")
                .update({"status": "draft"})
                .eq("id", post_id)
                .eq("status", "scheduled")
                .execute()
            )
            if not drafted.data:
                logger.warning(f"Post {post_id} is not scheduled: not cancelled")
                return False
            try:
                cancelled = (
                    self.supabase.table("scheduled_jobs")
                    .update(
                        {
                            "status": "cancelled",
                            "completed_at": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    .eq("job_id", job_id)
                    .neq("status", "running")
                    .execute()
                )
                if not cancelled.data and is_publishing(self.supabase, post_id):
                    raise PublicationInProgress(post_id)
            except Exception:
                self.supabase.table("posts").update({"status": "scheduled"}).eq("id", post_id).eq(
                    "status", "draft"
                ).execute()
                raise

            # Remove from APScheduler (en modo pasivo solo se actualiza la BD)
            if self.scheduler is not None:
                try:
                    self.scheduler.remove_job(job_id)
                except JobLookupError:
                    logger.info(f"Job {job_id} not in APScheduler: cancelled in DB only")
                except Exception as e:  # noqa: BLE001 - ya está en `draft`: si salta, no publica
                    logger.warning(f"Job {job_id} not removed from APScheduler: {e}")

            logger.info(f"Cancelled scheduled post {post_id}")
            return True

        except Exception as e:
            logger.error(f"Error cancelling post {post_id}: {e}")
            return False

    def reschedule_post(self, post_id: int, new_scheduled_time: datetime) -> Optional[str]:
        """
        Reschedules a post to a new time.

        Only approved posts (status='scheduled') get a publish job. Any other
        post only has its scheduled_at updated, so rescheduling never approves.

        Args:
            post_id: ID of the post
            new_scheduled_time: New publication time

        Returns:
            New job ID, or None if the post is not approved

        Raises:
            SchedulingDisabledError: If this environment is passive
            PublicationInProgress: If the post is being published right now
        """
        require_scheduling_enabled()
        if is_publishing(self.supabase, post_id):
            raise PublicationInProgress(post_id)
        logger.info(f"Rescheduling post {post_id} to {new_scheduled_time}")

        post = self.supabase.table("posts").select("status").eq("id", post_id).single().execute()

        if not post.data or post.data.get("status") != "scheduled":
            self.supabase.table("posts").update(
                {"scheduled_at": new_scheduled_time.isoformat()}
            ).eq("id", post_id).execute()
            logger.info(f"Post {post_id} not approved — updated scheduled_at without publish job")
            return None

        # Cancel existing schedule
        self.cancel_scheduled_post(post_id)

        # Create new schedule
        return self.schedule_post(post_id, new_scheduled_time)

    def _resolve_interrupted_publications(self) -> None:
        """
        Un job 'running' al arrancar es una publicación que el reinicio dejó a medias: puede
        haber salido, así que el post pasa a 'publish_uncertain' y no se repite (AD-13.2).
        Vale porque hay un solo proceso con scheduler.
        """
        try:
            jobs = (
                self.supabase.table("scheduled_jobs")
                .select("post_id")
                .eq("status", "running")
                .execute()
                .data
                or []
            )
        except Exception as e:
            logger.error(f"No se pudieron leer las publicaciones interrumpidas: {e}")
            return

        for job in jobs:
            post_id = job["post_id"]
            try:
                if self._release_telegram_sequence(post_id):
                    continue
                updated = (
                    self.supabase.table("posts")
                    .update({"status": PUBLISH_UNCERTAIN})
                    .eq("id", post_id)
                    .in_("status", ["scheduled", "draft", "failed"])
                    .execute()
                    .data
                )
                # La fila se cierra siempre: una 'running' huérfana bloquearía «Publicar ahora»
                self.supabase.table("scheduled_jobs").update(
                    {
                        "status": "failed",
                        "error_message": "PUBLISH_UNCERTAIN: interrumpida por un reinicio",
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                    }
                ).eq("post_id", post_id).eq("status", "running").execute()
                if not updated:
                    continue
                logger.error(f"Post {post_id}: publicación interrumpida por un reinicio")

                rows = (
                    self.supabase.table("instagram_accounts")
                    .select("telegram_chat_id")
                    .eq("id", updated[0].get("instagram_account_id"))
                    .execute()
                    .data
                    or []
                )
                chat_id = rows[0].get("telegram_chat_id") if rows else None
                # En un hilo aparte: al arrancar hay un event loop activo y
                # _notify_status usa asyncio.run
                notifier = threading.Thread(
                    target=_notify_status, args=(chat_id, post_id, PUBLISH_UNCERTAIN)
                )
                notifier.start()
                notifier.join()
            except Exception as e:
                logger.error(
                    f"No se pudo resolver la publicación interrumpida del post {post_id}: {e}"
                )

    def _release_telegram_sequence(self, post_id: int) -> bool:
        """Una secuencia por Telegram interrumpida no publicó nada en Instagram: no hay nada
        incierto. La pantalla en curso vuelve a pendiente y el barrido la reprograma."""
        rows = self.supabase.table("posts").select("*").eq("id", post_id).execute().data or []
        post = rows[0] if rows else None
        if not post or not story_sequence_service.is_sequence(post):
            return False
        if story_sequence_service.delivery_of(post) != "telegram":
            return False
        for frame in story_sequence_service.frames_of(post):
            if frame.get("state") == "publishing":
                story_sequence_service.update_frame(
                    self.supabase, post_id, frame["index"], {"state": "pending"}
                )
        self.supabase.table("scheduled_jobs").update(
            {
                "status": "failed",
                "error_message": "RESTART: envío por Telegram interrumpido",
                "completed_at": datetime.now(timezone.utc).isoformat(),
            }
        ).eq("post_id", post_id).eq("status", "running").execute()
        return True

    def _restore_pending_jobs(self) -> None:
        """
        Restores pending jobs from database on scheduler startup.

        This ensures scheduled posts survive server restarts.
        Also detects orphaned posts with status='scheduled' but no job.
        """
        try:
            logger.info("Restoring pending scheduled jobs...")

            # Step 1: Restore jobs from scheduled_jobs table
            pending_jobs = (
                self.supabase.table("scheduled_jobs")
                .select("*")
                .in_("status", ["pending", "retrying", "deferred_quota"])
                .gte("scheduled_time", datetime.now(timezone.utc).isoformat())
                .execute()
            )

            restored_count = 0

            for job in pending_jobs.data or []:
                try:
                    # Recreate job in APScheduler
                    scheduled_time_str = job["scheduled_time"].replace("Z", "+00:00")
                    scheduled_time = datetime.fromisoformat(scheduled_time_str)

                    # Ensure it's timezone-aware
                    if scheduled_time.tzinfo is None:
                        scheduled_time = scheduled_time.replace(tzinfo=timezone.utc)

                    self.scheduler.add_job(
                        func=publish_post_job,
                        trigger=DateTrigger(run_date=scheduled_time),
                        args=[job["post_id"]],
                        id=job["job_id"],
                        name=f"Publish post {job['post_id']}",
                        replace_existing=True,
                    )

                    restored_count += 1
                    logger.info(f"Restored job {job['job_id']}")

                except Exception as e:
                    logger.error(f"Failed to restore job {job['job_id']}: {e}")

            logger.info(f"Restored {restored_count} jobs from scheduled_jobs table")

            # Step 2: Auto-detect orphaned posts with status='scheduled'
            logger.info("Checking for orphaned scheduled posts...")

            orphaned_posts = (
                self.supabase.table("posts")
                .select("id, scheduled_at, media_url, drive_file_id")
                .eq("status", "scheduled")
                .not_.is_("scheduled_at", "null")
                .gte("scheduled_at", datetime.now(timezone.utc).isoformat())
                .execute()
            )

            orphaned_count = 0

            for post in orphaned_posts.data or []:
                try:
                    post_id = post["id"]
                    job_id = f"post_{post_id}"

                    # Check if job already exists in scheduled_jobs
                    existing_job = (
                        self.supabase.table("scheduled_jobs")
                        .select("job_id")
                        .eq("job_id", job_id)
                        .in_("status", ["pending", "retrying", "deferred_quota"])
                        .execute()
                    )

                    if existing_job.data:
                        # Job already exists, skip
                        continue

                    # Sin imagen ni foto de Drive el job fallaría al publicar:
                    # el post espera a que se le añada media (schedule_post lo exige)
                    if not post.get("media_url") and not post.get("drive_file_id"):
                        logger.warning(f"Orphaned post {post_id} has no media; skipping job")
                        continue

                    # Orphaned post found! Create job for it
                    scheduled_time_str = post["scheduled_at"].replace("Z", "+00:00")
                    scheduled_time = datetime.fromisoformat(scheduled_time_str)

                    # Ensure timezone-aware
                    if scheduled_time.tzinfo is None:
                        scheduled_time = scheduled_time.replace(tzinfo=timezone.utc)

                    logger.warning(
                        f"Found orphaned post {post_id} scheduled for "
                        f"{scheduled_time}. Creating job..."
                    )

                    # Create job in APScheduler
                    self.scheduler.add_job(
                        func=publish_post_job,
                        trigger=DateTrigger(run_date=scheduled_time),
                        args=[post_id],
                        id=job_id,
                        name=f"Publish post {post_id}",
                        replace_existing=True,
                    )

                    # Create entry in scheduled_jobs table
                    self.supabase.table("scheduled_jobs").insert(
                        {
                            "job_id": job_id,
                            "job_type": "publish_post",
                            "post_id": post_id,
                            "scheduled_time": scheduled_time.isoformat(),
                            "status": "pending",
                            "retry_count": 0,
                            "max_retries": 3,
                        }
                    ).execute()

                    orphaned_count += 1
                    logger.info(f"Created job for orphaned post {post_id}")

                except Exception as e:
                    logger.error(f"Failed to create job for orphaned post {post.get('id')}: {e}")

            if orphaned_count > 0:
                logger.warning(f"Auto-scheduled {orphaned_count} orphaned posts")
            else:
                logger.info("No orphaned scheduled posts found")

            total_jobs = restored_count + orphaned_count
            logger.info(
                f"Scheduler ready with {total_jobs} total jobs "
                f"({restored_count} restored + {orphaned_count} orphaned)"
            )

        except Exception as e:
            logger.error(f"Error restoring pending jobs: {e}")

    def _job_executed_listener(self, event) -> None:
        """Listener for successful job executions."""
        logger.debug(f"Job {event.job_id} executed successfully")

    def _job_error_listener(self, event) -> None:
        """Listener for job execution errors."""
        logger.error(f"Job {event.job_id} failed with exception: {event.exception}")

    def shutdown(self, wait: bool = True) -> None:
        """
        Shuts down the scheduler gracefully.

        Args:
            wait: Whether to wait for running jobs to complete
        """
        if self.scheduler is None:
            return
        logger.info("Shutting down PostScheduler...")
        self.scheduler.shutdown(wait=wait)
        logger.info("PostScheduler shutdown complete")
