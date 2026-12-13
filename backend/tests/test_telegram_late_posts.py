"""Tests adversariales desde spec.md y AD-15 para Telegram con publicaciones pasadas.

Cubren:
- Semana (`proposal:approve:<uuid>`): no aprueba ni programa con pasadas; muestra 4 opciones por cada una
- Día (`slot:<uuid>:<idx>:approve`): no programa si su hora ha pasado; pide decisión
- Publicación suelta (`approve:<post_id>`): no programa ni publica si su hora ha pasado; omitir borra borrador, publicar ahora programa/publica
- Omitir libera foto (`post_id=None`, `image_id=None`) y omitir todas rechaza propuesta y descarta sesión
- Siguiente hueco libre reprograma el borrador al instante y al re-aprobar lo programa
- Publicar ahora marca `slots[i].late_action="publish_now"`, avisa del límite de Instagram si hay >=2, y publica/programa al re-aprobar
- Escribir fecha (`DD/MM HH:MM`) sin Gemini (`run_edit_session` no se llama), en zona de la cuenta; fecha pasada o ilegible no cambia nada y vuelve a pedir
- Todos los `callback_data` <= 64 bytes (incluso con UUID de 36 caracteres)
- Verificación de propiedad del chat
"""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.schemas import TelegramCallbackQuery, TelegramMessage, WorkshopType
from services.telegram_service import TelegramService
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase

PROPOSAL_UUID = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"


def _future(days: int = 3) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


def _past(hours: int = 3) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(microsecond=0).isoformat()


def _ok_resp(message_id: int = 501):
    resp = MagicMock()
    resp.status_code = 200
    resp.text = "{}"
    resp.json.return_value = {"ok": True, "result": {"message_id": message_id}}
    return resp


def _sent_payloads(mock_post) -> list:
    out = []
    for call in mock_post.call_args_list:
        url = str(call.args[0]) if call.args else ""
        if "answerCallbackQuery" in url:
            continue
        payload = call.kwargs.get("json") or call.kwargs.get("data") or {}
        if isinstance(payload, dict):
            parsed = dict(payload)
            if isinstance(parsed.get("reply_markup"), str):
                try:
                    parsed["reply_markup"] = json.loads(parsed["reply_markup"])
                except Exception:
                    pass
            out.append((url, parsed))
    return out


def _all_buttons(sent: list) -> list:
    btns = []
    for _url, payload in sent:
        kb = (payload.get("reply_markup") or {}).get("inline_keyboard") or []
        for row in kb:
            for btn in row:
                btns.append(btn)
    return btns


def _assert_callback_data_under_64(buttons: list) -> None:
    for btn in buttons:
        cb = btn.get("callback_data")
        if cb is not None:
            assert len(cb.encode("utf-8")) <= 64, f"callback_data > 64 bytes: {cb!r}"


def _cb(data: str, chat_id: int = 999) -> TelegramCallbackQuery:
    return TelegramCallbackQuery.model_validate(
        {
            "id": "cb-1",
            "from": {"id": chat_id, "is_bot": False, "first_name": "Test"},
            "message": {
                "message_id": 100,
                "chat": {"id": chat_id, "type": "private"},
                "date": 1700000000,
                "text": "Propuesta semanal",
            },
            "data": data,
        }
    )


def _setup_db(posts=None, slots=None, proposal_status="pending_approval", tz="UTC"):
    posts = posts or []
    slots = slots or []
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": USER_ID,
                    "telegram_chat_id": "999",
                    "primary_timezone": tz,
                    "best_times": ["10:00", "18:00"],
                    "scheduling_mode": "flexible",
                    "preferred_days": [],
                }
            ],
            "content_proposals": [
                {
                    "id": PROPOSAL_UUID,
                    "account_id": 7,
                    "week_start": "2026-12-07",
                    "status": proposal_status,
                    "slots": slots,
                }
            ],
            "posts": posts,
            "workshop_sessions": [
                {
                    "id": "ws-tg-1",
                    "account_id": 7,
                    "workshop_type": WorkshopType.EDITORIAL_PLANNER.value,
                    "status": "review",
                    "stage": "review",
                    "metadata": {"proposal_id": PROPOSAL_UUID},
                }
            ],
            "post_analytics": [],
            "media_assets": [],
        }
    )


