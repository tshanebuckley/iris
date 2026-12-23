"""What to run on the open image: the counting methods and analyses that fit its stains, each with a
tick box (recap.plan). Shown under the channels (step 2) once the image's stains are chosen."""

from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtGui import QFont
from qtpy.QtWidgets import QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout

from recap import plan
from recap.errors import RecapError

from . import common as C

KIND, NAME = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1


class PlanBox(QGroupBox):
    """Tick the counting methods and analyses to run on this image. Only what fits its stains can be
    ticked (the rest is greyed, with the reason as its tooltip). A tick is saved at once, as the
    image's own plan. Same as: recap plan IMAGE -m METHOD -a MODULE/ANALYSIS"""

    def __init__(self, win):
        super().__init__("What to run on this image")
        self.win = win
        self.sha: str | None = None
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.list = QListWidget()
        self.list.setToolTip(
            "Tick the counting methods and analyses to run on this image. Greyed: does not fit the image's stains "
            "(hover for the reason)."
        )
        self.list.setMaximumHeight(150)
        # (tick boxes as everywhere else in the app: a box, blue with a tick when ticked)
        self.list.setStyleSheet(
            "QListView::indicator { width: 12px; height: 12px; background-color: rgb(38, 41, 48); "
            "border: 1px solid rgb(150, 156, 166); border-radius: 2px; } "
            "QListView::indicator:unchecked { image: none; } "
            'QListView::indicator:checked { image: url("theme_dark:/check.svg"); '
            "background-color: rgb(69, 96, 196); border: 1px solid rgb(69, 96, 196); } "
            "QListView::indicator:disabled { border: 1px solid rgb(80, 84, 92); }"
        )
        self.list.itemChanged.connect(self._ticked)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Run what is ticked")
        self.run_btn.setToolTip(
            "Count this image with each ticked method, then run the ticked analyses (one that needs approved masks "
            "waits until they are approved, and says so)"
        )
        self.run_btn.clicked.connect(self.run)
        row.addWidget(self.run_btn)
        row.addStretch()
        lay.addLayout(row)

    # ---- what is shown -------------------------------------------------------------------------------
    def refresh(self, row: dict | None) -> None:
        ws = C.STATE.workspace
        self.sha = row["sha256"] if row else None
        self.list.blockSignals(True)
        self.list.clear()
        try:
            o = plan.options(ws, self.sha) if ws is not None and self.sha else None
        except (RecapError, ValueError, OSError) as e:
            o = None
            self.head.setText(str(e))
        if o is None or not o["chosen"]:
            if o is not None:
                self.head.setText("Choose this image's stains first: what can be run on it goes by them.")
            self.list.setVisible(False)
            self.run_btn.setEnabled(False)
            self.list.blockSignals(False)
            return
        self.list.setVisible(True)
        self.head.setText(f"Stains: <b>{', '.join(o['stains'])}</b>. Tick what to run; greyed does not fit them.")
        for title, kind, key in (("Counting methods", "methods", "id"), ("Analyses", "analyses", "key")):
            head = QListWidgetItem(title)
            f = QFont(head.font())
            f.setBold(True)
            head.setFont(f)
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.list.addItem(head)
            for x in sorted(o[kind], key=lambda x: not x["fits"]):
                label = x[key] if kind == "methods" else x[key].replace("/", " / ").replace("_", " ")
                it = QListWidgetItem("    " + label)
                it.setData(KIND, kind)
                it.setData(NAME, x[key])
                tip = x.get("title") or x.get("description") or ""
                flags = Qt.ItemFlag.ItemIsUserCheckable
                if x["fits"] or x["ticked"]:
                    flags |= Qt.ItemFlag.ItemIsEnabled
                else:
                    tip = f"Does not fit this image: {x['why']}" + (f"\n{tip}" if tip else "")
                it.setFlags(flags)
                it.setCheckState(Qt.CheckState.Checked if x["ticked"] else Qt.CheckState.Unchecked)
                it.setToolTip(tip)
                self.list.addItem(it)
        self.list.blockSignals(False)
        self.run_btn.setEnabled(bool(self.ticked("methods") or self.ticked("analyses")))

    def ticked(self, kind: str) -> list[str]:
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(KIND) == kind and it.checkState() == Qt.CheckState.Checked:
                out.append(it.data(NAME))
        return out

    def item(self, name: str) -> QListWidgetItem | None:
        for i in range(self.list.count()):
            if self.list.item(i).data(NAME) == name:
                return self.list.item(i)
        return None

    def _ticked(self, *_) -> None:
        ws = C.STATE.workspace
        if ws is None or not self.sha:
            return
        try:
            plan.set(ws, self.sha, self.ticked("methods"), self.ticked("analyses"))
        except (RecapError, ValueError, OSError) as e:
            self.win.say(str(e))
        self.refresh(self.win.open_row())
        methods = self.ticked("methods")
        if methods and ws.active_method() not in methods:  # (the Masks step shows a method that is ticked)
            self.win.use_method(methods[0])

    # ---- run -----------------------------------------------------------------------------------------
    def run(self) -> None:
        ws, images = C.STATE.workspace, self.win.images
        if ws is None or not self.sha:
            return self.win.say("Open an image first.")
        if images.running:
            return self.win.say("A run is going on: wait for it, or cancel it.")
        from recap import agentwork

        if agentwork.locked(ws, self.sha):
            return self.win.say("An AI agent is working on this image: stop it first.")
        sha = self.sha
        images._cancel = False
        images._running(True)
        self.win.say("Running what is ticked for this image...")
        progress = lambda i, k, p, info: images.bridge.progress.emit(i, k)  # noqa: E731
        C.run_in_background(lambda: plan.run(ws, [sha], progress, lambda: images._cancel), self._ran, self._failed)

    def _ran(self, res: dict) -> None:
        images = self.win.images
        images._running(False)
        C.STATE.changed()
        if C.STATE.sha == self.sha:
            images.open_image(self.sha, keep_view=True)  # (its new masks)
        done = [f"{m}: {status}" for m, status in res["methods"].items()]
        ok = [a["analysis"] for a in res["analyses"] if not a.get("skipped")]
        skipped = [f"{a['analysis']} ({a['skipped']})" for a in res["analyses"] if a.get("skipped")]
        said = "; ".join(done) or "no counting method ticked"
        said += f". Analyses done: {', '.join(ok)}" if ok else ""
        said += f". Waiting: {'; '.join(skipped)}" if skipped else ""
        self.win.say(f"Ran what is ticked. {said}.")

    def _failed(self, e) -> None:
        self.win.images._running(False)
        self.win.images.say(f"Run stopped: {e}", "error")
