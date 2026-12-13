"""Tests adversariales desde specs/telegram-weekly-card/spec.md (bloque J).

Specs:
- telegram-weekly-card:
  - Scenario: Cambiar de día:
    WHEN el usuario pulsa el botón de otro día
    THEN el mismo mensaje pasa a mostrar la imagen, el texto y las acciones de ese día
    AND el día activo aparece marcado
  - Scenario: Pulsar un día desde una tarjeta antigua:
    WHEN el usuario pulsa un día en una tarjeta que ya no es la vigente de la propuesta
    THEN no se reenvía el día ni se duplican mensajes

Requisitos específicos de la tarea (CRITICAL 1, WARNING 4):
- Con un fake que rechaza columnas inexistentes de content_proposals (según backend/migrations/*.sql),
  enviar y cambiar a un día con álbum guarda telegram_message_id y la siguiente pulsación sobre la
  tarjeta nueva no se ignora.
- Si falla la actualización en base de datos, no se borra la tarjeta anterior.
"""

import copy
import glob
import os
import re
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase, _Query


def _get_db_columns_for_table(table_name: str) -> set[str]:
    """Extrae las columnas existentes en las migraciones SQL de backend/migrations/*.sql."""
    columns = set()
    migrations_dir = os.path.join(os.path.dirname(__file__), "..", "migrations")
    sql_files = sorted(glob.glob(os.path.join(migrations_dir, "*.sql")))

    create_table_re = re.compile(
        rf"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?{table_name}\s*\((.*?)\);",
        re.DOTALL | re.IGNORECASE,
    )
    alter_table_re = re.compile(
        rf"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?{table_name}\s+ADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-zA-Z0-9_]+)",
        re.IGNORECASE,
    )

    for fpath in sql_files:
        with open(fpath, "r", encoding="utf-8") as f:
            content = f.read()

        for match in create_table_re.finditer(content):
            body = match.group(1)
            for line in body.split("\n"):
                line = line.strip().rstrip(",")
                if (
                    not line
                    or line.startswith("--")
                    or line.upper().startswith(
                        ("PRIMARY", "FOREIGN", "CONSTRAINT", "UNIQUE", "CHECK")
                    )
                ):
                    continue
                col_name = line.split()[0].strip('"')
                columns.add(col_name)

        for match in alter_table_re.finditer(content):
            columns.add(match.group(1).strip('"'))

    return columns


class StrictContentProposalsQuery(_Query):
    def execute(self):
        if self.op in ("insert", "update", "upsert") and self.table == "content_proposals":
            allowed_cols = _get_db_columns_for_table("content_proposals")
            payload = self.payload or {}
            for col in payload.keys():
                if col not in allowed_cols:
                    raise ValueError(
                        f"column '{col}' of relation 'content_proposals' does not exist"
                    )
        return super().execute()


class StrictContentProposalsFakeSupabase(FakeSupabase):
    def table(self, name: str) -> _Query:
        return StrictContentProposalsQuery(self.store, name)


@pytest.fixture
def base_account():
    return {
        "id": 10,
        "user_id": "usr-10",
        "telegram_chat_id": "123456",
        "account_type": "personal",
    }


# ---------------------------------------------------------------------------
# 1. Enviar y cambiar a un día con álbum guarda telegram_message_id y
#    la siguiente pulsación sobre la tarjeta nueva no se ignora
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_enviar_y_cambiar_a_dia_con_album_guarda_telegram_message_id_y_proxima_pulsacion_no_se_ignora(
    base_account,
):
    """
    WHEN se envía y luego se cambia a un día con álbum en una base de datos estricta
    THEN se guarda el nuevo telegram_message_id (junto a album_message_ids si existe la columna)
         y una pulsación posterior sobre la nueva tarjeta NO se ignora como tarjeta antigua.
    """
    svc = TelegramService()
    delivered_messages = []
    deleted_message_ids = []

    async def mock_make_request(method, payload, files=None):
        if method == "deleteMessage":
            deleted_message_ids.append(payload.get("message_id"))
            return {"ok": True}
        return {"ok": True}

    svc._make_request = mock_make_request

    async def mock_deliver_slot(chat_id, proposal_id, view, thread_id=None, fallback_chat_id=None):
        msg_id = str(2000 + len(delivered_messages) + 1)
        delivered_messages.append((msg_id, view))
        # Si tiene album_message_ids en view, simular que se enviaron fotos de album
        if view.get("format") == "carousel" and len(view.get("photos", [])) >= 2:
            view["album_message_ids"] = [int(msg_id) * 10, int(msg_id) * 10 + 1]
        return msg_id

    svc._deliver_slot = mock_deliver_slot

    slots = [
        {"day": "Monday", "post_id": 1, "post_type": "post"},
        {"day": "Tuesday", "post_id": 2, "post_type": "carousel"},
    ]
    posts = [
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
            "media_url": "https://storage.test/p2.jpg",
            "content_structure": {
                "slides": [
                    {"index": 0, "role": "cover", "media_url": "https://storage.test/c1.jpg"},
                    {"index": 1, "role": "idea", "media_url": "https://storage.test/c2.jpg"},
                ]
            },
        },
    ]
    proposal = {
        "id": "prop-strict-1",
        "account_id": 10,
        "week_start": "2026-11-16",
        "slots": slots,
        "status": "pending_approval",
        "telegram_message_id": None,
    }

    fake_db = StrictContentProposalsFakeSupabase(
        {
            "instagram_accounts": [base_account],
            "posts": posts,
            "content_proposals": [copy.deepcopy(proposal)],
        }
    )

    # Enviar tarjeta inicial (día 0)
    with patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db):
        await svc.send_proposal_card("123456", "prop-strict-1", slots, user_id="usr-10")

    initial_card_id = fake_db.store["content_proposals"][0].get("telegram_message_id")
    assert initial_card_id is not None, "El envío inicial debe guardar telegram_message_id"

    # Cambiar a día 1 (carrusel con álbum)
    with patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db):
        cb_cambiar_a_album = MagicMock(
            data="pv:prop-strict-1:1",
            from_user=MagicMock(id=123456),
            message=MagicMock(
                message_id=int(initial_card_id),
                chat=MagicMock(id=123456),
                reply_markup={"inline_keyboard": []},
            ),
        )
        await svc._handle_preview_callback(cb_cambiar_a_album)

    # Tras cambiar a día con álbum, el nuevo telegram_message_id DEBE haberse guardado en DB
    updated_prop = fake_db.store["content_proposals"][0]
    new_card_id = updated_prop.get("telegram_message_id")
    assert new_card_id is not None and str(new_card_id) != str(initial_card_id), (
        f"El cambio a día con álbum debe actualizar telegram_message_id en BD (actual: {new_card_id})"
    )

    # Ahora una pulsación sobre la NUEVA tarjeta (new_card_id) para volver a día 0 NO debe ignorarse
    delivered_count_before = len(delivered_messages)
    with patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db):
        cb_pulsar_nueva_tarjeta = MagicMock(
            data="pv:prop-strict-1:0",
            from_user=MagicMock(id=123456),
            message=MagicMock(
                message_id=int(new_card_id),
                chat=MagicMock(id=123456),
                reply_markup={"inline_keyboard": []},
            ),
        )
        await svc._handle_preview_callback(cb_pulsar_nueva_tarjeta)

    assert len(delivered_messages) > delivered_count_before, (
        "La pulsación sobre la tarjeta recién enviada no debe ignorarse como tarjeta antigua"
    )


