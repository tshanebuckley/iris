"""The steps of working on one image (the step strip), approving its masks, and its statistics from
every source it has."""

import numpy as np
import pandas as pd
import pytest
import tifffile

from helpers import make_ws, run_cli
from recap import notebook_data as nd
from recap import stats, workflow
from recap.modules.manager import ModuleManager, image_context
from test_window import _open, win  # noqa: F401  (the main window on a synthetic workspace)


def _rows(ws):
    return {r["name"]: r for r in ws.status()}


def test_steps_follow_the_image(synth_dir):
    make_ws(synth_dir)
    ws = nd.find_workspace(str(synth_dir))
    ws.scan()
    marks = lambda row: "".join(workflow.MARK[s.state] for s in workflow.steps(row))  # noqa: E731
    assert marks(None) == "●······" and workflow.next_step(workflow.steps(None)).key == "images"
    row = _rows(ws)["img1.tif"]
    found = workflow.steps(row)
    assert marks(row) == "✓●·····" and workflow.next_step(found).key == "channels"  # (the rest waits for the channels)
    assert found[1].label == "2 Channels ●" and "press Channels are right" in found[1].hint
    assert found[3].hint == "Confirm the channels first (step 2)." and not row["channels_ok"]
    assert ws.confirm_channels([row["sha256"]], by="ana") == 1
    row = _rows(ws)["img1.tif"]
    assert row["channels_ok"] and marks(row) == "✓✓○●●··" and workflow.next_step(workflow.steps(row)).key == "settings"
    ws.set_channels([row["sha256"]], "image", 1, 0, None, reason="swapped")  # other channels: confirm again
    assert not _rows(ws)["img1.tif"]["channels_ok"]
    ws.set_channels([row["sha256"]], "image", 0, 1, None, reason="back")
    assert _rows(ws)["img1.tif"]["channels_ok"]  # (the channels that were confirmed)
    assert run_cli("run", synth_dir, "-i", ws.image_path(row["sha256"])).exit_code == 0
    row = _rows(ws)["img1.tif"]
    found = workflow.steps(row)
    assert marks(row) == "✓✓○✓✓●●" and workflow.next_step(found).key == "masks"  # (a manual count stays optional)
    assert "4 nuclei, 1 ICP8+" in found[4].hint and "not reviewed" in found[5].hint
    ws.approve(row["sha256"], by="ana")
    row = _rows(ws)["img1.tif"]
    assert marks(row) == "✓✓○✓✓✓✓" and workflow.next_step(workflow.steps(row)) is None
    ws.update_level("workspace", "", {"filters.min_focus": 0.31})  # settings changed: count again
    row = _rows(ws)["img1.tif"]
    assert row["state"] == "out of date" and workflow.next_step(workflow.steps(row)).key == "run"


