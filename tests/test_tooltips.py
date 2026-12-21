"""Every control says what it does: no button, field, menu entry or tab of the app's windows without
a tooltip (tests/tooltips.py finds them)."""

from test_window import _open, win  # noqa: F401  (the main window on a synthetic workspace)
from tooltips import missing


def test_every_control_of_the_main_window_has_a_tooltip(win):  # noqa: F811
    w = win
    _open(w, "img1.tif")
    for i in range(w.tabs.count()):
        w.tabs.setCurrentIndex(i)
    assert missing(w) == [], "\n".join(missing(w))


def test_every_control_of_the_other_windows_has_a_tooltip(win):  # noqa: F811
    from recap.gui import dialogs

    w = win
    sha = _open(w, "img1.tif")
    from recap.gui import common

    found = {}
    for name, make in (
        ("modules", w.show_modules),
        ("training", w.show_jobs),
        ("connect", w.show_connect),
        ("channels", lambda: dialogs.ChannelsDialog(common.STATE.workspace, [sha], w)),
        ("metadata", lambda: dialogs.MetadataDialog(common.STATE.workspace, [sha], w)),
        ("metadata table", lambda: dialogs.MetadataGrid(common.STATE.workspace, None, w)),
        ("home", w.show_home),
        ("method", w.show_method),
        ("analysis", lambda: w.show_analysis("quantify", "icp8_signal")),
        ("compare", lambda: w.show_compare([sha, _open(w, "img2.tif")])),
    ):
        d = make()
        if d is not None and missing(d):
            found[name] = missing(d)
    assert found == {}, "\n".join(f"{k}: {x}" for k, v in found.items() for x in v)
    # the same images compared again: the window that shows them comes forward, no second one
    both = w.tray.shas()[:2]
    first = w.show_compare(both)
    assert w.show_compare(both) is first and w.show_compare(both[::-1]) is not first


def test_a_tables_corner_button_has_a_tooltip_too():
    """The button in a table's top-left corner (it selects everything): Qt makes it, so it has no text
    to look a tooltip up by, and on a Mac it counts as a control of the window."""
    from qtpy import QtWidgets

    from recap.gui import tips

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    box = QtWidgets.QWidget()
    box.app = app
    table = QtWidgets.QTableWidget(2, 2, box)
    corner = [
        b for b in table.findChildren(QtWidgets.QAbstractButton) if b.metaObject().className() == "QTableCornerButton"
    ]
    assert len(corner) == 1 and not corner[0].toolTip()
    tips.apply(box)
    assert corner[0].toolTip() == "Select every cell of the table" and missing(box) == []
