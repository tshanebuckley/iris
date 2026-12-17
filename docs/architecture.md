# Architecture

recap (Reconstruction of Cellular Architecture and Phenotypes) is a library with a thin command line on top. Everything the CLI does can be done from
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
     │        └──► runner, pipeline (count_image: the run's counting method, a module's or recap's own)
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
| `segment` | Channel combination; classical / StarDist / Cellpose segmentation; merging; small bodies. | Yes, for previews. |
| `geometry` | Ellipse fitting, clipped-nucleus estimates, circularity. | Rarely. |
| `measure` | Per-nucleus intensities, infection call, focus and clipping features. | Via `pipeline`. |
| `filters` | Final filters and the kept/excluded split. | Via `pipeline`. |
| `qc` | Per-image warnings and count ranges. | Via `pipeline`. |
| `pipeline` | `process_image` / `process_file` (one image, pure), split into `segment_stage` (slow) and `finish_stage` (fast); `count_image` (the run's counting method: a module's `ModuleCounter`, set by `use_pipeline`, else recap's own); `run_batch` (writes outputs; `jobs` > 1: images counted in worker processes, written in order). | **Main entry point.** |
| `compare` | Cross-run and cross-method summaries. | Yes. |
| `workspace` | A folder of images with one settings file (`recap.yaml`: every level of the settings), an optional `.recapignore` and one database (`recap-data/recap.db`): images, runs (and whether each image is up to date), corrected masks and their approval, batch membership, model versions (and which is used). `open_workspace`, `init_workspace`; moves settings older versions kept in the database into `recap.yaml` when it opens a workspace. | Yes: the app's data model. The CLI and the app call the same methods. |
| `settingsfile` | Edit `recap.yaml` keeping its comments (ruamel.yaml): the workspace's own sections and the `batches:` / `images:` entries. | Via `workspace`. |
| `ignore` | `.recapignore`: which images a workspace leaves out (gitignore-like lines). | Via `workspace`. |
| `transfer` | Export and import whole settings files (with a backup of recap.yaml; optionally with their trained model in one `.zip`) and StarDist model versions (`.zip` with `recap_model.yaml`; any StarDist model folder or zip can be imported). | Via the CLI and the app. |
| `stardist_worker` | StarDist in a helper process (`python -m recap.stardist_worker`): the app turns it on so its own process never loads TensorFlow; `segment.stardist_labels` and the app's training use it. | Via `segment`, the app. |
| `modelpath` | Finds a model named in the settings: trained versions are relative to the workspace folder, whatever folder recap was started in. | Via `segment`, `workspace`. |
| `layout` | Where a workspace keeps its files: `raw/` and `processed/`, mirrored, by batch; `Organizer` moves images and outputs to match batches (and reorganizes older workspaces once), updating the database, recap.yaml's `images:` entries and run logs; `recap-data/moves.csv`. Never moves files from outside the workspace. | Via `workspace`. |
| `db`, `migrations` | SQLModel tables; version check, backup and Alembic upgrade when a workspace is opened. | Via `workspace`. |
| `evaluate` | Score a segmentation against edited masks (F1, precision, recall, count error); `mask_references` (the images training and model comparison use). | Yes. |
| `logs` | Logging: structlog renders recap's messages in the terminal and `logs/recap.log`; Logfire's SDK sends them, with spans, to an OpenTelemetry server only if `OTEL_EXPORTER_OTLP_ENDPOINT` is set. | `recap.logs.configure()` in scripts. |
| `uninstall` | Remove an installed copy (its folder after the process exits), its icons and its Settings > Apps entry; never workspaces. | Via the CLI and the app. |
| `train` | Fine-tune StarDist / Cellpose on edited masks; versioned models; comparison. | Yes (Training panel). |
| `explore` | Looking at raw channels: `merge` (scaled channels, one weighted, the brightest kept), `threshold` (recap's classical method, Otsu and watershed, on any channel), `classify` (the ICP8+ call for any mask). | Yes (the Raw image and Masks tabs, `recap threshold`). |
| `levels` | Settings per staining batch and image on top of the workspace's: allowed keys, merge, diff, `nest` / `flatten` (recap.yaml's layout), `settings_hash` (the out-of-date check). Stored in recap.yaml by `workspace`. | Yes: the run, tuning, training and guided mode use it. |
| `gui` (package) | `recap gui`: Home (the image list, `gui/home.py`, `gui/main_panel.py`) and the image window with its five steps (`gui/window.py`, `gui/steps.py`: Image, Channels, Settings, Masks, Results; `workflow` says which are open); the analysis's window and opening notebooks (`gui/results.py`); every dialog through `gui/messages.py`; Training in its own window; `gui/connect.py`: connecting AI apps and the assistant's MCP servers; one app per user; the OpenGL check and NixOS driver setup. See `docs/gui.md` for the command behind every button. | It is the GUI. `gui/home.py`: the main menu (workspace, contexts = images by stain combination, `Workspace.contexts`); `gui/method_window.py`: a method's own window (About, Settings, Training); `results.AnalysisWindow`: one analysis in its own window; `gui/lightview.py`: the tray of open images, `picture` (an image as RGB with outlines) and the Compare window, recap's own drawing (napari stays the one active view). |
| `desktop` | `recap desktop-icon`: per-OS shortcut that runs `recap gui`; replaces recap's old icons. | Only for the icon command. |
| `runner` | `run_workspace`: the whole `recap run` and the app's Run buttons (batch, run log, recorded in the workspace); `run_pipeline(path)` the same for a workspace given as a path; `settings_file=` for comparison runs. Every run is a workspace run. | Yes, for runs. |
| `runlog` | Log file setup, config diffs, package versions. | Indirectly. |
| `modules` (package) | Modules: `api` (what module code uses: `Module`, `ImageContext`, `make_result`, `measure_objects`; the module API version, `API_VERSION`), `spec` (the manifest, `recap-modules.yaml`, `recap-modules.lock`), `manager` (`ModuleManager`: add, lock, sync, run analyses, counting methods (`Method`: a pipeline with its settings, preview, tuning and training; `ModuleCounter`, picklable for worker processes), the active method, `preview`, new; tests, release, publish), `loader` (importing a module's code, compatibility: module API, recap version, Python packages), `store` (the per-computer cache by content hash, `.recapmod` files), `vcs` (git with dulwich), `github`, `testing` (made-up images for module tests), `pins` (what made each run and saved analysis: module, required modules, counting run or corrected mask, analyses used; why a saved result is out of date), `builtin/hsv1-nuclei` (recap's counting as a module) and `template`. See [modules.md](modules.md). | Yes (the Modules window). |
| `ai` (package) | The assistant (Pydantic AI and Pydantic AI Harness): `agent` (the agent, its skill catalogue, `Session` with approvals), `launch` (which assistant the Assistant button opens: Claude Desktop, OpenCode, Claude Code or recap's own chat; adding recap to it in one step; opening it, the terminal ones in the workspace's folder), `mcp_clients` (MCP servers the person connected to the assistant: programs on this computer started over stdio, `MCPToolset` of Pydantic AI, each call asked first, their tools named `<server>_<tool>`; kept in the user settings), `tools` (what the AI may call: recap's library functions, each change marked as needing approval, previews gated by the data policy), `drafts` (modules the AI writes or changes, in `modules/drafts/`; enabled automatically when their tests pass if the person chose so when the draft was started, else by a person), `local` (the built-in model: Qwen3.5-4B in llama.cpp's `llama-server`, started on the first message on 127.0.0.1 with its own key; installing the model file from a file, a release's parts or a download, SHA-256 checked; `split_model` for releases; `check`: does it work on this computer, on what and how fast), `gpu` (llama.cpp's GPU build, Vulkan or Metal, pinned and SHA-256 checked, installed into the user's data folder; `choices`: the GPU build first when it should run, the CPU build as the fallback; a failure to start is remembered), `providers` (the built-in model, Claude, Azure OpenAI / Foundry, Copilot, OpenAI, Gemini, Ollama, any Pydantic AI model), `auth` (API keys; Microsoft sign-in with MSAL), `copilot` (the Microsoft 365 Copilot Chat API as a Pydantic AI model; text only, tool calls written as text), `config` (the chosen AI and the data policy, in the user settings), `skills/` (recap's own skill files). | Yes (the Assistant window). |
| `quantify` | Measurements on arrays, no files: `regions` (nucleus, cell, cytoplasm), `background`, `detect_spots` (LoG, median + k·MAD) and `count_spots`, `pixel_colocalization` (Pearson, Spearman, Manders with Costes / Otsu thresholds, overlap, Li's ICQ, Costes randomization), `segment_objects` and `object_colocalization` (overlap or nearest-neighbour distance, random-placement expected value), `localization` (N/C), `radial_profile`, `spot_positions`. The standard module `modules/builtin/quantify` offers them as analyses. | Yes, and in notebooks and scripts. |
| `mcp_server` | `recap mcp`: an MCP server (the `mcp` SDK, stdio) offering `ai.tools`' functions to AI apps, each marked read-only, writes-results or changes (`ToolAnnotations`); `--read-only` leaves out the changing ones; previews follow the AI policy; recap's and modules' skill files as `recap://skills/...` resources; `client_config`, `client_text` for `--config`; `add_to_claude_desktop` writes a Claude Desktop extension (`write_extension`: an `.mcpb` with a manifest naming this recap's launcher; the workspace and only-look are its settings) and opens it; `connect` / `disconnect` write recap into Claude Desktop's or OpenCode's own settings file (`client_files`: where each keeps it). With no workspace named, a `Session` serves the folder it was started in if that is a workspace, else follows the workspace open in recap's app (`app_workspace`). stdio only: no HTTP, recap never listens on the network. | No (it is for AI apps). |
| `notebook`, `notebook_data`, `notebooks/` | `recap notebook` and the app's Results button / Tools menu: copies a marimo notebook (`analysis`, `measure`, `starter`) into the workspace's `notebooks/` and starts `marimo run` or `edit` (`--mcp`: marimo's own MCP server); from the app, one server per workspace on its notebooks/ folder (`serve`), shown in an app window (`show`). `notebook_data`: what the notebooks read (images with counts, saved analyses as tables, one image's context, running an analysis live, overlays). | `notebook.launch`. |
| `notebook_authoring`, `widgets` | Notebooks an AI writes (`write`: checked with `marimo check` and a run on the workspace before they replace anything; the old version kept in notebooks/.kept/); `widgets.image_view`: an anywidget of the image with clickable nuclei for notebooks. | Via the assistant, MCP and notebooks. |
| `corrected` | Corrected masks' ICP8 marks and their tables (`measure_mask`: recap's measurements, the person's mark or else recap's call); `mask_and_table`: an image's mask with the table that belongs to it (corrected, else the method's run). | Yes (Masks tab, Fix outlines). |
| `secrets` | Keys and tokens in the system's password store (keyring), or a private file where there is none. | Via `ai`, `modules`. |
| `cli` | Typer commands (`cli_modules`: `recap modules`; `cli_ai`: `recap ai`): argument parsing, messages, exit codes. Nothing else. | No. |
| `usersettings` | This person's settings on this computer (their name, recent workspaces, the assistant's choices): one YAML file in the user settings folder. | Yes. |
| `workflow` | The five steps of one image (image, channels, settings, masks, results): which are done, which is next, which are locked. | Yes. |
| `errors` | `RecapError`, `ConfigError`, `Cancelled`. | Catch these. |

