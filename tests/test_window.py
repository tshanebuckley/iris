"""recap's own window: the editing logic (no Qt), then the window with Qt off-screen and no canvas."""

import os
from types import SimpleNamespace

import numpy as np
import pytest

from helpers import img, make_ws, run_cli
from recap.gui.editing import OutlineEdit


def camera(viewer):
    from recap.gui.window import camera as cam

    return cam(viewer)


def _blobs():
    lab = np.zeros((60, 60), np.int32)
    lab[5:20, 5:20] = 1  # a square nucleus
    lab[30:40, 30:50] = 2  # a long one, to split
    lab[5:15, 40:46] = 3  # two pieces of one nucleus with a 1-pixel gap, to merge
    lab[5:15, 47:53] = 4
    return lab


def test_outline_edit_draw_delete_split_merge_undo():
    e = OutlineEdit(_blobs())
    assert e.n_nuclei == 4
    circle = [(50 + 6 * np.sin(t), 10 + 6 * np.cos(t)) for t in np.linspace(0, 2 * np.pi, 24)]
    new = e.draw(np.array(circle))
    assert new == 5 and (e.labels == 5).sum() > 80 and e.n_nuclei == 5
    e.allow_overlap = False  # (Draw fills empty space only)
    assert e.draw(np.array([(6, 6), (6, 18), (18, 18), (18, 6)])) is None  # only inside nucleus 1: nothing free
    e.allow_overlap = True
    assert e.delete_at(10, 10) == 1 and e.n_nuclei == 4 and not (e.labels == 1).any()
    pieces = e.split(np.array([(25, 40), (45, 40)]))
    assert len(pieces) == 1 and e.n_nuclei == 5
    assert e.label_at(35, 33) != e.label_at(35, 47)  # left and right of the cut differ
    assert e.merge(3, 4) and e.n_nuclei == 4 and (e.labels[10, 46] == 3)  # the gap is closed
    assert e.split(np.array([(55, 55), (58, 58)])) == []  # crosses nothing
    for _ in range(4):
        assert e.undo()
    assert np.array_equal(e.labels, _blobs())


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("qtpy.QtWidgets")
from qtpy import QtCore  # noqa: E402

from recap.gui import messages  # noqa: E402


@pytest.fixture
def win(synth_dir, monkeypatch):
    from qtpy.QtGui import QDesktopServices

    from recap.gui import common
    from recap.gui.window import RecapWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    make_ws(synth_dir)
    assert run_cli("run", synth_dir, "-i", img(synth_dir, "img1.tif")).exit_code == 0
    monkeypatch.setattr(common, "STATE", common.SharedState())
    monkeypatch.setattr(common, "run_in_background", lambda fn, done, err, bridge=None: done(fn()))
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: "ana")
    yes = QtWidgets.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(messages, "question", lambda *a, **k: yes)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda *a: True)
    w = RecapWindow()  # a napari ViewerModel, no canvas (no OpenGL in tests)
    w.app = app  # (a QApplication freed with the fixture's frame would take the window with it)
    w.images.open_folder(synth_dir)
    return w


TABS = ("image", "channels", "settings", "masks", "results")


def _open(w, name):
    from recap.gui import common

    sha = next(r["sha256"] for r in common.STATE.workspace.status() if r["name"] == name)
    w.images.open_image(sha)
    return sha


def _visible(w):
    return {ly.name for ly in w.viewer.layers if ly.visible}


def _mouse(w, events):
    """Drive the window's mouse handler: [(type, (y, x), button, modifiers), ...] press ... release."""
    first = events[0]
    ev = SimpleNamespace(type=first[0], position=first[1], button=first[2], modifiers=first[3])
    gen = w._mouse(w.viewer, ev)
    if gen is None:
        return
    next(gen)
    for typ, pos, button, mods in events[1:]:
        ev.type, ev.position, ev.button, ev.modifiers = typ, pos, button, mods
        try:
            next(gen)
        except StopIteration:
            break


