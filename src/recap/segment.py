"""Channel combination and nuclear segmentation (classical, StarDist, Cellpose), merging and small-body removal."""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from scipy import ndimage as ndi
from skimage import filters, measure, morphology, segmentation
from skimage.segmentation import expand_labels, relabel_sequential

from recap.config import FragmentConfig, NormalizationConfig, SegmentationConfig
from recap.geometry import circ_of, ellipse_residual, fit_ellipse, outline_mask
from recap.modelpath import model_path

log = logging.getLogger(__name__)


def normalize(img: np.ndarray, rng: tuple[float, float]) -> np.ndarray:
    a, b = rng
    return np.clip((img - a) / (b - a + 1e-8), 0, 1).astype(np.float32)


def vrc_range_for(vrc: np.ndarray, norm: NormalizationConfig) -> tuple[float, float]:
    if norm.vrc_range is not None:
        return norm.vrc_range
    return tuple(float(v) for v in np.percentile(vrc, (1, 99.8)))


def combine(dapi, vrc, norm: NormalizationConfig):
    dapi_n = normalize(dapi, tuple(np.percentile(dapi, norm.dapi_percentiles)))
    vrc_n = normalize(vrc, vrc_range_for(vrc, norm))
    return dapi_n, vrc_n, np.maximum(dapi_n, norm.vrc_weight * vrc_n)


_THRESHOLDS: dict[str, Callable] = {
    "otsu": filters.threshold_otsu,
    "li": filters.threshold_li,
    "triangle": filters.threshold_triangle,
}


def drop_small(arr: np.ndarray, min_area: int) -> np.ndarray:
    lab = measure.label(arr) if arr.dtype == bool else arr
    keep = np.bincount(lab.ravel()) >= min_area
    keep[0] = False
    out = np.where(keep[lab], lab, 0)
    return out > 0 if arr.dtype == bool else out


def make_mask(comb, seg: SegmentationConfig):
    sm = filters.gaussian(comb, seg.sigma) if seg.sigma > 0 else comb
    mask = sm > _THRESHOLDS[seg.threshold_method](sm)
    if seg.close_radius:
        mask = ndi.binary_closing(mask, morphology.disk(seg.close_radius), border_value=0)
    mask = ndi.binary_fill_holes(mask)
    return sm, drop_small(mask, seg.min_area)


def watershed_split(mask, seg: SegmentationConfig) -> np.ndarray:
    dist = filters.gaussian(ndi.distance_transform_edt(mask), 2)
    seeds = measure.label(morphology.h_maxima(dist, seg.h))
    return segmentation.watershed(-dist, seeds, mask=mask)


_MODELS: dict[str, Any] = {}


_CELLPOSE_GPU_OFF: str | None = None  # why the graphics card is no longer tried in this process


def cellpose_device() -> tuple[bool, str]:
    """(run Cellpose on a graphics card?, what it runs on, in words). A card is used when PyTorch can
    use one here: an NVIDIA card (CUDA; needs the add-on's or environment's PyTorch for NVIDIA cards
    and a driver) or an Apple GPU (MPS). Otherwise the processor: also after the card failed once in
    this process, and with RECAP_CELLPOSE_DEVICE=cpu."""
    import os

    if os.environ.get("RECAP_CELLPOSE_DEVICE", "auto").strip().lower() == "cpu":
        return False, "the processor (RECAP_CELLPOSE_DEVICE=cpu)"
    if _CELLPOSE_GPU_OFF:
        return False, f"the processor (the graphics card failed: {_CELLPOSE_GPU_OFF})"
    try:
        import torch

        if torch.cuda.is_available():
            return True, f"the graphics card ({torch.cuda.get_device_name(0)})"
        backends = getattr(torch, "backends", None)
        mps = getattr(backends, "mps", None)
        if mps is not None and mps.is_available():
            return True, "the graphics card (Apple GPU)"
        built = bool(getattr(getattr(backends, "cuda", None), "is_built", lambda: False)())
    except Exception as e:  # noqa: BLE001  (a broken driver or build must not stop Cellpose: the processor works)
        return False, f"the processor (the graphics card cannot be used: {type(e).__name__}: {str(e)[:120]})"
    if built:
        return False, "the processor (no NVIDIA graphics card or driver found)"
    return False, "the processor (this PyTorch is for processors only)"


