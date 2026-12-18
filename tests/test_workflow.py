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
    masks = workflow.steps(row)[2]
    assert masks.key == "masks" and masks.state == "todo" and "draft" in masks.hint
    assert workflow.steps(row)[3].state == "locked" and workflow.progress(row) == "masks"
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
    st = stats.image_statistics(ws, sha)
    assert [s["key"] for s in st["sources"]] == ["automatic", "draft"]  # (the two there are: no manual counts)
    assert [s["used"] for s in st["sources"]] == [True, False] and [s["short"] for s in st["sources"]] == [
        "automatic",
        "draft",
    ]
    draft = st["sources"][1]
    assert draft["values"]["nuclei"] == 3 and draft["values"]["icp8_pos"] == 0 and "draft" in draft["label"]
    assert st["notes"][0].endswith("vs automatic: -1 nuclei (-25.0%), % ICP8+ 25.0 -> 0.0 (-25.0 points)")
    ws.approve(sha, by="leo")
    st = stats.image_statistics(ws, sha)
    assert [s["key"] for s in st["sources"]] == ["automatic", "corrected"]
    assert [s["used"] for s in st["sources"]] == [False, True] and st["in_use"] == "corrected"
    t = stats.table(ws, sha)
    assert list(t.columns)[0] == "measure" and len(t.columns) == 3 and t.iloc[0, 1] == 4 and t.iloc[0, 2] == 3


def test_vrcs_one_per_nucleus_found_saved_and_drawn(synth_dir):
    """A VRC is the dominant connected piece of ICP8+ pixels in a nucleus; a person's VRC mask decides outright."""
    from recap.config import MeasurementConfig
    from recap.corrected import vrc_mask
    from recap.io import load_channels
    from recap.levels import settings_hash
    from recap.measure import find_vrcs, vrc_columns, vrc_piece

    meas = MeasurementConfig()
    nucleus = np.ones((30, 30), bool)
    bright = np.zeros((30, 30), bool)
    bright[4:16, 4:16] = True  # one solid domain of 144 px in a nucleus of 900: a VRC
    assert vrc_piece(bright, nucleus, meas).sum() == 144
    assert vrc_piece(bright, np.ones((30, 30), bool) & ~bright | bright, meas) is not None
    big = np.ones((60, 60), bool)
    small = np.zeros((60, 60), bool)
    small[4:16, 4:16] = True
    assert vrc_piece(small, big, meas) is None  # (too small a share of the nucleus)
    dots = np.zeros((30, 30), bool)
    for y, x in ((2, 2), (2, 12), (12, 2), (12, 12), (22, 22)):
        dots[y : y + 6, x : x + 6] = True  # five puncta of 36 px: none dominates
    assert (
        vrc_piece(dots, nucleus, meas) is None
        and vrc_piece(np.zeros((5, 5), bool), np.ones((5, 5), bool), meas) is None
    )
    holed = bright.copy()
    holed[9:11, 9:11] = False  # a hole in the domain is part of the compartment
    assert vrc_piece(holed, nucleus, meas).sum() == 144
    labels = np.zeros((30, 60), np.int32)
    labels[:, :30], labels[:, 30:] = 1, 2
    icp8 = np.zeros((30, 60), np.float32)
    icp8[4:18, 4:18] = 1.0  # a compartment in nucleus 1; in nucleus 2 only specks
    icp8[5:7, 40:42] = icp8[15:17, 50:52] = 1.0
    found = find_vrcs(labels, icp8, meas)
    assert set(np.unique(found)) == {0, 1} and 100 < (found == 1).sum() < 260  # (smoothed: about the domain)
    t = vrc_columns(pd.DataFrame({"label": [1, 2]}), found)
    assert t.has_vrc.tolist() == [True, False] and t.vrc_area.tolist() == [int((found == 1).sum()), 0]
    # a run saves the VRC mask and the columns; results from before stay up to date
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = nd.find_workspace(str(synth_dir))
    row = _rows(ws)["img1.tif"]
    sha = row["sha256"]
    cfg = ws.resolve(sha).cfg
    assert settings_hash(cfg) == settings_hash(cfg.model_copy(deep=True))
    changed = cfg.model_copy(update={"measurement": cfg.measurement.model_copy(update={"vrc_min_fraction": 0.5})})
    assert settings_hash(changed) == settings_hash(cfg)  # (how the VRC mask is found is no part of a fingerprint)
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


