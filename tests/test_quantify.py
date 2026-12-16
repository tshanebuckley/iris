"""recap.quantify (spots, colocalization, localization) on images whose answers are known, and the
built-in quantify module in a workspace."""

import json

import numpy as np
import pandas as pd
import pytest
import yaml

from helpers import img, make_ws, run_cli
from recap import quantify as q
from recap.errors import RecapError

H = W = 200
YY, XX = np.mgrid[:H, :W]


def nuclei2():
    lab = np.zeros((H, W), np.int32)
    lab[(YY - 60) ** 2 + (XX - 60) ** 2 < 25**2] = 1
    lab[(YY - 140) ** 2 + (XX - 140) ** 2 < 25**2] = 2
    return lab


def spot(img, y, x, amp=100.0, s=1.5):
    img += amp * np.exp(-((YY - y) ** 2 + (XX - x) ** 2) / (2 * s * s))


PTS1 = [(50, 50), (60, 70), (70, 55), (55, 62), (68, 68)]
PTS2 = [(130, 140), (150, 145), (140, 130)]


def test_spots_are_found_and_counted_per_nucleus():
    rng = np.random.default_rng(1)
    image = rng.normal(10, 1, (H, W))
    for p in PTS1 + PTS2:
        spot(image, *p)
    lab = nuclei2()
    found = q.detect_spots(image, lab)
    assert len(found) == 8 and set(found.label) == {1, 2}
    counts = q.count_spots(found, lab).set_index("label")
    assert counts.n_spots.to_dict() == {1: 5, 2: 3}
    assert q.count_spots(q.detect_spots(rng.normal(10, 1, (H, W)), lab), lab).n_spots.sum() <= 1  # noise only
    pos = q.spot_positions(found, lab, pixel_size=0.2)
    assert (pos.edge_distance_px < 0).all() and set(pos.nucleus) == {1, 2} and "edge_distance_um" in pos


def test_pixel_colocalization_correlated_independent_and_significance():
    rng = np.random.default_rng(2)
    lab = nuclei2()
    a = rng.gamma(2, 10, (H, W))
    b = a + rng.normal(0, 2, (H, W))
    b[lab == 2] = rng.gamma(2, 10, int((lab == 2).sum()))  # nucleus 2: unrelated
    t = q.pixel_colocalization(a, b, lab, randomizations=40).set_index("label")
    assert t.loc[1, "pearson"] > 0.98 and t.loc[1, "manders_m1"] > 0.95 and t.loc[1, "costes_p"] < 0.05
    assert abs(t.loc[2, "pearson"]) < 0.1 and t.loc[2, "costes_p"] > 0.05
    assert -0.5 <= t.loc[2, "li_icq"] <= 0.5 and t.loc[1, "li_icq"] > 0.4
    fixed = q.pixel_colocalization(a, b, lab, thresholds=(1e9, 1e9)).set_index("label")
    assert np.isnan(fixed.loc[1, "manders_m1"])  # (nothing above the thresholds)
    with pytest.raises(RecapError, match="same shape"):
        q.pixel_colocalization(a, b[:10], lab)


def test_costes_threshold_separates_signal_from_background():
    rng = np.random.default_rng(3)
    a = np.concatenate([rng.normal(10, 2, 3000), rng.normal(200, 20, 500)])  # background, then signal
    b = np.concatenate([rng.normal(10, 2, 3000), a[3000:] * 0.8 + rng.normal(0, 5, 500)])
    ta, tb = q.costes_threshold(a, b)
    assert 15 < ta < 150 and 10 < tb < 130  # between the background and the signal


def test_object_colocalization_against_random_placement():
    lab = nuclei2()
    A, B = np.zeros((H, W)), np.zeros((H, W))
    for p in PTS1:
        spot(A, *p)
    for p in PTS1[:3]:
        spot(B, p[0] + 1, p[1])  # 3 of the 5, one pixel off
    spot(B, 75, 45)  # and one alone
    oa = q.segment_objects(A, lab, method="spots", k=3)
    ob = q.segment_objects(B, lab, method="spots", k=3)
    objs, cells = q.object_colocalization(oa, ob, lab, max_distance_px=2, randomizations=100)
    c = cells.set_index("label")
    assert (c.loc[1, "n_a"], c.loc[1, "n_b"], c.loc[1, "n_a_colocalized"]) == (5, 4, 3)
    assert c.loc[1, "fraction_colocalized"] == 0.6
    assert c.loc[1, "expected_fraction"] < 0.2 and c.loc[1, "p_value"] < 0.05
    assert c.loc[2, "n_a"] == 0 and np.isnan(c.loc[2, "fraction_colocalized"])
    assert len(objs) == 5 and objs.colocalized.sum() == 3


