"""Masks built from masks: nuclei first, then what is asked of each nucleus. The marker mask (e.g.
Vimentin) names each nucleus's cell type; nuclei that overlap keep their whole masks through
saving, measuring and the app."""

import numpy as np
import pandas as pd
import pytest
import tifffile

from conftest import make_synthetic
from helpers import make_ws, run_cli, runs


@pytest.fixture
def marker_dir(tmp_path):
    """A workspace image with a third channel: a marker around the two nuclei on the left."""
    d = tmp_path / "ws"
    d.mkdir()
    two = make_synthetic(0)
    yy, xx = np.mgrid[: two.shape[1], : two.shape[2]]
    marker = np.random.default_rng(1).normal(100, 10, two.shape[1:])
    for cy, cx in ((50, 50), (150, 60)):
        marker[(yy - cy) ** 2 + (xx - cx) ** 2 < 30**2] += 2000
    tifffile.imwrite(d / "img1.tif", np.concatenate([two, marker[None].astype(np.float32)]), photometric="minisblack")
    make_ws(d)
    assert run_cli("settings", "set", "input.neuron_channel=2", "-w", d).exit_code == 0
    return d


def test_marker_mask_names_cell_types_and_stages_are_counted_per_type(marker_dir):
    from recap.config import MeasurementConfig
    from recap.measure import cell_type_columns, find_marker_mask

    meas = MeasurementConfig()
    marker = np.zeros((60, 60))
    marker[5:30, 5:30] = 1000
    mask = find_marker_mask(marker, meas)
    assert 500 < mask.sum() < 800 and mask[15, 15] and not mask[45, 45]
    marker[50:53, 50:53] = 1000  # a speck: dropped (marker_min_area)
    assert not find_marker_mask(marker, meas)[51, 51]
    assert find_marker_mask(marker, meas.model_copy(update={"marker_level": 1.0, "marker_sigma": 0})).sum() == 0
    labels = np.zeros((60, 60), np.int32)
    labels[10:22, 10:22], labels[40:52, 40:52] = 1, 2
    t = cell_type_columns(pd.DataFrame({"label": [1, 2]}), labels, mask, meas)
    assert t.marker_pos.tolist() == [True, False] and t.cell_type.tolist() == ["NPC", "neuron"]
    assert t.marker_fraction.iloc[0] > 0.9 and t.marker_fraction.iloc[1] == 0
    # a run: the marker mask is saved, each nucleus has its cell type, the summary counts stages per type
    assert run_cli("run", marker_dir).exit_code == 0
    run = runs(marker_dir)[-1]
    saved = next(marker_dir.rglob("img1_marker.tif"))
    assert tifffile.imread(saved).max() == 1
    table = pd.read_csv(next(marker_dir.rglob("img1_nuclei.csv")))
    assert {"cell_type", "marker_pos", "marker_fraction", "dapi_mean_raw", "icp8_mean_raw", "overlap_area"} <= set(
        table.columns
    )
    left = table[table.x < 80]
    assert len(left) == 2 and set(left.cell_type) == {"NPC"} and set(table[table.x > 80].cell_type) == {"neuron"}
    assert (table.overlap_area == 0).all() and np.allclose(table.dapi_mean, table.dapi_mean_raw)
    s = pd.read_csv(next(run.glob("image_summary_*.csv"))).iloc[0]
    assert (s.n_marker_pos, s.n_marker_neg, s.n_overlapping) == (2, len(table) - 2, 0)
    assert s.n_marker_pos_free + s.n_marker_pos_early + s.n_marker_pos_mid + s.n_marker_pos_late == 2
    assert s.n_marker_neg_mid + s.n_marker_neg_late + s.n_marker_neg_early == int(table.icp8_pos.sum())


def test_stardist_shapes_that_overlap_keep_their_hidden_parts():
    from recap import overlap
    from recap.config import SegmentationConfig
    from recap.segment import stardist_under

    assert SegmentationConfig().allow_overlap is False
    lab = np.zeros((40, 60), np.int32)
    lab[5:25, 5:25] = 1
    lab[10:30, 20:45] = 2  # (StarDist's label image gave the shared pixels to nucleus 2)
    square = lambda y0, x0, y1, x1: np.array([[y0, y0, y1, y1], [x0, x1, x1, x0]], float)  # noqa: E731
    under = stardist_under(lab, {"coord": np.stack([square(5, 5, 24, 24), square(10, 20, 29, 44)])})
    assert under.shape == (1, 40, 60) and set(np.unique(under)) == {0, 1}
    assert (under[0] == 1).sum() == 15 * 5 and overlap.full_mask(lab, under, 1).sum() == 400
    assert len(stardist_under(lab, {"coord": np.zeros((0, 2, 4))})) == 0