def test_settings_and_model_export_import_in_the_app(win, tmp_path_factory, monkeypatch):
    import yaml

    from recap.gui import common
    from test_transfer import _fake_stardist

    ws, panel = common.STATE.workspace, win.images
    shared = tmp_path_factory.mktemp("shared")
    monkeypatch.setattr(messages, "save_file", lambda *a, **k: shared / "s.yaml")
    panel.export_settings()
    assert "Settings written" in panel.msg.text() and (shared / "s.yaml").is_file()
    doc = yaml.safe_load((shared / "s.yaml").read_text(encoding="utf-8"))
    doc["filters"] = {**(doc.get("filters") or {}), "min_focus": 0.42}
    (shared / "s.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")
    monkeypatch.setattr(messages, "open_file", lambda *a, **k: shared / "s.yaml")

    def keep_ours(box):
        box.clickedButton = lambda: box.buttons()[0]  # "Keep this workspace's batch settings"
        return 0

    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", keep_ours)
    panel.import_settings()
    assert "is now this workspace's settings" in panel.msg.text() and ws.settings().filters.min_focus == 0.42
    assert list((ws.data / "settings_backups").iterdir())
    # Training tab: export the selected version, import one
    v1 = _fake_stardist(ws.model_dir("stardist", 1))
    ws.register_model("stardist", 1, v1, parent="2D_versatile_fluo")
    training = win.show_jobs().training
    training.show_versions()
    training.versions.selectRow(0)
    monkeypatch.setattr(messages, "save_file", lambda *a, **k: shared / "v1.zip")
    training.export_selected()
    assert (shared / "v1.zip").is_file() and "written to" in training.log.toPlainText()
    monkeypatch.setattr(messages, "open_file", lambda *a, **k: shared / "v1.zip")
    no = QtWidgets.QMessageBox.StandardButton.No
    monkeypatch.setattr(messages, "question", lambda *a, **k: no)
    training.import_model()
    assert "Imported as StarDist v2" in training.log.toPlainText() and training.versions.rowCount() == 2


def _select(panel, names):
    panel.table.clearSelection()
    for i in range(panel.table.rowCount()):
        if panel.table.item(i, 0).text() in names:
            panel.table.selectRow(i) if len(names) == 1 else panel.table.selectionModel().select(
                panel.table.model().index(i, 0),
                QtCore.QItemSelectionModel.SelectionFlag.Select | QtCore.QItemSelectionModel.SelectionFlag.Rows,
            )


def test_uninstall_from_the_app(win, tmp_path, monkeypatch):
    from recap import uninstall as u
    from recap.gui import dialogs

    w = win
    monkeypatch.delenv("RECAP_LAUNCHER", raising=False)
    d = dialogs.UninstallDialog(w)
    assert "source folder" in d.what.text() and not d.go.isEnabled()  # pixi checkout, no icon: nothing to do
    inst = tmp_path / "recap" / "5.5.0"
    (inst / "env").mkdir(parents=True)
    (inst / "recap").write_text("", encoding="utf-8")
    (inst / "activate.sh").write_text("", encoding="utf-8")
    monkeypatch.setenv("RECAP_LAUNCHER", str(inst / "recap"))
    d = dialogs.UninstallDialog(w)
    assert str(inst.resolve()) in d.what.text() and d.go.text() == "Uninstall and close recap"
    assert "workspaces are not touched" in "".join(lb.text() for lb in d.findChildren(QtWidgets.QLabel))
    calls, quits = [], []
    monkeypatch.setattr(dialogs.UninstallDialog, "exec", lambda self: True)
    monkeypatch.setattr(u, "uninstall", lambda p, wait_for_pid=None: calls.append(p) or ["removed x"])
    monkeypatch.setattr(messages, "information", lambda *a, **k: None)
    monkeypatch.setattr(QtWidgets.QApplication.instance(), "quit", lambda: quits.append(1))
    w.images.uninstall_app()
    assert calls[0].install == inst.resolve() and quits == [1]


