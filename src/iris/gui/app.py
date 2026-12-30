"""The napari window: IRIS's panels (gui/panels.py) docked on the right, and an image's layers."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import numpy as np

from iris import __version__
from iris.gui.data import ImageView, example_workspace
from iris.gui.single_instance import SingleInstance

TITLE = f"IRIS {__version__}: Image Reasoning and Interpretation System"
log = logging.getLogger(__name__)

NIXOS_GL = Path("/run/opengl-driver")  # where NixOS keeps its graphics drivers
NO_OPENGL = (
    "IRIS could not start OpenGL, which it needs to draw images.\n\n"
    "- NixOS: check that hardware.graphics.enable = true; is in your configuration "
    "(IRIS finds the driver in /run/opengl-driver itself).\n"
    "- A virtual machine or remote desktop: install Mesa, which draws without a graphics card.\n"
    "- Otherwise: update the graphics driver.\n\n"
    "More in docs/gui.md, section 'OpenGL'."
)


# Masks lie over the stains and over each other without hiding them: napari's default blending for
# labels tests depth, and all layers of a flat image have the same depth (gui.window.over_the_image).
OVER = {"blending": "translucent_no_depth"}
MARKER_LAYER = "marker mask"  # where the marker stain (e.g. Vimentin) is positive
MARKER_COLOUR = "gold"
UNDER_PREFIX = "overlap "  # + 1, 2, ...: the parts of nuclei hidden beneath other nuclei (iris.overlap)


def add_layers(viewer, view: ImageView) -> None:
    """Channels as additive colour layers; the excluded nuclei (hidden); the VRC mask and the nucleus mask."""
    from iris.gui.channelview import EXCLUDED, colour_by_class, one_colour
    from iris.gui.data import display_limits

    for name, (data, colormap) in view.channels.items():
        lo, hi = display_limits(data)
        limits = (lo, hi) if hi > lo else (float(data.min()), float(data.max()) or 1.0)
        viewer.add_image(data, name=name, colormap=colormap, blending="additive", contrast_limits=limits)
    if view.excluded is not None:
        one_colour(
            viewer.add_labels(view.excluded, name="excluded nuclei", opacity=0.5, visible=False, **OVER), EXCLUDED
        )
    if view.labels is not None:
        if view.marker is not None and view.marker.shape == view.labels.shape:
            # the marker mask (e.g. Vimentin): nuclei in it are marker-positive; hidden until asked for
            m = viewer.add_labels(view.marker.astype(np.int32), name=MARKER_LAYER, opacity=1.0, visible=False, **OVER)
            m.contour = 2
            m.metadata["stain"] = view.marker_name
            one_colour(m, MARKER_COLOUR)
        if view.vrc is not None and view.vrc.shape == view.labels.shape:
            from iris.gui.channelview import one_colour

            # the VRCs, filled, under the nucleus outlines (each mask: on or off, filled or outlined)
            one_colour(viewer.add_labels(view.vrc, name="VRC", opacity=0.45, **OVER), "orange")
        name = "nuclei (edited)" if view.edited else "nuclei (program)"
        layer = viewer.add_labels(view.labels, name=name, opacity=0.5, **OVER)
        layer.contour = 2  # outlines, so the nuclei underneath stay visible
        if view.icp8_pos is not None:
            colour_by_class(layer, view.icp8_pos, view.icp8_neg)  # ICP8+ magenta, ICP8- cyan
        for k, plane in enumerate(view.under if view.under is not None else ()):
            # nuclei that overlap: the parts hidden beneath others, drawn like the nuclei themselves
            u = viewer.add_labels(plane, name=f"{UNDER_PREFIX}{k + 1}", opacity=0.5, **OVER)
            u.contour = 2
            u.colormap = layer.colormap
        viewer.layers.selection.active = layer


def bring_to_front(viewer_or_window) -> None:
    win = getattr(getattr(viewer_or_window, "window", None), "_qt_window", viewer_or_window)  # napari: no public handle
    if win.isMinimized():
        win.showNormal()
    win.raise_()
    win.activateWindow()


def system_gl_env(environ=None, root: Path = NIXOS_GL) -> dict[str, str] | None:
    """NixOS keeps its graphics driver in /run/opengl-driver, where the OpenGL loader in IRIS's
    environment (libglvnd from conda-forge) does not look: Qt then finds no EGL ("EGL not
    available") and napari fails on the first image. Returns the variables that point the loader
    there, or None: not Linux, no /run/opengl-driver, already set, or IRIS_SYSTEM_GL=0."""
    environ = os.environ if environ is None else environ
    vendors = root / "share" / "glvnd" / "egl_vendor.d"
    if not sys.platform.startswith("linux") or environ.get("IRIS_SYSTEM_GL") == "0":
        return None
    if environ.get("__EGL_VENDOR_LIBRARY_DIRS") or not vendors.is_dir():
        return None
    ld = environ.get("LD_LIBRARY_PATH", "")
    return {
        "__EGL_VENDOR_LIBRARY_DIRS": str(vendors),
        "LD_LIBRARY_PATH": str(root / "lib") + (os.pathsep + ld if ld else ""),
        "IRIS_SYSTEM_GL": "0",  # once: the restarted app does not restart again
    }


def use_system_gl() -> None:
    """On NixOS, restart IRIS once with system_gl_env (the library path is read only when a
    program starts, so setting it here would not reach this process)."""
    env = system_gl_env()
    if env is None:
        return
    argv = list(getattr(sys, "orig_argv", None) or [sys.executable, *sys.argv])
    log.info("Using the system's OpenGL driver in %s (NixOS): restarting with it", NIXOS_GL)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execve(sys.executable, argv, {**os.environ, **env})


def opengl_works() -> bool:
    """True if Qt can make an OpenGL context current (napari's canvas needs one). Without it napari
    fails with a traceback on the first image; IRIS says what to do instead."""
    from qtpy.QtGui import QGuiApplication, QOffscreenSurface, QOpenGLContext

    if QGuiApplication.platformName() == "offscreen":  # tests, headless use: nothing to check
        return True
    ctx = QOpenGLContext()
    if not ctx.create():
        return False
    surface = QOffscreenSurface()
    surface.create()
    ok = ctx.makeCurrent(surface)
    if ok:
        ctx.doneCurrent()
    return bool(ok)


def say_no_opengl() -> None:
    from qtpy.QtWidgets import QMessageBox

    log.error(NO_OPENGL)  # also in the terminal (logging prints errors when nothing else is set up)
    QMessageBox.critical(None, "IRIS: no OpenGL", NO_OPENGL)


def keep_tensorflow_out() -> None:
    """StarDist runs in a helper process (iris.stardist_worker), so the window's process never loads
    TensorFlow. That keeps Mesa's fast llvmpipe renderer usable on Linux without a GPU (it crashed
    next to TensorFlow, so IRIS used to force the slow softpipe: DEF-006), avoids the stall when
    the program exits, and keeps TensorFlow's libraries from loading next to the window's thread on
    Windows (the "Not Responding" freeze on the first segmentation)."""
    from iris.stardist_worker import use_worker

    use_worker()


APP_ID = f"iris.app.{__version__}"


def set_identity(app=None) -> None:
    """IRIS's name and logo for the app, its windows and the taskbar / dock, instead of napari's
    (napari's get_qapp gives the app napari's). On Windows the taskbar groups windows by the
    process's AppUserModelID: without IRIS's own, they show Python's (or napari's) icon."""
    from importlib import resources

    from qtpy.QtGui import QIcon
    from qtpy.QtWidgets import QApplication

    app = app or QApplication.instance()
    if app is not None:
        from iris.gui import tips

        tips.install(app)  # tooltips on every control (gui/tips.py)
    if app is None:
        return
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    app.setApplicationName("iris")
    app.setApplicationDisplayName("IRIS")
    app.setApplicationVersion(__version__)
    if hasattr(app, "setDesktopFileName"):
        app.setDesktopFileName("IRIS")  # (Linux: matches IRIS.desktop, so the dock shows its icon)
    with resources.as_file(resources.files("iris") / "assets" / "iris.png") as png:
        icon = QIcon(str(png))
    app.setWindowIcon(icon)
    for w in app.topLevelWidgets():
        w.setWindowIcon(icon)


def finish(code: int = 0) -> None:
    """Leave the app: stop the helper process, flush the logs, then exit at once. Python's own
    shutdown, run after Qt and the native libraries have been torn down, could stall."""
    from iris.stardist_worker import use_worker

    try:
        use_worker(False)
    finally:
        from iris import logs, supervise

        if code == 0:
            logging.getLogger(__name__).info("IRIS's app closed")
        supervise.ended()  # (a goodbye: the process that watches the app knows this end is no crash)

        logs.shutdown()  # (the OpenTelemetry export, if any: os._exit skips Python's own exit handlers)
        logging.shutdown()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)


def take_over(guard, ask=None, wait_ms: int = 12000) -> bool:
    """IRIS is running already. Ask the person: close the one that runs and start this one, or
    cancel (the running one then comes to the front). True when this process is the app now.

    The running app is asked to close as it would on its own (it keeps corrections that are not
    saved as a draft first). One that does not answer within a few seconds, as a hung app would
    not, is ended by its process id, together with the process that watches it (which would start
    it again). ask(text) -> bool: the question (the tests give their own)."""
    from napari.qt import get_qapp

    from iris import health
    from iris.gui.single_instance import end_process

    set_identity(get_qapp())
    # (the app that holds the lock, by what it last wrote of itself: one that hangs has stopped its
    # heartbeat, and its watcher must still be found, or it would start the app again)
    running = health.record("app", guard.running_pid()) or next(iter(health.running("app")), {})
    since = f", started at {str(running.get('since', ''))[11:16]}" if running.get("since") else ""
    on = f" on {Path(running['workspace']).name}" if running.get("workspace") else ""
    text = (f"IRIS is already running{since}{on}.\n\nClose it and start a new one here? Corrections that are "
            "not saved there are kept as a draft first. Cancel brings the running one to the front.")  # fmt: skip
    if ask is None:
        from qtpy.QtWidgets import QMessageBox

        def ask(t: str) -> bool:
            box = QMessageBox(QMessageBox.Icon.Question, "IRIS is already running", t)
            close = box.addButton("Close it and start here", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            return box.clickedButton() is close

    if not ask(text):
        return False
    pid = guard.running_pid()
    guard.ask_to_quit()
    if guard.acquire(notify=False, wait_ms=wait_ms):
        log.info("the IRIS that was running closed for this one")
        return True
    # it did not close: a hung app. Its watcher first (it would start the app again), then the app.
    for p in (running.get("watcher"), pid or running.get("pid")):
        if p:
            end_process(int(p))
    log.warning("the IRIS that was running did not close when asked: it was ended (process %s)", pid)
    return guard.acquire(notify=False, wait_ms=5000)


def close_for_another(win, app) -> None:
    """Another launch takes over (the person said so there): keep what is not saved as a draft,
    then close as on the person's own request."""
    try:
        o = win.outlines
        if o.unsaved():
            o.save(approve=False)
    except Exception:  # noqa: BLE001  (closing must not fail on a draft that cannot be saved)
        log.exception("corrections could not be kept as a draft before closing for another IRIS")
    log.info("closing: another IRIS was started and the person chose it")
    from iris import notebook

    notebook.stop_all()
    app.quit()


