"""IRIS's own window: the editing logic (no Qt), then the window with Qt off-screen and no canvas."""

import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from helpers import img, make_ws, run_cli
from iris.gui.editing import OutlineEdit


def camera(viewer):
    from iris.gui.window import camera as cam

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

from iris.gui import messages  # noqa: E402


@pytest.fixture
def win(synth_dir, monkeypatch):
    from qtpy.QtGui import QDesktopServices

    from iris.gui import common
    from iris.gui.window import IrisWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    make_ws(synth_dir)
    assert run_cli("run", synth_dir, "-i", img(synth_dir, "img1.tif")).exit_code == 0
    monkeypatch.setattr(common, "STATE", common.SharedState())
    monkeypatch.setattr(common, "run_in_background", lambda fn, done, err, bridge=None: done(fn()))
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: "ana")
    yes = QtWidgets.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(messages, "question", lambda *a, **k: yes)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda *a: True)
    w = IrisWindow()  # a napari ViewerModel, no canvas (no OpenGL in tests)
    w.app = app  # (a QApplication freed with the fixture's frame would take the window with it)
    w.images.open_folder(synth_dir)
    return w


TABS = ("image", "channels", "settings", "masks", "results")


def _open(w, name):
    from iris.gui import common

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

    from iris.gui import common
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


def test_the_app_does_not_uninstall_iris(win):
    """Uninstalling is the installed program's own job (`iris uninstall`, Windows' Settings > Apps):
    the app has no menu item, dialog or method for it."""
    from iris.gui import dialogs

    labels = [a.text() for m in win.findChildren(QtWidgets.QMenu) for a in m.actions()]
    labels += [b.text() for b in win.findChildren(QtWidgets.QAbstractButton)]
    assert labels and not [x for x in labels if "ninstall" in x]
    assert not hasattr(win.images, "uninstall_app") and not hasattr(dialogs, "UninstallDialog")


