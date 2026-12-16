"""A counting method in a window of its own: what it is, how it stands in this workspace, its settings
for the open image, and its tuning and training. Everything that belongs to one method is here; the
image window only shows one method's results at a time (the one chosen in its top bar).
"""

from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget

from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages


class MethodWindow(QWidget):
    TABS = ("About", "Settings", "Tuning", "Training")

    def __init__(self, win, method: str):
        super().__init__(win, Qt.WindowType.Window)
        from .jobs import TrainingPanel, TuningPanel

        self.win, self.method = win, method
        self.setWindowTitle(f"recap method: {method}")
        self.resize(680, 720)
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        row = QHBoxLayout()
        self.use_btn = QPushButton("Show in the image window")
        self.use_btn.setToolTip("Look at this method in the image window: its counts and states in the Images "
                                "table, its outlines and its settings. Only the view changes")  # fmt: skip
        self.use_btn.clicked.connect(self.use)
        row.addWidget(self.use_btn)
        self.run_image_btn = QPushButton("Count the open image")
        self.run_image_btn.setToolTip("Run this method on the image in the active view")
        self.run_image_btn.clicked.connect(lambda: self.run("open"))
        row.addWidget(self.run_image_btn)
        self.default_btn = QPushButton("Use by default")
        self.default_btn.setToolTip("Make this the workspace's default counting method: what `recap run` counts "
                                    "with, and what the image window shows when the workspace is opened")  # fmt: skip
        self.default_btn.clicked.connect(self.make_default)
        row.addWidget(self.default_btn)
        row.addStretch()
        lay.addLayout(row)
        self.tabs = QTabWidget()
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.about.setMargin(8)
        self.tabs.addTab(self.about, "About")
        settings = QWidget()
        s_lay = QVBoxLayout(settings)
        self.settings_note = QLabel()
        self.settings_note.setWordWrap(True)
        s_lay.addWidget(self.settings_note)
        self.settings_table = C.table(["setting", "value", "from"])
        self.settings_table.horizontalHeader().setStretchLastSection(True)
        self.settings_table.horizontalHeaderItem(2).setToolTip(
            "Where the value comes from: the method's default, the workspace (recap.yaml), the image's batch, "
            "or the image itself"
        )
        s_lay.addWidget(self.settings_table, 1)
        self.edit_btn = QPushButton("Edit with a live preview...")
        self.edit_btn.setToolTip("Show this method in the image window and open its Settings tab, where every "
                                 "change is previewed on the open image before it is saved")  # fmt: skip
        self.edit_btn.clicked.connect(self.edit_settings)
        s_lay.addWidget(self.edit_btn)
        self.tabs.addTab(settings, "Settings")
        self.tuning = TuningPanel(win.viewer, method)
        self.training = TrainingPanel(win.viewer, method)
        self.tabs.addTab(self.tuning, "Tuning")
        self.tabs.addTab(self.training, "Training")
        self.tabs.setTabToolTip(0, "What this method is and how it stands in this workspace")
        self.tabs.setTabToolTip(1, "Its settings for the open image, and where each comes from")
        self.tabs.setTabToolTip(2, "Try settings of this method against your manual counts")
        self.tabs.setTabToolTip(3, "Train and choose model versions of this method from corrected masks")
        lay.addWidget(self.tabs, 1)
        C.STATE.listen(self, on_open=lambda sha: self._later(), on_changed=self._later,
                       on_workspace=lambda ws: self.close())  # fmt: skip
        self.refresh()

    def _later(self) -> None:
        if self.isVisible():
            self.refresh()

    def closeEvent(self, event):  # noqa: N802 (Qt name)
        """Closed for good: it stops listening (a closed window must not go on refreshing), and the next
        Methods > this method makes a new one."""
        C.forget_window(self)
        if self.win.method_windows.get(self.method) is self:
            del self.win.method_windows[self.method]
        super().closeEvent(event)

    def showEvent(self, event):  # noqa: N802 (Qt name)
        super().showEvent(event)
        self.refresh()

    def _method(self):
        from recap.modules.manager import ModuleManager

        ws = C.STATE.workspace
        if ws is None:
            raise RecapError("No workspace is open.")
        mm = ModuleManager(ws.root)
        return ws, mm, mm.method(self.method)

    def refresh(self) -> None:
        try:
            ws, mm, m = self._method()
        except RecapError as e:
            self.head.setText(str(e))
            for b in (self.use_btn, self.run_image_btn, self.edit_btn, self.default_btn):
                b.setEnabled(False)
            return
        shown = ws.active_method() == m.id
        is_default = mm.default_method() == m.id
        self.default_btn.setEnabled(not is_default)
        sha = C.STATE.sha
        why = mm.fits(ws, sha)["methods"].get(m.id) if sha else None
        name = ws.image(sha)["image"]["name"] if sha else None
        self.head.setText(
            f"<b>{m.id}</b>: {m.title}"
            + ("<br>The image window shows this method." if shown else "")
            + ("<br>The workspace's default (what <code>recap run</code> counts with)." if is_default else "")
            + (f"<br><span style='color:#e8a33d'>Not for {name}: {why}</span>" if why else "")
        )
        self.use_btn.setEnabled(not shown)
        self.run_image_btn.setEnabled(bool(sha) and not why)
        self.edit_btn.setEnabled(bool(sha))
        self.about.setText(self.about_text(ws, m))
        self.fill_settings(ws, m, sha)

    def about_text(self, ws, m) -> str:
        rows = [r for r in ws.status(m.id) if r["state"] != "ignored"]
        fit = [r for r in rows if set(m.stains) <= set((r.get("stains") or "").split(", "))]
        n = {s: sum(r["state"] == s for r in fit) for s in ("up to date", "out of date", "not run")}
        if m.builtin:
            source, version = "recap itself", ""
            what = ("Finds nuclei in the DAPI stain (StarDist, Cellpose or a classical threshold), measures ICP8 in "
                    "each and calls it ICP8+ or ICP8-.")  # fmt: skip
        else:
            man = m.module.manifest
            source, version = f"module {man.name}", f" {man.version}"
            what = (m.function.description if m.function and m.function.description else "") or man.description or ""
        lines = [
            f"<p>{what}</p>",
            f"<p><b>From:</b> {source}{version}<br>",
            f"<b>Stains an image needs:</b> {', '.join(m.stains) or 'any'}<br>",
            f"<b>Can be trained:</b> {'yes' if (m.builtin or m.can_train) else 'no'}</p>",
            f"<p><b>In this workspace:</b> {len(fit)} of {len(rows)} image(s) have its stains.<br>",
            f"{n['up to date']} up to date, {n['out of date']} out of date, {n['not run']} not counted yet.</p>",
            "<p>Its counts, outlines and results are kept apart from every other method's. Tuning and "
            "training (the tabs here) work on this method only.</p>",
        ]
        return "".join(lines)

    def method_values(self, ws, m, sha) -> list[tuple[str, object, str]]:
        """(setting, value, from) for the open image (or the workspace's settings without one)."""
        from recap.levels import SECTIONS
        from recap.modules.manager import module_settings

        r = ws.resolve(sha) if sha else None
        cfg = r.cfg if r is not None else ws.settings()
        sources = r.sources if r is not None else {}
        out = []
        if m.builtin:
            d = cfg.model_dump(mode="json")
            for section in SECTIONS:
                for k, v in d[section].items():
                    key = f"{section}.{k}"
                    out.append((key, v, sources.get(key, "workspace")))
            return out
        model = m.options_model
        if model is None:
            return out
        current = module_settings(cfg, m.module.name)
        values = m.module.module.options({k: v for k, v in current.items() if k != "model"}).model_dump()
        for k, v in values.items():
            key = f"modules.{m.module.name}.{k}"
            out.append((k, v, sources.get(key) or ("workspace" if k in current else "default")))
        if current.get("model") is not None:
            out.append(("model", f"v{current['model']}", "workspace"))
        return out

    def fill_settings(self, ws, m, sha) -> None:
        name = ws.image(sha)["image"]["name"] if sha else None
        try:
            rows = self.method_values(ws, m, sha)
        except (RecapError, ValueError) as e:
            self.settings_note.setText(str(e))
            return C.fill(self.settings_table, [], sortable=False)
        self.settings_note.setText(
            (f"This method's settings for <b>{name}</b>" if name else "This method's settings for the workspace")
            + (": none of its own." if not rows else ". A batch or an image can have values of its own.")
        )
        C.fill(self.settings_table, [[k, "" if v is None else str(v), src.replace("batch:", "batch ")]
                                     for k, v, src in rows], sortable=False)  # fmt: skip

    # ---- actions ---------------------------------------------------------------------------------------
    def use(self) -> bool:
        ok = self.win.use_method(self.method)
        self.refresh()
        return ok

    def make_default(self) -> None:
        ws = C.STATE.workspace
        try:
            self._method()[1].use_pipeline(self.method)
        except RecapError as e:
            return self.win.images.say(str(e))
        self.win.images.say(f"{self.method} is {ws.root.name}'s default counting method now.")
        C.STATE.changed()
        if C.STATE.sha:
            self.win.images.open_image(C.STATE.sha, keep_view=True)  # (the window shows the default again)

    def edit_settings(self) -> None:
        if C.STATE.workspace.active_method() != self.method and not self.use():
            return
        self.win.show_tab("settings")
        messages.show(self.win)

    def run(self, which: str) -> None:
        """Count with this method. The image window then shows it (said in a message): a run's results
        appear there, so showing another method's would hide them."""
        if C.STATE.workspace.active_method() != self.method and not self.use():
            return
        self.win.images.run_images("current")
