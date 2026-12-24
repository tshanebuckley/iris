"""Desktop icon that starts the IRIS app (`iris gui`), for Linux, Windows and macOS.

Every icon IRIS creates is recorded in the user settings and carries a marker, so re-running
`iris desktop-icon` replaces old icons and never touches files IRIS did not make.

- Linux:   iris.desktop in the applications menu folder and on the desktop
- Windows: iris.lnk on the desktop and in the Start menu (created with PowerShell)
- macOS:   iris.app on the desktop (a minimal app bundle)

The icon runs the bundle's `iris` launcher when installed from a bundle (packaging/), `pixi run
... iris gui` when created from a pixi environment (so Qt and the rest are set up exactly as in
`pixi run`), else `<this python> -m iris gui`.
"""

from __future__ import annotations

import logging
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from iris.errors import IrisError
from iris.usersettings import load_settings, save_settings, settings_path

log = logging.getLogger(__name__)

NAME = "IRIS"
# How this Python is told to run IRIS: `-P` keeps the folder it is started in off Python's search
# path. Without it, an `iris.py` in that folder (a common name for a script: the iris data set)
# would be run in IRIS's place, and IRIS is started in workspace folders all the time.
OWN = ("-P", "-m", "iris")
MARKER = "X-IRIS-Desktop-Icon"  # in .desktop files and Info.plist; Windows shortcuts are recorded only
DESCRIPTION = "IRIS: Image Reasoning and Interpretation System"
PUBLISHER = "Shane Buckley"  # shown by Windows: Settings > Apps, the installer's properties (packaging/)


@dataclass
class Launch:
    argv: list[str]
    cwd: Path


def launch_command() -> Launch:
    """How the icon starts the app: through the installed launcher (bundle installs set
    IRIS_LAUNCHER), through pixi in a pixi environment, else with this Python."""
    launcher = os.environ.get("IRIS_LAUNCHER")
    if launcher and Path(launcher).is_file():
        return Launch([launcher, "gui"], Path(launcher).parent)
    manifest = os.environ.get("PIXI_PROJECT_MANIFEST") or os.environ.get("PIXI_WORKSPACE_MANIFEST")
    pixi = os.environ.get("PIXI_EXE") or shutil.which("pixi")
    if manifest and pixi:
        env = os.environ.get("PIXI_ENVIRONMENT_NAME", "default")
        argv = [pixi, "run", "--manifest-path", manifest, "--environment", env, "--frozen", "iris", "gui"]
        return Launch(argv, Path(manifest).parent)
    return Launch([sys.executable, *OWN, "gui"], Path.cwd())


def _windows() -> bool:
    return os.name == "nt"


def stable_launcher(write: bool = True) -> Path:
    """A small script in IRIS's settings folder that starts this IRIS: `iris.cmd` (Windows) or
    `iris`. AI apps are given this path instead of the installed version's own launcher, which is in
    a folder named for the version: the installer rewrites this script for each new version, so an AI
    app that IRIS was added to keeps working after an update. Written only when it would change."""
    words = launch_command().argv[:-1]  # (without "gui")
    if _windows():
        path = settings_path().parent / "iris.cmd"
        text = "@echo off\r\nrem Starts the installed IRIS (written by IRIS; AI apps use it).\r\n"
        line = " ".join(f'"{w}"' for w in words) + " %*\r\n"
        if not line.isascii():  # (a folder with accented letters: cmd reads the rest of the file as UTF-8)
            text += "chcp 65001 >nul\r\n"
        text += line
    else:
        path = settings_path().parent / "iris"
        quoted = " ".join("'" + w.replace("'", "'\\''") + "'" for w in words)
        text = f'#!/bin/sh\n# Starts the installed IRIS (written by IRIS; AI apps use it).\nexec {quoted} "$@"\n'
    if write:
        try:
            if not path.is_file() or path.read_bytes().decode("utf-8", "replace") != text:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text.encode("utf-8"))
                if not _windows():
                    path.chmod(0o755)
        except OSError as e:
            log.warning("could not write %s: %s", path, e)
    return path


