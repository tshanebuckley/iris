"""Who is changing an image right now, and who has it open: small files with a heartbeat, so that
recap's app, an AI app's connection (recap mcp) and a terminal never change the same image at once
without knowing of each other.

Before 7.0 an image was locked for the person only when an AI agent asked for it (start_mask_work).
A run or a settings change started some other way (the assistant's run_images, a command it ran,
`recap run` in a terminal) changed the image under the app without a word. Now the lock is taken
where the change is made, in the library, by whoever makes it:

    hold(ws, shas, what)          for as long as the change takes (a context manager): the images are
                                  busy; the app locks an open one and shows it again afterwards
    holder(ws, sha)               who holds it now ({"who", "what", "pid", "since"}), or None
    may_change(ws, sha)           RecapError when another process holds the image, or a person has it
                                  open in recap's app with corrections that are not saved
    open_by / show_open / close   the app's side: the image a person has open, and whether they
                                  have unsaved corrections (the other half of the two-way lock)
    changed_stamp(ws, sha)        moves on whenever a hold on the image ended (the app shows the
                                  image again when it was not its own)

Health: every file carries the process that wrote it and is touched every BEAT_S seconds while that
process lives. A file not touched for STALE_S seconds, or whose process is gone, counts for nothing
and is removed: a crash never leaves an image locked. Files: recap-data/locks/<sha256>.<kind>.json.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any

from recap.errors import RecapError

FOLDER = "locks"
BEAT_S = 2.0
STALE_S = 15.0
_actor = {"name": "a recap command"}
_held: dict[str, int] = {}  # (this process's own holds, by file: one inside another is one hold)
_guard = threading.Lock()


def set_actor(name: str) -> None:
    """Who this process acts for, in words for the person ("the assistant", "recap's app")."""
    _actor["name"] = str(name)


def actor() -> str:
    return _actor["name"]


def _file(ws, sha: str, kind: str) -> Path:
    from recap.workspace import DATA_DIR

    return Path(ws.root) / DATA_DIR / FOLDER / f"{sha}.{kind}.json"


def _alive(pid: int, host: str) -> bool:
    """Whether the process that wrote a file still runs (unknown on another computer: its heartbeat decides)."""
    if host != socket.gethostname():
        return True
    if pid == os.getpid():
        return True
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(handle)
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        except (AttributeError, OSError):
            return True  # (cannot tell: the heartbeat decides)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # (it runs, as another user)
    return True


_clock: dict[str, tuple[float, float]] = {}  # folder -> (when asked, this computer's clock minus the folder's)


def _now(folder: Path) -> float:
    """The time by the clock the folder's files are stamped with. A workspace on a network drive is
    stamped by the server, whose clock can differ from this computer's by more than a heartbeat
    lasts: compared with this computer's clock, a live lock looked dead (and was removed), or a dead
    one alive. Asked at most every 30 seconds (a file is touched and its stamp read)."""
    key = str(folder)
    asked, off = _clock.get(key, (0.0, 0.0))
    if time.monotonic() - asked > 30 or key not in _clock:
        probe = folder / f".clock-{os.getpid()}"
        try:
            probe.touch()
            off = time.time() - probe.stat().st_mtime
            probe.unlink()
        except OSError:
            off = 0.0
        if abs(off) < 2.0:  # (the same clock, give or take a file system's coarse stamps)
            off = 0.0
        _clock[key] = (time.monotonic(), off)
    return time.time() - off


def _read(f: Path) -> dict | None:
    """A lock file's content if its writer is alive; a stale one is removed."""
    try:
        stamped = f.stat().st_mtime
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    age = _now(f.parent) - stamped
    if not isinstance(d, dict) or age > STALE_S or not _alive(d.get("pid", -1), d.get("host", "")):
        with contextlib.suppress(OSError):
            f.unlink()
        return None
    return d


def _take(f: Path, d: dict) -> bool:
    """Write a lock file only if there is none: two processes that both found the image free at the
    same moment cannot both hold it (the file is made by one of them; the other is told False)."""
    f.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if _read(f) is not None:  # (a live one: taken; a stale one was removed by the look: once more)
                return False
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(d))
        return True
    return False


