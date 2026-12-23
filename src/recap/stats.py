"""An image's descriptive statistics, side by side for every source it has: the counting method's
automatic masks and the corrected masks (approved, and a draft if a newer one waits).
Which of them statistics and analyses use is the image's review (Workspace.review):
approved corrected masks first, else the automatic masks.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from recap.compat import read_table
from recap.errors import RecapError

MEASURES = (  # (key, label, what it is)
    ("nuclei", "nuclei", "Nuclei counted."),
    ("icp8_pos", "ICP8+ nuclei", "Nuclei called infected."),
    ("icp8_neg", "ICP8- nuclei", "Nuclei called not infected."),
    ("pct_icp8_pos", "% ICP8+", "ICP8+ nuclei as a percentage of all nuclei."),
    ("stage_free", "ICP8 free", "Nuclei without ICP8 (ICP8-)."),
    ("stage_early", "early (infected, not yet active)", "ICP8+ nuclei without a VRC: prereplicative, small puncta."),
    ("stage_mid", "mid (VRCs)", "Nuclei with one to a few VRCs: replication has begun; compartments grow and fuse."),
    ("stage_late", "late (nucleus filled)", "Nuclei whose VRC fills most of the nucleus."),
    ("active", "active replication (mid + late)", "Nuclei replicating viral DNA: mid and late together."),
    ("pct_active", "% active replication", "Mid and late nuclei as a percentage of all nuclei."),
    ("puncta_early_median", "puncta per early nucleus, median", "ICP8 puncta counted in a nucleus of the early stage."),
    ("vrc_mid_mean", "VRCs per mid nucleus, mean", "Separate VRCs in a nucleus of the mid stage."),
    ("icp8_mean_median", "ICP8 intensity per nucleus, median", "Median over nuclei of the mean raw ICP8 in a nucleus."),
    ("icp8_mean_median_pos", "... in ICP8+ nuclei", "The same, over the ICP8+ nuclei only."),
    ("marker_pos", "marker-positive nuclei", "Nuclei in the marker mask (with Vimentin: NPCs)."),
    ("marker_neg", "marker-negative nuclei", "Nuclei outside the marker mask (with Vimentin: neurons)."),
    ("pct_marker_pos", "% marker-positive", "Marker-positive nuclei as a percentage of all nuclei."),
    *(
        (f"marker_{sign}_{stage}", f"marker-{word}: {name}", f"Marker-{word} nuclei that are {name}.")
        for sign, word in (("pos", "positive"), ("neg", "negative"))
        for stage, name in (("free", "ICP8 free"), ("early", "early"), ("mid", "mid"), ("late", "late"))
    ),
    ("overlapping", "overlapping nuclei", "Nuclei that share pixels with another nucleus."),
    ("vrc", "VRC+ nuclei", "Nuclei that hold at least one VRC (replication compartment)."),
    ("pct_vrc", "% VRC+", "Nuclei with a VRC as a percentage of all nuclei."),
    ("pct_vrc_of_icp8", "% VRC+ of ICP8+", "Of the ICP8+ nuclei, the share that hold a VRC."),
    ("vrc_area_median", "VRC area, median (px²)", "The median area of the VRCs."),
    ("area_median", "nucleus area, median (px²)", "The median nucleus's area."),
    ("area_iqr", "nucleus area, IQR (px²)", "The spread of nucleus areas: 75th minus 25th percentile."),
    (
        "icp8_fraction_mean",
        "ICP8+ fraction of a nucleus, mean",
        "Mean share of a nucleus's area above the ICP8 threshold.",
    ),
    ("icp8_fraction_mean_pos", "... in ICP8+ nuclei", "The same, over the ICP8+ nuclei only."),
)


def named(label: str, sources: list[dict]) -> str:
    """A measure's label with the cell types' own names for "marker-positive" / "marker-negative"
    (measurement.marker_positive / marker_negative, e.g. NPC / neuron), when the sources know them."""
    names = next((s["values"]["marker_names"] for s in sources if s["values"].get("marker_names")), None)
    if not names:
        return label
    for word, name in zip(("marker-positive", "marker-negative"), names, strict=True):
        if name:
            label = label.replace(f"% {word}", f"% {name}").replace(f"{word} nuclei", f"{name} nuclei")
            label = label.replace(f"{word}:", f"{name}:")
    return label


def count_line(v: dict[str, Any] | None) -> str:
    """An image's counts in one line: nuclei, ICP8+, the stages, VRCs, cell types, overlaps."""
    if not v or v.get("nuclei") is None:
        return ""
    parts = [f"{v['nuclei']} nuclei"]
    if v.get("icp8_pos") is not None:
        pct = f" ({v['pct_icp8_pos']:.1f}%)" if v.get("pct_icp8_pos") is not None else ""
        parts.append(f"{v['icp8_pos']} ICP8+{pct}")
    if v.get("stage_early") is not None:
        parts.append(f"early {v['stage_early']}, mid {v['stage_mid']}, late {v['stage_late']}")
    if v.get("vrc") is not None:
        parts.append(f"{v['vrc']} with VRCs")
    if v.get("marker_pos") is not None:
        pos, neg = v.get("marker_names") or ("marker+", "marker-")
        parts.append(f"{pos or 'marker+'} {v['marker_pos']}, {neg or 'marker-'} {v['marker_neg']}")
    if v.get("overlapping"):
        parts.append(f"{v['overlapping']} overlapping")
    return " · ".join(parts)


