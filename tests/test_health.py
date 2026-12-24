"""recap's parts know of each other and leave a trace: locks taken where a change is made, with
heartbeats (recap.busy); the processes' own heartbeats and the health report (recap.health); a log
file per start with crashes in it, pruned by the settings (recap.logs); the process that watches
the app (recap.supervise)."""

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import img, make_ws, run_cli
from recap import agentwork, busy, health, logs, supervise
from recap.ai import tools
from recap.errors import RecapError
from recap.runner import run_workspace
from recap.workspace import Workspace


@pytest.fixture
def ws(synth_dir):
    return Workspace(make_ws(synth_dir))


def _sha(ws, name="img1.tif"):
    return ws.sha_of(img(ws.root, name))


def _other_process(f: Path, **more) -> None:
    """Make a lock file look as if another live process (this test's parent) had written it."""
    d = json.loads(f.read_text(encoding="utf-8")) | {"pid": os.getppid()} | more
    f.write_text(json.dumps(d), encoding="utf-8")


# ---- locks at the point of change ------------------------------------------------------------------------
def test_a_change_holds_the_image_for_as_long_as_it_takes_and_frees_it_whatever_happens(ws):
    sha = _sha(ws)
    assert busy.holder(ws, sha) is None and busy.changed_stamp(ws, sha) == 0
    busy.set_actor("The assistant")
    try:
        with busy.hold(ws, [sha, sha], "counting it again"):
            h = busy.holder(ws, sha)
            assert h["who"] == "The assistant" and h["what"] == "counting it again" and busy.mine(h)
            assert [x["image"] for x in busy.all_holds(ws)] == ["img1.tif"]
            with busy.hold(ws, [sha], "changing its settings"):  # (one inside another: one hold)
                assert busy.holder(ws, sha)["what"] == "counting it again"
            assert busy.holder(ws, sha) is not None
        assert busy.holder(ws, sha) is None and busy.all_holds(ws) == []
        assert busy.changed_stamp(ws, sha) > 0 and busy.last_change(ws, sha)["what"] == "counting it again"
        with pytest.raises(ZeroDivisionError), busy.hold(ws, [sha], "failing"):
            1 / 0  # noqa: B018
        assert busy.holder(ws, sha) is None  # (an error inside frees it too)
        # another live process holds it: this one may not change it, and is told who and what
        with busy.hold(ws, [sha], "counting it again"):
            f = busy._file(ws, sha, "busy")
            _other_process(f)
        f.write_text(json.dumps(busy._me({"what": "counting it again"}) | {"pid": os.getppid()}), encoding="utf-8")
        assert not busy.mine(busy.holder(ws, sha))
        with pytest.raises(RecapError, match="img1.tif is busy: The assistant is counting it again"):
            busy.may_change(ws, sha)
        with pytest.raises(RecapError, match="is busy"), busy.hold(ws, [sha], "x"):
            pass
        # a lock whose process is gone, or that was not touched for a while, counts for nothing
        f.write_text(json.dumps(busy._me({"what": "x"}) | {"pid": 2**22 + 12345}), encoding="utf-8")
        assert busy.holder(ws, sha) is None and not f.exists()
        f.write_text(json.dumps(busy._me({"what": "x"}) | {"pid": os.getppid()}), encoding="utf-8")
        os.utime(f, (time.time() - busy.STALE_S - 5,) * 2)
        assert busy.holder(ws, sha) is None and not f.exists()
        busy.may_change(ws, sha)
    finally:
        busy.set_actor("a recap command")


