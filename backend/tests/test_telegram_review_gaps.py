"""
Tests desde spec («Revisar en el chat», «Editorial por Telegram», «Ya resuelto») con adversarial-tests
en backend/tests/test_telegram_review_gaps.py (AD-20 «Correcciones 12 / 13»):

Casos verificados:
(a) Editorial y Reacción Rápida que pasan a `ready` con modo `review`:
    - Editorial en `ready`: un aviso con enlace a `station=destination&session=<id>`, sin botón Aprobar (`ws:appr`),
      y no recibe ningún mensaje de revisión (tarjeta genérica «Apruébala») además de la tarjeta de propuesta.
    - Reacción Rápida en `ready`: un aviso con enlace a `station=destination&session=<id>`, sin botón Aprobar (`ws:appr`),
      ni mensaje de revisión pendiente.
    - En la transición de `review` a `ready` del Editorial: no se envía un segundo mensaje de revisión.
(b) Tarjeta de propuesta del Editorial desde la línea:
    - Lleva `strategy_url` (`/strategy?account=<id>&tab=publicacion`) solo si hay sugerencias `suggested` de esa cuenta.
    - Sin sugerencias `suggested` de esa cuenta (o solo de otra cuenta): `strategy_url` es None.
(c) Editorial en `review` con modo `review` sin propuesta:
    - Sin `proposal_id`: aviso con enlace a `station=review`, nunca la tarjeta genérica Aprobar / Comentar.
    - Con una propuesta que ya no existe en `content_proposals`: aviso con enlace a `station=review`,
      nunca la tarjeta genérica Aprobar / Comentar.
(d) Resiliencia ante fallos de envío (atómicos e idempotentes):
    - Si el envío de la tarjeta de propuesta lanza, no se escribe `metadata.telegram_notified` y el reintento lo reenvía.
    - Si el envío de un aviso lanza, no se escribe `metadata.telegram_notified` y el reintento lo reenvía.
(e) Rollback en `strategy_suggestions` ante fallos de escritura en `instagram_accounts`:
    - `strategy_suggestions.accept` cuando falla la escritura en `instagram_accounts` → la decisión vuelve a `suggested`
      y se puede reintentar.
    - `strategy_suggestions.revert` cuando falla la escritura en `instagram_accounts` → la decisión vuelve a `auto_applied`
      y se puede reintentar.
"""

import asyncio
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

import database.supabase_client as dsc
from services.hermes.workshops import get_workshop
from services.hermes.workshops import workshop_service as ws
from services.telegram_review import notify_review, notify_session
from services import strategy_suggestions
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
                    "radar_intelligence": "review",
                    "learning": "review",
                }
            },
            "content_type_mix": {"post": 2, "reel": 2, "carousel": 1, "story": 0},
            "best_times": ["09:00", "18:00"],
        }
    )
    monkeypatch.setattr(dsc, "_supabase_admin_client", db)
    monkeypatch.setattr(dsc, "get_supabase_admin_client", lambda: db)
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


def _has_appr_button(keyboard: Optional[List[List[Dict[str, str]]]]) -> bool:
    if not keyboard:
        return False
    for row in keyboard:
        for btn in row:
            if btn.get("callback_data", "").startswith("ws:appr"):
                return True
    return False


# ==============================================================================
# (a) Editorial y Reacción Rápida que pasan a `ready` con modo `review`
# ==============================================================================


