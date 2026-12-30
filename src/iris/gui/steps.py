"""The pages of the steps of one image that are not editors of their own (iris.workflow):

    1 Image     ImagePage     what the file is and what is known about it (metadata)
    3 Settings  SettingsStep  the method, its settings with a preview, and Run
    5 Results   ResultsPage   counts and measurements, automatic beside corrected

Each step ends with one button that submits it (`primary`): the step after it opens then.
"""

from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QHBoxLayout, QLabel, QListWidgetItem, QPushButton, QToolButton, QVBoxLayout, QWidget

from iris import workflow
from iris.errors import IrisError
from iris.gui import common as C
from iris.gui.app import MARKER_LAYER as MARKER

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
# (every other measure of iris.stats is a measurement: an area or a share of an area)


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
    except IrisError as e:
        win.say(str(e))
        return False
    C.STATE.changed()
    win.say(said + ".")
    return True


class ImagePage(QWidget):
    """The top of step 1 (Image): the image's file, its stains, and its metadata (optional). Under it
    on the same page: each channel as it is, and choosing their stains (window.channels_page)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.facts = QLabel()
        self.facts.setWordWrap(True)
        self.facts.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.facts)
        self.table = C.table(["metadata", "value"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setToolTip("What is known about this image (its own, its batch's and the workspace's values)")
        self.table.setMaximumHeight(150)  # (a few rows: the channels have the page's room)
        lay.addWidget(self.table)
        edit = QPushButton("Edit metadata...")
        edit.setToolTip("Record what is known about this image: viral strain, MOI, organoid age, any field")
        edit.clicked.connect(lambda: win.for_open(win.images.set_metadata))
        phone = QPushButton("Mobile device link (lablink)...")
        phone.setToolTip(
            "lablink: show a QR code; the lablink app on a mobile device (a phone or a tablet) scans it and sends "
            "the slide's metadata over Bluetooth. Nothing is saved before you accept it."
        )
        phone.clicked.connect(lambda: win.for_open(win.images.metadata_from_phone))
        row = QHBoxLayout()
        row.addWidget(edit)
        row.addWidget(phone)
        row.addStretch(1)
        lay.addLayout(row)

    def refresh(self, row: dict | None) -> None:
        ws = C.STATE.workspace
        if row is None or ws is None:
            self.facts.setText("Open an image from Home.")
            return C.fill(self.table, [], sortable=False)
        try:
            info = ws.image(row["sha256"])["image"]
        except (IrisError, KeyError):
            info = {}
        size = " × ".join(str(info[k]) for k in ("width", "height") if info.get(k))
        n_ch, px = info.get("channels"), info.get("pixel_size")
        details = [f"{size} px" if size else "", f"{n_ch} channels" if isinstance(n_ch, int) else "",
                   f"{px:.3g} µm per px" if isinstance(px, (int, float)) and px else "",
                   f"batch {row['batch']}" if row.get("batch") else "no batch"]  # fmt: skip
        stains = row.get("stains") or "not chosen yet (Choose stains... below)"
        self.facts.setText(" · ".join(d for d in details if d) + f"<br>Stains: {stains}")
        meta = row.get("metadata") or {}
        self.table.setVisible(bool(meta))  # (no metadata yet: the room is the channels')
        C.fill(self.table, [[k.replace("_", " "), v] for k, v in meta.items()], sortable=False)


class MasksStep(QWidget):
    """Step 2: the image's masks, one after the other, each made from the ones before it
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
        self.extra: dict = {}  # steps that modules add to this image (iris.steps.Step by name)
        self.labels: dict[str, str] = dict(workflow.SUB_LABELS)  # each step's letter and title, in this image's order
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = self.bar = QHBoxLayout()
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
        from qtpy.QtWidgets import QToolButton

        self.ask_btn = QToolButton()  # (a click: this image's masks; its arrow: the other ready-worded requests)
        self.ask_btn.setText("Ask AI")  # (short: four sub-steps with their ticks leave little room beside them)
        self.ask_btn.setToolTip(
            "Ask the assistant: it makes this image's masks step by step. It opens with the request copied "
            "(paste it there, or type: go); each step it finishes waits here for you to accept. The arrow: other "
            "requests, ready worded (check these masks, a picture, an analysis that..., a module that...)"
        )
        self.ask_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.ask_btn.setMenu(self.win.ask_menu)
        self.ask_btn.clicked.connect(lambda: self.win.ask_assistant())
        # (room for its text and its arrow: a tool button with a menu is otherwise cut short by the style)
        self.ask_btn.setMinimumWidth(self.ask_btn.fontMetrics().horizontalAdvance(self.ask_btn.text()) + 44)
        bar.addWidget(self.ask_btn)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: gray")
        lay.addWidget(self.hint)
        from qtpy.QtWidgets import QFormLayout, QGroupBox

        self.version_btn = QPushButton()
        self.version_btn.setToolTip(
            "This image keeps the version of the module its work started with. The module has changed since: "
            "use the workspace's current version for this image (only this one). Masks already made stay"
        )
        self.version_btn.clicked.connect(self._use_current_version)
        self.version_btn.setVisible(False)
        lay.addWidget(self.version_btn)
        self.promote_btn = QPushButton()
        self.promote_btn.setToolTip(
            "The newest version of this module was made by an assistant for one image. Make it what images "
            "not started yet begin with. Images already started keep their own version"
        )
        self.promote_btn.clicked.connect(self._promote)
        self.promote_btn.setVisible(False)
        lay.addWidget(self.promote_btn)
        self.step_form = QGroupBox("Settings of this step's module (this image's own)")
        self.step_form_lay = QFormLayout(self.step_form)
        self.step_fields: dict = {}
        self.step_form.setVisible(False)
        lay.addWidget(self.step_form)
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
        except IrisError:
            accepted = {}
        ran = workflow.has_run(row)
        # (approved masks: every sub-step is done, also one that did not exist when they were approved)
        st = workflow.substeps(accepted, self.has_marker(), ran, workflow.approved(row))
        st = self._with_module_steps(ws, sha, st, accepted, ran)
        if st.get("nuclei") == "done" and self.outlines.nuclei_changed():
            st = {"nuclei": "todo", **dict.fromkeys([k for k in st if k != "nuclei"], "locked")}
        return st

    def _with_module_steps(self, ws, sha: str, st: dict, accepted: dict, ran: bool) -> dict:
        """IRIS's own steps' states with the steps that modules add put in, at their places. A module
        step's mask is its own, so approved masks do not make it done: a person accepts it."""
        from iris import steps

        try:
            order = steps.for_image(ws, sha)
        except (IrisError, OSError, ValueError):
            order = []
        self.extra = {s.name: s for s in order if not s.own}
        self.labels = {**workflow.SUB_LABELS, **steps.labels([s for s in order if s.name in st or not s.own])}
        if not self.extra:
            return st
        out = {}
        for s in order:
            if s.own and s.name in st:
                out[s.name] = st[s.name]
            elif not s.own:
                open_ = ran and all(n in accepted or (st.get(n) == "done") for n in s.needs)
                out[s.name] = "done" if s.name in accepted else "todo" if open_ else "locked"
        return out

    def _step_buttons(self) -> None:
        """A button for each step of this image, in its order (module steps are made when first seen)."""
        for name, step in self.extra.items():
            if name not in self.buttons:
                b = QPushButton(step.title)
                b.setCheckable(True)
                b.clicked.connect(lambda _=False, n=name: self.show_sub(n, say=True))
                self.group.addButton(b)
                self.buttons[name] = b
        for k, name in enumerate(n for n in self.state if n in self.buttons):
            if self.bar.indexOf(self.buttons[name]) != k:
                self.bar.insertWidget(k, self.buttons[name])

    def _leave_module_step(self) -> None:
        """Back to IRIS's own masks: the marker tools work on the marker mask again."""
        o = self.outlines
        if o.step_mask is not None or getattr(self, "_head_was", None) is not None:
            o.step_title = ""
            o.edit_step(None)
            if getattr(self, "_head_was", None) is not None:
                o.heads["Marker"].setText(self._head_was)
            self._head_was = None
        self.step_form.setVisible(False)
        self.version_btn.setVisible(False)
        self.promote_btn.setVisible(False)

    def _promote(self) -> None:
        from iris import steps

        ws, step = C.STATE.workspace, self.extra.get(self.sub)
        if ws is None or step is None:
            return
        version = steps.promote(ws, step.module)
        self.refresh()
        self.win.say(f"{step.module} {version} is now what new images start with.")

    def _use_current_version(self) -> None:
        from iris import steps

        ws, sha = C.STATE.workspace, C.STATE.sha
        step = self.extra.get(self.sub)
        if ws is None or sha is None or step is None:
            return
        p = steps.use_current(ws, sha, step.module)
        self.refresh()
        self.win.say(f"This image now uses {step.module} {p['now']['version']}. Make its masks again if they changed.")

    def refresh(self, row: dict | None = None) -> None:
        row = row if row is not None else self.win.open_row()
        self._leave_module_step()
        self.state = self.states(row)
        self._step_buttons()
        stain = self.outlines.heads["Marker"].text() or "Marker"
        for name, b in self.buttons.items():
            s = self.state.get(name)
            b.setVisible(s is not None)
            label = self.labels.get(name, name)
            if name == "marker":
                label = f"{label.split(' ', 1)[0]} {stain}"
            if name in self.extra:
                step = self.extra[name]
                b.setToolTip(f"A step the module {step.module} adds: {step.description}")
            b.setText(label + (" ✓" if s == "done" else ""))
            b.setEnabled(s in ("todo", "done"))
            if name not in self.extra:
                tips = {
                    "locked": "Locked: accept the nuclei first.",
                    "todo": "To check and accept.",
                    "done": "Accepted.",
                }
                b.setToolTip(tips.get(s or "", "Only for an image with a marker channel."))
        self._show_module_masks()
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
        self._leave_module_step()
        if name in self.extra:
            return self._show_module_step(name)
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
        self._nuclei_tools()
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

    def _nuclei_tools(self) -> None:
        """The nuclei's tools and their Accept are for nuclei that are there: before the image's
        first run they are greyed out, like the masks made from the nuclei."""
        o = self.outlines
        there = o.mask_layer() is not None
        why = "" if there else "Run first (above): these correct the nuclei a run finds."
        o.rows["Nuclei"].setEnabled(there)
        o.rows["Nuclei"].setToolTip(why)

    # ---- a step a module adds: its mask is made by the module, shown, and accepted like the others -----
    def _layer_name(self, name: str) -> str:
        return f"step: {self.extra[name].title}"

    def _show_module_masks(self) -> None:
        """One layer per module step whose mask is made (white outlines); layers of steps that are gone go."""
        from iris import steps
        from iris.gui.window import over_the_image

        ws, sha, viewer = C.STATE.workspace, C.STATE.sha, self.win.viewer
        want = {}
        for name in self.extra if ws is not None and sha is not None else ():
            mask = steps.load_mask(ws, sha, name)
            if mask is not None:
                want[self._layer_name(name)] = mask
        for layer in [ly for ly in viewer.layers if ly.name.startswith("step: ") and ly.name not in want]:
            viewer.layers.remove(layer)
        for title, mask in want.items():
            if title in viewer.layers:
                viewer.layers[title].data = mask
            else:
                from napari.utils.colormaps import DirectLabelColormap

                layer = viewer.add_labels(mask, name=title, opacity=0.9)
                layer.colormap = DirectLabelColormap(color_dict={None: "white", 0: "transparent"})
                layer.contour = 1
                layer.mode = "pan_zoom"
                over_the_image(layer)

    def _show_module_step(self, name: str) -> None:
        step, o = self.extra[name], self.outlines
        self.win.guided.show_only(())
        self.settings_step.setVisible(False)
        self.find_btn.setVisible(True)
        self.find_btn.setText(f"Make {step.title} (module {step.module})")
        for title, holder in o.rows.items():
            holder.setVisible(title == "Marker")  # (Add, Erase, Delete work on this step's mask)
        self._head_was = o.heads["Marker"].text()
        o.heads["Marker"].setText(step.title)
        o.step_title = step.title
        if o.tool not in ("draw_marker", "erase_marker", "delete_marker"):
            o.set_tool("draw_marker")
        self._edit_module_mask()
        o.set_tool(o.tool)  # (its text names this mask)
        self._fill_step_form(step)
        o.approve_btn.setText(f"Accept {step.title}")
        o.approve_btn.setToolTip(
            f"The {step.title} mask is right: keep it; when every mask is accepted, the results open"
        )
        from iris import steps as _steps

        v = _steps.versions(C.STATE.workspace, C.STATE.sha).get(step.module) if C.STATE.workspace else None
        using = f" {v['now']}" if v else ""
        moved = bool(v) and v["newest"] not in (None, v["now"])
        self.version_btn.setText(f"Use {step.module} {v['newest']} for this image" if moved else "")
        self.version_btn.setVisible(moved)
        variant = bool(v) and v["default"] not in (None, v["newest"])  # (a newer version is not the default yet)
        self.promote_btn.setText(f"Make {step.module} {v['newest']} the default for new images" if variant else "")
        self.promote_btn.setVisible(variant)
        self.hint.setText(
            f"{self.labels.get(name, step.title)}. A step the module {step.module}{using} adds: "
            f"{(step.description or step.title).rstrip('.')}. "
            "Make it, look at it (white outlines), correct it with Add, Erase and Delete, then accept."
        )
        self._show_module_masks()
        if hasattr(self.win, "tabs"):
            self.win._apply_tab()

    def _edit_module_mask(self) -> None:
        """The drawing tools work on the shown module step's mask (once it is made)."""
        from iris import steps

        ws, sha, name = C.STATE.workspace, C.STATE.sha, self.sub
        mask = steps.load_mask(ws, sha, name) if ws is not None and sha is not None else None

        def changed(new) -> None:
            steps.save_mask(ws, sha, name, new)
            if name in ws.substeps(sha):  # (changed after it was accepted: to accept again)
                ws.reopen_substeps(sha, (name,))
                self.state = self.states(self.win.open_row())
                self.buttons[name].setText(self.labels.get(name, name))
            self._show_module_masks()

        self.outlines.edit_step(mask, changed)

    def _fill_step_form(self, step) -> None:
        """The settings of the step's module, with this image's values (none: no form)."""
        from qtpy.QtWidgets import QCheckBox, QDoubleSpinBox, QLineEdit, QSpinBox

        from iris import steps

        while self.step_form_lay.rowCount():
            self.step_form_lay.removeRow(0)
        self.step_fields = {}
        opts = steps.options(step, C.STATE.workspace, C.STATE.sha)
        for name, o in opts.items():
            if o["type"] == "bool":
                w = QCheckBox()
                w.setChecked(bool(o["value"]))
            elif o["type"] == "int":
                w = QSpinBox()
                w.setRange(-1_000_000, 1_000_000)
                w.setValue(int(o["value"] or 0))
            elif o["type"] == "float":
                w = QDoubleSpinBox()
                w.setDecimals(4)
                w.setRange(-1e9, 1e9)
                w.setValue(float(o["value"] or 0))
            else:
                w = QLineEdit("" if o["value"] is None else str(o["value"]))
            w.setToolTip(o["description"] or f"{name} (default {o['default']})")
            self.step_form_lay.addRow(name.replace("_", " "), w)
            self.step_fields[name] = (w, o)
        self.step_form.setVisible(bool(opts))

    def _step_values(self) -> dict:
        """What the form holds that differs from this image's values."""
        out = {}
        for name, (w, o) in self.step_fields.items():
            v = w.isChecked() if o["type"] == "bool" else w.text() if o["type"] in ("str", "text") else w.value()
            if v != o["value"] and not (o["type"] == "text" and v == "" and o["value"] is None):
                out[name] = v
        return out

    def _make_module_step(self) -> None:
        from iris import steps

        o, ws, sha = self.outlines, C.STATE.workspace, C.STATE.sha
        try:
            steps.set_options(ws, sha, self.extra[self.sub], self._step_values())
            mask = steps.make(ws, sha, self.sub, o.edit.labels, {"vrc": o.edit.vrc, "marker": o.edit.marker})
        except (IrisError, ValueError, OSError) as e:
            return self.win.say(f"Not made: {e}")
        self._show_module_masks()
        self._edit_module_mask()
        self._fill_step_form(self.extra[self.sub])
        self.win.say(f"{self.extra[self.sub].title}: made ({int((mask > 0).sum())} pixels).")

    # ---- making a later mask again from the nuclei ---------------------------------------------------
    def find(self) -> None:
        """Make the sub-step's mask again from the nuclei as they are, with the settings shown."""
        o, ws, sha = self.outlines, C.STATE.workspace, C.STATE.sha
        if o.edit is None or ws is None or sha is None:
            return self.win.say("Run the image first.")
        if self.sub in self.extra:
            return self._make_module_step()
        from iris.measure import find_marker_mask, find_vrcs
        from iris.segment import combine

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
        except (IrisError, ValueError, IndexError, OSError) as e:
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
        from iris import regions

        left = regions.listing(ws, sha, sub)  # (low-confidence regions of this step nobody cleared)
        if left:
            from iris.gui import messages

            n = len(left)
            if not messages.ask(win, f"{n} region{'s' if n != 1 else ''} to check {'are' if n != 1 else 'is'} still "
                                f"listed for this step (above the steps). Accept the step anyway?"):  # fmt: skip
                return win.say("Not accepted: look at the regions to check first.")
        was = self.states(win.open_row())
        if sub in self.extra:
            from iris import steps

            if steps.load_mask(ws, sha, sub) is None:
                return win.say(f"Make the {self.extra[sub].title} mask first (the button above).")
        redo = sub == "nuclei" and o.nuclei_changed()  # the masks made from them are to check again
        try:
            if redo and workflow.approved(win.open_row() or {}):
                ws.withdraw_approval(sha)
            if o.unsaved() and not o.save(approve=False):
                return
            later = tuple(k for k in was if k != "nuclei")  # (IRIS's and the modules' masks made from the nuclei)
            now = ws.accept_substep(sha, sub, name, reopen=later if redo else ())
        except IrisError as e:
            return win.say(str(e))
        o.nuclei_accepted()
        for r in left:  # (accepting the step accepts what was still listed for it)
            try:
                regions.resolve(ws, sha, r["id"], regions.ACCEPTED, name)
            except (IrisError, OSError):
                pass  # (it left the list meanwhile)
        win.regions.refresh(force=True)
        woke = win.agent.accepted(sub)  # (an agent waiting for this step goes on with the next one)
        needed = [k for k in was if k != sub]
        if all(k in now for k in needed) and not redo:
            done = o.save(approve=True) if o.unsaved() else approve_masks(win, o)
            C.STATE.changed()
            if done:
                win.show_tab("results")
                win.results.accepted()
            return
        C.STATE.changed()
        self.refresh()
        nxt = next((k for k in self.state if self.state.get(k) == "todo"), None)
        again = " The masks made from them are to check again." if redo else ""
        go = ' The assistant goes on with the next step when you type "go" in its chat.' if woke else ""
        win.say(f"{self.labels.get(sub, sub).split(' ', 1)[-1]} accepted.{again}{go}")
        if nxt:
            self.show_sub(nxt)