def test_an_image_open_in_the_app_with_unsaved_corrections_is_not_changed_from_outside(ws):
    sha = _sha(ws)
    run_workspace(ws, [img(ws.root, "img1.tif")])  # (nobody has it open: counted)
    busy.show_open(ws, sha, "ana", unsaved=True)
    f = busy._file(ws, sha, "open")
    assert busy.open_by(ws, sha)["who"] == "ana"
    busy.may_change(ws, sha)  # (this very process is the app: its own run and settings go through)
    _other_process(f)
    with pytest.raises(RecapError, match="ana has img1.tif open in recap's app with corrections that are not saved"):
        run_workspace(ws, [img(ws.root, "img1.tif")])
    c = SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)
    with pytest.raises(RecapError, match="not saved"):
        tools.run_images(c, ["img1.tif"])
    with pytest.raises(RecapError, match="not saved"):
        tools.change_settings(c, "img1.tif", {"filters.min_area": 30})
    assert ws.resolve(sha).cfg.filters.min_area != 30
    # saved (or nothing to save): it is changed, the app is told when it is over
    busy.show_open(ws, sha, "ana", unsaved=False)
    _other_process(f)
    before = busy.changed_stamp(ws, sha)
    tools.change_settings(c, "img1.tif", {"filters.min_area": 30})
    assert ws.resolve(sha).cfg.filters.min_area == 30 and busy.changed_stamp(ws, sha) > before
    assert busy.last_change(ws, sha)["what"] == "changing its settings"
    # while an agent holds the image the app has locked it and kept the corrections as a draft
    busy.show_open(ws, sha, "ana", unsaved=True)
    _other_process(f, sees=1e30)
    tools.start_mask_work(c, "img1.tif", "Claude")
    busy.may_change(ws, sha)
    agentwork.stop(ws, sha, "ana")
    # the app closed the image: nobody has it open
    busy.show_open(ws, sha, "ana", unsaved=True)
    busy.close(ws, sha)
    assert busy.open_by(ws, sha) is None
    # an agent that takes an image waits for the app to have locked it, not for ever
    busy.show_open(ws, sha, "ana", unsaved=False, sees=5.0)
    _other_process(f)
    assert busy.wait_until_seen(ws, sha, 4.0, timeout=0.3) is True
    began = time.monotonic()
    assert busy.wait_until_seen(ws, sha, 6.0, timeout=0.3) is False and time.monotonic() - began < 2


def test_the_assistant_cannot_choose_stains_or_delete_images_through_recaps_commands(ws):
    c = SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)
    for args in (["channels", "img1.tif", "dapi=0", "icp8=1"], ["delete", "img1.tif"], ["recap", "channels", "x"]):
        with pytest.raises(RecapError, match="is not available to the assistant: ask the person"):
            tools.recap_command(c, args)
    assert tools._command_kind(["status"]) == "look" and tools._command_kind(["run", "-i", "img1.tif"]) == "change"


# ---- heartbeats and the health report -----------------------------------------------------------------
def test_health_says_what_runs_where_and_what_needs_attention(ws, monkeypatch):
    assert health.running("mcp") == [] and health.running("app") == []
    checks = {c["check"]: c for c in health.report(ws)}
    assert checks["recap's app"]["text"] == "not running" and checks["the assistant"]["ok"] is False
    assert "no AI app has recap's connection open" in checks["the assistant's connection"]["text"]
    assert checks["agent work"]["ok"] is True and checks["changes in progress"]["text"] == "none"
    assert checks["the workspace database"]["ok"] is True and "0009" in checks["the workspace database"]["text"]
    assert (
        checks["the last crash"]["text"] == "none recorded" and "kept 7 days, at most 10 MB" in checks["logs"]["text"]
    )
    # this process as the app, and as an AI app's connection on this workspace
    f = health.beat("app", lambda: {"workspace": str(ws.root)})
    g = health.beat("mcp", lambda: {"workspace": str(ws.root)})
    try:
        assert f.is_file() and [a["pid"] for a in health.running("app")] == [os.getpid()]
        checks = {c["check"]: c for c in health.report(ws)}
        assert checks["recap's app"]["ok"] is True and str(ws.root) in checks["recap's app"]["text"]
        assert checks["the assistant's connection"]["ok"] is True
        # the connection is on another workspace, or is an older recap: said, with what to do
        g.write_text(json.dumps(json.loads(g.read_text()) | {"workspace": "/somewhere/else"}), encoding="utf-8")
        c = next(c for c in health.report(ws) if c["check"] == "the assistant's connection")
        assert c["ok"] is False and "another workspace" in c["text"] and "open_workspace" in c["do"]
        g.write_text(json.dumps(json.loads(g.read_text()) | {"workspace": str(ws.root), "recap": "6.1.0"}))
        c = next(c for c in health.report(ws) if c["check"] == "the assistant's connection")
        assert c["ok"] is False and "another version" in c["text"] and "start it again" in c["do"]
        # a heartbeat that stopped: not running. While its process is there (hung, suspended) its
        # file stays, for what must find it (recap.gui.app.take_over); once it is gone, cleared away
        os.utime(g, (time.time() - health.STALE_S - 5,) * 2)
        assert health.running("mcp") == [] and g.exists() and health.record("mcp", os.getpid())["pid"] == os.getpid()
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait(30)
        g.write_text(json.dumps(json.loads(g.read_text()) | {"pid": gone.pid}), encoding="utf-8")
        assert health.running("mcp") == [] and not g.exists() and health.record("mcp", gone.pid) == {}
    finally:
        health._stop_beats()
    assert not f.exists()
    # an image locked for an agent with no connection open: needs attention
    c = SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)
    run_workspace(ws, [img(ws.root, "img1.tif")])
    tools.start_mask_work(c, "img1.tif", "Claude")
    work = [x for x in health.report(ws) if x["check"] == "agent work"]
    assert work[0]["ok"] is False and "nothing will happen by itself" in work[0]["text"] and "Stop" in work[0]["do"]
    with busy.hold(ws, [_sha(ws, "img2.tif")], "counting it again"):
        assert "img2.tif" in next(x for x in health.report(ws) if x["check"] == "changes in progress")["text"]
    text = health.as_text(health.report(ws))
    assert "!!  agent work: img1.tif" in text and "      -> " in text
    out = run_cli("health", str(ws.root))
    assert out.exit_code == 1 and "!!  agent work" in out.output and "ok  the workspace database" in out.output
    rows = json.loads(run_cli("health", str(ws.root), "--json").output)
    assert {r["check"] for r in rows} >= {"recap's app", "agent work", "logs", "compiled steps"}


