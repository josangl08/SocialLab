"""
Tests adversariales desde spec ("Publicación incierta", "Doble envío") para publish_post_job.

Invariantes críticas (AD-8 Desviaciones, decisión del usuario 2026-10-30):
1. media_publish sin respuesta (timeout o corte tras enviar, InstagramPublishUncertain):
   - El post queda en 'publish_uncertain'.
   - El job no se reprograma (ni status='retrying' en scheduled_jobs ni nueva entrada en APScheduler).
   - scheduled_jobs queda cerrado con error_message='PUBLISH_UNCERTAIN'.
   - Se avisa por Telegram con status='publish_uncertain' (texto propio, no 'failed to publish').
2. Instagram publica y falla posts.update:
   - Ningún reintento vuelve a llamar a publish_post.
   - El post no sigue en 'scheduled' (marcado 'published' best-effort).
3. Un error con respuesta de Instagram (4xx/5xx con payload de error):
   - Sigue reintentando como hoy (retrying con backoff en scheduled_jobs y add_job en APScheduler).
4. Re-ejecutar publish_post_job sobre un post en 'publish_uncertain':
   - Defensa en profundidad: cancela el job en scheduled_jobs y aborta sin llamar a publish_post.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.publisher.instagram_publisher import (
    InstagramPublishError,
    InstagramPublishUncertain,
)
from services.scheduler.post_scheduler import publish_post_job
from tests.fake_supabase import FakeSupabase

POST_ID = 555
USER_ID = "user-job-1"
ACCOUNT_ID = 10
TELEGRAM_CHAT_ID = "chat-tg-999"


def _make_scheduler_db(post_status: str = "scheduled", retry_count: int = 0):
    return FakeSupabase({
        "posts": [
            {
                "id": POST_ID,
                "user_id": USER_ID,
                "status": post_status,
                "content": "Post programado adversarial",
                "media_url": "https://cdn.example.com/scheduled.jpg",
                "post_type": "post",
                "instagram_account_id": ACCOUNT_ID,
                "publication_date": None,
            }
        ],
        "instagram_accounts": [
            {
                "id": ACCOUNT_ID,
                "user_id": USER_ID,
                "is_active": True,
                "telegram_chat_id": TELEGRAM_CHAT_ID,
                "drive_folder_id": None,
            }
        ],
        "scheduled_jobs": [
            {
                "id": 1,
                "post_id": POST_ID,
                "status": "pending",
                "retry_count": retry_count,
                "max_retries": 3,
                "error_message": None,
            }
        ],
        "content_proposals": [],
    })


class TestPublishPostJobUncertain:
    """Verifica el comportamiento de publish_post_job ante resultado incierto y fallos."""

    def test_media_publish_timeout_sets_publish_uncertain_and_no_retry(self):
        """Si media_publish queda sin respuesta (timeout tras enviar):
        - Post pasa a 'publish_uncertain'.
        - Job no se reprograma (no status='retrying' ni add_job en APScheduler).
        - scheduled_jobs queda cerrado con error_message='PUBLISH_UNCERTAIN'.
        - Telegram envía notificación de estado 'publish_uncertain'."""
        db = _make_scheduler_db(post_status="scheduled")
        publisher = MagicMock()
        publisher.get_publishing_quota.return_value = None
        publisher.publish_post.side_effect = InstagramPublishUncertain(
            "Uncertain result: Read timed out after sending media_publish request"
        )

        mock_scheduler_inst = MagicMock()
        mock_scheduler_inst.scheduler = MagicMock()

        mock_telegram = MagicMock()
        mock_telegram.send_status_notification = AsyncMock()

        with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
             patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher), \
             patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler_inst), \
             patch("services.telegram_service.TelegramService", return_value=mock_telegram):

            # Ejecutar el job (puede o no relanzar excepción según diseño, pero debe manejar el estado)
            try:
                publish_post_job(POST_ID)
            except Exception:
                pass

        # 1. Invariante: Post pasa a status='publish_uncertain'
        post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
        assert post["status"] == "publish_uncertain", (
            f"El post debe quedar en 'publish_uncertain'; status actual: {post['status']}"
        )

        # 2. Invariante: Job no se reprograma en APScheduler
        mock_scheduler_inst.scheduler.add_job.assert_not_called()

        # 3. Invariante: scheduled_jobs cerrado con error_message PUBLISH_UNCERTAIN y no retrying
        job = next(j for j in db.store["scheduled_jobs"] if j["post_id"] == POST_ID)
        assert job["status"] != "retrying", "El job no debe reprogramarse con status='retrying'"
        assert "PUBLISH_UNCERTAIN" in (job.get("error_message") or "").upper(), (
            f"El error_message del job debe indicar PUBLISH_UNCERTAIN; actual: {job.get('error_message')}"
        )

        # 4. Invariante: Telegram notifica con status='publish_uncertain' (no 'failed')
        mock_telegram.send_status_notification.assert_awaited()
        call_args = mock_telegram.send_status_notification.await_args
        status_arg = call_args[0][2] if len(call_args[0]) >= 3 else call_args.kwargs.get("status")
        assert status_arg == "publish_uncertain", (
            f"Telegram debe recibir status='publish_uncertain'; recibió: {status_arg}"
        )

    def test_post_update_failure_after_publish_does_not_retry_publisher(self):
        """Si Instagram publica exitosamente pero falla el update de posts:
        - El post no sigue en 'scheduled' (marcado 'published' best-effort).
        - Ningún reintento vuelve a llamar a publish_post."""
        db = _make_scheduler_db(post_status="scheduled")
        publisher = MagicMock()
        publisher.get_publishing_quota.return_value = None
        publisher.publish_post.return_value = {
            "id": "ig-job-success-888",
            "permalink": "https://instagram.com/p/888",
        }

        # Simular fallo en el update normal de posts a 'published'
        orig_table = db.table

        def failing_table(name: str):
            query = orig_table(name)
            if name == "posts":
                orig_execute = query.execute

                def failing_execute():
                    # Falla el update de status='published' inicial
                    if query.op == "update" and query.payload.get("status") == "published" and query.payload.get("instagram_post_id") == "ig-job-success-888":
                        raise RuntimeError("Database connection lost during post update")
                    return orig_execute()

                query.execute = failing_execute
            return query

        mock_scheduler_inst = MagicMock()
        mock_scheduler_inst.scheduler = MagicMock()

        with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
             patch.object(db, "table", side_effect=failing_table), \
             patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher), \
             patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler_inst), \
             patch("services.post_cleanup.PostCleanupService"):

            try:
                publish_post_job(POST_ID)
            except Exception:
                pass

        # Invariante 1: El post no sigue en 'scheduled'
        post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
        assert post["status"] != "scheduled", (
            f"El post ya se publicó en IG y no debe seguir en 'scheduled'; status actual: {post['status']}"
        )

        # Invariante 2: No se reprograma en APScheduler para evitar llamar a publish_post de nuevo
        mock_scheduler_inst.scheduler.add_job.assert_not_called()

    def test_error_with_response_continues_retrying_as_usual(self):
        """Un error estándar de Instagram (4xx/5xx con respuesta HTTP) sigue reintentando
        con exponential backoff como hasta hoy."""
        db = _make_scheduler_db(post_status="scheduled", retry_count=0)
        publisher = MagicMock()
        publisher.get_publishing_quota.return_value = None
        publisher.publish_post.side_effect = InstagramPublishError("400 Bad Request: Invalid parameter")

        mock_scheduler_inst = MagicMock()
        mock_scheduler_inst.scheduler = MagicMock()

        with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
             patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher), \
             patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler_inst):

            with pytest.raises(Exception):
                publish_post_job(POST_ID)

        # Invariante: Sigue el flujo normal de reintentos
        job = next(j for j in db.store["scheduled_jobs"] if j["post_id"] == POST_ID)
        assert job["status"] == "retrying"
        assert job["retry_count"] == 1
        mock_scheduler_inst.scheduler.add_job.assert_called_once()

    def test_rerunning_job_on_publish_uncertain_post_cancels_without_publishing(self):
        """Re-ejecutar el job sobre un post en 'publish_uncertain' cancela el job
        sin volver a llamar a Instagram (defensa en profundidad)."""
        db = _make_scheduler_db(post_status="publish_uncertain")
        publisher = MagicMock()

        with patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db), \
             patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher):

            publish_post_job(POST_ID)

        # Invariante: Instagram NUNCA se llama
        publisher.publish_post.assert_not_called()

        # Invariante: Job cancelado
        job = next(j for j in db.store["scheduled_jobs"] if j["post_id"] == POST_ID)
        assert job["status"] == "cancelled"

        # Invariante: Post permanece en publish_uncertain
        post = next(p for p in db.store["posts"] if p["id"] == POST_ID)
        assert post["status"] == "publish_uncertain"
