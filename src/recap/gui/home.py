"""Home: the workspace and its images. recap opens here, and this is where one moves between images.

    recap 5.11                                   [Assistant] [Modules] [Results]
    Workspace: [day79 v] [Open...] [New...]
    the image list (recap.gui.main_panel): image, staining, batch, nuclei, ICP8+, step
    [Open] [Add images v]                                                 [More v]

Opening an image brings up the image window (recap.gui.window) on that one image: its steps, from
the raw image to its results. Closing Home closes recap.
"""

from __future__ import annotations

from pathlib import Path

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from recap import __version__
from recap.gui import common as C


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
        self.resize(900, 560)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        head = QLabel(f"<b style='font-size:15pt'>recap</b> &nbsp;<span style='color:gray'>{__version__}</span>")
        row.addWidget(head)
        row.addStretch()
        for label, fn, tip in (
            ("Assistant", lambda: self.win.show_assistant(),
             "Ask an AI about this workspace: opens the assistant chosen in AI setup (Claude Desktop by default)"),
            ("AI setup", lambda: self.win.show_connect(),
             "Which assistant the Assistant button opens, adding recap to it, and the AI of recap's own chat"),
            ("Phone link", lambda: self.win.images.metadata_from_phone(),
             "lablink: select images below, then scan the QR code with the lablink phone app to send the slide's "
             "metadata (strain, MOI, age, notes) over Bluetooth. Nothing is saved before you accept it."),
            ("Modules", lambda: self.win.show_modules(),
             "The modules this workspace segments and analyses with: add, update, remove, pin"),
            ("Results", lambda: self.win.images.open_notebook("analysis"),
             "The workspace's results as a marimo notebook, in a window of its own"),
        ):  # fmt: skip
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Workspace"))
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
        self.panel = self.win.images  # the image list
        self.table = self.panel.table
        self.open_btn = self.panel.open_btn
        lay.addWidget(self.panel, 1)
        C.STATE.on_workspace.append(lambda ws: self.refresh())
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

    def refresh(self) -> None:
        self._fill_recent()
        ws = C.STATE.workspace
        self.setWindowTitle("recap" + (f": {ws.root.name}" if ws is not None else ""))
        if ws is None:
            self.panel.msg.setText("Open a folder of images to begin.")
        else:
            self.panel.refresh()

    def closeEvent(self, event):  # noqa: N802 (Qt name)
        """Closing Home closes recap: the image window (asking about unsaved work) and the notebooks."""
        if self.win is not None:
            self.win.home = None  # (so the image window closes for good)
            if not self.win.close() and self.win.isVisible():
                self.win.home = self
                event.ignore()
                return
            from recap import notebook

            notebook.stop_all()
        super().closeEvent(event)
