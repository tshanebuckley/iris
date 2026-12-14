"""Build recap Setup for the system this runs on (PyInstaller), into dist/:

    python packaging/setup/build.py [OWNER/REPO]

    Windows   dist/recap-setup-windows.exe      one file; recap's icon
    Mac       dist/recap-setup-macos.zip        "recap Setup.app", zipped to keep it whole
    Linux     dist/recap-setup-linux            one file

OWNER/REPO (default: $GITHUB_REPOSITORY, as in GitHub Actions) is the repository whose releases
Setup downloads; it is written into the app. Needs PyInstaller and Pillow (pip install pyinstaller
pillow) and, for the window, a Python with tkinter.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
NAMES = {"win32": "recap-setup-windows.exe", "darwin": "recap-setup-macos.zip"}


def main() -> None:
    repo = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        raise SystemExit("usage: build.py OWNER/REPO (the repository with recap's releases)")
    work = ROOT / "dist" / "setup-build"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    src = (HERE / "recap_setup.py").read_text(encoding="utf-8").replace("@REPO@", repo)
    script = work / "recap_setup.py"
    script.write_text(src, encoding="utf-8")
    png = ROOT / "src" / "recap" / "assets" / "recap.png"
    shutil.copy2(png, work / "recap.png")
    icon = []
    if sys.platform in ("win32", "darwin"):
        from PIL import Image

        ext = ".ico" if sys.platform == "win32" else ".icns"
        with Image.open(png) as im:
            im.save(work / f"recap{ext}")
        icon = ["--icon", str(work / f"recap{ext}")]
    name = "recap Setup" if sys.platform == "darwin" else "recap-setup"
    sep = ";" if sys.platform == "win32" else ":"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", name, "--distpath",
           str(work / "out"), "--workpath", str(work / "tmp"), "--specpath", str(work),
           "--add-data", f"{work / 'recap.png'}{sep}.", *icon, "--windowed" if sys.platform != "linux" else "--console",
           *([] if sys.platform == "darwin" else ["--onefile"]), str(script)]  # fmt: skip
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)
    dist = ROOT / "dist"
    if sys.platform == "darwin":
        app = work / "out" / f"{name}.app"
        out = dist / NAMES["darwin"]
        out.unlink(missing_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(app.rglob("*")):
                info = zipfile.ZipInfo.from_file(p, Path(app.name) / p.relative_to(app))
                if p.is_symlink():
                    info.external_attr = 0o120777 << 16
                    z.writestr(info, os.readlink(p))
                elif p.is_file():
                    info.compress_type = zipfile.ZIP_DEFLATED
                    z.writestr(info, p.read_bytes())
    else:
        built = work / "out" / (name + (".exe" if sys.platform == "win32" else ""))
        out = dist / NAMES.get(sys.platform, "recap-setup-linux")
        shutil.copy2(built, out)
    print(f"\n{out}  ({out.stat().st_size / 2**20:.1f} MiB)")


if __name__ == "__main__":
    main()
