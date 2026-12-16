"""The main menu, contexts (images by what they are stained with), the tray of open images, comparing
images side by side, and methods and analyses in windows of their own."""

from qtpy import QtWidgets

from recap.modules.manager import ModuleManager
from test_window import _open, _visible, win  # noqa: F401  (the main window on a synthetic workspace)


def _two_contexts(ws):
    """img5 and img6 get a named stain: the workspace then has two stain combinations."""
    rows = {r["name"]: r["sha256"] for r in ws.status()}
    ws.set_channels([rows["img5.tif"], rows["img6.tif"]], "image", 0, 1, None, reason="co-stained", stains={"map2": 1})
    return rows


def test_contexts_group_images_by_stains(win):  # noqa: F811
    from recap.gui import common

    ws = common.STATE.workspace
    one = ws.contexts()
    assert [(c["key"], len(c["images"])) for c in one] == [("dapi, icp8", 6)]
    assert one[0]["methods"] == ["hsv1-nuclei"] and one[0]["analyses"] > 3 and one[0]["stains"] == ["dapi", "icp8"]
    rows = _two_contexts(ws)
    ws.set_metadata([rows["img5.tif"]], "image", {"moi": 1})
    ws.set_metadata([rows["img6.tif"]], "image", {"moi": 10})
    two = {c["key"]: c for c in ws.contexts()}
    assert {k: len(c["images"]) for k, c in two.items()} == {"dapi, icp8": 4, "dapi, icp8, map2": 2}
    assert list(two)[0] == "dapi, icp8"  # (most images first)
    assert two["dapi, icp8, map2"]["metadata"] == {"moi": [1, 10]}
    ws.ignore([ws.image_path(rows["img6.tif"])])
    assert len({c["key"]: c for c in ws.contexts()}["dapi, icp8, map2"]["images"]) == 1  # (ignored: not listed)


def test_home_lists_contexts_and_opens_one(win):  # noqa: F811
    from recap.gui import common
    from recap.gui.home import ALL, summarize

    w, ws = win, common.STATE.workspace
    assert summarize({"moi": [1, 10, 100, 1000], "viral_strain": ["KOS"]}) == "moi: 1, 10, 100, +1; viral strain: KOS"
    home = w.show_home()
    assert home is w.show_home() and w.home is home
    assert [home.table.item(0, c).text() for c in range(3)] == ["dapi, icp8", "6", "1"]  # (one way: one row)
    assert ws.root.name in home.about.text() and "stained 1 way(s)" in home.about.text()
    rows = _two_contexts(ws)
    common.STATE.changed()
    home.refresh()
    assert [home.table.item(r, 0).text() for r in range(3)] == [ALL, "dapi, icp8", "dapi, icp8, map2"]
    assert home.table.item(0, 1).text() == "6" and home.keys == [None, "dapi, icp8", "dapi, icp8, map2"]
    # open the co-stained images: the image window lists only them, with the first one open
    home.table.selectRow(2)
    home.open_selected()
    assert common.STATE.context == "dapi, icp8, map2" and common.STATE.sha == rows["img5.tif"]
    assert w.windowTitle() == f"recap: {ws.root.name} [dapi, icp8, map2]"
    assert [r["name"] for r in w.image_rows()] == ["img5.tif", "img6.tif"] and "1 of 2" in w.image_label.text()
    t = w.images.table
    assert sorted(t.item(i, 0).text() for i in range(t.rowCount())) == ["img5.tif", "img6.tif"]
    assert [r["name"] for r in w.tray.candidates()] == ["img6.tif"]  # (Add offers this context's images)
    assert w.tabs.count() == 8 and not hasattr(w, "image_box") and not w.images.ws_row.isVisibleTo(w)
    assert "Tuning and training..." not in [x.text() for x in w.tools_menu.actions()]
    w.step_image(1)  # (Page Down)
    assert "2 of 2" in w.image_label.text()
    w.step_image(1)
    assert common.STATE.sha == rows["img5.tif"]  # (stepping stays within the context)
    # every image again; the image that is open stays open
    home.open_context(None)
    assert common.STATE.context is None and len(w.image_rows()) == 6 and common.STATE.sha == rows["img5.tif"]
    assert w.windowTitle() == f"recap: {ws.root.name}"
    # coming back to a context opens the image last open in it
    home.open_context("dapi, icp8")
    assert ws.image(common.STATE.sha)["image"]["name"] == "img1.tif"
    _open(w, "img3.tif")
    home.open_context("dapi, icp8, map2")
    home.open_context("dapi, icp8")
    assert ws.image(common.STATE.sha)["image"]["name"] == "img3.tif"


