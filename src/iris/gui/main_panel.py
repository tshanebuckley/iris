"""The image list: the workspace's images and what can be done with them. It is shown on Home
(iris.gui.home); the image window (iris.gui.window) works on the one image that is open.

    [filter] [metadata value] [group by]
    table: image, staining, batch, nuclei, ICP8+, step, then a column per metadata field
    [Open] [Add images v]                                              [More v]

Double-click opens an image in the image window. `run_images` segments the open image (step 2's
Run); every action calls the same library function as the matching command (see docs/gui.md).
"""

from __future__ import annotations

import logging
from pathlib import Path

from qtpy.QtCore import Qt, QUrl
from qtpy.QtGui import QColor, QDesktopServices
from qtpy.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from iris import workflow
from iris.errors import ConfigError, IrisError
from iris.gui import common as C
from iris.gui import messages
from iris.gui.guided import GuidedPage

log = logging.getLogger(__name__)

FILTERS = {  # (ignored images only under "ignored images")
    "all images": lambda r: r["state"] != "ignored",
    "to do": lambda r: r["state"] != "ignored" and workflow.progress(r) != "approved",
    "approved": lambda r: workflow.progress(r) == "approved",
    "ignored images": lambda r: r["state"] == "ignored",
}


class IrisPanel(QWidget):
    COLUMNS = ["image", "staining", "batch", "nuclei", "ICP8+", "step", "date"]
    GROUPS = ("no grouping", "staining", "batch", "step")  # (then one entry per metadata field)

    def __init__(self, napari_viewer, guided: GuidedPage | None = None):
        super().__init__()
        self.viewer = napari_viewer
        self.asker = C.Asker(self)
        self.bridge = C.Bridge()
        self.bridge.progress.connect(lambda i, n: (self.bar.setMaximum(n), self.bar.setValue(i)))
        self._cancel = False
        self.running = False
        # The window an action was asked from when it is not this panel's own (the image window:
        # ImageWindow.for_open). Its dialogs belong to that window: a dialog raises the window it
        # belongs to, and one that belonged to this panel brought Home up over the image.
        self.asker = None
        self.on_running: list = []  # called with (on, shas) when a run starts and ends
        self.tray = None  # (the image window's open images, when there is one)
        self.only: list[str] | None = None  # (an action on these images, whatever the table's selection)
        self.on_say: list = []  # fn(text): where else a message is shown (the image window's status line)
        self.toast_on = None  # fn() -> the window a toast appears on (default: the one this list is in)
        self.on_ran: list = []  # fn(done: bool): a run ended; done: the open image has new masks
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        self.filter = QComboBox()
        self.filter.addItems(list(FILTERS))
        self.filter.currentIndexChanged.connect(self.refresh)
        self.filter.setToolTip("Which images are listed: all, those with a step still to do, the approved ones")
        frow = QHBoxLayout()
        self.stain_filter = QComboBox()
        self.stain_filter.setToolTip(
            "The stains to work on: the combinations found in the loaded images. Unknown: images whose channels "
            "nobody has chosen yet (open one: step 1, Image). With a combination chosen, the list is in two "
            "halves, To do and Analyzed, newest first"
        )
        self.stain_filter.addItem("all stains", None)
        self.stain_filter.activated.connect(self.refresh)
        frow.addWidget(self.stain_filter, 1)
        frow.addWidget(self.filter, 1)
        self.meta_filter = QComboBox()
        self.meta_filter.setToolTip("List only the images with one metadata value (for example moi = 1)")
        self.meta_filter.addItem("any metadata", None)
        self.meta_filter.activated.connect(self.refresh)
        frow.addWidget(self.meta_filter, 1)
        self.group_by = QComboBox()
        self.group_by.setToolTip("Group the images by staining, batch, step or a metadata field; click a group's "
                                 "heading to fold it")  # fmt: skip
        self.group_by.addItems(list(self.GROUPS))
        self.group_by.activated.connect(self.refresh)
        frow.addWidget(self.group_by, 1)
        lay.addLayout(frow)
        self.applies = QLabel("")  # what fits the chosen stains: methods and analyses
        self.applies.setWordWrap(True)
        self.applies.setVisible(False)
        lay.addWidget(self.applies)
        self.folded: set[str] = set()  # group headings folded shut
        self.table = C.table(self.COLUMNS, multi=True)
        self.table.horizontalHeader().setSortIndicator(self.COLUMNS.index("date"), Qt.SortOrder.DescendingOrder)
        self.table.doubleClicked.connect(lambda *_: self.open_selected())
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.itemSelectionChanged.connect(self._buttons)
        self.table.setToolTip("Double-click an image to open it. Ctrl/Shift-click selects several; right-click "
                              "for what can be done with them.")  # fmt: skip
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        lay.addWidget(self.table, 1)
        self.empty = QLabel("No images yet: Add images copies image files or a folder of images into this workspace.")
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet("color: gray")
        self.empty.hide()
        lay.addWidget(self.empty)
        row = QHBoxLayout()
        self.open_btn = QPushButton("Open")
        self.open_btn.setObjectName("primary")
        self.open_btn.setToolTip("Open the selected image: its steps, from the raw image to its results")
        self.open_btn.clicked.connect(self.open_selected)
        row.addWidget(self.open_btn)
        add = QPushButton("Add images")
        add.setToolTip("Copy image files or a folder of images into the workspace")
        add_menu = QMenu(add)
        add_menu.addAction("Image files...", lambda: self.add_images(False))
        add_menu.addAction("A folder of images...", lambda: self.add_images(True))
        add.setMenu(add_menu)
        row.addWidget(add)
        self.cancel_btn = QPushButton("Cancel run")
        self.cancel_btn.setToolTip("Stop the run after the image it is on")
        self.cancel_btn.clicked.connect(self._cancel_run)
        self.cancel_btn.hide()
        row.addWidget(self.cancel_btn)
        row.addStretch()
        more = QToolButton()
        more.setText("More")
        more.setToolTip("Batches, the metadata table, the settings file")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        sections = (
            ("Images", (
                ("Batches...", self.show_batches),
                ("Metadata table...", self.metadata_table),
                ("Rescan folder", self.rescan),
            )),
            ("Settings", (
                ("Edit settings file (iris.yaml)", self.edit_settings),
                ("Export settings file...", self.export_settings),
                ("Import settings file...", self.import_settings),
                ("Your name...", lambda: C.counter_name(self, True)),
            )),
        )  # fmt: skip
        for title, items in sections:
            menu.addSection(title)
            for label, fn in items:
                menu.addAction(label, fn)
        more.setMenu(menu)
        self.more_btn = more
        row.addWidget(more)
        lay.addLayout(row)
        self.buttons_row = row
        self.bar = QProgressBar()
        self.bar.hide()
        lay.addWidget(self.bar)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.setStyleSheet("color: #9aa0aa")
        lay.addWidget(self.msg)

        C.STATE.on_changed.append(self.refresh)
        self.guided = guided or GuidedPage(napari_viewer)
        self.guided.saved.connect(self._settings_saved)
        if C.STATE.workspace is not None:
            self.set_workspace(C.STATE.workspace)
        self._buttons()

    def _buttons(self) -> None:
        self.open_btn.setEnabled(len(self.selected_shas()) == 1)

    # ---- workspace --------------------------------------------------------------------------------
    def open_folder(self, folder: Path | None = None) -> None:
        from iris.gui.dialogs import make_workspace

        if not folder:
            folder = messages.open_folder(self, "Folder with the images")
            if not folder:
                return
        try:
            ws = make_workspace(self, Path(folder))
        except IrisError as e:
            return self.say(str(e))
        if ws is not None:
            self.set_workspace(ws)

    def set_workspace(self, ws) -> None:
        if not self.confirm_leave():
            return
        C.STATE.workspace, C.STATE.sha = ws, None
        C.STATE.context = None
        from iris.modules.manager import SHOWN

        SHOWN.pop(str(ws.root.resolve()), None)  # (a workspace opens on its default method)
        try:
            ws.scan()
        except IrisError as e:
            self.say(str(e))
        C.remember_workspace(ws.root)
        self.viewer.layers.clear()  # (the last workspace's image is not this one's)
        self.refresh()
        if ws.upgrade is not None:
            messages.information(self, "IRIS", ws.upgrade.message())
        C.STATE.tell(C.STATE.on_workspace, ws)
        if not ws.has_settings:
            self.say(f"{ws.root.name} has no settings file yet: press New... and choose this folder.")
        else:
            self.say("")

    stale = False  # something changed in the workspace while the list was not on screen (follow_outside)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.stale:
            self.refresh()

    def refresh(self, *_) -> None:
        self.stale = False
        ws = C.STATE.workspace
        if ws is None:
            return
        from iris import stains

        all_rows = ws.status()
        for r in all_rows:
            found = stains.of_image(ws, r)
            r["stain_group"], r["date"] = found["key"], found["date"]
            r["progress"] = "Analyzed" if workflow.progress(r) == "approved" else "To do"
            r["staining"] = r.get("stains") or "?"  # (?: nobody chose its channels yet)
            r["step"] = workflow.progress(r)
            said = r.get("approved_counts") or {}  # (an approved correction's numbers, not the run's)
            r["shown_nuclei"] = said.get("nuclei", r["n_nuclei"])
            r["shown_icp8"] = said["icp8_pos"] if "icp8_pos" in said else None if said else r["n_icp8_pos"]
        keep = list(FILTERS.values())[max(self.filter.currentIndex(), 0)]
        rows = [r for r in all_rows if keep(r)]
        rows.sort(key=lambda r: r.get("date") or "", reverse=True)  # (newest first; the same date: as listed)
        stain = self._fill_stains(rows)
        if stain is not None:
            rows = [r for r in rows if r["stain_group"] == stain]
        self._show_applies(ws, stain, rows)
        fields = ws.metadata_fields()
        self._fill_choices(rows, fields)
        self.meta_filter.setVisible(bool(fields))
        if (want := self.meta_filter.currentData()) is not None:
            rows = [r for r in rows if (r.get("metadata") or {}).get(want[0]) == want[1]]
        base = len(self.COLUMNS)
        chosen = self.selected_shas()
        self.table.setSortingEnabled(False)
        self.table.setColumnCount(base + len(fields))  # one column per metadata field, after IRIS's own
        self.table.setHorizontalHeaderLabels([*self.COLUMNS, *(f.replace("_", " ") for f in fields)])
        from iris.config import METADATA_SUGGESTED

        tips = ("The image file", "The stains its channels hold (named in step 1, Image)",
                "Its staining batch: images stained together share their settings",
                f"Nuclei found by {ws.active_method()} (from its approved masks once there are any)",
                "Nuclei called ICP8+", "The step the image is waiting at, or approved",
                "When the image was taken (as its file says), else the file's date. Newest first")  # fmt: skip
        for k, tip in enumerate(tips):
            self.table.horizontalHeaderItem(k).setToolTip(tip)
        for k, f in enumerate(fields):
            self.table.horizontalHeaderItem(base + k).setToolTip(
                "Metadata: " + METADATA_SUGGESTED.get(f, "what the lab recorded about the image.")
            )
        group = self.group_by.currentText() if self.group_by.currentIndex() > 0 else None
        if group is None and stain is not None:
            group = "progress"  # (a stain combination is chosen: two halves, To do and Analyzed)
        rows, heads = self._grouped(rows, group)
        self.table.clearSpans()
        C.fill(
            self.table,
            [[r["name"], r["staining"], r["batch"] or "",
              "" if r["shown_nuclei"] is None else r["shown_nuclei"],
              "" if r["shown_icp8"] is None else r["shown_icp8"],
              r["step"], (r.get("date") or "")[:16].replace("T", " "),
              *("" if (v := (r.get("metadata") or {}).get(f)) is None else v for f in fields)]
             if r.get("sha256") else [r["name"]] + [""] * (base + len(fields) - 1)
             for r in rows],
            [r.get("sha256") for r in rows],
            sortable=group is None,
        )  # fmt: skip
        self._show_groups(rows, heads)
        step = self.COLUMNS.index("step")
        for i, r in enumerate(rows):
            if not r.get("sha256"):
                continue  # (a group's heading)
            if r["state"] == "ignored":
                for c in range(self.table.columnCount()):
                    self.table.item(i, c).setForeground(QColor("gray"))
            else:
                self.table.item(i, step).setForeground(QColor("#7bc67b" if r["step"] == "approved" else "#e8a33d"))
                if r["sha256"] == C.STATE.sha:
                    f = self.table.item(i, 0).font()
                    f.setBold(True)
                    self.table.item(i, 0).setFont(f)
            if r["sha256"] in chosen:
                self.table.selectRow(i)
        self.empty.setVisible(not all_rows)
        n_ignored = sum(r["state"] == "ignored" for r in all_rows)
        self.filter.setItemText(self.filter.count() - 1, f"ignored images ({n_ignored})")
        self._buttons()

    # ---- metadata in the table: a filter by value, groups with their own totals ---------------------
    def _fill_stains(self, rows: list[dict]) -> str | None:
        """The stain combinations of the listed images in the stain box (Unknown last), keeping what is
        chosen. Returns the chosen combination, or None for all."""
        from iris import stains

        chosen = self.stain_filter.currentData()
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["stain_group"]] = counts.get(r["stain_group"], 0) + 1
        self.stain_filter.blockSignals(True)
        self.stain_filter.clear()
        self.stain_filter.addItem("all stains", None)
        for key in sorted(counts, key=lambda k: (k == stains.UNKNOWN, -counts[k], k)):
            self.stain_filter.addItem(f"{key} ({counts[key]})", key)
        i = self.stain_filter.findData(chosen)
        self.stain_filter.setCurrentIndex(i if i >= 0 else 0)
        self.stain_filter.blockSignals(False)
        return self.stain_filter.currentData()

    def _show_applies(self, ws, stain: str | None, rows: list[dict]) -> None:
        """Under the filters: the methods and analyses that fit the chosen stain combination."""
        from iris import stains

        if stain is None or not rows:
            return self.applies.setVisible(False)
        if stain == stains.UNKNOWN:
            text = ("Nobody has chosen these images' stains yet, and IRIS does not guess them: open an image and "
                    "choose its stains (step 1, Image), or select several and right-click > Set channels. An "
                    "image is counted only once its stains are chosen.")  # fmt: skip
        else:
            try:
                fit = stains.applies(ws, rows[0]["sha256"])
                text = (f"<b>{stain}</b> · methods: {', '.join(fit['methods']) or 'none'} · analyses: "
                        f"{', '.join(fit['analyses']) or 'none'}")  # fmt: skip
            except (IrisError, OSError, ValueError) as e:
                text = f"{stain}: {e}"
        self.applies.setText(text)
        self.applies.setVisible(True)

    def _fill_choices(self, rows: list[dict], fields: list[str]) -> None:
        """The metadata filter's values and the fields to group by, keeping what is chosen."""
        values: dict[str, list] = {}
        for r in rows:
            for k, v in (r.get("metadata") or {}).items():
                if v not in values.setdefault(k, []):
                    values[k].append(v)
        keep = self.meta_filter.currentData()
        self.meta_filter.blockSignals(True)
        self.meta_filter.clear()
        self.meta_filter.addItem("any metadata", None)
        for f in fields:
            for v in sorted(values.get(f, []), key=str):
                self.meta_filter.addItem(f"{f.replace('_', ' ')} = {v}", (f, v))
        keys = [self.meta_filter.itemData(i) for i in range(self.meta_filter.count())]
        self.meta_filter.setCurrentIndex(keys.index(keep) if keep in keys else 0)  # (findData misses tuples)
        self.meta_filter.blockSignals(False)
        chosen = self.group_by.currentText()
        self.group_by.blockSignals(True)
        self.group_by.clear()
        self.group_by.addItems([*self.GROUPS, *fields])
        self.group_by.setCurrentIndex(max(self.group_by.findText(chosen), 0))
        self.group_by.blockSignals(False)

    @staticmethod
    def _grouped(rows: list[dict], group: str | None) -> tuple[list[dict], dict[int, str]]:
        """The rows in groups, each under a heading row ({"name": its text, "group": its key}; no sha256):
        (rows, {row number of a heading: its key})."""
        if group is None:
            return rows, {}
        buckets: dict[str, list[dict]] = {}
        own = ("batch", "staining", "step", "progress")
        for r in rows:
            v = r.get(group) if group in own else (r.get("metadata") or {}).get(group)
            buckets.setdefault("(none)" if v in (None, "") else str(v), []).append(r)
        if group == "progress":  # (always both halves, To do first)
            buckets = {k: buckets.get(k, []) for k in ("To do", "Analyzed")}
        out, heads = [], {}
        for key in buckets if group == "progress" else sorted(buckets, key=lambda k: (k == "(none)", k)):
            members = buckets[key]
            n = sum(r.get("shown_nuclei") or 0 for r in members)
            pos = sum(r.get("shown_icp8") or 0 for r in members)
            counted = sum(r.get("shown_nuclei") is not None for r in members)
            text = f"{group.replace('_', ' ')}: {key}  ·  {len(members)} image(s)"
            if group == "progress":
                text = f"{key}  ·  {len(members)} image(s)"
            if counted:
                text += f"  ·  {n} nuclei, {pos} ICP8+" + (f" ({100 * pos / n:.1f}%)" if n else "")
                text += f" in {counted} run" if counted < len(members) else ""
            heads[len(out)] = key
            out.append({"name": text, "group": key})
            out.extend(members)
        return out, heads

    def _show_groups(self, rows: list[dict], heads: dict[int, str]) -> None:
        self._heads = heads
        for i in range(self.table.rowCount()):
            self.table.setRowHidden(i, False)
        for i, key in heads.items():
            item = self.table.item(i, 0)
            folded = key in self.folded
            item.setText(("▸ " if folded else "▾ ") + item.text())
            f = item.font()
            f.setBold(True)
            item.setFont(f)
            item.setToolTip("A group and its totals. Click to fold or unfold its images.")
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.table.setSpan(i, 0, 1, self.table.columnCount())
            j = i + 1
            while j < len(rows) and rows[j].get("sha256"):
                self.table.setRowHidden(j, folded)
                j += 1

    def _cell_clicked(self, row: int, _col: int) -> None:
        key = getattr(self, "_heads", {}).get(row)
        if key is not None:
            self.folded.symmetric_difference_update({key})
            self.refresh()

    def set_ignored(self, ignored: bool) -> None:
        """Ignore the selected images (written to .irisignore), or bring them back."""
        ws, shas = C.STATE.workspace, self.selected_shas()
        if ws is None or not shas:
            return self.say("Select images in the table first (Ctrl/Shift-click for several).")
        paths = [ws.image_path(sha) for sha in shas]
        try:
            done = ws.ignore(paths) if ignored else ws.unignore(paths)
        except IrisError as e:
            return self.say(str(e))
        if ignored:
            self.say(f"{len(done)} image(s) ignored: not run, counted, tuned or trained on (see 'ignored images' "
                     "above the table; .irisignore in the workspace).")  # fmt: skip
        else:
            self.say(f"{len(done)} image(s) back in the workspace.")
        C.STATE.changed()

    def _table_menu(self, pos) -> None:
        """Right-click on the images table: what can be done with the clicked or selected images."""
        item = self.table.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():  # right-clicked another row: that row only
            self.table.clearSelection()
            self.table.selectRow(item.row())
        self.table_menu().exec(self.table.viewport().mapToGlobal(pos))

    def table_menu(self) -> QMenu:
        shas = self.selected_shas()
        ws = C.STATE.workspace
        one = len(shas) == 1
        rows = {r["sha256"]: r for r in ws.status()}
        ignored = [s for s in shas if rows.get(s, {}).get("state") == "ignored"]
        menu = QMenu(self)
        n = "" if one else f" ({len(shas)} images)"
        actions = [
            ("Open", self.open_selected, one),
            (f"Add to the open images{n}", self.add_to_tray, not ignored and self.tray is not None),
            None,
            (f"Set batch...{n}", self.set_batch, True),
            (f"Set channels...{n}", self.set_channels, True),
            (f"Set metadata...{n}", self.set_metadata, True),
            ("Stop ignoring" if ignored else "Ignore", lambda: self.set_ignored(not ignored), True),
            None,
            ("Summary", self.show_summary, one),
            ("Show image file in its folder", lambda: self.reveal(shas[0], "file"), one),
            ("Open output folder", lambda: self.reveal(shas[0], "outputs"), one),
            ("Copy path" + ("s" if not one else ""), self.copy_paths, True),
            None,
            (f"Delete...{n}", self.delete_selected, True),
        ]
        for a in actions:
            if a is None:
                menu.addSeparator()
                continue
            label, fn, enabled = a
            act = menu.addAction(label, fn)
            act.setEnabled(enabled)
        return menu

    def set_channels(self) -> bool:
        """Choose the stains of the selected images (ChannelsDialog). True if they were saved."""
        from iris.gui.dialogs import ChannelsDialog

        shas = self.selected_shas()
        if not shas:
            self.say("Select images in the table first.")
            return False
        if self.locked_names(shas):
            return False
        try:
            d = ChannelsDialog(C.STATE.workspace, shas, self.asker or self)
        except (IrisError, ValueError, OSError) as e:
            self.say(str(e))
            return False
        if messages.run(d):  # (saved: chosen by a person looking at each channel, and recorded as theirs)
            self._settings_changed(shas)
            self.say("Stains saved. " + "; ".join(d.said) + ". Run the out-of-date images to count them again.")
            return True
        return False

    tray = None  # the image window's open images (iris.gui.lightview.ImageTray), when it has them

    def add_to_tray(self) -> None:
        """The selected images join the open images (to compare, or to switch to) without being opened."""
        self.tray.pinned = True  # (asked for: from now on the open images show above the image)
        for sha in self.selected_shas():
            self.tray.add(sha)
        self.tray._buttons()
        self.say(f"{len(self.selected_shas())} image(s) added to the open images (above the image): Compare.")

    def metadata_table(self) -> None:
        """Every image's metadata as a table to type or paste into; import from / export to a YAML file."""
        from iris.gui.dialogs import MetadataGrid

        ws = C.STATE.workspace
        if ws is None or not ws.has_settings:
            return self.say("Open a workspace first.")
        try:
            d = MetadataGrid(ws, None, self)
        except (IrisError, ValueError, OSError) as e:
            return self.say(str(e))
        if messages.run(d):
            self._settings_changed([])
            self.say("Metadata saved. Every result stays up to date.")

    def set_metadata(self) -> None:
        from iris.gui.dialogs import MetadataDialog

        shas = self.selected_shas()
        if not shas:
            return self.say("Select images in the table first.")
        try:
            d = MetadataDialog(C.STATE.workspace, shas, self.asker or self)
        except (IrisError, ValueError, OSError) as e:
            return self.say(str(e))
        if messages.run(d):
            self._settings_changed(shas)
            self.say("Metadata saved. " + "; ".join(d.said) + ". Every result stays up to date.")

    def metadata_from_phone(self) -> None:
        """Mobile device link (lablink), for the open image only: a QR code for the lablink app on a phone
        or a tablet; what it sends becomes that image's metadata, once accepted. (A slide's label describes one image:
        it is opened from the image's step 1, or the Menu, not for a selection.)"""
        from iris.gui.phone import PhoneLinkDialog

        shas = [C.STATE.sha] if C.STATE.sha else []
        if not shas:
            return self.say(
                "The mobile device link is per image: open the image first, then step 1 > Mobile device link."
            )
        try:
            d = PhoneLinkDialog(C.STATE.workspace, shas, self.asker or self)
        except (IrisError, ValueError, OSError) as e:
            return self.say(str(e))
        messages.run(d)
        if d.applied:
            self._settings_changed(shas)
            self.say("Metadata from the mobile device saved. " + "; ".join(d.said) + ". Every result stays up to date.")

    def _settings_changed(self, shas: list[str]) -> None:
        self.refresh()
        C.STATE.changed()
        if C.STATE.sha is not None:  # its channels may have changed (it may be in the batch)
            self.guided.resolved = None
            self.open_image(C.STATE.sha, keep_view=True)

    def reveal(self, sha: str, what: str) -> None:
        """Show an image's raw file (its folder) or its output folder in the file manager."""
        ws = C.STATE.workspace
        folder = ws.image_path(sha).parent if what == "file" else ws.image_folder(sha)
        if not folder.is_dir():
            return self.say(f"{folder} does not exist yet (run the image first).")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def copy_paths(self) -> None:
        from qtpy.QtWidgets import QApplication

        paths = [str(C.STATE.workspace.image_path(s)) for s in self.selected_shas()]
        QApplication.clipboard().setText("\n".join(paths))
        self.say(f"Copied {len(paths)} path(s).")

    def delete_selected(self) -> None:
        """Delete the selected images (moved aside to iris-data/deleted/; same as iris delete)."""
        from iris.gui.dialogs import DeleteDialog

        ws, shas = C.STATE.workspace, self.selected_shas()
        if not shas:
            return self.say("Select images in the table first.")
        if self.locked_names(shas):
            return
        if not messages.run(DeleteDialog(ws, shas, self.asker or self)):
            return
        if C.STATE.sha in shas:
            self.viewer.layers.clear()
            C.STATE.sha = None
            C.STATE.tell(C.STATE.on_open, None)
        try:
            dest = ws.delete_images(shas)
        except (IrisError, OSError) as e:
            self.refresh()
            return self.say(f"Not deleted: {e}")
        self.refresh()
        C.STATE.changed()
        self.say(f"{len(shas)} image(s) deleted: moved to {ws.rel(dest)} (with deleted.json).")

    def locked_names(self, shas: list[str]) -> list[str]:
        """The images among these that an AI agent is working on, or that another process is changing
        now (a run or a settings change started by the assistant or in a terminal): they are not
        changed from here until that is over. Says so when there are any."""
        from iris import agentwork, busy

        ws = C.STATE.workspace
        if ws is None:
            return []
        names = []
        for s in shas:
            h = busy.holder(ws, s)
            if agentwork.locked(ws, s) or (h is not None and not busy.mine(h)):
                names.append(ws.image(s)["image"]["name"])
        if names:
            more = f" and {len(names) - 3} more" if len(names) > 3 else ""
            self.say(f"Not now: {', '.join(names[:3])}{more} is with an AI agent or being changed by another IRIS. "
                     "Open the image to see what is going on (and to stop an agent).")  # fmt: skip
        return names

    def selected_shas(self) -> list[str]:
        if self.only is not None:
            return list(self.only)
        rows = {i.row() for i in self.table.selectedIndexes()}
        shas = [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in sorted(rows)]
        return [s for s in shas if s]

    def selected_sha(self) -> str | None:
        shas = self.selected_shas()
        return shas[0] if shas else C.STATE.sha

    def say(self, text: str, kind: str | None = None) -> None:
        """Tell the person something that needs no answer: a toast in the window's corner (kind: info,
        success, warning, error; guessed from the text if not given) and the status line; earlier ones:
        Menu > Messages. What needs an answer is a dialog (gui.messages)."""
        from iris.gui import notify

        self.msg.setText(text)
        for fn in self.on_say:
            fn(text)
        if text:
            notify.toast(text, kind, self.toast_on() if self.toast_on is not None else self)

    def rescan(self) -> None:
        if C.STATE.workspace is not None:
            found = C.STATE.workspace.scan()
            self.refresh()
            self.say(f"Rescanned: {found['images']} new or changed image(s), {found['runs']} run(s).")

    # ---- an image -----------------------------------------------------------------------------------
    def open_selected(self) -> None:
        shas = self.selected_shas()
        if len(shas) != 1:
            return self.say("Select one image to open.")
        self.open_image(shas[0])

    def open_image(self, sha: str, keep_view: bool = False) -> None:
        from iris.gui.app import add_layers
        from iris.gui.data import view_from_workspace

        if (sha != C.STATE.sha or keep_view) and not self.confirm_leave():  # (keep_view: the same image again)
            return
        try:
            view = view_from_workspace(C.STATE.workspace, sha)
        except (IrisError, ValueError) as e:
            return self.say(str(e))
        scene = getattr(self.viewer, "scene", None)  # (napari 0.9+: viewer.scene.camera)
        cam = scene.camera if scene is not None and hasattr(scene, "camera") else getattr(self.viewer, "camera", None)
        camera = (cam.center, cam.zoom) if keep_view and cam is not None else None
        self.viewer.layers.clear()
        add_layers(self.viewer, view)
        if camera is not None:
            cam.center, cam.zoom = camera
        C.STATE.sha = sha
        self.guided.resolved = None  # (its settings are loaded when the Settings step shows them)
        C.STATE.tell(C.STATE.on_open, sha)
        self.refresh()
        self.say("; ".join(view.messages).capitalize() + "." if view.messages else "")

    def confirm_leave(self, parent=None) -> bool:
        """Before another image or workspace (the image window replaces this with its own check)."""
        return self.guided.confirm_leave(parent or self)

    def _settings_saved(self, sha: str, msg: str) -> None:
        self.refresh()
        self.say(msg)

    # ---- running ------------------------------------------------------------------------------------
    def run_images(self, which: str = "current") -> None:
        """Segment the open image with the method shown and its saved settings (which: "current", or
        "selected" for the table's selection)."""
        from iris.runner import run_workspace

        ws = C.STATE.workspace
        if ws is None:
            return self.say("Open a workspace first.")
        if self.running:
            return self.say("A run is going on: wait for it, or cancel it.")
        try:
            ws.settings()
        except IrisError as e:
            return self.say(str(e))
        shas = self.selected_shas() if which == "selected" else [C.STATE.sha] if C.STATE.sha else []
        if not shas:
            return self.say("Open an image first.")

        if self.locked_names(shas):
            return None
        paths = [ws.image_path(s) for s in shas]
        self._cancel = False
        self._running(True, shas)
        self.say(f"Running {len(paths)} image(s)...")
        progress = lambda i, k, p, info: self.bridge.progress.emit(i, k)  # noqa: E731
        job = lambda: run_workspace(ws, paths, progress, lambda: self._cancel)  # noqa: E731
        C.run_in_background(job, self._ran, self._run_failed)

    def _running(self, on: bool, shas: list[str] | None = None) -> None:
        """A run starts (on the images shas; None: the open one) or ends."""
        self.running = on
        shas = list(shas or ([C.STATE.sha] if C.STATE.sha else [])) if on else []
        self.cancel_btn.setVisible(on)
        self.bar.setVisible(on)
        if on:
            self.bar.setMaximum(0)
        for fn in list(self.on_running):
            fn(on, shas)

    def _cancel_run(self) -> None:
        self._cancel = True
        self.say("Cancelling after the current image...")

    def _ran(self, result) -> None:
        self._running(False)
        done = [d for d in result.images if "n_nuclei" in d]
        errors = [d for d in result.images if "error" in d]
        C.STATE.changed()  # (the list, the steps, an analysis's window: an image that was not run now is)
        here = bool(C.STATE.sha) and any(
            Path(d["image"]).resolve() == C.STATE.workspace.image_path(C.STATE.sha).resolve() for d in done
        )
        if here:
            self.open_image(C.STATE.sha, keep_view=True)  # show the new masks
        if errors:
            self.say(f"Run {result.status}: {len(done)} image(s) done, {len(errors)} failed: "
                     f"{errors[0].get('error')}", "error")  # fmt: skip
        elif done:
            d = done[0]
            self.say(f"Run done: {d.get('n_nuclei')} nuclei" + (f" in {len(done)} images." if len(done) > 1 else "."))
        else:
            self.say(f"Run {result.status}.")
        for fn in list(self.on_ran):
            fn(here)

    def _run_failed(self, e) -> None:
        self._running(False)
        self.refresh()
        self.say(f"Run stopped: {e}", "error")
        for fn in list(self.on_ran):
            fn(False)

    # ---- batches, summary, more ----------------------------------------------------------------------
    def set_batch(self) -> None:
        shas = self.selected_shas()
        if not shas:
            return self.say("Select the images of one staining batch first (Ctrl/Shift-click for several).")
        names = [b["name"] for b in C.STATE.workspace.batches()]
        name, ok = QInputDialog.getItem(
            self, "Staining batch", f"Batch for {len(shas)} image(s) (type a new name, or empty for none):",
            names or [""], 0, True,
        )  # fmt: skip
        if not ok:
            return
        C.STATE.workspace.assign_batch(shas, name.strip() or None)
        self.refresh()
        C.STATE.changed()
        if C.STATE.sha in shas:
            self.guided.resolved = None
        self.say(f"{len(shas)} image(s) " + (f"in batch {name.strip()!r}." if name.strip() else "out of their batch."))

    def add_images(self, folder: bool) -> None:
        from iris.gui.dialogs import add_images

        if C.STATE.workspace is None:
            return self.say("Open a workspace first.")
        try:
            res = add_images(self, C.STATE.workspace, folder)
        except (IrisError, OSError, ValueError) as e:  # (never nothing at all: say what went wrong)
            log.exception("adding images failed")
            return self.say(f"Could not add the images: {e}")
        if res is not None:
            self.refresh()
            C.STATE.changed()
            self.say(res.message())

    def show_summary(self) -> None:
        from iris.gui.dialogs import SummaryDialog

        sha = self.selected_sha()
        if sha:
            messages.run(SummaryDialog(C.STATE.workspace, sha, self.asker or self))

    def show_batches(self) -> None:
        from iris.gui.dialogs import BatchesDialog

        if C.STATE.workspace is not None:
            messages.run(BatchesDialog(C.STATE.workspace, self))
            self.refresh()

    def export_settings(self) -> None:
        """Write the workspace's whole settings file (iris.yaml) for another workspace or person."""

        from iris.transfer import export_settings

        ws = C.STATE.workspace
        if ws is None:
            return
        with_model = ws.has_settings and ws.model_in_use("stardist") is not None and messages.question(
            self, "IRIS", "These settings use a model trained in this workspace. Put the model in the same "
            "file (.zip), so the other workspace gets both?") == QMessageBox.StandardButton.Yes  # fmt: skip
        name = f"{ws.root.name}_settings" + (".zip" if with_model else ".yaml")
        kinds = "Settings + model (*.zip)" if with_model else "Settings files (*.yaml *.yml)"
        path = messages.save_file(self, "Export settings file", name, kinds)
        if not path:
            return
        images = bool(ws._levels().get("images")) and messages.question(
            self, "IRIS", "Include the settings of single images? (They name this workspace's image files; "
            "usually not useful elsewhere.)") == QMessageBox.StandardButton.Yes  # fmt: skip
        try:
            res = export_settings(ws, Path(path), images=images, force=True, with_model=with_model)
        except (IrisError, ConfigError) as e:
            return self.say(f"Not exported: {e}")
        self.say(f"Settings written to {res.path}. " + " ".join(res.notes))

    def import_settings(self) -> None:
        """Make a settings file this workspace's settings (iris.yaml is backed up first)."""

        from iris.transfer import import_settings

        ws = C.STATE.workspace
        if ws is None or not self.confirm_leave():
            return
        path = messages.open_file(self, "Import settings file", filter="Settings files (*.yaml *.yml *.zip)")
        if not path:
            return
        box = QMessageBox(self)
        box.setWindowTitle("IRIS")
        box.setText(f"Make {Path(path).name} this workspace's settings?\n\nIts settings replace iris.yaml's "
                    "(a backup is kept in iris-data/settings_backups/).")  # fmt: skip
        keep = box.addButton("Keep this workspace's batch settings", QMessageBox.ButtonRole.AcceptRole)
        take = box.addButton("Also take the file's batch settings", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        messages.run(box)
        if box.clickedButton() not in (keep, take):
            return
        try:
            res = import_settings(ws, Path(path), batches=box.clickedButton() is take)
        except (IrisError, ConfigError) as e:
            return self.say(f"Not imported: {e}")
        self.say(f"{Path(path).name} is now this workspace's settings. " + " ".join(res.notes))
        C.STATE.changed()
        if C.STATE.sha:
            self.guided.load(C.STATE.sha, force=True)

    def edit_settings(self) -> None:
        ws = C.STATE.workspace
        if ws is None or not ws.has_settings:
            return self.say("This workspace has no iris.yaml yet: New... makes one.")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(ws.settings_path)))
        self.say("iris.yaml opened in your editor. Save it, then More > Rescan folder.")

    def open_notebook(self, name: str | None) -> None:
        """Open one of the workspace's marimo notebooks in a window of its own (iris notebook NAME)."""
        from iris.gui.results import open_notebook

        open_notebook(self, name)
