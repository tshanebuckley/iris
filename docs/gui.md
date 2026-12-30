# The IRIS desktop app: for developers

How to use the app: [the user guide](guide/README.md). This page is about its code.

```bash
pixi run iris gui [FOLDER]                # the app (default: the last workspace)
pixi run iris desktop-icon                # an icon that runs the first line
xvfb-run -a pixi run iris gui             # Linux without a screen
pixi run iris gui --foreground            # Windows: keep it in this terminal
python docs/images/make_screenshots.py     # the guide's pictures, from the app itself
```

## Two windows

| Window | What it is | Code |
|---|---|---|
| **Home** | The workspace and its images; where one moves between images | `gui/home.py`, `gui/main_panel.py` |
| **The image window** | One image: napari's canvas alone on the left (no napari menus or layer list), the Show bar and legend under it, the steps of `iris.workflow` as pages on the right | `gui/window.py`, `gui/steps.py` |

![Home](images/home.png)

![The image window](images/window.png)

Above the pages: the agent's bar (`gui/agentbar.py`: an assistant's work on the image; locks it
while it works) and the regions to check (`gui/regionsbar.py`).

![The agent's bar and the regions to check](images/agent_review.png)

## Code

| File | Role |
|---|---|
| `gui/app.py`, `gui/launch.py`, `gui/single_instance.py` | `iris gui`: starting the app (on Windows without a terminal window), one app per user |
| `gui/home.py`, `gui/main_panel.py` | Home; the image list, its right-click menu, runs, More |
| `gui/window.py` | The image window: canvas, Show bar, legend, the mask editor (`OutlinesTab`), the mouse and keys, the Ask the assistant menu |
| `gui/steps.py` | The pages of the steps: Image, Masks (its sub-steps and Accept), Results |
| `gui/channelview.py`, `gui/planbox.py` | Step 1: the channels; what to run on the image |
| `gui/guided.py`, `gui/preview.py`, `gui/method_settings.py` | An image's settings with a live preview: IRIS's own method, a module's method |
| `gui/editing.py` | What the mask tools do to the data (draw, erase, split, merge, undo), without Qt |
| `gui/agentbar.py`, `gui/regionsbar.py` | An assistant's work on the open image; the regions to check and their windows |
| `gui/connect.py` | AI setup: which assistant the Assistant button opens, adding IRIS to it |
| `gui/results.py` | Opening the workspace's notebooks from the app |
| `gui/lightview.py` | The tray of open images and the compare window |
| `gui/graphview.py` | The graph of an image: stains → methods → analyses, with what is ticked, run and waiting |
| `gui/method_window.py`, `gui/jobs.py` | A counting method in a window of its own; training |
| `gui/modules_window.py` | The Modules window |
| `gui/dialogs.py`, `gui/phone.py` | Choose stains, batches, add images, metadata, delete; the mobile device link |
| `gui/messages.py`, `gui/notify.py`, `gui/tips.py` | Every question and message; toasts; tooltips |
| `gui/common.py`, `gui/data.py` | Shared state (`STATE`), background work; what an image view contains |
| `stardist_worker.py` | StarDist (and its training) in a helper process |
| `tests/test_window.py`, `tests/test_panels.py`, `tests/test_steps.py` | The app with Qt off-screen and no canvas |

Rules: the app calls the library and holds no logic (a new feature gets its library function and
command first, then its button); Qt-free code stays testable without a screen (CI has no OpenGL,
so tests use napari's ViewerModel without a canvas); an exception in a button's handler must be
caught and shown as a message (under PyQt6 an uncaught one ends the app); napari is pinned, so
upgrade on purpose.

**Logging.** `iris gui` (like `run` and `train`) prints its start-up details in the
terminal (version, where it is installed, Python, system, the log file, where telemetry goes) and
then what it does, rendered by structlog; everything also goes to `logs/iris.log` in the user
settings folder. Set `OTEL_EXPORTER_OTLP_ENDPOINT` to send the same messages and the timing of
runs and images to an OpenTelemetry server (through Pydantic's Logfire SDK, which
is never pointed at Logfire's own service). Code: `src/iris/logs.py`; on exit the app flushes it.

Rules: panels call the library and hold no logic (a new feature gets its library function and
command first, then its button); Qt-free code stays testable without a screen (CI has no OpenGL,
so tests use napari's ViewerModel without a canvas); napari is pinned to 0.10.x, so upgrade on purpose.

**TensorFlow stays out of the app's process.** StarDist runs in a helper process
(`src/iris/stardist_worker.py`, started and its model loaded in the background when the app
starts, so the first run does not wait for it (`load_ahead`; about 700 MB of memory while the app
is open, `IRIS_NO_PRELOAD=1` turns it off), restarted if it stops, ended when the app closes; its log is `iris_stardist_worker.log` next to `iris.log`: **Menu > Logs folder**). The app sends it the combined
image and gets the outlines back; training runs there too. So the window's
process never loads TensorFlow: Mesa's fast llvmpipe renderer works on Linux without a GPU
(about 50 ms per redraw; it crashed next to TensorFlow, so IRIS used to force softpipe at several
seconds per redraw), the app exits promptly, and TensorFlow's libraries never load next to the
window's thread (the Windows "Not Responding" freeze on the first segmentation). The command line
runs StarDist in its own process, as before.

**OpenGL.** napari draws with OpenGL, and IRIS checks for it before opening the window: without
it, IRIS says what to do (a message box and the same text in the terminal) instead of failing
with a traceback on the first image. On **NixOS** the graphics driver is in `/run/opengl-driver`,
where the OpenGL loader in IRIS's environment (libglvnd from conda-forge) does not look (Qt
prints `EGL not available`). `iris gui` then restarts itself once with

```
__EGL_VENDOR_LIBRARY_DIRS=/run/opengl-driver/share/glvnd/egl_vendor.d
LD_LIBRARY_PATH=/run/opengl-driver/lib:$LD_LIBRARY_PATH
```

which gives the real GPU driver (tested: AMD Radeon 680M, radeonsi). It does nothing on other
systems, or when `__EGL_VENDOR_LIBRARY_DIRS` is already set; `IRIS_SYSTEM_GL=0` turns it off.
Other programs in the environment (napari on its own, a script) need the two variables set by
hand, for example in `.envrc`. If `/run/opengl-driver` is missing, enable graphics in the NixOS
configuration (`hardware.graphics.enable = true;`). Linux without a GPU (a VM, a remote desktop)
needs Mesa installed on the system; IRIS then uses its software renderer.

**Window size.** The window opens at 1500 x 950, or smaller on a smaller screen, and keeps itself
on the screen. It needs about 460 x 300 whatever the text size: the top bar, the Show bar and
every tab page scroll sideways when the window is narrower than they are, so no row of buttons
sets the window's width (text is wider on Windows: the minimum there was 1020 px before 5.3.5).
The side panel opens wide enough for its widest page when the screen allows.