# ---- logs ---------------------------------------------------------------------------------------------------
def test_log_files_are_named_by_their_start_and_pruned_by_the_settings(tmp_path, monkeypatch):
    folder = logs.log_dir()
    folder.mkdir(parents=True)
    assert logs.limits() == (7.0, 10.0)
    f = logs.session_file("gui")
    assert f.parent == folder and f.name.startswith("recap-gui-20") and f.name.endswith(f"-{os.getpid()}.log")
    assert logs._file_for("status", True) == (folder / "recap.log", False)
    assert logs._file_for("gui", "shared") == (folder / "recap.log", False)
    assert logs._file_for("mcp", True)[1] is True and logs._file_for("run", True)[0].name.startswith("recap-run-")
    monkeypatch.setenv(logs.SESSION_ENV, str(folder / "handed.log"))  # (a process started by the app's watcher)
    assert logs._file_for("gui", True) == (folder / "handed.log", True)
    monkeypatch.delenv(logs.SESSION_ENV)
    now = time.time()

    def make(name: str, kb: int, days_old: float) -> Path:
        p = folder / name
        p.write_bytes(b"x" * kb * 1024)
        os.utime(p, (now - days_old * 86400,) * 2)
        return p

    old = make("recap-gui-old.log", 10, 8)
    a, b, c = make("a.log", 4000, 3), make("b.log", 4000, 2), make("c.log", 4000, 1)
    keep = make("recap-gui-now.log", 100, 0)
    gone = logs.prune(keep=(keep,))
    assert old in gone and a in gone and not a.exists()  # (too old; then the oldest until 10 MB fit)
    assert b.exists() and c.exists() and keep.exists() and len(gone) == 2
    assert [p.name for p in logs.log_files()] == ["recap-gui-now.log", "c.log", "b.log"]
    # the limits are in the user settings file, and are set from the command line
    assert logs.set_limits(30, 100) == (30.0, 100.0)
    from recap.usersettings import load_settings

    assert load_settings()["logs"] == {"max_age_days": 30, "max_total_mb": 100}
    out = run_cli("logs", "--max-total-mb", "5", "--prune")
    assert "Deleted 1 file(s)." in out.output and "kept 30 days, at most 5 MB" in out.output and not b.exists()
    assert str(folder) in out.output and "c.log" in out.output
    assert run_cli("logs", "--max-age-days", "0").exit_code != 0
    with pytest.raises(ValueError):
        logs.set_limits(max_total_mb=-1)
    from recap.usersettings import save_settings

    save_settings({"logs": {"max_age_days": "soon", "max_total_mb": 0}})
    assert logs.limits() == (7.0, 10.0)  # (values that are no positive numbers: the defaults)


