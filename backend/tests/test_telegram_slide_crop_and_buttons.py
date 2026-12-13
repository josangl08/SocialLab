"""Telegram: recorte por lámina, hora en los botones de día y pulsaciones repetidas de `pv:`.

Spec (telegram-weekly-card, Ajuste del smoke 2026-11-14):
- Los callbacks de recorte llevan la lámina al final: `slot:<id>:<i>:crop_view:<anchor>:<lámina>`;
  sin lámina (mensajes viejos) = portada (0). Caben en 64 bytes con carruseles de hasta 5 láminas.
- `_parse_crop_action(action) -> (nombre, anchor, lámina)`.
- Los botones de día muestran la hora ("Jue 19 · 20:00") y van en filas de como mucho 3.
- Pulsar el mismo día varias veces mientras se prepara no reenvía el día (una sola ejecución) y el
  callback se responde con el texto "Cargando…".
"""

import asyncio
import os
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.schemas import TelegramCallbackQuery
from services.telegram_service import TelegramService

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "mock-bot-token")
PID = "9f0c1e52-3a7b-4d1e-8c55-0123456789ab"


@pytest.mark.parametrize(
    "action,expected",
    [
        ("crop_view:75:2", ("crop_view", 75, 2)),
        ("crop_ok:50:4", ("crop_ok", 50, 4)),
        ("crop_manual::3", ("crop_manual", 50, 3)),
        ("crop_ok:50", ("crop_ok", 50, 0)),  # mensaje antiguo: portada
        ("crop_manual", ("crop_manual", 50, 0)),  # mensaje antiguo: portada
    ],
)
def test_parse_crop_action(action, expected):
    assert TelegramService._parse_crop_action(action) == expected


@pytest.mark.parametrize("slide", [0, 1, 4])
def test_crop_keyboard_incluye_la_lamina_y_cabe_en_64_bytes(slide):
    kb = TelegramService._crop_keyboard(PID, 12, 100, False, slide)
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert datas and all(len(d.encode()) <= 64 for d in datas)
    assert all(d.endswith(f":{slide}") for d in datas)


def test_botones_de_dia_con_hora_y_filas_de_tres():
    service = TelegramService()
    slots = [{"day": "Thursday"} for _ in range(5)]
    local = {i: datetime(2026, 11, 19, 20 + (i % 3), 0) for i in range(5)}
    kb = service._slot_keyboard_es(PID, slots, 1, local)
    day_rows = [r for r in kb["inline_keyboard"] if r and r[0]["callback_data"].startswith("pv:")]
    labels = [b["text"] for r in day_rows for b in r]
    assert labels[0] == "Jue 19 · 20:00"
    assert labels[1] == "• Jue 19 · 21:00"
    assert all(len(r) <= 3 for r in day_rows)


@pytest.mark.asyncio
async def test_pv_repetido_no_reenvia_y_responde_cargando():
    service = TelegramService()
    update = {
        "id": "cb1",
        "from": {"id": 1, "is_bot": False, "first_name": "u"},
        "message": {"message_id": 5, "chat": {"id": 42, "type": "private"}, "date": 1},
        "data": f"pv:{PID}:1",
    }
    calls = AsyncMock(side_effect=lambda *_: asyncio.sleep(0.05))
    posts = []

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, **kw):
            posts.append((url, json))
            return MagicMock(status_code=200)

    with (
        patch("services.telegram_service.httpx.AsyncClient", return_value=_Client()),
        patch.object(service, "_verify_proposal_owner", AsyncMock(return_value=True)),
        patch.object(service, "_handle_preview_callback", calls),
    ):
        q1, q2, q3 = (TelegramCallbackQuery(**update) for _ in range(3))
        await asyncio.gather(*(service.handle_callback_query(q) for q in (q1, q2, q3)))

    assert calls.await_count == 1
    answers = [j for u, j in posts if u.endswith("answerCallbackQuery")]
    assert answers and all("Cargando" in (j.get("text") or "") for j in answers)
