"""The data dictionary of recap's own tables: what every column of a counting run means.

    NUCLEI    the per-nucleus table (<image>_nuclei.csv, all_nuclei_<stamp>.csv)
    SUMMARY   the per-image table (image_summary_<stamp>.csv)

Every run writes them as data_dictionary_<stamp>.csv in its run folder (write), the app shows them
as tooltips on table headers, and the notebooks list them under each table. Analyses describe their
own tables (recap.modules.api: Col, columns=, numbers=); tests/test_dictionary.py fails when a
table has a column that is not described here.
"""

from __future__ import annotations

import csv
from pathlib import Path

from recap.modules.api import Col

_I = "intensity"
NUCLEI: dict[str, Col] = {
    "image": Col("image", "The image's file name."),
    "label": Col("nucleus label", "The nucleus's number in the image's mask (the value of its pixels)."),
    "y": Col("y", "Row of the nucleus's centre in the image (0 at the top).", "px"),
    "x": Col("x", "Column of the nucleus's centre in the image (0 at the left).", "px"),
    "area": Col("area", "Area of the nucleus.", "px2"),
    "solidity": Col("solidity", "Area divided by the area of its convex hull: 1 = no dents.", "0-1"),
    "dapi_integrated": Col("DAPI total", "Sum of the DAPI channel over the nucleus (raw values).", _I),
    "dapi_mean": Col("DAPI mean", "Mean of the DAPI channel over the nucleus (raw values).", _I),
    "icp8_integrated": Col("ICP8 total", "Sum of the ICP8 channel over the nucleus (raw values).", _I),
    "icp8_area_fraction": Col(
        "ICP8+ fraction",
        "Share of the nucleus's pixels whose normalised ICP8 is above measurement.vrc_threshold.",
        "0-1",
    ),  # fmt: skip
    "n_chromatin_fragments": Col(
        "chromatin fragments",
        "Separate bright DAPI pieces inside the nucleus (infected nuclei often show several, pushed to the edge).",
        "count",
    ),  # fmt: skip
    "icp8_mean_norm": Col(
        "ICP8 mean (0-1)",
        "Mean of the normalised ICP8 channel over the nucleus (0 = the image's dark level, 1 = its bright level: "
        "normalization.vrc_range). What the ICP8+ call is made from.",
        "0-1",
    ),  # fmt: skip
    "icp8_pos": Col(
        "ICP8+",
        "True if the nucleus is ICP8+: its `icp8_mean_norm` is at least measurement.icp8_min_mean, or a person "
        "set it (Masks, sub-step B), or it holds a VRC.",
    ),  # fmt: skip
    "has_vrc": Col(
        "VRC+",
        "True if the nucleus holds a VRC (replication compartment): a solid domain of bright ICP8 (smoothed by "
        "measurement.vrc_sigma, at or above measurement.vrc_level) that covers at least "
        "measurement.vrc_min_fraction of the nucleus; or a person drew one. Scattered puncta are ICP8+ without a VRC.",
    ),
    "vrc_area": Col("VRC area", "Area of the nucleus's VRCs together (0: none).", "px2"),
    "vrc_objects": Col("VRCs", "How many separate VRCs the nucleus holds (mid stage: about 1 to 4).", "count"),
    "vrc_fraction": Col("VRC share of nucleus", "The VRCs' area as a share of the nucleus's area.", "fraction"),
    "icp8_puncta": Col(
        "ICP8 puncta",
        "Small bright ICP8 spots in the nucleus (prereplicative sites): local maxima of band-passed ICP8 "
        "(measurement.puncta_sigma), measurement.puncta_contrast or more above their surroundings. Counted only.",
        "count",
    ),
    "icp8_mean": Col(
        "ICP8 intensity",
        "Mean ICP8 over the nucleus's pixels; where nuclei overlap, each gets an equal share of the signal there.",
        "intensity",
    ),
    "dapi_integrated_raw": Col(
        "DAPI sum, undivided", "Sum of DAPI in the nucleus, overlaps counted in full.", "intensity"
    ),
    "dapi_mean_raw": Col("DAPI mean, undivided", "Mean DAPI in the nucleus, overlaps counted in full.", "intensity"),
    "icp8_integrated_raw": Col(
        "ICP8 sum, undivided", "Sum of ICP8 in the nucleus, overlaps counted in full.", "intensity"
    ),
    "icp8_mean_raw": Col("ICP8 mean, undivided", "Mean ICP8 in the nucleus, overlaps counted in full.", "intensity"),
    "overlap_area": Col("overlap area", "Pixels of the nucleus that it shares with another nucleus (0: none).", "px2"),
    "marker_fraction": Col(
        "marker share",
        "Share of the nucleus and of a ring measurement.neuron_ring_px wide around it that lies in the marker mask.",
        "fraction",
    ),
    "marker_pos": Col(
        "marker-positive", "True if marker_fraction is at least measurement.marker_min_fraction (Vimentin: an NPC)."
    ),
    "cell_type": Col(
        "cell type",
        "measurement.marker_positive for a marker-positive nucleus (default NPC), else measurement.marker_negative "
        "(default neuron).",
    ),
    "dapi_rim_ratio": Col(
        "DAPI rim / core",
        "Mean DAPI in the nucleus's outer band over mean DAPI in its core: above 1 when chromatin is pushed to "
        "the edge, as late replication compartments do.",
        "ratio",
    ),
    "stage": Col(
        "stage",
        "ICP8 free (ICP8-, no infection seen); early (ICP8+ without a VRC: infected, not yet replicating, "
        "typically many puncta); mid (one to a few VRCs); late (a VRC filling at least measurement.late_fraction "
        "of the nucleus). Mid and late are active replication.",
    ),
    "neuron_ring_mean": Col(
        "marker ring mean",
        "Mean of the marker channel in a ring measurement.neuron_ring_px "
        "wide around the nucleus (only with a marker channel).",
        _I,
    ),  # fmt: skip
    "circularity": Col("circularity", "4 pi area / perimeter squared: 1 = a circle.", "0-1"),
    "focus_edge": Col("edge sharpness", "Mean intensity gradient along the nucleus's edge (blurred: low).", "a.u."),
    "focus_detail": Col("detail", "Fine texture inside the nucleus (blurred: low).", "a.u."),
    "focus_score": Col(
        "focus score",
        "Average of edge sharpness and detail, each divided by the image's median nucleus: 1 = typical for the image.",
        "ratio",
    ),  # fmt: skip
    "touches_border": Col("touches the border", "True if the nucleus touches the image edge or an excluded region."),
    "clip_missing": Col(
        "cut off",
        "Estimated share of the nucleus that is cut off by the border (mean of the two estimates below).",
        "0-1",
    ),  # fmt: skip
    "clip_missing_ellipse": Col(
        "cut off (ellipse)", "The estimate from an ellipse fitted to the uncut outline.", "0-1"
    ),  # fmt: skip
    "clip_missing_chord": Col(
        "cut off (chord)", "The estimate from the length of the cut edge, as a cut disc.", "0-1"
    ),  # fmt: skip
    "clip_fit_error": Col(
        "ellipse fit error", "How badly the ellipse fits the uncut outline (higher: less reliable).", "a.u."
    ),  # fmt: skip
    "clip_pred_area": Col(
        "predicted whole area", "The nucleus's area if it were not cut off (ellipse estimate).", "px2"
    ),  # fmt: skip
    "clip_chord_px": Col("cut length", "Length of the nucleus's edge along the border.", "px"),
    "excluded": Col("why excluded", "Why the nucleus was left out of the counts (excluded table only)."),
}
_RANGE = ("when each filter cutoff and the infection cutoff are moved a little (the qc settings): how sure the "
          "count is.")  # fmt: skip
