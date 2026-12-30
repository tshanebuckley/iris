"""StarDist in its helper process (iris.stardist_worker), as the app uses it."""

import os

import numpy as np
import pytest

from iris.stardist_worker import Worker, WorkerError, use_worker, worker


def test_helper_answers_reports_errors_and_restarts():
    w = Worker()
    try:
        first = w.call("ping")
        assert first["pid"] != os.getpid() and not first["tensorflow_loaded"]
        with pytest.raises(WorkerError, match="ValueError: boom"):
            w.call("fail", message="boom")
        assert w.call("ping")["pid"] == first["pid"]  # an error in the work: same process goes on
        with pytest.raises(WorkerError, match="stopped"):
            w.call("exit")  # the process dies without answering
        assert w.call("ping")["pid"] != first["pid"]  # started again on the next request
        with pytest.raises(WorkerError, match="unknown request"):
            w.call("nonsense")
    finally:
        w.stop()
    assert w._proc is None


def test_stardist_goes_to_the_helper_when_in_use(synth_dir, monkeypatch):
    from helpers import make_ws
    from iris.config import SegmentationConfig
    from iris.segment import stardist_labels
    from iris.workspace import Workspace

    make_ws(synth_dir)
    (synth_dir / "iris-data" / "models" / "stardist" / "v1").mkdir(parents=True)
    Workspace(synth_dir)
    seen = {}

    def fake_predict(self, img, model, scale, prob, nms):
        seen.update(model=model, shape=img.shape, scale=scale)
        return np.zeros(img.shape, np.int32)

    monkeypatch.setattr(Worker, "predict", fake_predict)
    use_worker()
    try:
        seg = SegmentationConfig(method="stardist", stardist_model="iris-data/models/stardist/v1")
        out = stardist_labels(np.ones((20, 30), np.float32), seg)
        assert out.shape == (20, 30) and seen["shape"] == (20, 30)
        assert seen["model"] == str((synth_dir / "iris-data/models/stardist/v1").resolve())  # resolved here
    finally:
        use_worker(False)
    assert worker() is None


