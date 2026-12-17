# 13. Connect AI apps and tools

[← 12. One image, five steps](12-one-image-five-steps.md) · [Guide](README.md)

recap speaks the **Model Context Protocol (MCP)** in both directions:

```mermaid
flowchart LR
    A["Claude Desktop, OpenCode,<br/>Claude Code, VS Code<br/>(any model)"] -- "start recap, use its tools" --> R["recap<br/>(recap mcp)"]
    S["recap's assistant<br/>(any model)"] -- "starts them, uses their tools" --> T["other programs' MCP servers<br/>on this computer"]
```

Both ways are programs started on this computer that talk over stdio. recap does not listen on
the network: there is no HTTP server, so nothing else can reach a workspace through recap.

## US-67 Use recap from Claude Desktop or OpenCode

*As a lab member who uses Claude Desktop, or OpenCode with another model, I connect recap once and
then ask that app about my workspace; it uses recap's own tools.*

| In the app | In a terminal |
|---|---|
| **Menu > Connect AI apps...** (or **Assistant > Connect...**), tab *Use recap from an AI app* | |
| Choose the app; tick *Open this workspace*; tick *Only look* to leave out the tools that change things | `recap mcp WORKSPACE --connect claude-desktop` (or `opencode`), `--read-only` |
| **Connect** | |
| Quit the AI app completely and start it again | |
| **Disconnect** takes recap out again | `recap mcp --disconnect claude-desktop` |
| Claude Code, VS Code: **Copy** the text and paste it | `recap mcp WORKSPACE --config` prints every app's entry |

What **Connect** does: it adds one entry named `recap` to the app's own settings file and leaves
everything else in it alone. The file as it was before recap first changed it is kept next to it
as `<name>.before-recap`.

| App | The file recap writes |
|---|---|
| Claude Desktop, Windows | `%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Roaming\Claude\claude_desktop_config.json` when Claude was installed from the Microsoft Store or its installer (that is the copy it reads), and `%APPDATA%\Claude\claude_desktop_config.json` when that folder exists |
| Claude Desktop, Mac | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Claude Desktop, Linux | `~/.config/Claude/claude_desktop_config.json` |
| OpenCode | `~/.config/opencode/opencode.json` (every project), or the file named by `OPENCODE_CONFIG` |

OpenCode has two settings shapes: servers under `mcp.servers` (OpenCode 2) or directly under `mcp`
(OpenCode 1). recap keeps the shape the file already has; for a new file it asks the installed
`opencode --version`, and writes the newer shape when OpenCode is not found. `--opencode-format v1`
or `v2` says which.

**Using it:** in the AI app ask, for example, *"Open the recap workspace in D:/lab/exp1 and tell me
which images are not approved yet"*. The app asks you before each tool that changes something
(settings, runs, notebooks). What it may see follows your data policy (`recap ai policy`): numbers
only unless you chose more.

**Done when:** the AI app lists recap's tools (workspace_overview, list_images, run_images, ...)
and its answer quotes numbers recap gave it.

**Watch out for:**

- The AI app must be **quit completely** (also from the system tray) and started again; it reads
  its settings only when it starts. Claude Desktop can rewrite its settings while it runs, so
  connect while it is closed.
- A settings file with comments (`opencode.jsonc`) is left alone: recap says so and prints the
  entry to paste.
- An installed recap on Windows is started through `cmd.exe /c recap.bat mcp`: AI apps cannot
  start a batch file by itself. recap writes that for you.
- Which model the AI app uses is its own setting; what recap gives it is the same for all.
- Not tried with the real apps yet: the files and shapes above follow each app's documentation
  (December 2026). If recap's tools do not appear, `recap mcp --config` prints the entry to compare.

## US-68 Give recap's assistant tools of other programs

*As a lab member, I connect another program's MCP server (a file or literature search, the lab's
own tools) so recap's assistant can use it next to recap's tools, with whichever model I chose.*

| In the app | In a terminal |
|---|---|
| **Menu > Connect AI apps...**, tab *Tools for recap's assistant* | |
| **Add...**: a short name and the command that starts the server | `recap ai mcp add files -- npx -y @modelcontextprotocol/server-filesystem D:/papers` |
| **Check**: starts each server and counts its tools | `recap ai mcp check` |
| **On / off**, **Remove** | `recap ai mcp disable NAME`, `enable NAME`, `remove NAME`, `list` |
| **Import...**: the servers of another app's settings file | `recap ai mcp import claude_desktop_config.json` |

The assistant then sees their tools as `<name>_<tool>` (here `files_read_file`, ...). It asks you
**before each call** of one of them, since recap cannot know what another program's tool does, and
it is told to pass them no more of the workspace's data than the call needs. A server that does
not start is left out of the conversation and named in the Assistant window's list; the assistant
still works. What the servers print goes to `logs/mcp-servers.log` in recap's settings folder.

**Done when:** `recap ai mcp check` lists the server's tools, and in the Assistant window an answer
used one after you said yes.

**Watch out for:**

- Only programs started on this computer by a command. A server given as a URL is refused: recap's
  assistant does not connect to MCP servers over the network.
- The servers are yours on this computer (recap's user settings), not the workspace's: a colleague
  opening the same workspace has their own.
- The command must work from a plain terminal first (`npx`, `uvx`, `python` on the PATH).
- What a server does with what it is given (including sending it somewhere) is that program's own
  business. With the data policy *numbers only* the assistant has only numbers to pass, but it can
  pass those. Say no when a call is not what you asked for.
