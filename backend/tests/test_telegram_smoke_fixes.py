"""Correcciones del smoke de hermes-telegram-fabrica: láminas sin rol interno, rango de un día
y tarjeta del plan en español."""

from datetime import date
from unittest.mock import MagicMock, patch

from services import telegram_review
from services.telegram_service import TelegramService, _structure_lines


def test_laminas_photo_no_muestran_el_rol_interno_ni_quedan_vacias():
    structure = {
        "slides": [
            {"index": 1, "role": "photo", "text": "Mediterráneo activo"},
            {"index": 2, "role": "photo", "text": ""},
            {"index": 3, "role": "cover", "text": "Portada"},
        ]
    }
    lines = _structure_lines("carousel", structure)
    assert lines == ["🖼 Láminas:", "1. Mediterráneo activo", "2. Foto 2", "3. Portada: Portada"]


def test_rango_de_un_solo_dia():
    assert TelegramService._week_range([date(2026, 11, 19), date(2026, 11, 19)]) == "19 nov"
    assert TelegramService._week_range([date(2026, 11, 16), date(2026, 11, 22)]) == "16–22 nov"


def test_plan_info_en_espanol():
    slots = [
        {"day": "Thursday", "topic": "Vibras", "content_type": "carousel", "panel": {"score": 6}}
    ]
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
        {"payload": {"slots": slots}}
    ]
    with patch.object(telegram_review._db, "get_supabase_admin_client", return_value=client):
        info = telegram_review._plan_info("s1")
    assert "Jueves: Vibras (Carrusel)" in info["plan_summary"]
    assert "Thursday" not in info["plan_summary"] and "carousel" not in info["plan_summary"]
