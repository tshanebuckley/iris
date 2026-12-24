"""Whether recap's parts are alive and agree: the app, an AI app's connection (recap mcp), the
agent's work, changes in progress, the notebook server, the logs.

recap has no daemon. Each long-lived process (the app, `recap mcp`) keeps a small file in the user
settings folder (run/<kind>-<pid>.json) and touches it every few seconds: its heartbeat, with what
it is working on. Anyone can read them: a file whose process is gone, or that was not touched for
STALE_S seconds, counts as not running and is removed. report() puts them together with what the
workspace's own files say (agent records, locks, the notebook server).

    beat(kind, info)             start this process's heartbeat (info: a function giving what it is on)
    running(kind)                the processes of that kind that are alive: [{"pid", "since", ...}]
    report(ws)                   every check: [{"check", "ok" (True / False / None: only said), "text", "do"}]
    recap health [FOLDER]        the same in a terminal;  Menu > Health check... in the app
"""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any

BEAT_S = 5.0
STALE_S = 20.0
_beats: list[tuple[Path, threading.Event]] = []


def run_dir() -> Path:
    from recap.usersettings import settings_path

    return settings_path().parent / "run"


def beat(kind: str, info=None) -> Path | None:
    """Start this process's heartbeat: run/<kind>-<pid>.json, written now and touched (or written
    again when info() changed) every BEAT_S seconds by a background thread, removed when the
    process ends as it should. info: a function returning a dict (the workspace it is on...).
    Returns the file (None when the folder cannot be written)."""
    from recap import __version__

    f = run_dir() / f"{kind}-{os.getpid()}.json"
    base = {"kind": kind, "pid": os.getpid(), "host": socket.gethostname(), "recap": __version__,
            "since": time.strftime("%Y-%m-%dT%H:%M:%S")}  # fmt: skip
    stop = threading.Event()
    last: dict[str, Any] = {}

    def write() -> None:
        try:
            now = {**base, **(info() if info is not None else {})}
        except Exception:  # noqa: BLE001  (a heartbeat must never stop its process)
            now = dict(base)
        try:
            if now == last.get("d"):
                os.utime(f)
            else:
                from recap import safewrite

                safewrite.write_json(f, now, default=str)
                last["d"] = now
        except OSError:
            pass

    write()
    if not f.exists():
        return None

    def loop() -> None:
        while not stop.wait(BEAT_S):
            write()

    threading.Thread(target=loop, name=f"recap-{kind}-heartbeat", daemon=True).start()
    _beats.append((f, stop))
    return f


def _stop_beats() -> None:
    for f, stop in _beats:
        stop.set()
        with contextlib.suppress(OSError):
            f.unlink()
    _beats.clear()


atexit.register(_stop_beats)


def running(kind: str) -> list[dict]:
    """The processes of a kind ("app", "mcp") that are alive now, the newest first."""
    from recap.busy import _alive

    out = []
    for f in sorted(run_dir().glob(f"{kind}-*.json")) if run_dir().is_dir() else []:
        try:
            age = time.time() - f.stat().st_mtime
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or not _alive(d.get("pid", -1), d.get("host", "")):
            with contextlib.suppress(OSError):
                f.unlink()
            continue
        if age > STALE_S:
            continue  # (it is there but says nothing: hung or suspended. Its file stays: record())
        out.append(d)
    return sorted(out, key=lambda d: str(d.get("since")), reverse=True)


def _silent(kind: str) -> list[dict]:
    """The processes of a kind that exist but stopped their heartbeat (each with "silent_s")."""
    from recap.busy import _alive

    out = []
    for f in sorted(run_dir().glob(f"{kind}-*.json")) if run_dir().is_dir() else []:
        try:
            age = time.time() - f.stat().st_mtime
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (
            isinstance(d, dict)
            and age > STALE_S
            and d.get("pid") != os.getpid()
            and _alive(d.get("pid", -1), d.get("host", ""))
        ):
            out.append({**d, "silent_s": age})
    return out


