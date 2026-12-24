"""Build IRIS Setup for the system this runs on (PyInstaller), into dist/:

    python packaging/setup/build.py [OWNER/REPO]

    Windows   dist/iris-setup-windows.exe      one file; IRIS's icon
    Mac       dist/iris-setup-macos.zip        "IRIS Setup.app", zipped to keep it whole
    Linux     dist/iris-setup-linux            one file

OWNER/REPO (default: $GITHUB_REPOSITORY, as in GitHub Actions) is the repository whose releases
Setup downloads; it is written into the app. Needs PyInstaller and Pillow (pip install pyinstaller
pillow) and, for the window, a Python with tkinter.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
NAMES = {"win32": "iris-setup-windows.exe", "darwin": "iris-setup-macos.zip"}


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
    name = "IRIS Setup" if sys.platform == "darwin" else "iris-setup"
    sep = ";" if sys.platform == "win32" else ":"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", name, "--distpath",
           str(work / "out"), "--workpath", str(work / "tmp"), "--specpath", str(work),
           "--add-data", f"{work / 'iris.png'}{sep}.", *icon, "--windowed" if sys.platform != "linux" else "--console",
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