def test_modules_window_analysis_and_drafts(win, monkeypatch):
    from iris.ai import drafts
    from iris.gui import common, modules_window

    w = win
    ws = common.STATE.workspace
    _open(w, "img1.tif")
    m = w.show_modules()
    assert m.table.item(0, 0).text() == "★ hsv1-nuclei" and "infection_summary" in m.table.item(0, 4).text()
    from qtpy.QtCore import Qt

    m.table.horizontalHeader().setSortIndicator(0, Qt.SortOrder.AscendingOrder)  # (as Mac and Windows had it)
    m.refresh()
    assert m.table.item(0, 0).text() == "★ hsv1-nuclei"  # (the workspace's order, not sorted by name)
    # an analysis opens as a notebook of its own (marimo); the window runs none itself
    from iris import notebook

    served = []
    monkeypatch.setattr(notebook, "serve", lambda root, name=None, **k: served.append(name) or "http://x")
    monkeypatch.setattr(notebook, "show", lambda url: True)
    m.module_box.setCurrentIndex(m.module_box.findText("hsv1-nuclei"))
    m.analysis_box.setCurrentText("infection_summary")
    assert m.open_btn.text() == "Open its notebook" and not hasattr(m, "on_box") and not hasattr(m, "run_analysis")
    m.open_btn.click()
    assert served == ["hsv1-nuclei-infection_summary"]
    assert (ws.root / "notebooks" / "hsv1-nuclei-infection_summary.py").is_file()
    # Add > Comes with IRIS: the optional built-in modules not in the workspace yet
    m._fill_built_in()
    assert any(a.text().startswith("npc-neurons: NPCs and neurons") for a in m._built_in_menu.actions())
    m.add_built_in("npc-neurons")
    from iris.modules.manager import ModuleManager

    assert "npc-neurons" in ModuleManager(ws.root).spec().modules
    m._fill_built_in()
    assert not any(a.text().startswith("npc-neurons") for a in m._built_in_menu.actions())
    # a draft (as the assistant makes them): reviewed, then enabled by a person
    drafts.create(ws.root, "area-stats", "Area stats", "Mean area")
    m.refresh()
    assert m.drafts.currentData() == "area-stats"
    review = m.review()
    assert m.review() is review  # (a draft's review that is open comes forward: no second window)
    assert "===== module.py =====" in review.text.toPlainText() and "New module area-stats" in review.text.toPlainText()
    monkeypatch.setattr(messages, "question", lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(modules_window.QInputDialog, "getText", lambda *a, **k: ("1.0.0", True))
    m.enable()
    assert "area-stats 1.0.0 enabled" in m.msg.text()
    assert any(m.table.item(i, 0).text() == "area-stats" for i in range(m.table.rowCount()))
    assert m.drafts.count() == 0


def common_ws():
    from iris.gui import common

    return common.STATE.workspace


def test_dialogs_block_only_their_own_window(win, monkeypatch):
    from qtpy.QtCore import QTimer

    a = win.show_modules()
    seen = {}

    def answer():
        box = QtWidgets.QApplication.activeModalWidget()
        seen["modality"] = box.windowModality()
        seen["owner"] = box.parentWidget().window()
        box.done(QtWidgets.QMessageBox.StandardButton.Yes)

    monkeypatch.undo()  # (the real messages.question, not the fixture's stand-in)
    QTimer.singleShot(50, answer)
    assert messages.ask(a.table, "Delete it?") is True
    assert seen == {"modality": QtCore.Qt.WindowModality.WindowModal, "owner": a}


def test_a_file_dialog_that_never_opened_is_asked_again_with_qts_own(win, tmp_path, monkeypatch):
    """On Windows the system's file dialog sometimes never opens and Qt comes straight back with
    nothing chosen, so Add images looked dead (reported on 5.6.0). IRIS asks again with Qt's own."""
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
    monkeypatch.setenv("IRIS_QT_FILE_DIALOGS", "1")  # Qt's own from the start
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


def test_the_app_shows_the_logo(win):
    from iris.gui.app import set_identity

    app = QtWidgets.QApplication.instance()
    set_identity(app)
    assert app.applicationName() == "iris" and not app.windowIcon().isNull()
    assert app.windowIcon().cacheKey() == win.windowIcon().cacheKey() or not win.windowIcon().isNull()


def test_metadata_from_a_phone(win, monkeypatch):
    """Step 1 > Phone link (lablink)...: a QR code; what the phone sends is shown, and saved only on Apply."""
    lablink = pytest.importorskip("lablink")
    import time

    from iris.gui import common
    from iris.gui.phone import PhoneLinkDialog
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
    """Claude by default: until IRIS is added to it, the button leads to AI setup; afterwards it opens
    the app. OpenCode and Claude Code open in a terminal in the workspace's folder. IRIS's own chat
    (removed in 5.17), if it was the choice, counts as Claude."""
    from iris.ai import config, launch
    from iris.gui import connect

    w = win
    started = []
    monkeypatch.setattr(launch.subprocess, "Popen", lambda argv, cwd=None, **k: started.append((argv, cwd)))
    assert launch.chosen() == "claude-desktop"
    d = w.show_assistant()  # (not added yet)
    assert isinstance(d, connect.ConnectDialog) and "Add IRIS to Claude first" in d.apps.state.text()
    assert started == []
    launch.mark_added("claude-desktop")
    monkeypatch.setattr(launch, "claude_desktop_command", lambda: ["open", "-a", "Claude"])
    assert w.show_assistant() is None and started == [(["open", "-a", "Claude"], None)]
    monkeypatch.setattr(launch, "claude_desktop_command", lambda: None)  # (IRIS cannot find it)
    d = w.show_assistant()
    assert isinstance(d, connect.ConnectDialog) and "Open it yourself" in d.apps.state.text()
    # one AI setup window: asked for again (the menu, Home, the Assistant button), the same one comes forward
    assert w.show_connect() is d and w.show_connect() is d
    assert sum(isinstance(x, connect.ConnectDialog) for x in w.findChildren(connect.ConnectDialog)) == 1
    # the same for a page in a window of its own (one per kind: it follows the open image)
    raw = w.page_window("raw")
    assert w.page_window("raw") is raw and w.page_window("masks") is not raw and len(w.page_windows) == 2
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
    s = config.load()  # (a settings file from before 5.17, with IRIS's own chat chosen and its AI's settings)
    s.assistant = "iris"
    config.save(s)
    from iris.usersettings import load_settings, save_settings

    saved = load_settings()
    saved["ai"].update(provider="claude", model="x", mcp_servers={"files": {"command": "npx"}})
    save_settings(saved)
    assert launch.chosen() == "claude-desktop" and not hasattr(w, "show_chat")
    with pytest.raises(Exception, match="unknown assistant"):
        launch.choose("iris")


def test_merging_makes_one_nucleus_shaped_of_its_pieces():
    """Merged nuclei are one body shaped of the pieces, not the pieces with a thin bridge; a nucleus
    inside or hidden under another is a piece like any other; no pixel of a piece is lost, no other
    nucleus is touched, and the result is one piece without holes."""
    from scipy import ndimage as ndi
    from skimage import draw, measure

    from iris.gui.editing import OutlineEdit

    def disk(lab, centre, radius, value):
        rr, cc = draw.disk(centre, radius, shape=lab.shape)
        lab[rr, cc] = value

    def merged(lab, labs, **kw):
        e = OutlineEdit(lab.copy())
        e._push()
        keep = e._join(list(labs), **kw)
        mine = np.isin(lab, labs)
        assert (e.labels[mine] == keep).all()  # (nothing of the pieces is lost)
        assert (e.labels[~np.isin(lab, [0, *labs])] == lab[~np.isin(lab, [0, *labs])]).all()  # (others: untouched)
        body = e.labels == keep
        holes = ndi.binary_fill_holes(body) & ~body
        assert measure.label(body).max() == 1 and (e.labels[holes] > 0).all()  # (no hole but another nucleus)
        return e, body

    # two touching round nuclei: a waist most of the way across, not a few pixels
    lab = np.zeros((110, 150), np.int32)
    disk(lab, (55, 50), 25, 1)
    disk(lab, (55, 100), 25, 2)
    _, body = merged(lab, [1, 2])
    assert body[:, 75].sum() >= 30 and body.sum() > np.isin(lab, [1, 2]).sum() + 150
    # apart: the gap is spanned by a neck as wide as a good part of the pieces
    lab = np.zeros((110, 150), np.int32)
    disk(lab, (55, 42), 22, 1)
    disk(lab, (55, 104), 22, 2)
    _, body = merged(lab, [1, 2])
    assert body[:, 73].sum() >= 20
    # a nucleus inside the hole of another: solid
    lab = np.zeros((110, 150), np.int32)
    disk(lab, (55, 75), 34, 1)
    disk(lab, (55, 75), 20, 0)
    disk(lab, (55, 75), 9, 2)
    e, body = merged(lab, [1, 2])
    assert body[55, 60] and e.n_nuclei == 1
    # fragments around a gap (the crescents of an infected nucleus): the body they outline
    lab = np.zeros((110, 150), np.int32)
    disk(lab, (55, 75), 36, 1)
    disk(lab, (55, 75), 26, 0)
    lab[:, 60:] = 0
    disk(lab, (30, 95), 12, 2)
    disk(lab, (82, 95), 12, 3)
    _, body = merged(lab, [1, 2, 3])
    assert body[55, 75] and body.sum() > 2.5 * np.isin(lab, [1, 2, 3]).sum()
    # another nucleus between or beside the pieces keeps every pixel
    lab = np.zeros((110, 150), np.int32)
    disk(lab, (55, 40), 20, 1)
    disk(lab, (55, 110), 20, 2)
    disk(lab, (55, 75), 10, 3)
    e, _ = merged(lab, [1, 2])
    assert (e.labels == 3).sum() == (lab == 3).sum()
    # a nucleus hidden under another (its outline shows inside the outer one): two clicks, or a shape over it
    lab = np.zeros((110, 150), np.int32)
    disk(lab, (55, 75), 30, 1)
    under = np.zeros((1, 110, 150), np.int32)
    disk(under[0], (55, 75), 10, 2)
    e = OutlineEdit(lab.copy(), under=under.copy())
    assert e.n_nuclei == 2 and e.label_at(55, 75) == 1 and e.labels_at(55, 75) == [1, 2] and e.labels_at(55, 100) == [1]
    assert e.pair_at([1, 2], [1]) == (2, 1) and e.pair_at([1], [1]) is None and e.pair_at([1], [1, 2]) == (1, 2)
    assert e.merge(*e.pair_at(e.labels_at(55, 75), e.labels_at(55, 100))) and e.n_nuclei == 1
    assert not len(e.under) or not e.under.any()
    e = OutlineEdit(lab.copy(), under=under.copy())
    loop = np.zeros(lab.shape, bool)
    disk(loop, (55, 75), 12, True)
    assert e.merge_lasso(loop) == 1 and e.n_nuclei == 1 and (e.labels == 1).sum() == (lab == 1).sum()
    e.undo()
    assert e.n_nuclei == 2 and e.labels_at(55, 75) == [1, 2]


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

    from iris.gui.window import DRAW_LAYER, VRC_LAYER, camera

    w = win
    _open(w, "img1.tif")
    w.show_tab("masks")
    masks = [ly for ly in w.viewer.layers if ly.__class__.__name__ == "Labels"]
    assert masks and all(ly.blending == "translucent_no_depth" for ly in masks)  # none hides what is under it
    nuclei = w.outlines.mask_layer()
    assert nuclei.contour == 2 and nuclei.opacity == 1.0 and "nuclei" in w.view.fill_btns  # outlines to begin with
    w.view.fill_btns["nuclei"].setChecked(True)
    switch = w.view.fill_btns["nuclei"]  # (a button that looks like one: it says what the mask is shown as)
    assert nuclei.contour == 0 and 0 < nuclei.opacity < 0.5 and switch.text().endswith("Filled")
    assert switch.objectName() == "switch" and isinstance(switch, QtWidgets.QPushButton) and switch.toolTip()
    w.view.width.setValue(4)  # (the outline width leaves a filled mask filled)
    assert nuclei.contour == 0
    w.view.fill_btns["nuclei"].setChecked(False)
    assert nuclei.contour == 4 and nuclei.opacity == 1.0 and switch.text().endswith("Outline")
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
    from iris import overlap
    from iris.config import MeasurementConfig
    from iris.measure import measure_nuclei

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


def test_drawing_goes_on_after_the_first_shape(win):
    """Reported on 5.17: Draw was highlighted but dragging drew nothing. napari switches panning with
    the mouse back on whenever the active layer changes (the line being drawn is a layer), so after one
    shape a drag moved the image instead of drawing. The tool in use now decides again at once."""
    import numpy as np

    from iris.gui.window import camera

    w = win
    _open(w, "img1.tif")
    w.show_tab("masks")
    o, cam = w.outlines, camera(w.viewer)
    assert o.tool == "draw" and o.buttons["draw"].isChecked() and not cam.mouse_pan
    o.show_path([(5, 5), (5, 30), (30, 30)])  # (the lasso's line: a new layer, which napari makes active)
    assert not cam.mouse_pan
    w.viewer.layers.selection.active = w.outlines.mask_layer()  # (napari: the active layer changes)
    assert not cam.mouse_pan
    cam.mouse_pan = True  # (anything that switches it on while a drawing tool is in use)
    assert not cam.mouse_pan
    o.finish((100, 260), np.array([(90, 250), (90, 270), (110, 270), (110, 250)], float), True)
    assert not cam.mouse_pan and o.edit.n_nuclei == 5
    o.set_tool("wand")  # a tool that only clicks: dragging pans again
    assert cam.mouse_pan
    w.view.lock.setChecked(True)
    assert not cam.mouse_pan and not cam.mouse_zoom
    w.view.lock.setChecked(False)
    w.show_tab("results" if w.tabs.isTabEnabled(3) else "image")
    assert cam.mouse_pan  # (other pages: the mouse moves the image)


def test_shapes_wand_erase_and_select_as_in_fiji(win):
    """The tools that enclose something work with any shape (lasso, polygon, oval, brush); the wand
    outlines the bright object at a click; Erase takes a part away; Select moves and reshapes."""
    import numpy as np
    from qtpy.QtCore import Qt

    from iris.gui import editing as E
    from iris.gui.window import HANDLE_LAYER, SELECT_LAYER

    w = win
    _open(w, "img1.tif")
    w.show_tab("masks")
    o = w.outlines
    n0 = o.edit.n_nuclei
    assert list(o.SHAPES) == ["line", "lasso", "polygon", "oval", "brush"] and o.shape == "lasso"
    assert not o.shape_btns["lasso"].isHidden() and o.brush_size.isHidden() and o.tolerance.isHidden()
    # oval: the outline in the dragged box (Shift: a circle)
    ring = E.oval((90, 240), (110, 280))
    assert abs(ring[:, 0].min() - 90) < 0.5 and abs(ring[:, 1].max() - 280) < 0.5
    circle = E.oval((90, 240), (110, 280), circle=True)
    assert abs(np.ptp(circle[:, 0]) - np.ptp(circle[:, 1])) < 1e-6
    o.set_shape("oval")
    o.finish((90, 240), ring, True)
    assert o.edit.n_nuclei == n0 + 1 and "Oval" in o.how.text()
    # polygon: a corner per click, finished on the first corner again (or Enter, or a double-click); Esc drops it
    o.set_shape("polygon")
    for p in ((20, 230), (20, 260), (45, 260)):
        o.polygon_click(np.array(p, float))
    assert len(o.poly) == 3 and w.viewer.layers["drawing"].nshapes == 1
    assert o.key(Qt.Key.Key_Escape) and o.poly == [] and o.edit.n_nuclei == n0 + 1
    for p in ((20, 230), (20, 260), (45, 260), (45, 230)):
        o.polygon_click(np.array(p, float))
    o.polygon_click(np.array((20, 230), float))  # the first corner again
    assert o.poly == [] and o.edit.n_nuclei == n0 + 2
    for p in ((160, 200), (160, 230), (185, 230)):
        o.polygon_click(np.array(p, float))
    assert o.key(Qt.Key.Key_Return) and o.edit.n_nuclei == n0 + 3
    # brush: a painted stroke is a new nucleus; started inside a nucleus, it grows that nucleus
    o.set_shape("brush")
    assert not o.brush_size.isHidden()
    stroke = E.stroke([(100, 20), (110, 40)], 6, o.edit.labels.shape)
    assert stroke.dtype == bool and 300 < stroke.sum() < 500
    o.finish((100, 20), stroke, True, brush=True)
    assert o.edit.n_nuclei == n0 + 4
    lab = o.edit.label_at(50, 50)
    area = int((o.edit.labels == lab).sum())
    o.finish((50, 60), E.stroke([(50, 60), (50, 85)], 6, o.edit.labels.shape), True, brush=True)
    grown = int((o.edit.labels == lab).sum())
    assert grown > area and o.edit.n_nuclei == n0 + 4
    # erase: what is enclosed is taken away from the nucleus
    o.set_tool("erase")
    o.finish((50, 80), E.stroke([(50, 80), (50, 90)], 6, o.edit.labels.shape), True, brush=True)
    assert area <= int((o.edit.labels == lab).sum()) < grown
    # wand: a click on a bright object that has no outline finds it
    o.set_tool("delete")
    o.finish((150, 60), [], False)
    o.set_tool("wand")
    assert not o.tolerance.isHidden() and o.shape_btns["lasso"].isHidden()
    o.finish((150, 60), [], False)
    found = o.edit.label_at(150, 60)
    assert found and 1000 < int((o.edit.labels == found).sum()) < 1500 and o.edit.n_nuclei == n0 + 4
    o.finish((150, 60), [], False)
    assert "outlined already" in w.msg.text()
    o.finish((5, 5), [], False)  # (background: the wand refuses most of the image)
    assert o.edit.n_nuclei == n0 + 4
    # select: the nucleus is held (its outline and corner points), listed, moved, reshaped, deleted
    o.set_tool("select")
    assert not o.nuclei_list.isHidden() and o.nuclei_list.count() == o.edit.n_nuclei and o.drags()
    o.select(lab)
    assert (
        o.selected == lab
        and len(o.handles) >= 4
        and {SELECT_LAYER, HANDLE_LAYER} <= {ly.name for ly in w.viewer.layers}
    )
    assert o.nuclei_list.currentItem().data(Qt.ItemDataRole.UserRole) == lab
    c0 = np.argwhere(o.edit.labels == lab).mean(0)
    assert o.edit.move(lab, -12, 9)
    o._update()
    c1 = np.argwhere(o.edit.labels == lab).mean(0)
    assert np.allclose(c1 - c0, (-12, 9), atol=0.5) and o.selected == lab
    pts = o.handles.copy()
    pts[:, 1] = pts[:, 1].mean() + 1.5 * (pts[:, 1] - pts[:, 1].mean())  # (stretched sideways)
    before = int((o.edit.labels == lab).sum())
    assert o.edit.reshape(lab, pts) and int((o.edit.labels == lab).sum()) > 1.3 * before
    o._update()
    o._list_clicked(o.nuclei_list.item(0))
    assert o.selected == o.nuclei_list.item(0).data(Qt.ItemDataRole.UserRole)
    held = o.selected
    assert o.key(Qt.Key.Key_Delete) and o.selected is None and not (o.edit.labels == held).any()
    assert SELECT_LAYER not in {ly.name for ly in w.viewer.layers}
    for _ in range(40):
        o.undo()
    assert o.edit.n_nuclei == n0


def test_editing_regions_grow_erase_reshape_move():
    """The edits behind the new tools, without Qt."""
    import numpy as np

    from iris.gui import editing as E

    lab = np.zeros((80, 100), np.int32)
    lab[20:40, 20:40] = 1
    lab[20:40, 50:70] = 2
    vrc = np.zeros_like(lab)
    vrc[25:30, 25:30] = 1
    e = E.OutlineEdit(lab, {1: True}, vrc)
    assert e.grow(1, E.stroke([(40, 25), (46, 25)], 3, lab.shape)) and (e.labels == 1).sum() > 400
    assert not e.grow(1, E.stroke([(30, 55), (30, 60)], 2, lab.shape))  # (never into another nucleus)
    assert e.erase(E.stroke([(30, 15), (30, 45)], 2, lab.shape)) == 1  # cut across nucleus 1: two pieces
    pieces = sorted(int(v) for v in np.unique(e.labels) if v)
    assert len(pieces) == 3 and e.marks[pieces[-1]] is True  # (the piece cut off keeps the person's ICP8 choice)
    assert (e.vrc[e.labels == 0] == 0).all()
    assert e.erase(np.zeros(lab.shape, bool)) == 0
    square = E.outline_of(e.full(2))
    assert (
        len(square) == 4 and e.reshape(2, square) and (e.labels == 2).sum() == 400
    )  # the same outline: the same nucleus
    assert e.move(2, 5, 8) and np.argwhere(e.labels == 2).min(0).tolist() == [25, 58]
    assert not e.move(2, 0, 0) and not e.move(2, 500, 0)  # (nothing to do; it would leave the image)
    image = np.zeros((80, 100), np.float32)
    yy, xx = np.mgrid[:80, :100]
    image[(yy - 60) ** 2 + (xx - 50) ** 2 < 100] = 1000
    image += np.random.default_rng(0).normal(50, 5, image.shape).astype(np.float32)
    found = E.wand(image, 60, 50, 0.5)
    assert 280 < found.sum() < 340 and E.wand(image, 500, 5) is None
    new = e.draw(found)
    assert new and e.erase_vrc(np.ones(lab.shape, bool)) in (True, False)
    calls = {int(v): False for v in np.unique(e.labels) if v}
    assert e.toggle(60, 50, calls) == (new, True) and e.marks[new] is True
    assert e.clear_marks() >= 1 and e.current_marks() == {}
    for _ in range(40):
        if not e.undo():
            break
    assert np.array_equal(e.labels, lab) and e.marks == {1: True}


def test_each_tool_has_its_shapes_and_merge_split_delete_work_with_them(win):
    """Draw and Erase take every closed shape and the brush; Split a line, a lasso or a polygon; Merge a
    lasso, an oval or a brush (whatever the shape touches is joined, a small loop over the seam
    included: before 5.19 that did nothing) or two clicks; Delete a click, or a lasso or oval around
    several. Only a tool's own shapes are offered."""
    import numpy as np

    from iris.gui import editing as E

    w = win
    _open(w, "img1.tif")
    w.show_tab("masks")
    o = w.outlines
    offered = lambda: [n for n, b in o.shape_btns.items() if not b.isHidden()]  # noqa: E731
    want = {
        "draw": ["lasso", "polygon", "oval", "brush"],
        "erase": ["lasso", "polygon", "oval", "brush"],
        "delete": ["lasso", "oval"],
        "split": ["line", "lasso", "polygon"],
        "merge": ["lasso", "oval", "brush"],
    }
    for tool, shapes in want.items():
        o.set_tool(tool)
        assert offered() == shapes and o.shape in shapes, tool
    o.set_tool("split")
    o.set_shape("polygon")
    o.set_tool("merge")  # (no polygon for Merge: it falls back to Merge's first shape)
    assert o.shape == "lasso" and o.shape_btns["lasso"].isChecked()
    # a nucleus to work on, and a line across it
    lab = int(np.bincount(o.edit.labels.ravel())[1:].argmax()) + 1
    ys, xs = np.nonzero(o.edit.labels == lab)
    cy, cx, n0 = float(ys.mean()), float(xs.mean()), o.edit.n_nuclei
    line = [(ys.min() - 4, cx), (ys.max() + 4, cx)]

    def cut():
        o.set_tool("split")
        o.finish(line[0], line, True, line=True)
        assert o.edit.n_nuclei == n0 + 1

    cut()
    left, right = o.edit.label_at(cy, cx - 4), o.edit.label_at(cy, cx + 4)
    assert left and right and left != right
    # Merge: a small loop over the seam
    o.set_tool("merge")
    o.finish((cy, cx), E.oval((cy - 4, cx - 4), (cy + 4, cx + 4)), True)
    assert o.edit.n_nuclei == n0 and o.edit.label_at(cy, cx - 4) == o.edit.label_at(cy, cx + 4)
    # ... a brush stroke across it
    cut()
    o.set_tool("merge")
    o.finish((cy, cx - 5), E.stroke([(cy, cx - 5), (cy, cx + 5)], 3, o.edit.labels.shape), True, brush=True)
    assert o.edit.n_nuclei == n0
    # ... two clicks
    cut()
    o.set_tool("merge")
    o.finish((cy, cx - 4), [(cy, cx - 4)], False)
    o.finish((cy, cx + 4), [(cy, cx + 4)], False)
    assert o.edit.n_nuclei == n0
    # a shape on one nucleus only merges nothing, and says so
    o.finish((cy, cx - 6), E.oval((cy - 2, cx - 8), (cy + 2, cx - 4)), True)
    assert o.edit.n_nuclei == n0 and "at least two" in w.msg.text()
    # Delete: around the nucleus (one step to undo), or a click
    o.set_tool("delete")
    o.finish((cy, cx), E.oval((ys.min() - 3, xs.min() - 3), (ys.max() + 3, xs.max() + 3)), True)
    assert o.edit.n_nuclei == n0 - 1 and "Deleted 1 nucleus" in w.msg.text()
    o.undo()
    assert o.edit.n_nuclei == n0
    o.finish((cy, cx), [(cy, cx)], False)
    assert o.edit.n_nuclei == n0 - 1
    o.undo()


def test_lock_button_and_keys_that_zoom_and_nudge(win):
    """The lock is a button, first in the row under the image (not in the View menu). Ctrl + Up / Down
    zoom whether or not it is on. Alt + an arrow moves the nucleus the Select tool holds by a pixel
    (with Shift: five); one VRC, or one piece of the marker mask, is moved by dragging it."""
    import numpy as np
    from qtpy.QtCore import Qt

    from iris.gui.window import camera

    w = win
    _open(w, "img1.tif")
    w.show_tab("masks")
    v, cam = w.view, camera(w.viewer)
    assert v.layout().itemAt(0).layout().itemAt(0).widget() is v.lock
    assert not any("ock" in a.text() for a in v.menu.actions())
    v.lock.setChecked(True)
    assert v.locked and "Locked" in v.lock.text() and not cam.mouse_zoom and not cam.mouse_pan
    z, centre = cam.zoom, tuple(cam.center)
    assert w.zoom_by_key(Qt.Key.Key_Up) and cam.zoom > z * 1.2 and tuple(cam.center) == centre
    assert w.zoom_by_key(Qt.Key.Key_Down) and abs(cam.zoom - z) < 1e-6
    assert not w.zoom_by_key(Qt.Key.Key_Left) and not cam.mouse_zoom  # (the mouse stays locked)
    v.lock.setChecked(False)
    assert cam.mouse_zoom and "Locked" not in v.lock.text()
    # Select, then the arrow keys (as eventFilter passes them on with Alt)
    o = w.outlines
    o.set_tool("select")
    lab = int(np.bincount(o.edit.labels.ravel())[1:].argmax()) + 1
    o.select(lab)
    c0 = np.argwhere(o.edit.labels == lab).mean(0)
    o.nudge = 1
    assert o.key(Qt.Key.Key_Right)
    o.nudge = 5
    assert o.key(Qt.Key.Key_Down)
    assert np.allclose(np.argwhere(o.edit.labels == lab).mean(0) - c0, (5, 1), atol=0.6) and o.selected == lab
    o.undo()
    o.undo()
    # one VRC moves inside its nucleus; one piece of the marker mask moves freely
    e = o.edit
    ys, xs = np.nonzero(e.labels == lab)
    cy, cx = int(ys.mean()), int(xs.mean())
    e.vrc[e.vrc == lab] = 0
    e.vrc[cy - 2 : cy + 2, cx - 2 : cx + 2] = lab
    assert e.move_piece("vrc", cy, cx, 2, 1) and e.vrc[cy + 3, cx + 2] == lab and e.vrc[cy - 2, cx - 2] == 0
    assert not e.move_piece("vrc", cy + 2, cx + 1, 500, 0)  # (out of its nucleus: nothing moves)
    assert (e.labels[e.vrc == lab] == lab).all() and e.piece_at("vrc", 0, 0) is None
    e.marker = np.zeros(e.labels.shape, bool)
    e.marker[5:10, 5:10] = True
    assert e.move_piece("marker", 6, 6, 10, 0) and e.marker[15:20, 5:10].all() and not e.marker[5:10, 5:10].any()
    assert "move_vrc" in o.buttons and "move_marker" in o.buttons and o.MOVES["move_vrc"] == "vrc"


def test_the_app_locks_the_image_shows_the_agents_masks_and_carries_the_review(win, monkeypatch):
    """In the image window: while the agent works the image is locked (no edits, no accept, no run)
    and its masks appear as it changes them; a submitted step is the person's to accept (the agent
    goes on) or send back with a note; Stop gives the image back; what it did can be read."""
    from types import SimpleNamespace

    from iris import agentwork
    from iris.ai import tools
    from iris.errors import IrisError
    from iris.gui import common

    def ctx(ws):
        return SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)

    w = win
    ws = common.STATE.workspace
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    w.images.open_image(sha)
    w.show_tab("masks")
    import numpy as np

    c, o, bar = ctx(ws), w.outlines, w.agent
    assert bar.isHidden() and not bar.locked and bar.reviewing is None
    # (every save "within the same second", as on a fast computer: the agent's edits must still show)
    import iris.workspace as workspace_module

    monkeypatch.setattr(workspace_module, "now", lambda: "2026-12-19T09:00:00")
    # what the person had not saved is kept as a draft when the agent takes the image
    o.finish((100, 260), np.array([(90, 250), (90, 270), (110, 270), (110, 250)], float), True)
    assert o.unsaved() and o.edit.n_nuclei == 5
    tools.start_mask_work(c, "img1.tif", "Claude")
    bar.tick()
    assert bar.locked and not bar.isHidden() and "Claude is working on A Nuclei" in bar.text.text()
    assert not o.unsaved() and len(ws.image(sha)["masks"]) == 1 and not w.tabs.widget(2).isEnabled()
    assert not bar.stop_btn.isHidden() and bar.back_btn.isHidden() and bar.stop_btn.text() == "Stop the agent"
    w.masks_step.accept()
    assert "AI agent is working" in w.msg.text() and ws.substeps(sha) == {}
    w.images.run_images("current")
    assert "is with an AI agent or being changed" in w.msg.text() and not w.images.running
    assert list(w._mouse(w.viewer, None) or []) == [] and "Stop the agent" in w.msg.text()
    # the agent's edits appear (the step and the view stay)
    res = tools.edit_masks(c, "img1.tif", [{"op": "delete", "at": [260, 100]}, {"op": "draw", "circle": [30, 150, 10]}])
    assert res["done"] == 2
    bar.tick()
    assert o.edit.n_nuclei == 5 and o.edit.label_at(150, 30) and not o.edit.label_at(100, 260)
    assert w.current_tab() == "masks" and w.masks_step.sub == "nuclei" and bar.locked
    # submitted: unlocked for review, with the agent's note
    tools.submit_step(c, "img1.tif", "Drew one at 30,150.")
    bar.tick()
    assert bar.reviewing == "nuclei" and not bar.locked and w.tabs.widget(2).isEnabled()
    assert (
        "Drew one at 30,150." in bar.text.text() and not bar.back_btn.isHidden() and bar.stop_btn.text() == "Take over"
    )
    bar.send_back("That one is debris.")
    assert bar.locked and tools.wait_for_review(c, "img1.tif", 0)["note"] == "That one is debris."
    tools.edit_masks(c, "img1.tif", [{"op": "delete", "at": [30, 150]}])
    tools.submit_step(c, "img1.tif", "Removed.")
    bar.tick()
    assert o.edit.n_nuclei == 4 and bar.reviewing == "nuclei"
    # the person accepts with the step's own button: the agent has the next step
    w.masks_step.accept()
    assert "nuclei" in ws.substeps(sha) and bar.locked and bar.d["step"] == "icp8"
    assert tools.wait_for_review(c, "img1.tif", 0)["next_step"] == "icp8"
    # stop: the image is the person's again; the log says what happened; the note can be put away
    bar.stop()
    assert not bar.locked and w.tabs.widget(2).isEnabled() and "was stopped" in bar.text.text()
    assert not bar.dismiss_btn.isHidden() and bar.stop_btn.isHidden()
    log = [e["text"] for e in bar.d["log"]]
    assert any("sent A Nuclei back: That one is debris." in t for t in log) and any(
        "accepted A Nuclei" in t for t in log
    )
    with pytest.raises(IrisError, match="stopped"):
        tools.set_icp8_threshold(c, "img1.tif", 0.2)
    bar.dismiss()
    assert bar.isHidden() and agentwork.state(ws, sha) is None


