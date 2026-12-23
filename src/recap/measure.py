"""Per-nucleus measurements: intensities, infection call, chromatin fragments, focus and clipping features."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
from scipy import ndimage as ndi
from skimage import filters, measure
from skimage.segmentation import expand_labels

from recap import memo
from recap.config import MeasurementConfig
from recap.geometry import clipping_estimate, ellipse_area_scale
from recap.segment import drop_small

log = logging.getLogger(__name__)


# The stages of HSV-1 replication a nucleus can be in, as ICP8 shows them (docs/pipeline.md, "Stages"):
FREE, EARLY, MID, LATE = "ICP8 free", "early", "mid", "late"
STAGES = (FREE, EARLY, MID, LATE)
ACTIVE = (MID, LATE)  # viral DNA is being replicated


def vrc_pieces(bright: np.ndarray, nucleus: np.ndarray, meas: MeasurementConfig) -> np.ndarray | None:
    """The VRCs among a nucleus's bright ICP8 (bright: bool, where the smoothed ICP8 is at compartment
    level; nucleus: bool, the nucleus itself, same shape): a bool mask of them, or None. A replication
    compartment is a solid bright domain: thin bridges and specks are opened away, holes are filled,
    and pieces of at least vrc_min_area pixels are compartments when together they cover at least
    vrc_min_fraction of the nucleus. A nucleus has one to a few (mid stage: they grow and fuse) or one
    that fills it (late). More than vrc_max_objects pieces with none of them large are scattered
    puncta, not compartments (early); with a large one among them, the vrc_max_objects largest count."""
    from skimage import morphology

    cand = bright & nucleus
    if not cand.any():
        return None
    cand = morphology.opening(cand, morphology.disk(1.5))
    cand = ndi.binary_fill_holes(cand) & nucleus
    pieces = measure.label(cand)
    sizes = np.bincount(pieces.ravel())
    sizes[0] = 0
    kept = [int(k) for k in np.argsort(sizes)[::-1] if sizes[k] >= meas.vrc_min_area]
    if not kept:
        return None
    area = max(int(nucleus.sum()), 1)
    if len(kept) > meas.vrc_max_objects:
        if sizes[kept[0]] / area < meas.vrc_min_fraction:
            return None  # many small bright spots: puncta
        kept = kept[: meas.vrc_max_objects]
    if sum(int(sizes[k]) for k in kept) / area < meas.vrc_min_fraction:
        return None
    return np.isin(pieces, kept)


def vrc_piece(bright: np.ndarray, nucleus: np.ndarray, meas: MeasurementConfig) -> np.ndarray | None:
    """(the name up to 5.11: one VRC per nucleus) Now every VRC of the nucleus: vrc_pieces."""
    return vrc_pieces(bright, nucleus, meas)


def find_vrcs(labels: np.ndarray, vrc_n: np.ndarray, meas: MeasurementConfig) -> np.ndarray:
    """The VRC mask of a nucleus mask: each nucleus's VRCs (vrc_pieces: one to a few per nucleus) carry
    the nucleus's label, 0 elsewhere. vrc_n: the normalised ICP8 the ICP8+ call is made on. It is
    smoothed (vrc_sigma) so that a compartment stays bright and puncta fade, then cut at vrc_level
    (never below the ICP8+ pixel threshold)."""
    out = np.zeros(labels.shape, np.int32)
    sm = vrc_n
    if meas.vrc_sigma > 0:  # (of the image alone: kept for the next time, recap.memo)
        sm = memo.keep(("smooth", memo.digest(vrc_n), float(meas.vrc_sigma)),
                       lambda: filters.gaussian(vrc_n, meas.vrc_sigma, preserve_range=True))  # fmt: skip
    bright = sm > max(meas.vrc_threshold, meas.vrc_level)
    for r in measure.regionprops(np.asarray(labels).astype(np.int32)):
        sl, m = r.slice, r.image
        piece = vrc_pieces(bright[sl], m, meas)
        if piece is not None:
            out[sl][piece] = r.label
    return out


def count_puncta(labels: np.ndarray, vrc_n: np.ndarray, meas: MeasurementConfig) -> dict[int, int]:
    """ICP8 puncta per nucleus: {label: how many}. A punctum is a small bright spot of ICP8 (a
    prereplicative site): a local maximum of the band-passed, normalised ICP8 (a difference of
    Gaussians at puncta_sigma, which keeps spots of about that radius and flattens both noise and
    broad compartments), at least puncta_contrast above its surroundings, on an ICP8+ pixel
    (vrc_threshold), inside the nucleus. Counted, not masked."""
    from skimage.feature import peak_local_max

    labels = np.asarray(labels).astype(np.int32)
    if not labels.any():
        return {}
    sigma = max(float(meas.puncta_sigma), 0.5)

    def band_passed():
        v = np.asarray(vrc_n, float)
        return filters.gaussian(v, sigma, preserve_range=True) - filters.gaussian(v, 2.5 * sigma, preserve_range=True)

    # (of the image alone, not of the mask: kept for the next measurement, recap.memo)
    dog = memo.keep(("puncta", memo.digest(vrc_n), sigma), band_passed)
    peaks = peak_local_max(dog, min_distance=max(1, int(round(sigma))), threshold_abs=float(meas.puncta_contrast),
                           labels=labels, exclude_border=False)  # fmt: skip
    if not len(peaks):
        return {}
    ok = np.asarray(vrc_n)[peaks[:, 0], peaks[:, 1]].astype(float) > meas.vrc_threshold
    labs = labels[peaks[ok, 0], peaks[ok, 1]]
    ids, n = np.unique(labs, return_counts=True)
    return {int(i): int(k) for i, k in zip(ids, n, strict=True) if i}


def call_icp8(table: pd.DataFrame, meas: MeasurementConfig) -> pd.DataFrame:
    """The ICP8+ call of a per-nucleus table made again with meas.icp8_min_mean (a table from before
    5.18 has no `icp8_mean_norm`: it keeps the call it has). A nucleus with a VRC stays ICP8+."""
    if "icp8_mean_norm" not in table.columns:
        return table
    pos = table["icp8_mean_norm"].astype(float) >= meas.icp8_min_mean
    if "has_vrc" in table.columns:
        pos = pos | table["has_vrc"].astype(bool)
    return table.assign(icp8_pos=pos.to_numpy())


def stage_of(icp8_pos: bool, has_vrc: bool, largest_fraction: float | None, meas: MeasurementConfig) -> str:
    """The stage of one nucleus. ICP8 free: no ICP8 call. Early (infected, not yet replicating): ICP8+
    without a compartment, typically many small puncta. Mid: one to a few compartments. Late: its
    largest compartment fills at least late_fraction of the nucleus."""
    if has_vrc:
        return LATE if largest_fraction is not None and largest_fraction >= meas.late_fraction else MID
    return EARLY if icp8_pos else FREE


def vrc_columns(
    table: pd.DataFrame, vrc_labels: np.ndarray | None, meas: MeasurementConfig | None = None
) -> pd.DataFrame:
    """A per-nucleus table with what a VRC mask says: `has_vrc`, `vrc_area` (px, all its VRCs),
    `vrc_objects` (how many separate VRCs), `vrc_fraction` (their share of the nucleus's area) and
    `stage` (stage_of). A nucleus has a VRC when the mask holds pixels of its label (a person's drawing
    decides outright), and a nucleus with a VRC is ICP8+."""
    if vrc_labels is None or "label" not in table.columns:
        return table
    meas = meas or MeasurementConfig()
    vrc_labels = np.asarray(vrc_labels).astype(np.int32)
    areas = np.bincount(vrc_labels.ravel())
    labs = table["label"].astype(int).to_numpy()
    a = np.array([int(areas[i]) if 0 < i < len(areas) else 0 for i in labs], dtype=int)
    objects, largest = np.zeros(len(labs), int), np.zeros(len(labs), int)
    boxes = ndi.find_objects(vrc_labels)
    for k, lab in enumerate(labs):
        if a[k] and 0 < lab <= len(boxes) and boxes[lab - 1] is not None:
            parts = measure.label(vrc_labels[boxes[lab - 1]] == lab)
            sizes = np.bincount(parts.ravel())[1:]
            objects[k], largest[k] = len(sizes), int(sizes.max()) if len(sizes) else 0
    out = table.assign(has_vrc=a > 0, vrc_area=a, vrc_objects=objects)
    if "area" in out.columns:
        nuc = out["area"].astype(float).clip(lower=1).to_numpy()
        out["vrc_fraction"] = np.round(a / nuc, 4)
        big = largest / nuc
    else:
        big = np.full(len(labs), np.nan)
    pos = out["icp8_pos"].astype(bool).to_numpy() if "icp8_pos" in out.columns else np.zeros(len(labs), bool)
    if "icp8_pos" in out.columns:
        out["icp8_pos"] = pos | (a > 0)
    out["stage"] = [
        stage_of(bool(p), bool(h), None if np.isnan(b) else float(b), meas)
        for p, h, b in zip(pos, a > 0, big, strict=True)
    ]
    return out


def with_stage(table: pd.DataFrame | None, meas: MeasurementConfig | None = None) -> pd.DataFrame | None:
    """A table made before recap knew stages (5.11.1 and earlier) gets a `stage` from what it has:
    a VRC is mid (late when its `vrc_area` fills late_fraction of the nucleus), ICP8+ without one early."""
    if table is None or "stage" in table.columns or "icp8_pos" not in table.columns:
        return table
    meas = meas or MeasurementConfig()
    pos = table["icp8_pos"].astype(bool)
    has = table["has_vrc"].astype(bool) if "has_vrc" in table.columns else pd.Series(False, index=table.index)
    frac = (
        table["vrc_area"].astype(float) / table["area"].astype(float).clip(lower=1)
        if {"vrc_area", "area"} <= set(table.columns)
        else pd.Series(np.nan, index=table.index)
    )
    stages = [
        stage_of(bool(p), bool(h), None if np.isnan(f) else float(f), meas)
        for p, h, f in zip(pos, has, frac, strict=True)
    ]
    return table.assign(stage=stages)


def measure_nuclei(labels, dapi, vrc, vrc_n, meas: MeasurementConfig, neuron=None, under=None) -> pd.DataFrame:
    """The per-nucleus table of a mask. under: the parts of nuclei hidden beneath others
    (recap.overlap), if nuclei overlap. Where k nuclei are projected onto a pixel its signal is the
    sum of all of them: each nucleus is given 1/k of it (`dapi_*`, `icp8_*`, the ICP8+ call and the
    puncta use that), and the undivided sums are kept in `*_raw`. A nucleus with a hidden part is
    measured over its whole mask."""
    from recap import overlap

    labels = np.asarray(labels).astype(np.int32)
    under = overlap.as_under(under, labels.shape)
    if not len(under):
        return _measure(labels, dapi, vrc, vrc_n, meas, neuron)
    cov = np.maximum(overlap.coverage(labels, under), 1)
    table = _measure(labels, dapi, vrc, vrc_n, meas, neuron, cov)
    rows = []
    pad = meas.neuron_ring_px + 2
    for lab in overlap.hidden_labels(under):  # their whole mask, one at a time (in a window around it)
        full = overlap.full_mask(labels, under, lab)
        ys, xs = np.nonzero(full)
        sl = (
            slice(max(ys.min() - pad, 0), ys.max() + pad + 1),
            slice(max(xs.min() - pad, 0), xs.max() + pad + 1),
        )
        one = np.where(full[sl], lab, 0).astype(np.int32)
        row = _measure(one, dapi[sl], vrc[sl], vrc_n[sl], meas, None if neuron is None else neuron[sl], cov[sl])
        row["y"] += sl[0].start  # (the crop's place in the image)
        row["x"] += sl[1].start
        rows.append(row)
    if rows:
        redone = pd.concat(rows, ignore_index=True)
        table = pd.concat([table[~table["label"].isin(redone["label"])], redone], ignore_index=True)
        table = table.sort_values("label", ignore_index=True)
    return table


def _measure(labels, dapi, vrc, vrc_n, meas: MeasurementConfig, neuron=None, cov=None) -> pd.DataFrame:
    """measure_nuclei for one label image; cov: how many nuclei are projected onto each pixel (None: one)."""
    raw_dapi, raw_vrc = dapi, vrc
    if cov is not None:
        dapi, vrc, vrc_n = dapi / cov, vrc / cov, vrc_n / cov
    ring_means: dict[int, float] = {}
    if neuron is not None:
        ring = expand_labels(labels, meas.neuron_ring_px)
        ring[labels > 0] = 0
        ring_means = {r.label: r.intensity_mean for r in measure.regionprops(ring, neuron)}

    puncta = count_puncta(labels, vrc_n, meas)
    rows = []
    for r in measure.regionprops(labels):
        sl, m = r.slice, r.image
        d, v = dapi[sl][m], vrc[sl][m]
        vrc_frac = float((vrc_n[sl][m] > meas.vrc_threshold).mean())
        mean_norm = float(vrc_n[sl][m].mean())
        n_puncta = int(puncta.get(r.label, 0))
        # chromatin pushed to the rim (late replication): DAPI in the outer band over DAPI in the core
        core = ndi.binary_erosion(m, iterations=max(2, int(round(0.2 * np.sqrt(r.area / np.pi)))))
        rim_ratio = (
            float(dapi[sl][m & ~core].mean() / max(float(dapi[sl][core].mean()), 1e-9)) if core.any() else np.nan
        )
        dloc = filters.gaussian(dapi[sl], 1)
        frag = drop_small(measure.label((dloc > filters.threshold_otsu(dloc[m])) & m), meas.min_fragment_area)
        row = dict(
            label=r.label,
            y=r.centroid[0],
            x=r.centroid[1],
            area=r.area,
            solidity=r.solidity,
            dapi_integrated=float(d.sum()),
            dapi_mean=float(d.mean()),
            icp8_integrated=float(v.sum()),
            icp8_mean=float(v.mean()),
            dapi_integrated_raw=float(raw_dapi[sl][m].sum()),
            dapi_mean_raw=float(raw_dapi[sl][m].mean()),
            icp8_integrated_raw=float(raw_vrc[sl][m].sum()),
            icp8_mean_raw=float(raw_vrc[sl][m].mean()),
            overlap_area=int((cov[sl][m] > 1).sum()) if cov is not None else 0,
            icp8_mean_norm=mean_norm,
            icp8_area_fraction=vrc_frac,
            icp8_puncta=n_puncta,
            dapi_rim_ratio=rim_ratio,
            n_chromatin_fragments=len(np.unique(frag)) - 1,
            # ICP8+ (infected): the nucleus's mean normalised ICP8 reaches the threshold (5.18)
            icp8_pos=mean_norm >= meas.icp8_min_mean,
        )
        if neuron is not None:
            row["neuron_ring_mean"] = float(ring_means.get(r.label, np.nan))
        rows.append(row)
    return pd.DataFrame(rows)


def find_marker_mask(marker: np.ndarray, meas: MeasurementConfig) -> np.ndarray:
    """The marker mask (bool): where the marker channel (e.g. Vimentin) is positive. The channel is
    scaled to its 1st..99.8th percentile and smoothed (marker_sigma); a pixel is positive above
    marker_level, or, with marker_level null, above Otsu's threshold of the image. Pieces smaller
    than marker_min_area are dropped."""
    m = np.asarray(marker, float)
    lo, hi = np.percentile(m, (1, 99.8))
    m = np.clip((m - lo) / (hi - lo), 0, 1) if hi > lo else np.zeros(m.shape)
    if meas.marker_sigma > 0:
        m = filters.gaussian(m, meas.marker_sigma, preserve_range=True)
    if meas.marker_level is not None:
        level = float(meas.marker_level)
    else:
        level = float(filters.threshold_otsu(m)) if m.max() > m.min() else 1.0
    return drop_small(measure.label(m > level), meas.marker_min_area) > 0


def cell_type_columns(table: pd.DataFrame, labels, marker_mask, meas: MeasurementConfig, under=None) -> pd.DataFrame:
    """A per-nucleus table with what a marker mask says: `marker_fraction` (the share of the nucleus
    and of a ring neuron_ring_px wide around it that lies in the mask; a filament stain such as
    Vimentin surrounds the nucleus more than it covers it), `marker_pos` (at least
    marker_min_fraction) and `cell_type` (marker_positive / marker_negative, e.g. NPC / neuron)."""
    if marker_mask is None or "label" not in table.columns:
        return table
    from recap import overlap

    labels = np.asarray(labels).astype(np.int32)
    mask = np.asarray(marker_mask) > 0
    if mask.shape != labels.shape:
        return table
    zone = expand_labels(labels, meas.neuron_ring_px)
    labs = table["label"].astype(int).to_numpy()
    frac = np.asarray(ndi.mean(mask.astype(float), zone, labs), float) if len(labs) else np.array([])
    for lab in overlap.hidden_labels(under):  # (a nucleus partly under another: its whole mask and its ring)
        full = overlap.full_mask(labels, under, lab)
        around = ndi.binary_dilation(full, iterations=meas.neuron_ring_px)
        frac[labs == lab] = float(mask[around].mean())
    frac = np.nan_to_num(frac)
    pos = frac >= meas.marker_min_fraction
    return table.assign(
        marker_fraction=np.round(frac, 4),
        marker_pos=pos,
        cell_type=np.where(pos, meas.marker_positive, meas.marker_negative),
    )


def object_features(labels: np.ndarray, comb: np.ndarray, excluded: np.ndarray, border_px: int) -> pd.DataFrame:
    """Shape and focus features per nucleus.

    focus_edge  : mean intensity gradient along the 2-px boundary band (dim or blurred -> low)
    focus_detail: std of band-passed signal (~1-2 um scale) inside the nucleus (resolved texture,
                  e.g. ICP8 speckles or chromatin; blurred -> low)
    focus_score : average of the two, each divided by its median over the image's nuclei
    Computed on the combined channel, so infected nuclei with displaced (dim) DAPI are not penalised.
    """
    if labels.max() == 0:
        return pd.DataFrame(
            columns=["label", "circularity", "focus_edge", "focus_detail", "focus_score", "touches_border"]
        )
    grad = filters.sobel(filters.gaussian(comb, 1))
    detail_img = filters.gaussian(comb, 0.7) - filters.gaussian(comb, 2.5)
    edge = np.zeros(labels.shape, bool)
    if border_px:
        edge[:border_px, :] = edge[-border_px:, :] = edge[:, :border_px] = edge[:, -border_px:] = True
    edge |= ndi.binary_dilation(excluded, iterations=max(border_px, 1)) if excluded.any() else excluded
    touching = set(np.unique(labels[edge])) - {0}
    rows = []
    for r in measure.regionprops(labels):
        m = r.image
        band = m & ~ndi.binary_erosion(m, iterations=2)
        inner = ndi.binary_erosion(m, iterations=3)
        inner = inner if inner.sum() > 10 else m
        rows.append(
            dict(
                label=r.label,
                circularity=min(1.0, 4 * np.pi * r.area / max(r.perimeter, 1) ** 2),
                focus_edge=float(grad[r.slice][band].mean()) if band.any() else 0.0,
                focus_detail=float(detail_img[r.slice][inner].std()),
                touches_border=r.label in touching,
            )
        )
    df = pd.DataFrame(rows)
    me, md = df.focus_edge.median(), df.focus_detail.median()
    df["focus_score"] = 0.5 * df.focus_edge / (me or 1) + 0.5 * df.focus_detail / (md or 1)

    clip_cols = [
        "clip_missing",
        "clip_missing_ellipse",
        "clip_missing_chord",
        "clip_fit_error",
        "clip_pred_area",
        "clip_chord_px",
    ]
    for col in clip_cols:
        df[col] = np.nan
    if touching:
        H, W = labels.shape
        scale = ellipse_area_scale(labels, set(df.label[~df.touches_border]))
        props = {r.label: r for r in measure.regionprops(labels)}
        pad = 4
        for i in df.index[df.touches_border]:
            r = props[df.at[i, "label"]]
            y0, x0, y1, x1 = r.bbox
            yy, xx = np.mgrid[y0 - pad : y1 + pad, x0 - pad : x1 + pad]
            inside = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W)
            m = np.zeros(yy.shape, bool)
            b = ~inside  # outside the image counts as cut
            m[inside] = labels[yy[inside], xx[inside]] == r.label
            b[inside] |= excluded[yy[inside], xx[inside]]
            for k, v in clipping_estimate(m, b, scale).items():
                df.at[i, k] = v
    return df


def infected_label_image(labels, df: pd.DataFrame) -> np.ndarray:
    if df.empty:
        return np.zeros_like(labels)
    return np.where(np.isin(labels, df.loc[df.icp8_pos, "label"]), labels, 0)


def pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None
