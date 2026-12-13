"""
Tests desde spec (`specs/application-security` § Hermes Sees No Secrets,
§ Hermes Edits Only Its Account's Campaigns) y design.md (AD-5).
"""

from unittest.mock import MagicMock, patch

import pytest

from mcp.supabase_server import (
    mcp,
    supabase_get_account,
    supabase_update_campaign_details,
    supabase_update_campaign_focus,
    supabase_update_campaign_milestones,
)
from services.hermes.tool_bridge import ToolBridge
from tests.fake_supabase import FakeSupabase


def test_supabase_get_account_selects_explicit_columns_without_secrets():
    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(
            data=[{"id": 1, "user_id": "u-1", "username": "demo", "drive_folder_id": "folder-1"}]
        )
    )

    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=mock_client):
        result = supabase_get_account(instagram_account_id=1)

    assert result is not None
    selected = mock_client.table.return_value.select.call_args[0][0]
    assert "*" not in selected
    cols = [c.strip() for c in selected.split(",")]
    for forbidden in ("long_lived_access_token", "telegram_link_token", "telegram_chat_id"):
        assert forbidden not in cols
    assert not any("token" in c for c in cols)
    for needed in (
        "user_id",
        "drive_folder_id",
        "username",
        "sector",
        "purpose",
        "target_audience",
        "caption_voice",
    ):
        assert needed in cols


def _two_account_campaigns_db() -> FakeSupabase:
    return FakeSupabase(
        {
            "monthly_campaigns": [
                {
                    "id": "camp-a",
                    "account_id": 10,
                    "title": "Campaña A",
                    "description": "Desc A",
                    "weekly_focus": {"1": "Foco inicial A"},
                    "milestones": [{"title": "Hito A", "done": False}],
                },
                {
                    "id": "camp-b",
                    "account_id": 20,
                    "title": "Campaña B",
                    "description": "Desc B",
                    "weekly_focus": {"1": "Foco inicial B"},
                    "milestones": [{"title": "Hito B", "done": False}],
                },
            ]
        }
    )


def test_update_campaign_focus_isolated_by_account():
    db = _two_account_campaigns_db()
    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=db):
        cross = supabase_update_campaign_focus(
            instagram_account_id=10,
            campaign_id="camp-b",
            week_number=1,
            focus_text="Secuestrado",
        )
        own = supabase_update_campaign_focus(
            instagram_account_id=10,
            campaign_id="camp-a",
            week_number=1,
            focus_text="Foco propio actualizado",
        )

    assert cross == {}
    camp_b = next(r for r in db.store["monthly_campaigns"] if r["id"] == "camp-b")
    assert camp_b["weekly_focus"] == {"1": "Foco inicial B"}
    assert own["weekly_focus"]["1"] == "Foco propio actualizado"


def test_update_campaign_milestones_isolated_by_account():
    db = _two_account_campaigns_db()
    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=db):
        cross = supabase_update_campaign_milestones(
            instagram_account_id=10,
            campaign_id="camp-b",
            milestones=[{"title": "Borrado", "done": True}],
        )
        own = supabase_update_campaign_milestones(
            instagram_account_id=10,
            campaign_id="camp-a",
            milestones=[{"title": "Hito A2", "done": True}],
        )

    assert cross == {}
    camp_b = next(r for r in db.store["monthly_campaigns"] if r["id"] == "camp-b")
    assert camp_b["milestones"] == [{"title": "Hito B", "done": False}]
    assert own["milestones"] == [{"title": "Hito A2", "done": True}]


def test_update_campaign_details_isolated_by_account():
    db = _two_account_campaigns_db()
    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=db):
        cross = supabase_update_campaign_details(
            instagram_account_id=10,
            campaign_id="camp-b",
            title="Título ajeno modificado",
            description="Desc ajena modificada",
        )
        own = supabase_update_campaign_details(
            instagram_account_id=10,
            campaign_id="camp-a",
            title="Nuevo título A",
        )

    assert cross == {}
    camp_b = next(r for r in db.store["monthly_campaigns"] if r["id"] == "camp-b")
    assert camp_b["title"] == "Campaña B"
    assert camp_b["description"] == "Desc B"
    assert own["title"] == "Nuevo título A"


@pytest.mark.asyncio
async def test_tool_bridge_hides_and_injects_instagram_account_id_on_campaign_tools():
    campaign_tools = {
        "supabase_update_campaign_focus",
        "supabase_update_campaign_milestones",
        "supabase_update_campaign_details",
    }
    bridge = ToolBridge(mcp_servers=[mcp])
    declarations = await bridge.discover_tools()
    by_name = {d.name: d for d in declarations}

    for name in campaign_tools:
        assert name in by_name
        params = by_name[name].parameters
        props = params.get("properties") if isinstance(params, dict) else params.properties
        required = params.get("required") if isinstance(params, dict) else (params.required or [])
        assert "instagram_account_id" not in props
        assert "instagram_account_id" not in (required or [])

    db = _two_account_campaigns_db()
    with patch("mcp.supabase_server.get_supabase_admin_client", return_value=db):
        # El modelo solo pasa campaign_id/etc.; ToolBridge inyecta account_id=10
        res_cross = await bridge.dispatch(
            "supabase_update_campaign_focus",
            {"campaign_id": "camp-b", "week_number": 2, "focus_text": "No debe cambiar"},
            account_id=10,
        )
        res_own = await bridge.dispatch(
            "supabase_update_campaign_focus",
            {"campaign_id": "camp-a", "week_number": 2, "focus_text": "Semana 2 OK"},
            account_id=10,
        )

    assert res_cross == {}
    assert res_own["weekly_focus"]["2"] == "Semana 2 OK"
    camp_b = next(r for r in db.store["monthly_campaigns"] if r["id"] == "camp-b")
    assert "2" not in camp_b["weekly_focus"]
