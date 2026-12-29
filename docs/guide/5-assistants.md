# 5. Assistants: Claude and other AI apps

[← 4. Results and notebooks](4-results-and-notebooks.md) · [Guide](README.md) · [6. Models and modules →](6-models-and-modules.md)

IRIS has no chat of its own. You ask an AI app you already use, and that app uses IRIS's tools:

```mermaid
flowchart LR
    A["Claude Desktop, OpenCode,<br/>Copilot (VS Code), Claude Code"] -- "starts IRIS, uses its tools" --> R["IRIS<br/>(iris mcp)"]
```

IRIS is a program the AI app starts on this computer. It does not listen on the network.

| What an assistant can do | What only you do |
|---|---|
| Look at pictures of your images and masks, make and correct masks as drafts, run counts and analyses, write notebooks and modules | Choose an image's stains; accept a mask; approve |

What the assistant reads goes to the AI provider of the app you chose.

## AI setup: add IRIS to your assistant

Home > **AI setup** (or **Menu > AI setup...**). Choose the app, press **Add IRIS to ...**, then
quit that app completely and start it again.

![AI setup, Claude](../images/ai_setup.png)

| App | What IRIS does | Then |
|---|---|---|
| **Claude Desktop** | Finds its settings file, keeps a copy, takes old IRIS entries out, writes its own | Quit Claude (Windows: its tray icon > Quit; Mac: Cmd+Q) and start it again |
| **OpenCode** (many models, free ones too) | The same in `~/.config/opencode/opencode.json`, with IRIS's skills folder | Quit OpenCode and start it again |
| **GitHub Copilot (VS Code)** | The same in `~/.copilot/mcp-config.json` | In VS Code: **Developer: Reload Window**; use Copilot Chat in *Agent* mode |
| **Claude Code** | Runs `claude mcp add` for you | Nothing |

**Claude Desktop is installed, and IRIS says it found none?** IRIS looks where Claude is usually
installed. For one in another folder or drive, a portable copy, or a Linux package: Menu > **AI
setup** > **Claude is somewhere else...** > *Its settings folder* (the folder with
`claude_desktop_config.json`; in Claude: Settings > Developer > Edit Config shows it) and *Its
program* (what starts Claude, for the Assistant button).

Then ask, in a new chat: *"What is open in IRIS?"*. The **Assistant** button (Home, Menu) opens
the app you chose; it works on the workspace open in IRIS.

| | |
|---|---|
| *Only look* | Leaves out IRIS's tools that change things |
| With two Claude installs | *Add IRIS to this Claude* names both; the one last used first |
| Copies of the settings file | `<name>.before-iris` (once) and dated backups (the newest 5), beside the file |
| IRIS is missing in the app | It was not quit completely; or Claude: Settings > Developer shows IRIS with its error |
| A settings file with comments | IRIS leaves it alone and shows the entry to paste |
| Updating IRIS | Needs none of this again |
| By hand | *Show the other ways* in AI setup; `iris mcp --config` prints every app's entry |

Terminal: `iris mcp --connect claude-desktop` (or `opencode`, `copilot`, `claude-code`),
`iris mcp --disconnect APP`.

### OpenCode

![AI setup, OpenCode](../images/ai_setup_opencode.png)

| | Claude Desktop | OpenCode 2 (desktop app or terminal) |
|---|---|---|
| IRIS's tools, skills, ready-worded requests | yes | yes (requests are slash commands: `/iris:masks`, `/iris:notebook`...) |
| The Assistant button | opens Claude | opens the desktop app on the workspace (else the terminal one) |
| Pictures in the chat | drawn by IRIS's view | OpenCode shows no picture a tool returns; it draws IRIS's view with its experimental setting `mcp_apps` (OpenCode 2.5 or newer), which IRIS switches on (*Draw IRIS's pictures in OpenCode's chat*; untick it to leave it out). An older OpenCode 2 ignores the setting. The PNG files are kept either way |
| Looking at masks | yes | with a model that takes pictures; others can still count, run analyses and write notebooks |

## Ask with one click

**Ask the assistant** (the **Ask AI** button on step 2, the button on step 3, the Menu) lists
requests ready worded.

| Assistant | What opens |
|---|---|
| Claude (desktop app) | A new chat with the request written in its box: press **Enter** there |
| Claude Code | A terminal where it starts on the request |
| OpenCode, Copilot | The app; the request is copied: paste it, or type *go* |

IRIS cannot press Enter in another app. The request is always copied too.

![Ask the assistant](../images/ask_menu.png)

| Request | What the assistant does |
|---|---|
| **Make this image's masks** | The masks step by step; you accept each step (below) |
| **Check this image's masks** | Names the nuclei that look wrong; changes nothing |
| **Explain this image's results** | What the numbers mean, with a picture |
| **A picture of...** | A snapshot of what you describe |
| **An analysis that...**, **A module that...**, **A mask step that...** | Writes it in a module, tests it |
| **A plot or table that...** | Writes or changes a results notebook, and opens it |
| **Flag a region to correct...** | Lists a place of the masks yourself (the selected nucleus, else what the view shows), to send to the assistant |

## An agent makes the masks, you accept each step

