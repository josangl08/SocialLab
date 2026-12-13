"""
Tests adversariales desde spec.md para "Publicar ahora" y "Doble envío".

Spec hermes-studio:
  - Publicar ahora:
    "WHEN el usuario elige «Publicar ahora» en Reacción Rápida o Reciclaje
     THEN la publicación sale en Instagram de inmediato, respetando el límite diario de publicaciones
     AND si la imagen es una foto de Drive, se sube antes de publicar"
  - Doble envío:
    "WHEN el usuario intenta enviar una sesión ya enviada
     THEN no se crean publicaciones duplicadas"

Invariantes críticas:
  1. Un post se publica en Instagram a lo sumo una vez (at most once).
  2. Si el publicador devuelve id de Instagram pero falla la persistencia local (error 500
     inesperado posterior a la llamada a Instagram), la sesión NO debe liberarse a "ready",
     sino quedar como "dispatched" para que un reintento no vuelva a llamar a publish_post.
  3. Errores previos a la llamada a Instagram (4xx, 429 cupo agotado, 502 fallo de Instagram API
     sin publicación) deben seguir liberando la sesión a "ready" para permitir reintentos.

Detectado en revisión, fase 3 undecies.
"""

from typing import Any, Dict, Optional
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse

from models.schemas import User
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from services.hermes.workshops.workshop_service import (
    WorkshopConflict,
    WorkshopInvalid,
    create_session,
    get_session,
)
from services.post_publish_service import PublishedButNotSaved
from services.publisher.instagram_publisher import InstagramPublishError
from tests.test_workshops import WorkshopFakeSupabase, _init_db

USER = User(id="user-1", email="a@b.c")

RAPID_PIECE = {
    "piece": {
        "format": "post",
        "caption": "Gancho adversarial\nCuerpo",
        "angle": "Ángulo de prueba",
    }
}


@pytest.fixture
def db() -> WorkshopFakeSupabase:
    fake = _init_db(1)
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": "user-1",
            "primary_timezone": "Asia/Kuching",
            "long_lived_access_token": "token-123",
            "instagram_business_account_id": "ig-acc-123",
        }
    )
    with (
        patch.object(ws, "get_supabase_admin_client", return_value=fake),
        patch.object(dest, "get_supabase_admin_client", return_value=fake),
    ):
        yield fake


def _session_ready(db: WorkshopFakeSupabase) -> str:
    """Crea una sesión de Reacción Rápida lista en etapa destino."""
    created = create_session(1, "rapid_reaction", {"topic": "Tema"}, "manual")
    for substep in db.store["workshop_substeps"]:
        if str(substep["session_id"]) == str(created["id"]):
            substep.update(status="done", payload=RAPID_PIECE.get(substep["step_key"], {}))
    session = next(s for s in db.store["workshop_sessions"] if s["id"] == created["id"])
    session.update(status="ready", stage="destination")
    return str(created["id"])


def _session_with_media(
    db: WorkshopFakeSupabase,
    media_url: str = "https://cdn.example.com/imagen.jpg",
) -> str:
    """Crea una sesión de Reacción Rápida con su post borrador y media válida."""
    session_id = _session_ready(db)
    try:
        dest.dispatch_session(session_id, "publish_now", USER)
    except dest.WorkshopMediaRequired:
        pass

    assert len(db.store["posts"]) >= 1
    post = db.store["posts"][0]
    post["media_url"] = media_url
    post["user_id"] = USER.id
    post["instagram_account_id"] = 1
    post["status"] = "draft"
    session = next(s for s in db.store["workshop_sessions"] if str(s["id"]) == session_id)
    session["status"] = "ready"
    return session_id


