"""Light views of images: the tray of open images (thumbnails) and the compare window.

They are recap's own drawing: a picture of the image (its stains as red / green / blue) with the
counted nuclei's outlines. napari stays the one view where an image is worked on (counted, corrected,
previewed); these are for seeing which images are open, choosing which one that view shows, and
looking at images side by side.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from qtpy.QtCore import QSize, Qt, Signal
from qtpy.QtGui import QFont, QIcon, QImage, QPainter, QPixmap
from qtpy.QtWidgets import (
    QCheckBox,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from recap.errors import RecapError
from recap.gui import common as C

COLOURS = {"red": 0, "green": 1, "blue": 2}
POS_RGB, NEG_RGB = (255, 0, 255), (0, 255, 255)  # ICP8+ magenta, ICP8- cyan: as the active view (channelview)
PERCENTILES = (0.5, 99.8)
_CACHE: dict[tuple, tuple[np.ndarray, dict]] = {}
_CACHE_MAX = 48


def stain_colours(cfg) -> dict[str, str]:
    """Which stain is drawn in which colour: {"blue": "dapi", "green": "icp8", "red": the marker or the
    first other named stain} (as the image window draws them)."""
    if cfg is None:
        return {}
    inp = cfg.input
    out = {"blue": "dapi", "green": "icp8"}
    named = sorted(inp.stains.items(), key=lambda kv: kv[1])
    if inp.neuron_channel is not None:
        out["red"] = next((n for n, c in named if c == inp.neuron_channel), "marker")
    elif named:
        out["red"] = named[0][0]
    return out


def picture(ws, sha: str, method: str | None = None, max_side: int = 1024, outlines: bool = True,
            show: tuple[str, ...] = ("red", "green", "blue"),
            limits: dict[str, tuple[float, float]] | None = None) -> tuple[np.ndarray, dict[str, Any]]:  # fmt: skip
    """An image as a small RGB picture (uint8, longest side at most max_side) and what it shows:
    {"colours": {colour: stain}, "limits": {stain: (black at, white at)}, "n_nuclei", "n_icp8_pos",
    "source", "scale": picture px per image px, "pixel_size": micrometres per image px or None}.
    Each stain is stretched between its 0.5th and 99.8th percentile, or between limits[stain] where
    given (the same limits for several images make their brightness comparable). outlines: the
    counted nuclei's borders (corrected mask if any, else the method's latest run), ICP8+ magenta,
    ICP8- cyan, as in the active view."""
    from recap.corrected import mask_and_table
    from recap.io import load_channels

    row = ws.image(sha)
    stamp = tuple(sorted((r.get("stamp") or "") for r in row.get("results") or []))[-1:]
    try:
        cfg = ws.resolve(sha).cfg
    except (RecapError, ValueError):
        cfg = None
    key = (str(ws.root), sha, method, max_side, outlines, tuple(show), stamp, len(row.get("masks") or []),
           repr(cfg.input.stain_channels()) if cfg is not None else "",
           repr(sorted((limits or {}).items())), method or ws.active_method())  # fmt: skip
    if key in _CACHE:
        return _CACHE[key]
    channels = load_channels(ws.image_path(sha))
    step = max(1, math.ceil(max(channels.shape[1:]) / max_side))
    colours = stain_colours(cfg)
    roles = cfg.input.stain_channels() if cfg is not None else {}
    small = channels[:, ::step, ::step]
    rgb = np.zeros((*small.shape[1:], 3), np.float32)
    drawn, used = {}, {}
    for colour, stain in colours.items():
        idx = roles.get(stain)
        if idx is None or idx >= len(small):
            continue
        ch = small[idx].astype(np.float32)
        lo, hi = (limits or {}).get(stain) or (float(v) for v in np.percentile(ch, PERCENTILES))
        used[stain] = (float(lo), float(hi))
        if colour not in show:
            continue
        rgb[..., COLOURS[colour]] = np.clip((ch - lo) / max(hi - lo, 1e-6), 0, 1)
        drawn[colour] = stain
    if not colours and len(small):  # (no settings: the first channel in grey)
        ch = small[0].astype(np.float32)
        lo, hi = np.percentile(ch, PERCENTILES)
        rgb[:] = np.clip((ch - lo) / max(hi - lo, 1e-6), 0, 1)[..., None]
    out = (rgb * 255).astype(np.uint8)
    info: dict[str, Any] = {"colours": drawn, "limits": used, "n_nuclei": None, "n_icp8_pos": None, "source": "",
                            "scale": 1 / step, "pixel_size": row["image"].get("pixel_size")}  # fmt: skip
    if outlines:
        try:
            labels, table, used, _ = mask_and_table(ws, sha, channels, cfg, method, "auto")
        except (RecapError, OSError, ValueError):
            labels, table, used = None, None, ""
        if labels is not None:
            from skimage.segmentation import find_boundaries

            lab = np.asarray(labels)[::step, ::step]
            edge = find_boundaries(lab, mode="inner")
            pos: set[int] = set()
            if table is not None and {"label", "icp8_pos"} <= set(table.columns):
                pos = set(table.loc[table["icp8_pos"].astype(bool), "label"].astype(int))
                info["n_nuclei"], info["n_icp8_pos"] = len(table), len(pos)
            is_pos = np.isin(lab, list(pos)) if pos else np.zeros(lab.shape, bool)
            out[edge & ~is_pos] = NEG_RGB
            out[edge & is_pos] = POS_RGB
            info["source"] = used
    out = np.ascontiguousarray(out)
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = (out, info)
    return out, info


def pixmap(rgb: np.ndarray) -> QPixmap:
    h, w = rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy())


def caption(row: dict, info: dict | None = None) -> str:
    """What is known about an image, for under its picture: stains, metadata, counts."""
    parts = [row.get("stains") or "unknown stains"]
    if meta := row.get("metadata"):
        parts.append(", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in meta.items()))
    n, pos = (info or {}).get("n_nuclei"), (info or {}).get("n_icp8_pos")
    if n is None and row.get("n_nuclei") is not None:
        n, pos = row["n_nuclei"], row.get("n_icp8_pos")
    if n:
        parts.append(f"{n} nuclei, {pos} ICP8+ ({100 * (pos or 0) / n:.1f}%)")
    elif n == 0:
        parts.append("0 nuclei")
    else:
        parts.append(row.get("state") or "not run")
    if (info or {}).get("source"):
        parts[-1] += f" [{info['source']}]"
    return "\n".join(parts)


# ---------------------------------------------------------------- the tray of open images
class ImageTray(QWidget):
    """The images opened in this session as thumbnails. The one in the active (napari) view is marked;
    double-click another to put it there. Select several (Ctrl-click) to compare them side by side."""

    activated = Signal(str)  # sha: show this image in the active view
    compare = Signal(list)  # shas: open them side by side

    THUMB = 64

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setFlow(QListWidget.Flow.LeftToRight)
        self.list.setWrapping(False)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setIconSize(QSize(self.THUMB, self.THUMB))
        self.list.setGridSize(QSize(self.THUMB + 44, self.THUMB + 26))
        self.list.setFixedHeight(self.THUMB + 48)
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setToolTip(
            "Open images. The one marked ● is in the active view; double-click another to put it there. "
            "Ctrl-click to select several, then Compare. Right-click for more."
        )
        self.list.itemDoubleClicked.connect(lambda it: self.activated.emit(it.data(Qt.ItemDataRole.UserRole)))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(
            lambda pos: self.menu().exec(self.list.viewport().mapToGlobal(pos))
        )
        self.list.itemSelectionChanged.connect(self._buttons)
        lay.addWidget(self.list, 1)
        col = QVBoxLayout()
        self.add_btn = QPushButton("Add")
        self.add_btn.setToolTip("Add an image of this workspace to the open images without leaving the active one")
        self.add_menu = QMenu(self.add_btn)
        self.add_menu.aboutToShow.connect(self._fill_add)
        self.add_btn.setMenu(self.add_menu)
        self.compare_btn = QPushButton("Compare")
        self.compare_btn.setToolTip("Show the selected open images (or all of them) side by side in a window of "
                                    "their own, with their outlines, stains, metadata and counts")  # fmt: skip
        self.compare_btn.clicked.connect(
            lambda: self.compare.emit(self.selected() if len(self.selected()) > 1 else self.shas())
        )
        self.remove_btn = QPushButton("Close")
        self.remove_btn.setToolTip("Take the selected images out of the open images (the active one stays)")
        self.remove_btn.clicked.connect(lambda: self.remove(self.selected()))
        for b in (self.add_btn, self.compare_btn, self.remove_btn):
            col.addWidget(b)
        col.addStretch()
        lay.addLayout(col)
        C.STATE.on_open.append(self.image_opened)
        C.STATE.on_workspace.append(lambda ws: self.clear())
        C.STATE.on_changed.append(self.refresh)
        self.pinned = False  # asked for: images were added to compare (Home: Add to the open images)
        self._drawing: set[str] = set()  # thumbnails being made in the background
        self._buttons()

    # what it holds
    def shas(self) -> list[str]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def selected(self) -> list[str]:
        return [it.data(Qt.ItemDataRole.UserRole) for it in self.list.selectedItems()]

    def clear(self) -> None:
        self.list.clear()
        C.STATE.opened.clear()
        self._buttons()

    def _rows(self) -> dict[str, dict]:
        ws = C.STATE.workspace
        return {r["sha256"]: r for r in ws.status()} if ws is not None else {}

    def add(self, sha: str, rows: dict | None = None) -> None:
        ws = C.STATE.workspace
        if ws is None or sha in self.shas():
            return
        row = (rows or self._rows()).get(sha)
        if row is None:
            return
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, sha)
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.list.addItem(item)
        if sha not in C.STATE.opened:
            C.STATE.opened.append(sha)
        self._show(item, row)
        self._buttons()

    def _show(self, item: QListWidgetItem, row: dict) -> None:
        ws, sha = C.STATE.workspace, item.data(Qt.ItemDataRole.UserRole)
        active = sha == C.STATE.sha
        name = row["name"]
        short = name if len(name) <= 15 else name[:7] + "…" + name[-7:]
        item.setText(("● " if active else "") + short)
        f = QFont(item.font())
        f.setBold(active)
        item.setFont(f)
        item.setToolTip(name + ("  (in the active view)" if active else "") + "\n" + caption(row))
        if sha in self._drawing:
            return
        self._drawing.add(sha)

        def work():  # (reading the image file: not in the window's thread)
            try:
                return sha, picture(ws, sha, max_side=self.THUMB * 2)
            except (RecapError, OSError, ValueError, IndexError):
                return sha, None

        C.run_in_background(work, self._thumb, lambda e: self._drawing.discard(sha))

    def _thumb(self, res) -> None:
        sha, got = res
        self._drawing.discard(sha)
        if got is None or C.STATE.workspace is None:
            return
        rgb, info = got
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == sha:
                item.setIcon(QIcon(pixmap(rgb)))
                if info.get("n_nuclei") is not None and "nuclei" not in item.toolTip():
                    item.setToolTip(item.toolTip() + f"\n{info['n_nuclei']} nuclei, {info['n_icp8_pos']} ICP8+")

    def remove(self, shas: list[str]) -> None:
        for i in reversed(range(self.list.count())):
            sha = self.list.item(i).data(Qt.ItemDataRole.UserRole)
            if sha in shas and sha != C.STATE.sha:
                self.list.takeItem(i)
                if sha in C.STATE.opened:
                    C.STATE.opened.remove(sha)
        self._buttons()

    def refresh(self) -> None:
        """Names, marks and pictures again (after a run, a rename, another image made active)."""
        rows = self._rows()
        for i in reversed(range(self.list.count())):
            item = self.list.item(i)
            row = rows.get(item.data(Qt.ItemDataRole.UserRole))
            if row is None or row["state"] == "ignored":  # (deleted or ignored meanwhile)
                self.list.takeItem(i)
            else:
                self._show(item, row)
        self._buttons()

    def image_opened(self, sha: str) -> None:
        rows = self._rows()
        self.add(sha, rows)
        for i in range(self.list.count()):
            item = self.list.item(i)
            if (row := rows.get(item.data(Qt.ItemDataRole.UserRole))) is not None:
                self._show(item, row)
            if item.data(Qt.ItemDataRole.UserRole) == sha:
                self.list.scrollToItem(item)

    def _buttons(self) -> None:
        # shown once images have been added to compare (Home: Add to the open images), not for every image opened
        self.setVisible(self.pinned and self.list.count() > 1)
        self.compare_btn.setEnabled(self.list.count() > 1)
        self.remove_btn.setEnabled(any(s != C.STATE.sha for s in self.selected()))

    def candidates(self) -> list[dict]:
        """The context's images not in the tray yet."""
        have = set(self.shas())
        return [r for r in self._rows().values()
                if r["state"] != "ignored" and r["sha256"] not in have
                and (C.STATE.context is None or (r.get("stains") or "unknown stains") == C.STATE.context)]  # fmt: skip

    def _fill_add(self) -> None:
        self.add_menu.clear()
        rows = self.candidates()
        if not rows:
            self.add_menu.addAction("(every image is open)").setEnabled(False)
        for r in rows[:40]:
            a = self.add_menu.addAction(r["name"], lambda s=r["sha256"]: self.add(s))
            a.setToolTip(caption(r))
        if len(rows) > 1:
            self.add_menu.addSeparator()
            self.add_menu.addAction(f"All {len(rows)} images", lambda: [self.add(r["sha256"]) for r in rows])
        self.add_menu.setToolTipsVisible(True)

    def menu(self) -> QMenu:
        m = QMenu(self)
        sel = self.selected()
        one = len(sel) == 1
        a = m.addAction("Show in the active view", lambda: self.activated.emit(sel[0]))
        a.setEnabled(one and sel[0] != C.STATE.sha)
        a.setToolTip("Put this image in the view where images are counted and corrected")
        a = m.addAction("Compare selected" if len(sel) > 1 else "Compare all open images",
                        lambda: self.compare.emit(sel if len(sel) > 1 else self.shas()))  # fmt: skip
        a.setEnabled(self.list.count() > 1)
        a.setToolTip("Side by side in a window of their own")
        a = m.addAction("Close", lambda: self.remove(sel))
        a.setEnabled(any(s != C.STATE.sha for s in sel))
        a.setToolTip("Take it out of the open images")
        m.setToolTipsVisible(True)
        return m