def test_ask_the_assistant_from_an_image(win, monkeypatch):
    """Masks > Ask the assistant: the request for this image is recorded for the agent (it sees it in
    workspace_overview), copied for pasting, and the chosen assistant opens. IRIS does not type into
    another app. Once an agent starts on the image the request is done with."""
    from types import SimpleNamespace

    from qtpy.QtWidgets import QApplication

    from iris import agentwork
    from iris.ai import launch, tools
    from iris.gui import common

    w = win
    ws = common.STATE.workspace
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    w.images.open_image(sha)
    c = SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)
    assert w.masks_step.ask_btn.text() == "Ask AI" and agentwork.request(ws) is None
    assert tools.workspace_overview(c)["request_from_the_person"] is None
    shown = []
    monkeypatch.setattr(
        w, "show_connect", lambda: shown.append(1) or SimpleNamespace(apps=SimpleNamespace(refresh=shown.append))
    )
    w.ask_assistant()  # (IRIS is not added to the assistant yet: AI setup first)
    assert shown[0] == 1 and "Add IRIS to Claude first" in shown[1] and agentwork.request(ws) is None
    launch.mark_added("claude-desktop")
    started = []
    monkeypatch.setattr(launch, "claude_desktop_command", lambda: ["claude-app"])
    # (a computer that does not know the claude:// link, whatever system the test runs on: the app is
    # opened and the person pastes; on a Mac the link is known as soon as Claude is installed)
    monkeypatch.setattr(launch, "claude_chat_command", lambda prompt: None)
    w.ask_assistant(starter=lambda argv, cwd: started.append(argv))
    req = tools.workspace_overview(c)["request_from_the_person"]
    assert req["image"] == "img1.tif" and "start_mask_work" in req["prompt"] and "Nuclei, ICP8+, VRC" in req["prompt"]
    assert QApplication.clipboard().text() == req["prompt"] and started == [["claude-app"]]
    assert "Your request is copied" in w.msg.text() and "go" in w.msg.text() and '"' not in req["prompt"]
    # Claude Code takes the request as it starts (nothing to paste)
    launch.choose("claude-code")
    launch.mark_added("claude-code")
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: f"/usr/bin/{name}")
    monkeypatch.setattr(launch, "terminal_command", lambda program, folder: ["term", program])
    started.clear()
    w.ask_assistant(starter=lambda argv, cwd: started.append(argv))
    assert started[0][1].startswith('claude "Use IRIS to make the masks of the image img1.tif')
    # the other requests, ready worded: one menu (Masks, Results, the main menu), each a sentence for the assistant
    from qtpy.QtWidgets import QInputDialog

    from iris.ai import prompts

    assert w.masks_step.ask_btn.menu() is w.ask_menu and w.results.ask_btn.menu() is w.ask_menu
    assert w.ask_menu in [a.menu() for a in w.tools_menu.actions()]
    w.fill_ask_menu(w.ask_menu)
    entries = {a.data(): a for a in w.ask_menu.actions() if a.data()}
    assert list(entries) == [p.key for p in prompts.PROMPTS] and entries["analysis"].text() == "An analysis that..."
    assert "You type the rest of the sentence" in entries["module"].toolTip() and entries["explain"].isEnabled()
    asked = []
    monkeypatch.setattr(launch.subprocess, "Popen", lambda argv, cwd=None, **k: started.append(argv))
    typed = 'counts "bright" ICP8 spots per nucleus.'
    monkeypatch.setattr(
        QInputDialog, "getMultiLineText", lambda parent, title, label, *a: asked.append((title, label)) or (typed, True)
    )
    started.clear()
    entries["analysis"].trigger()
    assert asked == [("IRIS: An analysis that...", asked[0][1])] and "What should the analysis measure?" in asked[0][1]
    said = started[0][1]
    assert said.startswith("claude \"Use IRIS to give me an analysis that counts 'bright' ICP8 spots per nucleus,")
    assert "on the image img1.tif" in said and "write-a-module" in said and said.count('"') == 2
    assert agentwork.request(ws)["prompt"] in said  # (recorded: the assistant finds it with workspace_overview)
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a: ("", False))  # (cancelled: nothing is asked)
    started.clear()
    entries["step"].trigger()
    assert started == []
    entries["check"].trigger()  # (nothing to type)
    assert "check the masks of the image img1.tif" in started[0][1] and "changing nothing" in started[0][1]
    agentwork.ask(ws, sha, "ana")  # (back to the request of the first button, for what follows)
    # taken up: forgotten; and no second request while an agent is on the image
    tools.start_mask_work(c, "img1.tif", "Claude")
    assert agentwork.request(ws) is None
    w.agent.tick()
    w.ask_assistant()
    assert "already" in w.msg.text() and agentwork.request(ws) is None


