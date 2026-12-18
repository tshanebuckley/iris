"""What a recap module is made of, for module authors (people or the assistant).

A module is a folder:

    recap-module.yaml      name, version, the module API it is written for, what it needs (spec.py)
    module.py              defines MODULE = Module(...) with its pipelines and/or analyses
    skills/<skill>/SKILL.md   instructions for the assistant (optional)
    tests/test_*.py        tests, run before the module can be enabled (pytest; recap.modules.testing)
    other files            helpers (`from . import helpers` works in module.py), references, ...

What a module can offer:

    pipeline   a counting METHOD: turns an image into nuclei, a label image and a table with one
               row per nucleus (columns label, area, infected; anything else is kept). Every
               pipeline of every module in the workspace is a method; an image can be counted by
               several, each keeping its own results. The app shows one method at a time (the
               workspace's active method, `pipeline:` in recap-modules.yaml). A method is named
               after its module, or module:pipeline when a module has several pipelines.
    options    Module(options=SomeModel): the method's settings (a pydantic model with defaults),
               set in recap.yaml for the workspace, a batch or an image like recap's own
               (`modules: {<module>: {...}}`), edited in the app's Settings tab, given to the
               pipeline as ctx.options.
    preview    @MODULE.preview: a fast version of the pipeline for the Settings tab's live preview
               (default: the pipeline itself).
    tuning     Module(tuning={"option": [values, ...]}): the options recap may try when tuning
               against the manual counts.
    training   @MODULE.train: learns a model from the workspace's corrected masks (and their
               ICP8 marks); versions are kept and compared like recap's own; the pipeline finds
               the version in use at ctx.model_path.
    analysis   computes something from an image and a mask with its table (the image's
               corrected mask if it has one, else the active method's latest results): numbers
               (a dict) and/or a table (a DataFrame). Run from the Modules window, `recap modules
               run`, or by the assistant; saved in the image's folder under
               modules/<module>/<corrected or method>/<analysis>.json (and .csv).

Module API versions: API_VERSION below is the module API this recap offers, that is, what
recap.modules.api and recap.modules.testing provide and what it means. A module says which one it
was written for (`api:` in recap-module.yaml); recap runs modules written for OLDEST_API to
API_VERSION and refuses others with a message saying what to update.

Example module.py:

    from recap.modules.api import ImageContext, Module

    MODULE = Module()

    @MODULE.analysis(description="Mean nucleus area, in pixels")
    def mean_area(ctx: ImageContext) -> dict:
        table = ctx.require_table()
        return {"mean_area_px": float(table.area.mean()), "n": len(table)}
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel

from recap.errors import RecapError

API_VERSION = 2
# API 2 (recap 5.10): the per-nucleus call is `icp8_pos` in every table (was `infected`; other columns
# took ICP8 names too: recap.compat.OLD_NAMES). A module written for API 1 still runs: its analyses get
# the table with `infected` beside `icp8_pos` (legacy_table), and a pipeline's table may say `infected`.
# Raised (2, 3, ...) only by a change that could break a module written for the one before: a
# name in this module or recap.modules.testing removed or renamed, an argument or field removed,
# or what one means changed. Adding something does not raise it. tests/test_modules.py lists
# what API 1 offers and fails if any of it disappears while API_VERSION is still 1.
OLDEST_API = 1
# The oldest module API this recap still runs. Raise it only when the code that keeps older
# modules working is removed (say so in the CHANGELOG: those modules need updating).

ROLES = ("dapi", "icp8", "marker")


@dataclass
class ImageContext:
    """One image, as a module sees it."""

    name: str
    channels: np.ndarray  # (channel, y, x), as read from the file
    cfg: Any = None  # recap.config.PipelineConfig: the image's settings (batch and image levels applied)
    labels: np.ndarray | None = None  # the image's mask (corrected if any, else the method's latest run), 0 = none
    table: pd.DataFrame | None = None  # the per-nucleus table that belongs to labels (same source)
    path: Path | None = None
    sha256: str | None = None
    params: BaseModel | None = None  # the analysis's parameters (validated), if it declares a model
    options: BaseModel | None = None  # the module's own settings for this image (Module(options=...))
    model_path: Path | None = None  # the trained model version in use (modules with @MODULE.train), if any
    source: str = ""  # where labels and table come from, for people: "corrected mask 2 (ana)", "run ..."
    vrc_marks: dict[int, bool] = field(default_factory=dict)  # a person's ICP8 marks on a corrected mask
    pixel_size: float | None = None  # micrometres per pixel, where the image file says (None: unknown)
    # for a step (@MODULE.step): the image's other masks by step name ("vrc", "marker", module steps)
    masks: dict[str, np.ndarray] = field(default_factory=dict)

    def channel(self, role: str) -> np.ndarray:
        """A stain by role: "dapi", "icp8" or "marker" (from the image's channel settings), or a number."""
        if isinstance(role, int) or str(role).isdigit():
            if not 0 <= int(role) < len(self.channels):
                raise RecapError(
                    f"{self.name} has no channel {role} (it has {len(self.channels)}: 0-{len(self.channels) - 1})"
                )
            return self.channels[int(role)]
        if self.cfg is None:
            raise RecapError(f"{self.name}: no settings, so no channel is known as {role}; use a channel number.")
        idx = self.cfg.input.stain_channels().get(str(role).strip().lower())  # (dapi, icp8, marker, named stains)
        if idx is None:
            raise RecapError(f"{self.name}: no {role} channel in its settings.")
        return self.channels[idx]

    def require_labels(self) -> np.ndarray:
        if self.labels is None:
            raise RecapError(f"{self.name} has no mask yet: run it first.")
        return self.labels

    def require_table(self) -> pd.DataFrame:
        if self.table is None:
            raise RecapError(f"{self.name} has no results yet: run it first.")
        return self.table


@dataclass(frozen=True)
class Col:
    """One column of an analysis's table (or one of its per-image numbers), for its data dictionary:
    a short label for people, what it means, and its unit ("px", "px2", "um", "%", "0-1", ...)."""

    label: str
    meaning: str
    unit: str = ""


def _as_cols(d: dict | None) -> dict[str, Col]:
    out = {}
    for name, v in (d or {}).items():
        if isinstance(v, Col):
            out[name] = v
        elif isinstance(v, str):
            out[name] = Col(name.replace("_", " "), v)
        elif isinstance(v, tuple | list) and 2 <= len(v) <= 3:
            out[name] = Col(*v)
        else:
            raise RecapError(f"columns: {name!r} must be a meaning, (label, meaning[, unit]) or Col(...)")
    return out


def _pattern(own: dict[str, Col], name: str) -> Col | None:
    """A described name with * stands for every column it matches ("pct_*", "*_um2")."""
    from fnmatch import fnmatchcase

    return next((c for k, c in own.items() if "*" in k and fnmatchcase(name, k)), None)


COMMON_COLUMNS: dict[str, Col] = {
    "image": Col("image", "The image's file name."),
    "batch": Col("batch", "The staining batch the image is in; (none) if it is in none."),
    "source": Col(
        "source",
        "What the nuclei came from: corrected (a person's corrected mask) or the counting method "
        "whose latest run was used.",
    ),  # fmt: skip
    "state": Col("state", "current, or out of date: what made the result (module, counts, mask) changed since."),
    "why": Col("why out of date", "Why the result is out of date; empty when it is current."),
    "params": Col("options", "The options the analysis ran with, as JSON."),
    "label": Col(
        "nucleus label",
        "The nucleus's number in the image's mask (the value of its pixels). It changes if the image is counted again.",
    ),  # fmt: skip
    "cell_id": Col("cell ID", "1, 2, 3, ... for each nucleus of the image, in the order of the mask's labels."),
    "y": Col("y", "Row of the nucleus's centre in the image (0 at the top).", "px"),
    "x": Col("x", "Column of the nucleus's centre in the image (0 at the left).", "px"),
    "area_px": Col("area", "Area of the nucleus.", "px2"),
    "icp8_pos": Col(
        "ICP8+",
        "True if the nucleus is infected (ICP8+) by the counting method's call, or a person's mark "
        "on a corrected mask; False if ICP8-.",
    ),  # fmt: skip
    "group": Col(
        "group",
        "The group the nucleus is in, as named by the analysis; the analysis's window draws one layer per group.",
    ),  # fmt: skip
    "channel": Col("channel", "The channel (stain) that was measured."),
    "nuclei": Col("nuclei", "Number of nuclei in the image.", "count"),
    "rows": Col("rows", "Number of rows in the table.", "count"),
}


@dataclass
class Function:
    """A pipeline or an analysis that a module offers."""

    name: str
    kind: str  # "pipeline" or "analysis"
    fn: Callable
    description: str = ""
    params: type[BaseModel] | None = None
    needs: tuple[str, ...] = ()  # what an image must have first (analyses; see Module.analysis)
    columns: dict[str, Col] = field(default_factory=dict)  # the data dictionary of its table
    numbers: dict[str, Col] = field(default_factory=dict)  # ... and of its per-image numbers

    def dictionary(self, table_columns=(), number_names=()) -> list[dict[str, str]]:
        """The data dictionary of what it returned: one entry per per-image number and per table column
        ({"table": "numbers" or "table", "column", "label", "unit", "meaning"}), in their order. Columns
        recap itself adds or every analysis shares are described by recap (COMMON_COLUMNS); a column
        the module did not describe has an empty meaning."""
        out = []
        for kind, names, own in (("numbers", number_names, self.numbers), ("table", table_columns, self.columns)):
            for name in names:
                col = (
                    own.get(name) or _pattern(own, name) or COMMON_COLUMNS.get(name) or Col(name.replace("_", " "), "")
                )
                out.append({"table": kind, "column": name, "label": col.label, "unit": col.unit,
                            "meaning": col.meaning})  # fmt: skip
        return out

    def options(self, values: dict | BaseModel | None = None) -> BaseModel | None:
        """The validated options (defaults for anything not given); None if it takes none."""
        if self.params is None:
            return None
        if isinstance(values, self.params):
            return values
        return self.params.model_validate(values or {})

    def run(self, ctx: ImageContext, **options):
        """Call it as recap does: ctx.params set to the validated options (for tests, too)."""
        ctx.params = self.options(options)
        return self.fn(ctx)


@dataclass
class AnalysisOutput:
    """What an analysis returns, normalised: summary numbers and an optional table."""

    numbers: dict[str, Any] = field(default_factory=dict)
    table: pd.DataFrame | None = None


@dataclass
class TrainingExample:
    """One corrected image for @MODULE.train: the image, its corrected mask, and ICP8+ (True) or ICP8-
    (False) for each nucleus (a person's mark where there is one, else recap's call)."""

    name: str
    channels: np.ndarray
    labels: np.ndarray
    vrc: dict[int, bool]
    cfg: Any = None
    options: BaseModel | None = None


class Module:
    """A module's functions. In module.py: MODULE = Module(), then decorate functions.

    options: a pydantic model of the module's settings (every field needs a default);
    tuning: accepted so older modules load; unused since 5.11 (tuning was removed)."""

    def __init__(self, options: type[BaseModel] | None = None, tuning: dict[str, list] | None = None) -> None:
        self.functions: dict[str, Function] = {}
        self.options_model = options
        self.tuning = dict(tuning or {})
        self.preview_fn: Callable | None = None
        self.train_fn: Callable | None = None
        self.step_places: dict[str, dict] = {}  # @step functions: {name: {title, after, before, needs}}
        if self.tuning and options is None:
            raise RecapError("Module(tuning=...) needs Module(options=...): tuning tries option values")
        for k in self.tuning:
            if options is not None and k not in options.model_fields:
                raise RecapError(f"tuning names {k!r}, which is not one of the module's options")

    def options(self, values: dict | BaseModel | None = None) -> BaseModel | None:
        """The module's validated settings (defaults for anything not given); None if it has none."""
        if self.options_model is None:
            return None
        if isinstance(values, self.options_model):
            return values
        return self.options_model.model_validate(values or {})

    def preview(self, fn: Callable) -> Callable:
        """fn(ctx) -> Result, like a pipeline but fast enough for a live preview."""
        self.preview_fn = fn
        return fn

    def train(self, fn: Callable) -> Callable:
        """fn(examples: list[TrainingExample], out: Path, options, progress) -> dict of numbers. Write
        the model's files into out (a new version folder); progress(done, total) is optional to call."""
        self.train_fn = fn
        return fn

    def _add(self, kind: str, fn: Callable | None, name: str | None, description: str | None, params,
             needs: tuple[str, ...] = (), columns: dict | None = None, numbers: dict | None = None):  # fmt: skip
        for need in needs:
            check_need(need)
        columns, numbers = _as_cols(columns), _as_cols(numbers)

        def register(f: Callable) -> Callable:
            n = name or f.__name__
            if n in self.functions:
                raise RecapError(f"two functions named {n!r} in one module")
            doc = (description or (f.__doc__ or "").strip().split("\n\n")[0]).strip()
            self.functions[n] = Function(n, kind, f, " ".join(doc.split()), params, tuple(needs), columns, numbers)
            return f

        return register(fn) if fn is not None else register

    def pipeline(self, fn: Callable | None = None, *, name: str | None = None, description: str | None = None):
        """fn(ctx: ImageContext) -> recap.pipeline.Result (use make_result)."""
        return self._add("pipeline", fn, name, description, None)

    def step(
        self,
        fn: Callable | None = None,
        *,
        name: str | None = None,
        title: str | None = None,
        description: str | None = None,
        after: str | None = None,
        before: str | None = None,
        needs: tuple[str, ...] | list[str] = ("nuclei",),
    ):
        """A step of an image's masks (recap.steps): fn(ctx: ImageContext) -> a 2-D mask the size of
        the image (what is not 0 is in it). It appears among the Masks steps where it says: after or
        before the step it names ("nuclei", "icp8", "vrc", "marker", or "<module>-<step>"); neither:
        last. needs: the steps a person must have accepted before it opens. A person accepts its mask
        like any other; an agent makes and submits it in the same loop."""
        if after and before:
            raise RecapError("a step says after or before, not both")

        def register(f: Callable) -> Callable:
            n = name or f.__name__
            self._add("step", f, n, description, None)
            self.step_places[n] = {"title": title or n.replace("_", " ").capitalize(), "after": after,
                                   "before": before, "needs": tuple(needs)}  # fmt: skip
            return f

        return register(fn) if fn is not None else register

    @property
    def steps(self) -> dict[str, Function]:
        return {k: f for k, f in self.functions.items() if f.kind == "step"}

    def analysis(
        self,
        fn: Callable | None = None,
        *,
        name: str | None = None,
        description: str | None = None,
        params: type[BaseModel] | None = None,
        needs: tuple[str, ...] | list[str] = (),
        columns: dict | None = None,
        numbers: dict | None = None,
    ):
        """fn(ctx: ImageContext) -> dict of numbers, a DataFrame, or (dict, DataFrame). With params
        (a pydantic model), ctx.params holds the validated parameters.

        needs: what each image must have before the analysis can run on it; recap checks them first,
        skips the images that lack one with the reason, and the app says what to do:
            "nuclei"              a mask: a counting run (or a corrected mask)
            "vrc"                 a mask with ICP8+/ICP8- calls (counted, or marked by a person)
            "channel:ROLE"        a channel role in the image's settings (dapi, icp8, marker)
            "channel:{OPTION}"    the channel an option names (e.g. "channel:{channel}"), if a role
            "analysis:MODULE/NAME"  that analysis saved for the image first

        columns, numbers: the data dictionary of the table's columns and of the per-image numbers:
        {name: Col(label, meaning, unit)} (or a meaning, or (label, meaning[, unit])); a name with *
        describes every column it matches ("pct_*"). MODULE.describe(...) adds them after the fact.
        recap saves it next to each result
        (<analysis>.dictionary.csv) and shows it wherever the table is shown, so describe every
        column you return."""
        return self._add("analysis", fn, name, description, params, tuple(needs), columns, numbers)

    def describe(self, analysis: str, columns: dict | None = None, numbers: dict | None = None) -> None:
        """Add to an analysis's data dictionary (see analysis(columns=, numbers=))."""
        fn = self.functions.get(analysis)
        if fn is None:
            raise RecapError(f"describe: no function named {analysis!r} in this module")
        fn.columns.update(_as_cols(columns))
        fn.numbers.update(_as_cols(numbers))

    @property
    def pipelines(self) -> dict[str, Function]:
        return {k: f for k, f in self.functions.items() if f.kind == "pipeline"}

    @property
    def analyses(self) -> dict[str, Function]:
        return {k: f for k, f in self.functions.items() if f.kind == "analysis"}


_NEED = re.compile(
    r"^(nuclei|vrc|channel:([a-z][a-z0-9_-]*|\{[a-z_][a-z0-9_]*\})|analysis:[a-z0-9-]+/[a-z_][a-z0-9_]*)$"
)


def check_need(need: str) -> str:
    if not _NEED.match(need):
        raise RecapError(
            f"needs: {need!r} is not nuclei, vrc, channel:ROLE, channel:{{OPTION}} or analysis:MODULE/NAME"
        )
    return need


def normalise_output(value: Any) -> AnalysisOutput:
    if isinstance(value, AnalysisOutput):
        return value
    if isinstance(value, pd.DataFrame):
        return AnalysisOutput({"rows": len(value)}, value)
    if isinstance(value, tuple) and len(value) == 2:
        return AnalysisOutput(dict(value[0]), value[1])
    if isinstance(value, dict):
        return AnalysisOutput(dict(value))
    raise RecapError(f"an analysis must return a dict, a DataFrame or both, not {type(value).__name__}")


def measure_objects(labels: np.ndarray, channels: np.ndarray, icp8_pos: np.ndarray | None = None) -> pd.DataFrame:
    """A table for a label image: label, area, centroid, mean intensity of each channel, and
    icp8_pos (False unless given: a bool per label, in label order)."""
    from skimage.measure import regionprops_table

    props = regionprops_table(
        labels, intensity_image=np.moveaxis(channels, 0, -1), properties=("label", "area", "centroid", "intensity_mean")
    )
    df = pd.DataFrame(props).rename(columns={"centroid-0": "y", "centroid-1": "x"})
    df = df.rename(columns={f"intensity_mean-{i}": f"mean_ch{i}" for i in range(len(channels))})
    df["icp8_pos"] = np.asarray(icp8_pos, bool) if icp8_pos is not None else False
    return df


def legacy_table(table, api: int):
    """The per-nucleus table as a module written for that API expects it: for API 1, with the call
    under its old name `infected` as well."""
    if table is None or api >= 2 or "icp8_pos" not in table.columns or "infected" in table.columns:
        return table
    return table.assign(infected=table["icp8_pos"])


def make_result(labels: np.ndarray, table: pd.DataFrame, channels: np.ndarray):
    """A recap.pipeline.Result from a pipeline module's mask and table, so recap saves, counts and
    shows it like its own (the table needs columns label, area, icp8_pos; a module written for API 1
    may still call that column `infected`)."""
    from recap.compat import modern
    from recap.pipeline import Result

    table = modern(table)
    missing = {"label", "area", "icp8_pos"} - set(table.columns)
    if missing:
        raise RecapError(f"a pipeline's table needs the columns {sorted(missing)}")
    blank = np.zeros(labels.shape, np.float32)
    return Result(
        labels.astype(np.int32),
        table.reset_index(drop=True),
        blank if len(channels) < 1 else _norm(channels[0]),
        blank if len(channels) < 2 else _norm(channels[1]),
    )


def _norm(a: np.ndarray) -> np.ndarray:
    lo, hi = np.percentile(a, (1, 99.8))
    return np.clip((a.astype(np.float32) - lo) / max(float(hi - lo), 1e-6), 0, 1)