# ---------------------------------------------------------------- side by side
class LightView(QGraphicsView):
    """A picture that zooms with the wheel and pans by dragging."""

    moved = Signal(object)  # self, after the person zoomed or panned

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setMinimumSize(220, 200)
        self.setToolTip("Wheel: zoom. Drag: move. With Link views on, the other pictures follow. "
                        "Bottom left: a scale bar (micrometres if the file has a pixel size).")  # fmt: skip
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)  # (the scale bar stays put)
        self.zoom = 1.0  # relative to "fits the view"
        self.image_px = 1.0  # image pixels per picture pixel (the picture is a reduced copy)
        self.pixel_size: float | None = None  # micrometres per image pixel, where the file says
        self._quiet = False
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.valueChanged.connect(lambda *_: self._emit())

    def set_picture(self, pm: QPixmap, image_px: float = 1.0, pixel_size: float | None = None) -> None:
        self.image_px, self.pixel_size = image_px, pixel_size
        self.item.setPixmap(pm)
        self.scene().setSceneRect(self.item.boundingRect())
        self.apply(self.zoom, self.centre())

    def centre(self) -> tuple[float, float]:
        """The middle of what is shown, as fractions of the picture (0.5, 0.5: its middle)."""
        r = self.item.boundingRect()
        if r.width() <= 0:
            return 0.5, 0.5
        c = self.mapToScene(self.viewport().rect().center())
        return min(max(c.x() / r.width(), 0), 1), min(max(c.y() / r.height(), 0), 1)

    def fit_scale(self) -> float:
        """Screen pixels per picture pixel when the whole picture just fits."""
        r = self.item.boundingRect()
        if r.width() <= 0:
            return 1.0
        return min(self.viewport().width() / r.width(), self.viewport().height() / r.height())

    def unit(self) -> tuple[float, str]:
        """(units per image pixel, unit): micrometres where the file gives a pixel size, else pixels."""
        return (self.pixel_size, "µm") if self.pixel_size else (1.0, "px")

    def screen_per_unit(self) -> float:
        """Screen pixels per micrometre (or per image pixel) as shown now."""
        return self.fit_scale() * self.zoom / self.image_px / self.unit()[0]

    def match(self, other: LightView) -> None:
        """Show the same place at the same size as another view: one micrometre as long on screen
        (image pixels where either file gives no pixel size)."""
        if self.pixel_size and other.pixel_size:
            per_px = other.screen_per_unit() * self.pixel_size
        else:
            per_px = other.fit_scale() * other.zoom / other.image_px
        self.apply(per_px * self.image_px / max(self.fit_scale(), 1e-9), other.centre(), least=0.05)

    def scale_bar(self) -> tuple[float, str] | None:
        """(its length on screen in pixels, its label): a round length about a fifth of the view wide."""
        per_unit = self.screen_per_unit()
        if per_unit <= 0 or self.item.boundingRect().width() <= 0:
            return None
        want = self.viewport().width() / 5 / per_unit
        if want <= 0:
            return None
        power = 10 ** math.floor(math.log10(want))
        length = max(m * power for m in (1, 2, 5) if m * power <= want)
        text = f"{length:g} {self.unit()[1]}"
        return length * per_unit, text

    def drawForeground(self, painter, rect):  # noqa: N802 (Qt name)
        bar = self.scale_bar()
        if bar is None:
            return
        length, text = bar
        painter.save()
        painter.resetTransform()
        h = self.viewport().height()
        x, y = 12, h - 14
        painter.setPen(Qt.GlobalColor.black)
        painter.setBrush(Qt.GlobalColor.white)
        painter.drawRect(int(x), int(y), int(round(length)), 4)
        painter.setPen(Qt.GlobalColor.white)
        painter.drawText(int(x), int(y) - 4, text)
        painter.restore()

    def apply(self, zoom: float, centre: tuple[float, float] = (0.5, 0.5), least: float = 1.0) -> None:
        r = self.item.boundingRect()
        if r.width() <= 0:
            return
        self._quiet = True
        self.zoom = min(max(zoom, least), 40.0)
        fit = self.fit_scale()
        self.resetTransform()
        self.scale(fit * self.zoom, fit * self.zoom)
        self.centerOn(centre[0] * r.width(), centre[1] * r.height())
        self._quiet = False

    def wheelEvent(self, event):  # noqa: N802 (Qt name)
        before = self.mapToScene(event.position().toPoint())
        self.apply(self.zoom * (1.25 if event.angleDelta().y() > 0 else 0.8), self.centre())
        r = self.item.boundingRect()
        if self.zoom > 1 and r.width() > 0:  # keep what is under the mouse there
            after = self.mapToScene(event.position().toPoint())
            c = self.mapToScene(self.viewport().rect().center())
            self._quiet = True
            self.centerOn(c + before - after)
            self._quiet = False
        self.moved.emit(self)

    def resizeEvent(self, event):  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self.apply(self.zoom, self.centre() if self.zoom > 1 else (0.5, 0.5))

    def _emit(self) -> None:
        if not self._quiet:
            self.moved.emit(self)


