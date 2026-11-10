# ABOUTME: Tests con adversarial-tests para semana y fecha en tarjetas de propuesta de Telegram.
# Cubre rango de semana en cabecera, día + fecha en tarjetas, timezone efectiva UTC+8, slots sin fecha y cruce de mes.

import re
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

PROPOSAL_UUID = "prop-dates-uuid-1"
ACCOUNT_ID = 7
USER_ID = "user-dates-123"


def _make_proposal_dates_db(posts, account_tz=None):
    account_data = {
        "id": ACCOUNT_ID,
        "user_id": USER_ID,
        "primary_timezone": account_tz,
        "detected_timezone": None,
    }
    return FakeSupabase({
        "posts": posts,
        "instagram_accounts": [account_data],
        "content_proposals": [
            {
                "id": PROPOSAL_UUID,
                "account_id": ACCOUNT_ID,
                "user_id": USER_ID,
                "slots": [],
            }
        ],
    })


# ---------------------------------------------------------------------------
# 1. Cabecera con rango de la semana ("16–22 nov")
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_header_includes_week_date_range(mock_post):
    """
    Spec: la cabecera "Weekly content proposal" incluye el rango de la semana (p. ej. "16–22 nov").
    """
    slots = [
        {"day": "Monday", "theme": "A", "caption": "Cap 1", "image_id": None, "post_type": "post", "post_id": 101},
        {"day": "Sunday", "theme": "B", "caption": "Cap 2", "image_id": None, "post_type": "post", "post_id": 107},
    ]
    posts = [
        {"id": 101, "scheduled_at": "2026-11-16T10:00:00Z", "instagram_account_id": ACCOUNT_ID},
        {"id": 107, "scheduled_at": "2026-11-22T10:00:00Z", "instagram_account_id": ACCOUNT_ID},
    ]
    db = _make_proposal_dates_db(posts)

    mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"result": {"message_id": 1}}))

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await TelegramService().send_proposal_card(
            chat_id="chat-1",
            proposal_id=PROPOSAL_UUID,
            slots=slots,
            user_id=USER_ID,
        )

    # El primer mensaje es la cabecera (sendMessage)
    header_call = mock_post.call_args_list[0]
    header_text = header_call.kwargs.get("json", {}).get("text", "")

    assert "Weekly content proposal" in header_text
    # Debe incluir el rango de la semana: 16–22 nov (acepta guion o en-dash)
    assert re.search(r"16\s*[–\-]\s*22\s+nov", header_text, re.IGNORECASE) is not None, (
        f"La cabecera debe incluir el rango '16–22 nov'; texto actual: {header_text}"
    )


# ---------------------------------------------------------------------------
# 2. Tarjetas con día en inglés más fecha ("Monday 16 nov")
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_card_shows_day_and_date(mock_post):
    """
    Spec: cada tarjeta muestra el día en inglés como hasta ahora más la fecha ("Monday 16 nov").
    """
    slots = [
        {"day": "Monday", "theme": "A", "caption": "Cap 1", "image_id": None, "post_type": "post", "post_id": 101},
    ]
    posts = [
        {"id": 101, "scheduled_at": "2026-11-16T15:00:00Z", "instagram_account_id": ACCOUNT_ID},
    ]
    db = _make_proposal_dates_db(posts)

    mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"result": {"message_id": 2}}))

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await TelegramService().send_proposal_card(
            chat_id="chat-1",
            proposal_id=PROPOSAL_UUID,
            slots=slots,
            user_id=USER_ID,
        )

    # Segundo post es el slot
    card_call = mock_post.call_args_list[1]
    card_text = card_call.kwargs.get("json", {}).get("text") or card_call.kwargs.get("data", {}).get("caption", "")

    # Debe contener "Monday 16 nov"
    assert re.search(r"Monday\s+16\s+nov", card_text, re.IGNORECASE) is not None, (
        f"La tarjeta debe mostrar 'Monday 16 nov'; texto actual: {card_text}"
    )


