# Architecture

IRIS (Image Reasoning and Interpretation System) is a library with a thin command line on top. Everything the CLI does can be done from
Python without printing, which is how a GUI (napari, Qt, web) should use it.

What each step of the pipeline does to an image, and why: [pipeline.md](pipeline.md).

## Modules

Arrows point from a module to what it uses; there are no cycles.

```
cli ─┬──► runner ────────────────────────────► pipeline ──► filters ──► config
gui ─┤         │                                     │  └──► measure ──► geometry
     │         └──► runlog                           │  └──► segment ──► geometry
     │                                               └──► qc, io
     ├──► train ──► evaluate ──► pipeline, compare
     │        └──► workspace ──► db (SQLModel, Alembic), levels, settingsfile, usersettings
     ├──► compare ──► io
     ├──► modules (manager) ──► loader, spec, store, vcs, github ──► secrets
     │        └──► runner, pipeline (count_image: the run's counting method, a module's or IRIS's own)
     ├──► corrected (a corrected mask's table and ICP8 marks; mask_and_table for analyses, Masks tab, training)
     ├──► ai (agent) ──► tools ──► workspace, runner, modules, ai.drafts
     │        └──► providers, auth, copilot, config ──► secrets
     ├──► mcp_server ──► ai.tools (the same tools, for AI apps over MCP)
     └──► notebook ──► notebooks/*.py (marimo) ──► notebook_data ──► workspace, modules, quantify
modules/builtin/quantify ──► quantify (pure functions on arrays)
errors: used everywhere
```

