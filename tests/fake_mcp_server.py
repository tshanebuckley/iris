"""A tiny MCP server over stdio for the tests: stands for another program's tools."""

from mcp.server.mcpserver import MCPServer

server = MCPServer(name="fake")


@server.tool()
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


@server.tool()
def shout(text: str) -> str:
    """Upper-case a text."""
    return text.upper()


if __name__ == "__main__":
    server.run("stdio")
