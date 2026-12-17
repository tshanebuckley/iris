"""MCP servers recap's assistant may use: tools from other programs, next to recap's own.

A server here is a program on this computer that recap starts and talks to over stdio (the Model
Context Protocol), e.g. a file search, a literature search or the lab's own tools. recap does not
connect to servers over the network: what a server does with the network is its own business.

They are the person's, not the workspace's: saved in recap's user settings (section `ai:`,
`mcp_servers`), in the same shape Claude Desktop uses, so entries can be copied over:

    recap ai mcp add files -- npx -y @modelcontextprotocol/server-filesystem C:/data
    recap ai mcp list | check | remove NAME | enable NAME | disable NAME
    recap ai mcp import claude_desktop_config.json

Every call of one of their tools asks the person first (the assistant's usual approval), since
recap cannot know what a foreign tool does. Their tools are named <server>_<tool>. A server that
does not start is left out of the conversation and said, never an error that stops the assistant.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

from recap.errors import RecapError

NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
START_TIMEOUT_S = 30


class MCPServerEntry(BaseModel):
    """One server: the command that starts it (the `mcpServers` shape of Claude Desktop)."""

    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str = ""
    enabled: bool = True

    def line(self) -> str:
        return " ".join([self.command, *self.args])


def check_name(name: str) -> str:
    if not NAME.match(name):
        raise RecapError(
            f"{name!r} cannot name a server: lower-case letters, digits, - and _, starting with a letter (e.g. files)"
        )
    return name


def add(name: str, command: str, args: list[str], env: dict[str, str] | None = None, cwd: str = "") -> MCPServerEntry:
    from recap.ai import config

    if not command.strip():
        raise RecapError("give the command that starts the server (e.g. npx -y some-mcp-server)")
    if re.match(r"^https?://", command.strip()):
        raise RecapError(
            "recap's assistant uses MCP servers that run on this computer (a command), not ones reached over "
            "the network (a URL)"
        )
    s = config.load()
    entry = MCPServerEntry(command=command, args=list(args), env=dict(env or {}), cwd=cwd)
    s.mcp_servers[check_name(name)] = entry
    config.save(s)
    return entry


def remove(name: str) -> None:
    from recap.ai import config

    s = config.load()
    if name not in s.mcp_servers:
        raise RecapError(f"no server named {name} (recap ai mcp list)")
    del s.mcp_servers[name]
    config.save(s)


def enable(name: str, on: bool = True) -> None:
    from recap.ai import config

    s = config.load()
    if name not in s.mcp_servers:
        raise RecapError(f"no server named {name} (recap ai mcp list)")
    s.mcp_servers[name].enabled = on
    config.save(s)


def import_file(path: Path) -> list[str]:
    """Add the stdio servers of a Claude Desktop style file ({"mcpServers": {...}}). Returns the names
    added; servers given by URL and recap's own are left out."""
    from recap.ai import config

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RecapError(f"cannot read {path}: {e}") from e
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        raise RecapError(f'{path} has no "mcpServers" section')
    s = config.load()
    added = []
    for raw, entry in servers.items():
        name = re.sub(r"[^a-z0-9_-]+", "-", str(raw).lower()).strip("-")[:32]
        if not isinstance(entry, dict) or not entry.get("command") or not NAME.match(name) or _is_recap(entry):
            continue
        s.mcp_servers[name] = MCPServerEntry(
            command=str(entry["command"]),
            args=[str(a) for a in entry.get("args") or []],
            env={str(k): str(v) for k, v in (entry.get("env") or {}).items()},
            cwd=str(entry.get("cwd") or ""),
        )
        added.append(name)
    config.save(s)
    return added


def _is_recap(entry: dict) -> bool:
    """recap's own server (the assistant already has those tools)."""
    words = [str(entry.get("command", "")), *[str(a) for a in entry.get("args") or []]]
    return "mcp" in words and any(Path(w).stem.lower() == "recap" for w in words)


def _transport(entry: MCPServerEntry):
    try:
        from fastmcp.client.transports import StdioTransport
    except ImportError as e:
        raise RecapError(
            "this recap was installed without the part that lets the assistant use MCP servers "
            "(fastmcp-slim[client]); update recap"
        ) from e
    return StdioTransport(
        command=entry.command,
        args=list(entry.args),
        env=entry.env or None,
        cwd=entry.cwd or None,
        log_file=server_log(),  # (what the server prints: a file, since the app has no terminal to show it)
        # each use starts the server and ends it: fastmcp's default keeps the process alive after the
        # connection closes, tied to an event loop that is gone by then (recap runs one loop per call)
        keep_alive=False,
    )


def server_log() -> Path:
    """Where the servers' own messages (their stderr) go: next to recap's log, on this computer."""
    from recap.logs import log_dir

    path = log_dir() / "mcp-servers.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size > 2_000_000:  # (kept small: the last run matters)
        path.write_text("", encoding="utf-8")
    return path


def tools_of(entry: MCPServerEntry, timeout: float = START_TIMEOUT_S) -> list[tuple[str, str]]:
    """Start the server, ask for its tools and stop it: [(name, what it does)]. RecapError if it does
    not start or answer in time."""
    import anyio

    transport = _transport(entry)

    async def ask():
        from fastmcp.client import Client

        with anyio.fail_after(timeout):
            async with Client(transport, init_timeout=timeout) as client:
                return [(t.name, (t.description or "").strip().splitlines()[0][:200] if t.description else "")
                        for t in await client.list_tools()]  # fmt: skip

    try:
        return anyio.run(ask)
    except TimeoutError as e:
        raise RecapError(f"`{entry.line()}` did not answer within {timeout:.0f} s") from e
    except RecapError:
        raise
    except BaseException as e:  # noqa: BLE001  (whatever a foreign program does when it fails to start)
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        inner = e
        while isinstance(inner, BaseExceptionGroup) and inner.exceptions:
            inner = inner.exceptions[0]
        raise RecapError(f"`{entry.line()}` did not start: {type(inner).__name__}: {inner}") from e


def toolsets(servers: dict[str, MCPServerEntry]) -> tuple[list, list[str], list[str]]:
    """For a conversation: (toolsets, the names in use, what to tell the person about the others).
    Each enabled server is started once here to see that it works; its tools are named
    <server>_<tool>, and each call needs the person's yes."""
    usable, names, problems = [], [], []
    for name, entry in servers.items():
        if not entry.enabled:
            continue
        try:
            n = len(tools_of(entry))
        except RecapError as e:
            problems.append(f"MCP server {name} is left out: {e}")
            continue
        from pydantic_ai.mcp import MCPToolset

        ts = MCPToolset(_transport(entry), id=f"recap-mcp-{name}", init_timeout=START_TIMEOUT_S)
        usable.append(ts.prefixed(name).approval_required())
        names.append(f"{name} ({n} tool{'s' if n != 1 else ''})")
    return usable, names, problems


def is_ours(tool_name: str, servers: dict[str, MCPServerEntry]) -> str | None:
    """The server a tool name belongs to (<server>_<tool>), or None for recap's own tools."""
    for name in sorted(servers, key=len, reverse=True):
        if tool_name.startswith(name + "_"):
            return name
    return None
