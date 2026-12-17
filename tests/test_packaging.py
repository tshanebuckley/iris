"""The offline bundle's parts that can be tried without building one: the AI model's release parts
and the Linux/Mac installer (with a stand-in for the packed environment)."""

import dataclasses
import hashlib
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


def test_the_bundle_script_makes_the_models_release_parts(tmp_path, monkeypatch):
    from recap.ai import local

    data = b"GGUF" + os.urandom(5000)
    model = tmp_path / "model.gguf"
    model.write_bytes(data)
    monkeypatch.setattr(local, "MODEL", dataclasses.replace(local.MODEL, sha256=hashlib.sha256(data).hexdigest()))
    monkeypatch.setattr(local, "PART_BYTES", 2000)
    monkeypatch.setattr(local.split_model, "__defaults__", (2000,))
    bb = _bundle_script()
    monkeypatch.setattr(bb, "ROOT", tmp_path)
    bb.ai_model_parts(model)
    parts = sorted((tmp_path / "dist").glob("*.gguf.part*"))
    assert [p.name for p in parts] == [f"{local.MODEL.file}.part{i}of3" for i in (1, 2, 3)]
    assert b"".join(p.read_bytes() for p in parts) == data and model.is_file()  # (split, not moved)


@pytest.mark.skipif(sys.platform == "win32", reason="install.sh is the Linux and Mac installer")
def test_the_installer_finds_the_model_parts_next_to_the_bundle_and_checks_llama_server(tmp_path):
    bundle = tmp_path / "Downloads" / "recap-9.9.9-linux-64"
    (bundle / "stardist-models" / "StarDist2D" / "2D_versatile_fluo").mkdir(parents=True)
    script = (ROOT / "packaging" / "install.sh").read_text(encoding="utf-8").replace("@VERSION@", "9.9.9")
    (bundle / "install.sh").write_text(script, encoding="utf-8")
    fake = ROOT / "tests" / "fake_llama_server.py"
    (bundle / "recap-env.sh").write_text(  # (the packed environment: here, the one running the tests)
        '#!/bin/sh\nmkdir -p "$2"\n'
        f"printf 'export PATH=\"{Path(sys.executable).parent}:$PATH\"\\nexport RECAP_LLAMA_SERVER={fake}\\n' "
        '> "$2/activate.sh"\n',
        encoding="utf-8",
    )
    for f in ("install.sh", "recap-env.sh"):
        (bundle / f).chmod(0o755)
    for i in (1, 2):  # downloaded next to the bundle's zip, as a release's parts are
        (bundle.parent / f"Qwen_Qwen3.5-4B-Q4_K_M.gguf.part{i}of2").write_bytes(b"not the model")
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "RECAP_NO_ICON": "1", "XDG_DATA_HOME": str(home / "data")}
    env.pop("RECAP_AI_MODELS", None)
    res = subprocess.run(
        [str(bundle / "install.sh"), str(tmp_path / "recap")], env=env, capture_output=True, text=True, timeout=300
    )
    out = res.stdout + res.stderr
    assert res.returncode == 0, out
    assert f"Installing the AI model from {bundle.parent}" in out
    assert "SHA-256 differs" in out and "recap works without it" in out  # (refused, and the install goes on)
    assert "llama-server runs" in out and "fake llama-server" in out and "Done." in out
    assert not (home / "data" / "recap" / "ai-models" / "Qwen_Qwen3.5-4B-Q4_K_M.gguf").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="install.sh is the Linux and Mac installer")
