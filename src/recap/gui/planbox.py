"""The methods of the open image: what to count it with, chosen right after its stains (step 2).

The tick boxes follow the image's dependency graph (recap.graph): a counting method is offered when
the image has its stains, a marker mask for every other stain, and a method made of others once
what it needs is ticked (hsv1-nuclei and a vimentin mask: "hsv1-nuclei + vimentin: NPCs and neurons
by ICP8 status"). What does not fit is not listed. Analyses are chosen on the Results page."""

from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout

from recap import plan
from recap.errors import RecapError

from . import common as C

KIND, NAME = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1
TICK_STYLE = (  # (tick boxes as everywhere else in the app: a box, blue with a tick when ticked)
    "QListView::indicator { width: 12px; height: 12px; background-color: rgb(38, 41, 48); "
    "border: 1px solid rgb(150, 156, 166); border-radius: 2px; } "
    "QListView::indicator:unchecked { image: none; } "
    'QListView::indicator:checked { image: url("theme_dark:/check.svg"); '
    "background-color: rgb(69, 96, 196); border: 1px solid rgb(69, 96, 196); } "
    "QListView::indicator:disabled { border: 1px solid rgb(80, 84, 92); }"
)


class PlanBox(QGroupBox):
    """Tick the methods to use on this image. Only what its stains (and the methods ticked so far)
    allow is listed. A tick is saved at once, as the image's own plan; a method brings the methods
    it needs, and taking one away takes away what needed it. Same as: recap plan IMAGE -m METHOD"""

    def __init__(self, win):
        super().__init__("Methods for this image")
        self.win = win
        self.sha: str | None = None
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.list = QListWidget()
        self.list.setToolTip(
            "Tick the methods to use on this image. More appear as you tick: a method made of others is listed "
            "once what it needs is ticked. Analyses are chosen on the Results page, once a method has run."
        )
        self.list.setMaximumHeight(150)
        self.list.setWordWrap(True)  # (a method made of others has a long name: on two lines, not cut)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setStyleSheet(TICK_STYLE)
        self.list.itemChanged.connect(self._ticked)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Run the ticked methods")
        self.run_btn.setToolTip(
            "Count this image with each ticked counting method (the same as Run on step 3 for the one shown "
            "there). The ticked analyses are run from the Results page."
        )
        self.run_btn.clicked.connect(self.run)
        row.addWidget(self.run_btn)
        self.graph_btn = QPushButton("Show as a graph...")
        self.graph_btn.setToolTip(
            "A picture of what leads to what for this image: its stains, the methods (offered, chosen, run) and the "
            "analyses, with a line for what needs what"
        )
        self.graph_btn.clicked.connect(lambda: self.win.show_graph())
        row.addWidget(self.graph_btn)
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
        offered = [m for m in o["methods"] if m["fits"]]
        self.head.setText(f"Stains: <b>{', '.join(o['stains'])}</b>. Tick the methods to use; more appear as what "
                          "they need is ticked.")  # fmt: skip
        kinds = {"counting": "counts the nuclei", "marker": "the mask of that stain (step D of Masks)",
                 "made_of": "builds on the methods ticked above"}  # fmt: skip
        for x in offered:
            it = QListWidgetItem(x["title"] if x["kind"] != "counting" else x["id"])
            it.setData(KIND, "methods")
            it.setData(NAME, x["id"])
            it.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            it.setCheckState(Qt.CheckState.Checked if x["ticked"] else Qt.CheckState.Unchecked)
            tip = x["title"] + (f"\n{x['description']}" if x.get("description") else "")
            if x.get("adds") and not x["ticked"]:
                tip += f"\nTicking it adds the module {x['adds']} (it comes with recap) to this workspace."
            it.setToolTip(f"{tip}\n({kinds[x['kind']]})")
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.run_btn.setEnabled(any(m["ticked"] and m["kind"] == "counting" for m in offered))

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

    def _ticked(self, item=None) -> None:
        from recap import graph

        ws = C.STATE.workspace
        if ws is None or not self.sha:
            return
        images = getattr(self.win, "images", None)
        if images is not None and images.locked_names([self.sha]):
            # (an AI agent works on the image, or a run is changing it: its methods stay as they are;
            # locked_names said why)
            return self.refresh(self.win.open_row())
        wanted = self.ticked("methods")
        said = ""
        if item is not None and item.checkState() != Qt.CheckState.Checked:
            # taken away: what needed it goes with it (never the other way round)
            g = graph.of(ws, self.sha)
            gone = [g.nodes[k].id for k in g.dependents(f"method:{item.data(NAME)}", {f"method:{w}" for w in wanted})]
            if gone:
                wanted = [w for w in wanted if w not in gone]
                said = f"Also unticked, since it needs {item.data(NAME)}: {', '.join(gone)}."
        elif item is not None and str(item.data(NAME)).startswith("marker:"):
            wanted = [w for w in wanted if not w.startswith("marker:") or w == item.data(NAME)]  # (one marker mask)
        marker = [m for m in plan.get(ws, self.sha)["methods"] if m.startswith("marker:")]
        try:
            now = plan.set(ws, self.sha, wanted)
        except (RecapError, ValueError, OSError) as e:
            said, now = str(e), plan.get(ws, self.sha)
        if [m for m in now["methods"] if m.startswith("marker:")] != marker:
            C.STATE.changed()  # (a marker mask is the image's marker: its steps and what is out of date follow)
        self.refresh(self.win.open_row())
        if hasattr(self.win, "refresh_graph"):
            self.win.refresh_graph()  # (the graph window, if open, follows the ticks)
        if said:
            self.win.say(said)
        counting = [m for m in self.ticked("methods") if ":" not in m or not m.startswith("marker:")]
        ids = {m.id for m in graph.of(ws, self.sha).counting}
        counting = [m for m in counting if m in ids]
        if counting and ws.active_method() not in counting:  # (the Masks step shows a method that is ticked)
            self.win.use_method(counting[0])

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
        self.win.say("Running the ticked methods on this image...")
        progress = lambda i, k, p, info: images.bridge.progress.emit(i, k)  # noqa: E731
        job = lambda: plan.run(ws, [sha], progress, lambda: images._cancel, analyses=False)  # noqa: E731
        C.run_in_background(job, self._ran, self._failed)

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
