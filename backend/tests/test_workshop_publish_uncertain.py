"""
Tests adversariales desde spec.md para "Publicar ahora" y "Doble envío"
ante resultado incierto en media_publish o PublishedButNotSaved.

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
  2. Si media_publish agota el timeout o se corta la conexión tras enviar (resultado incierto:
     Instagram pudo haber publicado el contenedor), la sesión queda "dispatched", NO vuelve
     a "ready", y reintentar el despacho no vuelve a llamar a publish_post.
  3. Un error con respuesta clara de Instagram (4xx/5xx con payload de error en media_publish)
     sí libera la sesión a "ready" para permitir reintentos legítimos.
  4. Tras un resultado incierto o un PublishedButNotSaved, el post no queda en "draft"
     (no se puede volver a publicar desde el Planner: POST /api/posts/{id}/publish lo rechaza).
  5. Si Instagram devolvió id (PublishedButNotSaved), instagram_post_id queda registrado en
     metadata de la sesión de taller.

Detectado en revisión, fase 3 duodecies.
"""

from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest
import requests
from fastapi import HTTPException

from models.schemas import User
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from services.hermes.workshops.workshop_service import (
    WorkshopConflict,
    create_session,
    get_session,
)
from services.post_publish_service import PublishedButNotSaved, publish_post_now
from services.publisher import instagram_publisher as ig_pub
from services.publisher.instagram_publisher import InstagramPublishError
from tests.test_workshops import WorkshopFakeSupabase, _init_db
from utils.encryption import encrypt_token

USER = User(id="user-1", email="a@b.c")

RAPID_PIECE = {
    "piece": {
        "format": "post",
        "caption": "Gancho adversarial incierto\nCuerpo",
        "angle": "Ángulo incierto",
    }
}


