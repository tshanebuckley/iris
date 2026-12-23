"""Build an offline install bundle of recap for one system.

    pixi run bundle linux-64 | win-64 | osx-arm64       (or: python packaging/build_bundle.py <platform>)

Makes dist/recap-<version>-<platform>.zip holding:
    recap-env.sh                   Linux / Mac: the whole environment (pixi-pack, self-extracting):
                                   Python, TensorFlow/StarDist, napari, Qt and recap itself (a wheel)
    recap-env.tar, pixi-unpack.exe Windows: the same environment as a plain pack and its unpacker
                                   (a self-extracting .ps1 this size is more than PowerShell can load)
    stardist-models/               the pretrained StarDist model, so the first run works offline
    install script(s)              unpack, copy the model, make the `recap` launcher and desktop icon
    Install recap.exe              Windows: starts install.ps1; carries the publisher's name and recap's
                                   icon (packaging/installer.cs; "Install recap.bat" if no C# compiler)
    README.txt
Linux and Mac bundles can be built from any system; the Windows bundle
is built on Windows (it ships the Windows pixi-unpack.exe). Each installs only on its own system.
"""

import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
PLATFORMS = {"linux-64": "sh", "osx-arm64": "sh", "win-64": "tar"}
PIXI_PACK = "0.7.12"  # pixi-pack and pixi-unpack must be the same version


def run(cmd: list[str], **kw) -> None:
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True, **kw)


def pixi_unpack_exe() -> Path:
    """pixi-unpack.exe (conda-forge, the same version as pixi-pack) for the Windows bundle."""
    if sys.platform != "win32":
        raise SystemExit("The win-64 bundle must be built on Windows (it ships pixi-unpack.exe).")
    code = "import shutil; print(shutil.which('pixi-unpack'))"
    res = subprocess.run(["pixi", "exec", "--spec", f"pixi-unpack=={PIXI_PACK}", "--spec", "python", "--",
                          "python", "-c", code], capture_output=True, text=True, check=True)  # fmt: skip
    exe = Path(res.stdout.strip().splitlines()[-1])
    if not exe.is_file():
        raise SystemExit(f"pixi-unpack not found ({res.stdout!r})")
    return exe


def publisher() -> str:
    """The name Windows shows as publisher (recap.desktop.PUBLISHER)."""
    for line in (ROOT / "src" / "recap" / "desktop.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("PUBLISHER"):
            return line.split('"')[1]
    raise SystemExit("no PUBLISHER in src/recap/desktop.py")


def csc() -> Path | None:
    """The C# compiler of the .NET Framework 4 (in every Windows 10/11)."""
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for fw in ("Framework64", "Framework"):
        exe = windir / "Microsoft.NET" / fw / "v4.0.30319" / "csc.exe"
        if exe.is_file():
            return exe
    return None


def installer_exe(out: Path, v: str) -> bool:
    """Build "Install recap.exe" (packaging/installer.cs) with recap's icon and the publisher's name in
    its version information. False if there is no C# compiler (then the .bat is shipped)."""
    compiler = csc()
    if compiler is None:
        print("WARNING: no C# compiler (csc.exe): shipping Install recap.bat instead", file=sys.stderr)
        return False
    from PIL import Image

    work = ROOT / "dist" / "installer"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    numeric = ".".join((re.findall(r"\d+", v) + ["0"] * 4)[:4])
    source = (HERE / "installer.cs").read_text(encoding="utf-8")
    source = source.replace("@VERSION@", v).replace("@NUMVERSION@", numeric).replace("@PUBLISHER@", publisher())
    (work / "installer.cs").write_text(source, encoding="utf-8")
    with Image.open(ROOT / "src" / "recap" / "assets" / "recap.png") as im:
        im.save(work / "recap.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    run([str(compiler), "/nologo", "/target:exe", "/optimize+", f"/win32icon:{work / 'recap.ico'}",
         f"/out:{out / 'Install recap.exe'}", str(work / "installer.cs")])  # fmt: skip
    return True


