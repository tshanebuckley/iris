"""recap Setup: downloads what recap needs into a kit next to itself, installs it, and copies itself
with the kit to a flash drive, so other computers install with no internet.

    recap Setup(.exe)          the app (a window)
    recap-setup --help         the same from a terminal (download, install, copy, list)

The kit is the folder `recap-kit/` next to the app:

    recap-kit/kit.json                 what is in it: the release, each file's size and SHA-256
    recap-kit/<system>/                recap's bundle (a zip from the release) and the setup app
                                       for that system

Online, Setup downloads the parts that are missing (each checked against its SHA-256, resumed if
interrupted) from the GitHub release of recap (the repository named in REPO, or --repo). Offline, it installs
from the kit alone. Installing runs the bundle's own installer (install.ps1 / install.sh: recap
and its StarDist model) into a folder named for the version installed. (Cellpose and its add-on were
removed in 5.14; recap's own chat, its built-in AI model and llama.cpp's GPU build in 5.17: recap is
used from AI apps such as Claude instead, and Setup installs nothing for them.)

When a job ends, Setup says so in a message box: installed (and where), or what stopped it.

Only the Python standard library (tkinter for the window), so PyInstaller makes one small app per
system (packaging/setup/build.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

SETUP_VERSION = "1.2.0"
REPO = "@REPO@"  # owner/repo of recap's releases (filled in when the app is built; or --repo)
API = "https://api.github.com"
SYSTEMS = {"win-64": "Windows", "osx-arm64": "Mac (Apple silicon)", "linux-64": "Linux"}
SETUP_ASSET = {"win-64": "recap-setup-windows.exe", "osx-arm64": "recap-setup-macos.zip",
               "linux-64": "recap-setup-linux"}  # fmt: skip
COMPONENTS = {  # name: (label, what it is)
    "recap": ("recap", "the app, Python, StarDist (with its model), napari"),
}
GONE = ("ai-model", "ai-gpu")  # components of Setup before 1.2 (recap's own chat): accepted by --with, ignored
DEFAULT = ("recap",)  # --with's default
CHUNK = 1 << 20


class SetupError(RuntimeError):
    """Something a person can act on: said in words."""


def this_system() -> str:
    if sys.platform == "win32":
        return "win-64"
    if sys.platform == "darwin":
        return "osx-arm64"
    return "linux-64"


def app_folder() -> Path:
    """The folder that holds the app (and its kit): next to the .exe / the .app / the script."""
    exe = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()
    for parent in exe.parents:
        if parent.suffix == ".app":  # (Mac: recap Setup.app/Contents/MacOS/recap Setup)
            return parent.parent
    return exe.parent


def default_target(system: str | None = None) -> Path:
    """Where recap's own installers put it (install.ps1 / install.sh)."""
    system = system or this_system()
    if system == "win-64":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "recap" / "{version}"
    if system == "osx-arm64":
        return Path.home() / "Applications" / "recap-{version}"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "recap" / "{version}"


# ---- what to fetch ------------------------------------------------------------------------------
@dataclass
class Part:
    """One file of the kit."""

    component: str
    system: str  # a system, or "common"
    name: str
    url: str
    size: int | None = None
    sha256: str | None = None

    @property
    def rel(self) -> str:
        return f"{self.system}/{self.name}"


@dataclass
class Release:
    repo: str
    tag: str
    version: str
    assets: dict[str, dict] = field(default_factory=dict)  # name: {url, size, sha256}


