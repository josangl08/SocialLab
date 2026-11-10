"""
Tests adversariales desde spec ("Publicación incierta") para resolver posts en estado incierto.

Decisión del usuario 2026-10-30 (AD-8 Desviaciones):
- Si el usuario confirma "Sí, salió" (published=True) sobre un post publish_uncertain:
  - El post pasa a "published" con publication_date.
  - NO se vuelve a llamar a la API de Instagram.
- Si el usuario confirma "No salió" (published=False):
  - El post pasa a "draft".
  - El post se puede volver a publicar (publish_post_now / Planner no lo bloquean con 409).
- Confirmar un post que no está en publish_uncertain (draft, scheduled, published) → 409 Conflict.
- Confirmar un post perteneciente a otro usuario → 403 o 404.
"""
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from models.schemas import User
from services.post_publish_service import PUBLISH_UNCERTAIN, publish_post_now
from tests.fake_supabase import FakeSupabase

CURRENT_USER = User(id="user-owner-1", email="owner@example.com")
OTHER_USER = User(id="user-other-2", email="other@example.com")


def _make_db(posts=None, accounts=None):
    return FakeSupabase({
        "posts": posts or [],
        "instagram_accounts": accounts or [
            {
                "id": 1,
                "user_id": CURRENT_USER.id,
                "is_active": True,
                "long_lived_access_token": "token-xyz",
                "instagram_business_account_id": "ig-acc-1",
            }
        ],
    })


@pytest.fixture
def client_and_db():
    db = _make_db()

    async def mock_user():
        return CURRENT_USER

    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)

    app.dependency_overrides[get_current_user] = mock_user
    app.dependency_overrides[get_user_supabase_client] = lambda: db

    test_client = TestClient(app)
    try:
        yield test_client, db
    finally:
        for dep, prev in ((get_current_user, prev_user), (get_user_supabase_client, prev_db)):
            if prev is None:
                app.dependency_overrides.pop(dep, None)
            else:
                app.dependency_overrides[dep] = prev


