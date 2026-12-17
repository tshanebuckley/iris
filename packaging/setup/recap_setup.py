"""recap Setup: downloads what recap needs into a kit next to itself, installs it, and copies itself
with the kit to a flash drive, so other computers install with no internet.

    recap Setup(.exe)          the app (a window)
    recap-setup --help         the same from a terminal (download, install, copy, list)

The kit is the folder `recap-kit/` next to the app:

    recap-kit/kit.json                 what is in it: the release, each file's size and SHA-256
    recap-kit/<system>/                recap's bundle and the Cellpose add-on (zips from the release),
                                       and the setup app for that system
    recap-kit/common/                  what every system shares: Cellpose-SAM's weights and, when
                                       chosen, the assistant's built-in AI model (two parts)

Online, Setup downloads the parts that are missing (each checked against its SHA-256, resumed if
interrupted) from the GitHub release of recap (the repository named in REPO, or --repo) and from
Cellpose's own site. Offline, it installs from the kit alone. Installing runs the
bundle's own installer (install.ps1 / install.sh: recap, its StarDist model, and the Cellpose
add-on when it is there), then Cellpose's weights.

The assistant's built-in AI model (3 GB) and its graphics-card build are not installed unless they
are ticked (--with ...,ai-model,ai-gpu): the assistant works with a model of your own choice (a
provider's, or one on your own server), and can install the built-in one later.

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

SETUP_VERSION = "1.1.0"
REPO = "@REPO@"  # owner/repo of recap's releases (filled in when the app is built; or --repo)
API = "https://api.github.com"
SYSTEMS = {"win-64": "Windows", "osx-arm64": "Mac (Apple silicon)", "linux-64": "Linux"}
CELLPOSE_WEIGHTS = "https://huggingface.co/mouseland/cellpose-sam/resolve/main/cpsam"
SETUP_ASSET = {"win-64": "recap-setup-windows.exe", "osx-arm64": "recap-setup-macos.zip",
               "linux-64": "recap-setup-linux"}  # fmt: skip
GPU_ASSET = {
    "win-64": "-bin-win-vulkan-x64.zip",
    "osx-arm64": "-bin-macos-arm64.tar.gz",
    "linux-64": "-bin-ubuntu-vulkan-x64.tar.gz",
}  # fmt: skip  (llama-<build><this>: llama.cpp's)
COMPONENTS = {  # name: (label, what it is)
    "recap": ("recap", "the app, Python, StarDist (with its model), napari: required"),
    "cellpose": ("Cellpose", "a second way to find nuclei (PyTorch, Cellpose-SAM; about 3 GB installed)"),
    "cellpose-weights": ("Cellpose-SAM weights", "so Cellpose works offline (1.2 GB)"),
    "cellpose-gpu": (
        "Cellpose on an NVIDIA graphics card",
        "optional: seconds per image instead of minutes (Windows, Linux; a 3 to 4 GB download in place of "
        "Cellpose's; without a card it runs on the processor)",
    ),
    "ai-model": ("Built-in AI model", "optional: the assistant's offline model (Qwen3.5-4B, 3 GB)"),
    "ai-gpu": ("AI on the graphics card", "optional: llama.cpp's GPU build for the built-in AI (about 30 MB)"),
}
DEFAULT = ("recap", "cellpose", "cellpose-weights")  # what is ticked at first, and --with's default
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
    return Release(repo, tag, tag.lstrip("v"), assets)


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
        # Cellpose for NVIDIA cards replaces the standard add-on where the release has it (Windows,
        # Linux; a Mac's standard add-on uses its own graphics card): whole, or in parts
        gpu_addon = sorted(n for n in release.assets if n.startswith(f"recap-{v}-{system}-cellpose-gpu.zip"))
        if "cellpose-gpu" in components and gpu_addon:
            for n in gpu_addon:
                asset("cellpose-gpu", system, n)
        elif "cellpose" in components or "cellpose-gpu" in components:
            asset("cellpose", system, f"recap-{v}-{system}-cellpose.zip")
        gpu = [n for n in release.assets if n.startswith("llama-") and n.endswith(GPU_ASSET[system])]
        if "ai-gpu" in components and gpu:  # (releases before 5.7.1 have none: recap runs on the CPU)
            asset("ai-gpu", system, gpu[0])
        if SETUP_ASSET[system] in release.assets:  # (the app for that system, for a flash drive)
            asset("setup", system, SETUP_ASSET[system])
    if "ai-model" in components:
        names = sorted(n for n in release.assets if ".gguf.part" in n)
        if not names:
            raise SetupError(f"the release {release.tag} has no AI model parts (*.gguf.part1of2, ...)")
        for n in names:
            asset("ai-model", "common", n)
    if "cellpose-weights" in components:
        parts.append(Part("cellpose-weights", "common", "cpsam", CELLPOSE_WEIGHTS))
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
        sysname = "common" if component in ("ai-model", "cellpose-weights") else system
        return [p for p in self.parts() if p.component == component and p.system == sysname and self.has(p)]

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


def install(kit: Kit, target: Path, components: list[str], system: str | None = None,
            say: Callable[[str], None] = print, work: Path | None = None) -> None:  # fmt: skip
    """Install recap (and the chosen components the kit has) into `target` from the kit."""
    system = system or this_system()
    if not kit.find("recap", system):
        raise SetupError(f"the kit has no recap for {SYSTEMS[system]}: download it first (online)")
    target = Path(str(target).format(version=kit.version))
    tmp = Path(tempfile.mkdtemp(prefix="recap-setup-", dir=work))
    try:
        say(f"Unpacking recap {kit.version}...")
        bundle = unzip(kit.path(kit.find("recap", system)[0]), tmp)
        gpu_addon = kit.find("cellpose-gpu", system) if "cellpose-gpu" in components else []
        if gpu_addon:
            say("Unpacking the Cellpose add-on for NVIDIA graphics cards (installed with recap; several GB)...")
            unzip(joined(sorted(kit.path(p) for p in gpu_addon), tmp / "cellpose-gpu.zip"), tmp)
            (tmp / "cellpose-gpu.zip").unlink(missing_ok=True)
        elif ("cellpose" in components or "cellpose-gpu" in components) and kit.find("cellpose", system):
            if "cellpose-gpu" in components and system != "osx-arm64":
                say("This kit has no Cellpose add-on for graphics cards: installing the standard one.")
            say("Unpacking the Cellpose add-on (installed with recap)...")
            unzip(kit.path(kit.find("cellpose", system)[0]), tmp)
        env = {**os.environ, "RECAP_NO_ICON": os.environ.get("RECAP_NO_ICON", "")}
        if system == "win-64":
            argv = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(bundle / "install.ps1"),
                    str(target)]  # fmt: skip
        else:
            argv = ["/bin/sh", str(bundle / "install.sh"), str(target)]
        if run(argv, say, env) != 0:
            raise SetupError("recap's installer stopped (see above)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rec = launcher(target, system)
    if "ai-model" in components and kit.find("ai-model", system):
        first = sorted(kit.path(p) for p in kit.find("ai-model", system))[0]
        say("Installing the AI model (3 GB; its SHA-256 is checked)...")
        if run([str(rec), "ai", "model", "install", str(first)], say) != 0:
            say("The AI model was not installed (see above); recap works without it.")
    if "ai-gpu" in components and kit.find("ai-gpu", system):
        say("Installing llama.cpp's GPU build, so the built-in AI runs on the graphics card...")
        if run([str(rec), "ai", "gpu", "install", str(kit.path(kit.find("ai-gpu", system)[0]))], say) != 0:
            say("The GPU build was not installed (see above); the built-in AI runs on the processor.")
    if "cellpose-weights" in components and kit.find("cellpose-weights", system):
        dest = Path.home() / ".cellpose" / "models"
        dest.mkdir(parents=True, exist_ok=True)
        if (dest / "cpsam").exists():
            say(f"Cellpose-SAM weights already in {dest} (kept)")
        else:
            say("Copying Cellpose-SAM's weights (1.2 GB)...")
            shutil.copy2(kit.path(kit.find("cellpose-weights", system)[0]), dest / "cpsam")
    say(f"recap {kit.version} is installed in {target}.")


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
    state = {"release": None, "online": False, "busy": False, "cancel": False}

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

    box = ttk.LabelFrame(root, text="What to install on this computer")
    box.pack(fill="x", **pad)
    chosen = {}
    rows = {}
    for c, (label, what) in COMPONENTS.items():
        var = tk.BooleanVar(value=c in DEFAULT)
        chosen[c] = var
        cb = ttk.Checkbutton(box, text=f"{label}: {what}", variable=var)
        if c == "recap":
            cb.state(["disabled"])
        cb.pack(anchor="w", padx=8)
        rows[c] = cb

    where = ttk.Frame(root)
    where.pack(fill="x", **pad)
    ttk.Label(where, text="Install into:").pack(side="left")
    target_var = tk.StringVar(value=str(default_target(system)))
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
        return [c for c, v in chosen.items() if v.get()]

    def systems():
        return [s for s, v in sys_vars.items() if v.get()] or [system]

    def refresh():
        have = kit.available(system)
        for c, cb in rows.items():
            label, what = COMPONENTS[c]
            mark = "in the kit" if have.get(c) else ("will download" if state["online"] else "not in the kit")
            cb.configure(text=f"{label}: {what}  [{mark}]")
        rel = state["release"]
        version = rel.version if rel is not None else kit.version
        if version and "{version}" in target_var.get():
            target_var.set(target_var.get().replace("{version}", version))
        if rel is not None:
            status.configure(text=f"Online: recap {rel.version} ({rel.repo}). Kit: {kit.folder}")
        elif kit.version:
            status.configure(text=f"Offline: installs recap {kit.version} from the kit ({kit.folder})")
        else:
            status.configure(text="Offline and no kit here: connect to the internet, or run Setup from a flash "
                                  "drive that has its kit")  # fmt: skip

    def job(fn):
        if state["busy"]:
            return
        state["busy"], state["cancel"] = True, False

        def go():
            try:
                fn()
            except SetupError as e:
                say(f"Stopped: {e}")
            except Exception as e:  # noqa: BLE001 (shown to the person)
                say(f"Stopped: {type(e).__name__}: {e}")
            finally:
                events.put(("done", None))

        threading.Thread(target=go, daemon=True).start()

    def need_release():
        if state["release"] is None:
            raise SetupError("offline: Setup can only use what is in its kit")
        return state["release"]

    def do_download():
        rel = need_release()
        fill(kit, rel, plan(rel, systems(), comps()), say, prog, lambda: state["cancel"])

    def do_install():
        rel = state["release"]
        if rel is not None:
            fill(kit, rel, plan(rel, [system], comps()), say, prog, lambda: state["cancel"])
        install(kit, Path(target_var.get()), comps(), system, say)

    def do_copy():
        dest = filedialog.askdirectory(title="Copy recap Setup and its kit to (e.g. a flash drive)")
        if dest:
            job(lambda: copy_to(kit, Path(dest), systems(), say, prog))

    for text, fn in (
        ("Install", lambda: job(do_install)),
        ("Download for offline use", lambda: job(do_download)),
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
    comps = ["recap", *[c.strip() for c in a.components.split(",") if c.strip() and c.strip() != "recap"]]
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
            install(kit, Path(a.install) if a.install else default_target(), comps)
        if a.copy_to:
            copy_to(kit, a.copy_to, systems)
    except SetupError as e:
        print(f"recap Setup: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
