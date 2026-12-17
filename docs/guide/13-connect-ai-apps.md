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
| **Menu > Connect AI apps...** (or **Assistant > Connect...**, or **Use Claude Desktop** in the Assistant window) | |
| **Claude Desktop** (chosen already): **Add recap to Claude Desktop**. Claude Desktop comes up with recap and an **Install** button: press it | `recap mcp WORKSPACE --connect default` |
| **OpenCode**: **Add recap to OpenCode**, then start OpenCode again | `recap mcp WORKSPACE --connect opencode` |
| **Claude Code**: **Copy the command**, paste it into a terminal | `recap mcp WORKSPACE --config` prints every app's entry |
| **VS Code**: **Copy the entry**, paste it into `.vscode/mcp.json` | |

Tick *Open this workspace* to start on the open workspace, and *Only look* to leave out the tools
that change things (`--read-only`). There is nothing to merge or paste for Claude Desktop and
OpenCode. *Show the other ways (by hand)* shows the entry itself, for doing it yourself.

**Claude Desktop.** recap writes one file, `recap-for-claude-desktop.mcpb` (an *extension*: recap's
name and icon, and how to start this computer's recap), in its settings folder and opens it. Claude
Desktop shows what it is and installs it when you press **Install**. Afterwards, in Claude Desktop
under **Settings > Extensions > recap**, you can change the **Workspace** folder, switch **Only
look** on or off, or remove recap. If no Install window comes up (Claude Desktop is not installed,
or does not open `.mcpb` files on this computer), the dialog says so: drag the file into Claude
Desktop's window, or press **Write its settings file instead**
(`recap mcp --connect claude-desktop --how settings`), which adds a `recap` entry to
`claude_desktop_config.json` and keeps the file as it was as `<name>.before-recap`; quit Claude
Desktop completely and start it again after that. On Windows that file is in
`%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Roaming\Claude\` when Claude Desktop came from the
Microsoft Store or its installer, and recap writes there.

**OpenCode.** recap adds one entry named `recap` to `~/.config/opencode/opencode.json` (or the file
named by `OPENCODE_CONFIG`) and leaves everything else in it alone; the file as it was is kept as
`<name>.before-recap`. OpenCode has two settings shapes: servers under `mcp.servers` (OpenCode 2)
or directly under `mcp` (OpenCode 1). recap keeps the shape the file already has; for a new file it
asks the installed `opencode --version`, and writes the newer shape when OpenCode is not found
(`--opencode-format v1` or `v2` says which). `recap mcp --disconnect opencode` takes it out.

**Using it:** in the AI app ask, for example, *"Open the recap workspace in D:/lab/exp1 and tell me
which images are not approved yet"*. The app asks you before each tool that changes something
(settings, runs, notebooks). What it may see follows your data policy (`recap ai policy`): numbers
only unless you chose more.

**Done when:** the AI app lists recap's tools (workspace_overview, list_images, run_images, ...)
and its answer quotes numbers recap gave it.

**Watch out for:**

- An extension is made for this computer and this recap: after installing a new recap version, or
  on another computer, press **Add recap to Claude Desktop** again.
- After the settings-file way, the AI app must be **quit completely** (also from the system tray)
  and started again. Claude Desktop can rewrite its settings while it runs, so do it while it is
  closed. The extension way needs neither.
- A settings file with comments (`opencode.jsonc`) is left alone: recap says so and shows the
  entry to paste.
- An installed recap on Windows is started through `cmd.exe /c recap.bat mcp`: AI apps cannot
  start a batch file by itself. recap writes that for you.
- Which model the AI app uses is its own setting; what recap gives it is the same for all.
- Not tried with the real apps yet. The extension follows the published MCPB manifest (0.3), and
  recap starts and answers when run the way the manifest says, but Claude Desktop itself has not
  installed one of these files. If the Install window does not accept it, use the settings-file way
  and tell the developers what Claude Desktop said.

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
