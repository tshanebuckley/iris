"""The app as a person meets it: Home lists the images; one image goes through five steps in order
(Image, Channels, Settings, Masks, Results), each locked until the one before it is submitted."""

import numpy as np
import pytest

pytest.importorskip("qtpy")
from qtpy import QtWidgets  # noqa: E402

from recap import workflow  # noqa: E402
from test_window import _open, win  # noqa: E402, F401  (the window on a synthetic workspace; img1 has been run)


def _tabs(w):
    return [(w.tabs.tabText(i), w.tabs.isTabEnabled(i)) for i in range(w.tabs.count())]


def _row(w, name):
    from recap.gui import common

    return next(r for r in common.STATE.workspace.status() if r["name"] == name)


def test_the_steps_of_an_image_and_what_locks_them():
    steps = workflow.steps(None)
    assert [s.key for s in steps] == ["image", "channels", "settings", "masks", "results"]
    assert [s.state for s in steps] == ["todo", "locked", "locked", "locked", "locked"]
    new = {"state": "not run", "stains": "dapi, icp8"}
    assert [s.state for s in workflow.steps(new)] == ["done", "todo", "locked", "locked", "locked"]
    assert workflow.next_step(workflow.steps(new)).key == "channels" and workflow.progress(new) == "channels"
    confirmed = new | {"channels_ok": True}
    assert [s.state for s in workflow.steps(confirmed)] == ["done", "done", "todo", "locked", "locked"]
    ran = confirmed | {"state": "up to date", "n_nuclei": 4, "n_icp8_pos": 1, "review": "not reviewed"}
    assert [s.state for s in workflow.steps(ran)] == ["done", "done", "done", "todo", "locked"]
    stale = ran | {"state": "out of date"}  # (settings changed since, for the next image: this one stays run)
    assert [s.state for s in workflow.steps(stale)] == ["done", "done", "done", "todo", "locked"]
    draft = ran | {"review": "approved (corrected)", "review_draft": True}
    assert workflow.steps(draft)[3].state == "todo" and workflow.steps(draft)[4].state == "locked"
    done = ran | {"review": "approved (automatic)"}
    assert [s.state for s in workflow.steps(done)] == ["done"] * 5 and workflow.next_step(workflow.steps(done)) is None
    assert workflow.progress(done) == "approved" and workflow.progress({"state": "ignored"}) == "ignored"
    assert [s.label for s in workflow.steps(done)] == [
        "1 Image ✓",
        "2 Channels ✓",
        "3 Settings ✓",
        "4 Masks ✓",
        "5 Results",
    ]