The image's stains must be chosen first. Then **Ask the assistant > Make this image's masks**.

| What happens | In the app |
|---|---|
| The agent takes the image | A bar above the steps; the image is **locked**: no drawing, Run or Accept |
| It makes the mask | The masks on screen change as it works |
| It hands the step over | The bar turns blue with its note; the image is yours to look at and correct |
| **You accept** | The step's own **Accept** button. The agent goes on with the next step |
| or **send it back** | **Send back...** with what to fix |
| or **stop it** | **Stop the agent** / **Take over**: the image is yours, with its masks so far as a draft |

![The agent is working: the image is locked](../images/agent_working.png)

![The agent handed the step over](../images/agent_review.png)

The image is also locked, with a line saying who is at it, while the assistant (or a terminal)
counts it again or changes its settings without taking it as an agent; when that is over the image
is shown as it is now. An image you have open with corrections that are not saved is not changed
from outside: the assistant is told to ask you to save a draft first. The assistant cannot choose
stains or delete images.

**What it did** lists every step it took. Nothing counts until you accept: the agent's masks are a
draft saved under its name with "(AI)".

An assistant in a chat works only while its turn runs. After it hands a step over it waits for
your answer once (under a minute), then ends its turn instead of asking again and again. When you
accept a step, send one back or send it a region after that, IRIS brings its chat to the front:
**type `go` there** (what to go on with is copied too). If the chat stays silent, **Open the
assistant** on the bar opens a new chat with the request written in its box. An agent that went
away for good leaves the image locked until you press **Stop the agent**.

**Why it is quicker than it was.** Every tool call is one turn of the assistant, and turns are
what takes time. So the tools that change masks now answer with the new counts and a picture of
what changed; starting, and your accepting a step, answer with what the next step needs; the
assistant gets crops of the places where a decision is made (what an edit changed, the nuclei
close to the ICP8 threshold, a step's doubtful regions) and the whole image only as a small
overview; the pictures it looks at are JPEGs; and the list of nuclei is the doubtful ones only
unless it asks for all. A faster model in the AI app, with extended thinking
off, speeds up every turn that is left.

### Regions to check

As soon as the agent has made a step's masks (and again when it hands the step over, or is
stopped), IRIS lists the low-confidence places of those masks as small pictures above the steps. The same pictures go to the assistant's chat and are kept as PNG
files in the workspace's `snapshots/regions/` folder.

![Regions to check](../images/regions_strip.png)

| Listed by | What |
|---|---|
| **IRIS's checks** | A nucleus much larger or smaller than the others, an outline with deep dents; in step B, a mean ICP8 within 15% of the threshold |
| **the assistant** | The places it says it guessed, with its reason |
| **you** | **Ask the assistant > Flag a region to correct...** |

Click a picture:

![A region](../images/region_window.png)

| Button | What it does |
|---|---|
| **Correct with AI** | Sends the region to the assistant, with what you typed in the box. The image locks until it hands the step over. If the picture does not settle it, the assistant asks you in its chat first (*how many nuclei are here?*). The region comes back marked as corrected, for you to look at |
| **Go to Section** | Shows that part of the image in the main view |
| **Accept** | It is fine: the region leaves the list. This does not accept the mask step |

![Go to Section](../images/region_go_to.png)

![Correct with AI: the image is locked for that region](../images/agent_region.png)

Accepting a step while regions are still listed asks once; yes clears them.

## Pictures: snapshots

Ask for a picture (*"show me the ICP8 channel with the nuclei outlined"*) and the assistant takes a
snapshot: any channels and masks the app has boxes for, a region, the nuclei's numbers. It is a PNG
file in the workspace's `snapshots` folder (**Menu > Snapshots folder**) and is drawn in the chat
where the app draws IRIS's view.

![A snapshot](../images/snapshot.png)

## Skills

IRIS comes with skills: short instructions for one kind of task (make masks, write a module,
write a notebook, how a workspace is organised). The assistant reads the one it needs through
IRIS, so there is nothing to install; OpenCode lists them by itself.

| Optional | How |
|---|---|
| Give Claude the skills before the first word | **AI setup > Save its skills files**, then in Claude: Settings > Capabilities > Skills > Upload skill |
| General science skills (statistics, plots, experimental design, writing; 17 come with IRIS, from [Scientific Agent Skills](https://github.com/K-Dense-AI/scientific-agent-skills) by K-Dense, MIT) | The assistant reads them when you ask for statistics, a figure or a text. All 177: **AI setup > Get all science skills** |

## Notebooks

An assistant can read the workspace's notebooks and the data dictionary, and write a new version.
IRIS runs what it wrote before saving it, keeps the version it replaces, and asks you before each
write. Ask, for example: *"add a plot of % active replication by batch to the analysis notebook"*.

The assistant **opens a notebook the way IRIS does**: in a window of its own, as a report with the
code hidden. It opens one for editing only when you ask for the code.

## Every tool

What the assistant can call, one line each, and which tools ask you first:
[the assistant's tools](../assistant-tools.md).

## Not tried yet

The assistants' tools are tested by calling them directly and through IRIS's MCP server, not with
every real AI app on every system. If an app does not show IRIS, tell the developers what it
says.
