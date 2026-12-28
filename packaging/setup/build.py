"""Build IRIS Setup for the system this runs on (PyInstaller), into dist/:

    python packaging/setup/build.py [OWNER/REPO]

    Windows   dist/iris-setup-windows.exe      one file; IRIS's icon, and its name, version and
                                               publisher in Properties > Details
    Mac       dist/iris-setup-macos.zip        "IRIS Setup.app", zipped to keep it whole
    Linux     dist/iris-setup-linux            one file

OWNER/REPO (default: $GITHUB_REPOSITORY, as in GitHub Actions) is the repository whose releases
Setup downloads; it is written into the app. Needs PyInstaller and Pillow (pip install pyinstaller
pillow) and, for the window, a Python with tkinter.

Windows Defender's guess at an unknown program ("...!ml") is made from what the file looks like, and
a one-file PyInstaller program with nothing in its Details looks like the many unwanted programs
made the same way: they all start with the same loader, the one in PyInstaller's download. So the
Windows build says what it is (version_info), is not packed with UPX, and the release's workflow
builds PyInstaller's loader itself (PYINSTALLER_COMPILE_BOOTLOADER), which makes it a file no
other program starts with. This lowers the chance of a false alarm; only signing the program
removes it.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
NAMES = {"win32": "iris-setup-windows.exe", "darwin": "iris-setup-macos.zip"}


def setup_version() -> str:
    for line in (HERE / "iris_setup.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("SETUP_VERSION"):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("no SETUP_VERSION in packaging/setup/iris_setup.py")


def publisher() -> str:
    """The name Windows shows as publisher (iris.desktop.PUBLISHER), as in "Install IRIS.exe"."""
    for line in (ROOT / "src" / "iris" / "desktop.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("PUBLISHER"):
            return line.split("=", 1)[1].split("#")[0].strip().strip("\"'")
    raise SystemExit("no PUBLISHER in src/iris/desktop.py")


def version_info(version: str, who: str, repo: str) -> str:
    """What Windows shows in Properties > Details, as PyInstaller's --version-file reads it."""
    numbers = [int(n) for n in re.findall(r"\d+", version)][:4]
    numbers += [0] * (4 - len(numbers))
    fields = {"CompanyName": who, "FileDescription": "IRIS Setup: downloads and installs IRIS",
              "FileVersion": version, "InternalName": "iris-setup", "LegalCopyright": f"{who}, MIT License",
              "OriginalFilename": NAMES["win32"], "ProductName": "IRIS Setup", "ProductVersion": version,
              "Comments": f"https://github.com/{repo}"}  # fmt: skip
    strings = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in fields.items())
    return (f"VSVersionInfo(ffi=FixedFileInfo(filevers={tuple(numbers)}, prodvers={tuple(numbers)}, mask=0x3F, "
            "flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)), kids=["
            f"StringFileInfo([StringTable('040904B0', [{strings}])]), "
            "VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n")  # fmt: skip


def main() -> None:
    repo = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        raise SystemExit("usage: build.py OWNER/REPO (the repository with IRIS's releases)")
    work = ROOT / "dist" / "setup-build"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    src = (HERE / "iris_setup.py").read_text(encoding="utf-8").replace("@REPO@", repo)
    script = work / "iris_setup.py"
    script.write_text(src, encoding="utf-8")
    png = ROOT / "src" / "iris" / "assets" / "iris.png"
    shutil.copy2(png, work / "iris.png")
    icon = []
    if sys.platform in ("win32", "darwin"):
        from PIL import Image

        ext = ".ico" if sys.platform == "win32" else ".icns"
        with Image.open(png) as im:
            im.save(work / f"iris{ext}")
        icon = ["--icon", str(work / f"iris{ext}")]
    windows = []
    if sys.platform == "win32":
        (work / "version_info.txt").write_text(version_info(setup_version(), publisher(), repo), encoding="utf-8")
        windows = ["--version-file", str(work / "version_info.txt"), "--noupx"]
    name = "IRIS Setup" if sys.platform == "darwin" else "iris-setup"
    sep = ";" if sys.platform == "win32" else ":"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", name, "--distpath",
           str(work / "out"), "--workpath", str(work / "tmp"), "--specpath", str(work),
           "--add-data", f"{work / 'iris.png'}{sep}.", *icon, *windows,
           "--windowed" if sys.platform != "linux" else "--console",
           *([] if sys.platform == "darwin" else ["--onefile"]), str(script)]  # fmt: skip
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)
    dist = ROOT / "dist"
    if sys.platform == "darwin":
        app = work / "out" / f"{name}.app"
        out = dist / NAMES["darwin"]
        out.unlink(missing_ok=True)
        # ditto, as macOS itself zips an app: it keeps the bundle's symbolic links (PyInstaller's
        # Contents/Frameworks points into Contents/Resources). Zipping file by file followed the
        # links into folders, and the unzipped app could not find Python's own modules (_struct).
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(app), str(out)], check=True)
    else:
        built = work / "out" / (name + (".exe" if sys.platform == "win32" else ""))
        out = dist / NAMES.get(sys.platform, "iris-setup-linux")
        shutil.copy2(built, out)
    print(f"\n{out}  ({out.stat().st_size / 2**20:.1f} MiB)")


if __name__ == "__main__":
    main()
