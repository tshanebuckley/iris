"""recap's standard analyses of segmented images, for any counting method: spots (puncta),
pixel- and object-based colocalization, and localization (nucleus vs cytoplasm, radial profile).

Every workspace has this module (recap's standard library). Each analysis works on the image's
mask, the corrected one if there is one, else the active counting method's latest run, and on
the channels named by role (dapi, icp8, marker) or number. The computations are in
recap.quantify, which scripts and the marimo notebooks can use directly.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from recap import quantify as q
from recap.modules.api import ImageContext, Module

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


def _signal(ctx: ImageContext, p: SignalOptions):
    nuclei = ctx.require_labels()
    vrc = q.vrc_status(nuclei, ctx.table, ctx.vrc_marks)
    sig = ctx.channel(p.channel)
    bg = q.background(sig, nuclei) if p.background == "outside" else 0.0
    thr = p.threshold if p.threshold in ("otsu", "triangle", "recap") else float(p.threshold)
    return nuclei, vrc, sig, bg, thr


@MODULE.analysis(
    description="ICP8 (or any channel) across the image: per nucleus (VRC+ vs VRC-) and for the whole image "
    "(total, mean, positive area, share inside nuclei and inside VRC+ nuclei)",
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
        "recap",
        description="ICP8-positive pixels: recap (the workspace's own VRC+ cut-off), otsu, triangle, or a number",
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
    if p.threshold == "recap":  # exactly the pixels recap calls ICP8-positive when it counts
        thr = recap_vrc_level(ctx, sig) - bg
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


def recap_vrc_level(ctx: ImageContext, signal: np.ndarray) -> float:
    """The signal value above which recap's own counting calls a pixel ICP8-positive: the image's
    normalization.vrc_range and measurement.vrc_threshold (what `vrc_area_fraction` is made of)."""
    from recap.errors import RecapError
    from recap.segment import vrc_range_for

    if ctx.cfg is None:
        raise RecapError(f"{ctx.name} has no settings, so recap's own VRC+ level is unknown: choose a threshold")
    lo, hi = vrc_range_for(np.asarray(signal, dtype=float), ctx.cfg.normalization)
    return float(lo + ctx.cfg.measurement.vrc_threshold * (hi - lo))


class MapOptions(SignalOptions):
    tile_px: int = Field(64, ge=8, le=2048, description="Tile size of the map, px")


@MODULE.analysis(
    description="A map of ICP8 (or any channel) across the image: mean signal, positive area and VRC+ nuclei per tile",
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
            "corr_signal_vs_vrc_pos": float(t["mean"].corr(t["vrc_pos_nuclei"])) if t["vrc_pos_nuclei"].std() else None,
            "channel": p.channel,
        },
        t,
    )


class AroundOptions(SignalOptions):
    bin_px: float = Field(5.0, gt=0, le=100, description="Distance bin, px")
    max_px: float = Field(100.0, gt=0, le=5000, description="How far from the VRC+ nuclei to look, px")


@MODULE.analysis(
    description="How ICP8 (or any channel) falls off with the distance from the nearest VRC+ nucleus, across the "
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
            "vrc_pos_nuclei": int(sum(vrc.values())),
            "inside_mean": float(t["mean"].iloc[0]) if len(t) else None,
            "far_mean": float(t["mean"].iloc[-max(1, len(t) // 4) :].mean()) if len(t) else None,
            "half_falloff_px": q.falloff_px(t),
            "channel": p.channel,
        },
        t,
    )