class ComparePanel(QWidget):
    def __init__(self, sha: str, on_activate):
        super().__init__()
        self.sha = sha
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        self.title = QLabel()
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.view = LightView()
        lay.addWidget(self.view, 1)
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setStyleSheet("color: gray")
        lay.addWidget(self.about)
        self.activate = QPushButton("Show in the active view")
        self.activate.setToolTip("Put this image in the view where images are counted and corrected")
        self.activate.clicked.connect(lambda: on_activate(self.sha))
        lay.addWidget(self.activate)


class CompareWindow(QWidget):
    """Images side by side: their stains, outlines, metadata and counts. Views are linked (zoom and
    move together) unless Link views is off. Looking only: work on an image in the active view."""

    def __init__(self, win=None, shas: list[str] | None = None):
        super().__init__(win, Qt.WindowType.Window)
        self.win = win
        self.setWindowTitle("recap: compare images")
        self.resize(1100, 720)
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Show:"))
        self.colour_boxes: dict[str, QCheckBox] = {}
        for colour, tip in (("blue", "DAPI, in blue"), ("green", "ICP8, in green"),
                            ("red", "The marker or the first other named stain (e.g. vimentin), in red")):  # fmt: skip
            b = QCheckBox(colour)
            b.setChecked(True)
            b.setToolTip(tip)
            b.toggled.connect(lambda *_: self.refresh())
            self.colour_boxes[colour] = b
            bar.addWidget(b)
        self.outlines = QCheckBox("Outlines")
        self.outlines.setChecked(True)
        self.outlines.setToolTip("The counted nuclei's outlines: ICP8+ magenta, ICP8- cyan, as in the active view (the "
                                 "corrected mask if the image has one, else the shown method's last run)")  # fmt: skip
        self.outlines.toggled.connect(lambda *_: self.refresh())
        bar.addWidget(self.outlines)
        self.same = QCheckBox("Same brightness")
        self.same.setChecked(True)
        self.same.setToolTip(
            "On: every image is drawn with the same brightness range per stain (the darkest black point and the "
            "brightest white point among them), so a stain that is brighter in one image looks brighter. "
            "Off: each image is stretched on its own, which shows dim images but makes brightness between "
            "images meaningless. Either way, compare brightness only between images taken with the same "
            "microscope settings."
        )
        self.same.toggled.connect(lambda *_: self.refresh())
        bar.addWidget(self.same)
        self.link = QCheckBox("Link views")
        self.link.setChecked(True)
        self.link.setToolTip("Zoom and move every picture together: the same place at the same size (one "
                             "micrometre as long in each, where the files give their pixel size)")  # fmt: skip
        bar.addWidget(self.link)
        fit = QPushButton("Fit")
        fit.setToolTip("Show every picture whole again")
        fit.clicked.connect(lambda: [p.view.apply(1.0) for p in self.panels])
        bar.addWidget(fit)
        bar.addStretch()
        self.note = QLabel("")
        self.note.setStyleSheet("color: gray")
        bar.addWidget(self.note)
        lay.addLayout(bar)
        self.grid_box = QWidget()
        self.grid = QGridLayout(self.grid_box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.grid_box, 1)
        self.panels: list[ComparePanel] = []
        C.STATE.listen(self, on_changed=self._changed, on_open=lambda sha: self._mark())
        self._job = 0  # (pictures are made in the background; only the latest request is shown)
        self.set_images(shas or [])

    def set_images(self, shas: list[str]) -> None:
        for p in self.panels:
            self.grid.removeWidget(p)
            p.deleteLater()
        self.panels = []
        cols = 1 if len(shas) <= 1 else 2 if len(shas) <= 4 else 3
        for i, sha in enumerate(shas):
            p = ComparePanel(sha, self.activate)
            p.view.moved.connect(self._follow)
            self.grid.addWidget(p, i // cols, i % cols)
            self.panels.append(p)
        self.refresh()

    def shas(self) -> list[str]:
        return [p.sha for p in self.panels]

    def shown(self) -> tuple[str, ...]:
        return tuple(c for c, b in self.colour_boxes.items() if b.isChecked())

    def refresh(self) -> None:
        ws = C.STATE.workspace
        if ws is None:
            return
        self._job += 1
        job, shas = self._job, self.shas()
        same, outlines, shown = self.same.isChecked(), self.outlines.isChecked(), self.shown()
        self.note.setText("Drawing the pictures...")

        def work():  # (reading and drawing big images: not in the window's thread)
            limits = self.shared_limits(ws, shas) if same else None
            out = {}
            for sha in shas:
                try:
                    out[sha] = picture(ws, sha, outlines=outlines, show=shown, limits=limits)
                except (RecapError, OSError, ValueError, IndexError) as e:
                    out[sha] = e
            return job, limits, out

        C.run_in_background(work, self._drawn, lambda e: self.note.setText(f"Could not draw the pictures: {e}"))

    def _drawn(self, res) -> None:
        job, limits, pictures = res
        ws = C.STATE.workspace
        if job != self._job or ws is None:
            return  # (asked again since, or closed)
        self.limits = limits
        rows = {r["sha256"]: r for r in ws.status()}
        used: dict[str, set] = {}
        for p in self.panels:
            row, got = rows.get(p.sha), pictures.get(p.sha)
            if row is None:
                p.title.setText("(no longer in the workspace)")
                continue
            if got is None or isinstance(got, Exception):
                p.title.setText(f"<b>{row['name']}</b>")
                p.about.setText(str(got or "no picture"))
                continue
            rgb, info = got
            p.view.set_picture(pixmap(rgb), 1 / info["scale"], info["pixel_size"])
            p.info = info
            p.about.setText(caption(row, info).replace("\n", "  ·  "))
            for colour, stain in info["colours"].items():
                used.setdefault(colour, set()).add(stain)
        for colour, box in self.colour_boxes.items():
            names = sorted(used.get(colour, ()))
            box.setText(f"{'/'.join(names)} ({colour})" if names else colour)
        self._mark()
        self.note.setText(f"{len(self.panels)} image(s). Wheel: zoom; drag: move.")

    @staticmethod
    def shared_limits(ws, shas: list[str]) -> dict[str, tuple[float, float]]:
        """One brightness range per stain for all the images: from the lowest black point to the highest
        white point any of them would get on its own."""
        out: dict[str, tuple[float, float]] = {}
        for sha in shas:
            try:
                _, info = picture(ws, sha, outlines=False)
            except (RecapError, OSError, ValueError, IndexError):
                continue
            for stain, (lo, hi) in info["limits"].items():
                a, b = out.get(stain, (lo, hi))
                out[stain] = (min(a, lo), max(b, hi))
        return out

    def closeEvent(self, event):  # noqa: N802 (Qt name)
        C.forget_window(self)
        self._job += 1  # (pictures still being made are dropped)
        if self.win is not None and self in getattr(self.win, "compare_windows", []):
            self.win.compare_windows.remove(self)
        super().closeEvent(event)

    def _mark(self) -> None:
        ws = C.STATE.workspace
        rows = {r["sha256"]: r for r in ws.status()} if ws is not None else {}
        for p in self.panels:
            active = p.sha == C.STATE.sha
            name = rows.get(p.sha, {}).get("name", "?")
            p.title.setText(f"<b>{name}</b>" + ("  ● in the active view" if active else ""))
            p.activate.setEnabled(not active)

    def _changed(self) -> None:
        if self.isVisible():
            self.refresh()

    def _follow(self, view: LightView) -> None:
        if not self.link.isChecked():
            return
        for p in self.panels:
            if p.view is not view:
                p.view.match(view)

    def activate(self, sha: str) -> None:
        if self.win is not None:
            self.win._goto(sha)
        self._mark()