def test_a_new_image_goes_through_the_steps_in_order(win):  # noqa: F811
    from recap.gui import common
    from recap.gui.window import TABS

    w = win
    ws = common.STATE.workspace
    assert TABS == ("image", "channels", "settings", "masks", "results") and w.tabs.count() == 5
    assert not hasattr(w, "count") and _tabs(w)[1:] == [
        (f"{i} {n}", False) for i, n in ((2, "Channels"), (3, "Settings"), (4, "Masks"), (5, "Results"))
    ]
    sha = _open(w, "img2.tif")  # never run: it starts at the first step, and only the next one is open
    assert w.current_tab() == "image"
    assert _tabs(w) == [
        ("1 Image ✓", True),
        ("2 Channels", True),
        ("3 Settings", False),
        ("4 Masks", False),
        ("5 Results", False),
    ]
    assert w.tabs.tabToolTip(2) == "Locked: Confirm the channels first."
    for locked in ("settings", "masks", "results"):
        w.show_tab(locked)
        assert w.current_tab() == "image" and w.msg.text().startswith("Locked:")
    w.tabs.setCurrentIndex(3)  # (some other way than a click: back at once)
    assert w.current_tab() == "image"
    w.image_page.next_btn.click()
    assert w.current_tab() == "channels" and w.channels_ok_btn.text() == "Confirm channels"
    # step 2 is submitted with its button: the settings open, the masks stay locked
    w.channels_ok_btn.click()
    assert w.current_tab() == "settings" and _row(w, "img2.tif")["channels_ok"]
    assert [e for _, e in _tabs(w)] == [True, True, True, False, False] and w.channels_ok_btn.text() == "Next"
    assert w.settings_step.run_btn.text() == "Run" and w.settings_step.run_btn.isEnabled()
    w.guided.refresh()  # (the preview's timer, at once)
    assert w.guided.previewing and "preview: VRC" in w.viewer.layers  # (not run yet: the preview is the image's masks)
    # step 3 is submitted with Run: it saves nothing unchanged, runs this image, and goes on to its masks
    w.settings_step.run_btn.click()
    row = _row(w, "img2.tif")
    assert row["n_nuclei"] == 4 and row["review"] == "not reviewed" and w.current_tab() == "masks"
    assert [e for _, e in _tabs(w)] == [True, True, True, True, False] and w.settings_step.run_btn.text() == "Run again"
    assert w.outlines.approve_btn.text() == "Approve" and not w.outlines.draft_btn.isEnabled()
    assert not w.outlines.withdraw_btn.isVisibleTo(w.outlines)
    # step 4: a correction, then Approve saves and approves it; only then the results
    e = w.outlines.edit
    ys, xs = np.nonzero(e.labels == int(e.labels.max()))
    w.outlines.set_tool("delete")
    w.outlines.finish((float(ys[0]), float(xs[0])), [], moved=False)
    assert "unsaved" in w.outlines.state.text() and w.outlines.approve_btn.text() == "Save and approve"
    w.show_tab("results")
    assert w.current_tab() == "masks"
    w.outlines.approve_btn.click()
    assert w.current_tab() == "results" and [e for _, e in _tabs(w)] == [True] * 5
    assert _tabs(w)[3][0] == "4 Masks ✓" and workflow.progress(_row(w, "img2.tif")) == "approved"
    t = w.results.table
    cells = {t.item(i, 0).text(): [t.item(i, c).text() for c in range(1, t.columnCount())] for i in range(t.rowCount())}
    assert [t.horizontalHeaderItem(c).text() for c in range(1, t.columnCount())] == ["automatic", "corrected ✓"]
    assert cells["Counts"] == ["", ""] and cells["nuclei"] == ["4", "3"] and "Measurements" in cells
    assert list(cells).index("Measurements") > list(cells).index("VRC+ nuclei")  # (counts first, then areas)
    assert any("area" in k for k in list(cells)[list(cells).index("Measurements") :])
    # Home lists what was approved, not what the run found
    assert _row(w, "img2.tif")["approved_counts"]["nuclei"] == 3
    assert ws.review(sha)["state"] == "approved"
    # the approval withdrawn: the results lock again
    w.show_tab("masks")
    w.outlines.withdraw_btn.click()
    assert [e for _, e in _tabs(w)] == [True, True, True, True, False] and w.outlines.approve_btn.text() == "Approve"


def test_settings_are_the_images_own_and_the_next_image_starts_from_them(win):  # noqa: F811
    from recap.gui import common

    w = win
    ws = common.STATE.workspace
    sha1 = _open(w, "img1.tif")  # (run by the fixture: channels count as confirmed, the masks are to check)
    assert w.current_tab() == "masks"
    w.show_tab("settings")
    # run by itself: the settings it was run with are its own, saved beside its results
    assert not w.guided.previewing and w.settings_step.scope.text() == "this image's own settings"
    assert ws.image_settings_file(sha1).is_file() and ws.resolve(sha1).own == "image"
    assert not w.settings_step.undo_btn.isEnabled() and w.settings_step.run_btn.text() == "Run again"
    w.guided.rows["measurement.infected_fraction"].edit.setValue(0.5)
    assert w.guided.unsaved() == ["measurement.infected_fraction"] and w.settings_step.undo_btn.isEnabled()
    w.settings_step.undo_btn.click()
    assert w.guided.unsaved() == [] and not w.settings_step.undo_btn.isEnabled()
    w.guided.rows["measurement.infected_fraction"].edit.setValue(0.5)
    w.guided.refresh()  # (the preview, once something is changed)
    assert w.guided.previewing
    w.settings_step.run_btn.click()
    assert w.current_tab() == "masks" and ws.image_settings(sha1)["measurement.infected_fraction"] == 0.5
    assert ws.settings().measurement.infected_fraction != 0.5  # recap.yaml is not touched: nothing for the workspace
    assert ws.level_settings("image", sha1) == {} and not w.settings_step.approved_btn.isVisible()
    rows = {r["name"]: r for r in ws.status()}
    assert rows["img1.tif"]["state"] == "up to date" and rows["img1.tif"]["own_settings"]
    # approved masks keep the exact settings they were made with; changed since, they can be loaded again
    w.outlines.approve()
    assert ws.approved_settings(sha1)["measurement.infected_fraction"] == 0.5
    changed = ws.resolve(sha1).cfg.model_copy(deep=True)
    changed.measurement.infected_fraction = 0.9
    ws.save_image_settings(sha1, changed)
    w.show_tab("settings")
    w.settings_step.refresh(w.open_row())
    assert not w.settings_step.approved_btn.isHidden()
    w.settings_step.approved_btn.click()
    assert ws.image_settings(sha1)["measurement.infected_fraction"] == 0.5 and w.settings_step.approved_btn.isHidden()
    # the next image starts from the settings last run (here: in the workspace; it is in no batch)
    sha2 = _open(w, "img2.tif")
    w.image_page.next_btn.click()
    w.channels_ok_btn.click()
    assert w.guided.rows["measurement.infected_fraction"].get() == 0.5 and ws.resolve(sha2).own == "previous"
    assert w.settings_step.scope.text() == "starting from the last image run in this workspace"
    # images stained together: the last one run in the batch comes first
    ws.assign_batch([sha2], "stain A")
    common.STATE.changed()
    w.settings.load(sha2, force=True)
    w.guided.rows["measurement.infected_fraction"].edit.setValue(0.2)
    w.settings_step.run_btn.click()
    assert (
        ws.image_settings(sha2)["measurement.infected_fraction"] == 0.2 and ws.level_settings("batch", "stain A") == {}
    )
    sha3 = next(r["sha256"] for r in ws.status() if r["name"] == "img3.tif")
    assert ws.resolve(sha3).cfg.measurement.infected_fraction == 0.2  # (the last image run anywhere)
    ws.assign_batch([sha3], "stain A")
    assert ws.starting_settings(sha3)[1] == "the last image run in batch stain A"
    # nothing done to one image changes another
    assert ws.resolve(sha1).cfg.measurement.infected_fraction == 0.5
    row1 = next(r for r in ws.status() if r["name"] == "img1.tif")
    assert workflow.steps(row1)[2].state == "done"


