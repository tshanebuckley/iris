# 5. Assistants: Claude and other AI apps

[← 4. Results and notebooks](4-results-and-notebooks.md) · [Guide](README.md) · [6. Models and modules →](6-models-and-modules.md)

recap speaks the **Model Context Protocol (MCP)** in both directions:

```mermaid
flowchart LR
    A["Claude Desktop, OpenCode,<br/>Claude Code, VS Code<br/>(any model)"] -- "start recap, use its tools" --> R["recap<br/>(recap mcp)"]
    S["recap's assistant<br/>(any model)"] -- "starts them, uses their tools" --> T["other programs' MCP servers<br/>on this computer"]
```

Both ways are programs started on this computer that talk over stdio. recap does not listen on
the network: there is no HTTP server, so nothing else can reach a workspace through recap.

## Choose your assistant: Claude Desktop, OpenCode, Claude Code or recap's own chat

*As a lab member, I choose the assistant I use once; from then on recap's **Assistant** button opens
it, on the workspace I have open, and it uses recap's own tools.*

| In the app | In a terminal |
|---|---|
| **AI setup** (Home, or **Menu > AI setup...**; the Assistant button brings you there until an assistant is ready), tab *Assistant* | `recap ai assistant` shows the choice |
| *The Assistant button opens:* **Claude Desktop** (chosen already), OpenCode, Claude Code or recap's own chat | `recap ai assistant opencode` |
| **Add recap to Claude Desktop**: Claude Desktop comes up with recap and an **Install** button; press it | `recap mcp --connect default` |
| **Add recap to OpenCode** / **Add recap to Claude Code** | `recap mcp --connect opencode` / `claude-code` |
| **Assistant** (Home, or Menu): opens the chosen assistant | |

What the button then does:

| Assistant | The Assistant button |
|---|---|
| Claude Desktop | brings up Claude Desktop. recap works there on the workspace open in recap, and follows you when you open another |
| OpenCode, Claude Code | opens a terminal in the workspace's folder and starts `opencode` / `claude` there; recap works on that folder |
| recap's own chat | opens recap's chat window, with the AI chosen in AI setup's second tab |

Tick *Only look* before adding to leave out recap's tools that change things. There is nothing to
merge or paste. *Show the other ways (by hand)* shows the entry itself, for doing it yourself, and
`recap mcp --config` prints every app's entry (VS Code too). **What it may see...**, at the bottom,
is the data policy for every assistant (numbers only unless you choose more).

The chat window itself no longer has the AI's settings: they are in **AI setup**, tab *recap's own
chat* (which AI, Settings..., Sign in... or Set up the model...), and the window's **AI setup...**
button opens it.

**Claude Desktop.** recap writes one file, `recap-for-claude-desktop.mcpb` (an *extension*: recap's
name and icon, and how to start this computer's recap), in its settings folder and opens it. Claude
Desktop shows what it is and installs it when you press **Install**. Afterwards, in Claude Desktop
under **Settings > Extensions > recap**, you can name a fixed **Workspace** folder (empty: the one
open in recap), switch **Only look** on or off, or remove recap. If no Install window comes up (Claude Desktop is not installed,
or does not open `.mcpb` files on this computer), the dialog says so: drag the file into Claude
Desktop's window, or press **Write its settings file instead**
(`recap mcp --connect claude-desktop --how settings`), which adds a `recap` entry to
`claude_desktop_config.json` and keeps the file as it was as `<name>.before-recap`; quit Claude
Desktop completely and start it again after that. On Windows that file is in
`%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Roaming\Claude\` when Claude Desktop came from the
Microsoft Store or its installer, and recap writes there.

**Claude Code.** recap runs Claude Code's own command for you (`claude mcp add --scope user recap --
...`), so recap is there in every folder. Without the `claude` command on this computer, the dialog
says so and shows the command to copy.

**OpenCode.** recap adds one entry named `recap` to `~/.config/opencode/opencode.json` (or the file
named by `OPENCODE_CONFIG`) and leaves everything else in it alone; the file as it was is kept as
`<name>.before-recap`. OpenCode has two settings shapes: servers under `mcp.servers` (OpenCode 2)
or directly under `mcp` (OpenCode 1). recap keeps the shape the file already has; for a new file it
asks the installed `opencode --version`, and writes the newer shape when OpenCode is not found
(`--opencode-format v1` or `v2` says which). `recap mcp --disconnect opencode` takes it out.

**Using it:** press **Assistant** and ask, for example, *"Which images of this workspace are not
approved yet?"*. The app asks you before each tool that changes something
(settings, runs, notebooks). What it may see follows your data policy (`recap ai policy`): numbers
only unless you chose more.

**Done when:** the AI app lists recap's tools (workspace_overview, list_images, run_images, ...)
and its answer quotes numbers recap gave it.

**Watch out for:**

- Opening the assistant: recap looks for Claude Desktop in the Start menu (Windows) or Applications
  (Mac), and for `opencode` / `claude` on the PATH. If it finds none, it says so and you open the app
  yourself; recap is in its tools all the same.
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

## Give recap's assistant tools of other programs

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

## Claude and the notebooks

An assistant that has recap added can work on the workspace's marimo notebooks (page 4): it lists
and reads them, reads the **data dictionary** (what every column means) and writes a new version.
recap checks and runs what it wrote before saving, keeps the version it replaces in
`notebooks/.kept/`, and an open notebook shows the new version at once. Ask, for example: *"add a
plot of % active replication by batch to the analysis notebook"*. Each write asks you first.

**Seeing what an open notebook shows.** Claude Desktop, OpenCode and the other apps connected to
recap also reach marimo itself, through recap: which notebooks are open now, their cells, outputs,
errors and the tables in memory. Open the notebook for editing first (Home > **Results**, then
**Edit**), then ask, for example, *"why is the ICP8 plot in my notebook empty?"*. There is nothing
to add in the AI app: recap starts marimo's own MCP server with the notebook and passes its tools
on (`notebook_live_tools`, `notebook_live_call`). That server listens on this computer only and
needs a token only recap knows. These tools look; changes go through `write_notebook`, which asks.

marimo has an AI panel of its own (the sparkle button; choose its model in marimo's settings).
recap writes a `.marimo.toml` into the workspace once, with rules that tell that panel how recap's
data is loaded and where the dictionary is. If the workspace already has that file, it is yours and
recap leaves it alone.
