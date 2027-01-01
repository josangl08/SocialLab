import pytest
from unittest.mock import MagicMock, patch
import mcp.instagram_server as ig_mcp
from mcp.instagram_server import mcp, instagram_verify_media_url


@pytest.mark.asyncio
async def test_instagram_publish_post_is_not_exposed():
    assert not hasattr(ig_mcp, "instagram_publish_post")
    tools = await mcp.list_tools()
    tool_names = [t.name for t in tools]
    assert "instagram_publish_post" not in tool_names
    assert "instagram_verify_media_url" in tool_names


def test_instagram_verify_media_url():
    with patch("mcp.instagram_server.InstagramPublisher") as mock_publisher_cls:
        mock_publisher = MagicMock()
        mock_publisher.verify_media_url_accessibility.return_value = True
        mock_publisher_cls.return_value = mock_publisher

        result = instagram_verify_media_url(url="https://example.com/image.jpg", timeout=15)

        assert result is True
        mock_publisher_cls.assert_called_once()
        mock_publisher.verify_media_url_accessibility.assert_called_once_with(
            url="https://example.com/image.jpg", timeout=15
        )