@pytest.fixture
def db() -> WorkshopFakeSupabase:
    fake = _init_db(1)
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": "user-1",
            "primary_timezone": "Asia/Kuching",
            "long_lived_access_token": encrypt_token("token-123"),
            "instagram_business_account_id": "ig-acc-123",
            "login_type": "facebook",
        }
    )
    with (
        patch.object(ws, "get_supabase_admin_client", return_value=fake),
        patch.object(dest, "get_supabase_admin_client", return_value=fake),
        patch.object(ig_pub, "get_supabase_admin_client", return_value=fake),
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


def _mock_requests_for_media_publish(media_publish_side_effect, probe_unavailable=False):
    """Configura mocks de requests para que verify, container creation y status pasen,
    pero media_publish ejecute el side_effect indicado.

    `probe_unavailable`: la sonda posterior al fallo de media_publish (`fields=status_code`)
    no obtiene respuesta (503), así que no hay certeza de si Instagram publicó."""

    def fake_head(url, *args, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.headers = {"Content-Type": "image/jpeg"}
        return resp

    def fake_get(url, *args, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        if probe_unavailable and kwargs.get("params", {}).get("fields") == "status_code":
            resp.status_code = 503
        elif "content_publishing_limit" in url:
            resp.json.return_value = {"data": [{"config": {"quota_total": 100}, "quota_usage": 0}]}
        elif "/media_publish" not in url:
            resp.json.return_value = {"status_code": "FINISHED", "id": "container-123"}
        return resp

    def fake_post(url, *args, **kwargs):
        if url.endswith("/media_publish"):
            if callable(media_publish_side_effect):
                return media_publish_side_effect()
            raise media_publish_side_effect
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"id": "container-123"}
        return resp

    return (
        patch("requests.head", side_effect=fake_head),
        patch("requests.get", side_effect=fake_get),
        patch("requests.post", side_effect=fake_post),
    )


class TestPublishNowAdversarialUncertainResult:
    """Tests de resultado incierto en media_publish y persistencia según spec."""

    def test_publish_post_now_translates_media_publish_timeout_to_published_but_not_saved(
        self, db: WorkshopFakeSupabase
    ):
        """publish_post_now debe traducir un resultado incierto en media_publish
        (timeout tras enviar) como PublishedButNotSaved para que no se libere la sesión."""
        session_id = _session_with_media(db)
        post_id = db.store["posts"][0]["id"]

        timeout_exc = requests.exceptions.Timeout(
            "Read timed out after sending media_publish request"
        )
        p_head, p_get, p_post = _mock_requests_for_media_publish(
            timeout_exc, probe_unavailable=True
        )

        with p_head, p_get, p_post:
            with pytest.raises(PublishedButNotSaved):
                publish_post_now(post_id, USER, db)

    def test_media_publish_timeout_leaves_session_dispatched_and_marks_post(
        self, db: WorkshopFakeSupabase
    ):
        """Si media_publish agota el timeout tras enviar la petición (Instagram pudo haber publicado):
        - La sesión queda como 'dispatched' (NO vuelve a 'ready').
        - Reintentar el despacho lanza WorkshopConflict (409) y no vuelve a llamar a publish_post.
        - El post no queda en 'draft' (queda marcado para que el Planner rechace volver a publicarlo).
        - Llamar a publish_post_now para ese post lo rechaza."""
        session_id = _session_with_media(db)
        post_id = db.store["posts"][0]["id"]

        timeout_exc = requests.exceptions.Timeout(
            "Read timed out after sending media_publish request"
        )
        p_head, p_get, p_post = _mock_requests_for_media_publish(
            timeout_exc, probe_unavailable=True
        )

        with p_head, p_get, p_post:
            # 1. Primer despacho: timeout en media_publish
            with pytest.raises(PublishedButNotSaved):
                dest.dispatch_session(session_id, "publish_now", USER)

            # Invariante: la sesión NO vuelve a 'ready' ante resultado incierto
            session = get_session(session_id)
            assert session["status"] == "dispatched", (
                f"Tras timeout en media_publish la sesión debe quedar 'dispatched' para evitar duplicados; estado: {session['status']}"
            )

            # Invariante: reintentar el despacho no vuelve a llamar a publish_post
            with pytest.raises(WorkshopConflict, match="ya se envió"):
                dest.dispatch_session(session_id, "publish_now", USER)

            # Invariante: el post no queda en 'draft'
            post = next(p for p in db.store["posts"] if p["id"] == post_id)
            assert post["status"] != "draft", (
                f"El post no debe quedar en 'draft' tras resultado incierto; status actual: {post['status']}"
            )

            # Invariante: no se puede volver a publicar desde el Planner (POST /api/posts/{id}/publish rechaza)
            with pytest.raises(HTTPException) as exc_info:
                publish_post_now(post_id, USER, db)
            assert exc_info.value.status_code in (400, 409)

    def test_media_publish_connection_drop_leaves_session_dispatched_and_marks_post(
        self, db: WorkshopFakeSupabase
    ):
        """Si la conexión se corta tras enviar la petición de media_publish (sin respuesta HTTP):
        - La sesión queda 'dispatched'.
        - El post no queda en 'draft'."""
        session_id = _session_with_media(db)
        post_id = db.store["posts"][0]["id"]

        conn_exc = requests.exceptions.ConnectionError(
            "Connection aborted by peer during media_publish"
        )
        p_head, p_get, p_post = _mock_requests_for_media_publish(conn_exc, probe_unavailable=True)

        with p_head, p_get, p_post:
            with pytest.raises(PublishedButNotSaved):
                dest.dispatch_session(session_id, "publish_now", USER)

            session = get_session(session_id)
            assert session["status"] == "dispatched", (
                f"Tras corte de conexión en media_publish la sesión debe quedar 'dispatched'; estado: {session['status']}"
            )

            post = next(p for p in db.store["posts"] if p["id"] == post_id)
            assert post["status"] != "draft", (
                f"El post no debe quedar en 'draft'; status actual: {post['status']}"
            )

            with pytest.raises(HTTPException):
                publish_post_now(post_id, USER, db)

    def test_media_publish_error_with_response_releases_session_to_ready(
        self, db: WorkshopFakeSupabase
    ):
        """Si media_publish devuelve una respuesta HTTP de error (4xx/5xx con payload de Instagram):
        - No es incierto: Instagram rechazó explícitamente la publicación.
        - La sesión SÍ se libera a 'ready' para permitir corrección y reintento.
        - El post permanece en 'draft'.
        - Un segundo intento tras solucionar el error o reintentar tiene éxito."""
        session_id = _session_with_media(db)
        post_id = db.store["posts"][0]["id"]

        # Simular error HTTP 400 devuelto por Instagram
        error_resp = MagicMock()
        error_resp.status_code = 400
        error_resp.json.return_value = {
            "error": {
                "message": "Invalid container ID",
                "type": "OAuthException",
                "code": 100,
            }
        }
        http_error = requests.exceptions.HTTPError("400 Client Error", response=error_resp)

        call_count = 0

        def side_effect():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise http_error
            # Segundo intento: éxito
            ok_resp = MagicMock()
            ok_resp.status_code = 200
            ok_resp.json.return_value = {"id": "ig-post-ok-999"}
            return ok_resp

        p_head, p_get, p_post = _mock_requests_for_media_publish(side_effect)

        with p_head, p_get, p_post:
            with pytest.raises(HTTPException) as exc_info:
                dest.dispatch_session(session_id, "publish_now", USER)
            assert exc_info.value.status_code == 502

            # La sesión sí debe volver a 'ready'
            session = get_session(session_id)
            assert session["status"] == "ready", (
                "Error con respuesta de Instagram debe liberar a ready"
            )

            # El post sigue en draft para poder volver a intentarse
            post = next(p for p in db.store["posts"] if p["id"] == post_id)
            assert post["status"] == "draft"

            # Reintento exitoso
            result = dest.dispatch_session(session_id, "publish_now", USER)
            assert result["status"] == "dispatched"
            assert get_session(session_id)["status"] == "dispatched"

    def test_published_but_not_saved_marks_post_and_saves_instagram_post_id_in_session_metadata(
        self, db: WorkshopFakeSupabase
    ):
        """Si Instagram publica y devuelve id pero falla la persistencia local (PublishedButNotSaved):
        - La sesión queda 'dispatched'.
        - instagram_post_id queda guardado en session['metadata'].
        - El post no queda en 'draft' (se marca best effort para que no se pueda republicar desde Planner).
        - Llamar a publish_post_now para ese post lo rechaza."""
        session_id = _session_with_media(db)
        post_id = db.store["posts"][0]["id"]

        mock_publisher = MagicMock()
        mock_publisher.get_publishing_quota.return_value = {"quota_usage": 0, "quota_total": 100}
        mock_publisher.publish_post.return_value = {
            "id": "ig-post-uncertain-777",
            "permalink": "https://instagram.com/p/777",
        }

        # Simular fallo al actualizar el post en la base de datos tras publicar en IG
        orig_table = db.table

        def failing_table(name: str):
            query = orig_table(name)
            if name == "posts":
                orig_execute = query.execute

                def failing_execute():
                    # Falla el update de status='published' inicial
                    if query.op == "update" and "instagram_post_id" in (query.payload or {}):
                        raise RuntimeError("DB failure saving published post")
                    return orig_execute()

                query.execute = failing_execute
            return query

        with (
            patch("services.post_publish_service.InstagramPublisher", return_value=mock_publisher),
            patch.object(db, "table", side_effect=failing_table),
        ):
            with pytest.raises(PublishedButNotSaved):
                dest.dispatch_session(session_id, "publish_now", USER)

            # Invariante 1: Sesión en dispatched
            session = get_session(session_id)
            assert session["status"] == "dispatched"

            # Invariante 2: instagram_post_id guardado en metadata de la sesión
            session_meta = session.get("metadata") or {}
            assert session_meta.get("instagram_post_id") == "ig-post-uncertain-777", (
                f"instagram_post_id debe guardarse en metadata de la sesión; metadata actual: {session_meta}"
            )

            # Invariante 3: El post no queda en 'draft' (marcado best-effort)
            post = next(p for p in db.store["posts"] if p["id"] == post_id)
            assert post["status"] != "draft", (
                f"El post no debe quedar en 'draft'; status actual: {post['status']}"
            )

            # Invariante 4: Planner no permite republicar
            with pytest.raises(HTTPException):
                publish_post_now(post_id, USER, db)

    def test_planner_publish_rejected_for_non_draft_post(self, db: WorkshopFakeSupabase):
        """Verifica que publish_post_now rechaza directamente cualquier post que no esté en draft,
        evitando republicaciones accidentales desde el Planner."""
        session_id = _session_with_media(db)
        post = db.store["posts"][0]
        post["status"] = "published"  # o cualquier estado no-draft

        with patch("services.post_publish_service.InstagramPublisher") as mock_pub_cls:
            with pytest.raises(HTTPException) as exc_info:
                publish_post_now(post["id"], USER, db)
            assert exc_info.value.status_code == 400
            assert (
                "already published" in exc_info.value.detail.lower()
                or "draft" in exc_info.value.detail.lower()
            )
            mock_pub_cls.assert_not_called()