def test_home_lists_the_images_and_opens_one(win):  # noqa: F811
    from recap.gui import common

    w = win
    home = w.show_home()
    panel = home.panel
    assert panel is w.images and panel.parentWidget() is home and home.windowTitle().startswith("recap: ")
    assert panel.COLUMNS == ["image", "staining", "batch", "nuclei", "ICP8+", "step"]
    t = panel.table
    rows = {t.item(i, 0).text(): [t.item(i, c).text() for c in range(1, 6)] for i in range(t.rowCount())}
    assert rows["img1.tif"] == ["dapi, icp8", "", "4", "1", "masks"] and rows["img2.tif"] == [
        "dapi, icp8",
        "",
        "",
        "",
        "channels",
    ]
    assert not panel.open_btn.isEnabled()
    t.selectRow(1)
    assert panel.open_btn.isEnabled()
    panel.open_btn.click()
    assert common.STATE.sha == t.item(1, 0).data(0x0100) and w.isVisible()  # the image window comes up on it
    assert "<b>" in w.image_label.text() and t.item(1, 0).text() in w.image_label.text()
    labels = [a.text() for a in panel.table_menu().actions() if a.text()]
    assert "Open" in labels and "Set metadata..." in labels and not any("Fiji" in x or "Run" in x for x in labels)
    panel.filter.setCurrentText("to do")
    assert t.rowCount() == 6
    panel.filter.setCurrentText("approved")
    assert t.rowCount() == 0
    panel.filter.setCurrentIndex(0)
    panel.group_by.setCurrentText("step")
    panel.refresh()
    heads = [t.item(i, 0).text() for i in range(t.rowCount()) if t.item(i, 0).data(0x0100) is None]
    assert len(heads) == 2 and any("step: channels" in h and "5 image(s)" in h for h in heads)
    # closing Home closes the image window too
    home.close()
    assert not w.isVisible()


