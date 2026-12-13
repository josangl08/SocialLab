"""
Tests adversariales desde specs/carousel-multiphoto/spec.md y design.md (AD-4, AD-5)
para producir y publicar carruseles de forma estricta (2 a 5 fotos; sin degradación).

Escenarios cubiertos:
- supabase_create_post rechaza carrusel sin slides, con 3 láminas de solo texto, con 1 foto y con 6 fotos;
  no inserta nada cuando rechaza, y acepta 2-5 láminas con foto.
- resolve_publish_type lanza ValueError con 0 y 1 imagen y sigue devolviendo carrusel con 2-5.
- "Publicar ahora" (POST /api/posts/{id}/publish) devuelve 4xx con el motivo y nunca llama a Instagram.
- publish_post_job en un carrusel con <2 imágenes marca fallo con motivo visible y no publica.
- Reintento de publish_post_job sobre un carrusel ya publicado sigue siendo idempotente.
"""

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user, get_user_supabase_client
from main import app
from mcp.supabase_server import supabase_create_post
from models.schemas import User
from services.publisher.instagram_publisher import resolve_publish_type
from services.scheduler.post_scheduler import publish_post_job
from tests.fake_supabase import FakeSupabase

OWNER = User(id="user-owner-1", email="owner@example.com")


def _mcp_db():
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": OWNER.id,
                    "humanizer_enabled": False,
                    "banned_phrases": [],
                    "primary_timezone": "Europe/Madrid",
                    "detected_timezone": "Europe/Madrid",
                    "scheduling_mode": "flexible",
                    "preferred_days": [],
                }
            ],
            "posts": [],
        }
    )


# ---------------------------------------------------------------------------
# 1. Validación al producir: supabase_create_post (AD-4)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_structure",
    [
        None,
        {},
        {"slides": []},
        {
            "slides": [
                {"index": 0, "role": "cover", "text": "Lámina 1 sin foto"},
                {"index": 1, "role": "idea", "text": "Lámina 2 sin foto"},
                {"index": 2, "role": "cta", "text": "Lámina 3 sin foto"},
            ]
        },
        {
            "slides": [
                {"index": 0, "role": "cover", "drive_file_id": "drive-1", "text": "Con foto"},
                {"index": 1, "role": "idea", "text": "Solo texto"},
                {"index": 2, "role": "cta", "text": "Solo texto"},
            ]
        },
        {"slides": [{"index": i, "role": "idea", "drive_file_id": f"drive-{i}"} for i in range(6)]},
    ],
)
def test_supabase_create_post_rejects_invalid_carousel_structures(bad_structure):
    """
    Scenarios: Carrusel sin estructura / Láminas sin foto / Más de 5 fotos
    WHEN se intenta crear un carrusel sin slides, con 3 láminas de solo texto, con 1 foto o con 6 fotos
    THEN supabase_create_post rechaza con ValueError claro y no guarda nada en posts.
    """
    db = _mcp_db()
    with (
        patch("mcp.supabase_server.get_supabase_admin_client", return_value=db),
        patch("mcp.supabase_server._humanize_for_account", side_effect=lambda c, _a: c),
    ):
        with pytest.raises(ValueError) as exc_info:
            supabase_create_post(
                instagram_account_id=1,
                caption="Caption de prueba para carrusel",
                content_format="carousel",
                content_structure=bad_structure,
            )

    msg = str(exc_info.value).lower()
    assert "carrusel" in msg
    assert "2" in msg or "5" in msg
    assert db.store["posts"] == [], "Un carrusel rechazado no debe insertarse en BD"


def test_supabase_create_post_accepts_carousel_with_2_to_5_photo_slides():
    """
    Carrusel válido con 2 láminas con foto (drive_file_id o media_url) se guarda correctamente.
    """
    db = _mcp_db()
    valid_structure = {
        "slides": [
            {"index": 0, "role": "cover", "drive_file_id": "drive-0", "text": "Portada"},
            {
                "index": 1,
                "role": "cta",
                "media_url": "https://storage.test/s1.jpg",
                "text": "Cierre",
            },
        ]
    }
    with (
        patch("mcp.supabase_server.get_supabase_admin_client", return_value=db),
        patch("mcp.supabase_server._humanize_for_account", side_effect=lambda c, _a: c),
    ):
        created = supabase_create_post(
            instagram_account_id=1,
            caption="Carrusel válido con dos fotos",
            content_format="carousel",
            drive_file_id="drive-0",
            content_structure=valid_structure,
        )

    assert len(db.store["posts"]) == 1
    assert created["content_format"] == "carousel"
    assert len(created["content_structure"]["slides"]) == 2