def test_a_step_a_module_adds_is_one_of_the_masks_steps_in_the_app(win):
    """A module's step (iris.steps) has its button among the Masks steps, at its place, with the
    letters following the order. Its page makes the mask with the module's function, shows it, and
    Accept takes it; the image's masks are approved only when it is accepted too."""
    from types import SimpleNamespace

    from iris import steps
    from iris.ai import tools
    from iris.gui import common
    from test_agent import STEP_MODULE, STEP_TEST

    w = win
    ws = common.STATE.workspace
    c = SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)
    tools.create_module_draft(c, "bright-cores", "Bright cores", "A mask of the bright DAPI cores")
    tools.write_draft_file(c, "bright-cores", "module.py", STEP_MODULE)
    tools.write_draft_file(c, "bright-cores", "tests/test_module.py", STEP_TEST)
    assert "enabled" in tools.test_draft(c, "bright-cores")
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    w.images.open_image(sha)
    w.show_tab("masks")
    m, name = w.masks_step, "bright-cores-cores"
    order = [n for n in m.state]
    assert order == ["nuclei", "icp8", name, "vrc"] and m.state[name] == "locked"
    shown = [m.bar.itemAt(k).widget().text() for k in range(4)]
    assert shown == ["A Nuclei", "B ICP8+", "C Bright cores", "D VRC"] and not m.buttons[name].isEnabled()
    m.accept()  # the nuclei
    assert m.state[name] == "todo" and m.buttons[name].isEnabled() and "bright-cores" in m.buttons[name].toolTip()
    m.show_sub(name)
    assert m.sub == name and m.find_btn.text() == "Make Bright cores (module bright-cores)"
    assert w.outlines.approve_btn.text() == "Accept Bright cores" and "module bright-cores adds" in m.hint.text()
    rows = w.outlines.rows
    assert [k for k, holder in rows.items() if not holder.isHidden()] == ["Marker"] and m.settings_step.isHidden()
    m.accept()
    assert "Make the Bright cores mask first" in w.msg.text() and name not in ws.substeps(sha)
    m.find()
    layer = w.viewer.layers["step: Bright cores"]
    assert np.asarray(layer.data).any() and "made" in w.msg.text() and steps.load_mask(ws, sha, name) is not None
    # its module's settings as a form, with this image's values; Make uses what the form says
    (field,) = m.step_fields
    box = m.step_fields["percentile"][0]
    assert field == "percentile" and not m.step_form.isHidden() and box.value() == 60.0
    n60 = int((steps.load_mask(ws, sha, name) > 0).sum())
    box.setValue(95.0)
    m.find()
    n95 = int((steps.load_mask(ws, sha, name) > 0).sum())
    assert 0 < n95 < n60 / 4 and m.step_fields["percentile"][0].value() == 95.0
    assert ws.resolve(sha).cfg.modules["bright-cores"]["percentile"] == 95.0
    # by hand, with Add, Erase and Delete (the marker row's tools work on this mask), and Undo
    o = w.outlines
    assert not o.rows["Marker"].isHidden() and o.heads["Marker"].text() == "Bright cores" and o.tool == "draw_marker"
    assert o.buttons["wand_marker"].isHidden() and o.buttons["move_marker"].isHidden()  # (Add, Erase, Delete only)
    assert "added to the Bright cores mask" in o.how.text() and ".." not in m.hint.text()
    box_path = np.array([(5, 5), (5, 15), (15, 15), (15, 5)], float)
    o.finish((10, 10), box_path, True)
    assert steps.load_mask(ws, sha, name)[10, 10] > 0 and np.asarray(layer.data)[10, 10] > 0
    o.set_tool("erase_marker")
    o.finish((10, 10), np.array([(5, 5), (5, 10), (15, 10), (15, 5)], float), True)
    mask = steps.load_mask(ws, sha, name)
    assert mask[10, 7] == 0 and mask[10, 13] > 0
    o.set_tool("delete_marker")
    o.finish((10, 13), [(10, 13)], False)
    assert steps.load_mask(ws, sha, name)[10, 13] == 0
    o.undo()
    assert steps.load_mask(ws, sha, name)[10, 13] > 0
    o.undo()
    o.undo()
    assert steps.load_mask(ws, sha, name)[10, 10] == 0 and int((steps.load_mask(ws, sha, name) > 0).sum()) == n95
    m.accept()
    assert name in ws.substeps(sha) and m.buttons[name].text() == "C Bright cores ✓"
    # changed after it was accepted: to accept again
    m.show_sub(name)
    o.set_tool("draw_marker")
    o.finish((10, 10), box_path, True)
    assert name not in ws.substeps(sha) and m.state[name] == "todo"
    m.accept()
    assert name in ws.substeps(sha)
    # the image keeps the module's version its work started with; when the workspace's moves on, the
    # step's page says so and offers it for this image only
    same = {"first": "0.1.0", "now": "0.1.0", "default": "0.1.0", "newest": "0.1.0"}
    assert steps.versions(ws, sha)["bright-cores"] == same and m.promote_btn.isHidden()
    m.show_sub(name)
    assert m.version_btn.isHidden() and "module bright-cores 0.1.0 adds" in m.hint.text()
    real = steps.current
    steps.current = lambda w, module: {**real(w, module), "version": "0.2.0"}
    try:
        m.show_sub(name)
        assert not m.version_btn.isHidden() and m.version_btn.text() == "Use bright-cores 0.2.0 for this image"
        m.version_btn.click()
        assert steps.pins(ws, sha)["bright-cores"]["now"]["version"] == "0.2.0" and "now uses" in w.msg.text()
        assert steps.pins(ws, sha)["bright-cores"]["first"]["version"] == "0.1.0"
    finally:
        steps.current = real
    m.show_sub("vrc")  # (back on IRIS's own masks: the tools are theirs again)
    assert o.step_mask is None and m.step_form.isHidden()
    assert o.step_title == "" and not o.buttons["wand_marker"].isHidden()
    # the others accepted: only then are the image's masks approved
    for sub in ("icp8", "vrc"):
        assert ws.review(sha)["state"] != "approved"
        m.show_sub(sub)
        m.accept()
    assert ws.review(sha)["state"] == "approved" and w.current_tab() == "results"