# ---------------------------------------------------------------------------
# 1. Semana completa: proposal:approve con pasadas + callbacks <= 64 bytes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_aprobar_semana_con_pasada_pide_decision_sin_aprobar_ni_programar():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(3),
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _future(3),
                "drive_file_id": "d2",
            },
        ],
        slots=[
            {
                "day": "Monday",
                "post_id": 101,
                "image_id": "d1",
                "theme": "Tema pasado",
                "caption": "C1",
            },
            {
                "day": "Thursday",
                "post_id": 102,
                "image_id": "d2",
                "theme": "Tema futuro",
                "caption": "C2",
            },
        ],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}"))

    assert db.store["content_proposals"][0]["status"] == "pending_approval"
    assert all(p["status"] == "draft" for p in db.store["posts"])
    mock_sched_cls.return_value.schedule_post.assert_not_called()

    sent = _sent_payloads(mock_post)
    buttons = _all_buttons(sent)
    _assert_callback_data_under_64(buttons)
    labels = " ".join(b.get("text", "") for b in buttons).lower()
    assert "omitir" in labels
    assert "escribir fecha" in labels
    assert "publicar ahora" in labels
    # Debe incluir un botón de siguiente hueco libre (con fecha o "siguiente hueco")
    assert len(buttons) >= 4


@pytest.mark.asyncio
async def test_telegram_flujo_omitir_luego_reaprobar_borra_borrador_y_libera_foto():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(3),
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _future(3),
                "drive_file_id": "d2",
            },
        ],
        slots=[
            {"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "Pasado", "caption": "C1"},
            {
                "day": "Thursday",
                "post_id": 102,
                "image_id": "d2",
                "theme": "Futuro",
                "caption": "C2",
            },
        ],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}"))
        buttons = _all_buttons(_sent_payloads(mock_post))
        skip_cb = next((b["callback_data"] for b in buttons if "omitir" in b["text"].lower()), None)
        assert skip_cb is not None, f"Falta botón Omitir; recibidos: {buttons}"

        await svc.handle_callback_query(_cb(skip_cb))

        # Omitir se aplica al momento: borrador fuera e image_id a None
        assert [p["id"] for p in db.store["posts"]] == [102]
        assert db.store["content_proposals"][0]["slots"][0]["post_id"] is None
        assert db.store["content_proposals"][0]["slots"][0]["image_id"] is None
        assert db.store["content_proposals"][0]["status"] == "pending_approval"

        # Volver a pulsar Aprobar semana programa el futuro
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}"))

    assert db.store["content_proposals"][0]["status"] == "approved"
    assert db.store["posts"][0]["status"] == "scheduled"
    mock_sched_cls.return_value.schedule_post.assert_called_once()


@pytest.mark.asyncio
async def test_telegram_siguiente_hueco_y_publicar_ahora_con_aviso_de_limite_y_reaprobacion():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(4),
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d2",
            },
            {
                "id": 103,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(1),
                "drive_file_id": "d3",
            },
        ],
        slots=[
            {"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"},
            {"day": "Tuesday", "post_id": 102, "image_id": "d2", "theme": "T2", "caption": "C2"},
            {"day": "Wednesday", "post_id": 103, "image_id": "d3", "theme": "T3", "caption": "C3"},
        ],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}"))
        buttons = _all_buttons(_sent_payloads(mock_post))
        _assert_callback_data_under_64(buttons)

        now_btns = [b["callback_data"] for b in buttons if "publicar ahora" in b["text"].lower()]
        next_btns = [
            b["callback_data"]
            for b in buttons
            if not any(
                k in b["text"].lower()
                for k in ("omitir", "escribir fecha", "publicar ahora", "aprobar")
            )
        ]
        assert len(now_btns) == 3
        assert len(next_btns) == 3

        # 101 -> siguiente hueco; 102 y 103 -> publicar ahora (2 => debe avisar del límite de 100)
        await svc.handle_callback_query(_cb(next_btns[0]))
        p101_dt = datetime.fromisoformat(
            str(db.store["posts"][0]["scheduled_at"]).replace("Z", "+00:00")
        )
        assert p101_dt > datetime.now(timezone.utc) + timedelta(minutes=5)
        mock_sched_cls.return_value.schedule_post.assert_not_called()

        mock_post.reset_mock()
        await svc.handle_callback_query(_cb(now_btns[1]))
        await svc.handle_callback_query(_cb(now_btns[2]))

        assert db.store["content_proposals"][0]["slots"][1].get("late_action") == "publish_now"
        assert db.store["content_proposals"][0]["slots"][2].get("late_action") == "publish_now"
        sent_after_now = _sent_payloads(mock_post)
        texts_after_now = " ".join(p.get("text", "") for _u, p in sent_after_now).lower()
        assert "100" in texts_after_now or "límite" in texts_after_now

        # Re-aprobar aprueba y programa los 3
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}"))

    assert db.store["content_proposals"][0]["status"] == "approved"
    assert mock_sched_cls.return_value.schedule_post.call_count == 3


