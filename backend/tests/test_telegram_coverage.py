"""
Tests desde spec.md y design.md (adversarial-tests) para Telegram:
tarjeta de campaña con shot_list escapada, aviso de déficit en el resumen diario,
idempotencia y avisos de revisión con huecos (backend/tests/test_telegram_coverage.py).

Contratos cubiertos (AD-7, AD-8, AD-9, spec «Peticiones y déficit en Telegram»):
- send_campaign_approval_card: bloque *Fotos que pide Billy:*, escape Markdown v1,
  e idéntica sin shot_list
- send_daily_briefing: aviso la víspera del Editorial automático si hay déficit o Drive caído;
  silencio si no toca mañana / autorun off / cubierto / sin Drive; fail-open en errores;
  escape Markdown v1; cálculo fuera del bucle de eventos (asyncio.to_thread)
- send_daily_briefings_for_all_accounts: idempotencia en la misma hora
- telegram_review: notify_session / notify_review con plan_gaps en puerta del plan y revisión,
  sin línea sin huecos, e idempotencia por telegram_notified
"""

import ast
import copy
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.telegram_review import notify_session
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase


def _ok_post_mock():
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"ok": True}
    return resp


# ---------------------------------------------------------------------------
# 1. Tarjeta de campaña (AD-7)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_campaign_card_includes_shot_list_in_week_order(mock_post):
    mock_post.return_value = _ok_post_mock()
    campaign = {
        "id": "camp-1",
        "title": "Navidad en casa",
        "description": "Cocina de temporada",
        "weekly_focus": {"1": "Despensa", "3": "Mesa"},
        "milestones": [],
        "shot_list": {
            "3": [{"format": "reel", "brief": "Manos montando la mesa"}],
            "1": [{"format": "carousel", "brief": "Despensa abierta"}],
        },
    }

    await TelegramService().send_campaign_approval_card("chat-1", campaign)

    mock_post.assert_called_once()
    payload = mock_post.call_args.kwargs["json"]
    text = payload["text"]
    assert payload["parse_mode"] == "Markdown"
    assert "Fotos que pide Billy" in text
    assert (
        "Semana 1: carousel — Despensa abierta" in text
        or "Semana 1: carrusel — Despensa abierta" in text
    )
    assert "Semana 3: reel — Manos montando la mesa" in text
    # Orden por semana (1 antes que 3)
    assert text.index("Semana 1:") < text.index("Semana 3:")


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_campaign_card_escapes_markdown_special_chars_in_shot_list(mock_post):
    mock_post.return_value = _ok_post_mock()
    campaign = {
        "id": "camp-esc",
        "title": "Campaña",
        "description": "Desc",
        "weekly_focus": {"1": "Foco"},
        "milestones": [],
        "shot_list": {
            "1": [
                {
                    "format": "post",
                    "brief": "mesa_principal_24 *oferta* `tag` [link]",
                }
            ]
        },
    }

    await TelegramService().send_campaign_approval_card("chat-1", campaign)

    text = mock_post.call_args.kwargs["json"]["text"]
    assert r"mesa\_principal\_24" in text
    assert r"\*oferta\*" in text
    assert r"\`tag\`" in text
    assert r"\[link]" in text


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_campaign_card_without_shot_list_matches_legacy_text(mock_post):
    mock_post.return_value = _ok_post_mock()
    campaign_base = {
        "id": "camp-legacy",
        "title": "Campaña de Agosto",
        "description": "Foco de verano",
        "milestones": [{"date": "2026-08-15", "event": "Lanzamiento"}],
        "weekly_focus": {"1": "Introducción", "2": "Rebajas"},
    }
    campaign_empty_shots = {**campaign_base, "shot_list": {}}

    svc = TelegramService()
    await svc.send_campaign_approval_card("999", campaign_base)
    text_base = mock_post.call_args_list[0].kwargs["json"]["text"]

    await svc.send_campaign_approval_card("999", campaign_empty_shots)
    text_empty = mock_post.call_args_list[1].kwargs["json"]["text"]

    assert "Fotos que pide Billy" not in text_base
    assert text_base == text_empty