def test_modules_window_analysis_and_drafts(win, monkeypatch):
    from recap.ai import drafts
    from recap.gui import common, modules_window

    w = win
    ws = common.STATE.workspace
    _open(w, "img1.tif")
    m = w.show_modules()
    assert m.table.item(0, 0).text() == "★ hsv1-nuclei" and "infection_summary" in m.table.item(0, 4).text()
    from qtpy.QtCore import Qt

    m.table.horizontalHeader().setSortIndicator(0, Qt.SortOrder.AscendingOrder)  # (as Mac and Windows had it)
    m.refresh()
    assert m.table.item(0, 0).text() == "★ hsv1-nuclei"  # (the workspace's order, not sorted by name)
    m.module_box.setCurrentIndex(m.module_box.findText("hsv1-nuclei"))
    m.analysis_box.setCurrentText("infection_summary")
    m.on_box.setCurrentIndex(0)  # the open image
    m.run_analysis()
    assert m.results.rowCount() == 1 and "nuclei=4" in m.results.item(0, 1).text()
    # Add > Comes with recap: the optional built-in modules not in the workspace yet
    m._fill_built_in()
    assert any(a.text().startswith("npc-neurons: NPCs and neurons") for a in m._built_in_menu.actions())
    m.add_built_in("npc-neurons")
    from recap.modules.manager import ModuleManager

    assert "npc-neurons" in ModuleManager(ws.root).spec().modules
    m._fill_built_in()
    assert not any(a.text().startswith("npc-neurons") for a in m._built_in_menu.actions())
    # a draft (as the assistant makes them): reviewed, then enabled by a person
    drafts.create(ws.root, "area-stats", "Area stats", "Mean area")
    m.refresh()
    assert m.drafts.currentData() == "area-stats"
    review = m.review()
    assert "===== module.py =====" in review.text.toPlainText() and "New module area-stats" in review.text.toPlainText()
    monkeypatch.setattr(messages, "question", lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(modules_window.QInputDialog, "getText", lambda *a, **k: ("1.0.0", True))
    m.enable()
    assert "area-stats 1.0.0 enabled" in m.msg.text()
    assert any(m.table.item(i, 0).text() == "area-stats" for i in range(m.table.rowCount()))
    assert m.drafts.count() == 0


def _scripted(steps):
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
    from pydantic_ai.models.function import FunctionModel

    it = iter(steps)

    def fn(messages, info):
        step = next(it)
        return ModelResponse(parts=[TextPart(step)] if isinstance(step, str) else [ToolCallPart(*step)])

    return FunctionModel(fn)


def test_assistant_window_policy_first_then_chat_with_approval(win, monkeypatch):
    from recap.ai import config, providers
    from recap.gui import assistant

    w = win
    ws = common_ws()
    config.save(config.AISettings(provider="claude"))  # (an online AI: no model file to set up)
    monkeypatch.setattr(
        providers,
        "build_model",
        lambda s: _scripted(
            [("change_settings", {"level": "workspace", "values": {"filters.min_area": 60}}), "Done: min area 60."]
        ),
    )
    a = w.show_chat()
    a.threaded = False
    asked = []
    monkeypatch.setattr(assistant.PolicyDialog, "exec", lambda self: asked.append("policy") or True)
    monkeypatch.setattr(messages, "question", lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes)
    a.input.setPlainText("Set min area to 60")
    a.send()
    assert asked == ["policy"] and config.load().policy == "numbers"  # asked once, numbers by default
    assert "Done: min area 60." in a.transcript.toPlainText() and ws.settings().filters.min_area == 60
    assert a.activity.count() >= 2 and "approved by the person" in a.activity.item(a.activity.count() - 1).text()


def test_assistant_window_runs_the_ai_in_a_thread_and_asks_from_it(win, monkeypatch):
    import time

    from recap.ai import config, providers

    w = win
    s = config.load()
    s.policy, s.provider = "numbers", "claude"
    config.save(s)
    monkeypatch.setattr(
        providers,
        "build_model",
        lambda s: _scripted(
            [("change_settings", {"level": "workspace", "values": {"filters.min_area": 61}}), "Declined, fine."]
        ),
    )
    a = w.show_chat()
    a.threaded = True
    monkeypatch.setattr(messages, "question", lambda *a, **k: QtWidgets.QMessageBox.StandardButton.No)
    a.input.setPlainText("Set min area to 61")
    a.send()
    end = time.time() + 20
    while a.send_btn.text() != "Send" and time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.02)
    assert "Declined, fine." in a.transcript.toPlainText() and common_ws().settings().filters.min_area != 61


def common_ws():
    from recap.gui import common

    return common.STATE.workspace