def icon_file(suffix: str) -> Path:
    """The app icon as .png / .ico / .icns, written next to the user settings (a stable location)."""
    out = settings_path().parent / f"iris{suffix}"
    out.parent.mkdir(parents=True, exist_ok=True)
    src = resources.files("iris") / "assets" / "iris.png"
    if suffix == ".png":
        out.write_bytes(src.read_bytes())
        return out
    from PIL import Image

    with resources.as_file(src) as p, Image.open(p) as im:
        if suffix == ".ico":
            im.save(out, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        else:
            im.save(out)
    return out


# ---- removing old icons ---------------------------------------------------------------------
def _is_ours(p: Path) -> bool:
    try:
        if p.suffix == ".desktop" and p.is_file():
            return MARKER in p.read_text(encoding="utf-8", errors="ignore")
        if p.suffix == ".app" and (p / "Contents" / "Info.plist").is_file():
            with open(p / "Contents" / "Info.plist", "rb") as f:
                return bool(plistlib.load(f).get(MARKER))
    except (OSError, plistlib.InvalidFileException):
        return False
    return False


def recorded_icons(candidates: list[Path] | None = None) -> list[Path]:
    """IRIS's icons that exist: those it recorded, plus marked IRIS icons among candidates."""
    recorded = [Path(p) for p in load_settings().get("desktop_icons", [])]
    found = dict.fromkeys(recorded + [c for c in candidates or [] if _is_ours(c)])
    return [p for p in found if p.exists() or p.is_symlink()]


def remove_icons(candidates: list[Path] | None = None) -> list[Path]:
    """Delete the icons IRIS recorded, plus marked IRIS icons in the usual places. Returns what was removed."""
    settings = load_settings()
    recorded = [Path(p) for p in settings.get("desktop_icons", [])]
    removed = []
    for p in dict.fromkeys(recorded + [c for c in candidates or [] if _is_ours(c)]):
        if not (p.exists() or p.is_symlink()):
            continue
        if p.suffix == ".app" and p.is_dir():
            if _is_ours(p):
                shutil.rmtree(p)
                removed.append(p)
        elif p.suffix in (".desktop", ".lnk"):
            p.unlink()
            removed.append(p)
    if "desktop_icons" in settings:
        settings.pop("desktop_icons")
        save_settings(settings)
    return removed


def _record(paths: list[Path]) -> None:
    settings = load_settings()
    settings["desktop_icons"] = [str(p) for p in paths]
    save_settings(settings)


# ---- Linux --------------------------------------------------------------------------------
def linux_dirs() -> tuple[Path, Path | None]:
    """(applications menu folder, desktop folder or None)."""
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    desktop = os.environ.get("XDG_DESKTOP_DIR")
    if not desktop and shutil.which("xdg-user-dir"):
        try:
            desktop = subprocess.run(
                ["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=10
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            desktop = None
    d = Path(desktop) if desktop else Path.home() / "Desktop"
    return data / "applications", (d if d.is_dir() and d != Path.home() else None)


def _desktop_exec(argv: list[str]) -> str:
    """Quote arguments for the Exec= key (freedesktop Desktop Entry spec)."""

    def q(a: str) -> str:
        if a and not any(c in a for c in " \t\n\"'\\><~|&;$*?#()`"):
            return a
        return '"' + "".join("\\" + c if c in '"`$\\' else c for c in a) + '"'

    return " ".join(q(a) for a in argv).replace("%", "%%")


def desktop_entry(launch: Launch, icon: Path) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={NAME}\n"
        f"Comment={DESCRIPTION}\n"
        f"Exec={_desktop_exec(launch.argv)}\n"
        f"Path={launch.cwd}\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "StartupWMClass=iris\n"  # (the running window belongs to this entry: its icon in the dock)
        "Categories=Science;Biology;Graphics;\n"
        f"{MARKER}=true\n"
    )


def install_linux(launch: Launch) -> list[Path]:
    apps, desktop = linux_dirs()
    text = desktop_entry(launch, icon_file(".png"))
    created = []
    for d in [apps] + ([desktop] if desktop else []):
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{NAME}.desktop"
        p.write_text(text, encoding="utf-8")
        p.chmod(0o755)
        created.append(p)
        if d == desktop and shutil.which("gio"):  # GNOME: allow launching without "Untrusted" prompt
            subprocess.run(["gio", "set", str(p), "metadata::trusted", "true"], capture_output=True, timeout=10)
    return created


# ---- macOS --------------------------------------------------------------------------------
def install_macos(launch: Launch, desktop: Path | None = None) -> list[Path]:
    desktop = desktop or Path.home() / "Desktop"
    app = desktop / f"{NAME}.app"
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True, exist_ok=True)
    (contents / "Resources").mkdir(parents=True, exist_ok=True)
    shutil.copy(icon_file(".icns"), contents / "Resources" / "iris.icns")
    info = {
        "CFBundleName": NAME,
        "CFBundleDisplayName": NAME,
        "CFBundleIdentifier": "org.iris.desktop",
        "CFBundleExecutable": NAME,
        "CFBundleIconFile": "iris.icns",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": _version(),
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
        MARKER: True,
    }
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump(info, f)
    script = contents / "MacOS" / NAME
    script.write_text(
        "#!/bin/bash\n"
        "# Started by Finder with a minimal environment; pixi sets up everything IRIS needs.\n"
        f"cd {shlex.quote(str(launch.cwd))} || exit 1\n"
        f"exec {shlex.join(launch.argv)}\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return [app]


# ---- Windows ------------------------------------------------------------------------------
def _ps(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def windows_script(launch: Launch, icon: Path) -> str:
    """PowerShell that creates iris.lnk on the desktop and in the Start menu and prints their paths.
    The desktop folder is asked from Windows, so OneDrive-redirected desktops work."""
    target, args = launch.argv[0], subprocess.list2cmdline(launch.argv[1:])
    return f"""$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {{
    $path = Join-Path $dir '{NAME}.lnk'
    $s = $shell.CreateShortcut($path)
    $s.TargetPath = {_ps(target)}
    $s.Arguments = {_ps(args)}
    $s.WorkingDirectory = {_ps(str(launch.cwd))}
    $s.IconLocation = {_ps(str(icon))}
    $s.Description = {_ps(DESCRIPTION)}
    $s.WindowStyle = 7
    $s.Save()
    Write-Output $path
}}
"""


def install_windows(launch: Launch) -> list[Path]:
    script = windows_script(launch, icon_file(".ico"))
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise IrisError(f"Could not run PowerShell to create the shortcut: {e}") from e
    if out.returncode != 0:
        raise IrisError(f"Creating the shortcut failed:\n{out.stderr.strip()}")
    return [Path(line.strip()) for line in out.stdout.splitlines() if line.strip().endswith(".lnk")]


# ---- entry points ---------------------------------------------------------------------------
def _version() -> str:
    from iris import __version__

    return __version__


def usual_places(platform: str) -> list[Path]:
    """Where an IRIS icon from an older install may sit (removed only if it carries the marker)."""
    if platform == "darwin":
        return [Path.home() / "Desktop" / f"{NAME}.app", Path.home() / "Applications" / f"{NAME}.app"]
    if platform.startswith("linux"):
        apps, desktop = linux_dirs()
        return [apps / f"{NAME}.desktop"] + ([desktop / f"{NAME}.desktop"] if desktop else [])
    return []


def install_icon(platform: str | None = None) -> tuple[list[Path], list[Path]]:
    """Remove IRIS's old icons, then create new ones. Returns (removed, created)."""
    platform = platform or sys.platform
    removed = remove_icons(usual_places(platform))
    launch = launch_command()
    if platform == "win32":
        created = install_windows(launch)
    elif platform == "darwin":
        created = install_macos(launch)
    elif platform.startswith("linux"):
        created = install_linux(launch)
    else:
        raise IrisError(f"Desktop icons are not supported on {platform}")
    _record(created)
    launcher = os.environ.get("IRIS_LAUNCHER")
    if platform == "win32" and launcher and Path(launcher).is_file():  # an installed copy: Settings > Apps
        from iris.uninstall import register_apps_entry

        try:
            register_apps_entry(Path(launcher), icon_file(".ico"), _version())
        except OSError as e:
            log.warning("Could not add IRIS to Settings > Apps: %s", e)
    log.info("desktop icon: removed %s, created %s", removed, created)
    return removed, created
