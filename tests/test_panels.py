"""recap's napari panels, with Qt off-screen and a stand-in viewer (no OpenGL needed)."""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("qtpy.QtWidgets")

from helpers import img, make_ws, run_cli  # noqa: E402
from recap.gui import common, messages, panels  # noqa: E402
from recap.workspace import Workspace  # noqa: E402


class Layer:
    def __init__(self, data, name, **kw):
        self.data, self.name, self.mode, self.contour, self.visible = np.asarray(data), name, "pan_zoom", 0, True
        self.kw = kw


class Layers(list):
    def __init__(self):
        super().__init__()
        self.selection = type("Sel", (), {"active": None})()

    def __contains__(self, name):
        return any(ly.name == name for ly in self)

    def __getitem__(self, key):
        return next(ly for ly in self if ly.name == key) if isinstance(key, str) else super().__getitem__(key)

    def remove(self, name):
        super().remove(self[name])


class Viewer:
    def __init__(self):
        self.layers = Layers()

    def _add(self, data, name, **kw):
        ly = Layer(data, name, **kw)
        ly.visible = kw.get("visible", True)
        self.layers.append(ly)
        return ly

    add_image = add_labels = add_points = _add


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def ws(synth_dir, monkeypatch):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir, "-i", img(synth_dir, "img1.tif")).exit_code == 0
    monkeypatch.setattr(common, "STATE", common.SharedState())
    monkeypatch.setattr(common, "run_in_background", lambda fn, done, err, bridge=None: done(fn()))
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: "ana")
    yes = QtWidgets.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(messages, "question", lambda *a, **k: yes)
    monkeypatch.setattr(messages, "information", lambda *a, **k: None)
    from qtpy.QtGui import QDesktopServices

    monkeypatch.setattr(QDesktopServices, "openUrl", lambda *a: True)
    return synth_dir


def _select(panel, *names):
    panel.table.clearSelection()
    mode = QtWidgets.QAbstractItemView.SelectionMode
    panel.table.setSelectionMode(mode.MultiSelection)
    for name in names:
        row = next(i for i in range(panel.table.rowCount()) if panel.table.item(i, 0).text() == name)
        panel.table.selectRow(row)
    panel.table.setSelectionMode(mode.ExtendedSelection)


def _state(panel, name):
    row = next(i for i in range(panel.table.rowCount()) if panel.table.item(i, 0).text() == name)
    return panel.table.item(row, 3).text()


def test_new_workspace_from_a_settings_file(app, synth_dir, monkeypatch):
    monkeypatch.setattr(common, "STATE", common.SharedState())
    (synth_dir / "old.yaml").write_text("input: {images: [data/*.tif]}\noutput: {directory: res}\n", encoding="utf-8")
    from recap.gui import dialogs

    def press_copy(box):
        box.clickedButton = lambda: box.buttons()[0]  # "Copy a settings file..."
        return 0

    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", press_copy)
    monkeypatch.setattr(messages, "open_file", lambda *a, **k: synth_dir / "old.yaml")
    new = dialogs.make_workspace(None, synth_dir)
    assert new.has_settings and len(new.status()) == 6  # every image of the folder
    assert "images" not in (synth_dir / "recap.yaml").read_text(encoding="utf-8")  # input.images is not copied
    assert new.settings().output.directory.as_posix() == "res"


def test_training_panel(app, ws):
    w = Workspace(ws)
    w.scan()
    sha = next(r["sha256"] for r in w.status() if r["name"] == "img1.tif")
    import tifffile

    w.save_mask(sha, tifffile.imread(w.latest_masks(sha)[1]))
    common.STATE.workspace = w
    w.register_model("stardist", 1, w.model_dir("stardist", 1), parent="2D_versatile_fluo",
                     metrics={"new": {"f1": 0.9}}, train_images=[sha], note="first")  # fmt: skip
    tr = panels.TrainingPanel(Viewer())
    assert "1 image(s) with an approved corrected mask" in tr.where.text()  # training: corrected masks
    assert tr.versions.rowCount() == 1 and tr.versions.item(0, 0).text() == "v1"
    tr.versions.selectRow(0)
    tr.use_selected()
    assert w.model_in_use("stardist") == 1 and tr.versions.item(0, 1).text() == "yes"


def test_questions_from_a_background_thread(app, monkeypatch):
    """Work in a background thread asks the person and waits for the answer."""
    import threading
    import time

    yes = QtWidgets.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(messages, "question", lambda *a, **k: yes)
    asker = common.Asker(None)
    got = []
    th = threading.Thread(target=lambda: got.append(asker.yesno("Import 3 points?")))
    th.start()
    deadline = time.time() + 5
    while th.is_alive() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert got == [True]
    assert asker.yesno("same thread") is True  # no deadlock when asked from the window's thread