_told: dict[str, float] = {}


def report_errors() -> None:
    """From now on an error nobody caught is shown to the person and the app goes on (Qt would end
    the program on one in a button's handler), and what Qt itself complains of goes to the log."""
    import time
    import traceback

    from qtpy.QtCore import QtMsgType, qInstallMessageHandler
    from qtpy.QtWidgets import QApplication

    from iris import logs
    from iris.gui import messages

    def tell(kind, value, trace) -> None:
        text = f"{kind.__name__}: {value}"
        now = time.monotonic()
        if now - _told.get(text, -1e9) < 10:  # (the same error again at once, e.g. from a timer: said once)
            return
        _told[text] = now
        where = traceback.extract_tb(trace)[-1] if trace is not None else None
        place = f"\n\n(in {Path(where.filename).name}, line {where.lineno})" if where else ""
        file = logs.current_file()
        log = f"\n\nThe details are in the log: {file}" if file else ""
        win = QApplication.activeWindow()
        messages.warning(
            win, "IRIS: something went wrong",
            f"What you just did could not be finished:\n\n{text}{place}\n\nIRIS goes on. If something looks "
            f"wrong afterwards, close the image and open it again.{log}",
        )  # fmt: skip

    logs.on_error(tell)
    qt_log = logging.getLogger("iris.qt")
    levels = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.DEBUG,
              QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtFatalMsg: logging.CRITICAL}  # fmt: skip

    def from_qt(kind, context, message) -> None:
        qt_log.log(levels.get(kind, logging.WARNING), "Qt: %s", message)

    qInstallMessageHandler(from_qt)


