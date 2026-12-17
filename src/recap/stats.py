"""An image's descriptive statistics, side by side for every source it has: the counting method's
automatic masks and the corrected masks (approved, and a draft if a newer one waits).
Which of them statistics and analyses use is the image's review (Workspace.review):
approved corrected masks first, else the automatic masks.
"""

from __future__ import annotations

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
    return out


def _corrected(ws, sha: str, m: dict, channels, cfg) -> dict[str, Any]:
    import tifffile

    from recap.corrected import clean_marks, measure_mask

    labels = tifffile.imread(ws.abs(m["path"]))
    if cfg is None:
        return {"nuclei": int(len(np.unique(labels)) - (1 if (labels == 0).any() else 0))}
    table = measure_mask(labels, channels, cfg, clean_marks(m.get("vrc")))
    drawn = ws.abs(m.get("vrc_path"))
    if drawn is not None and drawn.is_file():
        from recap.measure import vrc_columns

        table = vrc_columns(table, tifffile.imread(drawn), cfg.measurement)
    return of_table(table)


def image_statistics(ws, sha: str, method: str | None = None) -> dict[str, Any]:
    """{"image", "method", "review": Workspace.review, "in_use": the source statistics and analyses use
    ("corrected" | "automatic" | None), "sources": [{"key", "label", "used": bool, "values": {measure:
    value}}], "notes": [what differs between the sources, for people]}. Sources, in order: automatic,
    corrected (the approved one), draft (a newer correction not approved yet)."""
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
    masks = info["masks"]
    if masks:
        try:
            cfg = ws.resolve(sha).cfg
        except (RecapError, ValueError):
            cfg = None
        channels = load_channels(ws.image_path(sha))
        approved = [(k + 1, m) for k, m in enumerate(masks) if m.get("approved_at")]
        if approved:
            k, m = approved[-1]
            sources.append({"key": "corrected", "values": _corrected(ws, sha, m, channels, cfg),
                            "label": f"corrected mask {k} ({m.get('edited_by') or '?'}), approved"})  # fmt: skip
        if not masks[-1].get("approved_at"):
            m = masks[-1]
            sources.append({"key": "draft", "values": _corrected(ws, sha, m, channels, cfg),
                            "label": f"corrected mask {len(masks)} ({m.get('edited_by') or '?'}), draft"})  # fmt: skip
    for s in sources:
        s["used"] = s["key"] == review["basis"]
        s["short"] = s["key"]  # (a column heading: automatic, corrected, draft)
    return {"image": info["image"]["name"], "method": method, "review": review, "in_use": review["basis"],
            "sources": sources, "notes": _notes(sources)}  # fmt: skip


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
            rows.append({"measure": label} | {s["label"]: s["values"].get(key) for s in st["sources"]})
    return pd.DataFrame(rows, columns=["measure", *(s["label"] for s in st["sources"])])