| Module | Responsibility | Use from a GUI? |
|---|---|---|
| `config` | Pydantic models for every YAML section; `TEMPLATE`; `load_config`. | Yes: settings forms (see below). |
| `io` | Read images (TIFF, Fiji hyperstacks, RGB exports, Nikon ND2 through the `nd2` package: Z projected, several time points or positions refused), blank `exclude_regions`, file hashes. | Yes. |
| `segment` | Channel combination; classical / StarDist segmentation; merging; small bodies. | Yes, for previews. |
| `geometry` | Ellipse fitting, clipped-nucleus estimates, circularity. | Rarely. |
| `measure` | Per-nucleus intensities, infection call, focus and clipping features. | Via `pipeline`. |
| `filters` | Final filters and the kept/excluded split. | Via `pipeline`. |
| `qc` | Per-image warnings and count ranges. | Via `pipeline`. |
| `pipeline` | `process_image` / `process_file` (one image, pure), split into `segment_stage` (slow) and `finish_stage` (fast); `count_image` (the run's counting method: a module's `ModuleCounter`, set by `use_pipeline`, else IRIS's own); `run_batch` (writes outputs; `jobs` > 1: images counted in worker processes, written in order). | **Main entry point.** |
| `compare` | Cross-run and cross-method summaries. | Yes. |
| `workspace` | A folder of images with one settings file (`iris.yaml`: every level of the settings), an optional `.irisignore` and one database (`iris-data/iris.db`): images, runs (and whether each image is up to date), corrected masks and their approval, batch membership, model versions (and which is used). `open_workspace`, `init_workspace`; moves settings older versions kept in the database into `iris.yaml` when it opens a workspace. | Yes: the app's data model. The CLI and the app call the same methods. |
| `settingsfile` | Edit `iris.yaml` keeping its comments (ruamel.yaml): the workspace's own sections and the `batches:` / `images:` entries. | Via `workspace`. |
| `ignore` | `.irisignore`: which images a workspace leaves out (gitignore-like lines). | Via `workspace`. |
| `transfer` | Export and import whole settings files (with a backup of iris.yaml; optionally with their trained model in one `.zip`) and StarDist model versions (`.zip` with `iris_model.yaml`; any StarDist model folder or zip can be imported). | Via the CLI and the app. |
| `stardist_worker` | StarDist in a helper process (`python -m iris.stardist_worker`): the app turns it on so its own process never loads TensorFlow; `segment.stardist_labels` and the app's training use it. | Via `segment`, the app. |
| `modelpath` | Finds a model named in the settings: trained versions are relative to the workspace folder, whatever folder IRIS was started in. | Via `segment`, `workspace`. |
| `layout` | Where a workspace keeps its files: `raw/` and `processed/`, mirrored, by batch; `Organizer` moves images and outputs to match batches (and reorganizes older workspaces once), updating the database, iris.yaml's `images:` entries and run logs; `iris-data/moves.csv`. Never moves files from outside the workspace. | Via `workspace`. |
| `db`, `migrations` | SQLModel tables; version check, backup and Alembic upgrade when a workspace is opened. | Via `workspace`. |
| `evaluate` | Score a segmentation against edited masks (F1, precision, recall, count error); `mask_references` (the images training and model comparison use). | Yes. |
| `logs` | Logging: structlog renders IRIS's messages in the terminal and `logs/iris.log`; Logfire's SDK sends them, with spans, to an OpenTelemetry server only if `OTEL_EXPORTER_OTLP_ENDPOINT` is set. | `iris.logs.configure()` in scripts. |
| `uninstall` | Remove an installed copy (its folder after the process exits), its icons and its Settings > Apps entry; never workspaces. | Via the CLI and Windows' Settings > Apps. |
| `train` | Fine-tune StarDist on edited masks; versioned models; comparison. | Yes (Training panel). |
| `explore` | Looking at raw channels: `merge` (scaled channels, one weighted, the brightest kept), `threshold` (IRIS's classical method, Otsu and watershed, on any channel), `classify` (the ICP8+ call for any mask). | Yes (`iris threshold`, the channel views). |
| `levels` | Settings per staining batch and image on top of the workspace's: allowed keys, merge, diff, `nest` / `flatten` (iris.yaml's layout), `settings_hash` (the out-of-date check). Stored in iris.yaml by `workspace`. | Yes: the run, tuning, training and guided mode use it. |
| `gui` (package) | `iris gui`: Home (the image list, `gui/home.py`, `gui/main_panel.py`) and the image window with its four steps (`gui/window.py`, `gui/steps.py`: Image, Channels, Masks, Results; `workflow` says which are open); the analysis's window and opening notebooks (`gui/results.py`); every dialog through `gui/messages.py`; Training in its own window; `gui/connect.py`: connecting AI apps and the assistant's MCP servers; one app per user; the OpenGL check and NixOS driver setup. See `docs/gui.md` for the command behind every button. | It is the GUI. `gui/home.py`: the main menu (workspace, contexts = images by stain combination, `Workspace.contexts`); `gui/method_window.py`: a method's own window (About, Settings, Training); `results.AnalysisWindow`: one analysis in its own window; `gui/lightview.py`: the tray of open images, `picture` (an image as RGB with outlines) and the Compare window, IRIS's own drawing (napari stays the one active view). |
| `desktop` | `iris desktop-icon`: per-OS shortcut that runs `iris gui`; replaces IRIS's old icons. | Only for the icon command. |
| `runner` | `run_workspace`: the whole `iris run` and the app's Run buttons (batch, run log, recorded in the workspace); `run_pipeline(path)` the same for a workspace given as a path; `settings_file=` for comparison runs. Every run is a workspace run. | Yes, for runs. |
| `runlog` | Log file setup, config diffs, package versions. | Indirectly. |
| `modules` (package) | Modules: `api` (what module code uses: `Module`, `ImageContext`, `make_result`, `measure_objects`; the module API version, `API_VERSION`), `spec` (the manifest, `iris-modules.yaml`, `iris-modules.lock`), `manager` (`ModuleManager`: add, lock, sync, run analyses, counting methods (`Method`: a pipeline with its settings, preview, tuning and training; `ModuleCounter`, picklable for worker processes), the active method, `preview`, new; tests, release, publish), `loader` (importing a module's code, compatibility: module API, IRIS version, Python packages), `store` (the per-computer cache by content hash, `.irismod` files), `vcs` (git with dulwich), `github`, `testing` (made-up images for module tests), `pins` (what made each run and saved analysis: module, required modules, counting run or corrected mask, analyses used; why a saved result is out of date), `builtin/hsv1-nuclei` (IRIS's counting as a module) and `template`. See [modules.md](modules.md). | Yes (the Modules window). |
| `ai` (package) | IRIS for AI apps: `tools` (what an AI may call: plain functions taking a context with the workspace; those that change something are in `NEEDS_APPROVAL`; given to AI apps by `mcp_server`), `config` (the data policy; which app the Assistant button opens), `launch` (adding IRIS to Claude, OpenCode or Claude Code, and opening it), `drafts` (modules an AI wrote: reviewed and enabled by a person, or automatically when the person chose that for the draft), `skills/` (how-tos the AI reads). IRIS's own chat (Pydantic AI, the built-in model, its MCP clients) was removed in 5.17. | `tools`, `drafts`. |
| `quantify` | Measurements on arrays, no files: `regions` (nucleus, cell, cytoplasm), `background`, `detect_spots` (LoG, median + k·MAD) and `count_spots`, `pixel_colocalization` (Pearson, Spearman, Manders with Costes / Otsu thresholds, overlap, Li's ICQ, Costes randomization), `segment_objects` and `object_colocalization` (overlap or nearest-neighbour distance, random-placement expected value), `localization` (N/C), `radial_profile`, `spot_positions`. The standard module `modules/builtin/quantify` offers them as analyses. | Yes, and in notebooks and scripts. |
| `steps` | The steps of an image's masks as components, without Qt: `Step` (name, title, module, after / before, needs, make), IRIS's four (`BUILT_IN`), the ones modules declare with `@MODULE.step` (`module_steps`), their order for an image (`for_image`, `ordered`), labels and states, and a module step's mask (`load_mask`, `save_mask`, `make`). The Masks tab and `agentwork` walk the same list. | Yes: `steps.for_image(ws, sha)`. |
| `safewrite` | Files that two programs use (the app, the assistant's connection, a terminal): `write_text` / `write_json` put a file in place in one step (tried again on Windows while a reader has it open), `read_json`, and `one_at_a_time(marker)`: one process at a time for a read-change-write or an upgrade (a marker file made in one step, kept fresh, re-entrant). Used for an image's agent record, regions, plan and locks, `iris.yaml`, the user settings, the modules' lock, the database upgrade and the scan. | No. |
| `yamlio` | `load(text)`: `yaml.safe_load` with libyaml's reader when it is there (settings and module files are read many times per action). | No. |
| `graph` | What can be done with an image, as a dependency graph, without Qt: stains → methods (counting, a marker mask per other stain, methods made of others: a module's `needs`) → analyses (shown once a ticked method has run; `ready`, `waiting`, `done`). `of(ws, sha)`; `Graph.methods`, `analyses`, `pull` (what something needs comes with it), `dependents` (what goes when it is unticked), `any_ready` (Results opens); `diagram(ws, sha)`: the graph as columns of boxes and edges, for the picture `gui/graphview.py` draws (Menu > Graph of this image...). | Yes: `graph.of(ws, sha).methods()`. |
| `plan` | What to run on an image, without Qt: the methods and analyses a person ticked among those `graph` offers (`options`, `get`, `set`; `plan.json` in the image's folder; a marker mask is the image's marker in its settings), and doing it (`by_method`, `run_analyses` in dependency order, `run`). An image's stains are chosen by a person (`Workspace.set_stains`, `channels_chosen`, `markers`): nothing is guessed, and `run_workspace` counts no image before. | Yes: `plan.set(ws, sha, analyses=["quantify/icp8_signal"])`, `plan.run(ws, [sha])`. |
| `ai.prompts` | The requests a person makes of the assistant with one click, in words (`PROMPTS`, `text`): the app's Ask the assistant menu and the prompts of `iris mcp`. | Yes: `prompts.text("analysis", ws, sha, "counts ...")`. |
| `agentwork` | An AI agent's work on one image's masks, without Qt: the record `iris-data/agent/<sha>.json` (`begin`, `check`, `submit`, `review`; the person's `answer`, `stop`), the masks as the editor opens them (`load_edit`, `save_edit`: always a draft, its own latest draft written over), `edit_masks` (operations on `gui.editing.OutlineEdit`), `segment`, `set_threshold`, `summary`, `picture`; pictures with every switch of the app (`view_options`, `render`) and `snapshot` (a PNG in the workspace's `snapshots/`, shown in the chat through the MCP App view `mcp_server.SNAPSHOT_VIEW`). | Yes: `agentwork.edit_masks(ws, sha, ops, by)`. |
| `mcp_server` | `iris mcp`: an MCP server (the `mcp` SDK, stdio) offering `ai.tools`' functions to AI apps, each marked read-only, writes-results or changes (`ToolAnnotations`); `--read-only` leaves out the changing ones; previews follow the AI policy; IRIS's and modules' skill files as `iris://skills/...` resources; `client_config`, `client_text` for `--config`; `add_to_claude_desktop` writes a Claude Desktop extension (`write_extension`: an `.mcpb` with a manifest naming this IRIS's launcher; the workspace and only-look are its settings) and opens it; `connect` / `disconnect` write IRIS into Claude Desktop's or OpenCode's own settings file (`client_files`: where each keeps it). With no workspace named, a `Session` serves the folder it was started in if that is a workspace, else follows the workspace open in IRIS's app (`app_workspace`). stdio only: no HTTP, IRIS never listens on the network. | No (it is for AI apps). |
| `notebook`, `notebook_data`, `notebooks/` | `iris notebook` and the app's Results button / Tools menu: copies a marimo notebook (`analysis`, `measure`, `starter`) into the workspace's `notebooks/` and starts `marimo run` or `edit` (`--mcp`: marimo's own MCP server); from the app, one server per workspace on its notebooks/ folder (`serve`), shown in an app window (`show`). `notebook_data`: what the notebooks read (images with counts, saved analyses as tables, one image's context, running an analysis live, overlays). | `notebook.launch`. |
| `notebook_authoring`, `widgets` | Notebooks an AI writes (`write`: checked with `marimo check` and a run on the workspace before they replace anything; the old version kept in notebooks/.kept/); `widgets.image_view`: an anywidget of the image with clickable nuclei for notebooks. | Via the assistant, MCP and notebooks. |
| `corrected` | Corrected masks' ICP8 marks and their tables (`measure_mask`: IRIS's measurements, the person's mark or else IRIS's call); `mask_and_table`: an image's mask with the table that belongs to it (corrected, else the method's run). | Yes (the Masks step). |
| `secrets` | Keys and tokens in the system's password store (keyring), or a private file where there is none. | Via `ai`, `modules`. |
| `cli` | Typer commands (`cli_modules`: `iris modules`; `cli_ai`: `iris ai`): argument parsing, messages, exit codes. Nothing else. | No. |
| `usersettings` | This person's settings on this computer (their name, recent workspaces, the assistant's choices): one YAML file in the user settings folder. | Yes. |
| `workflow` | The four steps of one image (image, channels, masks, results) and the sub-steps of Masks (A nuclei, B ICP8+, C VRC, D marker): which are done, which is next, which are locked. | Yes. |
| `errors` | `IrisError`, `ConfigError`, `Cancelled`. | Catch these. |
| `stains` | Which stains an image holds (chosen by a person, never guessed) and when it was taken; what Home groups images by. | Yes. |
| `stats` | An image's descriptive statistics for every source it has (automatic masks, approved and draft corrected masks). | Yes. |
| `overlap` | Nuclei that overlap: the label image plus the labels hidden beneath it (`under`), and the operations on both. | Via `corrected`. |
| `exports` | An image's masks as files a person asks for (each mask alone, as it is now) and what they are called. | Yes. |
| `fileindex` | Where a workspace's files are, from the database (`files` table) instead of a search of the folders: `iris files`. | Yes. |
| `metadata_io` | Metadata in and out of a workspace as one YAML document (fill it in elsewhere, bring it back). | Yes. |
| `phone_link` | The mobile device link: an image's metadata sent from a phone over Bluetooth after scanning a QR code (lablink). | Via `gui/phone`. |
| `dictionary` | The data dictionary of IRIS's own tables: what every column of a counting run means. | Yes. |
| `memo` | What IRIS works out from an image alone (normalised channels, smoothed ICP8, the marker mask), kept in memory for the next measurement. | No. |
| `fast` | Faster versions of the slowest steps with the same results: the compiled `iris-fast` (Rust) when installed, else the plain step. | No. |
| `compat` | Files written before 5.10 (the ICP8 call was named "infected" / "VRC+") read under the names used now. | No. |
| `renamed` | IRIS was called recap up to 6.x: a recap workspace's files are renamed on opening, recap's settings folder is copied once. The `recap` package beside `iris` passes old imports on. See [install.md](install.md#coming-from-recap). | No. |
| `ai.science` | General science skills for the assistant (statistics, plots, experimental design), from Scientific Agent Skills; fetched on request. | No. |

## Public interface

Names importable from `iris` directly (lazily, so `import iris` is fast):

```python
from iris import load_config, process_image, process_file, run_batch, run_pipeline
from iris import PipelineConfig, Result, RunResult, IrisError, ConfigError, Cancelled
```

These are the stable interface: changing their signatures or return types is a major version
change. Everything else is internal and may change in minor versions; if a GUI needs it, promote
it to the public list and add a test.

### A workspace

```python
from iris.workspace import open_workspace, init_workspace

ws = open_workspace(Path("experiment"))  # or init_workspace(folder, settings_from=None)
ws.settings()  # iris.yaml as a PipelineConfig
rows = ws.status()  # per image: batch, counts, state (up to date / out of date / not run), ...
r = ws.resolve(sha)  # an image's settings: r.cfg, r.sources, r.batch, r.reason
ws.save_effective("batch", sha, edited_cfg, keys)  # store edited values at a level (only the differences)
ws.update_level("image", sha, {"filters.min_focus": 0.6}, reason="dim")  # = iris settings set
ws.use_model("stardist", 2)
ws.report()
ws.import_count(image, xml_file)
ws.ignore([image_or_folder])
ws.unignore([...])
ws.delete_images([sha])  # files and records to iris-data/deleted/<stamp>/ (deleted.json)
ws.set_channels([sha], "image", dapi=2, vrc=1, reason="...")  # or "batch", "workspace"
ws.images()  # .irisignore; images() leaves ignored ones out
ws.image_folder(sha)
ws.run_dir(stamp)
ws.organize()  # processed/.../<image>/, processed/runs/<stamp>/
ws.current_path(old_path)
ws.sha_of(path)  # follow IRIS's moves (iris-data/moves.csv)
ws.keep_previous_outputs(sha)  # before a run: current -> previous/, previous -> zip
```

### One image (previews, interactive work)

```python
cfg = ws.resolve(sha).cfg  # or: raw, cfg, sha = load_config(Path("settings.yaml"))
# (a file's batches: and images: are not part of cfg)
res = process_file(cfg, Path("image.tif"))  # or process_image(cfg, dapi, vrc, neuron)
res.labels  # int array, 0 = background, 1..n = counted nuclei (rows of res.table)
res.table  # pandas DataFrame, one row per counted nucleus (docs/output_columns.md)
res.excluded_labels  # nuclei removed by filters; res.excluded has their rows and reasons
res.dapi_n, res.vrc_n  # normalised channels (0-1) for display
res.n_small_bodies, res.n_excluded, res.merges
```

`process_image` is pure: no files, no printing, no global state except a model cache
(`segment._MODELS`) so StarDist loads once per process. In the app, StarDist runs in
the helper process (`stardist_worker`), and its cache is there.

For live previews, run `pipeline.segment_stage` once (the slow part: normalisation and
StarDist) and `pipeline.finish_stage` for each change of the fast settings
(fragment merging, filters, infection call), as `evaluate.score_config` does.

### A batch

```python
from iris.runner import run_workspace

result = run_workspace(
    ws,
    images=None,  # or a list of image paths
    progress=lambda i, n, path, info: ...,  # after each image; info = that image's summary row
    cancel=lambda: stop_requested,  # checked before each image
)
result.status  # "completed" | "cancelled"
result.files  # paths of image_summary, all_nuclei, run log, final config, ...
```

Run it in a worker thread; `progress` is called from that thread. On cancel, outputs of the
images already finished are still written. Errors: `ConfigError` (invalid settings or files),
`Cancelled` (the cancel callback said stop). Logging goes to the `iris` logger;
attach your own handler to show it in the GUI.

### Settings forms

The settings are pydantic models with types, ranges and descriptions, so a GUI can generate
its forms instead of hard-coding them:

```python
schema = PipelineConfig.model_json_schema()  # JSON Schema: types, defaults, min/max, descriptions
cfg = PipelineConfig.model_validate(form_values)  # the same validation as the YAML file
```

Saving `cfg.model_dump(mode="json")` as YAML gives a file `iris run` accepts. To change a
workspace's iris.yaml without losing its comments, use `settingsfile.set_values` (or
`Workspace.update_level("workspace", "", values)`).