def version() -> str:
    for line in (ROOT / "src" / "recap" / "__init__.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("__version__"):
            return line.split('"')[1]
    raise SystemExit("no __version__")


def stardist_model(dest: Path) -> None:
    """Copy the pretrained model from the Keras cache, downloading it first if needed."""
    code = "from stardist.models import StarDist2D; StarDist2D.from_pretrained('2D_versatile_fluo')"
    run([sys.executable, "-c", code])
    src = Path.home() / ".keras" / "models" / "StarDist2D" / "2D_versatile_fluo"
    shutil.copytree(src, dest / "StarDist2D" / "2D_versatile_fluo")


def zip_folder(out: Path, name: str) -> Path:
    archive = out.parent / f"{name}.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED, allowZip64=True) as z:  # the pack is compressed already
        for p in sorted(out.rglob("*")):
            info = zipfile.ZipInfo.from_file(p, Path(name) / p.relative_to(out))
            if p.is_file():
                info.external_attr = (0o755 if p.suffix in (".sh", ".command") else 0o644) << 16
                info.compress_type = zipfile.ZIP_STORED
                with open(p, "rb") as src, z.open(info, "w", force_zip64=True) as dst:
                    shutil.copyfileobj(src, dst, 16 * 2**20)
    size = archive.stat().st_size / 2**30
    print(f"\n{archive}  ({size:.2f} GiB)")
    if size >= 2:
        print("WARNING: over 2 GiB: too large for one GitHub release file (fine on a flash drive)", file=sys.stderr)
    return archive


def wheel() -> Path:
    wheels = ROOT / "dist" / "wheel"
    shutil.rmtree(wheels, ignore_errors=True)
    run([sys.executable, "-m", "pip", "wheel", str(ROOT), "--no-deps", "-q", "-w", str(wheels)])
    return next(wheels.glob("recap-*.whl"))


PART_BYTES = 1900 * 2**20  # a release file's parts: each under GitHub's 2 GiB limit


def must_have_fast() -> bool:
    return os.environ.get("RECAP_REQUIRE_FAST", "").strip().lower() in ("1", "yes", "true")


def fast_wheel() -> Path | None:
    """The wheel of recap-fast (rust/recap-fast: recap's compiled steps), built here for this
    system, or None when it cannot be built (no Rust toolchain: recap then installs without it and
    gives the same results with its plain steps). RECAP_REQUIRE_FAST=1 makes a failure an error;
    without it the bundle is made anyway and the release workflow's test warns. The wheel
    is for the stable ABI (abi3, Python 3.11 and later), so it fits the bundle's Python."""
    must = must_have_fast()
    wheels = ROOT / "dist" / "wheel-fast"
    shutil.rmtree(wheels, ignore_errors=True)
    why = "cargo (the Rust toolchain) is not installed" if shutil.which("cargo") is None else ""
    if not why:
        # maturin itself (not pip's build of the project): it checks the Linux wheel and names it for the
        # oldest system it runs on (manylinux), the form installers expect; pip's build would call it
        # plain "linux". The one on PATH, else one fetched by pixi, else pip's build as a last resort.
        crate = ROOT / "rust" / "recap-fast"
        build = ["build", "--release", "--manifest-path", str(crate / "Cargo.toml"), "-i", sys.executable,
                 "--out", str(wheels)]  # fmt: skip
        if shutil.which("maturin"):
            cmd = ["maturin", *build]
        elif shutil.which("pixi"):
            cmd = ["pixi", "exec", "--spec", "maturin>=1.7,<2", "maturin", *build]
        else:
            cmd = [sys.executable, "-m", "pip", "wheel", str(crate), "--no-deps", "-q", "-w", str(wheels)]
        print("+", " ".join(cmd), flush=True)
        if subprocess.run(cmd).returncode != 0:
            why = "building it failed (see above)"
    found = sorted(wheels.glob("recap_fast-*.whl")) if not why else []
    if found:
        return found[0]
    why = why or "the build made no wheel"
    if must:
        raise SystemExit(f"recap-fast is not in the bundle: {why}")
    print(f"WARNING: recap-fast is not in the bundle: {why}. recap works the same, slower.", flush=True)
    return None


def split_file(path: Path, limit: int = PART_BYTES) -> list[Path]:
    """<file>.part1ofN ... in place of a file too large for one release file (joined again by putting
    the parts one after the other; recap Setup does it). A file within the limit is left as it is."""
    size = path.stat().st_size
    if size <= limit:
        return [path]
    n = -(-size // limit)
    parts = []
    with open(path, "rb") as src:
        for i in range(1, n + 1):
            part = path.with_name(f"{path.name}.part{i}of{n}")
            with open(part, "wb") as dst:
                left = limit
                while left > 0:
                    block = src.read(min(16 * 2**20, left))
                    if not block:
                        break
                    dst.write(block)
                    left -= len(block)
            parts.append(part)
            print(f"{part}  ({part.stat().st_size / 2**30:.2f} GiB)")
    path.unlink()
    return parts


def main() -> None:
    args = sys.argv[1:]
    platform = args[0] if args else "linux-64"
    if platform not in PLATFORMS:
        raise SystemExit(f"platform must be one of {', '.join(PLATFORMS)}")
    v = version()
    dist = ROOT / "dist"
    name = f"recap-{v}-{platform}"
    out = dist / name
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    whl = wheel()
    fast = fast_wheel()
    pixi_pack = ["pixi", "exec", "--spec", f"pixi-pack=={PIXI_PACK}", "pixi-pack"]
    env_file = out / f"recap-env.{PLATFORMS[platform]}"
    windows = platform == "win-64"
    if windows:
        shutil.copy2(pixi_unpack_exe(), out / "pixi-unpack.exe")
    # recap is installed editable in the lock (not a wheel): skip that entry and inject the built wheel
    pack = [*pixi_pack, "-e", "default", "-p", platform, *([] if windows else ["--create-executable"]),
            "--ignore-pypi-non-wheel", "--inject", str(whl)]  # fmt: skip
    to = ["-o", str(env_file), str(ROOT / "pixi.toml")]
    if fast is None:
        run([*pack, *to])
    else:
        try:
            run([*pack, "--inject", str(fast), *to])
        except subprocess.CalledProcessError:
            if must_have_fast():
                raise
            # (the compiled steps are optional: a bundle without them beats no bundle)
            print("WARNING: packing with recap-fast failed; packing without it.", flush=True)
            env_file.unlink(missing_ok=True)
            run([*pack, *to])
    stardist_model(out / "stardist-models")
    files = ["README.txt"] + (["install.ps1"] if windows else ["install.sh"])
    if windows and not installer_exe(out, v):
        files.append("Install recap.bat")
    if platform == "osx-arm64":
        files.append("Install recap.command")
    for f in files:
        text = (HERE / f).read_text(encoding="utf-8").replace("@VERSION@", v).replace("@PUBLISHER@", publisher())
        newline = "\r\n" if f.endswith((".bat", ".ps1")) else "\n"
        (out / f).write_text(text, encoding="utf-8", newline=newline)
        if f.endswith((".sh", ".command")):
            (out / f).chmod(0o755)
    zip_folder(out, name)


if __name__ == "__main__":
    main()
