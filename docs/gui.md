# The recap desktop app

> **5.11:** the app is now Home (the image list) and an image window with five steps: see
> [guide page 12](guide/12-one-image-five-steps.md). The table below still names the earlier
> tabs in places (Images = Home, Adjust masks = step 4 Masks, Statistics = step 5 Results).
> Counting by hand, Fiji, the recap-vs-manual report and tuning were removed from recap in 5.11,
> with their commands.

```bash
pixi run recap gui [FOLDER]                # recap's window (default: the last workspace)
pixi run recap desktop-icon                # icon that runs the first line
xvfb-run -a pixi run recap gui             # Linux without a screen (testing)
pixi run recap gui --foreground            # Windows: keep it in this terminal (by default: no terminal window)
```

On Windows the app runs as a process of its own, with no console window (`gui/launch.py`); its
windows and its taskbar button show recap's logo (`app.set_identity`).

**Home** (`gui/home.py`) opens first: the workspace, its images grouped by what they are stained
with (a *context*: "dapi, icp8, vimentin"; `Workspace.contexts`), and Assistant, Modules and
Results. **Open images** shows the image window with that context's images. Closing the image
window returns to Home; closing Home closes recap.

The image window: the image on the left, drawn by napari's canvas alone (no layer list, layer
controls or napari menus), a **Show** bar under it (the lock, the outline width, each stain on or
off, the extras of the current tab, brightness), a legend of the current tab's colours, and the
pages on the right, numbered in the order of the work on one image (`recap.workflow`): **1 Images**,
**2 Channels**, **3 Count**, **4 Settings**, **5 Run**, **6 Adjust masks**, *View masks*,
**7 Statistics**. Each tab carries the open image's state in that step (✓ ● ○ ·) and **Next:**
goes to the first step still to do. Masks are approved (drafts are not used): `Workspace.review`. The top bar has **Home**, **Add images**, **Tools** (Modules, notebooks;
each in its own window), **Results** (the workspace's marimo notebooks, in a window of their
own: results live there, not in the app), **Assistant**, **Methods** and **Analyses** (each
counting method and each analysis opens in a window of its own; what the open image's stains do
not fit is greyed, with the reason), **Showing:** (the method whose counts and outlines the
window shows: `ModuleManager.show`, in memory only; the workspace's default, `pipeline:` in
recap-modules.yaml, changes with **Use by default** in a method's window or in Modules) and the
open image's name, stains and metadata (Page Up / Page Down step through the list). Under the top
bar: the **open images** as thumbnails (`gui/lightview.py`): the one in the active view is
marked, double-click puts another there, **Compare** shows them side by side in recap's own
light views (stains, outlines in the active view's colours, metadata, counts, a scale bar; one
brightness range per stain for all images unless *Same brightness* is off; zoom and pan linked
by micrometres). napari draws one image at
a time, so the active view is the one place where an image is counted, corrected and previewed. Above the tabs: the latest
message and **History**. Every question or dialog greys out only the window it belongs to
(`recap.gui.messages`). How to use them, step by step: the [user guide](guide/README.md). Every
button calls the same library function as the command beside it, on the same `recap.yaml` and
`recap-data/recap.db`:

| In the app | Command | Library |
|---|---|---|
| Home: Open... / New... (folder without recap.yaml) | `recap init FOLDER [--from FILE]` | `workspace.init_workspace` |
| Add images (files or a folder), then the batch (copied into raw/batches/<batch>/) | `recap add FILES/FOLDERS [--batch NAME / --no-batch]` | `Workspace.add_images` |
| Images: table, filter, Rescan | `recap status` | `Workspace.scan`, `Workspace.status` |
| Images: More > Ignore / Stop ignoring selected images; filter *ignored images* | `recap ignore PATH...`, `recap unignore PATH...`, `recap ignore` | `Workspace.ignore`, `unignore` (`.recapignore`) |
| Images: right-click > Set channels... (these images / their batch / every image) | `recap settings set input.dapi_channel=N input.vrc_channel=M [--batch / --image --reason]` | `Workspace.set_channels` (then `save_effective`) |
| Images: right-click > Set metadata... (any fields; these images / their batch / every image) | `recap metadata set field=value [--batch B / --image I]`, `recap metadata show` | `Workspace.set_metadata`, `metadata`, `metadata_fields` |
| Images: right-click > Metadata from a phone... (a QR code; the phone app sends the fields over Bluetooth; saved on Apply) | (none: it needs the phone) | `recap.phone_link.Link`, `read`, `apply` |
| Images: More > Metadata table... (type, paste, Import / Export YAML) | `recap metadata export FILE [--template]`, `recap metadata import FILE [--dry-run]` | `dialogs.MetadataGrid`, `metadata_io.template`, `plan`, `apply` |
| Images: the metadata filter, Group by, a column per field | `recap metadata show` | `RecapPanel._fill_choices`, `_grouped` |
| Home: the contexts table, Open images | (the stains: `recap status`) | `Workspace.contexts`, `RecapWindow.set_context` |
| Open images (thumbnails): Add, Close, Compare; Images: right-click > Add to the open images | (looking needs the app) | `lightview.ImageTray`, `CompareWindow`, `lightview.picture` |
| Methods > a method: About, Settings (values and where from), Training | `recap settings show IMG`, `recap train --method NAME` | `method_window.MethodWindow`, `jobs.TrainingPanel(viewer, method)` |
| Analyses > an analysis, in its own window | `recap modules run MODULE ANALYSIS [IMG] --param K=V` | `results.AnalysisWindow` (a `MeasureTab` for one analysis) |
| Images: right-click > Delete... (moved to recap-data/deleted/) | `recap delete IMG... [--yes]` | `Workspace.delete_images` |
| Images: right-click > Show image file in its folder, Open output folder, Copy path | (the paths: `recap status`) | `Workspace.image_path`, `image_folder` |
| Raw image: a channel or a merge, Find objects | `recap threshold IMG -c N [-c M --weight-channel M --weight W] [-o FILE]` | `explore.merge`, `explore.threshold` |
| Masks: ICP8+ / ICP8- (and the Images tab's outline colours) | (the run's `*_nuclei.csv`, column `icp8_pos`) | `explore.classify` |
| Images: Run out-of-date (arrow: selected images / all images), Run this image | `recap run [-i IMG] [--out-of-date]` | `runner.run_workspace` |
| Images: Set batch..., More > Batches... (files move to the batch's folders) | `recap batch assign / remove / rename / delete / list` | `Workspace.assign_batch`, `rename_batch`, `delete_batch` (then `Workspace.organize`) |
| Settings: Save to workspace / batch / this image (all into recap.yaml) | `recap settings set [--batch / --image --reason]` | `Workspace.save_effective`, `update_level` |
| Settings: Clear this image's own settings | `recap settings clear --image IMG` | `Workspace.set_level_settings` |
| Settings: values and where they come from | `recap settings show IMG` | `Workspace.resolve` |
| Adjust masks: Save draft / Save and approve, Approve as they are, Withdraw approval | (none: drawing needs the app) | `Workspace.save_mask(approve=)`, `approve`, `withdraw_approval`, `review` |
| Statistics: the image's numbers per source, Approve the masks, Export CSV | (the numbers: `recap status`, the run's CSVs) | `stats.image_statistics`, `stats.table` |
| Run: Count this image (the app counts one image at a time) | `recap run -i IMG`; many images: `recap run [--out-of-date]` | `runner.run_workspace` |
| Results (top bar): the workspace's notebooks (analysis first) | `recap notebook [analysis]` | `notebook.serve`, `notebook.show` |
| Analyses > an analysis: on the open image, its overlay; Save for this image / Run on every image | `recap modules run MODULE ANALYSIS [IMG] --param K=V` | `notebook_data.run_live`, `overlay`, `ModuleManager.run_analysis` |
| Tools > Results / Measure notebook, All the workspace's notebooks, Edit or write a notebook... | `recap notebook analysis` / `measure` / `NAME --edit` | `notebook.serve(root, name, edit)`, `notebook.show` |
| Images: More > Edit settings file | edit `recap.yaml` | |
| Images: More > Export / Import settings file... (with the model: a .zip) | `recap settings export FILE [--with-model] / import FILE` | `transfer.export_settings`, `import_settings` |
| Images: Summary | `recap status` (one image) | `Workspace.image` |
| Assistant (Home, Menu): opens the chosen assistant | `recap ai assistant [NAME]` | `ai.launch.chosen`, `open_app`; `RecapWindow.show_assistant`, `show_chat` |
| AI setup (Home, Menu, the chat window): the assistant, Add recap to Claude Desktop / OpenCode / Claude Code; by hand: Write its settings file, Remove; recap's own chat: AI, Settings, Sign in; What it may see | `recap mcp --connect default / opencode`, `--how settings`, `--disconnect APP`, `--config` | `ai.launch.add`, `mcp_server.add_to_claude_desktop` (`write_extension`, `open_file`), `connect`, `disconnect`, `client_text`; `assistant.OwnChatSetup` |
| Menu > Logs folder | (the folder: `recap --log-level DEBUG ...` prints it) | `logs.log_dir` |
| Connect AI apps... > Tools for recap's assistant: Add, Remove, On / off, Check, Import | `recap ai mcp add NAME -- COMMAND`, `remove`, `enable / disable`, `check`, `import FILE` | `ai.mcp_clients.add`, `tools_of`, `toolsets` |
| Images: More > Uninstall recap... | `recap uninstall [--all-versions] [--remove-settings] [--remove-model]` | `uninstall.plan`, `uninstall.uninstall` |
| (start-up details and messages in the terminal; log file) | `recap --log-level DEBUG COMMAND`, `RECAP_LOG_LEVEL` | `logs.configure`, `logs.log_startup` |
| Training: Train, Compare, Use selected / standard | `recap train`, `recap models compare`, `recap models use` | `train.train`, `train.compare_models`, `Workspace.use_model` |
| Training: Export selected version..., Import a model... | `recap models export VERSION FILE.zip`, `recap models import FILE [--use]` | `transfer.export_model`, `import_model` |
| Top bar: Showing (the counting method the window shows; the view only) | `recap run/status/tune/train --method NAME` | `ModuleManager.show`, `shown`, `methods` |
| Methods > a method: Use by default; Modules: Use by default | `recap modules use-pipeline NAME` | `ModuleManager.use_pipeline`, `default_method` |
| Settings tab, a module's method: its settings, live preview, Save to | `recap settings set modules.MODULE.OPTION=V [--batch/--image]` | `method_settings.MethodSettingsPage`, `manager.preview`, `Workspace.save_effective` |
| Fix outlines: ICP8+ / ICP8- | (corrected masks only in the app) | `OutlineEdit.mark`, `Workspace.save_mask(vrc=...)` |
| Modules: the table | `recap modules list` | `ModuleManager.status` |
| Modules: Add (GitHub, git address, folder, .recapmod file) | `recap modules add SOURCE [--version RANGE]`, `recap modules import FILE` | `ModuleManager.add` |
| Modules: Remove, Use by default | `recap modules remove NAME`, `recap modules use-pipeline NAME` | `ModuleManager.remove`, `use_pipeline` |
| Modules: Update, Lock | `recap modules lock [--update NAME / --update-all]`, `recap modules sync` | `ModuleManager.lock`, `sync` |
| Modules: Export... | `recap modules export NAME [-o FILE]` | `store.export_archive` |
| Modules: New module..., Test, Release..., Publish to GitHub... | `recap modules new / test / release / publish`, `recap modules github-login` | `ModuleManager.new`, `manager.run_module_tests`, `release`, `publish` |
| Modules: Run an analysis | `recap modules run MODULE ANALYSIS [IMG...] [--param K=V]` | `ModuleManager.run_analysis` |
| Modules: Drafts (Review, Enable..., Discard; *Enable it automatically when its tests pass*) | `recap ai drafts list / review / enable / auto / discard` | `ai.drafts` |
| Assistant: the AI, Settings..., Sign in... | `recap ai providers / setup / login / logout / status` | `ai.config`, `ai.auth`, `ai.providers` |
| Assistant: Set up the model... (the built-in model: from a file or its first part, download, remove, Check it works) | `recap ai model status / install [FILE] / remove / check` | `ai.local` |
| Assistant: Set up the model... > Runs on, GPU build from a file..., Download it, Remove it (the graphics card) | `recap ai gpu status / install [FILE] / use auto\|gpu\|cpu / remove` | `ai.gpu` |
| Assistant: the question when it starts a module (enable automatically, or review first) | `recap ai chat` asks the same | `Session(decide_draft=...)`, `ai.drafts.set_choice` |
| Assistant: What it may see... (asked on first use) | `recap ai policy [numbers / previews / anything]` | `ai.config.AISettings.policy` |
| Assistant: Send, approvals, New chat | `recap ai chat [WS] [-m TEXT]` | `ai.agent.Session` |

**What each tab shows.** Images and Fix outlines: the stains and recap's outlines (the
corrected ones if any; ICP8+ magenta, ICP8− cyan, drawn or split since yellow), *excluded nuclei*
(grey) on request. Raw image: every channel of the file with its own colour and brightness, and
the objects found (yellow). Masks: every channel and the saved mask's ICP8+ and ICP8− nuclei, as
outlines or with only the nuclei visible. Count: the stains and your points only. Settings: the
stains and the live preview (ICP8+ magenta, ICP8− cyan), *recovered (DAPI + ICP8)* and *preview
excluded* on request. So there is only ever one set of outlines. The Raw image and Masks tabs
load the image the first time they are shown, and **Open in new window** gives either one a
window and canvas of its own that follows the open image.

