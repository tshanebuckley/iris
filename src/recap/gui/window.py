"""recap's image window: one image, the steps of working on it, nothing else.

Left: the image (napari's canvas without napari's menus, layer list or layer controls) and one row
under it for what is shown: the stains, the masks, and a View menu (brightness, outline width, lock).
Right: the five steps of recap.workflow as tabs, in order. A step is locked until the one before it
has been submitted; each page ends with the one button that submits it.

    1 Image     what the file is, its metadata                         (steps.ImagePage)
    2 Channels  every channel as it is; which stain is where           (channelview.ChannelPage)
    3 Settings  the method and its settings, with a preview; Run       (steps.SettingsStep)
    4 Masks     correct the nucleus and VRC masks; Approve             (OutlinesTab)
    5 Results   counts and measurements of the approved masks          (steps.ResultsPage)

Which image is open is chosen on Home (recap.gui.home), which also lists them. What the tabs do to
the data is in editing.py (no Qt).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from qtpy.QtCore import QEvent, Qt, QTimer
from qtpy.QtGui import QKeySequence, QShortcut
from qtpy.QtWidgets import (
    QAbstractItemView,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from recap import workflow
from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages
from recap.gui.app import MARKER_COLOUR, MARKER_LAYER, UNDER_PREFIX
from recap.gui.channelview import PAGES, VRC_NEG, VRC_POS, ChannelPage, swatch
from recap.gui.editing import OutlineEdit
from recap.gui.guided import PREVIEW_LAYERS, PREVIEW_VRC, GuidedPage
from recap.gui.main_panel import RecapPanel
from recap.gui.results import MEASURE_PREFIX
from recap.gui.steps import footer

TITLE = "recap"
# widgets that use the arrow keys themselves (elsewhere they move the image)
KEYS_OWN = (
    QLineEdit,
    QTextEdit,
    QPlainTextEdit,
    QAbstractSpinBox,
    QComboBox,
    QAbstractItemView,
    QAbstractSlider,
    QMenu,
)
TABS = workflow.STEPS  # ("image", "channels", "masks", "results"): a page per step
STEP_TAB = {k: k for k in TABS}  # (workflow step -> its page)
EXTRAS = {  # layers without a layer list: a checkbox each, offered only on these pages
    "nuclei": ("masks", "results"),  # the nucleus mask's outlines
    "VRC": ("masks", "results"),  # the VRC mask (filled)
    "marker mask": ("masks", "results"),  # where the marker stain is positive (only with a marker channel)
    "excluded nuclei": ("masks",),
    "recovered (DAPI + ICP8)": ("masks",),
    "preview: excluded": ("masks",),
}
EXTRA_LABELS = {"excluded nuclei": "excluded", "recovered (DAPI + ICP8)": "recovered", "preview: excluded": "excluded"}
EXTRA_TIPS = {
    "nuclei": "The nucleus mask: ICP8+ (infected) magenta, ICP8- (ICP8 free) cyan",
    "VRC": "The VRC mask: the replication compartments inside the nuclei, orange",
    "marker mask": "The marker mask (e.g. Vimentin), gold: nuclei that lie in it are marker-positive (NPCs)",
    "excluded nuclei": "The nuclei the filters dropped (filled grey)",
    "recovered (DAPI + ICP8)": "The combined DAPI + ICP8 image the model sees",
    "preview: excluded": "The nuclei these settings' filters would drop",
}
DRAW_LAYER = "drawing"
FILL_OPACITY = {"nuclei": 0.35, "VRC": 0.5, "marker mask": 0.3}  # a filled mask is see-through
ARROWS = {  # key: (rows, columns) the view moves by, in steps
    Qt.Key.Key_Left: (0, -1),
    Qt.Key.Key_Right: (0, 1),
    Qt.Key.Key_Up: (-1, 0),
    Qt.Key.Key_Down: (1, 0),
}
VRC_LAYER = "VRC"  # the VRC mask: each nucleus's VRC, filled
SHOWN_BY_DEFAULT = ("nuclei", "VRC")  # (the other extras start hidden)
MARK_LAYER = "ICP8 marks"  # (Masks: a person's ICP8+ / ICP8- marks)
VRC_COLOUR = "orange"
STYLE = """
QPushButton#primary { background: #3d6fd6; color: white; font-weight: bold; padding: 4px 18px; border-radius: 4px; }
QPushButton#primary:hover { background: #4f80e6; }
QPushButton#primary:disabled { background: #3a3f4b; color: #7d828c; }
QTabBar::tab { padding: 5px 9px; min-width: 0px; }
QTabBar::tab:disabled { color: #5d626c; }
QLabel#status { color: #9aa0aa; }
"""


def over_the_image(layer) -> None:
    """A mask, a drawing or marks lie over the stains and over each other without hiding them.
    napari's default for these layers ("translucent") tests depth, and every layer of a flat image
    has the same depth: the lowest such layer then hides the ones above it wherever it was drawn,
    its see-through background included. Without the depth test they are simply drawn in order."""
    if layer.__class__.__name__ in ("Labels", "Shapes", "Points") and layer.blending == "translucent":
        layer.blending = "translucent_no_depth"


def _is_mask(name: str) -> bool:
    return name.startswith("nuclei")


def _is_edited(name: str) -> bool:
    """The mask layer shows a corrected mask (not the method's own)."""
    return "edited" in name or "corrected" in name


def _page_layer(name: str) -> bool:
    return name.startswith(tuple(PAGES.values()))


def _mods(event) -> set[str]:
    return {str(getattr(m, "name", m)).lower() for m in (event.modifiers or ())}


def sideways(widget: QWidget) -> QScrollArea:
    """A one-row strip (the row under the image) that scrolls sideways when the window is too narrow for it."""
    bar = QScrollArea()
    bar.setWidget(widget)
    bar.setWidgetResizable(True)
    bar.setFrameShape(QScrollArea.Shape.NoFrame)
    bar.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    bar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    bar.setFixedHeight(widget.sizeHint().height() + bar.horizontalScrollBar().sizeHint().height() + 6)
    return bar


def scrolling(page: QWidget) -> QScrollArea:
    """A page that scrolls (sideways or down) when the side panel is smaller than the page."""
    area = QScrollArea()
    area.setWidget(page)
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    return area


class OutlinesTab(QWidget):
    """Step 4: the nucleus mask and the VRC mask, corrected one nucleus at a time, then approved."""

    TOOLS = {  # tool: (button, what to do with it)
        "draw": ("Draw", "Drag around a nucleus that was missed; it is filled when you let go."),
        "delete": ("Delete", "Click an object that is not a nucleus (debris, a fragment)."),
        "split": ("Split", "Drag around the part to cut off: what is inside the line becomes a nucleus of its own."),
        "merge": (
            "Merge",
            "Drag around the pieces of one nucleus: they become one. (Or click one piece, then the other.)",
        ),
        "vrc": ("ICP8+/-", "Click a nucleus: ICP8+. Shift+click: ICP8-. Right-click: clear your mark."),
        "draw_vrc": (
            "Draw",
            "Drag around a compartment inside a nucleus: it becomes a VRC of that nucleus (it can hold several).",
        ),
        "delete_vrc": ("Delete", "Click a VRC to take it away (click the nucleus beside its VRCs: all of them)."),
        "draw_marker": ("Add", "Drag around an area: it is added to the marker mask."),
        "erase_marker": ("Erase", "Drag around an area: it is taken out of the marker mask."),
        "delete_marker": ("Delete", "Click a piece of the marker mask to take the whole piece away."),
    }
    GROUPS = (
        ("Nuclei", ("draw", "delete", "split", "merge")),  # sub-step A of Masks
        ("VRC", ("draw_vrc", "delete_vrc", "vrc")),  # sub-step B (with the ICP8+ / ICP8- marks)
        ("Marker", ("draw_marker", "erase_marker", "delete_marker")),  # sub-step C (only with a marker channel)
    )
    GROUPS_BY_ROW = dict(GROUPS)

    def __init__(self, win: RecapWindow):
        super().__init__()
        self.win = win
        self.edit: OutlineEdit | None = None
        self.saved_labels: np.ndarray | None = None  # the mask as last saved (Discard goes back to it)
        self.tool = "draw"
        self._first: int | None = None
        lay = QVBoxLayout(self)
        self.group = QButtonGroup(self)
        self.buttons = {}
        keys = list(self.TOOLS)
        self.rows: dict[str, QWidget] = {}
        self.heads: dict[str, QLabel] = {}
        for title, tools in self.GROUPS:
            holder = QWidget(self)
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            head = QLabel(title, holder)
            head.setMinimumWidth(46)
            row.addWidget(head)
            self.rows[title], self.heads[title] = holder, head
            for tool in tools:
                label, tip = self.TOOLS[tool]
                b = QPushButton(label)
                b.setCheckable(True)
                b.setToolTip(tip)
                self.group.addButton(b, keys.index(tool))
                self.buttons[tool] = b
                row.addWidget(b)
            if title == "Nuclei":
                self.overlap_box = QCheckBox("may overlap", holder)
                self.overlap_box.setChecked(True)
                self.overlap_box.setToolTip(
                    "Draw keeps what lies over or inside another nucleus: the two then overlap, each one whole "
                    "(signal in the overlap is shared between them). Off: Draw fills empty space only."
                )
                self.overlap_box.toggled.connect(self._overlap_toggled)
                row.addWidget(self.overlap_box)
            row.addStretch()
            lay.addWidget(holder)
        self.rows["Marker"].hide()
        self.buttons["draw"].setChecked(True)
        self.group.idClicked.connect(lambda k: self.set_tool(keys[k]))
        self.how = QLabel()
        self.how.setWordWrap(True)
        self.how.setStyleSheet("color: gray")
        lay.addWidget(self.how)
        self.state = QLabel()
        lay.addWidget(self.state)
        # the counts of the masks as they are now (measured again after each change), and what the
        # settings gave (the run), to compare
        self.counts_now = QLabel()
        self.counts_now.setWordWrap(True)
        self.counts_now.setToolTip("The masks as they are now, measured again after each change")
        lay.addWidget(self.counts_now)
        self.counts_run = QLabel()
        self.counts_run.setWordWrap(True)
        self.counts_run.setStyleSheet("color: gray")
        self.counts_run.setToolTip("What this image's settings gave: the automatic masks of its latest run")
        lay.addWidget(self.counts_run)
        self._count_timer = QTimer(self)
        self._count_timer.setSingleShot(True)
        self._count_timer.setInterval(500)  # (after the last change of a series)
        self._count_timer.timeout.connect(self.recount)
        self._count_gen = 0
        self._channels: tuple[str, np.ndarray] | None = None  # (the open image's channels, loaded once)
        row = QHBoxLayout()
        self.review = QLabel()
        self.review.setWordWrap(True)
        row.addWidget(self.review, 1)
        self.withdraw_btn = QToolButton()
        self.withdraw_btn.setText("Withdraw")
        self.withdraw_btn.setToolTip("Take the approval back: the masks are to be checked again")
        self.withdraw_btn.clicked.connect(self.withdraw)
        row.addWidget(self.withdraw_btn)
        lay.addLayout(row)
        lay.addStretch()
        undo = QPushButton("Undo")
        undo.clicked.connect(self.undo)
        undo.setToolTip("Take back the last change (Ctrl+Z)")
        self.draft_btn = QPushButton("Save draft")
        self.draft_btn.setToolTip("Keep the corrections without approving them yet")
        self.draft_btn.clicked.connect(lambda: self.save(approve=False))
        self.approve_btn = QPushButton("Approve")
        self.approve_btn.setToolTip("The masks are right: save any corrections and use these masks for the results")
        self.approve_btn.clicked.connect(self.approve)  # (Masks' sub-steps connect it to their Accept: MasksStep)
        lay.addLayout(footer(undo, self.draft_btn, submit=self.approve_btn))
        C.STATE.on_changed.append(self.show_review)
        self.set_tool("draw")

    @property
    def viewer(self):
        return self.win.viewer

    def mask_layer(self):
        return next((ly for ly in self.viewer.layers if _is_mask(ly.name)), None)

    def vrc_layer(self):
        return next((ly for ly in self.viewer.layers if ly.name == VRC_LAYER), None)

    def marker_layer(self):
        return next((ly for ly in self.viewer.layers if ly.name == MARKER_LAYER), None)

    def under_layers(self) -> list:
        return sorted((ly for ly in self.viewer.layers if ly.name.startswith(UNDER_PREFIX)), key=lambda ly: ly.name)

    def _overlap_toggled(self, on: bool) -> None:
        if self.edit is not None:
            self.edit.allow_overlap = on

    def _show_under(self) -> None:
        """The layers that show the hidden parts of overlapping nuclei, as the edit has them now."""
        planes = self.edit.under if self.edit is not None else ()
        have = self.under_layers()
        top = self.mask_layer()
        for k, plane in enumerate(planes):
            if k < len(have):
                have[k].data = plane
            else:
                ly = self.viewer.add_labels(plane.copy(), name=f"{UNDER_PREFIX}{k + 1}", opacity=1.0)
                ly.mode = "pan_zoom"
                if top is not None:
                    ly.colormap = top.colormap
        for ly in have[len(planes) :]:
            self.viewer.layers.remove(ly)
        if len(planes) != len(have):
            self.win.style_masks()
            self.win._apply_tab()

    def image_opened(self, sha: str) -> None:
        layer = self.mask_layer()
        self.saved_labels = np.array(layer.data, copy=True) if layer is not None else None
        try:
            info = C.STATE.workspace.corrected_mask(sha, drafts=True) if C.STATE.workspace and sha else None
        except RecapError:  # (an image that was just deleted)
            info = None
        self.saved_marks = dict(info["vrc"]) if info and layer is not None and _is_edited(layer.name) else {}
        vrc = self.vrc_layer()
        self.saved_vrc = np.array(vrc.data, copy=True) if vrc is not None and layer is not None else None
        under = [np.asarray(ly.data) for ly in self.under_layers()]
        self.saved_under = np.stack(under).astype(np.int32) if under and layer is not None else None
        marker = self.marker_layer()
        self.saved_marker = np.asarray(marker.data) > 0 if marker is not None and layer is not None else None
        self.edit = (
            OutlineEdit(layer.data, self.saved_marks, self.saved_vrc, self.saved_under, self.saved_marker)
            if layer is not None
            else None
        )
        if self.edit is not None:
            self.edit.allow_overlap = self.overlap_box.isChecked()
            self.saved_under = self.edit.under.copy()
        self.rows["Marker"].setVisible(marker is not None)
        if marker is not None:
            self.heads["Marker"].setText(str(marker.metadata.get("stain", "Marker")).capitalize())
        if self.tool.endswith("_marker") and marker is None:
            self.set_tool("draw")
        self._first = None
        self._channels = None
        self.nuclei_accepted()  # (as opened: what counts as changed is measured from here)
        ws = C.STATE.workspace
        from recap import stats

        line = stats.count_line(stats.run_values(ws, sha)) if ws is not None and sha else ""
        self.counts_run.setText(f"From the settings (as run): {line}" if line else "")
        self.counts_now.setText("")
        self.show_state()
        self.show_marks()
        self.show_review()
        self.recount()

    def channels(self, sha: str) -> np.ndarray:
        """The open image's channels (loaded once per image)."""
        from recap.io import load_channels

        if self._channels is None or self._channels[0] != sha:
            self._channels = (sha, load_channels(C.STATE.workspace.image_path(sha)))
        return self._channels[1]

    def nuclei_changed(self) -> bool:
        """The nuclei differ from the ones last accepted (or opened): the masks made from them are to
        check again once these are accepted."""
        was = getattr(self, "_accepted", None)
        if self.edit is None or was is None:
            return False
        return not (np.array_equal(self.edit.labels, was[0]) and np.array_equal(self.edit.under, was[1]))

    def nuclei_accepted(self) -> None:
        self._accepted = None if self.edit is None else (self.edit.labels.copy(), self.edit.under.copy())

    def recount(self) -> None:
        """Measure the masks as they are now (ICP8+, stages, VRCs, cell types) and show the counts;
        in the background, and only the latest of a series of changes is shown."""
        ws, sha, e = C.STATE.workspace, C.STATE.sha, self.edit
        if ws is None or sha is None or e is None:
            return self.counts_now.setText("")
        self._count_gen += 1
        gen = self._count_gen
        labels, vrc, under = e.labels.copy(), e.vrc.copy(), e.under.copy()
        marker = None if e.marker is None else e.marker.copy()
        marks = e.current_marks()
        self.counts_now.setText("<b>Now:</b> counting...")

        g = self.win.guided  # (the settings as shown: those of the ICP8 call count at once)
        try:
            cfg = g.current() if g.sha == sha and g.resolved is not None else ws.resolve(sha).cfg
        except (RecapError, ValueError):
            cfg = ws.resolve(sha).cfg

        def work():
            from recap import stats

            return stats.mask_values(labels, self.channels(sha), cfg, marks, vrc, under, marker)

        def done(values):
            if gen != self._count_gen:
                return  # (changed again since)
            from recap import stats

            self.counts_now.setText(f"<b>Now:</b> {stats.count_line(values)}")

        def failed(err):
            if gen == self._count_gen:
                self.counts_now.setText(f"<b>Now:</b> not counted ({err})")

        C.run_in_background(work, done, failed)

    def show_marks(self) -> None:
        """A dot on each nucleus the person marked: orange ICP8+, blue ICP8-."""
        from scipy import ndimage as ndi

        marks = self.edit.current_marks() if self.edit is not None else {}
        pts, colours = [], []
        if marks:
            labs = sorted(marks)
            centres = ndi.center_of_mass(np.ones_like(self.edit.labels), self.edit.labels, labs)
            for lab, (y, x) in zip(labs, centres, strict=True):
                pts.append((y, x))
                colours.append("orange" if marks[lab] else "deepskyblue")
        data = np.array(pts) if pts else np.empty((0, 2))
        if MARK_LAYER in self.viewer.layers:
            layer = self.viewer.layers[MARK_LAYER]
            layer.data = data
        elif pts:
            layer = self.viewer.add_points(data, name=MARK_LAYER, size=7, border_width=0)
            layer.mode = "pan_zoom"
        else:
            return
        if colours:
            layer.face_color = colours

    def unsaved(self) -> bool:
        if self.edit is None or not self.edit.changed:
            return False
        return (
            self.saved_labels is None
            or not np.array_equal(self.edit.labels, self.saved_labels)
            or self.edit.current_marks() != getattr(self, "saved_marks", {})
            or (getattr(self, "saved_vrc", None) is not None and not np.array_equal(self.edit.vrc, self.saved_vrc))
            or (getattr(self, "saved_vrc", None) is None and bool(self.edit.vrc.any()))
            or not np.array_equal(self.edit.under, getattr(self, "saved_under", None))
            or (self.edit.marker is not None and not np.array_equal(self.edit.marker, self.saved_marker))
        )

    def set_tool(self, tool: str) -> None:
        self.tool, self._first = tool, None
        self.buttons[tool].setChecked(True)
        self.how.setText(self.TOOLS[tool][1])
        self.win.drawing_tool_changed()

    def drags(self) -> bool:
        """The tool uses dragging (so dragging must not pan the image)."""
        return self.tool in ("draw", "split", "merge", "draw_vrc", "draw_marker", "erase_marker")

    def show_state(self) -> None:
        if self.edit is None:
            self.state.setText("No masks yet: run the image first.")
        else:
            m = self.edit.current_marks()
            marked = f" · marked ICP8+ {sum(m.values())}, ICP8- {len(m) - sum(m.values())}" if m else ""
            if self.edit.n_overlapping():
                marked = f" · {self.edit.n_overlapping()} overlapping" + marked
            self.state.setText(
                f"<b>{self.edit.n_nuclei} nuclei</b>, {self.edit.n_vrc()} with VRCs{marked}"
                + (" · <span style='color:#e8a33d'>unsaved</span>" if self.unsaved() else "")
            )
        self.show_review()

    def _update(self) -> None:
        layer = self.mask_layer()
        if layer is not None and self.edit is not None:
            self.edit.tidy_vrc()  # (a VRC goes with its nucleus)
            layer.data = self.edit.labels
            vrc = self.vrc_layer()
            if vrc is not None:
                vrc.data = self.edit.vrc
            elif self.edit.vrc.any():  # (the first VRC of an image that had none)
                from recap.gui.channelview import one_colour

                one_colour(self.viewer.add_labels(self.edit.vrc, name=VRC_LAYER, opacity=0.45), "orange")
                self.win.style_masks()
                self.win._apply_tab()
            self._show_under()
            marker = self.marker_layer()
            if marker is not None and self.edit.marker is not None:
                marker.data = self.edit.marker.astype(np.int32)
            self._count_timer.start()  # the counts follow every change
            if hasattr(self.win, "masks_step") and self.win.masks_step.state.get("nuclei") == "done":
                if self.nuclei_changed():
                    self.win.masks_step.refresh()  # (the nuclei changed: the later masks are to check again)
        self.show_state()
        self.show_marks()

    def show_path(self, path) -> None:
        """The line being drawn, while the mouse is down (an empty path takes it away). It is drawn
        anew each time: a napari shapes layer that was emptied forgets that it holds paths and how
        wide and what colour they are. The line is 2.5 screen pixels wide at any zoom."""
        data = [np.asarray(path, float)] if len(path) > 1 else []
        layer = self.viewer.layers[DRAW_LAYER] if DRAW_LAYER in self.viewer.layers else None
        if layer is None:
            if not data:
                return
            layer = self.viewer.add_shapes(name=DRAW_LAYER, ndim=2)
            layer.mode = "pan_zoom"
            layer.blending = "translucent_no_depth"
        if layer.nshapes:
            layer.selected_data = set(range(layer.nshapes))
            layer.remove_selected()
        if data:
            zoom = max(float(getattr(camera(self.viewer), "zoom", 1.0) or 1.0), 0.01)
            layer.add_paths(data, edge_color="yellow", edge_width=max(1.0, 2.5 / zoom), face_color="transparent")
        if layer is not self.viewer.layers[-1]:  # on top of everything
            self.viewer.layers.move(self.viewer.layers.index(layer), len(self.viewer.layers))
        layer.visible = True

    def finish(self, start, path, moved: bool, modifiers: tuple = (), button: int = 1) -> None:
        """A click (moved=False) or a drag along path, with the current tool (ICP8 marks: Shift for
        ICP8-, the right button to clear)."""
        self.show_path([])
        if self.edit is None:
            return self.win.say("No outlines to edit: run this image first.")
        y, x = start
        if self.tool == "draw" and moved:
            lab = self.edit.draw(np.asarray(path))
            self.win.say("New nucleus added." if lab else "Nothing filled: draw around empty space.")
        elif self.tool == "split" and moved:
            new = self.edit.split_lasso(np.asarray(path))
            self.win.say(
                f"Split: {len(new)} new {'nucleus' if len(new) == 1 else 'nuclei'}."
                if new
                else "Nothing split: drag around the part of a nucleus to cut off."
            )
        elif self.tool == "merge" and moved:
            lab = self.edit.merge_lasso(np.asarray(path))
            self._first = None
            self.win.say("Merged." if lab else "Nothing merged: drag around at least two pieces.")
        elif self.tool == "delete" and not moved:
            if not self.edit.delete_at(y, x):
                self.win.say("Click inside an outline to delete it.")
        elif self.tool == "draw_vrc" and moved:
            lab = self.edit.draw_vrc(np.asarray(path))
            self.win.say("VRC drawn." if lab else "Nothing drawn: drag inside a nucleus.")
        elif self.tool == "delete_vrc" and not moved:
            if not self.edit.delete_vrc(y, x):
                self.win.say("Click a nucleus that has a VRC.")
            else:
                self.win.say("VRC removed.")
        elif self.tool in ("draw_marker", "erase_marker") and moved:
            done = (self.edit.draw_marker if self.tool == "draw_marker" else self.edit.erase_marker)(np.asarray(path))
            if done and not self.win.view.on(MARKER_LAYER):
                self.win.view.extra_boxes[MARKER_LAYER].setChecked(True)  # (what was changed is shown)
            self.win.say("Marker mask changed." if done else "Nothing changed: drag around an area.")
        elif self.tool == "delete_marker" and not moved:
            self.win.say("Piece removed." if self.edit.delete_marker(y, x) else "Click a piece of the marker mask.")
        elif self.tool == "vrc" and not moved:
            vrc = None if button == 2 else ("Shift" not in modifiers)
            lab = self.edit.mark(y, x, vrc)
            if lab is None:
                return self.win.say("Click inside an outline.")
            self.win.say(
                {True: "Marked ICP8+.", False: "Marked ICP8-.", None: "Mark cleared: recap's call counts."}[vrc]
            )
        elif self.tool == "merge" and not moved:
            lab = self.edit.label_at(y, x)
            if not lab:
                return self.win.say("Click inside an outline.")
            if self._first is None or self._first == lab:
                self._first = lab
                return self.win.say("Now click the other piece.")
            self.edit.merge(self._first, lab)
            self._first = None
            self.win.say("Merged.")
        self._update()

    def undo(self) -> None:
        if self.edit is not None and self.edit.undo():
            self._update()

    def discard(self) -> None:
        """Back to the mask as it was saved (or as recap made it)."""
        if self.saved_labels is None:
            return
        self.edit = OutlineEdit(
            self.saved_labels,
            getattr(self, "saved_marks", {}),
            getattr(self, "saved_vrc", None),
            getattr(self, "saved_under", None),
            getattr(self, "saved_marker", None),
        )
        self.edit.allow_overlap = self.overlap_box.isChecked()
        self._first = None
        self._update()
        self.show_path([])

    def show_review(self) -> None:
        """Where the image's masks stand (approved, a draft waiting, not reviewed), and what Approve does."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        r = None
        if ws is not None and sha is not None:
            try:
                r = ws.review(sha)
            except RecapError:
                r = None
        if r is None:
            self.review.setText("")
            self.withdraw_btn.hide()
            for b in (self.approve_btn, self.draft_btn):
                b.setEnabled(False)
            return
        changed = self.unsaved()
        ok = r["state"] == "approved" and not r["draft"]
        self.review.setText(f"<span style='color:{'#7bc67b' if ok else '#e8a33d'}'>Masks {r['text']}</span>")
        self.withdraw_btn.setVisible(r["state"] == "approved")
        self.draft_btn.setEnabled(changed)
        # (its text says which mask it accepts: the sub-step of Masks that is shown, MasksStep.show_sub)
        self.approve_btn.setEnabled(r["state"] != "not run")

    def approve(self) -> None:
        """Submit the step: save what was corrected and approve the masks, then on to the results."""
        from recap.gui.steps import approve_masks

        done = self.save(approve=True) if self.unsaved() else approve_masks(self.win, self)
        if done:
            self.win.show_tab("results")

    def withdraw(self) -> None:
        try:
            said = C.STATE.workspace.withdraw_approval(C.STATE.sha)
        except RecapError as e:
            return self.win.say(str(e))
        C.STATE.changed()
        self.win.say(said + ".")

    def save(self, approve: bool = True) -> bool:
        """Save the corrected mask (approve=False: as a draft, not used yet); False if nothing was saved."""
        if C.STATE.sha is None or self.edit is None:
            return False
        name = C.counter_name(self)
        if name is None:
            return False
        marks = self.edit.current_marks()
        self.edit.tidy_vrc()
        C.STATE.workspace.save_mask(C.STATE.sha, self.edit.labels, edited_by=name, vrc=marks, approve=approve,
                                    vrc_labels=self.edit.vrc, under=self.edit.under,
                                    marker=self.edit.marker)  # fmt: skip
        self.saved_labels = self.edit.labels.copy()
        self.saved_under = self.edit.under.copy()
        self.saved_marker = None if self.edit.marker is None else self.edit.marker.copy()
        self.saved_vrc = self.edit.vrc.copy()
        self.saved_marks = marks
        self.edit.changed = False
        layer = self.mask_layer()
        if layer is not None:
            layer.name = "nuclei (edited)"
        C.STATE.changed()
        self.show_state()
        extra = f", with {len(marks)} ICP8 mark(s)" if marks else ""
        self.win.say(f"Corrections saved and approved{extra}." if approve
                     else f"Corrections saved as a draft{extra}: not used until approved.")  # fmt: skip
        return True


# =============================================================================================
class ViewBar(QWidget):
    """One row under the image: each stain on or off, each mask on or off and filled or outlined,
    what the colours mean, and a View menu (brightness of each stain, outline width, a lock against
    panning and zooming, the arrow keys' step). Every widget is made with this bar as its parent: a
    widget shown before it has a parent becomes a window of its own."""

    FILLED_BY_DEFAULT = {"nuclei": False, "VRC": True, "marker mask": False}  # (filled or outlined)
    STEPS = (("Small steps", 0.05), ("Medium steps", 0.15), ("Large steps", 0.4))  # share of the view per press

    def __init__(self, win: RecapWindow):
        super().__init__()
        self.win = win
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 2)
        self.box_row = QHBoxLayout()
        lay.addLayout(self.box_row)
        lay.addStretch()
        self.legend = QLabel("", self)
        lay.addWidget(self.legend)
        self.boxes: list[QCheckBox] = []
        self.base: dict[str, tuple[float, float]] = {}
        self.extra_on: dict[str, bool] = {}  # remembered between images
        self.extra_boxes: dict[str, QCheckBox] = {}
        self.filled: dict[str, bool] = dict(self.FILLED_BY_DEFAULT)  # remembered between images
        self.fill_btns: dict[str, QToolButton] = {}
        self.bright: dict[str, int] = {}  # channel layer name: brightness (%), remembered between images
        self.sliders: dict[str, QSlider] = {}
        self._slider_actions: list[QWidgetAction] = []
        self.menu_btn = QToolButton(self)
        self.menu_btn.setText("View")
        self.menu_btn.setToolTip(
            "Brightness of each stain, outline width, a lock against panning and zooming, and the arrow keys' step"
        )
        self.menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = menu = QMenu(self.menu_btn)
        self.slider = self._slider(menu, "Brightness of all the stains together")  # (all of them at once)
        self.slider.valueChanged.connect(self.brightness)
        self._all = self._row(menu, "Brightness, all", self.slider)
        menu.addAction(self._all)
        self._after_sliders = menu.addSeparator()
        self.width = QSpinBox(menu)
        self.width.setRange(1, 8)
        self.width.setValue(2)
        self.width.setToolTip("Width of the outlines of a mask that is shown as outlines")
        self.width.valueChanged.connect(self.win.set_outline_width)
        menu.addAction(self._row(menu, "Outline width", self.width))
        self.lock = menu.addAction("Lock pan and zoom")
        self.lock.setCheckable(True)
        self.lock.setToolTip("Stop the mouse panning and zooming (clicks still draw; the arrow keys still move)")
        self.lock.toggled.connect(lambda on: self.win.drawing_tool_changed())
        menu.addSeparator()
        self.step = QComboBox(menu)
        for label, _ in self.STEPS:
            self.step.addItem(label)
        self.step.setCurrentIndex(1)
        self.step.setToolTip("How far an arrow key moves the image (Shift + arrow: three times as far)")
        menu.addAction(self._row(menu, "Arrow keys", self.step))
        self.menu_btn.setMenu(menu)
        lay.addWidget(self.menu_btn)

    @staticmethod
    def _slider(parent, tip: str) -> QSlider:
        s = QSlider(Qt.Orientation.Horizontal, parent)
        s.setRange(20, 400)
        s.setValue(100)
        s.setMinimumWidth(160)
        s.setToolTip(tip)
        return s

    @staticmethod
    def _row(menu: QMenu, label: str, widget: QWidget) -> QWidgetAction:
        holder = QWidget(menu)
        h = QHBoxLayout(holder)
        h.setContentsMargins(8, 2, 8, 2)
        h.addWidget(QLabel(label, holder))
        h.addWidget(widget, 1)
        action = QWidgetAction(menu)
        action.setDefaultWidget(holder)
        action.setText(label)
        action.setToolTip(widget.toolTip())
        return action

    @property
    def locked(self) -> bool:
        return self.lock.isChecked()

    @property
    def key_step(self) -> float:
        """The share of the visible image an arrow key moves it by."""
        return self.STEPS[max(self.step.currentIndex(), 0)][1]

    def on(self, name: str) -> bool:
        """Whether an extra layer (the nucleus mask, the VRC mask, excluded nuclei...) is switched on."""
        return self.extra_on.get(name, name in SHOWN_BY_DEFAULT)

    def is_filled(self, name: str) -> bool:
        """Whether a mask ("nuclei", "VRC") is shown filled (else as outlines)."""
        return self.filled.get(name, False)

    def set_filled(self, name: str, on: bool) -> None:
        self.filled[name] = on
        if name in self.fill_btns:
            b = self.fill_btns[name]
            b.blockSignals(True)
            b.setChecked(on)
            b.blockSignals(False)
            b.setText("filled" if on else "outline")
        self.win.style_masks()

    def image_opened(self) -> None:
        for b in (*self.boxes, *self.fill_btns.values()):
            self.box_row.removeWidget(b)
            b.hide()  # (at once: it is deleted only when the event loop comes round)
            b.deleteLater()
        for a in self._slider_actions:
            self.menu.removeAction(a)
        self.boxes, self.extra_boxes, self.base, self.fill_btns = [], {}, {}, {}
        self.sliders, self._slider_actions = {}, []
        for layer in self.win.channel_layers():
            box = QCheckBox(layer.name, self)
            box.setChecked(layer.visible)
            box.setToolTip(f"Show the {layer.name} stain")
            box.toggled.connect(lambda on, ly=layer: setattr(ly, "visible", on))
            self.box_row.addWidget(box)
            self.boxes.append(box)
            self.base[layer.name] = tuple(layer.contrast_limits)
            slider = self._slider(self.menu, f"Brightness of the {layer.name} stain")
            slider.setValue(self.bright.get(layer.name, 100))
            slider.valueChanged.connect(lambda v, n=layer.name: self.set_brightness(n, v))
            action = self._row(self.menu, layer.name, slider)
            self.menu.insertAction(self._after_sliders, action)
            self.sliders[layer.name] = slider
            self._slider_actions.append(action)
        self._all.setVisible(len(self.sliders) > 1)
        marker = next((ly for ly in self.win.viewer.layers if ly.name == MARKER_LAYER), None)
        self.absent = set() if marker is not None else {MARKER_LAYER}  # (no marker channel: no box for its mask)
        stain = str(marker.metadata.get("stain", "marker")) if marker is not None else "marker"
        for name in EXTRAS:
            text = f"{stain} mask" if name == MARKER_LAYER else EXTRA_LABELS.get(name, name)
            box = QCheckBox(text, self)
            box.setChecked(self.on(name))
            box.setToolTip(EXTRA_TIPS[name])
            box.toggled.connect(lambda on, n=name: (self.extra_on.__setitem__(n, on), self.win._apply_tab()))
            self.box_row.addWidget(box)
            self.boxes.append(box)
            self.extra_boxes[name] = box
            if name in self.FILLED_BY_DEFAULT:
                btn = QToolButton(self)
                btn.setCheckable(True)
                btn.setChecked(self.is_filled(name))
                btn.setText("filled" if self.is_filled(name) else "outline")
                btn.setToolTip(f"Show the {name} mask filled, or as outlines only")
                btn.toggled.connect(lambda on, n=name: self.set_filled(n, on))
                self.box_row.addWidget(btn)
                self.fill_btns[name] = btn
        for name in self.sliders:
            self.set_brightness(name, self.sliders[name].value())
        self.show_for(self.win.current_tab())

    def show_for(self, tab: str) -> None:
        """Only what belongs to this page is offered; the Channels page has its own channel controls."""
        for name, box in self.extra_boxes.items():
            offered = tab in EXTRAS[name] and name not in getattr(self, "absent", ())
            box.setVisible(offered)
            if name in self.fill_btns:
                self.fill_btns[name].setVisible(offered)
        for b in self.boxes:
            if b not in self.extra_boxes.values():
                b.setVisible(tab != "channels")

    def checked(self, name: str) -> bool:
        return next((b.isChecked() for b in self.boxes if b.text() == name), True)

    def set_brightness(self, name: str, value: int) -> None:
        """One stain's brightness (100 = as opened): its display range is narrowed or widened."""
        self.bright[name] = int(value)
        layer = next((ly for ly in self.win.channel_layers() if ly.name == name), None)
        if layer is not None:
            lo, hi = self.base.get(name, tuple(layer.contrast_limits))
            layer.contrast_limits = (lo, lo + (hi - lo) / (value / 100))

    def brightness(self, value: int) -> None:
        """Every stain to the same brightness."""
        for name, slider in self.sliders.items():
            slider.setValue(value)
            self.set_brightness(name, value)


def camera(viewer):
    """The viewer's camera (napari 0.9+ moved it to viewer.scene.camera)."""
    scene = getattr(viewer, "scene", None)
    return scene.camera if scene is not None and hasattr(scene, "camera") else viewer.camera


# =============================================================================================
class RecapWindow(QMainWindow):
    def __init__(self, viewer=None, canvas: QWidget | None = None):
        """viewer: a napari ViewerModel; canvas: the widget that draws it (None in tests)."""
        super().__init__()
        from napari.components import ViewerModel

        from recap.gui.lightview import ImageTray
        from recap.gui.method_settings import SettingsTab
        from recap.gui.steps import ImagePage, MasksStep, ResultsPage, SettingsStep

        self.setWindowTitle(TITLE)
        self.home = None  # the main menu (recap.gui.home), when the app runs with one
        self.viewer = viewer if viewer is not None else ViewerModel(title=TITLE)
        self.asker = C.Asker(self)
        self._split_by_hand = False  # the person has dragged the divider between image and side panel
        self.page_windows: list = []
        self.method_windows: dict = {}  # method id -> MethodWindow
        self.analysis_windows: dict = {}  # (module, analysis) -> AnalysisWindow
        self.compare_windows: list = []
        self.guided = GuidedPage(self.viewer)
        self.images = RecapPanel(self.viewer, guided=self.guided)  # the image list: shown on Home
        self.images.confirm_leave = self.confirm_leave
        self.images.on_say.append(self._show_message)
        self.images.toast_on = self._toast_window
        self.images.on_ran.append(self._ran)
        self.method_box = QComboBox()  # (step 3 shows it)
        self.method_box.setToolTip("The method that finds and calls the nuclei. Each keeps its own results; one "
                                   "that does not fit this image's stains is greyed out.")  # fmt: skip
        self.method_box.activated.connect(self._method_chosen)
        self.methods_menu, self.analyses_menu = QMenu(self), QMenu(self)
        for menu, fill in ((self.methods_menu, self.fill_methods_menu), (self.analyses_menu, self.fill_analyses_menu)):
            menu.setToolTipsVisible(True)
            menu.aboutToShow.connect(fill)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        l_lay = QVBoxLayout(left)
        l_lay.setContentsMargins(0, 0, 0, 0)
        l_lay.addLayout(self._top_bar())
        self.tray = ImageTray()  # images opened side by side; hidden until there are two
        self.tray.activated.connect(self._goto)
        self.tray.compare.connect(self.show_compare)
        self.images.tray = self.tray
        l_lay.addWidget(self.tray)
        self.canvas = canvas
        if canvas is not None:
            l_lay.addWidget(canvas, 1)
        else:
            l_lay.addStretch(1)
        self.view = ViewBar(self)
        self.legend = self.view.legend
        self.view_bar = sideways(self.view)  # (large text on a small screen: it scrolls, the window stays in)
        l_lay.addWidget(self.view_bar)
        split.addWidget(left)

        right = QWidget()
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(6, 0, 6, 4)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setUsesScrollButtons(False)
        self.tabs.tabBar().setExpanding(True)
        self.outlines = OutlinesTab(self)
        self.raw = ChannelPage(self.viewer, "raw", plain=True)  # each channel: on / off, colour, brightness
        self.settings = SettingsTab(self.guided, self.viewer)  # (recap's own settings, or a module method's)
        self.settings.method_page.saved.connect(self.images._settings_saved)
        self.guided.preview_changed.connect(self._apply_tab)
        for page in (self.guided, self.settings.method_page):
            page.edited.connect(lambda: self.settings_step.refresh(self.open_row()))
        self.image_page = ImagePage(self)
        self.channels_page = QWidget()  # step 2: the image's channels as they are, and naming them
        c_lay = QVBoxLayout(self.channels_page)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.addWidget(self.raw, 1)
        set_channels = QPushButton("Set channels...")
        set_channels.setToolTip("Say which channel holds DAPI, ICP8 and the other stains (for this image, its batch "
                                "or every image)")  # fmt: skip
        set_channels.clicked.connect(lambda: self.for_open(self.images.set_channels))
        self.channels_ok_btn = QPushButton("Confirm channels")
        self.channels_ok_btn.setToolTip("Each stain is in the channel named for it: the settings open next")
        self.channels_ok_btn.clicked.connect(self.confirm_channels)
        c_lay.addLayout(footer(set_channels, submit=self.channels_ok_btn))
        self.settings_step = SettingsStep(self, self.settings)
        self.masks_step = MasksStep(self, self.settings_step, self.outlines)  # step 3: nuclei, then VRC and marker
        self.guided.edited.connect(self.outlines._count_timer.start)  # (the counts follow the ICP8 call's settings)
        self.results = self.statistics = ResultsPage(self)
        pages = (self.image_page, self.channels_page, self.masks_step, self.results)
        for w, key in zip(pages, TABS, strict=True):
            self.tabs.addTab(scrolling(w), f"{TABS.index(key) + 1} {workflow.LABELS[key]}")
        self._tab = 0
        self.tabs.currentChanged.connect(self._tab_changed)
        r_lay.addWidget(self.tabs, 1)
        self.msg = QLabel("")  # the latest message, on one line (all of them: Menu > Messages)
        self.msg.setObjectName("status")
        self.msg.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        r_lay.addWidget(self.msg)
        rows = (
            self.guided.scroll.widget().sizeHint().width() + self.guided.scroll.verticalScrollBar().sizeHint().width()
        )
        right.setMinimumWidth(380)
        self._side_width = min(max(460, rows + 40), 600)  # its width when the screen allows
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setCollapsible(0, False)
        split.setCollapsible(1, False)
        self.split = split
        split.splitterMoved.connect(lambda *_: setattr(self, "_split_by_hand", True))
        self.setCentralWidget(split)
        self.setStyleSheet(STYLE)
        # the five step tabs must fit the side panel (a system's own tab style can be much wider than
        # the text: Windows; the style above makes them the same everywhere)
        tabs = self.tabs.tabBar().sizeHint().width() + 24
        self._side_width = min(max(self._side_width, tabs), 640)
        for k in range(len(TABS)):
            QShortcut(QKeySequence(f"Ctrl+{k + 1}"), self, activated=lambda k=k: self.show_tab(TABS[k]))
        QShortcut(QKeySequence.StandardKey.Undo, self, activated=self.undo)

        C.STATE.on_open.append(self.image_opened)
        C.STATE.on_changed.append(self.fill_images)
        C.STATE.on_workspace.append(self._workspace_changed)
        C.STATE.on_workspace.append(lambda ws: self.fill_images())
        C.STATE.on_workspace.append(lambda ws: self.fill_methods())
        C.STATE.on_open.append(lambda sha: self.fill_methods())
        C.STATE.on_changed.append(self.fill_methods)  # (modules added, removed, chosen)
        C.STATE.on_changed.append(self.update_steps)
        C.STATE.on_workspace.append(lambda ws: self.update_steps())
        self.viewer.mouse_drag_callbacks.append(self._mouse)
        self.viewer.layers.events.inserted.connect(self._layer_added)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)  # (arrow keys move the image: eventFilter)
        self.update_steps()
        self._tab_changed(0)

    def setStyleSheet(self, sheet: str) -> None:  # noqa: N802 (Qt name)
        """napari's theme (set by open_window) with recap's few rules after it."""
        super().setStyleSheet(sheet if sheet.endswith(STYLE) else sheet + STYLE)

    def resizeEvent(self, event):  # noqa: N802 (Qt name)
        """The side panel keeps its width and the image takes the rest, until the person drags the
        divider (from the first showing on: only then does the window have a width to share out)."""
        super().resizeEvent(event)
        if not self._split_by_hand:
            self.fit_side_panel()

    def showEvent(self, event):  # noqa: N802 (Qt name)
        super().showEvent(event)
        if not self._split_by_hand:
            self.fit_side_panel()
            QTimer.singleShot(0, lambda: self._split_by_hand or self.fit_side_panel())

    # ---- top bar: Home, the open image, one menu -----------------------------------------------------
    def _top_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(4, 4, 4, 2)
        home = QPushButton("Home")
        home.setToolTip("The workspace and its images: open another image from there")
        home.clicked.connect(self.show_home)
        row.addWidget(home)
        self.home_btn = home
        self.image_label = QLabel("")  # the open image
        self.image_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.image_label, 1)
        self.stains_label = self.image_label  # (one label says both)
        menu_btn = QToolButton()
        menu_btn.setText("Menu")
        menu_btn.setToolTip("Compare images, methods, analyses, modules, notebooks, the assistant, messages")
        menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(menu_btn)
        menu.setToolTipsVisible(True)
        compare = menu.addAction("Compare open images", lambda: self.show_compare())
        compare.setToolTip("The images opened side by side (Home: right-click images > Add to the open images)")
        menu.addSeparator()
        self.methods_menu.setTitle("Methods")
        self.analyses_menu.setTitle("Analyses")
        menu.addMenu(self.methods_menu)
        menu.addMenu(self.analyses_menu)
        menu.addAction("Modules...", self.show_modules).setToolTip(
            "The modules this workspace segments and analyses with"
        )
        notebooks = menu.addMenu("Notebooks")
        notebooks.addAction("Results notebook", lambda: self.images.open_notebook("analysis"))
        notebooks.addAction("Measure notebook", lambda: self.images.open_notebook("measure"))
        notebooks.addAction("All the workspace's notebooks", lambda: self.images.open_notebook(None))
        notebooks.addAction("Edit or write a notebook...", self.new_notebook)
        menu.addAction("Assistant", self.show_assistant).setToolTip(
            "Ask an AI about this workspace: opens the assistant chosen in AI setup (Claude Desktop, OpenCode, "
            "Claude Code or recap's own chat)"
        )
        menu.addAction("AI setup...", self.show_connect).setToolTip(
            "Which assistant the Assistant button opens, adding recap to it, the AI of recap's own chat, and what "
            "an AI may see"
        )
        menu.addAction("Phone link (lablink)...", lambda: self.for_open(self.images.metadata_from_phone)).setToolTip(
            "Metadata for the open image from the lablink phone app: scan the QR code, check what arrived, accept"
        )
        menu.addSeparator()
        menu.addAction("Messages", self.show_history).setToolTip("Every message of this session, with its time")
        menu.addAction("Logs folder", self.open_logs).setToolTip(
            "Open the folder of recap's log files (recap.log, the StarDist helper's log)"
        )
        menu_btn.setMenu(menu)
        self.tools_menu = menu
        row.addWidget(menu_btn)
        return row

    def fill_methods(self) -> None:
        """The methods to choose from in step 3 (every pipeline of the workspace's modules)."""
        from recap.modules.manager import ModuleManager

        ws = C.STATE.workspace
        self.method_box.blockSignals(True)
        self.method_box.clear()
        if ws is not None:
            try:
                mm = ModuleManager(ws.root)
                active = mm.shown()
                fits = mm.fits(ws, C.STATE.sha) if C.STATE.sha else {"stains": [], "methods": {}}
                for m in mm.methods():
                    self.method_box.addItem(m.id, m.id)
                    i, why = self.method_box.count() - 1, fits["methods"].get(m.id)
                    tip = f"{m.title} (stains: {', '.join(m.stains) or 'any'})"
                    tip += f". Not for this image: {why}" if why else ""
                    self.method_box.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
                    self.method_box.model().item(i).setEnabled(not why or m.id == active)
                self.method_box.setCurrentIndex(max(self.method_box.findData(active), 0))
            except RecapError as e:
                self.method_box.addItem("(modules: see Modules)", None)
                self.method_box.setToolTip(str(e))
        self.method_box.blockSignals(False)

    def _method_chosen(self, index: int) -> None:
        self.use_method(self.method_box.itemData(index))

    def use_method(self, method: str | None) -> bool:
        """Make a counting method the one this window shows. False if it stayed as it was."""
        from recap.modules.manager import ModuleManager

        ws = C.STATE.workspace
        if ws is None or method is None:
            return False
        if method == ws.active_method():
            return True
        if not self.confirm_leave():  # (unsaved counts, outlines or settings of the other method)
            self.fill_methods()
            return False
        try:
            ModuleManager(ws.root).show(method)  # (the view only: the workspace's default stays)
        except RecapError as e:
            self.images.say(str(e))
            self.fill_methods()
            return False
        self.images.say(f"Method: {method}.")
        C.STATE.changed()
        if C.STATE.sha:
            self.images.open_image(C.STATE.sha, keep_view=True)  # (its outlines)
        return True

    def show_home(self):
        """The main menu (made on first use when the window runs without one, as in tests)."""
        if self.home is None:
            from .home import HomeWindow

            self.home = HomeWindow(self)
            self.home.setStyleSheet(self.styleSheet())
            self.home.setWindowIcon(self.windowIcon())
        messages.show(self.home)
        return self.home

    def _workspace_changed(self, ws) -> None:
        """Another workspace: its methods' and analyses' windows go."""
        for w in [*self.method_windows.values(), *self.analysis_windows.values(), *self.compare_windows]:
            w.close()
        self.method_windows, self.analysis_windows, self.compare_windows = {}, {}, []
        self.setWindowTitle(TITLE + (f": {ws.root.name}" if ws is not None else ""))

    # ---- the steps of working on the open image (recap.workflow) -----------------------------------
    def for_open(self, action) -> None:
        """Run an image-list action (Set channels, Set metadata) on the open image."""
        if C.STATE.sha is None:
            return self.say("Open an image first.")
        self.images.only = [C.STATE.sha]
        try:
            action()
        finally:
            self.images.only = None

    _for_open = for_open

    def open_row(self) -> dict | None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return None
        return next((r for r in ws.status() if r["sha256"] == sha), None)

    def update_steps(self) -> None:
        """Each tab says its step and whether it is done (✓); a step that waits for the one before it
        is locked (greyed, with the reason as its tooltip)."""
        row = self.open_row()
        found = workflow.steps(row)
        self.steps = {s.key: s for s in found}
        self.next_step = workflow.next_step(found)
        for s in found:
            i = TABS.index(s.key)
            self.tabs.setTabText(i, s.label)
            self.tabs.setTabToolTip(i, ("Locked: " if s.state == "locked" else "") + s.hint)
            self.tabs.setTabEnabled(i, s.state != "locked")
        ok = self.steps["channels"].state == "done"
        self.channels_ok_btn.setEnabled(row is not None)
        self.channels_ok_btn.setText("Next" if ok else "Confirm channels")
        self.image_page.refresh(row)
        self.settings_step.refresh(row)
        self.masks_step.refresh(row)
        self.outlines.show_review()
        if self.current_tab() == "results":
            self.results.refresh()
        if not self.tabs.isTabEnabled(self.tabs.currentIndex()):  # (this image is not that far yet)
            self.show_tab(self.next_step.key if self.next_step is not None else "image")
        self.fill_images()

    def confirm_channels(self) -> None:
        """Submit step 2 (once): the stains are where the settings say. Then on to the settings."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return self.say("Open an image first.")
        if self.steps["channels"].state != "done":
            name = C.counter_name(self)
            if name is None:
                return
            ws.confirm_channels([sha], by=name)
            C.STATE.changed()
            self.say("Channels confirmed.")
        self.show_tab("masks")

    def locked(self, tab: str) -> str | None:
        """Why a page cannot be opened yet for the open image (None: it can)."""
        i = TABS.index(tab)
        return None if self.tabs.isTabEnabled(i) else self.tabs.tabToolTip(i)

    def go_next(self) -> None:
        if self.next_step is not None:
            self.show_tab(self.next_step.key)

    def show_tab(self, name: str) -> None:
        """Go to a step's page, unless it is locked (then say why)."""
        sub = "nuclei" if name == "settings" else None  # (before 5.16 the settings were a step of their own)
        name = workflow.ALIASES.get(name, name)
        i = TABS.index(name)
        if not self.tabs.isTabEnabled(i):
            return self.say(self.tabs.tabToolTip(i))
        self.tabs.setCurrentIndex(i)
        if sub:
            self.masks_step.show_sub(sub)

    def _ran(self, done: bool) -> None:
        """A run ended (done: the open image has new masks): on to checking them."""
        if done and C.STATE.sha and self.settings.current is self.guided:
            self.guided.load(C.STATE.sha, force=True)  # its settings as run: the masks are shown, not a preview
            self.guided.refresh()
        self.settings_step.refresh(self.open_row())
        self.masks_step.refresh(self.open_row())
        if done:
            self.say("Run: check the nuclei, correct them if needed, then accept them.")

    def _toast_window(self):
        """Where a message's toast appears: the window the person is in (this one, or Home)."""
        from qtpy.QtWidgets import QApplication

        active = QApplication.activeWindow()
        if active is not None and active in (self, self.home):
            return active
        return self if self.isVisible() else self.images

    def _show_message(self, text: str) -> None:
        self.msg.setText(" ".join(text.split()))
        self.msg.setToolTip(text)

    # ---- methods and analyses, each in a window of its own ------------------------------------------
    def _fits(self) -> dict:
        from recap.modules.manager import ModuleManager

        ws = C.STATE.workspace
        if ws is None:
            raise RecapError("Open a workspace first.")
        mm = ModuleManager(ws.root)
        fits = mm.fits(ws, C.STATE.sha) if C.STATE.sha else {"stains": [], "methods": {}, "analyses": {}}
        return {"mm": mm, **fits}

    def fill_methods_menu(self) -> None:
        """Every counting method; those the open image's stains do not fit are greyed, with the reason."""
        menu = self.methods_menu
        menu.clear()
        try:
            f = self._fits()
            methods, active = f["mm"].methods(), f["mm"].shown()
        except RecapError as e:
            menu.addAction(str(e)).setEnabled(False)
            return
        name = self.image_name()
        menu.addSection(f"For {name}" if C.STATE.sha else "Methods")
        for m in methods:
            why = f["methods"].get(m.id)
            a = menu.addAction(m.id + ("   (shown)" if m.id == active else ""), lambda k=m.id: self.show_method(k))
            tip = f"{m.title} (stains: {', '.join(m.stains) or 'any'}). Opens in a window of its own."
            a.setToolTip(tip + (f"\nNot for this image: {why}" if why else ""))
            a.setEnabled(not why)
            a.setData(m.id)
        menu.addSeparator()
        a = menu.addAction("Add or remove methods (Modules)...", self.show_modules)
        a.setToolTip("Counting methods come from modules: add, update or remove them")

    def fill_analyses_menu(self) -> None:
        """Every analysis; those the open image's stains do not fit are greyed, with the reason."""
        from recap import notebook_data as nd

        menu = self.analyses_menu
        menu.clear()
        try:
            f = self._fits()
            found = nd.analyses(C.STATE.workspace)
        except RecapError as e:
            menu.addAction(str(e)).setEnabled(False)
            return
        found.sort(key=lambda a: (a["module"] != "quantify", a["module"], a["analysis"]))
        module = None
        for a in found:
            if a["module"] != module:
                module = a["module"]
                menu.addSection(module)
            key = (a["module"], a["analysis"])
            why = f["analyses"].get(key)
            act = menu.addAction(a["analysis"].replace("_", " "), lambda k=key: self.show_analysis(*k))
            act.setToolTip((a.get("description") or "") + " Opens in a window of its own."
                           + (f"\nNot for this image with its usual options: {why}" if why else ""))  # fmt: skip
            act.setData(key)
            if why:  # (still opens: another channel can be chosen in its options)
                f_ = act.font()
                f_.setItalic(True)
                act.setFont(f_)
        if not found:
            menu.addAction("No analyses: add a module (Menu > Modules)").setEnabled(False)

    def show_method(self, method: str | None = None, tab: str | None = None):
        """A method's window (default: the method this window shows): About, Settings, Training."""
        from .method_window import MethodWindow

        ws = C.STATE.workspace
        if ws is None:
            return self.images.say("Open a workspace first.")
        method = method or ws.active_method()
        w = self.method_windows.get(method)
        if w is None:
            w = self.method_windows[method] = MethodWindow(self, method)
        if tab is not None:
            w.tabs.setCurrentIndex(MethodWindow.TABS.index(tab))
        messages.show(w)
        return w

    def show_analysis(self, module: str, analysis: str):
        """An analysis in a window of its own; it measures the image in the active view."""
        from .results import AnalysisWindow

        key = (module, analysis)
        w = self.analysis_windows.get(key)
        if w is None:
            w = self.analysis_windows[key] = AnalysisWindow(self, module, analysis)
        messages.show(w)
        self._apply_tab()  # (its overlay shows whichever tab is open)
        return w

    def analysis_open(self) -> bool:
        return any(w.isVisible() for w in self.analysis_windows.values())

    def show_compare(self, shas: list[str] | None = None):
        """The open images (or the given ones) side by side, in a window of their own."""
        from .lightview import CompareWindow

        shas = list(shas or self.tray.shas())
        if len(shas) < 2:
            return self.images.say(
                "Open at least two images to compare them (Home: right-click > Add to the open images)."
            )
        w = CompareWindow(self, shas[:9])
        if len(shas) > 9:
            self.images.say("Comparing the first 9 images (select fewer in the open images to choose).")
        self.compare_windows = [c for c in self.compare_windows if c.isVisible()] + [w]
        messages.show(w)
        return w

    def closeEvent(self, event):  # noqa: N802 (Qt name)
        """Closing asks about unsaved mask corrections and settings."""
        if not self.confirm_leave():
            event.ignore()
            return
        for w in [*self.page_windows, *self.method_windows.values(), *self.analysis_windows.values(),
                  *self.compare_windows]:  # fmt: skip
            w.close()
        if self.home is None:  # (with the main menu open, recap goes on: the notebooks stay)
            from recap import notebook

            notebook.stop_all()  # (the notebook servers this window started)
        else:
            messages.show(self.home)
        super().closeEvent(event)

    def show_jobs(self):
        """Training of the method this window shows: in that method's own window."""
        return self.show_method(tab="Training")

    def show_modules(self):
        """The Modules window (recap.gui.modules_window)."""
        from .modules_window import ModulesWindow

        if getattr(self, "_modules", None) is None:
            self._modules = ModulesWindow(self)
        self._modules.refresh()
        messages.show(self._modules)
        messages.bring_blocking_dialog_forward()
        return self._modules

    def show_assistant(self):
        """The Assistant button: open the assistant the person chose (recap.ai.launch). An app that
        recap was not added to yet: AI setup, where one button adds it."""
        from recap.ai import launch

        name = launch.chosen()
        if name == "recap":
            return self.show_chat()
        if not launch.is_added(name):
            d = self.show_connect()
            d.apps.refresh(f"Add recap to {launch.ASSISTANTS[name]} first (one step), or choose another assistant.")
            return d
        ws = C.STATE.workspace
        try:
            self.say(launch.open_app(name, ws.root if ws is not None else None))
        except RecapError as e:
            d = self.show_connect()
            d.apps.refresh(str(e))
            return d
        return None

    def show_chat(self):
        """recap's own chat window (recap.gui.assistant)."""
        from .assistant import AssistantWindow

        if getattr(self, "_assistant", None) is None:
            self._assistant = AssistantWindow(self)
        messages.show(self._assistant)
        messages.bring_blocking_dialog_forward()  # (a question still waiting would grey it out)
        return self._assistant

    def open_logs(self) -> None:
        """The folder of recap's logs, in the file manager."""
        from qtpy.QtCore import QUrl
        from qtpy.QtGui import QDesktopServices

        from recap.logs import log_dir

        log_dir().mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir())))

    def show_connect(self):
        """AI setup (recap.gui.connect): the assistant, the AI of recap's own chat, its tools."""
        from .connect import ConnectDialog

        def changed():  # (the AI or its tools changed: the chat's next message starts with them)
            if getattr(self, "_assistant", None) is not None:
                self._assistant.session = None
                self._assistant.show_status()

        self._connect = ConnectDialog(self, changed, open_chat=self.show_chat)
        messages.show(self._connect)
        return self._connect

    def image_name(self) -> str:
        row = self.open_row()
        return row["name"] if row else ""

    def fill_images(self, *_) -> None:
        """The open image's name, its stains, and the step it is at."""
        row = self.open_row()
        if row is None:
            self.image_label.setText("<span style='color:gray'>No image open: choose one on Home.</span>")
            self.image_label.setToolTip("")
            return
        about = [row.get("stains") or "stains not named", workflow.progress(row)]
        self.image_label.setText(f"<b>{row['name']}</b> &nbsp;<span style='color:gray'>{' · '.join(about)}</span>")
        meta = "\n".join(f"{k.replace('_', ' ')}: {v}" for k, v in (row.get("metadata") or {}).items())
        self.image_label.setToolTip(f"{row['path']}\n{meta}".strip())

    def _goto(self, sha: str | None) -> None:
        if sha and sha != C.STATE.sha:
            self.images.open_image(sha)
        self.fill_images()

    # ---- an image opened (by any route) ------------------------------------------------------------
    def channel_layers(self):
        skip = {*PREVIEW_LAYERS, "recovered (DAPI + ICP8)"}
        return [ly for ly in self.viewer.layers
                if ly.__class__.__name__ == "Image" and ly.name not in skip and not _page_layer(ly.name)]  # fmt: skip

    def image_opened(self, sha: str) -> None:
        for layer in self.viewer.layers:
            if _is_mask(layer.name):
                layer.mode = "pan_zoom"
        self.view.image_opened()
        self.style_masks()
        self.outlines.image_opened(sha)
        self.raw.image_opened(sha)
        if C.STATE.workspace is not None:
            C.remember_image(C.STATE.workspace.root, sha)
        self.settings.load(sha, force=True)  # (its settings; the preview only once something is changed)
        self.update_steps()
        nxt = self.next_step.key if self.next_step is not None else "results"
        self.show_tab("image" if nxt == "channels" else nxt)  # where the work is (a new image: from the start)
        self._apply_tab()
        if self.home is not None and not self.isVisible():  # (opened from Home: the image window comes up)
            fit_to_screen(self)
            messages.show(self)
        QTimer.singleShot(0, self.keep_on_screen)  # (after the new layers and labels have their sizes)
        self._warm_model()

    def _warm_model(self) -> None:
        """Start the segmentation helper while the person looks at the image, so the first preview or
        run does not wait for it (loading the model takes up to a minute the first time)."""
        if getattr(self, "_warmed", False):
            return
        self._warmed = True
        from recap.stardist_worker import worker

        try:
            w = worker("stardist")
        except RecapError:
            w = None
        if w is not None:
            C.run_in_background(lambda: w.call("versions"), lambda _r: None, lambda _e: None)

    def _channels_changed(self, sha: str) -> None:
        """The image's channels were saved differently: show its stains again under their new names."""
        if sha == C.STATE.sha:
            self.images.open_image(sha, keep_view=True)
            if self.current_tab() == "masks":
                self.guided.load(sha, force=True)

    def page_window(self, kind: str):
        """The Channels view in a window of its own (it follows the open image)."""
        from recap.gui.channelview import ChannelWindow, canvas_for

        factory = canvas_for if getattr(self, "_qt_viewer", None) is not None else None  # (no OpenGL in tests)
        w = ChannelWindow(kind, factory, self)
        w.width_spin.setValue(self.view.width.value())
        self.page_windows = [p for p in self.page_windows if p.isVisible()] + [w]
        w.show()
        return w

    def set_outline_width(self, w: int) -> None:
        """Every nucleus outline in the window (masks, preview, Raw image objects, Masks tab)."""
        for layer in self.viewer.layers:
            if layer.__class__.__name__ == "Labels" and layer.contour > 0:
                layer.contour = w
        self.raw.width = w

    def _layer_added(self, event) -> None:
        layer = event.value
        over_the_image(layer)
        if layer.__class__.__name__ == "Labels" and layer.contour > 0:
            layer.contour = self.view.width.value()

    def style_masks(self) -> None:
        """The nucleus mask and the VRC mask as the View bar says: filled (see-through, so the stains
        and the other mask show through) or outlines only (full strength: thin lines must be seen)."""
        for layer in self.viewer.layers:
            which = (
                "nuclei"
                if _is_mask(layer.name) or layer.name.startswith(UNDER_PREFIX)
                else layer.name
                if layer.name in (VRC_LAYER, MARKER_LAYER)
                else None
            )
            if which is None:
                continue
            over_the_image(layer)
            if self.view.is_filled(which):
                layer.contour = 0
                layer.opacity = FILL_OPACITY[which]
            else:
                layer.contour = self.view.width.value()
                layer.opacity = 1.0

    def pan_by_key(self, key, fast: bool = False) -> bool:
        """An arrow key moves the image by the View menu's step (a share of what is visible; Shift:
        three times as far), whether or not panning with the mouse is locked. True if it moved."""
        dy, dx = ARROWS.get(key, (0, 0))
        if not (dy or dx) or C.STATE.sha is None:
            return False
        cam = camera(self.viewer)
        zoom = max(float(getattr(cam, "zoom", 1.0) or 1.0), 1e-6)
        canvas = getattr(self, "canvas", None)
        w, h = (canvas.width(), canvas.height()) if canvas is not None else (800, 600)
        k = self.view.key_step * (3 if fast else 1)
        c = list(cam.center)
        c[-2] += dy * k * h / zoom
        c[-1] += dx * k * w / zoom
        cam.center = tuple(c)
        return True

    def eventFilter(self, obj, event):  # noqa: N802 (Qt name)
        """Arrow keys move the image while this window is in front, except in a field that uses
        them itself (text, numbers, lists, sliders, menus)."""
        if event.type() == QEvent.Type.KeyPress and event.key() in ARROWS:
            from qtpy.QtWidgets import QApplication

            mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            plain = mods in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier)
            focus = QApplication.focusWidget()
            if (
                plain
                and QApplication.activeWindow() is self
                and QApplication.activePopupWidget() is None
                and not isinstance(focus, KEYS_OWN)
                and self.current_tab() != "channels"
                and self.pan_by_key(event.key(), fast=mods == Qt.KeyboardModifier.ShiftModifier)
            ):
                return True
        return super().eventFilter(obj, event)

    def keep_on_screen(self) -> None:
        """A window that has grown past the screen (new content, a long name) is brought back inside it."""
        screen = self.screen() if hasattr(self, "screen") else None
        if screen is None or self.isMaximized() or self.isFullScreen():
            return
        avail = screen.availableGeometry()
        w, h = min(self.width(), avail.width()), min(self.height(), avail.height())
        if (w, h) != (self.width(), self.height()):
            self.resize(max(w, self.minimumSizeHint().width()), max(h, self.minimumSizeHint().height()))
            self.move(max(avail.x(), min(self.x(), avail.right() - self.width())),
                      max(avail.y(), min(self.y(), avail.bottom() - self.height())))  # fmt: skip

    def unsaved_work(self, tabs=("masks", "settings")) -> list[tuple[str, str]]:
        """(tab, what) for each tab in tabs with unsaved work."""
        work = [
            ("masks", "mask corrections", self.outlines.unsaved()),
            ("settings", "settings", bool(self.settings.unsaved())),
        ]
        return [(tab, what) for tab, what, on in work if on and tab in tabs]

    def confirm_leave(self, parent=None, tabs=("masks", "settings")) -> bool:
        """Before another image, workspace or step (tabs: whose work counts), or closing: unsaved mask
        corrections or settings? Save them, discard them or stay. True: go on."""
        work = self.unsaved_work(tabs)
        if not work:
            return True
        what = " and ".join(w for _, w in work)
        answer = C.ask_unsaved(parent or self, f"This image has unsaved {what}.")
        if answer == "cancel":
            return False
        for tab, _ in work:
            if answer != "save":
                (self.outlines if tab == "masks" else self.settings).discard()
            elif not (self.outlines.save(approve=False) if tab == "masks" else self.settings.save_default()):
                return False  # (not saved: stay)
        return True

    # ---- tabs --------------------------------------------------------------------------------------
    def current_tab(self) -> str:
        return TABS[self.tabs.currentIndex()]

    def _tab_changed(self, index: int) -> None:
        back = not self.tabs.isTabEnabled(index)  # (a locked step, reached some other way than a click)
        if back or (index != self._tab and not self.confirm_leave(self, tabs=(TABS[self._tab],))):
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(self._tab)
            self.tabs.blockSignals(False)
            return
        self._tab = index
        if TABS[index] == "results":
            self.results.refresh()
        if TABS[index] == "masks" and C.STATE.sha:
            self.settings.load(C.STATE.sha)
            self.settings.schedule()
            self.settings_step.refresh(self.open_row())
            self.masks_step.refresh(self.open_row())
        self._apply_tab()
        QTimer.singleShot(0, self.keep_on_screen)

    def fit_side_panel(self) -> None:
        """Give the side panel its width (no sideways scrolling of the settings) if the image keeps 500 px."""
        total = max(sum(self.split.sizes()), self.width() - self.split.handleWidth())
        side = min(self._side_width, max(380, total - 500))
        self.split.setSizes([total - side, side])

    def _apply_tab(self) -> None:
        """Only the current step's layers are visible."""
        tab = self.current_tab()
        self.view.show_for(tab)
        self.raw.show(tab == "channels")
        # the preview of settings that change the nuclei (sub-step A), until they are run
        preview = tab == "masks" and self.masks_step.sub == "nuclei" and self.settings.showing_preview()
        saved = False
        for layer in self.viewer.layers:
            name = layer.name
            if _page_layer(name):
                continue  # (the Channels page's own)
            if layer in self.channel_layers():
                layer.visible = tab != "channels" and self.view.checked(name)
            elif _is_mask(name) or name.startswith(UNDER_PREFIX):
                layer.visible = saved or (not preview and tab in EXTRAS["nuclei"] and self.view.on("nuclei"))
            elif name == VRC_LAYER:
                layer.visible = saved or (not preview and tab in EXTRAS["VRC"] and self.view.on("VRC"))
            elif name in (PREVIEW_LAYERS[0], PREVIEW_LAYERS[1], PREVIEW_VRC):
                layer.visible = preview
            elif name == PREVIEW_LAYERS[2]:
                layer.visible = preview and self.view.on(name)
            elif name in EXTRAS:
                layer.visible = tab in EXTRAS[name] and self.view.on(name)
            elif name.startswith(MEASURE_PREFIX):
                layer.visible = self.analysis_open()
            elif name == MARK_LAYER:
                layer.visible = tab == "masks"
            elif name != DRAW_LAYER:
                layer.visible = False  # (anything else a view brought along)
        self.legend.setText(self.legend_for(tab))
        self.drawing_tool_changed()

    def legend_for(self, tab: str) -> str:
        """What the colours on the image mean, on this page."""
        if tab not in ("masks", "results"):
            return ""
        return "  ".join(
            (
                swatch(VRC_NEG, "ICP8- (ICP8 free)"),
                swatch(VRC_POS, "ICP8+ (infected)"),
                swatch(VRC_COLOUR, "VRC (active replication)"),
                *((swatch(MARKER_COLOUR, "marker mask"),) if MARKER_LAYER in self.viewer.layers else ()),
            )
        )

    def drawing_tool_changed(self) -> None:
        """Dragging pans the image, except while drawing or splitting; the lock stops panning and
        zooming altogether (clicks still draw)."""
        if hasattr(self, "outlines"):
            cam = camera(self.viewer)
            locked = self.view.locked
            cam.mouse_pan = not locked and not (self.current_tab() == "masks" and self.outlines.drags())
            cam.mouse_zoom = not locked

    def undo(self) -> None:
        if self.current_tab() == "masks":
            self.outlines.undo()

    def say(self, text: str) -> None:
        self.images.say(text)

    def show_history(self) -> None:
        from .dialogs import text_dialog

        lines = [f"{when}  {kind:<8} {text}" for when, text, kind in C.STATE.history] or ["(no messages yet)"]
        text_dialog(self, "recap: messages", "\n".join(lines))

    def new_notebook(self) -> None:
        """A marimo notebook of your own in the workspace's notebooks/ folder (from the starter)."""
        from qtpy.QtWidgets import QInputDialog

        from recap import notebook

        ws = C.STATE.workspace
        if ws is None:
            return
        have = [n for n in notebook.available(ws.root) if n not in notebook.TEMPLATES]
        name, ok = QInputDialog.getItem(self, "recap: your notebook", "Name (a new name starts from a template):",
                                        have or ["my-analysis"], 0, True)  # fmt: skip
        if ok and name.strip():
            from .results import open_notebook_edit

            open_notebook_edit(self, name.strip())

    # ---- mouse on the image --------------------------------------------------------------------------
    def _mouse(self, viewer, event):
        if self.current_tab() != "masks" or C.STATE.sha is None:
            return
        if self.masks_step.sub == "nuclei" and self.settings.showing_preview() and self.outlines.edit is not None:
            return self.say("This is the preview of changed settings: Run, or Undo changes, before correcting by hand.")
        start = np.asarray(event.position[-2:], float)
        path, moved = [start], False
        drawing = self.outlines.drags()
        zoom = max(getattr(camera(viewer), "zoom", 1.0), 0.05)
        right = event.button == 2
        shift = "shift" in _mods(event)
        yield
        while event.type == "mouse_move":
            p = np.asarray(event.position[-2:], float)
            if np.hypot(*(p - start)) * zoom > 4:  # more than about 4 screen pixels: a drag
                moved = True
            if drawing and np.hypot(*(p - path[-1])) * zoom >= 1.5:  # (a point every 1.5 screen pixels)
                path.append(p)
                self.outlines.show_path([*path, path[0]] if len(path) > 2 else path)  # closed: a lasso
            yield
        if not right or self.outlines.tool == "vrc":
            self.outlines.finish(start, path, moved, ("Shift",) if shift else (), 2 if right else 1)


