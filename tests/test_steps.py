"""The app as a person meets it: Home lists the images; one image goes through five steps in order
(Image, Channels, Settings, Masks, Results), each locked until the one before it is submitted."""

import numpy as np
import pytest

pytest.importorskip("qtpy")
from qtpy import QtWidgets  # noqa: E402
from qtpy.QtCore import Qt  # noqa: E402

from iris import plan, workflow  # noqa: E402
from test_window import _open, win  # noqa: E402, F401  (the window on a synthetic workspace; img1 has been run)


def _tabs(w):
    return [(w.tabs.tabText(i), w.tabs.isTabEnabled(i)) for i in range(w.tabs.count())]


def _row(w, name):
    from iris.gui import common

    return next(r for r in common.STATE.workspace.status() if r["name"] == name)


def test_the_steps_of_an_image_and_what_locks_them():
    steps = workflow.steps(None)
    assert [s.key for s in steps] == ["image", "masks", "results"]  # (Channels is part of Image since 7.0)
    assert [s.state for s in steps] == ["todo", "locked", "locked"] and workflow.ALIASES["channels"] == "image"
    new = {"state": "not run", "stains": "dapi, icp8"}
    assert [s.state for s in workflow.steps(new)] == ["todo", "locked", "locked"]
    assert workflow.next_step(workflow.steps(new)).key == "image" and workflow.progress(new) == "stains"
    confirmed = new | {"channels_ok": True}
    assert [s.state for s in workflow.steps(confirmed)] == ["done", "todo", "locked"]
    ran = confirmed | {"state": "up to date", "n_nuclei": 4, "n_icp8_pos": 1, "review": "not reviewed"}
    assert [s.state for s in workflow.steps(ran)] == ["done", "todo", "locked"]
    draft = ran | {"review": "approved (corrected)", "review_draft": True}
    assert workflow.steps(draft)[1].state == "todo" and workflow.steps(draft)[2].state == "locked"
    done = ran | {"review": "approved (automatic)"}
    assert [s.state for s in workflow.steps(done)] == ["done"] * 3 and workflow.next_step(workflow.steps(done)) is None
    assert workflow.progress(done) == "approved" and workflow.progress({"state": "ignored"}) == "ignored"
    assert [s.label for s in workflow.steps(done)] == ["1 Image ✓", "2 Masks ✓", "3 Results"]
    # Masks has sub-steps: the ICP8 call, the VRC and the marker masks are made from the nuclei, so they wait
    sub = workflow.substeps
    locked = {"nuclei": "todo", "icp8": "locked", "vrc": "locked"}
    assert sub({}, True, False) == locked | {"marker": "locked"}  # not run yet
    assert sub({}, False, True) == locked  # (no marker channel: no sub-step D)
    assert sub({"nuclei": {}}, True, True) == {"nuclei": "done", "icp8": "todo", "vrc": "todo", "marker": "todo"}
    assert sub({"nuclei": {}, "marker": {}}, True, True) == {
        "nuclei": "done",
        "icp8": "todo",
        "vrc": "todo",
        "marker": "done",
    }  # fmt: skip  (any order)
    assert workflow.SUB_LABELS["icp8"] == "B ICP8+" and workflow.LATER == ("icp8", "vrc", "marker")
    assert sub({}, True, True, approved_all=True) == dict.fromkeys(("nuclei", "icp8", "vrc", "marker"), "done")


