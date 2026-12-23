"""What recap's marimo notebooks read from a workspace (recap.notebooks/), kept here so the notebooks
stay short, people can use the same functions in their own notebooks, and it is all tested.

    find_workspace(given, notebook_dir)   the workspace a notebook works on
    images(ws, method)                    one row per image: batch, state, step, counts, % ICP8+, approved counts
    saved_analyses(ws)                    every analysis result saved in the workspace (module, analysis,
                                          source, image, files)
    load_analysis(ws, module, analysis)   those results pooled: (numbers per image, table rows of all
                                          images), with image and batch columns
    analyses(ws)                          the analyses the workspace's modules offer, with parameters
    image_context(ws, image)              an image as analyses see it (channels, mask, settings)
    run_live(ctx, module, analysis, params, ws)   an analysis on one image, without saving
    composite(ctx)                        the image as RGB for display (DAPI blue, ICP8 green, marker red)
    outlines(labels)                      the mask's outlines, for drawing over the image
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from recap.compat import modern_keys, read_table
from recap.errors import RecapError


def find_workspace(given: str | None = None, notebook_dir: str | Path | None = None):
    """The workspace: the one given (`recap notebook` passes it), else $RECAP_WORKSPACE, else the
    workspace the notebook sits in (workspace/notebooks/<name>.py), else the current folder's."""
    from recap.workspace import Workspace

    for cand in (given, os.environ.get("RECAP_WORKSPACE")):
        if cand:
            return Workspace(Path(cand))
    for start in [Path(notebook_dir)] if notebook_dir else []:
        for p in [start, *start.parents]:
            if (p / "recap.yaml").is_file():
                return Workspace(p)
    for p in [Path.cwd(), *Path.cwd().parents]:
        if (p / "recap.yaml").is_file():
            return Workspace(p)
    raise RecapError("no recap workspace found: open this notebook with `recap notebook -w <workspace>`")


def open_image(ws) -> str | None:
    """The name of the image open in recap's app for this workspace (or opened there last), if any."""
    from recap.usersettings import load_settings

    sha = (load_settings().get("last_images") or {}).get(str(ws.root))
    if not sha:
        return None
    try:
        return ws.image_path(sha).name
    except (RecapError, KeyError, OSError):
        return None


def images(ws, method: str | None = None) -> pd.DataFrame:
    """One row per image of a counting method (default: the active one)."""
    rows = ws.status(method)
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["name", "batch", "state", "step", "n_nuclei", "n_icp8_pos", "pct_icp8_pos",
                                     "approved_nuclei", "approved_icp8_pos", "sha256"])  # fmt: skip
    df["batch"] = df["batch"].fillna("(none)")
    n = pd.to_numeric(df.get("n_nuclei"), errors="coerce")
    df["pct_icp8_pos"] = (100 * pd.to_numeric(df.get("n_icp8_pos"), errors="coerce") / n.where(n > 0)).round(2)
    from recap import workflow

    df["step"] = [workflow.progress(r) for r in rows]  # the step each image is at, or "approved"
    said = [r.get("approved_counts") or {} for r in rows]  # what an approved corrected mask says
    df["approved_nuclei"] = pd.array([s.get("nuclei") for s in said], dtype="Int64")
    df["approved_icp8_pos"] = pd.array([s.get("icp8_pos") for s in said], dtype="Int64")
    fields = ws.metadata_fields()
    meta = df["metadata"] if "metadata" in df.columns else pd.Series([{}] * len(df))
    for f in fields:  # one column per metadata field (viral_strain, moi...); empty where an image has none
        if f not in df.columns:
            df[f] = [(m or {}).get(f) for m in meta]
    keep = ["name", "batch", "stains", *fields, "state", "step", "n_nuclei", "n_icp8_pos", "pct_icp8_pos",
            "approved_nuclei", "approved_icp8_pos", "qc_flags", "sha256"]  # fmt: skip
    return df[[c for c in dict.fromkeys(keep) if c in df.columns]]