def test_nothing_floats_and_the_image_keeps_its_place(win):  # noqa: F811
    """Every widget of the window lives in it (one made without a parent and shown would be a window of
    its own), and the image is not squeezed out when the window is first shown."""
    w = win
    before = set(QtWidgets.QApplication.topLevelWidgets())
    _open(w, "img1.tif")
    _open(w, "img2.tif")
    w.resize(1400, 800)
    w.show()
    for _ in range(5):
        QtWidgets.QApplication.processEvents()
    new = [x for x in QtWidgets.QApplication.topLevelWidgets() if x not in before and x.isVisible() and x is not w]
    assert [type(x).__name__ for x in new if not isinstance(x, QtWidgets.QMenu)] == []
    for part in (w.view.slider, w.view.width, w.view.legend, *w.view.boxes):
        assert part.window() is w or isinstance(part.window(), QtWidgets.QMenu)
    left, right = w.split.sizes()
    assert left > 300 and 380 <= right <= 620  # (the test screen is 800 wide: the image keeps the rest)
    assert w.view.width.value() == 2
    names = [b.text() for b in w.view.boxes]
    assert names[:2] == ["ICP8 (ch 1)", "DAPI (ch 0)"] or names[:2] == ["DAPI (ch 0)", "ICP8 (ch 1)"]
    assert {"nuclei", "VRC"} <= set(names)
    # what each step shows of the image: step 1 the stains only; the masks from step 4 on
    _open(w, "img1.tif")
    shown = {}
    for tab in ("image", "channels", "settings", "masks"):
        w.show_tab(tab)
        shown[tab] = {ly.name for ly in w.viewer.layers if ly.visible}
    assert not any(n.startswith("nuclei") or n == "VRC" for n in shown["image"])
    assert any(n.startswith("nuclei") for n in shown["masks"]) and any(
        n.startswith("nuclei") for n in shown["settings"]
    )
    assert all(n.startswith("raw:") for n in shown["channels"])
    assert w.legend_for("image") == "" and "ICP8+" in w.legend_for("masks") and "VRC" in w.legend_for("masks")


def test_saved_masks_keep_their_numbers_and_each_step_shows_the_counts(win):  # noqa: F811
    """A corrected mask's numbers are made when it is saved and do not change until it is saved
    again. Step 3 shows what the settings give; step 4 shows the masks as they are now beside that."""
    from recap import stats
    from recap.corrected import frozen_file, frozen_note
    from recap.gui import common

    w = win
    ws = common.STATE.workspace
    sha = _open(w, "img1.tif")
    run_line = stats.count_line(stats.run_values(ws, sha))
    assert "nuclei" in run_line and "ICP8+" in run_line and "early" in run_line and "with VRCs" in run_line
    # step 3: unchanged settings show the run's counts; a change shows the preview's beside them
    w.show_tab("settings")
    w.guided.refresh()
    assert w.guided.readout.text() == f"<b>As run:</b> {run_line}"
    w.guided.rows["measurement.infected_fraction"].edit.setValue(0.99)
    w.guided.refresh()
    text = w.guided.readout.text()
    assert text.startswith("<b>With these settings:</b>") and "nuclei" in text and f"As last run: {run_line}" in text
    w.settings_step.undo_btn.click()
    # step 4: the counts of the masks now (after every change), and what the settings gave
    w.show_tab("masks")
    o = w.outlines
    assert o.counts_run.text() == f"From the settings (as run): {run_line}"
    assert o.counts_now.text() == f"<b>Now:</b> {run_line}"  # (nothing changed yet: the same)
    n = o.edit.n_nuclei
    o.set_tool("delete")
    o.finish((50, 50), [(50, 50)], False)
    o.recount()  # (the app does this half a second after the last change)
    assert f"<b>Now:</b> {n - 1} nuclei" in o.counts_now.text() and o.counts_run.text().endswith(run_line)
    # saved: the numbers are kept beside the mask ...
    assert o.save(approve=True)
    mask = ws.corrected_mask(sha)
    kept = frozen_file(mask["path"])
    assert kept.is_file() and kept.name.endswith("_corrected_1_nuclei.csv")
    before = {s["key"]: s["values"] for s in stats.image_statistics(ws, sha)["sources"]}["corrected"]
    assert before["nuclei"] == n - 1
    # ... and stay as they are when the image's settings change afterwards (no run, no new save)
    changed = ws.resolve(sha).cfg.model_copy(deep=True)
    changed.measurement.infected_fraction = 0.99
    changed.measurement.vrc_threshold = 0.99
    ws.save_image_settings(sha, changed)
    after = {s["key"]: s["values"] for s in stats.image_statistics(ws, sha)["sources"]}["corrected"]
    assert after == before and after["icp8_pos"] > 0
    # masks saved by an earlier recap (no table beside them) are measured once, then kept; a note
    # says so when that differs from the counts recorded at their approval
    kept.unlink()
    ws.remember_counts(sha, {"nuclei": n - 1, "icp8_pos": 99, "vrc": 0})
    st = stats.image_statistics(ws, sha)
    again = {s["key"]: s["values"] for s in st["sources"]}["corrected"]
    assert kept.is_file() and f"icp8_pos 99 -> {again['icp8_pos']}" in frozen_note(mask["path"])
    assert any("saved by an earlier recap" in note for note in st["notes"])
    once_more = {s["key"]: s["values"] for s in stats.image_statistics(ws, sha)["sources"]}["corrected"]
    assert once_more == again  # (measured once, and now kept)