def test_localization_and_radial_profile():
    lab = nuclei2()
    cells = q.regions(lab, "cell", ring_px=8)
    assert (cells[lab > 0] == lab[lab > 0]).all() and (cells > 0).sum() > (lab > 0).sum()
    cyto = q.regions(lab, "cytoplasm", ring_px=8)
    assert not (cyto[lab > 0]).any()
    sig = np.where(lab > 0, 200.0, np.where(cells > 0, 100.0, 5.0))
    bg = q.background(sig, cells)
    assert bg == 5.0
    t = q.localization(sig, lab, cells, bg=bg).set_index("label")
    assert t.nc_ratio.round(3).tolist() == [round(195 / 95, 3)] * 2
    rp = q.radial_profile(sig, lab, cells, bin_px=2)
    one = rp[rp.label == 1].set_index("distance_px")["mean"]
    assert one[one.index < 0].eq(200).all() and one[one.index > 0].eq(100).all()
    # cells kept inside a cell stain's foreground
    stain = np.where((XX < 60), 50.0, 0.0)
    limited = q.regions(lab, "cell", ring_px=8, cell_channel=stain)
    assert (limited[(lab == 0) & (XX >= 60)] == 0).all()
    with pytest.raises(RecapError, match="region"):
        q.regions(lab, "everywhere")