def cellpose_model(path: str | None, gpu: bool = False):
    found = model_path(path)
    path = str(found) if found else path
    key = f"cellpose:{path}:{'gpu' if gpu else 'cpu'}"
    if key not in _MODELS:
        from cellpose import models

        _MODELS[key] = models.CellposeModel(gpu=gpu, pretrained_model=path) if path else models.CellposeModel(gpu=gpu)
    return _MODELS[key]


def cellpose_eval(model: str | None, img, diameter, say=None) -> np.ndarray:
    """Segment with Cellpose on the graphics card when there is one, else on the processor. If the
    card fails (out of memory, a driver problem), the image is done again on the processor and the
    card is left alone for the rest of this process. `say(text)`: what is happening, for people."""
    global _CELLPOSE_GPU_OFF
    say = say or (lambda text: None)
    gpu, what = cellpose_device()
    h, w = np.asarray(img).shape[-2:]
    wait = "seconds" if gpu else "minutes"
    say(f"segmenting a {w} x {h} image on {what} ({wait}; no progress to show)")
    if gpu:
        try:
            return cellpose_model(model, True).eval(img, diameter=diameter)[0].astype(np.int32)
        except Exception as e:  # noqa: BLE001  (whatever the card or its driver raises: the processor still works)
            _CELLPOSE_GPU_OFF = f"{type(e).__name__}: {str(e).strip().splitlines()[0][:160] if str(e).strip() else ''}"
            log.warning("Cellpose on the graphics card failed (%s): running on the processor", _CELLPOSE_GPU_OFF)
            for key in [k for k in _MODELS if k.startswith("cellpose:") and k.endswith(":gpu")]:
                del _MODELS[key]
            try:
                import torch

                torch.cuda.empty_cache()
            except Exception:  # noqa: BLE001, S110
                pass
            say(f"the graphics card failed ({_CELLPOSE_GPU_OFF}): again on the processor (minutes)")
    return cellpose_model(model, False).eval(img, diameter=diameter)[0].astype(np.int32)


def cellpose_labels(comb, seg: SegmentationConfig) -> np.ndarray:
    from recap.stardist_worker import cellpose_worker

    remote = cellpose_worker()  # the app, or a Python without Cellpose: its helper process
    if remote is not None:
        found = model_path(seg.cellpose_model)
        model = str(found) if found else seg.cellpose_model
        return remote.call("cellpose", img=np.asarray(comb), model=model, diameter=seg.diameter)
    return cellpose_eval(seg.cellpose_model, comb, seg.diameter)


def keras_models_dir() -> Path:
    """Where Keras keeps downloaded models (~/.keras/models, or $KERAS_HOME/models)."""
    return Path(os.path.expanduser(os.environ.get("KERAS_HOME", "~/.keras"))) / "models"


def unlink_extracted_models(root: Path | None = None) -> list[Path]:
    """Copy each pretrained StarDist model Keras extracted (`<key>/<key>_extracted`) to the folder
    csbdeep looks for (`<key>/<key>`), where that is missing. csbdeep (0.8, with Keras >= 3.6) makes
    that folder a symbolic link, which Windows refuses without Developer Mode or admin rights
    ([WinError 1314] A required privilege is not held by the client). Returns the folders made."""
    made = []
    base = (root or keras_models_dir()) / "StarDist2D"
    for ext in sorted(base.glob("*/*_extracted")) if base.is_dir() else []:
        target = ext.with_name(ext.name[: -len("_extracted")])
        if ext.is_dir() and not target.exists() and not target.is_symlink():
            shutil.copytree(ext, target)
            made.append(target)
    return made