# ---------------------------------------------------------------------------
# 2. Publicador estricto: resolve_publish_type (AD-5)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "post_data",
    [
        {
            "content_format": "carousel",
            "post_type": "carousel",
            "media_url": "https://storage.test/cover.jpg",
            "content_structure": None,
        },
        {
            "content_format": "carousel",
            "post_type": "carousel",
            "media_url": "https://storage.test/cover.jpg",
            "content_structure": {
                "slides": [
                    {"index": 0, "text": "Solo texto 1"},
                    {"index": 1, "text": "Solo texto 2"},
                ]
            },
        },
        {
            "content_format": "carousel",
            "post_type": "carousel",
            "media_url": "https://storage.test/cover.jpg",
            "content_structure": {
                "slides": [
                    {"index": 0, "media_url": "https://storage.test/s0.jpg"},
                    {"index": 1, "text": "Solo texto 2"},
                ]
            },
        },
    ],
)
def test_resolve_publish_type_raises_on_carousel_with_less_than_2_images(post_data):
    """
    Scenario: Láminas sin imagen
    WHEN un carrusel llega a resolve_publish_type con 0 o 1 imagen en láminas
    THEN lanza ValueError claro indicando que necesita entre 2 y 5 fotos.
    """
    with pytest.raises(ValueError) as exc_info:
        resolve_publish_type(post_data)

    msg = str(exc_info.value).lower()
    assert "carrusel" in msg
    assert "2" in msg and "5" in msg


def test_resolve_publish_type_publishes_carousel_with_2_to_5_images_in_order():
    """
    Carruseles con 2 y 5 imágenes siguen publicándose como álbum con las URLs en orden.
    """
    for count in (2, 5):
        slides = [{"index": i, "media_url": f"https://storage.test/s{i}.jpg"} for i in range(count)]
        res = resolve_publish_type(
            {
                "content_format": "carousel",
                "media_url": "https://storage.test/s0.jpg",
                "content_structure": {"slides": slides},
            }
        )
        assert res["is_carousel"] is True
        assert res["post_type"] == "FEED"
        assert res["carousel_children"] == [f"https://storage.test/s{i}.jpg" for i in range(count)]


# ---------------------------------------------------------------------------
# 3. "Publicar ahora" devuelve 4xx con el motivo y no llama a Instagram (AD-5)
# ---------------------------------------------------------------------------


def test_publish_now_route_returns_4xx_with_reason_and_never_calls_instagram():
    """
    Scenario: Publicar ahora
    WHEN el usuario pulsa "Publicar ahora" en un carrusel con menos de 2 imágenes
    THEN devuelve 4xx con el motivo, no llama a Instagram y el post no pasa a published.
    """
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 701,
                    "user_id": OWNER.id,
                    "instagram_account_id": 1,
                    "status": "draft",
                    "content": "Carrusel incompleto",
                    "content_format": "carousel",
                    "post_type": "carousel",
                    "media_url": "https://storage.test/cover.jpg",
                    "content_structure": {
                        "slides": [
                            {"index": 0, "media_url": "https://storage.test/s0.jpg"},
                            {"index": 1, "text": "Lámina sin imagen"},
                        ]
                    },
                }
            ],
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": OWNER.id,
                    "is_active": True,
                    "long_lived_access_token": "tok",
                    "instagram_business_account_id": "ig-1",
                }
            ],
        }
    )

    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = lambda: OWNER
    app.dependency_overrides[get_user_supabase_client] = lambda: db

    publisher_mock = MagicMock()
    publisher_mock.get_publishing_quota.return_value = None

    try:
        client = TestClient(app)
        with patch("services.post_publish_service.InstagramPublisher", return_value=publisher_mock):
            response = client.post("/api/posts/701/publish", json={})
    finally:
        if prev_user is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = prev_user
        if prev_db is None:
            app.dependency_overrides.pop(get_user_supabase_client, None)
        else:
            app.dependency_overrides[get_user_supabase_client] = prev_db

    assert 400 <= response.status_code < 500, (
        f"Debe devolver 4xx con el motivo; got {response.status_code}: {response.text}"
    )
    detail = str(response.json().get("detail", "")).lower()
    assert "carrusel" in detail
    assert "2" in detail and "5" in detail
    publisher_mock.publish_post.assert_not_called()
    assert db.store["posts"][0]["status"] == "draft"


