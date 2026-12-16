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


@MODULE.analysis(description="Nuclei, ICP8+ and ICP8- counts, % ICP8+, and the mean area of each class", needs=["vrc"])
def infection_summary(ctx: ImageContext) -> dict:
    t = ctx.require_table()
    n, pos = len(t), int(t.icp8_pos.sum()) if len(t) else 0

    def area(s):
        return round(float(s.mean()), 1) if len(s) else None

    return {
        "nuclei": n,
        "icp8_pos": pos,
        "icp8_neg": n - pos,
        "pct_icp8_pos": round(100 * pos / n, 2) if n else None,
        "mean_area_icp8_pos_px": area(t.area[t.icp8_pos]),
        "mean_area_icp8_neg_px": area(t.area[~t.icp8_pos]),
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
    return numbers, pd.DataFrame({"label": t.label, "area_px": t.area, "icp8_pos": t.icp8_pos})


@MODULE.analysis(
    description="How strongly ICP8-positive the nuclei are: the ICP8+ area fraction of each nucleus", needs=["vrc"]
)
def icp8_fractions(ctx: ImageContext):
    t = ctx.require_table()
    if "icp8_area_fraction" not in t.columns:  # (a table from a counting module that does not measure it)
        return {"note": "this run's table has no icp8_area_fraction column"}
    f = t["icp8_area_fraction"]
    return (
        {
            "median_icp8_area_fraction": round(float(f.median()), 4) if len(t) else None,
            "icp8_pos": int(t.icp8_pos.sum()),
        },
        pd.DataFrame({"label": t.label, "icp8_area_fraction": f, "icp8_pos": t.icp8_pos}),
    )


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
    },
)
MODULE.describe(
    "nucleus_sizes",
    numbers={"area_p*_px": Col("area percentile", "That percentile of the nuclei's areas (p50: the median).", "px2")},
)
MODULE.describe(
    "icp8_fractions",
    columns={
        "icp8_area_fraction": Col(
            "ICP8+ fraction",
            "Share of the nucleus's pixels whose normalised ICP8 is above the "
            "ICP8 threshold (measurement.vrc_threshold).",
            "0-1",
        ),  # fmt: skip
    },
    numbers={
        "median_icp8_area_fraction": Col("median ICP8+ fraction", "Median of the nuclei's ICP8+ fractions.", "0-1"),
        "icp8_pos": Col("ICP8+ nuclei", "Nuclei called infected (ICP8+).", "count"),
    },
)
