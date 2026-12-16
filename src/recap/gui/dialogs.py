"""Dialogs of the recap panel: an image's summary, batches, Fiji's location, making a folder a
workspace, an image's channels, and deleting images."""

from __future__ import annotations

from pathlib import Path

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from recap.compat import read_table
from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages
from recap.workspace import Workspace


class SummaryDialog(QDialog):
    """One image: file details, program results per run, manual counts, edited masks, and plots."""

    def __init__(self, ws: Workspace, sha: str, parent=None):
        super().__init__(parent)
        info = ws.image(sha)
        im = info["image"]
        self.setWindowTitle(f"recap: {im['name']}")
        lay = QVBoxLayout(self)
        lines = [
            f"<b>{im['name']}</b>  {im['width']} x {im['height']} px, {im['channels']} channel(s), {im['dtype']}"
            + (f", {im['pixel_size']:.3f} um/px" if im["pixel_size"] else ""),
            f"<small>{im['path']}<br>SHA-256 {sha[:16]}...</small>",
        ]
        lay.addWidget(QLabel("<br>".join(lines)))
        lay.addWidget(QLabel("Program results (one row per run; every counting method)"))
        t = C.table(["run", "counting method", "segmentation", "nuclei", "range", "ICP8+", "QC"])
        C.fill(t, [[r["stamp"], r.get("counting_method") or "", r["method"] or "", r["n_nuclei"],
                    f"{r['n_nuclei_low']}-{r['n_nuclei_high']}" if r["n_nuclei_low"] is not None else "-",
                    r["n_icp8_pos"], r["qc_flags"]] for r in info["results"]])  # fmt: skip
        lay.addWidget(C.fit_height(t))
        lay.addWidget(QLabel("Manual counts"))
        t = C.table(["counted by", "tool", "when", "nuclei", "ICP8+"])
        C.fill(t, [[c.counted_by, c.tool, c.counted_at, c.nuclei, c.icp8_pos] for c in info["counts"]])
        lay.addWidget(C.fit_height(t))
        lay.addWidget(QLabel(f"Edited masks: {len(info['masks'])}"
                             + (f" (latest: {info['masks'][-1]['n_nuclei']} nuclei by {info['masks'][-1]['edited_by']})"
                                if info["masks"] else "")))  # fmt: skip
        method = ws.active_method()
        mine = [r for r in info["results"] if r.get("counting_method") == method]
        table = ws.abs(mine[-1]["table_path"]) if mine else None
        if table is not None and table.is_file():
            lay.addWidget(QLabel(f"Latest results of {method} (the active method)"))
            lay.addWidget(self._plots(table, info))
        self.resize(720, 600)

    @staticmethod
    def _plots(table: Path, info: dict) -> QWidget:
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure

        df = read_table(table)
        fig = Figure(figsize=(7, 2.6), layout="constrained")
        ax1, ax2, ax3 = fig.subplots(1, 3)
        ax1.hist(df["area"], bins=30, color="#2a78d6")
        ax1.set_title("nucleus area (px)", fontsize=9)
        if "icp8_area_fraction" in df:
            ax2.hist(df["icp8_area_fraction"], bins=30, color="#1baf7a")
            ax2.set_title("ICP8+ area fraction per nucleus", fontsize=9)
        else:  # (a module's method that does not measure it)
            pos = int(df["icp8_pos"].astype(bool).sum())
            ax2.bar(["ICP8-", "ICP8+"], [len(df) - pos, pos], color=["#2a78d6", "#eb6834"])
            ax2.set_title("nuclei by ICP8 call", fontsize=9)
        labels, values = ["program"], [len(df)]
        for c in info["counts"][-3:]:
            labels.append(c.counted_by or c.tool or "manual")
            values.append(c.nuclei)
        ax3.bar(labels, values, color=["#2a78d6"] + ["#eb6834"] * (len(values) - 1))
        ax3.set_title("nuclei: program vs manual", fontsize=9)
        for ax in (ax1, ax2, ax3):
            ax.tick_params(labelsize=7)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
        return FigureCanvasQTAgg(fig)


