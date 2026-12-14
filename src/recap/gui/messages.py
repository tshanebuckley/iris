"""Every question, message and dialog the app shows goes through here, so they all behave alike.

- **They block only their own window.** A dialog is *window-modal*: it greys out the window it
  belongs to (and that window's parents), never the others. (Qt's default for `exec()` is
  application-modal: a box that ended up behind another window, or on another screen, left every
  recap window greyed out and unclickable, with nothing to show why.)
- **They come to the front** of their window when they open.
- **Same words and button order**: the title is always "recap" or "recap: <what>"; the questions
  are Yes / No with the safe answer as the default where something is deleted or replaced.

The functions have the signatures of QMessageBox's static functions, so a call site reads the
same; tests replace them with `monkeypatch.setattr(messages, "question", ...)`.
"""

from __future__ import annotations

import logging

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

log = logging.getLogger(__name__)

SB = QMessageBox.StandardButton


def owner(widget: QWidget | None) -> QWidget | None:
    """The window a dialog should belong to: the widget's window, else the active window."""
    if widget is not None:
        return widget.window()
    return QApplication.activeWindow()


def run(d: QDialog) -> int:
    """d.exec(), blocking only d's own window, and in front of it. Returns exec()'s result."""
    if d.parentWidget() is not None and not d.isVisible():
        d.setWindowModality(Qt.WindowModality.WindowModal)
    d.raise_()
    d.activateWindow()
    return d.exec()


def show(d: QWidget) -> QWidget:
    """Show a window that does not block anything (or bring it back to the front)."""
    if d.isMinimized():
        d.showNormal()
    d.show()
    d.raise_()
    d.activateWindow()
    return d


def _box(icon, parent, title: str, text: str, buttons, default) -> SB:
    box = QMessageBox(icon, title, text, buttons, owner(parent))
    if default != SB.NoButton:
        box.setDefaultButton(default)
    return SB(run(box))


def question(parent, title: str, text: str, buttons=SB.Yes | SB.No, default=SB.NoButton) -> SB:
    return _box(QMessageBox.Icon.Question, parent, title, text, buttons, default)


def information(parent, title: str, text: str, buttons=SB.Ok, default=SB.NoButton) -> SB:
    return _box(QMessageBox.Icon.Information, parent, title, text, buttons, default)


def warning(parent, title: str, text: str, buttons=SB.Ok, default=SB.NoButton) -> SB:
    return _box(QMessageBox.Icon.Warning, parent, title, text, buttons, default)


def critical(parent, title: str, text: str, buttons=SB.Ok, default=SB.NoButton) -> SB:
    return _box(QMessageBox.Icon.Critical, parent, title, text, buttons, default)


def ask(parent, text: str, title: str = "recap") -> bool:
    """A yes/no question; True for Yes."""
    return question(parent, title, text) == SB.Yes


def blocking_dialog() -> QWidget | None:
    """The modal dialog that is open now, if any (what greys the other windows out)."""
    return QApplication.activeModalWidget()


def bring_blocking_dialog_forward() -> QWidget | None:
    """If a dialog is waiting for an answer, show it in front (and log which), so a window that
    looks greyed out for no reason shows why."""
    d = blocking_dialog()
    if d is not None:
        log.info("a dialog is waiting for an answer: %r", d.windowTitle())
        show(d)
    return d
