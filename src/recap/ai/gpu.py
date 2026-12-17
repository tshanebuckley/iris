"""The built-in AI on the graphics card: llama.cpp's own GPU build of llama-server, with the CPU
build that comes with recap as the fallback.

recap's environment carries llama.cpp's CPU build (conda-forge). It works everywhere but answers
slowly (a few words a second). llama.cpp's releases also carry builds that use the graphics card:
Vulkan on Windows and Linux (NVIDIA, AMD and Intel graphics, with the card's ordinary driver: no
CUDA toolkit), Metal on Apple-silicon Macs. recap installs one of those (pinned below, checked
against its SHA-256) into the user's data folder, next to the model:

    %LOCALAPPDATA%\\recap\\llama-gpu\\<build>, ~/Library/Application Support/recap/llama-gpu/<build>,
    $XDG_DATA_HOME/recap/llama-gpu/<build>

from a download (`recap ai gpu install`), or from the release file (`recap ai gpu install FILE`,
e.g. from recap Setup's kit on a USB stick).

Which build runs ("ai_device" in recap's user settings, or $RECAP_AI_DEVICE):
    auto  the GPU build if it is installed and sees a graphics card, else the CPU build (default)
    gpu   the GPU build (it still falls back to the CPU build if it does not start)
    cpu   always the CPU build
If the GPU build fails to start, recap uses the CPU build and remembers the failure, so the next
start does not wait for it again; `recap ai gpu use auto` or a new install clears it.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from recap.errors import RecapError

BUILD = "b13265"  # llama.cpp release (https://github.com/ggml-org/llama.cpp/releases)
URL = "https://github.com/ggml-org/llama.cpp/releases/download/{build}/{file}"


@dataclass(frozen=True)
class GpuBuild:
    system: str
    file: str
    sha256: str
    size: int
    kind: str  # what it uses


BUILDS = {
    "windows": GpuBuild(
        "windows",
        f"llama-{BUILD}-bin-win-vulkan-x64.zip",
        "32cf3e7bfbfc668e908e11458a8f11dc3e00a271dda0840c1ca58402b94d4bca",
        30_461_531,
        "Vulkan",
    ),
    "linux": GpuBuild(
        "linux",
        f"llama-{BUILD}-bin-ubuntu-vulkan-x64.tar.gz",
        "ce3a84bb5e3f2307615964b1bb9a3bbedbb58e8c4147b08ec622c5f8c8d08040",
        28_714_707,
        "Vulkan",
    ),
    "macos": GpuBuild(
        "macos",
        f"llama-{BUILD}-bin-macos-arm64.tar.gz",
        "aad699da2ec80e62944588d90d88f83eae466481a78e5556c3caffd3f3a56cf7",
        17_539_600,
        "Metal",
    ),
}
DEVICES = ("auto", "gpu", "cpu")
FAILED = "failed.json"  # in the build's folder: the GPU build did not start here


def this_system() -> str | None:
    """windows / linux / macos when llama.cpp has a GPU build for this computer, else None."""
    machine = platform.machine().lower()
    if sys.platform == "win32" and machine in ("amd64", "x86_64"):
        return "windows"
    if sys.platform == "darwin" and machine == "arm64":
        return "macos"
    if sys.platform.startswith("linux") and machine in ("x86_64", "amd64"):
        return "linux"
    return None


PLATFORMS = {"win-64": "windows", "linux-64": "linux", "osx-arm64": "macos"}  # (recap's bundle names)


def build_for(system: str | None = None) -> GpuBuild | None:
    """The GPU build for a system (windows/linux/macos, or a bundle platform such as win-64)."""
    system = PLATFORMS.get(system or "", system)
    return BUILDS.get(system or this_system() or "")


def url(b: GpuBuild) -> str:
    return URL.format(build=BUILD, file=b.file)


def root() -> Path:
    from recap.ai.local import models_dir

    return models_dir().parent / "llama-gpu"


def folder() -> Path:
    return root() / BUILD


def server_exe() -> Path | None:
    """The installed GPU build's llama-server, or None."""
    d = folder()
    if not d.is_dir():
        return None
    name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    for p in (d / name, *d.glob(f"*/{name}")):
        if p.is_file():
            return p
    return None