def test_tray_of_open_images_and_compare(win):  # noqa: F811
    from recap.gui import common, lightview

    w, ws = win, common.STATE.workspace
    tray = w.tray
    assert tray.shas() == [] and not tray.compare_btn.isEnabled()
    a = _open(w, "img1.tif")
    b = _open(w, "img2.tif")
    assert tray.shas() == [a, b] == common.STATE.opened
    texts = [tray.list.item(i).text() for i in range(2)]
    assert texts == ["img1.tif", "● img2.tif"] and tray.list.item(1).font().bold()
    assert "4 nuclei, 1 ICP8+ (25.0%)" in tray.list.item(0).toolTip() and "not run" in tray.list.item(1).toolTip()
    assert not tray.list.item(0).icon().isNull()
    # double-click: that image goes into the active view
    tray.list.itemDoubleClicked.emit(tray.list.item(0))
    assert common.STATE.sha == a and tray.list.item(0).text() == "● img1.tif" and tray.shas() == [a, b]
    # Add: an image joins the open images without leaving the active one
    tray._fill_add()
    names = [x.text() for x in tray.add_menu.actions() if x.text()]
    assert names[:2] == ["img3.tif", "img4.tif"] and names[-1] == "All 4 images"
    c = next(r["sha256"] for r in ws.status() if r["name"] == "img3.tif")
    tray.add(c)
    assert tray.shas() == [a, b, c] and common.STATE.sha == a
    # the Images table can add too (right-click > Add to the open images)
    w.images.table.clearSelection()
    row = next(i for i in range(w.images.table.rowCount()) if w.images.table.item(i, 0).text() == "img4.tif")
    w.images.table.selectRow(row)
    w.images.add_to_tray()
    d = next(r["sha256"] for r in ws.status() if r["name"] == "img4.tif")
    assert tray.shas() == [a, b, c, d] and common.STATE.sha == a
    tray.remove([d])
    # the open image's stains and metadata are named beside the image chooser
    ws.set_metadata([a], "image", {"moi": 5})
    common.STATE.changed()
    assert w.stains_label.text() == "stains: dapi, icp8  ·  moi: 5" and "moi: 5" in tray.list.item(0).toolTip()
    # Close: not the active one
    tray.list.item(0).setSelected(True)
    assert not tray.remove_btn.isEnabled()
    tray.remove([a, c])
    assert tray.shas() == [a, b]
    # the picture: stains as colours, outlines of the counted nuclei, counts
    rgb, info = lightview.picture(ws, a, max_side=64)
    assert rgb.shape[2] == 3 and max(rgb.shape) <= 64 and rgb.dtype.name == "uint8"
    assert info["colours"] == {"blue": "dapi", "green": "icp8"} and (info["n_nuclei"], info["n_icp8_pos"]) == (4, 1)
    assert (rgb == (255, 0, 255)).all(axis=2).any() and (rgb == (0, 255, 255)).all(axis=2).any()  # (as the view)
    assert set(info["limits"]) == {"dapi", "icp8"} and info["pixel_size"] is None
    plain, info2 = lightview.picture(ws, a, max_side=64, outlines=False, show=("blue",))
    assert not plain[..., :2].any() and plain[..., 2].any() and info2["n_nuclei"] is None
    assert lightview.picture(ws, a, max_side=64)[0] is rgb  # (kept, not drawn again)
    # compare: side by side, linked
    assert w.show_compare([a]) is None and "at least two" in w.images.msg.text()
    captured = []
    tray.compare.connect(captured.append)
    tray.compare_btn.click()
    assert captured == [[a, b]]
    cw = w.compare_windows[-1]
    assert cw.shas() == [a, b] and [p.activate.isEnabled() for p in cw.panels] == [False, True]
    assert "in the active view" in cw.panels[0].title.text() and "img2.tif" in cw.panels[1].title.text()
    assert "4 nuclei, 1 ICP8+" in cw.panels[0].about.text() and "not run" in cw.panels[1].about.text()
    assert [bx.text() for bx in cw.colour_boxes.values()] == ["dapi (blue)", "icp8 (green)", "red"]
    cw.show()
    QtWidgets.QApplication.processEvents()
    cw.panels[0].view.apply(4.0, (0.25, 0.75))
    cw._follow(cw.panels[0].view)
    assert cw.panels[1].view.zoom == 4.0
    cx, cy = cw.panels[1].view.centre()
    assert abs(cx - 0.25) < 0.05 and abs(cy - 0.75) < 0.05
    # the same brightness range for every image (so a brighter stain looks brighter), or each on its own
    assert cw.same.isChecked() and set(cw.limits) == {"dapi", "icp8"}
    own = [lightview.picture(ws, s, outlines=False)[1]["limits"]["icp8"] for s in (a, b)]
    assert cw.limits["icp8"] == (min(o[0] for o in own), max(o[1] for o in own))
    assert cw.panels[0].info["limits"] == cw.panels[1].info["limits"] == cw.limits
    cw.same.setChecked(False)
    assert cw.limits is None and cw.panels[0].info["limits"]["icp8"] == own[0]
    cw.same.setChecked(True)
    # a scale bar: micrometres where the file gives its pixel size, else pixels; linked views match by it
    v0, v1 = cw.panels[0].view, cw.panels[1].view
    length, text = v0.scale_bar()
    assert text.endswith(" px") and 0 < length <= v0.viewport().width() / 5 + 1
    v0.pixel_size, v1.pixel_size = 0.2, 0.4  # (as if the second image were taken at half the magnification)
    assert v0.scale_bar()[1].endswith(" µm")
    v1.match(v0)
    assert abs(v1.screen_per_unit() - v0.screen_per_unit()) < 1e-6 and abs(v1.zoom - 2 * v0.zoom) < 1e-6
    v0.pixel_size = v1.pixel_size = None
    v1.match(v0)
    cw.link.setChecked(False)
    cw.panels[0].view.apply(1.0)
    cw._follow(cw.panels[0].view)
    assert cw.panels[1].view.zoom == 4.0  # (not linked: it stays)
    cw.outlines.setChecked(False)
    assert cw.panels[0].info["n_nuclei"] is None and "4 nuclei" in cw.panels[0].about.text()  # (from its counts)
    cw.panels[1].activate.click()
    assert common.STATE.sha == b and [p.activate.isEnabled() for p in cw.panels] == [True, False]
    # another workspace: nothing stays open
    for fn in list(common.STATE.on_workspace):
        fn(ws)
    assert tray.shas() == [] and common.STATE.opened == [] and not cw.isVisible()