def run_values(ws, sha: str, method: str | None = None) -> dict[str, Any]:
    """The measures of the image's latest run with a method (what its settings gave); {} if not run."""
    method = method or ws.active_method()
    try:
        runs = [r for r in ws.image(sha)["results"] if r.get("counting_method") == method]
        tp = ws.abs(runs[-1].get("table_path")) if runs else None
        return of_table(read_table(tp)) if tp is not None and tp.is_file() else {}
    except (RecapError, ValueError, OSError, KeyError):
        return {}


def mask_values(labels, channels, cfg, marks=None, vrc=None, under=None, marker=None) -> dict[str, Any]:
    """The measures of a mask as it is being edited (not saved): measured now, with the image's settings."""
    return of_table(mask_table(labels, channels, cfg, marks, vrc, under, marker))


def mask_table(labels, channels, cfg, marks=None, vrc=None, under=None, marker=None) -> pd.DataFrame:
    """The per-nucleus table of a mask as it is being edited (not saved), with the image's settings."""
    from recap.corrected import measure_mask

    return measure_mask(labels, channels, cfg, marks, under, marker, vrc)


def of_table(table: pd.DataFrame | None) -> dict[str, Any]:
    """The measures of one per-nucleus table."""
    if table is None:
        return {}
    n = len(table)
    out: dict[str, Any] = {"nuclei": n}
    if "icp8_pos" in table.columns:
        pos = table["icp8_pos"].astype(bool)
        out |= {"icp8_pos": int(pos.sum()), "icp8_neg": int(n - pos.sum()),
                "pct_icp8_pos": round(100 * float(pos.mean()), 2) if n else None}  # fmt: skip
    if "has_vrc" in table.columns:
        has = table["has_vrc"].astype(bool)
        out |= {"vrc": int(has.sum()), "pct_vrc": round(100 * float(has.mean()), 2) if n else None}
        if out.get("icp8_pos"):
            out["pct_vrc_of_icp8"] = round(
                100 * float((has & table["icp8_pos"].astype(bool)).sum()) / out["icp8_pos"], 2
            )
        if has.any() and "vrc_area" in table.columns:
            out["vrc_area_median"] = round(float(table.loc[has, "vrc_area"].median()), 1)
    out |= of_stages(table)
    if "area" in table.columns and n:
        a = table["area"].astype(float)
        out |= {"area_median": round(float(a.median()), 1),
                "area_iqr": round(float(a.quantile(0.75) - a.quantile(0.25)), 1)}  # fmt: skip
    if "icp8_area_fraction" in table.columns and n:
        f = table["icp8_area_fraction"].astype(float)
        out["icp8_fraction_mean"] = round(float(f.mean()), 4)
        if "icp8_pos" in table.columns and table["icp8_pos"].astype(bool).any():
            out["icp8_fraction_mean_pos"] = round(float(f[table["icp8_pos"].astype(bool)].mean()), 4)
    return out