def _write(f: Path, d: dict) -> None:
    from recap import safewrite

    safewrite.write_json(f, d)


def _me(extra: dict[str, Any]) -> dict:
    return {"pid": os.getpid(), "host": socket.gethostname(), "who": actor(),
            "since": time.strftime("%Y-%m-%dT%H:%M:%S"), **extra}  # fmt: skip


def mine(d: dict | None) -> bool:
    return bool(d) and d.get("pid") == os.getpid() and d.get("host") == socket.gethostname()


# ---- a change in progress ------------------------------------------------------------------------------
def holder(ws, sha: str) -> dict | None:
    """Who is changing the image now: {"who", "what", "pid", "host", "since"}, or None."""
    return _read(_file(ws, sha, "busy"))


def may_change(ws, sha: str) -> None:
    """RecapError when this process must not change the image now: another process is changing
    it, or a person has it open in recap's app with corrections they have not saved (unless an AI
    agent holds the image: the app has saved those as a draft and locked it)."""
    h = holder(ws, sha)
    name = _name(ws, sha)
    if h and not mine(h):
        raise RecapError(f"{name} is busy: {h.get('who', 'another recap')} is {h.get('what', 'changing it')} "
                         f"(since {str(h.get('since', ''))[11:16]}). Try again when it is done.")  # fmt: skip
    o = open_by(ws, sha)
    if o and not mine(o) and o.get("unsaved"):
        from recap import agentwork

        if not agentwork.locked(ws, sha):
            raise RecapError(
                f"{o.get('who') or 'A person'} has {name} open in recap's app with corrections that are not saved: "
                "it is not changed from outside. Ask them to save a draft (or accept, or close the image), then "
                "try again."
            )


@contextlib.contextmanager
def hold(ws, shas: list[str], what: str):
    """The images are being changed by this process for as long as the block runs (what: in words,
    "counting it again"). RecapError before anything is done if one of them may not be changed now
    (may_change). While it lasts the files are touched every BEAT_S seconds; when it ends they are
    removed and each image's changed_stamp moves on."""
    shas = list(dict.fromkeys(shas))
    for sha in shas:
        may_change(ws, sha)
    files = [_file(ws, sha, "busy") for sha in shas]
    stop = threading.Event()
    taken = []
    lost = None
    with _guard:
        for f in files:
            key = str(f)
            if _held.get(key, 0) == 0:
                try:
                    got = _take(f, _me({"what": what}))
                except OSError:
                    got = True  # (the folder cannot be written: nothing to hold with; as before, go on)
                if not got:
                    lost = f
                    break
                taken.append(f)
            _held[key] = _held.get(key, 0) + 1
        if lost is not None:  # (another process took one of them in this very moment: give back the others)
            for f in files[: files.index(lost)]:
                key = str(f)
                _held[key] = _held.get(key, 1) - 1
                if _held[key] <= 0:
                    _held.pop(key, None)
                    with contextlib.suppress(OSError):
                        f.unlink()
    if lost is not None:
        may_change(ws, lost.name.split(".")[0])  # (says who has it)
        raise RecapError(f"{_name(ws, lost.name.split('.')[0])} is busy: another recap is changing it. Try again.")

    def beat() -> None:
        while not stop.wait(BEAT_S):
            for f in taken:
                with contextlib.suppress(OSError):
                    os.utime(f)

    t = threading.Thread(target=beat, name="recap-busy-heartbeat", daemon=True)
    if taken:
        t.start()
    try:
        yield
    finally:
        stop.set()
        with _guard:
            for f in files:
                key = str(f)
                _held[key] = _held.get(key, 1) - 1
                if _held[key] <= 0:
                    _held.pop(key, None)
                    with contextlib.suppress(OSError):
                        f.unlink()
                    sha = f.name.split(".")[0]
                    with contextlib.suppress(OSError):
                        _write(_file(ws, sha, "changed"), _me({"what": what}))


