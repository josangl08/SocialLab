"""Tests adversariales de la tercera pasada de verify (2026-11-15) de hermes-telegram-fabrica.

Specs:
- telegram-factory-routing › "Fábrica con tema de supergrupo": los avisos llegan a ese tema,
  también al reenviar un día (álbum) y en los recortes propuestos.
- telegram-weekly-card › "Modo fijo con menos días que piezas": la propuesta en la app
  (Revisión) muestra el aviso, que debe quedar en la metadata de la sesión del Editorial.
- carousel-multiphoto › "Carrusel solo con fotos de Drive" / "Lámina sin subir": "Publicar ahora"
  sube las láminas antes de publicar y, si no puede, falla con un error claro sin publicar.
- Regla dura del proyecto: nada de I/O síncrono de base de datos en el event loop
  (`_handle_preview_callback`, `send_proposal_card`).
"""

import copy
import io
import threading
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from PIL import Image

from models.schemas import ContentProposal, User
from services.hermes.workshops.base_workshop import WorkshopContext
from services.hermes.workshops.editorial_workshop import EditorialWorkshop
from services.post_publish_service import publish_post_now
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase, _Query

THREAD_ID = 42
CHAT_ID = -100555


def _tall_jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 1000), (120, 80, 40)).save(buf, format="JPEG")
    return buf.getvalue()


def _callback(data: str, message_id: int, thread_id: Any = THREAD_ID) -> MagicMock:
    message = MagicMock(
        message_id=message_id, chat=MagicMock(id=CHAT_ID), reply_markup={"inline_keyboard": []}
    )
    message.message_thread_id = thread_id
    return MagicMock(data=data, from_user=MagicMock(id=7), message=message)


def _proposal_db(store_cls=FakeSupabase) -> FakeSupabase:
    slots = [
        {"day": "Monday", "post_id": 1, "post_type": "post"},
        {"day": "Tuesday", "post_id": 2, "post_type": "carousel"},
    ]
    return store_cls(
        {
            "instagram_accounts": [
                {"id": 10, "user_id": "usr-10", "telegram_chat_id": str(CHAT_ID)}
            ],
            "posts": [
                {
                    "id": 1,
                    "user_id": "usr-10",
                    "media_url": "https://storage.test/p1.jpg",
                    "content_structure": {},
                },
                {
                    "id": 2,
                    "user_id": "usr-10",
                    "content_format": "carousel",
                    "media_url": "https://storage.test/c0.jpg",
                    "content_structure": {
                        "slides": [
                            {
                                "index": 0,
                                "role": "cover",
                                "media_url": "https://storage.test/c0.jpg",
                            },
                            {
                                "index": 1,
                                "role": "idea",
                                "media_url": "https://storage.test/c1.jpg",
                            },
                        ]
                    },
                },
            ],
            "content_proposals": [
                {
                    "id": "prop-t",
                    "account_id": 10,
                    "week_start": "2026-11-16",
                    "slots": slots,
                    "status": "pending_approval",
                    "telegram_message_id": "500",
                    "album_message_ids": [],
                }
            ],
        }
    )


# ---------------------------------------------------------------------------
# Tema de supergrupo al reenviar un día y en los recortes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reenviar_dia_con_album_desde_un_tema_envia_album_y_control_al_mismo_tema():
    svc = TelegramService()
    sent: List[tuple] = []

    async def fake_request(method, payload, files=None):
        sent.append((method, payload))
        if method == "sendMediaGroup":
            return {"ok": True, "result": [{"message_id": 601}, {"message_id": 602}]}
        return {"ok": True, "result": {"message_id": 603}}

    svc._make_request = fake_request
    db = _proposal_db()

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await svc._handle_preview_callback(_callback("pv:prop-t:1", 500))

    sends = [(m, p) for m, p in sent if m in ("sendMediaGroup", "sendMessage", "sendPhoto")]
    assert [m for m, _ in sends][:2] == ["sendMediaGroup", "sendMessage"]
    assert all(p.get("message_thread_id") == THREAD_ID for _, p in sends)