def test_home_groups_images_by_their_stains_in_two_halves(win, synth_dir, real_channels):
    """The image list's stain box holds the stain combinations of the loaded images: known when a
    person chose the channels (or the image was counted before IRIS 7); else Unknown, whatever the
    file calls its channels. With a combination chosen the list is in two halves, To do and Analyzed, newest first,
    and the methods and analyses that fit those stains are named."""
    import os

    import tifffile

    from conftest import make_synthetic
    from iris import stains
    from iris.errors import IrisError
    from iris.gui import common

    w = win
    ws = common.STATE.workspace
    assert not hasattr(stains, "stain_of")  # (no stain is made of a channel's name any more)
    # a file that names its channels (ImageJ TIFF), taken long ago
    named = synth_dir / "named.tif"
    tifffile.imwrite(named, make_synthetic(seed=9), imagej=True, metadata={"axes": "CYX", "Labels": ["ICP8", "DAPI"]})
    os.utime(named, (1_000_000_000, 1_000_000_000))
    assert stains.file_info(named)["channels"] == ["ICP8", "DAPI"] and stains.file_info(named)["date"] is None
    ws.scan()
    p = w.images
    p.refresh()
    rows = {r["name"]: r for r in ws.status()}
    found = {name: stains.of_image(ws, r) for name, r in rows.items()}
    assert found["img1.tif"]["key"] == "dapi, icp8" and found["img1.tif"]["from"] == "confirmed"  # (it was run)
    assert found["img2.tif"] == {"key": "Unknown", "from": "", "date": found["img2.tif"]["date"]}
    assert found["named.tif"]["key"] == "Unknown" and found["named.tif"]["from"] == ""  # (its names: a hint only)
    assert rows["named.tif"]["stains"] is None and rows["img2.tif"]["stains"] is None
    assert (
        found["named.tif"]["date"].startswith("2001-09-0")
        and list(stains.groups(ws, list(rows.values())))[-1] == "Unknown"
    )
    box = p.stain_filter
    items = [box.itemText(i) for i in range(box.count())]
    assert items == ["all stains", "dapi, icp8 (1)", "Unknown (6)"] and p.applies.isHidden()
    names = lambda: [p.table.item(i, 0).text() for i in range(p.table.rowCount())]  # noqa: E731
    assert names()[-1] == "named.tif" and len(names()) == 7  # (all stains: one list, newest first)
    # a combination chosen: two halves, and what fits those stains
    box.setCurrentIndex(box.findData("dapi, icp8"))
    p.refresh()
    shown = names()
    assert shown[0].startswith("▾ To do  ·  1 image(s)") and shown[1] == "img1.tif" and len(shown) == 3
    assert shown[2].startswith("▾ Analyzed  ·  0 image(s)")
    assert "<b>dapi, icp8</b>" in p.applies.text() and "methods: hsv1-nuclei" in p.applies.text()
    assert "quantify / spots" in p.applies.text() and not p.applies.isHidden()
    sha = rows["img1.tif"]["sha256"]
    ws.approve(sha, by="ana")
    common.STATE.changed()
    shown = names()
    assert shown[0].startswith("▾ To do  ·  0 image(s)") and shown[1].startswith("▾ Analyzed  ·  1 image(s)")
    assert shown[2] == "img1.tif"
    box.setCurrentIndex(box.findData("Unknown"))
    p.refresh()
    assert names()[0].startswith("▾ To do  ·  6 image(s)") and "choose its stains" in p.applies.text()
    # stains chosen by a person: the image joins its stains' group, and a new name joins the workspace's list
    assert ws.markers() == ["dapi", "icp8"]
    ws.set_stains([rows["img2.tif"]["sha256"]], {"dapi": 0, "icp8": 1}, by="ana")
    ws.set_stains([rows["named.tif"]["sha256"]], {"icp8": 0, "DAPI": 1}, by="ana")
    p.refresh()
    assert [box.itemText(i) for i in range(box.count())][1] == "dapi, icp8 (3)"
    with pytest.raises(IrisError, match="needs both"):
        ws.set_stains([rows["img3.tif"]["sha256"]], {"dapi": 0, "vimentin": 1})
    with pytest.raises(IrisError, match="own channel"):
        ws.set_stains([rows["img3.tif"]["sha256"]], {"dapi": 0, "icp8": 0})
    with pytest.raises(IrisError, match="has 2 channel"):
        ws.set_stains([rows["img3.tif"]["sha256"]], {"dapi": 0, "icp8": 1, "map2": 2})
    three = rows["img3.tif"]["sha256"]
    assert ws.markers() == ["dapi", "icp8"] and ws.channels_chosen([three]) == {three: False}
    box.setCurrentIndex(0)
    p.refresh()
    assert len(names()) == 7 and p.applies.isHidden()