def _pretrained(cls, name: str):
    """cls.from_pretrained(name), working around csbdeep's symbolic link on Windows (see
    unlink_extracted_models)."""
    try:
        return cls.from_pretrained(name)
    except OSError as e:
        if not unlink_extracted_models():
            raise
        log.info("pretrained StarDist model copied instead of linked (%s)", e)
        return cls.from_pretrained(name)


def stardist_model(name: str):
    found = model_path(name)
    key = str(found) if found else name  # (by absolute path: two workspaces' v1 are different models)
    if key not in _MODELS:
        from stardist.models import StarDist2D

        if found is None and ("/" in name or "\\" in name):
            raise ValueError(f"StarDist model folder not found: {name} (relative to the workspace folder)")
        _MODELS[key] = (
            StarDist2D(None, name=found.name, basedir=str(found.parent)) if found else _pretrained(StarDist2D, name)
        )
        if _MODELS[key] is None:
            raise ValueError(f"unknown StarDist model '{name}'")
    return _MODELS[key]


def stardist_labels(comb, seg: SegmentationConfig, with_under: bool = False):
    """StarDist's label image. with_under: (labels, under), under being the parts of its shapes that
    lie beneath another nucleus (recap.overlap) when segmentation.allow_overlap is on, else None.
    StarDist predicts a whole star-convex shape per nucleus and shapes may overlap; its label image
    gives each pixel to one of them only."""
    from recap.stardist_worker import worker

    overlap_on = bool(with_under and seg.allow_overlap)
    remote = worker()
    if remote is not None:  # the app: StarDist runs in its helper process (recap.stardist_worker)
        found = model_path(seg.stardist_model)
        extra = {"overlap": True} if overlap_on else {}
        out = np.asarray(remote.predict(np.asarray(comb), str(found) if found else seg.stardist_model,
                                        seg.stardist_scale, seg.prob_thresh, seg.nms_thresh, **extra))  # fmt: skip
        lab, under = (out[0], out[1:]) if out.ndim == 3 else (out, None)
        return (lab, under if overlap_on else None) if with_under else lab
    from csbdeep.utils import normalize as csb_normalize

    model = stardist_model(seg.stardist_model)
    lab, details = model.predict_instances(
        csb_normalize(comb, 1, 99.8), scale=seg.stardist_scale, prob_thresh=seg.prob_thresh, nms_thresh=seg.nms_thresh
    )
    lab = lab.astype(np.int32)
    if not with_under:
        return lab
    return lab, (stardist_under(lab, details) if overlap_on else None)


def stardist_under(lab: np.ndarray, details: dict) -> np.ndarray:
    """The hidden parts of StarDist's shapes (recap.overlap.from_shapes): details["coord"] holds
    each nucleus's polygon (rows, columns), in the order of the labels 1, 2, ..."""
    from skimage import draw

    from recap import overlap

    shapes = {}
    for i, c in enumerate(np.asarray(details.get("coord", []))):
        shapes[i + 1] = draw.polygon(c[0], c[1], lab.shape)
    return overlap.from_shapes(lab, shapes)


def model_labels(comb, seg: SegmentationConfig, with_under: bool = False):
    """The model's label image; with_under: (labels, hidden parts or None), see stardist_labels."""
    if seg.method == "stardist":
        return stardist_labels(comb, seg, with_under)
    lab = cellpose_labels(comb, seg)
    return (lab, None) if with_under else lab


def split_small(labels: np.ndarray, min_area: int) -> tuple[np.ndarray, int]:
    """Remove objects below min_area; return relabelled nuclei and the number removed."""
    counts = np.bincount(labels.ravel())
    small = np.flatnonzero((counts < min_area) & (counts > 0))
    small = small[small > 0]
    out = labels.copy()
    out[np.isin(out, small)] = 0
    return relabel_sequential(out)[0], int(len(small))


