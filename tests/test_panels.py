"""IRIS's napari panels, with Qt off-screen and a stand-in viewer (no OpenGL needed)."""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("qtpy.QtWidgets")

from helpers import img, make_ws, run_cli  # noqa: E402
from iris.gui import common, messages, panels  # noqa: E402
from iris.workspace import Workspace  # noqa: E402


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
    from iris.gui import dialogs

    def press_copy(box):
        box.clickedButton = lambda: box.buttons()[0]  # "Copy a settings file..."
        return 0

    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", press_copy)
    monkeypatch.setattr(messages, "open_file", lambda *a, **k: synth_dir / "old.yaml")
    new = dialogs.make_workspace(None, synth_dir)
    assert new.has_settings and len(new.status()) == 6  # every image of the folder
    assert "images" not in (synth_dir / "iris.yaml").read_text(encoding="utf-8")  # input.images is not copied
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


def test_ai_setup_lists_the_claude_desktops_found_and_adds_iris_to_the_one_chosen(app, ws, tmp_path, monkeypatch):
    import json
    import os
    import time

    from iris import mcp_server
    from iris.ai import launch
    from iris.gui import connect

    home = tmp_path / "home"
    monkeypatch.setattr(mcp_server.Path, "home", lambda: home)
    monkeypatch.setattr(mcp_server, "_system", lambda: "windows")
    monkeypatch.setattr(mcp_server, "claude_desktop_running", lambda: False)
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    plain = home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    package = home / "AppData" / "Local" / "Packages" / "Claude_pzs8sxrjxfjjc"
    store = package / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json"
    first = connect.ConnectDialog(None)
    a = first.apps
    assert a.install.isHidden() and a.install.count() == 0  # (no Claude Desktop here: no list)
    # two installs: the older installer's folder, used long ago, and the package (no settings folder yet)
    plain.parent.mkdir(parents=True)
    package.mkdir(parents=True)
    past = time.time() - 86400
    os.utime(plain.parent, (past, past))
    a.refresh()
    assert not a.install.isHidden() and [a.install.itemData(i) for i in range(3)] == [str(store), str(plain), ""]
    assert "Microsoft Store" in a.install.itemText(0) and "older installer" in a.install.itemText(1)
    assert a.install.itemText(2) == "Every one found (2)"
    assert a.claude_file() == store and str(store) in a.state.text()  # (the one last used is offered)
    a.connect()
    assert "iris" in json.loads(store.read_text(encoding="utf-8"))["mcpServers"] and not plain.exists()
    # another one is chosen: kept for the next time, and only that file is written
    a.install.setCurrentIndex(1)
    a._install_chosen()
    assert launch.claude_file() == plain and str(plain) in a.state.text()
    a.connect()
    assert "iris" in json.loads(plain.read_text(encoding="utf-8"))["mcpServers"]
    second = connect.ConnectDialog(None)
    b = second.apps
    assert b.claude_file() == plain and b.install.currentIndex() == b.install.findData(str(plain))
    # every one found: both are written
    store.unlink()
    b.install.setCurrentIndex(b.install.findData(""))
    b._install_chosen()
    assert b.claude_file() is None and launch.claude_file() is None and "Every Claude Desktop found" in b.state.text()
    b.connect()
    third = connect.ConnectDialog(None)
    assert store.is_file() and third.apps.install.currentData() == ""
    # a chosen install that is gone: the one last used is offered again
    launch.choose_claude_file(home / "elsewhere" / "claude_desktop_config.json")
    fourth = connect.ConnectDialog(None)
    assert fourth.apps.claude_file() == mcp_server.claude_desktop_installs()[0]
    # another assistant: no list
    b.app.setCurrentIndex(b.app.findData("opencode"))
    assert b.install.isHidden()
    # OpenCode: IRIS's pictures in its chat, ticked as it comes; the person's choice is kept
    assert not b.pictures.isHidden() and b.pictures.isChecked() and mcp_server.opencode_pictures()
    b.pictures.setChecked(False)
    fifth = connect.ConnectDialog(None)
    assert not mcp_server.opencode_pictures() and not fifth.apps.pictures.isChecked()
    b.pictures.setChecked(True)
    assert mcp_server.opencode_pictures()
    b.app.setCurrentIndex(b.app.findData("claude-desktop"))
    assert b.pictures.isHidden()
    launch.choose("claude-desktop")


