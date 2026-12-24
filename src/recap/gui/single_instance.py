"""One running recap app per user.

A lock file decides who runs: the first app holds it until it exits; Qt clears it automatically if
that app crashed (it checks whether the process in the lock still exists). The running app also
listens on a local socket (a named pipe on Windows), so a second launch, e.g. a double-click on the
desktop icon, can reach it: to ask it to come to the front, or (when the person says so) to close,
so that the new one takes its place. An app that does not answer is ended by its process id.

Only QtCore is used: this works before napari (slow to import) is loaded.
"""

from __future__ import annotations

import getpass
import hashlib
from collections.abc import Callable
from pathlib import Path

from qtpy.QtCore import QDir, QLockFile
from qtpy.QtNetwork import QLocalServer, QLocalSocket

ACTIVATE = b"activate"
QUIT = b"quit"  # the person asked a second launch to take over: close as you would on your own


def default_key() -> str:
    """Per-user name for the lock and socket (safe characters only)."""
    user = hashlib.sha1(getpass.getuser().encode()).hexdigest()[:10]
    return f"recap-gui-{user}"


class SingleInstance:
    def __init__(self, key: str | None = None, on_activate: Callable[[], None] | None = None,
                 on_quit: Callable[[], None] | None = None):  # fmt: skip
        self.key = key or default_key()
        self.on_activate = on_activate
        self.on_quit = on_quit
        self._lock = QLockFile(str(Path(QDir.tempPath()) / f"{self.key}.lock"))
        self._lock.setStaleLockTime(0)  # never "stale" by age: the app may run for days
        self._server: QLocalServer | None = None

    def acquire(self, notify: bool = True, wait_ms: int = 200) -> bool:
        """True: this process is the app. False: one is already running (with notify, it was asked
        to come forward).

        Needs no Qt application. Call listen() once one exists, so later launches can reach this one."""
        if not self._lock.tryLock(wait_ms):
            if notify:
                self._notify_running()
            return False
        return True

    def running_pid(self) -> int | None:
        """The process id of the app that holds the lock, or None (nobody, or it cannot be read)."""
        try:
            ok, pid, _host, _app = self._lock.getLockInfo()
        except (TypeError, ValueError, AttributeError):
            return None
        return int(pid) if ok and pid else None

    def bring_forward(self) -> None:
        """Ask the running app to come to the front."""
        self._notify_running()

    def ask_to_quit(self) -> bool:
        """Ask the running app to close (it keeps unsaved corrections as a draft first). True if it
        heard the request."""
        return self._notify_running(QUIT)

    def listen(self) -> None:
        """Accept "come to the front" requests from later launches (needs a running Qt application)."""
        QLocalServer.removeServer(self.key)  # socket left behind by a crashed app (Linux/macOS)
        self._server = QLocalServer()
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._handle_connection)
        self._server.listen(self.key)  # if this fails the app still runs; only activation is lost

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        self._lock.unlock()

    def _notify_running(self, message: bytes = ACTIVATE) -> bool:
        sock = QLocalSocket()
        sock.connectToServer(self.key)
        if not sock.waitForConnected(1000):
            return False
        sock.write(message)
        sock.flush()
        sock.waitForBytesWritten(1000)
        # let the running app read it before hanging up (Windows named pipes drop unread data)
        heard = sock.waitForDisconnected(1000)
        sock.disconnectFromServer()
        return bool(heard)

    def _handle_connection(self) -> None:
        """New connection: read it when its data arrives (asynchronously; blocking reads here lose
        the message on Windows)."""
        while self._server is not None and self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            conn.readyRead.connect(lambda c=conn: self._read(c))
            if conn.bytesAvailable():
                self._read(conn)

    def _read(self, conn) -> None:
        data = conn.readAll().data()
        conn.disconnectFromServer()  # tells the second launch it was heard
        if QUIT in data and self.on_quit:
            self.on_quit()
        elif ACTIVATE in data and self.on_activate:
            self.on_activate()


def end_process(pid: int) -> bool:
    """End a process and what it started, by its id (an app that no longer answers). True if the
    request could be made."""
    import os
    import subprocess
    import sys

    try:
        if sys.platform == "win32":
            done = subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=20,
                                  creationflags=0x08000000)  # noqa: S603, S607  # fmt: skip
            return done.returncode == 0
        import signal

        # (not SIGTERM: an app that hangs, or is stopped, never gets to act on it. It was asked to
        # close first and did not answer.)
        os.kill(int(pid), signal.SIGKILL)
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