def test_assistant_window_built_in_model_and_the_draft_question(win, monkeypatch, tmp_path):
    """The default AI is the built-in model: without its file, sending opens Set up the model (here
    it is installed from a file); the assistant's new module asks, in the window, whether to enable
    it automatically; Modules > Drafts shows that choice and can change it."""
    import dataclasses
    import hashlib

    from recap.ai import config, drafts, local, providers
    from recap.gui import assistant

    data = b"GGUF-test"
    f = tmp_path / "model.gguf"
    f.write_bytes(data)
    monkeypatch.setattr(
        local, "MODEL", dataclasses.replace(local.MODEL, sha256=hashlib.sha256(data).hexdigest(), size=9)
    )
    config.save(config.AISettings(policy="numbers"))
    a = win.show_chat()
    a.threaded = False
    assert "not installed" in a.status.text() and a.setup_btn.text() == "AI setup..."
    opened = []

    def setup(dialog):
        opened.append(dialog)
        local.install(f)  # (what "From a file..." does, in its thread)
        return True

    monkeypatch.setattr(assistant.ModelDialog, "exec", setup)
    steps = iter([
        ("create_module_draft", {"name": "area-stats", "title": "Area stats", "description": "Mean area per image"}),
        "Started area-stats.",
    ])  # fmt: skip
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
    from pydantic_ai.models.function import FunctionModel

    def fn(messages, info):
        step = next(steps)
        return ModelResponse(parts=[TextPart(step)] if isinstance(step, str) else [ToolCallPart(*step)])

    monkeypatch.setattr(providers, "build_model", lambda s: FunctionModel(fn))
    questions = []
    monkeypatch.setattr(assistant.AssistantWindow, "_ask_draft", lambda self, text: questions.append(text) or True)
    a.input.setPlainText("I need the mean area")
    a.send()
    assert len(opened) == 1 and local.find_model() is not None
    assert "Started area-stats." in a.transcript.toPlainText()
    assert len(questions) == 1 and "writing a new module, area-stats" in questions[0]
    ws = common_ws()
    assert drafts.choice(ws.root, "area-stats")["enable_when_ready"] is True
    m = win.show_modules()
    assert m.drafts.currentData() == "area-stats" and m.auto.isChecked()
    m.auto.setChecked(False)
    assert drafts.choice(ws.root, "area-stats")["enable_when_ready"] is False
    d = assistant.ModelDialog(a)  # the real dialog: says it is installed, Check works, Remove works
    assert "Installed:" in d.text.text() and d.buttons["Remove"].isEnabled()
    from pathlib import Path

    monkeypatch.setenv("RECAP_LLAMA_SERVER", str(Path(__file__).parent / "fake_llama_server.py"))
    d.check()
    d.worker.wait(60000)
    QtWidgets.QApplication.processEvents()
    QtWidgets.QApplication.processEvents()
    assert "It works on this computer" in d.progress.text() and d.buttons["Check it works"].isEnabled()
    assert "on the processor" in d.progress.text() and "tokens a second" in d.progress.text()
    from recap.ai import gpu

    assert "graphics card" in d.gpu_text.text() or "processor" in d.gpu_text.text()
    if gpu.build_for():  # the graphics-card row: what runs the model, saved for next time
        assert not d.buttons["GPU remove"].isEnabled() and d.device.currentData() == "auto"
        d.device.setCurrentIndex(d.device.findData("cpu"))
        assert gpu.device_setting() == "cpu"
    monkeypatch.setattr(messages, "question", lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes)
    d.remove()
    assert local.find_model() is None and "Not installed" in d.text.text()


def test_dialogs_block_only_their_own_window(win, monkeypatch):
    from qtpy.QtCore import QTimer

    a = win.show_chat()
    seen = {}

    def answer():
        box = QtWidgets.QApplication.activeModalWidget()
        seen["modality"] = box.windowModality()
        seen["owner"] = box.parentWidget().window()
        box.done(QtWidgets.QMessageBox.StandardButton.Yes)

    monkeypatch.undo()  # (the real messages.question, not the fixture's stand-in)
    QTimer.singleShot(50, answer)
    assert messages.ask(a.input, "Delete it?") is True
    assert seen == {"modality": QtCore.Qt.WindowModality.WindowModal, "owner": a}


