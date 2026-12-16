"""The analysis's window (an analysis on the open image, next to an overlay on the image), and opening
the workspace's marimo notebooks from the app.

The app does image work: segmenting, counting, correcting, and previewing an analysis on one
image. The results of the whole workspace, and every analysis of your own, are marimo notebooks
(recap/notebooks, the workspace's notebooks/ folder), opened in a window of their own: analysis
code and plots live in one place. Both read the workspace through recap.notebook_data.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from qtpy.QtCore import Qt
from qtpy.QtGui import QBrush
from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from recap import notebook_data as nd
from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages

MEASURE_PREFIX = "measure: "  # the analysis windows' layers on the image (shown while one is open)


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


# ---- Measure -------------------------------------------------------------------------------------
def _channel_options(ctx) -> list[str]:
    roles = []
    for r in ("dapi", "icp8", "marker"):
        try:
            ctx.channel(r)
            roles.append(r)
        except Exception:  # noqa: BLE001 (a role this image does not have)
            pass
    return roles + [str(i) for i in range(len(ctx.channels))]


class MeasureTab(QWidget):
    def __init__(self, win=None, only: tuple[str, str] | None = None):
        """only: (module, analysis) to offer just that analysis (an analysis window)."""
        super().__init__()
        self.win = win
        self.only = only
        self.fields: dict[str, QWidget] = {}
        self.result = None
        self.ctx = None
        self._worker = None
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Analysis:"))
        self.analysis = QComboBox()
        self.analysis.activated.connect(lambda *_: self.build_form())
        self.analysis.setToolTip(
            "The analysis to run on the open image; greyed: the image lacks a stain it needs with its usual options"
        )
        row.addWidget(self.analysis, 1)
        self.chooser = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        self.chooser.setLayout(row)
        self.chooser.setVisible(only is None)
        lay.addWidget(self.chooser)
        self.about = QLabel("")
        self.about.setWordWrap(True)
        self.about.setStyleSheet("color: gray")
        lay.addWidget(self.about)
        # what the analysis needs and this image lacks (recap.modules.api: needs), with the fix
        self.need_box = QWidget()
        self.need_box.setStyleSheet("background: #fff3cd; color: #664d03; border-radius: 4px")
        need_row = QHBoxLayout(self.need_box)
        need_row.setContentsMargins(8, 4, 8, 4)
        self.need_text = QLabel("")
        self.need_text.setWordWrap(True)
        need_row.addWidget(self.need_text, 1)
        self.need_btn = QPushButton("")
        self.need_btn.clicked.connect(self.fix_need)
        self.need_btn.setToolTip("Do what the analysis needs first (run the image, open its settings, ...)")
        need_row.addWidget(self.need_btn)
        self.need_box.setVisible(False)
        self._fix: str | None = None
        lay.addWidget(self.need_box)
        self.form_box = QGroupBox("Options")
        self.form = QFormLayout(self.form_box)
        lay.addWidget(self.form_box)
        row = QHBoxLayout()
        self.measure_btn = QPushButton("Measure this image")
        self.measure_btn.setToolTip("Run the analysis on the open image and show the result and an overlay (not saved)")
        self.measure_btn.clicked.connect(self.measure)
        row.addWidget(self.measure_btn)
        self.save_btn = QPushButton("Save for this image")
        self.save_btn.setToolTip("Keep the result with the image (it then shows in the Results tab)")
        self.save_btn.clicked.connect(lambda: self.save(every=False))
        row.addWidget(self.save_btn)
        self.all_btn = QPushButton("Run on every image")
        self.all_btn.setToolTip("Run with these options on every image that has results, and save each")
        self.all_btn.clicked.connect(lambda: self.save(every=True))
        row.addWidget(self.all_btn)
        lay.addLayout(row)
        self.status = QLabel("Open an image, choose an analysis and press Measure this image.")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.numbers = C.table(["number", "value"])
        self.numbers.horizontalHeader().setStretchLastSection(True)
        self.numbers.setMaximumHeight(170)
        lay.addWidget(self.numbers)
        self.table = C.table(["label"])
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        b = QPushButton("Export table CSV...")
        b.clicked.connect(lambda: save_csv(self, self.result.table if self.result else None, "measurement"))
        row.addWidget(b)
        row.addStretch()
        nb = QPushButton("Open as notebook...")
        nb.setToolTip("The same in a marimo notebook you can change (opens in a window of its own)")
        nb.clicked.connect(lambda: open_notebook(self, "measure"))
        row.addWidget(nb)
        lay.addLayout(row)
        C.STATE.listen(self, on_workspace=lambda ws: self.fill_analyses(), on_open=lambda sha: self.image_changed(),
                       on_changed=self.check_needs)  # (e.g. a run finished: the notice goes)  # fmt: skip

    # the analyses and their options
    def fill_analyses(self) -> None:
        ws = C.STATE.workspace
        keep = self.analysis.currentData()
        self.analysis.clear()
        found = []
        if ws is not None:
            try:
                found = nd.analyses(ws)
            except RecapError as e:
                self.status.setText(str(e))
        found.sort(key=lambda a: (a["module"] != "quantify", a["module"], a["analysis"]))
        if self.only is not None:
            found = [a for a in found if (a["module"], a["analysis"]) == self.only]
        fits = {}
        if ws is not None and C.STATE.sha:  # which analyses fit the open image's stains
            from recap.modules.manager import ModuleManager

            try:
                fits = ModuleManager(ws.root).fits(ws, C.STATE.sha)["analyses"]
            except (RecapError, ValueError):
                fits = {}
        for a in found:
            key = (a["module"], a["analysis"])
            why = fits.get(key)
            self.analysis.addItem(f"{a['analysis'].replace('_', ' ')}  ({a['module']})", key)
            i = self.analysis.count() - 1
            tip = a.get("description", "") + (f"\nNot for this image with its usual options: {why}" if why else "")
            self.analysis.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
            if why:  # (still selectable: another channel can be chosen in its options)
                self.analysis.setItemData(i, QBrush(Qt.GlobalColor.gray), Qt.ItemDataRole.ForegroundRole)
        self._found = {(a["module"], a["analysis"]): a for a in found}
        keys = [self.analysis.itemData(i) for i in range(self.analysis.count())]
        self.analysis.setCurrentIndex(keys.index(keep) if keep in keys else 0)  # (findData misses tuples)
        self.build_form()

    def build_form(self) -> None:
        keep = {n: self._value(w) for n, w in self.fields.items()}  # (same analysis: keep what was chosen)
        same = getattr(self, "_form_for", None) == self.analysis.currentData()
        self._form_for = self.analysis.currentData()
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}
        key = self.analysis.currentData()
        a = getattr(self, "_found", {}).get(key)
        if a is None:
            self.about.setText("No analyses: add a module in Modules.")
            return
        self.about.setText(a.get("description", ""))
        chans = _channel_options(self.ctx) if self.ctx is not None else ["dapi", "icp8", "marker"]
        for f in a["params"]:
            w = self._control(f, chans)
            w.setToolTip(f["description"])
            if isinstance(w, QComboBox) and "channel" in f["name"]:
                w.currentTextChanged.connect(lambda *_: self.check_needs())  # (another channel: ready?)
            self.fields[f["name"]] = w
            if same and f["name"] in keep:
                self._set_value(w, keep[f["name"]])
            self.form.addRow(f["name"].replace("_", " "), w)
        self.form_box.setVisible(bool(self.fields))
        self.check_needs()

    @staticmethod
    def _control(f: dict, chans: list[str]) -> QWidget:
        default = f["default"]
        if f["choices"]:
            w = QComboBox()
            w.addItems([str(c) for c in f["choices"]])
            w.setCurrentText(str(default))
        elif "channel" in f["name"]:
            w = QComboBox()
            w.setEditable(True)
            opts = ([""] if f["optional"] else []) + chans
            w.addItems(opts)
            # (a role this image's settings lack stays shown, so the notice above can say so)
            w.setCurrentText(str(default) if default is not None else opts[0])
        elif f["type"] == "boolean":
            w = QCheckBox()
            w.setChecked(bool(default))
        elif f["type"] == "integer":
            w = QSpinBox()
            w.setRange(int(f["minimum"] if f["minimum"] is not None else -1_000_000),
                       int(f["maximum"] if f["maximum"] is not None else 1_000_000))  # fmt: skip
            w.setValue(int(default or 0))
        elif f["type"] == "number":
            w = QDoubleSpinBox()
            w.setDecimals(3)
            w.setRange(float(f["minimum"] if f["minimum"] is not None else -1e9),
                       float(f["maximum"] if f["maximum"] is not None else 1e9))  # fmt: skip
            w.setSingleStep(0.1)
            if f["optional"] and default is None:
                w.setSpecialValueText("(none)")
                w.setValue(w.minimum())
            else:
                w.setValue(float(default or 0))
        else:
            from qtpy.QtWidgets import QLineEdit

            w = QLineEdit("" if default is None else str(default))
        return w

    @staticmethod
    def _value(w):
        if isinstance(w, QComboBox):
            return w.currentText().strip() or None
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QDoubleSpinBox):
            return None if w.specialValueText() and w.value() == w.minimum() else w.value()
        if isinstance(w, QSpinBox):
            return w.value()
        return w.text().strip() or None

    @staticmethod
    def _set_value(w, v) -> None:
        if isinstance(w, QComboBox):
            w.setCurrentText("" if v is None else str(v))
        elif isinstance(w, QCheckBox):
            w.setChecked(bool(v))
        elif isinstance(w, QDoubleSpinBox | QSpinBox):
            w.setValue(w.minimum() if v is None else v)
        else:
            w.setText("" if v is None else str(v))

    def params(self) -> dict:
        out = {name: self._value(w) for name, w in self.fields.items()}
        return {k: v for k, v in out.items() if v is not None}

    # what the analysis needs first
    def check_needs(self) -> None:
        """Is the open image ready for the analysis (counted, channels set...)? If not, say what to do
        first, offer it, and keep Measure off until then; out-of-date counts get a warning only."""
        from recap.modules.manager import ModuleManager

        ws, sha, key = C.STATE.workspace, C.STATE.sha, self.analysis.currentData()
        self._fix, ready, text = None, True, ""
        if ws is not None and sha is not None and key is not None:
            try:
                r = ModuleManager(ws.root).readiness(ws, key[0], key[1], [sha], self.params() or None)[0]
            except (RecapError, ValueError):
                r = None
            if r is not None and (r.missing or r.warnings):
                ready, self._fix = r.ready, r.fix
                text = (f"{key[0]} / {key[1]} needs more first: " if not r.ready else "Note: ") + r.message() + "."
            elif r is not None:
                stale = self._saved_stale(ws, sha, key)
                if stale:
                    text = f"Its saved result for this image is out of date ({stale}): Save for this image again."
        labels = {"count": "Run the counting on this image", "settings": "Open Settings", "correct": "Open Masks"}
        fix = self._fix or ""
        self.need_btn.setText(labels.get(fix, f"Run {fix.split(':', 1)[1]}" if fix.startswith("analysis:") else ""))
        self.need_btn.setVisible(bool(fix))
        self.need_text.setText(text)
        self.need_box.setVisible(bool(text))
        for b in (self.measure_btn, self.save_btn):
            b.setEnabled(ready)

    @staticmethod
    def _saved_stale(ws, sha: str, key) -> str:
        """Why the analysis's saved result for this image no longer matches (recap.modules.pins), or ""."""
        from recap.modules.manager import ModuleManager
        from recap.modules.spec import method_folder_name

        mm = ModuleManager(ws.root)
        base = ws.image_folder(sha) / "modules" / key[0]
        for used in ("corrected", method_folder_name(mm.shown())):
            js = base / used / f"{key[1]}.json"
            if js.is_file():
                try:
                    return "; ".join(mm.saved_state(ws, js))
                except (RecapError, ValueError, OSError):
                    return ""
        return ""

    def fix_need(self) -> None:
        fix, win = self._fix or "", self.win
        if fix == "count" and win is not None and hasattr(win, "images"):
            self.need_text.setText("Counting this image... Measure comes back on when it has finished.")
            self.need_btn.setVisible(False)
            win.images.run_images("current")  # (when the run has finished, check_needs clears this)
        elif fix in ("settings", "correct") and win is not None and hasattr(win, "tabs"):
            from recap.gui.window import TABS

            win.tabs.setCurrentIndex(TABS.index("settings" if fix == "settings" else "masks"))
        elif fix.startswith("analysis:") and self.only is not None and hasattr(win, "show_analysis"):
            module, analysis = fix.split(":", 1)[1].split("/")
            other = win.show_analysis(module, analysis)  # (that analysis, in its own window)
            other.page.status.setText(f"Save for this image; {self.only[1].replace('_', ' ')} can then run.")
        elif fix.startswith("analysis:"):
            module, analysis = fix.split(":", 1)[1].split("/")
            keys = [self.analysis.itemData(k) for k in range(self.analysis.count())]
            i = keys.index((module, analysis)) if (module, analysis) in keys else -1
            if i >= 0:
                self.analysis.setCurrentIndex(i)
                self.build_form()
                self.status.setText(f"First {analysis} ({module}): Save for this image, then come back.")

    # running
    def image_changed(self) -> None:
        self.ctx, self.result = None, None
        self.clear_overlay()
        fill_frame(self.numbers, pd.DataFrame(columns=["number", "value"]))
        fill_frame(self.table, pd.DataFrame(columns=["label"]))
        self.status.setText("Press Measure this image.")
        self.fill_analyses()  # (what fits this image's stains; ends with check_needs)

    def _context(self):
        from recap.modules.manager import image_context

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            raise RecapError("Open an image first (Images tab: double-click it).")
        if self.ctx is None:
            self.ctx = image_context(ws, sha)
            self.build_form()  # (its channel names)
        return self.ctx

    def measure(self) -> None:
        key = self.analysis.currentData()
        if key is None:
            return
        try:
            ctx = self._context()
        except RecapError as e:
            self.status.setText(str(e))
            return
        params, ws = self.params(), C.STATE.workspace
        self._busy(True, "Measuring...")

        def work():
            out = nd.run_live(ctx, *key, params, ws=ws)
            lay = nd.overlay(ctx, key[1], params) if key[0] == "quantify" else {"masks": [], "points": None}
            lay["masks"] = lay["masks"] + nd.group_overlay(ctx, out.table)["masks"]  # (a layer per group)
            return out, lay

        self._worker = C.run_in_background(work, self._shown, self._failed)

    def _shown(self, res) -> None:
        self._busy(False)
        self.result, lay = res
        nums = pd.DataFrame([(k, v) for k, v in (self.result.numbers or {}).items()], columns=["number", "value"])
        from recap.dictionary import tips

        key = self.analysis.currentData()
        fn = getattr(self, "_found", {}).get(key, {}).get("fn")
        tab = self.result.table if self.result.table is not None else pd.DataFrame(columns=["label"])
        entries = fn.dictionary(list(tab.columns), list(self.result.numbers or {})) if fn is not None else []
        fill_frame(self.numbers, nums, tips=tips(entries, "numbers"))
        fill_frame(self.table, tab, tips=tips(entries, "table"))
        self.draw_overlay(lay)
        self.status.setText(f"{len(tab)} row(s). Not saved: Save for this image keeps it.")

    def _failed(self, e) -> None:
        self._busy(False)
        self.status.setText(f"Could not measure: {e}")

    def _busy(self, busy: bool, text: str = "") -> None:
        for b in (self.measure_btn, self.save_btn, self.all_btn):
            b.setEnabled(not busy)
        if text:
            self.status.setText(text)

    def save(self, every: bool) -> None:
        from recap.modules.manager import ModuleManager

        ws, key, sha = C.STATE.workspace, self.analysis.currentData(), C.STATE.sha
        if ws is None or key is None:
            return
        if every:
            shas = [r["sha256"] for r in ws.status() if r.get("n_nuclei") is not None or r.get("edited_masks")]
            if not shas:
                self.status.setText("No image has results yet: run them in the Images tab.")
                return
            if not messages.ask(self, f"Run {key[1]} on {len(shas)} image(s) with these options and save each?"):
                return
        elif sha is None:
            self.status.setText("Open an image first.")
            return
        else:
            shas = [sha]
        params = self.params()
        self._busy(True, f"Running on {len(shas)} image(s)...")

        def work():
            return ModuleManager(ws.root).run_analysis(ws, key[0], key[1], shas, params=params)

        def done(rows):
            self._busy(False)
            skipped = [r for r in rows if "skipped" in r]
            text = f"Saved for {len(rows) - len(skipped)} image(s). See the Results notebook."
            if skipped:
                text += f" {len(skipped)} skipped, e.g. {skipped[0]['image']}: {skipped[0]['skipped']}."
            self.status.setText(text)
            from recap.gui import notify

            notify.toast(text, "warning" if skipped else "success", self)
            C.STATE.changed()

        self._worker = C.run_in_background(work, done, self._failed)

    # the overlay
    def clear_overlay(self) -> None:
        if self.win is None:
            return
        for ly in [ly for ly in self.win.viewer.layers if ly.name.startswith(MEASURE_PREFIX)]:
            self.win.viewer.layers.remove(ly)

    def draw_overlay(self, lay: dict) -> None:
        if self.win is None:
            return
        self.clear_overlay()
        colours = {"nuclei": "white", "cell": "yellow", "objects A": "magenta", "objects B": "cyan"}
        for name, labels in lay.get("masks", []):
            if name == "nuclei":
                continue  # (recap's outlines are on the image already)
            layer = self.win.viewer.add_labels(np.asarray(labels).astype(np.int32), name=MEASURE_PREFIX + name,
                                               opacity=0.9)  # fmt: skip
            layer.contour = 1
            self._colour(layer, colours.get(name, "white"))
        pts = lay.get("points")
        if pts is not None and len(pts):
            self.win.viewer.add_points(np.c_[pts["y"], pts["x"]], name=MEASURE_PREFIX + "spots", size=5,
                                       face_color="transparent", border_color="red")  # fmt: skip
        self.win._apply_tab()

    @staticmethod
    def _colour(layer, colour: str) -> None:
        try:
            from napari.utils.colormaps import DirectLabelColormap

            layer.colormap = DirectLabelColormap(color_dict={None: colour, 0: "transparent"})
        except Exception:  # noqa: BLE001 (older napari: its own colours)
            pass

    def describe(self) -> str:
        """What was measured, for messages and tests."""
        key = self.analysis.currentData()
        return json.dumps({"analysis": key, "params": self.params()})


