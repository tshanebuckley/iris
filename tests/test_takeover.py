"""Starting recap while it is running: the person is asked whether the running one should close
for the new one (recap.gui.app.take_over), or to cancel. A running app that hears the request
closes as on its own; one that does not answer is ended by its process id."""

import os
import subprocess
import sys
import time

import pytest

pytest.importorskip("qtpy.QtNetwork")
pytest.importorskip("napari")

RUNNING = """
import sys
from qtpy.QtCore import QCoreApplication, QTimer
from recap.gui.single_instance import SingleInstance
app = QCoreApplication([])
g = SingleInstance({key!r}, on_quit=app.quit)
assert g.acquire(notify=False)
if {listens}:
    g.listen()
print("up", flush=True)
QTimer.singleShot(60000, app.quit)
app.exec()
g.release()
sys.exit(7 if {listens} else 0)
"""


def _running(key: str, listens: bool):
    p = subprocess.Popen([sys.executable, "-c", RUNNING.format(key=key, listens=listens)], stdout=subprocess.PIPE)
    assert p.stdout.readline().strip() == b"up"
    return p


@pytest.fixture
def guard(tmp_path, monkeypatch):
    from recap.gui.single_instance import SingleInstance

    monkeypatch.setenv("RECAP_CONFIG_DIR", str(tmp_path / "settings"))
    g = SingleInstance(f"recap-takeover-{os.getpid()}-{time.monotonic_ns()}")
    yield g
    g.release()


def test_cancel_leaves_the_running_app_alone(guard):
    from recap.gui.app import take_over

    other = _running(guard.key, listens=True)
    try:
        asked = []
        assert not guard.acquire(notify=False) and guard.running_pid() == other.pid
        assert take_over(guard, ask=lambda text: asked.append(text) or False) is False
        assert "recap is already running" in asked[0] and "kept as a draft" in asked[0]
        assert other.poll() is None and not guard.acquire(notify=False)  # (still running, still the app)
    finally:
        other.kill()
        other.wait(10)


def test_the_running_app_closes_when_asked_and_this_one_takes_its_place(guard):
    from recap.gui.app import take_over

    other = _running(guard.key, listens=True)
    try:
        assert not guard.acquire(notify=False)
        assert take_over(guard, ask=lambda text: True) is True  # (this process holds the lock now)
        assert other.wait(15) == 7  # it closed by itself, as on the person's own request
    finally:
        if other.poll() is None:
            other.kill()


def test_an_app_that_does_not_answer_is_ended(guard):
    from recap.gui.app import take_over

    other = _running(guard.key, listens=False)  # (holds the lock, hears nothing: as a hung app)
    try:
        if sys.platform != "win32":  # (really hung: a stopped process acts on no polite request)
            import signal

            os.kill(other.pid, signal.SIGSTOP)
        assert not guard.acquire(notify=False)
        assert take_over(guard, ask=lambda text: True, wait_ms=1500) is True
        assert other.wait(15) != 0  # ended by its process id
    finally:
        if other.poll() is None:
            other.kill()


def test_closing_for_another_keeps_a_draft_first(monkeypatch):
    from recap import notebook
    from recap.gui import app as gui_app

    done = []

    class Outlines:
        def unsaved(self):
            return True

        def save(self, approve=True):
            done.append(("draft", approve))

    class Win:
        outlines = Outlines()

    class App:
        def quit(self):
            done.append("quit")

    monkeypatch.setattr(notebook, "stop_all", lambda: done.append("notebooks"))
    gui_app.close_for_another(Win(), App())
    assert done == [("draft", False), "notebooks", "quit"]
