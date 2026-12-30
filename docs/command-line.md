# The command line

Everything the app does is an `iris` command on the same workspace; `iris COMMAND --help` explains
each. Commands use the workspace of the current folder when none is given.

| To | Command |
|---|---|
| Make a folder of images a workspace | `iris init FOLDER [--from FILE]` |
| Add images, leave some out, take some out | `iris add FILES --batch NAME`, `iris ignore PATH`, `iris delete IMAGE` |
| Say which stain is in which channel (IRIS never guesses) | `iris channels IMAGE... dapi=N icp8=M [STAIN=K] [--marker STAIN]` |
| Tick what to run on an image | `iris plan IMAGE... [-m METHOD] [-a MODULE/ANALYSIS]` |
| Count (each image with its own settings; what is ticked for it) | `iris run [FOLDER] [-i IMAGE] [-m METHOD]` |
| See where every image stands | `iris status [FOLDER]` |
| Find a file (an image's table, masks, pictures; the workspace's own) | `iris files [FOLDER] [-i IMAGE] [-k KIND] [--json]`, `iris files --kinds` |
| Staining batches, metadata | `iris batch assign NAME IMAGE...`, `iris metadata set KEY=VALUE --image IMAGE` |
| An image's settings | `iris settings show IMAGE`, `iris settings set KEY=VALUE --image IMAGE` |
| Notebooks (results, analyses) | `iris notebook analysis`, `iris notebook --analysis MODULE ANALYSIS` |
| Modules and analyses | `iris modules list`, `iris modules run MODULE ANALYSIS` |
| Train and choose models | `iris train [FOLDER]`, `iris models list`, `iris models use VERSION` |
| AI apps | `iris mcp --connect claude-desktop` (also `opencode`, `copilot`, `claude-code`), `iris agent status` |
| Is everything up and connected; the log files | `iris health [FOLDER]`, `iris logs [--prune] [--max-age-days N] [--max-total-mb M]` |
| The app, its icon, uninstalling | `iris gui [FOLDER]`, `iris desktop-icon`, `iris uninstall` |

## Every command

One line each; `iris COMMAND --help` has the options and examples. (This list is checked against
the program by `tests/test_reference_docs.py`.)

