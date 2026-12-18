"""Metadata from a mobile device (a phone or a tablet): this computer's Bluetooth is checked first;
then the QR code to scan, how far the connection has come (looking, found, connected), what the
device sent, and the decision to apply it. Without usable Bluetooth here, no code is shown: the
window says what is missing instead."""

from __future__ import annotations

import time

from qtpy.QtCore import Qt, QTimer, Signal
from qtpy.QtGui import QPixmap
from qtpy.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from recap import phone_link
from recap.errors import RecapError
from recap.workspace import Workspace

# how far the link is: what the line above the code says, and its colour
STAGES = {
    "checking": ("Checking Bluetooth on this computer...", "#9aa0aa"),
    "none": ("Bluetooth cannot be used on this computer", "#e06c6c"),
    "looking": ("Not connected yet: waiting for the mobile device", "#9aa0aa"),
    "found": ("Mobile device found: connecting...", "#e8a33d"),
    "linked": ("Bluetooth connection made: checking the code's key...", "#e8a33d"),
    "connected": ("Connected to the mobile device", "#7bc67b"),
    "problem": ("Not connected: looking again", "#e8a33d"),
    "closed": ("Not connected: the link is closed", "#9aa0aa"),
}
ENDED = {
    "done": "The mobile device ended the link.",
    "expired": "The code expired.",
    "idle": "Nothing arrived for a minute, so the link closed.",
    "bad proof": "A device tried to connect without having scanned this code. The link is closed.",
    "protocol error": "The link broke (a damaged message).",
    "closed here": "The link is closed.",
}


