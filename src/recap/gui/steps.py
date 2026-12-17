"""The pages of the steps of one image that are not editors of their own (recap.workflow):

    1 Image     ImagePage     what the file is and what is known about it (metadata)
    3 Settings  SettingsStep  the method, its settings with a preview, and Run
    5 Results   ResultsPage   counts and measurements, automatic beside corrected

Each step ends with one button that submits it (`primary`): the step after it opens then.
"""

from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget

from recap.errors import RecapError
from recap.gui import common as C

COUNTS = (  # how many
    "nuclei",
    "icp8_pos",
    "icp8_neg",
    "pct_icp8_pos",
    "stage_free",
    "stage_early",
    "stage_mid",
    "stage_late",
    "active",
    "pct_active",
    "marker_pos",
    "marker_neg",
    "pct_marker_pos",
    *(f"marker_{sign}_{k}" for sign in ("pos", "neg") for k in ("free", "early", "mid", "late")),
    "overlapping",
    "vrc",
    "pct_vrc",
    "pct_vrc_of_icp8",
)
# (every other measure of recap.stats is a measurement: an area or a share of an area)


def primary(button: QPushButton) -> QPushButton:
    """Mark a button as the one that submits its step (one per page, bottom right)."""
    button.setObjectName("primary")
    button.setDefault(False)
    button.setMinimumHeight(30)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def footer(*left: QWidget, submit: QPushButton | None = None) -> QHBoxLayout:
    """A page's last row: secondary buttons on the left, the submitting button on the right."""
    row = QHBoxLayout()
    for w in left:
        row.addWidget(w)
    row.addStretch()
    if submit is not None:
        row.addWidget(primary(submit))
    return row


def approve_masks(win, parent=None) -> bool:
    """Approve the open image's masks (its latest correction, else the automatic masks), asking for the
    person's name once. False if nothing was approved."""
    ws, sha = C.STATE.workspace, C.STATE.sha
    if ws is None or sha is None:
        win.say("Open an image first.")
        return False
    name = C.counter_name(parent or win)
    if name is None:
        return False
    try:
        said = ws.approve(sha, by=name)
    except RecapError as e:
        win.say(str(e))
        return False
    C.STATE.changed()
    win.say(said + ".")
    return True