def of_stages(table: pd.DataFrame) -> dict[str, Any]:
    """The stage measures of a per-nucleus table (measure.stage_of); {} for a table without what they need."""
    from recap.measure import ACTIVE, EARLY, FREE, LATE, MID, with_stage

    table = with_stage(table)
    n = len(table)
    if "stage" not in table.columns:
        return {}
    st = table["stage"].astype(str)
    out: dict[str, Any] = {f"stage_{k}": int((st == s).sum()) for k, s in
                           (("free", FREE), ("early", EARLY), ("mid", MID), ("late", LATE))}  # fmt: skip
    out["active"] = int(st.isin(ACTIVE).sum())
    out["pct_active"] = round(100 * out["active"] / n, 2) if n else None
    if "icp8_puncta" in table.columns and (st == EARLY).any():
        out["puncta_early_median"] = round(float(table.loc[st == EARLY, "icp8_puncta"].median()), 1)
    if "vrc_objects" in table.columns and (st == MID).any():
        out["vrc_mid_mean"] = round(float(table.loc[st == MID, "vrc_objects"].mean()), 2)
    if "icp8_mean" in table.columns and n:
        out["icp8_mean_median"] = round(float(table["icp8_mean"].median()), 2)
        if (st != FREE).any():
            out["icp8_mean_median_pos"] = round(float(table.loc[st != FREE, "icp8_mean"].median()), 2)
    if "marker_pos" in table.columns:  # the stages of each cell type (marker-positive: e.g. NPC)
        pos = table["marker_pos"].astype(bool)
        out |= {"marker_pos": int(pos.sum()), "marker_neg": int(n - pos.sum()),
                "pct_marker_pos": round(100 * float(pos.mean()), 2) if n else None}  # fmt: skip
        for sign, sel in (("pos", pos), ("neg", ~pos)):
            for k, s in (("free", FREE), ("early", EARLY), ("mid", MID), ("late", LATE)):
                out[f"marker_{sign}_{k}"] = int(((st == s) & sel).sum())
        if "cell_type" in table.columns and n:
            names = table["cell_type"].astype(str)
            out["marker_names"] = (
                next(iter(names[pos]), None) if pos.any() else None,
                next(iter(names[~pos]), None) if (~pos).any() else None,
            )
    if "overlap_area" in table.columns:
        out["overlapping"] = int((table["overlap_area"].astype(float) > 0).sum())
    return out


def _corrected(ws, sha: str, m: dict, channels, cfg) -> dict[str, Any]:
    """The measures of a saved corrected mask: from the table kept beside it since it was saved
    (corrected.corrected_table), so they do not change until the masks are saved again."""
    from recap.corrected import corrected_table

    table = corrected_table(ws, m, channels, cfg)
    if table is None:
        import tifffile

        labels = tifffile.imread(ws.abs(m["path"]))
        return {"nuclei": int(len(np.unique(labels)) - (1 if (labels == 0).any() else 0))}
    values = of_table(table)
    from recap.corrected import frozen_note

    note = frozen_note(ws.abs(m["path"]))
    if note:
        values["note"] = note
    return values


SOURCES = ("automatic", "assistant", "corrected", "draft")  # an image's results, by who made the masks
FILE = "results_by_source.csv"  # in the method's folder of an image: one row per source (record())


def by_assistant(name: str | None) -> bool:
    """Whether masks were saved by an AI agent (recap.agentwork saves them as "<its name> (AI)")."""
    return str(name or "").rstrip().endswith("(AI)")


