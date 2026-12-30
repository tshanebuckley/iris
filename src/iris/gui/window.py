"""IRIS's image window: one image, the steps of working on it, nothing else.

Left: the image (napari's canvas without napari's menus, layer list or layer controls) and one row
under it for what is shown: the lock, the stains, the masks, and a View menu (brightness, outline width).
Right: the five steps of iris.workflow as tabs, in order. A step is locked until the one before it
has been submitted; each page ends with the one button that submits it.

    1 Image     what the file is, its metadata                         (steps.ImagePage)
                every channel as it is; which stain is where           (channelview.ChannelPage)
    3 Settings  the method and its settings, with a preview; Run       (steps.SettingsStep)
    4 Masks     correct the nucleus and VRC masks; Approve             (OutlinesTab)
    5 Results   counts and measurements of the approved masks          (steps.ResultsPage)

Which image is open is chosen on Home (iris.gui.home), which also lists them. What the tabs do to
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
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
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

from iris import workflow
from iris.errors import IrisError
from iris.gui import common as C
from iris.gui import messages
from iris.gui.app import MARKER_COLOUR, MARKER_LAYER, UNDER_PREFIX
from iris.gui.channelview import PAGES, VRC_NEG, VRC_POS, ChannelPage, swatch
from iris.gui.editing import OutlineEdit
from iris.gui.guided import PREVIEW_LAYERS, PREVIEW_VRC, GuidedPage
from iris.gui.main_panel import IrisPanel
from iris.gui.steps import footer

TITLE = "IRIS"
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
TABS = workflow.STEPS  # ("image", "masks", "results"): a page per step
STEP_TAB = {k: k for k in TABS}  # (workflow step -> its page)
EXTRAS = {  # layers without a layer list: a checkbox each, offered only on these pages
    "nuclei": ("masks", "results"),  # the nucleus mask's outlines
    "VRC": ("masks", "results"),  # the VRC mask (filled)
    "marker mask": ("masks", "results"),  # where the marker stain is positive (only with a marker channel)
    "excluded nuclei": ("masks",),
    "recovered (DAPI + ICP8)": ("masks",),
    "preview: excluded": ("masks",),
}
EXTRA_LABELS = {
    "excluded nuclei": "excluded",
    "recovered (DAPI + ICP8)": "recovered",
    "preview: excluded": "excluded (preview)",
}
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
# keys the drawing tools use (OutlinesTab.key): finish or drop a polygon, delete the selected nucleus
TOOL_KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape, Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
VRC_LAYER = "VRC"  # the VRC mask: each nucleus's VRC, filled
SHOWN_BY_DEFAULT = ("nuclei", "VRC")  # (the other extras start hidden)
MARK_LAYER = "ICP8 marks"  # (Masks: a person's ICP8+ / ICP8- marks)
SELECT_LAYER = "selected nucleus"  # (Masks, the Select tool: the outline of the nucleus it holds)
HANDLE_LAYER = "selected nucleus: points"  # (... and its corner points, to drag)
VRC_COLOUR = "orange"
STYLE = """
QPushButton#primary { background: #3d6fd6; color: white; font-weight: bold; padding: 4px 18px; border-radius: 4px; }
QPushButton#primary:hover { background: #4f80e6; }
QPushButton#primary:disabled { background: #3a3f4b; color: #7d828c; }
QTabBar::tab { padding: 5px 9px; min-width: 0px; }
QTabBar::tab:disabled { color: #5d626c; }
QLabel#status { color: #9aa0aa; }
QPushButton#switch { border: 1px solid #7d828c; border-radius: 4px; padding: 2px 8px; background: #414851;
                     color: #f0f1f2; }
QPushButton#switch:hover { background: #5a6270; border-color: #c8ccd4; }
QPushButton#switch:checked { background: #3d6fd6; border-color: #7da2f0; color: white; }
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
    """The masks of an image, corrected by hand: the nuclei (drawn, erased, moved, reshaped, split,
    merged), their ICP8+ / ICP8- call (flipped by a click), the VRC mask and the marker mask. Tools that
    enclose something work with any shape, as in Fiji: lasso, polygon, oval, brush; the wand outlines
    the bright object at a click. (MasksStep shows one row of tools per sub-step.)"""

    TOOLS = {  # tool: (button, what it does)
        "draw": ("Draw", "Enclose a nucleus that was missed: it becomes a nucleus when you finish."),
        "erase": ("Erase", "Enclose the part of a nucleus that should not be there: it is taken away."),
        "wand": ("Wand", "Click a nucleus that was missed: IRIS outlines the bright object around the click."),
        "select": (
            "Select",
            "Click a nucleus to select it. Drag it to move it (Alt + arrow keys: one pixel at a time; with Shift, "
            "five), drag a corner point to reshape it, Delete removes it, Esc lets go. The list below selects by "
            "number.",
        ),
        "delete": ("Delete", "Click an object that is not a nucleus (debris, a fragment), or enclose several."),
        "split": ("Split", "Cut a nucleus in two: draw a line across it, or enclose the part to cut off."),
        "merge": (
            "Merge",
            "Join the pieces of one nucleus: enclose them, or draw across the seam between them (any nucleus the "
            "shape touches is joined). Or click one piece, then the other. The result is one nucleus shaped of the "
            "pieces. A nucleus inside another: click it, then the outer one, or draw over it.",
        ),
        "toggle": (
            "Flip ICP8+ / ICP8-",
            "Click a nucleus to flip it: ICP8+ becomes ICP8-, ICP8- becomes ICP8+. A dot marks the ones you set "
            "yourself; right-click one to let the threshold decide again.",
        ),
        "draw_vrc": ("Draw", "Enclose a compartment inside a nucleus: it becomes a VRC of that nucleus."),
        "erase_vrc": ("Erase", "Enclose the part of a VRC that should not be there: it is taken away."),
        "wand_vrc": (
            "Wand",
            "Click a compartment: IRIS outlines the bright ICP8 around the click, inside its nucleus.",
        ),
        "delete_vrc": ("Delete", "Click a VRC to take it away (click the nucleus beside its VRCs: all of them)."),
        "move_vrc": ("Move", "Drag a VRC to where it belongs. It stays inside its nucleus."),
        "draw_marker": ("Add", "Enclose an area: it is added to the marker mask."),
        "erase_marker": ("Erase", "Enclose an area: it is taken out of the marker mask."),
        "wand_marker": ("Wand", "Click a bright area of the marker: the connected bright area is added to the mask."),
        "delete_marker": ("Delete", "Click a piece of the marker mask to take the whole piece away."),
        "move_marker": ("Move", "Drag a piece of the marker mask to where it belongs."),
    }
    GROUPS = (
        ("Nuclei", ("draw", "erase", "wand", "select", "delete", "split", "merge")),  # sub-step A of Masks
        ("ICP8", ("toggle",)),  # sub-step B: ICP8+ / ICP8- from the threshold, flipped by a click
        ("VRC", ("draw_vrc", "erase_vrc", "wand_vrc", "move_vrc", "delete_vrc")),  # sub-step C
        # sub-step D (marker channel)
        ("Marker", ("draw_marker", "erase_marker", "wand_marker", "move_marker", "delete_marker")),
    )
    GROUPS_BY_ROW = dict(GROUPS)
    # tools that act on what a shape encloses, and the shapes (as in Fiji: freehand, polygon, oval, brush)
    REGION = ("draw", "erase", "delete", "split", "merge", "draw_vrc", "erase_vrc", "draw_marker", "erase_marker")
    # which of Fiji's selection shapes each tool takes (the first is the one it starts with). A shape is
    # left out where it has no sensible meaning: a line encloses nothing (it only cuts), a brush stroke
    # is no way to say "all of these" or "this part becomes a nucleus of its own".
    ALL_SHAPES = ("lasso", "polygon", "oval", "brush")
    SHAPES_FOR = {
        "draw": ALL_SHAPES,  # what is enclosed (or painted) becomes a nucleus
        "erase": ("brush", "lasso", "polygon", "oval"),  # what is enclosed (or painted over) is taken away
        # (Delete and Merge also act on a plain click, so they leave the polygon out: its clicks are corners)
        "delete": ("lasso", "oval"),  # a click deletes one; a shape, every nucleus mostly inside it
        "split": ("line", "lasso", "polygon"),  # a line cuts along itself; a closed shape cuts off what is inside
        "merge": ("lasso", "oval", "brush"),  # every nucleus the shape touches becomes one (or two clicks)
    }
    MOVES = {"move_vrc": "vrc", "move_marker": "marker"}  # tools that drag one piece of a mask
    WANDS = {"wand": "dapi", "wand_vrc": "icp8", "wand_marker": "marker"}  # tool: the stain it looks at
    SHAPES = {
        "line": ("Line", "Line: drag across the nucleus, from outside it to outside it (Shift: a straight line)."),
        "lasso": ("Lasso", "Lasso: drag around it; it closes when you let go."),
        "polygon": (
            "Polygon",
            "Polygon: click its corners; double-click (or click the first corner, or press Enter) to finish; Esc "
            "starts over.",
        ),
        "oval": ("Oval", "Oval: drag from one corner of its box to the opposite one (Shift: a circle)."),
        "brush": ("Brush", "Brush: paint over it; a click is one dab. With Draw, started inside a nucleus, it "
                           "grows that nucleus."),
    }  # fmt: skip

    def __init__(self, win: IrisWindow):
        super().__init__()
        self.win = win
        self.edit: OutlineEdit | None = None
        self.saved_labels: np.ndarray | None = None  # the mask as last saved (Discard goes back to it)
        self.tool, self.shape = "draw", "lasso"
        self.step_mask, self._step_changed, self._step_undo = None, None, []  # a module step's mask (edit_step)
        self.step_title = ""  # its title while it is shown (the tools' texts name it)
        self.nudge = 1  # pixels the selected nucleus moves per Alt + arrow key (Alt + Shift: 5)
        self._first: list[int] | None = None  # (merge by two clicks: the nuclei at the first click)
        self.poly: list[np.ndarray] = []  # the corners of a polygon being clicked
        self.selected: int | None = None  # the nucleus the Select tool holds
        self.handles: np.ndarray | None = None  # its corner points
        self.calls: dict[int, bool] = {}  # each nucleus's ICP8 call as last measured (label: ICP8+)
        self.means: dict[int, float] = {}  # ... and its mean normalised ICP8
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
            row.setSpacing(3)
            head = QLabel(title, holder)  # (the marker's is the stain's name: MasksStep reads it)
            head.hide()
            self.rows[title], self.heads[title] = holder, head
            for tool in tools:
                label, tip = self.TOOLS[tool]
                b = QPushButton(label)
                b.setCheckable(True)
                b.setToolTip(tip)
                self.group.addButton(b, keys.index(tool))
                self.buttons[tool] = b
                row.addWidget(b)
            if title == "ICP8":
                self.clear_btn = QPushButton("Threshold decides all")
                self.clear_btn.setToolTip("Drop every nucleus you flipped yourself: the threshold decides them again")
                self.clear_btn.clicked.connect(self.clear_marks)
                row.addWidget(self.clear_btn)
            row.addStretch()
            lay.addWidget(holder)
        # the options of the tool in use: its shape, the brush's size, the wand's tolerance
        self.options = QWidget(self)
        orow = QHBoxLayout(self.options)
        orow.setContentsMargins(0, 0, 0, 0)
        orow.setSpacing(3)
        self.shape_label = QLabel("Shape", self.options)
        orow.addWidget(self.shape_label)
        self.shape_group = QButtonGroup(self)
        self.shape_btns: dict[str, QPushButton] = {}
        for name, (label, tip) in self.SHAPES.items():
            b = QPushButton(label, self.options)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, n=name: self.set_shape(n))
            self.shape_group.addButton(b)
            self.shape_btns[name] = b
            orow.addWidget(b)
        self.brush_size = QSpinBox(self.options)
        self.brush_size.setRange(1, 200)
        self.brush_size.setValue(8)
        self.brush_size.setSuffix(" px")
        self.brush_size.setToolTip("The brush's radius, in image pixels")
        orow.addWidget(self.brush_size)
        self.tolerance = QDoubleSpinBox(self.options)
        self.tolerance.setRange(0.05, 0.95)
        self.tolerance.setSingleStep(0.05)
        self.tolerance.setValue(0.5)
        self.tolerance.setPrefix("tolerance ")
        self.tolerance.setToolTip(
            "The wand takes what is at least this much as bright as the clicked point (above the image's dark "
            "level): higher takes more (dimmer edges), lower takes less"
        )
        orow.addWidget(self.tolerance)
        self.overlap_box = QCheckBox("may overlap", self.options)
        self.overlap_box.setChecked(True)
        self.overlap_box.setToolTip(
            "Draw keeps what lies over or inside another nucleus: the two then overlap, each one whole "
            "(signal in the overlap is shared between them). Off: Draw fills empty space only."
        )
        self.overlap_box.toggled.connect(self._overlap_toggled)
        orow.addWidget(self.overlap_box)
        orow.addStretch()
        lay.addWidget(self.options)
        self.rows["Marker"].hide()
        self.buttons["draw"].setChecked(True)
        self.shape_btns["lasso"].setChecked(True)
        self.group.idClicked.connect(lambda k: self.set_tool(keys[k]))
        self.how = QLabel()
        self.how.setWordWrap(True)
        self.how.setStyleSheet("color: gray")
        lay.addWidget(self.how)
        # the nuclei by number, with the Select tool (as Fiji's ROI Manager lists selections)
        self.nuclei_list = QListWidget(self)
        self.nuclei_list.setMaximumHeight(120)
        self.nuclei_list.setToolTip(
            "The nuclei by number, with size and ICP8 call: click one to select it and go to it"
        )
        self.nuclei_list.itemClicked.connect(self._list_clicked)
        self.nuclei_list.hide()
        lay.addWidget(self.nuclei_list)
        self.state = QLabel()
        self.state.setWordWrap(True)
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
        except IrisError:  # (an image that was just deleted)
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
        self.poly, self.calls, self.means = [], {}, {}
        self.select(None)
        self.nuclei_accepted()  # (as opened: what counts as changed is measured from here)
        ws = C.STATE.workspace
        from iris import stats

        line = stats.count_line(stats.run_values(ws, sha)) if ws is not None and sha else ""
        self.counts_run.setText(f"From the settings (as run): {line}" if line else "")
        self.counts_now.setText("")
        self.show_state()
        self.show_marks()
        self.show_review()
        self.recount()

    def channels(self, sha: str) -> np.ndarray:
        """The open image's channels (loaded once per image)."""
        from iris.io import load_channels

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
        in the background, and only the latest of a series of changes is shown. The nuclei's colours
        follow: ICP8+ and ICP8- as measured now (the threshold as shown, and a person's own choices)."""
        ws, sha, e = C.STATE.workspace, C.STATE.sha, self.edit
        if ws is None or sha is None or e is None:
            return self.counts_now.setText("")
        self._count_gen += 1
        gen = self._count_gen
        labels, vrc, under = e.labels.copy(), e.vrc.copy(), e.under.copy()
        marker = None if e.marker is None else e.marker.copy()
        marks = e.current_marks()
        self.counts_now.setText("<b>Now:</b> counting...")

        g = self.win.guided  # (the settings as shown: the ICP8+ threshold counts at once)
        try:
            cfg = g.current() if g.sha == sha and g.resolved is not None else ws.resolve(sha).cfg
        except (IrisError, ValueError):
            cfg = ws.resolve(sha).cfg

        def work():
            from iris import stats

            return stats.mask_table(labels, self.channels(sha), cfg, marks, vrc, under, marker)

        def done(table):
            if gen != self._count_gen:
                return  # (changed again since)
            from iris import stats

            self.counts_now.setText(f"<b>Now:</b> {stats.count_line(stats.of_table(table))}")
            if len(table) and "icp8_pos" in table.columns:
                labs = table["label"].astype(int).tolist()
                self.calls = dict(zip(labs, table["icp8_pos"].astype(bool).tolist(), strict=True))
                if "icp8_mean_norm" in table.columns:
                    self.means = dict(zip(labs, table["icp8_mean_norm"].astype(float).tolist(), strict=True))
            else:
                self.calls, self.means = {}, {}
            self.show_calls()
            self.show_state()
            self.fill_list()

        def failed(err):
            if gen == self._count_gen:
                self.counts_now.setText(f"<b>Now:</b> not counted ({err})")

        C.run_in_background(work, done, failed)

    def show_calls(self) -> None:
        """The nuclei coloured by their ICP8 call as last measured: ICP8+ magenta, ICP8- cyan."""
        layer = self.mask_layer()
        if layer is None or not self.calls:
            return
        from iris.gui.channelview import colour_by_class

        colour_by_class(layer, [k for k, v in self.calls.items() if v], [k for k, v in self.calls.items() if not v])
        for u in self.under_layers():
            u.colormap = layer.colormap

    def clear_marks(self) -> None:
        if self.edit is None:
            return
        n = self.edit.clear_marks()
        self.win.say(f"The threshold decides {n} nuclei again." if n else "You have not flipped any nucleus.")
        self._update()

    def show_marks(self) -> None:
        """A dot on each nucleus the person set themselves: orange ICP8+, blue ICP8-."""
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

    # ---- the tool in use ---------------------------------------------------------------------------
    def set_tool(self, tool: str) -> None:
        self.tool, self._first = tool, None
        self.cancel()
        if tool != "select":
            self.select(None)
        self.buttons[tool].setChecked(True)
        if tool in self.REGION and self.shape not in self.shapes_for(tool):
            self.shape = self.shapes_for(tool)[0]  # (the shape in use has no meaning for this tool)
            self.shape_btns[self.shape].setChecked(True)
        self._show_options()
        if hasattr(self, "state"):
            self.show_state()
        self.win.drawing_tool_changed()

    def shapes_for(self, tool: str) -> tuple[str, ...]:
        """The shapes a tool takes (the VRC and marker tools: every closed shape and the brush)."""
        return self.SHAPES_FOR.get(tool, self.ALL_SHAPES)

    def set_shape(self, shape: str) -> None:
        self.shape = shape
        self.cancel()
        self.shape_btns[shape].setChecked(True)
        self._show_options()

    def _show_options(self) -> None:
        """Only the options of the tool in use are offered, and the line under them says how to use it."""
        region, wand = self.tool in self.REGION, self.tool in self.WANDS
        self.shape_label.setVisible(region)
        for name, b in self.shape_btns.items():
            b.setVisible(region and name in self.shapes_for(self.tool))
        self.brush_size.setVisible(region and self.shape == "brush")
        self.tolerance.setVisible(wand)
        self.overlap_box.setVisible(self.tool == "draw")
        self.options.setVisible(region or wand)
        how = self.TOOLS[self.tool][1]
        if self.step_mask is not None or self.step_title:  # (a step a module adds: the tools work on its mask)
            how = {
                "draw_marker": f"Enclose an area: it is added to the {self.step_title} mask.",
                "erase_marker": f"Enclose an area: it is taken out of the {self.step_title} mask.",
                "delete_marker": f"Click a piece of the {self.step_title} mask to take the whole piece away.",
            }.get(self.tool, how)
        if region:
            how += " " + self.SHAPES[self.shape][1]
        self.how.setText(how)
        self.nuclei_list.setVisible(self.tool == "select")
        if self.tool == "select":
            self.fill_list()

    def drags(self) -> bool:
        """The tool uses dragging (so dragging must not pan the image)."""
        return self.tool in self.REGION or self.tool == "select" or self.tool in self.MOVES

    def cancel(self) -> None:
        """Drop a shape that is being made (a polygon's corners so far)."""
        self.poly = []
        if hasattr(self.win, "viewer"):
            self.show_path([])

    def show_state(self) -> None:
        if self.edit is None:
            self.state.setText("No masks yet: run the image first.")
        else:
            m = self.edit.current_marks()
            marked = f" · set by you: ICP8+ {sum(m.values())}, ICP8- {len(m) - sum(m.values())}" if m else ""
            if self.edit.n_overlapping():
                marked = f" · {self.edit.n_overlapping()} overlapping" + marked
            spread = ""
            if self.tool == "toggle" and self.means:
                v = np.array(list(self.means.values()))
                spread = (
                    f"<br>Mean ICP8 of the nuclei (0 to 1): lowest {v.min():.2f}, middle {np.median(v):.2f}, "
                    f"highest {v.max():.2f}"
                )
            self.state.setText(
                f"<b>{self.edit.n_nuclei} nuclei</b>, {self.edit.n_vrc()} with VRCs{marked}"
                + (" · <span style='color:#e8a33d'>unsaved</span>" if self.unsaved() else "")
                + spread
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
                from iris.gui.channelview import one_colour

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
            if self.selected is not None:
                self.select(self.selected if self.edit.full(self.selected).any() else None)
        self.show_state()
        self.show_marks()

    # ---- what is drawn over the image while a tool is used --------------------------------------------
    def _zoom(self) -> float:
        return max(float(getattr(camera(self.viewer), "zoom", 1.0) or 1.0), 0.01)

    def show_path(self, path, width: float | None = None, closed: bool = False) -> None:
        """The line being drawn, while a shape is made (an empty path takes it away). It is drawn
        anew each time: a napari shapes layer that was emptied forgets that it holds paths and how
        wide and what colour they are. The line is 2.5 screen pixels wide at any zoom; width: in image
        pixels instead (the brush's stroke, see-through)."""
        pts = np.asarray(path, float).reshape(-1, 2) if len(path) else np.empty((0, 2))
        if closed and len(pts) > 2:
            pts = np.vstack([pts, pts[:1]])
        if len(pts) == 1 and width:
            pts = np.vstack([pts, pts + (0, 0.01)])  # (one dab of the brush)
        data = [pts] if len(pts) > 1 else []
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
            colour = (1.0, 1.0, 0.0, 0.45) if width else "yellow"
            layer.add_paths(data, edge_color=colour, edge_width=width or max(1.0, 2.5 / self._zoom()),
                            face_color="transparent")  # fmt: skip
        if layer is not self.viewer.layers[-1]:  # on top of everything
            self.viewer.layers.move(self.viewer.layers.index(layer), len(self.viewer.layers))
        layer.visible = True
        self.win.drawing_tool_changed()  # (napari switches panning back on when the layers change)

    def select(self, lab: int | None, points: np.ndarray | None = None) -> None:
        """Hold a nucleus with the Select tool: its outline in white with its corner points to drag
        (points: the outline to show instead, while it is moved or reshaped). None lets go."""
        from iris.gui.editing import outline_of

        self.selected = lab if lab and self.edit is not None else None
        if self.selected is None:
            self.handles = None
        elif points is not None:
            self.handles = np.asarray(points, float)
        else:
            self.handles = outline_of(self.edit.full(self.selected))
            if self.handles is None:
                self.selected = None
        v = self.viewer
        for name in (SELECT_LAYER, HANDLE_LAYER):
            if name in v.layers:
                v.layers.remove(name)
        if self.selected is not None and self.handles is not None:
            zoom = self._zoom()
            closed = [np.vstack([self.handles, self.handles[:1]])]
            line = v.add_shapes(closed, shape_type="path", name=SELECT_LAYER, edge_color="white",
                                edge_width=max(1.0, 2.0 / zoom), face_color="transparent")  # fmt: skip
            dots = v.add_points(self.handles, name=HANDLE_LAYER, size=max(2.0, 9.0 / zoom), face_color="white",
                                border_color="black", border_width=0.15)  # fmt: skip
            for ly in (line, dots):
                ly.mode = "pan_zoom"
                ly.blending = "translucent_no_depth"
        self.win.drawing_tool_changed()
        row = next((i for i in range(self.nuclei_list.count())
                    if self.nuclei_list.item(i).data(Qt.ItemDataRole.UserRole) == self.selected), -1)  # fmt: skip
        self.nuclei_list.setCurrentRow(row)

    def fill_list(self) -> None:
        """The nuclei by number (only while the Select tool shows the list)."""
        if not self.nuclei_list.isVisibleTo(self) or self.edit is None:
            return
        labs, sizes = np.unique(self.edit.labels[self.edit.labels > 0], return_counts=True)
        self.nuclei_list.blockSignals(True)
        self.nuclei_list.clear()
        for lab, n in zip(labs.tolist(), sizes.tolist(), strict=True):
            call = {True: " · ICP8+", False: " · ICP8-"}.get(self.calls.get(lab), "")
            mean = f" · mean ICP8 {self.means[lab]:.2f}" if lab in self.means else ""
            item = QListWidgetItem(f"{lab} · {n:,} px{call}{mean}")
            item.setData(Qt.ItemDataRole.UserRole, int(lab))
            self.nuclei_list.addItem(item)
            if lab == self.selected:
                self.nuclei_list.setCurrentItem(item)
        self.nuclei_list.blockSignals(False)

    def _list_clicked(self, item) -> None:
        """A nucleus chosen in the list: selected, and brought to the middle of the view."""
        lab = item.data(Qt.ItemDataRole.UserRole)
        if self.edit is None or not lab:
            return
        self.select(int(lab))
        ys, xs = np.nonzero(self.edit.labels == lab)
        if len(ys):
            cam = camera(self.viewer)
            c = list(cam.center)
            c[-2], c[-1] = float(ys.mean()), float(xs.mean())
            cam.center = tuple(c)

    # ---- the mouse and the keys ----------------------------------------------------------------------
    def mouse(self, viewer, event):
        """A press on the image, and what follows until the button is let go (a generator, as napari
        calls it): a click, or a drag that makes a shape, moves a nucleus or one of its corner points."""
        start = np.asarray(event.position[-2:], float)
        zoom = self._zoom()
        right = event.button == 2
        shift = "shift" in _mods(event)
        tool, shape = self.tool, self.shape if self.tool in self.REGION else None
        if right and tool != "toggle":
            return
        self.win.drawing_tool_changed()  # (no panning while a tool that drags is in use, whatever napari set)
        grab = None  # Select: the corner point that is dragged, or "move"
        if tool == "select" and self.edit is not None:
            near = (
                np.hypot(*(self.handles - start).T) * zoom
                if self.selected is not None and self.handles is not None
                else np.array([])
            )
            if len(near) and near.min() <= 9:
                grab = int(near.argmin())
            else:
                lab = self.edit.label_at(*start)
                if lab != self.selected:
                    self.select(lab or None)
                grab = "move" if lab else None
        if tool in self.MOVES and self.step_mask is not None:
            return self.win.say("For this mask: Add or Erase with a shape, or Delete with a click.")
        if tool in self.MOVES and self.edit is not None:  # drag one VRC or one piece of the marker mask
            from iris.gui.editing import outline_of

            piece = self.edit.piece_at(self.MOVES[tool], *start)
            ghost = None if piece is None else outline_of(piece)
            if ghost is None:
                return self.win.say("Press on the piece to move, and drag it.")
            yield
            while event.type == "mouse_move":
                self.show_path(ghost + (np.asarray(event.position[-2:], float) - start), closed=True)
                yield
            self.show_path([])
            dy, dx = np.asarray(event.position[-2:], float) - start
            ok = self.edit.move_piece(self.MOVES[tool], *start, dy, dx)
            self.win.say("Moved." if ok else "Not moved: drag it further, and keep a VRC inside its nucleus.")
            if ok:
                self._update()
            return
        path, moved = [start], False
        base = None if self.handles is None else self.handles.copy()
        if shape == "brush":
            self.show_path(path, width=2 * self.brush_size.value())
        yield
        while event.type == "mouse_move":
            p = np.asarray(event.position[-2:], float)
            if np.hypot(*(p - start)) * zoom > 4:  # more than about 4 screen pixels: a drag
                moved = True
            if shape == "line" and "shift" in _mods(event) and moved:
                path = [start, p]  # (a straight line)
                self.show_path(path)
            elif shape in ("lasso", "brush", "line") and np.hypot(*(p - path[-1])) * zoom >= 1.5:  # (every 1.5 px)
                path.append(p)
                if shape == "brush":
                    self.show_path(path, width=2 * self.brush_size.value())
                else:
                    self.show_path(path, closed=shape == "lasso")
            elif shape == "oval" and moved:
                from iris.gui.editing import oval

                path = list(oval(start, p, circle="shift" in _mods(event)))
                self.show_path(path, closed=True)
            elif grab is not None and moved and base is not None:
                if grab == "move":
                    self.select(self.selected, base + (p - start))
                else:
                    pts = base.copy()
                    pts[grab] = p
                    self.select(self.selected, pts)
            yield
        end = np.asarray(event.position[-2:], float)
        if tool == "select":
            if grab is not None and moved and self.selected is not None and self.edit is not None:
                lab = self.selected
                ok = self.edit.move(lab, *(end - start)) if grab == "move" else self.edit.reshape(lab, self.handles)
                self.win.say(("Moved." if grab == "move" else "Reshaped.") if ok else "Not changed.")
                self.select(lab)
                self._update()
            return
        if shape == "polygon":
            return self.polygon_click(start)
        if shape == "brush" and not (tool in ("merge", "delete") and not moved):  # (those two: a click is a click)
            from iris.gui.editing import stroke

            shape_of = self.edit.labels.shape if self.edit is not None else (1, 1)
            return self.finish(start, stroke(path, self.brush_size.value(), shape_of), True, brush=True)
        self.finish(start, path, moved, ("Shift",) if shift else (), 2 if right else 1, line=shape == "line")

    def polygon_click(self, p: np.ndarray) -> None:
        """A click with the polygon: one more corner; on the first corner again, the polygon is finished."""
        zoom = self._zoom()
        if len(self.poly) >= 3 and np.hypot(*(p - self.poly[0])) * zoom <= 9:
            return self.polygon_done()
        if self.poly and np.hypot(*(p - self.poly[-1])) * zoom < 2:
            return  # (the same spot twice: the second press of a double-click)
        self.poly.append(np.asarray(p, float))
        self.show_path(self.poly)

    def polygon_done(self) -> None:
        pts, self.poly = self.poly, []
        if len(pts) < 3:
            self.show_path([])
            return self.win.say("A polygon needs at least three corners.")
        self.finish(pts[0], np.asarray(pts), True)

    def hover(self, viewer, event) -> None:
        """The mouse moves over the image with no button down: the polygon's next side follows it."""
        if self.poly and self.tool in self.REGION and self.shape == "polygon":
            self.show_path([*self.poly, np.asarray(event.position[-2:], float)])

    def double_click(self, viewer, event) -> None:
        if self.poly and self.tool in self.REGION and self.shape == "polygon":
            self.polygon_done()

    def key(self, key) -> bool:
        """Enter finishes a polygon, Esc drops it (or lets a selected nucleus go), Delete removes the
        selected nucleus. True if the key was used."""
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.poly:
            self.polygon_done()
            return True
        if key == Qt.Key.Key_Escape and (self.poly or self.selected is not None):
            self.cancel()
            self.select(None)
            return True
        if key in ARROWS and self.tool == "select" and self.selected is not None:  # (Alt + arrow: see eventFilter)
            dy, dx = ARROWS[key]
            lab = self.selected
            if self.edit.move(lab, dy * self.nudge, dx * self.nudge):
                self.select(lab)
                self._update()
            return True
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.tool == "select" and self.selected is not None:
            ys, xs = np.nonzero(self.edit.labels == self.selected)
            if len(ys) and self.edit.delete_at(ys[0], xs[0]):
                self.select(None)
                self.win.say("Nucleus deleted.")
                self._update()
            return True
        return False

    def _wand(self, y: float, x: float):
        """What the wand finds at a click, in the stain of the mask being edited (None, with the
        reason said, when it finds nothing usable)."""
        from iris.gui.editing import wand

        ws, sha = C.STATE.workspace, C.STATE.sha
        stain = self.WANDS[self.tool]
        try:
            cfg = ws.resolve(sha).cfg
            inp = cfg.input
            index = {"dapi": inp.dapi_channel, "icp8": inp.vrc_channel, "marker": inp.neuron_channel}[stain]
            image = self.channels(sha)[index]
        except (IrisError, AttributeError, IndexError, TypeError, OSError) as e:
            return self.win.say(f"The wand cannot read the image: {e}")
        region = wand(image, y, x, self.tolerance.value())
        if region is None:
            return self.win.say("Nothing bright here: click on the object.")
        if region.sum() > 0.2 * region.size:
            return self.win.say("That takes in a large part of the image: click on the object, or lower the tolerance.")
        return region

    def finish(
        self, start, path, moved: bool, modifiers: tuple = (), button: int = 1, brush: bool = False, line: bool = False
    ) -> None:
        """A click (moved=False) or a finished shape (path: an outline [(y, x), ...] or a bool image;
        brush: it was painted; line: an open line, which only Split takes), with the current tool."""
        self.show_path([])
        if self.edit is None:
            return self.win.say("No outlines to edit: run this image first.")
        y, x = start
        region = np.asarray(path) if moved else None
        if self.step_mask is not None:  # (a step a module adds: its mask, not IRIS's)
            return self._finish_step(y, x, region, moved)
        if self.tool == "draw" and moved:
            on = self.edit.label_at(y, x) if brush else 0
            if on:  # the brush, started inside a nucleus: that nucleus grows
                self.win.say(
                    "Nucleus grown." if self.edit.grow(on, region) else "Nothing added: paint over empty space."
                )
            else:
                lab = self.edit.draw(region)
                self.win.say("New nucleus added." if lab else "Nothing filled: enclose empty space.")
        elif self.tool == "erase" and moved:
            n = self.edit.erase(region)
            self.win.say(f"Erased from {n} {'nucleus' if n == 1 else 'nuclei'}." if n else "Nothing erased.")
        elif self.tool == "split" and moved:
            new = self.edit.split(region) if line else self.edit.split_lasso(region)
            nothing = (
                "Nothing split: draw the line right across a nucleus, from outside it to outside it."
                if line
                else "Nothing split: enclose the part of a nucleus to cut off."
            )
            self.win.say(f"Split: {len(new)} new {'nucleus' if len(new) == 1 else 'nuclei'}." if new else nothing)
        elif self.tool == "merge" and moved:
            lab = self.edit.merge_lasso(region)
            self._first = None
            self.win.say(
                "Merged."
                if lab
                else "Nothing merged: the shape has to touch at least two nuclei (or click one, then the other)."
            )
        elif self.tool == "delete" and moved:
            n = self.edit.delete_in(region)
            self.win.say(
                f"Deleted {n} {'nucleus' if n == 1 else 'nuclei'}."
                if n
                else "Nothing deleted: enclose whole nuclei (or click one)."
            )
        elif self.tool == "delete" and not moved:
            if not self.edit.delete_at(y, x):
                self.win.say("Click inside an outline to delete it.")
        elif self.tool in self.WANDS and not moved and self.step_mask is not None:
            self.win.say("For this mask: Add or Erase with a shape, or Delete with a click.")
        elif self.tool in self.WANDS and not moved:
            if self.tool == "wand" and self.edit.label_at(y, x):
                return self.win.say("That nucleus is outlined already.")
            found = self._wand(y, x)
            if found is None:
                return
            if self.tool == "wand":
                lab = self.edit.draw(found)
                self.win.say("New nucleus added." if lab else "Nothing added there.")
            elif self.tool == "wand_vrc":
                lab = self.edit.draw_vrc(found)
                self.win.say("VRC added." if lab else "Nothing added: click a compartment inside a nucleus.")
            else:
                self.win.say("Marker mask changed." if self.edit.draw_marker(found) else "Nothing added there.")
        elif self.tool == "draw_vrc" and moved:
            lab = self.edit.draw_vrc(region)
            self.win.say("VRC drawn." if lab else "Nothing drawn: enclose a compartment inside a nucleus.")
        elif self.tool == "erase_vrc" and moved:
            self.win.say("VRC erased." if self.edit.erase_vrc(region) else "Nothing erased.")
        elif self.tool == "delete_vrc" and not moved:
            if not self.edit.delete_vrc(y, x):
                self.win.say("Click a nucleus that has a VRC.")
            else:
                self.win.say("VRC removed.")
        elif self.tool in ("draw_marker", "erase_marker") and moved:
            done = (self.edit.draw_marker if self.tool == "draw_marker" else self.edit.erase_marker)(region)
            if done and not self.win.view.on(MARKER_LAYER):
                self.win.view.extra_boxes[MARKER_LAYER].setChecked(True)  # (what was changed is shown)
            self.win.say("Marker mask changed." if done else "Nothing changed: enclose an area.")
        elif self.tool == "delete_marker" and not moved:
            self.win.say("Piece removed." if self.edit.delete_marker(y, x) else "Click a piece of the marker mask.")
        elif self.tool == "toggle" and not moved:
            lab = self.edit.label_at(y, x)
            if not lab:
                return self.win.say("Click inside a nucleus.")
            if button == 2:
                self.edit.mark(y, x, None)
                self.win.say("The threshold decides this nucleus again.")
            elif self.calls.get(lab, False) and (self.edit.vrc == lab).any():
                return self.win.say("This nucleus holds a VRC, so it is ICP8+. Delete its VRC first (the VRC mask).")
            else:
                _, now = self.edit.toggle(y, x, self.calls)
                self.calls[lab] = now
                self.show_calls()  # (at once; the counts follow)
                self.win.say("Set to ICP8+." if now else "Set to ICP8-.")
        elif self.tool == "merge" and not moved:
            here = self.edit.labels_at(y, x)  # (the nucleus on top, then any hidden under it)
            if not here:
                return self.win.say("Click inside an outline.")
            if self._first is None:
                self._first = here
                return self.win.say("Now click the other piece.")
            pair = self.edit.pair_at(self._first, here)
            if pair is None:  # (the same nucleus again, and nothing lies under it)
                self._first = here
                return self.win.say("That is the same nucleus: now click the other piece.")
            self.edit.merge(*pair)
            self._first = None
            self.win.say("Merged.")
        self._update()

    # ---- the mask of a step a module adds (iris.steps): drawn on with the marker tools ---------------
    def edit_step(self, mask: np.ndarray | None, changed=None) -> None:
        """Work on a module step's mask with Add / Erase / Delete (None: back to IRIS's own masks).
        changed(mask) is called after each change (it saves the mask and shows it)."""
        self.step_mask = None if mask is None else np.asarray(mask).astype(np.int32).copy()
        self._step_changed, self._step_undo = changed, []
        for tool in ("wand_marker", "move_marker"):  # (not for a module step's mask: Add, Erase, Delete)
            self.buttons[tool].setVisible(not self.step_title)

    def _finish_step(self, y: float, x: float, region, moved: bool) -> None:
        from skimage import measure as _measure

        mask, before = self.step_mask, self.step_mask.copy()
        if self.tool in ("draw_marker", "erase_marker") and moved:
            inside = self.edit._inside(region)
            if inside is None or not inside.any():
                return self.win.say("Nothing changed: enclose an area.")
            mask[inside] = (int(mask.max()) + 1) if self.tool == "draw_marker" else 0
        elif self.tool == "delete_marker" and not moved:
            r, c = int(round(y)), int(round(x))
            if not (0 <= r < mask.shape[0] and 0 <= c < mask.shape[1]) or not mask[r, c]:
                return self.win.say("Click a piece of the mask.")
            pieces = _measure.label(mask > 0)
            mask[pieces == pieces[r, c]] = 0
        else:
            return self.win.say("For this mask: Add or Erase with a shape, or Delete with a click.")
        if np.array_equal(mask, before):
            return self.win.say("Nothing changed.")
        self._step_undo.append(before)
        del self._step_undo[:-30]
        if self._step_changed is not None:
            self._step_changed(mask)
        self.win.say("Mask changed.")

    def undo(self) -> None:
        if self.step_mask is not None:
            if self._step_undo:
                self.step_mask = self._step_undo.pop()
                if self._step_changed is not None:
                    self._step_changed(self.step_mask)
            return
        if self.edit is not None and self.edit.undo():
            self._update()

    def discard(self) -> None:
        """Back to the mask as it was saved (or as IRIS made it)."""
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
        self.poly = []
        self.select(None)
        self._update()
        self.show_path([])

    def show_review(self) -> None:
        """Where the image's masks stand (approved, a draft waiting, not reviewed), and what Approve does."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        r = None
        if ws is not None and sha is not None:
            try:
                r = ws.review(sha)
            except IrisError:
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
        from iris.gui.steps import approve_masks

        done = self.save(approve=True) if self.unsaved() else approve_masks(self.win, self)
        if done:
            self.win.show_tab("results")
            self.win.results.accepted()

    def withdraw(self) -> None:
        try:
            said = C.STATE.workspace.withdraw_approval(C.STATE.sha)
        except IrisError as e:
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
        extra = f", with {len(marks)} nuclei whose ICP8 call you set" if marks else ""
        self.win.say(f"Corrections saved and approved{extra}." if approve
                     else f"Corrections saved as a draft{extra}: not used until approved.")  # fmt: skip
        return True


# =============================================================================================
class ViewBar(QWidget):
    """One row under the image: each stain on or off, each mask on or off and filled or outlined,
    what the colours mean, and a View menu (brightness of each stain, outline width; the lock against
    panning and zooming, the arrow keys' step). Every widget is made with this bar as its parent: a
    widget shown before it has a parent becomes a window of its own."""

    FILLED_BY_DEFAULT = {"nuclei": False, "VRC": True, "marker mask": False}  # (filled or outlined)
    STEPS = (("Small steps", 0.05), ("Medium steps", 0.15), ("Large steps", 0.4))  # share of the view per press
    LOCK_TEXT = {True: "\U0001f512 Locked", False: "\U0001f513 Lock"}  # (the button says what the view is now)
    FILL_TEXT = {True: "\u25a0 Filled", False: "\u25a1 Outline"}  # (the switch says what the mask is shown as now)

    def __init__(self, win: IrisWindow):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(2)
        lay = QHBoxLayout()  # the stains and the masks, each on or off (a mask: filled or outlines)
        outer.addLayout(lay)
        # the lock: always the first thing in the row, whatever stains and masks follow it
        self.lock = QPushButton(self.LOCK_TEXT[False], self)
        self.lock.setObjectName("switch")
        self.lock.setCheckable(True)
        self.lock.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lock.setToolTip(
            "Lock the view: the mouse no longer pans or zooms the image (clicks still draw). The arrow keys still "
            "move it, and Ctrl + Up / Ctrl + Down still zoom in and out."
        )
        self.lock.toggled.connect(self._lock_toggled)
        lay.addWidget(self.lock)
        self.box_row = QHBoxLayout()
        lay.addLayout(self.box_row)
        lay.addStretch()
        self.legend = QLabel("", self)  # (a row of its own: what the colours mean)
        outer.addWidget(self.legend)
        self.boxes: list[QCheckBox] = []
        self.base: dict[str, tuple[float, float]] = {}
        self.extra_on: dict[str, bool] = {}  # remembered between images
        self.extra_boxes: dict[str, QCheckBox] = {}
        self.filled: dict[str, bool] = dict(self.FILLED_BY_DEFAULT)  # remembered between images
        self.fill_btns: dict[str, QPushButton] = {}
        self.bright: dict[str, int] = {}  # channel layer name: brightness (%), remembered between images
        self.sliders: dict[str, QSlider] = {}
        self._slider_actions: list[QWidgetAction] = []
        self.menu_btn = QToolButton(self)
        self.menu_btn.setText("View")
        self.menu_btn.setToolTip("Brightness of each stain, outline width, and the arrow keys' step")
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

    def _lock_toggled(self, on: bool) -> None:
        self.lock.setText(self.LOCK_TEXT[on])
        self.win.drawing_tool_changed()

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
            b.setText(self.FILL_TEXT[on])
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
                btn = QPushButton(self.FILL_TEXT[self.is_filled(name)], self)  # (a button that looks like one)
                btn.setObjectName("switch")
                btn.setCheckable(True)
                btn.setChecked(self.is_filled(name))
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setToolTip(f"Click to switch: the {text} mask filled in, or as outlines only")
                btn.toggled.connect(lambda on, n=name: self.set_filled(n, on))
                self.box_row.addWidget(btn)
                self.fill_btns[name] = btn
        for name in self.sliders:
            self.set_brightness(name, self.sliders[name].value())
        self.show_for(self.win.current_tab())

    def show_for(self, tab: str) -> None:
        """Only what belongs to this page is offered; the Image page has its own channel controls."""
        for name, box in self.extra_boxes.items():
            offered = tab in EXTRAS[name] and name not in getattr(self, "absent", ())
            box.setVisible(offered)
            if name in self.fill_btns:
                self.fill_btns[name].setVisible(offered)
        for b in self.boxes:
            if b not in self.extra_boxes.values():
                b.setVisible(tab != "image")

    def checked(self, name: str) -> bool:
        return next((b.isChecked() for b in self.boxes if b.text() == name), True)

    def set_available(self, name: str, there: bool, why: str = "") -> None:
        """An extra layer's tick box can be used only when there is something to show: without, it
        is greyed out and its tooltip says why (it used to tick and untick over nothing)."""
        box = self.extra_boxes.get(name)
        if box is None:
            return
        box.setEnabled(there)
        box.setToolTip(EXTRA_TIPS[name] if there else why)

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
class IrisWindow(QMainWindow):
    def __init__(self, viewer=None, canvas: QWidget | None = None):
        """viewer: a napari ViewerModel; canvas: the widget that draws it (None in tests)."""
        super().__init__()
        from napari.components import ViewerModel

        from iris.gui.lightview import ImageTray
        from iris.gui.method_settings import SettingsTab
        from iris.gui.steps import ImagePage, MasksStep, ResultsPage, SettingsStep

        self.setWindowTitle(TITLE)
        self.home = None  # the main menu (iris.gui.home), when the app runs with one
        self.viewer = viewer if viewer is not None else ViewerModel(title=TITLE)
        self.asker = C.Asker(self)
        self._split_by_hand = False  # the person has dragged the divider between image and side panel
        self.page_windows: list = []
        self.method_windows: dict = {}  # method id -> MethodWindow
        self.compare_windows: list = []
        self.guided = GuidedPage(self.viewer)
        self.images = IrisPanel(self.viewer, guided=self.guided)  # the image list: shown on Home
        self.images.confirm_leave = self.confirm_leave
        self.images.on_say.append(self._show_message)
        self.images.toast_on = self._toast_window
        self.images.on_ran.append(self._ran)
        self.images.on_running.append(self._run_going)
        self.method_box = QComboBox()  # (step 2 shows it)
        self.method_box.setToolTip("The method that finds and calls the nuclei. Each keeps its own results; one "
                                   "that does not fit this image's stains is greyed out.")  # fmt: skip
        self.method_box.activated.connect(self._method_chosen)
        self.methods_menu, self.analyses_menu = QMenu(self), QMenu(self)
        self.ask_menu = QMenu("Ask the assistant", self)  # (one entry per request: iris.ai.prompts)
        self.ask_menu.aboutToShow.connect(lambda: self.fill_ask_menu(self.ask_menu))
        self.fill_ask_menu(self.ask_menu)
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
        self.settings = SettingsTab(self.guided, self.viewer)  # (IRIS's own settings, or a module method's)
        self.settings.method_page.saved.connect(self.images._settings_saved)
        self.guided.preview_changed.connect(self._apply_tab)
        for page in (self.guided, self.settings.method_page):
            page.edited.connect(lambda: self.settings_step.refresh(self.open_row()))
        # step 1: the image as it is (what is known about it, each channel as it is) and naming its channels
        self.image_page = ImagePage(self)
        self.channels_page = QWidget()
        c_lay = QVBoxLayout(self.channels_page)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.addWidget(self.image_page)
        c_lay.addWidget(self.raw, 1)
        from .planbox import PlanBox

        self.plan_box = PlanBox(self)  # what to run on the image, among what fits its stains
        c_lay.addWidget(self.plan_box)
        self.set_channels_btn = set_channels = QPushButton("Change stains...")
        set_channels.setToolTip("Say again which stain is in which channel of this image")
        set_channels.clicked.connect(self.choose_stains)
        self.channels_ok_btn = QPushButton("Choose stains...")
        self.channels_ok_btn.setToolTip("Say which stain is in each channel (nothing is guessed): needed before the "
                                        "image can be counted. Once chosen: on to what to run")  # fmt: skip
        self.channels_ok_btn.clicked.connect(self.confirm_channels)
        c_lay.addLayout(footer(set_channels, submit=self.channels_ok_btn))
        self.settings_step = SettingsStep(self, self.settings)
        self.masks_step = MasksStep(self, self.settings_step, self.outlines)  # step 2: nuclei, then VRC and marker
        self.guided.edited.connect(self.outlines._count_timer.start)  # (the counts follow the ICP8 call's settings)
        self.results = self.statistics = ResultsPage(self)
        pages = (self.channels_page, self.masks_step, self.results)
        for w, key in zip(pages, TABS, strict=True):
            self.tabs.addTab(scrolling(w), f"{TABS.index(key) + 1} {workflow.LABELS[key]}")
        self._tab = 0
        self.tabs.currentChanged.connect(self._tab_changed)
        from iris.gui.agentbar import AgentBar

        self.agent = AgentBar(self)  # an AI agent's work on the open image (locks it while it works)
        r_lay.addWidget(self.agent)  # (just above the steps)
        from iris.gui.regionsbar import RegionStrip

        self.regions = RegionStrip(self)  # the low-confidence places of the open image's masks, as pictures
        r_lay.addWidget(self.regions)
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
        self.viewer.mouse_move_callbacks.append(self._hover)
        self.viewer.mouse_double_click_callbacks.append(self._double_click)
        # napari switches panning with the mouse back on whenever the active layer changes (a layer
        # added, removed or moved, e.g. the line being drawn): the tool in use decides again at once
        cam = camera(self.viewer)
        cam.events.mouse_pan.connect(lambda e=None: self.drawing_tool_changed())
        cam.events.mouse_zoom.connect(lambda e=None: self.drawing_tool_changed())
        self.viewer.layers.events.inserted.connect(self._layer_added)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)  # (arrow keys move the image: eventFilter)
        self.update_steps()
        self._tab_changed(0)

    def setStyleSheet(self, sheet: str) -> None:  # noqa: N802 (Qt name)
        """napari's theme (set by open_window) with IRIS's few rules after it."""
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
        self.methods_menu.setTitle("About the methods")
        self.analyses_menu.setTitle("Analyses of every image")  # (one image's: its Results page)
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
            "Ask an AI about this workspace: opens the assistant chosen in AI setup (Claude, OpenCode or Claude Code)"
        )
        menu.addAction("AI setup...", self.show_connect).setToolTip(
            "Which assistant the Assistant button opens, adding IRIS to it, and what an AI may see"
        )
        menu.addAction(
            "Mobile device link (lablink)...", lambda: self.for_open(self.images.metadata_from_phone)
        ).setToolTip(
            "Metadata for the open image from the lablink app on a phone or a tablet: scan the QR code, check "
            "what arrived, accept"
        )
        menu.addSeparator()
        menu.addAction("Messages", self.show_history).setToolTip("Every message of this session, with its time")
        menu.addMenu(self.ask_menu)
        self.save_mask_menu = QMenu("Save a mask as...", menu)
        self.save_mask_menu.setToolTipsVisible(True)
        self.save_mask_menu.aboutToShow.connect(self._fill_save_masks)
        menu.addMenu(self.save_mask_menu)
        menu.addAction("Save a picture of this view...", self.save_view).setToolTip(
            "The image as it is shown now (this zoom, these channels and masks) as a PNG file; it starts in the "
            "workspace's snapshots folder"
        )
        menu.addAction("Snapshots folder", self.open_snapshots).setToolTip(
            "Open the workspace's snapshots folder: the pictures (PNG files) an assistant took of your images"
        )
        menu.addAction("Graph of this image...", self.show_graph).setToolTip(
            "A picture of what the open image's results are made of: its stains, the methods they lead to (offered, "
            "chosen, run) and the analyses (waiting, ready, done), with a line for what needs what"
        )
        menu.addAction("Health check...", self.show_health).setToolTip(
            "Whether IRIS's parts are up and agree: this app, the assistant and its connection (on this "
            "workspace? this version?), images locked by an agent or a run, the logs, the last crash"
        )
        menu.addAction("Logs folder", self.open_logs).setToolTip(
            "Open the folder of IRIS's log files (iris.log, the StarDist helper's log)"
        )
        menu_btn.setMenu(menu)
        self.tools_menu = menu
        row.addWidget(menu_btn)
        return row

    def fill_methods(self) -> None:
        """Step 2 says which counting method its masks are of. The methods are chosen on step 1
        (Methods for this image): the box lists the counting methods ticked there, and is a plain
        label when there is one (with several, it switches between them)."""
        from iris import plan
        from iris.modules.manager import ModuleManager

        ws = C.STATE.workspace
        self.method_box.blockSignals(True)
        self.method_box.clear()
        if ws is not None:
            try:
                mm = ModuleManager(ws.root)
                active = mm.shown()
                counting = {m.id: m for m in mm.methods()}
                ticked = [m for m in plan.get(ws, C.STATE.sha)["methods"] if m in counting] if C.STATE.sha else []
                for name in dict.fromkeys([*ticked, active] if active in counting else ticked) or list(counting):
                    m = counting[name]
                    self.method_box.addItem(m.id, m.id)
                    tip = f"{m.title} (stains: {', '.join(m.stains) or 'any'})"
                    self.method_box.setItemData(self.method_box.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
                self.method_box.setCurrentIndex(max(self.method_box.findData(active), 0))
                self.method_box.setToolTip("The counting method these masks are of. Methods are chosen on step 1 "
                                           "(Methods for this image); with several ticked, switch here.")  # fmt: skip
            except IrisError as e:
                self.method_box.addItem("(modules: see Modules)", None)
                self.method_box.setToolTip(str(e))
        self.method_box.setEnabled(self.method_box.count() > 1)
        self.method_box.blockSignals(False)

    def _method_chosen(self, index: int) -> None:
        self.use_method(self.method_box.itemData(index))

    def use_method(self, method: str | None) -> bool:
        """Make a counting method the one this window shows. False if it stayed as it was."""
        from iris.modules.manager import ModuleManager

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
        except IrisError as e:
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
        for w in [*self.method_windows.values(), *self.compare_windows]:
            w.close()
        self.method_windows, self.compare_windows = {}, []
        self.setWindowTitle(TITLE + (f": {ws.root.name}" if ws is not None else ""))

    # ---- the steps of working on the open image (iris.workflow) -----------------------------------
    def for_open(self, action):
        """Run an image-list action (Set channels, Set metadata) on the open image; what it returns."""
        if C.STATE.sha is None:
            return self.say("Open an image first.")
        self.images.only = [C.STATE.sha]
        self.images.asker = self  # (its dialogs come up over this window, and leave it where it is)
        try:
            return action()
        finally:
            self.images.only = None
            self.images.asker = None

    _for_open = for_open

    def open_row(self) -> dict | None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return None
        return next(iter(ws.status(only=[sha])), None)  # (this image's row alone: asked for at every step)

    def update_steps(self) -> None:
        """Each tab says its step and whether it is done (✓); a step that waits for the one before it
        is locked (greyed, with the reason as its tooltip)."""
        row = self.open_row()
        if row is not None and workflow.has_run(row) and not workflow.approved(row):
            # (Results opens as soon as one analysis can be run on the image: iris.graph)
            from iris import graph

            try:
                row = {**row, "analyses_ready": graph.of(C.STATE.workspace, row["sha256"]).any_ready()}
            except (IrisError, ValueError, KeyError, OSError, AttributeError):
                pass
        found = workflow.steps(row)
        self.refresh_graph()
        self.steps = {s.key: s for s in found}
        self.next_step = workflow.next_step(found)
        for s in found:
            i = TABS.index(s.key)
            self.tabs.setTabText(i, s.label)
            self.tabs.setTabToolTip(i, ("Locked: " if s.state == "locked" else "") + s.hint)
            self.tabs.setTabEnabled(i, s.state != "locked")
        ok = self.steps["image"].state == "done"
        self.channels_ok_btn.setEnabled(row is not None)
        self.channels_ok_btn.setText("Next" if ok else "Choose stains...")
        self.set_channels_btn.setVisible(ok)
        self.image_page.refresh(row)
        self.plan_box.refresh(row)
        self.settings_step.refresh(row)
        self.masks_step.refresh(row)
        self.outlines.show_review()
        if self.current_tab() == "results":
            self.results.refresh()
        if not self.tabs.isTabEnabled(self.tabs.currentIndex()):  # (this image is not that far yet)
            self.show_tab(self.next_step.key if self.next_step is not None else "image")
        self.fill_images()

    def confirm_channels(self) -> None:
        """Submit step 1 (once): a person chose each channel's stain. Then on to the masks."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return self.say("Open an image first.")
        if self.steps["image"].state != "done":  # (a person chooses each channel's stain: its dialog)
            if not self.choose_stains() or self.steps["image"].state != "done":
                return
        self.show_tab("masks")

    def choose_stains(self, *_) -> bool:
        """Choose the open image's stains (the channels dialog). Saved: the channels are shown under
        their new names and colours, and what can be run on the image is listed. True if saved."""
        if not self.for_open(self.images.set_channels):
            return False
        C.STATE.changed()
        self.raw.loaded_for = None  # (its rows name the stains: read again)
        if self.current_tab() == "image":
            self.raw.show(True)
        return True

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

    # ---- something that takes a while: the open image is locked, and the window says so ------------
    def busy_with(self, what, cancel=None, shas: list[str] | None = None, key: str = "task") -> None:
        """Lock the open image while `what` goes on, with a moving bar and the words above the
        steps (iris.gui.agentbar.AgentBar.begin_task); done_with(key) opens it again. For anything this
        window starts that takes more than a moment. what: words, or a function that gives them (asked
        again every second). shas: the images it works on (default: the
        open one); an image that is not among them stays free. key: its name (a run on one image and
        the analyses of another can go on together)."""
        self.agent.begin_task(what, cancel, shas, key)

    def done_with(self, key: str = "task") -> None:
        self.agent.end_task(key)

    def _run_going(self, on: bool, shas: list[str]) -> None:
        """A run started or ended: its images are locked while StarDist loads and finds their nuclei."""
        if not on:
            return self.done_with("run")
        more = f" and {len(shas) - 1} more" if len(shas) > 1 else ""

        def words() -> str:  # (asked again every second: what StarDist is doing, and for how long)
            from iris import stardist_worker

            stage = stardist_worker.stage()
            return f"Finding the nuclei of this image{more}" + (f" ({stage})" if stage else "")

        self.busy_with(words, self.images._cancel_run, shas, "run")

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
        from iris.modules.manager import ModuleManager

        ws = C.STATE.workspace
        if ws is None:
            raise IrisError("Open a workspace first.")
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
        except IrisError as e:
            menu.addAction(str(e)).setEnabled(False)
            return
        name = self.image_name()
        menu.addSection(f"For {name}" if C.STATE.sha else "Methods")
        for m in methods:
            if f["methods"].get(m.id):
                continue  # (the open image's stains do not allow it: not listed)
            a = menu.addAction(m.id + ("   (shown)" if m.id == active else ""), lambda k=m.id: self.show_method(k))
            a.setToolTip(f"{m.title} (stains: {', '.join(m.stains) or 'any'}). About it, its tuning and its training, "
                         "in a window of its own. Which methods an image uses is ticked on its step 1.")  # fmt: skip
            a.setData(m.id)
        menu.addSeparator()
        a = menu.addAction("Add or remove methods (Modules)...", self.show_modules)
        a.setToolTip("Counting methods come from modules: add, update or remove them")

    def fill_analyses_menu(self) -> None:
        """Every analysis; those the open image's stains do not fit are greyed, with the reason."""
        from iris import notebook_data as nd

        menu = self.analyses_menu
        menu.clear()
        try:
            f = self._fits()
            found = nd.analyses(C.STATE.workspace)
        except IrisError as e:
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
            act.setToolTip((a.get("description") or "") + " Opens as a notebook (marimo) in a window of its own."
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

    def show_analysis(self, module: str, analysis: str) -> None:
        """An analysis as its own marimo notebook (iris.notebook.prepare_analysis): its parameters as
        controls, its result on the image open here, Save, Run on every image."""
        from .results import open_analysis

        open_analysis(self, module, analysis)

    def show_compare(self, shas: list[str] | None = None):
        """The open images (or the given ones) side by side, in a window of their own."""
        from .lightview import CompareWindow

        shas = list(shas or self.tray.shas())
        if len(shas) < 2:
            return self.images.say(
                "Open at least two images to compare them (Home: right-click > Add to the open images)."
            )
        self.compare_windows = [c for c in self.compare_windows if c.isVisible()]
        for c in self.compare_windows:  # (these images are side by side already: that window comes forward)
            if getattr(c, "compared", None) == shas[:9]:
                return messages.show(c)
        w = CompareWindow(self, shas[:9])
        w.compared = shas[:9]
        if len(shas) > 9:
            self.images.say("Comparing the first 9 images (select fewer in the open images to choose).")
        self.compare_windows.append(w)
        messages.show(w)
        return w

    def closeEvent(self, event):  # noqa: N802 (Qt name)
        """Closing asks about unsaved mask corrections and settings."""
        if not self.confirm_leave():
            event.ignore()
            return
        for w in [*self.page_windows, *self.method_windows.values(),
                  *self.compare_windows]:  # fmt: skip
            w.close()
        if self.home is None:  # (with the main menu open, IRIS goes on: the notebooks stay)
            from iris import notebook

            notebook.stop_all()  # (the notebook servers this window started)
        else:
            messages.show(self.home)
        super().closeEvent(event)

    def show_jobs(self):
        """Training of the method this window shows: in that method's own window."""
        return self.show_method(tab="Training")

    def show_modules(self):
        """The Modules window (iris.gui.modules_window)."""
        from .modules_window import ModulesWindow

        if getattr(self, "_modules", None) is None:
            self._modules = ModulesWindow(self)
        self._modules.refresh()
        messages.show(self._modules)
        messages.bring_blocking_dialog_forward()
        return self._modules

    def show_assistant(self):
        """The Assistant button: open the assistant the person chose (iris.ai.launch). An app that
        IRIS was not added to yet: AI setup, where one button adds it."""
        from iris.ai import launch

        name = launch.chosen()
        if not launch.is_added(name):
            d = self.show_connect()
            d.apps.refresh(f"Add IRIS to {launch.ASSISTANTS[name]} first (one step), or choose another assistant.")
            return d
        ws = C.STATE.workspace
        try:
            self.say(launch.open_app(name, ws.root if ws is not None else None))
        except IrisError as e:
            d = self.show_connect()
            d.apps.refresh(str(e))
            return d
        return None

    def fill_ask_menu(self, menu) -> None:
        """The requests a person can make of the assistant with one click (iris.ai.prompts)."""
        from iris.ai import prompts

        menu.clear()
        menu.setToolTipsVisible(True)
        for i, p in enumerate(prompts.PROMPTS):
            if i and p.image != prompts.PROMPTS[i - 1].image:
                menu.addSeparator()
            act = menu.addAction(p.button, lambda k=p.key: self.ask_assistant(key=k))
            act.setToolTip(p.tip + (". You type the rest of the sentence." if p.ask else "")
                           + " Your request is copied and your assistant opens.")  # fmt: skip
            act.setData(p.key)
            act.setEnabled(not p.image or C.STATE.sha is not None)
        menu.addSeparator()
        flag = menu.addAction("Flag a region to correct...", lambda: self.regions.flag())
        flag.setToolTip(
            "List a place of this image's masks yourself (the selected nucleus, else what the view shows now): it "
            "appears above the steps with the low-confidence regions, where Correct with AI sends it to the assistant"
        )
        flag.setEnabled(C.STATE.sha is not None)

    def ask_assistant(self, starter=None, key: str = "masks", what: str | None = None):
        """Ask the chosen assistant for something (iris.ai.prompts; default: make the open image's
        masks step by step). A request ending in "..." asks for the rest of the sentence first (what:
        given already). The request is recorded for the agent and copied, and the assistant app opens."""
        from qtpy.QtWidgets import QApplication, QInputDialog

        from iris import agentwork
        from iris.ai import launch, prompts
        from iris.usersettings import default_counter_name

        ws, sha = C.STATE.workspace, C.STATE.sha
        p = prompts.BY_KEY[key]
        if ws is None or (sha is None and p.image):
            return self.say("Open an image first.")
        if key == "masks" and self.agent.d is not None and self.agent.d["status"] in agentwork.ACTIVE:
            return self.say("An AI agent is on this image already (see the bar above the steps).")
        name = launch.chosen()
        if not launch.is_added(name):
            d = self.show_connect()
            d.apps.refresh(f"Add IRIS to {launch.ASSISTANTS[name]} first (one step), then ask again.")
            return d
        if p.ask and what is None:
            what, ok = QInputDialog.getMultiLineText(self, f"IRIS: {p.button}", f"{p.ask}\n(e.g. {p.example})")
            if not ok or not what.strip():
                return None
        try:
            text = prompts.text(key, ws, sha, what or "")
        except IrisError as e:
            return self.say(str(e))
        prompt = agentwork.ask(ws, sha, default_counter_name(), text) if sha else text
        try:
            self.say(launch.ask(name, prompt, ws.root, starter, QApplication.clipboard().setText))
        except IrisError as e:
            self.say(f"Your request is copied: paste it into your assistant's chat. ({e})")
        return None

    def hand_to_assistant(self, text: str, starter=None):
        """Hand the chosen assistant a request about the open image in IRIS's own words (a region to
        correct): recorded for the agent, copied, and the assistant app opens."""
        from qtpy.QtWidgets import QApplication

        from iris import agentwork
        from iris.ai import launch
        from iris.usersettings import default_counter_name

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return self.say("Open an image first.")
        name = launch.chosen()
        if not launch.is_added(name):
            d = self.show_connect()
            d.apps.refresh(f"Add IRIS to {launch.ASSISTANTS[name]} first (one step), then ask again.")
            return d
        prompt = agentwork.ask(ws, sha, default_counter_name(), text)
        try:
            self.say(launch.ask(name, prompt, ws.root, starter, QApplication.clipboard().setText))
        except IrisError as e:
            self.say(f"Your request is copied: paste it into your assistant's chat. ({e})")
        return None

    def wake_assistant(self, text: str, starter=None, new_chat: bool = True) -> None:
        """For an assistant that has work to do on the open image and is not waiting for it
        (AgentBar.wake). new_chat (the bar's button: nothing happens in its chat): open the chosen
        assistant with `text` written in a new chat's box (and copied). Else (the person just
        answered it): its own chat is brought to the front for the person to write "go" there.
        Nothing is recorded as a new request: the image's state says what there is to do."""
        from qtpy.QtWidgets import QApplication

        from iris.ai import launch

        ws = C.STATE.workspace
        name = launch.chosen()
        if ws is None or not launch.is_added(name):
            return self.say("The assistant has work to do on this image: write to it in its chat (type: go).")
        try:
            hand = launch.ask if new_chat else launch.nudge
            self.say(hand(name, text, ws.root, starter, QApplication.clipboard().setText))
        except IrisError as e:
            self.say(f"What to tell the assistant is copied: paste it into its chat. ({e})")

    def view_box(self) -> list[float]:
        """What the main view shows now, as [x0, y0, x1, y1] in image pixels."""
        cam = camera(self.viewer)
        zoom = max(float(getattr(cam, "zoom", 1.0) or 1.0), 1e-6)
        canvas = getattr(self, "canvas", None)
        w, h = (canvas.width(), canvas.height()) if canvas is not None else (800, 600)
        cy, cx = float(cam.center[-2]), float(cam.center[-1])
        return [cx - w / zoom / 2, cy - h / zoom / 2, cx + w / zoom / 2, cy + h / zoom / 2]

    def show_box(self, box) -> None:
        """Bring a part of the image [x0, y0, x1, y1] to the middle of the main view, with its surroundings."""
        x0, y0, x1, y1 = (float(v) for v in box)
        cam = camera(self.viewer)
        canvas = getattr(self, "canvas", None)
        w, h = (canvas.width(), canvas.height()) if canvas is not None else (800, 600)
        c = list(cam.center)
        c[-2], c[-1] = (y0 + y1) / 2, (x0 + x1) / 2
        cam.center = tuple(c)
        # (with what lies around it: twice the box, and never less than 250 image pixels across)
        across, down = max(2 * (x1 - x0), 250.0), max(2 * (y1 - y0), 250.0)
        cam.zoom = float(np.clip(min(w / across, h / down), 0.01, 200.0))

    def follow_outside(self, last: dict) -> None:
        """Another process changed something in the workspace (AgentBar._elsewhere): Home's list,
        the open image's steps, its methods (step 1), its analyses (Results), the methods to switch
        between and the graph are shown as they are now. The open image's masks and settings have
        their own way (AgentBar._outside, the agent's record): nothing a person is drawing is touched."""
        try:
            if self.images.isVisible() or not self.isVisible():
                self.images.refresh()
            else:  # (the list of images is not on screen: read again when it is shown, not at every change)
                self.images.stale = True
            self.update_steps()  # (with the methods of step 1 and the graph)
            if C.STATE.sha is not None:
                self.fill_methods()
                self.results.refresh()
                self.agent.follow_image()  # (its settings and masks, when nothing of the person's is unsaved)
        except (IrisError, OSError, ValueError, KeyError) as e:
            return self.say(f"Something changed in the workspace, but it could not be shown again: {e}")
        self.say(f"{last.get('who') or 'Another IRIS'} {last.get('what') or 'changed something'}: shown as it is now.")

    def refresh_graph(self) -> None:
        """The graph window, if it is open, drawn again: it follows what is done in the app (a tick on
        step 1 or on Results, a run, an accepted mask)."""
        shown = getattr(self, "graph_window", None)
        if shown is not None and shown.isVisible():
            shown.refresh()

    def show_graph(self):
        """Menu > Graph of this image... (and the buttons on step 1 and Results): iris.gui.graphview."""
        from iris.gui import graphview

        return graphview.show(self)

    def show_health(self) -> None:
        """Menu > Health check...: iris.health.report as a window (the same as `iris health`)."""
        from iris import health
        from iris.gui.dialogs import text_dialog

        try:
            text = health.as_text(health.report(C.STATE.workspace))
        except (IrisError, OSError, ValueError) as e:
            text = f"The health check itself failed: {e}"
        text_dialog(
            self, "IRIS: health check", text + "\n\n(ok: fine;  !!: needs attention;  no mark: for information)"
        )

    def open_logs(self) -> None:
        """The folder of IRIS's logs, in the file manager."""
        from qtpy.QtCore import QUrl
        from qtpy.QtGui import QDesktopServices

        from iris.logs import log_dir

        log_dir().mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir())))

    def _fill_save_masks(self) -> None:
        """Menu > Save a mask as...: one entry per mask the open image has now."""
        from iris import exports

        menu = self.save_mask_menu
        menu.clear()
        ws, sha = C.STATE.workspace, C.STATE.sha
        try:
            found = exports.masks(ws, sha, self.outlines.edit) if ws is not None and sha else {}
        except (IrisError, OSError, ValueError):
            found = {}
        for key, title in found.items():
            menu.addAction(f"{title}...", lambda k=key: self.save_mask(k)).setToolTip(
                "This mask alone, as it is now (corrections not yet saved included), as a TIFF file"
            )
        if not found:
            a = menu.addAction("No masks yet")
            a.setEnabled(False)
            a.setToolTip("Open an image and run it (step 2 Masks): its masks can be saved from here")

    def save_mask(self, key: str, to: Path | None = None) -> Path | None:
        """Save one mask of the open image, as it is now, where the person chooses (a TIFF: a label
        image for nuclei, ICP8+ nuclei and VRCs; 0 / 255 for a marker mask). Returns the file."""
        from iris import exports

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return self.say("Open an image first.")
        stem = Path(ws.image(sha)["image"]["name"]).stem
        if to is None:
            to = messages.save_file(self, f"IRIS: save the {key} mask", ws.root / f"{stem}_{key}_mask.tif",
                                    "TIFF image (*.tif *.tiff)")  # fmt: skip
        if to is None:
            return None
        try:
            f = exports.save_mask(to, exports.mask(ws, sha, key, self.outlines.edit))
        except (IrisError, OSError, ValueError) as e:
            self.say(f"Not saved: {e}")
            return None
        self.say(f"Saved the {key} mask as it is now: {f}")
        return f

    def view_picture(self):
        """The image view as it is shown now, as a picture (QImage); None when there is nothing to take."""
        qt = getattr(self, "_qt_viewer", None)
        try:
            if qt is not None:
                return qt.canvas.native.grabFramebuffer()  # (what OpenGL drew: the canvas exactly as on screen)
            return self.canvas.grab().toImage() if getattr(self, "canvas", None) is not None else None
        except (RuntimeError, AttributeError):
            return None

    def save_view(self, to: Path | None = None) -> Path | None:
        """Save a picture of the image view as it is shown now (PNG), where the person chooses;
        offered in the workspace's snapshots folder. Returns the file."""
        import datetime as dt

        from iris.agentwork import SNAPSHOTS

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return self.say("Open an image first.")
        shot = self.view_picture()  # (taken before the file dialog covers the view)
        if shot is None or shot.isNull():
            return self.say("The view could not be pictured here.")
        if to is None:
            folder = ws.root / SNAPSHOTS
            folder.mkdir(exist_ok=True)
            stem = Path(ws.image(sha)["image"]["name"]).stem
            to = messages.save_file(self, "IRIS: save a picture of this view",
                                    folder / f"{stem}_view_{dt.datetime.now():%Y%m%d_%H%M%S}.png",
                                    "PNG image (*.png)")  # fmt: skip
        if to is None:
            return None
        to = Path(to)
        if to.suffix.lower() != ".png":
            to = to.with_name(to.name + ".png")
        if not shot.save(str(to), "PNG"):
            self.say(f"Not saved: {to} could not be written.")
            return None
        self.say(f"Saved a picture of this view: {to}")
        return to

    def open_snapshots(self) -> None:
        """The workspace's snapshots folder (pictures an assistant took for you), in the file manager."""
        from qtpy.QtCore import QUrl
        from qtpy.QtGui import QDesktopServices

        from iris.agentwork import SNAPSHOTS

        ws = C.STATE.workspace
        if ws is None:
            return self.images.say("Open a workspace first.")
        folder = ws.root / SNAPSHOTS
        folder.mkdir(exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def show_connect(self):
        """AI setup (iris.gui.connect): the assistant, adding IRIS to it, what it may see."""
        from .connect import ConnectDialog

        if getattr(self, "_connect", None) is None:  # (one AI setup window: asked for again, it comes forward)
            self._connect = ConnectDialog(self)
        else:
            self._connect.apps.refresh()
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
        step = workflow.progress(row)
        about = [row.get("stains") or "stains not chosen", *([] if step == "stains" else [step])]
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
        self.raw.active = False  # (loaded below if the image opens on that page, not when it goes to its masks)
        self.raw.image_opened(sha)
        if C.STATE.workspace is not None:
            C.remember_image(C.STATE.workspace.root, sha)
        self.settings.load(sha, force=True)  # (its settings; the preview only once something is changed)
        self.agent.image_opened(sha)
        self.agent.show_state()  # (a run that is counting this image: locked; another image's: not)
        self.update_steps()
        nxt = self.next_step.key if self.next_step is not None else "results"
        self.show_tab(nxt)  # where the work is (a new image: from the start)
        self._apply_tab()
        if self.home is not None and not self.isVisible():  # (opened from Home: the image window comes up)
            fit_to_screen(self)
            messages.show(self)
        QTimer.singleShot(0, self.keep_on_screen)  # (after the new layers and labels have their sizes)
        self.load_model(sha)

    def load_model(self, sha: str | None = None) -> None:
        """Have the helper process load StarDist and its model ahead of the first run or preview
        (iris.stardist_worker.load_ahead, in the background, once per model): when the app starts, the
        model the workspace uses (else the pretrained one), and for an image, its own if it has one."""
        from iris.segment import PRETRAINED
        from iris.stardist_worker import load_ahead

        ws, model = C.STATE.workspace, PRETRAINED
        try:
            if ws is not None and ws.has_settings:
                seg = (ws.resolve(sha).cfg if sha else ws.settings()).segmentation
                if seg.method == "stardist":
                    model = seg.stardist_model
                elif sha:
                    return
        except (IrisError, ValueError, OSError):
            return
        load_ahead(model)

    def _channels_changed(self, sha: str) -> None:
        """The image's channels were saved differently: show its stains again under their new names."""
        if sha == C.STATE.sha:
            self.images.open_image(sha, keep_view=True)
            if self.current_tab() == "masks":
                self.guided.load(sha, force=True)

    def page_window(self, kind: str):
        """The Channels view in a window of its own (it follows the open image)."""
        from iris.gui.channelview import ChannelWindow, canvas_for

        self.page_windows = [p for p in self.page_windows if p.isVisible()]
        for p in self.page_windows:  # (one window per kind: it follows the open image, a second shows the same)
            if p.kind == kind:
                return messages.show(p)
        factory = canvas_for if getattr(self, "_qt_viewer", None) is not None else None  # (no OpenGL in tests)
        w = ChannelWindow(kind, factory, self)
        w.width_spin.setValue(self.view.width.value())
        self.page_windows.append(w)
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

    def zoom_by_key(self, key) -> bool:
        """Ctrl + Up zooms in, Ctrl + Down out (a quarter each press), around the middle of the view,
        whether or not the view is locked. True if it zoomed."""
        step = {Qt.Key.Key_Up: 1.25, Qt.Key.Key_Down: 0.8}.get(key)
        if step is None or C.STATE.sha is None:
            return False
        cam = camera(self.viewer)
        cam.zoom = float(np.clip(float(getattr(cam, "zoom", 1.0) or 1.0) * step, 0.01, 200.0))
        return True

    def eventFilter(self, obj, event):  # noqa: N802 (Qt name)
        """Arrow keys move the image while this window is in front, except in a field that uses
        them itself (text, numbers, lists, sliders, menus). Ctrl + Up / Down zoom; Alt + an arrow
        moves the nucleus the Select tool holds."""
        if event.type() == QEvent.Type.KeyPress and event.key() in TOOL_KEYS:
            from qtpy.QtWidgets import QApplication

            if (
                not self.agent.locked
                and QApplication.activeWindow() is self
                and QApplication.activePopupWidget() is None
                and not isinstance(QApplication.focusWidget(), KEYS_OWN)
                and self.current_tab() == "masks"
                and self.outlines.key(event.key())
            ):
                return True
        if event.type() == QEvent.Type.KeyPress and event.key() in ARROWS:
            from qtpy.QtWidgets import QApplication

            mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            plain = mods in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier)
            focus = QApplication.focusWidget()
            here = (
                QApplication.activeWindow() is self
                and QApplication.activePopupWidget() is None
                and not isinstance(focus, KEYS_OWN)
                and self.current_tab() != "image"
            )
            alt, shift = Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ShiftModifier
            if here and mods == Qt.KeyboardModifier.ControlModifier and self.zoom_by_key(event.key()):
                return True
            if here and mods in (alt, alt | shift) and self.current_tab() == "masks" and not self.agent.locked:
                self.outlines.nudge = 5 if mods & shift else 1
                if self.outlines.key(event.key()):
                    return True
            if (
                plain
                and QApplication.activeWindow() is self
                and QApplication.activePopupWidget() is None
                and not isinstance(focus, KEYS_OWN)
                and self.current_tab() != "image"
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
        self.raw.show(tab == "image")
        self._extras_there(tab)
        # the preview of settings that change the nuclei (sub-step A), until they are run
        preview = tab == "masks" and self.masks_step.sub == "nuclei" and self.settings.showing_preview()
        saved = False
        for layer in self.viewer.layers:
            name = layer.name
            if _page_layer(name):
                continue  # (the Image page's own)
            if layer in self.channel_layers():
                layer.visible = tab != "image" and self.view.checked(name)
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
            elif name in (MARK_LAYER, SELECT_LAYER, HANDLE_LAYER):
                layer.visible = tab == "masks"
            elif name != DRAW_LAYER:
                layer.visible = False  # (anything else a view brought along)
        self.legend.setText(self.legend_for(tab))
        self.drawing_tool_changed()

    NOTHING_EXCLUDED = {
        "excluded nuclei": "No nuclei were excluded: this image's run dropped none (its filters let every "
                           "nucleus through), or it has not been run yet",
        "preview: excluded": "Nothing to show: these settings' filters would drop no nucleus (or no preview is "
                             "shown: it appears while a changed setting is tried)",
    }  # fmt: skip

    def _extras_there(self, tab: str) -> None:
        """The extra layers of the Masks page: the recovered image is made when it is asked for; the
        boxes of the excluded nuclei can be ticked only when some were excluded."""
        if tab != "masks":
            return
        name = "recovered (DAPI + ICP8)"
        if self.view.on(name) and name not in self.viewer.layers:
            self.guided.show_recovered()
        can = name in self.viewer.layers or (self.guided.session is not None and self.guided.resolved is not None)
        self.view.set_available(name, can, "Not available for this image here: the recovered image belongs to "
                                           "IRIS's own nuclei counting (hsv1-nuclei)")  # fmt: skip
        for name, why in self.NOTHING_EXCLUDED.items():
            layer = self.viewer.layers[name] if name in self.viewer.layers else None
            there = layer is not None and bool(np.any(layer.data))
            self.view.set_available(name, there, why)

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
        if hasattr(self, "outlines") and hasattr(self, "tabs"):
            cam = camera(self.viewer)
            locked = self.view.locked
            agent = getattr(self, "agent", None) is not None and self.agent.locked  # (the mouse only looks)
            pan = not locked and (agent or not (self.current_tab() == "masks" and self.outlines.drags()))
            if cam.mouse_pan != pan:
                cam.mouse_pan = pan
            if cam.mouse_zoom == locked:
                cam.mouse_zoom = not locked

    def undo(self) -> None:
        if self.current_tab() == "masks" and not self.agent.locked:
            self.outlines.undo()

    def say(self, text: str) -> None:
        self.images.say(text)

    def show_history(self) -> None:
        from .dialogs import text_dialog

        lines = [f"{when}  {kind:<8} {text}" for when, text, kind in C.STATE.history] or ["(no messages yet)"]
        text_dialog(self, "IRIS: messages", "\n".join(lines))

    def new_notebook(self) -> None:
        """A marimo notebook of your own in the workspace's notebooks/ folder (from the starter)."""
        from qtpy.QtWidgets import QInputDialog

        from iris import notebook

        ws = C.STATE.workspace
        if ws is None:
            return
        have = [n for n in notebook.available(ws.root) if n not in notebook.TEMPLATES]
        name, ok = QInputDialog.getItem(self, "IRIS: your notebook", "Name (a new name starts from a template):",
                                        have or ["my-analysis"], 0, True)  # fmt: skip
        if ok and name.strip():
            from .results import open_notebook_edit

            open_notebook_edit(self, name.strip())

    # ---- mouse on the image --------------------------------------------------------------------------
    def _mouse(self, viewer, event):
        if self.current_tab() != "masks" or C.STATE.sha is None:
            return
        if self.agent.locked:
            return self.say("An AI agent is working on this image: Stop the agent (above the steps) to edit it.")
        if self.masks_step.sub == "nuclei" and self.settings.showing_preview() and self.outlines.edit is not None:
            return self.say("This is the preview of changed settings: Run, or Undo changes, before correcting by hand.")
        yield from self.outlines.mouse(viewer, event)

    def _hover(self, viewer, event) -> None:
        if self.current_tab() == "masks" and C.STATE.sha is not None:
            self.outlines.hover(viewer, event)

    def _double_click(self, viewer, event) -> None:
        if self.current_tab() == "masks" and C.STATE.sha is not None:
            self.outlines.double_click(viewer, event)


# =============================================================================================
def open_window(folder: Path | None):
    """The IRIS window with napari's canvas (needs a screen and OpenGL), and Home in front of it."""
    from napari.components import ViewerModel
    from napari.qt import QtViewer, get_qapp, get_stylesheet

    app = get_qapp()
    from iris.gui.app import set_identity

    set_identity(app)
    viewer = ViewerModel(title=TITLE)
    qt_viewer = QtViewer(viewer, show_welcome_screen=False)
    win = IrisWindow(viewer, qt_viewer.canvas.native)
    win._qt_viewer = qt_viewer  # keep it alive
    win.setStyleSheet(get_stylesheet("dark"))
    win.setWindowIcon(app.windowIcon())
    win.show_home()  # the workspace and its images first; an image opened there brings this window up
    return app, win


def fit_to_screen(win, width: int = 1500, height: int = 950) -> None:
    """Size the window for its screen: 1500 x 950, or smaller on a smaller screen (a laptop at 125-150%
    display scaling has about 1280 x 720 to offer); maximized when even that is too tight. The side
    panel gets its width when the window is first shown (IrisWindow.showEvent)."""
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


def start(win: IrisWindow, folder: Path | None) -> None:
    """Open the workspace (asking how to make one if needed). Its images are listed on Home; opening
    one there brings the image window up."""
    if folder is not None:
        win.images.open_folder(folder)
    ws = C.STATE.workspace
    if ws is None or not ws.has_settings:
        win.say("Open a folder of images: Open... (or New... to make one a workspace).")
    if win.home is not None:
        win.home.refresh()
