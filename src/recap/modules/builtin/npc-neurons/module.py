"""NPCs and neurons: which nuclei a marker surrounds (Vimentin, in the lab's organoids: neural
progenitor cells, NPCs), which it does not (neurons), and how many of each are VRC+ or VRC-.

Works on the image's nuclei (the corrected mask if there is one, else the active counting
method's latest run) and their VRC calls (with a person's marks on a corrected mask first), like
recap's standard analyses. The computations are recap.quantify.surround, cell_types and
cell_type_counts, which the notebooks and scripts can use too.

How a nucleus is called an NPC: the marker is smoothed a little (sigma 1 px) and thresholded
(triangle, by default: suited to a sparse bright stain on a dark background); in a ring ring_px
wide just outside the nucleus, recap looks in 16 directions from its centre; the nucleus is an NPC
when the marker covers most of the ring in at least min_surround of them (0.5: half way round).
A speck of marker on one side does not make an NPC; a cell body of marker around the nucleus does.
"""

from __future__ import annotations

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from recap import quantify as q
from recap.modules.api import ImageContext, Module

MODULE = Module()


class Options(BaseModel):
    """(A channel or threshold given as a number, e.g. --param channel=2, is taken as its text.)"""

    model_config = ConfigDict(coerce_numbers_to_str=True)


class CellTypeOptions(Options):
    channel: str = Field("marker", description="The marker around NPC nuclei: a role (marker) or a channel number")
    ring_px: int = Field(5, ge=1, le=100, description="Width of the ring around each nucleus that is looked at (px)")
    threshold: str = Field("triangle", description="Marker-positive pixels: triangle, otsu, or above this number")
    min_surround: float = Field(
        0.5, ge=0.05, le=1.0, description="NPC when the marker is around at least this share of the nucleus (0-1)"
    )
    sigma: float = Field(1.0, ge=0, le=10, description="Smooth the marker this much first (px; 0: not at all)")
    positive_name: str = Field("NPC", description="What a surrounded nucleus is called")
    negative_name: str = Field("neuron", description="What any other nucleus is called")


def _types(ctx: ImageContext, p: CellTypeOptions) -> tuple[pd.DataFrame, float]:
    nuclei = ctx.require_labels()
    table, thr = q.surround(ctx.channel(p.channel), nuclei, ring_px=p.ring_px, threshold=p.threshold, sigma=p.sigma)
    vrc = q.vrc_status(nuclei, ctx.table, ctx.vrc_marks)
    return q.cell_types(table, vrc, p.min_surround, p.positive_name, p.negative_name), thr


@MODULE.analysis(
    description="NPCs (nuclei the marker, Vimentin, surrounds) and neurons (the others): how many of each are "
    "VRC+ and VRC-",
    params=CellTypeOptions,
    needs=["vrc", "channel:{channel}"],
)
def npc_neurons(ctx: ImageContext):
    p = ctx.params or CellTypeOptions()
    t, thr = _types(ctx, p)
    numbers = q.cell_type_counts(t, p.positive_name, p.negative_name)
    numbers.update(threshold=round(thr, 3), channel=p.channel)
    return numbers, t


class Icp8Options(CellTypeOptions):
    signal_channel: str = Field("icp8", description="The signal to measure in each nucleus (a role or a number)")


@MODULE.analysis(
    description="ICP8 (or any channel) in each nucleus by cell type (NPC or neuron) and VRC status",
    params=Icp8Options,
    needs=["vrc", "channel:{channel}", "channel:{signal_channel}"],
)
def icp8_by_cell_type(ctx: ImageContext):
    p = ctx.params or Icp8Options()
    t, _ = _types(ctx, p)
    nuclei = ctx.require_labels()
    sig = ctx.channel(p.signal_channel)
    bg = q.background(sig, nuclei)
    per = q.signal_per_nucleus(sig, nuclei, {}, bg=bg).drop(columns=["vrc_pos"], errors="ignore")
    per = per.merge(t[["label", "cell_type", "vrc_pos", "group"]], on="label", how="left")
    numbers: dict = {"background": round(float(bg), 3), "channel": p.signal_channel}
    for group, g in per.groupby("group"):
        key = str(group).lower().replace(" ", "_").replace("+", "_pos").replace("-", "_neg")
        numbers[f"{key}_n"] = len(g)
        numbers[f"{key}_mean"] = round(float(g["mean"].mean()), 4) if len(g) else None
    return numbers, per