def test_an_error_nobody_caught_is_in_the_log_and_told_instead_of_ending_the_app(tmp_path, monkeypatch, caplog):
    import threading

    before, before_t = sys.excepthook, threading.excepthook
    try:
        logs.catch_crashes(tmp_path / "start.log")
        import faulthandler

        assert faulthandler.is_enabled() and sys.excepthook is not before
        told = []
        logs.on_error(lambda kind, value, trace: told.append(f"{kind.__name__}: {value}"))
        with caplog.at_level(logging.CRITICAL, logger="recap.error"):
            try:
                raise KeyError("no such nucleus")
            except KeyError:
                sys.excepthook(*sys.exc_info())
        assert told == ["KeyError: 'no such nucleus'"]
        assert "an error nobody caught: KeyError" in caplog.text and "Traceback" in caplog.text
        with caplog.at_level(logging.CRITICAL, logger="recap.error"):
            t = threading.Thread(target=lambda: 1 / 0, name="worker-7")
            t.start()
            t.join()
        assert "an error nobody caught in worker-7: ZeroDivisionError" in caplog.text
        logs.on_error(None)  # (no app to tell: Python's own way, after it is logged)
        shown = []
        monkeypatch.setattr(sys, "__excepthook__", lambda *a: shown.append(a))
    finally:
        sys.excepthook, threading.excepthook = before, before_t
        logs._state["on_error"] = None
        if logs._state["fault"] is not None:
            import faulthandler

            faulthandler.disable()
            logs._state["fault"].close()
            logs._state["fault"] = None


# ---- the process that watches the app ----------------------------------------------------------------
class _Proc:
    def __init__(self, code, on_wait=None):
        self.code, self.on_wait = code, on_wait

    def wait(self):
        if self.on_wait:
            self.on_wait()
        return self.code


def test_the_watcher_records_a_crash_and_starts_the_app_again_once(tmp_path, monkeypatch, caplog):
    session = tmp_path / "logs" / "recap-gui-20261223-150000-1.log"
    session.parent.mkdir()
    monkeypatch.setattr(logs, "current_file", lambda: session)
    monkeypatch.delenv(supervise.APP_ENV, raising=False)
    monkeypatch.setenv("RECAP_NO_SUPERVISOR", "1")
    assert not supervise.wanted()
    monkeypatch.delenv("RECAP_NO_SUPERVISOR")
    assert supervise.wanted()
    clock = iter(range(0, 100000, 100))  # (each start "lives" 100 s)
    runs = []

    def start(argv, env, err):
        runs.append((argv, dict(env)))
        n = len(runs)
        if n == 1:  # the app crashes: it printed something, and did not say goodbye
            err.write(b"QOpenGLContext: lost\nFatal Python error: Segmentation fault\n")
            err.flush()
            return _Proc(-11)
        # started again: told about the crash; then closed by the person
        return _Proc(0, lambda: Path(env[supervise.MARKER_ENV]).write_text("bye"))

    with caplog.at_level(logging.INFO, logger="recap.supervise"):
        code = supervise.watch(tmp_path / "ws", start, lambda: next(clock))
    assert code == 0 and len(runs) == 2
    argv, env = runs[0]
    assert argv[:5] == [sys.executable, "-X", "faulthandler", "-m", "recap"] and argv[-1] == "--foreground"
    assert env[supervise.APP_ENV] == "1" and supervise.CRASH_ENV not in env
    record = json.loads(Path(runs[1][1][supervise.CRASH_ENV]).read_text())
    assert record["log"] == str(session) and record["lived_s"] == 100
    assert "Segmentation fault" in record["last_lines"][-1]
    if os.name != "nt":
        assert "SIGSEGV" in record["how"]
    assert "ended without closing as it should" in caplog.text and "QOpenGLContext: lost" in caplog.text
    assert "starting the app again" in caplog.text and "the app closed" in caplog.text
    # in the app that was started again: the record is read once
    monkeypatch.setenv(supervise.CRASH_ENV, runs[1][1][supervise.CRASH_ENV])
    assert supervise.crash_record()["how"] == record["how"] and supervise.crash_record() is None
    # a crash in the first seconds is not answered by another start; nor is a third in a row
    runs.clear()
    quick = iter(range(0, 1000, 5))
    assert supervise.watch(None, lambda a, e, err: runs.append(1) or _Proc(3), lambda: next(quick)) == 3
    assert len(runs) == 1 and "it ended within its first seconds" in caplog.text
    runs.clear()
    slow = iter(range(0, 100000, 30))
    assert supervise.watch(None, lambda a, e, err: runs.append(1) or _Proc(1), lambda: next(slow)) == 1
    assert len(runs) == 3 and "crashed several times in a row" in caplog.text
    # the goodbye: made by the app when it ends as it should
    marker = tmp_path / "m.ended"
    monkeypatch.setenv(supervise.MARKER_ENV, str(marker))
    supervise.ended()
    assert marker.is_file()
    assert "access violation" in supervise.how_it_ended(-1073741819 & 0xFFFFFFFF)
    assert supervise.how_it_ended(7) == "exit code 7"