def test_a_new_image_goes_through_the_steps_in_order(win, real_channels, monkeypatch):  # noqa: F811
    from iris.errors import IrisError
    from iris.gui import common, messages
    from iris.gui.window import TABS
    from iris.runner import run_workspace

    w = win
    ws = common.STATE.workspace
    assert TABS == ("image", "masks", "results") and w.tabs.count() == 3
    assert not hasattr(w, "count") and _tabs(w)[1:] == [(f"{i} {n}", False) for i, n in ((2, "Masks"), (3, "Results"))]
    sha = _open(w, "img2.tif")  # never run: it starts at the first step, and the others are locked
    assert w.current_tab() == "image"
    assert _tabs(w) == [("1 Image", True), ("2 Masks", False), ("3 Results", False)]
    assert w.tabs.tabToolTip(1) == "Locked: Choose the stains of its channels first."
    for locked in ("settings", "masks", "results"):  # ("settings": the name of sub-step A's page before 5.16)
        w.show_tab(locked)
        assert w.current_tab() == "image" and w.msg.text().startswith("Locked:")
    w.tabs.setCurrentIndex(2)  # (some other way than a click: back at once)
    assert w.current_tab() == "image"
    w.show_tab("channels")  # (a step of its own before 7.0: the Image page, which has the channels)
    assert w.current_tab() == "image" and w.channels_ok_btn.text() == "Choose stains..."
    assert w.set_channels_btn.isHidden() and "?" in w.tabs.tabToolTip(0)  # (nothing is guessed: its stains are ?)
    # the channels are 0 and 1 until a person names them: no DAPI, no ICP8, on the page or in the image
    assert {b.text() for b in w.raw.findChildren(QtWidgets.QCheckBox)} >= {"channel 0", "channel 1"}
    assert not any("DAPI" in ly.name or "ICP8" in ly.name for ly in w.viewer.layers)
    assert {ly.name for ly in w.channel_layers()} == {"channel 0", "channel 1"}
    assert "not chosen yet" in w.image_page.facts.text() and w.image_page.isVisibleTo(w.channels_page)
    with pytest.raises(IrisError, match="Nobody has said which channel holds which stain for: img2.tif"):
        run_workspace(ws, [ws.image_path(sha)])  # (not counted before a person chose its channels)
    # step 2 is submitted by choosing each channel's stain (its dialog): Masks opens on the nuclei
    seen = []

    def choose(d):
        seen.append(d)
        assert [b.currentText() for b in d.picks] == ["?", "?"] and "dapi and icp8" in d.note.text()
        assert [c.text() for c in d.captions] == ["channel 0: <b>?</b>", "channel 1: <b>?</b>"]
        assert [d.picks[0].itemText(i) for i in range(d.picks[0].count())] == ["?", "None", "dapi", "icp8"]
        d.picks[0].setCurrentText("dapi")
        d.picks[1].setCurrentText("icp8")
        assert d.captions[0].text() == "channel 0: <b>dapi</b>" and not d.note.text()
        d._accept()
        return d.result()

    monkeypatch.setattr(messages, "run", choose)
    w.channels_ok_btn.click()
    assert len(seen) == 1 and ws.channels_confirmed([sha]) == {sha: True}
    m, o = w.masks_step, w.outlines
    assert w.current_tab() == "masks" and _row(w, "img2.tif")["channels_ok"] and m.sub == "nuclei"
    assert [e for _, e in _tabs(w)] == [True, True, False] and w.channels_ok_btn.text() == "Next"
    assert m.state == {"nuclei": "todo", "icp8": "locked", "vrc": "locked"} and not m.buttons["vrc"].isEnabled()
    assert m.buttons["marker"].isHidden() and not m.buttons["icp8"].isEnabled()  # (no marker channel: no sub-step D)
    assert w.settings_step.run_btn.text() == "Run" and w.settings_step.run_btn.isEnabled()
    shown = {n for n, box in w.guided.groups.items() if not box.isHidden()}
    assert shown == {"Segmentation"} and not w.settings_step.run_btn.isHidden() and m.find_btn.isHidden()
    w.guided.refresh()  # (the preview's timer, at once)
    assert w.guided.previewing and "preview: VRC" in w.viewer.layers  # (not run yet: the preview is the image's masks)
    m.buttons["vrc"].click()  # locked: stays on the nuclei
    assert m.sub == "nuclei"
    # A: Run makes the nuclei; they are corrected with the nucleus tools only, then accepted
    w.settings_step.run_btn.click()
    row = _row(w, "img2.tif")
    assert row["n_nuclei"] == 4 and row["review"] == "not reviewed" and w.current_tab() == "masks"
    assert w.settings_step.run_btn.text() == "Run again" and o.approve_btn.text() == "Accept nuclei"
    assert not o.rows["Nuclei"].isHidden() and o.rows["VRC"].isHidden() and o.rows["Marker"].isHidden()
    assert o.rows["ICP8"].isHidden() and not o.withdraw_btn.isVisibleTo(o)
    e = o.edit
    ys, xs = np.nonzero(e.labels == int(e.labels.max()))
    o.set_tool("delete")
    o.finish((float(ys[0]), float(xs[0])), [], moved=False)
    assert "unsaved" in o.state.text()
    w.show_tab("results")
    assert w.current_tab() == "masks"
    o.approve_btn.click()
    assert ws.substeps(sha).keys() == {"nuclei"} and m.sub == "icp8"
    assert m.state == {"nuclei": "done", "icp8": "todo", "vrc": "todo"}
    assert m.buttons["nuclei"].text() == "A Nuclei ✓" and not o.unsaved()  # (kept as a draft)
    # Results opens as soon as one analysis can be run (those that only need the nuclei); the step
    # to do stays Masks, and the analyses of the other masks wait
    assert [e for _, e in _tabs(w)] == [True] * 3 and w.current_tab() == "masks"
    assert w.steps["results"].state == "todo" and w.steps["masks"].state == "todo"
    w.show_tab("results")
    r = w.results
    assert r.item("quantify/spots").text().endswith("ready")
    assert "waits: accept the VRCs first" in r.item("hsv1-nuclei/infection_summary").text()
    assert "can be run now" in r.head.text() and not r.run_btn.isEnabled() and r.ticked() == []
    # what the list says is what is done: a ticked analysis that waits is not run, one that is ready is
    done_now = []
    monkeypatch.setattr(common, "run_in_background", lambda fn, done, failed: (done_now.append(1), done(fn())))
    r.item("hsv1-nuclei/infection_summary").setCheckState(Qt.CheckState.Checked)
    r.run_btn.click()
    assert done_now == [1] and "None of the ticked analyses can be run yet" in w.msg.text()
    done_now.clear()
    assert "accept the VRCs first" in w.msg.text()
    r.item("quantify/spots").setCheckState(Qt.CheckState.Checked)
    r.run_btn.click()
    assert (
        done_now == [1] and "Analyses done: quantify/spots." in w.msg.text() and "Not yet: hsv1-nuclei" in w.msg.text()
    )
    assert r.item("quantify/spots").text().endswith("\u2713 done")
    assert "waits" in r.item("hsv1-nuclei/infection_summary").text()
    plan.set(ws, sha, analyses=[])
    r.refresh()
    w.show_tab("masks")
    # B: which nuclei are ICP8+. One threshold on each nucleus's mean ICP8 (no Find, no run: the colours
    # and counts follow it), and a click flips a single nucleus
    shown = {n for n, box in w.guided.groups.items() if not box.isHidden()}
    assert shown == {"ICP8 call"} and w.settings_step.run_btn.isHidden() and m.find_btn.isHidden()
    assert "measurement.infected_fraction" not in w.guided.rows  # (one threshold only)
    assert not o.rows["ICP8"].isHidden() and o.rows["Nuclei"].isHidden() and o.tool == "toggle"
    assert o.approve_btn.text() == "Accept ICP8+ calls" and m.buttons["icp8"].text() == "B ICP8+"
    o.recount()
    pos0 = sorted(k for k, v in o.calls.items() if v)
    assert len(pos0) == 1 and "Mean ICP8 of the nuclei" in o.state.text()
    w.guided.rows["measurement.icp8_min_mean"].edit.setValue(0.0)  # (every nucleus reaches it)
    assert not w.guided.previewing and w.guided.changed_nuclei() == []  # (no preview, no run: not the nuclei)
    o.recount()
    assert all(o.calls.values()) and "3 ICP8+" in o.counts_now.text()
    w.guided.rows["measurement.icp8_min_mean"].edit.setValue(0.12)
    o.recount()
    assert sorted(k for k, v in o.calls.items() if v) == pos0
    neg = next(k for k, v in o.calls.items() if not v)
    ny, nx = (float(v) for v in np.argwhere(o.edit.labels == neg)[0])
    o.finish((ny, nx), [], moved=False)  # a click flips it: ICP8+, and the count follows
    assert o.edit.current_marks() == {neg: True} and o.calls[neg] and "set by you: ICP8+ 1" in o.state.text()
    o.recount()
    assert "2 ICP8+" in o.counts_now.text()
    py, px = (float(v) for v in np.argwhere(o.edit.labels == pos0[0])[0])
    o.finish((py, px), [], moved=False)  # the nucleus with a VRC stays ICP8+
    assert o.calls[pos0[0]] and "holds a VRC" in w.msg.text() and pos0[0] not in o.edit.current_marks()
    o.finish((ny, nx), [], moved=False, button=2)  # right-click: the threshold decides again
    assert o.edit.current_marks() == {}
    o.finish((ny, nx), [], moved=False)
    o.clear_btn.click()
    assert o.edit.current_marks() == {} and "threshold decides 1 nuclei again" in w.msg.text()
    o.approve_btn.click()
    assert ws.substeps(sha).keys() == {"nuclei", "icp8"} and m.sub == "vrc" and m.buttons["icp8"].text() == "B ICP8+ ✓"
    assert ws.image_settings(sha)["measurement.icp8_min_mean"] == 0.12
    # C: the VRCs inside the accepted nuclei, with their own settings, Find, tools and Accept
    shown = {n for n, box in w.guided.groups.items() if not box.isHidden()}
    assert shown == {"VRC mask"} and w.settings_step.run_btn.isHidden() and not m.find_btn.isHidden()
    assert o.rows["Nuclei"].isHidden() and not o.rows["VRC"].isHidden() and o.tool == "draw_vrc"
    assert o.approve_btn.text() == "Accept VRCs" and m.find_btn.text() == "Find VRCs with these settings"
    had = o.edit.n_vrc()
    w.guided.rows["measurement.vrc_min_fraction"].edit.setValue(1.0)  # (no compartment fills a whole nucleus)
    assert not w.guided.previewing and w.guided.changed_nuclei() == []  # (no preview, no run: not the nuclei)
    m.find_btn.click()
    assert had > 0 and o.edit.n_vrc() == 0
    o.undo()
    assert o.edit.n_vrc() == had
    w.guided.rows["measurement.vrc_min_fraction"].edit.setValue(0.12)
    o.approve_btn.click()  # the last mask accepted: the image's masks are approved, the results open
    assert w.current_tab() == "results" and [e for _, e in _tabs(w)] == [True] * 3
    assert _tabs(w)[1][0] == "2 Masks ✓" and workflow.progress(_row(w, "img2.tif")) == "approved"
    assert ws.substeps(sha).keys() == {"nuclei", "icp8", "vrc"} and ws.review(sha)["state"] == "approved"
    # the results are a notebook, not a table in the app: the page names the image's report and opens it
    r = w.results
    assert not hasattr(r, "table") and r.reports() == [("hsv1-nuclei", "infection_summary")]
    assert "analyses</b> fit this image" in r.head.text() and "approved" in r.head.text()
    assert r.report_btn.text() == "Open the report (infection summary)" and not hasattr(r, "more")
    # the page is the list of the image's analyses, with tick boxes: every one is ready now
    assert r.list.count() == len(r.analyses()) > 5 and {a["state"] for a in r.analyses()} == {"ready"}
    assert r.ticked() == [] and not r.run_btn.isEnabled() and not r.open_btn.isEnabled()
    shown = []
    monkeypatch.setattr(w, "show_analysis", lambda *a: shown.append(a))
    r.report_btn.click()
    assert shown == [("hsv1-nuclei", "infection_summary")] and sha in r.opened
    r.item("quantify/icp8_signal").setCheckState(Qt.CheckState.Checked)  # (a tick is saved at once)
    r.item("hsv1-nuclei/infection_summary").setCheckState(Qt.CheckState.Checked)
    assert plan.get(ws, sha)["analyses"] == ["hsv1-nuclei/infection_summary", "quantify/icp8_signal"]
    assert r.ticked() == ["hsv1-nuclei/infection_summary", "quantify/icp8_signal"] and r.run_btn.isEnabled()
    assert r.report_btn.text() == "Open the report (infection summary)"  # (the first ticked one)
    r.list.setCurrentItem(r.item("quantify/icp8_signal"))
    assert r.open_btn.isEnabled()
    r.open_btn.click()
    assert shown[-1] == ("quantify", "icp8_signal")
    # Run ticked analyses: done in the background, then each says so in the list
    ran = []
    monkeypatch.setattr(common, "run_in_background", lambda fn, done, failed: (ran.append(1), done(fn())))
    r.run_btn.click()
    assert ran == [1] and r.item("quantify/icp8_signal").text().endswith("\u2713 done")
    assert r.item("hsv1-nuclei/infection_summary").text().endswith("\u2713 done") and not r.running
    # (run when only the nuclei were accepted; the masks changed since: it can be run again, and says so)
    assert "ready (its saved result is out of date)" in r.item("quantify/spots").text()
    # the graph of the image (Menu > Graph of this image..., the page's Graph... button) says the same,
    # and follows what is done in the app
    r.graph_btn.click()
    g = w.graph_window
    assert g.isVisible() and g.boxes["quantify/icp8_signal"]["state"] == "done"
    assert g.boxes["method:hsv1-nuclei"]["state"] == "run" and g.boxes["stain:dapi"]["column"] == "Stains"
    assert g.boxes["quantify/radial_profile"]["state"] == "ready" and not g.boxes["quantify/radial_profile"]["ticked"]
    r.item("quantify/radial_profile").setCheckState(Qt.CheckState.Checked)
    assert g.boxes["quantify/radial_profile"]["ticked"]
    r.item("quantify/radial_profile").setCheckState(Qt.CheckState.Unchecked)
    g.close()
    assert "Graph of this image..." in [a.text() for a in w.tools_menu.actions()]
    # The report opens by itself only when the person accepts the image's last mask; showing the page
    # any other way (an image opened that is accepted already, the tab, a refresh) leaves it to the button.
    monkeypatch.setattr(type(r), "AUTO_OPEN", True)
    r.opened.clear()
    r.refresh()
    w.show_tab("image")
    w.show_tab("results")
    w.image_opened(sha)  # (as when the image is opened from Home: the app chooses this page)
    assert w.current_tab() == "results" and len(shown) == 2
    r.accepted()
    assert shown[-1] == ("hsv1-nuclei", "infection_summary") and len(shown) == 3
    r.accepted()
    assert len(shown) == 3  # (once per image)
    plan.set(ws, sha, analyses=[])
    assert _row(w, "img2.tif")["approved_counts"]["nuclei"] == 3  # Home lists what was approved
    # going back: nuclei changed after the others were accepted. B and C are to check again, the results lock
    w.show_tab("masks")
    assert m.state == {"nuclei": "done", "icp8": "done", "vrc": "done"}
    m.buttons["nuclei"].click()
    ys, xs = np.nonzero(o.edit.labels == int(o.edit.labels.max()))
    o.set_tool("delete")
    o.finish((float(ys[0]), float(xs[0])), [], moved=False)
    assert m.state == {"nuclei": "todo", "icp8": "locked", "vrc": "locked"}
    o.approve_btn.click()
    assert ws.substeps(sha).keys() == {"nuclei"} and m.sub == "icp8"
    assert m.state == {"nuclei": "done", "icp8": "todo", "vrc": "todo"}
    assert [e for _, e in _tabs(w)] == [True] * 3 and ws.review(sha)["state"] != "approved"
    assert w.steps["results"].state == "todo"  # (the analyses of the nuclei alone can be run again)
    assert not (o.edit.vrc[o.edit.labels == 0]).any()  # (what still fits was kept: nothing outside a nucleus)
    o.approve_btn.click()
    assert m.sub == "vrc" and w.current_tab() == "masks"
    o.approve_btn.click()
    assert w.current_tab() == "results" and _row(w, "img2.tif")["approved_counts"]["nuclei"] == 2


