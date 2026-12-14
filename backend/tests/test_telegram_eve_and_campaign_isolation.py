"""
Tests desde spec.md (adversarial-tests) para las correcciones de /opsx-verify (tarea 7.1):
- «Aviso la víspera del Editorial programado»:
  * Editorial programado el martes: el resumen del lunes anuncia la semana que planificará
    el martes (next_planning_week del día del Editorial), no la semana en curso; con el
    Editorial el domingo el texto no cambia; input_preview no cambia.
  * El bloque de la víspera escribe los formatos de la shot_list en español («carrusel»,
    no «carousel»).
- «Fotos que pide la campaña» (aislamiento):
  * current_week_shots no devuelve la campaña aprobada de otra cuenta del mismo mes.
"""

from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from services.hermes.workshops.editorial_input_service import (
    current_week_shots,
    weekly_coverage_for_account,
)
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase


def _ok_post_mock() -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"ok": True}
    return resp


def _eve_db(
    *,
    editorial_day: int,
    campaigns: list | None = None,
) -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": "user-tg-7",
                    "telegram_chat_id": "chat-7",
                    "is_active": True,
                    "primary_timezone": "UTC",
                    "secondary_timezone": None,
                    "detected_timezone": None,
                    "drive_folder_id": "folder-1",
                    "posts_per_week": 5,
                    "content_type_mix": {"post": 2, "carousel": 1, "story": 1, "reel": 1},
                    "studio_autorun": {"editorial_planner": True},
                    "studio_schedule": {
                        "editorial_planner": {"freq": "weekly", "day": editorial_day, "hour": 22}
                    },
                    "telegram_settings": {"briefing": {"enabled": True, "hour": 9}},
                    "briefing_last_sent_at": None,
                }
            ],
            "posts": [],
            "content_proposals": [],
            "monthly_campaigns": campaigns or [],
        }
    )


