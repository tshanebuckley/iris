"""Secrets (API keys, sign-in tokens) in the computer's password store: Windows Credential
Manager, the macOS Keychain, or the Secret Service on Linux (keyring). Where there is none (some
Linux setups), a file only you can read in IRIS's settings folder, with a warning.
Set IRIS_SECRETS_FILE to force the file (tests, headless computers).
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from iris import safewrite

log = logging.getLogger(__name__)
SERVICE = "iris"
OLD_SERVICE = "recap"
# providers of IRIS's own chat (removed in 5.17): their saved keys are still forgotten on uninstall
OLD_AI_PROVIDERS = ("local", "claude", "azure", "copilot", "openai", "gemini", "ollama", "other")


def _file() -> Path:
    if os.environ.get("IRIS_SECRETS_FILE"):
        return Path(os.environ["IRIS_SECRETS_FILE"])
    from iris.usersettings import settings_path

    return settings_path().parent / "secrets.json"


def _keyring():
    if os.environ.get("IRIS_SECRETS_FILE"):
        return None
    try:
        import keyring
        from keyring.backends import fail

        kr = keyring.get_keyring()
        return None if isinstance(kr, fail.Keyring) else keyring
    except Exception:  # noqa: BLE001
        return None


def _read_file() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def get_secret(name: str) -> str | None:
    kr = _keyring()
    if kr is not None:
        try:
            # (saved by recap, IRIS's name before 7: read where IRIS has none of its own)
            return kr.get_password(SERVICE, name) or kr.get_password(OLD_SERVICE, name)
        except Exception:  # noqa: BLE001
            pass
    return _read_file().get(name)


def set_secret(name: str, value: str) -> str:
    """Save a secret; returns where ("password store" or the file)."""
    kr = _keyring()
    if kr is not None:
        try:
            kr.set_password(SERVICE, name, value)
            return "the computer's password store"
        except Exception as e:  # noqa: BLE001
            log.warning("password store unavailable (%s): saving %s to a private file instead", e, name)
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _read_file()
    data[name] = value
    safewrite.write_text(path, json.dumps(data, indent=1))
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return str(path)


def delete_secret(name: str) -> None:
    kr = _keyring()
    if kr is not None:
        try:
            kr.delete_password(SERVICE, name)
        except Exception:  # noqa: BLE001
            pass
    data = _read_file()
    if name in data:
        del data[name]
        safewrite.write_text(_file(), json.dumps(data, indent=1))


def known_names() -> list[str]:
    """Every secret IRIS may have saved (for uninstalling): the GitHub token, and what IRIS's own
    chat (removed in 5.17) saved: AI keys and the Microsoft sign-in."""
    from iris.modules.github import SECRET

    return [f"ai-{p}-key" for p in OLD_AI_PROVIDERS] + ["ai-microsoft-token-cache", SECRET]


def forget_all() -> list[str]:
    """Delete every secret IRIS saved; returns the names that were there."""
    gone = [n for n in known_names() if get_secret(n)]
    for n in gone:
        delete_secret(n)
    return gone
