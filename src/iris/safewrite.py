"""Writing a small file that another program reads at the same time (the app looks at an image's
agent, regions, lock and plan files once a second; the assistant's process and a terminal's write
them): the new content is written beside the file and put in its place in one step, so a reader
sees the old file or the new one, never half of one.

On Windows putting it in place fails while another program has the file open, which a reader does
for an instant every time it looks. That is tried again for up to a second. If it still fails the
error is raised: before, the new content was dropped without a word after a quarter of a second
(an answer or a hand-over that never arrived), or the write failed half the time with a file name
two programs shared."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

TRIES = 20
PAUSE_S = 0.05
REFUSED_S = 2.0  # Windows: how long a marker may be refused before the folder counts as read-only


def write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")  # (this program's own: two never write one)
    tmp.write_text(text, encoding="utf-8")
    try:
        for i in range(TRIES):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if i == TRIES - 1:
                    raise
                time.sleep(PAUSE_S)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def write_json(path: Path, data: Any, **kwargs: Any) -> None:
    write_text(path, json.dumps(data, **kwargs))


def read_json(path: Path) -> Any:
    """The file's content, or None when there is none or it cannot be read as JSON. On Windows a
    file that is being put in place this instant cannot be opened: looked at again a few times."""
    for i in range(4):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except PermissionError:
            if i == 3:
                return None
            time.sleep(PAUSE_S)
        except (OSError, ValueError):
            return None
    return None


_inside: dict[str, list] = {}  # marker -> [a lock for this process's threads, how deep this thread is in]
_inside_guard = threading.Lock()
_read_only: set[Path] = set()  # folders that refused a marker for REFUSED_S


@contextlib.contextmanager
def one_at_a_time(marker: Path, wait_s: float = 60.0, stale_s: float = 180.0):
    """Something only one process should do at a time (bring a workspace's files up to date after
    IRIS was updated: the app and the assistant's connection often start in the same moment; read
    a file, change it and write it back). A marker file made in one step; another process waits
    until it is gone (at most wait_s; a marker older than stale_s was left by a process that
    died), then looks at things again. Inside itself (the same thread asks again for the same
    marker) it is one hold; another thread of this process waits its turn."""
    marker = Path(marker)
    with _inside_guard:
        mine_here = _inside.setdefault(str(marker), [threading.RLock(), 0])
    with mine_here[0]:
        mine_here[1] += 1
        try:
            if mine_here[1] > 1:
                yield
                return
            with _marked(marker, wait_s, stale_s):
                yield
        finally:
            mine_here[1] -= 1


@contextlib.contextmanager
def _marked(marker: Path, wait_s: float, stale_s: float):
    end = time.monotonic() + wait_s
    refused_until = None
    mine = False
    while not mine:
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            mine = True
            _read_only.discard(marker.parent)
        except FileExistsError:
            try:
                old = time.time() - marker.stat().st_mtime > stale_s
            except OSError:
                continue  # (gone this instant: try again)
            if old or time.monotonic() > end:
                with contextlib.suppress(OSError):
                    marker.unlink()
                continue
            time.sleep(0.05)
        except PermissionError:
            # On Windows a marker that another process is taking away this instant is refused like
            # this too. Going on without one then let two processes do it together (one of them
            # stopped at a file the other had just moved): asked again for a moment first.
            if refused_until is None:
                refused_until = time.monotonic() + REFUSED_S
            if sys.platform != "win32" or marker.parent in _read_only or time.monotonic() > refused_until:
                _read_only.add(marker.parent)  # (so that the next marker there is not waited for)
                break  # (the folder cannot be written to: without a marker)
            time.sleep(0.02)
        except OSError:
            break  # (the folder cannot be written to: without a marker)
    stop = threading.Event()

    def beat() -> None:  # (a long job keeps its marker fresh: only one left by a dead process gets old)
        while not stop.wait(min(10.0, stale_s / 4)):
            with contextlib.suppress(OSError):
                os.utime(marker)

    if mine:
        threading.Thread(target=beat, name="iris-one-at-a-time", daemon=True).start()
    try:
        yield
    finally:
        stop.set()
        if mine:
            with contextlib.suppress(OSError):
                marker.unlink()