def test_methods_and_analyses_open_in_their_own_windows(win):  # noqa: F811
    from recap.gui import common

    w, ws = win, common.STATE.workspace
    ModuleManager(ws.root).add("builtin:npc-neurons")
    common.STATE.changed()
    _open(w, "img1.tif")
    w.fill_methods_menu()
    acts = {a.text(): a for a in w.methods_menu.actions() if a.text()}
    assert "hsv1-nuclei   (shown)" in acts and "Add or remove methods (Modules)..." in acts
    assert "settings, tuning, training" in acts["hsv1-nuclei   (shown)"].toolTip()
    # the method's window: about, its settings for the open image, tuning and training of this method
    mw = w.show_method("hsv1-nuclei")
    assert mw is w.show_method() and mw.windowTitle() == "recap method: hsv1-nuclei"
    assert [mw.tabs.tabText(i) for i in range(4)] == ["About", "Settings", "Tuning", "Training"]
    assert "The image window shows this method" in mw.head.text() and not mw.use_btn.isEnabled()
    about = mw.about.text()
    assert "6 of 6 image(s) have its stains" in about and "1 up to date, 0 out of date, 5 not counted yet" in about
    assert "dapi, icp8" in about and "recap itself" in about
    keys = {mw.settings_table.item(i, 0).text(): i for i in range(mw.settings_table.rowCount())}
    assert "filters.min_focus" in keys and mw.settings_table.item(keys["filters.min_focus"], 2).text() == "workspace"
    sha = common.STATE.sha
    ws.update_level("image", sha, {"filters.min_focus": 0.33}, reason="test")
    common.STATE.changed()
    mw.refresh()
    i = keys["filters.min_focus"]
    assert (mw.settings_table.item(i, 1).text(), mw.settings_table.item(i, 2).text()) == ("0.33", "image")
    assert mw.tuning.method_id == mw.training.method_id == "hsv1-nuclei"
    mw.edit_settings()
    assert w.current_tab() == "settings"
    # analyses: one each, in a window of its own, for the image in the active view
    w.fill_analyses_menu()
    acts = {a.text(): a for a in w.analyses_menu.actions() if a.text()}
    assert {"quantify", "icp8 signal", "vrc per nucleus", "npc neurons"} <= set(acts)
    assert not acts["icp8 signal"].font().italic() and acts["npc neurons"].font().italic()  # (no vimentin here)
    assert "needs vimentin" in acts["npc neurons"].toolTip()
    aw = w.show_analysis("quantify", "icp8_signal")
    assert aw is w.show_analysis("quantify", "icp8_signal") and "icp8 signal" in aw.windowTitle()
    assert aw.page.analysis.count() == 1 and not aw.page.chooser.isVisibleTo(aw) and "img1.tif" in aw.head.text()
    aw.show()
    aw.page.measure()
    assert aw.page.result is not None and aw.page.numbers.rowCount() > 0
    assert w.analysis_open()
    spots = w.show_analysis("quantify", "spots")
    spots.show()
    spots.page.measure()
    w.tabs.setCurrentIndex(0)
    assert any(n.startswith("measure: ") for n in _visible(w))  # (its overlay shows in any tab while it is open)
    _open(w, "img2.tif")
    assert "img2.tif" in aw.head.text() and aw.page.result is None  # (it follows the active view)
    w.close()
    assert not mw.isVisible() and not aw.isVisible()


