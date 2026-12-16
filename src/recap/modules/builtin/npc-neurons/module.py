"""NPCs and neurons: which nuclei a marker surrounds (Vimentin, in the lab's organoids: neural
progenitor cells, NPCs), which it does not (neurons), and how many of each are ICP8+ or ICP8-.

Works on the image's nuclei (the corrected mask if there is one, else the active counting
method's latest run) and their ICP8 calls (with a person's marks on a corrected mask first), like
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
from recap.modules.api import Col, ImageContext, Module

MODULE = Module()


class Options(BaseModel):
    """(A channel or threshold given as a number, e.g. --param channel=2, is taken as its text.)"""

    model_config = ConfigDict(coerce_numbers_to_str=True)


class CellTypeOptions(Options):
    channel: str = Field(
        "vimentin", description="The stain around NPC nuclei: a stain name (vimentin), marker, or a channel number"
    )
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
    "ICP8+ and ICP8-",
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
    description="ICP8 (or any channel) in each nucleus by cell type (NPC or neuron) and ICP8 status",
    params=Icp8Options,
    needs=["vrc", "channel:{channel}", "channel:{signal_channel}"],
)
def icp8_by_cell_type(ctx: ImageContext):
    p = ctx.params or Icp8Options()
    t, _ = _types(ctx, p)
    nuclei = ctx.require_labels()
    sig = ctx.channel(p.signal_channel)
    bg = q.background(sig, nuclei)
    per = q.signal_per_nucleus(sig, nuclei, {}, bg=bg).drop(columns=["icp8_pos"], errors="ignore")
    per = per.merge(t[["label", "cell_type", "icp8_pos", "group"]], on="label", how="left")
    numbers: dict = {"background": round(float(bg), 3), "channel": p.signal_channel}
    for group, g in per.groupby("group"):
        key = str(group).lower().replace(" ", "_").replace("+", "_pos").replace("-", "_neg")
        numbers[f"{key}_n"] = len(g)
        numbers[f"{key}_mean"] = round(float(g["mean"].mean()), 4) if len(g) else None
    return numbers, per


# ---- data dictionary: what every number and column means (saved with each result, shown in the app) ----
_GROUPS = {
    "npc": Col("NPCs", "Nuclei the marker surrounds (NPCs).", "count"),
    "neuron": Col("neurons", "Nuclei the marker does not surround (counted as neurons).", "count"),
    "npc_icp8_pos": Col("NPC ICP8+", "NPCs that are ICP8+.", "count"),
    "npc_icp8_neg": Col("NPC ICP8-", "NPCs that are ICP8-.", "count"),
    "neuron_icp8_pos": Col("neuron ICP8+", "Neurons that are ICP8+.", "count"),
    "neuron_icp8_neg": Col("neuron ICP8-", "Neurons that are ICP8-.", "count"),
}
_TYPE = Col("cell type", "NPC if the marker surrounds the nucleus (surround >= min_surround), else neuron.")
MODULE.describe(
    "npc_neurons",
    columns={
        "ring_px": Col("ring size", "Number of pixels in the ring around the nucleus that was looked at.", "px2"),
        "ring_mean": Col("ring marker mean", "Mean marker signal (smoothed) in the ring.", "intensity"),
        "ring_positive": Col("ring marker-positive", "Share of the ring's pixels above the marker threshold.", "0-1"),
        "surround": Col(
            "surround",
            "Share of 16 directions around the nucleus in which the marker covers most of "
            "the ring: 1 = all the way round, 0 = none.",
            "0-1",
        ),  # fmt: skip
        "cell_type": _TYPE,
    },
    numbers={
        **_GROUPS,
        "pct_npc": Col("% NPCs", "NPCs as a percentage of all nuclei.", "%"),
        "pct_icp8_pos_of_npc": Col("% ICP8+ of NPCs", "ICP8+ NPCs as a percentage of NPCs with an ICP8 call.", "%"),
        "pct_icp8_pos_of_neuron": Col(
            "% ICP8+ of neurons", "ICP8+ neurons as a percentage of neurons with an ICP8 call.", "%"
        ),  # fmt: skip
        "pct_npc_of_icp8_pos": Col("% NPCs among ICP8+", "NPCs as a percentage of all ICP8+ nuclei.", "%"),
        "no_icp8_call": Col(
            "no ICP8 call", "Nuclei with neither an ICP8+ nor an ICP8- call (left out of the ICP8 counts).", "count"
        ),  # fmt: skip
        "threshold": Col(
            "marker threshold", "Marker level above which a pixel counts as marker-positive.", "intensity"
        ),  # fmt: skip
    },
)
MODULE.describe(
    "icp8_by_cell_type",
    columns={
        "mean": Col("signal mean", "Mean signal in the nucleus, background subtracted.", "intensity"),
        "integrated": Col("signal total", "Sum of the signal over the nucleus, background subtracted.", "intensity"),
        "cell_type": _TYPE,
    },
    numbers={
        "background": Col("background", "The signal channel's background level, which was subtracted.", "intensity"),
        "*_n": Col("nuclei in the group", "Number of nuclei in that group (e.g. npc_icp8_pos_n).", "count"),
        "*_mean": Col("group mean", "Mean of the nuclei's signal means in that group.", "intensity"),
    },
)