| Command | What it does |
|---|---|
| `iris add` | Add images to a workspace: files, or every image in folders (.tif, .tiff, .nd2; subfolders included) |
| `iris agent status` | Every image an AI agent is working on, or has submitted a step of for your review |
| `iris agent stop` | Stop the AI agent's work on an image: it is yours again, with the agent's masks so far as a draft |
| `iris ai assistant` | Which assistant the app's Assistant button opens (no NAME: show it) |
| `iris ai drafts ask-first` | Whether a module an assistant writes waits for you (yes), or is enabled when its tests pass (no, default) |
| `iris ai drafts auto` | Change what happens when a draft's tests pass: enable it automatically (--on), or wait for you (--off) |
| `iris ai drafts discard` | Delete a draft |
| `iris ai drafts enable` | Make a draft one of the workspace's modules (after you have read it): tests, release, lock |
| `iris ai drafts list` | The workspace's module drafts |
| `iris ai drafts review` | Show a draft: its history and every file, to read before enabling it |
| `iris ai science-skills` | General science skills for the assistant: iris ai science-skills [--fetch \| --remove] |
| `iris batch assign` | Put images in a staining batch (an image is in at most one) |
| `iris batch delete` | Delete a batch and its settings; its images stay, in no batch |
| `iris batch list` | Batches, their images and their settings |
| `iris batch remove` | Take images out of their batch |
| `iris batch rename` | Rename a batch (its images and settings stay) |
| `iris channels` | Say which stain is in which channel of images: iris channels IMAGE... dapi=N icp8=M [STAIN=K ...] |
| `iris compare` | Compare two runs on the same images |
| `iris delete` | Take images out of the workspace for good (recoverably): the app's right-click > Delete.. |
| `iris desktop-icon` | Put an IRIS icon on the desktop that opens the app (`iris gui`) |
| `iris files` | Where the workspace's files are: each image's file, its tables, masks and pictures, and the workspace's own (settings, database, notebooks, the latest run's summary) |
| `iris gui` | Open the IRIS desktop app |
| `iris health` | Whether IRIS's parts are up and agree: the app, the assistant and its connection (on this workspace? this version of IRIS?), images locked by an agent or a run, the notebook server, the... |
| `iris ignore` | Leave images (or whole folders) out of the workspace; without paths, list what is ignored |
| `iris init` | Make a folder of images a workspace: its settings file iris.yaml and iris-data/ |
| `iris logs` | IRIS's log files: where they are, what each start of the app, a run, a training and an AI app's connection wrote, and how long they are kept |
| `iris mcp` | Let AI apps work with a workspace: IRIS as an MCP server (Claude Desktop, OpenCode, Claude Code...) |
| `iris metadata export` | Write the workspace's metadata as a YAML file (workspace, batches, images): to fill in or share |
| `iris metadata import` | Set metadata from a YAML file: for the workspace, batches by name and images by file name or pattern |
| `iris metadata set` | Record facts about the images: for the whole workspace, a batch (--batch) or images (--image) |
| `iris metadata show` | Every image's metadata, one line per image |
| `iris models compare` | Score the model in use and every saved version on all images with corrected masks |
| `iris models export` | Write a trained StarDist version (its weights, thresholds and config) to a .zip |
| `iris models import` | Bring in StarDist weights as the next version of this workspace |
| `iris models list` | Trained model versions in a workspace, with their validation scores and the one in use |
| `iris models use` | Segment the whole workspace with this model version (written into iris.yaml) |
| `iris modules add` | Add a module to the workspace and lock its exact version |
| `iris modules export` | Pack a module (as locked in this workspace) as NAME-VERSION.irismod, for a computer without internet |
| `iris modules github-login` | Save a GitHub token (fine-grained, with Contents read/write on your module repositories) |
| `iris modules history` | Your module's commits and versions (and, with --diff, what changed since the last commit) |
| `iris modules import` | Add a module from a .irismod file (made with `iris modules export`), checking its hash |
| `iris modules list` | The workspace's modules (source, locked version, what each offers) and its counting methods |
| `iris modules lock` | Write iris-modules.lock from iris-modules.yaml (exact versions, commits and hashes) |
| `iris modules new` | Start a module of your own in modules/NAME (a template with an analysis, a skill and a test) |
| `iris modules promote` | Make a module's newest version the default: what images not started yet begin with |
| `iris modules publish` | Push your module's commits and released versions to GitHub, to share and pin it elsewhere |
| `iris modules release` | Release a version of your module: tests must pass; then it is committed and tagged vVERSION |
| `iris modules remove` | Remove a module from the workspace (its files stay where they are) |
| `iris modules results` | Saved analysis results, and whether each still matches what the workspace would make now |
| `iris modules run` | Run a module's analysis on images; results go to processed/.../<image>/modules/<module>/<source>/ |
| `iris modules sync` | Make every locked module available here, exactly as locked (offline: from the cache) |
| `iris modules test` | Run a module's tests (built-in modules too) |
| `iris modules use-pipeline` | Make a counting method the active one: what the app shows and `iris run` uses by default |
| `iris notebook` | Open a marimo notebook of a workspace: analysis (results across images: plots, tables, CSV), measure (try an analysis on one image, then save it or run it on all), or your own |
| `iris plan` | What to run on images: iris plan IMAGE... [-m METHOD ...] [-a MODULE/ANALYSIS ...] |
| `iris remove-older` | Delete older installed versions of IRIS next to this one (the installers run this) |
| `iris run` | Run IRIS on one image of a workspace, with that image's own settings: iris run FOLDER -i IMAGE |
| `iris settings clear` | Remove all of a batch's or an image's settings (the app: Guided mode > Clear this image's settings) |
| `iris settings export` | Write the workspace's whole settings file (iris.yaml) to share or reuse |
| `iris settings import` | Make a settings file the workspace's settings (iris.yaml is backed up first) |
| `iris settings set` | Set an image's settings: iris settings set --image IMAGE KEY=VALUE .. |
| `iris settings show` | An image's effective settings: what differs from iris.yaml, and which level set it |
| `iris settings unset` | Remove values from a batch or an image: the level above applies again |
| `iris status` | List the images in a workspace and what has been done to each |
| `iris template` | Write a commented settings file, to start workspaces from: `iris init FOLDER --from FILE` |
| `iris threshold` | Threshold one channel, or a merge of channels, and count the objects: the app's Raw image tab |
| `iris train` | Fine-tune the segmentation model on your corrected masks; saved as a new version |
| `iris unignore` | Bring ignored images (or folders) back into the workspace (see `iris ignore`) |
| `iris uninstall` | Remove the installed IRIS: the program, its desktop icons and its Settings > Apps entry |
| `iris validate` | Check a workspace's settings (or a settings file to start one from) without running anything |

## Settings overview

See `config_template.yaml` (or `iris template`) for every key with comments.

| Section | Main settings |
|---|---|
| `input` | channel indices, `exclude_regions` (blank burned-in timestamps / scale bars); which images: every image in the workspace except `.irisignore` |
| `normalization` | `vrc_range`: fix it per imaging session from an infected control |
| `segmentation` | `method` (`stardist` recommended; `classical`), `diameter`, `merge` (false for StarDist), `fragment_merge` |
| `fragments` | thresholds for `fragment_merge` |
| `measurement` | ICP8+ call: `icp8_min_mean` (one threshold on the nucleus's mean ICP8); VRC, stage and marker settings |
| `filters` | `min_focus`, `min_circularity`, `min_area` / `max_area`, `exclude_border` + `border_max_missing` |
| `qc` | warning thresholds and count-range steps |
| `output` | label images, QC images; the folder of a comparison run (`iris run --settings`) |

## Logs

Every command and the app print their start-up details in the terminal (version, where IRIS is
installed, Python, system, the log file, where telemetry goes), and `gui`, `run` and `train` also what they do. `--log-level DEBUG|INFO|WARNING` (or `IRIS_LOG_LEVEL`) changes how
much. Everything is also kept in `logs/iris.log` in the user settings folder (Windows
`%APPDATA%\iris`, Mac and Linux `~/.config/iris`), and each run has its own log in
`processed/runs/<date>/`.

Nothing is sent anywhere unless you name an OpenTelemetry server:

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 iris gui   # messages and timings (runs, images)
```

IRIS uses Pydantic's Logfire SDK and structlog for this (`src/iris/logs.py`), with Logfire's own
service switched off: any OpenTelemetry collector, Jaeger, Grafana or similar receives it.

## Environment variables

None is needed. Each changes one thing for the commands started with it.

| Variable | What it does |
|---|---|
| `IRIS_LOG_LEVEL` | `DEBUG`, `INFO` or `WARNING`: how much is printed and logged (as `--log-level`) |
| `IRIS_LOG_FILE=0` | No log file in the settings folder |
| `IRIS_CONFIG_DIR` | The folder for this user's settings, logs and saved sign-ins, in place of `%APPDATA%\iris` / `~/.config/iris` |
| `IRIS_SECRETS_FILE` | Keep sign-ins in this file, not in the computer's password store (computers without one) |
| `IRIS_MODULE_CACHE` | The folder downloaded modules are kept in |
| `IRIS_OFFLINE=1` | Never fetch a module: use what is in the cache, or a `.irismod` file |
| `IRIS_WORKSPACE` | The workspace a notebook uses when it is opened without `--workspace` |
| `IRIS_FAST=0` | Do not use the compiled steps (`iris-fast`); the results are the same |
| `IRIS_KEEP_MB` | How much memory IRIS may use to keep what it worked out from an image (default 256) |
| `IRIS_SYSTEM_GL=0` | Linux: do not look for the system's OpenGL driver (NixOS) |
| `IRIS_QT_FILE_DIALOGS=1` | Use Qt's own file dialogs, not the system's |
| `IRIS_NO_SUPERVISOR=1` | `iris gui` is the app itself, without the process that restarts it after a crash (debugging) |
| `IRIS_MCP_READ_ONLY=true` | `iris mcp` offers only the tools that look (as `--read-only`) |
| `IRIS_NO_ICON=1`, `IRIS_QUIET_INSTALL=1`, `IRIS_KEEP_OLDER=1` | The installer: no desktop icon; no message at the end; keep older versions |
| `IRIS_CLAUDE_DESKTOP`, `IRIS_CLAUDE_DESKTOP_CONFIG` | For a Claude Desktop IRIS does not find by itself (another folder or drive, a portable copy, a Linux package): its program (what the Assistant button opens), and its settings file `claude_desktop_config.json` or the folder that holds it (where IRIS is added). The same two can be chosen in Menu > AI setup > Claude is somewhere else... |
| `IRIS_NO_PRELOAD=1` | Do not load StarDist when the app starts: the first run loads it then (about 700 MB of memory less until that run) |
| `IRIS_NIX_GL=system` or `mesa` | The Nix install ([install.md](install.md#nix)): use only the system's graphics driver, or only Nix's Mesa |
| `IRIS_NIX_FHS=1` or `0`, `IRIS_NIX_NO_FAST=1` | The Nix package `iris-pixi` ([install.md](install.md#nix)): run in an FHS environment or not; do not build the compiled steps |
| `IRIS_SLOW_TESTS=1`, `IRIS_REQUIRE_FAST=1`, `IRIS_SETUP_REPO`, `IRIS_SHOTS_TO` | For developers: run the slow tests; fail a bundle without `iris-fast`; the repository IRIS Setup installs from; where the screenshots go |

IRIS sets a few itself for the processes it starts (`IRIS_LAUNCHER`, `IRIS_APP`, `IRIS_GUI_CHILD`,
`IRIS_SESSION_LOG`, `IRIS_END_MARKER`, `IRIS_AFTER_CRASH`, `IRIS_MODULE_UNDER_TEST`): leave those alone.

## Using IRIS from Python

```python
from pathlib import Path
from iris import process_file
from iris.runner import run_workspace
from iris.workspace import open_workspace

ws = open_workspace(Path("examples"))
img = ws.status()[0]  # images: name, batch, counts, state, ...
cfg = ws.resolve(img["sha256"]).cfg  # its settings: iris.yaml → batch → image
res = process_file(cfg, ws.image_path(img["sha256"]))  # labels, per-nucleus table, exclusions
run = run_workspace(ws, progress=lambda i, n, path, info: print(i, n))
```

The library never prints; see [`architecture.md`](architecture.md) for the module
map, the stable interface, progress/cancel hooks and settings schemas for GUI forms.
