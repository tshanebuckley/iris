"""The regions to check of the open image (iris.regions), in the image window: a strip of small
pictures above the steps (a carousel: the arrows move through it), shown only while the image has
regions nobody cleared. A click on a picture opens that region in a window of its own, with what is
doubtful there and three things to do with it:

    Correct with AI     send it to the assistant (which may ask a question in its chat first)
    Go to Section       show that part of the image in the main view, to look or correct by hand
    Accept              it is fine as it is: the region leaves the list

Nothing here accepts a mask step; that is the Masks step's own Accept button."""

from __future__ import annotations

from qtpy.QtCore import QSize, Qt
from qtpy.QtGui import QIcon, QPixmap
from qtpy.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QToolButton,
    QVBoxLayout,
)

from iris import regions
from iris.errors import IrisError
from iris.gui import common as C

THUMB = 84  # the side of a picture in the strip, in pixels
BY = {regions.IRIS: "IRIS's check", regions.ASSISTANT: "the assistant", regions.PERSON: "flagged by"}


def listed_by(r: dict) -> str:
    who = BY.get(r["source"], r["source"])
    return f"{who} {r['by']}" if r["source"] == regions.PERSON and r.get("by") else who


def pixmap(ws, sha: str, r: dict, fresh: bool = False) -> QPixmap:
    """The region's picture: as it was listed (the strip), or, fresh, as the masks are now (its window)."""
    pm = QPixmap()
    try:
        png = regions.picture(ws, sha, r, fresh)
    except Exception:  # noqa: BLE001 (a picture that cannot be made is left out; the list is still shown)
        png = None
    if png:
        pm.loadFromData(png, "PNG")
    return pm