@pytest.mark.asyncio
async def test_tarjeta_fuera_de_tema_no_anade_message_thread_id():
    """Un mensaje sin tema (chat privado) no debe arrastrar un thread inventado."""
    svc = TelegramService()
    sent: List[tuple] = []

    async def fake_request(method, payload, files=None):
        sent.append((method, payload))
        if method == "sendMediaGroup":
            return {"ok": True, "result": [{"message_id": 601}, {"message_id": 602}]}
        return {"ok": True, "result": {"message_id": 603}}

    svc._make_request = fake_request
    db = _proposal_db()

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await svc._handle_preview_callback(_callback("pv:prop-t:1", 500, thread_id=None))

    sends = [p for m, p in sent if m in ("sendMediaGroup", "sendMessage")]
    assert sends and all("message_thread_id" not in p for p in sends)


@pytest.mark.asyncio
async def test_pulsar_dia_en_tema_pide_el_recorte_en_el_mismo_tema():
    svc = TelegramService()
    svc._make_request = AsyncMock(return_value={"ok": True, "result": {"message_id": 500}})
    svc._render_slot = AsyncMock(
        return_value={
            "caption": "Lunes",
            "photos": ["https://storage.test/p1.jpg"],
            "original": None,
            "originals": [(0, b"original")],
            "format": "post",
            "approved": False,
            "total_slides": 1,
            "keyboard": {"inline_keyboard": []},
        }
    )
    svc._request_feed_crop = AsyncMock()
    db = _proposal_db()

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await svc._handle_preview_callback(_callback("pv:prop-t:0", 500))

    svc._request_feed_crop.assert_awaited_once()
    assert svc._request_feed_crop.await_args.kwargs.get("thread_id") == THREAD_ID


@pytest.mark.asyncio
async def test_send_proposal_card_a_un_tema_pide_el_recorte_en_ese_tema():
    svc = TelegramService()
    svc._make_request = AsyncMock(return_value={"ok": True, "result": {"message_id": 700}})
    svc._render_slot = AsyncMock(
        return_value={
            "caption": "Lunes",
            "photos": ["https://storage.test/p1.jpg"],
            "original": None,
            "originals": [(0, b"original")],
            "format": "post",
            "approved": False,
            "total_slides": 1,
            "keyboard": {"inline_keyboard": []},
        }
    )
    svc._request_feed_crop = AsyncMock()
    db = _proposal_db()
    slots = db.store["content_proposals"][0]["slots"]

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await svc.send_proposal_card(
            str(CHAT_ID), "prop-t", slots, user_id="usr-10", thread_id=THREAD_ID
        )

    assert svc._request_feed_crop.await_args.kwargs.get("thread_id") == THREAD_ID


@pytest.mark.asyncio
async def test_recorte_propuesto_lleva_message_thread_id_y_cae_al_chat_si_el_tema_no_existe():
    svc = TelegramService()
    posts: List[Dict[str, Any]] = []

    async def fake_post(url, data=None, files=None, json=None):
        posts.append(dict(data or {}))
        status = 400 if (data or {}).get("message_thread_id") else 200
        return MagicMock(status_code=status, text="Bad Request: message thread not found")

    client = MagicMock()
    client.post = fake_post

    await svc._request_feed_crop(
        client, str(CHAT_ID), "prop-t", 0, "Lunes", _tall_jpeg(), thread_id=THREAD_ID
    )

    assert posts[0].get("message_thread_id") == THREAD_ID
    assert len(posts) == 2 and "message_thread_id" not in posts[1]


@pytest.mark.asyncio
async def test_deshacer_la_semana_desde_un_tema_de_grupo_reenvia_la_tarjeta_al_grupo_y_al_tema():
    """Spec "Pulsar en un grupo configurado": la acción se aplica en ese destino, no en el chat
    privado de quien pulsa (from_user.id)."""
    from models.schemas import TelegramCallbackQuery

    cq = TelegramCallbackQuery.model_validate(
        {
            "id": "1",
            "data": "proposal:unapprove:prop-t",
            "from": {"id": 7, "is_bot": False, "first_name": "x"},
            "message": {
                "message_id": 500,
                "message_thread_id": THREAD_ID,
                "chat": {"id": CHAT_ID, "type": "supergroup"},
                "date": 1,
            },
        }
    )
    svc = TelegramService()
    sent: List[tuple] = []

    async def fake_request(method, payload, files=None):
        sent.append((method, payload))
        return {"ok": True, "result": {"message_id": 800}}

    svc._make_request = fake_request
    svc._unschedule_post = MagicMock()
    db = _proposal_db()
    db.store["content_proposals"][0]["status"] = "approved"

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.sync_proposal_workshop_session"),
    ):
        await svc._handle_proposal_callback(cq)

    resend = [p for m, p in sent if m in ("sendMessage", "sendPhoto")]
    deletes = [p for m, p in sent if m == "deleteMessage"]
    assert resend and resend[0]["chat_id"] == str(CHAT_ID)
    assert resend[0].get("message_thread_id") == THREAD_ID
    assert deletes and deletes[0]["chat_id"] == str(CHAT_ID)