def test_ai_setup_chooses_the_assistant_and_adds_iris_to_it(app, ws, tmp_path, monkeypatch):
    import json
    import zipfile

    from iris import mcp_server
    from iris.ai import launch
    from iris.gui import connect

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
    assert not hasattr(d, "tabs") and not hasattr(d, "own")  # (one page: IRIS's own chat is gone)
    assert [a.app.itemData(i) for i in range(a.app.count())] == ["claude-desktop", "copilot", "opencode", "claude-code"]
    # Claude first: with no Claude Desktop on the computer, the page says so and nothing is written
    assert a.app.currentData() == "claude-desktop" == launch.chosen() and not launch.is_added("claude-desktop")
    assert a.connect_btn.text() == "Add IRIS to Claude" and "found no Claude Desktop" in a.state.text()
    assert a.details.isHidden() and not a.more_btn.isChecked()
    file = tmp_path / "cfg" / "Claude" / "claude_desktop_config.json"
    a.connect()
    assert "start it once" in a.state.text() and not file.exists() and not launch.is_added("claude-desktop")
    # with one: the file is named before anything is written (and the old IRIS entry in it); one button
    # keeps a copy, takes old IRIS entries out, writes the current one and says what to do next
    file.parent.mkdir(parents=True)
    old = {"mcpServers": {"iris-5.16": {"command": "C:/old/5.16.0/iris.bat", "args": ["mcp"]}, "x": {"command": "y"}}}
    file.write_text(json.dumps(old), encoding="utf-8")
    a.refresh()
    assert str(file) in a.state.text() and "iris-5.16" in a.state.text() and "brings you here" in a.state.text()
    a.connect()
    servers = json.loads(file.read_text(encoding="utf-8"))["mcpServers"]
    assert set(servers) == {"iris", "x"} and servers["iris"]["args"][-1] == "mcp" and said == []
    text = a.state.text()
    assert "iris-5.16" in text and "iris-backup-" in text and "Quit Claude Desktop completely" in text
    assert launch.is_added("claude-desktop") and a.connect_btn.text() == "Add IRIS to Claude again"
    assert a.disconnect_btn.isEnabled() and not a.folder_btn.isHidden()
    a.show_file()
    assert opened[-1] == file
    # the other ways for Claude: its plugin file (to upload) and its extension file (.mcpb)
    a.more_btn.setChecked(True)
    assert not a.details.isHidden() and '"mcpServers"' in a.text.toPlainText() and not a.plugin_btn.isHidden()
    a.save_plugin()
    plugin = opened[-1]
    assert plugin == home / "Downloads" / "iris.plugin" and "Upload plugin" in a.state.text()
    with zipfile.ZipFile(plugin) as z:
        assert json.loads(z.read(".mcp.json"))["mcpServers"]["iris"]["args"][-1:] == ["mcp"]
        assert json.loads(z.read(".claude-plugin/plugin.json"))["name"] == "iris"
    a.open_extension()
    assert opened[-1].name == "iris-for-claude-desktop.mcpb" and "press <b>Install</b>" in a.state.text()
    a.disconnect()
    assert "iris" not in json.loads(file.read_text(encoding="utf-8"))["mcpServers"]
    assert not launch.is_added("claude-desktop")
    # OpenCode: one button writes its settings; Open starts it in a terminal in the workspace's folder
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: None)
    a.app.setCurrentIndex(a.app.findData("opencode"))
    assert launch.chosen() == "opencode" and changed and a.connect_btn.text() == "Add IRIS to OpenCode"
    a.connect()
    oc = json.loads((tmp_path / "cfg" / "opencode" / "opencode.json").read_text(encoding="utf-8"))
    assert oc["mcp"]["servers"]["iris"]["command"][-1] == "mcp" and launch.is_added("opencode")
    a.open_now()
    assert "was not found on this computer" in a.state.text() and started == []  # (no opencode here)
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: f"/usr/bin/{name}")
    a.open_now()
    ((argv, cwd),) = started
    assert cwd == str(w.root) and "opencode" in " ".join(argv) and "OpenCode is opening" in a.state.text()
    # Claude Code: its own command adds IRIS, for every folder
    a.app.setCurrentIndex(a.app.findData("claude-code"))
    a.connect()
    assert ran[0][1:5] == ["mcp", "remove", "--scope", "user"]
    assert ran[1][1:7] == ["mcp", "add", "--scope", "user", "iris", "--"] and ran[1][-1] == "mcp"
    assert launch.is_added("claude-code") and "added to Claude Code" in a.state.text()
    assert a.extension_btn.isHidden() and a.plugin_btn.isHidden()  # (Claude's own ways only)
    # GitHub Copilot in VS Code: Copilot's own settings file; Open starts VS Code in the workspace's folder
    a.app.setCurrentIndex(a.app.findData("copilot"))
    assert a.connect_btn.text() == "Add IRIS to GitHub Copilot (VS Code)" and "mcp-config.json" in a.state.text()
    a.connect()
    cp = json.loads((home / ".copilot" / "mcp-config.json").read_text(encoding="utf-8"))["mcpServers"]["iris"]
    assert cp["type"] == "stdio" and cp["args"][-1] == "mcp" and cp["tools"] == ["*"]
    assert "Reload Window" in a.state.text() and launch.is_added("copilot")
    started.clear()
    a.open_now()
    ((argv, cwd),) = started
    assert argv[-1] == str(w.root) and "code" in argv[-2] and "Copilot Chat" in a.state.text()
    # what an assistant is given is said on the page (the data policy and its dialog are gone)
    assert "pictures of your images" in a.sees.text() and not hasattr(connect, "PolicyDialog")
    # modules an assistant writes: enabled when their tests pass, unless this box is ticked
    from iris.ai import config as ai_config

    assert not a.ask_first.isChecked() and not ai_config.load().ask_before_enabling
    a.ask_first.setChecked(True)
    assert ai_config.load().ask_before_enabling


