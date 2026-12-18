# 5. Assistants: Claude and other AI apps

[← 4. Results and notebooks](4-results-and-notebooks.md) · [Guide](README.md) · [6. Models and modules →](6-models-and-modules.md)

recap has no chat of its own (it was removed in 5.17). You ask an AI app you already use, and that
app uses recap's tools through the **Model Context Protocol (MCP)**:

```mermaid
flowchart LR
    A["Claude, OpenCode,<br/>Claude Code, VS Code<br/>(any model)"] -- "start recap, use its tools" --> R["recap<br/>(recap mcp)"]
```

recap is a program the AI app starts on this computer and talks to over stdio. recap does not
listen on the network: there is no HTTP server, so nothing else can reach a workspace through recap.

## Add recap to Claude: one file you upload

*As a lab member, I let Claude work with my recap workspace: recap gives me a plugin file and I
give that file to Claude.*

| Step | In the app | In a terminal |
|---|---|---|
| 1 | **AI setup** (Home, or **Menu > AI setup...**) > **Save recap's plugin for Claude** | `recap mcp --plugin` |
| 2 | recap saves `recap.plugin` in your **Downloads** folder and shows it there | `recap mcp --plugin --to FOLDER` saves it elsewhere |
| 3 | In Claude's desktop app: **Customize > Plugins > Add plugin > Upload plugin**, and choose `recap.plugin` | |

That is all: recap opens nothing of Claude's and edits none of its files. The plugin holds
recap's tools (how Claude starts this computer's recap) and recap's skills (how a workspace is
organised, writing a module, writing a notebook). Tick *Only look* before saving to leave out
recap's tools that change things.

**Using it:** press **Assistant** in recap (it opens Claude once the plugin was saved), or open
Claude yourself, and ask, for example, *"Which images of this workspace are not approved yet?"*.
Claude works on the workspace that is open in recap and follows you when you open another. It asks
you before each tool that changes something (settings, runs, notebooks). What it may see follows
your data policy (**What it may see...** in AI setup, or `recap ai policy`): numbers only unless
you chose more.

**Done when:** Claude lists recap's tools (workspace_overview, list_images, run_images, ...) and
its answer quotes numbers recap gave it.

**Watch out for:**

- **Updating recap does not need a new plugin.** The plugin starts recap through a small script in
  recap's settings folder (`recap.cmd` on Windows, `recap` elsewhere), and each new version's
  installer points that script at itself. Save and upload the plugin again only on another
  computer, or after uninstalling recap with its settings.
- The tools run where Claude runs **on this computer** (Claude's desktop app). Claude in a web
  browser or on a phone gets the skills but cannot start recap.
- If Claude's file chooser does not show `recap.plugin`, make a copy named `recap.zip` and choose
  that: it is a zip file.
- Not tried with the real app yet by the developers: recap's server starts and answers when
  started the way the plugin says, but tell the developers what Claude says if it does not take it.

## OpenCode and Claude Code

| In the app | In a terminal |
|---|---|
| **AI setup**, *The Assistant button opens:* OpenCode or Claude Code | `recap ai assistant opencode` |
| **Add recap to OpenCode** / **Add recap to Claude Code** | `recap mcp --connect opencode` / `claude-code` |
| **Assistant** (Home, or Menu): opens a terminal in the workspace's folder and starts `opencode` / `claude` there | |

**Claude Code.** recap runs Claude Code's own command for you (`claude mcp add --scope user recap --
...`), so recap is there in every folder. Without the `claude` command on this computer, the dialog
says so and shows the command to copy.

**OpenCode.** recap adds one entry named `recap` to `~/.config/opencode/opencode.json` (or the file
named by `OPENCODE_CONFIG`) and leaves everything else in it alone; the file as it was is kept as
`<name>.before-recap`. OpenCode has two settings shapes: servers under `mcp.servers` (OpenCode 2)
or directly under `mcp` (OpenCode 1). recap keeps the shape the file already has; for a new file it
asks the installed `opencode --version`, and writes the newer shape when OpenCode is not found
(`--opencode-format v1` or `v2` says which). `recap mcp --disconnect opencode` takes it out. A
settings file with comments (`opencode.jsonc`) is left alone: recap says so and shows the entry to
paste.

## The other ways for Claude Desktop (by hand)

*Show the other ways (by hand)* in AI setup shows the entry itself, and `recap mcp --config` prints
every app's entry (VS Code too). Two older ways for Claude Desktop are kept there:

- **Open its extension file instead** (`recap mcp --connect claude-desktop`): recap writes
  `recap-for-claude-desktop.mcpb` and opens it; Claude Desktop shows an **Install** button. Its
  settings are then in Claude Desktop under **Settings > Extensions > recap**.
- **Write its settings file instead** (`recap mcp --connect claude-desktop --how settings`): adds a
  `recap` entry to `claude_desktop_config.json` and keeps the file as it was as
  `<name>.before-recap`. Quit Claude Desktop completely (also from the system tray) and start it
  again after that.

Use one way only: the plugin, or one of these.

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