def test_a_file_dialog_that_never_opened_is_asked_again_with_qts_own(win, tmp_path, monkeypatch):
    """On Windows the system's file dialog sometimes never opens and Qt comes straight back with
    nothing chosen, so Add images looked dead (reported on 5.6.0). recap asks again with Qt's own."""
    from qtpy.QtWidgets import QFileDialog

    f = tmp_path / "picked.tif"
    f.write_bytes(b"")
    native = []

    def fake_run(d):
        use_native = not d.testOption(QFileDialog.Option.DontUseNativeDialog)
        native.append(use_native)
        if use_native:
            return QtWidgets.QDialog.DialogCode.Rejected  # (the system's dialog never opened)
        d.selectFile(str(f))
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(messages, "run", fake_run)
    assert messages.open_file(win.images, "A file") == f
    assert native == [True, False]  # the system's own first, then Qt's
    native.clear()
    monkeypatch.setattr(messages, "TOO_FAST_S", 0)  # a person who cancels is not asked again
    assert messages.open_file(win.images, "A file") is None and native == [True]
    native.clear()
    monkeypatch.setenv("RECAP_QT_FILE_DIALOGS", "1")  # Qt's own from the start
    assert messages.open_file(win.images, "A file") == f and native == [False]


def test_settings_choose_the_segmentation_model(win):
    w = win
    _open(w, "img1.tif")
    w.tabs.setCurrentIndex(TABS.index("settings"))
    row = w.guided.rows["segmentation.method"]
    assert [row.edit.itemText(i) for i in range(row.edit.count())] == [
        "stardist",
        "classical",
    ]  # (Cellpose was removed in 5.14)
    before = row.get()
    other = "classical" if before != "classical" else "stardist"
    row.edit.setCurrentText(other)
    assert w.guided.unsaved() == ["segmentation.method"] and row.get() == other
    row.edit.setCurrentText(before)
    assert not w.guided.unsaved()


def test_the_app_shows_recaps_logo(win):
    from recap.gui.app import set_identity

    app = QtWidgets.QApplication.instance()
    set_identity(app)
    assert app.applicationName() == "recap" and not app.windowIcon().isNull()
    assert app.windowIcon().cacheKey() == win.windowIcon().cacheKey() or not win.windowIcon().isNull()


def test_metadata_from_a_phone(win, monkeypatch):
    """Step 1 > Phone link (lablink)...: a QR code; what the phone sends is shown, and saved only on Apply."""
    lablink = pytest.importorskip("lablink")
    import time

    from recap.gui import common
    from recap.gui.phone import PhoneLinkDialog
    from test_phone_link import message, phone

    w, panel = win, win.images
    ws = common.STATE.workspace
    sha = _open(w, "img1.tif")
    _select(panel, ["img1.tif"])
    # lablink is per image: step 1 of the open image and the Menu, not a selection of images or Home
    assert not any("phone" in a.text().lower() for a in panel.table_menu().actions())
    assert not any("phone" in b.text().lower() for b in w.home.findChildren(QtWidgets.QPushButton)) if w.home else True
    ws.set_metadata([sha], "image", {"moi": 5})

    def wait(until):
        end = time.time() + 10
        while not until() and time.time() < end:
            QtWidgets.QApplication.processEvents()
            time.sleep(0.01)
        assert until()

    replies = []
    d = PhoneLinkDialog(ws, [sha], panel, receive=phone(message(), replies))
    assert not d.code.pixmap().isNull() and "code valid for" in d.status.text()
    wait(lambda: d.pending is not None)
    cells = [[d.table.item(r, c).text() for c in range(4)] for r in range(d.table.rowCount())]
    assert cells[0] == ["viral_strain", "KOS", "", "Virus strain the culture was infected with."]
    assert cells[1][:3] == ["moi", "1", "5"]  # (what the image has now, beside what would replace it)
    assert "LabelForge 0.3" in d.note.text() and d.apply_btn.text() == "Apply to img1.tif"
    assert ws.metadata([sha])[sha] == {"moi": 5}  # (nothing saved yet)
    d.apply()
    assert ws.metadata([sha])[sha] == {"moi": 1, "viral_strain": "KOS", "organoid_age_days": 79}
    wait(lambda: bool(replies) and "ended the link" in d.status.text())
    assert replies[0].accepted and replies[0].note == "saved for img1.tif" and d.applied
    d.close()

    # refused: nothing saved, and the phone is told
    replies = []
    d = PhoneLinkDialog(ws, [sha], panel, receive=phone(message(fields={"moi": 9}), replies))
    wait(lambda: d.pending is not None)
    d.refuse()
    wait(lambda: bool(replies))
    assert not replies[0].accepted and ws.metadata([sha])[sha]["moi"] == 1 and not d.applied
    d.restart()  # (a new code)
    wait(lambda: d.pending is not None)
    d.close()  # (closing with a message waiting refuses it)
    assert d.link is None and lablink.VERSION == 1


