"""IRIS's standard analyses of segmented images, for any counting method: spots (puncta),
pixel- and object-based colocalization, and localization (nucleus vs cytoplasm, radial profile).

Every workspace has this module (IRIS's standard library). Each analysis works on the image's
mask, the corrected one if there is one, else the active counting method's latest run, and on
the channels named by role (dapi, icp8, marker) or number. The computations are in
iris.quantify, which scripts and the marimo notebooks can use directly.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

from iris import quantify as q
from iris.modules.api import Col, ImageContext, Module

MODULE = Module()

Region = Literal["nucleus", "cell", "cytoplasm"]
CHANNEL = "Channel: a role (dapi, icp8, marker) or a channel number"


class Options(BaseModel):
    """(A channel or threshold given as a number, e.g. --param channel=2, is taken as its text.)"""

    model_config = ConfigDict(coerce_numbers_to_str=True)


class Where(Options):
    region: Region = Field("nucleus", description="Measure in each nucleus, each cell (nucleus + ring) or cytoplasm")
    ring_px: int = Field(8, ge=0, le=200, description="Cell = nucleus grown by this many pixels")
    cell_channel: str | None = Field(None, description="Keep cells inside this channel's foreground (optional)")


def _region(ctx: ImageContext, p: Where, kind: str | None = None) -> np.ndarray:
    cell_img = ctx.channel(p.cell_channel) if p.cell_channel not in (None, "") else None
    return q.regions(ctx.require_labels(), kind or p.region, ring_px=p.ring_px, cell_channel=cell_img)


def _median(s: pd.Series) -> float | None:
    s = s.dropna()
    return round(float(s.median()), 4) if len(s) else None


# ---- spots --------------------------------------------------------------------------------------------
class SpotOptions(Where):
    channel: str = Field("icp8", description=CHANNEL)
    sigma: float = Field(1.5, gt=0, le=20, description="Spot size: about the spot radius / 1.4, in pixels")
    k: float = Field(5.0, gt=0, le=50, description="Detection threshold: higher finds fewer, brighter spots")
    min_distance: int = Field(2, ge=1, le=50, description="Minimum distance between two spots (px)")


@MODULE.analysis(
    description="Count spots (puncta) per nucleus or cell in one channel",
    params=SpotOptions,
    needs=("nuclei", "channel:{channel}"),
)
def spots(ctx: ImageContext):
    p = ctx.params or SpotOptions()
    reg = _region(ctx, p)
    found = q.detect_spots(ctx.channel(p.channel), reg, sigma=p.sigma, k=p.k, min_distance=p.min_distance)
    per = q.count_spots(found, reg)
    n = len(per)
    return (
        {
            "objects": n,
            "spots": int(per.n_spots.sum()),
            "mean_spots_per_object": round(float(per.n_spots.mean()), 3) if n else None,
            "pct_objects_with_spots": round(100 * float((per.n_spots > 0).mean()), 2) if n else None,
            "channel": p.channel,
            "region": p.region,
        },
        per,
    )


class SpotPositionOptions(SpotOptions):
    region: Region = Field("cell", description="Look for spots in each nucleus, cell or cytoplasm")
    pixel_size: float | None = Field(None, gt=0, description="Micrometres per pixel, to report distances in um")


@MODULE.analysis(
    description="Every spot with its position relative to its nucleus (distance to the nuclear edge)",
    params=SpotPositionOptions,
    needs=("nuclei", "channel:{channel}"),
)
def spot_positions(ctx: ImageContext):
    p = ctx.params or SpotPositionOptions()
    reg = _region(ctx, p)
    found = q.detect_spots(ctx.channel(p.channel), reg, sigma=p.sigma, k=p.k, min_distance=p.min_distance)
    pos = q.spot_positions(found, ctx.require_labels(), pixel_size=p.pixel_size)
    inside = pos.edge_distance_px < 0
    return (
        {
            "spots": len(pos),
            "pct_in_nucleus": round(100 * float(inside.mean()), 2) if len(pos) else None,
            "median_edge_distance_px": _median(pos.edge_distance_px),
        },
        pos,
    )


# ---- colocalization -----------------------------------------------------------------------------------
class PixelColocOptions(Where):
    channel_a: str = Field("icp8", description=CHANNEL)
    channel_b: str = Field("marker", description=CHANNEL)
    thresholds: Literal["costes", "otsu", "none"] = Field("costes", description="Thresholds for Manders M1/M2")
    background: Literal["outside", "none"] = Field("outside", description="Subtract each channel's background")
    randomizations: int = Field(0, ge=0, le=1000, description="Costes significance test (0 = off; 100 is typical)")
    block_px: int = Field(3, ge=1, le=20, description="Block size for the randomization (about the PSF, px)")


@MODULE.analysis(
    description="Pixel-based colocalization of two channels per nucleus or cell: Pearson, Manders, Costes",
    params=PixelColocOptions,
    needs=("nuclei", "channel:{channel_a}", "channel:{channel_b}"),
)
def colocalization(ctx: ImageContext):
    p = ctx.params or PixelColocOptions()
    reg = _region(ctx, p)
    a, b = ctx.channel(p.channel_a).astype(float), ctx.channel(p.channel_b).astype(float)
    if p.background == "outside":
        cells = q.regions(ctx.require_labels(), "cell", ring_px=p.ring_px)
        a = np.clip(a - q.background(a, cells), 0, None)
        b = np.clip(b - q.background(b, cells), 0, None)
    t = q.pixel_colocalization(a, b, reg, thresholds=p.thresholds, randomizations=p.randomizations, block_px=p.block_px)
    numbers = {
        "objects": len(t),
        "median_pearson": _median(t.pearson),
        "median_manders_m1": _median(t.manders_m1),
        "median_manders_m2": _median(t.manders_m2),
        "channels": f"{p.channel_a} vs {p.channel_b}",
        "region": p.region,
    }
    if p.randomizations and len(t):
        numbers["pct_significant_p05"] = round(100 * float((t.costes_p < 0.05).mean()), 2)
    return numbers, t


class ObjectColocOptions(Where):
    region: Region = Field("cell", description="Count objects in each nucleus, cell or cytoplasm")
    channel_a: str = Field("icp8", description=CHANNEL)
    channel_b: str = Field("marker", description=CHANNEL)
    objects: Literal["spots", "otsu"] = Field("spots", description="Find objects as spots, or by Otsu threshold")
    sigma: float = Field(1.5, gt=0, le=20, description="Spot size (spots) or smoothing (otsu), px")
    k: float = Field(5.0, gt=0, le=50, description="Spot detection threshold (spots)")
    min_area: int = Field(3, ge=1, description="Smallest object (otsu), px")
    max_distance_px: float = Field(2.0, ge=0, description="Colocalized if overlapping or centroids this close")
    randomizations: int = Field(0, ge=0, le=1000, description="Random placements of B for the expected value")
    pixel_size: float | None = Field(None, gt=0, description="Micrometres per pixel (optional)")


@MODULE.analysis(
    description="Object-based colocalization: objects of channel A that overlap or lie near objects of B",
    params=ObjectColocOptions,
    needs=("nuclei", "channel:{channel_a}", "channel:{channel_b}"),
)
def object_colocalization(ctx: ImageContext):
    p = ctx.params or ObjectColocOptions()
    reg = _region(ctx, p)

    def objs(ch):
        return q.segment_objects(ctx.channel(ch), reg, method=p.objects, sigma=p.sigma, k=p.k, min_area=p.min_area)

    _, cells = q.object_colocalization(
        objs(p.channel_a), objs(p.channel_b), reg, max_distance_px=p.max_distance_px,
        randomizations=p.randomizations, pixel_size=p.pixel_size,
    )  # fmt: skip
    n_a = int(cells.n_a.sum()) if len(cells) else 0
    numbers = {
        "cells": len(cells),
        "objects_a": n_a,
        "objects_b": int(cells.n_b.sum()) if len(cells) else 0,
        "pct_a_colocalized": round(100 * float(cells.n_a_colocalized.sum()) / n_a, 2) if n_a else None,
        "median_jaccard": _median(cells.jaccard) if len(cells) else None,
        "channels": f"{p.channel_a} vs {p.channel_b}",
    }
    if p.randomizations and len(cells) and "expected_fraction" in cells:
        numbers["median_expected_fraction"] = _median(cells.expected_fraction)
    return numbers, cells


# ---- localization -------------------------------------------------------------------------------------
class LocalizationOptions(Options):
    channel: str = Field("icp8", description=CHANNEL)
    ring_px: int = Field(8, ge=1, le=200, description="Cytoplasm = a ring this wide around each nucleus")
    cell_channel: str | None = Field(None, description="Keep cells inside this channel's foreground (optional)")
    background: Literal["outside", "none"] = Field("outside", description="Subtract the channel's background")


@MODULE.analysis(
    description="Nuclear vs cytoplasmic signal per cell: means, N/C ratio, fraction in the nucleus",
    params=LocalizationOptions,
    needs=("nuclei", "channel:{channel}"),
)
def localization(ctx: ImageContext):
    p = ctx.params or LocalizationOptions()
    nuclei = ctx.require_labels()
    cells = q.regions(nuclei, "cell", ring_px=p.ring_px,
                      cell_channel=ctx.channel(p.cell_channel) if p.cell_channel else None)  # fmt: skip
    sig = ctx.channel(p.channel)
    bg = q.background(sig, cells) if p.background == "outside" else 0.0
    t = q.localization(sig, nuclei, cells, bg=bg)
    return (
        {
            "cells": len(t),
            "median_nc_ratio": _median(t.nc_ratio),
            "median_fraction_nuclear": _median(t.fraction_nuclear),
            "background": round(float(bg), 3),
            "channel": p.channel,
        },
        t,
    )


class RadialOptions(LocalizationOptions):
    bin_px: float = Field(1.0, gt=0, le=20, description="Distance bin, px")


@MODULE.analysis(
    description="Mean signal by distance from the nucleus edge (inside negative, outside positive), per cell",
    params=RadialOptions,
    needs=("nuclei", "channel:{channel}"),
)
def radial_profile(ctx: ImageContext):
    p = ctx.params or RadialOptions()
    nuclei = ctx.require_labels()
    cells = q.regions(nuclei, "cell", ring_px=p.ring_px,
                      cell_channel=ctx.channel(p.cell_channel) if p.cell_channel else None)  # fmt: skip
    sig = ctx.channel(p.channel)
    bg = q.background(sig, cells) if p.background == "outside" else 0.0
    t = q.radial_profile(sig, nuclei, cells, bin_px=p.bin_px, bg=bg)
    mean = t.groupby("distance_px")["mean"].mean() if len(t) else pd.Series(dtype=float)
    peak = float(mean.idxmax()) if len(mean) else None
    return {"cells": int(t.label.nunique()) if len(t) else 0, "peak_distance_px": peak, "channel": p.channel}, t


# ---- a signal across the whole image: ICP8 by default -------------------------------------------------
class SignalOptions(Options):
    channel: str = Field("icp8", description=CHANNEL)
    background: Literal["outside", "none"] = Field("outside", description="Subtract the channel's background")
    threshold: str = Field(
        "otsu", description="Positive pixels: otsu, triangle (a sparse bright stain), or above this number"
    )

    @field_validator("threshold", mode="before")
    @classmethod
    def _old_name(cls, v):  # ("recap": what "iris" was called in settings saved before IRIS 7)
        return "iris" if v == "recap" else v


def _signal(ctx: ImageContext, p: SignalOptions):
    nuclei = ctx.require_labels()
    vrc = q.vrc_status(nuclei, ctx.table, ctx.vrc_marks)
    sig = ctx.channel(p.channel)
    bg = q.background(sig, nuclei) if p.background == "outside" else 0.0
    thr = p.threshold if p.threshold in ("otsu", "triangle", "iris") else float(p.threshold)
    return nuclei, vrc, sig, bg, thr


@MODULE.analysis(
    description="ICP8 (or any channel) across the image: per nucleus (ICP8+ vs ICP8-) and for the whole image "
    "(total, mean, positive area, share inside nuclei and inside ICP8+ nuclei)",
    params=SignalOptions,
    needs=("vrc", "channel:{channel}"),
)
def icp8_signal(ctx: ImageContext):
    p = ctx.params or SignalOptions()
    nuclei, vrc, sig, bg, thr = _signal(ctx, p)
    numbers = q.signal_summary(sig, nuclei, vrc, bg=bg, threshold=thr)
    numbers.update(background=round(float(bg), 3), channel=p.channel)
    return numbers, q.signal_per_nucleus(sig, nuclei, vrc, bg=bg)


class CompartmentOptions(SignalOptions):
    threshold: str = Field(
        "iris",
        description="ICP8-positive pixels: iris (the workspace's own ICP8+ cut-off), otsu, triangle, or a number",
    )
    min_area_px: int = Field(6, ge=1, le=10000, description="Ignore pieces of signal smaller than this (px)")
    min_signal_fraction: float = Field(
        0.02, ge=0, le=1, description="Below this much of the nucleus covered, the nucleus counts as having none"
    )
    vrc_fraction: float = Field(
        0.15, ge=0, le=1, description="A VRC: its largest compartment covers at least this much of the nucleus"
    )
    dominance: float = Field(
        0.5, ge=0, le=1, description="A VRC: its largest compartment is at least this much of all of them"
    )
    pixel_size: float | None = Field(None, gt=0, description="Micrometres per pixel (default: what the image says)")


@MODULE.analysis(
    description="Each nucleus with its area, its ICP8 (or any channel), and the compartments that signal forms "
    "inside it: how many, their area, and whether it is one replication compartment (VRC) or scattered puncta",
    params=CompartmentOptions,
    needs=("vrc", "channel:{channel}"),
)
def vrc_per_nucleus(ctx: ImageContext):
    p = ctx.params or CompartmentOptions()
    nuclei, vrc, sig, bg, thr = _signal(ctx, p)
    if p.threshold == "iris":  # exactly the pixels IRIS calls ICP8-positive when it counts
        thr = iris_vrc_level(ctx, sig) - bg
    t = q.vrc_compartments(
        sig, nuclei, vrc, bg=bg, threshold=thr, min_area_px=p.min_area_px,
        min_signal_fraction=p.min_signal_fraction, vrc_fraction=p.vrc_fraction, dominance=p.dominance,
        pixel_size=p.pixel_size or ctx.pixel_size,
    )  # fmt: skip
    t["group"] = t["pattern"].map({"vrc": "VRC", "puncta": "puncta", "none": "no ICP8"})
    numbers = q.compartment_summary(t, q.signal_threshold(sig - bg, thr))
    numbers.update(background=round(float(bg), 3), channel=p.channel,
                   pixel_size_um=p.pixel_size or ctx.pixel_size)  # fmt: skip
    return numbers, t


def iris_vrc_level(ctx: ImageContext, signal: np.ndarray) -> float:
    """The signal value above which IRIS's own counting calls a pixel ICP8-positive: the image's
    normalization.vrc_range and measurement.vrc_threshold (what `icp8_area_fraction` is made of)."""
    from iris.errors import IrisError
    from iris.segment import vrc_range_for

    if ctx.cfg is None:
        raise IrisError(f"{ctx.name} has no settings, so IRIS's own ICP8+ level is unknown: choose a threshold")
    lo, hi = vrc_range_for(np.asarray(signal, dtype=float), ctx.cfg.normalization)
    return float(lo + ctx.cfg.measurement.vrc_threshold * (hi - lo))


class MapOptions(SignalOptions):
    tile_px: int = Field(64, ge=8, le=2048, description="Tile size of the map, px")


@MODULE.analysis(
    description="A map of ICP8 (or any channel) across the image: mean signal, positive area and ICP8+ nuclei per tile",
    params=MapOptions,
    needs=("vrc", "channel:{channel}"),
)
def icp8_map(ctx: ImageContext):
    p = ctx.params or MapOptions()
    nuclei, vrc, sig, bg, thr = _signal(ctx, p)
    t = q.signal_map(sig, nuclei, vrc, bg=bg, tile_px=p.tile_px, threshold=thr)
    m = t["mean"]
    return (
        {
            "tiles": len(t),
            "tile_px": p.tile_px,
            "mean_of_tiles": float(m.mean()),
            "cv_of_tiles": float(m.std() / m.mean()) if m.mean() else None,
            "brightest_tile_mean": float(m.max()),
            "corr_signal_vs_icp8_pos": float(t["mean"].corr(t["icp8_pos_nuclei"]))
            if t["icp8_pos_nuclei"].std()
            else None,
            "channel": p.channel,
        },
        t,
    )


class AroundOptions(SignalOptions):
    bin_px: float = Field(5.0, gt=0, le=100, description="Distance bin, px")
    max_px: float = Field(100.0, gt=0, le=5000, description="How far from the ICP8+ nuclei to look, px")


@MODULE.analysis(
    description="How ICP8 (or any channel) falls off with the distance from the nearest ICP8+ nucleus, across the "
    "image (0: inside one)",
    params=AroundOptions,
    needs=("vrc", "channel:{channel}"),
)
def icp8_around_infected(ctx: ImageContext):
    p = ctx.params or AroundOptions()
    nuclei, vrc, sig, bg, _ = _signal(ctx, p)
    t = q.signal_around(sig, nuclei, vrc, bg=bg, bin_px=p.bin_px, max_px=p.max_px)
    return (
        {
            "icp8_pos_nuclei": int(sum(vrc.values())),
            "inside_mean": float(t["mean"].iloc[0]) if len(t) else None,
            "far_mean": float(t["mean"].iloc[-max(1, len(t) // 4) :].mean()) if len(t) else None,
            "half_falloff_px": q.falloff_px(t),
            "channel": p.channel,
        },
        t,
    )


# ---- data dictionary: what every number and column means (saved with each result, shown in the app) ----
_I = "intensity"
_CH = Col("channels", "The two channels compared, A vs B.")
_REGION = Col("region", "Where it was measured: nucleus, cell (nucleus grown by ring_px) or cytoplasm.")
_BG = Col("background", "The channel's background level, which was subtracted.", _I)
_THR = Col("threshold", "Signal level (background subtracted) above which a pixel counts as positive.", _I)
_VRC_N = Col("ICP8+ nuclei", "Nuclei called infected (ICP8+) by the counting method or a person's mark.", "count")
_OBJECTS = Col("objects", "Number of objects measured (nuclei, cells or cytoplasms, by region).", "count")
_CELLS = Col("cells", "Number of cells measured (each nucleus with its ring).", "count")
_MEAN = Col("signal mean", "Mean signal in the nucleus, background subtracted.", _I)
_TOTAL = Col("signal total", "Sum of the signal over the nucleus, background subtracted.", _I)

MODULE.describe(
    "spots",
    columns={
        "n_spots": Col("spots", "Number of spots found in the object.", "count"),
        "spot_intensity_mean": Col("mean spot intensity", "Mean of the channel at the object's spot centres.", _I),
        "spot_intensity_total": Col("total spot intensity", "Sum of the channel at the object's spot centres.", _I),
    },
    numbers={
        "objects": _OBJECTS,
        "spots": Col("spots", "Spots found in all objects of the image.", "count"),
        "mean_spots_per_object": Col("spots per object", "Mean number of spots per object.", "count"),
        "pct_objects_with_spots": Col("% with spots", "Objects with at least one spot.", "%"),
        "region": _REGION,
    },
)
MODULE.describe(
    "spot_positions",
    columns={
        "y": Col("y", "Row of the spot's centre in the image.", "px"),
        "x": Col("x", "Column of the spot's centre in the image.", "px"),
        "intensity": Col("spot intensity", "The channel's value at the spot's centre.", _I),
        "response": Col(
            "filter response",
            "Strength of the spot in the Laplacian-of-Gaussian filter (higher: a clearer spot).",
            "a.u.",
        ),  # fmt: skip
        "label": Col("nucleus label", "The nucleus (mask label) whose cell the spot is in."),
        "edge_distance_px": Col(
            "distance to the nuclear edge",
            "Distance from the spot to the edge of its nucleus: negative inside the nucleus, positive outside.",
            "px",
        ),  # fmt: skip
        "edge_distance_um": Col("distance to the nuclear edge", "The same in micrometres (with a pixel size).", "um"),
        "nucleus": Col("in the nucleus", "True if the spot is inside the nucleus."),
    },
    numbers={
        "spots": Col("spots", "Spots found in the image.", "count"),
        "pct_in_nucleus": Col("% in the nucleus", "Spots inside a nucleus.", "%"),
        "median_edge_distance_px": Col(
            "median edge distance", "Median distance of the spots to their nuclear edge (negative: inside).", "px"
        ),  # fmt: skip
    },
)
MODULE.describe(
    "colocalization",
    columns={
        "n_px": Col("pixels", "Number of pixels of the object that were compared.", "px2"),
        "pearson": Col(
            "Pearson r", "Pearson correlation of the two channels' pixel intensities in the object.", "-1 to 1"
        ),  # fmt: skip
        "spearman": Col("Spearman rho", "Rank correlation of the two channels' pixel intensities.", "-1 to 1"),
        "manders_m1": Col(
            "Manders M1", "Share of channel A's intensity in pixels where B is above its threshold.", "0-1"
        ),  # fmt: skip
        "manders_m2": Col(
            "Manders M2", "Share of channel B's intensity in pixels where A is above its threshold.", "0-1"
        ),  # fmt: skip
        "overlap": Col("overlap coefficient", "Manders' overlap coefficient of the two channels.", "0-1"),
        "li_icq": Col(
            "Li's ICQ", "Li's intensity correlation quotient: 0.5 = vary together, -0.5 = opposed.", "-0.5 to 0.5"
        ),  # fmt: skip
        "ta": Col("threshold A", "Channel A's threshold used for the object (Costes, Otsu or none).", _I),
        "tb": Col("threshold B", "Channel B's threshold used for the object.", _I),
        "costes_p": Col(
            "Costes p", "Share of randomizations with a Pearson r at least as high (small: not chance).", "0-1"
        ),  # fmt: skip
    },
    numbers={
        "objects": _OBJECTS,
        "median_pearson": Col("median Pearson r", "Median of the objects' Pearson r.", "-1 to 1"),
        "median_manders_m1": Col("median M1", "Median of the objects' Manders M1.", "0-1"),
        "median_manders_m2": Col("median M2", "Median of the objects' Manders M2.", "0-1"),
        "channels": _CH,
        "region": _REGION,
    },
)
MODULE.describe(
    "object_colocalization",
    columns={
        "n_a": Col("objects of A", "Objects found in channel A in the cell.", "count"),
        "n_b": Col("objects of B", "Objects found in channel B in the cell.", "count"),
        "n_a_colocalized": Col(
            "A on B", "Objects of A that overlap an object of B (or lie within max_distance_px).", "count"
        ),  # fmt: skip
        "fraction_colocalized": Col("fraction of A on B", "n_a_colocalized / n_a.", "0-1"),
        "jaccard": Col("Jaccard", "Area of A and B together divided by the area of either.", "0-1"),
        "dice": Col("Dice", "Twice the shared area divided by the two areas' sum.", "0-1"),
        "expected_fraction": Col(
            "expected by chance", "Fraction of A on B when B is placed at random in the cell.", "0-1"
        ),  # fmt: skip
        "p_value": Col("p", "Share of random placements with at least the observed fraction.", "0-1"),
    },
    numbers={
        "cells": _CELLS,
        "objects_a": Col("objects of A", "Objects of channel A in all cells.", "count"),
        "objects_b": Col("objects of B", "Objects of channel B in all cells.", "count"),
        "pct_a_colocalized": Col("% of A on B", "Objects of A that are colocalized with B.", "%"),
        "median_jaccard": Col("median Jaccard", "Median of the cells' Jaccard index.", "0-1"),
        "channels": _CH,
    },
)
MODULE.describe(
    "localization",
    columns={
        "nucleus_mean": Col("nucleus mean", "Mean signal in the nucleus, background subtracted.", _I),
        "cytoplasm_mean": Col("cytoplasm mean", "Mean signal in the ring around the nucleus.", _I),
        "nc_ratio": Col("N/C ratio", "nucleus_mean / cytoplasm_mean: above 1 = more nuclear.", "ratio"),
        "nucleus_total": Col("nucleus total", "Sum of the signal over the nucleus.", _I),
        "cytoplasm_total": Col("cytoplasm total", "Sum of the signal over the ring.", _I),
        "fraction_nuclear": Col("fraction nuclear", "nucleus_total / (nucleus_total + cytoplasm_total).", "0-1"),
        "nucleus_px": Col("nucleus area", "Pixels of the nucleus.", "px2"),
        "cytoplasm_px": Col("cytoplasm area", "Pixels of the ring.", "px2"),
    },
    numbers={
        "cells": _CELLS,
        "median_nc_ratio": Col("median N/C ratio", "Median of the cells' N/C ratios.", "ratio"),
        "median_fraction_nuclear": Col("median fraction nuclear", "Median of the cells' nuclear fractions.", "0-1"),
        "background": _BG,
    },
)
MODULE.describe(
    "radial_profile",
    columns={
        "distance_px": Col(
            "distance from the nuclear edge", "Distance bin: negative inside the nucleus, positive outside.", "px"
        ),  # fmt: skip
        "mean": Col("mean signal", "Mean signal of the cell's pixels at that distance.", _I),
        "n_px": Col("pixels", "Number of pixels in the bin.", "px2"),
    },
    numbers={
        "cells": _CELLS,
        "peak_distance_px": Col(
            "peak distance", "Distance from the nuclear edge where the mean signal is highest.", "px"
        ),  # fmt: skip
    },
)
MODULE.describe(
    "icp8_signal",
    columns={"mean": _MEAN, "integrated": _TOTAL},
    numbers={
        "total": Col("total signal", "Sum of the signal over the whole image, background subtracted.", _I),
        "mean": Col("mean signal", "Mean signal over the whole image, background subtracted.", _I),
        "threshold": _THR,
        "positive_area_fraction": Col("positive area", "Share of the image's pixels above the threshold.", "0-1"),
        "fraction_in_nuclei": Col("signal in nuclei", "Share of the total signal that is inside nuclei.", "0-1"),
        "fraction_in_icp8_pos_nuclei": Col(
            "signal in ICP8+ nuclei", "Share of the total signal inside ICP8+ nuclei.", "0-1"
        ),  # fmt: skip
        "fraction_positive_area_in_nuclei": Col(
            "positive area in nuclei", "Share of the positive pixels that are inside nuclei.", "0-1"
        ),  # fmt: skip
        "mean_icp8_pos_nuclei": Col("mean, ICP8+ nuclei", "Mean of the ICP8+ nuclei's signal means.", _I),
        "mean_icp8_neg_nuclei": Col("mean, ICP8- nuclei", "Mean of the ICP8- nuclei's signal means.", _I),
        "icp8_pos_nuclei": _VRC_N,
        "background": _BG,
    },
)
_PATTERN = "vrc: one large compartment; puncta: scattered smaller ones; none: no signal above the threshold"
MODULE.describe(
    "vrc_per_nucleus",
    columns={
        "signal_mean": _MEAN,
        "signal_integrated": _TOTAL,
        "compartments": Col(
            "compartments", "Number of separate signal-positive compartments in the nucleus.", "count"
        ),  # fmt: skip
        "compartment_area_px": Col(
            "compartment area",
            "Area of all compartments together: the VRC's area, or the summed area of the puncta.",
            "px2",
        ),  # fmt: skip
        "largest_compartment_px": Col("largest compartment", "Area of the nucleus's largest compartment.", "px2"),
        "largest_of_nucleus": Col(
            "largest / nucleus", "Largest compartment's area divided by the nucleus's area.", "0-1"
        ),  # fmt: skip
        "largest_of_compartments": Col(
            "largest / all compartments",
            "Largest compartment's share of the compartment area: near 1 = one compartment.",
            "0-1",
        ),  # fmt: skip
        "occupancy": Col("occupancy", "Compartment area divided by the nucleus's area.", "0-1"),
        "pattern": Col("ICP8 pattern", _PATTERN + "."),
        "*_um2": Col("area", "The same area in square micrometres (when the pixel size is known).", "um2"),
    },
    numbers={
        "icp8_pos_nuclei": _VRC_N,
        "vrc_nuclei": Col("nuclei with a VRC", "Nuclei whose pattern is vrc.", "count"),
        "pct_vrc": Col("% with a VRC", "Nuclei whose pattern is vrc.", "%"),
        "median_vrc_area_px": Col("median VRC area", "Median compartment area of the vrc nuclei.", "px2"),
        "puncta_nuclei": Col("nuclei with puncta", "Nuclei whose pattern is puncta.", "count"),
        "pct_puncta": Col("% with puncta", "Nuclei whose pattern is puncta.", "%"),
        "median_puncta_area_px": Col("median puncta area", "Median summed puncta area of the puncta nuclei.", "px2"),
        "none_nuclei": Col("nuclei without signal", "Nuclei whose pattern is none.", "count"),
        "pct_none": Col("% without signal", "Nuclei whose pattern is none.", "%"),
        "median_nucleus_area_px": Col("median nucleus area", "Median area of the nuclei.", "px2"),
        "median_signal_mean": Col("median signal mean", "Median of the nuclei's signal means.", _I),
        "median_compartments_when_puncta": Col(
            "compartments per puncta nucleus", "Median number of compartments in the puncta nuclei.", "count"
        ),  # fmt: skip
        "threshold": _THR,
        "background": _BG,
        "pixel_size_um": Col("pixel size", "Micrometres per pixel used for the um2 columns; empty if unknown.", "um"),
        "*_um2": Col("area", "The same area in square micrometres.", "um2"),
    },
)
MODULE.describe(
    "icp8_map",
    columns={
        "row": Col("tile row", "The tile's row in the map (0 at the top)."),
        "col": Col("tile column", "The tile's column in the map (0 at the left)."),
        "y0": Col("top", "Row of the tile's top edge in the image.", "px"),
        "x0": Col("left", "Column of the tile's left edge in the image.", "px"),
        "height": Col("height", "The tile's height.", "px"),
        "width": Col("width", "The tile's width.", "px"),
        "mean": Col("mean signal", "Mean signal in the tile, background subtracted.", _I),
        "total": Col("total signal", "Sum of the signal in the tile.", _I),
        "positive_fraction": Col("positive area", "Share of the tile's pixels above the threshold.", "0-1"),
        "nuclei": Col("nuclei", "Nuclei whose centre is in the tile.", "count"),
        "icp8_pos_nuclei": Col("ICP8+ nuclei", "ICP8+ nuclei whose centre is in the tile.", "count"),
    },
    numbers={
        "tiles": Col("tiles", "Number of tiles in the map.", "count"),
        "tile_px": Col("tile size", "Side of a tile.", "px"),
        "mean_of_tiles": Col("mean of tiles", "Mean of the tiles' mean signals.", _I),
        "cv_of_tiles": Col(
            "variation between tiles",
            "Standard deviation of the tiles' means divided by their mean: higher = more uneven.",
            "ratio",
        ),  # fmt: skip
        "brightest_tile_mean": Col("brightest tile", "Mean signal of the brightest tile.", _I),
        "corr_signal_vs_icp8_pos": Col(
            "signal vs ICP8+ nuclei",
            "Correlation across tiles between mean signal and the number of ICP8+ nuclei.",
            "-1 to 1",
        ),  # fmt: skip
    },
)
MODULE.describe(
    "icp8_around_infected",
    columns={
        "distance_px": Col(
            "distance from the nearest ICP8+ nucleus", "Distance bin; 0 = inside an ICP8+ nucleus.", "px"
        ),
        "mean": Col("mean signal", "Mean signal of the image's pixels at that distance, background subtracted.", _I),
        "n_px": Col("pixels", "Number of pixels in the bin.", "px2"),
    },
    numbers={
        "icp8_pos_nuclei": _VRC_N,
        "inside_mean": Col("mean inside", "Mean signal inside the ICP8+ nuclei.", _I),
        "far_mean": Col("mean far away", "Mean signal in the farthest quarter of the distance bins.", _I),
        "half_falloff_px": Col(
            "half fall-off distance",
            "Distance at which the signal has fallen halfway from inside to far away; empty if it does not fall.",
            "px",
        ),  # fmt: skip
    },
)