def test_stages_of_a_nucleus_from_puncta_and_vrcs():
    """ICP8 free; early = ICP8+ without a VRC (puncta, counted); mid = one to a few VRCs; late = a VRC
    that fills the nucleus. Mid and late are active replication. ICP8+ is one threshold on the
    nucleus's mean ICP8 (5.18): a nucleus with only small puncta has a low mean, so the threshold
    decides whether it is early or ICP8 free."""
    from recap import stats
    from recap.config import MeasurementConfig
    from recap.measure import EARLY, FREE, LATE, MID, find_vrcs, measure_nuclei, vrc_columns, with_stage

    meas = MeasurementConfig(icp8_min_mean=0.05)
    labels = np.zeros((40, 160), np.int32)
    for k in range(4):
        labels[4:36, 4 + 40 * k : 36 + 40 * k] = k + 1  # four nuclei of 32 x 32
    icp8 = np.zeros(labels.shape, np.float32)
    yy, xx = np.mgrid[: labels.shape[0], : labels.shape[1]]
    for y in (9, 16, 23, 30):  # nucleus 2: twelve small puncta
        for x in (51, 60, 69):
            icp8 += np.exp(-((yy - y) ** 2 + (xx - x) ** 2) / (2 * 1.2**2)).astype(np.float32)
    icp8[8:18, 88:98] = icp8[22:32, 100:110] = 1.0  # nucleus 3: two compartments
    icp8[6:34, 126:154] = 1.0  # nucleus 4: filled
    dapi = np.where(labels > 0, 0.5, 0.0).astype(np.float32)
    t = measure_nuclei(labels, dapi, icp8 * 1000, icp8, meas)
    assert t.icp8_puncta.tolist()[:2] == [0, 12] and t.icp8_pos.tolist() == [False, True, True, True]
    assert 0.05 < t.icp8_mean_norm.iloc[1] < 0.12 < t.icp8_mean_norm.iloc[2]  # (twelve puncta: a low mean)
    strict = measure_nuclei(labels, dapi, icp8 * 1000, icp8, MeasurementConfig())  # (the default, 0.12)
    assert strict.icp8_pos.tolist() == [False, False, True, True] and strict.icp8_puncta.iloc[1] == 12
    from recap.measure import call_icp8

    assert call_icp8(strict, meas).icp8_pos.tolist() == [False, True, True, True]  # (the call made again)
    assert t.icp8_mean.iloc[0] < 1e-6 and t.icp8_mean.iloc[3] > t.icp8_mean.iloc[2] > t.icp8_mean.iloc[1] > 0
    t = vrc_columns(t, find_vrcs(labels, icp8, meas), meas)
    assert t.stage.tolist() == [FREE, EARLY, MID, LATE]
    assert t.vrc_objects.tolist() == [0, 0, 2, 1] and t.has_vrc.tolist() == [False, False, True, True]
    assert t.vrc_fraction.iloc[3] > meas.late_fraction > t.vrc_fraction.iloc[2] > 0
    s = stats.of_table(t)
    assert (s["stage_free"], s["stage_early"], s["stage_mid"], s["stage_late"], s["active"]) == (1, 1, 1, 1, 2)
    assert s["pct_active"] == 50.0 and s["puncta_early_median"] == 12 and s["vrc_mid_mean"] == 2
    assert s["icp8_mean_median"] > 0
    # a person's VRC decides: drawn into the ICP8 free nucleus, it is ICP8+ and mid
    drawn = np.zeros_like(labels)
    drawn[10:20, 10:20] = 1
    assert vrc_columns(t.drop(columns="stage"), drawn, meas).stage.tolist()[0] == MID
    # a table from before 5.12 gets its stage from the columns it has
    old = t[["label", "area", "icp8_pos", "has_vrc", "vrc_area"]]
    assert with_stage(old).stage.tolist() == [FREE, EARLY, MID, LATE]
