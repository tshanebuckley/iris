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


@MODULE.pipeline(description="Count nuclei and call each VRC+ or VRC- (recap's own pipeline)")
def count(ctx: ImageContext):
    from recap.pipeline import process_channels

    return process_channels(ctx.cfg, ctx.channels)


@MODULE.analysis(description="Nuclei, VRC+ and VRC- counts, % VRC+, and the mean area of each class", needs=["vrc"])
def infection_summary(ctx: ImageContext) -> dict:
    t = ctx.require_table()
    n, pos = len(t), int(t.infected.sum()) if len(t) else 0

    def area(s):
        return round(float(s.mean()), 1) if len(s) else None

    return {
        "nuclei": n,
        "vrc_pos": pos,
        "vrc_neg": n - pos,
        "pct_vrc_pos": round(100 * pos / n, 2) if n else None,
        "mean_area_vrc_pos_px": area(t.area[t.infected]),
        "mean_area_vrc_neg_px": area(t.area[~t.infected]),
    }


class SizeOptions(BaseModel):
    min_area: float = Field(0, ge=0, description="Leave out nuclei smaller than this (px)")


@MODULE.analysis(
    description="Distribution of nucleus areas (px): percentiles, and a table of every nucleus",
    params=SizeOptions,
    needs=["nuclei"],
)
def nucleus_sizes(ctx: ImageContext):
    t = ctx.require_table()
    if ctx.params is not None:
        t = t[t.area >= ctx.params.min_area]
    q = np.percentile(t.area, [5, 25, 50, 75, 95]) if len(t) else [None] * 5
    numbers = {f"area_p{p}_px": (round(float(v), 1) if v is not None else None) for p, v in zip((5, 25, 50, 75, 95), q)}
    return numbers, pd.DataFrame({"label": t.label, "area_px": t.area, "vrc_pos": t.infected})


@MODULE.analysis(
    description="How strongly ICP8-positive the nuclei are: the VRC+ area fraction of each nucleus", needs=["vrc"]
)
def vrc_fractions(ctx: ImageContext):
    t = ctx.require_table()
    if "vrc_area_fraction" not in t.columns:  # (a table from a counting module that does not measure it)
        return {"note": "this run's table has no vrc_area_fraction column"}
    f = t["vrc_area_fraction"]
    return (
        {"median_vrc_area_fraction": round(float(f.median()), 4) if len(t) else None, "vrc_pos": int(t.infected.sum())},
        pd.DataFrame({"label": t.label, "vrc_area_fraction": f, "vrc_pos": t.infected}),
    )


# ---- data dictionary: what every number and column means (saved with each result, shown in the app) ----
_AREA = ("Mean area of the {} nuclei.", "px2")
MODULE.describe(
    "infection_summary",
    numbers={
        "vrc_pos": Col("VRC+ nuclei", "Nuclei called infected (VRC+).", "count"),
        "vrc_neg": Col("VRC- nuclei", "Nuclei called not infected (VRC-).", "count"),
        "pct_vrc_pos": Col("% VRC+", "VRC+ nuclei as a percentage of all nuclei.", "%"),
        "mean_area_vrc_pos_px": Col("mean area, VRC+", _AREA[0].format("VRC+"), _AREA[1]),
        "mean_area_vrc_neg_px": Col("mean area, VRC-", _AREA[0].format("VRC-"), _AREA[1]),
    },
)
MODULE.describe(
    "nucleus_sizes",
    numbers={"area_p*_px": Col("area percentile", "That percentile of the nuclei's areas (p50: the median).", "px2")},
)
MODULE.describe(
    "vrc_fractions",
    columns={
        "vrc_area_fraction": Col(
            "ICP8+ fraction",
            "Share of the nucleus's pixels whose normalised ICP8 is above the "
            "VRC threshold (measurement.vrc_threshold).",
            "0-1",
        ),  # fmt: skip
    },
    numbers={
        "median_vrc_area_fraction": Col("median ICP8+ fraction", "Median of the nuclei's ICP8+ fractions.", "0-1"),
        "vrc_pos": Col("VRC+ nuclei", "Nuclei called infected (VRC+).", "count"),
    },
)