def test_the_assistant_button_opens_the_assistant_the_person_chose(win, monkeypatch):
    """Claude Desktop by default: until recap is added to it, the button leads to AI setup; afterwards it
    opens the app. OpenCode and Claude Code open in a terminal in the workspace's folder; recap's own
    chat opens its window, which has no setup of its own any more."""
    from recap.ai import launch
    from recap.gui import assistant, connect

    w = win
    started = []
    monkeypatch.setattr(launch.subprocess, "Popen", lambda argv, cwd=None, **k: started.append((argv, cwd)))
    assert launch.chosen() == "claude-desktop"
    d = w.show_assistant()  # (not added yet)
    assert isinstance(d, connect.ConnectDialog) and "Add recap to Claude Desktop first" in d.apps.state.text()
    assert started == []
    launch.mark_added("claude-desktop")
    monkeypatch.setattr(launch, "claude_desktop_command", lambda: ["open", "-a", "Claude"])
    assert w.show_assistant() is None and started == [(["open", "-a", "Claude"], None)]
    monkeypatch.setattr(launch, "claude_desktop_command", lambda: None)  # (recap cannot find it)
    d = w.show_assistant()
    assert isinstance(d, connect.ConnectDialog) and "Open it yourself" in d.apps.state.text()
    launch.choose("opencode")
    launch.mark_added("opencode")
    monkeypatch.setattr(launch, "_system", lambda: "windows")
    monkeypatch.setattr(launch.shutil, "which", lambda name, *a, **k: f"C:/bin/{name}.exe")
    assert w.show_assistant() is None
    argv, cwd = started[-1]
    root = str(common_ws().root)
    assert argv == ["cmd.exe", "/c", "start", "", "/d", root, "cmd.exe", "/k", "opencode"] and cwd == root
    launch.choose("claude-code")
    launch.mark_added("claude-code")
    assert w.show_assistant() is None and started[-1][0][-1] == "claude"
    launch.choose("recap")
    a = w.show_assistant()
    assert isinstance(a, assistant.AssistantWindow) and a is w.show_chat()
    assert not hasattr(a, "provider") and a.setup_btn.text() == "AI setup..." and "sees:" in a.status.text()


def test_lasso_merge_and_split_and_several_vrcs_in_a_nucleus():
    box = lambda y0, x0, y1, x1: np.array([(y0, x0), (y0, x1), (y1, x1), (y1, x0)], float)  # noqa: E731
    lab = np.zeros((60, 80), np.int32)
    lab[10:30, 10:30], lab[10:30, 34:54], lab[40:55, 10:70] = 1, 2, 3
    vrc = np.zeros_like(lab)
    vrc[12:18, 12:18] = vrc[22:27, 20:26] = 1  # two compartments in nucleus 1
    vrc[14:20, 40:46] = 2
    e = OutlineEdit(lab, {}, vrc)
    assert e.merge_lasso(box(5, 5, 35, 20)) is None  # one piece only (and less than half of it): nothing
    kept = e.merge_lasso(box(5, 5, 35, 60))  # around nuclei 1 and 2
    assert kept in (1, 2) and e.n_nuclei == 2
    assert (e.labels[10:30, 10:54] == kept).all()  # the whole gap between them is filled, not a wisp
    assert (e.labels[40:55] == 3)[:, 10:70].all()  # the nucleus outside the lasso is untouched
    assert set(np.unique(e.vrc)) == {0, kept}  # the VRCs go with the nucleus
    new = e.split_lasso(box(35, 40, 58, 75))  # the right half of nucleus 3
    assert len(new) == 1 and (e.labels == new[0]).sum() == 15 * 30 and (e.labels == 3).sum() == 15 * 30
    assert e.split_lasso(box(0, 0, 59, 79)) == []  # every nucleus wholly inside: nothing to cut
    # a nucleus holds several VRCs: drawing adds one; a click takes one away, beside them all of them
    assert e.draw_vrc(box(11, 40, 16, 50)) == kept and e.n_vrc() == 1
    before = int((e.vrc > 0).sum())
    assert e.delete_vrc(14, 14) == kept and 0 < int((e.vrc > 0).sum()) < before
    assert e.delete_vrc(28, 28) == kept and not e.vrc.any()
    while e.undo():
        pass
    assert np.array_equal(e.labels, lab) and np.array_equal(e.vrc, vrc)


