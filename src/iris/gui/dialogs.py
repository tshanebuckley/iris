"""Dialogs of the IRIS panel: an image's summary, batches, making a folder a
workspace, an image's channels, and deleting images."""

from __future__ import annotations

from pathlib import Path

from qtpy.QtCore import Qt
from qtpy.QtGui import QFont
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

from iris.compat import read_table
from iris.errors import IrisError
from iris.gui import common as C
from iris.gui import messages
from iris.workspace import Workspace


class SummaryDialog(QDialog):
    """One image: file details, its runs, corrected masks, and plots."""

    def __init__(self, ws: Workspace, sha: str, parent=None):
        super().__init__(parent)
        info = ws.image(sha)
        im = info["image"]
        self.setWindowTitle(f"IRIS: {im['name']}")
        lay = QVBoxLayout(self)
        lines = [
            f"<b>{im['name']}</b>  {im['width']} x {im['height']} px, {im['channels']} channel(s), {im['dtype']}"
            + (f", {im['pixel_size']:.3f} um/px" if im["pixel_size"] else ""),
            f"<small>{im['path']}<br>SHA-256 {sha[:16]}...</small>",
        ]
        lay.addWidget(QLabel("<br>".join(lines)))
        lay.addWidget(QLabel("Runs (one row each; every method)"))
        t = C.table(["run", "method", "segmentation", "nuclei", "range", "ICP8+", "QC"])
        C.fill(t, [[r["stamp"], r.get("counting_method") or "", r["method"] or "", r["n_nuclei"],
                    f"{r['n_nuclei_low']}-{r['n_nuclei_high']}" if r["n_nuclei_low"] is not None else "-",
                    r["n_icp8_pos"], r["qc_flags"]] for r in info["results"]])  # fmt: skip
        lay.addWidget(C.fit_height(t))
        lay.addWidget(QLabel(f"Corrected masks: {len(info['masks'])}"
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
        ax1, ax2 = fig.subplots(1, 2)
        ax1.hist(df["area"], bins=30, color="#2a78d6")
        ax1.set_title("nucleus area (px)", fontsize=9)
        if "icp8_area_fraction" in df:
            ax2.hist(df["icp8_area_fraction"], bins=30, color="#1baf7a")
            ax2.set_title("ICP8+ area fraction per nucleus", fontsize=9)
        else:  # (a module's method that does not measure it)
            pos = int(df["icp8_pos"].astype(bool).sum())
            ax2.bar(["ICP8-", "ICP8+"], [len(df) - pos, pos], color=["#2a78d6", "#eb6834"])
            ax2.set_title("nuclei by ICP8 call", fontsize=9)
        for ax in (ax1, ax2):
            ax.tick_params(labelsize=7)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
        return FigureCanvasQTAgg(fig)


class BatchesDialog(QDialog):
    """Staining batches: their images and settings; rename and delete."""

    def __init__(self, ws: Workspace, parent=None):
        super().__init__(parent)
        self.ws = ws
        self.setWindowTitle("IRIS: staining batches")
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
            except IrisError as e:
                messages.warning(self, "IRIS", str(e))
            self.refresh()
            C.STATE.changed()

    def delete(self) -> None:
        name = self.selected()
        if (
            name
            and messages.question(
                self, "IRIS", f"Delete batch {name!r} and its settings? Its images stay, in no batch."
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.ws.delete_batch(name)
            self.refresh()
            C.STATE.changed()


def make_workspace(parent, folder: Path) -> Workspace | None:
    """Open a folder as a workspace; if it has no iris.yaml yet, ask how to make one."""
    from iris.workspace import SETTINGS_NAME, Workspace, init_workspace

    folder = Path(folder)
    if (folder / SETTINGS_NAME).is_file():
        return Workspace(folder)
    m = QMessageBox(parent)
    m.setWindowTitle("IRIS: new workspace")
    m.setText(f"{folder.name} has no iris settings (iris.yaml) yet. Make it a workspace:")
    m.setInformativeText(
        "Copy a settings file you already use (recommended), or start from IRIS's defaults and check "
        "the channel numbers in Guided mode or iris.yaml."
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
    except (IrisError, ValueError) as e:
        messages.warning(parent, "IRIS", f"Could not make the workspace:\n{e}")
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
        self.setWindowTitle("IRIS: add images")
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
        from iris.layout import RAW, group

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
    """The file dialog's filter: every image file type IRIS reads (iris.workspace.IMAGE_SUFFIXES)."""
    from iris.workspace import IMAGE_SUFFIXES

    return "Images (" + " ".join(f"*{s}" for s in IMAGE_SUFFIXES) + ")"


def add_images(parent, ws: Workspace, folder: bool = False):
    """Ask for files (or a folder), then for their batch, and add them. Returns the AddResult or None."""
    from iris.workspace import IMAGE_SUFFIXES, image_files_in

    if folder:
        d = messages.open_folder(parent, "Folder with images (subfolders included)")
        sources = [d] if d else []
    else:
        sources = messages.open_files(parent, "Images to add", filter=image_filter())
    if not sources:
        return None
    files = image_files_in(sources)
    if not files:
        messages.information(parent, "IRIS", "No images there (" + ", ".join(IMAGE_SUFFIXES) + ").")
        return None
    d = AddImagesDialog(ws, files, parent)
    if messages.run(d) != QDialog.DialogCode.Accepted:
        return None
    try:
        return ws.add_images(files, d.batch(), note=d.note.text().strip() or None)
    except IrisError as e:
        messages.warning(parent, "IRIS", str(e))
        return None


def file_channel_names(path: Path, how_many: int) -> list[str]:
    """What the file itself calls each channel ("" where it says nothing). Shown as a hint only: no
    stain is chosen from it."""
    from iris.stains import file_info

    names = file_info(path)["channels"]
    return [str(names[i]) if i < len(names) and names[i] else "" for i in range(how_many)]


def thumbnail(a, size: int = 150, colour: str = ""):
    """A channel as a small picture (1st-99.8th percentile stretched), for choosing channels: grey,
    or from black to `colour` ("#rrggbb", the colour the file shows the channel in)."""
    import numpy as np
    from qtpy.QtGui import QImage, QPixmap

    step = max(1, max(a.shape) // size)
    a = np.asarray(a[::step, ::step], dtype=np.float32)
    lo, hi = np.percentile(a, (1, 99.8))
    g = np.ascontiguousarray((np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1) * 255).astype(np.uint8))
    if len(colour) == 7 and colour.startswith("#"):
        rgb = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
        c = np.ascontiguousarray(np.stack([(g.astype(np.uint16) * v // 255).astype(np.uint8) for v in rgb], -1))
        q = QImage(c.data, c.shape[1], c.shape[0], 3 * c.shape[1], QImage.Format.Format_RGB888)
        return QPixmap.fromImage(q.copy())
    q = QImage(g.data, g.shape[1], g.shape[0], g.shape[1], QImage.Format.Format_Grayscale8)
    return QPixmap.fromImage(q.copy())


class ChannelsDialog(QDialog):
    """Which stain is in each channel of the selected images. Every channel of the first image is
    shown with a "?" until a person chooses its stain from the list (every stain this workspace has
    used) or types a new name, which joins the list when saved. Nothing is guessed: not from the
    file's name, not from what the file calls its channels, not from iris.yaml. A channel that was
    not stained is set to "None" (it is not used); every channel is said before the choice can be
    saved. Saved, the choice is recorded as that person's and the images can be counted. The marker
    mask (step D of Masks) is not chosen here: it is one of the things to run, listed on the Image
    page once the stains are saved; a marker chosen before is kept while its stain is.

    A channel the file itself gives a colour (the microscope's, or ImageJ's) is shown in it, with
    the colour named under it. That is how the file draws the channel, not which stain it holds.
    Same as: iris channels IMAGE dapi=N icp8=M [STAIN=K ...] [--marker STAIN]

    Where the slide's own record came over (labtrack's metadata, `stained_for`), the proteins it says
    were stained for are put at the top of each list and shown in bold. That is an order, not a guess:
    nothing is chosen, every channel still starts at "?", and the rest of the stains are all there
    under them. A slide carries a stain for each of its regions and the image does not say which region
    it is, so every one of them is offered."""

    UNSET = "?"  # not said yet
    NONE = "None"  # said: no stain in this channel (it is not used)
    SAVE_TIP = "Save the stains for the selected image(s), as chosen by you: they can be counted from now on"

    def __init__(self, ws: Workspace, shas: list[str], parent=None):
        from qtpy.QtWidgets import QGridLayout

        from iris.io import load_channels

        super().__init__(parent)
        self.ws, self.shas = ws, shas
        names = [ws.image(s)["image"]["name"] for s in shas]
        self.setWindowTitle("IRIS: channels")
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>{names[0]}</b>" + (f" and {len(names) - 1} more" if len(names) > 1 else "")
                      + ": which stain is in each channel? Choose from the list or type a new name. "
                      "<b>dapi</b> and <b>icp8</b> are both needed; a channel that was not stained: "
                      "<b>None</b>.")  # fmt: skip
        head.setWordWrap(True)
        lay.addWidget(head)
        path = ws.image_path(shas[0])
        img = load_channels(path)
        self.count = len(img)
        said = file_channel_names(path, len(img))
        from iris.stains import colour_name, file_info

        own = [*file_info(path)["colours"], *[""] * len(img)][: len(img)]  # (the file's colour per channel)
        chosen = bool(ws.channels_chosen([shas[0]]).get(shas[0]))
        now: dict[int, str] = {}
        if chosen:  # (the stains a person chose before: shown as they are; else every channel is "?")
            inp = ws.resolve(shas[0]).cfg.input
            now = {ch: name for name, ch in inp.stains.items()} | {inp.dapi_channel: "dapi", inp.vrc_channel: "icp8"}
        self.thumbs = QWidget()
        grid = QGridLayout(self.thumbs)
        known = ws.markers()
        wanted = self._stained_for(ws, shas)
        known = wanted + [n for n in known if n not in wanted]
        bold = QFont()
        bold.setBold(True)
        self.captions: list[QLabel] = []
        self.picks: list[QComboBox] = []
        for i, ch in enumerate(img):
            pic = QLabel()
            pic.setPixmap(thumbnail(ch, colour=own[i]))
            hint = f". The file calls it: {said[i]} (not used to choose the stain)" if said[i] else ""
            tint = f", in the colour the file shows it in ({colour_name(own[i])})" if own[i] else ""
            pic.setToolTip(f"Channel {i} of the file, as it is (brightness stretched){tint}{hint}")
            grid.addWidget(pic, 0, i)
            cap = QLabel()
            cap.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            cap.setMinimumWidth(150)  # (as wide as its preview: a long stain name is not cut off)
            grid.addWidget(cap, 1, i)
            self.captions.append(cap)
            box = QComboBox()
            box.setEditable(True)
            box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            if not chosen:
                box.addItem(self.UNSET)
            box.addItem(self.NONE)
            box.setItemData(box.count() - 1, "No stain in this channel: it is not used", Qt.ItemDataRole.ToolTipRole)
            box.addItems(known)
            for name in wanted:
                at = box.findText(name)
                if at >= 0:
                    box.setItemData(at, bold, Qt.ItemDataRole.FontRole)
            box.setCurrentText(now.get(i, self.NONE if chosen else self.UNSET))
            box.lineEdit().setPlaceholderText("stain, e.g. vimentin")
            box.setToolTip("This channel's stain: choose one this workspace has used, or type a new name (lower-case "
                           "letters, digits, - and _), which joins the list when you save. None: no stain in "
                           "this channel. DAPI and ICP8 are needed."
                           + (f" In bold at the top: what the slide's own record says it was stained for "
                              f"({', '.join(wanted)}). Still yours to choose." if wanted else ""))  # fmt: skip
            box.currentTextChanged.connect(self._check)
            grid.addWidget(box, 2, i)
            self.picks.append(box)
            if own[i]:  # (the colour the file gives this channel: shown, never used to choose)
                swatch = QLabel(f"<span style='color:{own[i]}'>&#9632;</span> file colour: {colour_name(own[i])}")
                swatch.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                swatch.setToolTip(f"The colour this file shows channel {i} in ({own[i]}), as the microscope or "
                                  "ImageJ saved it. It does not say which stain the channel holds.")  # fmt: skip
                grid.addWidget(swatch, 3, i)
        self.file_colours = own
        lay.addWidget(self.thumbs)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("a note (optional), e.g. exported with channels swapped")
        self.reason.setToolTip("Kept with the image's settings, for whoever reads them next")
        lay.addWidget(self.reason)
        # Who chose: shown here and changed here, so that Save never has to ask (a question that opened
        # on Save and was closed, or not seen, left Save doing nothing without a word).
        from iris.usersettings import default_counter_name

        self.by = default_counter_name()
        who = QHBoxLayout()
        self.by_label = QLabel()
        self.by_label.setToolTip("The name the choice is recorded under: the one IRIS remembers for you, else "
                                 "this computer's login name")  # fmt: skip
        who.addWidget(self.by_label, 1)
        self.by_btn = QPushButton("Your name...")
        self.by_btn.setToolTip("Change the name counts, corrected masks and this choice are saved under")
        self.by_btn.clicked.connect(self._ask_name)
        who.addWidget(self.by_btn)
        lay.addLayout(who)
        self._show_name()
        self.note = QLabel("")
        self.note.setStyleSheet("color: #e8a33d")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        save, cancel = QDialogButtonBox.StandardButton.Save, QDialogButtonBox.StandardButton.Cancel
        self.buttons = QDialogButtonBox(save | cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setToolTip(self.SAVE_TIP)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setToolTip("Close without changing anything")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.said: list[str] = []
        self._check()

    def stains(self) -> dict[str, int]:
        """What is chosen now, {stain: channel} (channels at ? or None are not in it)."""
        out: dict[str, int] = {}
        for i, box in enumerate(self.picks):
            name = box.currentText().strip().lower()
            if name and name not in self._unused():
                out.setdefault(name, i)
        return out

    def _unused(self) -> tuple[str, str]:
        return (self.UNSET, self.NONE.lower())

    def marker_stain(self, sha: str | None = None) -> str | None:
        """The stain an image's marker mask is made from (sha; None: the first image's): the one it
        was, while that stain is still chosen."""
        was = self._marker_of(sha or self.shas[0])
        return was if was in self.stains() else None

    def _marker_of(self, sha: str) -> str | None:
        """The stain this image's marker mask is made from now (None: none, or nobody chose its stains)."""
        if not self.ws.channels_chosen([sha]).get(sha):
            return None
        inp = self.ws.resolve(sha).cfg.input
        return next((n for n, ch in inp.stains.items() if ch == inp.neuron_channel), None)

    def problem(self) -> str:
        """Why the choice cannot be saved as it is ("" if it can)."""
        from iris.config import InputConfig

        names = [b.currentText().strip().lower() for b in self.picks]
        used = [n for n in names if n and n not in self._unused()]
        if twice := sorted({n for n in used if used.count(n) > 1}):
            return f"{', '.join(twice)}: chosen for more than one channel. Each stain needs its own channel."
        if missing := [n for n in self.ws.FIXED_STAINS if n not in used]:
            return f"Choose the channel of {' and '.join(missing)}: IRIS's counting needs both."
        if open_ := [str(i) for i, n in enumerate(names) if not n or n == self.UNSET]:
            return f"Channel {', '.join(open_)}: choose its stain, or None if it was not stained."
        try:
            InputConfig.model_validate({"stains": {n: 0 for n in used if n not in self.ws.FIXED_STAINS}})
        except ValueError:
            return "A stain's name: lower-case letters, digits, - and _ (e.g. vimentin, map2, b3-tubulin)."
        return ""

    @staticmethod
    def _stained_for(ws: Workspace, shas: list[str]) -> list[str]:
        """The proteins these images' metadata says their slide was stained for, in the order met and
        without repeats. The field is `stained_for`, as `iris.metadata_io` writes it from a labdomain
        document; a name the workspace has never seen is kept, so a new stain is offered too."""
        out: dict[str, None] = {}
        try:
            meta = ws.metadata(shas)
        except IrisError:
            return []
        for sha in shas:
            for name in str((meta.get(sha) or {}).get("stained_for") or "").split(","):
                name = name.strip().lower()
                if name and name not in (ChannelsDialog.UNSET, ChannelsDialog.NONE.lower()):
                    out.setdefault(name, None)
        return list(out)

    def _check(self, *_) -> bool:
        chosen = self.stains()
        by_channel = {ch: name for name, ch in chosen.items()}
        for i, cap in enumerate(self.captions):
            said = self.picks[i].currentText().strip().lower()
            unused = self.NONE if said == self.NONE.lower() else self.UNSET
            cap.setText(f"channel {i}: <b>{by_channel.get(i, unused)}</b>")
        why = self.problem()
        self.note.setText(why)
        # Save stays a button that can be pressed: greyed out it looked much the same, and a click on
        # it did nothing. Pressed with something missing, it says what (_accept).
        save = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setToolTip(f"Cannot be saved yet: {why}" if why else self.SAVE_TIP)
        return not why

    def _show_name(self) -> None:
        self.by_label.setText(f"Recorded as chosen by <b>{self.by}</b>")

    def _ask_name(self) -> None:
        from iris.gui import common as C

        name = C.counter_name(self, ask=True)
        if name:
            self.by = name
            self._show_name()

    def _accept(self) -> None:
        """Save. Whatever stops it is said in the dialog (and logged): Save never does nothing."""
        import logging

        if not self._check():  # (said in a window of its own: a press of Save always answers)
            messages.warning(self, "IRIS: stains not saved", f"Not saved yet.\n\n{self.problem()}")
            return
        try:
            # Each image keeps its own marker mask: this window does not ask for it, so the first
            # image's (or none) must not become every selected image's without a word.
            markers = {sha: self.marker_stain(sha) for sha in self.shas}
            why = self.reason.text().strip() or None
            self.said = self.ws.set_stains(self.shas, self.stains(), markers, reason=why, by=self.by)
        except (IrisError, ValueError) as e:
            self.note.setText(f"Not saved: {e}")
            return
        except Exception as e:  # noqa: BLE001  (a locked or read-only file, the database busy...: said, not a crash)
            logging.getLogger(__name__).exception("the stains could not be saved")
            from iris.logs import log_dir

            self.note.setText(f"Not saved: {type(e).__name__}: {e}. The details are in IRIS's log "
                              f"({log_dir() / 'iris.log'}).")  # fmt: skip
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
    image's own). Import / Export: the same as one YAML file (iris.metadata_io)."""

    FIXED = 2  # the image and batch columns

    def __init__(self, ws: Workspace, shas: list[str] | None = None, parent=None):
        from qtpy.QtGui import QKeySequence, QShortcut
        from qtpy.QtWidgets import QTableWidget

        from iris.config import METADATA_SUGGESTED

        super().__init__(parent)
        self.ws, self.only = ws, shas
        self.setWindowTitle("IRIS: metadata table")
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

        from iris.config import metadata_field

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
        except (IrisError, ValueError) as e:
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
        from iris import metadata_io

        path = path or messages.open_file(self, "Metadata file", self.ws.root, "YAML (*.yaml *.yml)")
        if not path:
            return
        try:
            plan = metadata_io.plan(self.ws, metadata_io.load(Path(path).read_text(encoding="utf-8")))
        except (IrisError, OSError, ValueError) as e:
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
        from iris import metadata_io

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
    removes the field at that level. Same as: iris metadata set field=value [--batch B | --image I]"""

    LEVELS = (("image", "These images"), ("workspace", "The starting values of new images (iris.yaml)"))

    def __init__(self, ws: Workspace, shas: list[str], parent=None):
        from qtpy.QtWidgets import QRadioButton, QTableWidget, QTableWidgetItem

        from iris.config import METADATA_SUGGESTED

        super().__init__(parent)
        self.ws, self.shas = ws, shas
        self._item = QTableWidgetItem
        names = [ws.image(s)["image"]["name"] for s in shas]
        self.setWindowTitle("IRIS: metadata")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>{names[0]}</b>" + (f" and {len(names) - 1} more" if len(names) > 1 else "")
                      + ": what is known about them. Any fields; IRIS shows them with every table and result, "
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
                          "workspace": "Save the changed rows as iris.yaml's values"}[level])  # fmt: skip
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
        from iris.config import metadata_field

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
        from iris.config import metadata_field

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
        except (IrisError, ValueError) as e:
            self.note.setText(str(e))
            return
        self.accept()


class DeleteDialog(QDialog):
    """Confirm deleting images: lists what goes with them (corrected masks)."""

    def __init__(self, ws: Workspace, shas: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("IRIS: delete images")
        lay = QVBoxLayout(self)
        lines = []
        for s in shas:
            info = ws.image(s)
            extra = [f"{len(info['masks'])} corrected mask(s)"] if info["masks"] else []
            lines.append(f"<li>{info['image']['name']}" + (f" <b>with {' and '.join(extra)}</b>" if extra else "")
                         + "</li>")  # fmt: skip
        lay.addWidget(QLabel(
            f"Delete {len(shas)} image(s) from the workspace?<ul>{''.join(lines)}</ul>"
            "The files, outputs, counts and masks are moved to <i>iris-data/deleted/</i> (with a list in "
            "deleted.json), so they can be recovered by hand. Delete that folder to free the space."
        ))  # fmt: skip
        buttons = QDialogButtonBox()
        buttons.addButton("Delete", QDialogButtonBox.ButtonRole.DestructiveRole).clicked.connect(self.accept)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel).clicked.connect(self.reject)
        lay.addWidget(buttons)
