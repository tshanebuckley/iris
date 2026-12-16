"""recap's own window: napari's image canvas without napari's menus, layer list or layer controls,
and one side panel with six tabs.

    Images        the workspace, its images, running recap, batches, adding images (main_panel.py)
    Raw image     every channel, its colour and brightness; thresholding and watershed (channelview.py)
    Masks         the mask over the channels: ICP8+ / ICP8- on or off, outlines or the nuclei only
    Count         click = ICP8-, Shift+click = ICP8+, right-click = remove; totals, undo, save
    Fix outlines  draw a missed nucleus, delete, split with a line, merge two; undo, save
    Settings      Guided mode: the image's settings with a live preview (guided.py)

Each tab shows only its own layers. Under the image: the Show bar (stains, brightness, the lock that
stops panning and zooming, the outline width) and a legend of the current tab's colours.
What the tabs do to the data is in editing.py and explore.py (no Qt).
`recap gui --napari` opens the full napari with recap's panels instead.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from qtpy.QtCore import Qt, QTimer
from qtpy.QtGui import QKeySequence, QShortcut
from qtpy.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages
from recap.gui.channelview import (
    EXCLUDED,
    NEW,
    OBJECTS,
    PAGES,
    VRC_NEG,
    VRC_POS,
    ChannelPage,
    lock_button,
    swatch,
    width_box,
)
from recap.gui.editing import CountEdit, OutlineEdit
from recap.gui.guided import PREVIEW_LAYERS, GuidedPage
from recap.gui.main_panel import RecapPanel
from recap.gui.results import MEASURE_PREFIX

TITLE = "recap"
EXTRAS = {  # layers without a layer list: a checkbox each, shown only in these tabs
    "nuclei": ("images", "outlines", "run", "statistics"),  # the nucleus mask's outlines
    "VRC": ("images", "outlines", "run", "statistics"),  # the VRC mask (filled)
    "excluded nuclei": ("images", "outlines", "run", "statistics"),
    "recovered (DAPI + ICP8)": ("settings",),
    "preview: excluded": ("settings",),
}
# the pages, in the order of the work on one image (recap.workflow); "masks" is a view, not a step
TABS = ("images", "raw", "count", "settings", "run", "outlines", "masks", "statistics")
TAB_LABELS = ("1 Images", "2 Channels", "3 Count", "4 Settings", "5 Run", "6 Adjust masks", "View masks",
              "7 Statistics")  # fmt: skip
STEP_TAB = {
    "images": "images",
    "channels": "raw",
    "count": "count",
    "settings": "settings",
    "run": "run",
    "masks": "outlines",
    "statistics": "statistics",
}  # (workflow step -> its page)
COUNT_LAYER = "count"
DRAW_LAYER = "drawing"
VRC_LAYER = "VRC"  # the VRC mask: each nucleus's VRC, filled
SHOWN_BY_DEFAULT = ("nuclei", "VRC")  # (the other extras start hidden)
MARK_LAYER = "ICP8 marks"  # (Fix outlines: a person's ICP8+ / ICP8- marks)
COLOURS = {0: "deepskyblue", 1: "orange"}  # ICP8-, ICP8+
HELP = {
    "images": "Double-click an image to open it.   Zoom: scroll · Pan: drag",
    "raw": "Every channel of the file · Zoom: scroll · Pan: drag",
    "masks": "The saved mask over the channels · Zoom: scroll · Pan: drag",
    "count": "Click = ICP8- · Shift+click = ICP8+ · Right-click = remove · Ctrl+Z = undo · Zoom: scroll · Pan: drag",
    "outlines": "Choose a tool on the right · Ctrl+Z = undo · Zoom: scroll · Pan: drag (except while drawing)",
    "settings": "Change a setting and the outlines update · ICP8+ magenta, ICP8- cyan · Zoom: scroll · Pan: drag",
    "run": "Count the open image, then look at its masks · Zoom: scroll · Pan: drag",
    "statistics": "The image's numbers from each source it has · Zoom: scroll · Pan: drag",
}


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
    """A one-row strip (top bar, Show bar) that scrolls sideways when the window is narrower."""
    bar = QScrollArea()
    bar.setWidget(widget)
    bar.setWidgetResizable(True)
    bar.setFrameShape(QScrollArea.Shape.NoFrame)
    bar.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    bar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    bar.setFixedHeight(widget.sizeHint().height() + bar.horizontalScrollBar().sizeHint().height() + 6)
    return bar


def scrolling(page: QWidget) -> QScrollArea:
    """A tab page that scrolls (sideways or down) when the side panel is smaller than the page."""
    area = QScrollArea()
    area.setWidget(page)
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    return area


# =============================================================================================
class CountTab(QWidget):
    """Counting by clicking on the image."""

    def __init__(self, win: RecapWindow):
        super().__init__()
        from recap.gui import notify

        notify.set_main_window(self)  # (toasts with no window of their own show here)
        self.win = win
        self.edit = CountEdit()
        lay = QVBoxLayout(self)
        how = QLabel(
            "<b>Click</b> a nucleus: ICP8- (<span style='color:deepskyblue'>blue</span>)<br>"
            "<b>Shift+click</b>: ICP8+ (<span style='color:orange'>orange</span>)<br>"
            "<b>Right-click</b> a point: remove it<br>"
            "recap's outlines are hidden while you count."
        )
        how.setWordWrap(True)
        lay.addWidget(how)
        self.totals = QLabel()
        self.totals.setStyleSheet("font-size: 15px")
        lay.addWidget(self.totals)
        self.name = QLabel()
        lay.addWidget(self.name)
        row = QHBoxLayout()
        for label, fn in (("Undo", self.undo), ("Clear", self.clear), ("Save count", self.save)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.resume = QPushButton("Continue my last count")
        self.resume.clicked.connect(self.continue_last)
        self.resume.hide()
        lay.addWidget(self.resume)
        fiji = QPushButton("Count this image in Fiji instead")
        fiji.setToolTip("Opens the image in Fiji with the Multi-point tool (counter 0 = ICP8-, 1 = ICP8+); "
                        "the count is imported when you press Done counting there")  # fmt: skip
        fiji.clicked.connect(lambda: self.win.images.count_in_fiji(C.STATE.sha))
        lay.addWidget(fiji)
        lay.addStretch()
        self.saved_points: list = []
        self.show_totals()

    @property
    def viewer(self):
        return self.win.viewer

    def image_opened(self, sha: str) -> None:
        from recap.counts import default_counter_name

        self.edit = CountEdit()
        self.saved_points = []
        counts = C.STATE.workspace.counts(sha) if sha else []  # (None: the open image was deleted)
        mine = [c for c in counts if c.counted_by == default_counter_name() and c.points]
        self._last = mine[-1] if mine else None
        self.resume.setVisible(self._last is not None)
        if self._last is not None:
            self.resume.setText(f"Continue my last count ({self._last.nuclei} points, {self._last.counted_at[:10]})")
        self.name.setText(f"Counting as <b>{default_counter_name()}</b> (change: Images > More > Your name)")
        self.redraw()

    def unsaved(self) -> bool:
        return self.edit.points != self.saved_points

    def click(self, y: float, x: float, shift: bool = False, right: bool = False) -> None:
        if C.STATE.sha is None:
            return
        if right:
            radius = 12 / max(getattr(camera(self.viewer), "zoom", 1.0), 0.05)  # about 12 screen pixels
            if not self.edit.remove_near(y, x, max(radius, 3)):
                return self.win.say("No point there to remove.")
        else:
            self.edit.add(y, x, 1 if shift else 0)
        self.redraw()

    def undo(self) -> None:
        if self.edit.undo():
            self.redraw()

    def clear(self) -> None:
        if self.edit.points and messages.question(self, "recap", "Remove all points of this count?") \
                == QMessageBox.StandardButton.Yes:  # fmt: skip
            self.edit.add(0, 0, 0)  # (so Undo brings them back)
            self.edit.points = []
            self.redraw()

    def discard(self) -> None:
        """Back to the saved points (none if this image's count was not saved here)."""
        self.edit = CountEdit(list(self.saved_points))
        self.redraw()

    def continue_last(self) -> None:
        if self._last is not None:
            self.edit = CountEdit([(y, x, c) for x, y, c in self._last.points])
            self.saved_points = list(self.edit.points)
            self.resume.hide()
            self.redraw()

    def save(self) -> bool:
        """Save the count; False if nothing was saved."""
        from recap.counting import save_count

        if C.STATE.sha is None or not self.edit.points:
            self.win.say("Nothing to save: click the nuclei first.")
            return False
        name = C.counter_name(self)
        if name is None:
            return False
        mc = save_count(C.STATE.workspace, C.STATE.sha, self.edit.for_saving(), name, "recap")
        self.saved_points = list(self.edit.points)
        C.STATE.changed()
        self.win.say(f"Count saved: {mc.nuclei} nuclei, {mc.icp8_pos} ICP8+, by {mc.counted_by}.")
        return True

    def show_totals(self) -> None:
        neg, pos = self.edit.totals
        self.totals.setText(f"<span style='color:deepskyblue'>ICP8- {neg}</span> &nbsp; "
                            f"<span style='color:orange'>ICP8+ {pos}</span> &nbsp; total {neg + pos}")  # fmt: skip

    def redraw(self) -> None:
        pts = self.edit.points
        data = np.array([(y, x) for y, x, _ in pts]) if pts else np.empty((0, 2))
        colours = [COLOURS[c] for *_, c in pts]
        if COUNT_LAYER in self.viewer.layers:
            layer = self.viewer.layers[COUNT_LAYER]
            layer.data = data
        else:
            layer = self.viewer.add_points(data, name=COUNT_LAYER, size=9, border_width=0)
            layer.mode = "pan_zoom"  # clicks are ours, not napari's
        if len(colours):
            layer.face_color = colours
        self.show_totals()


# =============================================================================================
class OutlinesTab(QWidget):
    """Correcting recap's outlines one nucleus at a time."""

    TOOLS = {
        "draw": ("Draw new", "Drag around a nucleus recap missed; it is filled when you let go."),
        "delete": ("Delete", "Click an object that is not a nucleus (debris, a fragment)."),
        "split": ("Split", "Drag a line across two nuclei that were joined."),
        "merge": ("Merge", "Click one piece, then the other piece of the same nucleus."),
        "vrc": (
            "ICP8+ / ICP8-",
            "Click a nucleus to mark it ICP8+, Shift+click to mark it ICP8-, right-click to clear your mark "
            "(then recap's call counts). Marked nuclei show a dot: orange ICP8+, blue ICP8-.",
        ),
        "draw_vrc": (
            "Draw VRC",
            "Drag around the replication compartment inside a nucleus: what lies inside that nucleus becomes its "
            "VRC, replacing the one it had (one VRC per nucleus). The nucleus is then VRC+.",
        ),
        "delete_vrc": ("Delete VRC", "Click a nucleus to take its VRC away: the nucleus is then VRC-."),
    }

    def __init__(self, win: RecapWindow):
        super().__init__()
        self.win = win
        self.edit: OutlineEdit | None = None
        self.saved_labels: np.ndarray | None = None  # the mask as last saved (Discard goes back to it)
        self.tool = "draw"
        self._first: int | None = None
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.group = QButtonGroup(self)
        self.buttons = {}
        for k, (tool, (label, tip)) in enumerate(self.TOOLS.items()):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setToolTip(tip)
            self.group.addButton(b, k)
            self.buttons[tool] = b
            row.addWidget(b)
        self.buttons["draw"].setChecked(True)
        self.group.idClicked.connect(lambda k: self.set_tool(list(self.TOOLS)[k]))
        lay.addLayout(row)
        self.how = QLabel()
        self.how.setWordWrap(True)
        lay.addWidget(self.how)
        self.state = QLabel()
        lay.addWidget(self.state)
        row = QHBoxLayout()
        undo = QPushButton("Undo")
        undo.clicked.connect(self.undo)
        undo.setToolTip("Take back the last change (Ctrl+Z)")
        save = QPushButton("Save draft")
        save.setToolTip("Keep the corrected mask without using it yet: statistics, analyses and training go on "
                        "using the last approved masks until you approve it")  # fmt: skip
        save.clicked.connect(lambda: self.save(approve=False))
        approve = QPushButton("Save and approve")
        approve.setToolTip("Save the corrected mask and approve it: statistics and analyses use it from now on, and "
                           "it becomes a reference for tuning and training")  # fmt: skip
        approve.clicked.connect(lambda: self.save(approve=True))
        row.addWidget(undo)
        row.addWidget(save)
        row.addWidget(approve)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.review = QLabel()
        self.review.setWordWrap(True)
        row.addWidget(self.review, 1)
        self.approve_btn = QPushButton("Approve as they are")
        self.approve_btn.setToolTip("The masks are right without (further) changes: approve the saved draft, or the "
                                    "automatic masks if nothing was corrected")  # fmt: skip
        self.approve_btn.clicked.connect(self.approve)
        row.addWidget(self.approve_btn)
        self.withdraw_btn = QPushButton("Withdraw approval")
        self.withdraw_btn.setToolTip("Take the approval back: an approved correction becomes a draft again (the "
                                     "automatic masks are used); approved automatic masks: not reviewed")  # fmt: skip
        self.withdraw_btn.clicked.connect(self.withdraw)
        row.addWidget(self.withdraw_btn)
        lay.addLayout(row)
        C.STATE.on_changed.append(self.show_review)
        tip = QLabel("Correct the whole image, not only the obvious mistakes: anything left wrong teaches "
                     "tuning and training the wrong thing.")  # fmt: skip
        tip.setWordWrap(True)
        tip.setStyleSheet("color: gray")
        lay.addWidget(tip)
        lay.addStretch()
        self.set_tool("draw")

    @property
    def viewer(self):
        return self.win.viewer

    def mask_layer(self):
        return next((ly for ly in self.viewer.layers if _is_mask(ly.name)), None)

    def vrc_layer(self):
        return next((ly for ly in self.viewer.layers if ly.name == VRC_LAYER), None)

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
        self.edit = OutlineEdit(layer.data, self.saved_marks, self.saved_vrc) if layer is not None else None
        self._first = None
        self.show_state()
        self.show_marks()
        self.show_review()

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
        )

    def set_tool(self, tool: str) -> None:
        self.tool, self._first = tool, None
        self.buttons[tool].setChecked(True)
        self.how.setText(self.TOOLS[tool][1])
        self.win.drawing_tool_changed()

    def drags(self) -> bool:
        """The tool uses dragging (so dragging must not pan the image)."""
        return self.tool in ("draw", "split", "draw_vrc")

    def show_state(self) -> None:
        if self.edit is None:
            self.state.setText("No outlines for this image yet: run it first (step 5 Run).")
        else:
            m = self.edit.current_marks()
            marked = f"  ·  marked ICP8+ {sum(m.values())}, ICP8- {len(m) - sum(m.values())}" if m else ""
            self.state.setText(
                f"{self.edit.n_nuclei} nuclei, {self.edit.n_vrc()} with a VRC{marked}"
                + ("  ·  <b>unsaved changes</b>" if self.edit.changed else "")
            )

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
                self.win._apply_tab()
        self.show_state()
        self.show_marks()

    def show_path(self, path) -> None:
        data = [np.asarray(path)] if len(path) > 1 else []
        if DRAW_LAYER in self.viewer.layers:
            self.viewer.layers[DRAW_LAYER].data = data
        elif data:
            layer = self.viewer.add_shapes(data, shape_type="path", name=DRAW_LAYER, edge_color="yellow", edge_width=2)
            layer.mode = "pan_zoom"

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
            new = self.edit.split(np.asarray(path))
            self.win.say(f"Split into {len(new) + 1} pieces." if new else "Nothing split: drag right across a nucleus.")
        elif self.tool == "delete" and not moved:
            if not self.edit.delete_at(y, x):
                self.win.say("Click inside an outline to delete it.")
        elif self.tool == "draw_vrc" and moved:
            lab = self.edit.draw_vrc(np.asarray(path))
            self.win.say("VRC drawn: that nucleus is VRC+." if lab else "Nothing drawn: drag inside a nucleus.")
        elif self.tool == "delete_vrc" and not moved:
            if not self.edit.delete_vrc(y, x):
                self.win.say("Click a nucleus that has a VRC.")
            else:
                self.win.say("VRC removed: that nucleus is VRC-.")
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
        self.edit = OutlineEdit(self.saved_labels, getattr(self, "saved_marks", {}), getattr(self, "saved_vrc", None))
        self._first = None
        self._update()
        self.show_path([])

    def show_review(self) -> None:
        """Where the image's masks stand: approved, a draft waiting, or not reviewed."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            self.review.setText("")
            for b in (self.approve_btn, self.withdraw_btn):
                b.setEnabled(False)
            return
        try:
            r = ws.review(sha)
        except RecapError:
            return
        ok = r["state"] == "approved" and not r["draft"]
        self.review.setText(f"<span style='color:{'#7bc67b' if ok else '#e8a33d'}'>Masks {r['text']}</span>")
        self.approve_btn.setEnabled(r["state"] != "not run" and not ok)
        self.withdraw_btn.setEnabled(r["state"] == "approved")

    def approve(self) -> None:
        from recap.gui.steps import approve_masks

        approve_masks(self.win, self)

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
        path = C.STATE.workspace.save_mask(C.STATE.sha, self.edit.labels, edited_by=name, vrc=marks, approve=approve,
                                           vrc_labels=self.edit.vrc)  # fmt: skip
        self.saved_labels = self.edit.labels.copy()
        self.saved_vrc = self.edit.vrc.copy()
        self.saved_marks = marks
        self.edit.changed = False
        layer = self.mask_layer()
        if layer is not None:
            layer.name = "nuclei (edited)"
        C.STATE.changed()
        self.show_state()
        extra = f", with {len(marks)} ICP8 mark(s)" if marks else ""
        if approve:
            self.win.say(f"Saved and approved {path.name}{extra}: statistics and analyses use it, and it is a "
                         "reference for training the model.")  # fmt: skip
        else:
            self.win.say(f"Saved {path.name}{extra} as a draft: not used until it is approved.")
        return True


# =============================================================================================
class ViewBox(QGroupBox):
    """Which stains are shown, and how bright."""

    def __init__(self, win: RecapWindow):
        super().__init__("Show")
        self.win = win
        self.lay = QHBoxLayout(self)
        self.boxes: list[QCheckBox] = []
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(20, 400)
        self.slider.setValue(100)
        self.slider.setToolTip("Brightness of the stains")
        self.slider.valueChanged.connect(self.brightness)
        self.base: dict[str, tuple[float, float]] = {}
        self.extra_on: dict[str, bool] = {}  # remembered between images
        self.extra_boxes: dict[str, QCheckBox] = {}
        self.bright_label = QLabel("brightness")
        self.lock = lock_button(lambda on: self.win.drawing_tool_changed())
        self.width = width_box(self.win.set_outline_width)
        self.lay.addWidget(self.lock)
        self.lay.addWidget(self.width)

    @property
    def locked(self) -> bool:
        return self.lock.isChecked()

    def on(self, name: str) -> bool:
        """Whether an extra layer (the nucleus mask, the VRC mask, excluded nuclei...) is switched on."""
        return self.extra_on.get(name, name in SHOWN_BY_DEFAULT)

    def image_opened(self) -> None:
        for b in self.boxes:
            b.deleteLater()
        self.boxes = []
        self.extra_boxes = {}
        while self.lay.count():
            self.lay.takeAt(0)
        self.lay.addWidget(self.lock)
        self.lay.addWidget(self.width)
        self.base = {}
        for layer in self.win.channel_layers():
            box = QCheckBox(layer.name)
            box.setChecked(layer.visible)
            box.toggled.connect(lambda on, ly=layer: setattr(ly, "visible", on))
            self.lay.addWidget(box)
            self.boxes.append(box)
            self.base[layer.name] = tuple(layer.contrast_limits)
        for name in EXTRAS:
            box = QCheckBox(name.replace("preview: ", "preview "))
            box.setChecked(self.on(name))
            box.setToolTip({"nuclei": "The nucleus mask: outlines, ICP8+ magenta and ICP8- cyan",
                            "VRC": "The VRC mask: each nucleus's replication compartment, filled orange"}
                           .get(name, f"Shown in the {' and '.join(EXTRAS[name])} tab(s)"))  # fmt: skip
            box.toggled.connect(lambda on, n=name: (self.extra_on.__setitem__(n, on), self.win._apply_tab()))
            self.lay.addWidget(box)
            self.boxes.append(box)
            self.extra_boxes[name] = box
        self.lay.addWidget(self.bright_label)
        self.lay.addWidget(self.slider, 1)
        self.brightness(self.slider.value())
        self.show_for(self.win.current_tab())

    def show_for(self, tab: str) -> None:
        """Only the extras that belong to this tab are offered; the Raw image and Masks tabs have
        their own channel controls."""
        for name, box in self.extra_boxes.items():
            box.setVisible(tab in EXTRAS[name])
        for b in self.boxes:
            if b not in self.extra_boxes.values():
                b.setVisible(tab not in PAGES)
        self.bright_label.setVisible(tab not in PAGES)
        self.slider.setVisible(tab not in PAGES)

    def checked(self, name: str) -> bool:
        return next((b.isChecked() for b in self.boxes if b.text() == name), True)

    def brightness(self, value: int) -> None:
        f = value / 100
        for layer in self.win.channel_layers():
            lo, hi = self.base.get(layer.name, tuple(layer.contrast_limits))
            layer.contrast_limits = (lo, lo + (hi - lo) / f)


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

        self.setWindowTitle(TITLE)
        self.home = None  # the main menu (recap.gui.home), when the app runs with one
        self.viewer = viewer if viewer is not None else ViewerModel(title=TITLE)
        self.asker = C.Asker(self)
        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        l_lay = QVBoxLayout(left)
        l_lay.setContentsMargins(0, 0, 0, 0)
        # Rows of buttons and pages scroll sideways on a narrow window instead of making the window
        # wider than the screen (laptops at 125-150% display scaling: Windows' setGeometry warnings, a
        # window partly off screen). Text is wider on Windows, so no row may set the window's width.
        top = QWidget()
        top.setLayout(self._top_bar())
        top.layout().setContentsMargins(0, 0, 0, 0)
        self.top_bar = sideways(top)
        l_lay.addWidget(self.top_bar)
        from recap.gui.lightview import ImageTray

        self.tray = ImageTray()  # the open images; the active view shows the marked one
        self.tray.activated.connect(self._goto)
        self.tray.compare.connect(self.show_compare)
        l_lay.addWidget(self.tray)
        image_area = QWidget()
        i_lay = QVBoxLayout(image_area)
        i_lay.setContentsMargins(0, 0, 0, 0)
        if canvas is not None:
            i_lay.addWidget(canvas, 1)
        self.view = ViewBox(self)
        self.view_bar = sideways(self.view)
        i_lay.addWidget(self.view_bar)
        self.legend = QLabel()
        self.legend.setWordWrap(True)
        i_lay.addWidget(self.legend)
        self.help = QLabel()
        self.help.setWordWrap(True)
        self.help.setStyleSheet("color: gray")
        i_lay.addWidget(self.help)
        if canvas is None:
            i_lay.addStretch()
        l_lay.addWidget(image_area, 1)
        split.addWidget(left)

        right = QWidget()
        r_lay = QVBoxLayout(right)
        self.guided = GuidedPage(self.viewer)
        self.images = RecapPanel(self.viewer, modes=False, guided=self.guided)
        self.images.confirm_leave = self.confirm_leave
        self.images.tray = self.tray
        self.guided.channels_changed.connect(self._channels_changed)
        from recap.gui.method_settings import SettingsTab

        self.settings = SettingsTab(self.guided, self.viewer)  # (a module method's settings, or recap's own)
        self.settings.method_page.saved.connect(self.images._settings_saved)
        r_lay.addWidget(self.images.banner)  # out-of-date banner and messages: above every tab
        msg_row = QHBoxLayout()
        msg_row.addWidget(self.images.msg, 1)
        self.history_btn = QToolButton()
        self.history_btn.setText("History")
        self.history_btn.setToolTip("Every message of this session, with its time")
        self.history_btn.setAutoRaise(True)
        self.history_btn.clicked.connect(self.show_history)
        self.next_btn = QPushButton("")
        self.next_btn.setToolTip("Go to the next step still to do for the open image")
        self.next_btn.clicked.connect(self.go_next)
        self.next_btn.setVisible(False)
        msg_row.addWidget(self.next_btn, 0, Qt.AlignmentFlag.AlignTop)
        msg_row.addWidget(self.history_btn, 0, Qt.AlignmentFlag.AlignTop)
        r_lay.addLayout(msg_row)
        self.tabs = QTabWidget()
        self.count = CountTab(self)
        self.outlines = OutlinesTab(self)
        self.raw = ChannelPage(self.viewer, "raw", on_new_window=lambda: self.page_window("raw"))
        self.masks = ChannelPage(self.viewer, "masks", on_new_window=lambda: self.page_window("masks"))
        self.page_windows: list = []
        self.method_windows: dict = {}  # method id -> MethodWindow
        self.analysis_windows: dict = {}  # (module, analysis) -> AnalysisWindow
        self.compare_windows: list = []
        from recap.gui.steps import RunPage, StatisticsPage

        self.run_page = RunPage(self)
        self.statistics = StatisticsPage(self)
        self.channels_page = QWidget()  # step 2: the image's channels as they are, and naming them
        c_lay = QVBoxLayout(self.channels_page)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_row = QHBoxLayout()
        for label, fn, tip in (
            ("Set channels...", lambda: self._for_open(self.images.set_channels),
             "Say which channel holds DAPI, ICP8 and the other stains of the open image (or its batch, or all)"),
            ("Set metadata...", lambda: self._for_open(self.images.set_metadata),
             "Record what is known about the open image: viral strain, MOI, organoid age, any field"),
        ):  # fmt: skip
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            c_row.addWidget(b)
        self.channels_ok_btn = QPushButton("Channels are right")
        self.channels_ok_btn.setToolTip("Say that each stain of the open image is in the channel its settings name: "
                                        "Count, Settings and Run open then")  # fmt: skip
        self.channels_ok_btn.clicked.connect(self.confirm_channels)
        c_row.addWidget(self.channels_ok_btn)
        self.channels_state = QLabel("")
        c_row.addWidget(self.channels_state, 1)
        c_lay.addLayout(c_row)
        c_lay.addWidget(self.raw, 1)
        pages = (self.images, self.channels_page, self.count, self.settings, self.run_page, self.outlines,
                 self.masks, self.statistics)  # fmt: skip
        for w, label in zip(pages, TAB_LABELS, strict=True):
            self.tabs.addTab(scrolling(w), label)
        self._tab = 0
        self.tabs.currentChanged.connect(self._tab_changed)
        r_lay.addWidget(self.tabs, 1)
        # wide enough for the Settings page's rows (label, level, on, value) without clipping
        rows = (
            self.guided.scroll.widget().sizeHint().width() + self.guided.scroll.verticalScrollBar().sizeHint().width()
        )
        right.setMinimumWidth(380)  # (narrower than a page: the page scrolls sideways)
        widest = max(w.minimumSizeHint().width() for w in pages) + 30
        tabs_w = self.tabs.tabBar().sizeHint().width() + 30  # (every tab's name visible, no scroll arrows)
        self._side_width = max(430, rows + 40, widest, tabs_w)  # its width when the screen allows (fit_to_screen)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        self.split = split
        self.setCentralWidget(split)
        for k in range(len(TABS)):
            QShortcut(QKeySequence(f"Ctrl+{k + 1}"), self, activated=lambda k=k: self.tabs.setCurrentIndex(k))
        QShortcut(QKeySequence.StandardKey.Undo, self, activated=self.undo)
        for keys, d in ((("PgUp", "Alt+Left"), -1), (("PgDown", "Alt+Right"), 1)):
            for key in keys:  # the previous / next image of the list (the Images table's order)
                QShortcut(QKeySequence(key), self, activated=lambda d=d: self.step_image(d))

        C.STATE.on_open.append(self.image_opened)
        C.STATE.on_changed.append(self.fill_images)
        C.STATE.on_workspace.append(self._workspace_changed)
        C.STATE.on_workspace.append(lambda ws: self.fill_images())
        C.STATE.on_workspace.append(lambda ws: self.fill_methods())
        C.STATE.on_changed.append(self.fill_methods)  # (modules added, removed, chosen)
        C.STATE.on_changed.append(self.update_steps)
        C.STATE.on_workspace.append(lambda ws: self.update_steps())
        self.viewer.mouse_drag_callbacks.append(self._mouse)
        self.viewer.layers.events.inserted.connect(self._layer_added)
        self._tab_changed(0)

    # ---- top bar: add images, move between images ---------------------------------------------------
    def _top_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        home = QPushButton("Home")
        home.setToolTip("recap's main menu: the workspace, its images by what they are stained with, the assistant")
        home.clicked.connect(self.show_home)
        row.addWidget(home)
        self.home_btn = home
        add = QPushButton("Add images")  # (a push button sizes itself for the menu arrow)
        add.setToolTip("Copy image files or a folder of images into the workspace, into a batch")
        menu = QMenu(add)
        menu.addAction("Image files...", lambda: self.images.add_images(False))
        menu.addAction("A folder of images...", lambda: self.images.add_images(True))
        add.setMenu(menu)
        row.addWidget(add)
        tools = QPushButton("Tools")
        tools.setToolTip("Workspace-wide tools: modules and marimo notebooks (tuning and training: Methods)")
        tmenu = QMenu(tools)
        tmenu.addSection("Whole workspace")
        tmenu.addAction("Modules...", self.show_modules)
        tmenu.addSection("Notebooks (marimo, in a window of their own)")
        tmenu.addAction("Results notebook", lambda: self.images.open_notebook("analysis"))
        tmenu.addAction("Measure notebook", lambda: self.images.open_notebook("measure"))
        tmenu.addAction("All the workspace's notebooks", lambda: self.images.open_notebook(None))
        tmenu.addAction("Edit or write a notebook...", self.new_notebook)
        tools.setMenu(tmenu)
        self.tools_menu = tmenu
        row.addWidget(tools)
        res = QPushButton("Results")
        res.setToolTip("The workspace's results and your analyses, as marimo notebooks in a window of their own: "
                       "counts by batch, recap vs manual, ICP8 across the images, every saved measurement")  # fmt: skip
        res.clicked.connect(lambda: self.images.open_notebook("analysis"))
        row.addWidget(res)
        ai = QPushButton("Assistant")
        ai.setToolTip("Ask an AI about this workspace (the built-in model on this computer, Claude, Copilot, ...); "
                      "it can measure, change settings with your yes, and write modules")  # fmt: skip
        ai.clicked.connect(self.show_assistant)
        row.addWidget(ai)
        row.addSpacing(12)
        self.methods_btn = QPushButton("Methods")
        self.methods_btn.setToolTip(
            "The counting methods that fit the open image's stains. Choose one to open it in a window of its "
            "own: what it is, its settings, its tuning and its training."
        )
        self.methods_menu = QMenu(self.methods_btn)
        self.methods_menu.setToolTipsVisible(True)
        self.methods_menu.aboutToShow.connect(self.fill_methods_menu)
        self.methods_btn.setMenu(self.methods_menu)
        row.addWidget(self.methods_btn)
        self.analyses_btn = QPushButton("Analyses")
        self.analyses_btn.setToolTip(
            "The analyses that fit the open image's stains (measurements of the counted nuclei). Choose one "
            "to open it in a window of its own."
        )
        self.analyses_menu = QMenu(self.analyses_btn)
        self.analyses_menu.setToolTipsVisible(True)
        self.analyses_menu.aboutToShow.connect(self.fill_analyses_menu)
        self.analyses_btn.setMenu(self.analyses_menu)
        row.addWidget(self.analyses_btn)
        label = QLabel("Showing:")
        label.setToolTip("The counting method whose counts, outlines and settings this window shows. "
                         "Methods opens any method in a window of its own.")  # fmt: skip
        row.addWidget(label)
        self.method_box = QComboBox()
        self.method_box.setToolTip(
            "The counting method the window shows: its counts and states in the Images table, its outlines, "
            "its settings. Every method keeps its own results; Run, in this window, counts with this one. "
            "Choosing another changes the view only: nothing is saved, and the workspace's default (what "
            "`recap run` uses; set in a method's window or in Modules) stays. "
            "A method the open image's stains do not fit is greyed out (point at it to see why)."
        )
        self.method_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.method_box.activated.connect(self._method_chosen)
        row.addWidget(self.method_box)
        row.addStretch()
        self.tray_btn = QPushButton("Open images")
        self.tray_btn.setCheckable(True)
        self.tray_btn.setToolTip("Show the open images (thumbnails) above the image even with only one open: to "
                                 "add more or compare. They show by themselves from two images on.")  # fmt: skip
        self.tray_btn.toggled.connect(self._pin_tray)
        row.addWidget(self.tray_btn)
        self.image_label = QLabel("")  # the open image: chosen in the open images (thumbnails) or the Images tab
        self.image_label.setToolTip("The image in the active view. Choose another in the open images below or in "
                                    "the Images tab; Page Up / Page Down (or Alt+Left / Alt+Right) step through "
                                    "the list.")  # fmt: skip
        row.addWidget(self.image_label)
        self.stains_label = QLabel("")
        self.stains_label.setToolTip("The stains the open image's channels hold (Settings > Channels names them): "
                                     "counting methods and analyses are offered by them. Then its metadata "
                                     "(Images tab: right-click > Set metadata...).")  # fmt: skip
        self.stains_label.setStyleSheet("color: gray")
        row.addWidget(self.stains_label)
        C.STATE.on_open.append(lambda sha: self.fill_methods())
        return row

    def fill_methods(self) -> None:
        """The top bar's counting methods (every pipeline of the workspace's modules)."""
        from recap.modules.manager import ModuleManager

        ws = C.STATE.workspace
        self.method_box.blockSignals(True)
        self.method_box.clear()
        if ws is not None:
            try:
                mm = ModuleManager(ws.root)
                active = mm.shown()
                fits = mm.fits(ws, C.STATE.sha) if C.STATE.sha else {"stains": [], "methods": {}}
                meta = ws.metadata([C.STATE.sha]).get(C.STATE.sha, {}) if C.STATE.sha else {}
                about = ["stains: " + ", ".join(fits["stains"])] if fits["stains"] else []
                about += [f"{k.replace('_', ' ')}: {v}" for k, v in meta.items()]
                self.stains_label.setText("  ·  ".join(about))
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
        self.images.say(f"Showing {method}: its counts, states, outlines and settings.")
        C.STATE.changed()
        if C.STATE.sha:
            self.images.open_image(C.STATE.sha, keep_view=True)  # (its outlines)
            if self.current_tab() == "settings":
                self.settings.load(C.STATE.sha, force=True)
                self.settings.schedule()
        return True

    def show_home(self):
        """The main menu (made on first use when the window runs without one, as in napari)."""
        if self.home is None:
            from .home import HomeWindow

            self.home = HomeWindow(self)
            self.home.setStyleSheet(self.styleSheet())
            self.home.setWindowIcon(self.windowIcon())
        messages.show(self.home)
        return self.home

    def _workspace_changed(self, ws) -> None:
        """Another workspace: its methods' and analyses' windows go, and every image is listed again."""
        for w in [*self.method_windows.values(), *self.analysis_windows.values(), *self.compare_windows]:
            w.close()
        self.method_windows, self.analysis_windows, self.compare_windows = {}, {}, []
        self.setWindowTitle(TITLE + (f": {ws.root.name}" if ws is not None else ""))

    # ---- the steps of working on the open image (recap.workflow) -----------------------------------
    def _for_open(self, action) -> None:
        """Run an Images-table action (Set channels, Set metadata) on the open image."""
        if C.STATE.sha is None:
            return self.say("Open an image first.")
        t = self.images.table
        t.clearSelection()
        for i in range(t.rowCount()):
            if t.item(i, 0).data(Qt.ItemDataRole.UserRole) == C.STATE.sha:
                t.selectRow(i)
        if not self.images.selected_shas():
            return self.say("The open image is not in the Images table (its filter hides it): show it there first.")
        action()

    def open_row(self) -> dict | None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return None
        return next((r for r in ws.status() if r["sha256"] == sha), None)

    def update_steps(self) -> None:
        """Each page's tab says its step's number and where the open image stands in it (✓ done, ● to
        do, ○ optional, · waits for an earlier step); Next names the first step still to do."""
        from recap import workflow

        row = self.open_row()
        found = workflow.steps(row)
        self.steps = {s.key: s for s in found}
        for s in found:
            i = TABS.index(STEP_TAB[s.key])
            self.tabs.setTabText(i, s.label.replace("Masks", "Adjust masks"))
            locked = s.state == "waiting" and s.key != "images"
            self.tabs.setTabToolTip(i, ("Locked: " if locked else "") + s.hint)
            self.tabs.setTabEnabled(i, not locked)  # (a step that needs an earlier one cannot be opened yet)
        view = TABS.index("masks")
        self.tabs.setTabEnabled(view, self.steps["masks"].state != "waiting")
        self.tabs.setTabToolTip(view, "The saved masks over the stains, ICP8+ and ICP8- apart (looking only)"
                                if self.tabs.isTabEnabled(view) else "Locked: " + self.steps["masks"].hint)  # fmt: skip
        ok = row is not None and bool(row.get("channels_ok"))
        self.channels_ok_btn.setEnabled(row is not None and not ok)
        self.channels_state.setText("" if row is None else "<span style='color:#7bc67b'>confirmed</span>" if ok
                                    else "<span style='color:#e8a33d'>not confirmed yet</span>")  # fmt: skip
        nxt = workflow.next_step(found) if row is not None else None
        self.next_step = nxt
        self.next_btn.setVisible(nxt is not None)
        if nxt is not None:
            self.next_btn.setText(f"Next: {nxt.number} {workflow.LABELS[nxt.key]}")
            self.next_btn.setToolTip(nxt.hint)
        self.run_page.refresh(row)
        if self.current_tab() == "statistics":
            self.statistics.refresh()

    def confirm_channels(self) -> None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return self.say("Open an image first.")
        name = C.counter_name(self)
        if name is None:
            return
        ws.confirm_channels([sha], by=name)
        C.STATE.changed()
        self.say("Channels confirmed: Count (optional), Settings and Run are open.")

    def locked(self, tab: str) -> str | None:
        """Why a page cannot be opened yet for the open image (None: it can)."""
        i = TABS.index(tab)
        return None if self.tabs.isTabEnabled(i) else self.tabs.tabToolTip(i)

    def go_next(self) -> None:
        if getattr(self, "next_step", None) is not None:
            self.show_tab(STEP_TAB[self.next_step.key])

    def _pin_tray(self, on: bool) -> None:
        self.tray.pinned = on
        self.tray._buttons()

    def show_tab(self, name: str) -> None:
        self.tabs.setCurrentIndex(TABS.index(name))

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
        menu.addSection(f"For {name}" if C.STATE.sha else "Counting methods")
        for m in methods:
            why = f["methods"].get(m.id)
            a = menu.addAction(m.id + ("   (shown)" if m.id == active else ""), lambda k=m.id: self.show_method(k))
            a.setToolTip(f"{m.title} (stains: {', '.join(m.stains) or 'any'}). Opens in a window of its own: "
                         "settings, tuning, training." + (f"\nNot for this image: {why}" if why else ""))  # fmt: skip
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
            menu.addAction("No analyses: add a module (Tools > Modules)").setEnabled(False)

    def show_method(self, method: str | None = None, tab: str | None = None):
        """A counting method's window (default: the method this window shows): About, Settings, Tuning, Training."""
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
            return self.images.say("Open at least two images to compare them (the Add button of the open images).")
        w = CompareWindow(self, shas[:9])
        if len(shas) > 9:
            self.images.say("Comparing the first 9 images (select fewer in the open images to choose).")
        self.compare_windows = [c for c in self.compare_windows if c.isVisible()] + [w]
        messages.show(w)
        return w

    def set_context(self, key: str | None) -> None:
        """List only the images of one stain combination (None: every image)."""
        C.STATE.context = key
        ws = C.STATE.workspace
        self.setWindowTitle(TITLE + (f": {ws.root.name}" if ws is not None else "") + (f" [{key}]" if key else ""))
        self.fill_images()
        self.images.refresh()
        self.tray.refresh()

    def closeEvent(self, event):  # noqa: N802 (Qt name)
        """Closing asks about unsaved counts, outlines and settings, and closes Fiji if recap started it."""
        if not self.confirm_leave():
            event.ignore()
            return
        for w in [*self.page_windows, *self.method_windows.values(), *self.analysis_windows.values(),
                  *self.compare_windows]:  # fmt: skip
            w.close()
        if self.images._fiji is not None:
            self.images._fiji.close()
        if self.home is None:  # (with the main menu open, recap goes on: the notebooks stay)
            from recap import notebook

            notebook.stop_all()  # (the notebook servers this window started)
        else:
            messages.show(self.home)
        super().closeEvent(event)

    def show_jobs(self):
        """Tuning and training of the method this window shows: in that method's own window."""
        return self.show_method(tab="Tuning")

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
        """The Assistant window (recap.gui.assistant)."""
        from .assistant import AssistantWindow

        if getattr(self, "_assistant", None) is None:
            self._assistant = AssistantWindow(self)
        messages.show(self._assistant)
        messages.bring_blocking_dialog_forward()  # (a question still waiting would grey it out)
        return self._assistant

    def image_rows(self) -> list[dict]:
        """The images this window lists (their status rows): not the ignored ones, and with a context
        only that stain combination's; the open image is always among them."""
        ws = C.STATE.workspace
        out = []
        for r in ws.status() if ws else []:
            if r["sha256"] == C.STATE.sha:
                out.append(r)
            elif r["state"] == "ignored":
                continue  # (ignored images: Images tab, filter "ignored images")
            elif C.STATE.context and (r.get("stains") or "unknown stains") != C.STATE.context:
                continue  # (another stain combination: Home lists them)
            else:
                out.append(r)
        return out

    def image_name(self) -> str:
        return next((r["name"] for r in self.image_rows() if r["sha256"] == C.STATE.sha), "")

    def fill_images(self, *_) -> None:
        """The open image's name and state, and where it is in the list."""
        rows = self.image_rows()
        i = next((k for k, r in enumerate(rows) if r["sha256"] == C.STATE.sha), None)
        if i is None:
            self.image_label.setText(f"{len(rows)} image(s)" if rows else "")
            return
        r = rows[i]
        name = r["name"] if len(r["name"]) <= 34 else r["name"][:16] + "…" + r["name"][-16:]
        self.image_label.setText(f"<b>{name}</b>  [{r['state']}]  {i + 1} of {len(rows)}")
        self.image_label.setToolTip(
            f"{r['path']}  [{r['state']}]\nThe image in the active view. Choose another in the open images below "
            "or in the Images tab; Page Up / Page Down (or Alt+Left / Alt+Right) step through the list."
        )

    def step_image(self, d: int) -> None:
        rows = self.image_rows()
        if rows:
            i = next((k for k, r in enumerate(rows) if r["sha256"] == C.STATE.sha), 0 if d > 0 else 1)
            self._goto(rows[(i + d) % len(rows)]["sha256"])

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
                layer.contour = self.view.width.value()  # outlines, so the stains stay visible
                layer.mode = "pan_zoom"
        self.view.image_opened()
        self.count.image_opened(sha)
        self.outlines.image_opened(sha)
        self.raw.image_opened(sha)
        self.masks.image_opened(sha)
        self.fill_images()
        if C.STATE.workspace is not None:
            C.remember_image(C.STATE.workspace.root, sha)  # (recap opens on it next time)
        if self.current_tab() == "settings":  # (its settings and preview, not the last image's)
            self.settings.load(sha)
            self.settings.schedule()
        self.update_steps()
        if self.locked(self.current_tab()):  # (this image is not that far yet: to its next step)
            self.say(f"{self.tabs.tabToolTip(self.tabs.currentIndex())}")
            nxt = getattr(self, "next_step", None)
            self.show_tab(STEP_TAB[nxt.key] if nxt is not None else "images")
        self._apply_tab()
        QTimer.singleShot(0, self.keep_on_screen)  # (after the new layers and labels have their sizes)

    def _channels_changed(self, sha: str) -> None:
        """The image's channels were saved differently: show its stains again under their new names."""
        if sha == C.STATE.sha:
            self.images.open_image(sha, keep_view=True)
            if self.current_tab() == "settings":
                self.guided.load(sha, force=True)

    def page_window(self, kind: str):
        """The Raw image or Masks view in a window of its own (it follows the open image)."""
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
        self.raw.width = self.masks.width = w

    def _layer_added(self, event) -> None:
        layer = event.value
        if layer.__class__.__name__ == "Labels" and layer.contour > 0:
            layer.contour = self.view.width.value()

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

    def unsaved_work(self, tabs=("count", "outlines", "settings")) -> list[tuple[str, str]]:
        """(tab, what) for each tab in tabs with unsaved work."""
        work = [
            ("count", "a count", self.count.unsaved()),
            ("outlines", "outline corrections", self.outlines.unsaved()),
            ("settings", "settings", bool(self.settings.unsaved())),
        ]
        return [(tab, what) for tab, what, on in work if on and tab in tabs]

    def confirm_leave(self, parent=None, tabs=("count", "outlines", "settings")) -> bool:
        """Before another image, workspace or tab (tabs: whose work counts), or closing: unsaved
        counts, outline corrections or settings? Save them, discard them (back to what was saved:
        nothing of them stays behind) or stay. True: go on."""
        work = self.unsaved_work(tabs)
        if not work:
            return True
        what = " and ".join(w for _, w in work)
        detail = ""
        if any(t == "settings" for t, _ in work):
            detail = " (" + ", ".join(k.split(".", 1)[1] for k in self.settings.unsaved()) + ")"
        answer = C.ask_unsaved(parent or self, f"This image has unsaved {what}{detail}.")
        if answer == "cancel":
            return False
        part = {"count": self.count, "outlines": self.outlines, "settings": self.settings}
        for tab, _ in work:
            if answer == "save":
                if not part[tab].save():
                    return False  # (not saved, e.g. no reason given: stay)
            else:
                part[tab].discard()
        return True

    # ---- tabs --------------------------------------------------------------------------------------
    def current_tab(self) -> str:
        return TABS[self.tabs.currentIndex()]

    def _tab_changed(self, index: int) -> None:
        if index != self._tab and not self.confirm_leave(self, tabs=(TABS[self._tab],)):
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(self._tab)
            self.tabs.blockSignals(False)
            return
        self._tab = index
        if TABS[index] == "statistics":
            self.statistics.refresh()
        if TABS[index] == "settings" and C.STATE.sha:
            self.settings.load(C.STATE.sha)
            self.settings.schedule()
            QTimer.singleShot(0, self.fit_side_panel)
        self._apply_tab()
        QTimer.singleShot(0, self.keep_on_screen)

    def fit_side_panel(self) -> None:
        """Widen the side panel to the Settings rows (no sideways scrolling) if the image keeps 500 px."""
        scroll = self.guided.scroll
        need = scroll.widget().sizeHint().width() + scroll.verticalScrollBar().sizeHint().width() + 40
        left, right = self.split.sizes()
        if right < need:
            grow = min(need - right, max(0, left - 500))
            if grow > 0:
                self.split.setSizes([left - grow, right + grow])

    def _apply_tab(self) -> None:
        """Only the current tab's layers are visible."""
        tab = self.current_tab()
        self.view.show_for(tab)
        self.raw.show(tab == "raw")
        self.masks.show(tab == "masks")
        for layer in self.viewer.layers:
            name = layer.name
            if _page_layer(name):
                continue  # (the page's own)
            if layer in self.channel_layers():
                layer.visible = tab not in PAGES and self.view.checked(name)
            elif _is_mask(name):
                layer.visible = tab in EXTRAS["nuclei"] and self.view.on("nuclei")
            elif name == COUNT_LAYER:
                layer.visible = tab == "count"
            elif name in (PREVIEW_LAYERS[0], PREVIEW_LAYERS[1]):
                layer.visible = tab == "settings"
            elif name in EXTRAS:
                layer.visible = tab in EXTRAS[name] and self.view.on(name)
            elif name.startswith(MEASURE_PREFIX):
                layer.visible = self.analysis_open()
            elif name.startswith("last count") or name == DRAW_LAYER:
                layer.visible = name == DRAW_LAYER
        self.help.setText(HELP[tab])
        self.legend.setText(self.legend_for(tab))
        self.drawing_tool_changed()

    def legend_for(self, tab: str) -> str:
        """What the colours on the image mean, in this tab."""
        mask = next((ly for ly in self.viewer.layers if _is_mask(ly.name)), None)
        if tab in ("images", "outlines", "run", "statistics") and mask is not None:
            if not mask.metadata.get("classified"):
                items = ["outlines: one colour per nucleus (ICP8+ / ICP8- unknown: check this image's settings)"]
            else:
                items = [swatch(VRC_POS, "ICP8+ nucleus"), swatch(VRC_NEG, "ICP8- nucleus"),
                         swatch(NEW, "drawn or split since saved (called at the next run)")]  # fmt: skip
            if self.view.extra_on.get("excluded nuclei"):
                items.append(swatch(EXCLUDED, "excluded by the filters (filled)"))
        elif tab == "count":
            items = [swatch(COLOURS[0], "ICP8- (click)", "point"), swatch(COLOURS[1], "ICP8+ (Shift+click)", "point")]
        elif tab == "settings":
            items = [swatch(VRC_POS, "ICP8+ (preview)"), swatch(VRC_NEG, "ICP8- (preview)")]
            if self.view.extra_on.get("preview: excluded"):
                items.append(swatch(EXCLUDED, "excluded by the filters"))
        elif tab == "raw":
            items = [swatch(OBJECTS, "objects found by the threshold")]
        elif tab == "masks":
            items = [swatch(VRC_POS, "ICP8+ nucleus"), swatch(VRC_NEG, "ICP8- nucleus")]
        else:
            items = []
        if self.analysis_open():  # an analysis window's overlay, in whichever tab
            have = {ly.name[len(MEASURE_PREFIX) :] for ly in self.viewer.layers if ly.name.startswith(MEASURE_PREFIX)}
            keys = (
                ("cell", "yellow", "analysis: cell (nucleus + ring)", "line"),
                ("objects A", "magenta", "analysis: objects A", "line"),
                ("objects B", "cyan", "analysis: objects B", "line"),
                ("spots", "red", "analysis: spots", "point"),
            )
            items += [swatch(c, text, kind) for name, c, text, kind in keys if name in have]
        return "Legend:  " + "   ".join(items) if items else ""

    def drawing_tool_changed(self) -> None:
        """Dragging pans the image, except while drawing or splitting outlines; the lock stops
        panning and zooming altogether (clicks still count and draw)."""
        if hasattr(self, "outlines"):
            cam = camera(self.viewer)
            locked = self.view.locked
            cam.mouse_pan = not locked and not (self.current_tab() == "outlines" and self.outlines.drags())
            cam.mouse_zoom = not locked

    def undo(self) -> None:
        {"count": self.count.undo, "outlines": self.outlines.undo}.get(self.current_tab(), lambda: None)()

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
        tab = self.current_tab()
        if tab not in ("count", "outlines") or C.STATE.sha is None:
            return
        start = np.asarray(event.position[-2:], float)
        path, moved = [start], False
        drawing = tab == "outlines" and self.outlines.drags()
        zoom = max(getattr(camera(viewer), "zoom", 1.0), 0.05)
        right = event.button == 2
        shift = "shift" in _mods(event)
        yield
        while event.type == "mouse_move":
            p = np.asarray(event.position[-2:], float)
            if np.hypot(*(p - start)) * zoom > 4:  # more than about 4 screen pixels: a drag
                moved = True
            if drawing:
                path.append(p)
                self.outlines.show_path(path)
            yield
        if tab == "count":
            if not moved:
                self.count.click(*start, shift=shift, right=right)
        elif not right or self.outlines.tool == "vrc":
            self.outlines.finish(start, path, moved, ("Shift",) if shift else (), 2 if right else 1)