def merge_weak_boundaries(labels, img, ratio: float) -> np.ndarray:
    """Merge touching regions whose shared border is about as bright as the dimmer region."""
    border: dict[tuple[int, int], list[float]] = {}
    shifts = [
        ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
        ((slice(None), slice(None, -1)), (slice(None), slice(1, None))),
    ]
    for sa, sb in shifts:
        la, lb = labels[sa], labels[sb]
        m = (la != lb) & (la > 0) & (lb > 0)
        for p, q, v in zip(la[m], lb[m], (img[sa][m] + img[sb][m]) / 2):
            border.setdefault((min(p, q), max(p, q)), []).append(v)

    means = {r.label: r.intensity_mean for r in measure.regionprops(labels, img)}
    parent = {lab: lab for lab in means}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for (p, q), vals in border.items():
        if np.median(vals) >= ratio * min(means[p], means[q]):
            parent[find(p)] = find(q)
    lut = np.zeros(labels.max() + 1, dtype=np.int32)
    for lab in means:
        lut[lab] = find(lab)
    return relabel_sequential(lut[labels])[0]


def fill_each(labels) -> np.ndarray:
    out = np.zeros_like(labels)
    for r in measure.regionprops(labels):
        filled = ndi.binary_fill_holes(r.image)
        out[r.slice][filled & (out[r.slice] == 0)] = r.label
    return out


def _adjacent_pairs(labels: np.ndarray, gap: int) -> dict[int, set[int]]:
    ex = expand_labels(labels, gap) if gap else labels
    adj: dict[int, set[int]] = {}
    for sa, sb in [
        ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
        ((slice(None), slice(None, -1)), (slice(None), slice(1, None))),
    ]:
        a, b = ex[sa], ex[sb]
        m = (a != b) & (a > 0) & (b > 0)
        for p_, q_ in set(zip(a[m].tolist(), b[m].tolist())):
            adj.setdefault(p_, set()).add(q_)
            adj.setdefault(q_, set()).add(p_)
    return adj


def _merge_candidate(labels, c, n, bbox_c, bbox_n, vrc_n, fc: FragmentConfig, gap: int):
    """Geometry of the merged object c+n (bridging gaps up to `gap` px), without touching other labels."""
    H, W = labels.shape
    pad = gap + 2
    y0, x0 = max(min(bbox_c[0], bbox_n[0]) - pad, 0), max(min(bbox_c[1], bbox_n[1]) - pad, 0)
    y1, x1 = min(max(bbox_c[2], bbox_n[2]) + pad, H), min(max(bbox_c[3], bbox_n[3]) + pad, W)
    win = labels[y0:y1, x0:x1]
    mc, mn = win == c, win == n
    m = mc | mn
    closed = ndi.binary_closing(np.pad(m, gap + 1), morphology.disk(max(gap, 1)))[
        gap + 1 : -(gap + 1), gap + 1 : -(gap + 1)
    ]
    closed = ndi.binary_fill_holes(closed | m) & ((win == 0) | m)
    lab_, nlab = ndi.label(closed)
    if nlab != 1:
        return None
    r = measure.regionprops(closed.astype(np.uint8))[0]
    ys, xs = np.nonzero(outline_mask(np.pad(closed, 1)))
    e = fit_ellipse(xs.astype(float), ys.astype(float))
    bridge = (ndi.binary_dilation(mc, iterations=2) & ndi.binary_dilation(mn, iterations=2)) | (closed & ~m)
    bridge &= closed
    vb = float(np.median(vrc_n[y0:y1, x0:x1][bridge])) if bridge.any() else 0.0
    return dict(
        window=(y0, y1, x0, x1),
        mask=closed,
        area=float(r.area),
        solidity=float(r.solidity),
        circularity=circ_of(r.area, r.perimeter),
        fit_error=ellipse_residual(xs.astype(float), ys.astype(float), e) if e is not None else np.inf,
        vrc_bridge=vb,
    )


