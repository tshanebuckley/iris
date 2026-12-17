"""Metadata from a phone: the QR code to scan, what the phone sent, and the decision to apply it."""

from __future__ import annotations

import time

from qtpy.QtCore import Qt, QTimer, Signal
from qtpy.QtGui import QPixmap
from qtpy.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout

from recap import phone_link
from recap.errors import RecapError
from recap.workspace import Workspace

ENDED = {
    "done": "The phone ended the link.",
    "expired": "The code expired.",
    "idle": "Nothing arrived for a minute, so the link closed.",
    "bad proof": "A device tried to connect without having scanned this code. The link is closed.",
    "protocol error": "The link broke (a damaged message).",
    "closed here": "The link is closed.",
}


class PhoneLinkDialog(QDialog):
    """Show a QR code; a phone app that scans it sends metadata, which is shown here and, once
    accepted, becomes the selected images' own metadata. Nothing is saved before Apply."""

    _state = Signal(str)
    _message = Signal(object, object)
    _closed = Signal(str)

    def __init__(self, ws: Workspace, shas: list[str], parent=None, receive=None, ttl: int = 300):
        super().__init__(parent)
        why = phone_link.unavailable() if receive is None else None
        if why:
            raise RecapError(why)
        if not shas:
            raise RecapError("Select images in the table first.")
        self.ws, self.shas, self._receive, self._ttl = ws, shas, receive, ttl
        self.said: list[str] = []
        self.applied = False
        self.pending = None  # (Received, answer) waiting for Apply or Refuse
        names = [ws.image(s)["image"]["name"] for s in shas]
        self.target = names[0] + (f" and {len(names) - 1} more" if len(names) > 1 else "")
        self.setWindowTitle("recap: phone link (lablink)")
        self.resize(640, 560)
        lay = QVBoxLayout(self)
        head = QLabel(f"For <b>{self.target}</b>. Scan this code with the lablink phone app, then scan a slide's label "
                      "with the phone: what it sends is shown here first, and saved only on Apply.")  # fmt: skip
        head.setWordWrap(True)
        lay.addWidget(head)
        self.code = QLabel()
        self.code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code.setToolTip("The link's one-time key. Anyone who can see this code can send to recap until it "
                             "expires, so show it only to the phone.")  # fmt: skip
        lay.addWidget(self.code)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.status)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Field", "From the phone", "Now", "What it means"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setToolTip("What the phone sent. Now: the first image's value today (it is replaced on Apply).")
        self.table.hide()
        lay.addWidget(self.table, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        row = QHBoxLayout()
        self.again = QPushButton("New code")
        self.again.setToolTip("Close this link and show a fresh code.")
        self.again.clicked.connect(self.restart)
        self.refuse_btn = QPushButton("Refuse")
        self.refuse_btn.setToolTip("Save nothing, and tell the phone so.")
        self.refuse_btn.clicked.connect(self.refuse)
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.setToolTip("Save these fields as the selected images' own metadata. No count changes.")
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
        self._message.connect(self._on_message)
        self._closed.connect(self._on_closed)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick)
        self.link = None
        self._text = ""
        self.restart()

    # ---- the link ----------------------------------------------------------------------------
    def restart(self) -> None:
        self._drop()
        self._clear()
        me = self.link = phone_link.Link(
            on_state=lambda t: self._state.emit(t),
            on_message=lambda r, a: self._message.emit(r, a),
            on_closed=lambda why: self._closed.emit(why) if self.link is me else None,
            ttl=self._ttl,
            receive=self._receive,
        )
        pix = QPixmap()
        pix.loadFromData(self.link.qr_png())
        self.code.setPixmap(pix)
        self.code.setEnabled(True)
        self._text = "Waiting for the phone to scan the code..."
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

    def _on_closed(self, why: str) -> None:
        self.clock.stop()
        self.code.setEnabled(False)
        if self.pending is not None:
            self.pending = None
            self._clear()
        text = ENDED.get(why, f"The link could not be used: {why}")
        self.status.setText(text + ("" if self.applied and why == "done" else "  New code: start again."))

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
        self._on_state("The phone sent these fields. Apply or refuse them.")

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
        self._on_state("Saved. The phone can send again, or close this window.")

    def refuse(self) -> None:
        if self.pending is None:
            return
        self.pending[1](False, "refused at the desktop")
        self.pending = None
        self._clear()
        self._on_state("Refused; nothing was saved. The phone can send again.")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.clock.stop()
        self._drop()
        super().closeEvent(event)

    def reject(self) -> None:  # (Esc)
        self.close()