# ---------------------------------------------------------------------------
# Sin I/O síncrono de base de datos en el event loop
# ---------------------------------------------------------------------------

_LOOP_VIOLATIONS: List[str] = []


class _LoopGuardQuery(_Query):
    def execute(self):
        if threading.current_thread() is threading.main_thread():
            _LOOP_VIOLATIONS.append(f"{self.op} {self.table}")
        return super().execute()


class _LoopGuardFake(FakeSupabase):
    def table(self, name: str) -> _Query:
        return _LoopGuardQuery(self.store, name)


@pytest.mark.asyncio
async def test_pulsar_un_dia_no_bloquea_el_event_loop_con_la_base_de_datos():
    _LOOP_VIOLATIONS.clear()
    svc = TelegramService()

    async def fake_request(method, payload, files=None):
        if method == "sendMediaGroup":
            return {"ok": True, "result": [{"message_id": 601}, {"message_id": 602}]}
        return {"ok": True, "result": {"message_id": 603}}

    svc._make_request = fake_request
    db = _proposal_db(_LoopGuardFake)

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await svc._handle_preview_callback(_callback("pv:prop-t:1", 500))

    assert db.store["content_proposals"][0]["telegram_message_id"] == "603"
    assert _LOOP_VIOLATIONS == []


@pytest.mark.asyncio
async def test_enviar_la_tarjeta_no_bloquea_el_event_loop_con_la_base_de_datos():
    _LOOP_VIOLATIONS.clear()
    svc = TelegramService()
    svc._make_request = AsyncMock(return_value={"ok": True, "result": {"message_id": 700}})
    db = _proposal_db(_LoopGuardFake)
    slots = copy.deepcopy(db.store["content_proposals"][0]["slots"])

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await svc.send_proposal_card(str(CHAT_ID), "prop-t", slots, user_id="usr-10")

    assert db.store["content_proposals"][0]["telegram_message_id"] == "700"
    assert _LOOP_VIOLATIONS == []


# ---------------------------------------------------------------------------
# Aviso de conflicto en la metadata de la sesión (Revisión en la app)
# ---------------------------------------------------------------------------


def _produce_ctx() -> WorkshopContext:
    return WorkshopContext(
        session_id="s1",
        account_id=1,
        account={"default_language": "es"},
        trigger="manual",
        input={},
        metadata={},
        payloads={
            "plan": {"plan_context": {"drive_files": []}},
            "panel": {
                "slots": [
                    {"day": "Jueves", "topic": "A", "panel": {"score": 8.0}},
                    {"day": "Jueves", "topic": "B", "panel": {"score": 7.0}},
                ]
            },
        },
    )


def _produce_db(account_extra: Dict[str, Any]) -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [{"id": 1, "default_language": "es", **account_extra}],
            "content_proposals": [
                {
                    "id": "prop-new",
                    "status": "pending_approval",
                    "slots": [{"day": "Jueves", "post_id": 100}, {"day": "Jueves", "post_id": 101}],
                }
            ],
            "posts": [],
        }
    )


def _produce_result() -> MagicMock:
    res = MagicMock()
    res.proposal_id, res.posts_drafted, res.decision_ids, res.error = "prop-new", 2, [], None
    return res


