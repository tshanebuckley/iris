"""Corrected masks and their ICP8+ / ICP8- marks (no Qt).

A corrected mask is a person's outlines of an image's nuclei (Fix outlines tab). It belongs to
the image, whichever counting method drew the outlines that were corrected. Each nucleus is ICP8+
or ICP8-: by recap's call from ICP8 (measure.measure_nuclei with the image's settings), unless a
person marked it, and the mark wins. Marks are saved with the mask (masks.vrc in recap.db,
{label: true for ICP8+, false for ICP8-}).

measure_mask() gives the table that belongs to a corrected mask, so a mask and its table always
match: one row per nucleus of that mask, with recap's measurements and the ICP8 call it uses.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from recap.compat import read_table
from recap.config import PipelineConfig


def clean_marks(marks: dict | None, labels: np.ndarray | None = None) -> dict[int, bool]:
    """Marks as {label: bool}, without labels that are no longer in the mask."""
    out = {int(k): bool(v) for k, v in (marks or {}).items() if v is not None}
    if labels is not None and out:
        present = set(np.unique(labels).tolist())
        out = {k: v for k, v in out.items() if k in present}
    return out


_measured: dict[bytes, pd.DataFrame] = {}  # the last few tables made, by what they were made from
_MEASURED_KEPT = 4


def _measured_key(labels, img, cfg, marks, under, marker, vrc_mask) -> bytes:
    """What a table is made from, as one key: the image, the masks, the settings and the marks."""
    import hashlib

    from recap import overlap
    from recap.memo import digest

    h = hashlib.sha256()
    h.update(digest(img))
    # (masks as numbers, whatever they are stored as: the same mask read back from its file, as
    # 16-bit, is the same mask; no hidden parts is the same as none given)
    for a in (labels, marker, vrc_mask):
        h.update(b"-" if a is None else digest(np.asarray(a).astype(np.int32, copy=False)))
    h.update(digest(overlap.as_under(under, np.shape(labels))))
    h.update(cfg.model_dump_json().encode())
    h.update(repr(sorted((int(k), bool(v)) for k, v in clean_marks(marks).items())).encode())
    return h.digest()


def measure_mask(
    labels: np.ndarray,
    img: np.ndarray,
    cfg: PipelineConfig,
    marks: dict | None = None,
    under=None,
    marker=None,
    vrc_mask=None,
) -> pd.DataFrame:
    """measure_mask_now(), kept: one edit by an assistant measured the same masks three times (to
    save them, to count them, to draw them), most of what the edit took. The last few tables are
    kept by what they were made from (the image, the masks, the settings, the marks), and a copy is
    given: the same masks are measured once."""
    try:
        key = _measured_key(labels, img, cfg, marks, under, marker, vrc_mask)
    except (TypeError, ValueError, AttributeError):
        return measure_mask_now(labels, img, cfg, marks, under, marker, vrc_mask)  # (something no key can be made of)
    if key in _measured:
        _measured[key] = _measured.pop(key)  # (used last: kept longest)
        return _measured[key].copy()
    df = measure_mask_now(labels, img, cfg, marks, under, marker, vrc_mask)
    _measured[key] = df.copy()
    while len(_measured) > _MEASURED_KEPT:
        _measured.pop(next(iter(_measured)))
    return df


def measure_mask_now(
    labels: np.ndarray,
    img: np.ndarray,
    cfg: PipelineConfig,
    marks: dict | None = None,
    under=None,
    marker=None,
    vrc_mask=None,
) -> pd.DataFrame:
    """The table of a corrected mask: recap's measurements of each nucleus (measure_nuclei, with the
    image's settings), `icp8_call` (recap's call: the nucleus's mean ICP8 against
    measurement.icp8_min_mean), `icp8_marked` (a person's choice for that nucleus, or empty) and
    `icp8_pos`: the person's choice where there is one, else recap's call; a nucleus with a VRC is
    ICP8+ whatever else. under: the hidden parts of nuclei that overlap (recap.overlap). marker:
    the marker mask to name cell types by (None: found now, when the image has a marker channel).
    vrc_mask: the VRC mask (a person's; None: found now with the settings)."""
    from recap.measure import measure_nuclei
    from recap.pipeline import check_channels
    from recap.segment import combine

    check_channels(cfg, len(img))
    dapi, vrc = img[cfg.input.dapi_channel], img[cfg.input.vrc_channel]
    neuron = img[cfg.input.neuron_channel] if cfg.input.neuron_channel is not None else None
    _, vrc_n, _ = combine(dapi, vrc, cfg.normalization)
    df = measure_nuclei(np.asarray(labels).astype(np.int32), dapi, vrc, vrc_n, cfg.measurement, neuron, under)
    if neuron is not None:
        from recap.measure import cell_type_columns, find_marker_mask

        if marker is None:
            marker = find_marker_mask(neuron, cfg.measurement)
        df = cell_type_columns(df, labels, marker, cfg.measurement, under)
    marks = clean_marks(marks)
    if not len(df):
        return df.assign(icp8_call=pd.Series(dtype=bool), icp8_marked=pd.Series(dtype=object))
    from recap.measure import EARLY, FREE, find_vrcs, vrc_columns

    if vrc_mask is None:
        vrc_mask = find_vrcs(np.asarray(labels).astype(np.int32), vrc_n, cfg.measurement)
    call = df["icp8_pos"].astype(bool).to_numpy()
    df = vrc_columns(df, vrc_mask, cfg.measurement)  # (has_vrc, stage; a nucleus with a VRC is ICP8+)
    has = df["has_vrc"].astype(bool).to_numpy()
    df["icp8_call"] = call | has
    df["icp8_marked"] = pd.Series([marks.get(int(lab)) for lab in df["label"]], index=df.index, dtype=object)
    chosen = [c if m is None else bool(m) for m, c in zip(df["icp8_marked"], df["icp8_call"], strict=True)]
    df["icp8_pos"] = np.asarray(chosen, bool) | has
    # without a VRC the stage follows the call: ICP8+ is early, ICP8- is ICP8 free
    df.loc[~has, "stage"] = np.where(df["icp8_pos"].to_numpy()[~has], EARLY, FREE)
    return df


def classes(labels: np.ndarray, table: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(ICP8+ nuclei, ICP8- nuclei) as label images, from a table's `icp8_pos` column."""
    pos_ids = table.loc[table["icp8_pos"].astype(bool), "label"].to_numpy() if len(table) else np.array([], int)
    pos = np.isin(labels, pos_ids)
    return np.where(pos, labels, 0), np.where((labels > 0) & ~pos, labels, 0)


def counts(table: pd.DataFrame) -> dict[str, Any]:
    n = len(table)
    pos = int(table["icp8_pos"].astype(bool).sum()) if n else 0
    marked = int(table["icp8_marked"].notna().sum()) if n and "icp8_marked" in table else 0
    return {"nuclei": n, "icp8_pos": pos, "icp8_neg": n - pos, "marked": marked}


MaskAndTable = tuple[np.ndarray | None, pd.DataFrame | None, str, dict[int, bool]]


def mask_and_table(
    ws, sha: str, channels: np.ndarray, cfg: PipelineConfig | None, method: str | None = None, source: str = "auto"
) -> MaskAndTable:
    """An image's mask with the table that belongs to it: (labels, table, where from, ICP8 marks).

    source "auto": its corrected mask if it has one (the table measured here, ICP8: the person's
    marks, else recap's call), else the latest run of the counting method (default: the active
    one), whose mask and table were made together; "corrected" or "run" to choose. (None, None,
    "", {}) when there is neither. The Masks tab, analyses and training all use this."""
    from pathlib import Path

    import tifffile

    from recap.errors import RecapError

    if source not in ("auto", "corrected", "run"):
        raise RecapError(f"source must be auto, corrected or run, not {source!r}")
    corrected = ws.corrected_mask(sha) if source in ("auto", "corrected") else None
    if corrected is not None and Path(corrected["path"]).is_file():
        labels = tifffile.imread(corrected["path"])
        table = corrected_table(ws, corrected, channels, cfg)
        return (
            labels,
            table,
            f"corrected mask {corrected['number']} ({corrected.get('edited_by') or '?'})",
            corrected["vrc"],
        )
    if source == "corrected":
        raise RecapError(f"{ws.image_path(sha).name} has no corrected mask")
    method = method or ws.active_method()
    runs = [r for r in ws.image(sha)["results"] if r.get("counting_method") == method]
    if runs:
        r = runs[-1]
        lp, tp = ws.abs(r.get("labels_path")), ws.abs(r.get("table_path"))
        if lp is not None and tp is not None and Path(lp).is_file() and Path(tp).is_file():
            labels, table = tifffile.imread(lp), read_table(tp)
            if "has_vrc" not in table.columns and cfg is not None:  # (counted before 5.10, or by a module)
                from recap.measure import vrc_columns

                try:
                    table = vrc_columns(table, find_vrc_mask(labels, channels, cfg), cfg.measurement)
                except (RecapError, ValueError, IndexError):
                    pass
            from recap.measure import with_stage

            table = with_stage(table, cfg.measurement if cfg is not None else None)
            return labels, table, f"{method} run {r.get('stamp')}", {}
    return None, None, "", {}


def find_vrc_mask(labels: np.ndarray, img: np.ndarray, cfg: PipelineConfig) -> np.ndarray:
    """The VRCs recap finds in a nucleus mask with the image's settings (measure.find_vrcs)."""
    from recap.measure import find_vrcs
    from recap.pipeline import check_channels
    from recap.segment import combine

    check_channels(cfg, len(img))
    _, vrc_n, _ = combine(img[cfg.input.dapi_channel], img[cfg.input.vrc_channel], cfg.normalization)
    return find_vrcs(np.asarray(labels).astype(np.int32), vrc_n, cfg.measurement)


# ---- a corrected mask's numbers are made once (5.15.2) ----------------------------------------------
# The table of a corrected mask is measured when the mask is saved and kept beside it
# (<mask>_nuclei.csv). From then on that file is the mask's results: a newer recap, or settings
# changed since, do not alter the numbers of masks a person already saved or approved. Only saving
# the masks again (or running the image again and approving that) makes new numbers.
def frozen_file(mask_path) -> Path:
    p = Path(mask_path)
    return p.with_name(p.stem + "_nuclei.csv")


def measure_corrected(mask: dict, channels: np.ndarray, cfg: PipelineConfig, vrc_file=None) -> pd.DataFrame:
    """Measure a saved corrected mask now: mask["path"] with its marks (mask["vrc"]), the hidden
    parts of overlapping nuclei and the marker mask saved beside it, and its VRC mask (vrc_file)."""
    import tifffile

    from recap import overlap

    path = Path(mask["path"])
    labels = tifffile.imread(path)
    under, marker = overlap.load(path, labels.shape), saved_marker(path, labels.shape)
    vrc = tifffile.imread(vrc_file) if vrc_file is not None and Path(vrc_file).is_file() else None
    return measure_mask(labels, channels, cfg, clean_marks(mask.get("vrc")), under, marker, vrc)  # (their VRCs decide)


def freeze(mask: dict, channels: np.ndarray, cfg: PipelineConfig, vrc_file=None) -> pd.DataFrame:
    """Measure a corrected mask and keep the table beside it as its results (frozen_file)."""
    table = measure_corrected(mask, channels, cfg, vrc_file)
    f = frozen_file(mask["path"])
    try:
        table.to_csv(f, index=False)
    except OSError:
        pass
    return table


def corrected_table(ws, mask: dict, channels: np.ndarray, cfg: PipelineConfig | None) -> pd.DataFrame | None:
    """The table of a saved corrected mask (a row of Workspace.image()["masks"], its path absolute):
    the one kept beside it. A mask saved before 5.15.2 has none: it is measured once, now, and kept;
    if that differs from the counts recorded when it was approved, a note beside it says so
    (<mask>_nuclei.note.txt, shown with the image's results)."""
    path = Path(ws.abs(mask["path"]) or mask["path"])
    f = frozen_file(path)
    if f.is_file():
        try:
            return _as_measured(read_table(f))
        except (OSError, ValueError):
            pass
    if cfg is None:
        return None
    table = freeze({**mask, "path": path}, channels, cfg, ws.abs(mask.get("vrc_path")))
    was = {k: v for k, v in (mask.get("counts") or {}).items() if v is not None}
    now = {"nuclei": len(table), "icp8_pos": int(table["icp8_pos"].astype(bool).sum()) if len(table) else 0}
    if "has_vrc" in table.columns:
        now["vrc"] = int(table["has_vrc"].astype(bool).sum())
    changed = {k: (was[k], now[k]) for k in was if k in now and was[k] != now[k]}
    if changed:
        from recap import __version__

        text = (
            f"These masks were saved by an earlier recap. Measured again by recap {__version__}, once: "
            + ", ".join(f"{k} {a} -> {b}" for k, (a, b) in changed.items())
            + ". The numbers are kept from now on."
        )
        try:
            f.with_suffix(".note.txt").write_text(text, encoding="utf-8")
        except OSError:
            pass
    return table


def _as_measured(table: pd.DataFrame) -> pd.DataFrame:
    """A table read back from its file with the types it was measured with: a person's mark is
    True, False or None (a file gives text or an empty cell)."""
    if "icp8_marked" in table.columns:
        said = {"true": True, "false": False, True: True, False: False}
        marks = [None if v is None or v != v else said.get(str(v).strip().lower()) for v in table["icp8_marked"]]
        table = table.assign(icp8_marked=pd.Series(marks, index=table.index, dtype=object))
    return table


def frozen_note(mask_path) -> str | None:
    f = frozen_file(mask_path).with_suffix(".note.txt")
    try:
        return f.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def marker_file(mask_path) -> Path:
    """Where the marker mask that goes with a mask file is saved (a run's <name>_labels.tif:
    <name>_marker.tif; a corrected mask: <its name>_marker.tif)."""
    p = Path(mask_path)
    stem = p.stem[: -len("_labels")] if p.stem.endswith("_labels") else p.stem
    return p.with_name(stem + "_marker.tif")


def saved_marker(mask_path, shape=None) -> np.ndarray | None:
    """The marker mask saved with a mask file (bool), or None."""
    import tifffile

    f = marker_file(mask_path) if mask_path is not None else None
    if f is None or not f.is_file():
        return None
    m = np.asarray(tifffile.imread(f)) > 0
    return m if shape is None or m.shape == tuple(shape) else None


def mask_extras(ws, sha: str, channels, cfg: PipelineConfig | None, drafts: bool = True) -> tuple:
    """(under, marker mask) that go with the image's mask as the editor shows it (the latest
    corrected mask, a draft too, else the active method's run): the hidden parts of overlapping
    nuclei (or None) and the marker mask (saved, else found now when there is a marker channel)."""
    from recap import overlap

    edited, program, _ = ws.latest_masks(sha)
    corrected = ws.corrected_mask(sha, drafts=drafts)
    path = Path(corrected["path"]) if corrected is not None and Path(corrected["path"]).is_file() else program
    if path is None or not Path(path).is_file():
        return None, None
    under = overlap.load(path)
    marker = saved_marker(path)
    if marker is None and cfg is not None and cfg.input.neuron_channel is not None:
        from recap.measure import find_marker_mask

        if cfg.input.neuron_channel < len(channels):
            marker = find_marker_mask(channels[cfg.input.neuron_channel], cfg.measurement)
    return under, marker


def vrc_mask(ws, sha: str, channels: np.ndarray, cfg: PipelineConfig | None, method: str | None = None,
             source: str = "auto", drafts: bool = False) -> np.ndarray | None:  # fmt: skip
    """The VRC mask that goes with an image's nucleus mask (chosen as mask_and_table chooses it): the
    one a person saved with a corrected mask, else the run's, else found now. drafts: the latest
    corrected mask even if it is not approved (the editor). None when the image has no mask."""
    from pathlib import Path

    import tifffile

    corrected = ws.corrected_mask(sha, drafts=drafts) if source in ("auto", "corrected") else None
    if corrected is not None and Path(corrected["path"]).is_file():
        drawn = ws.abs(corrected.get("vrc_path"))
        if drawn is not None and Path(drawn).is_file():
            return tifffile.imread(drawn)
        return find_vrc_mask(tifffile.imread(corrected["path"]), channels, cfg) if cfg is not None else None
    method = method or ws.active_method()
    runs = [r for r in ws.image(sha)["results"] if r.get("counting_method") == method]
    if not runs:
        return None
    lp = ws.abs(runs[-1].get("labels_path"))
    if lp is None or not Path(lp).is_file():
        return None
    saved = Path(str(lp).replace("_labels.tif", "_vrc.tif"))
    if saved.is_file() and saved != Path(lp):
        return tifffile.imread(saved)
    return find_vrc_mask(tifffile.imread(lp), channels, cfg) if cfg is not None else None