# ---------------------------------------------------------------------------
# 2. Fecha manual DD/MM HH:MM sin Gemini + rechazo de fecha pasada o ilegible
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_fecha_manual_sin_gemini_en_zona_cuenta_y_rechaza_invalida():
    db = _setup_db(
        tz="Asia/Kuching",  # UTC+8
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(3),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )
    svc = TelegramService()

    future_local = datetime.now(timezone.utc) + timedelta(days=5, hours=8)
    valid_str = future_local.strftime("%d/%m %H:%M")

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.run_edit_session", new_callable=AsyncMock) as mock_gemini,
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}"))
        buttons = _all_buttons(_sent_payloads(mock_post))
        manual_cb = next(
            (b["callback_data"] for b in buttons if "escribir fecha" in b["text"].lower()), None
        )
        assert manual_cb is not None, f"Falta botón Escribir fecha; recibidos: {buttons}"

        mock_post.reset_mock()
        await svc.handle_callback_query(_cb(manual_cb))
        prompt_msgs = _sent_payloads(mock_post)
        assert prompt_msgs, "Debe pedir la fecha al usuario"
        prompt_text = prompt_msgs[-1][1].get("text", "")
        assert "#timeedit_" not in prompt_text  # etiqueta propia, distinta de #timeedit_

        # 1) Texto ilegible -> no cambia fecha y vuelve a pedir
        old_ts = db.store["posts"][0]["scheduled_at"]
        mock_post.reset_mock()
        await svc.handle_message(
            TelegramMessage.model_validate(
                {
                    "message_id": 201,
                    "chat": {"id": 999, "type": "private"},
                    "date": 1700000100,
                    "text": "el próximo año quizá",
                    "reply_to_message": {
                        "message_id": 200,
                        "chat": {"id": 999, "type": "private"},
                        "date": 1700000050,
                        "text": prompt_text,
                    },
                }
            )
        )
        assert db.store["posts"][0]["scheduled_at"] == old_ts
        mock_gemini.assert_not_called()
        assert any(
            "DD/MM" in (p.get("text") or "") or "fecha" in (p.get("text") or "").lower()
            for _u, p in _sent_payloads(mock_post)
        )

        # 2) Fecha pasada -> no cambia fecha
        past_local = (
            datetime.now(timezone.utc) + timedelta(hours=8) - timedelta(hours=2)
        ).strftime("%d/%m %H:%M")
        await svc.handle_message(
            TelegramMessage.model_validate(
                {
                    "message_id": 202,
                    "chat": {"id": 999, "type": "private"},
                    "date": 1700000200,
                    "text": past_local,
                    "reply_to_message": {
                        "message_id": 200,
                        "chat": {"id": 999, "type": "private"},
                        "date": 1700000050,
                        "text": prompt_text,
                    },
                }
            )
        )
        assert db.store["posts"][0]["scheduled_at"] == old_ts
        mock_gemini.assert_not_called()

        # 3) Fecha válida DD/MM HH:MM en UTC+8 -> convierte a UTC sin llamar a Gemini
        await svc.handle_message(
            TelegramMessage.model_validate(
                {
                    "message_id": 203,
                    "chat": {"id": 999, "type": "private"},
                    "date": 1700000300,
                    "text": valid_str,
                    "reply_to_message": {
                        "message_id": 200,
                        "chat": {"id": 999, "type": "private"},
                        "date": 1700000050,
                        "text": prompt_text,
                    },
                }
            )
        )
        mock_gemini.assert_not_called()
        updated_dt = datetime.fromisoformat(
            str(db.store["posts"][0]["scheduled_at"]).replace("Z", "+00:00")
        )
        # UTC+8 -> hora UTC es -8 respecto a future_local
        expected_utc = (future_local - timedelta(hours=8)).replace(second=0, microsecond=0)
        assert abs((updated_dt - expected_utc).total_seconds()) < 120