# ---------------------------------------------------------------------------
# 1. Víspera con Editorial el martes vs el domingo
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_daily_briefing_tuesday_editorial_announces_tuesday_planning_week(mock_post):
    """El lunes 2026-12-14 con Editorial el martes (day=1) debe anunciar la semana del 21 dic.
    (next_planning_week del martes 15) y sus peticiones de semana 3, no la semana del 14 dic.
    El cálculo por defecto de Entrada (today=None) sigue apuntando al 14 dic."""
    mock_post.return_value = _ok_post_mock()
    monday_morning = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
    db = _eve_db(
        editorial_day=1,  # Martes
        campaigns=[
            {
                "id": "camp-dec",
                "account_id": 7,
                "month_date": "2026-12-01",
                "status": "approved",
                "shot_list": {
                    "2": [{"format": "post", "brief": "Petición semana 2 en curso"}],
                    "3": [{"format": "reel", "brief": "Petición semana 3 del martes"}],
                },
            }
        ],
    )
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": f"img-{i}", "name": f"f{i}.jpg", "mimeType": "image/jpeg"} for i in range(4)
    ]

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch(
            "services.hermes.workshops.editorial_input_service.local_today",
            return_value=date(2026, 12, 14),
        ),
        patch("services.telegram_service.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = monday_morning
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        mock_dt.min = datetime.min
        mock_dt.max = datetime.max
        await TelegramService().send_daily_briefing(7, "chat-7")

        # La Entrada del Editorial (input_preview / sin parámetro today) no cambia
        input_cov = weekly_coverage_for_account(db, db.store["instagram_accounts"][0])
        assert input_cov["week_start"] == date(2026, 12, 14)

    mock_post.assert_called_once()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert "semana del 21 dic." in text
    assert "semana del 14 dic." not in text
    assert "Petición semana 3 del martes" in text
    assert "Petición semana 2 en curso" not in text


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_daily_briefing_sunday_editorial_keeps_next_week_text(mock_post):
    """El sábado 2026-12-19 con Editorial el domingo (day=6) sigue anunciando la semana del 21 dic."""
    mock_post.return_value = _ok_post_mock()
    saturday_morning = datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)
    db = _eve_db(
        editorial_day=6,  # Domingo
        campaigns=[
            {
                "id": "camp-dec",
                "account_id": 7,
                "month_date": "2026-12-01",
                "status": "approved",
                "shot_list": {
                    "3": [{"format": "reel", "brief": "Manos montando la mesa"}],
                },
            }
        ],
    )
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": f"img-{i}", "name": f"f{i}.jpg", "mimeType": "image/jpeg"} for i in range(4)
    ]

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch(
            "services.hermes.workshops.editorial_input_service.local_today",
            return_value=date(2026, 12, 19),
        ),
        patch("services.telegram_service.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = saturday_morning
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        mock_dt.min = datetime.min
        mock_dt.max = datetime.max
        await TelegramService().send_daily_briefing(7, "chat-7")

    mock_post.assert_called_once()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert "semana del 21 dic." in text
    assert "Manos montando la mesa" in text


# ---------------------------------------------------------------------------
# 2. Formatos en español en el bloque de la víspera
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_daily_briefing_eve_writes_formats_in_spanish(mock_post):
    """En el bloque de déficit de la víspera, los formatos salen en español minúscula
    («carrusel», no «carousel»), igual que en la tarjeta de campaña."""
    mock_post.return_value = _ok_post_mock()
    saturday_morning = datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)
    db = _eve_db(
        editorial_day=6,
        campaigns=[
            {
                "id": "camp-dec",
                "account_id": 7,
                "month_date": "2026-12-01",
                "status": "approved",
                "shot_list": {
                    "3": [
                        {"format": "carousel", "brief": "Despensa abierta"},
                        {"format": "post", "brief": "Plato principal"},
                        {"format": "story", "brief": "Detalle de vela"},
                        {"format": "reel", "brief": "Manos montando la mesa"},
                    ]
                },
            }
        ],
    )
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": "img-1", "name": "f1.jpg", "mimeType": "image/jpeg"}
    ]

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch(
            "services.hermes.workshops.editorial_input_service.local_today",
            return_value=date(2026, 12, 19),
        ),
        patch("services.telegram_service.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = saturday_morning
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        mock_dt.min = datetime.min
        mock_dt.max = datetime.max
        await TelegramService().send_daily_briefing(7, "chat-7")

    mock_post.assert_called_once()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert "  carrusel — Despensa abierta" in text
    assert "carousel —" not in text
    assert "  post — Plato principal" in text
    assert "  story — Detalle de vela" in text
    assert "  reel — Manos montando la mesa" in text


# ---------------------------------------------------------------------------
# 3. Aislamiento por cuenta en current_week_shots
# ---------------------------------------------------------------------------


def test_current_week_shots_does_not_leak_other_account_approved_campaign():
    """current_week_shots no devuelve la campaña aprobada de otra cuenta del mismo mes."""
    db = FakeSupabase(
        {
            "monthly_campaigns": [
                {
                    "id": "camp-other",
                    "account_id": 99,
                    "month_date": "2026-12-01",
                    "status": "approved",
                    "shot_list": {"3": [{"format": "post", "brief": "Secreto de otra cuenta"}]},
                },
                {
                    "id": "camp-own-pending",
                    "account_id": 7,
                    "month_date": "2026-12-01",
                    "status": "pending_approval",
                    "shot_list": {"3": [{"format": "post", "brief": "Pendiente propia"}]},
                },
            ]
        }
    )

    assert current_week_shots(db, 7, date(2026, 12, 21)) == (None, [])
    assert current_week_shots(db, 8, date(2026, 12, 21)) == (None, [])
    assert current_week_shots(db, 99, date(2026, 12, 21)) == (
        3,
        [{"format": "post", "brief": "Secreto de otra cuenta"}],
    )