def test_the_app_saves_overlapping_nuclei_and_the_marker_mask(marker_dir, monkeypatch):
    pytest.importorskip("qtpy")
    from qtpy import QtWidgets

    from recap import overlap
    from recap.corrected import marker_file, mask_and_table
    from recap.gui import common, messages
    from recap.gui.app import MARKER_LAYER, UNDER_PREFIX
    from recap.gui.window import RecapWindow
    from recap.io import load_channels

    assert run_cli("run", marker_dir).exit_code == 0
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(common, "STATE", common.SharedState())
    monkeypatch.setattr(common, "run_in_background", lambda fn, done, err, bridge=None: done(fn()))
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: "ana")
    monkeypatch.setattr(messages, "question", lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes)
    w = RecapWindow()
    w.app = app  # (a QApplication freed with this frame would take the window with it)
    try:
        w.images.open_folder(marker_dir)
        ws = common.STATE.workspace
        sha = ws.status()[0]["sha256"]
        ws.confirm_channels([sha], "ana")
        w.images.open_image(sha)
        w.show_tab("masks")
        o = w.outlines
        marker = o.marker_layer()
        assert (
            marker is not None and marker.name == MARKER_LAYER and not marker.visible
        )  # there, hidden until asked for
        m = w.masks_step
        assert m.state == {"nuclei": "todo", "icp8": "locked", "vrc": "locked", "marker": "locked"}
        assert o.rows["Marker"].isHidden()
        assert MARKER_LAYER in w.view.extra_boxes and o.edit.marker is not None
        n0, lab = o.edit.n_nuclei, o.edit.label_at(50, 50)
        assert lab and o.under_layers() == []
        box = lambda y0, x0, y1, x1: [(y0, x0), (y0, x1), (y1, x1), (y1, x0)]  # noqa: E731
        o.set_tool("draw")
        o.finish((45, 45), box(44, 44, 56, 56), True)  # a nucleus inside the one at (50, 50)
        assert o.edit.n_nuclei == n0 + 1 and o.edit.label_at(50, 50) != lab and o.edit.full(lab)[50, 50]
        assert (
            len(o.under_layers()) == 1
            and o.under_layers()[0].name == UNDER_PREFIX + "1"
            and "overlapping" in (o.state.text())
        )
        o.overlap_box.setChecked(False)  # Draw fills empty space only
        o.finish((45, 45), box(44, 44, 56, 56), True)
        assert o.edit.n_nuclei == n0 + 1
        o.overlap_box.setChecked(True)
        # the marker mask is made from... the marker channel, and read on the nuclei: it waits for them
        m.buttons["marker"].click()
        assert m.sub == "nuclei"
        m.accept()
        assert m.state == {"nuclei": "done", "icp8": "todo", "vrc": "todo", "marker": "todo"}
        m.buttons["marker"].click()  # (B, C and D in any order)
        assert m.sub == "marker" and not o.rows["Marker"].isHidden() and o.rows["Nuclei"].isHidden()
        assert m.buttons["marker"].text() == "D Vimentin" or m.buttons["marker"].text().startswith("D ")
        assert o.approve_btn.text().endswith("mask") and m.find_btn.text() == "Find the mask with these settings"
        assert {n for n, b in w.guided.groups.items() if not b.isHidden()} == {"Marker mask"}
        before = int(o.edit.marker.sum())
        o.set_tool("draw_marker")
        o.finish((100, 250), box(90, 240, 110, 260), True)
        assert int(o.edit.marker.sum()) > before and marker.visible and o.unsaved()
        o.set_tool("erase_marker")
        o.finish((100, 250), box(95, 245, 105, 255), True)
        o.set_tool("delete_marker")
        o.finish((92, 242), [(92, 242)], False)
        assert int(o.edit.marker.sum()) == before
        o.set_tool("draw_marker")
        o.finish((100, 250), box(90, 240, 110, 260), True)
        assert o.save(approve=True) and not o.unsaved()
        path = ws.corrected_mask(sha)["path"]
        assert overlap.sidecar(path).is_file() and marker_file(path).is_file()
        labels, table, _, _ = mask_and_table(ws, sha, load_channels(ws.image_path(sha)), ws.resolve(sha).cfg)
        t = table.set_index("label")
        inner = int(labels[50, 50])
        assert len(table) == n0 + 1 and t.overlap_area[inner] > 100 and t.overlap_area[lab] == t.overlap_area[inner]
        assert t.area[lab] == o.edit.full(lab).sum() and t.dapi_mean_raw[lab] > t.dapi_mean[lab]
        assert set(t.cell_type[[lab, inner]]) == {"NPC"}
        from recap import stats

        vals = {s["key"]: s["values"] for s in stats.image_statistics(ws, sha)["sources"]}
        assert vals["corrected"]["overlapping"] == 2 and vals["corrected"]["marker_pos"] >= 3
        assert "NPC nuclei" in set(stats.table(ws, sha).measure) and "neuron: mid" in "".join(
            stats.table(ws, sha).measure
        )
        w.images.open_image(sha)  # opened again: the overlap and the corrected marker mask are back
        w.show_tab("masks")
        assert len(w.outlines.under_layers()) == 1 and w.outlines.edit.n_nuclei == n0 + 1
        assert int(w.outlines.edit.marker.sum()) > before
    finally:
        w.close()
