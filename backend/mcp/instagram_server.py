from mcp.server.mcpserver import MCPServer
from services.publisher.instagram_publisher import InstagramPublisher

mcp = MCPServer("Instagram Publisher Server")


@mcp.tool()
def instagram_verify_media_url(url: str, timeout: int = 10) -> bool:
    """Verify that a media URL is publicly accessible for Instagram to ingest."""
    publisher = InstagramPublisher()
    return publisher.verify_media_url_accessibility(url=url, timeout=timeout)