# ---- which build runs -------------------------------------------------------------------------
def device_setting() -> str:
    v = os.environ.get("RECAP_AI_DEVICE")
    if not v:
        from recap.usersettings import load_settings

        v = load_settings().get("ai_device")
    v = str(v or "auto").lower()
    return v if v in DEVICES else "auto"


def set_device(v: str) -> None:
    from recap.usersettings import load_settings, save_settings

    if v not in DEVICES:
        raise RecapError(f"{v!r}: choose one of {', '.join(DEVICES)}")
    s = load_settings()
    s["ai_device"] = v
    save_settings(s)
    clear_failure()


def failure() -> str | None:
    p = folder() / FAILED
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("reason") if p.is_file() else None
    except (OSError, ValueError):
        return "unknown"


def remember_failure(reason: str) -> None:
    if folder().is_dir():
        (folder() / FAILED).write_text(json.dumps({"build": BUILD, "reason": reason[-500:]}), encoding="utf-8")


def clear_failure() -> None:
    (folder() / FAILED).unlink(missing_ok=True)


_DEVICE_LINE = re.compile(r"^\s+(\w+):\s*(.+)$")


def list_devices(exe: Path, timeout: float = 60) -> list[str]:
    """The graphics devices the GPU build can use here ("Vulkan0: NVIDIA ... (8192 MiB, ...)").
    Raises RecapError if the program does not run."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            [str(exe), "--list-devices"], capture_output=True, text=True, timeout=timeout, creationflags=flags
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RecapError(f"the GPU build ({exe}) does not run here: {e}") from e
    if r.returncode != 0:
        raise RecapError(
            f"the GPU build ({exe}) does not run here (exit {r.returncode}): {(r.stdout + r.stderr)[-300:]}"
        )
    lines = (r.stdout + r.stderr).splitlines()
    try:
        start = next(i for i, x in enumerate(lines) if x.strip().lower().startswith("available devices"))
    except StopIteration:
        return []
    found = []
    for x in lines[start + 1 :]:
        m = _DEVICE_LINE.match(x)
        if not m:
            if x.strip() and not x.startswith((" ", "\t")):
                break
            continue
        if not m[1].upper().startswith(("CPU", "BLAS")):
            found.append(f"{m[1]}: {m[2].strip()}")
    return found


@dataclass
class Choice:
    name: str  # "gpu" / "cpu"
    command: list[str]
    args: list[str]
    device: str  # what it runs on, for people


def choices() -> tuple[list[Choice], str]:
    """The builds to try, in order, and why the GPU build is not among them (if it is not): the
    GPU build first when it should run here, the CPU build last."""
    from recap.ai.local import server_command

    try:
        cpu = [Choice("cpu", server_command(), ["-ngl", "0"], "the processor (CPU)")]
        no_cpu = None
    except RecapError as e:
        cpu, no_cpu = [], e

    setting, exe = device_setting(), server_exe()

    def only_cpu(why: str) -> tuple[list[Choice], str]:
        if no_cpu is None:
            return cpu, why
        if exe is not None:  # no CPU build here: the GPU build runs on the processor too
            return [Choice("gpu", [str(exe)], ["-ngl", "0"], "the processor (CPU), with the GPU build")], why
        raise RecapError(f"{no_cpu} (and {why})")

    if setting == "cpu":
        return only_cpu("recap is set to run the built-in AI on the processor")
    if exe is None:
        return only_cpu("the GPU build is not installed (recap ai gpu install)")
    if setting == "auto" and failure():
        return only_cpu("the GPU build did not start here before; `recap ai gpu use auto` tries it again")
    try:
        devices = list_devices(exe)
    except RecapError as e:
        remember_failure(str(e))
        return only_cpu(str(e))
    if not devices and setting == "auto":
        return only_cpu("the GPU build found no graphics card it can use")
    gpu = Choice("gpu", [str(exe)], ["-ngl", "99"], devices[0] if devices else "the GPU build (no graphics card found)")
    return [gpu, *cpu], ""


def fetch(system: str, dest_dir: Path, transport=None) -> Path:
    """Download a system's GPU build file into dest_dir (for a release or a kit), SHA-256 checked."""
    b = build_for(system)
    if b is None:
        raise RecapError(f"llama.cpp has no GPU build recap uses for {system}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest, part = dest_dir / b.file, dest_dir / (b.file + ".partial")
    if dest.is_file() and _sha256(dest) == b.sha256:
        return dest
    try:
        _download(url(b), part, b.size, lambda d, t: None, transport)
        if _sha256(part) != b.sha256:
            raise RecapError(f"the downloaded {b.file} is not the expected file (SHA-256 differs)")
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
    return dest


# ---- install ----------------------------------------------------------------------------------
def _sha256(path: Path) -> str:
    from recap.ai.local import sha256

    return sha256(path)


def install(
    source: Path | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    transport=None,
    system: str | None = None,
) -> Path:
    """Install llama.cpp's GPU build for this computer: from its release file (e.g. from recap
    Setup's kit) or a download (about 30 MB). Its SHA-256 is checked. Returns llama-server's path."""
    b = build_for(system)
    if b is None:
        raise RecapError(
            "llama.cpp has no GPU build recap can use on this computer (Windows or Linux on x64, or an "
            "Apple-silicon Mac); the built-in AI runs on the processor."
        )
    say = progress or (lambda step, done, total: None)
    root().mkdir(parents=True, exist_ok=True)
    part = root() / (b.file + ".partial")
    try:
        if source is not None:
            source = Path(source)
            if not source.is_file():
                raise RecapError(f"{source} is not a file")
            if source.name != b.file:
                raise RecapError(f"{source.name} is not the GPU build for this computer ({b.file})")
            archive = source
        else:
            if os.environ.get("RECAP_OFFLINE") == "1":
                raise RecapError("offline (RECAP_OFFLINE=1): install the GPU build from its file instead")
            _download(url(b), part, b.size, lambda d, t: say("downloading", d, t), transport)
            archive = part
        say("checking", 0, 1)
        if _sha256(archive) != b.sha256:
            raise RecapError(f"{archive.name}: not llama.cpp {BUILD}'s GPU build (the SHA-256 differs)")
        tmp = root() / (BUILD + ".unpacking")
        shutil.rmtree(tmp, ignore_errors=True)
        say("unpacking", 0, 1)
        _unpack(archive, tmp, zipped=b.file.endswith(".zip"))  # (a download is <file>.partial)
        dest = folder()
        shutil.rmtree(dest, ignore_errors=True)
        tmp.replace(dest)
    finally:
        part.unlink(missing_ok=True)
    for old in root().iterdir():  # earlier builds
        if old.is_dir() and old.name != BUILD and not old.name.endswith(".unpacking"):
            shutil.rmtree(old, ignore_errors=True)
    exe = server_exe()
    if exe is None:
        raise RecapError(f"{b.file} has no llama-server in it")
    if sys.platform == "darwin":  # a downloaded program: macOS would refuse to run it
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(folder())], capture_output=True, check=False)
    clear_failure()
    return exe