def image_statistics(ws, sha: str, method: str | None = None) -> dict[str, Any]:
    """{"image", "method", "review": Workspace.review, "in_use": the source statistics and analyses use
    ("corrected" | "automatic" | None), "sources": [{"key", "label", "used": bool, "values": {measure:
    value}, "mask": its file, "by", "at", "approved_by"}], "notes": [what differs between the sources,
    for people]}.

    An image's results are kept by source, so that what the method made, what an assistant made of
    it and what a person approved can be compared at any time. Sources, in order:
      automatic   the counting method's own masks, as its latest run made them
      assistant   an AI agent's masks as it last saved them (only if one worked on the image)
      corrected   the masks a person approved (corrected by hand, or the assistant's accepted unchanged)
      draft       a person's newer correction, not approved yet
    Every source has its own mask file (corrected masks are numbered versions; none is written over
    by another source), and record() keeps the rows as a table beside the method's results."""
    from recap.io import load_channels

    method = method or ws.active_method()
    info = ws.image(sha)
    review = ws.review(sha, method)
    sources: list[dict[str, Any]] = []
    runs = [r for r in info["results"] if r.get("counting_method") == method]
    if runs:
        r = runs[-1]
        tp = ws.abs(r.get("table_path"))
        table = read_table(tp) if tp is not None and tp.is_file() else None
        if table is not None and "has_vrc" not in table.columns:  # (counted before 5.10, or by a module)
            from recap.corrected import mask_and_table

            try:
                table = mask_and_table(ws, sha, load_channels(ws.image_path(sha)), ws.resolve(sha).cfg, method, "run")[
                    1
                ]
            except (RecapError, ValueError, OSError):
                pass
        values = of_table(table) or {"nuclei": r.get("n_nuclei"), "icp8_pos": r.get("n_icp8_pos")}
        sources.append({"key": "automatic", "label": f"automatic ({method}, run {r.get('stamp')})", "values": values})
        sources[-1] |= {"mask": r.get("labels_path"), "by": method, "at": r.get("stamp"), "approved_by": None}
    masks = info["masks"]
    if masks:
        try:
            cfg = ws.resolve(sha).cfg
        except (RecapError, ValueError):
            cfg = None
        channels = load_channels(ws.image_path(sha))
        numbered = [(k + 1, m) for k, m in enumerate(masks)]
        approved = [(k, m) for k, m in numbered if m.get("approved_at")]
        made = [(k, m) for k, m in numbered if by_assistant(m.get("edited_by"))]
        values: dict[int, dict] = {}  # (a mask that is two sources is measured once)

        def source(key: str, k: int, m: dict, label: str) -> None:
            if k not in values:
                values[k] = _corrected(ws, sha, m, channels, cfg)
            sources.append({"key": key, "values": values[k], "label": label, "mask": m.get("path"),
                            "by": m.get("edited_by"), "at": m.get("edited_at"),
                            "approved_by": m.get("approved_by") if m.get("approved_at") else None})  # fmt: skip

        if made:  # what the assistant left: its masks as it last saved them, whoever accepted or changed them later
            k, m = made[-1]
            state = "approved as they are" if m.get("approved_at") else "not approved by a person"
            source("assistant", k, m, f"assistant's mask {k} ({m.get('edited_by')}), {state}")
        if approved:
            k, m = approved[-1]
            who = m.get("edited_by") or "?"
            how = (f"the assistant's, approved unchanged by {m.get('approved_by') or '?'}"
                   if by_assistant(who) else f"{who}, approved")  # fmt: skip
            source("corrected", k, m, f"corrected mask {k} ({how})")
        last_k, last = numbered[-1]
        if not last.get("approved_at") and not by_assistant(last.get("edited_by")):  # (an assistant's: listed above)
            source("draft", last_k, last, f"corrected mask {last_k} ({last.get('edited_by') or '?'}), draft")
    for s in sources:
        s["used"] = s["key"] == review["basis"]
        s["short"] = s["key"]  # (a column heading: automatic, assistant, corrected, draft)
    return {"image": info["image"]["name"], "method": method, "review": review, "in_use": review["basis"],
            "sources": sources,
            "notes": _notes(sources) + [s["values"]["note"] for s in sources if s["values"].get("note")]}  # fmt: skip