class SettingsStep(QWidget):
    """Step 2: the method and its settings for this image, with a preview, and Run.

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
                "defaults": "starting from IRIS's defaults",
            }[r.own]
        except (IrisError, ValueError, KeyError):
            said = ""
        self.scope.setText(said)
        try:
            was = ws.approved_settings(row["sha256"])
            now = ws.image_settings(row["sha256"]) or {}
            self.approved_btn.setVisible(bool(was) and any(now.get(k) != v for k, v in was.items()))
        except (IrisError, ValueError, KeyError, OSError):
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
        from iris import stardist_worker

        if not self.win.images.running:
            self._stages.stop()
            return self.refresh(self.win.open_row())
        self.scope.setText(stardist_worker.stage() or "Running...")


_KEY = Qt.ItemDataRole.UserRole  # (an analysis's "module/analysis" on its line of the Results list)


class ResultsPage(QWidget):
    """Step 3: the analyses of this image. The results are notebooks (marimo), not tables in the app.

    The page lists the analyses the image can have now, by its dependency graph (iris.graph): those
    of the modules in play once a counting method has run, for the stains it has. Tick the ones to
    perform; ticking one ticks the analyses it builds on, and unticking one unticks what builds on
    it. Run ticked analyses performs them (the ones whose masks are not accepted yet wait, and say
    so). Each line says where it stands: done, ready, or what it waits for. Open shows the selected
    analysis as its notebook: its parameters, the numbers, the table of every nucleus and the
    result drawn on the image.

    The image's report (the first ticked analysis, else its counting method's own: for IRIS's nuclei
    / ICP8 counting, infection summary) opens by itself once, when the person accepts the image's
    last mask (accepted()); any other way to this page only shows the list."""

    AUTO_OPEN = True  # (the report opens when the image's last mask is accepted)
    MARK = {"done": "\u2713 done", "ready": "ready", "waiting": "waits"}

    def __init__(self, win):
        from qtpy.QtWidgets import QListWidget

        from iris.gui.planbox import TICK_STYLE

        super().__init__()
        self.win = win
        self.stats = None
        self.opened: set[str] = set()  # images whose report was opened from here in this session
        self.running = False
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.list = QListWidget()
        self.list.setStyleSheet(TICK_STYLE)
        self.list.setToolTip(
            "The analyses this image can have now. Tick the ones to perform (one that builds on another ticks "
            "it too), then Run ticked analyses. Double-click one to open it as a notebook."
        )
        self.list.itemChanged.connect(self._ticked)
        self.list.itemDoubleClicked.connect(lambda it: self.open_report(tuple(it.data(_KEY).split("/", 1))))
        self.list.currentItemChanged.connect(lambda *_: self._buttons())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Run ticked analyses")
        self.run_btn.setToolTip(
            "Perform every ticked analysis on this image, in the order they build on each other, and save the "
            "results (an analysis whose masks are not accepted yet waits, and says so)"
        )
        self.run_btn.clicked.connect(self.run)
        row.addWidget(primary(self.run_btn))
        self.open_btn = QPushButton("Open")
        self.open_btn.setToolTip("The selected analysis as a notebook (marimo), in a window of its own")
        self.open_btn.clicked.connect(self.open_selected)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.report_btn = QPushButton("Open the report")
        self.report_btn.setToolTip(
            "This image's report as a notebook (marimo), in a window of its own: the numbers, the table of every "
            "nucleus, and the result drawn on the image"
        )
        self.report_btn.clicked.connect(lambda: self.open_report())
        lay.addWidget(self.report_btn)
        self.all_btn = QPushButton("All images...")
        self.all_btn.setToolTip("The workspace's results notebook: every image's counts, IRIS beside the corrected "
                                "masks, every saved analysis")  # fmt: skip
        self.all_btn.clicked.connect(lambda: win.images.open_notebook("analysis"))
        self.ask_btn = QPushButton("Ask the assistant")
        self.ask_btn.setToolTip(
            "Requests to your AI assistant, ready worded: explain these results, a picture, an analysis that..., a "
            "plot or table that..."
        )
        self.ask_btn.setMenu(win.ask_menu)
        self.graph_btn = QPushButton("Graph...")
        self.graph_btn.setToolTip(
            "A picture of what these analyses are made of: the image's stains, the methods (offered, chosen, run) "
            "and the analyses (waiting, ready, done), with a line for what needs what"
        )
        self.graph_btn.clicked.connect(lambda: win.show_graph())
        lay.addLayout(footer(self.all_btn, self.graph_btn, self.ask_btn))

    # ---- what the image can have ---------------------------------------------------------------------
    def analyses(self) -> list[dict]:
        """The analyses shown for the open image (iris.graph.Graph.analyses), [] when none can be."""
        from iris import graph

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return []
        try:
            return graph.of(ws, sha).analyses()
        except (IrisError, ValueError, KeyError, OSError, AttributeError):
            return []

    def reports(self) -> list[tuple[str, str]]:
        """The open image's reports, the main one first: the analyses ticked for it (iris.plan), else
        the first analysis of its counting method's module."""
        from iris import plan
        from iris.modules.manager import ModuleManager

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return []
        try:
            ticked = [tuple(a.split("/", 1)) for a in plan.get(ws, sha)["analyses"]]
            if ticked:
                return ticked
            mm = ModuleManager(ws.root)
            method = mm.method(ws.active_method())
            module = method.id if method.module is None else method.module.name  # (None: IRIS's own)
            own = list(mm.load_all()[module].module.analyses)
            return [(module, own[0])] if own else []
        except (IrisError, ValueError, KeyError, OSError, AttributeError):
            return []

    def ticked(self) -> list[str]:
        return [self.list.item(i).data(_KEY) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]  # fmt: skip

    def item(self, key: str):
        return next((self.list.item(i) for i in range(self.list.count()) if self.list.item(i).data(_KEY) == key), None)

    def open_report(self, which: tuple[str, str] | None = None) -> None:
        found = self.reports()
        which = which or (found[0] if found else None)
        if which is None:  # (a counting method without an analysis of its own: the workspace's notebook)
            return self.win.images.open_notebook("analysis")
        if C.STATE.sha:
            self.opened.add(C.STATE.sha)
        self.win.show_analysis(*which)

    def open_selected(self) -> None:
        it = self.list.currentItem()
        if it is None:
            return self.win.say("Select an analysis in the list first.")
        self.open_report(tuple(it.data(_KEY).split("/", 1)))

    def _buttons(self) -> None:
        self.run_btn.setEnabled(bool(self.ticked()) and not self.running)
        self.open_btn.setEnabled(self.list.currentItem() is not None)

    def _ticked(self, item=None) -> None:
        """A tick is saved at once (the image's plan): what the analysis builds on is ticked with it;
        unticked, what builds on it goes too."""
        from iris import graph, plan

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return
        wanted, said = self.ticked(), ""
        if item is not None and item.checkState() != Qt.CheckState.Checked:
            gone = graph.of(ws, sha).analyses_needing(item.data(_KEY), wanted)
            if gone:
                wanted = [w for w in wanted if w not in gone]
                said = f"Also unticked, since it builds on {item.data(_KEY)}: {', '.join(gone)}."
        try:
            now = plan.set(ws, sha, analyses=wanted)["analyses"]
        except (IrisError, ValueError, OSError) as e:
            said, now = str(e), plan.get(ws, sha)["analyses"]
        pulled = [a for a in now if a not in wanted]
        if pulled:
            said = f"Also ticked, since it is built on: {', '.join(pulled)}."
        self.refresh()
        self.win.refresh_graph()
        if said:
            self.win.say(said)

    # ---- run -----------------------------------------------------------------------------------------
    def run(self) -> None:
        """Perform the ticked analyses on the open image (iris.plan.run_analyses), in the background."""
        from iris import plan

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return self.win.say("Open an image first.")
        if self.running:
            return self.win.say("The analyses are running: wait for them.")
        if not self.ticked():
            return self.win.say("Tick the analyses to perform first.")
        # What the list says is what is done: iris.plan.run_analyses does not run an analysis that
        # waits (its masks are not accepted), and says why; one that waits only for another ticked
        # analysis is run after it, in the same go.
        self.running = True
        self._buttons()
        self.win.say("Running the ticked analyses on this image...")
        self.win.busy_with("Running the ticked analyses on this image", key="analyses")

        def done(res: list[dict]) -> None:
            self.running = False
            self.win.done_with("analyses")
            ok = [a["analysis"] for a in res if not a.get("skipped")]
            skipped = [f"{a['analysis']} ({a['skipped']})" for a in res if a.get("skipped")]
            if ok:
                said = f"Analyses done: {', '.join(ok)}." + (f" Not yet: {'; '.join(skipped)}." if skipped else "")
            else:
                said = f"None of the ticked analyses can be run yet: {'; '.join(skipped)}."
            if C.STATE.sha == sha:
                self.refresh()
                self.win.refresh_graph()
            else:
                self._buttons()
            self.win.say(said)

        def failed(e: Exception) -> None:
            self.running = False
            self.win.done_with("analyses")
            self._buttons()
            self.win.say(f"The analyses did not run: {e}")

        C.run_in_background(lambda: plan.run_analyses(ws, [sha]), done, failed)

    def refresh(self) -> None:
        from iris import stats

        ws, sha = C.STATE.workspace, C.STATE.sha
        self.stats = None
        self.list.blockSignals(True)
        self.list.clear()
        self.list.blockSignals(False)
        if ws is None or sha is None:
            self.head.setText("Open an image from Home.")
            self.report_btn.setEnabled(False)
            return self._buttons()
        self.report_btn.setEnabled(True)
        try:
            st = self.stats = stats.image_statistics(ws, sha)
        except (IrisError, OSError, ValueError) as e:
            self.head.setText(str(e))
            return self._buttons()
        used = next((x for x in st["sources"] if x["used"] and x["key"] == "corrected"), None)
        if used is not None:  # (kept, so Home lists the approved numbers without measuring the mask again)
            row = self.win.open_row() or {}
            want = {k: used["values"].get(k) for k in ("nuclei", "icp8_pos", "vrc")}
            if {k: v for k, v in (row.get("approved_counts") or {}).items()} != {
                k: v for k, v in want.items() if v is not None
            }:
                ws.remember_counts(sha, want)
                self.win.images.refresh()
        shown = self.analyses()
        self.list.blockSignals(True)
        for a in shown:
            label = f"{a['module']} / {a['title']}"
            where = self.MARK[a["state"]] + (f": {a['why']}" if a["state"] == "waiting" and a["why"] else "")
            if a["state"] != "waiting" and a["out_of_date"]:
                where = "ready (its saved result is out of date)"
            it = QListWidgetItem(f"{label}   \u2014 {where}")
            it.setData(_KEY, a["key"])
            it.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            it.setCheckState(Qt.CheckState.Checked if a["ticked"] else Qt.CheckState.Unchecked)
            builds = f"\nBuilds on: {', '.join(a['needs'])} (ticked with it)." if a["needs"] else ""
            it.setToolTip((a["description"] or label) + builds)
            self.list.addItem(it)
        self.list.blockSignals(False)
        found = self.reports()
        n = sum(1 for a in shown if a["state"] != "waiting")
        if shown:
            say = (f"<b>{len(shown)} analyses</b> fit this image; {n} can be run now. Tick the ones to perform, "
                   "then <b>Run ticked analyses</b>. The results are notebooks: <b>Open</b> shows the selected "
                   "one.")  # fmt: skip
        else:
            say = "No analysis can be shown yet: run a counting method on this image first (step 2)."
        self.head.setText(f"Masks {st['review']['text']}<br>{say}")
        self.report_btn.setText(f"Open the report ({found[0][1].replace('_', ' ')})" if found else "Open the report")
        self._buttons()

    def accepted(self) -> None:
        """The person accepted the open image's last mask and was brought here: its report opens
        (once per image in a session)."""
        sha = C.STATE.sha
        if self.AUTO_OPEN and sha and sha not in self.opened and self.win.current_tab() == "results":
            self.open_report()