def test_settings_are_the_images_own_and_the_next_image_starts_from_them(win):  # noqa: F811
    from iris.gui import common

    w = win
    ws = common.STATE.workspace
    sha1 = _open(w, "img1.tif")  # (run by the fixture: channels count as confirmed, the masks are to check)
    assert w.current_tab() == "masks"
    w.show_tab("settings")
    # run by itself: the settings it was run with are its own, saved beside its results
    assert not w.guided.previewing and w.settings_step.scope.text() == "this image's own settings"
    assert ws.image_settings_file(sha1).is_file() and ws.resolve(sha1).own == "image"
    assert not w.settings_step.undo_btn.isEnabled() and w.settings_step.run_btn.text() == "Run again"
    w.guided.rows["measurement.icp8_min_mean"].edit.setValue(0.5)
    assert w.guided.unsaved() == ["measurement.icp8_min_mean"] and w.settings_step.undo_btn.isEnabled()
    w.settings_step.undo_btn.click()
    assert w.guided.unsaved() == [] and not w.settings_step.undo_btn.isEnabled()
    w.guided.rows["measurement.icp8_min_mean"].edit.setValue(0.5)
    w.guided.refresh()
    assert not w.guided.previewing  # (the ICP8 call is made on the nuclei as they are: no preview, no run needed)
    w.settings_step.run_btn.click()
    assert w.current_tab() == "masks" and ws.image_settings(sha1)["measurement.icp8_min_mean"] == 0.5
    assert ws.settings().measurement.icp8_min_mean != 0.5  # iris.yaml is not touched: nothing for the workspace
    assert ws.level_settings("image", sha1) == {} and not w.settings_step.approved_btn.isVisible()
    rows = {r["name"]: r for r in ws.status()}
    assert rows["img1.tif"]["state"] == "up to date" and rows["img1.tif"]["own_settings"]
    # approved masks keep the exact settings they were made with; changed since, they can be loaded again
    w.outlines.approve()
    assert ws.approved_settings(sha1)["measurement.icp8_min_mean"] == 0.5
    changed = ws.resolve(sha1).cfg.model_copy(deep=True)
    changed.measurement.icp8_min_mean = 0.9
    ws.save_image_settings(sha1, changed)
    w.show_tab("settings")
    w.settings_step.refresh(w.open_row())
    assert not w.settings_step.approved_btn.isHidden()
    w.settings_step.approved_btn.click()
    assert ws.image_settings(sha1)["measurement.icp8_min_mean"] == 0.5 and w.settings_step.approved_btn.isHidden()
    # the next image starts from the settings last run (here: in the workspace; it is in no batch)
    sha2 = _open(w, "img2.tif")
    w.channels_ok_btn.click()
    assert w.guided.rows["measurement.icp8_min_mean"].get() == 0.5 and ws.resolve(sha2).own == "previous"
    assert w.settings_step.scope.text() == "starting from the last image run in this workspace"
    # images stained together: the last one run in the batch comes first
    ws.assign_batch([sha2], "stain A")
    common.STATE.changed()
    w.settings.load(sha2, force=True)
    w.guided.rows["measurement.icp8_min_mean"].edit.setValue(0.2)
    w.settings_step.run_btn.click()
    assert ws.image_settings(sha2)["measurement.icp8_min_mean"] == 0.2 and ws.level_settings("batch", "stain A") == {}
    sha3 = next(r["sha256"] for r in ws.status() if r["name"] == "img3.tif")
    assert ws.resolve(sha3).cfg.measurement.icp8_min_mean == 0.2  # (the last image run anywhere)
    ws.assign_batch([sha3], "stain A")
    assert ws.starting_settings(sha3)[1] == "the last image run in batch stain A"
    # nothing done to one image changes another
    assert ws.resolve(sha1).cfg.measurement.icp8_min_mean == 0.5
    row1 = next(r for r in ws.status() if r["name"] == "img1.tif")
    assert workflow.steps(row1)[1].state == "done"


