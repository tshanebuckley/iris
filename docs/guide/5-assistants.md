# 5. Assistants: Claude and other AI apps

[← 4. Results and notebooks](4-results-and-notebooks.md) · [Guide](README.md) · [6. Models and modules →](6-models-and-modules.md)

recap has no chat of its own (it was removed in 5.17). You ask an AI app you already use, and that
app uses recap's tools through the **Model Context Protocol (MCP)**:

```mermaid
flowchart LR
    A["Claude, Copilot (VS Code),<br/>OpenCode, Claude Code<br/>(any model)"] -- "start recap, use its tools" --> R["recap<br/>(recap mcp)"]
```

recap is a program the AI app starts on this computer and talks to over stdio. recap does not
listen on the network: there is no HTTP server, so nothing else can reach a workspace through recap.

## Add recap to Claude Desktop: recap edits its settings file for you

*As a lab member, I let Claude work with my recap workspace without editing a JSON file myself.*

Claude Desktop lists the programs it may start in one file, `claude_desktop_config.json`. recap
finds that file, keeps a copy, and writes its own entry.

| Step | In the app | In a terminal |
|---|---|---|
| 1 | Install Claude Desktop, start it once and sign in | |
| 2 | **AI setup** (Home, or **Menu > AI setup...**): the page names the settings file it found, and any recap entry already in it | |
| 3 | **Add recap to Claude** | `recap mcp --connect claude-desktop` |
| 4 | **Quit Claude Desktop completely** (Windows: right-click its icon in the system tray > Quit; Mac: Cmd+Q). Closing the window is not enough | |
| 5 | Start Claude Desktop again and ask, in a new chat, *"What is open in recap?"* | |

What step 3 does, and reports line by line:

