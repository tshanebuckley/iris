"""Starting the app without a terminal window (Windows).

`recap gui` from a terminal, the desktop icon (which runs a .bat launcher) or `pixi run recap
gui` would keep a console window open as long as the app runs. Instead the command starts the
app as a process of its own, with no console window, and returns at once, so the terminal is free
(and a launcher's window closes). `recap gui --foreground` keeps the old behaviour. The app's
messages are in logs/recap.log in recap's settings folder.

No Qt here: this runs before the app's packages are loaded.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000  # (pixi may run commands in a job that ends with it)


def detached_command(path: Path | None, napari: bool) -> list[str]:
    argv = [sys.executable, "-m", "recap", "gui"]
    if path is not None:
        argv.append(str(Path(path).resolve()))
    if napari:
        argv.append("--napari")
    return argv + ["--foreground"]


def start_detached(path: Path | None, napari: bool = False) -> subprocess.Popen:
    """Start `recap gui --foreground` with no console window, outside this terminal's job."""
    argv = detached_command(path, napari)
    env = {**os.environ, "RECAP_GUI_CHILD": "1"}
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
              cwd=os.getcwd(), close_fds=True)  # fmt: skip
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:
        return subprocess.Popen(argv, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:  # (the job does not allow breaking away: started inside it)
        return subprocess.Popen(argv, creationflags=flags, **kw)
