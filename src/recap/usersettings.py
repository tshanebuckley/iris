"""Per-user settings of recap on this computer (settings.yaml): the person's name for approvals and
corrections, recent workspaces, the assistant's choices. Not a workspace's settings (recap.yaml).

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
    """Per-user recap settings: $RECAP_CONFIG_DIR, else %APPDATA%\\recap on Windows, else
    $XDG_CONFIG_HOME/recap, else ~/.config/recap (Linux and macOS)."""
    base = os.environ.get("RECAP_CONFIG_DIR")
    if not base and sys.platform == "win32" and os.environ.get("APPDATA"):
        base = os.path.join(os.environ["APPDATA"], "recap")
    if not base:
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(Path.home(), ".config"), "recap")
    return Path(base) / "settings.yaml"


def load_settings() -> dict[str, Any]:
    p = settings_path()
    if not p.exists():
        return {}
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(d: dict[str, Any]) -> Path:
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    from recap import safewrite

    # (in one step: the app, the assistant's connection and a terminal all read and write it; a
    # reader that met half a file took it for empty, and what it then saved lost everything else)
    safewrite.write_text(
        p,
        "# recap user settings (written by recap: your name, recent workspaces, the assistant)\n"
        + yaml.safe_dump(d, sort_keys=False),
    )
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