def test_the_app_shows_the_regions_as_a_carousel_and_each_in_a_window_with_three_answers(win, monkeypatch):
    from types import SimpleNamespace

    from iris import agentwork, regions
    from iris.ai import tools
    from iris.gui import common

    def ctx(ws):
        return SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)

    w = win
    ws = common.STATE.workspace
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    w.images.open_image(sha)
    w.show_tab("masks")
    c, strip = ctx(ws), w.regions
    assert strip.isHidden() and strip.list.count() == 0
    tools.start_mask_work(c, "img1.tif", "Claude")
    ids = [r["id"] for r in tools.list_nuclei(c, "img1.tif", "all")["nuclei"]]
    tools.submit_step(c, "img1.tif", "done", unsure=[
        {"nuclei": [ids[0]], "reason": "may be two nuclei", "question": "How many nuclei are here?"},
        {"nuclei": [ids[1]], "reason": "border unclear"},
        {"nuclei": [ids[2]], "reason": "debris?"},
    ])  # fmt: skip
    w.agent.tick()
    listed = regions.listing(ws, sha)
    assert not strip.isHidden() and strip.list.count() == len(listed) >= 3
    assert f"{len(listed)} regions to check" in strip.head.text() and not strip.list.item(0).icon().isNull()
    strip.list.setCurrentRow(0)
    strip.move(1)
    assert strip.list.currentRow() == 1
    strip.move(-2)
    assert strip.list.currentRow() == len(listed) - 1  # (a carousel: it goes round)
    first, second, third = (r for r in listed if r["source"] == "assistant")
    # a click opens the region in a window of its own (one per region), with its three buttons
    d = strip.open(first["id"])
    assert strip.open(first["id"]) is d and "May be two nuclei." in d.text.text() and not d.picture.pixmap().isNull()
    assert [b.text() for b in (d.ai_btn, d.goto_btn, d.accept_btn)] == ["Correct with AI", "Go to Section", "Accept"]
    assert "How many nuclei are here?" in d.note.toolTip()
    # Go to Section: the main view shows it
    d.goto_btn.click()
    from iris.gui.window import camera

    cam = camera(w.viewer)
    x0, y0, x1, y1 = first["box"]
    assert abs(cam.center[-1] - (x0 + x1) / 2) < 1 and abs(cam.center[-2] - (y0 + y1) / 2) < 1 and not d.isVisible()
    assert w.current_tab() == "masks" and f"Region {first['id']}" in w.msg.text()
    # a window that is a moment older than the list (the region was cleared elsewhere) does nothing wrong
    stale = strip.open(third["id"])
    regions.resolve(ws, sha, third["id"], regions.ACCEPTED, "ana")
    for press in (stale.accept_btn, stale.goto_btn, stale.ai_btn):
        stale = strip.windows.get((sha, third["id"])) or stale
        press.click()
        assert f"Region {third['id']} is no longer listed" in w.msg.text()
    assert regions.get(ws, sha, third["id"])["status"] == "accepted" and not w.agent.locked
    listed = [r for r in listed if r["id"] != third["id"]]
    # Accept: the region leaves the list; the step is not accepted
    strip.open(second["id"]).accept_btn.click()
    assert second["id"] not in [r["id"] for r in regions.listing(ws, sha)] and ws.substeps(sha) == {}
    assert strip.list.count() == len(listed) - 1
    # Correct with AI: the waiting assistant gets it at once, with what the person typed
    d = strip.open(first["id"])
    d.note.setText("two nuclei")
    agentwork._hears(ws, sha)  # (the assistant is waiting, in wait_for_review: it hears)
    d.ai_btn.click()
    got = tools.wait_for_review(c, "img1.tif", 0)
    assert got["note"].startswith(f"Correct region {first['id']}")
    # ... with a picture of that region only (not the whole image, not the other regions)
    assert isinstance(got, tools.WithPicture) and len(got.images) == 1 and "the region sent to you" in got["picture"]
    assert str([int(v) for v in first["box"]]) in got["picture"]
    assert w.agent.locked and "with the assistant" in w.msg.text() and not d.isVisible()
    assert f"is correcting region {first['id']}" in w.agent.text.text() and not w.tabs.widget(2).isEnabled()
    assert first["id"] not in [r["id"] for r in regions.listing(ws, sha)]
    tools.submit_step(c, "img1.tif", "split")
    w.agent.tick()
    assert regions.get(ws, sha, first["id"])["corrected"] and "corrected by the assistant" in strip.head.text()
    # the person flags a place themselves (the selected nucleus), from the Ask the assistant menu
    w.fill_ask_menu(w.ask_menu)
    assert "Flag a region to correct..." in [a.text() for a in w.ask_menu.actions()]
    w.outlines.select(ids[3])
    mine = strip.flag("its border is wrong")
    assert mine["nuclei"] == [ids[3]] and mine["source"] == "person" and mine["step"] == "nuclei"
    w.outlines.select(None)
    box = [round(v) for v in w.view_box()]
    assert box[2] > box[0] and box[3] > box[1]
    # accepting the step with regions still listed asks first; yes clears them
    left = len(regions.listing(ws, sha, "nuclei"))
    asked = []
    monkeypatch.setattr(messages, "ask", lambda parent, text, title="iris": asked.append(text) or False)
    w.masks_step.accept()
    assert f"{left} regions to check are still listed" in asked[0] and ws.substeps(sha) == {}
    monkeypatch.setattr(messages, "ask", lambda parent, text, title="iris": True)
    w.masks_step.accept()
    assert "nuclei" in ws.substeps(sha) and regions.listing(ws, sha, "nuclei") == []
    # Correct with AI when no assistant is waiting (the step is accepted, its work is over): the image
    # locks at once, the request is copied and the assistant opens; Stop gives the image back
    from iris.ai import launch

    w.agent.tick()
    w.agent.stop()  # (it had gone on with the next step: the person takes the image)
    assert not w.agent.locked
    w.outlines.select(None)
    late = strip.flag("one more look")
    monkeypatch.setattr(launch, "is_added", lambda name: False)
    shown = []
    monkeypatch.setattr(
        w, "show_connect", lambda: shown.append(1) or SimpleNamespace(apps=SimpleNamespace(refresh=lambda t: None))
    )
    assert strip.correct(late) is False and shown and not w.agent.locked  # (nobody to send it to: nothing locks)
    monkeypatch.setattr(launch, "is_added", lambda name: True)
    handed = []
    monkeypatch.setattr(launch, "ask", lambda name, prompt, folder, starter, copy: handed.append(prompt) or "opened")
    assert strip.correct(late) is True and f"Correct region {late['id']}" in handed[0]
    assert w.agent.locked and not w.tabs.widget(2).isEnabled() and not w.agent.stop_btn.isHidden()
    assert f"Waiting for Claude to start on region {late['id']}" in w.agent.text.text()
    assert "press Enter in the chat" in w.agent.text.text()
    w.masks_step.accept()
    assert "AI agent is working" in w.msg.text()
    # The assistant answers only while its turn runs. The image is locked for it and nothing happens
    # in its chat: the bar's button opens the assistant with what to go on with written in its box
    assert not w.agent.wake_btn.isHidden() and not agentwork.listening(ws, sha, within=0.0)
    w.agent.wake_btn.click()
    assert len(handed) == 2 and handed[1].startswith("Go on with the image img1.tif in IRIS: I sent you region")
    assert "wait_for_review" in handed[1]
    w.agent.stop()
    assert not w.agent.locked and w.tabs.widget(2).isEnabled() and w.agent.wake_btn.isHidden()
    # ... and it is opened by itself when the person answers an assistant that stopped waiting: a step
    # sent back (or accepted, or a region sent) used to lock the image with nobody working
    tools.start_mask_work(c, "img1.tif", "Claude", resume_after_stop=True)
    tools.submit_step(c, "img1.tif", "again")
    w.agent.tick()
    import os

    old = agentwork._ear(ws, sha)
    if old.exists():
        os.utime(old, (1, 1))  # (it waited long ago)
    nudged = []
    monkeypatch.setattr(launch, "nudge", lambda name, text, folder, starter, copy: nudged.append(text) or "go")
    w.agent.send_back("the border of nucleus 2")  # (its own chat comes to the front: no new chat)
    assert len(handed) == 2 and len(nudged) == 1 and "back to you: the border of nucleus 2" in nudged[0]
    w.agent.wake_btn.click()  # (the button, for a chat that stays silent: a new chat, as before)
    assert len(handed) == 3 and "I sent" in handed[2]
    nudged[:] = ["the border of nucleus 2"]
    tools.submit_step(c, "img1.tif", "fixed")
    w.agent.tick()
    agentwork._hears(ws, sha)  # (in wait_for_review now: it hears, nothing is opened)
    assert agentwork.listening(ws, sha)
    w.agent.send_back("once more")
    assert len(handed) == 3 and nudged == ["the border of nucleus 2"]
    # once its wait ended without an answer it has ended its turn, as it is told to: the next answer
    # brings its own chat to the front for the person to write "go" (no new chat)
    tools.submit_step(c, "img1.tif", "fixed again")
    w.agent.tick()
    assert tools.wait_for_review(c, "img1.tif", 0)["status"] == "waiting" and not agentwork.listening(ws, sha)
    w.agent.send_back("and the other one")
    assert len(handed) == 3 and len(nudged) == 2 and "back to you: and the other one" in nudged[1]
    w.agent.stop()


