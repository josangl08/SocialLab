"""El callback `pv:` recibe el payload real del webhook (modelo pydantic), no un mock."""

import asyncio
from unittest.mock import AsyncMock, patch

from models.schemas import TelegramCallbackQuery
from services.telegram_service import TelegramService


def _callback(data: str, selected: str) -> TelegramCallbackQuery:
    return TelegramCallbackQuery.model_validate(
        {
            "id": "1",
            "data": data,
            "from": {"id": 1, "is_bot": False, "first_name": "x"},
            "message": {
                "message_id": 5,
                "chat": {"id": 1, "type": "private"},
                "date": 1,
                "reply_markup": {
                    "inline_keyboard": [
                        [
                            {"text": "• Mar 24", "callback_data": "pv:p:0"},
                            {"text": "Jue 26", "callback_data": "pv:p:1"},
                        ]
                    ]
                },
            },
        }
    )


def test_message_model_conserva_reply_markup():
    assert (
        _callback("pv:p:1", "0").message.reply_markup["inline_keyboard"][0][0]["text"] == "• Mar 24"
    )


def test_pulsar_el_dia_ya_seleccionado_se_ignora_sin_error():
    svc = object.__new__(TelegramService)
    with patch("services.telegram_service.get_supabase_admin_client") as sb:
        asyncio.run(svc._handle_preview_callback(_callback("pv:p:0", "0")))
    sb.assert_not_called()


def test_pulsar_otro_dia_no_lanza_y_consulta_la_propuesta():
    svc = object.__new__(TelegramService)
    with patch("services.telegram_service.get_supabase_admin_client") as sb:
        sb.return_value.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
        asyncio.run(svc._handle_preview_callback(_callback("pv:p:1", "0")))
    sb.assert_called()


def test_tarjeta_empieza_con_aviso_de_cuantos_dias_hay():
    from datetime import datetime, timezone

    svc = object.__new__(TelegramService)
    slots = [
        {"day": "Tuesday", "theme": "t", "caption": "c", "post_type": "carousel"},
        {"day": "Thursday", "theme": "t", "caption": "c", "post_type": "carousel"},
    ]
    times = {
        0: datetime(2026, 11, 24, 20, 0, tzinfo=timezone.utc),
        1: datetime(2026, 11, 26, 21, 0, tzinfo=timezone.utc),
    }
    view = asyncio.run(
        svc._render_slot(
            None, "p", slots, 0, None, times, {0: (None, "carousel"), 1: (None, "carousel")}
        )
    )
    first = view["caption"].splitlines()[0]
    assert first.startswith("🔔 2 días para revisar") and "pulsa un día" in first
    assert "Propuesta semanal de contenido (24–26 nov)" in view["caption"]
    assert len(view["caption"]) <= 1024
    one = asyncio.run(
        svc._render_slot(None, "p", slots[:1], 0, None, {0: times[0]}, {0: (None, "carousel")})
    )
    assert one["caption"].splitlines()[0] == "🔔 1 día para revisar"