class BatchesDialog(QDialog):
    """Staining batches: their images and settings; rename and delete."""

    def __init__(self, ws: Workspace, parent=None):
        super().__init__(parent)
        self.ws = ws
        self.setWindowTitle("recap: staining batches")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Images stained together share settings. Put images in a batch with "
                             "Set batch (select several rows first)."))  # fmt: skip
        self.t = C.table(["batch", "images", "settings", "note"])
        lay.addWidget(self.t)
        row = QHBoxLayout()
        for label, fn in (("Rename...", self.rename), ("Delete", self.delete), ("Close", self.accept)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.refresh()
        self.resize(640, 320)

    def refresh(self) -> None:
        rows = self.ws.batches()

        def settings(name: str) -> str:
            return ", ".join(f"{k.split('.', 1)[1]}={v}" for k, v in self.ws.level_settings("batch", name).items())

        C.fill(self.t, [[b["name"], b["n_images"], settings(b["name"]), b["note"]] for b in rows],
               [b["name"] for b in rows])  # fmt: skip

    def selected(self) -> str | None:
        items = self.t.selectedItems()
        return self.t.item(items[0].row(), 0).text() if items else None

    def rename(self) -> None:
        old = self.selected()
        if old is None:
            return
        new, ok = QInputDialog.getText(self, "Rename batch", "New name:", text=old)
        if ok and new.strip() and new.strip() != old:
            try:
                self.ws.rename_batch(old, new.strip())
            except RecapError as e:
                messages.warning(self, "recap", str(e))
            self.refresh()
            C.STATE.changed()

    def delete(self) -> None:
        name = self.selected()
        if (
            name
            and messages.question(
                self, "recap", f"Delete batch {name!r} and its settings? Its images stay, in no batch."
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.ws.delete_batch(name)
            self.refresh()
            C.STATE.changed()


class FijiDialog(QDialog):
    """Which Fiji counting opens, and choosing another (the same check as `recap fiji set`)."""

    def __init__(self, ws: Workspace | None, parent=None):
        super().__init__(parent)
        self.ws = ws
        self.setWindowTitle("recap: Fiji location")
        lay = QVBoxLayout(self)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        lay.addWidget(self.log)
        row = QHBoxLayout()
        choose = QPushButton("Choose Fiji folder...")
        choose.clicked.connect(self.choose)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(choose)
        row.addWidget(close)
        lay.addLayout(row)
        self.show_current()
        self.resize(560, 320)

    def show_current(self) -> None:
        from recap.fiji import NOT_FOUND_HINT, resolve_fiji

        try:
            loc = self.ws.fiji() if self.ws is not None else resolve_fiji(None)
        except RecapError as e:
            self.info.setText(f"<b>Problem:</b> {e}")
            return
        if loc.folder is None:
            self.info.setText("<b>Fiji not found.</b> " + NOT_FOUND_HINT)
        else:
            self.info.setText(f"<b>Fiji:</b> {loc.folder}<br><small>found by: {loc.source}</small>")

    def choose(self) -> None:
        from recap.fiji import set_default

        folder = messages.open_folder(self, "Fiji folder (Fiji.app)")
        if not folder:
            return
        try:
            d, results, saved = set_default(folder)
        except ValueError as e:
            return self.log.setText(str(e))
        self.log.setText("\n".join(f"[{st.upper()}] {msg}" for st, msg in results))
        if not saved and messages.question(self, "recap", "Some checks failed. Save this Fiji anyway?") \
                == QMessageBox.StandardButton.Yes:  # fmt: skip
            set_default(folder, force=True)
        self.show_current()


def make_workspace(parent, folder: Path) -> Workspace | None:
    """Open a folder as a workspace; if it has no recap.yaml yet, ask how to make one."""
    from recap.workspace import SETTINGS_NAME, Workspace, init_workspace

    folder = Path(folder)
    if (folder / SETTINGS_NAME).is_file():
        return Workspace(folder)
    m = QMessageBox(parent)
    m.setWindowTitle("recap: new workspace")
    m.setText(f"{folder.name} has no recap settings (recap.yaml) yet. Make it a workspace:")
    m.setInformativeText(
        "Copy a settings file you already use (recommended), or start from recap's defaults and check "
        "the channel numbers in Guided mode or recap.yaml."
    )
    copy = m.addButton("Copy a settings file...", QMessageBox.ButtonRole.AcceptRole)
    defaults = m.addButton("Start from defaults", QMessageBox.ButtonRole.ActionRole)
    m.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    messages.run(m)
    try:
        if m.clickedButton() is copy:
            path = messages.open_file(parent, "Settings file to copy", folder, "Settings (*.yaml *.yml)")
            return init_workspace(folder, path) if path else None
        if m.clickedButton() is defaults:
            return init_workspace(folder)
    except (RecapError, ValueError) as e:
        messages.warning(parent, "recap", f"Could not make the workspace:\n{e}")
    return None


def text_dialog(parent, title: str, text: str) -> None:
    d = QDialog(parent)
    d.setWindowTitle(title)
    lay = QVBoxLayout(d)
    t = QTextEdit()
    t.setReadOnly(True)
    t.setPlainText(text)
    lay.addWidget(t)
    d.resize(560, 360)
    messages.run(d)


NEW_BATCH, NO_BATCH = "\0new", "\0none"


class AddImagesDialog(QDialog):
    """Which staining batch new images belong to: an existing one, a new one, or none."""

    def __init__(self, ws: Workspace, files: list[Path], parent=None):
        super().__init__(parent)
        self.setWindowTitle("recap: add images")
        lay = QVBoxLayout(self)
        names = ", ".join(p.name for p in files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
        head = QLabel(f"<b>{len(files)} image(s)</b>: {names}<br>Which staining batch are they from?")
        head.setWordWrap(True)
        lay.addWidget(head)
        form = QFormLayout()
        self.choice = QComboBox()
        for b in ws.batches():
            self.choice.addItem(f"{b['name']}  ({b['n_images']} images)", b["name"])
        self.choice.addItem("New batch...", NEW_BATCH)
        self.choice.addItem("No batch", NO_BATCH)
        self.choice.setCurrentIndex(self.choice.findData(NEW_BATCH))
        form.addRow("Batch", self.choice)
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. stain 2026-11-24")
        form.addRow("New batch name", self.name)
        self.note = QLineEdit()
        self.note.setPlaceholderText("optional")
        form.addRow("Note", self.note)
        lay.addLayout(form)
        self.where = QLabel()
        self.where.setWordWrap(True)
        self.where.setStyleSheet("color: gray")
        lay.addWidget(self.where)
        self.inside = all(Path(p).resolve().is_relative_to(ws.root) for p in files)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Add")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.choice.currentIndexChanged.connect(self._update)
        self.name.textChanged.connect(self._update)
        self._update()

    def batch(self) -> str | None:
        data = self.choice.currentData()
        if data == NO_BATCH:
            return None
        if data == NEW_BATCH:
            return self.name.text().strip() or None
        return data

    def _update(self, *_) -> None:
        new = self.choice.currentData() == NEW_BATCH
        self.name.setEnabled(new)
        self.note.setEnabled(new)
        from recap.layout import RAW, group

        folder = f"{RAW}/{group(self.batch()).as_posix()}"
        self.where.setText(
            f"They are in the workspace folder already: they move to {folder}/." if self.inside
            else f"Copies go to the workspace's {folder}/; your originals are not changed."
        )  # fmt: skip

    def _accept(self) -> None:
        if self.choice.currentData() == NEW_BATCH and not self.name.text().strip():
            self.name.setFocus()
            self.name.setPlaceholderText("type a name for the new batch")
            return
        self.accept()


def image_filter() -> str:
    """The file dialog's filter: every image file type recap reads (recap.workspace.IMAGE_SUFFIXES)."""
    from recap.workspace import IMAGE_SUFFIXES

    return "Images (" + " ".join(f"*{s}" for s in IMAGE_SUFFIXES) + ")"


def add_images(parent, ws: Workspace, folder: bool = False):
    """Ask for files (or a folder), then for their batch, and add them. Returns the AddResult or None."""
    from recap.workspace import IMAGE_SUFFIXES, image_files_in

    if folder:
        d = messages.open_folder(parent, "Folder with images (subfolders included)")
        sources = [d] if d else []
    else:
        sources = messages.open_files(parent, "Images to add", filter=image_filter())
    if not sources:
        return None
    files = image_files_in(sources)
    if not files:
        messages.information(parent, "recap", "No images there (" + ", ".join(IMAGE_SUFFIXES) + ").")
        return None
    d = AddImagesDialog(ws, files, parent)
    if messages.run(d) != QDialog.DialogCode.Accepted:
        return None
    try:
        return ws.add_images(files, d.batch(), note=d.note.text().strip() or None)
    except RecapError as e:
        messages.warning(parent, "recap", str(e))
        return None


def channel_names(path: Path, how_many: int) -> list[str]:
    """What to call each channel: "channel 0", with the stain's name where the file has one (ND2)."""
    from recap.io import ND2, nd2_info

    names = nd2_info(path).get("channels") or [] if Path(path).suffix.lower() == ND2 else []
    return [f"channel {i}" + (f": {names[i]}" if i < len(names) and names[i] else "") for i in range(how_many)]


def thumbnail(a, size: int = 150):
    """A channel as a small grey picture (1st-99.8th percentile stretched), for choosing channels."""
    import numpy as np
    from qtpy.QtGui import QImage, QPixmap

    step = max(1, max(a.shape) // size)
    a = np.asarray(a[::step, ::step], dtype=np.float32)
    lo, hi = np.percentile(a, (1, 99.8))
    g = np.ascontiguousarray((np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1) * 255).astype(np.uint8))
    q = QImage(g.data, g.shape[1], g.shape[0], g.shape[1], QImage.Format.Format_Grayscale8)
    return QPixmap.fromImage(q.copy())


class ChannelsDialog(QDialog):
    """Which channel holds DAPI, ICP8 and the marker: for the selected images, their batches or the
    workspace. Shows every channel of the first image, so the stains can be told apart by eye.
    Same as: recap settings set input.dapi_channel=N input.vrc_channel=M --image IMAGE --reason ..."""

    LEVELS = (("image", "These images only"), ("batch", "Their staining batch(es)"), ("workspace", "Every image"))

    def __init__(self, ws: Workspace, shas: list[str], parent=None):
        from qtpy.QtWidgets import QGridLayout, QRadioButton

        from recap.io import load_channels

        super().__init__(parent)
        self.ws, self.shas = ws, shas
        names = [ws.image(s)["image"]["name"] for s in shas]
        self.setWindowTitle("recap: channels")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<b>{names[0]}</b>" + (f" and {len(names) - 1} more" if len(names) > 1 else "")
                             + ": which channel is which stain?"))  # fmt: skip
        path = ws.image_path(shas[0])
        img = load_channels(path)
        self.names = channel_names(path, len(img))
        self.thumbs = QWidget()
        grid = QGridLayout(self.thumbs)
        for i, ch in enumerate(img):
            pic = QLabel()
            pic.setPixmap(thumbnail(ch))
            grid.addWidget(pic, 0, i)
            grid.addWidget(QLabel(self.names[i]), 1, i, alignment=Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.thumbs)
        cfg = ws.resolve(shas[0]).cfg.input
        # the name of each channel's stain: what fits an image (counting methods, analyses) goes by them
        named = {ch: name for name, ch in cfg.stains.items()}
        self.stain_edits = []
        for i in range(len(img)):
            e = QLineEdit(named.get(i, ""))
            e.setPlaceholderText("stain name, e.g. vimentin")
            e.setToolTip("The name of this channel's stain (lower case, e.g. vimentin, map2). Analyses that need a "
                         "stain are offered only for images that have it. Leave empty for DAPI and ICP8, which are "
                         "chosen below.")  # fmt: skip
            e.textChanged.connect(self._check)
            grid.addWidget(e, 2, i)
            self.stain_edits.append(e)
        form = QFormLayout()
        self.boxes = {}
        for key, label, now, none in (("dapi", "DAPI (all nuclei)", cfg.dapi_channel, False),
                                      ("vrc", "ICP8 (infection)", cfg.vrc_channel, False),
                                      ("marker", "Marker (optional)", cfg.neuron_channel, True)):  # fmt: skip
            box = QComboBox()
            if none:
                box.addItem("none", None)
            for i in range(len(img)):
                box.addItem(self.names[i], i)
            box.setCurrentIndex(max(box.findData(now), 0) if now is not None else 0)
            box.currentIndexChanged.connect(self._check)
            form.addRow(label, box)
            self.boxes[key] = box
        lay.addLayout(form)
        self.level_buttons = {}
        batches = ws.image_batches()
        for level, label in self.LEVELS:
            b = QRadioButton(label)
            if level == "batch" and not all(batches.get(s) for s in shas):
                b.setEnabled(False)
                b.setToolTip("Not every selected image is in a batch (Set batch...)")
            self.level_buttons[level] = b
            lay.addWidget(b)
        self.level_buttons["image"].setChecked(True)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("why (needed for these images only), e.g. exported with channels swapped")
        lay.addWidget(self.reason)
        self.note = QLabel("")
        self.note.setStyleSheet("color: #e8a33d")
        lay.addWidget(self.note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.said: list[str] = []
        self._check()

    def values(self) -> tuple[int, int, int | None]:
        return tuple(self.boxes[k].currentData() for k in ("dapi", "vrc", "marker"))

    def stains(self) -> dict[str, int]:
        """The named stains, {name: channel} (the DAPI and ICP8 channels are named by their boxes)."""
        d, v, _ = self.values()
        return {e.text().strip().lower(): i for i, e in enumerate(self.stain_edits)
                if e.text().strip() and i not in (d, v)}  # fmt: skip

    def level(self) -> str:
        return next(k for k, b in self.level_buttons.items() if b.isChecked())

    def _check(self, *_) -> bool:
        d, v, m = self.values()
        ok = d != v and m not in (d, v)
        self.note.setText("" if ok else "Each stain needs its own channel.")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)
        return ok

    def _accept(self) -> None:
        level = self.level()
        if level == "image" and not self.reason.text().strip():
            self.note.setText("Say why these images differ (kept in recap.yaml for whoever reads it next).")
            return
        try:
            self.said = self.ws.set_channels(
                self.shas, level, *self.values(), reason=self.reason.text().strip() or None, stains=self.stains()
            )
        except (RecapError, ValueError) as e:
            self.note.setText(str(e))
            return
        self.accept()


def metadata_value(text: str):
    """What a typed metadata value is stored as: a number where it reads as one, true / false, else the
    text as typed (dates, lists and yes / no words too); None for nothing."""
    import yaml

    text = text.strip()
    if not text:
        return None
    try:
        v = yaml.safe_load(text)
    except yaml.YAMLError:
        return text
    if not isinstance(v, (int, float, bool)) or isinstance(v, bool) and text.lower() not in ("true", "false"):
        return text
    return v


class MetadataGrid(QDialog):
    """Every image's metadata as a table: images as rows, fields as columns. Type in a cell, paste a
    block copied from a spreadsheet (Ctrl+V), add a field. A value in grey italics comes from the
    workspace or the image's batch; typing over it gives the image its own. Save writes the changed
    cells, each for its image (a cell set back to what the batch or workspace says gives up the
    image's own). Import / Export: the same as one YAML file (recap.metadata_io)."""

    FIXED = 2  # the image and batch columns

    def __init__(self, ws: Workspace, shas: list[str] | None = None, parent=None):
        from qtpy.QtGui import QKeySequence, QShortcut
        from qtpy.QtWidgets import QTableWidget

        from recap.config import METADATA_SUGGESTED

        super().__init__(parent)
        self.ws, self.only = ws, shas
        self.setWindowTitle("recap: metadata table")
        self.resize(900, 560)
        lay = QVBoxLayout(self)
        head = QLabel("What is known about each image. Type in a cell or paste from a spreadsheet (Ctrl+V); "
                      "<i>grey italics</i>: from the workspace or the image's batch. No count changes.")  # fmt: skip
        head.setWordWrap(True)
        lay.addWidget(head)
        self.table = QTableWidget(0, self.FIXED)
        self.table.verticalHeader().setVisible(False)
        self.table.setToolTip("One row per image, one column per field. Empty a cell to remove the image's own value.")
        lay.addWidget(self.table, 1)
        QShortcut(QKeySequence.StandardKey.Paste, self.table, activated=self.paste)
        row = QHBoxLayout()
        self.field = QComboBox()
        self.field.setEditable(True)
        self.field.addItems(list(METADATA_SUGGESTED))
        for i, tip in enumerate(METADATA_SUGGESTED.values()):
            self.field.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
        self.field.setCurrentText("")
        self.field.lineEdit().setPlaceholderText("a new field, e.g. viral_strain")
        self.field.setToolTip("Choose a usual field or type any name of your own, then Add column")
        row.addWidget(self.field, 1)
        for label, fn, tip in (
            ("Add column", self.add_field, "Add this field as a new column"),
            ("Import YAML...", self.import_file, "Set metadata from a YAML file (workspace, batches, images by file "
             "name or pattern): says what it will set, and what matches nothing, before it does"),
            ("Export YAML...", self.export_file, "Write this workspace's metadata, with every image listed, as a "
             "YAML file to fill in elsewhere and import again"),
        ):  # fmt: skip
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.note = QLabel("")
        self.note.setStyleSheet("color: #e8a33d")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setToolTip("Save the changed cells")
        self.buttons.button(QDialogButtonBox.StandardButton.Close).setToolTip("Close (asks first if cells are unsaved)")
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.said: list[str] = []
        self.saved = False
        self.load()

    # ---- the table ------------------------------------------------------------------------------------
    def load(self) -> None:
        from qtpy.QtWidgets import QTableWidgetItem

        ws = self.ws
        self.rows = [
            r for r in ws.status() if r["state"] != "ignored" and (self.only is None or r["sha256"] in self.only)
        ]
        self.fields = ws.metadata_fields()
        base = dict(ws.settings().metadata)
        batches = {}
        self.above: dict[str, dict] = {}  # sha -> what the workspace and its batch give it
        for r in self.rows:
            b = r.get("batch")
            if b and b not in batches:
                batches[b] = {k.split(".", 1)[1]: v for k, v in ws.level_settings("batch", b).items()
                              if k.startswith("metadata.")}  # fmt: skip
            self.above[r["sha256"]] = base | batches.get(b, {})
        self.table.blockSignals(True)
        self.table.setColumnCount(self.FIXED + len(self.fields))
        self.table.setHorizontalHeaderLabels(["image", "batch", *self.fields])
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            for c, text in enumerate((r["name"], r.get("batch") or "")):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setData(Qt.ItemDataRole.UserRole, r["sha256"])
                self.table.setItem(i, c, item)
            for c, f in enumerate(self.fields):
                self.table.setItem(i, self.FIXED + c, self._cell(r, f))
        self.table.blockSignals(False)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, min(self.table.columnWidth(0), 280))

    def _cell(self, r: dict, f: str):
        from qtpy.QtWidgets import QTableWidgetItem

        v = (r.get("metadata") or {}).get(f)
        item = QTableWidgetItem("" if v is None else str(v))
        above = self.above[r["sha256"]].get(f)
        if v is not None and above == v:  # (inherited: the image holds none of its own)
            font = item.font()
            font.setItalic(True)
            item.setFont(font)
            item.setForeground(Qt.GlobalColor.gray)
            item.setToolTip("From the workspace or the image's batch. Type over it to give this image its own.")
        return item

    def add_field(self) -> None:
        from qtpy.QtWidgets import QTableWidgetItem

        from recap.config import metadata_field

        try:
            name = metadata_field(self.field.currentText())
        except ValueError as e:
            self.note.setText(str(e))
            return
        self.note.setText("")
        self.field.setCurrentText("")
        if name not in self.fields:
            self.fields.append(name)
            c = self.table.columnCount()
            self.table.insertColumn(c)
            self.table.setHorizontalHeaderItem(c, QTableWidgetItem(name))
            for i in range(self.table.rowCount()):
                self.table.setItem(i, c, QTableWidgetItem(""))
        self.table.setCurrentCell(max(self.table.currentRow(), 0), self.FIXED + self.fields.index(name))

    def set_cell(self, image: str, field: str, text) -> None:
        """Type into one cell (by image name and field): what editing the table does."""
        i = next(k for k, r in enumerate(self.rows) if r["name"] == image)
        self.table.item(i, self.FIXED + self.fields.index(field)).setText("" if text is None else str(text))

    def paste(self, text: str | None = None) -> None:
        """A block of cells (tab between columns, a line per row, as spreadsheets copy them), from the
        current cell down and right; cells past the table's edge are left out."""
        from qtpy.QtWidgets import QApplication

        text = QApplication.clipboard().text() if text is None else text
        r0, c0 = max(self.table.currentRow(), 0), max(self.table.currentColumn(), self.FIXED)
        skipped = 0
        for dr, line in enumerate(text.rstrip("\n").split("\n")):
            for dc, value in enumerate(line.rstrip("\r").split("\t")):
                item = self.table.item(r0 + dr, c0 + dc)
                if item is None:
                    skipped += 1
                else:
                    item.setText(value.strip())
        self.note.setText(f"{skipped} pasted cell(s) were past the table's edge and left out." if skipped else "")

    def changes(self) -> dict[str, dict]:
        """{sha: {field: value}} for the cells that differ from what the image has now. A cell set to
        what its batch or the workspace gives (or emptied) gives up the image's own value: None."""
        out: dict[str, dict] = {}
        for i, r in enumerate(self.rows):
            now = r.get("metadata") or {}
            for c, f in enumerate(self.fields):
                v = metadata_value(self.table.item(i, self.FIXED + c).text())
                if v == now.get(f) and type(v) is type(now.get(f)):
                    continue
                above = self.above[r["sha256"]].get(f)
                out.setdefault(r["sha256"], {})[f] = None if v is None or v == above else v
        return out

    def save(self) -> None:
        self.table.setCurrentCell(-1, -1)  # (finish an edit in progress)
        changes = self.changes()
        if not changes:
            self.note.setText("Nothing changed.")
            return
        try:
            for sha, values in changes.items():
                self.said += self.ws.set_metadata([sha], "image", values)
        except (RecapError, ValueError) as e:
            self.note.setText(str(e))
            self.load()
            return
        self.saved = True
        self.load()
        cells = sum(len(v) for v in changes.values())
        self.note.setText(f"Saved {cells} cell(s) for {len(changes)} image(s). Every result stays up to date.")

    def reject(self) -> None:
        self.table.setCurrentCell(-1, -1)
        if self.changes() and not messages.ask(self, "Close without saving the changed cells?"):
            return
        super().done(int(self.saved))

    # ---- one YAML file ---------------------------------------------------------------------------------
    def import_file(self, path: Path | None = None) -> None:
        from recap import metadata_io

        path = path or messages.open_file(self, "Metadata file", self.ws.root, "YAML (*.yaml *.yml)")
        if not path:
            return
        try:
            plan = metadata_io.plan(self.ws, metadata_io.load(Path(path).read_text(encoding="utf-8")))
        except (RecapError, OSError, ValueError) as e:
            self.note.setText(f"{Path(path).name}: {e}")
            return
        if not plan.steps:
            self.note.setText(f"{Path(path).name}: nothing to set. " + "; ".join(plan.problems))
            return
        unsaved = " Cells changed here and not saved are lost." if self.changes() else ""
        if not messages.ask(self, plan.summary() + f".{unsaved} Set it?"):
            return
        self.said += metadata_io.apply(self.ws, plan)
        self.saved = True
        self.load()
        self.note.setText(plan.summary() + ".")

    def export_file(self, path: Path | None = None) -> None:
        from recap import metadata_io

        path = path or messages.save_file(self, "Save the metadata as", self.ws.root / "metadata.yaml",
                                          "YAML (*.yaml *.yml)")  # fmt: skip
        if not path:
            return
        doc = metadata_io.template(self.ws)
        Path(path).write_text(metadata_io.dump(doc), encoding="utf-8")
        self.note.setText(f"Wrote {Path(path).name}: {len(doc['images'])} image(s). Fill it in, then Import YAML... "
                          "(saved cells only: save first).")  # fmt: skip


class MetadataDialog(QDialog):
    """Facts about the selected images (viral strain, MOI, organoid age... any fields): for these
    images, their batches or the whole workspace. Shows what the first image has now and where each
    value comes from; only the rows changed here are saved, at the chosen level. An emptied value
    removes the field at that level. Same as: recap metadata set field=value [--batch B | --image I]"""

    LEVELS = (("image", "These images only"), ("batch", "Their staining batch(es)"), ("workspace", "Every image"))

    def __init__(self, ws: Workspace, shas: list[str], parent=None):
        from qtpy.QtWidgets import QRadioButton, QTableWidget, QTableWidgetItem

        from recap.config import METADATA_SUGGESTED

        super().__init__(parent)
        self.ws, self.shas = ws, shas
        self._item = QTableWidgetItem
        names = [ws.image(s)["image"]["name"] for s in shas]
        self.setWindowTitle("recap: metadata")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>{names[0]}</b>" + (f" and {len(names) - 1} more" if len(names) > 1 else "")
                      + ": what is known about them. Any fields; recap shows them with every table and result, "
                      "and never computes with them.")  # fmt: skip
        head.setWordWrap(True)
        lay.addWidget(head)
        self.before = dict(ws.metadata([shas[0]]).get(shas[0], {}))
        sources = ws.metadata_sources(shas[0])
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["field", "value", "from"])
        self.table.horizontalHeaderItem(0).setToolTip("The field's name: lower case, words joined by _")
        self.table.horizontalHeaderItem(1).setToolTip("Its value: text or a number. Empty it to remove the field")
        self.table.horizontalHeaderItem(2).setToolTip(
            "Where the value comes from now: the workspace, a batch or the image"
        )
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table)
        for k, v in self.before.items():
            self._row(k, v, sources.get(k, "workspace"))
        row = QHBoxLayout()
        self.field = QComboBox()
        self.field.setEditable(True)
        used = set(self.before)
        for name in [*ws.metadata_fields(), *METADATA_SUGGESTED]:
            if name not in used and self.field.findText(name) < 0:
                self.field.addItem(name)
                self.field.setItemData(self.field.count() - 1, METADATA_SUGGESTED.get(name, "A field already used in "
                                       "this workspace"), Qt.ItemDataRole.ToolTipRole)  # fmt: skip
        self.field.setCurrentText("")
        self.field.lineEdit().setPlaceholderText("field, e.g. viral_strain (or type a new one)")
        self.field.setToolTip("Choose a usual field or type any name of your own")
        row.addWidget(self.field, 1)
        add = QPushButton("Add field")
        add.setToolTip("Add this field as a new row; then type its value")
        add.clicked.connect(self.add_field)
        row.addWidget(add)
        lay.addLayout(row)
        self.level_buttons = {}
        batches = ws.image_batches()
        for level, label in self.LEVELS:
            b = QRadioButton(label)
            b.setToolTip({"image": "Save the changed rows for the selected images only",
                          "batch": "Save the changed rows for every image of their staining batch(es)",
                          "workspace": "Save the changed rows for every image of the workspace"}[level])  # fmt: skip
            if level == "batch" and not all(batches.get(s) for s in shas):
                b.setEnabled(False)
                b.setToolTip("Not every selected image is in a batch (Set batch...)")
            self.level_buttons[level] = b
            lay.addWidget(b)
        self.level_buttons["image"].setChecked(True)
        self.note = QLabel("")
        self.note.setStyleSheet("color: #e8a33d")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.said: list[str] = []

    def _row(self, field: str, value, source: str = "") -> int:
        r = self.table.rowCount()
        self.table.insertRow(r)
        name = self._item(field)
        name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
        src = self._item(source.replace("batch:", "batch "))
        src.setFlags(src.flags() & ~Qt.ItemFlag.ItemIsEditable)
        src.setForeground(Qt.GlobalColor.gray)
        self.table.setItem(r, 0, name)
        self.table.setItem(r, 1, self._item("" if value is None else str(value)))
        self.table.setItem(r, 2, src)
        return r

    def add_field(self) -> None:
        from recap.config import metadata_field

        try:
            name = metadata_field(self.field.currentText())
        except ValueError as e:
            self.note.setText(str(e))
            return
        rows = {self.table.item(r, 0).text(): r for r in range(self.table.rowCount())}
        r = rows[name] if name in rows else self._row(name, "", "new")
        self.note.setText("")
        self.field.setCurrentText("")
        self.table.setCurrentCell(r, 1)
        self.table.editItem(self.table.item(r, 1))

    def set_value(self, field: str, value) -> None:
        """Set a row's value (adding the row if the field is new): what typing in the table does."""
        from recap.config import metadata_field

        self.field.setCurrentText(field)
        self.add_field()
        rows = {self.table.item(r, 0).text(): r for r in range(self.table.rowCount())}
        item = self.table.item(rows[metadata_field(field)], 1)
        self.table.closePersistentEditor(item)
        self.table.setCurrentCell(-1, -1)
        item.setText("" if value is None else str(value))

    def changes(self) -> dict:
        """The rows changed here: {field: value}, None for an emptied one. Numbers are stored as numbers."""
        out = {}
        for r in range(self.table.rowCount()):
            k, text = self.table.item(r, 0).text(), self.table.item(r, 1).text().strip()
            old = self.before.get(k)
            if text == ("" if old is None else str(old)):
                continue
            out[k] = metadata_value(text)
        return out

    def level(self) -> str:
        return next(k for k, b in self.level_buttons.items() if b.isChecked())

    def _accept(self) -> None:
        self.table.setCurrentCell(-1, -1)  # (finish an edit in progress)
        changes = self.changes()
        if not changes:
            self.note.setText("Nothing changed: type a value, or add a field.")
            return
        try:
            self.said = self.ws.set_metadata(self.shas, self.level(), changes)
        except (RecapError, ValueError) as e:
            self.note.setText(str(e))
            return
        self.accept()