def test_ai_setup_chooses_the_assistant_and_adds_recap_to_it(app, ws, tmp_path, monkeypatch):
    import json
    import zipfile

    from recap import mcp_server
    from recap.ai import config, launch
    from recap.gui import connect

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(mcp_server, "_system", lambda: "linux")
    monkeypatch.setattr(launch, "_system", lambda: "linux")
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    said = []
    monkeypatch.setattr(messages, "information", lambda *a, **k: said.append(a[2]))
    monkeypatch.setattr(messages, "warning", lambda *a, **k: said.append(a[2]))
    w = Workspace(ws)
    common.STATE.workspace = w
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setattr(mcp_server.Path, "home", lambda: home)
    changed, opened, ran, started = [], [], [], []
    d = connect.ConnectDialog(
        None,
        lambda: changed.append(1),
        opener=lambda path: opened.append(path) or True,
        runner=lambda argv: ran.append(argv) or (0, "ok"),
        starter=lambda argv, cwd: started.append((argv, cwd)),
    )
    a = d.apps
    assert not hasattr(d, "tabs") and not hasattr(d, "own")  # (one page: recap's own chat is gone)
    assert [a.app.itemData(i) for i in range(a.app.count())] == ["claude-desktop", "opencode", "claude-code"]
    # Claude first: one button saves the plugin file and shows it; the person uploads it in Claude
    assert a.app.currentData() == "claude-desktop" == launch.chosen() and not launch.is_added("claude-desktop")
    assert a.connect_btn.text() == "Save recap's plugin for Claude" and "brings you here" in a.state.text()
    assert a.details.isHidden() and not a.more_btn.isChecked()
    a.connect()
    (plugin,) = opened  # shown in its folder: nothing of Claude's was opened or written
    file = tmp_path / "cfg" / "Claude" / "claude_desktop_config.json"
    assert plugin == home / "Downloads" / "recap.plugin" and not file.exists()
    with zipfile.ZipFile(plugin) as z:
        assert json.loads(z.read(".mcp.json"))["mcpServers"]["recap"]["args"][-1:] == ["mcp"]
        assert json.loads(z.read(".claude-plugin/plugin.json"))["name"] == "recap"
    assert "Upload plugin" in a.state.text() and str(plugin) in a.state.text()
    assert launch.is_added("claude-desktop") and said == []
    assert a.connect_btn.text() == "Save recap's plugin for Claude again"
    # the other ways for Claude: its extension file (.mcpb), its settings file, and out of it again
    a.more_btn.setChecked(True)
    assert not a.details.isHidden() and '"mcpServers"' in a.text.toPlainText() and not a.settings_btn.isHidden()
    a.open_extension()
    assert opened[-1].name == "recap-for-claude-desktop.mcpb" and "press <b>Install</b>" in a.state.text()
    a.write_settings()
    entry = json.loads(file.read_text(encoding="utf-8"))["mcpServers"]["recap"]
    assert entry["args"][-1] == "mcp" and "start it again" in a.state.text() and a.disconnect_btn.isEnabled()
    a.disconnect()
    assert "recap" not in json.loads(file.read_text(encoding="utf-8"))["mcpServers"]
    assert not launch.is_added("claude-desktop")
    # OpenCode: one button writes its settings; Open starts it in a terminal in the workspace's folder
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: None)
    a.app.setCurrentIndex(a.app.findData("opencode"))
    assert launch.chosen() == "opencode" and changed and a.connect_btn.text() == "Add recap to OpenCode"
    a.connect()
    oc = json.loads((tmp_path / "cfg" / "opencode" / "opencode.json").read_text(encoding="utf-8"))
    assert oc["mcp"]["servers"]["recap"]["command"][-1] == "mcp" and launch.is_added("opencode")
    a.open_now()
    assert "was not found on this computer" in a.state.text() and started == []  # (no opencode here)
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: f"/usr/bin/{name}")
    a.open_now()
    ((argv, cwd),) = started
    assert cwd == str(w.root) and "opencode" in " ".join(argv) and "OpenCode is opening" in a.state.text()
    # Claude Code: its own command adds recap, for every folder
    a.app.setCurrentIndex(a.app.findData("claude-code"))
    a.connect()
    assert ran[0][1:5] == ["mcp", "remove", "--scope", "user"]
    assert ran[1][1:7] == ["mcp", "add", "--scope", "user", "recap", "--"] and ran[1][-1] == "mcp"
    assert launch.is_added("claude-code") and "added to Claude Code" in a.state.text()
    assert a.extension_btn.isHidden() and a.settings_btn.isHidden()  # (Claude's own ways only)
    # what any AI app may see: asked here
    monkeypatch.setattr(messages, "run", lambda dialog: QtWidgets.QDialog.DialogCode.Accepted)
    monkeypatch.setattr(connect.PolicyDialog, "choice", lambda self: "previews")
    a.edit_policy()
    assert config.load().policy == "previews" and "small preview" in a.policy.text()
