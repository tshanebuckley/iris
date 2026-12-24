"""marimo notebooks of a workspace: IRIS's own (analysis, measure), a starter for your own
analyses, and any notebook kept in the workspace's notebooks/ folder.

    iris notebook [NAME] [-w WORKSPACE]      open it as an app (marimo run): controls and results
    iris notebook NAME --edit                open it to change (marimo edit); --mcp lets an AI
                                              assistant see it too (marimo's MCP server)

IRIS's notebooks are copied into <workspace>/notebooks/ the first time, so changes stay with the
workspace (and travel with it); --reset copies IRIS's version again (keeping yours in
notebooks/.kept/). A new name starts from the starter. Notebooks read the workspace with
iris.notebook_data.
"""

from __future__ import annotations

import atexit
import contextlib
import datetime as dt
import re
import shutil
import subprocess
import sys
from importlib import resources
from pathlib import Path

from iris import safewrite
from iris.errors import IrisError

_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")

TEMPLATES = {
    "analysis": "Results across the workspace: counts by batch, IRIS vs manual, every saved analysis",
    "measure": "Try an analysis on one image with live parameters and overlay; save it or run it on all",
    "starter": "A blank notebook with the workspace loaded, to write your own analysis",
}


ONE_ANALYSIS = "one_analysis"  # the template of an analysis's own notebook (prepare_analysis)


def analysis_name(module: str, analysis: str) -> str:
    """The name of the notebook of one analysis of a module: <module>-<analysis>."""
    return f"{module}-{analysis}"


ORIGINALS = ".original"  # in notebooks/: each analysis notebook as IRIS (or its module) made it, for reference


def module_notebook(root: Path, module: str, analysis: str) -> Path | None:
    """The notebook a module ships for one of its analyses (notebooks/<analysis>.py in the module's
    folder), or None: IRIS's template is used. This is how a module says what its analysis shows."""
    try:
        from iris.modules.manager import ModuleManager

        for r in ModuleManager(root).sync():
            if r.name == module:
                p = Path(r.folder) / "notebooks" / f"{analysis}.py"
                return p if p.is_file() else None
    except (IrisError, OSError, ValueError):
        pass
    return None


def _analysis_text(root: Path, module: str, analysis: str) -> str:
    """The notebook of an analysis as IRIS makes it now: the module's own, else IRIS's template with
    the module and the analysis written in. Its first line says what it is and which version."""
    own = module_notebook(root, module, analysis)
    if own is not None:
        text = own.read_text(encoding="utf-8")
        head = f"# iris notebook: the analysis {module} / {analysis}; from the module"
        return text if text.startswith("# iris notebook") else head + "\n" + text
    text = template(ONE_ANALYSIS).read_text(encoding="utf-8")
    first, rest = text.split("\n", 1)
    first = first.replace("# iris notebook ", f"# iris notebook: the analysis {module} / {analysis}; ", 1)
    old = 'MODULE, ANALYSIS = "quantify", "spots"'
    if old not in rest:
        raise IrisError("IRIS's analysis notebook template has changed shape (MODULE, ANALYSIS)")
    rest = rest.replace(old, f"MODULE, ANALYSIS = {module!r}, {analysis!r}", 1)
    rest = rest.replace('app_title="IRIS: an analysis"', f'app_title="IRIS: {module} / {analysis}"', 1)
    return first + "\n" + rest


