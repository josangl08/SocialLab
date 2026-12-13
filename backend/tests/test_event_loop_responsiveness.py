# ABOUTME: Responsiveness tests verifying that long-running operations do not freeze the FastAPI event loop.

import asyncio
import threading
import time
from unittest.mock import MagicMock, patch
import httpx
import pytest

from main import app
from auth.dependencies import get_current_user
from models.schemas import User
from tests.conftest import USER_ID


@pytest.fixture
def mock_auth_user():
    orig = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, email="test@example.com")
    yield
    if orig is not None:
        app.dependency_overrides[get_current_user] = orig
    else:
        app.dependency_overrides.pop(get_current_user, None)


def test_get_root_responsive_during_slow_decisions(mock_auth_user):
    """GET / must respond while GET /api/agent/decisions is blocked in a thread."""
    started = threading.Event()
    release = threading.Event()

    def slow_verify(*args, **kwargs):
        started.set()
        assert release.wait(timeout=5)
        return True

    loop = asyncio.new_event_loop()
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()

    transport = httpx.ASGITransport(app=app)

    async def call_decisions():
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            return await ac.get("/api/agent/decisions", params={"account_id": 1})

    async def call_root():
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            return await ac.get("/")

    with (
        patch("routes.agent_routes._verify_account_owner", side_effect=slow_verify),
        patch("routes.agent_routes._proposal_scope", return_value=(None, None)),
        patch("routes.agent_routes._orphan_decision_ids", return_value=set()),
        patch("routes.agent_routes.admin_supabase") as mock_admin,
    ):
        mock_res = MagicMock(data=[], count=0)
        mock_admin.table.return_value.select.return_value.eq.return_value.order.return_value.range.return_value.execute.return_value = mock_res

        f_decisions = asyncio.run_coroutine_threadsafe(call_decisions(), loop)
        assert started.wait(timeout=5)

        try:
            f_root = asyncio.run_coroutine_threadsafe(call_root(), loop)
            root_resp = f_root.result(timeout=5)
        finally:
            release.set()

        decisions_resp = f_decisions.result(timeout=5)
        loop.call_soon_threadsafe(loop.stop)
        t.join(timeout=5)

    assert root_resp.status_code == 200
    assert decisions_resp.status_code == 200


def test_get_root_responsive_during_monthly_campaign_trigger(mock_auth_user):
    """GET / must respond while a monthly campaign generation background task is running."""
    started = threading.Event()
    release = threading.Event()

    async def slow_strategy_session(*args, **kwargs):
        started.set()
        assert release.wait(timeout=5)
        res = MagicMock()
        res.created = True
        res.campaign_id = "test-camp"
        res.error = None
        return res

    mock_acc = MagicMock()
    mock_acc.data = [{"user_id": USER_ID}]

    loop = asyncio.new_event_loop()
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()

    transport = httpx.ASGITransport(app=app)

    async def call_trigger():
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            return await ac.post("/api/agent/campaign/trigger", json={"account_id": 1})

    async def call_root():
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            return await ac.get("/")

    with (
        patch("routes.agent_routes.admin_supabase.table") as mock_table,
        patch(
            "services.hermes.monthly_strategy.run_monthly_strategy_session",
            side_effect=slow_strategy_session,
        ),
    ):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value = mock_acc

        f_trig = asyncio.run_coroutine_threadsafe(call_trigger(), loop)
        assert started.wait(timeout=5)

        try:
            f_root = asyncio.run_coroutine_threadsafe(call_root(), loop)
            root_resp = f_root.result(timeout=5)
        finally:
            release.set()

        trigger_resp = f_trig.result(timeout=5)
        assert trigger_resp.status_code == 200

        loop.call_soon_threadsafe(loop.stop)
        t.join(timeout=5)

    assert root_resp.status_code == 200