def test_approving_masks_decides_what_analyses_use(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = nd.find_workspace(str(synth_dir))
    sha = _rows(ws)["img1.tif"]["sha256"]
    r = ws.review(sha)
    assert (r["state"], r["basis"], r["draft"]) == ("not reviewed", "automatic", False)
    assert _rows(ws)["img1.tif"]["review"] == "not reviewed" and _rows(ws)["img1.tif"]["review_draft"] is False
    # the automatic masks, approved as this run made them
    assert ws.approve(sha, by="ana") == "img1.tif: the automatic masks of hsv1-nuclei approved"
    r = ws.review(sha)
    assert (r["state"], r["basis"], r["by"]) == ("approved", "automatic", "ana") and "ana" in r["text"]
    assert _rows(ws)["img1.tif"]["review"] == "approved (automatic)"
    assert run_cli("run", synth_dir, "-i", ws.image_path(sha)).exit_code == 0  # a new run: look again
    r = ws.review(sha)
    assert r["state"] == "not reviewed" and "run again since they were approved" in r["text"]
    # a correction saved as a draft is kept, shown to the editor, and not used
    labels = tifffile.imread(ws.latest_masks(sha)[1])
    fewer = np.where(labels == labels.max(), 0, labels)
    ws.save_mask(sha, fewer, edited_by="ana", approve=False)
    r = ws.review(sha)
    assert (r["state"], r["basis"], r["draft"]) == ("not reviewed", "automatic", True) and "is a draft" in r["text"]
    assert ws.corrected_mask(sha) is None and ws.corrected_mask(sha, drafts=True)["number"] == 1
    assert sha not in ws.reference_masks()  # (not a reference for training yet)
    ctx = image_context(ws, sha)
    assert ctx.source.startswith("hsv1-nuclei run") and len(ctx.table) == 4
    row = _rows(ws)["img1.tif"]
    assert row["review"] == "not reviewed" and row["review_draft"] is True and row["edited_masks"] == 1
    assert workflow.steps(row)[5].state == "todo" and "draft" in workflow.steps(row)[5].hint
    # approved: analyses, statistics and training use it
    assert ws.approve(sha, by="leo") == "img1.tif: corrected mask 1 approved"
    r = ws.review(sha)
    assert (r["state"], r["basis"], r["draft"], r["by"]) == ("approved", "corrected", False, "leo")
    ctx = image_context(ws, sha)
    assert ctx.source == "corrected mask 1 (ana)" and len(ctx.table) == 3
    assert sha in ws.reference_masks() and _rows(ws)["img1.tif"]["review"] == "approved (corrected)"
    out = ModuleManager(synth_dir).run_analysis(ws, "quantify", "icp8_signal", [sha])[0]
    assert out["numbers"]["nuclei"] == 3 and out["source"] == "corrected mask 1 (ana)"
    # a newer draft waits while the approved one stays in use
    ws.save_mask(sha, labels, edited_by="ana", approve=False)
    r = ws.review(sha)
    assert (r["state"], r["basis"], r["draft"]) == ("approved", "corrected", True)
    assert ws.corrected_mask(sha)["number"] == 1 and ws.corrected_mask(sha, drafts=True)["number"] == 2
    # withdrawn: back to a draft, the automatic masks are used
    ws.approve(sha, by="leo")
    assert ws.corrected_mask(sha)["number"] == 2
    assert ws.withdraw_approval(sha) == "img1.tif: the corrected mask is a draft again"
    assert ws.corrected_mask(sha)["number"] == 1  # (the earlier approved one is in force again)
    ws.withdraw_approval(sha)
    assert ws.review(sha)["basis"] == "automatic" and image_context(ws, sha).source.startswith("hsv1-nuclei run")
    ws.withdraw_approval(sha)  # (the stale approval of the earlier run's automatic masks goes too)
    with pytest.raises(Exception, match="no approved masks"):
        ws.withdraw_approval(sha)
    assert ws.save_mask(sha, fewer, edited_by="ana").name.endswith(
        "_corrected_3.tif"
    )  # (the library's default: approved)
    assert ws.review(sha)["basis"] == "corrected"


def test_statistics_compare_every_source(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = nd.find_workspace(str(synth_dir))
    sha = _rows(ws)["img1.tif"]["sha256"]
    st = stats.image_statistics(ws, sha)
    assert [s["key"] for s in st["sources"]] == ["automatic"] and st["in_use"] == "automatic" and st["notes"] == []
    auto = st["sources"][0]
    assert auto["used"] and auto["values"]["nuclei"] == 4 and auto["values"]["icp8_pos"] == 1
    assert auto["values"]["pct_icp8_pos"] == 25.0 and auto["values"]["area_median"] > 0
    labels = tifffile.imread(ws.latest_masks(sha)[1])
    pos = int(image_context(ws, sha).table.query("icp8_pos").label.iloc[0])
    ws.save_mask(sha, np.where(labels == pos, 0, labels), edited_by="ana", approve=False)  # the ICP8+ nucleus removed
    r = run_cli("count", ws.image_path(sha), "--nuclei", "5", "--infected", "2", "--by", "leo")
    if r.exit_code != 0:  # (typed counts go in through the library where the command has no such options)
        from recap.counts import ManualCount

        ws.add_count(ManualCount(image=str(ws.image_path(sha)), image_name="img1.tif", sha256=sha, nuclei=5,
                                 icp8_pos=2, counted_at="2026-12-16", counted_by="leo", tool="typed"))  # fmt: skip
    st = stats.image_statistics(ws, sha)
    assert [s["key"].split(":")[0] for s in st["sources"]] == ["automatic", "draft", "manual"]
    assert [s["used"] for s in st["sources"]] == [True, False, False]
    draft, manual = st["sources"][1], st["sources"][2]
    assert draft["values"]["nuclei"] == 3 and draft["values"]["icp8_pos"] == 0 and "draft" in draft["label"]
    assert manual["values"] == {"nuclei": 5, "icp8_pos": 2, "icp8_neg": 3, "pct_icp8_pos": 40.0}
    assert st["notes"][0].endswith("vs automatic: -1 nuclei (-25.0%), % ICP8+ 25.0 -> 0.0 (-25.0 points)")
    assert "+1 nuclei (+25.0%), % ICP8+ 25.0 -> 40.0 (+15.0 points)" in st["notes"][1]
    ws.approve(sha, by="leo")
    st = stats.image_statistics(ws, sha)
    assert [s["key"].split(":")[0] for s in st["sources"]] == ["automatic", "corrected", "manual"]
    assert [s["used"] for s in st["sources"]] == [False, True, False] and st["in_use"] == "corrected"
    t = stats.table(ws, sha)
    assert list(t.columns)[0] == "measure" and len(t.columns) == 4 and t.iloc[0, 1] == 4 and t.iloc[0, 2] == 3


def test_step_strip_run_page_approval_and_statistics_in_the_window(win):  # noqa: F811
    from recap.gui import common
    from recap.gui.window import TABS

    w, ws = win, common.STATE.workspace
    texts = lambda: [w.tabs.tabText(i) for i in range(w.tabs.count())]  # noqa: E731
    assert texts()[0] == "1 Images ●" and not w.next_btn.isVisibleTo(w)
    sha = _open(w, "img2.tif")  # not counted yet
    assert texts() == ["1 Images ✓", "2 Channels ●", "3 Count ·", "4 Settings ·", "5 Run ·", "6 Adjust masks ·",
                       "View masks", "7 Statistics ·"]  # fmt: skip
    assert w.next_btn.text() == "Next: 2 Channels" and "press Channels are right" in w.tabs.tabToolTip(1)
    # a step that needs an earlier one is locked, and says which
    assert [w.tabs.isTabEnabled(i) for i in range(8)] == [True, True, False, False, False, False, False, False]
    assert w.locked("run") == "Locked: Confirm the channels first (step 2)." and w.locked("raw") is None
    assert w.locked("statistics").startswith("Locked: Count the image first")
    w.go_next()
    assert w.current_tab() == "raw" and "not confirmed yet" in w.channels_state.text()
    w.channels_ok_btn.click()
    assert (
        texts()[1:5] == ["2 Channels ✓", "3 Count ○", "4 Settings ●", "5 Run ●"]
        and "confirmed" in w.channels_state.text()
    )
    assert [w.tabs.isTabEnabled(i) for i in range(8)] == [True, True, True, True, True, False, False, False]
    assert not w.channels_ok_btn.isEnabled() and w.next_btn.text() == "Next: 4 Settings"
    w.show_tab("run")
    assert "Not counted yet" in w.run_page.result.text() and "img2.tif" in w.run_page.state.text()
    w.run_page.run_btn.click()  # (synchronously in tests)
    assert texts()[4] == "5 Run ✓" and texts()[5] == "6 Adjust masks ●" and w.next_btn.text() == "Next: 6 Masks"
    assert "4 nuclei, 1 ICP8+ (25.0%)" in w.run_page.result.text()
    w.go_next()
    assert w.current_tab() == "outlines" and "not reviewed" in w.outlines.review.text()
    assert w.outlines.approve_btn.isEnabled() and not w.outlines.withdraw_btn.isEnabled()
    # statistics: available from the automatic masks, marked as not reviewed
    w.show_tab("statistics")
    s = w.statistics
    assert "not reviewed" in s.head.text() and s.table.columnCount() == 2 and s.approve_btn.isEnabled()
    assert s.table.horizontalHeaderItem(1).text().endswith("◀ in use") and s.table.item(0, 1).text() == "4"
    assert "Only one source so far" in s.notes.text()
    # correct the masks: a draft is not used; Save and approve is
    w.show_tab("outlines")
    lab = w.outlines.edit.labels
    w.outlines.edit.labels = np.where(lab == lab.max(), 0, lab)
    w.outlines.edit.changed = True
    w.statistics.approve_btn.click()
    assert "Save the changes in Adjust masks first" in w.images.msg.text()
    assert w.outlines.save(approve=False) and "as a draft" in w.images.msg.text()
    assert "is a draft" in w.outlines.review.text() and texts()[5] == "6 Adjust masks ●"
    assert ws.review(sha)["basis"] == "automatic"
    w.show_tab("statistics")
    assert [s.table.horizontalHeaderItem(c).text().split(" (")[0] for c in (1, 2)] == ["automatic", "corrected mask 1"]
    assert "draft" in s.table.horizontalHeaderItem(2).text() and (
        s.table.item(0, 1).text(),
        s.table.item(0, 2).text(),
    ) == ("4", "3")
    assert "-1 nuclei (-25.0%)" in s.notes.text()
    s.approve_btn.click()
    assert ws.review(sha)["basis"] == "corrected" and "approved" in s.head.text() and not s.approve_btn.isEnabled()
    assert s.table.horizontalHeaderItem(2).text().endswith("◀ in use")
    assert texts()[5] == "6 Adjust masks ✓" and texts()[7] == "7 Statistics ✓" and not w.next_btn.isVisibleTo(w)
    # withdraw: the automatic masks again
    w.show_tab("outlines")
    assert w.outlines.withdraw_btn.isEnabled()
    w.outlines.withdraw_btn.click()
    assert ws.review(sha)["basis"] == "automatic" and texts()[5] == "6 Adjust masks ●"
    w.outlines.approve_btn.click()  # (approve as they are: the saved draft)
    assert ws.review(sha)["basis"] == "corrected"
    # step 2's buttons act on the open image
    w.show_tab("raw")
    done = []
    w._for_open(lambda: done.append(w.images.selected_shas()))
    assert TABS.index("raw") == 1 and done == [[sha]]
    # another image that is not that far: the window goes to its next step instead of a locked page
    w.show_tab("statistics")
    _open(w, "img3.tif")
    assert w.current_tab() == "raw"  # (its next step: confirm the channels)
    assert not w.tabs.isTabEnabled(TABS.index("statistics"))
    _open(w, "img1.tif")  # (counted before 5.10: its channels count as confirmed)
    assert all(w.tabs.isTabEnabled(i) for i in range(8))


def test_vrcs_one_per_nucleus_found_saved_and_drawn(synth_dir):
    """A VRC is the dominant connected piece of ICP8+ pixels in a nucleus; a person's VRC mask decides outright."""
    from recap.config import MeasurementConfig
    from recap.corrected import vrc_mask
    from recap.io import load_channels
    from recap.levels import settings_hash
    from recap.measure import find_vrcs, vrc_columns, vrc_piece

    meas = MeasurementConfig()
    above = np.zeros((20, 20), bool)
    above[2:10, 2:10] = True  # one piece of 64 px in a nucleus of 400: a VRC
    assert vrc_piece(above, 400, meas).sum() == 64
    assert vrc_piece(above, 1000, meas) is None  # (too small a share of the nucleus)
    dots = np.zeros((20, 20), bool)
    for y, x in ((2, 2), (2, 10), (10, 2), (10, 10), (16, 16)):
        dots[y : y + 4, x : x + 4] = True  # five puncta of 16 px: none dominates
    assert vrc_piece(dots, 400, meas) is None and vrc_piece(np.zeros((5, 5), bool), 25, meas) is None
    labels = np.zeros((20, 40), np.int32)
    labels[:, :20], labels[:, 20:] = 1, 2
    icp8 = np.zeros((20, 40), np.float32)
    icp8[2:10, 2:10] = 1.0  # a VRC in nucleus 1, nothing in nucleus 2
    found = find_vrcs(labels, icp8, meas)
    assert set(np.unique(found)) == {0, 1} and (found == 1).sum() == 64
    t = vrc_columns(pd.DataFrame({"label": [1, 2]}), found)
    assert t.has_vrc.tolist() == [True, False] and t.vrc_area.tolist() == [64, 0]
    # a run saves the VRC mask and the columns; results from before stay up to date
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = nd.find_workspace(str(synth_dir))
    row = _rows(ws)["img1.tif"]
    sha = row["sha256"]
    cfg = ws.resolve(sha).cfg
    assert settings_hash(cfg) == settings_hash(cfg.model_copy(deep=True))
    changed = cfg.model_copy(update={"measurement": cfg.measurement.model_copy(update={"vrc_min_fraction": 0.5})})
    assert settings_hash(changed) != settings_hash(cfg)  # (a VRC setting moved from its default does count)
    ctx = image_context(ws, sha)
    assert {"has_vrc", "vrc_area"} <= set(ctx.table.columns)
    run_vrc = ws.latest_masks(sha)[1].with_name("img1_vrc.tif")
    assert run_vrc.is_file()
    channels = load_channels(ws.image_path(sha))
    auto = vrc_mask(ws, sha, channels, cfg)
    assert auto.shape == ctx.labels.shape and set(np.unique(auto)) <= set(np.unique(ctx.labels))
    assert int(ctx.table.has_vrc.sum()) == len(set(np.unique(auto)) - {0})
    summary = pd.read_csv(sorted(synth_dir.rglob("image_summary_*.csv"))[-1])
    assert {"n_vrc", "pct_vrc"} <= set(summary.columns) and summary.n_vrc.iloc[0] == int(ctx.table.has_vrc.sum())
    run_vrc.unlink()  # (as after a run by an older recap, or a module's method: found when needed)
    assert (vrc_mask(ws, sha, channels, cfg) == auto).all()
    # a person's VRC mask, saved with a corrected mask, decides: here every nucleus but the first has one
    labs = [int(v) for v in np.unique(ctx.labels) if v]
    drawn = np.where(np.isin(ctx.labels, labs[1:]), ctx.labels, 0)
    drawn[ctx.labels == 0] = 99  # (pixels outside their own nucleus are dropped)
    path = ws.save_mask(sha, ctx.labels, edited_by="ana", vrc_labels=drawn)
    assert path.with_name(path.stem + "_vrc.tif").is_file()
    ctx2 = image_context(ws, sha)
    assert ctx2.table.set_index("label").has_vrc.to_dict() == {lab: lab != labs[0] for lab in labs}
    assert (vrc_mask(ws, sha, channels, cfg) > 0).sum() == np.isin(ctx.labels, labs[1:]).sum()
    st = stats.image_statistics(ws, sha)
    vals = {s["key"]: s["values"] for s in st["sources"]}
    assert vals["corrected"]["vrc"] == len(labs) - 1 and vals["automatic"]["vrc"] == int(ctx.table.has_vrc.sum())
    assert vals["corrected"]["pct_vrc"] == round(100 * (len(labs) - 1) / len(labs), 2)


def test_nucleus_and_vrc_masks_are_layers_and_vrcs_can_be_redrawn(win):  # noqa: F811
    from recap.gui import common
    from recap.gui.editing import OutlineEdit
    from recap.gui.window import TABS
    from test_window import _visible

    # the editor: one VRC per nucleus, a drawing replaces it, deleting a nucleus takes its VRC along
    labels = np.zeros((30, 60), np.int32)
    labels[5:25, 5:25], labels[5:25, 35:55] = 1, 2
    e = OutlineEdit(labels)
    assert e.n_vrc() == 0 and e.draw_vrc([(0, 0), (0, 3), (3, 0)]) is None  # (on no nucleus)
    square = lambda y, x, s: [(y, x), (y, x + s), (y + s, x + s), (y + s, x)]  # noqa: E731
    assert e.draw_vrc(square(8, 8, 6)) == 1 and e.n_vrc() == 1 and set(np.unique(e.vrc)) == {0, 1}
    first = int((e.vrc == 1).sum())
    assert e.draw_vrc(square(2, 15, 12)) == 1 and e.n_vrc() == 1  # redrawn: the old one is replaced, clipped
    assert (e.vrc == 1).sum() != first and not (e.vrc[labels != 1] == 1).any()
    assert e.draw_vrc(square(10, 40, 5)) == 2 and e.n_vrc() == 2
    assert e.delete_vrc(12, 42) == 2 and e.n_vrc() == 1 and e.delete_vrc(12, 42) is None
    assert e.undo() and e.n_vrc() == 2
    e.delete_at(10, 10)
    e.tidy_vrc()
    assert e.n_vrc() == 1 and set(np.unique(e.vrc)) == {0, 2}
    # the window: both masks are layers of their own, each switched on or off in Show
    w, ws = win, common.STATE.workspace
    sha = _open(w, "img1.tif")
    assert {"nuclei (program)", "VRC"} <= {ly.name for ly in w.viewer.layers}
    w.show_tab("outlines")
    assert {"nuclei (program)", "VRC"} <= _visible(w)
    w.view.extra_boxes["nuclei"].setChecked(False)
    assert "nuclei (program)" not in _visible(w) and "VRC" in _visible(w)  # the VRC mask alone
    w.view.extra_boxes["nuclei"].setChecked(True)
    w.view.extra_boxes["VRC"].setChecked(False)
    assert "nuclei (program)" in _visible(w) and "VRC" not in _visible(w)  # the nucleus mask alone
    w.view.extra_boxes["VRC"].setChecked(True)
    w.tabs.setCurrentIndex(TABS.index("count"))
    assert "VRC" not in _visible(w)  # (counting is blind to the masks)
    w.show_tab("outlines")
    # redraw the VRC of one nucleus and remove another's: saved with the corrected mask, they decide
    o = w.outlines
    assert "with a VRC" in o.state.text() and not o.unsaved()
    lab = o.edit.labels
    ids = [int(v) for v in np.unique(lab) if v]
    ys, xs = np.nonzero(lab == ids[0])
    o.set_tool("draw_vrc")
    assert o.drags()
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    o.finish((y0, x0), [(y0, x0), (y0, x1), (y1, x1), (y1, x0)], moved=True)
    assert (o.edit.vrc == ids[0]).sum() == (lab == ids[0]).sum() and "VRC drawn" in w.images.msg.text() and o.unsaved()
    o.set_tool("delete_vrc")
    for other in ids[1:]:
        yy, xx = np.nonzero(lab == other)
        o.finish((yy[0], xx[0]), [], moved=False)
    assert o.edit.n_vrc() == 1 and (w.outlines.vrc_layer().data == o.edit.vrc).all()
    assert o.save(approve=True) and not o.unsaved()
    table = image_context(ws, sha).table.set_index("label")
    assert table.has_vrc.to_dict() == {i: i == ids[0] for i in ids}  # (the drawing decides outright)
    assert table.loc[ids[0], "vrc_area"] == (lab == ids[0]).sum()
    w.show_tab("statistics")
    rows = {w.statistics.table.item(i, 0).text(): i for i in range(w.statistics.table.rowCount())}
    assert w.statistics.table.item(rows["VRC+ nuclei"], 2).text() == "1" and "% VRC+ of ICP8+" in rows
    _open(w, "img2.tif")
    _open(w, "img1.tif")  # opened again: the saved VRC mask is the one shown and edited
    assert w.outlines.edit.n_vrc() == 1 and "nuclei (edited)" in {ly.name for ly in w.viewer.layers}