# ---------------------------------------------------------------------------
# 3. Omitir todas en Telegram rechaza propuesta y descarta sesión
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_omitir_todas_rechaza_propuesta_y_descarta_sesion():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}"))
        skip_cb = next(
            (
                b["callback_data"]
                for b in _all_buttons(_sent_payloads(mock_post))
                if "omitir" in b["text"].lower()
            ),
            None,
        )
        assert skip_cb is not None
        await svc.handle_callback_query(_cb(skip_cb))
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}"))

    assert db.store["content_proposals"][0]["status"] == "rejected"
    assert db.store["workshop_sessions"][0]["status"] == "discarded"
    mock_sched_cls.return_value.schedule_post.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Aprobar día (`slot:<uuid>:0:approve`) con hora pasada
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_aprobar_dia_pasado_pide_decision_y_publicar_ahora_desbloquea():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb(f"slot:{PROPOSAL_UUID}:0:approve"))
        assert db.store["posts"][0]["status"] == "draft"
        mock_sched_cls.return_value.schedule_post.assert_not_called()

        buttons = _all_buttons(_sent_payloads(mock_post))
        _assert_callback_data_under_64(buttons)
        now_cb = next(b["callback_data"] for b in buttons if "publicar ahora" in b["text"].lower())
        await svc.handle_callback_query(_cb(now_cb))

        # Volver a aprobar el día tras marcar publish_now sí lo programa para ahora
        await svc.handle_callback_query(_cb(f"slot:{PROPOSAL_UUID}:0:approve"))

    assert db.store["posts"][0]["status"] == "scheduled"
    mock_sched_cls.return_value.schedule_post.assert_called_once()


# ---------------------------------------------------------------------------
# 5. Publicación suelta (`approve:<post_id>`) con hora pasada
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_aprobar_publicacion_suelta_pasada_no_programa_y_ofrece_opciones():
    db = _setup_db(
        posts=[
            {
                "id": 77,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "media_url": "https://cdn/1.jpg",
                "content": "Post suelto",
            }
        ],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch("services.scheduler.post_scheduler.PostScheduler", mock_sched_cls),
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb("approve:77"))

        assert db.store["posts"][0]["status"] == "draft"
        mock_sched_cls.return_value.schedule_post.assert_not_called()

        buttons = _all_buttons(_sent_payloads(mock_post))
        _assert_callback_data_under_64(buttons)
        labels = " ".join(b.get("text", "") for b in buttons).lower()
        assert "omitir" in labels
        assert "escribir fecha" in labels
        assert "publicar ahora" in labels

        # Publicar ahora en publicación suelta la programa directamente
        now_cb = next(b["callback_data"] for b in buttons if "publicar ahora" in b["text"].lower())
        await svc.handle_callback_query(_cb(now_cb))

    assert db.store["posts"][0]["status"] == "scheduled"
    mock_sched_cls.return_value.schedule_post.assert_called_once()


@pytest.mark.asyncio
async def test_telegram_publicacion_suelta_omitir_borra_borrador():
    db = _setup_db(
        posts=[
            {
                "id": 77,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "media_url": "https://cdn/1.jpg",
                "content": "Post suelto",
            }
        ],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.destination_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler") as mock_sched_cls,
        patch(
            "httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()
        ) as mock_post,
    ):
        await svc.handle_callback_query(_cb("approve:77"))
        skip_cb = next(
            (
                b["callback_data"]
                for b in _all_buttons(_sent_payloads(mock_post))
                if "omitir" in b["text"].lower()
            ),
            None,
        )
        assert skip_cb is not None
        await svc.handle_callback_query(_cb(skip_cb))

    assert db.store["posts"] == []
    mock_sched_cls.return_value.schedule_post.assert_not_called()


# ---------------------------------------------------------------------------
# 6. Seguridad: chat no autorizado no puede decidir publicaciones pasadas
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_telegram_chat_ajeno_no_puede_decidir_ni_reprogramar_publicacion_pasada():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )
    svc = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=_ok_resp()),
    ):
        await svc.handle_callback_query(_cb(f"proposal:approve:{PROPOSAL_UUID}", chat_id=12345))

    assert len(db.store["posts"]) == 1
    assert db.store["content_proposals"][0]["status"] == "pending_approval"