class ImagePage(QWidget):
    """Step 1: the image as it is. Its file, its stains, and its metadata (optional)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        self.facts = QLabel()
        self.facts.setWordWrap(True)
        self.facts.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.facts)
        self.table = C.table(["metadata", "value"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setToolTip("What is known about this image (its own, its batch's and the workspace's values)")
        lay.addWidget(self.table, 1)
        edit = QPushButton("Edit metadata...")
        edit.setToolTip("Record what is known about this image: viral strain, MOI, organoid age, any field")
        edit.clicked.connect(lambda: win.for_open(win.images.set_metadata))
        phone = QPushButton("Phone link (lablink)...")
        phone.setToolTip(
            "lablink: show a QR code; the lablink phone app scans it and sends the slide's metadata over Bluetooth. "
            "Nothing is saved before you accept it."
        )
        phone.clicked.connect(lambda: win.for_open(win.images.metadata_from_phone))
        self.next_btn = QPushButton("Next")
        self.next_btn.setToolTip("Go on to the channels of this image")
        self.next_btn.clicked.connect(lambda: win.show_tab("channels"))
        lay.addLayout(footer(edit, phone, submit=self.next_btn))

    def refresh(self, row: dict | None) -> None:
        ws = C.STATE.workspace
        if row is None or ws is None:
            self.facts.setText("Open an image from Home.")
            return C.fill(self.table, [], sortable=False)
        try:
            info = ws.image(row["sha256"])["image"]
        except (RecapError, KeyError):
            info = {}
        size = " × ".join(str(info[k]) for k in ("width", "height") if info.get(k))
        n_ch, px = info.get("channels"), info.get("pixel_size")
        n_ch, px = info.get("channels"), info.get("pixel_size")
        details = [f"{size} px" if size else "", f"{n_ch} channels" if isinstance(n_ch, int) else "",
                   f"{px:.3g} µm per px" if isinstance(px, (int, float)) and px else "",
                   f"batch {row['batch']}" if row.get("batch") else "no batch"]  # fmt: skip
        self.facts.setText(" · ".join(d for d in details if d) + f"<br>Stains: {row.get('stains') or 'not named yet'}")
        meta = row.get("metadata") or {}
        C.fill(self.table, [[k.replace("_", " "), v] for k, v in meta.items()], sortable=False)


class SettingsStep(QWidget):
    """Step 3: the method and its settings for this image, with a preview, and Run.

    Settings belong to the image: what it is run with here is saved with its results and used for
    it from then on. An image not run yet starts from the settings last run in its staining batch
    (else in the workspace). Nothing done to one image changes another."""

    def __init__(self, win, tab):
        super().__init__()
        self.win, self.tab = win, tab
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Method"))
        row.addWidget(win.method_box, 1)
        about = QToolButton()
        about.setText("About")
        about.setToolTip("What this method is, and its tuning and training, in a window of its own")
        about.clicked.connect(lambda: win.show_method())
        row.addWidget(about)
        lay.addLayout(row)
        lay.addWidget(tab, 1)
        self.scope = QLabel()
        self.scope.setStyleSheet("color: gray")
        self.scope.setToolTip("Where these settings are kept: the next image stained like this one starts from them")
        self.undo_btn = QPushButton("Undo changes")
        self.undo_btn.setToolTip("Back to the settings as they were saved")
        self.undo_btn.clicked.connect(self.undo)
        self.run_btn = QPushButton("Run")
        self.run_btn.setToolTip("Segment this image with these settings and keep them as its own: the masks "
                                "to check come next")  # fmt: skip
        self.run_btn.clicked.connect(self.run)
        self.approved_btn = QPushButton("Approved masks' settings")
        self.approved_btn.setToolTip(
            "These settings differ from the ones this image's approved masks were made with: load those exactly"
        )
        self.approved_btn.clicked.connect(self.use_approved)
        self.approved_btn.hide()
        lay.addLayout(footer(self.undo_btn, self.approved_btn, self.scope, submit=self.run_btn))

    def refresh(self, row: dict | None) -> None:
        ws = C.STATE.workspace
        self.run_btn.setEnabled(row is not None and not self.win.images.running)
        self.undo_btn.setEnabled(bool(self.tab.unsaved()))
        if row is None or ws is None:
            return self.scope.setText("")
        try:
            r = ws.resolve(row["sha256"])
            said = {
                "image": "this image's own settings",
                "previous": f"starting from {r.own_from}",
                "defaults": "starting from recap's defaults",
            }[r.own]
        except (RecapError, ValueError, KeyError):
            said = ""
        self.scope.setText(said)
        try:
            was = ws.approved_settings(row["sha256"])
            now = ws.image_settings(row["sha256"]) or {}
            self.approved_btn.setVisible(bool(was) and any(now.get(k) != v for k, v in was.items()))
        except (RecapError, ValueError, KeyError, OSError):
            self.approved_btn.hide()
        self.run_btn.setText("Run again" if row.get("n_nuclei") is not None else "Run")

    def undo(self) -> None:
        self.tab.discard()
        self.refresh(self.win.open_row())

    def use_approved(self) -> None:
        """Load the exact settings the approved masks were made with as this image's settings."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return
        if ws.use_approved_settings(sha):
            self.tab.load(sha, force=True)
            self.win.say("The approved masks' settings are this image's settings again.")
        self.refresh(self.win.open_row())

    def run(self) -> None:
        """Save the settings as this image's own, then segment it."""
        win = self.win
        if C.STATE.sha is None:
            return win.say("Open an image first.")
        if self.tab.unsaved() and not self.tab.save():
            return  # (the page says why it was not saved)
        win.images.run_images("current")
        if win.images.running:  # while it runs: what the segmentation is doing, once a second
            if getattr(self, "_stages", None) is None:
                from qtpy.QtCore import QTimer

                self._stages = QTimer(self)
                self._stages.setInterval(1000)
                self._stages.timeout.connect(self._show_stage)
            self._show_stage()
            self._stages.start()

    def _show_stage(self) -> None:
        from recap import stardist_worker

        if not self.win.images.running:
            self._stages.stop()
            return self.refresh(self.win.open_row())
        self.scope.setText(stardist_worker.stage() or "Running...")