def _unpack(archive: Path, dest: Path, zipped: bool) -> None:
    dest.mkdir(parents=True)
    base = dest.resolve()
    if zipped:
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                target = (dest / info.filename).resolve()
                if not target.is_relative_to(base):
                    raise RecapError(f"{archive.name}: unsafe path {info.filename}")
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            t.extractall(dest, filter="data")
    if sys.platform != "win32":
        for p in dest.rglob("*"):
            if p.is_file() and not p.suffix:  # the programs (tar keeps their modes; zip does not)
                p.chmod(p.stat().st_mode | 0o755)


def _download(src: str, dest: Path, size: int, progress, transport=None) -> None:
    import httpx

    try:
        with httpx.Client(follow_redirects=True, timeout=60, transport=transport) as client:
            with client.stream("GET", src) as r:
                r.raise_for_status()
                total, done = int(r.headers.get("content-length") or size), 0
                with open(dest, "wb") as f:
                    for chunk in r.iter_bytes(2**20):
                        f.write(chunk)
                        done += len(chunk)
                        progress(done, total)
    except httpx.HTTPError as e:
        raise RecapError(
            f"could not download the GPU build ({e}). Without internet, use the file from recap Setup's kit: "
            "recap ai gpu install FILE"
        ) from e


def remove() -> bool:
    if root().is_dir():
        shutil.rmtree(root())
        return True
    return False


def status() -> dict:
    b = build_for()
    exe = server_exe()
    return {
        "build": BUILD,
        "available": b is not None,
        "kind": b.kind if b else None,
        "file": b.file if b else None,
        "size_mb": round(b.size / 1e6) if b else None,
        "installed": str(exe) if exe else None,
        "setting": device_setting(),
        "failed": failure(),
    }