def test_home_lists_the_images_and_opens_one(win, real_channels):  # noqa: F811
    from iris.gui import common

    w = win
    home = w.show_home()
    panel = home.panel
    assert panel is w.images and panel.parentWidget() is home and home.windowTitle().startswith("IRIS: ")
    assert panel.COLUMNS == ["image", "staining", "batch", "nuclei", "ICP8+", "step", "date"]
    t = panel.table
    rows = {t.item(i, 0).text(): [t.item(i, c).text() for c in range(1, 6)] for i in range(t.rowCount())}
    assert rows["img1.tif"] == ["dapi, icp8", "", "4", "1", "masks"] and rows["img2.tif"] == [
        "?",  # (nobody chose its channels yet: nothing is guessed)
        "",
        "",
        "",
        "stains",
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
    assert len(heads) == 2 and any("step: stains" in h and "5 image(s)" in h for h in heads)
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
    for tab in ("image", "settings", "masks"):
        w.show_tab(tab)
        shown[tab] = {ly.name for ly in w.viewer.layers if ly.visible}
    assert any(n.startswith("nuclei") for n in shown["masks"]) and any(
        n.startswith("nuclei") for n in shown["settings"]
    )
    assert all(n.startswith("raw:") for n in shown["image"])  # (each channel as it is: no mask)
    assert w.legend_for("image") == "" and "ICP8+" in w.legend_for("masks") and "VRC" in w.legend_for("masks")


def test_saved_masks_keep_their_numbers_and_each_step_shows_the_counts(win):  # noqa: F811
    """A corrected mask's numbers are made when it is saved and do not change until it is saved
    again. Step 3 shows what the settings give; step 4 shows the masks as they are now beside that."""
    from iris import stats
    from iris.corrected import frozen_file, frozen_note
    from iris.gui import common

    w = win
    ws = common.STATE.workspace
    sha = _open(w, "img1.tif")
    run_line = stats.count_line(stats.run_values(ws, sha))
    assert "nuclei" in run_line and "ICP8+" in run_line and "early" in run_line and "with VRCs" in run_line
    # step 3: unchanged settings show the run's counts; a change shows the preview's beside them
    w.show_tab("settings")
    w.guided.refresh()
    assert w.guided.readout.text() == f"<b>As run:</b> {run_line}"
    w.guided.rows["segmentation.diameter"].edit.setValue(41)  # (a setting that changes the nuclei: a preview)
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
    changed.measurement.icp8_min_mean = 0.99
    changed.measurement.vrc_threshold = 0.99
    ws.save_image_settings(sha, changed)
    after = {s["key"]: s["values"] for s in stats.image_statistics(ws, sha)["sources"]}["corrected"]
    assert after == before and after["icp8_pos"] > 0
    # masks saved by an earlier IRIS (no table beside them) are measured once, then kept; a note
    # says so when that differs from the counts recorded at their approval
    kept.unlink()
    ws.remember_counts(sha, {"nuclei": n - 1, "icp8_pos": 99, "vrc": 0})
    st = stats.image_statistics(ws, sha)
    again = {s["key"]: s["values"] for s in st["sources"]}["corrected"]
    assert kept.is_file() and f"icp8_pos 99 -> {again['icp8_pos']}" in frozen_note(mask["path"])
    assert any("saved by an earlier IRIS" in note for note in st["notes"])
    once_more = {s["key"]: s["values"] for s in stats.image_statistics(ws, sha)["sources"]}["corrected"]
    assert once_more == again  # (measured once, and now kept)


def test_a_run_locks_the_image_and_says_so_until_it_is_done(win):  # noqa: F811
    """While a run counts the open image (StarDist loads, then finds the nuclei) its pages are locked
    and a bar with a moving line says what goes on; any other task of the window can do the same."""
    from iris.gui import common

    w = win
    sha = _open(w, "img1.tif")
    bar = w.agent
    assert bar.isHidden() and not bar.locked and not bar.tasks
    cancelled = []
    w.images._cancel_run = lambda: cancelled.append(1)
    w.images._running(True, [sha])  # (what run_images does when it starts)
    assert bar.locked and not bar.isHidden() and not bar.progress.isHidden() and not bar.cancel_btn.isHidden()
    assert "Finding the nuclei of this image" in bar.text.text() and "locked until that is done" in bar.text.text()
    assert not w.tabs.widget(0).isEnabled() and not w.tabs.widget(1).isEnabled() and bar.stop_btn.isHidden()
    bar.tick()  # (the bar's own timer does not put it away)
    assert bar.locked and not bar.isHidden()
    bar.cancel_btn.click()
    assert cancelled == [1] and not bar.cancel_btn.isEnabled() and "Stopping" in bar.text.text()
    bar.show_state()  # (the assistant's bar is looked at again every second: Cancel stays pressed)
    bar.cancel_btn.click()
    assert cancelled == [1] and not bar.cancel_btn.isEnabled()
    other = _open(w, "img2.tif")  # (another image, not in the run: free)
    assert other != sha and not bar.locked and bar.isHidden() and w.tabs.widget(0).isEnabled()
    _open(w, "img1.tif")
    assert bar.locked and not bar.isHidden()
    w.images._running(False)
    assert not bar.locked and bar.isHidden() and not bar.tasks and w.tabs.widget(1).isEnabled()
    # the same for anything else that takes a while (the analyses use it)
    w.busy_with("Running the ticked analyses on this image")
    assert bar.locked and "Running the ticked analyses" in bar.text.text() and bar.cancel_btn.isHidden()
    w.done_with()
    assert not bar.locked and bar.isHidden() and common.STATE.sha == sha
    # a run of one image and the analyses of another go on together: each keeps its own lock
    w.images._running(True, [sha])
    _open(w, "img2.tif")
    w.busy_with("Running the ticked analyses on this image", key="analyses")
    assert bar.locked and "Running the ticked analyses" in bar.text.text() and bar.cancel_btn.isHidden()
    _open(w, "img1.tif")
    assert bar.locked and "Finding the nuclei" in bar.text.text()
    w.done_with("analyses")
    assert bar.locked  # (the run is not over because the analyses are)
    w.images._running(False)
    assert not bar.locked


def test_the_image_pages_run_locks_its_own_image(win, real_channels, monkeypatch):  # noqa: F811
    """The Image page's Run says which image it works on (it left the images of the last run from
    Home locked instead), and the nuclei's tools open once there are nuclei."""
    from iris.gui import common, dialogs

    w = win
    one = _open(w, "img1.tif")
    w.images._running(True, [one])  # (an earlier run, of another image)
    w.images._running(False)
    two = _open(w, "img2.tif")
    common_ws().set_stains([two], {"dapi": 0, "icp8": 1})
    _open(w, "img2.tif")
    assert not w.outlines.rows["Nuclei"].isEnabled()
    locked = []
    now = common.run_in_background

    def background(fn, done, err, bridge=None):
        if "PlanBox" in fn.__qualname__:  # (not the pictures of the images' strip)
            locked.append((w.agent.locked, w.agent.task_here["shas"]))
        now(fn, done, err, bridge)

    monkeypatch.setattr(common, "run_in_background", background)
    w.plan_box.run()
    assert locked == [(True, [two])] and not w.agent.locked and common.STATE.sha == two
    w.show_tab("masks")
    assert w.outlines.mask_layer() is not None and w.outlines.rows["Nuclei"].isEnabled()
    d = dialogs.ChannelsDialog(common_ws(), [two])
    assert [b.currentText() for b in d.picks][:2] == ["dapi", "icp8"]


def test_the_nuclei_tools_wait_and_a_dialog_belongs_to_the_window_it_was_asked_from(win, real_channels, monkeypatch):  # noqa: F811
    from iris.gui import dialogs, messages

    w = win
    ws = common_ws()
    sha = _open(w, "img2.tif")  # (never run: no nuclei yet)
    seen = []

    def choose(d):
        seen.append(d)
        if isinstance(d, dialogs.ChannelsDialog):
            d.picks[0].setCurrentText("dapi")
            d.picks[1].setCurrentText("icp8")
            d._accept()
            return True
        return False

    monkeypatch.setattr(messages, "run", choose)
    w.channels_ok_btn.click()
    # asked from the image window: the dialog is that window's (a dialog raises the window it belongs
    # to; as the images panel's, which lives on Home, it brought Home up over the image)
    assert seen[0].parentWidget() is w and w.images.asker is None
    assert ws.channels_confirmed([sha]) == {sha: True} and w.current_tab() == "masks"
    rows = w.outlines.rows
    assert (
        w.outlines.mask_layer() is None and not rows["Nuclei"].isEnabled() and "Run first" in rows["Nuclei"].toolTip()
    )
    assert not w.outlines.approve_btn.isEnabled()
    _open(w, "img1.tif")  # (run: its nuclei are there, and so are their tools)
    w.show_tab("masks")
    assert w.outlines.mask_layer() is not None and rows["Nuclei"].isEnabled() and not rows["Nuclei"].toolTip()


def common_ws():
    from iris.gui import common

    return common.STATE.workspace


def test_a_channel_is_shown_in_the_colour_its_file_gives_it(tmp_path):
    """The colour a file shows a channel in (OME's Color, ImageJ's LUTs, an ND2's) is read with its
    names; the channels dialog and the Image page show it. It names no stain."""
    import tifffile

    from iris import stains

    lut = lambda r, g, b: np.stack([np.linspace(0, v, 256).astype(np.uint8) for v in (r, g, b)])  # noqa: E731
    f = tmp_path / "coloured.tif"
    luts = [lut(0, 0, 255), lut(0, 255, 0), lut(255, 255, 255)]
    meta = {"axes": "CYX", "mode": "composite", "LUTs": luts}
    tifffile.imwrite(f, np.zeros((3, 8, 8), np.uint16), imagej=True, metadata=meta)
    assert stains.file_info(f)["colours"] == ["#0000ff", "#00ff00", ""]  # (white: a grey channel, no colour)
    plain = tmp_path / "plain.tif"
    tifffile.imwrite(plain, np.zeros((2, 8, 8), np.uint16), imagej=True, metadata={"axes": "CYX"})
    assert stains.file_info(plain)["colours"] == []
    ome = '<OME><Channel ID="c0" Name="a" Color="65535"/><Channel ID="c1" Name="b"/><Channel Color="-16776961"/></OME>'
    assert stains._tiff_colours(ome, None) == ["#0000ff", "", "#ff0000"]
    names = {"#0000ff": "blue", "#00ff00": "green", "#ff0000": "red", "#00ffff": "cyan", "#ff00ff": "magenta",
             "#ffff00": "yellow", "#ffffff": "gray", "#101010": "gray", "": "gray", "#33cc44": "green"}  # fmt: skip
    assert {c: stains.colour_name(c) for c in names} == names


def test_nothing_is_previewed_on_an_image_whose_stains_nobody_chose(win, real_channels, monkeypatch):  # noqa: F811
    """A setting changed on one image is previewed a moment later. Another image opened within that
    moment was segmented instead, with IRIS's default channels as DAPI and ICP8."""
    from iris.gui import common

    w = win
    _open(w, "img1.tif")
    w.show_tab("masks")
    w.guided.timer.start()  # (what a changed setting does)
    _open(w, "img2.tif")
    assert not w.guided.has_stains
    asked = []
    monkeypatch.setattr(common, "run_in_background", lambda fn, *a, **k: asked.append(fn))
    w.guided.refresh()  # (the moment is over)
    assert not w.guided.show_recovered() and not asked
    assert not any("DAPI" in ly.name or "preview" in ly.name for ly in w.viewer.layers)


def test_a_channels_display_brightness_is_read_from_a_sample_of_a_large_image():
    from iris.gui.data import display_limits

    rng = np.random.default_rng(0)
    small = rng.gamma(2.0, 400.0, (300, 400))
    assert display_limits(small) == tuple(np.percentile(small, (0.5, 99.8)))  # (all of it)
    yy, xx = np.mgrid[:2100, :2300]
    large = rng.normal(800, 60, yy.shape) + 20000 * ((yy % 90 - 45) ** 2 + (xx % 100 - 50) ** 2 < 300)
    lo, hi = np.percentile(large, (0.5, 99.8))
    got = display_limits(large)
    assert abs(got[0] - lo) < 0.02 * (hi - lo) and abs(got[1] - hi) < 0.02 * (hi - lo)