@pytest.mark.asyncio
async def test_producir_con_modo_fijo_y_menos_dias_que_piezas_guarda_el_aviso_en_la_sesion():
    db = _produce_db({"scheduling_mode": "fixed", "preferred_days": ["Thursday"]})

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.run_session",
            AsyncMock(return_value=_produce_result()),
        ),
    ):
        result = await EditorialWorkshop().step_produce(_produce_ctx())

    warning = result.metadata.get("schedule_conflict_warning")
    assert warning and "conflicto" in warning.lower() and "Jueves" in warning
    assert len(db.store["content_proposals"][0]["slots"]) == 2


@pytest.mark.asyncio
async def test_producir_sin_conflicto_no_deja_aviso_en_la_sesion():
    db = _produce_db({"scheduling_mode": "flexible", "preferred_days": ["Thursday"]})

    with (
        patch(
            "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
            return_value=db,
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.run_session",
            AsyncMock(return_value=_produce_result()),
        ),
    ):
        result = await EditorialWorkshop().step_produce(_produce_ctx())

    assert not result.metadata.get("schedule_conflict_warning")


# ---------------------------------------------------------------------------
# "Publicar ahora" con un carrusel de láminas de Drive
# ---------------------------------------------------------------------------

OWNER = User(id="user-owner-1", email="owner@example.com")


def _publish_db() -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": OWNER.id,
                    "long_lived_access_token": "tok",
                    "instagram_business_account_id": "ig-1",
                }
            ],
            "posts": [
                {
                    "id": 200,
                    "user_id": OWNER.id,
                    "status": "draft",
                    "instagram_account_id": 1,
                    "content": "Carrusel",
                    "content_format": "carousel",
                    "drive_file_id": "f0",
                    "media_url": None,
                    "content_structure": {
                        "slides": [
                            {"index": 0, "role": "photo", "drive_file_id": "f0"},
                            {"index": 1, "role": "photo", "drive_file_id": "f1"},
                        ]
                    },
                }
            ],
        }
    )


def _publisher() -> MagicMock:
    pub = MagicMock()
    pub.get_publishing_quota.return_value = None
    pub.publish_post.return_value = {"id": "ig-200", "permalink": "https://instagram.com/p/200"}
    return pub


def test_publicar_ahora_un_carrusel_de_drive_sube_las_laminas_y_publica_el_album_completo():
    db = _publish_db()
    pub = _publisher()

    def fake_materialize(post):
        row = db.store["posts"][0]
        row["media_url"] = "https://storage.test/s0.jpg"
        row["content_structure"]["slides"][0]["media_url"] = "https://storage.test/s0.jpg"
        row["content_structure"]["slides"][1]["media_url"] = "https://storage.test/s1.jpg"
        return row["media_url"]

    with (
        patch("services.post_media.materialize_drive_media", side_effect=fake_materialize) as mat,
        patch("services.post_publish_service.InstagramPublisher", return_value=pub),
    ):
        result = publish_post_now(200, OWNER, db)

    mat.assert_called_once()
    kwargs = pub.publish_post.call_args.kwargs
    assert kwargs["is_carousel"] is True
    assert kwargs["carousel_children"] == [
        "https://storage.test/s0.jpg",
        "https://storage.test/s1.jpg",
    ]
    assert result.instagram_post_id == "ig-200"


def test_publicar_ahora_si_falla_la_subida_de_una_lamina_no_publica_y_avisa_claro():
    db = _publish_db()
    pub = _publisher()

    with (
        patch("services.post_media.materialize_drive_media", side_effect=ValueError("Drive caído")),
        patch("services.post_publish_service.InstagramPublisher", return_value=pub),
    ):
        with pytest.raises(HTTPException) as exc:
            publish_post_now(200, OWNER, db)

    assert exc.value.status_code == 400
    assert "Drive" in exc.value.detail
    pub.publish_post.assert_not_called()


# ---------------------------------------------------------------------------
# Modelo Pydantic al día con el esquema (migración 048)
# ---------------------------------------------------------------------------


def test_content_proposal_declara_telegram_message_id_y_album_message_ids():
    p = ContentProposal(id="p", account_id="1", week_start="2026-11-16", slots=[])
    assert p.telegram_message_id is None
    assert p.album_message_ids == []
    q = ContentProposal(
        id="p",
        account_id="1",
        week_start="2026-11-16",
        slots=[],
        telegram_message_id="55",
        album_message_ids=[1, 2],
    )
    assert q.album_message_ids == [1, 2]