def results_by_source(ws, method: str | None = None, images: list[str] | None = None) -> pd.DataFrame:
    """Every image's results by who made the masks, one row per image and source: "automatic" (the
    counting method's own), "assistant" (an AI agent's, if one worked on the image), "corrected"
    (what a person approved), "draft" (a person's correction not approved yet). Columns: image,
    method, source, what, mask_file, by, at, approved_by, in_use (the one analyses use), then the
    measures (nuclei, icp8_pos, pct_icp8_pos, vrc...). Each image's rows are also kept as
    results_by_source.csv beside the method's results (recap.stats.record). images: file names
    (default: every image that was counted)."""
    from recap import stats
    from recap.errors import RecapError

    out = []
    for r in ws.status(method):
        if r["state"] in ("ignored", "not run") or (images is not None and r["name"] not in images):
            continue
        try:
            out.append(stats.by_source(ws, r["sha256"], method))
            stats.record_quietly(ws, r["sha256"], method)
        except (RecapError, OSError, ValueError):
            continue
    if not out:
        return pd.DataFrame(columns=["image", "method", "source", "what", "mask_file", "by", "at", "approved_by",
                                     "in_use", "nuclei", "icp8_pos", "pct_icp8_pos"])  # fmt: skip
    return pd.concat(out, ignore_index=True)


SOURCE_COLUMNS = {
    "source": "Who made the masks these numbers come from: automatic (the counting method), assistant (an AI "
    "agent), corrected (approved by a person), draft (a person's correction, not approved yet).",
    "what": "The source in words: the run, or the mask's number, who saved it and whether it is approved.",
    "mask_file": "The mask's file in the workspace (every source keeps its own).",
    "by": "Who made the masks: the method, the assistant's name, or the person.",
    "at": "When they were made.",
    "approved_by": "The person who approved them (empty: not approved).",
    "in_use": "True for the source that statistics and analyses use for this image.",
}


def metadata(ws) -> pd.DataFrame:
    """One row per image with its metadata fields as columns (image, batch, then the fields): what the
    lab recorded about it (strain, MOI, age...). Join it to any table by image."""
    rows = [r for r in ws.status() if r["state"] != "ignored"]
    fields = ws.metadata_fields()
    return pd.DataFrame(
        [{"image": r["name"], "batch": r.get("batch") or "(none)"}
         | {f: (r.get("metadata") or {}).get(f) for f in fields}
         for r in rows],
        columns=["image", "batch", *fields],
    )  # fmt: skip


def metadata_columns(ws) -> dict[str, str]:
    """{field: meaning} for the workspace's metadata fields (for explain())."""
    from recap.config import METADATA_SUGGESTED

    return {f: METADATA_SUGGESTED.get(f, "Metadata the lab entered for the image.") for f in ws.metadata_fields()}


def saved_analyses(ws, module: str | None = None, analysis: str | None = None) -> pd.DataFrame:
    """Every saved analysis result: module, analysis, source, image, batch, state ("current" or
    "out of date": what made it changed since, recap.modules.pins), why, json, csv (or None)."""
    from recap.modules.manager import ModuleManager

    batches = {r["sha256"]: r.get("batch") or "(none)" for r in ws.status()}
    rows = []
    for r in ModuleManager(ws.root).saved_results(ws, module, analysis):
        csv = Path(r["json"]).with_suffix(".csv")
        rows.append({**{k: r[k] for k in ("module", "source", "analysis", "image", "state", "why", "json")},
                     "batch": batches.get(r["sha256"], "(none)"), "csv": csv if csv.is_file() else None})  # fmt: skip
    cols = ["module", "source", "analysis", "image", "batch", "state", "why", "json", "csv"]
    return pd.DataFrame(rows, columns=cols)


