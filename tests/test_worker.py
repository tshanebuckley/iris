"""StarDist in its helper process (recap.stardist_worker), as the app uses it."""

import os

import numpy as np
import pytest

from recap.stardist_worker import Worker, WorkerError, use_worker, worker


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
    from recap.config import SegmentationConfig
    from recap.segment import stardist_labels
    from recap.workspace import Workspace

    make_ws(synth_dir)
    (synth_dir / "recap-data" / "models" / "stardist" / "v1").mkdir(parents=True)
    Workspace(synth_dir)
    seen = {}

    def fake_predict(self, img, model, scale, prob, nms):
        seen.update(model=model, shape=img.shape, scale=scale)
        return np.zeros(img.shape, np.int32)

    monkeypatch.setattr(Worker, "predict", fake_predict)
    use_worker()
    try:
        seg = SegmentationConfig(method="stardist", stardist_model="recap-data/models/stardist/v1")
        out = stardist_labels(np.ones((20, 30), np.float32), seg)
        assert out.shape == (20, 30) and seen["shape"] == (20, 30)
        assert seen["model"] == str((synth_dir / "recap-data/models/stardist/v1").resolve())  # resolved here
    finally:
        use_worker(False)
    assert worker() is None


def test_training_from_the_app_runs_in_the_helper(synth_dir, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("qtpy.QtWidgets")
    from helpers import make_ws
    from recap.gui import common
    from recap.gui.jobs import TrainingPanel
    from recap.workspace import Workspace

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

    monkeypatch.setattr("recap.stardist_worker._WORKER", FakeHelper())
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
    from recap.gui.window import RecapWindow, fit_to_screen

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    win = RecapWindow()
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
    from recap.gui.window import RecapWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    normal = app.font()
    big = app.font()
    big.setPointSizeF(normal.pointSizeF() * 1.5)
    app.setFont(big)
    try:
        win = RecapWindow()
        assert win.minimumSizeHint().width() < 912
        assert 460 <= win._side_width <= 640
    finally:
        app.setFont(normal)
    win = RecapWindow()  # at the usual text size the five step tabs fit the side panel, on every system
    assert win.tabs.tabBar().sizeHint().width() <= win._side_width <= 640


@pytest.mark.skipif(not os.environ.get("RECAP_SLOW_TESTS"), reason="slow; run with RECAP_SLOW_TESTS=1")
def test_real_stardist_in_the_helper_matches_in_process(synth_dir):
    from conftest import make_synthetic
    from recap.config import SegmentationConfig
    from recap.segment import stardist_labels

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
    from recap.gui import app

    root = tmp_path / "opengl-driver"
    monkeypatch.setattr(app.sys, "platform", "linux")
    assert app.system_gl_env({}, root) is None  # not NixOS: nothing changes
    (root / "share" / "glvnd" / "egl_vendor.d").mkdir(parents=True)
    env = app.system_gl_env({"LD_LIBRARY_PATH": "/x"}, root)
    assert env == {
        "__EGL_VENDOR_LIBRARY_DIRS": str(root / "share" / "glvnd" / "egl_vendor.d"),
        "LD_LIBRARY_PATH": str(root / "lib") + os.pathsep + "/x",
        "RECAP_SYSTEM_GL": "0",
    }
    assert app.system_gl_env({**env}, root) is None  # the restarted app does not restart again
    assert app.system_gl_env({"__EGL_VENDOR_LIBRARY_DIRS": "/mine"}, root) is None  # set by the user
    assert app.system_gl_env({"RECAP_SYSTEM_GL": "0"}, root) is None  # turned off
    monkeypatch.setattr(app.sys, "platform", "win32")
    assert app.system_gl_env({}, root) is None

    monkeypatch.setattr(app.sys, "platform", "linux")
    for k in ("__EGL_VENDOR_LIBRARY_DIRS", "RECAP_SYSTEM_GL"):
        monkeypatch.delenv(k, raising=False)
    real = app.system_gl_env
    monkeypatch.setattr(app, "system_gl_env", lambda: real(None, root))
    calls = []
    monkeypatch.setattr(app.os, "execve", lambda exe, argv, environ: calls.append((exe, argv, environ)))
    monkeypatch.setattr(app.sys, "orig_argv", ["python", "-m", "recap", "gui", "my-ws"])
    app.use_system_gl()
    ((exe, argv, environ),) = calls
    assert exe == app.sys.executable and argv == ["python", "-m", "recap", "gui", "my-ws"]
    assert environ["RECAP_SYSTEM_GL"] == "0" and environ["__EGL_VENDOR_LIBRARY_DIRS"].endswith("egl_vendor.d")


def test_no_opengl_gives_a_message_not_a_traceback(monkeypatch):
    pytest.importorskip("qtpy.QtWidgets")
    from recap.gui import app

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


FAKE_CELLPOSE = """
import numpy as np


class CellposeModel:
    def __init__(self, gpu=False, pretrained_model=None):
        self.name = pretrained_model or "cpsam"

    def eval(self, img, diameter=None):
        from scipy import ndimage as ndi

        lab, _ = ndi.label(np.asarray(img) > np.asarray(img).mean())
        return lab, None, None
"""


def test_cellpose_runs_in_the_cellpose_environment(tmp_path, monkeypatch):
    """This environment has no Cellpose (TensorFlow and PyTorch live apart): Cellpose runs in a
    helper process with the cellpose environment's Python (here: a stand-in cellpose package)."""
    import sys

    import numpy as np

    from recap import stardist_worker as sw
    from recap.config import SegmentationConfig
    from recap.errors import RecapError
    from recap.segment import cellpose_labels

    pkg = tmp_path / "fake" / "cellpose"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('__version__ = "4.0"\n')
    (pkg / "models.py").write_text(FAKE_CELLPOSE)
    torch = tmp_path / "fake" / "torch"  # (only the helper sees it, as only the add-on has PyTorch)
    torch.mkdir()
    (torch / "__init__.py").write_text(
        "class TorchVersion(str):\n    pass\n\n\n__version__ = TorchVersion('9.9.0')\n\n\n"
        "class cuda:\n    @staticmethod\n    def is_available():\n        return False\n"
    )
    img = np.zeros((40, 40))
    img[5:15, 5:15] = img[25:35, 20:30] = 1.0
    seg = SegmentationConfig(method="cellpose", diameter=10)
    try:
        monkeypatch.delenv("RECAP_CELLPOSE_PYTHON", raising=False)
        monkeypatch.setattr(sw.sys, "prefix", str(tmp_path / "nowhere"))
        with pytest.raises(RecapError, match="pixi install -e cellpose"):
            cellpose_labels(img, seg)
        monkeypatch.setenv("RECAP_CELLPOSE_PYTHON", sys.executable)
        monkeypatch.setenv("PYTHONPATH", str(tmp_path / "fake") + os.pathsep + os.environ.get("PYTHONPATH", ""))
        lab = cellpose_labels(img, seg)
        assert lab.max() == 2 and lab.dtype == np.int32
        assert sw.worker("cellpose").call("ping")["python"] == sys.executable
        assert sw.worker("cellpose").log_path.name == "recap_cellpose_worker.log"
        from recap.logs import log_dir

        assert sw.worker("cellpose").log_path.parent == log_dir()  # (next to recap.log, where people look)
        # `recap cellpose`: the versions come back as plain text, which this process (no PyTorch)
        # can read; PyTorch's own version string is a torch class (the 5.7.0 bundles failed on it)
        v = sw.worker("cellpose").call("versions")
        assert v["torch"] == "9.9.0" and type(v["torch"]) is str and v["cellpose"] == "4.0"
        assert v["gpu"] is False and v["device"].startswith("the processor")
    finally:
        sw.use_worker(False)
    assert sw._CELLPOSE is None


def test_another_environments_python_gets_its_own_folders_first(tmp_path, monkeypatch):
    from recap import stardist_worker as sw

    monkeypatch.setattr(sw.sys, "platform", "win32")
    env = sw.environment_of(str(tmp_path / "envs" / "cellpose" / "python.exe"), {"PATH": "default-bin"})
    parts = env["PATH"].split(os.pathsep)
    assert parts[0].endswith("cellpose") and parts[3].endswith(os.path.join("Library", "bin"))
    assert parts[-1] == "default-bin" and env["CONDA_PREFIX"].endswith("cellpose")


def test_recap_cellpose_says_how_to_install_it(monkeypatch):
    from helpers import run_cli
    from recap import stardist_worker as sw

    monkeypatch.setattr(sw, "cellpose_python", lambda: None)
    res = run_cli("cellpose")
    assert res.exit_code == 1 and "Cellpose add-on" in res.output and "pixi install -e cellpose" in res.output


def test_the_wait_says_what_the_helper_is_doing(tmp_path):
    """While a request runs, the app shows what the helper wrote to its log since it began: a
    download's progress, the model loading, processor or graphics card, and the time so far."""
    import time

    from recap import stardist_worker as sw

    assert sw.explain("2026-12-14 03:00:35,102 worker >>>> using CPU") == "loading its model for the processor"
    assert sw.explain("worker >>>> using GPU (CUDA)") == "loading its model for the graphics card"
    assert sw.explain("2026-12-14 03:00:53,990 worker >>>> loading model C:\\x\\cpsam_v2") == "loading its model"
    assert sw.explain(" 34%|###3      | 391M/1.15G [00:06<00:12, 65.6MB/s]") == (
        "downloading its model (once), 34% of 1.15G, 00:12 left"
    )
    assert sw.explain('worker Downloading: "https://huggingface.co/x" to C:\\y').startswith("downloading its model")
    assert sw.explain("recap-stage: segmenting a 300 x 200 image") == "segmenting a 300 x 200 image"
    assert sw.explain("UserWarning: Sparse invariant checks are implicitly disabled.") is None
    w = sw.Worker("cellpose", "python")
    w.log_path = tmp_path / "recap_cellpose_worker.log"
    w.log_path.write_text("an earlier request: >>>> loading model\n", encoding="utf-8")
    assert w.stage() is None  # (idle)
    w._busy = ("start:cellpose", time.monotonic() - 75, w.log_path.stat().st_size)
    assert w.stage() == "Cellpose: starting (PyTorch loads; the first start can take a minute or two) · 1:15"
    with w.log_path.open("a", encoding="utf-8") as f:
        f.write(
            "worker >>>> using CPU\n  0%|          | 0.00/1.15G [00:00<?, ?B/s]\r"
            " 50%|#####     | 591M/1.15G [00:09<00:07, 84MB/s]"
        )
    assert w.stage() == "Cellpose: downloading its model (once), 50% of 1.15G, 00:07 left · 1:15"
    with w.log_path.open("a", encoding="utf-8") as f:
        f.write("\nworker >>>> loading model\nUserWarning: something\n")
    assert w.stage().startswith("Cellpose: loading its model")
    w._busy = None
    assert w.stage() is None and sw.stage() is None


def test_cellpose_uses_the_graphics_card_and_falls_back_to_the_processor(monkeypatch):
    """A card PyTorch can use (NVIDIA, Apple) is used; if it fails on an image, that image is done
    again on the processor and the card is left alone afterwards; RECAP_CELLPOSE_DEVICE=cpu never
    tries it; PyTorch for processors says so."""
    import sys
    import types

    import numpy as np

    from recap import segment

    made, state = [], {"cuda": True, "built": True, "fail": True}

    class Model:
        def __init__(self, gpu=False, pretrained_model=None):
            self.gpu = gpu
            made.append(gpu)

        def eval(self, img, diameter=None):
            if self.gpu and state["fail"]:
                raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB\nmore lines")
            return np.full(np.asarray(img).shape, 2 if self.gpu else 1), None, None

    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(
        is_available=lambda: state["cuda"], get_device_name=lambda i: "Fake RTX 4070", empty_cache=lambda: None
    )
    torch.backends = types.SimpleNamespace(
        mps=types.SimpleNamespace(is_available=lambda: False),
        cuda=types.SimpleNamespace(is_built=lambda: state["built"]),
    )
    cellpose = types.ModuleType("cellpose")
    cellpose.models = types.SimpleNamespace(CellposeModel=Model)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "cellpose", cellpose)
    monkeypatch.setitem(sys.modules, "cellpose.models", cellpose.models)
    monkeypatch.setattr(segment, "_MODELS", {})
    monkeypatch.setattr(segment, "_CELLPOSE_GPU_OFF", None)
    monkeypatch.delenv("RECAP_CELLPOSE_DEVICE", raising=False)
    img, said = np.zeros((20, 30)), []
    assert segment.cellpose_device() == (True, "the graphics card (Fake RTX 4070)")
    state["fail"] = False
    assert segment.cellpose_eval(None, img, 10, said.append).max() == 2 and made == [True]  # on the card
    assert said == ["segmenting a 30 x 20 image on the graphics card (Fake RTX 4070) (seconds; no progress to show)"]
    state["fail"] = True  # the card fails on the next image: done again on the processor
    said.clear()
    out = segment.cellpose_eval(None, img, 10, said.append)
    assert out.max() == 1 and out.dtype == np.int32 and made == [True, False]
    assert "the graphics card failed (RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB)" in said[-1]
    gpu, what = segment.cellpose_device()  # ... and not tried again in this process
    assert not gpu and "the graphics card failed" in what
    said.clear()
    assert segment.cellpose_eval(None, img, 10, said.append).max() == 1 and made == [True, False]
    assert "on the processor" in said[0] and "(minutes;" in said[0] and len(said) == 1
    monkeypatch.setattr(segment, "_CELLPOSE_GPU_OFF", None)
    monkeypatch.setenv("RECAP_CELLPOSE_DEVICE", "cpu")
    assert segment.cellpose_device() == (False, "the processor (RECAP_CELLPOSE_DEVICE=cpu)")
    monkeypatch.delenv("RECAP_CELLPOSE_DEVICE")
    state["cuda"] = False
    assert segment.cellpose_device() == (False, "the processor (no NVIDIA graphics card or driver found)")
    state["built"] = False
    assert segment.cellpose_device() == (False, "the processor (this PyTorch is for processors only)")
    torch.backends.mps.is_available = lambda: True
    assert segment.cellpose_device() == (True, "the graphics card (Apple GPU)")


def test_a_folder_named_cellpose_is_not_cellpose(tmp_path, monkeypatch):
    """An installed recap keeps the Cellpose add-on in <install>/cellpose. Started in the install
    folder, Python offers that folder as an empty package; recap must not take it for Cellpose (it
    did, and ran Cellpose in its own Python: 'cannot import name models from cellpose')."""
    import sys

    from recap import stardist_worker as sw

    (tmp_path / "cellpose" / "env").mkdir(parents=True)  # the add-on's folder: no package in it
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "cellpose", raising=False)
    import importlib

    importlib.invalidate_caches()
    assert importlib.util.find_spec("cellpose") is not None  # (what misled recap)
    assert not sw.has_cellpose()
    monkeypatch.delenv("RECAP_CELLPOSE_PYTHON", raising=False)
    monkeypatch.setattr(sw.sys, "prefix", str(tmp_path / "nowhere" / "env"))
    assert sw.cellpose_python() is None  # (not this Python)
    (tmp_path / "cellpose" / "__init__.py").write_text("", encoding="utf-8")  # a real package of that name
    importlib.invalidate_caches()
    assert sw.has_cellpose() and sw.cellpose_python() == sys.executable