def record(kind: str, pid: int | None) -> dict:
    """What a process last said of itself, however long ago, if it still exists ({} otherwise). A
    process that hangs or is suspended stops its heartbeat and is no longer `running`, but it is
    still there, and so is what watches it."""
    from recap.busy import _alive

    if not pid:
        return {}
    try:
        d = json.loads((run_dir() / f"{kind}-{int(pid)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return d if isinstance(d, dict) and _alive(d.get("pid", -1), d.get("host", "")) else {}


def _same(a, b) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, TypeError, ValueError):
        return False


def report(ws=None) -> list[dict]:
    """Every health check, in the order a person would ask: is the app up, is the assistant
    connected and on this workspace, is anything locked or stuck, where are the logs. Each:
    {"check", "ok": True (fine) | False (needs attention) | None (for information), "text", "do"}."""
    from recap import __version__, fast, logs

    out: list[dict] = []

    def add(check: str, ok, text: str, do: str = "") -> None:
        out.append({"check": check, "ok": ok, "text": text, "do": do})

    root = Path(ws.root) if ws is not None else None
    apps = running("app")
    here = [a for a in apps if root is not None and _same(a.get("workspace"), root)]
    silent = _silent("app") if not apps else []
    if silent:
        d = silent[0]
        add("recap's app", False,
            f"there (process {d.get('pid')}, started {str(d.get('since'))[11:16]}) but it has said nothing for "
            f"{int(d['silent_s'])} s: it hangs or is suspended",
            "Wait a little if it is busy; else start recap again and choose Close it and start here.")  # fmt: skip
    elif not apps:
        add("recap's app", None, "not running")
    elif root is None or here:
        a = (here or apps)[0]
        add(
            "recap's app", True, f"running since {str(a.get('since'))[11:16]} on {a.get('workspace') or 'no workspace'}"
        )
    else:
        add("recap's app", None, f"running on another workspace: {apps[0].get('workspace')}")

    try:
        from recap.ai import launch

        name = launch.chosen()
        label = launch.ASSISTANTS[name]
        if launch.is_added(name):
            add("the assistant", True, f"{label}: recap is added to it")
        else:
            add("the assistant", False, f"{label} is chosen, but recap is not added to it",
                "The app: Menu > AI setup..., Add recap; or recap mcp --connect <app>.")  # fmt: skip
    except Exception as e:  # noqa: BLE001  (a broken settings file is a finding, not a crash)
        add("the assistant", False, f"its settings could not be read: {e}")

    servers = running("mcp")
    if not servers:
        add("the assistant's connection", None, "no AI app has recap's connection open now (it opens it when it "
            "starts a chat that uses recap)")  # fmt: skip
    for s in servers:
        on = s.get("workspace")
        old = s.get("recap") != __version__
        wrong = root is not None and on and not _same(on, root)
        text = f"open since {str(s.get('since'))[11:16]} (recap {s.get('recap')}), on {on or 'no workspace yet'}"
        if old:
            add(
                "the assistant's connection",
                False,
                text + f": another version than this recap ({__version__})",
                "Quit the AI app completely and start it again, so that it starts the recap that is installed now.",
            )
        elif wrong:
            add("the assistant's connection", False, text + ": another workspace than this one",
                "It follows the workspace the app opened last: open this workspace in the app, or tell the "
                "assistant to open it (open_workspace).")  # fmt: skip
        else:
            add("the assistant's connection", True, text)

    if ws is not None:
        from recap import agentwork, busy

        active = {s: d for s, d in agentwork.all_states(ws).items() if d["status"] in agentwork.ACTIVE}
        if not active:
            add("agent work", True, "no image is with an agent")
        for sha, d in active.items():
            line = agentwork.headline(d)
            if d["status"] == "working" and not agentwork.listening(ws, sha) and not servers:
                add("agent work", False, f"{d['image']}: {line} No AI app has recap's connection open: nothing will "
                    "happen by itself.", "Open the assistant (the bar's button) and tell it to go on, or Stop the "
                    "agent to have the image back.")  # fmt: skip
            else:
                add("agent work", None, f"{d['image']}: {line}")
        holds = busy.all_holds(ws)
        if not holds:
            add("changes in progress", True, "none")
        for h in holds:
            add("changes in progress", None, f"{h['image']}: {h.get('who')} is {h.get('what')} "
                f"(since {str(h.get('since'))[11:16]})")  # fmt: skip
        try:
            from recap import notebook

            f = root / "recap-data" / notebook.LIVE_FILE
            if f.is_file():
                d = json.loads(f.read_text(encoding="utf-8"))
                with socket.create_connection(("127.0.0.1", int(d["port"])), timeout=1):
                    add("the notebook server", True, f"running (port {d['port']})")
            else:
                add("the notebook server", None, "not running (it starts when a notebook is opened to edit)")
        except (OSError, ValueError, KeyError):
            add("the notebook server", None, "not running (its record is from an earlier session)")
        try:
            from recap import db

            version, revision = db.current_state(ws.engine)
            ok = revision == db.head_revision()
            add(
                "the workspace database",
                ok,
                f"recap {version}, schema {revision}",
                "" if ok else "Open the workspace with this recap once: it upgrades the database (a backup is kept).",
            )
        except Exception as e:  # noqa: BLE001
            add("the workspace database", False, f"could not be read: {e}")

    add("compiled steps", None, fast.describe())
    files = logs.log_files()
    age, total = logs.limits()
    size = sum(p.stat().st_size for p in files if p.exists()) / 1024 / 1024
    where = logs.log_dir().parent / "settings.yaml"
    add("logs", True, f"{len(files)} file(s), {size:.1f} MB in {logs.log_dir()} (kept {age:g} days, at most "
        f"{total:g} MB: logs.max_age_days and logs.max_total_mb in {where})")  # fmt: skip
    try:
        crash = json.loads((logs.log_dir() / "last_crash.json").read_text(encoding="utf-8"))
        add("the last crash", None, f"{crash.get('at')}: the app {crash.get('how')}; its log: {crash.get('log')}")
    except (OSError, ValueError):
        add("the last crash", True, "none recorded")
    return out


def as_text(checks: list[dict]) -> str:
    """The report for a terminal or a window: one line per check, what to do under those that need it."""
    mark = {True: "ok  ", False: "!!  ", None: "    "}
    lines = []
    for c in checks:
        lines.append(f"{mark[c['ok']]}{c['check']}: {c['text']}")
        if c["do"]:
            lines.append(f"      -> {c['do']}")
    return "\n".join(lines)
