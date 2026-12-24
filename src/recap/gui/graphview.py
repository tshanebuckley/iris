"""The image's dependency graph as a picture: its stains, the methods they lead to, the analyses
of what the methods make, and the lines of what needs what (recap.graph.diagram has the data; this
only draws it). Each box says where it stands in words as well as by its colour: chosen, run,
waits, done. Nothing is changed from here: methods are ticked on step 2, analyses on step 4."""

from __future__ import annotations

from qtpy.QtCore import QRectF, Qt
from qtpy.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from qtpy.QtWidgets import (
    QGraphicsPathItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from recap import graph
from recap.errors import RecapError

from . import common as C
from . import messages

# the colour of a box's border and fill by where it stands (the words under its name say the same)
LOOK = {
    "chosen": "#4f8cff", "unnamed": "#7d8590", "offered": "#9aa4b2", "not offered": "#5b626c",
    "ticked": "#4f8cff", "old": "#e0a030", "run": "#3fb950", "hidden": "#5b626c", "unfit": "#5b626c",
    "waiting": "#e0a030", "ready": "#4f8cff", "done": "#3fb950",
}  # fmt: skip
DASHED = {"unnamed", "not offered", "hidden", "unfit"}  # (not in play now: a dashed border, no fill)
LEGEND = (("#4f8cff", "chosen / can be run"), ("#3fb950", "run / done"), ("#e0a030", "waits / out of date"),
          ("#9aa4b2", "can be chosen"), ("#5b626c", "not in play (dashed)"))  # fmt: skip
W, H, GAP_X, GAP_Y, TOP = 250, 46, 110, 14, 34


class GraphWindow(QWidget):
    """Menu > Graph of this image... (also on step 2 and on Results): a window of its own that
    follows the open image."""

    def __init__(self, win):
        super().__init__(win, Qt.WindowType.Window)
        self.win = win
        self.setWindowTitle("recap: what this image's results are made of")
        self.resize(1040, 640)
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.scene = QGraphicsScene(self)
        self.view = QGraphicsView(self.scene)
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.view.setToolTip(
            "From left to right: the image's stains, the methods, the analyses. A line: what needs what. Rest the "
            "pointer on a box to read what it is and why it stands there."
        )
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        for colour, text in LEGEND:
            chip = QLabel(f'<span style="color:{colour}">&#9632;</span> {text}')
            row.addWidget(chip)
        row.addStretch(1)
        self.fit_btn = QPushButton("Fit")
        self.fit_btn.setToolTip("Show the whole graph in the window")
        self.fit_btn.clicked.connect(self.fit)
        row.addWidget(self.fit_btn)
        self.again_btn = QPushButton("Refresh")
        self.again_btn.setToolTip("Draw the graph again as things are now (it also follows what you do in the app)")
        self.again_btn.clicked.connect(self.refresh)
        row.addWidget(self.again_btn)
        lay.addLayout(row)
        self.boxes: dict[str, dict] = {}  # key -> the box as drawn (state, label, rect): for the tests too
        self.edges: list[tuple[str, str]] = []

    def fit(self) -> None:
        r = self.scene.itemsBoundingRect().adjusted(-20, -20, 20, 20)
        self.scene.setSceneRect(r)
        self.view.fitInView(r, Qt.AspectRatioMode.KeepAspectRatio)
        if self.view.transform().m11() > 1.0:  # (a small graph is not blown up)
            self.view.resetTransform()

    def refresh(self) -> None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        self.scene.clear()
        self.boxes, self.edges = {}, []
        if ws is None or sha is None:
            self.head.setText("Open an image from Home: its graph is drawn here.")
            return
        try:
            d = graph.diagram(ws, sha)
        except (RecapError, ValueError, KeyError, OSError, AttributeError, TypeError) as e:
            self.head.setText(f"The graph could not be drawn: {e}")
            return
        how = ("" if d["chosen"] else " <b>Its stains are not chosen yet</b> (step 2, Choose stains...): nothing "
               "can be run on it before.")  # fmt: skip
        self.head.setText(
            f"<b>{d['image']}</b>: its stains lead to the methods that can be used on it; what the methods make "
            f"leads to the analyses. Methods are ticked on step 2, analyses on step 4 (Results).{how}"
        )
        self.draw(d)
        self.fit()

    # ---- drawing --------------------------------------------------------------------------------------
    def text_colour(self) -> QColor:
        """The colour text has in this window. The app's look is a style sheet (napari's theme),
        which the palette knows nothing of: light text on its dark background, dark on a light one."""
        try:
            from napari.settings import get_settings
            from napari.utils.theme import get_theme

            return QColor(get_theme(get_settings().appearance.theme).text.as_hex())
        except Exception:  # noqa: BLE001  (no napari theme to ask: the palette's own)
            return self.palette().color(self.foregroundRole())

    def draw(self, d: dict) -> None:
        text = self.text_colour()
        faint = QColor(text)
        faint.setAlphaF(0.65)
        bold = QFont(self.font())
        bold.setBold(True)
        small = QFont(self.font())
        small.setPointSizeF(max(6.0, small.pointSizeF() - 1))
        fm, fs = QFontMetricsF(bold), QFontMetricsF(small)
        tallest = max((len(c["boxes"]) for c in d["columns"]), default=0)
        for i, col in enumerate(d["columns"]):
            x = i * (W + GAP_X)
            title = QGraphicsSimpleTextItem(col["title"])
            title.setFont(bold)
            title.setBrush(QBrush(text))
            title.setPos(x, 0)
            self.scene.addItem(title)
            # (a short column is centred beside the longest, so the lines cross less)
            y0 = TOP + (tallest - len(col["boxes"])) * (H + GAP_Y) / 2
            for k, b in enumerate(col["boxes"]):
                rect = QRectF(x, y0 + k * (H + GAP_Y), W, H)
                colour = QColor(LOOK.get(b["state"], "#9aa4b2"))
                item = QGraphicsRectItem(rect)
                pen = QPen(colour, 2.4 if b["ticked"] else 1.4)
                fill = QColor(colour)
                if b["state"] in DASHED:
                    pen.setStyle(Qt.PenStyle.DashLine)
                    fill.setAlphaF(0.0)
                else:
                    fill.setAlphaF(0.22 if b["ticked"] or b["state"] in ("run", "done") else 0.08)
                item.setPen(pen)
                item.setBrush(QBrush(fill))
                words = graph.STATES.get(b["state"], b["state"]) + (f": {b['note']}" if b["note"] else "")
                item.setToolTip(f"{b['tip']}\n\n{words[0].upper()}{words[1:]}.")
                item.setZValue(2)
                self.scene.addItem(item)
                mark = "\u2713 " if b["ticked"] and col["title"] != "Stains" else ""
                name = QGraphicsSimpleTextItem(fm.elidedText(mark + b["label"], Qt.TextElideMode.ElideRight, W - 16))
                name.setFont(bold)
                name.setBrush(QBrush(faint if b["state"] in DASHED else text))
                name.setPos(rect.x() + 8, rect.y() + 5)
                name.setZValue(3)
                self.scene.addItem(name)
                under = QGraphicsSimpleTextItem(fs.elidedText(words, Qt.TextElideMode.ElideRight, W - 16))
                under.setFont(small)
                under.setBrush(QBrush(faint))  # (the words say where it stands; the colour is the border's)
                under.setPos(rect.x() + 8, rect.y() + 5 + fm.height())
                under.setZValue(3)
                self.scene.addItem(under)
                self.boxes[b["key"]] = {**b, "rect": rect, "column": col["title"], "words": words}
        line = QColor(text)
        line.setAlphaF(0.35)
        for a, b in d["edges"]:
            if a not in self.boxes or b not in self.boxes:
                continue
            ra, rb = self.boxes[a]["rect"], self.boxes[b]["rect"]
            path = QPainterPath()
            if ra.x() == rb.x():  # (in one column: a method that needs a method: a bow at the right side)
                p0, p1 = ra.center(), rb.center()
                path.moveTo(ra.right(), p0.y())
                path.cubicTo(ra.right() + 46, p0.y(), rb.right() + 46, p1.y(), rb.right(), p1.y())
            else:
                path.moveTo(ra.right(), ra.center().y())
                mid = (ra.right() + rb.left()) / 2
                path.cubicTo(mid, ra.center().y(), mid, rb.center().y(), rb.left(), rb.center().y())
            live = self.boxes[a]["state"] not in DASHED and self.boxes[b]["state"] not in DASHED
            edge = QGraphicsPathItem(path)
            pen = QPen(line if live else QColor(line.red(), line.green(), line.blue(), 40), 1.3)
            if not live:
                pen.setStyle(Qt.PenStyle.DotLine)
            edge.setPen(pen)
            edge.setZValue(1)
            self.scene.addItem(edge)
            self.edges.append((a, b))


def show(win) -> GraphWindow:
    """The window's one graph window, drawn for the open image and brought to the front."""
    w = getattr(win, "graph_window", None)
    if w is None:
        w = win.graph_window = GraphWindow(win)
    w.refresh()
    messages.show(w)
    return w