# ---------------------------------------------------------------------------
# 3. Fechas en la zona horaria efectiva de la cuenta (un post 23:30 UTC cae en el día siguiente en UTC+8)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_card_uses_effective_timezone_utc8(mock_post):
    """
    Spec: las fechas salen de posts.scheduled_at en la zona horaria efectiva de la cuenta
    (un post a las 23:30 UTC cae en el día siguiente en UTC+8, ej. Asia/Singapore).
    Post programado a 2026-11-16T23:30:00Z -> en UTC+8 es martes 17 nov a las 07:30.
    """
    slots = [
        {"day": "Monday", "theme": "A", "caption": "Cap 1", "image_id": None, "post_type": "post", "post_id": 201},
    ]
    posts = [
        {"id": 201, "scheduled_at": "2026-11-16T23:30:00Z", "instagram_account_id": ACCOUNT_ID},
    ]
    # Cuenta con zona horaria Asia/Singapore (UTC+8)
    db = _make_proposal_dates_db(posts, account_tz="Asia/Singapore")

    mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"result": {"message_id": 3}}))

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await TelegramService().send_proposal_card(
            chat_id="chat-1",
            proposal_id=PROPOSAL_UUID,
            slots=slots,
            user_id=USER_ID,
        )

    card_call = mock_post.call_args_list[1]
    card_text = card_call.kwargs.get("json", {}).get("text") or card_call.kwargs.get("data", {}).get("caption", "")

    # En UTC+8 debe ser 17 nov (no 16 nov)
    assert re.search(r"17\s+nov", card_text, re.IGNORECASE) is not None, (
        f"En UTC+8, 23:30 UTC debe ser 17 nov; texto actual: {card_text}"
    )


# ---------------------------------------------------------------------------
# 4. Slot sin post o sin scheduled_at se envía con el día solo sin fallar
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_card_without_scheduled_at_sends_day_only(mock_post):
    """
    Spec: slot sin post o sin scheduled_at -> la tarjeta se envía con el día solo, sin fallar.
    """
    slots = [
        {"day": "Wednesday", "theme": "A", "caption": "Cap 1", "image_id": None, "post_type": "post", "post_id": None},
        {"day": "Thursday", "theme": "B", "caption": "Cap 2", "image_id": None, "post_type": "post", "post_id": 302},
    ]
    posts = [
        {"id": 302, "scheduled_at": None, "instagram_account_id": ACCOUNT_ID},
    ]
    db = _make_proposal_dates_db(posts)

    mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"result": {"message_id": 4}}))

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        # No debe lanzar excepción
        await TelegramService().send_proposal_card(
            chat_id="chat-1",
            proposal_id=PROPOSAL_UUID,
            slots=slots,
            user_id=USER_ID,
        )

    # Tarjeta 1 (Wednesday)
    card1_call = mock_post.call_args_list[1]
    card1_text = card1_call.kwargs.get("json", {}).get("text") or card1_call.kwargs.get("data", {}).get("caption", "")
    assert "*Wednesday*" in card1_text

    # Tarjeta 2 (Thursday)
    card2_call = mock_post.call_args_list[2]
    card2_text = card2_call.kwargs.get("json", {}).get("text") or card2_call.kwargs.get("data", {}).get("caption", "")
    assert "*Thursday*" in card2_text


# ---------------------------------------------------------------------------
# 5. Semana que cruza de mes ("29 nov – 5 dic")
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@patch("httpx.AsyncClient.post", new_callable=AsyncMock)
async def test_proposal_header_week_crossing_month(mock_post):
    """
    Spec: semana que cruza de mes ("29 nov – 5 dic").
    """
    slots = [
        {"day": "Sunday", "theme": "Fin nov", "caption": "Cap 1", "image_id": None, "post_type": "post", "post_id": 401},
        {"day": "Saturday", "theme": "Inicio dic", "caption": "Cap 2", "image_id": None, "post_type": "post", "post_id": 407},
    ]
    posts = [
        {"id": 401, "scheduled_at": "2026-11-29T10:00:00Z", "instagram_account_id": ACCOUNT_ID},
        {"id": 407, "scheduled_at": "2026-12-05T10:00:00Z", "instagram_account_id": ACCOUNT_ID},
    ]
    db = _make_proposal_dates_db(posts)

    mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"result": {"message_id": 5}}))

    with patch("services.telegram_service.get_supabase_admin_client", return_value=db):
        await TelegramService().send_proposal_card(
            chat_id="chat-1",
            proposal_id=PROPOSAL_UUID,
            slots=slots,
            user_id=USER_ID,
        )

    header_call = mock_post.call_args_list[0]
    header_text = header_call.kwargs.get("json", {}).get("text", "")

    # Debe incluir 29 nov – 5 dic (o con guion -)
    assert re.search(r"29\s+nov\s*[–\-]\s*5\s+dic", header_text, re.IGNORECASE) is not None, (
        f"La cabecera debe reflejar el cruce de mes '29 nov – 5 dic'; texto actual: {header_text}"
    )