def prepare_analysis(root: Path, module: str, analysis: str) -> Path:
    """The workspace's one notebook of an analysis (notebooks/<module>-<analysis>.py), used for every
    image: the module's own notebook if it ships one, else IRIS's template. As IRIS made it, it is
    also kept in notebooks/.original/ for reference. A notebook that was changed since (by a person
    or an assistant) is the workspace's own and is never replaced; an untouched one follows a newer
    IRIS or module (the one before is kept in notebooks/.kept/)."""
    name = analysis_name(module, analysis)
    if not _NAME.match(name):
        raise IrisError(f"{name!r} is not a notebook name (letters, digits, - and _)")
    text = _analysis_text(root, module, analysis)
    folder = Path(root) / "notebooks"
    (folder / ORIGINALS).mkdir(parents=True, exist_ok=True)
    dest, original = folder / f"{name}.py", folder / ORIGINALS / f"{name}.py"
    if dest.exists():
        now = dest.read_text(encoding="utf-8")
        if original.exists():
            untouched = now == original.read_text(encoding="utf-8")
        else:  # (made before 5.21: untouched only if it is exactly what IRIS makes now)
            untouched = now == text
            if not untouched:
                original.write_text(text, encoding="utf-8")
        if not untouched or now == text:
            if not original.exists():
                original.write_text(text, encoding="utf-8")
            return dest
        (folder / ".kept").mkdir(exist_ok=True)
        dest.rename(folder / ".kept" / f"{name}.{dt.datetime.now():%Y%m%d_%H%M%S}.py")
    dest.write_text(text, encoding="utf-8")
    original.write_text(text, encoding="utf-8")
    return dest


def template(name: str) -> Path:
    with resources.as_file(resources.files("iris") / "notebooks" / f"{name}.py") as p:
        return Path(p)


def available(root: Path) -> dict[str, str]:
    """Notebooks that can be opened: IRIS's, and those in the workspace's notebooks/ folder."""
    out = {k: v for k, v in TEMPLATES.items() if k != "starter"}
    folder = Path(root) / "notebooks"
    for p in sorted(folder.glob("*.py")) if folder.is_dir() else []:
        if p.stem.count(".") == 0:  # (not a kept <name>.<date>.py)
            stamp = _stamp(p)
            what = stamp.split(";")[0].split(": ", 1)[1] if stamp.startswith("# iris notebook: ") else "your notebook"
            out.setdefault(p.stem, what)
    return out


NOT_NOTEBOOK_NAMES = ("iris", "iris_fast", "marimo", "numpy", "pandas")


def check_not_a_package(name: str) -> None:
    """A notebook is a Python file in the workspace's notebooks folder, and Python looks there first
    when a notebook imports something: one called iris.py would be loaded in place of IRIS by every
    notebook of the workspace."""
    if name.lower() in NOT_NOTEBOOK_NAMES:
        raise IrisError(
            f"A notebook cannot be called {name}: that is the name of a package the notebooks use, and Python "
            f"would load the notebook in its place. Choose another name (for example {name}_analysis)."
        )


def prepare(root: Path, name: str, reset: bool = False) -> Path:
    """The workspace's copy of notebook `name` (made from IRIS's version, or from the starter for
    a new name)."""
    if not name or not _NAME.match(name):
        raise IrisError(f"{name!r} is not a notebook name (letters, digits, - and _)")
    check_not_a_package(name)
    folder = Path(root) / "notebooks"
    folder.mkdir(exist_ok=True)
    dest = folder / f"{name}.py"
    src = template(name if name in TEMPLATES else "starter")
    if dest.exists() and not reset and name in TEMPLATES and name != "starter":
        # IRIS's own notebook from an older IRIS: replaced by this IRIS's (the old one is kept)
        reset = _stamp(dest) != _stamp(src)
    if dest.exists() and reset and name in TEMPLATES:
        (folder / ".kept").mkdir(exist_ok=True)
        dest.rename(folder / ".kept" / f"{name}.{dt.datetime.now():%Y%m%d_%H%M%S}.py")
    if not dest.exists():
        shutil.copyfile(src, dest)
    return dest


def _stamp(path: Path) -> str:
    """A notebook's first line when it says which IRIS's notebook it is ("# iris notebook ..."), else ""."""
    try:
        with path.open(encoding="utf-8") as f:
            line = f.readline().strip()
    except OSError:
        return ""
    return line if line.startswith("# iris notebook") else ""


MARIMO_RULES = """\
This is an IRIS workspace (HSV-1 nuclei: DAPI, ICP8, an optional marker such as Vimentin).
Load data with `from iris import notebook_data as nd`: `ws = nd.find_workspace()`, `nd.images(ws)`
(one row per image), `nd.load_analysis(ws, module, analysis)` (saved analyses), `nd.image_context(ws, name)`
(one image's channels, mask and per-nucleus table). Column meanings: `nd.counting_dictionary()` and
`nd.dictionary(ws, module, analysis)`; read them instead of guessing from a column's name. Show tables
with `nd.table(mo, df, ws=ws)` so their headers explain themselves. Per nucleus: `stage` is ICP8 free,
early, mid or late (mid + late = active replication); `icp8_pos` is the ICP8+ call; `cell_type` is NPC or
neuron when a marker channel is set; where nuclei overlap, `*_raw` columns hold undivided intensities.
"""