def test_the_installer_adds_the_cellpose_add_on_unpacked_next_to_it(tmp_path):
    """The Cellpose add-on's zip unpacked next to the bundle: recap's installer installs it into
    <install>/cellpose and checks it runs (`recap cellpose`); stand-ins for the packed environments."""
    dl = tmp_path / "Downloads"
    bundle, addon = dl / "recap-9.9.9-linux-64", dl / "recap-9.9.9-linux-64-cellpose"
    (bundle / "stardist-models" / "StarDist2D" / "2D_versatile_fluo").mkdir(parents=True)
    addon.mkdir(parents=True)
    for folder, name in ((bundle, "install.sh"), (addon, "install-cellpose.sh")):
        text = (ROOT / "packaging" / name).read_text(encoding="utf-8").replace("@VERSION@", "9.9.9")
        (folder / name).write_text(text, encoding="utf-8")
    fakes = tmp_path / "fake-packages"
    for pkg, text in (
        ("cellpose", "__version__ = '9.0'\n"),
        ("torch", "__version__ = '9.1'\nclass cuda:\n    is_available = staticmethod(lambda: False)\n"),
    ):
        (fakes / pkg).mkdir(parents=True)
        (fakes / pkg / "__init__.py").write_text(text, encoding="utf-8")  # fmt: skip
    py, llama = Path(sys.executable), ROOT / "tests" / "fake_llama_server.py"
    (bundle / "recap-env.sh").write_text(  # recap's environment: the one running the tests
        '#!/bin/sh\nmkdir -p "$2"\n'
        f'printf \'export PATH="{py.parent}:$PATH"\\nexport RECAP_LLAMA_SERVER={llama}'
        '\\nexport RECAP_CELLPOSE_PYTHON="%s/cellpose/env/bin/python"\\n\' "$2" > "$2/activate.sh"\n',
        encoding="utf-8",
    )
    (addon / "recap-cellpose-env.sh").write_text(  # the add-on's environment: a Python with "cellpose" and "torch"
        '#!/bin/sh\nmkdir -p "$2/env/bin"\n'
        f'printf \'#!/bin/sh\\nPYTHONPATH={fakes}:$PYTHONPATH exec {py} "$@"\\n\' > "$2/env/bin/python"\n'
        'chmod +x "$2/env/bin/python"\n',
        encoding="utf-8",
    )
    for f in (
        bundle / "install.sh",
        bundle / "recap-env.sh",
        addon / "install-cellpose.sh",
        addon / "recap-cellpose-env.sh",
    ):
        f.chmod(0o755)  # fmt: skip
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "RECAP_NO_ICON": "1", "XDG_DATA_HOME": str(home / "data")}
    env.pop("RECAP_AI_MODELS", None)
    env.pop("RECAP_CELLPOSE_PYTHON", None)
    target = tmp_path / "recap"
    res = subprocess.run([str(bundle / "install.sh"), str(target)], env=env, capture_output=True, text=True,
                         timeout=300)  # fmt: skip
    out = res.stdout + res.stderr
    assert res.returncode == 0, out
    assert f"Installing Cellpose into {target}/cellpose" in out
    assert (
        "Cellpose 9.0 (PyTorch 9.1) runs" in out
        and "It runs on the processor" in out
        and (target / "cellpose" / "env" / "bin" / "python").is_file()
    )
    again = subprocess.run([str(addon / "install-cellpose.sh"), str(tmp_path / "elsewhere")], env=env,
                           capture_output=True, text=True, timeout=60)  # fmt: skip
    assert again.returncode != 0 and "install recap first" in again.stderr


def test_an_installed_recap_finds_its_cellpose_add_on(tmp_path, monkeypatch):
    from recap import stardist_worker as sw

    monkeypatch.delenv("RECAP_CELLPOSE_PYTHON", raising=False)
    monkeypatch.setattr("importlib.util.find_spec", lambda name, *a: None)  # (no Cellpose in this Python)
    exe = "python.exe" if sys.platform == "win32" else "bin/python"
    monkeypatch.setattr(sw.sys, "prefix", str(tmp_path / "install" / "env"))
    assert sw.cellpose_python() is None
    p = tmp_path / "install" / "cellpose" / "env" / exe
    p.parent.mkdir(parents=True)
    p.write_text("")
    assert sw.cellpose_python() == str(p)
    monkeypatch.setattr(sw.sys, "prefix", str(tmp_path / ".pixi" / "envs" / "default"))
    q = tmp_path / ".pixi" / "envs" / "cellpose-helper" / exe
    q.parent.mkdir(parents=True)
    q.write_text("")
    assert sw.cellpose_python() == str(q)


def test_a_file_over_the_release_limit_is_split_into_parts_that_join_again(tmp_path):
    """The Cellpose add-on for NVIDIA cards is 3 to 4 GB: over GitHub's 2 GiB a file, so in parts."""
    bb = _bundle_script()
    data = os.urandom(2500)
    small = tmp_path / "small.zip"
    small.write_bytes(data)
    assert bb.split_file(small, limit=5000) == [small] and small.read_bytes() == data  # (within the limit: left)
    big = tmp_path / "recap-9.9.9-win-64-cellpose-gpu.zip"
    big.write_bytes(data)
    parts = bb.split_file(big, limit=1000)
    assert [p.name for p in parts] == [f"{big.name}.part{i}of3" for i in (1, 2, 3)] and not big.exists()
    assert [p.stat().st_size for p in parts] == [1000, 1000, 500]
    assert b"".join(p.read_bytes() for p in sorted(parts)) == data
    with pytest.raises(SystemExit, match="a Mac uses its own graphics card"):
        bb.cellpose_bundle("osx-arm64", False, None, gpu=True)