- **Finds the file.** Windows: `%APPDATA%\Claude\` and, for Claude from the Microsoft Store, WinGet or
  `claude-setup.exe`, `%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Roaming\Claude\` (recap makes
  that folder and the file if they are not there yet); Mac:
  `~/Library/Application Support/Claude/`; Linux: `~/.config/Claude/`. With two installs, the list
  **Add recap to this Claude** names both, the one last used first: recap is written to the one
  chosen there (or to *Every one found*), and the choice is kept.
- **Keeps a copy** beside it before every change: `claude_desktop_config.recap-backup-<date>-<time>.json`
  (the newest 5 are kept) and, once, `claude_desktop_config.json.before-recap` (the file as it was
  before recap first touched it). To go back, quit Claude and copy one of them over the file.
- **Takes old recap entries out**: any server named `recap`, `recap-...` or `recap_...`, and any
  server that starts a program called recap with `mcp` (for example one that points at an older
  version's folder). Two recap entries would show every tool twice, and one that points at a removed
  folder fails when Claude starts. Other servers and every other setting stay as they are.
- **Writes the current entry** and reads the file back to check it is valid JSON.
- Says so if recap's older **extension** is also installed in Claude (remove it there: Settings >
  Extensions), and if Claude is running now.

**Using it:** press **Assistant** in recap (it opens Claude), or open Claude yourself. Claude works
on the workspace that is open in recap and follows you when you open another. It asks you before
each tool that changes something. It can look at pictures of your images and masks; what it reads
goes to the AI provider of the app. Tick *Only look* before
adding to leave out recap's tools that change things.

**Done when:** Claude lists recap's tools (workspace_overview, list_images, run_images, ...) and
its answer quotes numbers recap gave it.

**Watch out for:**

- **Updating recap does not need this again.** The entry starts recap through a small script in
  recap's settings folder (`recap.cmd` on Windows, `recap` elsewhere), and each new version's
  installer points that script at itself.
- **recap is missing in Claude:** it was not quit completely (step 4), or Settings > Developer shows
  recap with an error; *Open Logs Folder* there has `mcp-server-recap.log`.
- **The file is not plain JSON** (a comment, a missing comma): recap leaves it exactly as it is and
  says so. Fix it in Claude (Settings > Developer > Edit Config) or restore a copy, then try again.
- **Show its settings file** (under *the other ways*) opens the folder with the file and its copies;
  **Remove from its settings file** takes every recap entry out.
- The tools run where Claude runs **on this computer** (Claude's desktop app), not in a web browser.
- **Other ways** (under *Show the other ways*): *Save its plugin file instead* (`recap mcp --plugin`:
  you upload `recap.plugin` in Claude under Customize > Plugins; an organization can switch that
  off) and *Open its extension file instead* (`recap mcp --connect claude-desktop --how extension`).
- Not tried with the real app by the developers on every system: tell them what Claude says if it
  does not show recap.

## GitHub Copilot in VS Code

*As a student, I use the assistant my GitHub account already includes.*

GitHub Copilot is free for verified students (GitHub Education) and runs inside VS Code; its
*Agent* mode can use recap's tools.

| Step | In the app | In a terminal |
|---|---|---|
| 1 | Install VS Code and sign in to GitHub in it with the account that has Copilot | |
| 2 | **AI setup**, *The Assistant button opens:* GitHub Copilot (VS Code) > **Add recap to GitHub Copilot (VS Code)** | `recap mcp --connect copilot` |
| 3 | In VS Code: Ctrl+Shift+P > **Developer: Reload Window** | |
| 4 | **Assistant** in recap opens VS Code in the workspace's folder; open Copilot Chat, choose **Agent**, and ask *"What is open in recap?"* | |

recap writes Copilot's own settings file, `~/.copilot/mcp-config.json` (or `$COPILOT_HOME`), the same
way as Claude's: a dated copy, old recap entries out, everything else kept. A recap entry left in
VS Code's older per-user `mcp.json` is taken out too (with a copy), so the tools do not appear
twice. If recap is missing in the chat: Ctrl+Shift+P > **MCP: List Servers** > recap > Start, whose
output says why. An older VS Code that does not read Copilot's file: `recap mcp --config` prints
the entry for `.vscode/mcp.json`. Not tried with the real VS Code by the developers yet.

## OpenCode and Claude Code

OpenCode works with many models: free ones, and one that runs on this computer, so nothing has to
leave it. recap works with **OpenCode 2 and its desktop app** as it does with Claude: the same
tools, the same skills, the same ready-worded requests.


| In the app | In a terminal |
|---|---|
| **AI setup**, *The Assistant button opens:* OpenCode or Claude Code | `recap ai assistant opencode` |
| **Add recap to OpenCode** / **Add recap to Claude Code** | `recap mcp --connect opencode` / `claude-code` |
| **Assistant** (Home, or Menu): opens OpenCode's desktop app on the workspace's folder when this computer has it; else a terminal in that folder running `opencode` (Claude Code: `claude`) | |

**Claude Code.** recap runs Claude Code's own command for you (`claude mcp add --scope user recap --
...`), so recap is there in every folder. Without the `claude` command on this computer, the dialog
says so and shows the command to copy.

**OpenCode.** recap adds one entry named `recap` to `~/.config/opencode/opencode.json` (or the file
named by `OPENCODE_CONFIG`) and leaves everything else in it alone; a copy of the file is kept
before each change, as for Claude, and old recap entries are taken out. OpenCode has two settings shapes: servers under `mcp.servers` (OpenCode 2)
or directly under `mcp` (OpenCode 1). recap keeps the shape the file already has; for a new file it
asks the installed `opencode --version`, and writes the newer shape when OpenCode is not found
(`--opencode-format v1` or `v2` says which). `recap mcp --disconnect opencode` takes it out. A
settings file with comments (`opencode.jsonc`) is left alone: recap says so and shows the entry to
paste. A file whose only departure from plain JSON is a comma before a closing bracket, as in
OpenCode's own examples, is read and written back without those commas.

With OpenCode 2 (the desktop app reads the same file) recap's entry also says:

- `"codemode": false`: recap's tools are on the model's own tool list and not behind OpenCode's
  Code Mode, so a picture a tool returns (a snapshot, the masks) reaches the model as a picture, and
  a small free model calls the tools directly.
- `"skills"`: recap's skills folder, so OpenCode lists recap's skills by itself (`@make-masks`
  loads one by hand). The assistant can also read them, and the science skills, with `read_skill`.

What is the same and what differs from Claude:

| | Claude Desktop | OpenCode 2 (desktop or terminal) |
|---|---|---|
| recap's tools, with the person approving changes | yes | yes (OpenCode's permissions decide what asks) |
| Skills | uploaded, or read through recap | listed from recap's folder, or read through recap |
| Ready-worded requests | + > recap | slash commands: `/recap:masks`, `/recap:analysis`, `/recap:notebook`... |
| The Assistant button | opens Claude | opens the desktop app on the workspace (a link, `opencode://open-project`) |
| Pictures in the chat (snapshots, regions to check) | drawn in the chat by recap's view | the picture goes to the model, and the PNG file is kept (Menu > Snapshots folder). OpenCode's desktop app does not show a picture a tool returns; it draws recap's view only with its experimental setting `experimental.mcp_apps` (OpenCode 2.5 or newer). recap switches it on when it adds itself (**Draw recap's pictures in OpenCode's chat** in AI setup, ticked as it comes; not for an `opencode` command older than 2.5). An OpenCode 2 older than 2.5 ignores the setting (OpenCode 2 drops settings it does not know), so nothing breaks there: the pictures are then only files. Untick it and add recap again (or `recap mcp --connect opencode --no-pictures-in-chat`) to have recap take out what it put in |
| Notebooks | opened by recap (`open_notebook`) | the same |
| Looking at masks | yes | only with a model that takes pictures; others can still count, run analyses and write notebooks |