# ---------------------------------------------------------------------------
# 4. Job programado: falla con motivo visible y no publica (AD-5)
# ---------------------------------------------------------------------------


def test_publish_post_job_carousel_under_2_images_fails_with_visible_reason_and_no_publish():
    """
    Scenario: Láminas sin imagen (job)
    WHEN llega la hora de un carrusel con menos de 2 láminas con imagen
    THEN la publicación falla sin publicar en Instagram, deja el post en 'failed' (sin estado ambiguo)
         y guarda el motivo visible en scheduled_jobs.error_message.
    """
    post_id = 702
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": post_id,
                    "user_id": OWNER.id,
                    "instagram_account_id": 1,
                    "status": "scheduled",
                    "content": "Carrusel programado inválido",
                    "content_format": "carousel",
                    "post_type": "carousel",
                    "media_url": "https://storage.test/cover.jpg",
                    "content_structure": {
                        "slides": [
                            {"index": 0, "media_url": "https://storage.test/s0.jpg"},
                            {"index": 1, "text": "Solo texto"},
                        ]
                    },
                }
            ],
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": OWNER.id,
                    "is_active": True,
                    "telegram_chat_id": "12345",
                    "drive_folder_id": None,
                }
            ],
            "scheduled_jobs": [
                {
                    "id": 1,
                    "post_id": post_id,
                    "status": "pending",
                    "retry_count": 0,
                    "max_retries": 3,
                    "error_message": None,
                }
            ],
            "content_proposals": [],
        }
    )

    publisher_mock = MagicMock()
    publisher_mock.get_publishing_quota.return_value = None
    mock_scheduler = MagicMock()
    mock_scheduler.scheduler = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher_mock),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=mock_scheduler),
        patch("services.scheduler.post_scheduler._notify_status"),
    ):
        try:
            publish_post_job(post_id)
        except Exception:
            pass

    publisher_mock.publish_post.assert_not_called()
    mock_scheduler.scheduler.add_job.assert_not_called()
    post = db.store["posts"][0]
    job = db.store["scheduled_jobs"][0]
    assert post["status"] == "failed"
    assert job["status"] == "failed"
    err = (job.get("error_message") or "").lower()
    assert "carrusel" in err and "2" in err and "5" in err


def test_publish_post_job_rerun_on_published_carousel_remains_idempotent():
    """
    Scenario: Reintento del trabajo
    WHEN publish_post_job se ejecuta de nuevo sobre un carrusel ya publicado
    THEN no publica duplicado en Instagram y conserva status='published'.
    """
    post_id = 703
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": post_id,
                    "user_id": OWNER.id,
                    "instagram_account_id": 1,
                    "status": "published",
                    "instagram_post_id": "ig-carousel-already-published",
                    "content_format": "carousel",
                    "content": "Ya publicado",
                    "media_url": "https://storage.test/s0.jpg",
                }
            ],
            "instagram_accounts": [{"id": 1, "user_id": OWNER.id, "is_active": True}],
            "scheduled_jobs": [{"id": 1, "post_id": post_id, "status": "completed"}],
        }
    )

    publisher_mock = MagicMock()
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher_mock),
    ):
        publish_post_job(post_id)

    publisher_mock.publish_post.assert_not_called()
    assert db.store["posts"][0]["status"] == "published"
    assert db.store["posts"][0]["instagram_post_id"] == "ig-carousel-already-published"
