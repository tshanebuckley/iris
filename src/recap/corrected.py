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


def measure_mask(labels: np.ndarray, img: np.ndarray, cfg: PipelineConfig, marks: dict | None = None) -> pd.DataFrame:
    """The table of a corrected mask: recap's measurements of each nucleus (measure_nuclei, with the
    image's settings), `icp8_call` (recap's call), `icp8_marked` (a person's mark, or empty) and
    `icp8_pos`: the mark where there is one, else recap's call."""
    from recap.measure import measure_nuclei
    from recap.pipeline import check_channels
    from recap.segment import combine

    check_channels(cfg, len(img))
    dapi, vrc = img[cfg.input.dapi_channel], img[cfg.input.vrc_channel]
    neuron = img[cfg.input.neuron_channel] if cfg.input.neuron_channel is not None else None
    _, vrc_n, _ = combine(dapi, vrc, cfg.normalization)
    df = measure_nuclei(np.asarray(labels).astype(np.int32), dapi, vrc, vrc_n, cfg.measurement, neuron)
    marks = clean_marks(marks)
    if not len(df):
        return df.assign(icp8_call=pd.Series(dtype=bool), icp8_marked=pd.Series(dtype=object))
    df["icp8_call"] = df["icp8_pos"].astype(bool)
    df["icp8_marked"] = [marks.get(int(lab)) for lab in df["label"]]
    df["icp8_pos"] = [m if m is not None else c for m, c in zip(df["icp8_marked"], df["icp8_call"], strict=True)]
    from recap.measure import find_vrcs, vrc_columns

    return vrc_columns(df, find_vrcs(np.asarray(labels).astype(np.int32), vrc_n, cfg.measurement), cfg.measurement)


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
        table = measure_mask(labels, channels, cfg, corrected["vrc"]) if cfg is not None else None
        drawn = ws.abs(corrected.get("vrc_path"))
        if table is not None and drawn is not None and Path(drawn).is_file():
            from recap.measure import vrc_columns

            table = vrc_columns(table, tifffile.imread(drawn), cfg.measurement)  # (the VRCs a person approved decide)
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