After adding recap, quit OpenCode and start it again. Free models are chosen in OpenCode's own
model list; recap does not choose the model.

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

## Ask for something with one click

*As a lab member, I do not have to know how to word a request: recap words it, with the tools and
the skill the assistant should use.*

**Ask the assistant** (the arrow of the button on the Masks tab, the button on Results, and Menu)
lists requests ready worded. Those ending in ... ask you for the rest of the sentence. recap copies
the request, opens your assistant, and you paste it (Claude Code gets it as it starts).

| Request | What the assistant does |
|---|---|
| **Make this image's masks** | The masks step by step; you accept each step (below) |
| **Check this image's masks** | Looks at them and names the nuclei that look wrong; changes nothing |
| **Explain this image's results** | What the numbers mean and what looks unusual, with a picture |
| **A picture of...** | A snapshot of what you describe |
| **An analysis that...** | Writes a new analysis (a measurement of each image) in a module, tests it, runs it |
| **A module that...** | Writes a new module: another way to segment or count |
| **A mask step that...** | Adds a step to the masks through a module |
| **A plot or table that...** | Writes or changes a results notebook |

The same requests are prompts of recap's server: in Claude, **+ > recap** lists them, each with the
text of its skill attached.

## Pictures: snapshots

The assistant sees pictures of your images but cannot hand you a file by itself. Ask for a
picture (*"show me the ICP8 channel with the nuclei outlined"*) and it takes a **snapshot**:

