"""
Tests desde spec («Aviso», «Revisar en el chat», «Editorial por Telegram») con adversarial-tests
en backend/tests/test_telegram_review_line.py, pasando por la línea
(workshop_service._pause / _finish con fake_supabase, envío a Telegram simulado):

Casos verificados:
(a) Editorial manual parado en `panel` con modo `review` o `notify`:
    - Con modo `review`: un mensaje con enlace `?workshop=editorial_planner&station=fabrication&session=<id>`,
      sin teclado y sin «Elige un ángulo».
    - Con modo `notify`: un mensaje con enlace `?workshop=editorial_planner&station=fabrication&session=<id>`,
      sin teclado y sin «Elige un ángulo».
(b) Editorial al llegar a `review` con propuesta:
    - Con modo `review`: `send_proposal_card` una sola vez con su `proposal_id` y slots,
      y ninguna tarjeta genérica «Revisión pendiente».
    - Con modo `notify`: un mensaje con enlace a `station=review`, sin tarjeta de propuesta ni genérica.
    - Con modo `none`: ningún mensaje ni tarjeta enviado.
    - Sin chat vinculado: nada enviado.
(c) `run_agent` (Editorial programado):
    - Con modo `review`: envía en total un solo mensaje a Telegram (la tarjeta de propuesta,
      sin envío duplicado por la línea y el runner).
(d) Reacción Rápida parada en `panel` y talleres en `review`:
    - Reacción Rápida parada en `panel`: botones 1–3 y enlace a la app.
    - Reacción Rápida en `review`: botones Aprobar, Comentar y enlace `station=review&session=<id>`.
    - Stories en `review`: botones Aprobar, Comentar y enlace `station=review&session=<id>`.
    - Reciclaje en `review`: botones Aprobar, Comentar y enlace `station=review&session=<id>`.
(e) Anti-duplicación / idempotencia:
    - Repetir `_pause` en el mismo paso no reenvía.
    - Repetir `_finish` en `review` no reenvía.
    - Re-ejecutar el runner / job para la sesión notificada no reenvía.
(f) Nombres de fábrica en español:
    - Ningún texto contiene la clave interna (`rapid_reaction`, `editorial_planner`, `daily_stories`,
      `repurposing_evergreen`, `radar_intelligence`), sino su nombre en español
      («Editorial», «Reacción Rápida», «Stories Diarias», «Reciclaje», «Radar»).
"""

import asyncio
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

import database.supabase_client as dsc
from services import agent_service as ags
from services.hermes.workshops import get_workshop
from services.hermes.workshops import workshop_service as ws
from tests.test_workshops import WorkshopFakeSupabase, _init_db


class TelegramRecorder:
    """Registra llamadas salientes de Telegram simuladas."""

    def __init__(self) -> None:
        self.sent_messages: List[Dict[str, Any]] = []
        self.proposal_cards: List[Dict[str, Any]] = []

    async def fake_send(
        self,
        chat_id: str,
        text: str,
        keyboard: Optional[List[List[Dict[str, str]]]] = None,
        **extra: Any,
    ) -> bool:
        self.sent_messages.append(
            {"chat_id": str(chat_id), "text": text, "keyboard": keyboard, "extra": extra}
        )
        return True

    async def fake_send_proposal_card(
        self,
        chat_id: str,
        proposal_id: Any,
        slots: list,
        user_id: Optional[str] = None,
        strategy_url: Optional[str] = None,
    ) -> None:
        self.proposal_cards.append(
            {
                "chat_id": str(chat_id),
                "proposal_id": str(proposal_id),
                "slots": slots,
                "user_id": user_id,
                "strategy_url": strategy_url,
            }
        )


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> WorkshopFakeSupabase:
    db = _init_db(account_id=1, posts=[], studio_autorun={})
    account = db.store["instagram_accounts"][0]
    account.update(
        {
            "user_id": "user-uuid-1",
            "telegram_chat_id": "chat-9999",
            "telegram_settings": {
                "review_mode": {
                    "editorial_planner": "review",
                    "rapid_reaction": "review",
                    "daily_stories": "review",
                    "repurposing_evergreen": "review",
                    "radar_intelligence": "none",
                }
            },
        }
    )
    monkeypatch.setattr(dsc, "_supabase_admin_client", db)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "mock-bot-token")
    monkeypatch.setenv("FRONTEND_URL", "https://app.sociallab.com")
    return db


