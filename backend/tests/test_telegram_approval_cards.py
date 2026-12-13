"""Aprobar un día o la propuesta actualiza la tarjeta y deja un único botón para deshacer."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from services.telegram_service import TelegramService


def _svc():
    svc = object.__new__(TelegramService)
    svc._bot_url = lambda m: "https://x/" + m
    return svc


def test_teclado_de_dia_aprobado_solo_navega_y_deshace():
    svc = _svc()
    slots = [{"day": "Tuesday", "post_id": 1}, {"day": "Thursday", "post_id": 2}]
    kb = svc._slot_keyboard_es("p", slots, 0, {}, approved=True)["inline_keyboard"]
    flat = [b["callback_data"] for row in kb for b in row]
    assert flat == ["pv:p:0", "pv:p:1", "slot:p:0:unapprove"]


def test_teclado_normal_no_cambia():
    kb = _svc()._slot_keyboard_es("p", [{"day": "Tuesday"}], 0, {})["inline_keyboard"]
    assert any(b["callback_data"] == "slot:p:0:approve" for row in kb for b in row)


def test_estado_aprobado_depende_del_post():
    sb = MagicMock()
    sb.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        {"status": "scheduled"}
    ]
    assert TelegramService._slot_is_approved(sb, [{"post_id": 1}], 0) is True
    sb.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        {"status": "draft"}
    ]
    assert TelegramService._slot_is_approved(sb, [{"post_id": 1}], 0) is False


def test_deshacer_dia_cancela_y_refresca_la_tarjeta():
    svc = _svc()
    svc._unschedule_post = MagicMock()
    svc._refresh_card = AsyncMock()
    with patch("services.telegram_service.get_supabase_admin_client") as sb:
        sb.return_value.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            {"slots": [{"day": "Tuesday", "post_id": 7}], "account_id": 1}
        ]
        asyncio.run(svc._handle_slot_callback(MagicMock(), "p", 0, "unapprove", "1", 55))
    svc._unschedule_post.assert_called_once()
    assert svc._unschedule_post.call_args.args[1] == 7
    svc._refresh_card.assert_awaited_once()


def test_deshacer_propuesta_solo_si_estaba_aprobada():
    from models.schemas import TelegramCallbackQuery

    cq = TelegramCallbackQuery.model_validate(
        {
            "id": "1",
            "data": "proposal:unapprove:p",
            "from": {"id": 1, "is_bot": False, "first_name": "x"},
            "message": {"message_id": 5, "chat": {"id": 1, "type": "private"}, "date": 1},
        }
    )
    svc = _svc()
    svc._unschedule_post = MagicMock()
    with patch("services.telegram_service.get_supabase_admin_client") as sb:
        sb.return_value.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            {"slots": [{"post_id": 7}], "account_id": 1, "status": "pending_approval"}
        ]
        asyncio.run(svc._handle_proposal_callback(cq))
    svc._unschedule_post.assert_not_called()
