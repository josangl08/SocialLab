import pytest
from unittest.mock import MagicMock, patch, AsyncMock

from services.agent_service import run_agent


ACCOUNT = {"telegram_chat_id": "999", "user_id": "user-1", "username": "test"}


def _workshop_session_result(proposal_id, posts_drafted=0, error=None):
    """The Editorial workshop's scheduled run returns get_session(): proposal_id lives in
    `metadata`, posts_drafted in the `produce` substep payload and a failure in
    `metadata.failure`."""
    metadata = {}
    if proposal_id is not None:
        metadata["proposal_id"] = proposal_id
    if error is not None:
        metadata["failure"] = {"step_key": "control", "position": 5, "total": 5, "message": error}
    return {
        "status": "failed" if error else "review",
        "metadata": metadata,
        "substeps": [
            {"step_key": "plan", "payload": {"slots": []}},
            {
                "step_key": "produce",
                "payload": {"proposal_id": proposal_id, "posts_drafted": posts_drafted},
            },
        ],
    }


@patch("services.agent_service._write_agent_log")
@patch("services.agent_service.start_session")
@patch("services.agent_service.get_supabase_admin_client")
def test_run_agent_surfaces_session_error(mock_get_client, mock_run_session, mock_write_log):
    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[ACCOUNT])
    )
    mock_get_client.return_value = mock_client

    mock_run_session.return_value = _workshop_session_result(
        "prop-1", posts_drafted=3, error="hermes_session_error: boom"
    )

    log = run_agent(account_id=7)

    assert log.error == "hermes_session_error: boom"


@patch("services.agent_service._write_agent_log")
@patch("services.agent_service.start_session")
@patch("services.agent_service.get_supabase_admin_client")
def test_run_agent_reads_posts_drafted_from_produce_substep(
    mock_get_client, mock_run_session, mock_write_log
):
    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[ACCOUNT])
    )
    mock_get_client.return_value = mock_client
    mock_run_session.return_value = _workshop_session_result("prop-1", posts_drafted=4)

    log = run_agent(account_id=7)

    assert log.posts_drafted == 4
    assert log.error is None
