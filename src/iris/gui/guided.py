"""Guided mode: the open image's settings step by step, with a live preview.

Values shown are the image's effective settings (iris.yaml → batch → image), each tagged with
the level it comes from. Save stores only what differs from the level above
(Workspace.save_effective, the same as `iris settings set`). The preview reruns segmentation
only for settings that need it (gui/preview.py).
"""

from __future__ import annotations

from dataclasses import dataclass

from qtpy.QtCore import Qt, QTimer, Signal
from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from iris.config import PipelineConfig
from iris.errors import IrisError
from iris.gui import common as C
from iris.gui import messages

SAVE_HELP = {
    "workspace": "Every image in the workspace, unless its batch or the image sets its own value. "
    "Written to iris.yaml.",
    "batch": "Every image in batch {batch}, unless the image sets its own value. Written to iris.yaml, "
    "under batches: {batch}.",
    "image": "Only this image. You will be asked why it needs its own settings. Written to iris.yaml, under images:.",
}


@dataclass
class Param:
    key: str
    label: str
    kind: str  # float | int | bool | choice | range
    lo: float = 0.0
    hi: float = 1.0
    step: float = 0.05
    nullable: bool = False  # "off" / "model default" checkbox
    choices: tuple = ()


STEPS: list[tuple[str, list[Param]]] = [
    ("0. Channels (which stain is in which channel)", [
        Param("input.dapi_channel", "DAPI channel", "int", 0, 15, 1),
        Param("input.vrc_channel", "ICP8 channel", "int", 0, 15, 1),
        Param("input.neuron_channel", "Marker channel", "int", 0, 15, 1, nullable=True),
    ]),
    ("Recovery (combined DAPI / ICP8 image)", [
        Param("normalization.vrc_weight", "ICP8 weight", "float", 0.1, 3.0, 0.05),
        Param("normalization.vrc_range", "ICP8 range (min, max)", "range", 0, 65535, 1, nullable=True),
    ]),
    ("Segmentation", [
        Param("segmentation.method", "Model", "choice", choices=("stardist", "classical")),
        Param("segmentation.prob_thresh", "StarDist threshold", "float", 0.05, 0.95, 0.025, nullable=True),
        Param("segmentation.nms_thresh", "StarDist overlap", "float", 0.05, 0.95, 0.025, nullable=True),
        Param("segmentation.allow_overlap", "StarDist: nuclei may overlap", "bool"),
        Param("segmentation.diameter", "Nucleus diameter (px)", "float", 5, 200, 1),
    ]),
    ("Fragments", [
        Param("segmentation.fragment_merge", "Merge fragments", "choice", choices=("off", "shape", "shape_vrc")),
    ]),
    ("Filters", [
        Param("filters.min_focus", "Min focus", "float", 0.0, 2.0, 0.05, nullable=True),
        Param("filters.min_circularity", "Min roundness", "float", 0.05, 1.0, 0.05, nullable=True),
        Param("filters.min_area", "Min area (px)", "int", 1, 100000, 10, nullable=True),
        Param("filters.max_area", "Max area (px)", "int", 1, 100000, 50, nullable=True),
        Param("filters.exclude_border", "Exclude clipped border nuclei", "bool"),
        Param("filters.border_max_missing", "Border: max missing", "float", 0.0, 0.9, 0.05, nullable=True),
    ]),
    ("ICP8 call", [
        Param("measurement.icp8_min_mean", "ICP8+ when mean ICP8 is at least", "float", 0.0, 1.0, 0.01),
    ]),
    ("VRC mask", [
        Param("measurement.vrc_level", "VRC brightness", "float", 0.0, 1.0, 0.025),
        Param("measurement.vrc_sigma", "VRC smoothing (px)", "float", 0.0, 10.0, 0.5),
        Param("measurement.vrc_min_fraction", "VRC min share of nucleus", "float", 0.0, 1.0, 0.01),
    ]),
    ("Marker mask", [
        Param("measurement.marker_level", "Marker brightness", "float", 0.0, 1.0, 0.025, nullable=True),
        Param("measurement.marker_min_fraction", "Marker min share of nucleus", "float", 0.0, 1.0, 0.05),
    ]),
]  # fmt: skip
HELP = {  # tooltips: what each setting does, in plain words
    "input.dapi_channel": "The image's channel with the DAPI (nuclear) stain, counting from 0. "
    "The Raw image tab shows every channel with its number.",
    "input.vrc_channel": "The image's channel with the ICP8 stain, counting from 0.",
    "input.neuron_channel": "The marker channel (e.g. a neuron or cytoskeleton stain), measured around each "
    "nucleus; off = none.",
    "normalization.vrc_weight": (
        "How much ICP8 adds to DAPI in the image the model sees. Raise it when infected nuclei have weak DAPI."
    ),
    "normalization.vrc_range": (
        "ICP8 values mapped to dark and bright. Fix it per imaging session from an infected control; off = per image."
    ),
    "segmentation.method": (
        "What finds the nuclei: StarDist (IRIS's default for dense tissue; can keep overlapping nuclei) or "
        "classical thresholding. Thresholds and overlap below are StarDist's; the diameter is used by classical."
    ),
    "segmentation.prob_thresh": (
        "How sure the model must be that something is a nucleus. Lower finds more (and more false ones)."
    ),
    "segmentation.nms_thresh": (
        "How much two nuclei may overlap. Raise it for crowded tissue where touching nuclei are merged."
    ),
    "segmentation.allow_overlap": (
        "Keep each nucleus's whole predicted shape where two nuclei overlap, instead of giving every pixel to "
        "one of them. Signal in the overlap is shared between the nuclei. StarDist only."
    ),
    "measurement.marker_level": (
        "Marker brightness (0 to 1) above which a pixel is in the marker mask. Empty: chosen automatically (Otsu)."
    ),
    "measurement.marker_min_fraction": (
        "How much of a nucleus and the ring around it must lie in the marker mask for the nucleus to be "
        "marker-positive (with Vimentin: an NPC; the others are neurons)."
    ),
    "segmentation.diameter": ("Typical nucleus width in pixels."),
    "segmentation.fragment_merge": ("Rejoin nuclei the model split in pieces: by shape, or by shape and ICP8."),
    "filters.min_focus": ("Drop blurred nuclei: sharpness relative to the image's typical nucleus (about 0.65)."),
    "filters.min_circularity": ("Drop crescents and pieces (0 to 1; about 0.65 keeps elongated nuclei)."),
    "filters.min_area": ("Drop objects smaller than this (debris)."),
    "filters.max_area": ("Drop objects larger than this (clumps). Infected nuclei swell: keep it generous."),
    "filters.exclude_border": ("Drop nuclei cut by the image edge or a blanked region."),
    "filters.border_max_missing": (
        "Keep border nuclei missing at most this share (0.15 = 15%); off = drop all border nuclei."
    ),
    "measurement.icp8_min_mean": (
        "The one threshold of the ICP8 call: a nucleus whose mean ICP8 (0 = the image's dark level, 1 = its "
        "bright level) is at or above it is ICP8+ (magenta), below it ICP8- (cyan). The colours and counts "
        "follow as you change it."
    ),
    "measurement.vrc_level": (
        "How bright (0 to 1, after smoothing) ICP8 must be to be part of a replication compartment. Raise it "
        "when puncta are outlined as VRCs; lower it when clear compartments are missed."
    ),
    "measurement.vrc_sigma": (
        "How much ICP8 is smoothed before looking for a VRC: a compartment stays bright, scattered puncta fade."
    ),
    "measurement.vrc_min_fraction": ("The smallest VRC, as a share of its nucleus (0.12 = 12%)."),
}
GUIDED_KEYS = [p.key for _, ps in STEPS for p in ps]
# settings of the masks that are made from the nuclei (sub-steps B and C of Masks): applied to the
# accepted nuclei with "Find ..." there, without a preview or a run of the image
LATER_GROUPS = ("ICP8 call", "VRC mask", "Marker mask")
LATER_KEYS = frozenset(p.key for name, params in STEPS if name in LATER_GROUPS for p in params)
CHANNELS_GROUP = "0. Channels (which stain is in which channel)"  # (set in the Image step, not shown here)
ADVANCED = ("Recovery (combined DAPI / ICP8 image)", "Fragments", "Filters")  # shown on request
PREVIEW_VRC = "preview: VRC"
PREVIEW_LAYERS = ("preview: ICP8+", "preview: ICP8-", "preview: excluded")
PREVIEW_COLOURS = ("magenta", "cyan", "gray")  # one colour per layer, so ICP8+ and ICP8- read apart