class TestResolveUncertainPost:
    """Verifica la resolución de un post con estado publish_uncertain vía API."""

    def test_resolve_uncertain_as_published_updates_status_without_calling_instagram(
        self, client_and_db
    ):
        """Confirmar 'Sí, salió' (published: true) marca el post como 'published',
        asigna publication_date y NUNCA vuelve a llamar al publicador de Instagram."""
        client, db = client_and_db
        db.store["posts"] = [
            {
                "id": 101,
                "user_id": CURRENT_USER.id,
                "status": PUBLISH_UNCERTAIN,
                "content": "Post con resultado incierto",
                "media_url": "https://cdn.example.com/img.jpg",
                "instagram_account_id": 1,
                "publication_date": None,
            }
        ]

        with patch("services.publisher.instagram_publisher.InstagramPublisher") as mock_pub_cls, \
             patch("services.post_publish_service.InstagramPublisher") as mock_pub_cls_svc:
            response = client.post(
                "/api/posts/101/resolve-uncertain",
                json={"published": True},
            )

            assert response.status_code == 200, (
                f"Debe responder 200 al resolver publicación incierta; got {response.status_code}: {response.text}"
            )
            data = response.json()
            assert data.get("status") == "published" or data.get("success") is True

            # Invariante: post en DB actualizado a published y con publication_date
            post = next(p for p in db.store["posts"] if p["id"] == 101)
            assert post["status"] == "published", (
                f"El post debe quedar en 'published'; status actual: {post['status']}"
            )
            assert post.get("publication_date") is not None, "publication_date debe estar asignada"

            # Invariante crítica: Instagram NUNCA se vuelve a llamar
            mock_pub_cls.assert_not_called()
            mock_pub_cls_svc.assert_not_called()

    def test_resolve_uncertain_as_not_published_reverts_to_draft_and_allows_publishing(
        self, client_and_db
    ):
        """Confirmar 'No salió' (published: false) revierte el post a 'draft',
        y el post queda habilitado para volver a publicarse (sin el 409 de PUBLISH_UNCERTAIN)."""
        client, db = client_and_db
        db.store["posts"] = [
            {
                "id": 102,
                "user_id": CURRENT_USER.id,
                "status": PUBLISH_UNCERTAIN,
                "content": "Post que no salió",
                "media_url": "https://cdn.example.com/img.jpg",
                "instagram_account_id": 1,
                "publication_date": None,
            }
        ]

        with patch("services.publisher.instagram_publisher.InstagramPublisher") as mock_pub_cls, \
             patch("services.post_publish_service.InstagramPublisher") as mock_pub_cls_svc:
            response = client.post(
                "/api/posts/102/resolve-uncertain",
                json={"published": False},
            )

            assert response.status_code == 200, (
                f"Debe responder 200 al marcar no publicado; got {response.status_code}: {response.text}"
            )

            # Invariante: post en DB actualizado a draft
            post = next(p for p in db.store["posts"] if p["id"] == 102)
            assert post["status"] == "draft", (
                f"El post debe revertir a 'draft'; status actual: {post['status']}"
            )

            # Invariante crítica: no se llamó a Instagram durante la resolución
            mock_pub_cls.assert_not_called()
            mock_pub_cls_svc.assert_not_called()

            # Invariante: el post se puede volver a publicar desde publish_post_now
            # Mockeamos publisher para simular publicación exitosa ahora que está en draft
            mock_publisher_instance = MagicMock()
            mock_publisher_instance.get_publishing_quota.return_value = None
            mock_publisher_instance.publish_post.return_value = {
                "id": "ig-retry-success-123",
                "permalink": "https://instagram.com/p/retry123",
            }
            with patch("services.post_publish_service.InstagramPublisher", return_value=mock_publisher_instance):
                # No debe lanzar 409 HTTPException
                result = publish_post_now(102, CURRENT_USER, db)
                assert result.instagram_post_id == "ig-retry-success-123"

    @pytest.mark.parametrize("invalid_status", ["draft", "scheduled", "published", "failed"])
    def test_resolve_uncertain_rejects_non_uncertain_posts_with_409(
        self, client_and_db, invalid_status
    ):
        """Confirmar un post que no está en publish_uncertain devuelve 409 Conflict."""
        client, db = client_and_db
        db.store["posts"] = [
            {
                "id": 103,
                "user_id": CURRENT_USER.id,
                "status": invalid_status,
                "content": f"Post en {invalid_status}",
                "media_url": "https://cdn.example.com/img.jpg",
                "instagram_account_id": 1,
            }
        ]

        response = client.post(
            "/api/posts/103/resolve-uncertain",
            json={"published": True},
        )

        assert response.status_code == 409, (
            f"Resolver un post en estado '{invalid_status}' debe dar 409; got {response.status_code}: {response.text}"
        )
        # El estado original en DB no debe haber cambiado
        post = next(p for p in db.store["posts"] if p["id"] == 103)
        assert post["status"] == invalid_status

    def test_resolve_uncertain_forbidden_for_other_user_post(self, client_and_db):
        """Un usuario no puede resolver la incertidumbre de un post ajeno (403 o 404)."""
        client, db = client_and_db
        db.store["posts"] = [
            {
                "id": 104,
                "user_id": OTHER_USER.id,
                "status": PUBLISH_UNCERTAIN,
                "content": "Post de otro usuario",
                "media_url": "https://cdn.example.com/img.jpg",
                "instagram_account_id": 2,
            }
        ]

        response = client.post(
            "/api/posts/104/resolve-uncertain",
            json={"published": True},
        )

        assert response.status_code in (403, 404), (
            f"Resolver un post ajeno debe responder 403 o 404; got {response.status_code}: {response.text}"
        )
        # Si responde 404 debe ser porque el endpoint no encontró el post del usuario,
        # no porque la ruta no exista en FastAPI
        if response.status_code == 404:
            assert response.json().get("detail") != "Not Found", "La ruta /api/posts/{id}/resolve-uncertain debe existir"

        # El post no debe haberse alterado
        post = next(p for p in db.store["posts"] if p["id"] == 104)
        assert post["status"] == PUBLISH_UNCERTAIN