# =============================================================================================
def open_window(folder: Path | None):
    """The recap window with napari's canvas (needs a screen and OpenGL)."""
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
    fit_to_screen(win)
    win.show_home()  # the main menu first; the image window opens from it (Open images)
    return app, win


def fit_to_screen(win, width: int = 1500, height: int = 950) -> None:
    """Open at 1500 x 950, or smaller on a smaller screen (a laptop at 125-150% display scaling has
    about 1280 x 720 to offer): asking for more than the screen gives Windows' setGeometry warnings
    and a window partly off screen. Maximized when even that is too tight."""
    screen = win.screen() if hasattr(win, "screen") else None
    avail = screen.availableGeometry() if screen is not None else None
    if avail is None:
        win.resize(width, height)
        return
    w, h = min(width, int(avail.width() * 0.95)), min(height, int(avail.height() * 0.92))
    win.resize(w, h)
    win.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)
    split, side = getattr(win, "split", None), getattr(win, "_side_width", None)
    if split is not None and side:  # the side panel at its full width if the image keeps at least 500
        side = min(side, max(380, w - 500))

        def widths():
            total = sum(split.sizes()) or w
            split.setSizes([total - side, side])

        widths()
        QTimer.singleShot(0, widths)  # (again once shown: the splitter shares out its space when it appears)
    if w < 1100 or h < 650:
        win.showMaximized()


def start(win: RecapWindow, folder: Path | None) -> None:
    """Open the workspace (asking how to make one if needed). With the main menu, the images open from
    there (by what they are stained with); without one, the first image opens at once."""
    if folder is not None:
        win.images.open_folder(folder)
    ws = C.STATE.workspace
    if ws is None or not ws.has_settings:
        win.say("Open a folder of images: Open... (or New... to make one a workspace).")
        return
    if win.home is not None:
        win.home.refresh()
        if len(win.home.keys) == 1:  # one staining: nothing to choose, so straight to the images
            win.home.open_context(win.home.keys[0])
            if win.isVisible():
                win.home.hide()  # (Home: one click away in the top bar; closing the image window shows it)
        return
    rows = ws.status()
    if rows:
        try:
            win.images.open_image(rows[0]["sha256"])
        except RecapError as e:
            win.say(str(e))