def after_crash(win) -> None:
    """In an app started again after a crash (iris.supervise): say so, once, with where the log is."""
    from iris import supervise
    from iris.gui import messages

    rec = supervise.crash_record()
    if rec is None:
        return
    logging.getLogger(__name__).warning("started again after a crash: %s", rec.get("how"))
    log = f"\n\nWhat happened is in the log:\n{rec['log']}" if rec.get("log") else ""
    messages.warning(
        win if win.isVisible() or win.home is None else win.home, "IRIS: started again",
        f"IRIS closed unexpectedly at {str(rec.get('at', ''))[11:16]} ({rec.get('how', 'unknown')}) and was started "
        "again.\n\nWhat was saved is intact: accepted masks, drafts, settings. Corrections that were not yet saved "
        f"as a draft are lost.{log}\n\nMenu > Logs folder opens the folder; please send that file with a note on "
        "what you were doing.",
    )  # fmt: skip


def run(path: Path | None = None) -> bool:
    """Start the app on a workspace folder (default: the last one used, else the example workspace).
    Returns False if it was already running (that window is brought forward). After the window
    closes the process ends (finish)."""
    use_system_gl()
    keep_tensorflow_out()
    guard = SingleInstance()
    if not guard.acquire(notify=False) and not take_over(guard):
        from iris import supervise

        guard.bring_forward()
        supervise.ended()  # (the copy that runs was brought forward: this one ends as it should)
        return False
    try:
        from napari.qt import get_qapp
        from qtpy.QtCore import QTimer

        set_identity(get_qapp())
        report_errors()
        from iris import busy, health
        from iris.gui import common as C

        busy.set_actor("IRIS's app")
        # the app's heartbeat, with the workspace it has open and the process that watches it
        # (iris.health; `iris health`; a second launch that takes over ends both)
        watcher = os.getppid() if os.environ.get("IRIS_APP") == "1" else None
        health.beat("app", lambda: {"workspace": str(C.STATE.workspace.root) if C.STATE.workspace else None,
                                    "watcher": watcher})  # fmt: skip
        if not opengl_works():
            say_no_opengl()
            guard.release()
            finish(1)

        folder = Path(path) if path else next(iter(common_recent()), None) or example_workspace()
        if folder is not None and folder.is_file():  # a settings file or image: its workspace
            from iris.workspace import workspace_root

            folder = workspace_root(folder) or folder.parent
        from iris.gui.window import open_window, start

        app, win = open_window(folder)
        QTimer.singleShot(500, lambda: after_crash(win))
        guard.on_activate = lambda: bring_to_front(win if win.isVisible() or win.home is None else win.home)
        guard.on_quit = lambda: close_for_another(win, app)
        guard.listen()
        QTimer.singleShot(0, lambda: start(win, folder))
        QTimer.singleShot(300, win.load_model)  # (StarDist, in its helper process: ready for the first run)
        code = app.exec()
        guard.release()
        finish(code)
    finally:
        guard.release()
    return True


def common_recent():
    from iris.gui import common

    return common.recent_workspaces()
