"""The Nix package (flake.nix, nix/, devenv.nix) is not built by these tests (that needs Nix), but
what it names has to be there, and it must use the pixi the lock file was written with."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _launcher() -> str:
    """The `iris` shell script of nix/iris.nix, as Nix writes it (with a stand-in for the source)."""
    text = (ROOT / "nix" / "iris.nix").read_text(encoding="utf-8")
    body = text.split("text = ''\n", 1)[1].split("\n    '';", 1)[0]
    body = body.replace("''${", "${").replace("${src}", "/nix/store/0000-source")
    return "#!/usr/bin/env bash\nset -euo pipefail\n" + "\n".join(line[6:] for line in body.split("\n")) + "\n"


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

    assert f'name = "{desktop.NAME}";' in package and 'exec = "iris gui";' in package


def test_the_nix_launcher_is_a_sound_shell_script(tmp_path):
    script = tmp_path / "iris"
    script.write_text(_launcher(), encoding="utf-8")
    assert "pixi install --manifest-path" in script.read_text() and "--locked" in script.read_text()
    bash = shutil.which("bash")
    if bash is None or sys.platform == "win32":
        pytest.skip("a Linux and macOS script")
    done = subprocess.run([bash, "-n", str(script)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    shellcheck = shutil.which("shellcheck")  # (Nix runs it when it builds the package: a finding fails the build)
    if shellcheck:
        done = subprocess.run([shellcheck, "-s", "bash", str(script)], capture_output=True, text=True)
        assert done.returncode == 0, done.stdout


@pytest.mark.skipif(shutil.which("bash") is None or sys.platform == "win32", reason="a Linux and macOS script")
def test_the_nix_launcher_installs_once_and_then_only_runs(tmp_path):
    """With a stand-in pixi: the first run copies the source, installs, and removes an older
    version's environment; the second goes straight to `pixi run ... iris`."""
    src = tmp_path / "store" / "abc-source"
    src.mkdir(parents=True)
    (src / "pixi.toml").write_text("")
    calls = tmp_path / "calls.txt"
    fake = tmp_path / "bin" / "pixi"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\n')
    fake.chmod(0o755)
    script = tmp_path / "iris"
    script.write_text(_launcher().replace("/nix/store/0000-source", str(src)), encoding="utf-8")
    old = tmp_path / "data" / "iris-nix" / "old-source"
    old.mkdir(parents=True)
    env = {"PATH": f"{fake.parent}:/usr/bin:/bin", "HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "data")}
    for _ in range(2):
        done = subprocess.run(["bash", str(script), "status", "ws"], env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
    home = tmp_path / "data" / "iris-nix" / "abc-source"
    lines = calls.read_text().splitlines()
    assert lines == [
        f"install --manifest-path {home}/pixi.toml --locked",
        f"run --manifest-path {home}/pixi.toml --frozen iris status ws",
        f"run --manifest-path {home}/pixi.toml --frozen iris status ws",
    ]
    assert (home / ".ready").is_file() and not old.exists()
    # IRIS is told how to start itself again: with this command (not through pixi's own path)
    fake.write_text(f'#!/bin/sh\necho "$IRIS_LAUNCHER" >> "{calls}"\n')
    subprocess.run(["bash", str(script), "gui"], env=env, check=True)
    assert calls.read_text().splitlines()[-1] == str(script)
