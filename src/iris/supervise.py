"""The process that watches IRIS's app: it starts the app, waits, and when the app ends without
saying goodbye (a crash) records what is known and starts it again, once.

    iris gui            this process: it starts the app as a process of its own and stays, idle,
                         until the app ends
    the app              the same command with IRIS_APP=1 (iris.gui.app.run)

Why a second process: an app that crashes cannot write down that it crashed. The watcher can: it
knows how the app ended (its exit code, or the signal that ended it), keeps what the app and the
libraries under it printed last (stderr: where Qt, OpenGL and TensorFlow complain), and writes both
into the log file of that start, which the app's own messages and faulthandler's trace are in
already (iris.logs). It then opens the app again with a notice that says what happened and where
the log is.

A clean end leaves a marker (ended()): the app closed by the person, a second copy that only
brought the first one forward, a computer without OpenGL (said in a window of its own). Anything
else is a crash. The app is started again once; not when it crashed within its first 20 seconds
(it would crash again) and not more than twice in ten minutes.

IRIS_NO_SUPERVISOR=1: `iris gui` is the app itself, as before 7.0 (the tests; debugging).
No Qt here.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger(__name__)

APP_ENV = "IRIS_APP"  # set for the app's own process
MARKER_ENV = "IRIS_END_MARKER"  # the file the app makes when it ends as it should
CRASH_ENV = "IRIS_AFTER_CRASH"  # set for an app started again after a crash: the crash's record (JSON file)
TOO_SOON_S = 20.0
WINDOW_S, MOST = 600.0, 2
TAIL_LINES = 60


def wanted() -> bool:
    """Whether `iris gui` should watch the app (else it is the app itself)."""
    return os.environ.get(APP_ENV) != "1" and os.environ.get("IRIS_NO_SUPERVISOR", "") not in ("1", "true", "yes")


def ended() -> None:
    """The app says goodbye: it is ending as it should (called just before it exits)."""
    marker = os.environ.get(MARKER_ENV)
    if marker:
        try:
            Path(marker).write_text(dt.datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
        except OSError:
            pass


def crash_record() -> dict | None:
    """In an app started again after a crash: what the watcher recorded ({"at", "how", "log",
    "last_lines"}), once (the next call gives None)."""
    path = os.environ.pop(CRASH_ENV, None)
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def how_it_ended(code: int) -> str:
    """An exit code in words: a signal's name on Linux and Mac, Windows' own codes for the usual crashes."""
    if code < 0:
        import signal

        try:
            return f"ended by {signal.Signals(-code).name} (a crash below Python)"
        except ValueError:
            return f"ended by signal {-code}"
    known = {
        0xC0000005: "an access violation (a crash below Python)",
        0xC0000409: "a stack buffer overrun or abort (a crash below Python)",
        0xC00000FD: "a stack overflow",
        0xC0000374: "heap corruption (a crash below Python)",
        0xC000013A: "closed from outside (Ctrl+C or the console window)",
        0x40010004: "ended by the system (sign-out or shutdown)",
    }
    unsigned = code & 0xFFFFFFFF
    if unsigned in known:
        return f"exit code 0x{unsigned:08X}: {known[unsigned]}"
    return f"exit code {code}" + (" (ended without closing as it should)" if code == 0 else "")


def _tail(path: Path, lines: int = TAIL_LINES) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [ln for ln in text.splitlines() if ln.strip()][-lines:]


def app_command(path: Path | None) -> list[str]:
    argv = [sys.executable, "-P", "-X", "faulthandler", "-m", "iris", "gui"]  # (-P: see iris.desktop.OWN)
    if path is not None:
        argv.append(str(Path(path).resolve()))
    return argv + ["--foreground"]


def watch(path: Path | None = None, start=None, clock=time.monotonic) -> int:
    """Start the app and stay until it ends; record a crash and start it again (see the module's
    text). Returns the app's last exit code. start(argv, env, stderr_file) -> a process with wait()
    (the tests give their own)."""
    from iris import logs

    session = logs.current_file()
    folder = session.parent if session else logs.log_dir()
    stem = session.stem if session else f"iris-gui-{os.getpid()}"
    marker = folder / f"{stem}.ended"
    errors = folder / f"{stem}.stderr.txt"
    record = folder / "last_crash.json"
    start = start or _start
    crashes: list[float] = []
    env = {**os.environ, APP_ENV: "1", MARKER_ENV: str(marker)}
    env.pop(CRASH_ENV, None)
    while True:
        marker.unlink(missing_ok=True)
        began = clock()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with open(errors, "ab") as err:
                proc = start(app_command(path), env, err)
                code = proc.wait()
        except OSError as e:
            log.critical("the app could not be started: %s", e)
            return 1
        lived = clock() - began
        if marker.exists():  # (it said goodbye)
            marker.unlink(missing_ok=True)
            if errors.exists() and not errors.stat().st_size:
                errors.unlink(missing_ok=True)
            log.info("the app closed (exit code %s) after %.0f s", code, lived)
            return code
        how = how_it_ended(code)
        last = _tail(errors)
        log.critical(
            "the app ended without closing as it should, after %.0f s: %s. The last lines it printed:\n%s",
            lived, how, "\n".join(last) or "(nothing)",
        )  # fmt: skip
        crashes = [t for t in crashes if began - t < WINDOW_S] + [began]
        if lived < TOO_SOON_S or len(crashes) > MOST:
            why = "it ended within its first seconds" if lived < TOO_SOON_S else "it crashed several times in a row"
            log.critical("the app is not started again: %s. Start IRIS yourself; this log says what happened.", why)
            return code or 1
        try:
            record.write_text(json.dumps({
                "at": dt.datetime.now().isoformat(timespec="seconds"), "how": how, "lived_s": round(lived),
                "log": str(session) if session else None, "last_lines": last[-15:],
            }, indent=1), encoding="utf-8")  # fmt: skip
            env[CRASH_ENV] = str(record)
        except OSError:
            env.pop(CRASH_ENV, None)
        log.info("starting the app again")


class _Watched:
    """The app's process, with what it prints on stderr copied both to the file the watcher keeps
    and to the watcher's own stderr (a terminal the app was started from still shows its messages)."""

    def __init__(self, proc: subprocess.Popen, err):
        import threading

        self.proc = proc
        self._pump = threading.Thread(target=self._copy, args=(err,), name="iris-app-stderr", daemon=True)
        self._pump.start()

    def _copy(self, err) -> None:
        out = getattr(sys.stderr, "buffer", None)
        for line in iter(self.proc.stderr.readline, b""):
            try:
                err.write(line)
                err.flush()
                if out is not None:
                    out.write(line)
                    out.flush()
            except (OSError, ValueError):
                pass  # (the terminal is gone, or the file closed: the app goes on)

    def wait(self) -> int:
        code = self.proc.wait()
        self._pump.join(timeout=5)
        return code


def _start(argv: list[str], env: dict, err):
    # (Windows: the watcher has no console window, and the app must not open one of its own)
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, close_fds=True, creationflags=flags)  # noqa: S603  # fmt: skip
    return _Watched(proc, err)