def marimo_config(root: Path) -> Path | None:
    """The workspace's .marimo.toml, written once if it has none: rules for marimo's own AI panel that
    tell it how IRIS's data is loaded and where the data dictionary is. A file that is already
    there is the person's: left as it is. Returns the file if it was written."""
    f = Path(root) / ".marimo.toml"
    if f.exists():
        return None
    try:
        f.write_text('[ai]\nrules = """\n' + MARIMO_RULES + '"""\n', encoding="utf-8")
    except OSError:
        return None
    return f


def command(path: Path, root: Path, edit: bool = False, mcp: bool = False, port: int | None = None,
            browser: bool = True) -> list[str]:  # fmt: skip
    """The marimo command for a notebook of the workspace at root."""
    marimo_config(Path(root))
    # (-P: a file named iris.py in the folder this starts in must not be imported as IRIS by the notebook)
    argv = [sys.executable, "-P", "-m", "marimo", "edit" if edit else "run", str(path)]
    if Path(path).is_file():
        argv += ["--watch"]  # a notebook an assistant (or an editor) saves is shown at once
    if port:
        argv += ["--port", str(port)]
    if not browser:
        argv += ["--headless"]
    if mcp:
        if not edit:
            raise IrisError("--mcp works with --edit (marimo's MCP server serves notebooks being edited)")
        argv += ["--mcp", "--no-token"]
    return argv + ["--", "--workspace", str(Path(root).resolve())]


def launch(root: Path, name: str, edit: bool = False, mcp: bool = False, wait: bool = True, **kw):
    """Open notebook `name` of the workspace; returns the process (wait=False) or its exit code."""
    path = prepare(root, name)
    argv = command(path, root, edit=edit, mcp=mcp, **kw)
    proc = subprocess.Popen(argv, cwd=str(root))
    return proc.wait() if wait else proc


# ---- from the app: one server per notebook, shown in a window of its own -----------------------------
_OPEN: dict[tuple[str, str, bool], tuple[subprocess.Popen, str]] = {}
_SERVES: dict[tuple[str, str, bool], set[str]] = {}  # the notebook files each server found when it started
_EARLIER: list[subprocess.Popen] = []  # servers replaced by a newer one; the windows open on them still use them


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_until_up(port: int, proc: subprocess.Popen, timeout: float = 60) -> None:
    import socket
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if proc.poll() is not None:
            raise IrisError(f"marimo stopped (exit {proc.returncode}) before the notebook opened")
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.25)
    raise IrisError(f"marimo did not start within {timeout:.0f} s")


def serve(root: Path, name: str | None = None, edit: bool = False, quiet: bool = False) -> str:
    """The address of notebook `name` of the workspace (None: the list of its notebooks), from the
    workspace's notebook server: one per workspace (marimo run on its notebooks/ folder; with edit,
    marimo edit), started on first use and reused, local to this computer, with a token only this
    IRIS knows. IRIS's own notebooks are copied in first. Stopped by stop_all()."""
    import secrets

    root = Path(root).resolve()
    for own in ("analysis", "measure"):
        prepare(root, own)
    if name is not None:
        prepare(root, name)
    folder = root / "notebooks"
    key = (str(root), "*", edit)
    proc, url = _OPEN.get(key, (None, ""))
    alive = proc is not None and proc.poll() is None
    if alive and not edit and name is not None and f"{name}.py" not in _SERVES.get(key, set()):
        # `marimo run FOLDER` serves the notebooks that were in the folder when it started: one made
        # since (an analysis opened for the first time, a notebook an assistant wrote) answers "File
        # not found", an empty window. A new server finds it; the one before keeps running for the
        # windows that are open on it.
        _EARLIER.append(proc)
        alive = False
    if not alive:
        port, token = _free_port(), secrets.token_urlsafe(24)
        have = {p.name for p in folder.glob("*.py")}  # (before it starts: what it is sure to find)
        live = edit and has_mcp()  # marimo's own MCP server, for AI apps (live_server; reached through iris mcp)
        argv = command(folder, root, edit=edit, mcp=live, port=port, browser=False)
        if "--no-token" in argv:
            argv.remove("--no-token")  # (the app's server always has a token)
        cut = argv.index("--")
        argv[cut:cut] = ["--token-password-file", "-"]
        out = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL} if quiet else {}
        proc = _popen(argv, cwd=str(root), stdin=subprocess.PIPE, **out)  # (quiet: nothing on this process's stdout)
        proc.stdin.write(token.encode())
        proc.stdin.close()
        _wait_until_up(port, proc)
        url = f"http://127.0.0.1:{port}/?access_token={token}"
        _OPEN[key] = (proc, url)
        _SERVES[key] = have
        if live:
            _record_live(root, port, token, proc.pid)
    return url + (f"&file={name}.py" if name else "")