def test_a_mask_and_a_picture_of_the_view_are_saved_from_the_menu(win, tmp_path, monkeypatch):
    from pathlib import Path

    import tifffile

    from iris.gui import common

    w = win
    ws = common.STATE.workspace
    labels = [a.text() for a in w.tools_menu.actions()]
    assert "Save a picture of this view..." in labels and w.save_mask_menu.title() == "Save a mask as..."
    w.save_mask_menu.aboutToShow.emit()
    assert [a.text() for a in w.save_mask_menu.actions()] == ["No masks yet"]  # (no image open)
    _open(w, "img1.tif")
    w.show_tab("masks")
    w.save_mask_menu.aboutToShow.emit()
    offered = [a.text() for a in w.save_mask_menu.actions()]
    assert offered[:2] == ["Nuclei...", "ICP8+ nuclei..."]
    chosen = []
    monkeypatch.setattr(
        messages, "save_file", lambda parent, caption, start="", filter="": chosen.append(Path(start)) or tmp_path / "n"
    )
    # as the masks are now, corrections not yet saved included
    o = w.outlines
    lab = int(o.edit.labels.max())
    ys, xs = np.nonzero(o.edit.labels == lab)
    o.set_tool("delete")
    o.finish((float(ys[0]), float(xs[0])), [], moved=False)
    f = w.save_mask("nuclei")
    assert f == tmp_path / "n.tif" and chosen[0].name == "img1_nuclei_mask.tif" and chosen[0].parent == ws.root
    saved = tifffile.imread(f)
    assert np.array_equal(saved, o.edit.labels) and lab not in saved and "Saved the nuclei mask" in w.msg.text()
    assert w.save_mask("icp8", tmp_path / "pos.tif") == tmp_path / "pos.tif"
    assert set(np.unique(tifffile.imread(tmp_path / "pos.tif"))) <= set(np.unique(saved))
    monkeypatch.setattr(messages, "save_file", lambda *a, **k: None)  # (cancelled)
    assert w.save_mask("nuclei") is None
    # a picture of the view as it is shown
    from qtpy.QtGui import QImage

    shot = QImage(40, 30, QImage.Format.Format_RGB32)
    shot.fill(0x224466)
    monkeypatch.setattr(w, "view_picture", lambda: shot)
    monkeypatch.setattr(
        messages, "save_file", lambda parent, caption, start="", filter="": chosen.append(Path(start)) or tmp_path / "v"
    )
    f = w.save_view()
    assert f == tmp_path / "v.png" and f.is_file() and QImage(str(f)).size() == shot.size()
    assert chosen[-1].parent == ws.root / "snapshots" and chosen[-1].name.startswith("img1_view_")
    assert "Saved a picture of this view" in w.msg.text()
    monkeypatch.setattr(w, "view_picture", lambda: None)
    assert w.save_view() is None and "could not be pictured" in w.msg.text()