class DeleteDialog(QDialog):
    """Confirm deleting images: lists what goes with them (manual counts, corrected masks)."""

    def __init__(self, ws: Workspace, shas: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("recap: delete images")
        lay = QVBoxLayout(self)
        lines = []
        for s in shas:
            info = ws.image(s)
            extra = [f"{len(info['counts'])} manual count(s)"] if info["counts"] else []
            extra += [f"{len(info['masks'])} corrected mask(s)"] if info["masks"] else []
            lines.append(f"<li>{info['image']['name']}" + (f" <b>with {' and '.join(extra)}</b>" if extra else "")
                         + "</li>")  # fmt: skip
        lay.addWidget(QLabel(
            f"Delete {len(shas)} image(s) from the workspace?<ul>{''.join(lines)}</ul>"
            "The files, outputs, counts and masks are moved to <i>recap-data/deleted/</i> (with a list in "
            "deleted.json), so they can be recovered by hand. Delete that folder to free the space."
        ))  # fmt: skip
        buttons = QDialogButtonBox()
        buttons.addButton("Delete", QDialogButtonBox.ButtonRole.DestructiveRole).clicked.connect(self.accept)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel).clicked.connect(self.reject)
        lay.addWidget(buttons)


class UninstallDialog(QDialog):
    """Uninstall recap (same as `recap uninstall`): what goes, what stays, then close the app."""

    def __init__(self, parent=None):
        from qtpy.QtWidgets import QCheckBox

        from recap import uninstall as u

        super().__init__(parent)
        self.setWindowTitle("recap: uninstall")
        lay = QVBoxLayout(self)
        self.base = u.plan()
        self.what = QLabel()
        self.what.setWordWrap(True)
        self.what.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.what)
        self.all_versions = QCheckBox("Also delete older installed versions")
        olds = u.other_versions(self.base.install) if self.base.install else []
        self.all_versions.setEnabled(bool(olds))
        self.all_versions.setToolTip("\n".join(map(str, olds)) or "No other versions are installed")
        self.settings = QCheckBox(
            "Also delete my recap settings (Fiji location, my name, recent workspaces, logs, "
            "saved sign-ins, downloaded modules)"
        )
        self.model = QCheckBox(
            "Also delete the pretrained StarDist model and the assistant's AI model (shared with other recap installs)"
        )
        for b in (self.all_versions, self.settings, self.model):
            b.toggled.connect(self._show)
            lay.addWidget(b)
        keep = QLabel("<b>Your workspaces are not touched</b>: images, counts, corrected masks, settings and "
                      "trained models stay in their folders.")  # fmt: skip
        keep.setWordWrap(True)
        lay.addWidget(keep)
        self.buttons = QDialogButtonBox()
        self.go = self.buttons.addButton("Uninstall and close recap", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.go.clicked.connect(self.accept)
        self.buttons.addButton(QDialogButtonBox.StandardButton.Cancel).clicked.connect(self.reject)
        lay.addWidget(self.buttons)
        self._show()

    def plan(self):
        from recap import uninstall as u

        return u.plan(self.all_versions.isChecked(), self.settings.isChecked(), self.model.isChecked())

    def _show(self, *_) -> None:
        p = self.plan()
        lines = "".join(f"<li>{line}</li>" for line in p.lines()) or "<li>nothing</li>"
        note = ("" if p.install else "<p>recap runs from a source folder here (pixi): only its icons are removed; "
                "delete the folder yourself to remove recap.</p>")  # fmt: skip
        self.what.setText(f"This removes:<ul>{lines}</ul>{note}"
                          + ("<p>The program's folder is deleted a moment after recap closes.</p>" if p.install
                             else ""))  # fmt: skip
        self.go.setEnabled(bool(p.lines()))
        self.go.setText("Uninstall and close recap" if p.install else "Remove")
