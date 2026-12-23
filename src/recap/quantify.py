"""Measurements on segmented images: spots, colocalization and localization.

Pure functions on numpy arrays (no workspace, no GUI), shared by the built-in `quantify` module
(`recap modules run quantify ...`, the app, the assistant, the MCP server), the marimo notebooks
and anyone's own scripts:

    regions(nuclei, kind, ring_px, ...)       the region of each object to measure in: the nucleus,
                                              the whole cell (nucleus grown by ring_px, optionally
                                              kept inside a cell channel's foreground) or the
                                              cytoplasm (cell minus nucleus)
    background(image, nuclei, how)            a channel's background level, to subtract
    detect_spots(image, mask, sigma, k)       spots (puncta) found with a Laplacian-of-Gaussian
                                              filter: one row per spot, with the object it is in
    count_spots(spots, labels)                spots per object
    pixel_colocalization(a, b, labels, ...)   per object: Pearson, Spearman, Manders M1/M2 (Costes
                                              or fixed thresholds), Li's ICQ, overlap; optionally
                                              Costes' randomization p-value
    costes_threshold(a, b)                    Costes' automatic thresholds
    segment_objects(image, mask, ...)         objects (puncta, compartments) in one channel
    object_colocalization(objects_a, objects_b, labels, ...)
                                              per object of A: overlap with B and distance to the
                                              nearest B; per cell: how many of A are colocalized,
                                              against a random placement of B (Monte Carlo)
    localization(signal, nuclei, cells)       per cell: nuclear and cytoplasmic intensity, their
                                              ratio, the fraction in the nucleus
    radial_profile(signal, nuclei, cells)     per cell: mean intensity by distance from the nucleus
                                              edge (negative inside, positive outside)
    surround(signal, nuclei, ring_px, ...)    per nucleus: how much of a ring around it a marker
                                              covers, in how many directions (e.g. Vimentin around
                                              NPC nuclei); cell_types() names each nucleus by it
    vrc_compartments(signal, nuclei, ...)     per nucleus: its area, its ICP8 (mean, integrated),
                                              and the ICP8 compartments inside it: how many, their
                                              area, the largest one, and whether the ICP8 has formed
                                              one replication compartment (VRC) or is scattered as
                                              puncta

Conventions: images are 2D (y, x); `labels` is an integer image, 0 = background, one label per
object (nucleus or cell); distances are in pixels unless a pixel size is given. Costes' thresholds
follow CellProfiler's MeasureColocalization (least-squares fit; below-threshold pixels are those
below either threshold), which differs in detail from Fiji's Coloc 2 (orthogonal fit).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal

import numpy as np
import pandas as pd
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from skimage import filters

from recap import fast
from recap.errors import RecapError

Region = Literal["nucleus", "cell", "cytoplasm"]


# ---- regions and background -------------------------------------------------------------------------
def regions(
    nuclei: np.ndarray,
    kind: Region = "nucleus",
    ring_px: int = 8,
    cell_channel: np.ndarray | None = None,
) -> np.ndarray:
    """The region of each nucleus to measure in, as a label image with the nuclei's labels.

    nucleus    the nuclei themselves
    cell       each nucleus grown by ring_px (without growing into a neighbour); with cell_channel,
               only where that channel is foreground (Otsu) or inside the nucleus
    cytoplasm  cell minus nucleus
    """
    from skimage.filters import threshold_otsu
    from skimage.segmentation import expand_labels

    nuclei = np.asarray(nuclei)
    if kind == "nucleus":
        return nuclei.copy()
    if kind not in ("cell", "cytoplasm"):
        raise RecapError(f"region must be nucleus, cell or cytoplasm, not {kind!r}")
    cells = expand_labels(nuclei, distance=max(int(ring_px), 0))
    if cell_channel is not None:
        img = np.asarray(cell_channel, dtype=float)
        fg = img > threshold_otsu(img) if np.ptp(img) > 0 else np.zeros(img.shape, bool)
        cells = np.where(fg | (nuclei > 0), cells, 0)
    if kind == "cytoplasm":
        cells = np.where(nuclei > 0, 0, cells)
    return cells


def background(
    image: np.ndarray,
    objects: np.ndarray | None = None,
    how: Literal["none", "outside", "percentile"] = "outside",
    margin_px: int = 10,
    percentile: float = 5.0,
) -> float:
    """A channel's background level.

    none        0
    outside     the median of the pixels farther than margin_px from every object
                (the 5th percentile of the image if there are none)
    percentile  that percentile of the whole image
    """
    img = np.asarray(image, dtype=float)
    if how == "none":
        return 0.0
    if how == "percentile" or objects is None or not np.any(objects):
        return float(np.percentile(img, percentile))
    if how != "outside":
        raise RecapError(f"background must be none, outside or percentile, not {how!r}")
    far = fast.distance_transform_edt(np.asarray(objects) == 0) > margin_px
    return float(np.median(img[far])) if far.any() else float(np.percentile(img, percentile))


def _objects(labels: np.ndarray) -> Iterator[tuple[int, tuple[slice, slice], np.ndarray]]:
    """(label, bounding box, mask within the box) for each object."""
    for i, sl in enumerate(ndi.find_objects(labels), start=1):
        if sl is not None:
            yield i, sl, labels[sl] == i


# ---- spots --------------------------------------------------------------------------------------------
def log_filter(image: np.ndarray, sigma: float) -> np.ndarray:
    """Spot-enhancing filter: the negative, scale-normalised Laplacian of Gaussian (bright spots of
    radius about sigma*sqrt(2) give high values)."""
    return -ndi.gaussian_laplace(np.asarray(image, dtype=float), sigma) * sigma**2


def detect_spots(
    image: np.ndarray,
    mask: np.ndarray | None = None,
    sigma: float = 1.5,
    k: float = 5.0,
    min_distance: int = 2,
    threshold: float | None = None,
) -> pd.DataFrame:
    """Spots (puncta) in one channel: local maxima of the LoG-filtered image above a threshold.

    The threshold is median + k * MAD (robust standard deviation) of the filtered image within the
    mask (or the whole image), unless given. Returns one row per spot: y, x, intensity (raw image at
    the spot), response (filter value) and label (the object of `mask` it is in, if mask is a label
    image; 1 for a binary mask; 0 outside)."""
    from skimage.feature import peak_local_max

    img = np.asarray(image, dtype=float)
    resp = log_filter(img, sigma)
    region = None if mask is None else np.asarray(mask)
    inside = resp if region is None else resp[region > 0]
    if threshold is None:
        if inside.size == 0:
            return _no_spots()
        med = float(np.median(inside))
        mad = 1.4826 * float(np.median(np.abs(inside - med)))
        threshold = med + k * (mad if mad > 0 else float(np.std(inside)) or 1e-12)
    peaks = peak_local_max(
        resp,
        min_distance=max(int(min_distance), 1),
        threshold_abs=threshold,
        exclude_border=False,
        labels=None if region is None else (region > 0).astype(int),
    )
    if len(peaks) == 0:
        return _no_spots()
    y, x = peaks[:, 0], peaks[:, 1]
    lab = np.zeros(len(peaks), int) if region is None else region[y, x].astype(int)
    out = pd.DataFrame({"y": y, "x": x, "intensity": img[y, x], "response": resp[y, x], "label": lab})
    return out.sort_values(["label", "y", "x"], ignore_index=True)


def _no_spots() -> pd.DataFrame:
    return pd.DataFrame({"y": pd.Series(dtype=int), "x": pd.Series(dtype=int), "intensity": pd.Series(dtype=float),
                         "response": pd.Series(dtype=float), "label": pd.Series(dtype=int)})  # fmt: skip


def count_spots(spots: pd.DataFrame, labels: np.ndarray) -> pd.DataFrame:
    """Spots per object of `labels` (every object, 0 spots included): n_spots and the mean and total
    intensity of its spots."""
    ids = [i for i, _, _ in _objects(np.asarray(labels))]
    g = spots[spots.label > 0].groupby("label")["intensity"]
    out = pd.DataFrame({"label": ids})
    out["n_spots"] = out.label.map(g.size()).fillna(0).astype(int)
    out["spot_intensity_mean"] = out.label.map(g.mean())
    out["spot_intensity_total"] = out.label.map(g.sum()).fillna(0.0)
    return out


# ---- pixel-based colocalization ----------------------------------------------------------------------
def costes_threshold(a: np.ndarray, b: np.ndarray, steps: int = 256) -> tuple[float, float]:
    """Costes' automatic thresholds (ta, tb): b is fitted to a by least squares; ta is lowered along
    the fit until the Pearson correlation of the pixels below either threshold is zero or less.
    a and b are 1D arrays of the pixels to consider."""
    a, b = np.asarray(a, dtype=float).ravel(), np.asarray(b, dtype=float).ravel()
    if a.size < 3 or np.ptp(a) == 0 or np.ptp(b) == 0:
        return float(a.max(initial=0)), float(b.max(initial=0))
    slope, intercept = np.polyfit(a, b, 1)
    best = (float(a.max()), float(slope * a.max() + intercept))
    for ta in np.linspace(a.max(), a.min(), steps)[1:]:
        tb = slope * ta + intercept
        below = (a < ta) | (b < tb)
        if below.sum() < 3 or np.ptp(a[below]) == 0 or np.ptp(b[below]) == 0:
            break
        if np.corrcoef(a[below], b[below])[0, 1] <= 0:
            return float(ta), float(tb)
        best = (float(ta), float(tb))
    return best


def _coloc_pixels(a: np.ndarray, b: np.ndarray, ta: float, tb: float) -> dict:
    n = a.size
    out: dict = {"n_px": int(n)}
    if n < 3 or np.ptp(a) == 0 or np.ptp(b) == 0:
        return out | {k: np.nan for k in ("pearson", "spearman", "manders_m1", "manders_m2", "overlap", "li_icq")}
    out["pearson"] = float(np.corrcoef(a, b)[0, 1])
    from scipy import stats  # (here, not at the top: it takes 0.4 s to load and only this line needs it)

    out["spearman"] = float(stats.spearmanr(a, b).statistic)
    above_a, above_b = a > ta, b > tb
    sa, sb = a[above_a].sum(), b[above_b].sum()
    out["manders_m1"] = float(a[above_a & above_b].sum() / sa) if sa > 0 else np.nan  # of A where B is present
    out["manders_m2"] = float(b[above_a & above_b].sum() / sb) if sb > 0 else np.nan  # of B where A is present
    den = np.sqrt((a**2).sum() * (b**2).sum())
    out["overlap"] = float((a * b).sum() / den) if den > 0 else np.nan
    pdm = (a - a.mean()) * (b - b.mean())
    out["li_icq"] = float((pdm > 0).mean() - 0.5)
    return out


def _scramble(a: np.ndarray, box: np.ndarray, block: int, rng: np.random.Generator) -> np.ndarray:
    """a (an object's bounding-box crop) with its block x block tiles shuffled (Costes' randomization)."""
    h, w = a.shape
    hb, wb = -(-h // block), -(-w // block)
    pad = np.pad(a, ((0, hb * block - h), (0, wb * block - w)), mode="reflect")
    tiles = pad.reshape(hb, block, wb, block).swapaxes(1, 2).reshape(hb * wb, block, block)
    tiles = tiles[rng.permutation(len(tiles))]
    return tiles.reshape(hb, wb, block, block).swapaxes(1, 2).reshape(hb * block, wb * block)[:h, :w]


def pixel_colocalization(
    a: np.ndarray,
    b: np.ndarray,
    labels: np.ndarray,
    thresholds: Literal["costes", "otsu", "none"] | tuple[float, float] = "costes",
    randomizations: int = 0,
    block_px: int = 3,
    seed: int | None = 0,
) -> pd.DataFrame:
    """Pixel-based colocalization of channels a and b within each object of `labels`.

    One row per object: n_px, pearson, spearman, manders_m1 (fraction of A's intensity where B is
    above its threshold), manders_m2 (the reverse), overlap (Manders' overlap coefficient), li_icq
    (Li's intensity correlation quotient, -0.5 to 0.5), the thresholds ta and tb used for M1/M2,
    and, with randomizations > 0, costes_p: the fraction of block-scrambled copies of A (blocks of
    block_px, about the point-spread function) whose Pearson with B is at least the observed one
    (small = significant). Subtract background first if the channels have an offset."""
    from skimage.filters import threshold_otsu

    a, b, labels = np.asarray(a, dtype=float), np.asarray(b, dtype=float), np.asarray(labels)
    if a.shape != b.shape or a.shape != labels.shape:
        raise RecapError(f"channels and labels must have the same shape ({a.shape}, {b.shape}, {labels.shape})")
    rng = np.random.default_rng(seed)
    rows = []
    for i, sl, m in _objects(labels):
        pa, pb = a[sl][m], b[sl][m]
        if isinstance(thresholds, tuple):
            ta, tb = map(float, thresholds)
        elif thresholds == "costes":
            ta, tb = costes_threshold(pa, pb)
        elif thresholds == "otsu":
            ta = float(threshold_otsu(pa)) if np.ptp(pa) > 0 else float(pa.max(initial=0))
            tb = float(threshold_otsu(pb)) if np.ptp(pb) > 0 else float(pb.max(initial=0))
        elif thresholds == "none":
            ta = tb = -np.inf
        else:
            raise RecapError(f"thresholds must be costes, otsu, none or (ta, tb), not {thresholds!r}")
        row = {"label": i} | _coloc_pixels(pa, pb, ta, tb) | {"ta": ta, "tb": tb}
        if randomizations > 0 and np.isfinite(row.get("pearson", np.nan)):
            crop_a, crop_b = a[sl], b[sl][m]
            hits = 0
            for _ in range(randomizations):
                r = np.corrcoef(_scramble(crop_a, m, block_px, rng)[m], crop_b)[0, 1]
                hits += r >= row["pearson"]
            row["costes_p"] = (hits + 1) / (randomizations + 1)
        rows.append(row)
    cols = ["label", "n_px", "pearson", "spearman", "manders_m1", "manders_m2", "overlap", "li_icq", "ta", "tb"]
    return pd.DataFrame(rows, columns=cols + (["costes_p"] if randomizations > 0 else []))


# ---- object-based colocalization ---------------------------------------------------------------------
def segment_objects(
    image: np.ndarray,
    mask: np.ndarray | None = None,
    method: Literal["otsu", "spots"] = "otsu",
    min_area: int = 3,
    sigma: float = 1.0,
    k: float = 5.0,
    spot_radius: int = 2,
) -> np.ndarray:
    """Objects (puncta, compartments) in one channel, as a label image.

    otsu   pixels above Otsu's threshold of the (sigma-smoothed) channel within the mask, as
           connected components of at least min_area pixels
    spots  spots (detect_spots with sigma and k), each a disk of spot_radius
    """
    from skimage.filters import threshold_otsu
    from skimage.measure import label as cc
    from skimage.morphology import disk, remove_small_objects

    img = np.asarray(image, dtype=float)
    region = np.ones(img.shape, bool) if mask is None else np.asarray(mask) > 0
    if method == "spots":
        spots = detect_spots(img, region.astype(int), sigma=sigma, k=k)
        out = np.zeros(img.shape, np.int32)
        fp = disk(max(int(spot_radius), 0))
        r = fp.shape[0] // 2
        for n, (y, x) in enumerate(zip(spots.y, spots.x), start=1):
            y0, y1, x0, x1 = max(y - r, 0), min(y + r + 1, img.shape[0]), max(x - r, 0), min(x + r + 1, img.shape[1])
            sub = fp[r - (y - y0) : r + (y1 - y), r - (x - x0) : r + (x1 - x)]
            out[y0:y1, x0:x1][sub & (out[y0:y1, x0:x1] == 0)] = n
        return out * region
    if method != "otsu":
        raise RecapError(f"method must be otsu or spots, not {method!r}")
    sm = ndi.gaussian_filter(img, sigma) if sigma > 0 else img
    vals = sm[region]
    if vals.size == 0 or np.ptp(vals) == 0:
        return np.zeros(img.shape, np.int32)
    fg = (sm > threshold_otsu(vals)) & region
    return cc(remove_small_objects(fg, max_size=max(int(min_area) - 1, 0))).astype(np.int32)


def _centroids(objects: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ids = np.unique(objects)
    ids = ids[ids > 0]
    if len(ids) == 0:
        return ids, np.zeros((0, 2))
    return ids, np.array(ndi.center_of_mass(np.ones_like(objects), objects, ids)).reshape(-1, 2)


def object_colocalization(
    objects_a: np.ndarray,
    objects_b: np.ndarray,
    labels: np.ndarray,
    max_distance_px: float = 2.0,
    randomizations: int = 0,
    seed: int | None = 0,
    pixel_size: float | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Object-based colocalization of the objects of A with those of B, within each cell of `labels`.

    An object of A is colocalized when it overlaps an object of B, or when its centroid is within
    max_distance_px of a B centroid. Returns (objects, cells):
      objects  one row per object of A in a cell: a_id, label (cell), area_px, overlap_fraction
               (of its pixels on B), nearest_b_px (centroid distance; nearest_b_um with
               pixel_size), colocalized
      cells    one row per cell: n_a, n_b, n_a_colocalized, fraction_colocalized, jaccard and dice
               (of the A and B masks in the cell), and, with randomizations > 0,
               expected_fraction (B centroids placed at random in the cell) and p_value (how often a
               random placement colocalizes at least as many)."""
    oa, ob, labels = np.asarray(objects_a), np.asarray(objects_b), np.asarray(labels)
    if oa.shape != ob.shape or oa.shape != labels.shape:
        raise RecapError("objects and labels must have the same shape")
    rng = np.random.default_rng(seed)
    ids_a, cen_a = _centroids(oa)
    ids_b, cen_b = _centroids(ob)
    cell_of = lambda cen: labels[np.clip(cen[:, 0].round().astype(int), 0, labels.shape[0] - 1),  # noqa: E731
                                 np.clip(cen[:, 1].round().astype(int), 0, labels.shape[1] - 1)]  # fmt: skip
    cell_a, cell_b = cell_of(cen_a), cell_of(cen_b)
    area_a = ndi.sum(np.ones_like(oa), oa, ids_a) if len(ids_a) else np.array([])
    on_b = ndi.sum(ob > 0, oa, ids_a) if len(ids_a) else np.array([])
    tree = cKDTree(cen_b) if len(cen_b) else None
    nearest = tree.query(cen_a)[0] if tree is not None and len(cen_a) else np.full(len(cen_a), np.inf)
    obj = pd.DataFrame({"a_id": ids_a, "label": cell_a, "area_px": area_a,
                        "overlap_fraction": on_b / np.maximum(area_a, 1), "nearest_b_px": nearest})  # fmt: skip
    obj["colocalized"] = (obj.overlap_fraction > 0) | (obj.nearest_b_px <= max_distance_px)
    if pixel_size:
        obj["nearest_b_um"] = obj.nearest_b_px * pixel_size
    obj = obj[obj.label > 0].reset_index(drop=True)

    rows = []
    for i, sl, m in _objects(labels):
        ma, mb = (oa[sl] > 0) & m, (ob[sl] > 0) & m
        inter, union = (ma & mb).sum(), (ma | mb).sum()
        mine = obj[obj.label == i]
        n_a, n_b = len(mine), int((cell_b == i).sum())
        row = {"label": i, "n_a": n_a, "n_b": n_b, "n_a_colocalized": int(mine.colocalized.sum()),
               "fraction_colocalized": float(mine.colocalized.mean()) if n_a else np.nan,
               "jaccard": float(inter / union) if union else np.nan,
               "dice": float(2 * inter / (ma.sum() + mb.sum())) if (ma.sum() + mb.sum()) else np.nan}  # fmt: skip
        if randomizations > 0 and n_a and n_b:
            pts = np.argwhere(m) + np.array([sl[0].start, sl[1].start])
            ca = cen_a[np.isin(ids_a, mine.a_id.to_numpy())]
            hits, fracs = 0, []
            for _ in range(randomizations):
                rand_b = pts[rng.integers(0, len(pts), n_b)].astype(float)
                d = cKDTree(rand_b).query(ca)[0]
                f = float((d <= max_distance_px).mean())
                fracs.append(f)
                hits += f >= row["fraction_colocalized"]
            row["expected_fraction"] = float(np.mean(fracs))
            row["p_value"] = (hits + 1) / (randomizations + 1)
        rows.append(row)
    cells = pd.DataFrame(rows)
    if randomizations > 0 and len(cells):
        for c in ("expected_fraction", "p_value"):
            if c not in cells:
                cells[c] = np.nan
    return obj, cells


# ---- localization -------------------------------------------------------------------------------------
def localization(signal: np.ndarray, nuclei: np.ndarray, cells: np.ndarray, bg: float = 0.0) -> pd.DataFrame:
    """Where a signal sits in each cell. One row per nucleus that has a cell: nucleus_mean,
    cytoplasm_mean (cell minus nucleus), nc_ratio (nucleus_mean / cytoplasm_mean), nucleus_total,
    cytoplasm_total, fraction_nuclear (of the cell's total), nucleus_px, cytoplasm_px. The signal is
    background-subtracted by bg first (and clipped at 0)."""
    sig = np.clip(np.asarray(signal, dtype=float) - bg, 0, None)
    nuclei, cells = np.asarray(nuclei), np.asarray(cells)
    rows = []
    for i, sl, m in _objects(cells):
        nm = (nuclei[sl] == i) & m
        cm = m & ~nm
        s = sig[sl]
        nt, ct = float(s[nm].sum()), float(s[cm].sum())
        nmean = float(s[nm].mean()) if nm.any() else np.nan
        cmean = float(s[cm].mean()) if cm.any() else np.nan
        rows.append({"label": i, "nucleus_mean": nmean, "cytoplasm_mean": cmean,
                     "nc_ratio": nmean / cmean if cm.any() and cmean > 0 else np.nan,
                     "nucleus_total": nt, "cytoplasm_total": ct,
                     "fraction_nuclear": nt / (nt + ct) if (nt + ct) > 0 else np.nan,
                     "nucleus_px": int(nm.sum()), "cytoplasm_px": int(cm.sum())})  # fmt: skip
    cols = ["label", "nucleus_mean", "cytoplasm_mean", "nc_ratio", "nucleus_total", "cytoplasm_total",
            "fraction_nuclear", "nucleus_px", "cytoplasm_px"]  # fmt: skip
    return pd.DataFrame(rows, columns=cols)


def radial_profile(
    signal: np.ndarray, nuclei: np.ndarray, cells: np.ndarray, bin_px: float = 1.0, bg: float = 0.0
) -> pd.DataFrame:
    """Mean signal by distance from the nucleus edge, per cell: one row per (label, distance_px),
    distance negative inside the nucleus and positive outside it (in the cell), in bins of bin_px."""
    sig = np.clip(np.asarray(signal, dtype=float) - bg, 0, None)
    nuclei, cells = np.asarray(nuclei), np.asarray(cells)
    out = []
    for i, sl, m in _objects(cells):
        nm = nuclei[sl] == i
        if not nm.any():
            continue
        inside = fast.distance_transform_edt(nm)
        outside = fast.distance_transform_edt(~nm)
        d = np.where(nm, -inside + 0.5, outside - 0.5)[m]
        bins = np.floor(d / bin_px).astype(int)
        s = sig[sl][m]
        df = pd.DataFrame({"bin": bins, "s": s}).groupby("bin")["s"].agg(["mean", "size"]).reset_index()
        df.insert(0, "label", i)
        out.append(df)
    if not out:
        return pd.DataFrame(columns=["label", "distance_px", "mean", "n_px"])
    res = pd.concat(out, ignore_index=True)
    res["distance_px"] = (res.pop("bin") + 0.5) * bin_px
    return res.rename(columns={"size": "n_px"})[["label", "distance_px", "mean", "n_px"]]


def spot_positions(spots: pd.DataFrame, nuclei: np.ndarray, pixel_size: float | None = None) -> pd.DataFrame:
    """Where each spot is relative to its nucleus: edge_distance_px (negative inside the nucleus,
    positive outside: to the nearest nucleus edge) and nucleus (the nearest nucleus's label)."""
    nuclei = np.asarray(nuclei)
    if len(spots) == 0 or not nuclei.any():
        return spots.assign(edge_distance_px=pd.Series(dtype=float), nucleus=pd.Series(dtype=int))
    inside = fast.distance_transform_edt(nuclei > 0)
    outside, idx = ndi.distance_transform_edt(nuclei == 0, return_indices=True)
    y, x = spots.y.to_numpy(), spots.x.to_numpy()
    in_n = nuclei[y, x] > 0
    dist = np.where(in_n, -inside[y, x], outside[y, x])
    near = np.where(in_n, nuclei[y, x], nuclei[idx[0][y, x], idx[1][y, x]])
    out = spots.assign(edge_distance_px=dist, nucleus=near.astype(int))
    if pixel_size:
        out["edge_distance_um"] = out.edge_distance_px * pixel_size
    return out


# ---- a signal across the whole image (the PI's question: ICP8 across the image) ----------------------
def vrc_status(labels: np.ndarray, table: pd.DataFrame | None = None, marks: dict | None = None) -> dict[int, bool]:
    """Each nucleus: ICP8+ (True) or ICP8- (False), from the per-nucleus table's `icp8_pos` column,
    with a person's marks on a corrected mask taking precedence. Nuclei with neither are left out."""
    out: dict[int, bool] = {}
    if table is not None and {"label", "icp8_pos"} <= set(table.columns):
        for lab, inf in zip(table["label"], table["icp8_pos"], strict=True):
            if pd.notna(inf):
                out[int(lab)] = bool(inf) if not isinstance(inf, str) else inf.strip().lower() == "true"
    for lab, v in (marks or {}).items():
        out[int(lab)] = bool(v)
    present = set(np.unique(labels)) - {0}
    return {k: v for k, v in out.items() if k in present}


def signal_threshold(signal: np.ndarray, how: str | float = "otsu") -> float:
    """The level above which a (background-subtracted) pixel counts as positive: Otsu, triangle
    (for a sparse bright stain on a dark background, such as Vimentin), or a number."""
    if not isinstance(how, str):
        return float(how)
    if how not in ("otsu", "triangle"):
        try:
            return float(how)
        except ValueError:
            raise RecapError(f"threshold must be otsu, triangle or a number, not {how!r}") from None
    s = np.asarray(signal, dtype=float)
    if np.ptp(s) <= 0:
        return float(s.max())
    return float(filters.threshold_otsu(s) if how == "otsu" else filters.threshold_triangle(s))


def signal_per_nucleus(signal: np.ndarray, labels: np.ndarray, vrc: dict[int, bool], bg: float = 0.0) -> pd.DataFrame:
    """Each nucleus: area, mean and integrated signal (background subtracted), and ICP8+ or ICP8-."""
    sig = np.asarray(signal, dtype=float) - bg
    lab = np.asarray(labels)
    ids = np.unique(lab[lab > 0])
    if not len(ids):
        return pd.DataFrame(columns=["label", "area_px", "mean", "integrated", "icp8_pos"])
    area = ndi.sum_labels(np.ones_like(sig), lab, ids)
    total = ndi.sum_labels(sig, lab, ids)
    return pd.DataFrame({
        "label": ids.astype(int), "area_px": area.astype(int), "mean": total / np.maximum(area, 1),
        "integrated": total, "icp8_pos": [vrc.get(int(i)) for i in ids],
    })  # fmt: skip


def signal_summary(signal: np.ndarray, labels: np.ndarray, vrc: dict[int, bool], bg: float = 0.0,
                   threshold: str | float = "otsu") -> dict:  # fmt: skip
    """The whole image: total and mean signal, the positive area, and where the signal is (inside
    nuclei, inside ICP8+ nuclei)."""
    sig = np.clip(np.asarray(signal, dtype=float) - bg, 0, None)
    lab = np.asarray(labels)
    total = float(sig.sum())
    thr = signal_threshold(sig, threshold)
    pos = sig > thr
    pos_ids = np.array([k for k, v in vrc.items() if v], dtype=int)
    in_nuclei = lab > 0
    in_pos = np.isin(lab, pos_ids) if len(pos_ids) else np.zeros_like(in_nuclei)
    per = signal_per_nucleus(signal, labels, vrc, bg)

    def mean_of(flag):
        v = per.loc[per.icp8_pos == flag, "mean"]
        return float(v.mean()) if len(v) else None

    return {
        "total": total,
        "mean": float(sig.mean()),
        "threshold": thr,
        "positive_area_fraction": float(pos.mean()),
        "fraction_in_nuclei": float(sig[in_nuclei].sum() / total) if total else None,
        "fraction_in_icp8_pos_nuclei": float(sig[in_pos].sum() / total) if total else None,
        "fraction_positive_area_in_nuclei": float((pos & in_nuclei).sum() / pos.sum()) if pos.any() else None,
        "mean_icp8_pos_nuclei": mean_of(True),
        "mean_icp8_neg_nuclei": mean_of(False),
        "nuclei": len(per),
        "icp8_pos_nuclei": int(sum(v for v in vrc.values())),
    }


def signal_map(signal: np.ndarray, labels: np.ndarray, vrc: dict[int, bool], bg: float = 0.0,
               tile_px: int = 64, threshold: str | float = "otsu") -> pd.DataFrame:  # fmt: skip
    """The image cut into tiles: each tile's mean signal, positive area, and the nuclei (and ICP8+
    nuclei) whose centre lies in it: a map of the signal across the image."""
    sig = np.clip(np.asarray(signal, dtype=float) - bg, 0, None)
    thr = signal_threshold(sig, threshold)
    lab = np.asarray(labels)
    h, w = sig.shape
    ids, xy = _centroids(lab)
    cents = pd.DataFrame({"label": ids, "y": xy[:, 0] if len(ids) else [], "x": xy[:, 1] if len(ids) else []})
    rows = []
    for r, y0 in enumerate(range(0, h, tile_px)):
        for c, x0 in enumerate(range(0, w, tile_px)):
            t = sig[y0 : y0 + tile_px, x0 : x0 + tile_px]
            inside = cents[(cents.y >= y0) & (cents.y < y0 + tile_px) & (cents.x >= x0) & (cents.x < x0 + tile_px)]
            n_pos = sum(bool(vrc.get(int(k))) for k in inside.label)
            rows.append({"row": r, "col": c, "y0": y0, "x0": x0, "height": t.shape[0], "width": t.shape[1],
                         "mean": float(t.mean()), "total": float(t.sum()), "positive_fraction": float((t > thr).mean()),
                         "nuclei": len(inside), "icp8_pos_nuclei": n_pos})  # fmt: skip
    return pd.DataFrame(rows)


def signal_around(signal: np.ndarray, labels: np.ndarray, vrc: dict[int, bool], bg: float = 0.0,
                  bin_px: float = 5.0, max_px: float = 100.0) -> pd.DataFrame:  # fmt: skip
    """How the signal falls off with the distance from the nearest ICP8+ nucleus, over the whole
    image: distance_px 0 is inside the ICP8+ nuclei; then each ring outside them up to that many
    pixels away (bin_px wide); mean, n_px."""
    sig = np.asarray(signal, dtype=float) - bg
    lab = np.asarray(labels)
    pos_ids = [k for k, v in vrc.items() if v]
    if not pos_ids:
        return pd.DataFrame(columns=["distance_px", "mean", "n_px"])
    inside = np.isin(lab, pos_ids)
    dist = fast.distance_transform_edt(~inside)
    keep = dist <= max_px
    bins = np.ceil(dist[keep] / bin_px).astype(int)  # (0: inside; k: (k-1, k] bins away)
    vals = sig[keep]
    n = np.bincount(bins)
    s = np.bincount(bins, weights=vals)
    ok = n > 0
    return pd.DataFrame({"distance_px": (np.arange(len(n)) * bin_px)[ok], "mean": (s / np.maximum(n, 1))[ok],
                         "n_px": n[ok]})  # fmt: skip


def falloff_px(profile: pd.DataFrame) -> float | None:
    """The distance at which the signal has fallen halfway from inside the ICP8+ nuclei to its
    level far from them (the last quarter of the profile); None if it does not fall."""
    if len(profile) < 4:
        return None
    near = float(profile["mean"].iloc[0])
    far = float(profile["mean"].iloc[-max(1, len(profile) // 4) :].mean())
    if near <= far:
        return None
    half = far + (near - far) / 2
    below = profile[profile["mean"] <= half]
    return float(below["distance_px"].iloc[0]) if len(below) else None


def surround(
    signal: np.ndarray,
    nuclei: np.ndarray,
    ring_px: int = 5,
    threshold: str | float = "triangle",
    sigma: float = 1.0,
    directions: int = 16,
) -> tuple[pd.DataFrame, float]:
    """How much a marker surrounds each nucleus: in a ring ring_px wide just outside it, the mean
    marker signal, the share of the ring's pixels above the threshold (`ring_positive`), and the
    share of `directions` equal angles around the nucleus's centre in which most of the ring is
    above it (`surround`, 0-1: 1 = all the way round). The signal is smoothed (Gaussian, sigma
    px) first, so single noisy pixels do not count. Returns the table and the threshold used."""
    from skimage.segmentation import expand_labels

    lab = np.asarray(nuclei)
    sig = filters.gaussian(np.asarray(signal, dtype=float), sigma, preserve_range=True) if sigma else signal
    thr = signal_threshold(sig, threshold)
    ring = expand_labels(lab, ring_px)
    ring[lab > 0] = 0
    ids = np.unique(lab[lab > 0])
    cols = ["label", "y", "x", "ring_px", "ring_mean", "ring_positive", "surround"]
    if not len(ids):
        return pd.DataFrame(columns=cols), thr
    centres = dict(zip(ids, ndi.center_of_mass(np.ones_like(lab), lab, ids), strict=True))
    rows = []
    for k, sl in enumerate(ndi.find_objects(ring)):
        lb = k + 1
        if sl is None or lb not in centres:
            continue
        m = ring[sl] == lb
        cy, cx = centres[lb]
        yy, xx = np.nonzero(m)
        ang = np.arctan2(yy + sl[0].start - cy, xx + sl[1].start - cx)
        sector = ((ang + np.pi) / (2 * np.pi) * directions).astype(int) % directions
        pos = sig[sl][m] > thr
        hit = np.bincount(sector, weights=pos, minlength=directions)
        n = np.bincount(sector, minlength=directions)
        covered = (hit[n > 0] / n[n > 0]) > 0.5
        rows.append((int(lb), float(cy), float(cx), int(m.sum()), float(sig[sl][m].mean()), float(pos.mean()),
                     float(covered.sum() / directions)))  # fmt: skip
    return pd.DataFrame(rows, columns=cols), thr


def cell_types(
    table: pd.DataFrame,
    vrc: dict[int, bool],
    min_surround: float = 0.5,
    positive: str = "NPC",
    negative: str = "neuron",
) -> pd.DataFrame:
    """Each nucleus of a surround() table named `positive` (marker around at least min_surround of
    it) or `negative`, with its ICP8 status (icp8_pos: True, False, or None if it has none) and a
    `group` such as "NPC ICP8+" (for overlays and counts)."""
    t = table.copy()
    t["cell_type"] = np.where(t["surround"] >= min_surround, positive, negative)
    t["icp8_pos"] = pd.Series([vrc.get(int(lb)) for lb in t["label"]], index=t.index, dtype=object)
    t["group"] = [f"{c} {'ICP8+' if v else 'ICP8-'}" if v is not None else f"{c} (no ICP8 call)"
                  for c, v in zip(t["cell_type"], t["icp8_pos"], strict=True)]  # fmt: skip
    return t


def cell_type_counts(t: pd.DataFrame, positive: str = "NPC", negative: str = "neuron") -> dict:
    """ICP8+ and ICP8- counts of each cell type in a cell_types() table, and their percentages."""

    def n(kind: str, v: bool | None = None) -> int:
        sel = t["cell_type"] == kind
        if v is not None:
            sel &= t["icp8_pos"].map(lambda x: x is not None and not pd.isna(x) and bool(x) == v)
        return int(sel.sum())

    def pct(a: int, b: int) -> float | None:
        return round(100 * a / b, 2) if b else None

    p, q_ = positive.lower(), negative.lower()
    out = {"nuclei": len(t), p: n(positive), q_: n(negative)}
    for kind, key in ((positive, p), (negative, q_)):
        out[f"{key}_icp8_pos"], out[f"{key}_icp8_neg"] = n(kind, True), n(kind, False)
    icp8_pos = out[f"{p}_icp8_pos"] + out[f"{q_}_icp8_pos"]
    out.update({
        f"pct_{p}": pct(out[p], len(t)),
        f"pct_icp8_pos_of_{p}": pct(out[f"{p}_icp8_pos"], out[f"{p}_icp8_pos"] + out[f"{p}_icp8_neg"]),
        f"pct_icp8_pos_of_{q_}": pct(out[f"{q_}_icp8_pos"], out[f"{q_}_icp8_pos"] + out[f"{q_}_icp8_neg"]),
        f"pct_{p}_of_icp8_pos": pct(out[f"{p}_icp8_pos"], icp8_pos),
        "no_icp8_call": int(t["icp8_pos"].isna().sum()) if len(t) else 0,
    })  # fmt: skip
    return out


# ---- ICP8 inside each nucleus: one compartment (VRC) or many puncta ------------------------------------
PATTERNS = ("vrc", "puncta", "none")


def vrc_compartments(
    signal: np.ndarray,
    nuclei: np.ndarray,
    vrc: dict[int, bool] | None = None,
    bg: float = 0.0,
    threshold: str | float = "otsu",
    min_area_px: int = 6,
    min_signal_fraction: float = 0.02,
    vrc_fraction: float = 0.15,
    dominance: float = 0.5,
    pixel_size: float | None = None,
) -> pd.DataFrame:
    """Each nucleus with its ICP8 (or any signal) and the compartments the signal forms inside it.

    The signal, background subtracted, is cut at `threshold` (otsu, triangle or a number, over the
    whole image, so nuclei can be compared); inside each nucleus the pieces above it that are at
    least `min_area_px` pixels are its compartments. A nucleus is called:

        none    the compartments cover less than `min_signal_fraction` of it (no real ICP8)
        vrc     one compartment dominates: the largest covers at least `vrc_fraction` of the
                nucleus and at least `dominance` of the compartment area (a replication compartment)
        puncta  otherwise: the signal is scattered over several smaller compartments

    One row per nucleus: `cell_id` (1, 2, 3 ... in label order, for referring to a cell), `label`
    (its number in the mask), where it is, its area, its signal, the compartments, and `pattern`.
    With `pixel_size` (um per pixel) the areas are also given in square micrometres."""
    sig = np.asarray(signal, dtype=float) - bg
    lab = np.asarray(nuclei)
    thr = signal_threshold(sig, threshold)
    rows = []
    for i, sl, mask in _objects(lab):
        inside = sig[sl]
        area = int(mask.sum())
        total = float(inside[mask].sum())
        pieces, _ = ndi.label((inside > thr) & mask)
        sizes = np.bincount(pieces.ravel())[1:]
        sizes = np.sort(sizes[sizes >= min_area_px])[::-1]
        covered, largest = int(sizes.sum()), int(sizes[0]) if len(sizes) else 0
        share = largest / area if area else 0.0
        if not len(sizes) or covered / max(area, 1) < min_signal_fraction:
            pattern = "none"
        elif share >= vrc_fraction and largest / max(covered, 1) >= dominance:
            pattern = "vrc"
        else:
            pattern = "puncta"
        ys, xs = np.nonzero(mask)
        rows.append({
            "label": int(i),
            "y": float(ys.mean() + sl[0].start), "x": float(xs.mean() + sl[1].start),
            "area_px": area,
            "signal_mean": round(total / max(area, 1), 4), "signal_integrated": round(total, 2),
            "compartments": int(len(sizes)),
            "compartment_area_px": covered,
            "largest_compartment_px": largest,
            "largest_of_nucleus": round(share, 4),
            "largest_of_compartments": round(largest / covered, 4) if covered else None,
            "occupancy": round(covered / max(area, 1), 4),
            "pattern": pattern,
            "icp8_pos": (vrc or {}).get(int(i)),
        })  # fmt: skip
    cols = ["cell_id", "label", "y", "x", "area_px", "signal_mean", "signal_integrated", "compartments",
            "compartment_area_px", "largest_compartment_px", "largest_of_nucleus", "largest_of_compartments",
            "occupancy", "pattern", "icp8_pos"]  # fmt: skip
    t = pd.DataFrame(rows, columns=[c for c in cols if c != "cell_id"])
    t.insert(0, "cell_id", np.arange(1, len(t) + 1))
    if pixel_size:
        for c in ("area_px", "compartment_area_px", "largest_compartment_px"):
            t[c.replace("_px", "_um2")] = (t[c] * pixel_size**2).round(4)
    return t


def compartments_image(signal: np.ndarray, nuclei: np.ndarray, level: float, min_area_px: int = 6) -> np.ndarray:
    """The compartments vrc_compartments() counts, as a label image (for drawing them on the image)."""
    pieces, _ = ndi.label((np.asarray(signal, dtype=float) > level) & (np.asarray(nuclei) > 0))
    sizes = np.bincount(pieces.ravel())
    keep = sizes >= min_area_px
    keep[0] = False
    return np.where(keep[pieces], pieces, 0)


def compartment_summary(t: pd.DataFrame, threshold: float | None = None) -> dict:
    """The numbers of a vrc_compartments() table for one image: how many nuclei of each pattern,
    and the middle (median) nucleus of each."""

    def med(sel, col) -> float | None:
        s = t.loc[sel, col].dropna() if len(t) else pd.Series(dtype=float)
        return round(float(s.median()), 4) if len(s) else None

    pos = t["icp8_pos"].map(lambda v: v is True) if len(t) else pd.Series(dtype=bool)
    out: dict = {"nuclei": len(t), "icp8_pos_nuclei": int(pos.sum()) if len(t) else 0}
    for p in PATTERNS:
        sel = t["pattern"] == p if len(t) else pd.Series(dtype=bool)
        out[f"{p}_nuclei"] = int(sel.sum()) if len(t) else 0
        out[f"pct_{p}"] = round(100 * float(sel.mean()), 2) if len(t) else None
        if p != "none":
            out[f"median_{p}_area_px"] = med(sel, "compartment_area_px")
    out["median_nucleus_area_px"] = med(slice(None), "area_px")
    out["median_signal_mean"] = med(slice(None), "signal_mean")
    out["median_compartments_when_puncta"] = med(t["pattern"] == "puncta" if len(t) else None, "compartments")
    if threshold is not None:
        out["threshold"] = round(float(threshold), 3)
    return out