def test_ai_setup_gets_all_science_skills_only_when_asked(app, tmp_path, monkeypatch):
    import zipfile

    from qtpy.QtWidgets import QMessageBox

    from iris.ai import science
    from iris.gui import connect, messages

    d = connect.ConnectDialog(None)
    a = d.apps
    assert a.science_btn.text() == "Get all science skills" and "27 MB" in a.science_btn.toolTip()
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    asked = []
    monkeypatch.setattr(messages, "question", lambda parent, title, text, *x, **k: asked.append(text) or answers.pop(0))
    archive = tmp_path / "c.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("top/skills/qutip/SKILL.md", "---\nname: qutip\ndescription: Quantum.\n---\n")
    fetched = []
    a.downloader = lambda url, file: fetched.append(url) or file.write_bytes(archive.read_bytes())
    a.fetch_science()  # (No: nothing is downloaded)
    assert fetched == [] and "17 general science skills come with IRIS" in asked[0] and not science.is_fetched()
    a.fetch_science()
    assert fetched == [science.URL] and science.is_fetched() and "All 1 science skills are in" in a.state.text()
    a.fetch_science()  # (there already: said, not asked or downloaded again)
    assert len(asked) == 2 and len(fetched) == 1 and "1 more you downloaded" in a.state.text()