# ---- marimo's MCP server: what AI apps (Claude Desktop, OpenCode, ...) see of the open notebooks -------
# `marimo edit --mcp` serves marimo's own tools (the notebooks open now, their cells, outputs, errors,
# variables) at http://127.0.0.1:<port>/mcp/server. AI apps do not connect there themselves: they are
# connected to IRIS (iris mcp, a program they start), which passes those tools on (mcp_server:
# notebook_live_tools, notebook_live_call). So there is nothing more to set up in the AI app, the
# address and its token stay on this computer, and it works for apps that only start programs.
LIVE_FILE = "notebook_server.json"  # in the workspace's iris-data/: the edit server running now
_LIVE_FILES: list[Path] = []  # (those this process wrote: removed when it stops its servers)


def has_mcp() -> bool:
    """marimo's MCP server needs the `mcp` package (IRIS installs it for its own MCP server)."""
    import importlib.util

    return importlib.util.find_spec("mcp") is not None


def _record_live(root: Path, port: int, token: str, pid: int) -> None:
    import json

    f = Path(root) / "iris-data" / LIVE_FILE
    try:
        f.parent.mkdir(exist_ok=True)
        safewrite.write_text(f, json.dumps({"port": port, "token": token, "pid": pid}))
        _LIVE_FILES.append(f)
    except OSError:
        pass


def live_server(root: Path, start: bool = True) -> dict:
    """The workspace's notebook server that AI apps can look into: {"mcp": its MCP address, "token",
    "open": the address a person opens the notebooks at, "started_now": bool}. The one IRIS's app
    started for editing if it is running; else, with start, one is started here (nobody has a notebook
    open in it yet: give the person the "open" address)."""
    import json
    import socket

    root = Path(root).resolve()
    f = root / "iris-data" / LIVE_FILE
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        with socket.create_connection(("127.0.0.1", int(d["port"])), timeout=1):
            pass
        started = False
    except (OSError, ValueError, KeyError):
        if not start:
            raise IrisError("No notebook is open for editing in IRIS (Home > Results, then Edit).") from None
        if not has_mcp():
            raise IrisError("marimo's MCP server needs the `mcp` package, which this IRIS does not have.") from None
        serve(root, edit=True, quiet=True)
        d = json.loads(f.read_text(encoding="utf-8"))
        started = True
    base = f"http://127.0.0.1:{d['port']}"
    return {"mcp": f"{base}/mcp/server", "token": d["token"], "open": f"{base}/?access_token={d['token']}",
            "started_now": started}  # fmt: skip


