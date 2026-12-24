"""IRIS was called recap up to 6.x. Everything that takes what recap left on a computer over to
IRIS's names is here, so it can be found (and one day removed) in one place:

- a workspace: recap.yaml, recap-data/ (and recap.db in it), recap-modules.yaml / .lock and
  .recapignore are renamed the first time IRIS opens it (`move_workspace`);
- the settings folder of this user (settings, logs, the list of recent workspaces, saved sign-ins
  kept in a file) is copied to IRIS's the first time IRIS starts (`copy_settings`); recap's own
  folder is left as it is, so a recap that is still installed keeps working;
- sign-ins in the computer's password store are read under recap's name when IRIS has none
  (iris.secrets), desktop icons and installed copies of recap are found by their old names
  (iris.desktop, iris.uninstall), and recap's entries in AI apps are replaced (iris.mcp_server).

Files that are read as they are, under their old names, are handled where they are read: a
module's recap-module.yaml (iris.modules.spec), .recapmod archives (iris.modules.store), exported
models and settings (iris.transfer). Code that says `import recap` (older notebooks and modules)
still runs: the small `recap` package installed with IRIS passes it on to `iris`.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from iris.errors import IrisError

log = logging.getLogger(__name__)
OLD = "recap"
# old name -> new name, in a workspace folder (the data folder first: it is the one that can be in use)
WORKSPACE_FILES = (
    ("recap-data", "iris-data"),
    ("recap.yaml", "iris.yaml"),
    ("recap-modules.yaml", "iris-modules.yaml"),
    ("recap-modules.lock", "iris-modules.lock"),
    (".recapignore", ".irisignore"),
)
DATA_FILES = (("recap.db", "iris.db"), ("recap.db-wal", "iris.db-wal"), ("recap.db-shm", "iris.db-shm"))


def is_old_workspace(folder: Path) -> bool:
    """A workspace as recap left it (and IRIS has not opened yet)."""
    folder = Path(folder)
    return (folder / "recap.yaml").is_file() or (folder / "recap-data" / "recap.db").is_file()


def move_workspace(root: Path) -> list[str]:
    """Rename what recap called recap-... in a workspace to IRIS's names. Returns what was renamed,
    for people ("recap.yaml -> iris.yaml"); nothing when there is nothing of recap's. A name IRIS
    already has there is left alone (and recap's file with it), so nothing is ever replaced."""
    root = Path(root)
    done: list[str] = []
    for old, new in WORKSPACE_FILES:
        src, dst = root / old, root / new
        if not src.exists():
            continue
        if dst.exists() and not _empty_dir(dst):
            log.warning("%s: both %s and %s are there; %s is used, %s is left as it is", root, old, new, new, old)
            continue
        try:
            if dst.exists():  # (an empty folder: made by a start that then found nothing)
                dst.rmdir()
            src.rename(dst)
        except OSError as e:
            raise IrisError(
                f"{root} was last used with recap (IRIS's name before version 7), and {old} could not be renamed "
                f"to {new}: {e}. If recap is open on this workspace, close it and try again."
            ) from e
        done.append(f"{old} -> {new}")
    data = root / "iris-data"
    for old, new in DATA_FILES:
        src, dst = data / old, data / new
        if src.exists() and not dst.exists():
            try:
                src.rename(dst)
            except OSError as e:
                raise IrisError(f"{src} could not be renamed to {new}: {e}. Close recap if it is open.") from e
            if new == "iris.db":
                done.append(f"iris-data/{old} -> iris-data/{new}")
    if done:
        log.info("%s was a recap workspace: renamed %s", root, ", ".join(done))
    return done


def has_settings(folder: Path) -> bool:
    """Whether a folder is a workspace with a settings file: iris.yaml, or recap.yaml (the folder is
    then taken over first, so the answer is about what is there afterwards). For the places that ask
    before a Workspace is made: a workspace recap left must not be turned away as "not a workspace"."""
    folder = Path(folder)
    if not (folder / "iris.yaml").is_file() and is_old_workspace(folder):
        _MOVED[str(folder.resolve())] = move_workspace(folder)
    return (folder / "iris.yaml").is_file()


_MOVED: dict[str, list[str]] = {}  # what has_settings renamed, until the Workspace made next says so


def moved_before(root: Path) -> list[str]:
    """What has_settings renamed in this folder just before its Workspace was made (said once)."""
    return _MOVED.pop(str(Path(root).resolve()), [])


def message(done: list[str], upgrade=None) -> str:
    """What to tell the person whose recap workspace was just taken over (`done`: move_workspace's
    answer; `upgrade`: what open_database did to its database, if anything)."""
    text = (
        "This workspace was last used with recap, which is now called IRIS. Its files were renamed:\n\n"
        + "\n".join(done)
        + "\n\nYour images, masks, counts and settings are unchanged. recap can no longer open it."
    )
    if upgrade is not None:
        text += f"\n\nA copy of the database as recap left it: {upgrade.backup}"
    return text


def _empty_dir(p: Path) -> bool:
    try:
        return p.is_dir() and not any(p.iterdir())
    except OSError:
        return False


def copy_settings(new: Path) -> bool:
    """Copy recap's settings folder of this user to IRIS's (`new`), once: when IRIS has none yet.
    True if it was copied. Never raises: without the copy IRIS starts with default settings."""
    new = Path(new)
    old = new.with_name(OLD)
    try:
        if new.exists() or not old.is_dir() or new.name == OLD:
            return False
        tmp = new.with_name(new.name + ".copying")
        shutil.rmtree(tmp, ignore_errors=True)
        # not the logs (recap's, and large), what only a running program uses, nor recap's own launcher and icon
        shutil.copytree(
            old, tmp, ignore=shutil.ignore_patterns("logs", "run", "notebook-browser", "recap", "recap.*", "*.copying")
        )
        tmp.rename(new)
        return True
    except OSError as e:
        log.warning("recap's settings (%s) could not be copied to IRIS's (%s): %s", old, new, e)
        return False
