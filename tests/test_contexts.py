"""The main menu, contexts (images by what they are stained with), the tray of open images, comparing
images side by side, and methods and analyses in windows of their own."""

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


def test_methods_and_analyses_open_in_their_own_windows(win, monkeypatch):  # noqa: F811
    from recap.gui import common

    w, ws = win, common.STATE.workspace
    ModuleManager(ws.root).add("builtin:npc-neurons")
    common.STATE.changed()
    _open(w, "img1.tif")
    w.fill_methods_menu()
    acts = {a.text(): a for a in w.methods_menu.actions() if a.text()}
    assert "hsv1-nuclei   (shown)" in acts and "Add or remove methods (Modules)..." in acts
    assert "window of its own" in acts["hsv1-nuclei   (shown)"].toolTip()
    # the method's window: about, its settings for the open image, and its training
    mw = w.show_method("hsv1-nuclei")
    assert mw is w.show_method() and mw.windowTitle() == "recap method: hsv1-nuclei"
    assert [mw.tabs.tabText(i) for i in range(mw.tabs.count())] == ["About", "Settings", "Training"]
    assert "The image window shows this method" in mw.head.text() and not mw.use_btn.isEnabled()
    about = mw.about.text()
    assert "6 of 6 image(s) have its stains" in about and "1 run, 5 not run yet" in about
    assert "dapi, icp8" in about and "recap itself" in about
    keys = {mw.settings_table.item(i, 0).text(): i for i in range(mw.settings_table.rowCount())}
    assert "filters.min_focus" in keys and mw.settings_table.item(keys["filters.min_focus"], 2).text() == "this image"
    sha = common.STATE.sha
    own = ws.resolve(sha).cfg.model_copy(deep=True)
    own.filters.min_focus = 0.33
    ws.save_image_settings(sha, own)  # (settings are the image's own: 5.14)
    common.STATE.changed()
    mw.refresh()
    i = keys["filters.min_focus"]
    assert (mw.settings_table.item(i, 1).text(), mw.settings_table.item(i, 2).text()) == ("0.33", "this image")
    assert mw.training.method_id == "hsv1-nuclei" and not hasattr(mw, "tuning")
    mw.edit_settings()
    assert w.current_tab() == "masks" and w.masks_step.sub == "nuclei"  # (the settings of sub-step A)
    # analyses: one notebook each (marimo), opened from the menu; recap has no analysis window of its own
    w.fill_analyses_menu()
    acts = {a.text(): a for a in w.analyses_menu.actions() if a.text()}
    assert {"quantify", "icp8 signal", "vrc per nucleus", "npc neurons"} <= set(acts)
    assert not acts["icp8 signal"].font().italic() and acts["npc neurons"].font().italic()  # (no vimentin here)
    assert "needs vimentin" in acts["npc neurons"].toolTip() and "notebook" in acts["icp8 signal"].toolTip()
    from recap import notebook

    served, shown = [], []
    monkeypatch.setattr(notebook, "serve", lambda root, name=None, **k: served.append(name) or f"http://x/{name}")
    monkeypatch.setattr(notebook, "show", lambda url: shown.append(url) or True)
    acts["icp8 signal"].trigger()
    assert served == ["quantify-icp8_signal"] and shown == ["http://x/quantify-icp8_signal"]
    made = ws.root / "notebooks" / "quantify-icp8_signal.py"
    text = made.read_text(encoding="utf-8")
    assert "MODULE, ANALYSIS = 'quantify', 'icp8_signal'" in text and text.startswith("# recap notebook: the analysis")
    assert notebook.available(ws.root)["quantify-icp8_signal"] == "the analysis quantify / icp8_signal"
    assert w.show_analysis("quantify", "spots") is None and served[-1] == "quantify-spots"
    assert not hasattr(w, "analysis_windows") and not any(n.startswith("measure: ") for n in _visible(w))
    w.close()
    assert not mw.isVisible()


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
