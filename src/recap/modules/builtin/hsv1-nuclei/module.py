"""recap's own counting as a module: the pipeline (DAPI + ICP8 recovery, segmentation, filters,
infection call: recap.pipeline) and analyses of its results. The code of the pipeline lives in
recap itself (pipeline.py, segment.py, filters.py, measure.py); this file makes it a module like
any other, so a workspace can choose it, pin it and combine it with other modules."""

from __future__ import annotations

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from recap.modules.api import Col, ImageContext, Module

MODULE = Module()


@MODULE.pipeline(description="Count nuclei and call each ICP8+ or ICP8- (recap's own pipeline)")
def count(ctx: ImageContext):
    from recap.pipeline import process_channels

    return process_channels(ctx.cfg, ctx.channels)


class SummaryOptions(BaseModel):
    min_area: float = Field(0, ge=0, description="Leave out nuclei smaller than this (px)")


@MODULE.analysis(
    description="The nuclei and their infection in one report: counts, % ICP8+, the nuclei's sizes and how "
    "strongly ICP8-positive they are, with a table of every nucleus",
    params=SummaryOptions,
    needs=["vrc"],
)
def infection_summary(ctx: ImageContext):
    """recap's one report of a counted image (before recap 7 also nucleus_sizes and icp8_fractions:
    their numbers and tables are in this one)."""
    t = ctx.require_table()
    if ctx.params is not None and ctx.params.min_area:
        t = t[t.area >= ctx.params.min_area]
    n, pos = len(t), int(t.icp8_pos.sum()) if len(t) else 0

    def area(s):
        return round(float(s.mean()), 1) if len(s) else None

    numbers = {
        "nuclei": n,
        "icp8_pos": pos,
        "icp8_neg": n - pos,
        "pct_icp8_pos": round(100 * pos / n, 2) if n else None,
        "mean_area_icp8_pos_px": area(t.area[t.icp8_pos]),
        "mean_area_icp8_neg_px": area(t.area[~t.icp8_pos]),
    }
    q = np.percentile(t.area, [5, 25, 50, 75, 95]) if n else [None] * 5
    numbers |= {
        f"area_p{p}_px": (round(float(v), 1) if v is not None else None) for p, v in zip((5, 25, 50, 75, 95), q)
    }
    table = pd.DataFrame({"label": t.label, "area_px": t.area, "icp8_pos": t.icp8_pos})
    if "icp8_area_fraction" in t.columns:  # (not in a table from a counting module that does not measure it)
        f = t["icp8_area_fraction"]
        numbers["median_icp8_area_fraction"] = round(float(f.median()), 4) if n else None
        table["icp8_area_fraction"] = f
    return numbers, table


# ---- data dictionary: what every number and column means (saved with each result, shown in the app) ----
_AREA = ("Mean area of the {} nuclei.", "px2")
MODULE.describe(
    "infection_summary",
    numbers={
        "icp8_pos": Col("ICP8+ nuclei", "Nuclei called infected (ICP8+).", "count"),
        "icp8_neg": Col("ICP8- nuclei", "Nuclei called not infected (ICP8-).", "count"),
        "pct_icp8_pos": Col("% ICP8+", "ICP8+ nuclei as a percentage of all nuclei.", "%"),
        "mean_area_icp8_pos_px": Col("mean area, ICP8+", _AREA[0].format("ICP8+"), _AREA[1]),
        "mean_area_icp8_neg_px": Col("mean area, ICP8-", _AREA[0].format("ICP8-"), _AREA[1]),
        "area_p*_px": Col("area percentile", "That percentile of the nuclei's areas (p50: the median).", "px2"),
        "median_icp8_area_fraction": Col("median ICP8+ fraction", "Median of the nuclei's ICP8+ fractions.", "0-1"),
    },
    columns={
        "icp8_area_fraction": Col(
            "ICP8+ fraction",
            "Share of the nucleus's pixels whose normalised ICP8 is above the "
            "ICP8 threshold (measurement.vrc_threshold).",
            "0-1",
        ),  # fmt: skip
    },
)