# ---------------------------------------------------------------------------
# 2. Resumen diario (AD-8)
# ---------------------------------------------------------------------------

# Sábado 2026-12-19 09:00 UTC -> la ocurrencia por defecto del Editorial (domingo 22:00) cae MAÑANA (2026-12-20)
SAT_MORNING_UTC = datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)
# Viernes 2026-12-18 09:00 UTC -> el domingo NO cae mañana
FRI_MORNING_UTC = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)


def _briefing_db(
    *,
    autorun_editorial: bool = True,
    drive_folder_id: str | None = "folder-1",
    mix: dict | None = None,
    posts: list | None = None,
    campaigns: list | None = None,
    briefing_last_sent_at: str | None = None,
) -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": "user-tg-1",
                    "telegram_chat_id": "chat-7",
                    "is_active": True,
                    "primary_timezone": "UTC",
                    "secondary_timezone": None,
                    "detected_timezone": None,
                    "drive_folder_id": drive_folder_id,
                    "posts_per_week": 5,
                    "content_type_mix": mix
                    if mix is not None
                    else {"post": 2, "carousel": 1, "story": 1, "reel": 1},
                    "studio_autorun": {"editorial_planner": autorun_editorial},
                    "studio_schedule": {
                        "editorial_planner": {"freq": "weekly", "day": 6, "hour": 22}
                    },
                    "telegram_settings": {"briefing": {"enabled": True, "hour": 9}},
                    "briefing_last_sent_at": briefing_last_sent_at,
                }
            ],
            "posts": posts or [],
            "content_proposals": [],
            "monthly_campaigns": campaigns or [],
        }
    )


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_daily_briefing_eve_with_deficit_and_escaped_shots(mock_post):
    mock_post.return_value = _ok_post_mock()
    db = _briefing_db(
        posts=[
            {
                "id": 1,
                "instagram_account_id": 7,
                "status": "scheduled",
                "scheduled_at": "2026-12-19T18:30:00+00:00",
                "post_type": "post",
                "content": "Recetas de picoteo",
            }
        ],
        campaigns=[
            {
                "id": "camp-dec",
                "account_id": 7,
                "month_date": "2026-12-01",
                "status": "approved",
                "shot_list": {
                    "3": [
                        {"format": "reel", "brief": "Manos montando la mesa"},
                        {"format": "post", "brief": "mesa_principal_24"},
                    ]
                },
            }
        ],
    )
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": f"img-{i}", "name": f"f{i}.jpg", "mimeType": "image/jpeg"} for i in range(4)
    ]

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch(
            "services.hermes.workshops.editorial_input_service.next_planning_week",
            return_value="2026-12-21",
        ),
        patch("services.telegram_service.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = SAT_MORNING_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        mock_dt.min = datetime.min
        mock_dt.max = datetime.max
        await TelegramService().send_daily_briefing(7, "chat-7")

    mock_post.assert_called_once()
    payload = mock_post.call_args.kwargs["json"]
    text = payload["text"]
    assert payload["parse_mode"] == "Markdown"
    # Publicaciones del día conservadas
    assert "Recetas de picoteo" in text
    # Bloque de déficit de la víspera
    assert "Mañana planifico" in text
    assert "Faltan 2 fotos y 1 vídeo" in text
    assert "La campaña pide:" in text
    assert "Manos montando la mesa" in text
    # Caracteres Markdown escapados en la petición
    assert r"mesa\_principal\_24" in text


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@pytest.mark.parametrize(
    "case_name,now_dt,autorun,drive_id,files",
    [
        (
            "not_tomorrow",
            FRI_MORNING_UTC,
            True,
            "folder-1",
            [{"id": "i1", "name": "f.jpg", "mimeType": "image/jpeg"}],
        ),
        (
            "autorun_off",
            SAT_MORNING_UTC,
            False,
            "folder-1",
            [{"id": "i1", "name": "f.jpg", "mimeType": "image/jpeg"}],
        ),
        (
            "no_deficit",
            SAT_MORNING_UTC,
            True,
            "folder-1",
            [{"id": f"i{i}", "name": f"f{i}.jpg", "mimeType": "image/jpeg"} for i in range(6)]
            + [{"id": "v1", "name": "r.mp4", "mimeType": "video/mp4"}],
        ),
        (
            "no_drive_linked",
            SAT_MORNING_UTC,
            True,
            None,
            [],
        ),
    ],
)
async def test_daily_briefing_omits_deficit_block_when_conditions_not_met(
    mock_post, case_name, now_dt, autorun, drive_id, files
):
    mock_post.return_value = _ok_post_mock()
    db = _briefing_db(autorun_editorial=autorun, drive_folder_id=drive_id)
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = files

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch(
            "services.hermes.workshops.editorial_input_service.next_planning_week",
            return_value="2026-12-21",
        ),
        patch("services.telegram_service.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = now_dt
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        mock_dt.min = datetime.min
        mock_dt.max = datetime.max
        await TelegramService().send_daily_briefing(7, "chat-7")

    mock_post.assert_called_once()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert "Mañana planifico" not in text, f"Caso {case_name} no debía incluir bloque"
    assert "Drive está desconectado" not in text


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_daily_briefing_drive_linked_but_failing_shows_disconnected_line(mock_post):
    mock_post.return_value = _ok_post_mock()
    db = _briefing_db(autorun_editorial=True, drive_folder_id="folder-1")
    mock_drive = MagicMock()
    mock_drive.list_files.side_effect = RuntimeError("Drive down")

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch(
            "services.hermes.workshops.editorial_input_service.next_planning_week",
            return_value="2026-12-21",
        ),
        patch("services.telegram_service.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = SAT_MORNING_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        mock_dt.min = datetime.min
        mock_dt.max = datetime.max
        await TelegramService().send_daily_briefing(7, "chat-7")

    text = mock_post.call_args.kwargs["json"]["text"]
    assert "Mañana planifico" in text
    assert "Drive está desconectado" in text


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_daily_briefing_survives_unexpected_coverage_error_without_block(mock_post):
    mock_post.return_value = _ok_post_mock()
    db = _briefing_db(autorun_editorial=True, drive_folder_id="folder-1")

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.editorial_input_service.weekly_coverage_for_account",
            side_effect=RuntimeError("unexpected coverage failure"),
        ),
        patch("services.telegram_service.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = SAT_MORNING_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        mock_dt.min = datetime.min
        mock_dt.max = datetime.max
        await TelegramService().send_daily_briefing(7, "chat-7")

    mock_post.assert_called_once()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert "Sin publicaciones programadas para hoy" in text
    assert "Mañana planifico" not in text


def test_send_daily_briefing_offloads_coverage_via_to_thread_ast():
    """Patrón test_event_loop_guard.py: weekly_coverage_for_account solo se llama dentro de to_thread."""
    tg_path = Path(__file__).resolve().parent.parent / "services" / "telegram_service.py"
    tree = ast.parse(tg_path.read_text(encoding="utf-8"), filename=str(tg_path))

    send_fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "send_daily_briefing":
            send_fn = node
            break
    assert send_fn is not None

    parent_map = {}
    for parent in ast.walk(send_fn):
        for child in ast.iter_child_nodes(parent):
            parent_map[child] = parent

    safe_scopes = set()
    safe_names = set()
    for sub in ast.walk(send_fn):
        if isinstance(sub, ast.Call):
            func = sub.func
            is_tt = (
                isinstance(func, ast.Attribute) and func.attr in {"to_thread", "run_sync"}
            ) or (isinstance(func, ast.Name) and func.id == "to_thread")
            if is_tt and sub.args:
                arg0 = sub.args[0]
                if isinstance(arg0, ast.Lambda):
                    safe_scopes.add(arg0)
                elif isinstance(arg0, ast.Name):
                    safe_names.add(arg0.id)
                elif (
                    isinstance(arg0, ast.Attribute) and arg0.attr == "weekly_coverage_for_account"
                ) or (isinstance(arg0, ast.Name) and arg0.id == "weekly_coverage_for_account"):
                    safe_scopes.add(sub)

    for sub in ast.walk(send_fn):
        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name in safe_names:
            safe_scopes.add(sub)

    coverage_refs = [
        sub
        for sub in ast.walk(send_fn)
        if (
            isinstance(sub, ast.Call)
            and (
                (isinstance(sub.func, ast.Name) and sub.func.id == "weekly_coverage_for_account")
                or (
                    isinstance(sub.func, ast.Attribute)
                    and sub.func.attr == "weekly_coverage_for_account"
                )
            )
        )
        or (isinstance(sub, ast.Name) and sub.id == "weekly_coverage_for_account")
        or (isinstance(sub, ast.Attribute) and sub.attr == "weekly_coverage_for_account")
    ]
    assert coverage_refs, "send_daily_briefing debe usar weekly_coverage_for_account"
    for ref in coverage_refs:
        curr = ref
        safe = curr in safe_scopes
        while curr in parent_map and not safe:
            curr = parent_map[curr]
            if curr in safe_scopes:
                safe = True
                break
        assert safe, "weekly_coverage_for_account debe ejecutarse mediante asyncio.to_thread"


# ---------------------------------------------------------------------------
# 3. Idempotencia del job horario de resúmenes
# ---------------------------------------------------------------------------


@patch("httpx.AsyncClient.post")
def test_send_daily_briefings_for_all_accounts_twice_same_hour_sends_once(mock_post):
    from main import send_daily_briefings_for_all_accounts

    mock_post.return_value = _ok_post_mock()
    db = _briefing_db(autorun_editorial=True, drive_folder_id="folder-1")
    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [{"id": "i1", "name": "f1.jpg", "mimeType": "image/jpeg"}]

    with (
        patch("main.admin_supabase", db),
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive),
        patch(
            "services.hermes.workshops.editorial_input_service.next_planning_week",
            return_value="2026-12-21",
        ),
        patch("main.utc_now_naive", return_value=datetime(2026, 12, 19, 9, 10, 0)),
        patch("services.telegram_service.datetime") as mock_dt,
    ):
        mock_dt.now.return_value = SAT_MORNING_UTC
        mock_dt.combine = datetime.combine
        mock_dt.fromisoformat = datetime.fromisoformat
        mock_dt.min = datetime.min
        mock_dt.max = datetime.max
        send_daily_briefings_for_all_accounts()
        send_daily_briefings_for_all_accounts()

    assert mock_post.call_count == 1
    assert "Mañana planifico" in mock_post.call_args.kwargs["json"]["text"]


# ---------------------------------------------------------------------------
# 4. Avisos de revisión con huecos (AD-9)
# ---------------------------------------------------------------------------


def _review_db(session_row: dict, *, slots: list, panel_slots: list | None = None) -> FakeSupabase:
    return FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "user_id": "user-rev-1",
                    "telegram_chat_id": "chat-7",
                    "telegram_settings": {"review_mode": {"editorial_planner": "review"}},
                }
            ],
            "workshop_sessions": [session_row],
            "workshop_substeps": [
                {
                    "id": 20,
                    "session_id": session_row["id"],
                    "step_key": "panel",
                    "payload": {"slots": panel_slots or []},
                }
            ],
            "content_proposals": [
                {
                    "id": "prop-1",
                    "account_id": 7,
                    "slots": slots,
                }
            ],
            "agent_decisions": [],
        }
    )


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_notify_session_review_with_proposal_and_gaps_sends_extra_message_once(mock_post):
    mock_post.return_value = _ok_post_mock()
    gaps = [
        {
            "content_type": "carousel",
            "photos_needed": 3,
            "videos_needed": 0,
            "photos_available": 1,
            "brief": None,
        },
        {
            "content_type": "reel",
            "photos_needed": 0,
            "videos_needed": 1,
            "photos_available": 0,
            "brief": None,
        },
    ]
    session = {
        "id": "ws-rev-1",
        "account_id": 7,
        "workshop_type": "editorial_planner",
        "status": "review",
        "metadata": {"proposal_id": "prop-1", "plan_gaps": gaps},
    }
    slots = [
        {
            "day": "Monday",
            "post_id": 1,
            "post_type": "post",
            "caption": "Hola",
            "drive_file_id": "f1",
        }
    ]
    db = _review_db(copy.deepcopy(session), slots=slots)
    mock_proposal_card = AsyncMock()

    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=db),
        patch(
            "services.telegram_service.TelegramService.send_proposal_card",
            new=mock_proposal_card,
        ),
    ):
        await notify_session(copy.deepcopy(session), "review")
        # Segunda llamada con la fila actualizada de BD (ya tiene telegram_notified) -> idempotente
        updated_row = copy.deepcopy(db.store["workshop_sessions"][0])
        await notify_session(updated_row, "review")

    mock_proposal_card.assert_awaited_once()
    mock_post.assert_called_once()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert text == "Se quedan 2 huecos sin foto: 1 carrusel y 1 reel."


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_notify_session_plan_door_includes_gaps_in_plan_summary(mock_post):
    mock_post.return_value = _ok_post_mock()
    gaps = [
        {
            "content_type": "carousel",
            "photos_needed": 3,
            "videos_needed": 0,
            "photos_available": 1,
            "brief": None,
        },
        {
            "content_type": "reel",
            "photos_needed": 0,
            "videos_needed": 1,
            "photos_available": 0,
            "brief": None,
        },
    ]
    session = {
        "id": "ws-door-1",
        "account_id": 7,
        "workshop_type": "editorial_planner",
        "status": "paused",
        "metadata": {
            "gate": {"step_key": "panel"},
            "plan_gaps": gaps,
        },
    }
    panel_slots = [
        {"day": "Monday", "topic": "Mesa lista", "content_type": "post", "panel": {"score": 8.0}}
    ]
    db = _review_db(copy.deepcopy(session), slots=[], panel_slots=panel_slots)

    with patch("services.telegram_review._db.get_supabase_admin_client", return_value=db):
        await notify_session(copy.deepcopy(session), "paused")

    mock_post.assert_called_once()
    text = mock_post.call_args.kwargs["json"]["text"]
    assert "Se quedan 2 huecos sin foto: 1 carrusel y 1 reel." in text


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_notify_session_without_gaps_omits_gaps_line(mock_post):
    mock_post.return_value = _ok_post_mock()
    session = {
        "id": "ws-nogap-1",
        "account_id": 7,
        "workshop_type": "editorial_planner",
        "status": "review",
        "metadata": {"proposal_id": "prop-1", "plan_gaps": []},
    }
    slots = [
        {
            "day": "Monday",
            "post_id": 1,
            "post_type": "post",
            "caption": "Hola",
            "drive_file_id": "f1",
        }
    ]
    db = _review_db(copy.deepcopy(session), slots=slots)
    mock_proposal_card = AsyncMock()

    with (
        patch("services.telegram_review._db.get_supabase_admin_client", return_value=db),
        patch(
            "services.telegram_service.TelegramService.send_proposal_card",
            new=mock_proposal_card,
        ),
    ):
        await notify_session(copy.deepcopy(session), "review")

    mock_proposal_card.assert_awaited_once()
    mock_post.assert_not_called()
