"""Per-nucleus measurements: intensities, infection call, chromatin fragments, focus and clipping features."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
from scipy import ndimage as ndi
from skimage import filters, measure
from skimage.segmentation import expand_labels

from recap.config import MeasurementConfig
from recap.geometry import clipping_estimate, ellipse_area_scale
from recap.segment import drop_small

log = logging.getLogger(__name__)


def vrc_piece(bright: np.ndarray, nucleus: np.ndarray, meas: MeasurementConfig) -> np.ndarray | None:
    """The VRC among a nucleus's bright ICP8 (bright: bool, where the smoothed ICP8 is at compartment
    level; nucleus: bool, the nucleus itself, same shape), or None. A replication compartment is a
    solid bright domain: thin bridges and specks are opened away, holes are filled, and of the pieces
    of at least vrc_min_area pixels the largest is the VRC when it covers at least vrc_min_fraction of
    the nucleus and is at least vrc_dominance of all of them. Scattered puncta are ICP8 without a VRC."""
    from scipy import ndimage as ndi
    from skimage import morphology

    cand = bright & nucleus
    if not cand.any():
        return None
    cand = morphology.opening(cand, morphology.disk(1.5))
    cand = ndi.binary_fill_holes(cand) & nucleus
    pieces = measure.label(cand)
    sizes = np.bincount(pieces.ravel())[1:]
    kept = sizes[sizes >= meas.vrc_min_area]
    if not len(kept):
        return None
    biggest = int(np.argmax(sizes)) + 1
    a = int(sizes[biggest - 1])
    area = int(nucleus.sum())
    if a / max(area, 1) < meas.vrc_min_fraction or a / kept.sum() < meas.vrc_dominance:
        return None
    return pieces == biggest


def find_vrcs(labels: np.ndarray, vrc_n: np.ndarray, meas: MeasurementConfig) -> np.ndarray:
    """The VRC mask of a nucleus mask: each nucleus's VRC (vrc_piece) carries the nucleus's label, 0
    elsewhere. vrc_n: the normalised ICP8 the ICP8+ call is made on. It is smoothed (vrc_sigma) so
    that a compartment stays bright and puncta fade, then cut at vrc_level (never below the ICP8+
    pixel threshold)."""
    out = np.zeros(labels.shape, np.int32)
    sm = filters.gaussian(vrc_n, meas.vrc_sigma, preserve_range=True) if meas.vrc_sigma > 0 else vrc_n
    bright = sm > max(meas.vrc_threshold, meas.vrc_level)
    for r in measure.regionprops(np.asarray(labels).astype(np.int32)):
        sl, m = r.slice, r.image
        piece = vrc_piece(bright[sl], m, meas)
        if piece is not None:
            out[sl][piece] = r.label
    return out


def vrc_columns(table: pd.DataFrame, vrc_labels: np.ndarray | None) -> pd.DataFrame:
    """A per-nucleus table with `has_vrc` and `vrc_area` (px) as a VRC mask says: a nucleus has a VRC
    when the mask holds pixels of its label (a person's drawing decides outright)."""
    if vrc_labels is None or "label" not in table.columns:
        return table
    areas = np.bincount(np.asarray(vrc_labels).ravel())
    labs = table["label"].astype(int).to_numpy()
    a = np.array([int(areas[i]) if 0 < i < len(areas) else 0 for i in labs], dtype=int)
    return table.assign(has_vrc=a > 0, vrc_area=a)


def measure_nuclei(labels, dapi, vrc, vrc_n, meas: MeasurementConfig, neuron=None) -> pd.DataFrame:
    ring_means: dict[int, float] = {}
    if neuron is not None:
        ring = expand_labels(labels, meas.neuron_ring_px)
        ring[labels > 0] = 0
        ring_means = {r.label: r.intensity_mean for r in measure.regionprops(ring, neuron)}

    rows = []
    for r in measure.regionprops(labels):
        sl, m = r.slice, r.image
        d, v = dapi[sl][m], vrc[sl][m]
        vrc_frac = float((vrc_n[sl][m] > meas.vrc_threshold).mean())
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
            icp8_area_fraction=vrc_frac,
            n_chromatin_fragments=len(np.unique(frag)) - 1,
            icp8_pos=vrc_frac >= meas.infected_fraction,
        )
        if neuron is not None:
            row["neuron_ring_mean"] = float(ring_means.get(r.label, np.nan))
        rows.append(row)
    return pd.DataFrame(rows)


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