def test_asking_claude_opens_a_new_chat_with_the_request_written_in_it(monkeypatch):
    """Ask AI copied the request and brought Claude up: nothing started in its chat until the person
    pasted. Claude's desktop app takes a prompt in its claude:// link: a new chat opens with the
    request in its box, to press Enter on. A request too long for a link becomes a short one that
    sends the assistant to the request IRIS keeps; without the link, the app opens as before."""
    from urllib.parse import parse_qs, urlsplit

    from iris.ai import launch

    link = launch.claude_chat_link("Use IRIS to make the masks of img1.tif, step by step & show me.")
    assert link.startswith("claude://claude.ai/new?q=") and " " not in link and "&" not in link.split("?q=")[1]
    assert parse_qs(urlsplit(link).query)["q"] == ["Use IRIS to make the masks of img1.tif, step by step & show me."]
    long = launch.claude_chat_link("x " * 3000)
    assert len(long) <= launch.LINK_LIMIT and parse_qs(urlsplit(long).query)["q"] == [launch.SHORT_REQUEST]
    assert "workspace_overview" in launch.SHORT_REQUEST
    started, copied = [], []
    monkeypatch.setattr(launch, "_system", lambda: "mac")
    monkeypatch.setattr(launch, "claude_desktop_command", lambda: ["open", "-a", "Claude"])
    said = launch.ask("claude-desktop", "Do this.", None, lambda argv, cwd: started.append(argv), copied.append)
    assert started == [["open", "claude://claude.ai/new?q=Do%20this."]] and copied == ["Do this."]
    assert "new chat with your request written in it: press Enter" in said
    # no Claude on this computer that takes the link: the app is opened the old way, the person pastes
    monkeypatch.setattr(launch, "claude_chat_command", lambda prompt: None)
    started.clear()
    said = launch.ask("claude-desktop", "Do this.", None, lambda argv, cwd: started.append(argv), copied.append)
    assert started == [["open", "-a", "Claude"]] and "Your request is copied" in said
    # Windows: only when the claude link is registered there; then through the link's own handler
    monkeypatch.undo()
    monkeypatch.setattr(launch, "_system", lambda: "windows")
    import sys
    from types import SimpleNamespace

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def reg(found):
        def open_key(root, name):
            if not found:
                raise OSError(2, "not there")
            return Key()

        return SimpleNamespace(HKEY_CLASSES_ROOT=0, OpenKey=open_key, QueryValueEx=lambda key, name: ("", 1))

    monkeypatch.setitem(sys.modules, "winreg", reg(True))
    argv = launch.claude_chat_command("Hello there")
    assert argv == ["rundll32.exe", "url.dll,FileProtocolHandler", "claude://claude.ai/new?q=Hello%20there"]
    monkeypatch.setitem(sys.modules, "winreg", reg(False))
    assert launch.claude_chat_command("Hello there") is None


def test_ai_setup_is_shown_a_claude_desktop_somewhere_else(tmp_path, monkeypatch):
    """AI setup > Claude is somewhere else...: the settings folder and the program a person shows are
    used at once and kept; Forget goes back to the usual places."""
    pytest.importorskip("qtpy")
    from qtpy.QtWidgets import QApplication

    from iris import mcp_server
    from iris.ai import launch
    from iris.gui import connect, messages

    app = QApplication.instance() or QApplication([])  # noqa: F841
    monkeypatch.setattr(mcp_server, "client_files", _only_said(mcp_server))
    d = connect.ConnectDialog(None)
    a = d.apps
    a.app.setCurrentIndex(a.app.findData("claude-desktop"))
    assert not a.elsewhere_btn.isHidden() and a.install.count() == 0
    assert "Claude is somewhere else" in a._found("claude-desktop")
    folder = tmp_path / "D" / "Claude"
    folder.mkdir(parents=True)
    monkeypatch.setattr(messages, "open_folder", lambda *x, **k: folder)
    a._say_settings()
    file = folder / "claude_desktop_config.json"
    assert a.claude_file() == file and "There is no claude_desktop_config.json" in a.state.text()
    file.write_text("{}")
    a._say_settings()
    assert "There is no" not in a.state.text() and "Add IRIS to Claude" in a.state.text()
    program = tmp_path / "D" / "claude.exe"
    monkeypatch.setattr(messages, "open_files", lambda *x, **k: [program])
    a._say_program()
    assert "not a program IRIS can start" in a.state.text()
    program.write_text("")
    program.chmod(0o755)
    a._say_program()
    assert str(program) in a.state.text() and launch.claude_desktop_command() == [str(program)]
    monkeypatch.setattr(messages, "open_folder", lambda *x, **k: None)  # (cancelled: nothing changes)
    a._say_settings()
    assert a.claude_file() == file
    a._forget_places()
    assert a.install.count() == 0 and launch.claude_desktop_program() is None
    a.app.setCurrentIndex(a.app.findData("opencode"))
    assert a.elsewhere_btn.isHidden()


def _only_said(mcp_server):
    """client_files with none of the places Claude Desktop is usually in (this computer may have one)."""
    real = mcp_server.client_files
    return lambda client: mcp_server.claude_desktop_places() if client == "claude-desktop" else real(client)