@pytest.mark.asyncio
async def test_editorial_at_ready_mode_review_sends_destination_notice_without_appr_button(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (a) Editorial que pasa a ready con modo review:
    → un aviso con enlace a station=destination&session=<id>, sin botón Aprobar (ws:appr),
      y el Editorial no recibe ningún mensaje de revisión (tarjeta genérica «Apruébala»)
      además de la tarjeta de propuesta.
    """
    session = _create_line_session(
        fake_db, "editorial_planner", status="running", stage="fabrication"
    )
    session["status"] = "ready"
    session["stage"] = "destination"

    await ws._notify_telegram(session, "ready")

    assert len(telegram_recorder.proposal_cards) == 0, "No proposal card should be sent at ready"
    assert len(telegram_recorder.sent_messages) == 1, (
        f"Expected exactly 1 destination notice message, got {len(telegram_recorder.sent_messages)}"
    )

    msg = telegram_recorder.sent_messages[0]
    expected_link = f"?workshop=editorial_planner&station=destination&session={session['id']}"
    assert expected_link in msg["text"], f"Expected '{expected_link}' in notice text: {msg['text']}"

    # Sin botón Aprobar (ws:appr)
    assert not _has_appr_button(msg.get("keyboard")), (
        f"Destination notice must not contain 'ws:appr' button: {msg.get('keyboard')}"
    )

    # No es la tarjeta genérica de revisión
    assert "Apruébala" not in msg["text"], f"Unexpected generic review text: {msg['text']}"
    assert "lista para revisar" not in msg["text"]

    # Nombre de la fábrica en español
    assert "Editorial" in msg["text"]


@pytest.mark.asyncio
async def test_rapid_reaction_at_ready_mode_review_sends_destination_notice_without_appr_button(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (a) Reacción Rápida que pasa a ready con modo review:
    → un aviso con enlace a station=destination&session=<id>, sin botón Aprobar (ws:appr),
      nunca la tarjeta de revisión genérica con Aprobar / Comentar.
    """
    session = _create_line_session(fake_db, "rapid_reaction", status="running", stage="fabrication")
    session["status"] = "ready"
    session["stage"] = "destination"

    await ws._notify_telegram(session, "ready")

    assert len(telegram_recorder.sent_messages) == 1, (
        f"Expected exactly 1 destination notice message, got {len(telegram_recorder.sent_messages)}"
    )

    msg = telegram_recorder.sent_messages[0]
    expected_link = f"?workshop=rapid_reaction&station=destination&session={session['id']}"
    assert expected_link in msg["text"], f"Expected '{expected_link}' in notice text: {msg['text']}"

    # Sin botón Aprobar (ws:appr)
    assert not _has_appr_button(msg.get("keyboard")), (
        f"Destination notice must not contain 'ws:appr' button: {msg.get('keyboard')}"
    )

    # No es la tarjeta genérica de revisión
    assert "Apruébala" not in msg["text"]
    assert "lista para revisar" not in msg["text"]

    # Nombre en español
    assert "Reacción Rápida" in msg["text"]


@pytest.mark.asyncio
async def test_editorial_pipeline_review_to_ready_does_not_send_second_review_card(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (a) En el flujo de la línea del Editorial:
    - Al llegar a review: envía la tarjeta de propuesta.
    - Al pasar posteriormente a ready: no recibe ningún segundo mensaje de revisión con botón Aprobar,
      sino solo el aviso de destino.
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
        _create_substep(fake_db, session["id"], "plan", 1, "done"),
        _create_substep(fake_db, session["id"], "produce", 2, "done"),
        _create_substep(fake_db, session["id"], "control", 3, "done"),
    ]
    workshop = get_workshop("editorial_planner")
    account = fake_db.store["instagram_accounts"][0]

    # 1. Fin de fabricación → review
    await ws._finish(workshop, session, account, substeps)
    assert len(telegram_recorder.proposal_cards) == 1
    assert len(telegram_recorder.sent_messages) == 0

    telegram_recorder.proposal_cards.clear()
    telegram_recorder.sent_messages.clear()

    # 2. Paso a ready (destino)
    session_row = fake_db.store["workshop_sessions"][0]
    session_row["status"] = "ready"
    session_row["stage"] = "destination"

    await ws._notify_telegram(session_row, "ready")

    # Ninguna tarjeta de propuesta adicional
    assert len(telegram_recorder.proposal_cards) == 0
    assert len(telegram_recorder.sent_messages) == 1
    msg = telegram_recorder.sent_messages[0]

    # Aviso con enlace a Destino
    assert (
        f"?workshop=editorial_planner&station=destination&session={session_row['id']}"
        in msg["text"]
    )
    # Sin botón Aprobar
    assert not _has_appr_button(msg.get("keyboard"))
    assert "Apruébala" not in msg["text"]


# ==============================================================================
# (b) Tarjeta de propuesta del Editorial desde la línea lleva `strategy_url`
# ==============================================================================


@pytest.mark.asyncio
async def test_editorial_line_proposal_card_includes_strategy_url_when_suggestions_pending(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (b) La tarjeta de propuesta del Editorial desde la línea lleva strategy_url
    (/strategy?account=<id>&tab=publicacion) solo si hay sugerencias suggested de esa cuenta.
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
        _create_substep(fake_db, session["id"], "produce", 1, "done"),
        _create_substep(fake_db, session["id"], "control", 2, "done"),
    ]
    workshop = get_workshop("editorial_planner")
    account = fake_db.store["instagram_accounts"][0]

    # Añadir sugerencia pendiente 'suggested' para la cuenta 1
    fake_db.store["agent_decisions"].append(
        {
            "id": 901,
            "account_id": 1,
            "status": "suggested",
            "decision_type": "suggest_schedule_change",
            "tool_args": {"suggested_best_times": ["11:00"]},
        }
    )

    await ws._finish(workshop, session, account, substeps)

    assert len(telegram_recorder.proposal_cards) == 1
    card = telegram_recorder.proposal_cards[0]
    expected_strategy_url = "https://app.sociallab.com/strategy?account=1&tab=publicacion"
    assert card["strategy_url"] == expected_strategy_url, (
        f"Expected strategy_url '{expected_strategy_url}', got '{card.get('strategy_url')}'"
    )


@pytest.mark.asyncio
async def test_editorial_line_proposal_card_omits_strategy_url_when_no_suggestions_pending(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (b) La tarjeta de propuesta del Editorial desde la línea NO lleva strategy_url
    cuando no hay sugerencias suggested de esa cuenta (solo accepted/dismissed o de otra cuenta).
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
        _create_substep(fake_db, session["id"], "produce", 1, "done"),
        _create_substep(fake_db, session["id"], "control", 2, "done"),
    ]
    workshop = get_workshop("editorial_planner")
    account = fake_db.store["instagram_accounts"][0]

    # Solo decisiones aceptadas para cuenta 1 y suggested para cuenta 999
    fake_db.store["agent_decisions"].extend(
        [
            {
                "id": 902,
                "account_id": 1,
                "status": "accepted",
                "decision_type": "suggest_schedule_change",
            },
            {
                "id": 903,
                "account_id": 999,
                "status": "suggested",
                "decision_type": "suggest_mix_change",
            },
        ]
    )

    await ws._finish(workshop, session, account, substeps)

    assert len(telegram_recorder.proposal_cards) == 1
    card = telegram_recorder.proposal_cards[0]
    assert card["strategy_url"] is None, (
        f"Expected strategy_url to be None when no suggested decision exists for account 1, got '{card.get('strategy_url')}'"
    )


# ==============================================================================
# (c) Editorial en `review` con modo `review` sin propuesta o con propuesta inexistente
# ==============================================================================


@pytest.mark.asyncio
async def test_editorial_at_review_mode_review_without_proposal_id_sends_notice_not_card(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (c) Editorial en review con modo review sin proposal_id:
    → aviso con enlace a station=review, nunca la tarjeta genérica Aprobar / Comentar.
    """
    session = _create_line_session(
        fake_db,
        "editorial_planner",
        status="running",
        metadata={},  # sin proposal_id
    )
    session["status"] = "review"
    session["stage"] = "review"

    await notify_session(session, "review")

    assert len(telegram_recorder.proposal_cards) == 0, (
        "No proposal card should be sent without proposal_id"
    )
    assert len(telegram_recorder.sent_messages) == 1, (
        f"Expected exactly 1 notice message, got {len(telegram_recorder.sent_messages)}"
    )

    msg = telegram_recorder.sent_messages[0]
    expected_link = f"?workshop=editorial_planner&station=review&session={session['id']}"
    assert expected_link in msg["text"], (
        f"Expected notice with link '{expected_link}', got: {msg['text']}"
    )

    # NUNCA la tarjeta genérica Aprobar / Comentar
    assert not _has_appr_button(msg.get("keyboard")), (
        f"Should not send generic approve button when editorial has no proposal: {msg.get('keyboard')}"
    )
    assert "Apruébala o comenta qué cambiar" not in msg["text"]


@pytest.mark.asyncio
async def test_editorial_at_review_mode_review_with_nonexistent_proposal_sends_notice_not_card(
    fake_db: WorkshopFakeSupabase, telegram_recorder: TelegramRecorder
) -> None:
    """
    (c) Editorial en review con modo review con una propuesta que ya no existe en content_proposals:
    → aviso con enlace a station=review, nunca la tarjeta genérica Aprobar / Comentar.
    """
    session = _create_line_session(
        fake_db,
        "editorial_planner",
        status="running",
        metadata={"proposal_id": "deleted-proposal-999"},
    )
    session["status"] = "review"
    session["stage"] = "review"

    # La propuesta 'deleted-proposal-999' NO se añade a fake_db.store["content_proposals"]

    await notify_session(session, "review")

    assert len(telegram_recorder.proposal_cards) == 0, (
        "No proposal card should be sent for nonexistent proposal"
    )
    assert len(telegram_recorder.sent_messages) == 1, (
        f"Expected exactly 1 notice message, got {len(telegram_recorder.sent_messages)}"
    )

    msg = telegram_recorder.sent_messages[0]
    expected_link = f"?workshop=editorial_planner&station=review&session={session['id']}"
    assert expected_link in msg["text"], (
        f"Expected notice with link '{expected_link}', got: {msg['text']}"
    )

    # NUNCA la tarjeta genérica Aprobar / Comentar
    assert not _has_appr_button(msg.get("keyboard")), (
        f"Should not send generic approve button for nonexistent proposal: {msg.get('keyboard')}"
    )
    assert "Apruébala o comenta qué cambiar" not in msg["text"]


# ==============================================================================
# (d) Resiliencia ante fallos de envío: no escribe telegram_notified y reintenta
# ==============================================================================


@pytest.mark.asyncio
async def test_proposal_card_send_failure_does_not_persist_telegram_notified_and_allows_retry(
    fake_db: WorkshopFakeSupabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    (d) Si el envío de la tarjeta de propuesta lanza una excepción:
    - no se escribe metadata.telegram_notified en la base de datos
    - el siguiente paso o reintento reenvía la tarjeta correctamente y entonces sí escribe la marca.
    """
    session = _create_line_session(
        fake_db,
        "editorial_planner",
        status="running",
        metadata={"proposal_id": "prop-editorial-1"},
    )
    session["status"] = "review"
    session["stage"] = "review"
    _create_proposal(fake_db, "prop-editorial-1")

    call_count = 0
    sent_proposals: List[Dict[str, Any]] = []

    async def flaky_send_proposal_card(*args: Any, **kwargs: Any) -> None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("Telegram network connection timeout on send_proposal_card")
        proposal_id = kwargs.get("proposal_id") or (args[2] if len(args) > 2 else None)
        slots = kwargs.get("slots") or (args[3] if len(args) > 3 else None)
        sent_proposals.append({"proposal_id": proposal_id, "slots": slots})

    monkeypatch.setattr(
        "services.telegram_service.TelegramService.send_proposal_card",
        flaky_send_proposal_card,
    )

    # 1. Primer intento: lanza excepción
    await notify_session(session, "review")

    # La sesión en base de datos NO debe tener metadata.telegram_notified
    db_session = fake_db.store["workshop_sessions"][0]
    assert (db_session.get("metadata") or {}).get("telegram_notified") != "review", (
        "telegram_notified must not be persisted when card dispatch raises"
    )
    assert len(sent_proposals) == 0

    # 2. Siguiente paso / reintento: el envío tiene éxito
    await notify_session(session, "review")

    assert len(sent_proposals) == 1
    assert (db_session.get("metadata") or {}).get("telegram_notified") == "review", (
        "telegram_notified must be persisted after successful retry"
    )

    # 3. Tercer intento: ya notificado, no reenvía
    await notify_session(session, "review")
    assert len(sent_proposals) == 1, "Duplicate notification must not occur after success"


@pytest.mark.asyncio
async def test_notice_send_failure_does_not_persist_telegram_notified_and_allows_retry(
    fake_db: WorkshopFakeSupabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    (d) Si el envío de un aviso lanza una excepción:
    - no se escribe metadata.telegram_notified
    - el siguiente paso o reintento reenvía el aviso y guarda la marca.
    """
    session = _create_line_session(fake_db, "rapid_reaction", status="running", stage="fabrication")
    session["status"] = "paused"
    session["metadata"] = {"gate": {"step_key": "topic"}}

    call_count = 0
    sent_notices: List[Dict[str, Any]] = []

    async def flaky_send(
        chat_id: str,
        text: str,
        keyboard: Optional[List[List[Dict[str, str]]]] = None,
        **extra: Any,
    ) -> bool:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("Telegram network connection timeout on _send")
        sent_notices.append({"text": text, "keyboard": keyboard})
        return True

    monkeypatch.setattr("services.telegram_review._send", flaky_send)

    # 1. Primer intento: lanza excepción
    await notify_session(session, "paused")

    db_session = fake_db.store["workshop_sessions"][0]
    expected_marker = "paused:topic"
    assert (db_session.get("metadata") or {}).get("telegram_notified") != expected_marker, (
        f"telegram_notified must not be persisted with marker {expected_marker} when notice dispatch raises"
    )
    assert len(sent_notices) == 0

    # 2. Reintento: tiene éxito
    await notify_session(session, "paused")

    assert len(sent_notices) == 1
    assert (db_session.get("metadata") or {}).get("telegram_notified") == expected_marker, (
        f"telegram_notified must be persisted with marker {expected_marker} after success"
    )

    # 3. Tercer intento: no reenvía
    await notify_session(session, "paused")
    assert len(sent_notices) == 1


# ==============================================================================
# (e) Rollback en `strategy_suggestions` ante fallos de escritura en `instagram_accounts`
# ==============================================================================


class TableUpdateFailureHook:
    def __init__(self, db: WorkshopFakeSupabase, failing_table: str):
        self.db = db
        self.failing_table = failing_table
        self.fail = True
        self.original_table = db.table

        def table_wrapper(name: str) -> Any:
            query = self.original_table(name)
            if name == self.failing_table:
                orig_execute = query.execute

                def execute_wrapper() -> Any:
                    if self.fail and query.op == "update":
                        raise RuntimeError(f"Database write failure on {self.failing_table}")
                    return orig_execute()

                query.execute = execute_wrapper
            return query

        db.table = table_wrapper


@pytest.mark.asyncio
async def test_strategy_suggestions_accept_failure_rolls_back_to_suggested_and_allows_retry(
    fake_db: WorkshopFakeSupabase,
) -> None:
    """
    (e) strategy_suggestions.accept cuando falla la escritura en instagram_accounts:
    → la decisión vuelve a `suggested` y se puede reintentar.
    """
    dec = {
        "id": 501,
        "account_id": 1,
        "decision_type": "suggest_schedule_change",
        "status": "suggested",
        "tool_args": {"suggested_best_times": ["14:00"]},
    }
    fake_db.store["agent_decisions"].append(dec)

    account = fake_db.store["instagram_accounts"][0]
    initial_best_times = list(account.get("best_times", []))

    hook = TableUpdateFailureHook(fake_db, "instagram_accounts")

    # 1. Ejecutar accept mientras falla la escritura en instagram_accounts
    with pytest.raises(RuntimeError):
        strategy_suggestions.accept(fake_db, dec)

    # La decisión en agent_decisions DEBE haber vuelto a 'suggested'
    stored_dec = next(d for d in fake_db.store["agent_decisions"] if d["id"] == 501)
    assert stored_dec["status"] == "suggested", (
        f"Expected decision status to be rolled back to 'suggested', but got '{stored_dec['status']}'"
    )
    # La configuración de la cuenta no se modificó
    assert account.get("best_times") == initial_best_times

    # 2. Reintento: una vez solucionado el fallo, accept funciona normalmente
    hook.fail = False
    result = strategy_suggestions.accept(fake_db, stored_dec)

    assert result.get("accepted") is True
    assert stored_dec["status"] == "accepted"
    assert account.get("best_times") == ["14:00"]


@pytest.mark.asyncio
async def test_strategy_suggestions_revert_failure_rolls_back_to_auto_applied_and_allows_retry(
    fake_db: WorkshopFakeSupabase,
) -> None:
    """
    (e) strategy_suggestions.revert cuando falla la escritura en instagram_accounts:
    → la decisión vuelve a `auto_applied` y se puede reintentar.
    """
    account = fake_db.store["instagram_accounts"][0]
    account["content_type_mix"] = {"post": 3, "reel": 2, "carousel": 1, "story": 0}

    dec = {
        "id": 502,
        "account_id": 1,
        "decision_type": "suggest_mix_change",
        "status": "auto_applied",
        "previous_value": {"content_type_mix": {"post": 1, "reel": 1, "carousel": 0, "story": 0}},
        "tool_args": {
            "suggested_content_type_mix": {"post": 3, "reel": 2, "carousel": 1, "story": 0}
        },
    }
    fake_db.store["agent_decisions"].append(dec)

    hook = TableUpdateFailureHook(fake_db, "instagram_accounts")

    # 1. Ejecutar revert mientras falla la escritura en instagram_accounts
    with pytest.raises(RuntimeError):
        strategy_suggestions.revert(fake_db, dec)

    # La decisión en agent_decisions DEBE haber vuelto a 'auto_applied'
    stored_dec = next(d for d in fake_db.store["agent_decisions"] if d["id"] == 502)
    assert stored_dec["status"] == "auto_applied", (
        f"Expected decision status to be rolled back to 'auto_applied', but got '{stored_dec['status']}'"
    )
    # La configuración de la cuenta no se restauró aún
    assert account["content_type_mix"] == {"post": 3, "reel": 2, "carousel": 1, "story": 0}

    # 2. Reintento: una vez solucionado el fallo, revert funciona normalmente
    hook.fail = False
    result = strategy_suggestions.revert(fake_db, stored_dec)

    assert result.get("reverted") is True
    assert stored_dec["status"] == "overridden"
    assert account["content_type_mix"] == {"post": 1, "reel": 1, "carousel": 0, "story": 0}