SUMMARY: dict[str, Col] = {
    "image": Col("image", "The image's file name."),
    "counting_method": Col("counting method", "The counting method (module) that counted the image."),
    "n_nuclei": Col("nuclei", "Nuclei counted in the image.", "count"),
    "n_icp8_pos": Col("ICP8+ nuclei", "Nuclei called infected (ICP8+).", "count"),
    "n_icp8_neg": Col("ICP8- nuclei", "Nuclei called not infected (ICP8-).", "count"),
    "pct_icp8_pos": Col("% ICP8+", "ICP8+ nuclei as a percentage of all nuclei.", "%"),
    "n_vrc": Col("VRC+ nuclei", "Nuclei that hold a VRC (a replication compartment).", "count"),
    "pct_vrc": Col("% VRC+", "Nuclei with a VRC as a percentage of all nuclei.", "%"),
    "n_stage_free": Col("ICP8 free", "Nuclei without ICP8 (ICP8-).", "count"),
    "n_stage_early": Col("early", "ICP8+ nuclei without a VRC: infected, not yet replicating.", "count"),
    "n_stage_mid": Col("mid", "Nuclei with one to a few VRCs.", "count"),
    "n_stage_late": Col("late", "Nuclei whose VRC fills most of the nucleus.", "count"),
    "n_active": Col("active replication", "Mid and late nuclei together.", "count"),
    "pct_active": Col("% active replication", "Mid and late nuclei as a percentage of all nuclei.", "%"),
    "puncta_early_median": Col("puncta per early nucleus", "Median ICP8 puncta in an early nucleus.", "count"),
    "vrc_mid_mean": Col("VRCs per mid nucleus", "Mean number of VRCs in a mid nucleus.", "count"),
    "icp8_mean_median": Col("ICP8 intensity per nucleus", "Median over nuclei of mean raw ICP8.", "intensity"),
    "n_marker_pos": Col("marker-positive nuclei", "Nuclei in the marker mask (Vimentin: NPCs).", "count"),
    "n_marker_neg": Col("marker-negative nuclei", "Nuclei outside the marker mask (Vimentin: neurons).", "count"),
    "pct_marker_pos": Col("% marker-positive", "Marker-positive nuclei as a percentage of all nuclei.", "%"),
    **{
        f"n_marker_{sign}_{k}": Col(f"marker-{word}, {name}", f"Marker-{word} nuclei that are {name}.", "count")
        for sign, word in (("pos", "positive"), ("neg", "negative"))
        for k, name in (("free", "ICP8 free"), ("early", "early"), ("mid", "mid"), ("late", "late"))
    },
    "n_overlapping": Col("overlapping nuclei", "Nuclei that share pixels with another nucleus.", "count"),
    "n_nuclei_low": Col("nuclei, low", "The lowest nuclei count " + _RANGE, "count"),
    "n_nuclei_high": Col("nuclei, high", "The highest nuclei count " + _RANGE, "count"),
    "n_icp8_pos_low": Col("ICP8+, low", "The lowest ICP8+ count " + _RANGE, "count"),
    "n_icp8_pos_high": Col("ICP8+, high", "The highest ICP8+ count " + _RANGE, "count"),
    "qc_flags": Col("quality flags", "Warnings about the image (e.g. few_nuclei, saturated, blurry_vs_batch)."),
    "n_small_bodies": Col("small bodies", "Objects below the small-body cutoff, not counted as nuclei.", "count"),
    "n_fragment_merges": Col("fragments merged", "Chromatin fragments that were merged into one nucleus.", "count"),
    "n_filtered": Col("filtered out", "Nuclei left out by the filters below, in total.", "count"),
    "n_excluded_border": Col("left out: border", "Nuclei cut off by the image edge or an excluded region.", "count"),
    "n_excluded_too_small": Col("left out: too small", "Nuclei smaller than the size cutoff (filters).", "count"),
    "n_excluded_too_large": Col(
        "left out: too large", "Nuclei larger than filters.max_area (likely merged nuclei).", "count"
    ),
    "n_excluded_irregular": Col("left out: irregular", "Nuclei under filters.min_circularity.", "count"),
    "n_excluded_out_of_focus": Col("left out: out of focus", "Nuclei under filters.min_focus.", "count"),
    "saturated_dapi_fraction": Col("DAPI saturated", "Share of DAPI pixels at the maximum value.", "0-1"),
    "saturated_vrc_fraction": Col("ICP8 saturated", "Share of ICP8 pixels at the maximum value.", "0-1"),
    "vrc_background": Col(
        "ICP8 background", "The ICP8 channel's level outside nuclei, normalised (high: background staining).", "0-1"
    ),  # fmt: skip
    "median_edge_sharpness": Col(
        "median edge sharpness", "Median of the nuclei's edge sharpness: low = a blurry image.", "a.u."
    ),  # fmt: skip
    "settings": Col("settings used", "Which settings applied: the workspace's, a batch's or the image's own."),
    "overridden": Col("settings changed", "The settings that differ from the workspace's for this image."),
    "settings_reason": Col("why its own settings", "The reason given for the image's own settings."),
}