def test_recap_starts_on_home_and_closing_home_closes_everything(win, synth_dir):  # noqa: F811
    from qtpy import QtGui

    from recap.gui import common
    from recap.gui.window import start

    w, ws = win, common.STATE.workspace
    rows = _two_contexts(ws)
    home = w.show_home()
    start(w, synth_dir)  # (as the app does after its windows are made)
    assert common.STATE.sha is None and home.table.rowCount() == 3  # (two stainings: Home offers them)
    home.table.selectRow(1)
    home.open_selected()
    assert common.STATE.sha is not None and common.STATE.context == "dapi, icp8"
    mw = w.show_method()
    assert common.last_image(ws.root) == common.STATE.sha  # (remembered for next time)
    # closing the image window: back to Home, recap goes on
    ev = QtGui.QCloseEvent()
    w.closeEvent(ev)
    assert ev.isAccepted() and w.home is home and w.method_windows == {} and not mw.isVisible()
    # closing Home closes recap
    ev = QtGui.QCloseEvent()
    home.closeEvent(ev)
    assert ev.isAccepted() and w.home is None
    # without a main menu (recap's panels inside napari), the first image opens at once
    common.STATE.sha = None
    start(w, None)
    assert common.STATE.sha == rows["img1.tif"]


def test_one_staining_skips_home_and_opens_the_last_image(win, synth_dir):  # noqa: F811
    from recap.gui import common
    from recap.gui.window import start

    w, ws = win, common.STATE.workspace
    last = _open(w, "img4.tif")  # (as in an earlier session: remembered per workspace)
    assert common.last_image(ws.root) == last
    home = w.show_home()
    w.images.open_folder(synth_dir)  # the workspace opened again: nothing open
    common.STATE.sha = None
    start(w, None)
    assert common.STATE.sha == last and common.STATE.context == "dapi, icp8"  # (one staining: no stop at Home)
    assert home.table.rowCount() == 1


