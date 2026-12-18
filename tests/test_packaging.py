"""The offline bundle's parts that can be tried without building one: the Linux/Mac installer (with a
stand-in for the packed environment), the Windows installer's text, splitting a large release file."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _bundle_script():
    spec = importlib.util.spec_from_file_location("build_bundle", ROOT / "packaging" / "build_bundle.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(sys.platform == "win32", reason="install.sh is the Linux and Mac installer")
def test_the_installer_installs_recap_only_and_says_how_it_ended(tmp_path):
    """install.sh with a stand-in for the packed environment: it installs recap, checks that it starts,
    removes older versions, rewrites the script AI apps start recap with, and ends with "Done." It
    installs and checks nothing for an AI (5.17), even with an older release's model parts beside it.
    An installation that stops says NOT INSTALLED and returns an error."""
    bundle = tmp_path / "Downloads" / "recap-9.9.9-linux-64"
    (bundle / "stardist-models" / "StarDist2D" / "2D_versatile_fluo").mkdir(parents=True)
    script = (ROOT / "packaging" / "install.sh").read_text(encoding="utf-8").replace("@VERSION@", "9.9.9")
    assert "ai model" not in script and "gguf" not in script and "ai-models" not in script
    (bundle / "install.sh").write_text(script, encoding="utf-8")
    (bundle / "recap-env.sh").write_text(  # (the packed environment: here, the one running the tests)
        '#!/bin/sh\nmkdir -p "$2"\n'
        f"printf 'export PATH=\"{Path(sys.executable).parent}:$PATH\"\\n' "
        '> "$2/activate.sh"\n',
        encoding="utf-8",
    )
    for f in ("install.sh", "recap-env.sh"):
        (bundle / f).chmod(0o755)
    for i in (1, 2):  # (left from an older release, next to the bundle's zip)
        (bundle.parent / f"Qwen_Qwen3.5-4B-Q4_K_M.gguf.part{i}of2").write_bytes(b"not the model")
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "RECAP_NO_ICON": "1", "XDG_DATA_HOME": str(home / "data"),
           "XDG_CONFIG_HOME": str(home / "config"), "RECAP_QUIET_INSTALL": "1"}  # fmt: skip
    for name in ("RECAP_AI_MODELS", "RECAP_SETTINGS", "RECAP_LAUNCHER"):
        env.pop(name, None)
    target = tmp_path / "recap"
    res = subprocess.run([str(bundle / "install.sh"), str(target)], env=env, capture_output=True, text=True,
                         timeout=300)  # fmt: skip
    out = res.stdout + res.stderr
    assert res.returncode == 0, out
    assert "Done." in out and "NOT INSTALLED" not in out
    assert "AI model" not in out and "llama" not in out and not (home / "data" / "recap" / "ai-models").exists()
    # the script AI apps start recap with: in recap's settings folder, starting this install's launcher
    stable = subprocess.run([str(target / "recap"), "stable-launcher"], env=env, capture_output=True, text=True)
    shim = Path(stable.stdout.strip().splitlines()[-1])
    assert shim.is_file() and str(target / "recap") in shim.read_text(encoding="utf-8")
    assert subprocess.run([str(shim), "--version"], env=env, capture_output=True, text=True).stdout.strip()
    # an installation that stops: said, and an error code
    (bundle / "recap-env.sh").write_text("#!/bin/sh\necho 'no room on the disk' >&2\nexit 3\n", encoding="utf-8")
    res = subprocess.run([str(bundle / "install.sh"), str(tmp_path / "recap2")], env=env, capture_output=True,
                         text=True, timeout=300)  # fmt: skip
    assert res.returncode != 0 and "NOT INSTALLED" in res.stdout and "Done." not in res.stdout


def test_the_windows_installer_installs_recap_only_and_says_how_it_ended():
    """install.ps1 cannot run here; what it must (not) do is checked in its text."""
    script = (ROOT / "packaging" / "install.ps1").read_text(encoding="utf-8")
    assert "ai model" not in script and "gguf" not in script and "ai-models" not in script
    assert "stable-launcher" in script and "remove-older" in script
    assert "NOT INSTALLED" in script and "is installed in" in script and "RECAP_QUIET_INSTALL" in script
    assert script.isascii()  # (Windows PowerShell reads a script without a byte-order mark as ANSI)


@pytest.mark.skipif(sys.platform == "win32", reason="install.sh is the Linux and Mac installer")
def test_a_file_over_the_release_limit_is_split_into_parts_that_join_again(tmp_path):
    """A release file over GitHub's 2 GiB limit goes up in parts."""
    bb = _bundle_script()
    data = os.urandom(2500)
    small = tmp_path / "small.zip"
    small.write_bytes(data)
    assert bb.split_file(small, limit=5000) == [small] and small.read_bytes() == data  # (within the limit: left)
    big = tmp_path / "recap-9.9.9-win-64-big.zip"
    big.write_bytes(data)
    parts = bb.split_file(big, limit=1000)
    assert [p.name for p in parts] == [f"{big.name}.part{i}of3" for i in (1, 2, 3)] and not big.exists()
    assert [p.stat().st_size for p in parts] == [1000, 1000, 500]
    assert b"".join(p.read_bytes() for p in sorted(parts)) == data
    assert not hasattr(bb, "cellpose_bundle")  # (Cellpose and its add-on were removed in 5.14)