class ResultsPage(QWidget):
    """Step 5: what the approved masks say. Counts (how many) and measurements (areas), the automatic
    masks beside the corrected ones when both exist."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.stats = None
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.table = C.table(["", "value"])
        self.table.setToolTip("Counts: how many nuclei. Measurements: their areas. The column marked ✓ is the "
                              "approved one: analyses use it.")  # fmt: skip
        lay.addWidget(self.table, 1)
        self.export_btn = QPushButton("Export CSV...")
        self.export_btn.setToolTip("Save this table as a CSV file")
        self.export_btn.clicked.connect(self.export)
        self.analyses_btn = QPushButton("Analyses")
        self.analyses_btn.setToolTip("Further measurements of the approved masks, each in a window of its own")
        self.analyses_btn.setMenu(win.analyses_menu)
        lay.addLayout(footer(self.export_btn, self.analyses_btn))

    def refresh(self) -> None:
        from qtpy.QtGui import QFont

        from recap import stats

        ws, sha = C.STATE.workspace, C.STATE.sha
        self.stats = None
        if ws is None or sha is None:
            self.head.setText("Open an image from Home.")
            return C.fill(self.table, [], sortable=False)
        try:
            st = self.stats = stats.image_statistics(ws, sha)
        except (RecapError, OSError, ValueError) as e:
            self.head.setText(str(e))
            return C.fill(self.table, [], sortable=False)
        sources = st["sources"]
        used = next((x for x in sources if x["used"] and x["key"] == "corrected"), None)
        if used is not None:  # (kept, so Home lists the approved numbers without measuring the mask again)
            row = self.win.open_row() or {}
            want = {k: used["values"].get(k) for k in ("nuclei", "icp8_pos", "vrc")}
            if {k: v for k, v in (row.get("approved_counts") or {}).items()} != {
                k: v for k, v in want.items() if v is not None
            }:
                ws.remember_counts(sha, want)
                self.win.images.refresh()
        self.head.setText(f"Masks {st['review']['text']}")
        self.export_btn.setEnabled(bool(sources))
        self.table.setColumnCount(1 + len(sources))
        self.table.setHorizontalHeaderLabels(["", *(s["short"] + (" ✓" if s["used"] else "") for s in sources)])
        rows, bold = [], []
        for title, keep in (("Counts", lambda k: k in COUNTS), ("Measurements", lambda k: k not in COUNTS)):
            have = [(k, label) for k, label, _ in stats.MEASURES if keep(k) and any(k in s["values"] for s in sources)]
            body = [
                [stats.named(label, sources), *("" if s["values"].get(k) is None else s["values"][k] for s in sources)]
                for k, label in have
            ]
            if body:
                bold.append(len(rows))
                rows += [[title] + [""] * len(sources), *body]
        C.fill(self.table, rows, sortable=False)
        tips = {stats.named(label, sources): tip for _, label, tip in stats.MEASURES}
        for i in range(self.table.rowCount()):
            item = self.table.item(i, 0)
            item.setToolTip(tips.get(item.text(), ""))
            if i in bold:
                f = QFont(item.font())
                f.setBold(True)
                item.setFont(f)
        for k, s in enumerate(sources):
            tip = s["label"] + (": the approved masks" if s["used"] else "")
            self.table.horizontalHeaderItem(1 + k).setToolTip(tip)
        self.table.resizeColumnsToContents()

    def export(self) -> None:
        from recap import stats
        from recap.gui.results import save_csv

        if C.STATE.workspace is not None and C.STATE.sha:
            save_csv(self, stats.table(C.STATE.workspace, C.STATE.sha), "results")