def rows(table: str, cols: dict[str, Col], present=None) -> list[dict[str, str]]:
    names = list(present) if present is not None else list(cols)
    out = []
    for n in names:
        c = cols.get(n) or Col(n.replace("_", " "), "")
        out.append({"table": table, "column": n, "label": c.label, "unit": c.unit, "meaning": c.meaning})
    return out


def write(path: Path, entries: list[dict[str, str]]) -> Path:
    """A data dictionary as CSV: table, column, label, unit, meaning."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["table", "column", "label", "unit", "meaning"])
        w.writeheader()
        w.writerows(entries)
    return Path(path)


def write_run(out_dir: Path, stamp: str) -> Path:
    """data_dictionary_<stamp>.csv for a run folder: its per-nucleus and per-image tables."""
    return write(
        Path(out_dir) / f"data_dictionary_{stamp}.csv", rows("nuclei", NUCLEI) + rows("image_summary", SUMMARY)
    )


def tips(entries: list[dict[str, str]], table: str | None = None) -> dict[str, str]:
    """{column: "label [unit]: meaning"} for tooltips."""
    out = {}
    for e in entries:
        if table is None or e["table"] == table:
            unit = f" [{e['unit']}]" if e.get("unit") else ""
            out[e["column"]] = f"{e['label']}{unit}: {e['meaning']}" if e.get("meaning") else e["label"]
    return out