@pytest.fixture
def telegram_recorder(monkeypatch: pytest.MonkeyPatch) -> TelegramRecorder:
    rec = TelegramRecorder()
    monkeypatch.setattr("services.telegram_review._send", rec.fake_send)
    monkeypatch.setattr(
        "services.telegram_service.TelegramService.send_proposal_card",
        rec.fake_send_proposal_card,
    )
    return rec


def _create_line_session(
    fake_db: WorkshopFakeSupabase,
    workshop_type: str,
    trigger: str = "manual",
    status: str = "running",
    stage: str = "fabrication",
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    session_id = str(uuid4())
    session_row = {
        "id": session_id,
        "account_id": 1,
        "workshop_type": workshop_type,
        "trigger": trigger,
        "status": status,
        "stage": stage,
        "metadata": metadata or {},
        "input": {"topic": "Tema test"},
        "queue_position": None,
    }
    fake_db.store["workshop_sessions"].append(session_row)
    return session_row


def _create_substep(
    fake_db: WorkshopFakeSupabase,
    session_id: str,
    step_key: str,
    position: int = 1,
    status: str = "pending",
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    substep_row = {
        "id": len(fake_db.store["workshop_substeps"]) + 1,
        "session_id": session_id,
        "step_key": step_key,
        "position": position,
        "status": status,
        "payload": payload or {},
        "decision_ids": [],
    }
    fake_db.store["workshop_substeps"].append(substep_row)
    return substep_row


def _create_proposal(
    fake_db: WorkshopFakeSupabase,
    proposal_id: str = "prop-editorial-1",
    slots: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    if slots is None:
        slots = [
            {"day": "Lunes", "post_type": "post", "theme": "Novedad", "caption": "Caption lunes"},
            {
                "day": "Miércoles",
                "post_type": "reel",
                "theme": "Consejo",
                "caption": "Caption miércoles",
            },
        ]
    prop = {
        "id": proposal_id,
        "account_id": 1,
        "status": "pending_approval",
        "slots": slots,
        "created_at": "2026-11-09T10:00:00Z",
    }
    fake_db.store["content_proposals"].append(prop)
    return prop


# ==============================================================================
# (a) Editorial manual parado en `panel` con modo review o notify
# ==============================================================================


@pytest.mark.asyncio
async def test_editorial_manual_paused_at_panel_mode_review(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (a) Editorial manual parado en panel con modo review:
    → un mensaje con enlace ?workshop=editorial_planner&station=fabrication&session=<id>,
      con el botón «Aprobar plan ✅» (ws:appr:<id>) y sin «Elige un ángulo».
    """
    session = _create_line_session(fake_db, "editorial_planner", trigger="manual", status="running")
    substep_panel = _create_substep(
        fake_db,
        session["id"],
        "panel",
        position=2,
        status="pending",
        payload={"slots": [{"day": "Lunes"}]},
    )
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["editorial_planner"] = "review"

    await ws._pause(session, substep_panel, "Revisa el plan de la semana")

    assert len(telegram_recorder.proposal_cards) == 0
    assert len(telegram_recorder.sent_messages) == 1
    msg = telegram_recorder.sent_messages[0]

    # Enlace a la fase de Fabricación
    expected_link = f"?workshop=editorial_planner&station=fabrication&session={session['id']}"
    assert expected_link in msg["text"], (
        f"Expected '{expected_link}' in message text: {msg['text']}"
    )

    # Botón de aprobar el plan (AD-7) y sin «Elige un ángulo»
    buttons = [b for row in (msg.get("keyboard") or []) for b in row]
    assert [b["callback_data"] for b in buttons] == [f"ws:appr:{session['id']}"]
    assert "Aprobar plan" in buttons[0]["text"]
    assert "Elige un ángulo" not in msg["text"]
    assert "ángulo" not in msg["text"].lower()

    # (f) Nombre de la fábrica en español
    assert "Editorial" in msg["text"]
    text_without_url = msg["text"].replace("?workshop=editorial_planner", "")
    assert "editorial_planner" not in text_without_url


@pytest.mark.asyncio
async def test_editorial_manual_paused_at_panel_mode_notify(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (a) Editorial manual parado en panel con modo notify:
    → un mensaje con enlace ?workshop=editorial_planner&station=fabrication&session=<id>,
      con el botón «Aprobar plan ✅» (ws:appr:<id>) y sin «Elige un ángulo».
    """
    session = _create_line_session(fake_db, "editorial_planner", trigger="manual", status="running")
    substep_panel = _create_substep(
        fake_db,
        session["id"],
        "panel",
        position=2,
        status="pending",
        payload={"slots": [{"day": "Lunes"}]},
    )
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["editorial_planner"] = "notify"

    await ws._pause(session, substep_panel, "Revisa el plan de la semana")

    assert len(telegram_recorder.proposal_cards) == 0
    assert len(telegram_recorder.sent_messages) == 1
    msg = telegram_recorder.sent_messages[0]

    expected_link = f"?workshop=editorial_planner&station=fabrication&session={session['id']}"
    assert expected_link in msg["text"]
    assert msg.get("keyboard") is None or msg.get("keyboard") == []
    assert "Elige un ángulo" not in msg["text"]
    assert "ángulo" not in msg["text"].lower()
    assert "Editorial" in msg["text"]
    text_without_url = msg["text"].replace("?workshop=editorial_planner", "")
    assert "editorial_planner" not in text_without_url


# ==============================================================================
# (b) Editorial al llegar a `review` con propuesta
# ==============================================================================


@pytest.mark.asyncio
async def test_editorial_at_review_with_proposal_mode_review_sends_proposal_card_once(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (b) Editorial al llegar a review con propuesta y modo review:
    → send_proposal_card una sola vez con su proposal_id y slots y ninguna tarjeta
      genérica «Revisión pendiente».
    """
    session = _create_line_session(
        fake_db,
        "editorial_planner",
        trigger="manual",
        status="running",
        metadata={"proposal_id": "prop-editorial-1"},
    )
    proposal = _create_proposal(fake_db, "prop-editorial-1")
    substeps = [
        _create_substep(fake_db, session["id"], "plan", 1, "done", {"slots": proposal["slots"]}),
        _create_substep(
            fake_db,
            session["id"],
            "produce",
            2,
            "done",
            {"proposal_id": "prop-editorial-1", "posts_drafted": 2},
        ),
        _create_substep(fake_db, session["id"], "control", 3, "done", {}),
    ]
    workshop = get_workshop("editorial_planner")
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["editorial_planner"] = "review"

    await ws._finish(workshop, session, account, substeps)

    # Debe llamar a send_proposal_card exactamente una vez con su proposal_id y slots
    assert len(telegram_recorder.proposal_cards) == 1, (
        f"Expected exactly 1 proposal card sent, got {len(telegram_recorder.proposal_cards)}"
    )
    card = telegram_recorder.proposal_cards[0]
    assert card["proposal_id"] == "prop-editorial-1"
    assert card["slots"] == proposal["slots"]

    # Ninguna tarjeta genérica «Revisión pendiente»
    assert not any(
        "Revisión pendiente" in m.get("text", "") for m in telegram_recorder.sent_messages
    ), "Found generic 'Revisión pendiente' message when proposal card was expected"
    assert len(telegram_recorder.sent_messages) == 0


@pytest.mark.asyncio
async def test_editorial_at_review_mode_notify_sends_notice_link(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (b) Editorial al llegar a review con notify:
    → un mensaje con enlace a station=review; sin tarjeta de propuesta ni genérica.
    """
    session = _create_line_session(
        fake_db,
        "editorial_planner",
        trigger="manual",
        status="running",
        metadata={"proposal_id": "prop-editorial-1"},
    )
    _create_proposal(fake_db, "prop-editorial-1")
    substeps = [
        _create_substep(
            fake_db, session["id"], "produce", 1, "done", {"proposal_id": "prop-editorial-1"}
        ),
    ]
    workshop = get_workshop("editorial_planner")
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["editorial_planner"] = "notify"

    await ws._finish(workshop, session, account, substeps)

    assert len(telegram_recorder.proposal_cards) == 0
    assert len(telegram_recorder.sent_messages) == 1
    msg = telegram_recorder.sent_messages[0]

    assert "station=review" in msg["text"]
    assert f"session={session['id']}" in msg["text"]
    assert "Revisión pendiente" not in msg["text"]
    assert "Editorial" in msg["text"]
    text_without_url = msg["text"].replace(f"workshop={session['workshop_type']}", "")
    assert "editorial_planner" not in text_without_url


@pytest.mark.asyncio
async def test_editorial_at_review_mode_none_sends_nothing(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (b) Editorial al llegar a review con modo none:
    → nada enviado.
    """
    session = _create_line_session(
        fake_db,
        "editorial_planner",
        trigger="manual",
        status="running",
        metadata={"proposal_id": "prop-editorial-1"},
    )
    _create_proposal(fake_db, "prop-editorial-1")
    substeps = [
        _create_substep(
            fake_db, session["id"], "produce", 1, "done", {"proposal_id": "prop-editorial-1"}
        ),
    ]
    workshop = get_workshop("editorial_planner")
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["editorial_planner"] = "none"

    await ws._finish(workshop, session, account, substeps)

    assert len(telegram_recorder.proposal_cards) == 0
    assert len(telegram_recorder.sent_messages) == 0


@pytest.mark.asyncio
async def test_editorial_at_review_no_chat_sends_nothing(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (b) Editorial al llegar a review sin chat vinculado:
    → nada enviado.
    """
    session = _create_line_session(
        fake_db,
        "editorial_planner",
        trigger="manual",
        status="running",
        metadata={"proposal_id": "prop-editorial-1"},
    )
    _create_proposal(fake_db, "prop-editorial-1")
    substeps = [
        _create_substep(
            fake_db, session["id"], "produce", 1, "done", {"proposal_id": "prop-editorial-1"}
        ),
    ]
    workshop = get_workshop("editorial_planner")
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_chat_id"] = None

    await ws._finish(workshop, session, account, substeps)

    assert len(telegram_recorder.proposal_cards) == 0
    assert len(telegram_recorder.sent_messages) == 0


# ==============================================================================
# (c) run_agent (Editorial programado) con modo review envía un solo mensaje
# ==============================================================================


def test_run_agent_scheduled_editorial_mode_review_sends_single_notification(
    fake_db: WorkshopFakeSupabase,
    telegram_recorder: TelegramRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    (c) run_agent (Editorial programado) con modo review envía en total un solo mensaje a Telegram.
    Pasa por la línea simulando el fin de start_session. No debe haber envío duplicado entre
    la línea (_finish) y run_agent (_dispatch_telegram_proposal).
    """
    proposal = _create_proposal(fake_db, "prop-agent-1")
    session = _create_line_session(
        fake_db,
        "editorial_planner",
        trigger="scheduled",
        status="running",
        metadata={"proposal_id": "prop-agent-1"},
    )
    substeps = [
        _create_substep(fake_db, session["id"], "plan", 1, "done", {"slots": proposal["slots"]}),
        _create_substep(
            fake_db,
            session["id"],
            "produce",
            2,
            "done",
            {"proposal_id": "prop-agent-1", "posts_drafted": 3},
        ),
        _create_substep(fake_db, session["id"], "control", 3, "done", {}),
    ]

    async def _simulated_start_session(
        acc_id: int, w_type: str, input_dict: Dict[str, Any], trigger: str
    ) -> Dict[str, Any]:
        workshop = get_workshop("editorial_planner")
        account = fake_db.store["instagram_accounts"][0]
        await ws._finish(workshop, session, account, substeps)
        fresh_s = ws._load_session(session["id"])
        fresh_subs = ws._load_substeps(session["id"])
        return {**fresh_s, "substeps": fresh_subs}

    monkeypatch.setattr(ags, "start_session", _simulated_start_session)

    log = ags.run_agent(account_id=1)

    assert log.error is None
    # En total, debe enviarse UN solo mensaje / tarjeta a Telegram (la tarjeta de propuesta)
    total_notifications = len(telegram_recorder.proposal_cards) + len(
        telegram_recorder.sent_messages
    )
    assert total_notifications == 1, (
        f"Expected exactly 1 total Telegram notification, but got {total_notifications} "
        f"({len(telegram_recorder.proposal_cards)} proposal cards, "
        f"{len(telegram_recorder.sent_messages)} sent messages)"
    )
    assert len(telegram_recorder.proposal_cards) == 1
    assert not any(
        "Revisión pendiente" in m.get("text", "") for m in telegram_recorder.sent_messages
    )


# ==============================================================================
# (d) Reacción Rápida en panel y talleres en review
# ==============================================================================


@pytest.mark.asyncio
async def test_rapid_reaction_paused_at_panel_sends_angle_buttons_and_app_link(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (d) Reacción Rápida parada en panel:
    → botones 1–3 y enlace a la app.
    """
    session = _create_line_session(fake_db, "rapid_reaction", trigger="manual", status="running")
    angles = [
        {"title": "Ángulo 1: Novedad", "angle": "A1"},
        {"title": "Ángulo 2: Análisis", "angle": "A2"},
        {"title": "Ángulo 3: Opinión", "angle": "A3"},
    ]
    substep_panel = _create_substep(
        fake_db, session["id"], "panel", 2, "pending", payload={"best": angles}
    )
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["rapid_reaction"] = "review"

    await ws._pause(session, substep_panel, "Elige un ángulo")

    assert len(telegram_recorder.sent_messages) == 1
    msg = telegram_recorder.sent_messages[0]

    # Botones 1-3
    keyboard = msg.get("keyboard") or []
    button_callbacks = [
        btn.get("callback_data") for row in keyboard for btn in row if "callback_data" in btn
    ]
    assert f"ws:ang:0:{session['id']}" in button_callbacks
    assert f"ws:ang:1:{session['id']}" in button_callbacks
    assert f"ws:ang:2:{session['id']}" in button_callbacks

    # Enlace a la app
    app_link = f"station=fabrication&session={session['id']}"
    link_in_text = app_link in msg["text"]
    link_in_buttons = any(app_link in btn.get("url", "") for row in keyboard for btn in row)
    assert link_in_text or link_in_buttons, (
        f"Expected app link containing '{app_link}' in message or buttons"
    )

    # (f) Nombre de la fábrica en español
    assert "Reacción Rápida" in msg["text"]
    text_without_url = msg["text"].replace("workshop=rapid_reaction", "")
    assert "rapid_reaction" not in text_without_url


@pytest.mark.asyncio
async def test_rapid_reaction_in_review_sends_approve_comment_and_app_link(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (d) Reacción Rápida en review:
    → Aprobar, Comentar y enlace station=review&session=<id>.
    """
    session = _create_line_session(fake_db, "rapid_reaction", trigger="manual", status="running")
    substeps = [
        _create_substep(
            fake_db, session["id"], "piece", 1, "done", {"issues": ["revisión necesaria"]}
        ),
        _create_substep(
            fake_db, session["id"], "control", 2, "done", {"issues": ["revisión necesaria"]}
        ),
    ]
    workshop = get_workshop("rapid_reaction")
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["rapid_reaction"] = "review"

    await ws._finish(workshop, session, account, substeps)

    assert len(telegram_recorder.sent_messages) == 1
    msg = telegram_recorder.sent_messages[0]

    keyboard = msg.get("keyboard") or []
    button_callbacks = [
        btn.get("callback_data") for row in keyboard for btn in row if "callback_data" in btn
    ]
    assert f"ws:appr:{session['id']}" in button_callbacks
    assert f"ws:cmt:{session['id']}" in button_callbacks

    # Enlace station=review&session=<id>
    app_link = f"station=review&session={session['id']}"
    link_in_text = app_link in msg["text"]
    link_in_buttons = any(app_link in btn.get("url", "") for row in keyboard for btn in row)
    assert link_in_text or link_in_buttons, (
        f"Expected app link containing '{app_link}' in message or buttons"
    )

    assert "Reacción Rápida" in msg["text"]
    text_without_url = msg["text"].replace("workshop=rapid_reaction", "")
    assert "rapid_reaction" not in text_without_url


@pytest.mark.asyncio
async def test_stories_in_review_sends_approve_comment_and_app_link(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (d) Stories en review:
    → Aprobar, Comentar y enlace station=review&session=<id>.
    """
    session = _create_line_session(fake_db, "daily_stories", trigger="manual", status="running")
    substeps = [
        _create_substep(
            fake_db, session["id"], "story", 1, "done", {"issues": ["revisar sticker"]}
        ),
        _create_substep(
            fake_db, session["id"], "control", 2, "done", {"issues": ["revisar sticker"]}
        ),
    ]
    workshop = get_workshop("daily_stories")
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["daily_stories"] = "review"

    await ws._finish(workshop, session, account, substeps)

    assert len(telegram_recorder.sent_messages) == 1
    msg = telegram_recorder.sent_messages[0]

    keyboard = msg.get("keyboard") or []
    button_callbacks = [
        btn.get("callback_data") for row in keyboard for btn in row if "callback_data" in btn
    ]
    assert f"ws:appr:{session['id']}" in button_callbacks
    assert f"ws:cmt:{session['id']}" in button_callbacks

    app_link = f"station=review&session={session['id']}"
    link_in_text = app_link in msg["text"]
    link_in_buttons = any(app_link in btn.get("url", "") for row in keyboard for btn in row)
    assert link_in_text or link_in_buttons, (
        f"Expected app link containing '{app_link}' in message or buttons"
    )

    assert ("Stories Diarias" in msg["text"]) or ("Stories" in msg["text"])
    text_without_url = msg["text"].replace("workshop=daily_stories", "")
    assert "daily_stories" not in text_without_url


@pytest.mark.asyncio
async def test_recycling_in_review_sends_approve_comment_and_app_link(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (d) Reciclaje en review:
    → Aprobar, Comentar y enlace station=review&session=<id>.
    """
    session = _create_line_session(
        fake_db, "repurposing_evergreen", trigger="manual", status="running"
    )
    substeps = [
        _create_substep(
            fake_db, session["id"], "repurpose", 1, "done", {"issues": ["posible canibalización"]}
        ),
        _create_substep(
            fake_db, session["id"], "control", 2, "done", {"issues": ["posible canibalización"]}
        ),
    ]
    workshop = get_workshop("repurposing_evergreen")
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["repurposing_evergreen"] = "review"

    await ws._finish(workshop, session, account, substeps)

    assert len(telegram_recorder.sent_messages) == 1
    msg = telegram_recorder.sent_messages[0]

    keyboard = msg.get("keyboard") or []
    button_callbacks = [
        btn.get("callback_data") for row in keyboard for btn in row if "callback_data" in btn
    ]
    assert f"ws:appr:{session['id']}" in button_callbacks
    assert f"ws:cmt:{session['id']}" in button_callbacks

    app_link = f"station=review&session={session['id']}"
    link_in_text = app_link in msg["text"]
    link_in_buttons = any(app_link in btn.get("url", "") for row in keyboard for btn in row)
    assert link_in_text or link_in_buttons, (
        f"Expected app link containing '{app_link}' in message or buttons"
    )

    assert "Reciclaje" in msg["text"]
    text_without_url = msg["text"].replace("workshop=repurposing_evergreen", "")
    assert "repurposing_evergreen" not in text_without_url


# ==============================================================================
# (e) Repetir el paso o re-ejecutar el job no reenvía
# ==============================================================================


@pytest.mark.asyncio
async def test_repeating_pause_step_does_not_resend_telegram(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (e) Repetir el paso no reenvía: segundo _pause sobre el mismo paso de la sesión.
    """
    session = _create_line_session(fake_db, "rapid_reaction", trigger="manual", status="running")
    angles = [{"title": "A1"}, {"title": "A2"}, {"title": "A3"}]
    substep_panel = _create_substep(
        fake_db, session["id"], "panel", 2, "pending", payload={"best": angles}
    )
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["rapid_reaction"] = "review"

    await ws._pause(session, substep_panel, "Elige un ángulo")
    assert len(telegram_recorder.sent_messages) == 1

    fresh_session = ws._load_session(session["id"])
    await ws._pause(fresh_session, substep_panel, "Elige un ángulo")

    assert len(telegram_recorder.sent_messages) == 1


@pytest.mark.asyncio
async def test_repeating_finish_review_does_not_resend_telegram(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (e) Repetir el finish no reenvía: re-ejecución sobre la misma sesión en review.
    """
    session = _create_line_session(fake_db, "rapid_reaction", trigger="manual", status="running")
    substeps = [
        _create_substep(fake_db, session["id"], "piece", 1, "done", {"issues": ["aviso"]}),
        _create_substep(fake_db, session["id"], "control", 2, "done", {"issues": ["aviso"]}),
    ]
    workshop = get_workshop("rapid_reaction")
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"]["rapid_reaction"] = "review"

    await ws._finish(workshop, session, account, substeps)
    assert len(telegram_recorder.sent_messages) == 1

    fresh_session = ws._load_session(session["id"])
    fresh_session["status"] = "running"  # Simula re-ejecución del pipeline
    await ws._finish(workshop, fresh_session, account, substeps)

    assert len(telegram_recorder.sent_messages) == 1


# ==============================================================================
# (f) Ningún texto contiene la clave de la fábrica, sino su nombre en español
# ==============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "factory_type,spanish_name",
    [
        ("editorial_planner", "Editorial"),
        ("rapid_reaction", "Reacción Rápida"),
        ("daily_stories", "Stories Diarias"),
        ("repurposing_evergreen", "Reciclaje"),
        ("radar_intelligence", "Radar"),
    ],
)
async def test_no_telegram_text_contains_raw_factory_keys(
    fake_db: WorkshopFakeSupabase,
    telegram_recorder: TelegramRecorder,
    factory_type: str,
    spanish_name: str,
) -> None:
    """
    (f) Ningún texto contiene la clave de la fábrica (rapid_reaction, editorial_planner…),
    sino su nombre en español.
    """
    session = _create_line_session(fake_db, factory_type, trigger="manual", status="running")
    substep = _create_substep(fake_db, session["id"], "context", 1, "pending", payload={})
    account = fake_db.store["instagram_accounts"][0]
    account["telegram_settings"]["review_mode"][factory_type] = "notify"

    await ws._pause(session, substep, "Pausa de prueba")

    assert len(telegram_recorder.sent_messages) >= 1
    msg = telegram_recorder.sent_messages[-1]

    # Quitar los parámetros de URL query para verificar el texto visible en prosa
    text_without_url = msg["text"].replace(f"workshop={factory_type}", "")

    raw_keys = [
        "editorial_planner",
        "rapid_reaction",
        "quick_reaction",
        "daily_stories",
        "repurposing_evergreen",
        "radar_intelligence",
    ]
    for raw_key in raw_keys:
        assert raw_key not in text_without_url, (
            f"Found raw factory key '{raw_key}' in visible Telegram text: {text_without_url}"
        )

    # Debe contener el nombre en español
    assert (spanish_name in msg["text"]) or (
        spanish_name == "Stories Diarias" and "Stories" in msg["text"]
    ), f"Expected Spanish name '{spanish_name}' in message text: {msg['text']}"
