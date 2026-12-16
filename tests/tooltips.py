"""Which controls of a window have no tooltip (tests/test_tooltips.py)."""

from qtpy.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QComboBox,
    QDialogButtonBox,
    QLineEdit,
    QMenu,
    QTabBar,
    QWidget,
)

CONTROLS = (QAbstractButton, QComboBox, QAbstractSpinBox, QLineEdit)


def _inside(w: QWidget, kinds) -> bool:
    p = w.parentWidget()
    while p is not None:
        if isinstance(p, kinds):
            return True
        p = p.parentWidget()
    return False


def _name(w: QWidget) -> str:
    from qtpy.QtWidgets import QFormLayout

    text = getattr(w, "text", lambda: "")() if not isinstance(w, QComboBox | QAbstractSpinBox) else ""
    if not text and isinstance(w, QLineEdit):
        text = w.placeholderText()
    if not text and isinstance(w, QComboBox) and w.count():
        text = w.itemText(0) + ", ..."
    row = ""
    p = w.parentWidget()
    if p is not None and isinstance(p.layout(), QFormLayout):
        lab = p.layout().labelForField(w)
        row = f" (row {lab.text()!r})" if lab is not None else ""
    owner = type(p).__name__ if p is not None else "?"
    return f"{type(w).__name__} {text!r}{row} in {owner} of {type(w.window()).__name__}"


def missing(root: QWidget) -> list[str]:
    """Controls under root on which a person would see no tooltip (after recap.gui.tips filled in
    its own): buttons, checkboxes, comboboxes, number and text fields, menu entries and tabs. A
    control inside a row or box that has a tooltip shows that one. Not counted: the inner parts of
    a combobox or number field, napari's own widgets, and a dialog's standard OK / Cancel buttons."""
    from recap.gui import tips

    tips.apply(root)
    out = []
    for w in root.findChildren(QWidget):
        if not isinstance(w, CONTROLS) or type(w).__module__.startswith("napari"):
            continue
        if w.objectName().startswith("qt_") or _inside(w, (QComboBox, QAbstractSpinBox, QDialogButtonBox, QTabBar)):
            continue
        if not tips.effective(w).strip():
            out.append(_name(w))
    for menu in root.findChildren(QMenu):
        for a in menu.actions():
            plain = a.text().replace("&", "")
            if not a.isSeparator() and not a.menu() and not (a.toolTip().strip() and a.toolTip() != plain):
                out.append(f"menu entry {a.text()!r}")
    for bar in root.findChildren(QTabBar):
        out += [f"tab {bar.tabText(i)!r}" for i in range(bar.count()) if not bar.tabToolTip(i).strip()]
    return sorted(set(out))