# =============================================================================================
def open_window(folder: Path | None):
    """The recap window with napari's canvas (needs a screen and OpenGL), and Home in front of it."""
    from napari.components import ViewerModel
    from napari.qt import QtViewer, get_qapp, get_stylesheet

    app = get_qapp()
    from recap.gui.app import set_identity

    set_identity(app)
    viewer = ViewerModel(title=TITLE)
    qt_viewer = QtViewer(viewer, show_welcome_screen=False)
    win = RecapWindow(viewer, qt_viewer.canvas.native)
    win._qt_viewer = qt_viewer  # keep it alive
    win.setStyleSheet(get_stylesheet("dark"))
    win.setWindowIcon(app.windowIcon())
    win.show_home()  # the workspace and its images first; an image opened there brings this window up
    return app, win


def fit_to_screen(win, width: int = 1500, height: int = 950) -> None:
    """Size the window for its screen: 1500 x 950, or smaller on a smaller screen (a laptop at 125-150%
    display scaling has about 1280 x 720 to offer); maximized when even that is too tight. The side
    panel gets its width when the window is first shown (RecapWindow.showEvent)."""
    screen = win.screen() if hasattr(win, "screen") else None
    avail = screen.availableGeometry() if screen is not None else None
    if avail is None:
        win.resize(width, height)
        return
    w, h = min(width, int(avail.width() * 0.95)), min(height, int(avail.height() * 0.92))
    win.resize(w, h)
    win.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)
    if w < 1100 or h < 650:
        win.showMaximized()


def start(win: RecapWindow, folder: Path | None) -> None:
    """Open the workspace (asking how to make one if needed). Its images are listed on Home; opening
    one there brings the image window up."""
    if folder is not None:
        win.images.open_folder(folder)
    ws = C.STATE.workspace
    if ws is None or not ws.has_settings:
        win.say("Open a folder of images: Open... (or New... to make one a workspace).")
    if win.home is not None:
        win.home.refresh()