| | |
|---|---|
| What it can show | The same things the app has boxes for: each channel (by its stain), each mask (nuclei, VRC, marker, a module step's), a region, the nuclei's ids. One channel or one mask at a time, or all together |
| Where it goes | A PNG file in the workspace's `snapshots` folder (**Menu > Snapshots folder**), at up to 4096 pixels. Drag it into the chat, a document or an email |
| In the chat | Claude Desktop draws it under the tool call (recap's snapshot view). If your app does not, open the file |

recap cannot put a file into the assistant's own cloud workspace: only what the assistant types
reaches it. The file on your computer is the copy to keep.

## Skills: how the assistant knows the way

recap comes with skills: short instructions for one kind of task (make masks, write a module,
write a notebook, how a workspace is organised; modules bring their own). The assistant reads the
one it needs through recap's tool `read_skill`, so there is nothing to install. Without them it
explores tool by tool, which is slow.

To give Claude the skills before the first word, upload them: **AI setup > Save its skills
files** (or `recap mcp --skills`), then in Claude **Settings > Capabilities > Skills > Upload
skill**, one file at a time. This is optional.

**General science skills.** recap also carries 17 skills from
[Scientific Agent Skills](https://github.com/K-Dense-AI/scientific-agent-skills) by K-Dense (MIT):
statistics and statistical power, experimental design, plots and figures, exploratory data
analysis, microscopy image analysis (CellProfiler, pathology slides), data frames, and scientific
writing and review. The assistant reads them the same way (`read_skill`, names `science-...`) when
you ask for statistics, a figure or a text. The whole collection (177 skills, about 27 MB) is
downloaded only if you ask: **AI setup > Get all science skills**, or
`recap ai science-skills --fetch`. It goes into recap's settings folder. recap never runs the
skills' scripts.

## An agent makes the masks, you accept each step

*As a lab member, I let an assistant work through an image's settings and masks, and I decide at
each step whether its result stands.*

Press **Ask the assistant** on the image's Masks tab: recap copies the request and opens your
assistant; paste it there (or type *go*). The image's stains must have been chosen first (step 2):
the assistant does not choose them, and recap does not guess. Or ask in your own words, for example: *"Make the masks
of img3.tif in recap, step by step."* It then works
through the same four sub-steps as you would on the Masks tab: **A Nuclei**, **B ICP8+**, **C VRC**,
**D marker**.

| What happens | In recap's app | What the agent uses |
|---|---|---|
| The agent takes the image | A bar above the steps: *"Claude is working on A Nuclei. The image is locked."* The Channels and Masks pages are greyed; drawing, Run and Accept are off. Anything you had not saved is kept as a draft first | `start_mask_work` |
| It looks | | `show_image` (a picture with the outlines and each nucleus's number; a region to zoom), `snapshot` (a picture for you, kept as a file), `list_nuclei` (per nucleus: centre, area, mean ICP8, call) |
| It makes the mask | The masks on screen change as it works (your view and the step stay) | `segment_nuclei` (settings, then a run), `edit_masks` (draw, erase, delete, split, merge, move, wand; ICP8 calls; VRC and marker tools), `set_icp8_threshold` |
| It submits the step | The bar turns blue: *"Claude finished A Nuclei and waits for you"*, with its note. The image is unlocked: look, correct by hand if you like | `submit_step`, then `wait_for_review` |
| **You accept** | The step's own **Accept** button. The agent goes on with the next step and the image locks again | (none: the agent cannot accept) |
| or **you send it back** | **Send back...** and a note on what to fix. The agent works on the same step again | the note comes back from `wait_for_review` |
| or **you stop it** | **Stop the agent** (while it works) or **Take over** (while it waits). The image is yours, with its masks so far as a draft; every tool of the agent's refuses this image until you ask it to go on | `recap agent stop IMAGE` does the same |

### Regions to check: where the masks are low-confidence

When the agent submits a step, recap lists the places of that step's masks that nobody is sure of:

| Listed by | What |
|---|---|
| **recap's own checks** | A nucleus much larger than the others (several drawn as one?), much smaller (a piece, debris?), an outline with deep dents; in step B, an ICP8 mean within 15% of the threshold |
| **the assistant** | What it says it guessed (`submit_step`'s `unsure`), with its reason and the question it would ask |
| **you** | **Ask the assistant > Flag a region to correct...**: the selected nucleus, else what the view shows now, with what is wrong there |

They appear above the steps as a row of small pictures (the arrows move through them; nothing is
shown when there are none). The same pictures go to the assistant's chat with its `submit_step`
answer, and are kept as PNG files in the workspace's `snapshots/regions/` folder. Click a picture:
the region opens in a window of its own with why it is listed and three buttons.

| Button | What it does |
|---|---|
| **Correct with AI** | Sends the region to the assistant, with what you typed in the box if anything. While it waits for your review it starts on it at once; otherwise your request is copied and the assistant opens, as with *Ask the assistant*. If the picture does not settle it, the assistant asks you in its chat first (*how many nuclei are here?*). It changes only that region and submits again; the region comes back marked as corrected, for you to look at. **The image is locked from the moment you press it** (no edits, no run, no accept), as while an agent works, and the bar says which region the assistant is on, or that recap is waiting for it to start; it unlocks when the assistant hands the step over. If the assistant never comes, **Stop the agent** gives the image back |
| **Go to Section** | Shows that part of the image in the main view, on its mask step, to look closely or correct it by hand |
| **Accept** | It is fine as it is: the region leaves the list. This does not accept the mask step |

Accepting a step while some of its regions are still listed asks once (*N regions to check are
still listed. Accept the step anyway?*); yes clears them. What you cleared stays cleared when the
assistant submits again. The assistant can read the list with `regions_to_check`; it cannot clear
a region.

**Steps a module adds.** A module can add a step anywhere among A to D (for example *Nucleoli* after
the nuclei). The assistant can write such a module itself; once its tests pass, the step has its own
button on the Masks tab (with its own settings form and Add / Erase / Delete) and its place in the loop. [Modules](../modules.md) describes the interface.

**Module versions.** An image keeps the version of a module its work started with, so a module
that the assistant changes while working on another image does not alter this one, and what you
accepted stands. The step's page names the version; *Use MODULE VERSION for this image* moves this
image on when you want it. A version an assistant made is used only by the image it was made for
until you press *Make MODULE VERSION the default for new images*.

**What it did** lists every step the agent took on the image. `recap agent status` lists every
image in work.

**Done when:** every sub-step is accepted (the image's masks are approved, as when you do it
yourself) and the bar is gone.

**Watch out for:**

- **Nothing counts until you accept.** The agent's masks are a draft saved under its name with
  "(AI)"; statistics, analyses and training go on using the last approved masks.
- **The agent sees pictures of the image.** They go to the AI provider of the app you chose.
- **The bar says how long ago the agent last did something.** An agent that went away (its chat
  was closed) leaves the image locked: press **Stop the agent**.
- **The AI app may ask you to allow each tool.** In Claude and Copilot you can allow recap's mask
  tools for the chat; they only change the agent's own draft.
- The agent and you are two programs on the same workspace: the app looks for the agent's changes
  once a second. Another image's step that waits for you is said once in the messages.
- Not tried with a real AI app by the developers yet: the loop is tested with the tools called
  directly and through recap's MCP server.

## Claude and the notebooks

An assistant that has recap added can work on the workspace's marimo notebooks (page 4): it lists
and reads them, reads the **data dictionary** (what every column means) and writes a new version.
recap checks and runs what it wrote before saving, keeps the version it replaces in
`notebooks/.kept/`, and an open notebook shows the new version at once. Ask, for example: *"add a
plot of % active replication by batch to the analysis notebook"*. Each write asks you first.

**How an assistant shows a notebook.** With the tool `open_notebook`: recap opens it the way the app
opens a report, in a window of its own, as a **report** (controls and results; the code is hidden).
The assistant does not start marimo itself and does not hand you a browser address. It opens a
notebook for editing (the code shows) only when you ask for the code. The window closes when the AI
app that started recap closes.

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
