"""The Nix package (flake.nix, nix/, devenv.nix) is not built by these tests (that needs Nix), but
what it names has to be there, and it must use the pixi the lock file was written with."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _unnix(body: str, **names: str) -> str:
    """A shell script as Nix writes it out of an indented string of nix/iris.nix."""
    body = body.replace("''${", "${")
    for name, value in names.items():
        body = body.replace("${" + name + "}", value)
    return "#!/usr/bin/env bash\nset -euo pipefail\n" + "\n".join(line[6:] for line in body.split("\n")) + "\n"


def _runner(src: str = "/nix/store/0000-source") -> str:
    """The script that installs IRIS's environment once and runs IRIS in it."""
    text = (ROOT / "nix" / "iris.nix").read_text(encoding="utf-8")
    return _unnix(text.split("text = ''\n")[1].split("\n    '';", 1)[0], src=src)


def _launcher(runner: str = "/nix/store/1111-runner", fhs_env: str = "/nix/store/2222-fhs", fhs: bool = False) -> str:
    """The `iris` command on Linux: it says how IRIS is started again, and chooses the FHS environment."""
    text = (ROOT / "nix" / "iris.nix").read_text(encoding="utf-8")
    body = text.split("text = ''\n")[2].split("\n    '';\n  };", 1)[0]
    body = body.replace("    ''\n    + lib.optionalString isLinux ''\n", "").replace("    ''\n    + ''\n", "")
    body = body.replace('${if fhs then "1" else ""}', "1" if fhs else "")
    return _unnix(body, runner=runner, fhsEnv=fhs_env)


def _bundle_launcher(environment: str = "/nix/store/3333-environment", drivers: str = "/nix/store/4444-mesa") -> str:
    """The `iris` command of the package people install (nix/bundle.nix), on Linux."""
    text = (ROOT / "nix" / "bundle.nix").read_text(encoding="utf-8")
    body = text.split("    text = ''\n")[1].split("\n    '';\n  };", 1)[0]
    body = body.replace("    ''\n    + lib.optionalString isLinux ''\n", "").replace("    ''\n    + ''\n", "")
    return _unnix(body, environment=environment, drivers=drivers)


def test_nix_uses_the_pixi_the_lock_file_was_written_with():
    nix = re.search(r'version = "([\d.]+)";', (ROOT / "nix" / "pixi.nix").read_text(encoding="utf-8")).group(1)
    for workflow in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for used in re.findall(r"pixi-version: v([\d.]+)", workflow.read_text(encoding="utf-8")):
            assert used == nix, f"{workflow.name} uses pixi {used}, nix/pixi.nix {nix}: change both (and its hashes)"


def test_what_the_nix_files_name_is_there():
    flake = (ROOT / "flake.nix").read_text(encoding="utf-8")
    package = (ROOT / "nix" / "iris.nix").read_text(encoding="utf-8")
    for path in re.findall(r"\./[\w/.-]+", flake + (ROOT / "devenv.nix").read_text(encoding="utf-8")):
        assert (ROOT / path).exists(), path
    for path in re.findall(r"\$\{src\}/([\w/.-]+)", package):
        assert (ROOT / path).is_file(), path
    # the version is read from this line, and the systems are the ones pixi has an environment for
    assert re.search(r'^__version__ = "[^"]+"$', (ROOT / "src" / "iris" / "__init__.py").read_text(), flags=re.M)
    platforms = re.search(r"^platforms = \[(.*)\]", (ROOT / "pixi.toml").read_text(), flags=re.M).group(1)
    assert ("linux-64" in platforms) == ('"x86_64-linux"' in flake)
    assert ("osx-arm64" in platforms) == ('"aarch64-darwin"' in flake)
    # the desktop entry is named as the app names itself to the desktop (else its window has no icon)
    from iris import desktop

    share = (ROOT / "nix" / "share.nix").read_text(encoding="utf-8")
    assert f'name = "{desktop.NAME}";' in share and 'exec = "iris gui";' in share
    for path in re.findall(r"\$\{src\}/([\w/.-]+)", share):
        assert (ROOT / path).is_file(), path


def test_the_nix_scripts_are_sound_shell_scripts(tmp_path):
    assert "pixi install --manifest-path" in _runner() and "--locked" in _runner()
    bash = shutil.which("bash")
    if bash is None or sys.platform == "win32":
        pytest.skip("Linux and macOS scripts")
    shellcheck = shutil.which("shellcheck")  # (Nix runs it when it builds the package: a finding fails the build)
    scripts = (("runner", _runner()), ("launcher", _launcher()), ("launcher-fhs", _launcher(fhs=True)),
               ("bundle-launcher", _bundle_launcher()))  # fmt: skip
    for name, text in scripts:
        script = tmp_path / name
        script.write_text(text, encoding="utf-8")
        done = subprocess.run([bash, "-n", str(script)], capture_output=True, text=True)
        assert done.returncode == 0, (name, done.stderr)
        if shellcheck:
            done = subprocess.run([shellcheck, "-s", "bash", str(script)], capture_output=True, text=True)
            assert done.returncode == 0, (name, done.stdout)


