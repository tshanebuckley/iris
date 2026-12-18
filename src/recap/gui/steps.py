"""The pages of the steps of one image that are not editors of their own (recap.workflow):

    1 Image     ImagePage     what the file is and what is known about it (metadata)
    3 Settings  SettingsStep  the method, its settings with a preview, and Run
    5 Results   ResultsPage   counts and measurements, automatic beside corrected

Each step ends with one button that submits it (`primary`): the step after it opens then.
"""

from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget

from recap import workflow
from recap.errors import RecapError
from recap.gui import common as C
from recap.gui.app import MARKER_LAYER as MARKER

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
        phone = QPushButton("Mobile device link (lablink)...")
        phone.setToolTip(
            "lablink: show a QR code; the lablink app on a mobile device (a phone or a tablet) scans it and sends "
            "the slide's metadata over Bluetooth. Nothing is saved before you accept it."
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


class MasksStep(QWidget):
    """Step 3: the image's masks, one after the other, each made from the ones before it
    (workflow.SUBSTEPS). A sub-step has its settings, its automatic mask, the tools to correct it,
    the counts, and its own Accept:

        A Nuclei   recovery, model, filters with a preview; Run; draw, erase, wand, select, delete, split, merge
        B ICP8+    the threshold on each nucleus's mean ICP8 (colours and counts follow it); click a nucleus to flip it
        C VRC      VRC settings; Find VRCs (inside the accepted nuclei); draw, erase, wand, delete
        D Marker   (with a marker channel) marker settings; Find the mask; add, erase, wand, delete

    B, C and D are locked until A is accepted. Accepting the last open one approves the image's masks.
    Nuclei changed after the others were accepted: what still fits is kept; they are to check again."""

    GROUPS = {
        "nuclei": ("Recovery (combined DAPI / ICP8 image)", "Segmentation", "Fragments", "Filters"),
        "icp8": ("ICP8 call",),
        "vrc": ("VRC mask",),
        "marker": ("Marker mask",),
    }
    ROWS = {"nuclei": "Nuclei", "icp8": "ICP8", "vrc": "VRC", "marker": "Marker"}
    FIRST_TOOL = {"nuclei": "draw", "icp8": "toggle", "vrc": "draw_vrc", "marker": "draw_marker"}
    FIND = {"vrc": "Find VRCs with these settings", "marker": "Find the mask with these settings"}

    def __init__(self, win, settings_step, outlines):
        super().__init__()
        from qtpy.QtWidgets import QButtonGroup

        self.win, self.settings_step, self.outlines = win, settings_step, outlines
        self.sub = "nuclei"
        self.state: dict[str, str] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        for name in workflow.SUBSTEPS:
            b = QPushButton(workflow.SUB_LABELS[name])
            b.setCheckable(True)
            b.setToolTip("A mask of this image: its settings, its tools and its Accept")
            b.clicked.connect(lambda _=False, n=name: self.show_sub(n, say=True))
            self.group.addButton(b)
            self.buttons[name] = b
            bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        self.ask_btn = QPushButton("Ask the assistant")
        self.ask_btn.setToolTip(
            "Ask your AI assistant to make this image's masks step by step. It opens with the request copied "
            "(paste it there, or type: go); each step it finishes waits here for you to accept"
        )
        self.ask_btn.clicked.connect(lambda: self.win.ask_assistant())
        bar.addWidget(self.ask_btn)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: gray")
        lay.addWidget(self.hint)
        lay.addWidget(settings_step, 1)
        self.find_btn = QPushButton()
        self.find_btn.setToolTip("Make this mask again from the accepted nuclei with the settings above "
                                 "(what was drawn by hand in it is replaced; Undo brings it back)")  # fmt: skip
        self.find_btn.clicked.connect(self.find)
        row = QHBoxLayout()
        row.addWidget(self.find_btn)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(outlines)
        outlines.approve_btn.clicked.disconnect()
        outlines.approve_btn.clicked.connect(self.accept)
        self.show_sub("nuclei")

    # ---- where the image stands ---------------------------------------------------------------
    def has_marker(self) -> bool:
        return self.outlines.marker_layer() is not None

    def states(self, row: dict | None) -> dict[str, str]:
        ws, sha = C.STATE.workspace, C.STATE.sha
        if row is None or ws is None or sha is None:
            return {"nuclei": "locked", "icp8": "locked", "vrc": "locked"}
        try:
            accepted = ws.substeps(sha)
        except RecapError:
            accepted = {}
        ran = workflow.has_run(row)
        # (approved masks: every sub-step is done, also one that did not exist when they were approved)
        st = workflow.substeps(accepted, self.has_marker(), ran, workflow.approved(row))
        if st.get("nuclei") == "done" and self.outlines.nuclei_changed():
            st = {"nuclei": "todo", **dict.fromkeys([k for k in st if k != "nuclei"], "locked")}
        return st

    def refresh(self, row: dict | None = None) -> None:
        row = row if row is not None else self.win.open_row()
        self.state = self.states(row)
        stain = self.outlines.heads["Marker"].text() or "Marker"
        for name, b in self.buttons.items():
            s = self.state.get(name)
            b.setVisible(s is not None)
            label = workflow.SUB_LABELS[name] if name != "marker" else f"D {stain}"
            b.setText(label + (" ✓" if s == "done" else ""))
            b.setEnabled(s in ("todo", "done"))
            b.setToolTip({"locked": "Locked: accept the nuclei first.", "todo": "To check and accept.",
                          "done": "Accepted."}.get(s or "", "Only for an image with a marker channel."))  # fmt: skip
        if self.state.get(self.sub) in (None, "locked"):
            self.sub = "nuclei"
        self.show_sub(self.sub)

    def show_sub(self, name: str, say: bool = False) -> None:
        """Show one sub-step: its settings, its Find button, its tools, its Accept. A locked one
        cannot be shown (say: tell the person why)."""
        if self.state and self.state.get(name) in (None, "locked"):
            if say:
                self.win.say("Accept the nuclei first: this mask is made from them.")
            name = "nuclei"
        self.sub = name
        self.buttons[name].setChecked(True)
        own = self.win.settings.current is self.win.guided if hasattr(self.win, "settings") else True
        self.win.guided.show_only(self.GROUPS[name])
        # (a module's method has settings of its own for the nuclei only)
        self.settings_step.setVisible(name == "nuclei" or own)
        self.settings_step.run_btn.setVisible(name == "nuclei")
        self.settings_step.method_row.setVisible(name == "nuclei")
        self.find_btn.setVisible(name in self.FIND)
        self.find_btn.setText(self.FIND.get(name, ""))
        o = self.outlines
        for title, holder in o.rows.items():
            holder.setVisible(title == self.ROWS[name] and (title != "Marker" or self.has_marker()))
        if o.tool not in o.GROUPS_BY_ROW[self.ROWS[name]]:
            o.set_tool(self.FIRST_TOOL[name])
        what = {"nuclei": "nuclei", "icp8": "ICP8+ calls", "vrc": "VRCs",
                "marker": f"{o.heads['Marker'].text() or 'marker'} mask"}[name]  # fmt: skip
        o.approve_btn.setText(f"Accept {what}")
        then = (
            "the masks made from them open next"
            if name == "nuclei"
            else "when every mask is accepted, the results open"
        )
        o.approve_btn.setToolTip(f"The {what} are right: keep them; {then}")
        self.hint.setText({
            "nuclei": "A. The nuclei: adjust the settings until the preview looks right and Run; correct what is "
                      "left by hand; then accept. The ICP8 call and the other masks are made from these nuclei.",
            "icp8": "B. Which nuclei are ICP8+: set the threshold (magenta is ICP8+, cyan ICP8-; the colours "
                    "follow it), click a nucleus to flip it where the threshold is wrong, then accept.",
            "vrc": "C. The VRCs inside the accepted nuclei: adjust, Find, correct by hand, accept. Counts follow.",
            "marker": "D. Where the marker is positive: adjust, Find, correct by hand, accept. Nuclei in the mask "
                      "are marker-positive (Vimentin: NPCs).",
        }[name])  # fmt: skip
        if name == "marker" and MARKER in self.win.view.extra_boxes and not self.win.view.on(MARKER):
            self.win.view.extra_boxes[MARKER].setChecked(True)  # (the mask being worked on is shown)
        if hasattr(self.win, "tabs"):
            self.win._apply_tab()

    # ---- making a later mask again from the nuclei ---------------------------------------------------
    def find(self) -> None:
        """Make the sub-step's mask again from the nuclei as they are, with the settings shown."""
        o, ws, sha = self.outlines, C.STATE.workspace, C.STATE.sha
        if o.edit is None or ws is None or sha is None:
            return self.win.say("Run the image first.")
        from recap.measure import find_marker_mask, find_vrcs
        from recap.segment import combine

        try:
            cfg = self.win.guided.current() if self.win.guided.sha == sha else ws.resolve(sha).cfg
            img = o.channels(sha)
            if self.sub == "vrc":
                _, vrc_n, _ = combine(img[cfg.input.dapi_channel], img[cfg.input.vrc_channel], cfg.normalization)
                o.edit.set_vrc(find_vrcs(o.edit.labels, vrc_n, cfg.measurement))
                said = f"VRCs found in {o.edit.n_vrc()} nuclei."
            elif self.sub == "marker" and cfg.input.neuron_channel is not None:
                o.edit.set_marker(find_marker_mask(img[cfg.input.neuron_channel], cfg.measurement))
                said = "Marker mask found."
            else:
                return
        except (RecapError, ValueError, IndexError, OSError) as e:
            return self.win.say(f"Not found: {e}")
        o._update()
        self.win.say(said + " Undo brings the one before back.")

    # ---- accepting ------------------------------------------------------------------------------------
    def accept(self) -> None:
        """Accept the mask of the sub-step shown. Its settings become the image's; the masks are saved;
        the next sub-step opens, or, when every mask is accepted, the image's masks are approved."""
        win, o, ws, sha = self.win, self.outlines, C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None or o.edit is None:
            return win.say("Run the image first: there are no masks to accept yet.")
        if win.agent.locked:
            return win.say("An AI agent is working on this image: it submits the step for you to accept.")
        g = win.guided
        if g.sha == sha and win.settings.current is g and g.unsaved():
            if g.changed_nuclei():
                return win.say("Settings for the nuclei were changed: Run the image with them, or Undo changes.")
            if not g.save():
                return
        name = C.counter_name(win)
        if name is None:
            return
        sub = self.sub
        was = self.states(win.open_row())
        redo = sub == "nuclei" and o.nuclei_changed()  # the masks made from them are to check again
        try:
            if redo and workflow.approved(win.open_row() or {}):
                ws.withdraw_approval(sha)
            if o.unsaved() and not o.save(approve=False):
                return
            now = ws.accept_substep(sha, sub, name, reopen=workflow.LATER if redo else ())
        except RecapError as e:
            return win.say(str(e))
        o.nuclei_accepted()
        win.agent.accepted(sub)  # (an agent waiting for this step goes on with the next one)
        needed = [k for k in was if k != sub]
        if all(k in now for k in needed) and not redo:
            done = o.save(approve=True) if o.unsaved() else approve_masks(win, o)
            C.STATE.changed()
            if done:
                win.show_tab("results")
            return
        C.STATE.changed()
        self.refresh()
        nxt = next((k for k in workflow.SUBSTEPS if self.state.get(k) == "todo"), None)
        again = " The masks made from them are to check again." if redo else ""
        win.say(f"{workflow.SUB_LABELS[sub].split(' ', 1)[1]} accepted.{again}")
        if nxt:
            self.show_sub(nxt)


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
        self.method_row = QWidget(self)
        row = QHBoxLayout(self.method_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Method"))
        row.addWidget(win.method_box, 1)
        about = QToolButton()
        about.setText("About")
        about.setToolTip("What this method is, and its tuning and training, in a window of its own")
        about.clicked.connect(lambda: win.show_method())
        row.addWidget(about)
        lay.addWidget(self.method_row)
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
