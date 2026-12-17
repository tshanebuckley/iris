"""Notifications: toasts for what needs no answer (kept in the history), and the notebook's window
and server closing with recap."""

import subprocess
import sys

from qtpy import QtWidgets

from recap import notebook
from recap.gui import common, notify


def test_the_kind_of_a_message_is_guessed_from_its_words():
    assert notify.kind_of("Not done: no module named x") == "error"
    assert notify.kind_of("Run stopped: disk full") == "error"
    assert notify.kind_of("Select images first.") == "warning"
    assert notify.kind_of("Saved for 3 image(s). See the Results notebook.") == "success"
    assert notify.kind_of("Running recap on 6 image(s)...") == "info"


def test_toasts_stack_in_their_window_and_are_kept_in_the_history(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(common, "STATE", common.SharedState())
    win = QtWidgets.QWidget()
    win.resize(800, 600)
    win.show()
    notify.set_main_window(win)
    for i in range(6):
        notify.toast(f"Saved image {i}.")
    notify.toast("Not done: it failed")
    host = notify.toaster(win)
    assert len(host.toasts) == notify.MAX_SHOWN and host.toasts[-1].kind == "error"
    bottoms = [t.y() + t.height() for t in host.toasts]
    assert (
        bottoms == sorted(bottoms) and bottoms[-1] <= win.height() and host.toasts[-1].x() < 40
    )  # (bottom left: clear of a page's button)
    host.toasts[-1].dismiss()  # (a click)
    assert all(t.kind == "success" for t in host.toasts)
    notify.toast("Saved image 5.")  # the same note again: shown once
    assert [t.text() for t in host.toasts].count("Saved image 5.") == 1
    assert [(text, kind) for _, text, kind in common.STATE.history][-2] == ("Not done: it failed", "error")
    assert len(common.STATE.history) == 8
    win.hide()
    notify.toast("Rescanned.")  # no visible window: only kept
    assert common.STATE.history[-1][1] == "Rescanned." and len(host.toasts) == notify.MAX_SHOWN - 1
    app.processEvents()


def test_closing_recap_closes_the_notebook_window_and_its_server_with_their_children(tmp_path, monkeypatch):
    child_pid = tmp_path / "child.pid"
    code = (
        "import subprocess, sys, time, pathlib\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"pathlib.Path({str(child_pid)!r}).write_text(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    server = notebook._popen([sys.executable, "-c", code])  # (as marimo: a server with a kernel process)
    window = notebook._popen([sys.executable, "-c", "import time; time.sleep(60)"])  # (as the browser window)
    notebook._OPEN[("ws", "analysis", False)] = (server, "http://127.0.0.1:1/")
    notebook._WINDOWS.append(window)
    for _ in range(100):
        if child_pid.is_file() and child_pid.read_text():
            break
        subprocess.run([sys.executable, "-c", "import time; time.sleep(0.05)"], check=False)
    notebook.stop_all()
    assert server.wait(10) is not None and window.wait(10) is not None
    assert not notebook._OPEN and not notebook._WINDOWS
    import os
    import time

    pid = int(child_pid.read_text())
    for _ in range(50):  # the kernel went with its server
        try:
            os.kill(pid, 0) if sys.platform != "win32" else None
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        if sys.platform != "win32":
            raise AssertionError("the server's child process is still running")
    # the window is recap's own browser process (its own profile), so it can be closed
    monkeypatch.setattr(notebook.Path, "is_file", lambda self: True)
    monkeypatch.setattr(notebook.shutil, "which", lambda name: "/usr/bin/chromium")
    argv = notebook.app_window_command("http://127.0.0.1:1/")
    assert any(a.startswith("--user-data-dir=") for a in argv) and "--app=http://127.0.0.1:1/" in argv
