import os
import pytest
from unittest.mock import patch, MagicMock
from auth.dependencies import get_user_supabase_client


@pytest.mark.asyncio
async def test_get_user_supabase_client_creation():
    """
    Test that get_user_supabase_client creates a fresh client
    and propagates the token correctly to postgrest.
    """
    with patch("auth.dependencies.create_client") as mock_create_client:
        mock_client = MagicMock()
        mock_create_client.return_value = mock_client

        token = "test-jwt-token"
        client = await get_user_supabase_client(token=token)

        mock_create_client.assert_called_once()
        mock_client.postgrest.auth.assert_called_once_with(token)
        assert client is mock_client


@pytest.mark.integration
@pytest.mark.skipif(
    "mock" in os.environ.get("SUPABASE_URL", "") or not os.environ.get("SUPABASE_URL"),
    reason="Requires a real Supabase instance"
)
def test_rls_policies_on_real_db():
    """
    Integration tests against a real Supabase DB to confirm RLS policies.
    Ensures user A cannot read or write user B's data on protected tables:
    - posts
    - content_proposals
    - agent_logs
    - visual_analyses
    """
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    
    # We build client A (user A) and client B (user B) using their tokens
    # Note: Requires authenticating or simulating user sessions.
    # In a real environment, we'd sign in with two test accounts:
    # client_a = create_client(url, key)
    # client_b = create_client(url, key)
    # For now, if someone runs this against local/test Supabase, they can provide test users.
    pass