def test_closed_windows_stop_listening(win):  # noqa: F811
    from recap.gui import common

    w = win
    a = _open(w, "img1.tif")
    b = _open(w, "img2.tif")
    n = [len(x) for x in (common.STATE.on_open, common.STATE.on_changed, common.STATE.on_workspace)]
    mw = w.show_method()
    aw = w.show_analysis("quantify", "icp8_signal")
    cw = w.show_compare([a, b])
    more = [len(x) for x in (common.STATE.on_open, common.STATE.on_changed, common.STATE.on_workspace)]
    assert all(m > k for m, k in zip(more, n, strict=True))
    for x in (mw, aw, cw):
        x.close()
    assert [len(x) for x in (common.STATE.on_open, common.STATE.on_changed, common.STATE.on_workspace)] == n
    assert w.method_windows == {} and w.analysis_windows == {} and w.compare_windows == []
    assert w.show_method() is not mw  # (a new window next time)
    # the open images show by themselves from two images on, or when pinned
    assert not w.tray.isHidden()
    w.tray.remove([a])
    assert w.tray.isHidden()
    w.tray_btn.setChecked(True)
    assert not w.tray.isHidden()


def test_images_table_filters_and_groups_by_metadata(win):  # noqa: F811
    from recap.gui import common

    ws, panel = common.STATE.workspace, win.images
    shas = {r["name"]: r["sha256"] for r in ws.status()}
    ws.set_metadata([shas["img1.tif"], shas["img2.tif"]], "image", {"moi": 1})
    ws.set_metadata([shas["img3.tif"]], "image", {"moi": 10, "treatment": "mock"})
    panel.refresh()
    t = panel.table
    heads = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
    assert heads[9:] == ["moi", "treatment"] and "Multiplicity of infection" in t.horizontalHeaderItem(9).toolTip()
    choices = [panel.meta_filter.itemText(i) for i in range(panel.meta_filter.count())]
    assert choices == ["any metadata", "moi = 1", "moi = 10", "treatment = mock"]
    panel.meta_filter.setCurrentIndex(1)
    panel.refresh()
    assert sorted(t.item(i, 0).text() for i in range(t.rowCount())) == ["img1.tif", "img2.tif"]
    assert panel.meta_filter.currentText() == "moi = 1"  # (kept when the table is filled again)
    panel.meta_filter.setCurrentIndex(0)
    # groups: a heading per value with its totals; click it to fold
    assert [panel.group_by.itemText(i) for i in range(panel.group_by.count())] == [
        "no grouping", "batch", "state", "moi", "treatment"]  # fmt: skip
    panel.group_by.setCurrentIndex(3)
    panel.refresh()
    texts = [t.item(i, 0).text() for i in range(t.rowCount())]
    assert texts[0] == "▾ moi: 1  ·  2 image(s)  ·  4 nuclei, 1 ICP8+ (25.0%) in 1 counted"
    assert texts[1:3] == ["img1.tif", "img2.tif"] and texts[3] == "▾ moi: 10  ·  1 image(s)"
    assert texts[5] == "▾ moi: (none)  ·  3 image(s)" and t.rowCount() == 9 and not t.isSortingEnabled()
    t.selectAll()
    assert len(panel.selected_shas()) == 6  # (headings are not images)
    t.clearSelection()
    panel._cell_clicked(0, 0)
    assert t.item(0, 0).text().startswith("▸ moi: 1") and t.isRowHidden(1) and t.isRowHidden(2) and not t.isRowHidden(4)
    panel._cell_clicked(0, 0)
    assert not t.isRowHidden(1)
    panel.group_by.setCurrentIndex(0)
    panel.refresh()
    assert t.rowCount() == 6 and t.isSortingEnabled()


