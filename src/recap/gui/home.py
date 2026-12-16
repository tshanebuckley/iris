"""recap's main menu: the workspace, its images by what they are stained with, and the assistant.

Images stained the same way (a context: "dapi, icp8, vimentin") can be counted with the same methods,
measured with the same analyses and compared with each other, so they are opened together: the image
window lists one context's images at a time. Everything else (methods, analyses, tuning, training)
is reached from the image window, for the image that is open there.
"""

from __future__ import annotations

from pathlib import Path

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from recap import __version__
from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages

ALL = "(every image)"


def summarize(values: dict[str, list], limit: int = 3) -> str:
    """{"moi": [1, 10], "viral_strain": ["KOS"]} -> "moi: 1, 10; viral strain: KOS"."""
    parts = []
    for k, vs in values.items():
        shown = ", ".join(str(v) for v in vs[:limit]) + (f", +{len(vs) - limit}" if len(vs) > limit else "")
        parts.append(f"{k.replace('_', ' ')}: {shown}")
    return "; ".join(parts)


class HomeWindow(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setWindowTitle("recap")
        self.resize(820, 420)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b style='font-size:15pt'>recap</b> &nbsp; {__version__} &nbsp; "
                      "<span style='color:gray'>count and measure nuclei, image by image</span>")  # fmt: skip
        lay.addWidget(head)
        row = QHBoxLayout()
        row.addWidget(QLabel("Workspace:"))
        self.ws_combo = QComboBox()
        self.ws_combo.setToolTip("Recently used workspaces (a folder of images with its settings and results)")
        self.ws_combo.activated.connect(self._recent_chosen)
        row.addWidget(self.ws_combo, 1)
        for label, tip in (("Open...", "Open a folder of images (made a workspace if it is not one yet)"),
                           ("New...", "Make a folder of images a workspace (settings file, database)")):  # fmt: skip
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(lambda *_: self.win.images.open_folder())
            row.addWidget(b)
        lay.addLayout(row)
        self.about = QLabel("")
        self.about.setWordWrap(True)
        self.about.setStyleSheet("color: gray")
        lay.addWidget(self.about)
        self.table = C.table(["stains", "images", "up to date", "counting methods", "analyses", "metadata"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setToolTip("The workspace's images by what they are stained with. Double-click a row to open "
                              "its images.")  # fmt: skip
        tips = (
            "The stains of these images' channels (named in Settings > Channels)",
            "How many images are stained this way",
            "How many of them the shown counting method has counted with their current settings",
            "The counting methods that fit these stains",
            "How many analyses fit these stains",
            "What the lab recorded about them (right-click images > Set metadata...)",
        )
        for i, tip in enumerate(tips):
            self.table.horizontalHeaderItem(i).setToolTip(tip)
        self.table.itemDoubleClicked.connect(lambda *_: self.open_selected())
        self.table.itemSelectionChanged.connect(self._buttons)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.open_btn = QPushButton("Open images")
        self.open_btn.setToolTip("Open the selected row's images in the image window: the active view, the open "
                                 "images to compare, and the methods and analyses that fit them")  # fmt: skip
        self.open_btn.setDefault(True)
        self.open_btn.clicked.connect(self.open_selected)
        row.addWidget(self.open_btn)
        row.addStretch()
        for label, fn, tip in (
            ("Assistant", lambda: self.win.show_assistant(),
             "Ask an AI about this workspace (the built-in model on this computer, Claude, Copilot, ...)"),
            ("Modules", lambda: self.win.show_modules(),
             "The modules this workspace counts and analyses with: add, update, remove, pin"),
            ("Results", lambda: self.win.images.open_notebook("analysis"),
             "The workspace's results as a marimo notebook, in a window of its own"),
        ):  # fmt: skip
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.keys: list[str | None] = []
        C.STATE.on_workspace.append(lambda ws: self.refresh())
        C.STATE.on_changed.append(self._later)
        self.refresh()

    def _later(self) -> None:
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):  # noqa: N802 (Qt name)
        super().showEvent(event)
        self.refresh()

    # ---- the workspace -------------------------------------------------------------------------------
    def _fill_recent(self) -> None:
        self.ws_combo.blockSignals(True)
        self.ws_combo.clear()
        for p in C.recent_workspaces():
            self.ws_combo.addItem(p.name, str(p))
            self.ws_combo.setItemData(self.ws_combo.count() - 1, str(p), Qt.ItemDataRole.ToolTipRole)
        ws = C.STATE.workspace
        self.ws_combo.setCurrentIndex(self.ws_combo.findData(str(ws.root)) if ws is not None else -1)
        self.ws_combo.blockSignals(False)

    def _recent_chosen(self, i: int) -> None:
        path = self.ws_combo.itemData(i)
        if path and (C.STATE.workspace is None or Path(path) != C.STATE.workspace.root):
            self.win.images.open_folder(Path(path))
        self._fill_recent()  # (if it was not opened: the open one shows again)

    # ---- its images, by stains -----------------------------------------------------------------------
    def refresh(self) -> None:
        self._fill_recent()
        ws = C.STATE.workspace
        keep = self.selected()
        self.keys = []
        rows = []
        if ws is None:
            self.about.setText("Open a folder of images to begin.")
        elif not ws.has_settings:
            self.about.setText(f"{ws.root.name} has no settings file yet: press New... and choose this folder.")
        else:
            try:
                ctxs = ws.contexts()
            except (RecapError, ValueError) as e:
                ctxs = []
                self.about.setText(str(e))
            else:
                n = sum(len(c["images"]) for c in ctxs)
                self.about.setText(
                    f"{ws.root}: {n} image(s), stained {len(ctxs)} way(s). Counting method shown: {ws.active_method()}."
                    if n
                    else f"{ws.root}: no images yet (Open images > Add images)."
                )
            if len(ctxs) != 1:  # (with one stain combination, that row is every image)
                every = [r for c in ctxs for r in c["images"]]
                meta: dict[str, list] = {}
                for c in ctxs:
                    for k, vs in c["metadata"].items():
                        meta.setdefault(k, []).extend(v for v in vs if v not in meta[k])
                self.keys.append(None)
                rows.append([ALL, len(every), sum(r["state"] == "up to date" for r in every), "", "", summarize(meta)])
            for c in ctxs:
                self.keys.append(c["key"])
                rows.append([c["key"], len(c["images"]), sum(r["state"] == "up to date" for r in c["images"]),
                             ", ".join(c["methods"]), c["analyses"] or "", summarize(c["metadata"])])  # fmt: skip
        C.fill(self.table, rows, sortable=False)
        if rows:
            self.table.selectRow(self.keys.index(keep) if keep in self.keys else (1 if len(rows) > 1 else 0))
        self._buttons()

    def selected(self) -> str | None:
        r = self.table.currentRow()
        return self.keys[r] if 0 <= r < len(self.keys) else None

    def _buttons(self) -> None:
        self.open_btn.setEnabled(0 <= self.table.currentRow() < len(self.keys))

    def open_selected(self) -> None:
        if 0 <= self.table.currentRow() < len(self.keys):
            self.open_context(self.selected())

    def open_context(self, key: str | None) -> None:
        """Show the image window with one stain combination's images (None: every image)."""
        ws = C.STATE.workspace
        if ws is None:
            return
        rows = [r for r in ws.status() if r["state"] != "ignored"
                and (key is None or (r.get("stains") or "unknown stains") == key)]  # fmt: skip
        if not rows:
            return
        self.win.set_context(key)
        if C.STATE.sha not in {r["sha256"] for r in rows}:
            here = {r["sha256"] for r in rows}
            last = next((s for s in reversed(C.STATE.opened) if s in here), None)
            if last is None and C.last_image(ws.root) in here:
                last = C.last_image(ws.root)  # (the image open when recap was last used on this workspace)
            try:
                self.win.images.open_image(last or rows[0]["sha256"])
            except RecapError as e:
                self.win.say(str(e))
        if not self.win.isVisible():  # (its first showing: sized for this screen, side panel at full width)
            from recap.gui.window import fit_to_screen

            fit_to_screen(self.win)
        messages.show(self.win)

    def closeEvent(self, event):  # noqa: N802 (Qt name)
        """Closing the main menu closes recap: the image window (asking about unsaved work) and the notebooks."""
        if self.win is not None:
            self.win.home = None  # (so the image window closes for good)
            if not self.win.close() and self.win.isVisible():
                self.win.home = self
                event.ignore()
                return
        super().closeEvent(event)