def fragment_merge(
    labels: np.ndarray, vrc_n: np.ndarray, fc: FragmentConfig, mode: str, vrc_threshold: float, min_area: int
) -> tuple[np.ndarray, list[dict]]:
    """Rejoin pieces of split nuclei. A candidate (small or irregular object) is merged with the
    adjacent object that gives the most convex result, if the merged object
      shape: solidity >= min_solidity, not less convex than the less convex piece, ellipse fit ok
      size : area within area_percentiles of non-candidate objects
      vrc  : (mode shape_vrc) median normalised ICP8 across the junction >= vrc_threshold
    Repeats up to max_iterations (a nucleus split in three needs two rounds)."""
    if mode == "off" or labels.max() == 0:
        return labels, []
    labels = labels.copy()
    records: list[dict] = []
    ref = None
    for it in range(1, fc.max_iterations + 1):
        props = {r.label: r for r in measure.regionprops(labels)}
        info = {
            l: dict(area=r.area, solidity=r.solidity, circ=circ_of(r.area, r.perimeter), bbox=r.bbox)
            for l, r in props.items()
        }
        areas = np.array([v["area"] for v in info.values()])
        med = np.median(areas[areas >= min_area]) if (areas >= min_area).any() else np.median(areas)
        cand = {
            l
            for l, v in info.items()
            if v["area"] < fc.candidate_area_ratio * med or v["circ"] < fc.candidate_circularity
        }
        if ref is None:  # size reference fixed from the first pass
            non = np.array([v["area"] for l, v in info.items() if l not in cand])
            ref = tuple(np.percentile(non, fc.area_percentiles)) if len(non) >= 10 else (0, np.inf)
        adj = _adjacent_pairs(labels, fc.gap_px)
        proposals = []
        for c in sorted(cand, key=lambda l: info[l]["area"]):
            best = None
            for n in adj.get(c, ()):
                g = _merge_candidate(labels, c, n, info[c]["bbox"], info[n]["bbox"], vrc_n, fc, fc.gap_px)
                if g is None:
                    continue
                ok = (
                    g["solidity"] >= fc.min_solidity
                    and g["solidity"] >= min(info[c]["solidity"], info[n]["solidity"])
                    and g["fit_error"] <= fc.max_fit_error
                    and ref[0] <= g["area"] <= ref[1]
                    and (mode != "shape_vrc" or g["vrc_bridge"] >= vrc_threshold)
                )
                if ok and (best is None or g["solidity"] > best[2]["solidity"]):
                    best = (c, n, g)
            if best:
                proposals.append(best)
        used: set[int] = set()
        n_applied = 0
        for c, n, g in sorted(proposals, key=lambda t: -t[2]["solidity"]):
            if c in used or n in used:
                continue
            keep = n if info[n]["area"] >= info[c]["area"] else c
            y0, y1, x0, x1 = g["window"]
            labels[y0:y1, x0:x1][g["mask"]] = keep
            used |= {c, n}
            n_applied += 1
            records.append(
                dict(
                    iteration=it,
                    piece=int(c),
                    into=int(n),
                    piece_area=int(info[c]["area"]),
                    into_area=int(info[n]["area"]),
                    merged_area=int(g["area"]),
                    merged_solidity=round(g["solidity"], 3),
                    merged_fit_error=round(g["fit_error"], 3),
                    vrc_bridge=round(g["vrc_bridge"], 3),
                    y=float(props[keep].centroid[0]),
                    x=float(props[keep].centroid[1]),
                )
            )
        if n_applied == 0:
            break
    return relabel_sequential(labels)[0], records


def finish_labels(
    raw: np.ndarray,
    sm: np.ndarray,
    seg: SegmentationConfig,
    vrc_n: np.ndarray | None = None,
    fc: FragmentConfig | None = None,
    vrc_threshold: float = 0.3,
) -> tuple[np.ndarray, int, list[dict]]:
    labels = merge_weak_boundaries(raw, sm, seg.merge_ratio) if seg.merge else raw
    labels = fill_each(labels)
    merges: list[dict] = []
    if seg.fragment_merge != "off" and vrc_n is not None:
        labels, merges = fragment_merge(
            labels, vrc_n, fc or FragmentConfig(), seg.fragment_merge, vrc_threshold, seg.min_area
        )
    labels, n_small = split_small(labels, seg.min_area)
    return labels, n_small, merges