def test_metadata_table_paste_save_and_yaml(win, tmp_path, monkeypatch):  # noqa: F811
    from recap import metadata_io
    from recap.gui import common, dialogs, messages

    ws = common.STATE.workspace
    shas = {r["name"]: r["sha256"] for r in ws.status()}
    ws.assign_batch([shas["img1.tif"], shas["img2.tif"]], "stain A")
    ws.set_metadata([], "workspace", {"viral_strain": "KOS"})
    ws.set_metadata([shas["img1.tif"]], "batch", {"moi": 1})
    g = dialogs.MetadataGrid(ws, None, win.images)
    assert [g.table.horizontalHeaderItem(c).text() for c in range(g.table.columnCount())] == [
        "image", "batch", "viral_strain", "moi"]  # fmt: skip
    assert g.table.rowCount() == 6 and g.table.item(0, 2).text() == "KOS" and g.table.item(0, 2).font().italic()
    assert g.changes() == {}
    g.field.setCurrentText("Treatment")
    g.add_field()
    assert g.fields[-1] == "treatment" and g.table.columnCount() == 5
    g.set_cell("img1.tif", "moi", "0.1")  # its own value, over the batch's
    g.set_cell("img2.tif", "viral_strain", "KOS")  # (what it inherits anyway: no change)
    g.table.setCurrentCell(2, 4)  # paste two rows x one column from img3's treatment down
    g.paste("mock\nacyclovir 50 uM\n")
    assert g.changes() == {shas["img1.tif"]: {"moi": 0.1}, shas["img3.tif"]: {"treatment": "mock"},
                           shas["img4.tif"]: {"treatment": "acyclovir 50 uM"}}  # fmt: skip
    g.table.setCurrentCell(5, 4)
    g.paste("a\tb\nc")
    assert "2 pasted cell(s) were past the table's edge" in g.note.text()
    g.set_cell("img6.tif", "treatment", "")
    g.save()
    assert "Saved 3 cell(s) for 3 image(s)" in g.note.text() and g.changes() == {}
    meta = ws.metadata(list(shas.values()))
    assert meta[shas["img1.tif"]] == {"viral_strain": "KOS", "moi": 0.1}
    assert meta[shas["img2.tif"]] == {"viral_strain": "KOS", "moi": 1}
    assert meta[shas["img4.tif"]]["treatment"] == "acyclovir 50 uM"
    g.set_cell("img1.tif", "moi", "1")  # back to the batch's value: the image gives up its own
    g.save()
    assert ws.metadata_sources(shas["img1.tif"])["moi"] == "batch:stain A"
    # export: every image listed; import: by name or pattern, said first, unknown names reported
    out = tmp_path / "meta.yaml"
    g.export_file(out)
    doc = metadata_io.load(out.read_text(encoding="utf-8"))
    assert doc["workspace"] == {"viral_strain": "KOS"} and doc["batches"] == {"stain A": {"moi": 1}}
    assert len(doc["images"]) == 6 and doc["images"]["img3.tif"] == {"treatment": "mock"}
    out.write_text(
        "recap_metadata: 1\nworkspace: {passage: 4}\nbatches: {stain A: {moi: 5}, nope: {moi: 1}}\n"
        "images:\n  img5.tif: {treatment: mock}\n  'img[12].tif': {hours_post_infection: 24}\n"
        "  img3.tif: {treatment: null}\n  ghost.tif: {moi: 2}\n", encoding="utf-8")  # fmt: skip
    asked = []
    monkeypatch.setattr(messages, "ask", lambda parent, text, title="recap": asked.append(text) or True)
    g.import_file(out)
    assert "Metadata for 4 image(s), 1 batch(es), the workspace" in asked[0]
    assert "no batch 'nope'" in asked[0] and "no image named 'ghost.tif'" in asked[0]
    meta = ws.metadata(list(shas.values()))
    assert meta[shas["img1.tif"]] == {"viral_strain": "KOS", "passage": 4, "moi": 5, "hours_post_infection": 24}
    assert meta[shas["img5.tif"]]["treatment"] == "mock" and "treatment" not in meta[shas["img3.tif"]]
    assert {r["state"] for r in ws.status()} == {"up to date", "not run"}  # (as before: nothing out of date)
    for bad, why in (("moi: 1", "recap_metadata: 1"), ("recap_metadata: 9", "not a version"),
                     ("recap_metadata: 1\nrows: {}", "unknown section")):  # fmt: skip
        out.write_text(bad, encoding="utf-8")
        g.import_file(out)
        assert why in g.note.text()