class AnalysisWindow(QWidget):
    """One analysis in a window of its own: its options, what it needs, its result for the open image
    (it follows the active view), saving it for this image or every image."""

    def __init__(self, win, module: str, analysis: str):
        super().__init__(win, Qt.WindowType.Window)
        self.win, self.key = win, (module, analysis)
        self.setWindowTitle(f"recap analysis: {analysis.replace('_', ' ')} ({module})")
        self.resize(620, 720)
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.page = MeasureTab(win, only=self.key)
        lay.addWidget(self.page, 1)
        C.STATE.listen(self, on_open=lambda sha: self.show_head())
        self.page.fill_analyses()
        self.page.image_changed()
        self.show_head()

    def closeEvent(self, event):  # noqa: N802 (Qt name)
        """Its overlay goes from the image with it, and it stops listening (the next Analyses > this
        analysis makes a new window)."""
        self.page.clear_overlay()
        C.forget_window(self)
        if self.win.analysis_windows.get(self.key) is self:
            del self.win.analysis_windows[self.key]
        super().closeEvent(event)
        if hasattr(self.win, "_apply_tab"):
            self.win._apply_tab()

    def show_head(self) -> None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        name = ws.image(sha)["image"]["name"] if ws is not None and sha else None
        module, analysis = self.key
        where = f" on <b>{name}</b>, the image in the active view" if name else ": open an image"
        self.head.setText(f"<b>{analysis.replace('_', ' ')}</b> ({module}){where}")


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