# ---------------------------------------------------------------------------
# 2. Si falla la actualización, no se borra la tarjeta anterior
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_si_falla_actualizacion_no_se_borra_tarjeta_anterior(base_account):
    """
    WHEN al cambiar de día (o reenviar álbum) la actualización en BD falla
    THEN la tarjeta anterior (y sus fotos previas) NO se borran con deleteMessage,
         para no dejar al usuario sin mensaje visible ni control.
    """
    svc = TelegramService()
    deleted_message_ids = []

    async def mock_make_request(method, payload, files=None):
        if method == "deleteMessage":
            deleted_message_ids.append(payload.get("message_id"))
            return {"ok": True}
        return {"ok": True}

    svc._make_request = mock_make_request

    async def mock_deliver_slot(chat_id, proposal_id, view, thread_id=None, fallback_chat_id=None):
        return "3001"

    svc._deliver_slot = mock_deliver_slot

    slots = [
        {"day": "Monday", "post_id": 10},
        {"day": "Tuesday", "post_id": 20},
    ]
    posts = [
        {
            "id": 10,
            "user_id": "usr-10",
            "media_url": "https://storage.test/p10.jpg",
            "content_structure": {},
        },
        {
            "id": 20,
            "user_id": "usr-10",
            "media_url": "https://storage.test/p20.jpg",
            "content_structure": {},
        },
    ]
    proposal = {
        "id": "prop-fail-db",
        "account_id": 10,
        "week_start": "2026-11-16",
        "slots": slots,
        "status": "pending_approval",
        "telegram_message_id": "1001",
        "album_message_ids": [1002, 1003],
    }

    fake_db = StrictContentProposalsFakeSupabase(
        {
            "instagram_accounts": [base_account],
            "posts": posts,
            "content_proposals": [copy.deepcopy(proposal)],
        }
    )

    # Simular que update() falla al persistir
    original_table = fake_db.table

    def faulty_table(name: str):
        query = original_table(name)
        if name == "content_proposals":
            orig_execute = query.execute

            def failing_execute():
                if query.op == "update":
                    raise RuntimeError("Simulated DB connection failure during update")
                return orig_execute()

            query.execute = failing_execute
        return query

    fake_db.table = faulty_table

    with patch("services.telegram_service.get_supabase_admin_client", return_value=fake_db):
        try:
            await svc._handle_preview_callback(
                MagicMock(
                    data="pv:prop-fail-db:1",
                    from_user=MagicMock(id=123456),
                    message=MagicMock(
                        message_id=1001,
                        chat=MagicMock(id=123456),
                        reply_markup={"inline_keyboard": []},
                    ),
                )
            )
        except Exception:
            pass

    # Si la actualización falló, no se debe haber borrado la tarjeta anterior (1001 ni sus fotos 1002, 1003)
    assert 1001 not in deleted_message_ids, (
        f"Si falla la actualización, la tarjeta anterior no debe borrarse. Borrados: {deleted_message_ids}"
    )
    assert 1002 not in deleted_message_ids and 1003 not in deleted_message_ids, (
        f"Si falla la actualización, las fotos del álbum anterior no deben borrarse. Borrados: {deleted_message_ids}"
    )