def _notes(sources: list[dict]) -> list[str]:
    """How each other source differs from the automatic masks (or from the first source there is)."""
    if len(sources) < 2:
        return []
    base = sources[0]
    out = []
    for s in sources[1:]:
        a, b = base["values"], s["values"]
        parts = []
        if a.get("nuclei") is not None and b.get("nuclei") is not None:
            d = b["nuclei"] - a["nuclei"]
            pct = f" ({100 * d / a['nuclei']:+.1f}%)" if a["nuclei"] else ""
            parts.append(f"{d:+d} nuclei{pct}")
        if a.get("pct_icp8_pos") is not None and b.get("pct_icp8_pos") is not None:
            parts.append(f"% ICP8+ {a['pct_icp8_pos']:.1f} -> {b['pct_icp8_pos']:.1f} "
                         f"({b['pct_icp8_pos'] - a['pct_icp8_pos']:+.1f} points)")  # fmt: skip
        if parts:
            out.append(f"{s['label']} vs {base['label'].split(' (')[0]}: " + ", ".join(parts))
    return out


def table(ws, sha: str, method: str | None = None) -> pd.DataFrame:
    """image_statistics as a table: one row per measure, one column per source (for notebooks and CSV)."""
    st = image_statistics(ws, sha, method)
    rows = []
    for key, label, _ in MEASURES:
        if any(key in s["values"] for s in st["sources"]):
            rows.append(
                {"measure": named(label, st["sources"])} | {s["label"]: s["values"].get(key) for s in st["sources"]}
            )
    return pd.DataFrame(rows, columns=["measure", *(s["label"] for s in st["sources"])])


def by_source(ws, sha: str, method: str | None = None) -> pd.DataFrame:
    """An image's results as rows, one per source (automatic, assistant, corrected, draft): image,
    method, source, what it is, its mask file, who made it and when, who approved it, whether
    analyses use it, then every measure as a column."""
    st = image_statistics(ws, sha, method)
    keys = [k for k, _, _ in MEASURES if any(k in s["values"] for s in st["sources"])]
    rows = [
        {"image": st["image"], "method": st["method"], "source": s["key"], "what": s["label"],
         "mask_file": ws.rel(ws.abs(s["mask"])) if s.get("mask") else None, "by": s.get("by"), "at": s.get("at"),
         "approved_by": s.get("approved_by"), "in_use": bool(s["used"])}
        | {k: s["values"].get(k) for k in keys}
        for s in st["sources"]
    ]  # fmt: skip
    cols = ["image", "method", "source", "what", "mask_file", "by", "at", "approved_by", "in_use", *keys]
    return pd.DataFrame(rows, columns=cols)


def record(ws, sha: str, method: str | None = None) -> Path | None:
    """Keep the image's results by source as a table beside the method's results
    (results_by_source.csv in the method's folder of the image). Written after a run, when an
    assistant hands a step over and when a person accepts or approves, so the three (the method's,
    the assistant's, the person's) are on disk whatever is opened later. None: nothing to keep yet."""
    method = method or ws.active_method()
    df = by_source(ws, sha, method)
    if df.empty:
        return None
    folder = ws.method_folder(sha, method)
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / FILE
    df.to_csv(f, index=False)
    return f


def record_quietly(ws, sha: str, method: str | None = None) -> None:
    """record(), for where it is a side effect (a run, an approval): a failure is logged, not raised."""
    import logging

    try:
        record(ws, sha, method)
    except Exception as e:  # noqa: BLE001 (keeping the table never stops the work it follows)
        logging.getLogger(__name__).warning("The results by source of an image could not be kept: %s", e)
