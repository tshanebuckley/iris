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


def test_connect_dialog_writes_recap_into_an_ai_apps_settings_and_lists_the_assistants_servers(
    app, ws, tmp_path, monkeypatch
):
    import json
    import sys
    from pathlib import Path

    from recap import mcp_server
    from recap.ai import config
    from recap.gui import connect

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(mcp_server, "_system", lambda: "linux")
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: None)
    said = []
    monkeypatch.setattr(messages, "information", lambda *a, **k: said.append(a[2]))
    monkeypatch.setattr(messages, "warning", lambda *a, **k: said.append(a[2]))
    w = Workspace(ws)
    common.STATE.workspace = w
    changed = []
    d = connect.ConnectDialog(None, lambda: changed.append(1))
    a = d.apps
    assert a.app.currentData() == "claude-desktop" and a.with_ws.isChecked() and a.connect_btn.isEnabled()
    assert '"mcpServers"' in a.text.toPlainText() and "Not connected" in a.state.text()
    a.read_only.setChecked(True)
    a.connect()
    file = tmp_path / "cfg" / "Claude" / "claude_desktop_config.json"
    entry = json.loads(file.read_text(encoding="utf-8"))["mcpServers"]["recap"]
    assert entry["args"][-3:] == ["mcp", str(Path(ws).resolve()), "--read-only"]
    assert "start it again" in said[-1] and a.state.text().startswith("Connected:")
    assert a.connect_btn.text() == "Connect again" and a.disconnect_btn.isEnabled()
    a.disconnect()
    assert (
        "recap" not in json.loads(file.read_text(encoding="utf-8"))["mcpServers"] and "Not connected" in a.state.text()
    )
    a.app.setCurrentIndex(a.app.findData("opencode"))
    assert "opencode.json" in a.text.toPlainText() and '"type": "local"' in a.text.toPlainText()
    a.app.setCurrentIndex(a.app.findData("vscode"))
    assert not a.connect_btn.isEnabled() and "copy the text above" in a.state.text()
    # the assistant's own servers
    t = d.tools
    assert t.table.rowCount() == 0 and "None yet" in t.note.text()
    fake = Path(__file__).with_name("fake_mcp_server.py")

    class Add:
        def __init__(self, *a):
            self.name = type("N", (), {"text": lambda s: "calc"})()

        def words(self):
            return [sys.executable, str(fake)]

    monkeypatch.setattr(connect, "AddServerDialog", Add)
    monkeypatch.setattr(messages, "run", lambda dialog: QtWidgets.QDialog.DialogCode.Accepted)
    t.add()
    assert t.table.rowCount() == 1 and t.table.item(0, 3).text() == "works: 2 tool(s)" and changed == [1]
    assert config.load().mcp_servers["calc"].args == [str(fake)]
    t.table.selectRow(0)
    t.toggle()
    assert t.table.item(0, 1).text() == "no" and not config.load().mcp_servers["calc"].enabled
    t.table.selectRow(0)
    t.remove()
    assert t.table.rowCount() == 0 and config.load().mcp_servers == {}
    monkeypatch.undo()  # (the real dialog again: it splits a command line into words)
    box = connect.AddServerDialog()
    box.command.setText('npx -y "@scope/some server" C:/data')
    assert box.words() == ["npx", "-y", "@scope/some server", "C:/data"]
