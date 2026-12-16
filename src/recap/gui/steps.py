"""The pages of two workflow steps: Run (count the open image) and Statistics (its numbers side by side
for the automatic masks, the corrected masks and the manual counts, with the approval of the masks)."""

from __future__ import annotations

from qtpy.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from recap.errors import RecapError
from recap.gui import common as C


def approve_masks(win, parent=None) -> bool:
    """Approve the open image's masks (its latest correction, else the automatic masks), asking for the
    person's name once. False if nothing was approved."""
    ws, sha = C.STATE.workspace, C.STATE.sha
    if ws is None or sha is None:
        win.say("Open an image first.")
        return False
    if win.outlines.unsaved():
        win.say("Save the changes in Adjust masks first (Save draft, or Save and approve).")
        return False
    name = C.counter_name(parent or win)
    if name is None:
        return False
    try:
        said = ws.approve(sha, by=name)
    except RecapError as e:
        win.say(str(e))
        return False
    C.STATE.changed()
    win.say(said + ". Statistics and analyses use these masks.")
    return True


class RunPage(QWidget):
    """Step 5: count the open image with the counting method shown, and see what came out."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        self.state = QLabel()
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Count this image")
        self.run_btn.setToolTip("Segment the nuclei and count them with the counting method shown and the saved "
                                "settings; the image's earlier results are kept")  # fmt: skip
        self.run_btn.clicked.connect(lambda: win.images.run_images("current"))
        row.addWidget(self.run_btn)
        row.addStretch()
        lay.addLayout(row)
        self.result = QLabel()
        self.result.setWordWrap(True)
        lay.addWidget(self.result)
        lay.addStretch()

    def refresh(self, row: dict | None) -> None:
        self.run_btn.setEnabled(row is not None and row.get("state") != "ignored")
        if row is None:
            self.state.setText("Open an image to count it.")
            self.result.setText("")
            return
        state, why = row.get("state"), row.get("why")
        method = row.get("counting_method") or ""
        self.state.setText(f"<b>{row['name']}</b> with <b>{method}</b>: {state}" + (f" ({why})" if why else ""))
        if row.get("n_nuclei") is None:
            self.result.setText("Not counted yet. Check the channels (step 2) and the settings (step 4), then count.")
        else:
            n, pos = row["n_nuclei"], row.get("n_icp8_pos") or 0
            pct = f" ({100 * pos / n:.1f}%)" if n else ""
            flags = f"<br>Quality warnings: {row['qc_flags']}" if row.get("qc_flags") else ""
            old = "<br><span style='color:#e8a33d'>These numbers are from before the change: count again.</span>" \
                if state == "out of date" else ""  # fmt: skip
            self.result.setText(f"Last run ({row.get('segmented') or '?'}): {n} nuclei, {pos} ICP8+{pct}.{flags}{old}"
                                "<br>Next: look at the masks (step 6), adjust if needed, approve them.")  # fmt: skip


class StatisticsPage(QWidget):
    """Step 7: the image's numbers from each source it has, and which one is in use."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.stats = None
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        row = QHBoxLayout()
        self.approve_btn = QPushButton("Approve the masks")
        self.approve_btn.setToolTip("Say that this image's masks are right as they are (its latest correction, or the "
                                    "automatic masks if it has none); its numbers then count as reviewed")  # fmt: skip
        self.approve_btn.clicked.connect(lambda: approve_masks(win, self))
        row.addWidget(self.approve_btn)
        self.export_btn = QPushButton("Export CSV...")
        self.export_btn.setToolTip("Save this table as a CSV file")
        self.export_btn.clicked.connect(self.export)
        row.addWidget(self.export_btn)
        row.addStretch()
        lay.addLayout(row)
        self.table = C.table(["measure"])
        self.table.setToolTip("One row per measure, one column per source: the automatic masks, the corrected masks "
                              "(approved, and a draft if a newer one waits) and each manual count")  # fmt: skip
        lay.addWidget(self.table, 1)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setStyleSheet("color: gray")
        lay.addWidget(self.notes)

    def refresh(self) -> None:
        from recap import stats

        ws, sha = C.STATE.workspace, C.STATE.sha
        self.stats = None
        if ws is None or sha is None:
            self.head.setText("Open an image to see its statistics.")
            self.approve_btn.setEnabled(False)
            return C.fill(self.table, [], sortable=False)
        try:
            st = self.stats = stats.image_statistics(ws, sha)
        except (RecapError, OSError, ValueError) as e:
            self.head.setText(str(e))
            return C.fill(self.table, [], sortable=False)
        review = st["review"]
        colour = "#7bc67b" if review["state"] == "approved" and not review["draft"] else "#e8a33d"
        self.head.setText(f"<b>{st['image']}</b> ({st['method']}): <span style='color:{colour}'>masks "
                          f"{review['text']}</span>")  # fmt: skip
        self.approve_btn.setEnabled(bool(st["sources"]) and review["state"] != "not run"
                                    and (review["state"] != "approved" or review["draft"]))  # fmt: skip
        self.export_btn.setEnabled(bool(st["sources"]))
        self.table.setColumnCount(1 + len(st["sources"]))
        self.table.setHorizontalHeaderLabels(["measure", *((s["label"] + ("  ◀ in use" if s["used"] else ""))
                                                           for s in st["sources"])])  # fmt: skip
        rows, tips = [], []
        for key, label, tip in stats.MEASURES:
            if any(key in s["values"] for s in st["sources"]):
                rows.append([label, *("" if s["values"].get(key) is None else s["values"][key] for s in st["sources"])])
                tips.append(tip)
        C.fill(self.table, rows, sortable=False)
        for i, tip in enumerate(tips):
            self.table.item(i, 0).setToolTip(tip)
        for k, s in enumerate(st["sources"]):
            self.table.horizontalHeaderItem(1 + k).setToolTip(
                {"automatic": "From the counting method's latest run of this image.",
                 "corrected": "From the approved corrected mask (measured with the image's settings; a person's "
                              "ICP8 marks, else recap's call).",
                 "draft": "From a corrected mask that is not approved yet: not used until it is."}
                .get(s["key"], "A count made by hand.")
                + (" Statistics and analyses use this source." if s["used"] else "")
            )  # fmt: skip
        self.notes.setText("<br>".join(st["notes"]) if st["notes"] else
                           ("Only one source so far: correct the masks or count by hand to compare." if st["sources"]
                            else "Not counted yet: run the image first (step 5)."))  # fmt: skip

    def export(self) -> None:
        from recap import stats
        from recap.gui.results import save_csv

        if C.STATE.workspace is not None and C.STATE.sha:
            save_csv(self, stats.table(C.STATE.workspace, C.STATE.sha), "statistics")