class TestPublishNowAdversarialDoubleSubmit:
    """Tests de no-duplicación y gestión de errores en dispatch_session con publish_now."""

    def test_post_write_failure_after_publish_does_not_release_session_and_prevents_duplicate_publish(
        self, db: WorkshopFakeSupabase
    ):
        """Si el publicador devuelve id pero la escritura del post en base de datos falla
        (500 inesperado posterior a la llamada a Instagram):
        - La sesión NO debe liberarse a 'ready', debe quedar como 'dispatched'.
        - Un reintento de despacho (dest.dispatch_session) falla con 409 (sesión ya enviada)
          y NO vuelve a llamar a publish_post (exactamente 1 publicación en Instagram)."""
        session_id = _session_with_media(db)

        # Simular InstagramPublisher: devuelve ID exitoso
        mock_publisher = MagicMock()
        mock_publisher.get_publishing_quota.return_value = {"quota_usage": 0, "quota_total": 100}
        mock_publisher.publish_post.return_value = {
            "id": "ig-post-created-999",
            "permalink": "https://instagram.com/p/created999",
        }

        # Interceptar el update de posts para simular fallo en base de datos tras la publicación
        orig_table = db.table

        def failing_table(name: str):
            query = orig_table(name)
            if name == "posts":
                orig_execute = query.execute

                def failing_execute():
                    if query.op == "update" and "instagram_post_id" in (query.payload or {}):
                        raise RuntimeError("DB connection dropped while updating post status")
                    return orig_execute()

                query.execute = failing_execute
            return query

        with (
            patch("services.post_publish_service.InstagramPublisher", return_value=mock_publisher),
            patch.object(db, "table", side_effect=failing_table),
        ):
            # 1. Primer intento de despacho: falla la persistencia tras publicar en IG
            with pytest.raises(PublishedButNotSaved):
                dest.dispatch_session(session_id, "publish_now", USER)

            # Verificación del estado de la sesión: NO debe haber vuelto a 'ready'
            session = get_session(session_id)
            assert session["status"] == "dispatched", (
                f"La sesión no debe liberarse a 'ready' tras publicar en IG; estado actual: {session['status']}"
            )

            # 2. Reintento de despacho: debe rechazarlo por 409 (ya enviada)
            with pytest.raises(WorkshopConflict, match="ya se envió"):
                dest.dispatch_session(session_id, "publish_now", USER)

            # Invariante crítica: publish_post se llamó EXACTAMENTE UNA VEZ, nunca se duplicó
            assert mock_publisher.publish_post.call_count == 1

    def test_502_instagram_error_before_publish_releases_session_to_ready(
        self, db: WorkshopFakeSupabase
    ):
        """Si la llamada a Instagram API falla con error de red/502 antes de publicar:
        - La sesión se libera a 'ready' (no se publicó nada).
        - Un segundo intento posterior tras recuperarse la red se ejecuta con éxito."""
        session_id = _session_with_media(db)

        mock_publisher = MagicMock()
        mock_publisher.get_publishing_quota.return_value = {"quota_usage": 0, "quota_total": 100}
        # Primer intento: Instagram API falla con 502
        mock_publisher.publish_post.side_effect = [
            InstagramPublishError("Instagram 502 Bad Gateway"),
            {"id": "ig-post-ok-1", "permalink": "https://instagram.com/p/ok1"},
        ]

        with patch("services.post_publish_service.InstagramPublisher", return_value=mock_publisher):
            with pytest.raises(HTTPException) as exc_info:
                dest.dispatch_session(session_id, "publish_now", USER)
            assert exc_info.value.status_code == 502

            # La sesión debe estar liberada en ready para que el usuario pueda reintentar
            session = get_session(session_id)
            assert session["status"] == "ready"

            # Al reintentar tras la recuperación del servicio externo, tiene éxito
            result = dest.dispatch_session(session_id, "publish_now", USER)
            assert result["status"] == "dispatched"
            assert get_session(session_id)["status"] == "dispatched"
            assert mock_publisher.publish_post.call_count == 2

    def test_429_quota_exceeded_before_publish_releases_session_to_ready(
        self, db: WorkshopFakeSupabase
    ):
        """Si el cupo de publicaciones de Instagram está agotado (429) antes de publicar:
        - No se llama a publish_post.
        - La sesión se libera a 'ready'."""
        session_id = _session_with_media(db)

        mock_publisher = MagicMock()
        mock_publisher.get_publishing_quota.return_value = {"quota_usage": 100, "quota_total": 100}

        with patch("services.post_publish_service.InstagramPublisher", return_value=mock_publisher):
            with pytest.raises(dest.WorkshopQuotaExceeded):
                dest.dispatch_session(session_id, "publish_now", USER)

            session = get_session(session_id)
            assert session["status"] == "ready"
            mock_publisher.publish_post.assert_not_called()

    def test_422_media_required_before_publish_releases_session_to_ready(
        self, db: WorkshopFakeSupabase
    ):
        """Si falta la imagen requerida (422 MEDIA_REQUIRED):
        - No se llama al publicador.
        - La sesión se libera a 'ready'."""
        session_id = _session_ready(db)

        with patch("services.post_publish_service.InstagramPublisher") as mock_pub_cls:
            with pytest.raises(dest.WorkshopMediaRequired):
                dest.dispatch_session(session_id, "publish_now", USER)

            session = get_session(session_id)
            assert session["status"] == "ready"
            mock_pub_cls.assert_not_called()

    def test_400_drive_materialization_error_before_publish_releases_session_to_ready(
        self, db: WorkshopFakeSupabase
    ):
        """Si falla la materialización de foto de Drive (error 400 antes de publicar):
        - No se llama al publicador.
        - La sesión se libera a 'ready'."""
        session_id = _session_with_media(db)
        post = db.store["posts"][0]
        post["media_url"] = None
        post["drive_file_id"] = "drive-fail-123"

        with (
            patch(
                "services.post_media.materialize_drive_media",
                side_effect=ValueError("Formato no soportado"),
            ),
            patch("services.post_publish_service.InstagramPublisher") as mock_pub_cls,
        ):
            with pytest.raises(WorkshopInvalid, match="Formato no soportado"):
                dest.dispatch_session(session_id, "publish_now", USER)

            session = get_session(session_id)
            assert session["status"] == "ready"
            mock_pub_cls.assert_not_called()