**Mouse.** Scroll zooms, dragging pans; the **lock** in the Show bar turns both off (clicks
still count and draw). Count: click = ICP8−, Shift+click = ICP8+, right-click
removes the nearest point (within about 12 screen pixels); a drag still pans. Fix outlines:
Draw, Split and Merge are lassos and use the drag (panning with the mouse is off while they are
chosen; switch to Delete to pan, or use the arrow keys, which always move the image); Delete uses
clicks. Under the image, each stain and each mask has an on/off box, each mask an outline / filled
button, and the View menu holds each stain's brightness, the outline width, the lock and the
arrow keys' step.

**Keys.** Ctrl+1 to Ctrl+6 switch tabs; Ctrl+Z undoes the last point (Count) or edit (Fix
outlines).

**Asking first.** Another image (or the same one reloaded, after its channels change), another
workspace, leaving the Count, Fix outlines or Settings tab, or closing the window with an unsaved
count, unsaved outline corrections or unsaved settings asks: Save, Discard (back to what was
saved, so nothing unsaved lingers) or Cancel. A run
uses saved settings only.

## Code

| File | Role |
|---|---|
| `src/recap/gui/window.py` | recap's window: canvas, Show bar (lock, outline width), legend, top bar, the Count and Fix outlines tabs, which layers each tab shows, the mouse |
| `src/recap/gui/channelview.py` | The Raw image and Masks tabs (one page class, in the window or in a window of its own), the lock icon, outline colours |
| `src/recap/explore.py` | Merging channels, thresholding and watershed on any channel, the ICP8+ call for any mask (no Qt; `recap threshold`) |
| `src/recap/gui/editing.py` | Counting points and outline edits (draw, delete, split, merge, undo), no Qt |
| `src/recap/napari.yaml` | Plugin manifest: recap, Training (napari's Plugins menu) |
| `src/recap/gui/main_panel.py` | The recap panel (the Images tab): workspace, table and its right-click menu, runs, More; with `--napari` also the Manual / Guided switch and Manual mode |
| `src/recap/gui/guided.py` | The Settings tab (Guided mode): the settings steps, preview layers, saving to a level |
| `src/recap/gui/jobs.py` | Training (on approved corrected masks) |
| `src/recap/gui/connect.py` | AI setup: which assistant the Assistant button opens, adding recap to it, the AI of recap's own chat, its MCP tools |
| `src/recap/gui/modules_window.py` | The Modules window: the workspace's modules, adding, versions and sharing, running analyses, the assistant's drafts |
| `src/recap/gui/method_settings.py` | The Settings tab: recap's guided steps for its own method, a module method's settings form with a live preview for the others |
| `src/recap/gui/assistant.py` | The Assistant window: the AI, sign-in, the data policy, the chat (in a background thread; approvals asked in the window) |
| `src/recap/gui/dialogs.py` | Image summary, batches, making a folder a workspace, adding images into a batch, channels, deleting images, uninstalling |
| `src/recap/gui/common.py` | Shared state (`STATE`), background work, questions from a background thread, tables, remembered names and workspaces |
| `src/recap/gui/panels.py` | Index of the panels (what the manifest points at) |
| `src/recap/gui/app.py` | `recap gui`: recap's window, or with `--napari` the napari viewer with docked panels |
| `src/recap/gui/data.py`, `preview.py` | What an image view contains; Guided mode's preview (no Qt; segmentation reruns only for settings in `MODEL_STAGE_SETTINGS`) |
| `src/recap/gui/single_instance.py` | One app per user |
| `src/recap/stardist_worker.py` | StarDist (and StarDist training) in a helper process for the app |
| `tests/test_window.py` | The editing logic; the window with Qt off-screen and no canvas |
| `tests/test_panels.py`, `tests/test_guided.py` | Panels with Qt off-screen and a stand-in viewer |

**Logging.** `recap gui` (like `run`, `tune` and `train`) prints its start-up details in the
terminal (version, where it is installed, Python, system, the log file, where telemetry goes) and
then what it does, rendered by structlog; everything also goes to `logs/recap.log` in the user
settings folder. Set `OTEL_EXPORTER_OTLP_ENDPOINT` to send the same messages and the timing of
runs and images to an OpenTelemetry server (through Pydantic's Logfire SDK, which
is never pointed at Logfire's own service). Code: `src/recap/logs.py`; on exit the app flushes it.

**The assistant's thread.** The Assistant window runs `Session.send` in a `QThread`. When the AI
wants a change (or, with the *previews* policy, a picture), the session calls the window's
`approve` from that thread; a queued signal asks in the window and the thread waits on a
`threading.Event` for the answer. The tests run it both ways (`threaded=False` asks directly).

Rules: panels call the library and hold no logic (a new feature gets its library function and
command first, then its button); Qt-free code stays testable without a screen (CI has no OpenGL,
so tests use napari's ViewerModel without a canvas); napari is pinned to 0.10.x, so upgrade on purpose.

**TensorFlow stays out of the app's process.** StarDist runs in a helper process
(`src/recap/stardist_worker.py`, started on first use, restarted if it stops, ended when the app
closes; its log is `recap_stardist_worker.log` next to `recap.log`: **Menu > Logs folder**). The app sends it the combined
image and gets the outlines back; training from the Training tab runs there too. So the window's
process never loads TensorFlow: Mesa's fast llvmpipe renderer works on Linux without a GPU
(about 50 ms per redraw; it crashed next to TensorFlow, so recap used to force softpipe at several
seconds per redraw), the app exits promptly, and TensorFlow's libraries never load next to the
window's thread (the Windows "Not Responding" freeze on the first segmentation). The command line
runs StarDist in its own process, as before.

**OpenGL.** napari draws with OpenGL, and recap checks for it before opening the window: without
it, recap says what to do (a message box and the same text in the terminal) instead of failing
with a traceback on the first image. On **NixOS** the graphics driver is in `/run/opengl-driver`,
where the OpenGL loader in recap's environment (libglvnd from conda-forge) does not look (Qt
prints `EGL not available`). `recap gui` then restarts itself once with

```
__EGL_VENDOR_LIBRARY_DIRS=/run/opengl-driver/share/glvnd/egl_vendor.d
LD_LIBRARY_PATH=/run/opengl-driver/lib:$LD_LIBRARY_PATH
```

which gives the real GPU driver (tested: AMD Radeon 680M, radeonsi). It does nothing on other
systems, or when `__EGL_VENDOR_LIBRARY_DIRS` is already set; `RECAP_SYSTEM_GL=0` turns it off.
Other programs in the environment (napari on its own, a script) need the two variables set by
hand, for example in `.envrc`. If `/run/opengl-driver` is missing, enable graphics in the NixOS
configuration (`hardware.graphics.enable = true;`). Linux without a GPU (a VM, a remote desktop)
needs Mesa installed on the system; recap then uses its software renderer.

**Window size.** The window opens at 1500 x 950, or smaller on a smaller screen, and keeps itself
on the screen. It needs about 460 x 300 whatever the text size: the top bar, the Show bar and
every tab page scroll sideways when the window is narrower than they are, so no row of buttons
sets the window's width (text is wider on Windows: the minimum there was 1020 px before 5.3.5).
The side panel opens wide enough for its widest page when the screen allows.

## Next steps

1. Guided mode for the settings it does not show yet (`fragments`, `qc`).
2. Per-nucleus scores in `recap report` with corrected masks as the reference.
3. The assistant panel (deferred).

## napari plugins worth trying

These work in full napari (`recap gui --napari`, or napari itself), not in recap's window.
Install into a separate pixi environment (several bring PyTorch).

| Plugin | Use |
|---|---|
| micro-sam | Click-prompted segmentation; fastest way to draw or fix nuclei |
| napari-nninteractive | Promptable 3D segmentation; heavy for 2D, best with a GPU |
| cellpose-napari, stardist-napari | Run either model on the open image |
| napari-skimage-regionprops | Measurement tables for a mask |
| napari-clusters-plotter | Plot nucleus features, select groups |
| ndevio | Read CZI / LIF / ND2 directly |
