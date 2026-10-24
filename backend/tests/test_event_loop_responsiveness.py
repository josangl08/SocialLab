# ABOUTME: Responsiveness tests verifying that long-running operations do not freeze the FastAPI event loop.
# Auth: Antigravity CLI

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
    """GET / must respond in < 200 ms even while GET /api/agent/decisions is processing a slow query."""
    def slow_verify(*args, **kwargs):
        time.sleep(0.5)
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

    with patch("routes.agent_routes._verify_account_owner", side_effect=slow_verify), \
         patch("routes.agent_routes._proposal_scope", return_value=(None, None)), \
         patch("routes.agent_routes._orphan_decision_ids", return_value=set()), \
         patch("routes.agent_routes.admin_supabase") as mock_admin:
        mock_res = MagicMock(data=[], count=0)
        mock_admin.table.return_value.select.return_value.eq.return_value.order.return_value.range.return_value.execute.return_value = mock_res

        # Start decisions request on the event loop
        f_decisions = asyncio.run_coroutine_threadsafe(call_decisions(), loop)

        # Allow request to enter the endpoint handler
        time.sleep(0.05)

        # Measure responsiveness of GET /
        t0 = time.perf_counter()
        f_root = asyncio.run_coroutine_threadsafe(call_root(), loop)
        root_resp = f_root.result()
        elapsed = time.perf_counter() - t0

        decisions_resp = f_decisions.result()
        loop.call_soon_threadsafe(loop.stop)

    assert root_resp.status_code == 200
    assert decisions_resp.status_code == 200
    assert elapsed < 0.200, (
        f"GET / took {elapsed:.3f}s (expected < 0.200s); event loop was blocked by GET /decisions"
    )


def test_get_root_responsive_during_monthly_campaign_trigger(mock_auth_user):
    """GET / must respond in < 200 ms while a monthly campaign generation background task is running."""
    async def slow_strategy_session(*args, **kwargs):
        time.sleep(0.5)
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

    with patch("routes.agent_routes.admin_supabase.table") as mock_table, \
         patch("services.hermes.monthly_strategy.run_monthly_strategy_session", side_effect=slow_strategy_session):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value = mock_acc

        # Start campaign trigger on event loop (its background task runs during ASGI response)
        f_trig = asyncio.run_coroutine_threadsafe(call_trigger(), loop)

        # Allow background task to enter execution
        time.sleep(0.05)

        # Measure responsiveness of GET /
        t0 = time.perf_counter()
        f_root = asyncio.run_coroutine_threadsafe(call_root(), loop)
        root_resp = f_root.result()
        elapsed = time.perf_counter() - t0

        trigger_resp = f_trig.result()
        assert trigger_resp.status_code == 200

        loop.call_soon_threadsafe(loop.stop)

    assert root_resp.status_code == 200
    assert elapsed < 0.200, (
        f"GET / took {elapsed:.3f}s (expected < 0.200s); event loop was blocked by monthly campaign background task"
    )