class PhoneLinkDialog(QDialog):
    """Show a QR code; an app on a mobile device that scans it sends metadata, which is shown here
    and, once accepted, becomes the image's own metadata. Nothing is saved before Apply.

    This computer's Bluetooth is checked first (check: a function that returns what is wrong with it,
    or None; default phone_link.bluetooth_problem, in a thread). If it cannot be used, no code is
    shown: the window says why. The line above the code says how far the connection is, and the
    list under it keeps every step with its time (they are also in recap's log)."""

    _state = Signal(str)
    _stage = Signal(str, str)
    _message = Signal(object, object)
    _closed = Signal(str)
    _checked = Signal(object)

    def __init__(self, ws: Workspace, shas: list[str], parent=None, receive=None, ttl: int = 300, check=None):
        super().__init__(parent)
        why = phone_link.unavailable() if receive is None else None
        if why:
            raise RecapError(why)
        if not shas:
            raise RecapError("Open an image first.")
        self.ws, self.shas, self._receive, self._ttl = ws, shas, receive, ttl
        # (a stand-in for the Bluetooth side needs no Bluetooth: tests)
        self._check = check if check is not None else (phone_link.bluetooth_problem if receive is None else None)
        self.stage = "checking"
        self.said: list[str] = []
        self.applied = False
        self.pending = None  # (Received, answer) waiting for Apply or Refuse
        names = [ws.image(s)["image"]["name"] for s in shas]
        self.target = names[0] + (f" and {len(names) - 1} more" if len(names) > 1 else "")
        self.setWindowTitle("recap: mobile device link (lablink)")
        self.resize(640, 640)
        lay = QVBoxLayout(self)
        self.head = QLabel(
            f"For <b>{self.target}</b>. Scan this code with the lablink app on a mobile device (a phone or a "
            "tablet), then scan a slide's label with it: what it sends is shown here first, and saved only on Apply."
        )
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.conn = QLabel()  # how far the connection is: grey, amber, green
        self.conn.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.conn.setToolTip("How far the connection to the mobile device has come")
        lay.addWidget(self.conn)
        self.code = QLabel()
        self.code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code.setToolTip("The link's one-time key. Anyone who can see this code can send to recap until it "
                             "expires, so show it only to the mobile device.")  # fmt: skip
        lay.addWidget(self.code)
        self.missing = QLabel()  # shown in place of the code when this computer's Bluetooth cannot be used
        self.missing.setWordWrap(True)
        self.missing.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.missing.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.missing.hide()
        lay.addWidget(self.missing)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.status)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Field", "From the mobile device", "Now", "What it means"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setToolTip("What the mobile device sent. Now: the image's value today (it is replaced on Apply).")
        self.table.hide()
        lay.addWidget(self.table, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.steps = QPlainTextEdit()
        self.steps.setReadOnly(True)
        self.steps.setMaximumHeight(110)
        self.steps.setToolTip("Every step of the link with its time: looking, found, connected, closed. The same "
                              "lines are in recap's log (Menu > Logs folder).")  # fmt: skip
        lay.addWidget(self.steps)
        row = QHBoxLayout()
        self.again = QPushButton("New code")
        self.again.setMinimumWidth(120)  # (it also reads "Check again")
        self.again.setToolTip("Check Bluetooth again, close this link and show a fresh code.")
        self.again.clicked.connect(self.restart)
        self.refuse_btn = QPushButton("Refuse")
        self.refuse_btn.setToolTip("Save nothing, and tell the mobile device so.")
        self.refuse_btn.clicked.connect(self.refuse)
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.setToolTip("Save these fields as the image's own metadata. No count changes.")
        self.apply_btn.clicked.connect(self.apply)
        close = QPushButton("Close")
        close.setToolTip("Close the link and this window.")
        close.clicked.connect(self.close)
        row.addWidget(self.again)
        row.addStretch()
        for b in (self.refuse_btn, self.apply_btn, close):
            row.addWidget(b)
        lay.addLayout(row)
        self._state.connect(self._on_state)
        self._stage.connect(self._on_stage)
        self._message.connect(self._on_message)
        self._closed.connect(self._on_closed)
        self._checked.connect(self._on_checked)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick)
        self.link = None
        self._text = ""
        self.restart()

    # ---- the link ----------------------------------------------------------------------------
    def restart(self) -> None:
        """Check this computer's Bluetooth (in a thread), then show a fresh code; or say what is missing."""
        self._drop()
        self._clear()
        if self._check is None:
            return self._on_checked(None)
        import threading

        self._show_stage("checking")
        self.code.clear()
        self.missing.hide()
        self.status.setText("")
        self.again.setEnabled(False)
        check = self._check
        threading.Thread(target=lambda: self._checked.emit(check()), name="recap-bluetooth-check", daemon=True).start()

    def _on_checked(self, problem) -> None:
        """Bluetooth was checked: the code (and the link) if it can be used, else the reason, and no code."""
        self.again.setEnabled(True)
        if problem:
            self._show_stage("none")
            self.head.hide()  # (there is no code to scan)
            self.code.hide()
            self.missing.setText(
                f"<b>{problem}</b><br><br>The mobile device link sends over Bluetooth Low Energy from the mobile "
                "device to this computer, so this computer needs working Bluetooth. No code is shown until it "
                "has. Metadata can still be typed in (Edit metadata...) or loaded from a file."
            )
            self.missing.show()
            self.again.setText("Check again")
            self._log(f"Bluetooth on this computer: {problem}")
            return
        self.missing.hide()
        self.head.show()
        self.code.show()
        self.again.setText("New code")
        if self._check is not None:
            self._log("Bluetooth on this computer: ready.")
        me = self.link = phone_link.Link(
            on_state=lambda t: self._state.emit(t),
            on_message=lambda r, a: self._message.emit(r, a),
            on_closed=lambda why: self._closed.emit(why) if self.link is me else None,
            ttl=self._ttl,
            receive=self._receive,
            on_stage=lambda kind, text: self._stage.emit(kind, text) if self.link is me else None,
        )
        pix = QPixmap()
        pix.loadFromData(self.link.qr_png())
        self.code.setPixmap(pix)
        self.code.setEnabled(True)
        self._text = "Waiting for the mobile device to scan the code..."
        self._show_stage("looking")
        self._tick()
        self.clock.start(1000)
        self.link.start()

    def _drop(self) -> None:
        if self.pending is not None:
            self.pending[1](False, "closed at the desktop")
            self.pending = None
        if self.link is not None:
            link, self.link = self.link, None
            link.stop()
            link.join(2.0)

    def _tick(self) -> None:
        if self.link is None:
            return
        left = max(0, self.link.expires - int(time.time()))
        self.status.setText(f"{self._text}  (code valid for {left // 60}:{left % 60:02d})")

    def _on_state(self, text: str) -> None:
        self._text = text
        self._tick()

    def _show_stage(self, kind: str) -> None:
        self.stage = kind
        text, colour = STAGES.get(kind, STAGES["looking"])
        dot = "\u25cf" if kind == "connected" else "\u25cb"
        self.conn.setText(f"<span style='color:{colour}; font-size:13pt'><b>{dot} {text}</b></span>")

    def _log(self, text: str) -> None:
        self.steps.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    def _on_stage(self, kind: str, text: str) -> None:
        """A step of the link: the line above the code, and the list of steps (a repeated
        "still looking" line is kept once)."""
        if kind != self.stage or kind != "looking":
            self._log(text)
        self._show_stage(kind)

    def _on_closed(self, why: str) -> None:
        self.clock.stop()
        self.code.setEnabled(False)
        if self.pending is not None:
            self.pending = None
            self._clear()
        text = ENDED.get(why, f"The link could not be used: {why}")
        self.status.setText(text + ("" if self.applied and why == "done" else "  New code: start again."))
        self._show_stage("closed")
        self._log(text)

    # ---- a message ---------------------------------------------------------------------------
    def _clear(self) -> None:
        self.table.setRowCount(0)
        self.table.hide()
        self.note.setText("")
        self.apply_btn.setEnabled(False)
        self.refuse_btn.setEnabled(False)

    def _on_message(self, received, answer) -> None:
        if self.pending is not None:  # (the link sends one at a time; an earlier one cannot be waiting)
            self.pending[1](False, "replaced by a newer message")
        self.pending = (received, answer)
        now = dict(self.ws.metadata([self.shas[0]]).get(self.shas[0], {}))
        self.table.setRowCount(0)
        for name, value in received.values.items():
            r = self.table.rowCount()
            self.table.insertRow(r)
            old = now.get(name)
            cells = (name, str(value), "" if old is None else str(old), received.docs.get(name, ""))
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if c == 2 and old is not None and old != value:
                    item.setToolTip(f"{text} (replaced by {value})")
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        self.table.show()
        parts = [p for p in (received.description, f"Sent by {received.sent_by}." if received.sent_by else "") if p]
        if received.problems:
            parts.append("Left out: " + "; ".join(received.problems) + ".")
        self.note.setText(" ".join(parts))
        self.apply_btn.setText(f"Apply to {self.target}")
        self.apply_btn.setEnabled(True)
        self.refuse_btn.setEnabled(True)
        self._on_state("The mobile device sent these fields. Apply or refuse them.")
        sender = f" from {received.sent_by}" if received.sent_by else ""
        self._log(f"Received {len(received.values)} field(s){sender}.")

    def apply(self) -> None:
        if self.pending is None:
            return
        received, answer = self.pending
        try:
            said = phone_link.apply(self.ws, self.shas, received.values)
        except (RecapError, ValueError, OSError) as e:
            self.note.setText(f"Not saved: {e}")
            return
        self.pending = None
        self.said += said
        self.applied = True
        answer(True, f"saved for {self.target}")
        self.apply_btn.setEnabled(False)
        self.refuse_btn.setEnabled(False)
        self.note.setText(f"Saved for {self.target}: " + ", ".join(f"{k} = {v}" for k, v in received.values.items())
                          + ". Every result stays up to date. Another scan replaces these.")  # fmt: skip
        self._on_state("Saved. The mobile device can send again, or close this window.")
        self._log(f"Saved for {self.target}.")

    def refuse(self) -> None:
        if self.pending is None:
            return
        self.pending[1](False, "refused at the desktop")
        self.pending = None
        self._clear()
        self._on_state("Refused; nothing was saved. The mobile device can send again.")
        self._log("Refused: nothing saved.")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.clock.stop()
        self._drop()
        super().closeEvent(event)

    def reject(self) -> None:  # (Esc)
        self.close()