SHORT_SOURCE = {"workspace": "workspace", "batch": "batch", "image": "image"}


class _ParamRow(QWidget):
    """One setting: editor, an on/off box for optional settings, and where the value comes from."""

    changed = Signal()

    def __init__(self, p: Param):
        super().__init__()
        self.p = p
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.source = QLabel("")  # where the value comes from: workspace / batch / image
        self.source.setStyleSheet("color: gray")
        self.source.setFixedWidth(76)
        lay.addWidget(self.source)
        self.use = QCheckBox("on") if p.nullable else None
        if p.kind in ("float", "int"):
            self.edit = QDoubleSpinBox() if p.kind == "float" else QSpinBox()
            if p.kind == "float":
                self.edit.setDecimals(3)
            self.edit.setRange(p.lo, p.hi)
            self.edit.setSingleStep(p.step)
            self.edit.valueChanged.connect(self.changed.emit)
            widgets = [self.edit]
        elif p.kind == "range":
            self.edit, self.edit2 = QSpinBox(), QSpinBox()
            for e in (self.edit, self.edit2):
                e.setRange(int(p.lo), int(p.hi))
                e.valueChanged.connect(self.changed.emit)
            widgets = [self.edit, self.edit2]
        elif p.kind == "bool":
            self.edit = QCheckBox()
            self.edit.toggled.connect(self.changed.emit)
            widgets = [self.edit]
        else:
            self.edit = QComboBox()
            self.edit.addItems(list(p.choices))
            self.edit.currentIndexChanged.connect(self.changed.emit)
            widgets = [self.edit]
        self.widgets = widgets
        if self.use is not None:
            self.use.toggled.connect(self._sync_enabled)
            self.use.toggled.connect(self.changed.emit)
            lay.addWidget(self.use)
        for w in widgets:
            w.setMaximumWidth(75 if p.kind == "range" else 110)
            lay.addWidget(w)
        lay.addStretch()
        self.setToolTip(HELP.get(p.key, ""))

    def set(self, value, source: str) -> None:
        self.blockSignals(True)
        for w in self.findChildren(QWidget):
            w.blockSignals(True)
        if self.use is not None:
            self.use.setChecked(value is not None)
        if value is not None:
            if self.p.kind == "range":
                self.edit.setValue(int(value[0]))
                self.edit2.setValue(int(value[1]))
            elif self.p.kind == "bool":
                self.edit.setChecked(bool(value))
            elif self.p.kind == "choice":
                self.edit.setCurrentText(str(value))
            else:
                self.edit.setValue(value)
        for w in self.findChildren(QWidget):
            w.blockSignals(False)
        self.blockSignals(False)
        self._sync_enabled()
        self.source.setText(SHORT_SOURCE.get(source.split(":")[0], source))
        self.source.setToolTip(f"value comes from: {source}")
        self.source_full = source

    def _sync_enabled(self, *_) -> None:
        on = self.use is None or self.use.isChecked()
        for w in self.widgets:
            w.setEnabled(on)

    def get(self):
        if self.use is not None and not self.use.isChecked():
            return None
        if self.p.kind == "range":
            return [self.edit.value(), self.edit2.value()]
        if self.p.kind == "bool":
            return self.edit.isChecked()
        if self.p.kind == "choice":
            return self.edit.currentText()
        return self.edit.value()


