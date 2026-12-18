"""Tables for the app's pages, and opening the workspace's marimo notebooks from the app.

The app does image work: segmenting, counting, correcting. The results of the whole workspace,
every analysis of a module (one notebook each: recap.notebook.prepare_analysis) and every analysis
of your own are marimo notebooks (recap/notebooks, the workspace's notebooks/ folder), opened in a
window of their own: analysis code and plots live in one place. They read the workspace through
recap.notebook_data. (recap's own analysis window was removed in 5.18.)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QTableWidget,
)

from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages


# ---- small pieces ---------------------------------------------------------------------------------
def frame_table(df: pd.DataFrame, max_rows: int = 5000) -> QTableWidget:
    t = C.table([str(c) for c in df.columns])
    fill_frame(t, df, max_rows)
    return t


def _cell(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    if isinstance(v, float):
        return f"{v:.4g}"
    return v


def fill_frame(t: QTableWidget, df: pd.DataFrame, max_rows: int = 5000, tips: dict[str, str] | None = None) -> None:
    """Show a table. tips: {column: what it means} (its data dictionary), shown when the pointer is on a
    column's header; with first-column values as keys (a numbers table), on each row."""
    t.setColumnCount(len(df.columns))
    t.setHorizontalHeaderLabels([str(c) for c in df.columns])
    t.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)  # the table's own order, until clicked
    C.fill(t, [[_cell(v) for v in row] for row in df.head(max_rows).itertuples(index=False)],
           sortable=list(df.columns)[:1] != ["number"])  # fmt: skip
    for j, c in enumerate(df.columns):  # numbers sort as numbers (1, 2, 10), not as text (1, 10, 2)
        if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c]):
            t.setSortingEnabled(False)
            for i, v in enumerate(df[c].head(max_rows)):
                if pd.notna(v):
                    t.item(i, j).setData(Qt.ItemDataRole.DisplayRole, round(float(v), 4) if float(v) % 1 else int(v))
            t.setSortingEnabled(list(df.columns)[:1] != ["number"])
    tips = tips or {}
    for j, c in enumerate(df.columns):
        item = t.horizontalHeaderItem(j)
        if item is not None:
            item.setToolTip(tips.get(str(c), ""))
    if list(df.columns)[:1] == ["number"]:  # (the per-image numbers: one per row)
        for i in range(t.rowCount()):
            tip = tips.get(t.item(i, 0).text(), "")
            for j in range(t.columnCount()):
                t.item(i, j).setToolTip(tip)


def save_csv(parent, df: pd.DataFrame, name: str) -> Path | None:
    if df is None or df.empty:
        messages.information(parent, "recap", "Nothing to export yet.")
        return None
    start = (C.STATE.workspace.root if C.STATE.workspace else Path.home()) / f"{name}.csv"
    path = messages.save_file(parent, "Export as CSV", start, "CSV (*.csv)")
    if path is None:
        return None
    df.to_csv(path, index=False)
    return path


def _say_of(widget):
    """The window's message line, from any of its widgets."""
    for w in (widget, getattr(widget, "win", None)):
        if w is not None and callable(getattr(w, "say", None)):
            return w.say
    return lambda text: None


def open_notebook(widget, name: str | None) -> None:
    """Open one of the workspace's marimo notebooks (None: the list of them) in a window of its own;
    one notebook server per workspace, started on first use."""
    from recap import notebook

    ws = C.STATE.workspace
    if ws is None:
        return
    say = _say_of(widget)
    what = f"the {name} notebook" if name else "the workspace's notebooks"
    say(f"Opening {what} (marimo)...")

    def done(url):
        notebook.show(url)
        where = f"{ws.root.name}/notebooks/{name}.py" if name else f"{ws.root.name}/notebooks/"
        say(f"{what[0].upper() + what[1:]}: open in its own window ({where}).")

    C.run_in_background(lambda: notebook.serve(ws.root, name), done,
                        lambda e: say(f"Could not open {what}: {e}"))  # fmt: skip


def open_notebook_edit(widget, name: str) -> None:
    """Open a notebook of the workspace to change (marimo edit), in a window of its own."""
    from recap import notebook

    ws = C.STATE.workspace
    if ws is None:
        return
    say = _say_of(widget)
    say(f"Opening {name} to edit (marimo)...")

    def done(url):
        notebook.show(url)
        say(f"{name} is open to edit in its own window ({ws.root.name}/notebooks/{name}.py).")

    C.run_in_background(lambda: notebook.serve(ws.root, name, edit=True), done,
                        lambda e: say(f"Could not open {name}: {e}"))  # fmt: skip


def open_analysis(widget, module: str, analysis: str) -> None:
    """Open an analysis of a module as its own marimo notebook (made in the workspace's notebooks/
    folder the first time): its parameters as controls, the result on the image open in recap, Save,
    and Run on every image."""
    from recap import notebook

    ws = C.STATE.workspace
    if ws is None:
        return
    say = _say_of(widget)
    try:
        name = notebook.prepare_analysis(ws.root, module, analysis).stem
    except (RecapError, OSError) as e:
        return say(f"Could not make the notebook of {module} / {analysis}: {e}")
    open_notebook(widget, name)