def changed_stamp(ws, sha: str) -> float:
    """Moves on whenever a change of the image (a hold) ended; 0 when there never was one."""
    try:
        return float(_file(ws, sha, "changed").stat().st_mtime_ns)
    except OSError:
        return 0.0


def last_change(ws, sha: str) -> dict | None:
    """The change that ended last: {"who", "what", "pid", "host", "since"} (kept, never stale)."""
    try:
        d = json.loads(_file(ws, sha, "changed").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


# ---- something changed in the workspace ------------------------------------------------------------------
WORKSPACE = "workspace"  # the name of the workspace's own "changed" file, beside the images'


def note_change(ws, what: str, sha: str | None = None) -> None:
    """This process changed something in the workspace that is not an image's masks or settings
    behind a hold (which have their own stamp): what is ticked for an image, an analysis that was
    run, a module, images counted or added. The app looks once a second and shows things as they
    are now (AgentBar: what an assistant does is seen without the person doing anything)."""
    with contextlib.suppress(OSError):
        _write(_file(ws, WORKSPACE, "changed"), _me({"what": str(what), "sha": sha}))
        _noted.append(str(what))


_noted: list[str] = []  # what this process has said it changed (a command says it once, in its own words)


def workspace_stamp(ws) -> float:
    """Moves on with every note_change; 0 when there never was one."""
    try:
        return float(_file(ws, WORKSPACE, "changed").stat().st_mtime_ns)
    except OSError:
        return 0.0


def last_workspace_change(ws) -> dict | None:
    try:
        d = json.loads(_file(ws, WORKSPACE, "changed").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


# ---- the image a person has open in the app ---------------------------------------------------------------
def show_open(ws, sha: str, who: str, unsaved: bool, sees: float = 0.0) -> None:
    """The app says, once a second: this image is open here, by `who`, with or without unsaved
    corrections; sees: the stamp of the agent's record it has acted on (agentwork.stamp), so an
    agent that has just taken the image can wait until the app has locked it."""
    f = _file(ws, sha, "open")
    d = {"pid": os.getpid(), "host": socket.gethostname(), "who": who, "unsaved": bool(unsaved), "sees": float(sees)}
    try:
        old = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = None
    try:
        if old == d:
            os.utime(f)
        else:
            _write(f, d)
    except OSError:
        pass


def close(ws, sha: str) -> None:
    """The app closed the image (or opened another)."""
    f = _file(ws, sha, "open")
    try:
        if mine(json.loads(f.read_text(encoding="utf-8"))):
            f.unlink()
    except (OSError, ValueError):
        pass


def open_by(ws, sha: str) -> dict | None:
    """The app that has the image open now: {"who", "unsaved", "sees", "pid", "host"}, or None."""
    return _read(_file(ws, sha, "open"))


def wait_until_seen(ws, sha: str, stamp: float, timeout: float = 3.0) -> bool:
    """After an agent took an image: wait (at most timeout) until the app that has it open has acted
    on that (locked it, kept the person's unsaved corrections as a draft). True at once when no
    app has it open. False if the app did not answer in time (the agent goes on: the lock holds)."""
    end = time.monotonic() + timeout
    while True:
        o = open_by(ws, sha)
        if o is None or mine(o) or float(o.get("sees") or 0) >= stamp:
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)


def all_holds(ws) -> list[dict]:
    """Every change in progress in the workspace: [{"sha", "image", "who", "what", "since"}]."""
    from recap.workspace import DATA_DIR

    folder = Path(ws.root) / DATA_DIR / FOLDER
    out = []
    for f in sorted(folder.glob("*.busy.json")) if folder.is_dir() else []:
        d = _read(f)
        if d:
            sha = f.name.split(".")[0]
            out.append({"sha": sha, "image": _name(ws, sha), **{k: d.get(k) for k in ("who", "what", "since", "pid")}})
    return out


def _name(ws, sha: str) -> str:
    try:
        return ws.image(sha)["image"]["name"]
    except RecapError:
        return sha[:12]