def test_the_recovered_image_is_made_when_ticked_and_excluded_is_greyed_out_when_there_is_none(win):
    """On the Masks page, the tick boxes `recovered` and `excluded` switched on nothing for an image
    shown as run: the recovered image was made only while a changed setting was previewed, and no
    nucleus had been excluded. Now the recovered image is made when it is ticked, and a box with
    nothing behind it is greyed out, its tooltip saying so."""
    w = win
    _open(w, "img1.tif")
    w.show_tab("masks")
    name, boxes = "recovered (DAPI + ICP8)", w.view.extra_boxes
    assert name not in w.viewer.layers and boxes[name].isEnabled() and not boxes[name].isChecked()
    boxes[name].setChecked(True)
    layer = w.viewer.layers[name]
    assert layer.visible and layer.data.shape == w.outlines.edit.labels.shape and float(layer.data.max()) > 0
    boxes[name].setChecked(False)
    assert not w.viewer.layers[name].visible
    # img1's run excluded no nucleus: nothing to show
    for key in ("excluded nuclei", "preview: excluded"):
        assert not boxes[key].isEnabled() and "o nucle" in boxes[key].toolTip(), key
    assert "No nuclei were excluded" in boxes["excluded nuclei"].toolTip()
    # with excluded nuclei there, the box works again and says what it shows
    lab = np.zeros(w.outlines.edit.labels.shape, np.int32)
    lab[5:20, 5:20] = 1
    if "excluded nuclei" in w.viewer.layers:
        w.viewer.layers["excluded nuclei"].data = lab
    else:
        w.viewer.add_labels(lab, name="excluded nuclei", visible=False)
    w._apply_tab()
    assert boxes["excluded nuclei"].isEnabled() and boxes["excluded nuclei"].toolTip().startswith(
        "The nuclei the filters"
    )
    boxes["excluded nuclei"].setChecked(True)
    assert w.viewer.layers["excluded nuclei"].visible


def test_the_app_locks_an_image_another_iris_is_changing_and_shows_it_again_afterwards(win, monkeypatch):
    """A run or a settings change started outside the window (the assistant's run_images, a command,
    a terminal) used to change the open image without a word. iris.busy: the app sees who is at
    it, locks the image for that long, and shows it as it is when that is over."""
    import json
    import os

    from iris import busy
    from iris.gui import common

    w = win
    ws = common.STATE.workspace
    sha = _open(w, "img1.tif")
    w.show_tab("masks")
    bar = w.agent
    bar.tick()
    f = busy._file(ws, sha, "open")
    mine = json.loads(f.read_text())
    assert mine["pid"] == os.getpid() and mine["unsaved"] is False and busy.open_by(ws, sha)["who"]
    assert bar.isHidden() and not bar.locked and w.tabs.widget(2).isEnabled()
    # another process starts counting it
    hold = busy._file(ws, sha, "busy")
    hold.parent.mkdir(parents=True, exist_ok=True)
    hold.write_text(json.dumps(busy._me({"what": "counting it again"}) | {"pid": os.getppid(), "who": "The assistant"}))
    bar.tick()
    assert bar.locked and not bar.isHidden() and not w.tabs.widget(2).isEnabled()
    assert "The assistant is counting it again" in bar.text.text() and "locked until that is done" in bar.text.text()
    assert bar.stop_btn.isHidden() and bar.wake_btn.isHidden()
    w.masks_step.accept()
    assert ws.substeps(sha) == {}  # (nothing is accepted meanwhile)
    w.images.table.selectRow(next(i for i in range(w.images.table.rowCount())
                                  if w.images.table.item(i, 0).text() == "img1.tif"))  # fmt: skip
    asked = []
    monkeypatch.setattr(messages, "run", lambda d: asked.append(d) or False)
    assert w.images.set_channels() is False and asked == [] and "Not now: img1.tif" in w.msg.text()
    w.images.delete_selected()
    assert asked == []  # (Home: neither its stains nor the image itself are touched meanwhile)
    # it ends: the image is free and shown as it is now
    reloaded = []
    monkeypatch.setattr(bar, "reload", lambda: reloaded.append(1))
    hold.unlink()
    changed = busy._file(ws, sha, "changed")
    changed.write_text(
        json.dumps(busy._me({"what": "counting it again"}) | {"pid": os.getppid(), "who": "The assistant"})
    )
    bar.tick()
    assert not bar.locked and bar.isHidden() and w.tabs.widget(2).isEnabled() and reloaded == [1]
    assert w.msg.text() == "The assistant finished counting it again: the image is shown as it is now."
    bar.tick()
    assert reloaded == [1]  # (once)
    # the app's own run or settings change does not make it show the image again
    with busy.hold(ws, [sha], "counting it again"):
        bar.tick()
        assert not bar.locked
    bar.tick()
    assert reloaded == [1]
    # with corrections that are not saved the image is not replaced under the person: they are told
    o = w.outlines
    ys, xs = np.nonzero(o.edit.labels == int(o.edit.labels.max()))
    o.set_tool("delete")
    o.finish((float(ys[0]), float(xs[0])), [], moved=False)
    bar.tick()
    assert json.loads(f.read_text())["unsaved"] is True
    changed.write_text(
        json.dumps(busy._me({"what": "changing its settings"}) | {"pid": os.getppid(), "who": "A terminal"})
    )
    os.utime(changed, (1e9, 2e9))
    bar.tick()
    assert reloaded == [1] and "while you have corrections that are not saved" in w.msg.text() and o.unsaved()
    # another image opened: this one is no longer open here
    _open(w, "img2.tif")
    assert busy.open_by(ws, sha) is None and busy.open_by(ws, common.STATE.sha) is not None


def test_an_error_in_the_app_is_shown_and_the_app_goes_on_and_a_restart_after_a_crash_says_so(win, monkeypatch):
    import sys
    import threading

    from iris import logs, supervise
    from iris.gui import app as gui_app

    w = win
    before, before_t = sys.excepthook, threading.excepthook
    shown = []
    monkeypatch.setattr(messages, "warning", lambda parent, title, text, *a, **k: shown.append((title, text)))
    try:
        logs.catch_crashes(Path(os.environ["IRIS_CONFIG_DIR"]) / "start.log")
        gui_app._told.clear()
        gui_app.report_errors()
        # a button whose handler fails: Qt would have ended the program
        b = QtWidgets.QPushButton("x", w)
        b.clicked.connect(lambda: {}["missing"])
        b.click()
        assert len(shown) == 1 and shown[0][0] == "IRIS: something went wrong"
        assert (
            "KeyError: 'missing'" in shown[0][1] and "IRIS goes on" in shown[0][1] and "test_window.py" in shown[0][1]
        )
        b.click()
        assert len(shown) == 1  # (the same error again at once: said once)
    finally:
        sys.excepthook, threading.excepthook = before, before_t
        logs.on_error(None)
        from qtpy.QtCore import qInstallMessageHandler

        qInstallMessageHandler(None)
        if logs._state["fault"] is not None:
            import faulthandler

            faulthandler.disable()
            logs._state["fault"].close()
            logs._state["fault"] = None
    # started again by the watcher after a crash: said once, with the log
    record = Path(os.environ["IRIS_CONFIG_DIR"]) / "last_crash.json"
    record.write_text('{"at": "2026-12-23T15:04:05", "how": "ended by SIGSEGV", "log": "/logs/iris-gui-1.log"}')
    monkeypatch.setenv(supervise.CRASH_ENV, str(record))
    gui_app.after_crash(w)
    assert shown[-1][0] == "IRIS: started again" and "closed unexpectedly at 15:04 (ended by SIGSEGV)" in shown[-1][1]
    assert "/logs/iris-gui-1.log" in shown[-1][1] and "What was saved is intact" in shown[-1][1]
    n = len(shown)
    gui_app.after_crash(w)
    assert len(shown) == n
    # Menu > Health check...: the report as a window
    from iris.gui import dialogs

    texts = []
    monkeypatch.setattr(dialogs, "text_dialog", lambda parent, title, text: texts.append((title, text)))
    assert "Health check..." in [a.text() for a in w.tools_menu.actions()]
    w.show_health()
    assert texts[0][0] == "IRIS: health check" and "IRIS's app:" in texts[0][1] and "logs:" in texts[0][1]