def app_window_command(url: str) -> list[str] | None:
    """A browser started as a plain app window (no tabs or address bar): Edge or Chrome, which
    nearly every Windows and Mac has; None if neither is found."""
    import os

    cands = []
    if sys.platform == "win32":
        for base in (
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("PROGRAMFILES"),
            os.environ.get("LOCALAPPDATA"),
        ):
            if base:
                cands += [Path(base) / "Microsoft/Edge/Application/msedge.exe",
                          Path(base) / "Google/Chrome/Application/chrome.exe"]  # fmt: skip
    elif sys.platform == "darwin":
        cands += [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                  Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]  # fmt: skip
    else:
        cands += [Path(p) for p in (shutil.which(n) for n in ("microsoft-edge", "google-chrome", "chromium",
                                                               "chromium-browser")) if p]  # fmt: skip
    exe = next((p for p in cands if p.is_file()), None)
    if exe is None:
        return None
    # A browser profile of IRIS's own: the window is then a process IRIS started (with the person's
    # usual profile, the browser hands the address to the one already running and exits), so IRIS
    # can close it when it closes (stop_all).
    from iris.usersettings import settings_path

    profile = settings_path().parent / "notebook-browser"
    return [str(exe), f"--app={url}", "--new-window", f"--user-data-dir={profile}", "--no-first-run",
            "--no-default-browser-check"]  # fmt: skip


_WINDOWS: list[subprocess.Popen] = []  # the notebook windows this IRIS opened


def _popen(argv: list[str], **kw) -> subprocess.Popen:
    """Start a process IRIS can stop together with everything it starts (kill_tree)."""
    if sys.platform == "win32":
        kw.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        kw.setdefault("start_new_session", True)  # its own process group
    return subprocess.Popen(argv, **kw)


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop a process and the processes it started (marimo's kernels, a browser's helpers): on
    Windows, terminate() alone leaves those running."""
    import os
    import signal

    if proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (OSError, ProcessLookupError):
        pass
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass


def show(url: str, quiet: bool = False) -> bool:
    """Open the address in an app window IRIS can close again (True), else in the default browser
    (False: that tab stays open when IRIS closes, and says the notebook has stopped). quiet: the
    window's process writes nothing to this process's output (iris mcp: stdout is the protocol)."""
    import webbrowser

    argv = app_window_command(url)
    if argv:
        out = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL} if quiet else {}
        _WINDOWS.append(_popen(argv, **out))
        return True
    webbrowser.open(url)
    return False


def open_for_person(root: Path, name: str | None = None, analysis: tuple[str, str] | None = None,
                    edit: bool = False, quiet: bool = True) -> dict:  # fmt: skip
    """Open a notebook of the workspace for the person, the way IRIS's app opens a report: from the
    workspace's notebook server (serve), in a window of its own (show). By default as a report
    (marimo run): controls and results, the code hidden. edit: to change it (marimo edit; the code
    shows). name None and no analysis: the list of the workspace's notebooks. analysis (module,
    analysis): that analysis's notebook, made the first time. Used by assistants (the tool
    open_notebook), so nothing is written to this process's output."""
    root = Path(root).resolve()
    if analysis is not None:
        name = prepare_analysis(root, *analysis).stem
    elif name is not None:
        name = name[:-3] if name.endswith(".py") else name
        if name not in available(root):
            raise IrisError(f"no notebook {name} in this workspace: one of {', '.join(sorted(available(root)))}")
    own_window = show(serve(root, name, edit=edit, quiet=quiet), quiet=quiet)
    return {
        "notebook": name or "(the list of the workspace's notebooks)",
        "file": f"notebooks/{name}.py" if name else "notebooks/",
        "mode": "edit: the code shows and can be changed" if edit else "report: controls and results, the code hidden",
        "opened_in": "a window of its own, on the person's screen"
        if own_window
        else "the person's default browser (no Edge or Chrome was found for a window of its own)",
        "stays_open": "until the AI app that started IRIS closes (or iris mcp ends)",
    }


def stop_all() -> None:
    """Close the notebook windows this IRIS opened and stop its notebook servers, with everything
    they started."""
    for win in _WINDOWS:
        kill_tree(win)
    _WINDOWS.clear()
    for proc in [p for p, _ in _OPEN.values()] + _EARLIER:
        kill_tree(proc)
    _OPEN.clear()
    _SERVES.clear()
    _EARLIER.clear()
    for f in _LIVE_FILES:
        with contextlib.suppress(OSError):
            f.unlink()
    _LIVE_FILES.clear()


atexit.register(stop_all)  # (also when IRIS ends without its window's close: a crash, the terminal)