def load_analysis(ws, module: str, analysis: str, source: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """An analysis's saved results across the workspace: (numbers, table).

    numbers  one row per image: image, batch, source, state and why (current, or out of date and why),
             its metadata fields (as now; viral_strain, moi...), the analysis's numbers, its params (as JSON)
    table    every image's table rows, with image, batch and source columns first
    source   only results from this source ("corrected" or a counting method); default: all
    """
    saved = saved_analyses(ws, module, analysis)
    if source:
        saved = saved[saved.source == source]
    nums, tables = [], []
    now = {r["name"]: r.get("metadata") or {} for r in ws.status()}  # (metadata as it is now, by image)
    for s in saved.itertuples():
        rec = json.loads(Path(s.json).read_text(encoding="utf-8"))
        nums.append({"image": s.image, "batch": s.batch, "source": s.source, "state": s.state, "why": s.why}
                    | {k: v for k, v in (now.get(s.image) or rec.get("metadata") or {}).items()}
                    | modern_keys(rec.get("numbers") or {})  # (saved before 5.10: under today's names)
                    | {"params": json.dumps(rec.get("params") or {}, sort_keys=True)})  # fmt: skip
        if s.csv is not None:
            t = read_table(s.csv)
            t.insert(0, "source", s.source)
            t.insert(0, "batch", s.batch)
            t.insert(0, "image", s.image)
            tables.append(t)
    numbers = pd.DataFrame(nums)
    table = pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()
    return numbers, table


def dictionary(ws, module: str, analysis: str, table=None, numbers=None) -> pd.DataFrame:
    """The data dictionary of an analysis: one row per per-image number and per table column (table
    "numbers" or "table", column, label, unit, meaning). table, numbers: the tables as loaded
    (load_analysis), to describe exactly their columns (recap's own, such as image and batch, too)."""
    from recap.modules.manager import ModuleManager

    mods = ModuleManager(ws.root).load_all()
    fn = mods[module].module.analyses[analysis] if module in mods else None
    if fn is None:
        raise RecapError(f"no analysis {module}/{analysis} in this workspace")
    cols = list(table.columns) if table is not None else list(fn.columns)
    nums = list(numbers.columns) if numbers is not None else list(fn.numbers)
    rows = fn.dictionary(cols, nums)
    meta = metadata_columns(ws)
    for r in rows:  # (metadata fields load_analysis adds to the numbers)
        if not r["meaning"] and r["column"] in meta and r["column"] not in fn.numbers:
            r["meaning"] = "Metadata: " + meta[r["column"]]
    return pd.DataFrame(rows, columns=["table", "column", "label", "unit", "meaning"])


CLAUDE_NOTE = """
Claude (Claude Desktop, Claude Code) and the other assistants that have recap added (recap >
**AI setup**) can read and write this workspace's notebooks: ask, for example, *"add a plot of
% active replication by batch to the analysis notebook"*. The assistant reads the data dictionary
first, recap checks and runs what it wrote before saving it, the version it replaces is kept in
`notebooks/.kept/`, and this page shows the new one when it is saved. While this notebook is open for
editing, the assistant can also see what it shows now (cells, outputs, errors, variables).
marimo's own AI panel (the sparkle button; set its model in marimo's settings) is given the same
dictionary through the workspace's `.marimo.toml`.
"""

IMAGES_COLUMNS = {
    "name": "The image's file name.",
    "batch": "Its staining batch; (none) if it is in none.",
    "stains": "The stains its channels are known to hold (from its channel settings).",
    "state": "up to date (run), not run, or ignored.",
    "n_nuclei": "Nuclei counted by the counting method.",
    "n_icp8_pos": "Nuclei called infected (ICP8+).",
    "pct_icp8_pos": "ICP8+ nuclei as a percentage of all nuclei.",
    "step": "The step the image is at in the app (channels, settings, masks), or approved.",
    "approved_nuclei": "Nuclei in its approved corrected mask (empty: none approved).",
    "approved_icp8_pos": "ICP8+ nuclei in its approved corrected mask (empty until its results were shown).",
    "qc_flags": "Quality warnings from the counting run.",
}


def explain(columns: dict[str, str] | pd.DataFrame, present=None) -> pd.DataFrame:
    """A small "what the columns mean" table for a notebook: from {column: meaning}, or a
    dictionary() table; present: only these columns, in this order."""
    if isinstance(columns, pd.DataFrame):
        df = columns[["column", "label", "unit", "meaning"]]
    else:
        df = pd.DataFrame([{"column": k, "meaning": v} for k, v in columns.items()])
    if present is not None:
        order = {c: i for i, c in enumerate(present)}
        df = df[df.column.isin(order)].sort_values("column", key=lambda s: s.map(order))
    return df.reset_index(drop=True)


def tooltips(df: pd.DataFrame, *meanings, ws=None) -> dict[str, str]:
    """{column: what it means} for the columns of a table, to show when the pointer rests on a
    column's header (table()). From recap's own dictionaries (per nucleus, per image, the images
    table, the workspace's metadata fields) and any given: a dictionary() table or {column: meaning}."""
    known: dict[str, str] = {}
    for r in reversed(counting_dictionary().to_dict("records")):  # (per nucleus last: it wins a shared name)
        unit = f" [{r['unit']}]" if r.get("unit") and r["unit"] == r["unit"] else ""
        known[str(r["column"])] = f"{r.get('label') or r['column']}{unit}: {r['meaning']}"
    known |= IMAGES_COLUMNS
    if ws is not None:
        known |= {k: "Metadata: " + v for k, v in metadata_columns(ws).items()}
    for m in meanings:
        if isinstance(m, pd.DataFrame):
            for r in m.to_dict("records"):
                unit = f" [{r['unit']}]" if r.get("unit") and r["unit"] == r["unit"] else ""
                if r.get("meaning"):
                    known[str(r["column"])] = f"{r.get('label') or r['column']}{unit}: {r['meaning']}"
        elif m:
            known |= dict(m)
    return {str(c): known[str(c)] for c in df.columns if str(c) in known}


def table(mo, df, *meanings, ws=None, **kw):
    """mo.ui.table(df, ...) whose column headers say what the column means when the pointer rests on
    them (tooltips()). An older marimo without header tooltips shows the plain table."""
    kw.setdefault("selection", None)
    if isinstance(df, pd.DataFrame):
        tips = tooltips(df, *meanings, ws=ws)
        if tips:
            try:
                return mo.ui.table(df, header_tooltip=tips, **kw)
            except TypeError:
                pass
    return mo.ui.table(df, **kw)


def counting_dictionary() -> pd.DataFrame:
    """The data dictionary of the counting tables (per nucleus, per image): recap.dictionary."""
    from recap import dictionary as D

    return pd.DataFrame(D.rows("nuclei", D.NUCLEI) + D.rows("image_summary", D.SUMMARY))


def analyses(ws) -> list[dict]:
    """The analyses of the workspace's modules: module, analysis, description, params (list of
    {name, type, default, choices, description, minimum, maximum}), and the function itself."""
    from recap.modules.manager import ModuleManager

    out = []
    for name, lm in ModuleManager(ws.root).load_all().items():
        for aname, fn in lm.module.analyses.items():
            out.append({"module": name, "analysis": aname, "description": fn.description,
                        "params": param_fields(fn.params), "needs": list(fn.needs), "fn": fn})  # fmt: skip
    return out


def param_fields(model) -> list[dict]:
    """A parameters model's fields, simply described for building controls."""
    if model is None:
        return []
    schema = model.model_json_schema()
    out = []
    for name, prop in schema.get("properties", {}).items():
        options = prop.get("anyOf", [prop])
        kinds = [o.get("type") for o in options if o.get("type") and o.get("type") != "null"]
        out.append({
            "name": name,
            "type": kinds[0] if kinds else "string",
            "optional": any(o.get("type") == "null" for o in options),
            "default": prop.get("default"),
            "choices": prop.get("enum"),
            "description": prop.get("description", ""),
            "minimum": next((o.get("minimum", o.get("exclusiveMinimum")) for o in options if "minimum" in o
                             or "exclusiveMinimum" in o), None),
            "maximum": next((o.get("maximum") for o in options if "maximum" in o), None),
        })  # fmt: skip
    return out


def image_context(ws, image: str, method: str | None = None):
    """An image as analyses see it: channels, its mask (corrected if any, else the method's latest
    run), table, settings. image: its name or path."""
    from recap.modules.manager import image_context as ctx_of

    rows = [r for r in ws.status(method) if r["name"] == image or r["path"] == image]
    if not rows:
        raise RecapError(f"no image {image!r} in this workspace")
    return ctx_of(ws, rows[0]["sha256"], method=method)


def run_live(ctx, module: str, analysis: str, params: dict[str, Any] | None = None, ws=None):
    """An analysis on one image (a context from image_context), without saving: AnalysisOutput
    (numbers, table)."""
    from recap.modules.api import normalise_output
    from recap.modules.manager import ModuleManager

    if ws is None:
        raise RecapError("run_live needs the workspace (ws=...)")
    mods = ModuleManager(ws.root).load_all()
    if module not in mods or analysis not in mods[module].module.analyses:
        raise RecapError(f"no analysis {module}/{analysis} in this workspace")
    clean = {k: v for k, v in (params or {}).items() if v not in ("", None)}
    return normalise_output(mods[module].module.analyses[analysis].run(ctx, **clean))


def composite(ctx, lo: float = 0.5, hi: float = 99.8) -> np.ndarray:
    """The image as RGB floats in 0-1 (marker red, ICP8 green, DAPI blue; a channel's role from its
    settings), each channel scaled between its lo and hi percentiles."""
    rgb = np.zeros((*ctx.channels.shape[1:], 3), np.float32)
    for role, k in (("marker", 0), ("icp8", 1), ("dapi", 2)):
        try:
            ch = ctx.channel(role).astype(np.float32)
        except (RecapError, TypeError, IndexError):
            continue
        a, b = np.percentile(ch, (lo, hi))
        rgb[..., k] = np.clip((ch - a) / max(b - a, 1e-6), 0, 1)
    if not rgb.any() and len(ctx.channels):  # (no roles: the first channel in grey)
        ch = ctx.channels[0].astype(np.float32)
        a, b = np.percentile(ch, (lo, hi))
        rgb[:] = np.clip((ch - a) / max(b - a, 1e-6), 0, 1)[..., None]
    return rgb


def outline_width(shape, shown_px: int = 700, labels: np.ndarray | None = None) -> int:
    """An outline width, in image pixels, that is easy to see when the image is drawn about shown_px
    wide (a notebook's figure): two to three pixels on screen, so 1 for a small image and 7 for one
    2048 pixels across (a one-pixel outline of a large image is thinner than a screen pixel and all
    but vanishes). With `labels`, never so thick that a typical object is mostly outline."""
    longest = max(int(v) for v in tuple(shape)[-2:])
    width = min(25, max(1, round(2.5 * longest / max(int(shown_px), 1))))
    if labels is not None:
        areas = np.bincount(np.asarray(labels).ravel())[1:]
        areas = areas[areas > 0]
        if len(areas):
            radius = float(np.sqrt(np.median(areas) / np.pi))
            width = min(width, max(1, int(radius / 2.5)))
    return int(width)


def outlines(labels: np.ndarray, width: int | None = None) -> np.ndarray:
    """Pixels on the border of each labelled object (bool), `width` image pixels thick, inside the
    object (so a thick outline does not make it look larger). width None: outline_width() of the
    image, easy to see in a notebook's figure; 1: the border pixels alone."""
    from scipy import ndimage as ndi
    from skimage.segmentation import find_boundaries

    labels = np.asarray(labels)
    edge = find_boundaries(labels, mode="inner")
    width = outline_width(labels.shape, labels=labels) if width is None else max(1, int(width))
    if width <= 1 or not edge.any():
        return edge
    # every pixel of an object within `width` pixels of its own border
    return (labels > 0) & (ndi.distance_transform_edt(~edge) < width)


def overlay(ctx, analysis: str, params: dict[str, Any] | None = None) -> dict:
    """What a quantify analysis looks at on one image, for drawing: {"masks": [(name, labels)],
    "points": DataFrame of y, x or None}. Uses the analysis's own defaults for anything not given."""
    from recap import quantify as q

    fn = _quantify().analyses.get(analysis)
    if fn is None:
        raise RecapError(f"quantify has no analysis {analysis}")
    p = fn.options({k: v for k, v in (params or {}).items() if v not in ("", None)})
    nuclei = ctx.require_labels()
    cell_img = ctx.channel(p.cell_channel) if getattr(p, "cell_channel", None) else None
    out: dict = {"masks": [("nuclei", nuclei)], "points": None}
    region = getattr(p, "region", "cell" if analysis in ("localization", "radial_profile") else "nucleus")
    reg = q.regions(nuclei, region, ring_px=getattr(p, "ring_px", 8), cell_channel=cell_img)
    if region != "nucleus":
        out["masks"].append((region, reg))
    if analysis == "vrc_per_nucleus":
        from recap.modules.builtin.quantify.module import recap_vrc_level  # (its own threshold)

        sig = np.asarray(ctx.channel(p.channel), dtype=float)
        base = q.background(sig, nuclei) if p.background == "outside" else 0.0
        level = (
            recap_vrc_level(ctx, sig) - base if p.threshold == "recap" else q.signal_threshold(sig - base, p.threshold)
        )
        pieces = q.compartments_image(sig - base, nuclei, level, p.min_area_px)
        out["masks"].append(("ICP8 compartments", pieces))
    elif analysis in ("spots", "spot_positions"):
        out["points"] = q.detect_spots(ctx.channel(p.channel), reg, sigma=p.sigma, k=p.k, min_distance=p.min_distance)
    elif analysis == "object_colocalization":
        for name, ch in (("objects A", p.channel_a), ("objects B", p.channel_b)):
            out["masks"].append((name, q.segment_objects(ctx.channel(ch), reg, method=p.objects, sigma=p.sigma,
                                                         k=p.k, min_area=p.min_area)))  # fmt: skip
    return out


def not_ready(ws, module: str, analysis: str, names: list[str] | None = None) -> str:
    """Markdown saying which images an analysis cannot run on yet and what to do first (e.g. "3
    images are not counted yet: run the counting first"), or "" when every image is ready."""
    from recap.modules.manager import ModuleManager

    rows = ws.status()
    shas = [r["sha256"] for r in rows if names is None or ws.image_path(r["sha256"]).name in set(names)]
    try:
        checks = ModuleManager(ws.root).readiness(ws, module, analysis, shas)
    except RecapError as e:
        return f"**Cannot check:** {e}"
    waiting = [c for c in checks if not c.ready]
    stale = [c for c in checks if c.ready and c.warnings]
    lines = []
    if waiting:
        by: dict[str, list[str]] = {}
        for c in waiting:
            by.setdefault(c.message(), []).append(c.name)
        for why, who in by.items():
            lines.append(f"- **{len(who)} image(s): {why}** ({', '.join(who[:3])}{', ...' if len(who) > 3 else ''})")
        lines.append(
            "\n  In the app: open the image from Home and go through its steps (2 Channels, 3 Masks); in a "
            "terminal: `recap channels`, then `recap run`."
        )
    if stale:
        lines.append(f"- {len(stale)} image(s) have counts that are out of date: run them again for current results.")
    return (f"**Not ready yet** for {module} / {analysis}:\n" + "\n".join(lines)) if lines else ""


def group_overlay(ctx, table: pd.DataFrame | None) -> dict:
    """Any module's analysis whose table has `label` and `group` columns (e.g. npc-neurons: "NPC
    ICP8+", ...): one mask of the image's nuclei per group, for drawing like overlay()."""
    out: dict = {"masks": [], "points": None}
    if table is None or not {"label", "group"} <= set(table.columns) or ctx.labels is None:
        return out
    nuclei = np.asarray(ctx.labels)
    for group, g in table.groupby("group", sort=True):
        out["masks"].append((str(group), np.where(np.isin(nuclei, g["label"].astype(int)), nuclei, 0)))
    return out


def _quantify():
    """The built-in quantify module (loaded once)."""
    global _QUANTIFY
    if _QUANTIFY is None:
        from recap.modules.loader import builtin_folder, load
        from recap.modules.store import tree_hash

        folder = builtin_folder("quantify")
        _QUANTIFY = load(folder, tree_hash(folder)).module
    return _QUANTIFY


_QUANTIFY = None