def test_training_from_the_app_runs_in_the_helper(synth_dir, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("qtpy.QtWidgets")
    from helpers import make_ws
    from iris.gui import common
    from iris.gui.jobs import TrainingPanel
    from iris.workspace import Workspace

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    make_ws(synth_dir)
    monkeypatch.setattr(common, "STATE", common.SharedState())
    common.STATE.workspace = Workspace(synth_dir)
    calls = []

    class FakeHelper:
        def call(self, op, progress=None, **kw):
            calls.append((op, kw))
            progress("epoch 1/1")
            return "trained"

    monkeypatch.setattr("iris.stardist_worker._WORKER", FakeHelper())
    monkeypatch.setattr(common, "run_in_background", lambda fn, done, err, bridge=None: done(fn()))
    panel = TrainingPanel(None)
    monkeypatch.setattr(panel, "trained", lambda res: calls.append(("done", res)))
    panel.method.setCurrentText("stardist")
    panel.run()
    assert calls[0][0] == "train" and calls[0][1]["workspace"] == str(synth_dir) and calls[0][1]["family"] == "stardist"
    assert calls[-1] == ("done", "trained")


def test_window_stays_on_the_screen():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("qtpy.QtWidgets")
    from iris.gui.window import IrisWindow, fit_to_screen

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    win = IrisWindow()
    avail = win.screen().availableGeometry()
    fit_to_screen(win)
    assert win.width() <= max(avail.width(), win.minimumSizeHint().width())
    assert win.height() <= max(avail.height(), win.minimumSizeHint().height())
    assert win.minimumSizeHint().width() < 912  # fits a 1366 x 768 laptop at 150% display scaling
    win.showNormal()
    win.resize(avail.width() + 900, avail.height() + 700)  # grown past the screen
    win.keep_on_screen()
    assert win.width() <= max(avail.width(), win.minimumSizeHint().width())
    assert win.height() <= max(avail.height(), win.minimumSizeHint().height())


def test_window_fits_a_small_screen_whatever_the_text_size():
    """No row of buttons may set the window's width: text is wider on Windows (DEF-008 came back
    there with 1020 px), so the row under the image and the step pages scroll sideways instead."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("qtpy.QtWidgets")
    from iris.gui.window import IrisWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    normal = app.font()
    big = app.font()
    big.setPointSizeF(normal.pointSizeF() * 1.5)
    app.setFont(big)
    try:
        win = IrisWindow()
        assert win.minimumSizeHint().width() < 912
        assert 460 <= win._side_width <= 640
    finally:
        app.setFont(normal)
    win = IrisWindow()  # at the usual text size the five step tabs fit the side panel, on every system
    assert win.tabs.tabBar().sizeHint().width() <= win._side_width <= 640


@pytest.mark.skipif(not os.environ.get("IRIS_SLOW_TESTS"), reason="slow; run with IRIS_SLOW_TESTS=1")
def test_real_stardist_in_the_helper_matches_in_process(synth_dir):
    from conftest import make_synthetic
    from iris.config import SegmentationConfig
    from iris.segment import stardist_labels

    img = make_synthetic(seed=3)[0].astype(np.float32)
    seg = SegmentationConfig(method="stardist")
    here = stardist_labels(img, seg)
    use_worker()
    try:
        there = stardist_labels(img, seg)
    finally:
        use_worker(False)
    assert there.max() == here.max() and np.array_equal(there > 0, here > 0)


def test_nixos_driver_is_found_once(tmp_path, monkeypatch):
    """NixOS: the environment's OpenGL loader is pointed at /run/opengl-driver, by restarting once."""
    from iris.gui import app

    root = tmp_path / "opengl-driver"
    monkeypatch.setattr(app.sys, "platform", "linux")
    assert app.system_gl_env({}, root) is None  # not NixOS: nothing changes
    (root / "share" / "glvnd" / "egl_vendor.d").mkdir(parents=True)
    env = app.system_gl_env({"LD_LIBRARY_PATH": "/x"}, root)
    assert env == {
        "__EGL_VENDOR_LIBRARY_DIRS": str(root / "share" / "glvnd" / "egl_vendor.d"),
        "LD_LIBRARY_PATH": str(root / "lib") + os.pathsep + "/x",
        "IRIS_SYSTEM_GL": "0",
    }
    assert app.system_gl_env({**env}, root) is None  # the restarted app does not restart again
    assert app.system_gl_env({"__EGL_VENDOR_LIBRARY_DIRS": "/mine"}, root) is None  # set by the user
    assert app.system_gl_env({"IRIS_SYSTEM_GL": "0"}, root) is None  # turned off
    monkeypatch.setattr(app.sys, "platform", "win32")
    assert app.system_gl_env({}, root) is None

    monkeypatch.setattr(app.sys, "platform", "linux")
    for k in ("__EGL_VENDOR_LIBRARY_DIRS", "IRIS_SYSTEM_GL"):
        monkeypatch.delenv(k, raising=False)
    real = app.system_gl_env
    monkeypatch.setattr(app, "system_gl_env", lambda: real(None, root))
    calls = []
    monkeypatch.setattr(app.os, "execve", lambda exe, argv, environ: calls.append((exe, argv, environ)))
    monkeypatch.setattr(app.sys, "orig_argv", ["python", "-m", "iris", "gui", "my-ws"])
    app.use_system_gl()
    ((exe, argv, environ),) = calls
    assert exe == app.sys.executable and argv == ["python", "-m", "iris", "gui", "my-ws"]
    assert environ["IRIS_SYSTEM_GL"] == "0" and environ["__EGL_VENDOR_LIBRARY_DIRS"].endswith("egl_vendor.d")


def test_no_opengl_gives_a_message_not_a_traceback(monkeypatch):
    pytest.importorskip("qtpy.QtWidgets")
    from iris.gui import app

    shown = []
    monkeypatch.setattr(app, "opengl_works", lambda: False)
    monkeypatch.setattr(app, "say_no_opengl", lambda: shown.append(True))
    monkeypatch.setattr(app, "use_system_gl", lambda: None)
    monkeypatch.setattr(app, "keep_tensorflow_out", lambda: None)

    class Done(Exception):
        pass

    def finish(code):
        raise Done(code)

    monkeypatch.setattr(app, "finish", finish)
    with pytest.raises(Done) as e:
        app.run()
    assert shown == [True] and e.value.args == (1,)
    assert "hardware.graphics.enable" in app.NO_OPENGL


def test_another_environments_python_gets_its_own_folders_first(tmp_path, monkeypatch):
    from iris import stardist_worker as sw

    monkeypatch.setattr(sw.sys, "platform", "win32")
    env = sw.environment_of(str(tmp_path / "envs" / "other" / "python.exe"), {"PATH": "default-bin"})
    parts = env["PATH"].split(os.pathsep)
    assert parts[0].endswith("other") and parts[3].endswith(os.path.join("Library", "bin"))
    assert parts[-1] == "default-bin" and env["CONDA_PREFIX"].endswith("other")


def test_the_wait_says_what_the_helper_is_doing(tmp_path):
    """While a request runs, the app shows what the helper wrote to its log since it began: a
    download's progress, the model loading, processor or graphics card, and the time so far."""
    import time

    from iris import stardist_worker as sw

    assert sw.explain("2026-12-14 03:00:35,102 worker >>>> using CPU") == "loading its model for the processor"
    assert sw.explain("worker >>>> using GPU (CUDA)") == "loading its model for the graphics card"
    assert sw.explain("2026-12-14 03:00:53,990 worker >>>> loading model C:\\x\\cpsam_v2") == "loading its model"
    assert sw.explain(" 34%|###3      | 391M/1.15G [00:06<00:12, 65.6MB/s]") == (
        "downloading its model (once), 34% of 1.15G, 00:12 left"
    )
    assert sw.explain('worker Downloading: "https://huggingface.co/x" to C:\\y').startswith("downloading its model")
    assert sw.explain("iris-stage: segmenting a 300 x 200 image") == "segmenting a 300 x 200 image"
    assert sw.explain("UserWarning: Sparse invariant checks are implicitly disabled.") is None
    w = sw.Worker("stardist", "python")
    w.log_path = tmp_path / "iris_stardist_worker.log"
    w.log_path.write_text("an earlier request: >>>> loading model\n", encoding="utf-8")
    assert w.stage() is None  # (idle)
    w._busy = ("start:stardist", time.monotonic() - 75, w.log_path.stat().st_size)
    assert w.stage() == "StarDist: starting (TensorFlow loads; up to a minute) · 1:15"
    with w.log_path.open("a", encoding="utf-8") as f:
        f.write(
            "worker >>>> using CPU\n  0%|          | 0.00/1.15G [00:00<?, ?B/s]\r"
            " 50%|#####     | 591M/1.15G [00:09<00:07, 84MB/s]"
        )
    assert w.stage() == "StarDist: downloading its model (once), 50% of 1.15G, 00:07 left · 1:15"
    with w.log_path.open("a", encoding="utf-8") as f:
        f.write("\nworker >>>> loading model\nUserWarning: something\n")
    assert w.stage().startswith("StarDist: loading its model")
    w._busy = None
    assert w.stage() is None and sw.stage() is None


def test_the_model_is_loaded_ahead_of_the_first_run(tmp_path, monkeypatch):
    """load_ahead: once per model, in the background, never a download, again after the helper was
    started anew; a run asked for meanwhile waits for it; closing the app does not."""
    import threading
    import time

    from iris import stardist_worker as sw

    name = "2D_versatile_fluo"
    calls, go = [], threading.Event()

    def call(self, op, progress=None, **kw):
        with self._lock:
            calls.append((op, kw.get("model")))
            if op == "load":
                assert go.wait(20)

    def broken(self, op, progress=None, **kw):
        raise WorkerError("no memory")

    with monkeypatch.context() as m:
        m.setenv("KERAS_HOME", str(tmp_path / "keras"))
        m.delenv("IRIS_NO_PRELOAD", raising=False)
        assert sw.load_ahead(name) is None  # (no helper in use: the command line)
        w = use_worker()
        try:
            m.setattr(Worker, "call", call)
            assert sw.load_ahead(name) is None and not calls  # (not on this computer: not downloaded for this)
            folder = tmp_path / "keras" / "models" / "StarDist2D" / name / f"{name}_extracted"
            folder.mkdir(parents=True)
            (folder / "config.json").write_text("{}")
            m.setenv("IRIS_NO_PRELOAD", "1")
            assert sw.load_ahead(name) is None
            m.delenv("IRIS_NO_PRELOAD")
            t = sw.load_ahead(name)
            assert t is not None and sw.load_ahead(name) is None  # (once)
            while not calls:
                time.sleep(0.01)
            run = threading.Thread(target=lambda: w.call("predict", model=name))
            run.start()
            time.sleep(0.1)
            assert calls == [("load", name)] and run.is_alive()  # (the run waits for the model)
            go.set()
            t.join(20)
            run.join(20)
            assert calls == [("load", name), ("predict", name)]
            own = tmp_path / "v2"
            own.mkdir()
            sw.load_ahead(str(own)).join(20)
            assert calls[-1] == ("load", str(own))
            m.setattr(Worker, "call", broken)
            w.asked.clear()
            sw.load_ahead(name).join(20)
            assert name not in w.asked  # (tried again the next time an image is opened)
        finally:
            use_worker(False)

    # the app closed while the model loads: the helper is ended at once
    w = Worker()
    w.call("ping")
    w.asked.add(name)
    w._busy = ("load", 0.0, 0)
    assert w.stage() is None  # (nobody waits for it: an analysis going on meanwhile does not say so)
    w._waiting = 1
    assert "loading" in w.stage() or "working" in w.stage()
    proc, started = w._proc, time.monotonic()
    w.stop()
    assert proc.poll() is not None and time.monotonic() - started < 4
    with pytest.raises(WorkerError, match="was stopped"):  # (a load still queued does not start it again)
        w.call("load", model=name)
    assert w._proc is None

    w = Worker()
    try:
        w.call("ping")
        w.asked.add(name)
        w._kill()  # (it crashed)
        w.call("ping")
        assert not w.asked  # (a new process has loaded nothing)
    finally:
        w.stop()


def test_the_app_loads_the_model_its_workspace_or_image_uses(synth_dir, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("qtpy.QtWidgets")
    from helpers import make_ws
    from iris.gui import common
    from iris.gui.window import IrisWindow
    from iris.settingsfile import set_values

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    monkeypatch.setattr(common, "STATE", common.SharedState())
    asked = []
    monkeypatch.setattr("iris.stardist_worker.load_ahead", asked.append)
    w = IrisWindow()
    w.load_model()  # (no workspace yet: the pretrained one)
    make_ws(synth_dir)
    w.images.open_folder(synth_dir)
    w.load_model()  # (a workspace that uses the classical method: a person may still switch)
    assert asked == ["2D_versatile_fluo"] * 2
    sha = common.STATE.workspace.status()[0]["sha256"]
    w.images.open_image(sha)
    assert len(asked) == 2  # (an image counted without StarDist asks for none)
    set_values(synth_dir / "iris.yaml", {"segmentation.method": "stardist", "segmentation.stardist_model": "models/v3"})
    w.images.open_image(sha)
    w.load_model()
    assert asked[2:] == ["models/v3"] * 2
