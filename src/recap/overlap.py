"""Nuclei that overlap. A mask is a label image (one nucleus per pixel: the one on top) plus, where
nuclei overlap, the labels hidden beneath it: `under`, an int32 array (planes, rows, columns), 0 where
nothing is hidden. A nucleus is one mask: every pixel of its label, on top or under. Where two
nuclei overlap the smaller one is on top, so a nucleus inside another can be seen and clicked.

Most code needs the label image only (it is a valid mask by itself: the view from above). What
measures intensities uses `coverage`: where k nuclei are projected onto one pixel the signal is the
sum of all of them, so each nucleus is given 1/k of it (the raw sums are kept beside it).

The hidden parts are saved beside a mask file as `<name>_under.tif`; a mask without overlap has none.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


def empty(shape) -> np.ndarray:
    return np.zeros((0, *shape[-2:]), np.int32)


def as_under(under, shape) -> np.ndarray:
    """`under` as (planes, rows, columns) int32 for a mask of this shape; anything else: no overlap."""
    if under is None:
        return empty(shape)
    under = np.asarray(under)
    if under.ndim == 2:
        under = under[None]
    if under.ndim != 3 or under.shape[-2:] != tuple(shape[-2:]):
        return empty(shape)
    return under.astype(np.int32, copy=False)


def coverage(labels: np.ndarray, under=None) -> np.ndarray:
    """How many nuclei are projected onto each pixel (0: background)."""
    cov = (np.asarray(labels) > 0).astype(np.int32)
    under = as_under(under, labels.shape)
    return cov + (under > 0).sum(0).astype(np.int32) if len(under) else cov


def full_mask(labels: np.ndarray, under, lab: int) -> np.ndarray:
    """Every pixel of one nucleus, on top or under another."""
    under = as_under(under, labels.shape)
    out = np.asarray(labels) == lab
    return out | (under == lab).any(0) if len(under) else out


def hidden_labels(under) -> list[int]:
    """The nuclei that have a part hidden under another."""
    return [int(v) for v in np.unique(under) if v] if under is not None and np.size(under) else []


def put_under(under: np.ndarray, mask: np.ndarray, lab: int) -> np.ndarray:
    """`under` with nucleus lab hidden at the pixels of mask (in the first plane free there)."""
    todo = np.asarray(mask, bool).copy()
    for k in range(len(under)):
        if not todo.any():
            return under
        free = todo & (under[k] == 0)
        under[k][free] = lab
        todo &= ~free
    while todo.any():
        plane = np.zeros(todo.shape, np.int32)
        plane[todo] = lab
        under = np.concatenate([under, plane[None]])
        todo[:] = False
    return under


def tidy(labels: np.ndarray, under) -> np.ndarray:
    """`under` in order: no label hidden under itself or twice at a pixel, none of a nucleus that is
    gone, entries in the lowest plane, empty planes dropped."""
    under = as_under(under, labels.shape)
    if not len(under):
        return under
    under = under.copy()
    present = np.zeros(int(max(labels.max(), under.max())) + 1, bool)
    present[np.unique(labels)] = True
    present[np.unique(under)] = True  # (a nucleus wholly under another is still a nucleus)
    present[0] = False
    under[under == labels[None]] = 0
    for k in range(1, len(under)):
        for j in range(k):
            under[k][under[k] == under[j]] = 0
    for k in range(1, len(under)):  # sink entries into free lower planes
        for j in range(k):
            move = (under[k] > 0) & (under[j] == 0)
            under[j][move] = under[k][move]
            under[k][move] = 0
    keep = [k for k in range(len(under)) if under[k].any()]
    return under[keep] if keep else empty(labels.shape)


def n_nuclei(labels: np.ndarray, under=None) -> int:
    ids = set(np.unique(labels).tolist()) | set(hidden_labels(under))
    return len(ids - {0})


def overlap_pairs(labels: np.ndarray, under) -> int:
    """Pixels where more than one nucleus is projected."""
    return int((coverage(labels, under) > 1).sum())


def from_shapes(labels: np.ndarray, shapes: dict[int, tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    """`under` for a label image whose nuclei have full shapes ({label: (rows, columns) of all its
    pixels}, e.g. StarDist's polygons): what of a shape lies on another nucleus is hidden under it."""
    under = empty(labels.shape)
    for lab, (rr, cc) in shapes.items():
        ok = (rr >= 0) & (rr < labels.shape[0]) & (cc >= 0) & (cc < labels.shape[1])
        rr, cc = rr[ok], cc[ok]
        hid = (labels[rr, cc] != lab) & (labels[rr, cc] > 0)
        if hid.any():
            mask = np.zeros(labels.shape, bool)
            mask[rr[hid], cc[hid]] = True
            under = put_under(under, mask, int(lab))
    return under


def remap(under, before: np.ndarray, after: np.ndarray) -> np.ndarray:
    """`under` of the label image `before`, for `after`: the same nuclei renumbered, merged or dropped
    by clean-up and filters. Each old nucleus becomes the new one most of its pixels went to."""
    under = as_under(under, before.shape)
    if not len(under):
        return under
    lut = np.zeros(int(max(before.max(), under.max())) + 1, np.int32)
    m = before > 0
    pairs, n = np.unique(np.stack([before[m], after[m]]), axis=1, return_counts=True)
    best: dict[int, tuple[int, int]] = {}
    for (old, new), k in zip(pairs.T, n, strict=True):
        if k > best.get(int(old), (0, 0))[1]:
            best[int(old)] = (int(new), int(k))
    for old, (new, _) in best.items():
        lut[old] = new
    out = lut[under]
    out[:, after == 0] = 0  # (nothing hides under background)
    return tidy(after, out)


def sidecar(mask_path) -> Path:
    p = Path(mask_path)
    return p.with_name(p.stem + "_under.tif")


def save(mask_path, labels: np.ndarray, under) -> Path | None:
    """Write the hidden parts beside a mask file (nothing, and None, without overlap)."""
    import tifffile

    under = tidy(np.asarray(labels), under)
    if not len(under):
        return None
    path = sidecar(mask_path)
    tifffile.imwrite(path, under.astype(np.uint16))
    return path


def load(mask_path, shape=None) -> np.ndarray | None:
    """The hidden parts saved beside a mask file, or None."""
    import tifffile

    path = sidecar(mask_path) if mask_path is not None else None
    if path is None or not path.is_file():
        return None
    under = np.asarray(tifffile.imread(path))
    if under.ndim == 2:
        under = under[None]
    if shape is not None and under.shape[-2:] != tuple(shape[-2:]):
        return None
    return under.astype(np.int32)