## Public interface

Names importable from `recap` directly (lazily, so `import recap` is fast):

```python
from recap import load_config, process_image, process_file, run_batch, run_pipeline
from recap import PipelineConfig, Result, RunResult, RecapError, ConfigError, Cancelled
```

These are the stable interface: changing their signatures or return types is a major version
change. Everything else is internal and may change in minor versions; if a GUI needs it, promote
it to the public list and add a test.

### A workspace

```python
from recap.workspace import open_workspace, init_workspace

ws = open_workspace(Path("experiment"))  # or init_workspace(folder, settings_from=None)
ws.settings()  # recap.yaml as a PipelineConfig
rows = ws.status()  # per image: batch, counts, state (up to date / out of date / not run), ...
r = ws.resolve(sha)  # an image's settings: r.cfg, r.sources, r.batch, r.reason
ws.save_effective("batch", sha, edited_cfg, keys)  # store edited values at a level (only the differences)
ws.update_level("image", sha, {"filters.min_focus": 0.6}, reason="dim")  # = recap settings set
ws.use_model("stardist", 2)
ws.report()
ws.import_count(image, xml_file)
ws.ignore([image_or_folder])
ws.unignore([...])
ws.delete_images([sha])  # files and records to recap-data/deleted/<stamp>/ (deleted.json)
ws.set_channels([sha], "image", dapi=2, vrc=1, reason="...")  # or "batch", "workspace"
ws.images()  # .recapignore; images() leaves ignored ones out
ws.image_folder(sha)
ws.run_dir(stamp)
ws.organize()  # processed/.../<image>/, processed/runs/<stamp>/
ws.current_path(old_path)
ws.sha_of(path)  # follow recap's moves (recap-data/moves.csv)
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
(`segment._MODELS`) so StarDist / Cellpose load once per process. In the app, StarDist runs in
the helper process (`stardist_worker`), and its cache is there.

For live previews, run `pipeline.segment_stage` once (the slow part: normalisation and
StarDist / Cellpose) and `pipeline.finish_stage` for each change of the fast settings
(fragment merging, filters, infection call), as `evaluate.score_config` does.

### A batch

```python
from recap.runner import run_workspace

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
`Cancelled` (the cancel callback said stop). Logging goes to the `recap` logger;
attach your own handler to show it in the GUI.