class GuidedPage(QWidget):
    """Guided mode of the IRIS panel (see the module docstring)."""

    saved = Signal(str, str)  # (sha of the image whose settings were saved, what was saved)
    channels_changed = Signal(str)  # (sha): the image's channels were saved differently: show them again
    preview_changed = Signal()  # the image shows the preview now, or the saved masks again
    edited = Signal()  # a setting was changed or changed back

    def __init__(self, viewer):
        super().__init__()
        self.viewer = viewer
        self.session = None
        self._source = None
        self.sha = None
        self.base = None  # iris.yaml
        self.resolved = None  # the image's saved effective settings
        self.busy = self.dirty = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("")  # (kept for messages when an image's settings cannot be read)
        self.title.setWordWrap(True)
        self.title.hide()
        lay.addWidget(self.title)
        inner = QWidget()
        inner_lay = QVBoxLayout(inner)
        self.rows: dict[str, _ParamRow] = {}
        self.labels: dict[str, QLabel] = {}
        self.groups: dict[str, QGroupBox] = {}
        for step, params in STEPS:
            box = QGroupBox(step)
            form = QFormLayout(box)
            for p in params:
                row = _ParamRow(p)
                row.source.hide()  # (where a value comes from is not a choice in the app any more)
                row.changed.connect(self.schedule)
                row.changed.connect(self.show_changes)
                self.rows[p.key] = row
                label = QLabel(p.label)
                self.labels[p.key] = label
                label.setToolTip(HELP.get(p.key, ""))
                form.addRow(label, row)
            self.groups[step] = box
            inner_lay.addWidget(box)
        self.advanced = QCheckBox("More settings (recovery, fragments, filters)")
        self.advanced.setToolTip("Settings that rarely need changing")
        self.advanced.toggled.connect(self._show_groups)
        inner_lay.addWidget(self.advanced)
        inner_lay.addStretch()
        self._show_groups()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)  # (a narrow window)
        scroll.setWidget(inner)
        lay.addWidget(scroll)
        self.scroll = scroll
        self.readout = QLabel("")
        self.readout.setWordWrap(True)
        lay.addWidget(self.readout)
        # (the widgets the saving code works with; the app saves through save_default and shows none of them)
        self.changes, self.explain = QLabel(""), QLabel("")
        self.level = QComboBox()
        self.save_btn, self.undo_btn, self.clear_btn = QPushButton("Save"), QPushButton("Undo"), QPushButton("Clear")
        self.has_run = False  # the open image has saved masks: shown until a setting is changed
        self.previewing = False  # the preview layers are what the image shows
        self.has_stains = False  # a person chose the open image's stains (or it has been counted)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)  # wait until the value stops changing
        self.timer.timeout.connect(self.refresh)

    def _show_groups(self, *_) -> None:
        only = getattr(self, "only", None)  # (the groups of the sub-step of Masks that is shown; None: all)
        for name, box in self.groups.items():
            box.setVisible(
                name != CHANNELS_GROUP
                and (only is None or name in only)
                and (name not in ADVANCED or self.advanced.isChecked())
            )
        self.advanced.setVisible(only is None or any(n in ADVANCED for n in only))

    def show_only(self, groups: tuple[str, ...] | None) -> None:
        """Show these groups of settings only (a sub-step of Masks); None: all of them."""
        self.only = groups
        self._show_groups()

    def changed_nuclei(self) -> list[str]:
        """Settings changed here that change the nuclei (not those of the masks made from the
        nuclei: the ICP8 call, the VRC mask, the marker mask). Only these need a preview and a run."""
        return [k for k in self.unsaved() if k not in LATER_KEYS]

    # ---- loading -----------------------------------------------------------------------------------
    def load(self, sha: str | None, force: bool = False) -> None:
        """Show an image's saved settings (force: also when it is already shown)."""
        if sha is None or (sha == self.sha and not force and self.resolved is not None):
            return
        from iris.gui.preview import PreviewSession
        from iris.io import load_channels
        from iris.levels import get_path

        ws = C.STATE.workspace
        try:
            self.base = ws.settings()
            self.resolved = ws.resolve(sha, self.base)
        except IrisError as e:
            self.title.setText(str(e))
            return
        self.sha = sha
        cfg = self.resolved.cfg
        path = ws.image_path(sha)
        inp = cfg.input
        source = (sha, str(inp.exclude_regions))
        if self.session is None or self._source != source:  # keep the segmentation after a save
            self.session = PreviewSession.of(load_channels(path, inp.exclude_regions))
            self._source = source
            # (another image: the preview layers of the one before went with it. Left set, the new
            # image's masks stayed hidden on the Masks page until the next update.)
            self.previewing = False
        last = len(self.session.img) - 1
        for key in ("input.dapi_channel", "input.vrc_channel", "input.neuron_channel"):
            self.rows[key].edit.setMaximum(last)  # (the image's own channels: 0 to last)
        d = cfg.model_dump(mode="json")
        for key, row in self.rows.items():
            row.set(get_path(d, key), self.resolved.sources.get(key, "iris.yaml"))
        batch = self.resolved.batch
        self.level.blockSignals(True)
        self.level.clear()
        self.level.addItem("workspace", "workspace")
        self.level.addItem("this image", "image")
        self.level.setCurrentIndex(0)
        self.level.blockSignals(False)
        try:
            self.has_run = any(m is not None for m in ws.latest_masks(sha)[:2])  # (corrected, or a run's)
        except (IrisError, ValueError, OSError):
            self.has_run = False
        # (nobody chose its stains: which channel is DAPI is not known, so nothing is previewed)
        self.has_stains = self.has_run or bool(ws.channels_chosen([sha]).get(sha))
        self.title.setText(
            f"<b>{path.name}</b>" + (f"  batch: {batch}" if batch else "  (no batch: select images, then Set batch)")
            + (f"<br>own settings: {self.resolved.reason}" if self.resolved.reason else "")
        )  # fmt: skip
        self.show_changes()
        self.schedule()

    def current(self) -> PipelineConfig:
        from iris.levels import set_path

        d = self.resolved.cfg.model_dump(mode="json")
        for key, row in self.rows.items():
            set_path(d, key, row.get())
        return PipelineConfig.model_validate(d)

    def unsaved(self) -> list[str]:
        """Settings changed here and not saved."""
        if self.resolved is None:
            return []
        from iris.levels import get_path

        saved = self.resolved.cfg.model_dump(mode="json")
        return [k for k, row in self.rows.items() if row.get() != get_path(saved, k)]

    def show_changes(self, *_) -> None:
        """Mark the settings changed here and not yet run."""
        changes = set(self.unsaved())
        for key in self.rows:
            self.labels[key].setStyleSheet("color: #e8a33d; font-weight: bold" if key in changes else "")
        self.edited.emit()

    def discard(self) -> None:
        """Back to the saved settings: the rows and the preview."""
        if self.sha is not None:
            self.load(self.sha, force=True)

    def confirm_leave(self, parent=None) -> bool:
        """True if there is nothing unsaved, or the person saves or discards it (Cancel: stay)."""
        changes = self.unsaved()
        if not changes:
            return True
        answer = C.ask_unsaved(
            parent or self,
            f"The Masks step has {len(changes)} unsaved settings change(s) for this image "
            f"({', '.join(k.split('.', 1)[1] for k in changes)}).",
        )  # fmt: skip
        if answer == "save":
            return self.save()
        if answer == "discard":
            self.discard()
            return True
        return False

    # ---- preview ----------------------------------------------------------------------------------
    def schedule(self) -> None:
        if self.session is not None and self.isVisible():
            self.timer.start()

    def showEvent(self, event):  # noqa: N802 (Qt name)
        super().showEvent(event)
        self.schedule()

    def refresh(self) -> None:
        if self.session is None or self.resolved is None:  # (another image opened since: loaded when shown)
            return
        if not self.has_stains:  # (a preview asked for on the image before, due now)
            return
        if self.busy:
            self.dirty = True  # run again when the current update finishes
            return
        if self.has_run and not self.changed_nuclei():  # nothing that changes the nuclei: its saved masks are shown
            if self.previewing:
                self.previewing = False
                self.preview_changed.emit()
            self.readout.setText(self._as_run())
            return
        try:
            cfg = self.current()
            recovered = self.session.recovered(cfg)
        except (ValueError, IrisError) as e:
            self.readout.setText(f"Invalid combination: {e}")
            return
        self._show_image("recovered (DAPI + ICP8)", recovered)  # instant
        slow = self.session.needs_segmentation(cfg)
        self.busy = True
        model = cfg.segmentation.method
        wait = {"stardist": "Segmenting... (the first time loads the model: up to a minute)"}.get(
            model, "Segmenting..."
        )
        self.readout.setText(wait if slow else "Updating...")
        self._waiting = wait if slow else None
        if slow:
            self._stage_timer().start()
        session = self.session

        def shown(pv) -> None:
            if self.session is not session:  # (another image was opened meanwhile: not drawn over it)
                self.busy = False
                self._stage_timer().stop()
                return self.schedule()
            self.shown(pv)

        C.run_in_background(lambda: session.update(cfg), shown, self.failed)

    def _stage_timer(self):
        """While a segmentation runs: once a second, what the helper process is doing (a download's
        progress, the model loading, how long so far), in place of a text that never changes."""
        if getattr(self, "_stages", None) is None:
            from qtpy.QtCore import QTimer

            self._stages = QTimer(self)
            self._stages.setInterval(1000)
            self._stages.timeout.connect(self._show_stage)
        return self._stages

    def _show_stage(self) -> None:
        from iris import stardist_worker

        if not self.busy or not getattr(self, "_waiting", None):
            self._stages.stop()
            return
        self.readout.setText(stardist_worker.stage() or self._waiting)

    def shown(self, pv) -> None:
        from napari.utils.colormaps import DirectLabelColormap

        from iris.gui.preview import split_labels

        self.busy = False
        for name, data in zip(PREVIEW_LAYERS, split_labels(pv.result), strict=True):
            if name in self.viewer.layers:
                self.viewer.layers[name].data = data
            else:
                layer = self.viewer.add_labels(data, name=name, opacity=0.8, visible=name != PREVIEW_LAYERS[2])
                layer.contour = 2
                colour = PREVIEW_COLOURS[PREVIEW_LAYERS.index(name)]
                layer.colormap = DirectLabelColormap(color_dict={None: colour, 0: "transparent"})
        vrc = pv.result.vrc_labels
        if vrc is not None:
            if PREVIEW_VRC in self.viewer.layers:
                self.viewer.layers[PREVIEW_VRC].data = vrc
            else:
                from iris.gui.channelview import one_colour

                one_colour(self.viewer.add_labels(vrc, name=PREVIEW_VRC, opacity=0.45), "orange")
        if not self.previewing:
            self.previewing = True
            self.preview_changed.emit()
        c = pv.counts
        excl = ", ".join(f"{k} {v}" for k, v in c["excluded"].items()) or "none"
        from iris import stats

        line = stats.count_line(stats.of_table(pv.result.table)) or f"{c['nuclei']} nuclei"
        was = self._as_run(prefix="")
        self.readout.setText(
            f"<b>With these settings:</b> {line} · excluded: {excl}"
            + (f"<br><span style='color:gray'>As last run: {was}</span>" if was else "")
        )
        if self.dirty:
            self.dirty = False
            self.refresh()

    def _as_run(self, prefix: str = "<b>As run:</b> ") -> str:
        """The counts of the image's latest run with this method (what its settings gave), in one line."""
        from iris import stats

        ws = C.STATE.workspace
        if ws is None or self.sha is None:
            return ""
        line = stats.count_line(stats.run_values(ws, self.sha))
        return prefix + line if line else ""

    def failed(self, e) -> None:
        self.busy = False
        self.readout.setText(f"Error: {e}")

    def show_recovered(self) -> bool:
        """Make sure the recovered image (DAPI + ICP8 combined, what the model sees) is there as a
        layer, with the settings as they are now. It used to be made only while a changed setting
        was previewed: for an image shown as run, its tick box switched on nothing. False when it
        cannot be made (no image loaded here, or settings that do not fit together)."""
        if self.session is None or self.resolved is None or not self.has_stains:
            return False
        try:
            self._show_image("recovered (DAPI + ICP8)", self.session.recovered(self.current()))
        except (ValueError, IrisError):
            return False
        return True

    def _show_image(self, name: str, data) -> None:
        if name in self.viewer.layers:
            self.viewer.layers[name].data = data
        else:
            self.viewer.add_image(data, name=name, colormap="gray", visible=False)

    # ---- saving -------------------------------------------------------------------------------------
    def save(self) -> bool:
        """Save the settings as this image's own (Workspace.save_image_settings): they are used for
        it from now on, and the next image of its staining batch starts from them. False if nothing
        was saved."""
        if self.session is None:
            return False
        ws = C.STATE.workspace
        try:
            cfg = self.current()
            channels = [k for k in self.unsaved() if k.startswith("input.")]
            if channels:  # (which channel holds which stain says what the image is: kept with the image, not here)
                ws.save_effective("image", self.sha, cfg, channels, "set in the app")
            ws.save_image_settings(self.sha, cfg)
        except (IrisError, ValueError, OSError) as e:
            self.readout.setText(f"Not saved: {e}")
            return False
        msg = "Settings saved for this image."
        before = self.resolved.cfg.input
        self.load(self.sha, force=True)
        self.saved.emit(self.sha, msg)
        after = self.resolved.cfg.input
        if (before.dapi_channel, before.vrc_channel, before.neuron_channel) != (
            after.dapi_channel, after.vrc_channel, after.neuron_channel
        ):  # fmt: skip
            self.channels_changed.emit(self.sha)
        return True

    def save_default(self) -> bool:
        """(the name before 5.14, when settings were saved for a batch or the workspace) save()."""
        return self.save()

    def clear_image(self) -> None:
        ws = C.STATE.workspace
        if self.sha is None:
            return
        if messages.question(self, "IRIS", "Remove this image's own settings?") != QMessageBox.StandardButton.Yes:
            return
        ws.clear_image_settings(self.sha)
        self.load(self.sha, force=True)
        self.saved.emit(self.sha, "This image starts from the previous settings again.")
