"""Processing one image (process_image) and a batch of images (run_batch), with output files."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import tifffile
from skimage import filters, segmentation
from skimage.segmentation import expand_labels

from recap.config import FilterConfig, PipelineConfig
from recap.filters import EXCLUSION_REASONS, apply_filters
from recap.io import exclusion_mask, load_channels
from recap.levels import settings_hash
from recap.logs import span
from recap.measure import infected_label_image, measure_nuclei, object_features, pct
from recap.qc import batch_qc, image_qc
from recap.segment import (
    combine,
    finish_labels,
    make_mask,
    model_labels,
    watershed_split,
)

log = logging.getLogger(__name__)


def save_qc(path: Path, dapi_n, vrc_n, labels, df, excluded_labels=None) -> None:
    """White = kept ICP8-, red = kept ICP8+, blue = excluded by filters."""
    rgb = np.zeros(dapi_n.shape + (3,), np.float32)
    rgb[..., 2], rgb[..., 1] = dapi_n, vrc_n
    if excluded_labels is not None and excluded_labels.any():
        rgb[segmentation.find_boundaries(excluded_labels, mode="inner")] = [0.25, 0.55, 1.0]
    b = segmentation.find_boundaries(labels, mode="outer")
    inf = expand_labels(infected_label_image(labels, df), 1) > 0
    rgb[b] = [1, 1, 1]
    rgb[b & inf] = [1, 0.2, 0.2]
    save_png(path, (rgb * 255).astype(np.uint8))


def save_png(path, rgb: np.ndarray) -> None:
    """An 8-bit picture as a PNG file. The pixels are what they would be at any compression level
    (PNG loses nothing); level 3 instead of the usual 6 writes a 2048 px picture in 0.4 s instead
    of 1.1 s for a file about 4 % larger."""
    from PIL import Image

    Image.fromarray(np.ascontiguousarray(rgb)).save(path, "PNG", compress_level=3)


def stage_counts(table) -> dict:
    """The stage columns of a summary row: n_stage_free/early/mid/late, n_active, pct_active, and the
    typical counts inside a nucleus (measure.stage_of)."""
    from recap.stats import of_stages

    v = of_stages(table) if table is not None and len(table) else {}
    return {
        "n_stage_free": v.get("stage_free"),
        "n_stage_early": v.get("stage_early"),
        "n_stage_mid": v.get("stage_mid"),
        "n_stage_late": v.get("stage_late"),
        "n_active": v.get("active"),
        "pct_active": v.get("pct_active"),
        "puncta_early_median": v.get("puncta_early_median"),
        "vrc_mid_mean": v.get("vrc_mid_mean"),
        "icp8_mean_median": v.get("icp8_mean_median"),
        "n_marker_pos": v.get("marker_pos"),
        "n_marker_neg": v.get("marker_neg"),
        "pct_marker_pos": v.get("pct_marker_pos"),
        **{
            f"n_marker_{sign}_{k}": v.get(f"marker_{sign}_{k}")
            for sign in ("pos", "neg")
            for k in ("free", "early", "mid", "late")
        },
        "n_overlapping": v.get("overlapping"),
    }


@dataclass
class Result:
    labels: np.ndarray
    table: pd.DataFrame
    dapi_n: np.ndarray
    vrc_n: np.ndarray
    n_small_bodies: int = 0
    excluded_labels: np.ndarray | None = None
    excluded: pd.DataFrame | None = None
    n_excluded: dict[str, int] = field(default_factory=dict)
    merges: list = field(default_factory=list)  # keep last of those built positionally
    vrc_labels: np.ndarray | None = None  # each nucleus's VRC under the nucleus's label (measure.find_vrcs)
    under: np.ndarray | None = None  # the parts of nuclei hidden beneath others (recap.overlap); None: no overlap
    marker_mask: np.ndarray | None = None  # where the marker channel is positive (measure.find_marker_mask)


# Settings that change the first (expensive) stage; tuning reruns it only when one of these changes.
MODEL_STAGE_SETTINGS = ("normalization",) + tuple(
    f"segmentation.{k}"
    for k in ("method", "diameter", "sigma", "threshold_method", "close_radius", "min_area", "h",
              "stardist_model", "stardist_scale", "prob_thresh", "nms_thresh", "allow_overlap")
)  # fmt: skip


@dataclass
class Stage1:
    """Output of the first stage: normalised channels, combined channel and the raw segmentation."""

    dapi_n: np.ndarray
    vrc_n: np.ndarray
    comb: np.ndarray
    smoothed: np.ndarray
    raw: np.ndarray
    under: np.ndarray | None = None  # the hidden parts of the raw segmentation's nuclei (recap.overlap)


def segment_stage(cfg: PipelineConfig, dapi, vrc) -> Stage1:
    """Normalise, combine and segment (StarDist / classical): the slow part."""
    seg = cfg.segmentation.resolved()
    dapi_n, vrc_n, comb = combine(dapi, vrc, cfg.normalization)
    if seg.method == "classical":
        sm, mask = make_mask(comb, seg)
        raw = watershed_split(mask, seg)
    else:
        sm = filters.gaussian(comb, seg.sigma) if seg.sigma > 0 else comb
        raw, under = model_labels(comb, seg, with_under=True)
        return Stage1(dapi_n, vrc_n, comb, sm, raw, under)
    return Stage1(dapi_n, vrc_n, comb, sm, raw)


def finish_stage(cfg: PipelineConfig, s1: Stage1, dapi, vrc, neuron=None) -> Result:
    """Fragment merging, measurement, filters and the ICP8+ call on a first-stage result: the fast part."""
    seg = cfg.segmentation.resolved()
    labels, n_small, merges = finish_labels(
        s1.raw, s1.smoothed, seg, s1.vrc_n, cfg.fragments, cfg.measurement.vrc_threshold
    )
    under = None
    if s1.under is not None and len(s1.under):
        from recap import overlap

        under = overlap.remap(s1.under, s1.raw, labels)  # (the nuclei as clean-up renumbered and merged them)
    res = measure_and_filter(cfg, labels, s1.comb, dapi, vrc, s1.dapi_n, s1.vrc_n, neuron, n_small, under=under)
    res.merges = merges
    return res


def process_image(cfg: PipelineConfig, dapi, vrc, neuron=None) -> Result:
    """Segment, measure and filter one image (2D channel arrays). Pure: writes nothing, prints nothing.

    The settings are used as given; call cfg.segmentation.resolved() first only if you need the
    derived values in your own code (process_image resolves them itself)."""
    return finish_stage(cfg, segment_stage(cfg, dapi, vrc), dapi, vrc, neuron)


def measure_and_filter(
    cfg: PipelineConfig,
    labels,
    comb,
    dapi,
    vrc,
    dapi_n,
    vrc_n,
    neuron=None,
    n_small: int = 0,
    filters_cfg: FilterConfig | None = None,
    under=None,
) -> Result:
    f = filters_cfg or cfg.filters
    table = measure_nuclei(labels, dapi, vrc, vrc_n, cfg.measurement, neuron, under)
    marker = None
    if neuron is not None:  # nuclei first, then what is asked of each nucleus: the marker mask names its cell type
        from recap.measure import cell_type_columns, find_marker_mask

        marker = find_marker_mask(neuron, cfg.measurement)
        table = cell_type_columns(table, labels, marker, cfg.measurement, under)
    feats = object_features(labels, comb, exclusion_mask(labels.shape, cfg.input.exclude_regions), f.border_px)
    if not table.empty:
        table = table.merge(feats, on="label", how="left")
    kept_lab, kept, excl_lab, excl, counts = apply_filters(labels, table, f)
    from recap.measure import find_vrcs, vrc_columns

    vrc_lab = find_vrcs(kept_lab, vrc_n, cfg.measurement)
    if excl is not None and len(excl) and excl_lab is not None:  # (the excluded table has the same columns)
        excl = vrc_columns(excl, find_vrcs(excl_lab, vrc_n, cfg.measurement), cfg.measurement)
    res = Result(kept_lab, vrc_columns(kept, vrc_lab, cfg.measurement), dapi_n, vrc_n, n_small, excl_lab, excl, counts)
    res.vrc_labels = vrc_lab
    res.marker_mask = marker
    if under is not None and len(under):
        from recap import overlap

        kept_under = overlap.remap(under, labels, kept_lab)  # (what the filters dropped is gone from it too)
        res.under = kept_under if len(kept_under) else None
    return res


ProgressFn = Callable[[int, int, Path, dict[str, Any]], None]

SUMMARY_COLUMNS = (
    (
        "image",
        "counting_method",
        "n_nuclei",
        "n_icp8_pos",
        "n_icp8_neg",
        "pct_icp8_pos",
        "n_vrc",
        "pct_vrc",
        "n_stage_free",
        "n_stage_early",
        "n_stage_mid",
        "n_stage_late",
        "n_active",
        "pct_active",
        "puncta_early_median",
        "vrc_mid_mean",
        "icp8_mean_median",
        "n_marker_pos",
        "n_marker_neg",
        "pct_marker_pos",
        *(f"n_marker_{sign}_{k}" for sign in ("pos", "neg") for k in ("free", "early", "mid", "late")),
        "n_overlapping",
        "n_nuclei_low",
        "n_nuclei_high",
        "n_icp8_pos_low",
        "n_icp8_pos_high",
        "qc_flags",
        "n_small_bodies",
        "n_fragment_merges",
        "n_filtered",
    )
    + tuple(f"n_excluded_{k}" for k in EXCLUSION_REASONS)
    + ("saturated_dapi_fraction", "saturated_vrc_fraction", "vrc_background", "median_edge_sharpness")
    + ("settings", "overridden", "settings_reason")
)


def check_channels(cfg: PipelineConfig, n_channels: int, name: str = "This image") -> None:
    """A clear message when the settings name a channel the image does not have."""
    from recap.errors import ConfigError

    inp = cfg.input
    used = {"DAPI": inp.dapi_channel, "ICP8": inp.vrc_channel, "marker": inp.neuron_channel}
    bad = {k: c for k, c in used.items() if c is not None and c >= n_channels}
    if bad:
        raise ConfigError(
            f"{name} has {n_channels} channel(s) (0 to {n_channels - 1}), but its settings use "
            + ", ".join(f"channel {c} for {k}" for k, c in bad.items())
            + ". Choose its stains again: open the image, step 2 Channels > Change stains... (terminal: recap "
            "channels IMAGE dapi=N icp8=M)."
        )


def process_channels(cfg: PipelineConfig, img: np.ndarray) -> Result:
    """Process a loaded (channel, y, x) array using the channel indices from cfg.input."""
    check_channels(cfg, len(img))
    n_idx = cfg.input.neuron_channel
    return process_image(
        cfg, img[cfg.input.dapi_channel], img[cfg.input.vrc_channel], img[n_idx] if n_idx is not None else None
    )


def process_file(cfg: PipelineConfig, path: Path) -> Result:
    """Load one image file (with exclude_regions blanked) and count it (the workspace's pipeline)."""
    img = load_channels(path, cfg.input.exclude_regions)
    check_channels(cfg, len(img), Path(path).name)
    return count_image(cfg, img, Path(path).name)


# The pipeline module that counts images, when it is not recap's own (recap.modules): set by the
# runner for a workspace's run (use_pipeline), else None.
# fingerprints: {image file name: its own fingerprint}, for images counted with another version of the
# method's module than the newest (pinned per image: recap.steps); versions: {name: "module version hash"}
_PIPELINE: dict = {"fn": None, "fingerprint": "", "method": "hsv1-nuclei", "fingerprints": {}, "versions": {}}


def fingerprint_of(name: str) -> str:
    """The counting method's fingerprint for one image: its own version of the module if it has one."""
    return _PIPELINE["fingerprints"].get(name, _PIPELINE["fingerprint"])


@contextlib.contextmanager
def use_pipeline(fn, fingerprint: str, method: str | None = None, fingerprints: dict | None = None,
                 versions: dict | None = None):  # fmt: skip
    """Count with a module's method while inside: fn(cfg, channels, name) -> Result
    (modules.manager.ModuleCounter); fn None: recap's own pipeline."""
    before = dict(_PIPELINE)
    _PIPELINE.update(fn=fn, fingerprint=fingerprint, method=method or _PIPELINE["method"],
                     fingerprints=dict(fingerprints or {}), versions=dict(versions or {}))  # fmt: skip
    try:
        yield
    finally:
        _PIPELINE.update(before)


def count_image(cfg: PipelineConfig, img: np.ndarray, name: str = "image") -> Result:
    """Count one loaded image: recap's own pipeline, or the workspace's pipeline module."""
    fn = _PIPELINE["fn"]
    if fn is None:
        return process_channels(cfg, img)
    return fn(cfg, img, name)


def _count_one(p: Path, cfg: PipelineConfig, fn, model_root: str | None = None):
    """Load and count one image: (Result, image shape, image QC). Also run in worker processes."""
    if model_root:
        from recap.modelpath import use_model_root

        use_model_root(Path(model_root))
    img = load_channels(p, cfg.input.exclude_regions)
    check_channels(cfg, len(img), Path(p).name)
    with use_pipeline(fn, _PIPELINE["fingerprint"]):
        res = count_image(cfg, img, Path(p).name)
    return res, list(img.shape), image_qc(cfg, res, img)


def _counted(paths, settings, cache, jobs, model_root, cancel):
    """(i, path, (Result, shape, qc) or the exception) for each image, in order; images counted in
    `jobs` worker processes when jobs > 1 (stops submitting new ones when cancel() is True)."""
    fn = _PIPELINE["fn"]
    if jobs <= 1 or len(paths) - len(cache) <= 1:
        for i, p in enumerate(paths, 1):
            if cancel is not None and cancel():
                yield i, p, None
                return
            cfg = settings(p)
            try:
                with span("image {name}", name=Path(p).name, method=cfg.segmentation.method):
                    if p in cache:
                        img = load_channels(p, cfg.input.exclude_regions)
                        yield i, p, (cache[p], list(img.shape), image_qc(cfg, cache[p], img))
                        continue
                    out = _count_one(p, cfg, fn)
            except Exception as e:  # noqa: BLE001  (keep the batch going)
                log.exception("Failed on %s", p)
                out = e
            yield i, p, out
        return
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool

    broken = False

    log.info("Counting %d image(s) in %d worker processes", len(paths), jobs)
    with ProcessPoolExecutor(max_workers=jobs, mp_context=mp.get_context("spawn")) as ex:
        futures = {}
        for p in paths:
            if p not in cache:
                futures[p] = ex.submit(_count_one, p, settings(p), fn, model_root)
        for i, p in enumerate(paths, 1):
            if cancel is not None and cancel():
                for f in futures.values():
                    f.cancel()
                yield i, p, None
                return
            cfg = settings(p)
            try:
                if p in cache:
                    img = load_channels(p, cfg.input.exclude_regions)
                    out = (cache[p], list(img.shape), image_qc(cfg, cache[p], img))
                elif broken:
                    out = _count_one(p, cfg, fn)
                else:
                    try:
                        out = futures[p].result()
                    except BrokenProcessPool:  # (a worker died: out of memory, killed...): go on here
                        log.warning("The worker processes stopped; counting the remaining images one at a time")
                        broken = True
                        out = _count_one(p, cfg, fn)
            except Exception as e:  # noqa: BLE001
                log.error("Failed on %s: %r", p, e)
                out = e
            yield i, p, out


def run_batch(
    cfg: PipelineConfig,
    paths: list[Path],
    out_dir: Path,
    stamp: str,
    cache: dict[Path, Result] | None = None,
    progress: ProgressFn | None = None,
    cancel: Callable[[], bool] | None = None,
    settings_for: Callable[[Path], Any] | None = None,
    image_dir: Callable[[Path], Path] | None = None,
    jobs: int = 1,
    model_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Process every image and write the per-image and batch outputs into out_dir (per-image
    outputs into image_dir(path) instead, if given: a workspace's processed/.../<image>/).

    progress(i, n, path, info) is called after each image (info is that image's summary, or
    {"error": ...}); if cancel() returns True the batch stops before the next image and the
    outputs of the images already done are still written. settings_for(path) gives an image's
    own settings (a levels.Resolved: workspace / batch / image levels); None = cfg for all.
    jobs > 1: images are counted in that many worker processes at once (each loads its own copy
    of the model, so memory use grows with jobs); outputs are still written here, in order."""
    cache = cache or {}
    base_cfg = cfg
    images_log, tables = [], []
    resolved_of: dict[Path, Any] = {}

    def settings(p: Path) -> PipelineConfig:
        if p not in resolved_of:
            resolved_of[p] = settings_for(p) if settings_for is not None else None
        return resolved_of[p].cfg if resolved_of[p] is not None else base_cfg

    for i, p, counted in _counted(paths, settings, cache, jobs, str(model_root) if model_root else None, cancel):
        if counted is None:
            log.warning("Batch cancelled after %d of %d image(s)", i - 1, len(paths))
            images_log.append({"cancelled": [str(q) for q in paths[i - 1 :]]})
            break
        resolved = resolved_of.get(p)
        cfg = settings(p)
        if isinstance(counted, Exception):
            images_log.append({"image": str(p), "error": repr(counted)})
            if progress:
                progress(i, len(paths), p, images_log[-1])
            continue
        res, shape, qc = counted
        outputs = {}
        folder = image_dir(p) if image_dir is not None else out_dir
        folder.mkdir(parents=True, exist_ok=True)
        stem = folder / p.stem
        table = res.table.copy()
        table.insert(0, "image", p.name)
        table.to_csv(f"{stem}_nuclei.csv", index=False)
        outputs["table"] = f"{stem}_nuclei.csv"
        if res.merges:
            pd.DataFrame(res.merges).assign(image=p.name).to_csv(f"{stem}_merges.csv", index=False)
            outputs["merges"] = f"{stem}_merges.csv"
        if res.excluded is not None and len(res.excluded):
            ex = res.excluded.copy()
            ex.insert(0, "image", p.name)
            ex.to_csv(f"{stem}_excluded.csv", index=False)
            outputs["excluded"] = f"{stem}_excluded.csv"
        if cfg.output.save_labels:
            tifffile.imwrite(f"{stem}_labels.tif", res.labels.astype(np.uint16))
            outputs["labels"] = f"{stem}_labels.tif"
            if res.vrc_labels is not None:  # (a module's pipeline finds none: found when first needed)
                tifffile.imwrite(f"{stem}_vrc.tif", res.vrc_labels.astype(np.uint16))
                outputs["vrc"] = f"{stem}_vrc.tif"
            if getattr(res, "under", None) is not None:  # nuclei that overlap: their hidden parts
                from recap import overlap

                saved = overlap.save(f"{stem}_labels.tif", res.labels, res.under)
                if saved is not None:
                    outputs["under"] = str(saved)
            if getattr(res, "marker_mask", None) is not None:
                tifffile.imwrite(f"{stem}_marker.tif", (np.asarray(res.marker_mask) > 0).astype(np.uint8))
                outputs["marker"] = f"{stem}_marker.tif"
            if res.excluded_labels is not None and res.excluded_labels.any():
                tifffile.imwrite(f"{stem}_excluded_labels.tif", res.excluded_labels.astype(np.uint16))
                outputs["excluded_labels"] = f"{stem}_excluded_labels.tif"
        if cfg.output.save_qc:
            save_qc(Path(f"{stem}_qc.png"), res.dapi_n, res.vrc_n, res.labels, res.table, res.excluded_labels)
            outputs["qc"] = f"{stem}_qc.png"
        n_inf = int(table.icp8_pos.sum()) if len(table) else 0
        n_uninf = len(table) - n_inf
        n_excl = len(res.excluded) if res.excluded is not None else 0
        log.info(
            "%s: %d nuclei, %d infected, %d uninfected; %d fragments merged; %d small bodies and "
            "%d filtered nuclei excluded %s",
            p.name,
            len(table),
            n_inf,
            n_uninf,
            len(res.merges),
            res.n_small_bodies,
            n_excl,
            {k: v for k, v in res.n_excluded.items() if v},
        )
        images_log.append(
            {
                "image": str(p),
                "counting_method": _PIPELINE["method"],
                # (a module's method: "module version hash" this image was counted with, its own version)
                "counting_module": _PIPELINE["versions"].get(p.name),
                "shape": shape,
                "n_nuclei": len(table),
                "n_icp8_pos": n_inf,
                "n_icp8_neg": n_uninf,
                "pct_icp8_pos": pct(n_inf, len(table)),
                "n_vrc": int(table.has_vrc.sum()) if "has_vrc" in table.columns and len(table) else None,
                "pct_vrc": pct(int(table.has_vrc.sum()), len(table)) if "has_vrc" in table.columns else None,
                **stage_counts(table),
                "n_small_bodies": res.n_small_bodies,
                "n_fragment_merges": len(res.merges),
                "n_filtered": n_excl,
                **{f"n_excluded_{k}": res.n_excluded.get(k, 0) for k in EXCLUSION_REASONS},
                **qc,
                "settings": resolved.label if resolved is not None else "settings file",
                "settings_hash": settings_hash(cfg, fingerprint_of(p.name)),
                "overridden": resolved.overridden if resolved is not None else [],
                "settings_reason": resolved.reason if resolved is not None else None,
                "outputs": outputs,
            }
        )
        if resolved is not None and resolved.overridden:
            log.info("%s: own settings (%s): %s", p.name, resolved.label, ", ".join(resolved.overridden))
        if images_log[-1]["qc_flags"]:
            log.warning("%s: QC flags: %s", p.name, ", ".join(images_log[-1]["qc_flags"]))
        tables.append(table)
        if progress:
            progress(i, len(paths), p, images_log[-1])
    cfg = base_cfg
    batch_qc(images_log, cfg)
    for d in images_log:
        if "blurry_vs_batch" in d.get("qc_flags", []):
            log.warning(
                "%s: QC flag: blurry_vs_batch (sharpness %.4f)", Path(d["image"]).name, d["median_edge_sharpness"]
            )
    if tables:
        pd.concat(tables, ignore_index=True).to_csv(out_dir / f"all_nuclei_{stamp}.csv", index=False)
    ok = [d for d in images_log if "n_nuclei" in d]
    if ok:
        rows = [{k: (";".join(d[k]) if k in ("qc_flags", "overridden") else d[k]) for k in SUMMARY_COLUMNS} for d in ok]
        pd.DataFrame(rows, columns=list(SUMMARY_COLUMNS)).to_csv(out_dir / f"image_summary_{stamp}.csv", index=False)
    return images_log


process = process_image  # backwards-compatible name
