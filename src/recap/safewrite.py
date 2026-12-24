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
import time
from pathlib import Path
from typing import Any

TRIES = 20
PAUSE_S = 0.05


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
