"""Notifications: toasts for what needs no answer, modals for what does.

    toast(text, kind)     a small note in the corner of the window it belongs to, gone by itself:
                          info (blue, 5 s), success (green, 5 s), warning (amber, 9 s), error (red,
                          stays until clicked). Clicking a toast dismisses it. Nothing is stolen
                          from the keyboard: work goes on.
    modal                 recap.gui.messages (question, warning, critical, ask): a dialog on its
                          own window, for a decision, or an error that stops what was asked.

Rule of thumb: if the person has to choose or cannot go on, a modal; else a toast. Every toast and
every message line is also kept, with its time and kind, in the session's history (the History
button), so one that went by can be read again.

kind_of(text) guesses the kind of the app's older one-line messages from how they start.
"""

from __future__ import annotations

import weakref

from qtpy.QtCore import QEvent, QObject, Qt, QTimer
from qtpy.QtWidgets import QLabel, QWidget

from recap.gui import common as C

KINDS = {  # kind: (background, text colour, seconds shown; 0 = until clicked)
    "info": ("#1f4e79", "#ffffff", 5),
    "success": ("#1e6b3a", "#ffffff", 5),
    "warning": ("#8a5a00", "#ffffff", 9),
    "error": ("#8b1e1e", "#ffffff", 0),
}
MAX_SHOWN = 4
_ERROR = ("not done", "not run", "not saved", "error", "failed", "run stopped", "could not", "cannot", "problem")
_WARNING = ("skipped", "out of date", "cancel", "first", "select ", "open a ", "open an ", "no image", "nothing")
_SUCCESS = ("saved", "done", "added", "removed", "run completed", "installed", "locked", "exported", "copied",
            "updated", "enabled", "rescanned")  # fmt: skip


def kind_of(text: str) -> str:
    """The kind of a one-line message, from its words (for messages written before kinds)."""
    t = text.strip().lower()
    if any(t.startswith(w) or f": {w}" in t[:60] for w in _ERROR):
        return "error"
    if any(w in t[:80] for w in _WARNING):
        return "warning"
    if any(t.startswith(w) or w in t[:40] for w in _SUCCESS):
        return "success"
    return "info"


class _Toast(QLabel):
    def __init__(self, host: Toaster, text: str, kind: str):
        super().__init__(text, host.window)
        bg, fg, seconds = KINDS[kind]
        self.host, self.kind = host, kind
        self.setObjectName("recap-toast")
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 6px; padding: 8px 12px;")
        self.setToolTip("Click to dismiss. Earlier messages: the History button.")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{kind}: {text}")
        if seconds:
            QTimer.singleShot(seconds * 1000, self.dismiss)

    def mousePressEvent(self, event):  # noqa: N802 (Qt name)
        self.dismiss()

    def dismiss(self) -> None:
        self.host.remove(self)


class Toaster(QObject):
    """The toasts of one window: stacked in its bottom right corner, newest at the bottom."""

    WIDTH, MARGIN, GAP = 360, 16, 8

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.window = window
        self.toasts: list[_Toast] = []
        window.installEventFilter(self)

    def show(self, text: str, kind: str = "info") -> _Toast:
        kind = kind if kind in KINDS else "info"
        for t in list(self.toasts):  # the same note again replaces the earlier one
            if t.text() == text:
                self.remove(t)
        toast = _Toast(self, text, kind)
        self.toasts.append(toast)
        while len(self.toasts) > MAX_SHOWN:  # the oldest that is not an error goes first
            old = next((t for t in self.toasts if t.kind != "error"), self.toasts[0])
            self.remove(old)
        self.place()
        toast.show()
        toast.raise_()
        return toast

    def remove(self, toast: _Toast) -> None:
        if toast in self.toasts:
            self.toasts.remove(toast)
            toast.hide()
            toast.deleteLater()
            self.place()

    def place(self) -> None:
        w = min(self.WIDTH, max(self.window.width() - 2 * self.MARGIN, 120))
        y = self.window.height() - self.MARGIN
        for t in reversed(self.toasts):
            t.setFixedWidth(w)
            t.adjustSize()
            y -= t.height()
            t.move(self.MARGIN, y)  # bottom left: the bottom right is where a page's submitting button is
            y -= self.GAP

    def eventFilter(self, obj, event):  # noqa: N802 (Qt name)
        if obj is self.window and event.type() == QEvent.Type.Resize and self.toasts:
            self.place()
        return False


_TOASTERS: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_MAIN: list = []  # (a weak reference to) the main window, for toasts with no window of their own


def set_main_window(window: QWidget) -> None:
    _MAIN[:] = [weakref.ref(window)]


def toaster(window: QWidget) -> Toaster:
    if window not in _TOASTERS:
        _TOASTERS[window] = Toaster(window)
    return _TOASTERS[window]


def toast(text: str, kind: str | None = None, parent: QWidget | None = None) -> None:
    """Show a toast on parent's window (default: the main window) and keep it in the history.
    kind: info, success, warning or error (default: guessed from the text). Without a window (the
    command line, tests) it is only kept."""
    if not text:
        return
    kind = kind or kind_of(text)
    C.STATE.remember(text, kind)
    window = parent.window() if parent is not None else (_MAIN[0]() if _MAIN else None)
    if window is not None and window.isVisible():
        toaster(window).show(text, kind)