def test_masks_lie_over_the_image_the_lasso_shows_and_arrow_keys_move_it(win):
    from qtpy.QtCore import Qt

    from recap.gui.window import DRAW_LAYER, VRC_LAYER, camera

    w = win
    _open(w, "img1.tif")
    w.show_tab("masks")
    masks = [ly for ly in w.viewer.layers if ly.__class__.__name__ == "Labels"]
    assert masks and all(ly.blending == "translucent_no_depth" for ly in masks)  # none hides what is under it
    nuclei = w.outlines.mask_layer()
    assert nuclei.contour == 2 and nuclei.opacity == 1.0 and "nuclei" in w.view.fill_btns  # outlines to begin with
    w.view.fill_btns["nuclei"].setChecked(True)
    assert nuclei.contour == 0 and 0 < nuclei.opacity < 0.5 and w.view.fill_btns["nuclei"].text() == "filled"
    w.view.width.setValue(4)  # (the outline width leaves a filled mask filled)
    assert nuclei.contour == 0
    w.view.fill_btns["nuclei"].setChecked(False)
    assert nuclei.contour == 4 and nuclei.opacity == 1.0
    vrc = w.outlines.vrc_layer()
    if vrc is not None:
        assert vrc.name == VRC_LAYER and vrc.contour == 0  # filled to begin with
        w.view.fill_btns["VRC"].setChecked(False)
        assert vrc.contour == 4 and vrc.opacity == 1.0
    # each stain has a brightness of its own
    names = list(w.view.sliders)
    assert len(names) == 2
    layer = {ly.name: ly for ly in w.channel_layers()}
    before = {n: tuple(layer[n].contrast_limits) for n in names}
    w.view.sliders[names[0]].setValue(200)
    assert layer[names[0]].contrast_limits[1] < before[names[0]][1]
    assert tuple(layer[names[1]].contrast_limits) == before[names[1]]
    # the lasso is a yellow path each time, also after the first one was taken away
    for _ in range(2):
        w.outlines.show_path([(5, 5), (5, 30), (30, 30)])
        d = w.viewer.layers[DRAW_LAYER]
        assert list(d.shape_type) == ["path"] and d.edge_width[0] >= 1 and d.visible
        assert d.edge_color[0][:3].tolist() == [1, 1, 0] and w.viewer.layers[-1] is d
        w.outlines.show_path([])
        assert d.nshapes == 0
    assert w.outlines.drags()
    for tool in ("split", "merge"):
        w.outlines.set_tool(tool)
        assert w.outlines.drags() and not camera(w.viewer).mouse_pan
    # arrow keys move the image, locked or not, by the step chosen
    w.view.lock.setChecked(True)
    cam = camera(w.viewer)
    assert not cam.mouse_zoom
    c0 = tuple(cam.center)
    assert w.pan_by_key(Qt.Key.Key_Right) and cam.center[-1] > c0[-1] and cam.center[-2] == c0[-2]
    step = cam.center[-1] - c0[-1]
    assert w.pan_by_key(Qt.Key.Key_Left) and abs(cam.center[-1] - c0[-1]) < 1e-6
    assert w.pan_by_key(Qt.Key.Key_Down) and cam.center[-2] > c0[-2] and w.pan_by_key(Qt.Key.Key_Up)
    w.view.step.setCurrentIndex(2)
    cam.center = c0
    w.pan_by_key(Qt.Key.Key_Right, fast=True)
    assert cam.center[-1] - c0[-1] > 5 * step and not w.pan_by_key(Qt.Key.Key_A)
    w.view.lock.setChecked(False)