### Settings forms

The settings are pydantic models with types, ranges and descriptions, so a GUI can generate
its forms instead of hard-coding them:

```python
schema = PipelineConfig.model_json_schema()  # JSON Schema: types, defaults, min/max, descriptions
cfg = PipelineConfig.model_validate(form_values)  # the same validation as the YAML file
```

Saving `cfg.model_dump(mode="json")` as YAML gives a file `recap run` accepts. To change a
workspace's recap.yaml without losing its comments, use `settingsfile.set_values` (or
`Workspace.update_level("workspace", "", values)`).

### Modules and the assistant

```python
from recap.modules.manager import ModuleManager

mm = ModuleManager(ws.root)  # reads recap-modules.yaml / .lock
mm.status()  # name, version, source, state, what each offers
mm.add("github:OWNER/REPO", version=">=1,<2")
rows = mm.run_analysis(ws, "hsv1-nuclei", "infection_summary", [img["sha256"]])

from recap.ai import config
from recap.ai.agent import Session

s = Session(ws, config.load(), approve=lambda tool, args: True, allow_preview=lambda image: False)
print(s.send("Which image has the highest % ICP8+?"))  # s.events: the tools it used
```

The same tools serve AI apps through MCP (`recap.mcp_server.build_server(root, read_only=True)`),
where the AI app asks for approval instead (from each tool's annotations).

```python
from recap import notebook_data as nd, quantify as q

ctx = nd.image_context(ws, "img1.tif")  # an image's channels, mask and table
t = q.pixel_colocalization(ctx.channel("icp8"), ctx.channel("marker"), ctx.require_labels(), randomizations=100)
numbers, table = nd.load_analysis(ws, "quantify", "spots")  # saved results of every image
```

`approve` is asked before any change; the app shows a dialog, `recap ai chat` a yes/no question.
Tests pass `model=` (Pydantic AI's `FunctionModel`) instead of a real AI.

## Conventions

- Library code never prints and never exits: it logs, returns results and raises `RecapError`s.
- Images are loaded as `(channel, y, x)` float32; label images are integers, 0 = background.
- Every user-visible output column is documented in `docs/output_columns.md` (checked by a test).
- Changes that the assistant can make are tools marked `requires_approval` in `ai/tools.py`;
  a tool returns numbers and text, never image data, unless the data policy allows previews.
- Settings live in `config.py` only; a new setting needs a field (with description), a line in
  `TEMPLATE`, and a test.