def _workspace(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    return synth_dir


def test_quantify_module_in_a_workspace(synth_dir):
    root = _workspace(synth_dir)
    one = img(root, "img1.tif")
    res = run_cli("modules", "run", "quantify", "localization", one, "-w", root, "--param", "channel=icp8")
    assert res.exit_code == 0, res.output
    assert "median_nc_ratio" in res.output
    out = next((root / "processed").rglob("modules/quantify/*/localization.json"))
    rec = json.loads(out.read_text(encoding="utf-8"))
    assert rec["numbers"]["cells"] == 4 and (out.parent / "localization.csv").is_file()
    table = pd.read_csv(out.parent / "localization.csv")
    assert len(table) == 4 and table.nc_ratio.max() > 3  # the infected nucleus: ICP8 fills it
    res = run_cli("modules", "run", "quantify", "colocalization", one, "-w", root,
                  "--param", "channel_a=icp8", "--param", "channel_b=dapi")  # fmt: skip
    assert res.exit_code == 0 and "median_pearson" in res.output
    res = run_cli("modules", "run", "quantify", "spots", one, "-w", root, "--param", "channel=9")
    assert res.exit_code != 0 or "channel" in res.output.lower()  # (no channel 9: a plain message)


def test_workspaces_from_before_get_the_quantify_module(synth_dir):
    from recap.modules.manager import ModuleManager

    root = _workspace(synth_dir)
    ModuleManager(root).ensure_files()
    (root / "recap-modules.yaml").write_text("pipeline: hsv1-nuclei\nmodules:\n  hsv1-nuclei: {builtin: true}\n",
                                             encoding="utf-8")  # fmt: skip
    lock = yaml.safe_load((root / "recap-modules.lock").read_text(encoding="utf-8"))
    lock["modules"].pop("quantify")
    (root / "recap-modules.lock").write_text(yaml.safe_dump(lock), encoding="utf-8")  # (as 5.6 wrote them)
    mm = ModuleManager(root)
    assert "quantify" in mm.spec().modules and mm.check_current().modules["quantify"].source == "built in"
    with pytest.raises(RecapError, match="part of recap"):
        mm.remove("quantify")
    assert run_cli("modules", "run", "quantify", "spots", img(root, "img2.tif"), "-w", root).exit_code == 0


def _two_nuclei():
    """A ICP8+ nucleus (signal 100, with a halo that fades over 20 px) and an ICP8- one (signal 10)."""
    labels = np.zeros((200, 200), int)
    yy, xx = np.mgrid[:200, :200]
    labels[(yy - 50) ** 2 + (xx - 50) ** 2 <= 15**2] = 1
    labels[(yy - 150) ** 2 + (xx - 150) ** 2 <= 15**2] = 2
    d = np.hypot(yy - 50, xx - 50) - 15
    sig = np.where(d <= 0, 100.0, np.clip(40 * (1 - d / 20), 0, None))
    sig[labels == 2] = 10.0
    table = pd.DataFrame({"label": [1, 2], "icp8_pos": [True, False]})
    return labels, sig, table


def test_signal_across_the_image_known_answers():
    labels, sig, table = _two_nuclei()
    vrc = q.vrc_status(labels, table)
    assert vrc == {1: True, 2: False}
    assert q.vrc_status(labels, table, {2: True}) == {1: True, 2: True}  # (a person's mark wins)
    per = q.signal_per_nucleus(sig, labels, vrc).set_index("label")
    assert per.loc[1, "mean"] == pytest.approx(100) and per.loc[2, "mean"] == pytest.approx(10)
    assert per.loc[1, "integrated"] == pytest.approx(100 * per.loc[1, "area_px"]) and per.loc[1, "icp8_pos"]
    s = q.signal_summary(sig, labels, vrc, threshold=50)
    inside = 100 * (labels == 1).sum() + 10 * (labels == 2).sum()
    assert s["total"] == pytest.approx(sig.sum()) and s["fraction_in_nuclei"] == pytest.approx(inside / sig.sum())
    assert s["positive_area_fraction"] == pytest.approx((labels == 1).mean())  # (only the ICP8+ nucleus is > 50)
    assert s["fraction_positive_area_in_nuclei"] == 1.0
    assert s["mean_icp8_pos_nuclei"] == pytest.approx(100) and s["mean_icp8_neg_nuclei"] == pytest.approx(10)
    m = q.signal_map(sig, labels, vrc, tile_px=100, threshold=50)
    assert len(m) == 4 and m.loc[(m.row == 0) & (m.col == 0), "icp8_pos_nuclei"].item() == 1
    assert m.loc[(m.row == 1) & (m.col == 1), "nuclei"].item() == 1 and m["mean"].idxmax() == 0
    prof = q.signal_around(sig, labels, vrc, bin_px=5, max_px=60)
    assert prof["mean"].iloc[0] == pytest.approx(100) and prof["mean"].is_monotonic_decreasing
    assert 5 <= q.falloff_px(prof) <= 15  # (40 at the edge, gone by 20 px)
    assert q.signal_around(sig, labels, {1: False, 2: False}).empty


def test_icp8_analyses_in_a_workspace(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    for analysis in ("icp8_signal", "icp8_map", "icp8_around_infected"):
        res = run_cli("modules", "run", "quantify", analysis, img(synth_dir, "img1.tif"), "-w", synth_dir)
        assert res.exit_code == 0, res.output
    folder = next(synth_dir.rglob("modules/quantify/*/icp8_signal.json")).parent
    rec = json.loads((folder / "icp8_signal.json").read_text())
    assert rec["numbers"]["nuclei"] == 4 and rec["numbers"]["icp8_pos_nuclei"] == 1
    assert rec["numbers"]["mean_icp8_pos_nuclei"] > rec["numbers"]["mean_icp8_neg_nuclei"]
    assert len(pd.read_csv(folder / "icp8_signal.csv")) == 4 and len(pd.read_csv(folder / "icp8_map.csv")) > 1


def test_built_in_modules_follow_recap_within_their_major_version(synth_dir):
    from recap.modules.manager import ModuleManager
    from recap.modules.spec import read_lock, write_lock

    make_ws(synth_dir)
    mm = ModuleManager(synth_dir)
    mm.lock()
    current = read_lock(synth_dir).modules["quantify"].version
    lk = read_lock(synth_dir)
    lk.modules["quantify"].version, lk.modules["quantify"].hash = "1.0.0", "old"  # (a workspace from 5.7.0-rc)
    write_lock(synth_dir, lk)
    assert "icp8_signal" in mm.load_all()["quantify"].module.analyses  # (no `recap modules lock --update`)
    assert read_lock(synth_dir).modules["quantify"].version == current
    lk = read_lock(synth_dir)
    lk.modules["quantify"].version = "0.9.0"  # (another MAJOR version: results can differ)
    write_lock(synth_dir, lk)
    with pytest.raises(RecapError, match="lock --update quantify"):
        mm.load_all()


def test_surround_tells_a_ring_of_marker_from_a_speck():
    yy, xx = np.mgrid[:120, :120]
    nuclei = np.zeros((120, 120), np.int32)
    marker = np.random.default_rng(0).normal(5, 1, (120, 120))
    for lb, (cy, cx) in {1: (30, 30), 2: (30, 90), 3: (90, 60)}.items():
        r = np.hypot(yy - cy, xx - cx)
        nuclei[r < 12] = lb
    marker[(np.hypot(yy - 30, xx - 30) >= 12) & (np.hypot(yy - 30, xx - 30) < 20)] += 100  # all round 1
    right = (np.hypot(yy - 30, xx - 90) >= 12) & (np.hypot(yy - 30, xx - 90) < 20) & (xx > 90)
    marker[right] += 100  # half way round 2
    marker[np.hypot(yy - 90, xx - 75) < 3] += 150  # a speck beside 3
    t, thr = q.surround(marker, nuclei, ring_px=5)
    s = t.set_index("label")["surround"]
    assert s[1] == 1.0 and 0.4 <= s[2] <= 0.6 and s[3] < 0.2 and 5 < thr < 105
    typed = q.cell_types(t, {1: True, 2: False}, min_surround=0.4)
    assert list(typed.cell_type) == ["NPC", "NPC", "neuron"] and list(typed.group)[2] == "neuron (no ICP8 call)"
    n = q.cell_type_counts(typed)
    assert (n["npc_icp8_pos"], n["npc_icp8_neg"], n["neuron"], n["no_icp8_call"]) == (1, 1, 1, 1)
    assert q.signal_threshold(marker, "40") == 40.0
    with pytest.raises(RecapError, match="otsu, triangle or a number"):
        q.signal_threshold(marker, "li")


def test_npc_neurons_is_added_from_recap_and_counts_in_a_workspace(synth_dir):
    from recap import notebook_data as nd
    from recap.modules.manager import ModuleManager

    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    res = run_cli("modules", "add", "builtin:npc-neurons", "-w", synth_dir)
    assert res.exit_code == 0 and "Added npc-neurons" in res.output, res.output
    assert "npc-neurons" in ModuleManager(synth_dir).spec().modules
    with pytest.raises(RecapError, match="no built-in module 'nope'.*npc-neurons"):
        ModuleManager(synth_dir).add("builtin:nope")
    # (the synthetic images have no marker channel: ICP8, channel 1, stands in for it)
    res = run_cli("modules", "run", "npc-neurons", "npc_neurons", img(synth_dir, "img1.tif"), "-w", synth_dir,
                  "--param", "channel=1")  # fmt: skip
    assert res.exit_code == 0, res.output
    rec = json.loads(next(synth_dir.rglob("modules/npc-neurons/*/npc_neurons.json")).read_text())["numbers"]
    assert rec["nuclei"] == 4 and rec["npc"] + rec["neuron"] == 4
    assert rec["npc_icp8_pos"] + rec["neuron_icp8_pos"] == 1 and rec["no_icp8_call"] == 0
    ws = nd.find_workspace(str(synth_dir))
    numbers, rows = nd.load_analysis(ws, "npc-neurons", "npc_neurons")
    assert len(numbers) == 1 and set(rows.group) <= {"NPC ICP8+", "NPC ICP8-", "neuron ICP8+", "neuron ICP8-"}
    ctx = nd.image_context(ws, "img1.tif")
    out = nd.run_live(ctx, "npc-neurons", "npc_neurons", {"channel": "1"}, ws=ws)
    lay = nd.group_overlay(ctx, out.table)  # (the Measure tab draws a layer per group)
    assert sum(int((m > 0).any()) for _, m in lay["masks"]) == len(set(out.table.group))
    assert nd.group_overlay(ctx, pd.DataFrame({"label": [1]}))["masks"] == []
    run_cli("modules", "remove", "npc-neurons", "-w", synth_dir)
    assert "npc-neurons" not in ModuleManager(synth_dir).spec().modules


def _compartment_image():
    """Three nuclei: one with a big ICP8 compartment (a VRC), one with four small puncta, one with
    no ICP8 at all. Background 5, signal 200."""
    yy, xx = np.mgrid[:200, :200]
    nuclei = np.zeros((200, 200), np.int32)
    sig = np.full((200, 200), 5.0)
    for k, (cy, cx) in enumerate([(50, 50), (50, 150), (150, 50)], start=1):
        nuclei[(yy - cy) ** 2 + (xx - cx) ** 2 < 30**2] = k
    sig[(yy - 50) ** 2 + (xx - 50) ** 2 < 20**2] = 200  # nucleus 1: one compartment
    for py, px in [(40, 140), (55, 160), (60, 145), (45, 155)]:  # nucleus 2: four puncta
        sig[(yy - py) ** 2 + (xx - px) ** 2 < 4**2] = 200
    return sig, nuclei


def test_icp8_compartments_tell_a_vrc_from_puncta():
    sig, nuclei = _compartment_image()
    t = q.vrc_compartments(sig, nuclei, {1: True, 2: True, 3: False}, bg=5.0, threshold=50, pixel_size=0.2)
    assert list(t.cell_id) == [1, 2, 3] and list(t.label) == [1, 2, 3]  # a number per cell, in label order
    assert list(t.pattern) == ["vrc", "puncta", "none"]
    one, two, three = (t.iloc[i] for i in range(3))
    assert one.compartments == 1 and 1200 < one.compartment_area_px < 1300  # pi * 20^2
    assert one.largest_compartment_px == one.compartment_area_px and one.largest_of_compartments == 1.0
    assert two.compartments == 4 and two.compartment_area_px < one.compartment_area_px / 5
    assert three.compartments == 0 and three.compartment_area_px == 0 and not three.icp8_pos
    assert round(one.area_um2, 1) == round(one.area_px * 0.04, 1)  # micrometres where the pixel size is known
    assert one.signal_mean > two.signal_mean > three.signal_mean  # (background subtracted)
    assert round(three.signal_mean, 3) == 0.0
    n = q.compartment_summary(t, 50)
    assert (n["vrc_nuclei"], n["puncta_nuclei"], n["none_nuclei"]) == (1, 1, 1)
    assert n["nuclei"] == 3 and n["icp8_pos_nuclei"] == 2 and n["threshold"] == 50
    assert n["median_compartments_when_puncta"] == 4 and n["pct_vrc"] == 33.33
    # the same pieces, as an image to draw
    pieces = q.compartments_image(sig - 5.0, nuclei, 50, min_area_px=6)
    assert pieces.max() == 5 and int((pieces > 0).sum()) == int(t.compartment_area_px.sum())
    # a nucleus whose signal is scattered but covers little is puncta; raising vrc_fraction makes
    # the big one puncta too (the lab can tune where the line is)
    strict = q.vrc_compartments(sig, nuclei, bg=5.0, threshold=50, vrc_fraction=0.9)
    assert list(strict.pattern) == ["puncta", "puncta", "none"]


def test_vrc_per_nucleus_in_a_workspace(synth_dir):
    """The analysis saves one row per nucleus, with recap's own ICP8-positive level by default."""
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    one = img(synth_dir, "img1.tif")
    res = run_cli("modules", "run", "quantify", "vrc_per_nucleus", one, "-w", synth_dir)
    assert res.exit_code == 0, res.output
    folder = next(synth_dir.rglob("modules/quantify/*/vrc_per_nucleus.json")).parent
    rec = json.loads((folder / "vrc_per_nucleus.json").read_text())
    assert rec["numbers"]["nuclei"] == 4 and rec["numbers"]["icp8_pos_nuclei"] == 1
    assert rec["numbers"]["vrc_nuclei"] + rec["numbers"]["puncta_nuclei"] == 1  # the infected nucleus
    assert rec["numbers"]["none_nuclei"] == 3 and rec["numbers"]["threshold"] > 0
    t = pd.read_csv(folder / "vrc_per_nucleus.csv")
    assert list(t.cell_id) == [1, 2, 3, 4] and set(t.group) <= {"VRC", "puncta", "no ICP8"}
    infected = t[t.icp8_pos]
    assert len(infected) == 1 and infected.iloc[0].pattern in ("vrc", "puncta")
    assert infected.iloc[0].compartment_area_px > 0 and (t[~t.icp8_pos].compartment_area_px == 0).all()
    out = run_cli("modules", "run", "quantify", "vrc_per_nucleus", one, "-w", synth_dir,
                  "--param", "threshold=otsu").output  # fmt: skip
    assert "nuclei=4" in out