RACER = """
import sys, time
from recap import busy
from recap.errors import RecapError
from recap.workspace import Workspace
ws = Workspace(sys.argv[1])
while time.time() < float(sys.argv[3]):  # (all start at the same moment)
    pass
try:
    with busy.hold(ws, [sys.argv[2]], "racing"):
        time.sleep(1.5)
    print("held")
except RecapError as e:
    print("refused", str(e)[:60])
"""


def test_two_processes_cannot_both_take_an_image(synth_dir):
    """Finding the image free and taking it is one step: of several processes that try in the same
    moment, one holds it and the others are told it is busy (before, each could think it had it)."""
    import subprocess
    import sys
    import time

    from helpers import make_ws
    from recap import busy
    from recap.workspace import Workspace

    make_ws(synth_dir)
    ws = Workspace(synth_dir)
    ws.scan()
    sha = ws.status()[0]["sha256"]
    go = str(time.time() + 4)
    argv = [sys.executable, "-c", RACER, str(synth_dir), sha, go]
    racers = [subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) for _ in range(5)]
    said = [p.communicate(timeout=60)[0].strip() for p in racers]
    assert sum(s == "held" for s in said) == 1, said
    assert all(s == "held" or s.startswith("refused") for s in said) and busy.holder(ws, sha) is None
    # a lock whose file is older than a heartbeat lasts is dead, by the folder's own clock; a hold
    # inside a hold of the same process is one hold
    with busy.hold(ws, [sha], "outer"), busy.hold(ws, [sha], "inner"):
        assert busy.holder(ws, sha)["what"] == "outer"
    assert busy.holder(ws, sha) is None and busy.changed_stamp(ws, sha) > 0


def test_a_file_two_programs_use_is_put_in_place_in_one_step(tmp_path, monkeypatch):
    """recap.safewrite: a reader never sees half a file; on Windows, where putting a file in place
    fails while a reader has it open, that is tried again, and an error is raised if it never works
    (the content used to be dropped without a word)."""
    import os

    from recap import safewrite

    f = tmp_path / "state" / "x.json"
    safewrite.write_json(f, {"a": 1})
    assert safewrite.read_json(f) == {"a": 1} and [p.name for p in f.parent.iterdir()] == ["x.json"]
    assert safewrite.read_json(tmp_path / "none.json") is None
    (tmp_path / "bad.json").write_text("{half", encoding="utf-8")
    assert safewrite.read_json(tmp_path / "bad.json") is None
    real, calls = os.replace, []

    def busy_twice(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(13, "in use")
        return real(a, b)

    monkeypatch.setattr(safewrite, "PAUSE_S", 0.0)
    monkeypatch.setattr(os, "replace", busy_twice)
    safewrite.write_json(f, {"a": 2})
    assert len(calls) == 3 and safewrite.read_json(f) == {"a": 2}
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "in use")))
    with pytest.raises(PermissionError):
        safewrite.write_json(f, {"a": 3})
    assert safewrite.read_json(f) == {"a": 2} and [p.name for p in f.parent.iterdir()] == ["x.json"]


def test_user_settings_saved_by_one_program_keep_what_another_saved_meanwhile():
    """Each program reads the user settings, changes one thing and saves them; the one that saved
    last used to undo the others. A save now puts only what this program changed into the file as
    it is at that moment."""
    import yaml

    from recap import usersettings as u

    d = u.load_settings()
    d.update({"counter_name": "ana", "ai": {"assistant": "claude-desktop"}})
    u.save_settings(d)
    p = u.settings_path()
    other = yaml.safe_load(p.read_text(encoding="utf-8"))  # (another program, meanwhile)
    other["recent"] = ["/data/plate1"]
    p.write_text(yaml.safe_dump(other), encoding="utf-8")
    d["ai"]["assistant"] = "opencode"  # (this one still has its old copy, and changes something in it)
    u.save_settings(d)
    assert u.load_settings() == {"counter_name": "ana", "ai": {"assistant": "opencode"}, "recent": ["/data/plate1"]}
    d = u.load_settings()
    d.pop("counter_name")
    u.save_settings(d)
    assert "counter_name" not in u.load_settings() and u.load_settings()["recent"] == ["/data/plate1"]
    assert [f.name for f in p.parent.iterdir() if f.name.endswith((".tmp", ".writing"))] == []
