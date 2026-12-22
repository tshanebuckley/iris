"""Shared fixtures: a synthetic two-channel image with known content.

Image (DAPI, VRC), 200 x 300 px:
  - one isolated uninfected nucleus (top left)
  - two neighbouring uninfected nuclei separated by a 2 px gap (bottom left)
  - one infected nucleus: DAPI as three peripheral crescents (marginalised chromatin)
    around a solid VRC core (right)
Expected: 4 nuclei, 1 ICP8+.
"""

import os

os.environ["RECAP_LOG_FILE"] = "0"  # no log file in the user settings folder during tests

import sys
from pathlib import Path

import numpy as np
import pytest
import tifffile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))  # lets the tests run from a checkout even if recap is not installed


def make_synthetic(seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    Y, X = 200, 300
    yy, xx = np.mgrid[:Y, :X]
    dapi = np.zeros((Y, X))
    vrc = np.zeros((Y, X))

    def disk(cy, cx, r):
        return (yy - cy) ** 2 + (xx - cx) ** 2 < r**2

    dapi[disk(50, 50, 20)] = 1000
    dapi[disk(150, 60, 20)] = 1000
    dapi[disk(150, 102, 20)] = 1000
    ang = np.arctan2(yy - 100, xx - 200)
    rr = np.hypot(yy - 100, xx - 200)
    ring = (rr > 17) & (rr < 24)
    for a0 in (-3.0, -0.9, 1.2):
        dapi[ring & (np.abs(np.angle(np.exp(1j * (ang - a0)))) < 0.8)] = 1200
    vrc[rr < 17] = 2500
    dapi += rng.normal(100, 20, (Y, X))
    vrc += rng.normal(150, 20, (Y, X))
    return np.stack([dapi, vrc]).astype(np.float32)


@pytest.fixture(autouse=True)
def _own_user_settings(tmp_path, monkeypatch):
    """Every test gets its own recap user settings (Fiji, counter name, recent workspaces)."""
    monkeypatch.setenv("RECAP_CONFIG_DIR", str(tmp_path / "user-settings"))
    monkeypatch.setenv("RECAP_MODULE_CACHE", str(tmp_path / "module-cache"))
    monkeypatch.setenv("RECAP_SECRETS_FILE", str(tmp_path / "user-settings" / "secrets.json"))
    monkeypatch.setenv("RECAP_AI_MODELS", str(tmp_path / "ai-models"))  # (never the real 3 GB model)
    monkeypatch.delenv("RECAP_AI_MODEL", raising=False)
    monkeypatch.delenv("RECAP_AI_DEVICE", raising=False)


from recap.workspace import Workspace as _Workspace  # noqa: E402

_REAL_CHANNELS_CHOSEN = _Workspace.channels_chosen


@pytest.fixture(autouse=True)
def _channels_chosen(request, monkeypatch):
    """recap 7 counts an image only once a person chose its channels. Most tests are about something
    else, so for them every image counts as chosen, with the channels of the synthetic image (DAPI 0,
    ICP8 1: recap.yaml's). A test marked `real_channels` gets the rule as it is."""
    if request.node.get_closest_marker("real_channels"):
        return
    from recap.workspace import Workspace

    monkeypatch.setattr(Workspace, "channels_chosen", lambda self, shas: dict.fromkeys(shas, True))


@pytest.fixture(autouse=True)
def _no_report_opened_by_itself(monkeypatch):
    """The Results page opens the image's report (a marimo notebook, served by a process of its own)
    when it is first shown: not in tests, except the one that is about it."""
    try:
        from recap.gui import steps
    except ImportError:  # (no Qt here)
        return
    monkeypatch.setattr(steps.ResultsPage, "AUTO_OPEN", False)


@pytest.fixture
def real_channels(monkeypatch):
    """The rule as it is, from here on in a test whose own fixtures counted images first (ask for it
    after them): only images a person chose the channels of, or that were counted, are chosen."""
    from recap.workspace import Workspace

    monkeypatch.setattr(Workspace, "channels_chosen", _REAL_CHANNELS_CHOSEN)


@pytest.fixture
def synth_dir(tmp_path):
    """Folder with six synthetic images (different noise, so different file hashes)."""
    d = tmp_path / "data"
    d.mkdir()
    for i in range(6):
        tifffile.imwrite(d / f"img{i + 1}.tif", make_synthetic(seed=i))
    return tmp_path


@pytest.fixture
def write_config(synth_dir):
    def _write(text: str, name: str = "recap.yaml") -> Path:
        p = synth_dir / name
        p.write_text(text, encoding="utf-8")
        return p

    return _write


def pytest_collection_modifyitems(config, items):
    import os

    if os.environ.get("RECAP_SLOW_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="slow; run with RECAP_SLOW_TESTS=1")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip)


def pytest_sessionfinish(session, exitstatus):
    """End the Qt side in order while the application still exists: let background work finish,
    deliver what is queued, and free the windows the tests left behind. Without this the
    interpreter frees them in whatever order it likes as it exits, after every test has passed,
    and that can crash the process (seen once on Linux: exit code 139 after `289 passed`)."""
    import gc

    global _exit_status
    widgets = sys.modules.get("qtpy.QtWidgets")
    app = widgets.QApplication.instance() if widgets is not None else None
    if app is None:
        return
    _exit_status = int(exitstatus)
    from qtpy.QtCore import QThreadPool

    QThreadPool.globalInstance().waitForDone(10_000)
    for _ in range(3):
        app.processEvents()
        gc.collect()


_exit_status = None  # set when Qt was used: the process then ends without the interpreter's teardown


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config):
    """With Qt loaded, end the process here, after pytest has printed everything, instead of letting
    the interpreter tear down Qt, napari and vispy objects in its own order. That teardown still
    crashed now and then on Linux after every test had passed (exit code 139 after `248 passed`,
    "no Python frame"), which failed CI for nothing. The exit status is pytest's own."""
    if _exit_status is None:
        return
    import os

    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(_exit_status)
