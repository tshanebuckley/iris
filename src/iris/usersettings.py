"""Per-user settings of IRIS on this computer (settings.yaml): the person's name for approvals and
corrections, recent workspaces, the assistant's choices. Not a workspace's settings (iris.yaml).

    settings_path()            where the file is
    load_settings() / save_settings(d)
    default_counter_name()     the name work is signed with (remembered, else the login name)
    remember_counter_name(n)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import yaml


def settings_path() -> Path:
    """Per-user iris settings: $IRIS_CONFIG_DIR, else %APPDATA%\\iris on Windows, else
    $XDG_CONFIG_HOME/iris, else ~/.config/iris (Linux and macOS)."""
    base = os.environ.get("IRIS_CONFIG_DIR")
    if base:
        return Path(base) / "settings.yaml"
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        base = os.path.join(os.environ["APPDATA"], "iris")
    else:
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(Path.home(), ".config"), "iris")
    global _looked_for_recap
    if not _looked_for_recap:  # (once per process: the settings of recap, IRIS's name before 7, are taken over)
        _looked_for_recap = True
        from iris import renamed

        renamed.copy_settings(Path(base))
    return Path(base) / "settings.yaml"


_looked_for_recap = False


_read_as: dict[str, Any] = {}  # the file as this process last read it (what a save is compared with)


def _read() -> dict[str, Any]:
    p = settings_path()
    if not p.exists():
        return {}
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def load_settings() -> dict[str, Any]:
    import copy

    data = _read()
    _read_as.clear()
    _read_as.update(copy.deepcopy(data))
    return data


def save_settings(d: dict[str, Any]) -> Path:
    """Save the settings. Only what this process changed since it last read them is put into the
    file as it is now: the app, the assistant's connection and a terminal each read the file,
    change one thing and save it, and whichever saved last used to undo what the others had
    saved meanwhile (your name, a recent workspace, the assistant's setup)."""
    import copy

    from iris import safewrite

    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with safewrite.one_at_a_time(p.with_name(p.name + ".writing"), wait_s=20.0, stale_s=20.0):
        now = _read()
        for k in set(d) | set(_read_as):
            if k not in d:
                now.pop(k, None)  # (removed here)
            elif k not in _read_as or d[k] != _read_as[k]:
                now[k] = d[k]  # (set or changed here)
        # (in one step: a reader that met half a file took it for empty)
        safewrite.write_text(
            p,
            "# IRIS user settings (written by IRIS: your name, recent workspaces, the assistant)\n"
            + yaml.safe_dump(now, sort_keys=False),
        )
        _read_as.clear()
        _read_as.update(copy.deepcopy(now))
    return p


def default_counter_name() -> str:
    """The name approvals and corrected masks are signed with: the one remembered
    (remember_counter_name: the app asks once), else the login name."""
    saved = load_settings().get("counter_name")
    if saved:
        return str(saved)
    import getpass

    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001  (no login name in some containers)
        return "unknown"


def remember_counter_name(name: str) -> None:
    """Sign new approvals and corrected masks with this name on this computer (per user)."""
    d = load_settings()
    d["counter_name"] = name.strip()
    save_settings(d)