class RegionStrip(QFrame):
    """Hidden unless the open image has regions to check."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("regions")
        self.setStyleSheet("QFrame#regions { background: #3d3320; border: 1px solid #c9a227; border-radius: 4px; } "
                           "QFrame#regions QLabel { color: #f0f1f2; }")  # fmt: skip
        self._stamp = -1.0
        self._sha: str | None = None
        self.windows: dict[tuple[str, int], RegionDialog] = {}  # one window per region
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        self.head = QLabel("")
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        row = QHBoxLayout()
        self.prev_btn, self.next_btn = QToolButton(), QToolButton()
        self.prev_btn.setArrowType(Qt.ArrowType.LeftArrow)
        self.next_btn.setArrowType(Qt.ArrowType.RightArrow)
        self.prev_btn.setToolTip("The regions before these")
        self.next_btn.setToolTip("The regions after these")
        self.prev_btn.clicked.connect(lambda: self.move(-1))
        self.next_btn.clicked.connect(lambda: self.move(1))
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setFlow(QListWidget.Flow.LeftToRight)
        self.list.setWrapping(False)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setIconSize(QSize(THUMB, THUMB))
        self.list.setSpacing(4)
        self.list.setFixedHeight(THUMB + 44)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setToolTip("A low-confidence region of this image's masks: click to look at it")
        self.list.itemClicked.connect(lambda item: self.open(item.data(Qt.ItemDataRole.UserRole)))
        row.addWidget(self.prev_btn)
        row.addWidget(self.list, 1)
        row.addWidget(self.next_btn)
        lay.addLayout(row)
        self.hide()

    # ---- what is listed ---------------------------------------------------------------------------------
    def regions(self) -> list[dict]:
        ws, sha = C.STATE.workspace, C.STATE.sha
        return regions.listing(ws, sha) if ws is not None and sha else []

    def refresh(self, force: bool = False) -> None:
        """Show the open image's regions as they are now (called once a second: only a change redraws)."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        stamp = regions.stamp(ws, sha) if ws is not None and sha else 0.0
        if not force and stamp == self._stamp and sha == self._sha:
            return
        self._stamp, self._sha = stamp, sha
        found = self.regions()
        at = self.list.currentRow()
        self.list.clear()
        for r in found:
            pm = pixmap(ws, sha, r)
            keep, smooth = Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            icon = QIcon(pm.scaled(THUMB, THUMB, keep, smooth)) if not pm.isNull() else QIcon()
            item = QListWidgetItem(icon, f"{r['id']}: {r['kind']}" + (" \u2713AI" if r.get("corrected") else ""))
            item.setData(Qt.ItemDataRole.UserRole, r["id"])
            item.setToolTip(f"Region {r['id']} ({r['step']}, {listed_by(r)}): {r['reason']}")
            item.setSizeHint(QSize(THUMB + 12, THUMB + 30))
            self.list.addItem(item)
        if found:
            self.list.setCurrentRow(min(max(at, 0), len(found) - 1))
        n = len(found)
        fixed = sum(1 for r in found if r.get("corrected"))
        self.head.setText(
            f"<b>{n} region{'s' if n != 1 else ''} to check</b>: low-confidence places of this image's masks. Click "
            "one to look at it." + (f" {fixed} corrected by the assistant: look, then Accept." if fixed else "")
        )
        self.prev_btn.setEnabled(n > 1)
        self.next_btn.setEnabled(n > 1)
        self.setVisible(n > 0)
        for key, win in list(self.windows.items()):  # (a window of a region that is no longer listed closes)
            if key[0] != sha or key[1] not in {r["id"] for r in found}:
                win.close()
                self.windows.pop(key, None)

    def move(self, step: int) -> None:
        """The carousel's arrows: the next (or previous) region, brought into view."""
        n = self.list.count()
        if n:
            self.list.setCurrentRow((max(self.list.currentRow(), 0) + step) % n)
            self.list.scrollToItem(self.list.currentItem())

    # ---- one region -------------------------------------------------------------------------------------
    def open(self, rid: int) -> RegionDialog | None:
        """The region in a window of its own (the one already open for it, if there is one)."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return None
        try:
            r = regions.get(ws, sha, rid)
        except IrisError as e:
            self.win.say(str(e))
            return None
        d = self.windows.get((sha, r["id"]))
        if d is None or not d.isVisible():
            d = self.windows[(sha, r["id"])] = RegionDialog(self, sha, r)
            d.show()
        d.raise_()
        d.activateWindow()
        return d

    def flag(self, reason: str | None = None) -> dict | None:
        """The person lists a place themselves: the selected nucleus, else what the main view shows now."""
        from qtpy.QtWidgets import QInputDialog

        from iris.gui.agentbar import _who

        win, ws, sha = self.win, C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None or win.outlines.edit is None:
            win.say("Open an image with masks first.")
            return None
        lab = win.outlines.selected
        what = f"nucleus {lab}" if lab else "what the view shows now"
        if not isinstance(reason, str):
            reason, ok = QInputDialog.getText(win, "IRIS: flag a region", f"What is wrong with {what}?")
            if not ok:
                return None
        try:
            if win.outlines.unsaved() and not win.agent.locked:
                win.outlines.save(approve=False)  # (the region is of the masks as they are drawn now)
            r = regions.flag(ws, sha, None if lab else win.view_box(), [int(lab)] if lab else None,
                             reason.strip(), by=_who(), step=win.masks_step.sub)  # fmt: skip
        except (IrisError, OSError, ValueError) as e:
            win.say(f"Could not flag it: {e}")
            return None
        self.refresh(force=True)
        win.say(f"Region {r['id']} is listed above the steps: click it, then Correct with AI.")
        return r

    def _still(self, r: dict, sha: str | None) -> bool:
        """Whether the region is still one of the open image's to check (its window may be a moment
        older than the list: another image was opened, or the assistant handed the step over again)."""
        ws = C.STATE.workspace
        ok = ws is not None and sha == C.STATE.sha and r["id"] in {x["id"] for x in regions.listing(ws, sha)}
        if not ok:
            self.refresh(force=True)
            self.win.say(f"Region {r['id']} is no longer listed for the open image.")
        return ok

    def go_to(self, r: dict, sha: str | None = None) -> None:
        """Show the region in the main view, on its mask step."""
        win = self.win
        if not self._still(r, sha or C.STATE.sha):
            return
        win.show_box(r["box"])
        win.show_tab("masks")
        if win.masks_step.state.get(r["step"], "locked") != "locked":
            win.masks_step.show_sub(r["step"])
        win.say(f"Region {r['id']}: {r['reason']}.")

    def accept(self, r: dict, sha: str | None = None) -> None:
        from iris.gui.agentbar import _who

        if not self._still(r, sha or C.STATE.sha):
            return
        try:
            regions.resolve(C.STATE.workspace, C.STATE.sha, r["id"], regions.ACCEPTED, _who())
        except (IrisError, OSError) as e:
            return self.win.say(str(e))
        self.refresh(force=True)
        self.win.say(f"Region {r['id']} accepted as it is.")

    def correct(self, r: dict, note: str = "", starter=None, sha: str | None = None) -> bool:
        """Send the region to the assistant. True if it went."""
        from iris import agentwork
        from iris.ai import launch
        from iris.gui.agentbar import _who

        if not self._still(r, sha or C.STATE.sha):
            return False
        win, ws, sha = self.win, C.STATE.workspace, C.STATE.sha
        o = win.outlines
        waiting = (agentwork.state(ws, sha) or {}).get("status") == "review"
        if not waiting and not launch.is_added(launch.chosen()):  # (nobody to send it to yet: nothing is locked)
            d = win.show_connect()
            d.apps.refresh(f"Add IRIS to {launch.ASSISTANTS[launch.chosen()]} first (one step), then send the region.")
            return False
        try:
            if o.unsaved() and not win.agent.locked:
                o.save(approve=False)  # (what the person corrected meanwhile: the assistant goes on from it)
            out = regions.send(ws, sha, r["id"], note, _who())
        except (IrisError, OSError) as e:
            win.say(str(e))
            return False
        self.refresh(force=True)
        if out["how"] == "sent back":
            win.agent.tick()
            win.say(f"Region {r['id']} is with the assistant: it works on it now (it may ask you in its chat).")
            win.agent.wake(starter=starter)  # (an assistant that stopped waiting hears nothing: its app opens)
        else:
            win.hand_to_assistant(out["prompt"], starter)
            win.agent.tick()  # (the image is locked from now, until the assistant hands the step over or Stop)
        return True


class RegionDialog(QDialog):
    """One region: its picture, why it is listed, and what to do with it."""

    def __init__(self, strip: RegionStrip, sha: str, r: dict):
        super().__init__(strip.win)
        self.strip, self.sha, self.r = strip, sha, r
        self.setWindowTitle(f"IRIS: region {r['id']} to check")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        lay = QVBoxLayout(self)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = pixmap(C.STATE.workspace, sha, r, fresh=True)
        if not pm.isNull():
            self.picture.setPixmap(pm.scaled(460, 460, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))  # fmt: skip
        else:
            self.picture.setText("(no picture)")
        lay.addWidget(self.picture)
        x0, y0, x1, y1 = r["box"]
        ids = ", ".join(str(i) for i in r["nuclei"][:12]) + (" ..." if len(r["nuclei"]) > 12 else "")
        self.text = QLabel(
            f"<b>{r['reason'][:1].upper() + r['reason'][1:]}.</b><br>"
            f"Step {r['step']}; listed by {listed_by(r)}; x {x0} to {x1}, y {y0} to {y1}"
            + (f"; nuclei {ids}" if ids else "")
            + ("<br><i>The assistant corrected this: look, then Accept.</i>" if r.get("corrected") else "")
        )
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        self.note = QLineEdit()
        self.note.setPlaceholderText("For the assistant (optional): what is wrong here, e.g. these are two nuclei")
        self.note.setToolTip("Sent with Correct with AI. Leave it empty and the assistant may ask you in its chat"
                             + (f": {r['question']}" if r.get("question") else "."))  # fmt: skip
        lay.addWidget(self.note)
        row = QHBoxLayout()
        self.ai_btn = QPushButton("Correct with AI")
        self.ai_btn.setToolTip(
            "Send this region to the assistant: it looks, asks you in its chat if it cannot tell (how many nuclei "
            "are here?), corrects only this region and hands the step back to you"
        )
        self.goto_btn = QPushButton("Go to Section")
        self.goto_btn.setToolTip("Show this part of the image in the main view, to look closely or correct it by hand")
        self.accept_btn = QPushButton("Accept")
        self.accept_btn.setToolTip("It is fine as it is: take this region off the list (the mask step is not accepted)")
        self.ai_btn.clicked.connect(self.correct)
        self.goto_btn.clicked.connect(self.go_to)
        self.accept_btn.clicked.connect(self.accept_region)
        for b in (self.ai_btn, self.goto_btn, self.accept_btn):
            row.addWidget(b)
        lay.addLayout(row)

    def correct(self) -> None:
        if self.strip.correct(self.r, self.note.text(), sha=self.sha):
            self.close()

    def go_to(self) -> None:
        self.strip.go_to(self.r, self.sha)
        self.close()

    def accept_region(self) -> None:
        self.strip.accept(self.r, self.sha)
        self.close()