def _gnu_cp() -> bool:
    """The Nix packages bring GNU coreutils; run without Nix, these scripts use the computer's cp,
    and a Mac's knows no --no-preserve."""
    if sys.platform == "win32" or shutil.which("bash") is None:
        return False
    return subprocess.run(["/bin/cp", "--version"], capture_output=True).returncode == 0


@pytest.mark.skipif(not _gnu_cp(), reason="needs GNU cp, which the Nix package brings")
def test_the_nix_runner_installs_once_and_then_only_runs(tmp_path):
    """With a stand-in pixi: the first run copies the source, installs, builds the compiled steps and
    removes an older version's environment; the second goes straight to `pixi run ... iris`."""
    src = tmp_path / "store" / "abc-source"
    src.mkdir(parents=True)
    (src / "pixi.toml").write_text("")
    calls = tmp_path / "calls.txt"
    fake = tmp_path / "bin" / "pixi"
    fake.parent.mkdir()
    # (its `exec ... maturin build` fails here: IRIS says so and goes on without the compiled steps)
    fake.write_text(f'#!/bin/sh\necho "$1 ${{PYTHONPATH:-}}" >> "{calls}"\n[ "$1" != exec ]\n')
    fake.chmod(0o755)
    script = tmp_path / "runner"
    script.write_text(_runner(str(src)), encoding="utf-8")
    old = tmp_path / "data" / "iris-nix" / "old-source"
    old.mkdir(parents=True)
    env = {"PATH": f"{fake.parent}:/usr/bin:/bin", "HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "data")}
    said = ""
    for _ in range(2):
        done = subprocess.run(["bash", str(script), "status", "ws"], env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        said += done.stderr
    home = tmp_path / "data" / "iris-nix" / "abc-source"
    assert calls.read_text().split() == ["install", "exec", "run", "run"]
    assert "could not be built" in said and said.count("preparing its environment") == 1
    assert (home / ".ready").is_file() and not old.exists() and not (home / "fast").exists()
    # with the compiled steps built, IRIS's Python finds them; IRIS_NIX_NO_FAST=1 does not build them
    (home / "fast").mkdir()
    subprocess.run(["bash", str(script), "gui"], env=env, check=True)
    assert calls.read_text().splitlines()[-1] == f"run {home}/fast"
    (home / ".ready").unlink()
    subprocess.run(["bash", str(script), "gui"], env=env | {"IRIS_NIX_NO_FAST": "1"}, check=True)
    assert [line.split()[0] for line in calls.read_text().splitlines()[-2:]] == ["install", "run"]


@pytest.mark.skipif(shutil.which("bash") is None or sys.platform == "win32", reason="a Linux and macOS script")
def test_the_nix_command_says_how_iris_starts_again_and_chooses_the_fhs_environment(tmp_path):
    for name in ("runner", "fhs"):
        prog = tmp_path / name / "bin" / ("iris-in-its-environment" if name == "runner" else "iris-fhs-env")
        prog.parent.mkdir(parents=True)
        prog.write_text(f'#!/bin/sh\necho "{name} $IRIS_LAUNCHER $*"\n')
        prog.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}

    def run(fhs=False, **more):
        script = tmp_path / "iris"
        script.write_text(_launcher(str(tmp_path / "runner"), str(tmp_path / "fhs"), fhs), encoding="utf-8")
        done = subprocess.run(["bash", str(script), "gui"], env=env | more, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    nixos = Path("/etc/NIXOS").exists()
    if not nixos:  # (not a NixOS: straight to the environment, and IRIS is told to start itself with this command)
        assert run() == f"runner {tmp_path / 'iris'} gui"
    assert run(fhs=True) == f"fhs {tmp_path / 'iris'} gui"  # the package iris-fhs
    assert run(IRIS_NIX_FHS="1").startswith("fhs ") and run(fhs=True, IRIS_NIX_FHS="0").startswith("runner ")
    assert run(IRIS_NIX_FHS="0", IRIS_LAUNCHER="/somewhere/iris") == "runner /somewhere/iris gui"


def test_the_nix_package_names_a_release_and_its_bundles():
    """nix/bundles.json is what `nix run` installs: a release's bundle for each system of the flake,
    by the hash Nix checks it with."""
    import base64
    import json

    named = json.loads((ROOT / "nix" / "bundles.json").read_text(encoding="utf-8"))
    flake = (ROOT / "flake.nix").read_text(encoding="utf-8")
    assert "lib.importJSON ./nix/bundles.json" in flake and "default = iris;" in flake
    for system, bundle in (("x86_64-linux", "linux-64"), ("aarch64-darwin", "osx-arm64")):
        assert f'"{system}"' in flake
        entry = named[system]
        assert entry["url"].endswith(f"/releases/download/{named['tag']}/iris-{named['version']}-{bundle}.zip")
        assert entry["hash"].startswith("sha256-") and len(base64.b64decode(entry["hash"][7:])) == 32
    assert named["tag"].startswith("v" + named["version"])

    # packaging/nix_bundles.py writes it from a release as GitHub gives it
    sys.path.insert(0, str(ROOT / "packaging"))
    try:
        import nix_bundles
    finally:
        sys.path.pop(0)
    release = {"tag_name": "v9.9.9-rc.1", "assets": [
        {"name": "iris-9.9.9-linux-64.zip", "digest": "sha256:" + "ab" * 32, "browser_download_url": "https://x/l.zip"},
        {"name": "iris-9.9.9-osx-arm64.zip", "digest": "sha256:" + "cd" * 32, "browser_download_url": "https://x/m.zip"},
        {"name": "iris-9.9.9-win-64.zip", "digest": "sha256:" + "ef" * 32, "browser_download_url": "https://x/w.zip"},
        {"name": "iris-setup-linux", "digest": "sha256:" + "01" * 32, "browser_download_url": "https://x/s"},
    ]}  # fmt: skip
    written = nix_bundles.bundles(release)
    assert list(written) == ["tag", "version", "x86_64-linux", "aarch64-darwin"]
    assert written["version"] == "9.9.9" and written["tag"] == "v9.9.9-rc.1"
    sri = "sha256-" + base64.b64encode(b"\xab" * 32).decode()
    assert written["x86_64-linux"] == {"url": "https://x/l.zip", "hash": sri}
    # a release writes it itself, once its bundles are attached, and has the package built from it
    job = (ROOT / ".github" / "workflows" / "bundle.yml").read_text(encoding="utf-8").split("\n  nix:\n")[1]
    assert "needs: [bundle]" in job and "needs.bundle.result == 'success'" in job
    assert 'python packaging/nix_bundles.py "$GITHUB_REF_NAME"' in job and "gh workflow run nix.yml" in job
    assert "workflow_dispatch:" in (ROOT / ".github" / "workflows" / "nix.yml").read_text(encoding="utf-8")
    release["assets"].pop(1)
    with pytest.raises(SystemExit, match="no single iris-<version>-osx-arm64.zip"):
        nix_bundles.bundles(release)


@pytest.mark.skipif(not _gnu_cp(), reason="needs GNU cp, which the Nix package brings")
def test_the_installed_nix_command_needs_nothing_installed_first(tmp_path):
    """The package people install: no pixi and no first run. It copies the StarDist model once,
    names a graphics driver, puts the bundle's environment on the PATH and starts IRIS."""
    env_dir = tmp_path / "environment"
    (env_dir / "lib" / "iris" / "env" / "bin").mkdir(parents=True)
    (env_dir / "share" / "iris" / "stardist-models" / "StarDist2D" / "2D_versatile_fluo").mkdir(parents=True)
    (env_dir / "share" / "iris" / "stardist-models" / "StarDist2D" / "2D_versatile_fluo" / "weights.h5").write_text("w")
    python = env_dir / "lib" / "iris" / "env" / "bin" / "python"
    python.write_text('#!/bin/sh\necho "$IRIS_LAUNCHER|$LD_LIBRARY_PATH|$__EGL_VENDOR_LIBRARY_DIRS|$*"\n')
    python.chmod(0o755)
    (env_dir / "lib" / "iris" / "activate.sh").write_text(f'export PATH="{python.parent}:$PATH"\n')
    script = tmp_path / "iris"
    script.write_text(_bundle_launcher(str(env_dir), "/mesa"), encoding="utf-8")
    text = script.read_text()
    assert "pixi" not in text and "exec python -P -m iris" in text
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home)}

    def run(**more):
        done = subprocess.run(["bash", str(script), "status", "ws"], env=env | more, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip().split("|")

    launcher, libs, vendors, args = run()
    assert launcher == str(script) and args == "-P -m iris status ws"
    assert libs.split(":")[-1] == "/mesa/lib" and vendors.split(":")[-1] == "/mesa/share/glvnd/egl_vendor.d"
    model = home / ".keras" / "models" / "StarDist2D" / "2D_versatile_fluo" / "weights.h5"
    assert model.read_text() == "w"
    model.write_text("theirs")  # (kept: a model that is there is not copied over)
    assert run(IRIS_NIX_GL="mesa", LD_LIBRARY_PATH="/mine")[1] == "/mine:/mesa/lib"
    assert model.read_text() == "theirs"
    if Path("/run/opengl-driver/lib").is_dir():  # a NixOS: its own driver first
        assert run()[1].split(":")[0] == "/run/opengl-driver/lib"
    else:
        assert run()[1] == "/mesa/lib"
    assert run(IRIS_LAUNCHER="/somewhere/iris")[0] == "/somewhere/iris"