def _get(url: str, timeout: float = 30, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"recap-setup/{SETUP_VERSION}", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (https addresses of this file)
        return r.read()


def online(timeout: float = 5) -> bool:
    try:
        _get(f"{API}/rate_limit" if API.startswith("https://api.github.com") else API, timeout=timeout)
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def usable(release: Release, system: str) -> bool:
    """Whether a release has recap itself for this system (a release whose build failed has not)."""
    return f"recap-{release.version}-{system}.zip" in release.assets


def newest_usable(repo: str, systems: list[str], api: str | None = None, look: int = 10) -> Release | None:
    """The newest release with recap for every one of these systems. A release whose build failed
    carries only some of its files (v5.7.0 had the Setup apps and nothing else), and installing
    from it stops with "has no recap-<version>-<system>.zip"; Setup then offers this one instead."""
    url = f"{api or API}/repos/{repo}/releases?per_page={look}"
    try:
        rels = json.loads(_get(url, headers={"Accept": "application/vnd.github+json"}))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    for rel in rels:
        if rel.get("draft"):
            continue
        r = _release(repo, rel)
        if all(usable(r, s) for s in systems):
            return r
    return None


def _release(repo: str, rel: dict) -> Release:
    """One of GitHub's releases, as recap Setup uses it."""
    assets = {}
    for a in rel.get("assets", []):
        digest = a.get("digest") or ""
        assets[a["name"]] = {"url": a["browser_download_url"], "size": a.get("size"),
                             "sha256": digest.split(":", 1)[1] if digest.startswith("sha256:") else None}  # fmt: skip
    tag = rel["tag_name"]
    # The version is the one in the bundles' names (recap-<version>-<system>.zip): a release candidate's
    # tag (v5.16.0-rc.1) is not the version its files were built as (5.16.0). Without bundles: the tag's.
    import re

    built = sorted(
        {m.group(1) for n in assets if (m := re.fullmatch(r"recap-(.+)-(?:win-64|osx-arm64|linux-64)\.zip", n))}
    )
    return Release(repo, tag, built[-1] if built else tag.lstrip("v"), assets)


def release_to_install(repo: str, tag: str | None, systems: list[str], say=lambda msg: None) -> Release:
    """The release to install from: the one asked for, the latest, or — when the latest has no files
    for these systems because its build failed — the newest release that has them."""
    rel = find_release(repo, tag)
    if tag or all(usable(rel, s) for s in systems):
        return rel
    older = newest_usable(repo, systems)
    missing = ", ".join(SYSTEMS[s] for s in systems if not usable(rel, s))
    if older is None or older.tag == rel.tag:
        raise SetupError(
            f"recap {rel.version}'s release has no files for {missing}: they were not built (or are still "
            "being built). Try again later, or --tag an earlier version."
        )
    say(f"recap {rel.version}'s release has no files for {missing} (its build failed): installing "
        f"{older.version}, the newest version that has them.")  # fmt: skip
    return older


def find_release(repo: str, tag: str | None = None, api: str | None = None) -> Release:
    """recap's release (the latest, or `tag`): its files with sizes and SHA-256 (GitHub's digests)."""
    url = f"{api or API}/repos/{repo}/releases/" + (f"tags/{tag}" if tag else "latest")
    try:
        rel = json.loads(_get(url, headers={"Accept": "application/vnd.github+json"}))
    except urllib.error.HTTPError as e:
        raise SetupError(f"no release {tag or '(latest)'} of {repo} on GitHub ({e.code})") from e
    except (urllib.error.URLError, OSError) as e:
        raise SetupError(f"GitHub cannot be reached ({e}): offline, Setup installs from its kit") from e
    return _release(repo, rel)


def plan(release: Release, systems: list[str], components: list[str]) -> list[Part]:
    """The kit's files for these systems and components."""
    v, parts = release.version, []

    def asset(component: str, system: str, name: str) -> None:
        a = release.assets.get(name)
        if a is None:
            older = newest_usable(release.repo, [system])
            instead = (f" recap {older.version} ({older.tag}) has them: use --tag {older.tag}"
                       if older is not None and older.tag != release.tag else "")  # fmt: skip
            raise SetupError(
                f"recap {release.version}'s release has no {name}: its files for {SYSTEMS[system]} were not "
                f"built (or are still being built).{instead}"
            )
        parts.append(Part(component, system, name, a["url"], a["size"], a["sha256"]))

    for system in systems:
        asset("recap", system, f"recap-{v}-{system}.zip")
        if SETUP_ASSET[system] in release.assets:  # (the app for that system, for a flash drive)
            asset("setup", system, SETUP_ASSET[system])
    return parts


# ---- the kit --------------------------------------------------------------------------------------
class Kit:
    """recap-kit/ next to the app: its files and kit.json (what they are)."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.meta_path = self.folder / "kit.json"
        self.meta = json.loads(self.meta_path.read_text(encoding="utf-8")) if self.meta_path.is_file() else {}

    @property
    def version(self) -> str | None:
        return self.meta.get("version")

    def parts(self) -> list[Part]:
        return [Part(**p) for p in self.meta.get("parts", [])]

    def path(self, part: Part) -> Path:
        return self.folder / part.system / part.name

    def has(self, part: Part) -> bool:
        p = self.path(part)
        return p.is_file() and (part.size is None or p.stat().st_size == part.size)

    def missing(self, parts: list[Part]) -> list[Part]:
        return [p for p in parts if not self.has(p)]

    def record(self, release: Release, parts: list[Part]) -> None:
        known = {p.rel: p for p in self.parts()} if self.meta.get("version") == release.version else {}
        for p in parts:
            known[p.rel] = p
        self.meta = {"repo": release.repo, "tag": release.tag, "version": release.version,
                     "setup": SETUP_VERSION, "parts": [asdict(p) for p in known.values()]}  # fmt: skip
        self.folder.mkdir(parents=True, exist_ok=True)
        self.meta_path.write_text(json.dumps(self.meta, indent=2), encoding="utf-8")

    def find(self, component: str, system: str) -> list[Part]:
        return [p for p in self.parts() if p.component == component and p.system == system and self.has(p)]

    def available(self, system: str) -> dict[str, bool]:
        """Which components this kit can install on `system` without internet."""
        return {c: bool(self.find(c, system)) for c in COMPONENTS}


def sha256_of(path: Path, progress: Callable[[int, int], None] | None = None) -> str:
    h, done, total = hashlib.sha256(), 0, path.stat().st_size
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return h.hexdigest()


def download(part: Part, dest: Path, progress: Callable[[int, int], None] | None = None,
             cancelled: Callable[[], bool] = lambda: False) -> Path:  # fmt: skip
    """Download a part (resuming a .partial file), then check its size and SHA-256."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".partial")
    done = tmp.stat().st_size if tmp.exists() else 0
    headers = {"User-Agent": f"recap-setup/{SETUP_VERSION}"}
    if done:
        headers["Range"] = f"bytes={done}-"
    req = urllib.request.Request(part.url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            if done and r.status != 206:  # (the server does not resume: start again)
                done = 0
            total = part.size or (int(r.headers.get("Content-Length", 0)) + done) or 0
            with open(tmp, "ab" if done else "wb") as f:
                while chunk := r.read(CHUNK):
                    if cancelled():
                        raise SetupError("cancelled (the download resumes next time)")
                    f.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
    except urllib.error.URLError as e:
        raise SetupError(f"could not download {part.name} ({e}); it resumes next time") from e
    if part.size is not None and tmp.stat().st_size != part.size:
        raise SetupError(f"{part.name}: {tmp.stat().st_size} bytes, expected {part.size}; download it again")
    if part.sha256 and sha256_of(tmp) != part.sha256:
        tmp.unlink()
        raise SetupError(f"{part.name}: its SHA-256 differs from the release's: deleted, download it again")
    tmp.replace(dest)
    return dest


def fill(
    kit: Kit,
    release: Release,
    parts: list[Part],
    say: Callable[[str], None] = print,
    progress: Callable[[str, int, int], None] | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> None:
    """Download the kit's missing parts."""
    todo = kit.missing(parts)
    kit.record(release, parts)
    for i, part in enumerate(todo, 1):
        size = f" ({part.size / 2**30:.2f} GiB)" if part.size else ""
        say(f"[{i}/{len(todo)}] {part.name}{size} for {SYSTEMS.get(part.system, 'every system')}")
        download(part, kit.path(part), (lambda d, t, n=part.name: progress(n, d, t)) if progress else None, cancelled)
    say("The kit is complete." if todo else "The kit already has everything.")


# ---- installing -------------------------------------------------------------------------------------
def unzip(archive: Path, dest: Path) -> Path:
    """Unzip (keeping the scripts executable) and return the folder at its top."""
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            out = z.extract(info, dest)
            mode = info.external_attr >> 16
            if mode and not info.is_dir() and os.name != "nt":
                os.chmod(out, mode & 0o777)
        tops = {Path(n).parts[0] for n in z.namelist() if n.strip("/")}
    return dest / tops.pop() if len(tops) == 1 else dest


def joined(files: list[Path], whole: Path) -> Path:
    """One file from a release file's parts (NAME.part1ofN ... in order); a single whole file as it is."""
    if len(files) == 1 and ".part" not in files[0].name:
        return files[0]
    with open(whole, "wb") as out:
        for f in files:
            with open(f, "rb") as src:
                shutil.copyfileobj(src, out, 16 * 2**20)
    return whole


def launcher(target: Path, system: str) -> Path:
    return target / ("recap.bat" if system == "win-64" else "recap")


def run(argv: list[str], say: Callable[[str], None], env: dict | None = None) -> int:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                            env=env, creationflags=flags)  # fmt: skip
    for line in proc.stdout:
        say(line.rstrip())
    return proc.wait()


def target_for(target: Path | str, version: str | None) -> Path:
    """The folder to install into: `{version}` in it is the version being installed, so the folder
    is always named for the recap that is in it."""
    return Path(str(target).replace("{version}", version or "recap"))


def install(kit: Kit, target: Path, components: list[str] | None = None, system: str | None = None,
            say: Callable[[str], None] = print, work: Path | None = None) -> Path:  # fmt: skip
    """Install recap into `target` from the kit. Returns the folder it is in. (`components`: kept for
    callers of Setup before 1.2; only recap is installed.)"""
    system = system or this_system()
    if not kit.find("recap", system):
        raise SetupError(f"the kit has no recap for {SYSTEMS[system]}: download it first (online)")
    target = target_for(target, kit.version)
    tmp = Path(tempfile.mkdtemp(prefix="recap-setup-", dir=work))
    try:
        say(f"Unpacking recap {kit.version}...")
        bundle = unzip(kit.path(kit.find("recap", system)[0]), tmp)
        # (RECAP_QUIET_INSTALL: the bundle's installer shows no message of its own; Setup says how it went)
        env = {**os.environ, "RECAP_NO_ICON": os.environ.get("RECAP_NO_ICON", ""), "RECAP_QUIET_INSTALL": "1"}
        if system == "win-64":
            argv = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(bundle / "install.ps1"),
                    str(target)]  # fmt: skip
        else:
            argv = ["/bin/sh", str(bundle / "install.sh"), str(target)]
        last: list[str] = []  # (what the installer said last: the reason, when it stops)

        def heard(line: str) -> None:
            say(line)
            if line.strip():
                last.append(line.strip())

        if run(argv, heard, env) != 0:
            why = " ".join(last[-2:])[-400:] or "it gave no reason"
            raise SetupError(f"recap's installer stopped: {why}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not launcher(target, system).is_file():
        raise SetupError(f"recap's installer ended without making {launcher(target, system)}")
    say(f"recap {kit.version} is installed in {target}.")
    return target


def copy_to(kit: Kit, dest: Path, systems: list[str], say: Callable[[str], None] = print,
            progress: Callable[[str, int, int], None] | None = None) -> Path:  # fmt: skip
    """Copy the app(s) and the kit to a folder (a flash drive): there, Setup installs offline."""
    dest = Path(dest)
    out = dest / "recap-kit"
    files = [p for p in kit.parts() if (p.system in systems or p.system == "common") and kit.has(p)]
    total = sum(kit.path(p).stat().st_size for p in files)
    need = total + 50 * 2**20
    free = shutil.disk_usage(dest).free
    if free < need:
        raise SetupError(f"{dest} has {free / 2**30:.1f} GiB free; the kit needs {need / 2**30:.1f} GiB")
    done = 0
    for p in files:
        src, dst = kit.path(p), out / p.system / p.name
        if dst.is_file() and dst.stat().st_size == src.stat().st_size:
            done += src.stat().st_size
            continue
        say(f"Copying {p.name}...")
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(src, "rb") as fi, open(dst, "wb") as fo:
            while chunk := fi.read(8 * CHUNK):
                fo.write(chunk)
                done += len(chunk)
                if progress:
                    progress("copying", done, total)
    shutil.copy2(kit.meta_path, out / "kit.json")
    for p in files:  # the app for each system, next to the kit
        if p.component == "setup":
            src = out / p.system / p.name
            target = dest / p.name
            shutil.copy2(src, target)
            if p.name.endswith(".zip"):  # (Mac: the app zipped, to keep it whole)
                unzip(src, dest)
    me = app_folder()
    if getattr(sys, "frozen", False):  # (this app too, if the kit did not bring one for this system)
        mine = Path(sys.executable)
        app = next((p for p in mine.parents if p.suffix == ".app"), None)
        if app is not None and not (dest / app.name).exists():
            shutil.copytree(app, dest / app.name, symlinks=True)
        elif app is None and not (dest / mine.name).exists():
            shutil.copy2(mine, dest / mine.name)
    say(f"Copied to {dest} ({total / 2**30:.1f} GiB). Run recap Setup there to install without internet."
        if me != dest else "Done.")  # fmt: skip
    return out


# ---- the window ----------------------------------------------------------------------------------
def gui(kit_folder: Path, repo: str) -> None:  # pragma: no cover (needs a screen; tested by hand)
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    kit = Kit(kit_folder)
    system = this_system()
    events: queue.Queue = queue.Queue()
    state = {"release": None, "online": False, "busy": False, "cancel": False, "auto_target": None}
    template = str(default_target(system))  # (with {version}: filled in with the version to be installed)

    root = tk.Tk()
    root.title(f"recap Setup {SETUP_VERSION}")
    root.minsize(640, 560)
    try:
        icon = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "recap.png"
        root.iconphoto(True, tk.PhotoImage(file=str(icon)))
    except (tk.TclError, OSError):
        pass
    pad = {"padx": 10, "pady": 4}
    head = ttk.Label(root, text="recap Setup", font=("TkDefaultFont", 14, "bold"))
    head.pack(anchor="w", **pad)
    status = ttk.Label(root, text="Looking for recap's latest release...")
    status.pack(anchor="w", **pad)

    what = ttk.Label(root, text="Installs recap: " + COMPONENTS["recap"][1] + ".")
    what.pack(anchor="w", **pad)

    where = ttk.Frame(root)
    where.pack(fill="x", **pad)
    ttk.Label(where, text="Install into:").pack(side="left")
    target_var = tk.StringVar(value="")
    ttk.Entry(where, textvariable=target_var).pack(side="left", fill="x", expand=True, padx=6)
    ttk.Button(where, text="Browse...", command=lambda: target_var.set(
        filedialog.askdirectory() or target_var.get())).pack(side="left")  # fmt: skip

    others = ttk.LabelFrame(root, text="Download for offline use (a flash drive for other computers)")
    others.pack(fill="x", **pad)
    sys_vars = {}
    for s, name in SYSTEMS.items():
        var = tk.BooleanVar(value=(s == system))
        sys_vars[s] = var
        ttk.Checkbutton(others, text=name + (" (this computer)" if s == system else ""), variable=var).pack(
            side="left", padx=8)  # fmt: skip

    buttons = ttk.Frame(root)
    buttons.pack(fill="x", **pad)
    bar = ttk.Progressbar(root, mode="determinate", maximum=1000)
    bar.pack(fill="x", **pad)
    log = tk.Text(root, height=12, wrap="word")
    log.pack(fill="both", expand=True, **pad)

    def say(text):
        events.put(("say", text))

    def prog(name, done, total):
        events.put(("progress", (done, total)))

    def comps():
        return list(DEFAULT)

    def systems():
        return [s for s, v in sys_vars.items() if v.get()] or [system]

    def refresh():
        have = kit.available(system)
        rel = state["release"]
        # the version that Install would install now: the release's online, else the kit's
        version = rel.version if rel is not None else kit.version
        mark = "in the kit" if have.get("recap") and (rel is None or kit.version == rel.version) else (
            "will download" if state["online"] else "not in the kit")  # fmt: skip
        what.configure(text=f"Installs recap{' ' + version if version else ''}: {COMPONENTS['recap'][1]}  [{mark}]")
        # the folder follows that version until the person types or browses to another one
        if target_var.get() in ("", state["auto_target"]):
            state["auto_target"] = str(target_for(template, version)) if version else ""
            target_var.set(state["auto_target"])
        if rel is not None:
            status.configure(text=f"Online: recap {rel.version} ({rel.repo}). Kit: {kit.folder}")
        elif kit.version:
            status.configure(text=f"Offline: installs recap {kit.version} from the kit ({kit.folder})")
        else:
            status.configure(text="Offline and no kit here: connect to the internet, or run Setup from a flash "
                                  "drive that has its kit")  # fmt: skip

    def job(fn, what_for="This"):
        """Run fn in a thread. It returns what to tell the person when it is done; when it stops,
        the reason is told instead (a message box either way: `finished`)."""
        if state["busy"]:
            return
        state["busy"], state["cancel"] = True, False

        def go():
            said, failed = None, None
            try:
                said = fn()
            except SetupError as e:
                failed = str(e)
            except Exception as e:  # noqa: BLE001 (shown to the person)
                failed = f"{type(e).__name__}: {e}"
            if failed:
                say(f"Stopped: {failed}")
            events.put(("done", (what_for, said, failed)))

        threading.Thread(target=go, daemon=True).start()

    def need_release():
        if state["release"] is None:
            raise SetupError("offline: Setup can only use what is in its kit")
        return state["release"]

    # (the window's fields are read here, in the window's thread, before a job's own thread starts)
    def do_download(wanted):
        rel = need_release()
        fill(kit, rel, plan(rel, wanted, comps()), say, prog, lambda: state["cancel"])
        return f"recap {rel.version} is downloaded into the kit ({kit.folder}), for: " + ", ".join(
            SYSTEMS[s] for s in wanted)  # fmt: skip

    def do_install(typed):
        rel = state["release"]
        if rel is not None:
            fill(kit, rel, plan(rel, [system], comps()), say, prog, lambda: state["cancel"])
        now = Kit(kit.folder)  # (the kit as it is after the download: its version is the one installed)
        # a folder Setup proposed is named again for the version installed; one the person chose is kept
        chosen_folder = template if typed in ("", state["auto_target"]) else typed
        where = install(now, Path(chosen_folder), comps(), system, say)
        return f"recap {now.version} is installed in\n{where}\n\nOpen it from the recap icon on the desktop."

    def do_copy():
        dest = filedialog.askdirectory(title="Copy recap Setup and its kit to (e.g. a flash drive)")
        if dest:
            wanted = systems()

            def go():
                copy_to(kit, Path(dest), wanted, say, prog)
                return f"recap Setup and its kit are copied to {dest}."

            job(go, "Copying")

    def finished(what_for, said, failed):
        if failed and state["cancel"]:
            status.configure(text=f"{what_for} was cancelled.")
        elif failed:
            status.configure(text=f"{what_for} did NOT finish: {failed}")
            messagebox.showerror("recap Setup", f"{what_for} did not finish.\n\n{failed}\n\nThe details are in "
                                 "Setup's window.")  # fmt: skip
        elif said:
            status.configure(text=said.splitlines()[0] + " " + " ".join(said.splitlines()[1:2]))
            messagebox.showinfo("recap Setup", said)

    for text, fn in (
        (
            "Install",
            lambda: (lambda typed: job(lambda: do_install(typed), "Installing recap"))(target_var.get().strip()),
        ),
        (
            "Download for offline use",
            lambda: (lambda wanted: job(lambda: do_download(wanted), "The download"))(systems()),
        ),
        ("Copy to a flash drive...", do_copy),
        ("Cancel", lambda: state.update(cancel=True)),
    ):
        ttk.Button(buttons, text=text, command=fn).pack(side="left", padx=4)  # fmt: skip

    def pump():
        while not events.empty():
            kind, value = events.get()
            if kind == "say":
                log.insert("end", value + "\n")
                log.see("end")
            elif kind == "progress":
                done, total = value
                bar["value"] = 1000 * done / total if total else 0
            elif kind == "done":
                state["busy"] = False
                bar["value"] = 0
                kit.__init__(kit.folder)
                refresh()
                finished(*value)
            elif kind == "release":
                state["release"], state["online"] = value, value is not None
                refresh()
        root.after(100, pump)

    def look_up():
        try:
            events.put(("release", release_to_install(repo, None, [system], say)))
        except SetupError as e:
            events.put(("release", None))
            say(str(e))

    threading.Thread(target=look_up, daemon=True).start()
    refresh()
    root.after(100, pump)
    root.protocol("WM_DELETE_WINDOW", lambda: (not state["busy"] or messagebox.askyesno(
        "recap Setup", "Stop and close? Downloads resume next time.")) and root.destroy())  # fmt: skip
    root.mainloop()


# ---- the command line ---------------------------------------------------------------------------
def _console() -> None:
    """The app is built as a window app (no console of its own): from a terminal, write to that
    terminal (Windows: attach to it), else to recap-setup.log in the temp folder."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    out = None
    if sys.platform == "win32":
        try:
            import ctypes

            if ctypes.windll.kernel32.AttachConsole(-1):  # (ATTACH_PARENT_PROCESS)
                out = open("CONOUT$", "w", encoding="utf-8", errors="replace")  # noqa: SIM115
        except (AttributeError, OSError):
            out = None
    if out is None:
        out = open(Path(tempfile.gettempdir()) / "recap-setup.log", "a", encoding="utf-8")  # noqa: SIM115
    sys.stdout = sys.stdout or out
    sys.stderr = sys.stderr or out


def main(argv: list[str] | None = None) -> int:
    _console()
    ap = argparse.ArgumentParser(prog="recap-setup", description="Install recap, and keep an offline kit of it.")
    ap.add_argument("--version", action="version", version=f"recap Setup {SETUP_VERSION}")
    ap.add_argument("--repo", default=os.environ.get("RECAP_SETUP_REPO", REPO), help="owner/repo of recap's releases")
    ap.add_argument("--tag", help="a release (default: the latest)")
    ap.add_argument("--kit", type=Path, default=app_folder() / "recap-kit", help="the kit folder")
    ap.add_argument("--with", dest="components", default=",".join(DEFAULT),
                    help=f"components: {', '.join(COMPONENTS)} (comma-separated; recap always; "
                    f"default: {', '.join(DEFAULT)})")  # fmt: skip
    ap.add_argument("--system", action="append", choices=list(SYSTEMS),
                    help="for --download / --copy-to: the systems to keep (default: this one)")  # fmt: skip
    ap.add_argument("--list", action="store_true", help="what the kit has, and the release")
    ap.add_argument("--download", action="store_true", help="download the missing parts into the kit")
    ap.add_argument("--install", nargs="?", const="", metavar="FOLDER", help="install (default folder: recap's own)")
    ap.add_argument("--copy-to", type=Path, metavar="FOLDER", help="copy Setup and its kit there (a flash drive)")
    a = ap.parse_args(argv)
    if a.repo.startswith("@"):
        a.repo = "OWNER/REPO"
    asked = [c.strip() for c in a.components.split(",") if c.strip()]
    for c in asked:
        if c in GONE:
            print(f"--with {c}: no longer part of recap (its own chat was removed in 5.17); ignored")
    comps = ["recap", *[c for c in asked if c != "recap" and c not in GONE]]
    bad = [c for c in comps if c not in COMPONENTS]
    if bad:
        ap.error(f"unknown component(s): {', '.join(bad)}")
    systems = a.system or [this_system()]
    kit = Kit(a.kit)
    if not (a.list or a.download or a.install is not None or a.copy_to):
        gui(a.kit, a.repo)
        return 0
    try:
        if a.list:
            print(f"kit: {kit.folder}" + (f" (recap {kit.version})" if kit.version else " (empty)"))
            for s in SYSTEMS:
                have = [c for c, ok in kit.available(s).items() if ok]
                print(f"  {SYSTEMS[s]}: {', '.join(have) or '-'}")
            try:
                rel = release_to_install(a.repo, a.tag, [this_system()], print)
                print(f"release: {rel.tag} of {rel.repo} ({len(rel.assets)} files)")
            except SetupError as e:
                print(f"release: {e}")
        if a.download or (a.install is not None and online()):
            wanted = set(systems) | ({this_system()} if a.install is not None else set())
            rel = release_to_install(a.repo, a.tag, sorted(wanted), print)
            fill(kit, rel, plan(rel, sorted(wanted), comps))
            kit = Kit(a.kit)
        if a.install is not None:
            where = install(kit, Path(a.install) if a.install else default_target(), comps)
            print(f"INSTALLED: recap {kit.version} in {where}")
        if a.copy_to:
            copy_to(kit, a.copy_to, systems)
    except SetupError as e:
        print(f"recap Setup: NOT DONE: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