def test_nuclei_may_overlap_each_one_whole_and_the_overlap_is_shared():
    """A nucleus can be drawn inside or across another. Each stays one whole mask; in the overlap
    the signal is divided by the number of nuclei there, and the undivided values are kept."""
    from recap import overlap
    from recap.config import MeasurementConfig
    from recap.measure import measure_nuclei

    box = lambda y0, x0, y1, x1: np.array([(y0, x0), (y0, x1), (y1, x1), (y1, x0)], float)  # noqa: E731
    lab = np.zeros((60, 80), np.int32)
    lab[10:40, 10:50] = 1  # 1200 px
    e = OutlineEdit(lab)
    inner = e.draw(box(15, 15, 25, 25))  # inside nucleus 1: on top, nucleus 1 whole beneath it
    assert inner == 2 and e.n_nuclei == 2 and e.label_at(20, 20) == 2
    assert e.full(1).sum() == 1200 and e.full(2).sum() == 121 and len(e.under) == 1
    across = e.draw(box(30, 40, 55, 70))  # across its corner
    assert e.full(across).sum() == 26 * 31 and e.full(1).sum() == 1200 and e.n_overlapping() == 3
    touch = e.draw(box(38, 10, 47, 30))  # two rows too far: a sliver, not an overlap
    assert (e.labels == touch).sum() == e.full(touch).sum() < 10 * 21 and e.full(1).sum() == 1200
    cov = overlap.coverage(e.labels, e.under)
    assert cov.max() == 2 and (cov == 2).sum() == 121 + 10 * 10
    dapi = np.zeros(lab.shape)
    for k in (1, inner, across, touch):
        dapi += 100.0 * e.full(k)  # each nucleus adds 100: 200 where two are projected onto a pixel
    t = measure_nuclei(e.labels, dapi, dapi, dapi / 400, MeasurementConfig(), under=e.under).set_index("label")
    assert t.area.to_dict() == {1: 1200, inner: 121, across: 806, touch: int(e.full(touch).sum())}
    assert np.allclose(t.dapi_mean, 100) and np.allclose(t.dapi_integrated, 100 * t.area)  # shared in the overlap
    assert t.dapi_mean_raw[inner] == 200 and t.dapi_mean_raw[1] > 100 and t.dapi_mean_raw[touch] == 100
    assert t.overlap_area.to_dict() == {1: 221, inner: 121, across: 100, touch: 0}
    assert t.icp8_integrated_raw[1] == t.dapi_integrated_raw[1] == 100 * 1200 + 100 * 221
    # saved beside the mask and read back; a mask without overlap has no such file
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "m.tif"
        assert overlap.save(f, e.labels, e.under) == overlap.sidecar(f) and overlap.sidecar(f).name == "m_under.tif"
        assert np.array_equal(overlap.load(f, lab.shape), e.under) and overlap.load(Path(d) / "other.tif") is None
        assert overlap.save(Path(d) / "flat.tif", lab, None) is None
    # deleting the one on top brings what was under it back; undo restores everything
    assert e.delete_at(20, 20) == inner and e.label_at(20, 20) == 1 and e.n_nuclei == 3
    while e.undo():
        pass
    assert np.array_equal(e.labels, lab) and len(e.under) == 0
    # renumbering and dropping nuclei (clean-up, filters) carries the hidden parts along
    raw = np.zeros((20, 40), np.int32)
    raw[2:18, 2:20], raw[2:18, 20:38] = 5, 9
    under = overlap.from_shapes(raw, {5: np.nonzero(np.pad(np.ones((16, 22), bool), ((2, 2), (2, 16))))})
    assert (under == 5).sum() == 16 * 4
    after = np.where(raw == 5, 1, np.where(raw == 9, 2, 0))
    assert (overlap.remap(under, raw, after) == 1).sum() == 64
    assert len(overlap.remap(under, raw, np.where(raw == 9, 1, 0))) == 0  # nucleus 5 was dropped
    assert len(overlap.remap(under, raw, np.where(raw == 5, 1, 0))) == 0  # nothing hides under background