### Modules and AI apps

```python
from iris.modules.manager import ModuleManager

mm = ModuleManager(ws.root)  # reads iris-modules.yaml / .lock
mm.status()  # name, version, source, state, what each offers
mm.add("github:OWNER/REPO", version=">=1,<2")
rows = mm.run_analysis(ws, "hsv1-nuclei", "infection_summary", [img["sha256"]])

from types import SimpleNamespace

from iris.ai import tools

ctx = SimpleNamespace(deps=tools.Deps(ws=ws), tool_call_approved=True)
print(tools.image_summary(ctx, "img1.tif"))  # the same function an AI app calls
```

AI apps reach these tools through MCP (`iris.mcp_server.build_server(root, read_only=True)`); the
AI app asks the person for approval (from each tool's annotations). `mcp_server.write_plugin()`
saves the plugin file for Claude; `desktop.stable_launcher()` is the script AI apps start IRIS
with, rewritten by each version's installer.

```python
from iris import notebook_data as nd, quantify as q

ctx = nd.image_context(ws, "img1.tif")  # an image's channels, mask and table
t = q.pixel_colocalization(ctx.channel("icp8"), ctx.channel("marker"), ctx.require_labels(), randomizations=100)
numbers, table = nd.load_analysis(ws, "quantify", "spots")  # saved results of every image
```


## Processes, locks and health

IRIS has no daemon. Several processes can work on one workspace at once, and each says what it
is doing in small files that the others read.

```mermaid
flowchart LR
    W["iris gui<br/>(the watcher)"] -->|starts, waits| A["the app"]
    C["an AI app<br/>(Claude, OpenCode)"] -->|starts| M["iris mcp"]
    T["a terminal"] --> R["iris run ..."]
    A & M & R -->|locks, heartbeats| F[("iris-data/locks<br/>settings folder: run/, logs/")]
```

| Part | Module | What it does |
|---|---|---|
| The watcher | `supervise.py` | `iris gui` starts the app as a process of its own and stays. An app that ends without its goodbye is a crash: the watcher writes how it ended and what it printed last into that start's log, and starts it again once, with a notice |
| Locks | `busy.py` | Taken where a change is made (`runner.run_workspace`, `agentwork.set_values`), by whoever makes it: the app locks an open image for that long and shows it again afterwards. Two-way: the app marks the image a person has open, and one with unsaved corrections is not changed from outside. An agent that takes an image waits until the app has locked it |
| Agent records | `agentwork.py` | One file per image an agent works on: status, step, the person's answer; a second file says that the agent is waiting (`listening`), so the app knows when to open the assistant again |
| Heartbeats | `health.py` | The app and `iris mcp` each keep `run/<kind>-<pid>.json` in the settings folder: alive, on which workspace, which version. `report()` (`iris health`, Menu > Health check...) puts them together with the locks, the agent records, the database and the logs |
| Logs | `logs.py` | One file per start of the app, a run, a training and an AI app's connection, named by its start time; crashes below Python (faulthandler), errors nobody caught and Qt's own complaints go into it. Pruned at each start by `logs.max_age_days` and `logs.max_total_mb` of the user settings |

Every such file names the process that wrote it and is touched every few seconds. One whose
process is gone, or that was not touched for 15 to 20 seconds, counts for nothing and is removed:
a crash never leaves an image locked. What IRIS cannot see is a program that writes into the
workspace without IRIS (an assistant's own script): the instructions tell assistants not to.


## Conventions

- Library code never prints and never exits: it logs, returns results and raises `IrisError`s.
- A function that changes an image's results or settings holds the image while it does
  (`busy.hold`); a button's handler that can fail says so (an error nobody caught is shown and
  logged, not fatal: `gui/app.report_errors`).
- Images are loaded as `(channel, y, x)` float32; label images are integers, 0 = background.
- Every user-visible output column is documented in `docs/output_columns.md` (checked by a test).
- Changes that an AI app can make are tools marked `requires_approval` in `ai/tools.py`;
  tools return numbers and text; `show_image` returns a picture, and the tools that change masks
  (`start_mask_work`, `segment_nuclei`, `edit_masks`, `set_icp8_threshold`, an answered
  `wait_for_review`) return their numbers with a picture of the result (`tools.WithPicture`; JPEG),
  so that an assistant needs fewer turns. Masks an agent makes are drafts, made
  through `agentwork` (one small file per image ties the agent and the app together: status, step, the
  person's answer, a log); accepting exists only in the app.
- Settings live in `config.py` only; a new setting needs a field (with description), a line in
  `TEMPLATE`, and a test.
