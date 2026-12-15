"""The built-in AI on the graphics card (recap.ai.gpu): llama.cpp's GPU build, installed from its
release file or a download (SHA-256 checked), tried first, with the CPU build as the fallback."""

import dataclasses
import hashlib
import io
import json
import sys
import tarfile
import zipfile
from pathlib import Path

import httpx
import pytest

from helpers import run_cli
from recap.ai import gpu, local
from recap.errors import RecapError

FAKE_SERVER = Path(__file__).parent / "fake_llama_server.py"
needs_sh = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in GPU build is a shell script")


def fake_gpu_build(tmp_path, devices="  Vulkan0: Test GPU (8192 MiB, 8000 MiB free)", starts=True) -> Path:
    """A stand-in for the GPU build's llama-server: lists `devices`; serves like llama-server (the
    usual stand-in), or exits at once when `starts` is False (a driver that does not work)."""
    exe = gpu.folder() / f"llama-{gpu.BUILD}" / "llama-server"
    exe.parent.mkdir(parents=True, exist_ok=True)
    serve = f'exec "{sys.executable}" "{FAKE_SERVER}" "$@"' if starts else 'echo "vulkan: device lost" >&2; exit 3'
    exe.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--list-devices" ]; then echo "Available devices:"; '
        f"printf '%s\\n' \"{devices or '  (none)'}\"; exit 0; fi\n"
        f'echo "$@" > "{tmp_path}/gpu-args.txt"\n{serve}\n',
        encoding="utf-8",
    )
    exe.chmod(0o755)
    return exe


@pytest.fixture
def cpu_server(monkeypatch):
    monkeypatch.setenv("RECAP_LLAMA_SERVER", str(FAKE_SERVER))


@pytest.fixture
def model_file(tmp_path):
    f = tmp_path / "model.gguf"
    f.write_bytes(b"GGUF")
    return f


def test_without_the_gpu_build_recap_runs_the_cpu_build(cpu_server):
    tries, why = gpu.choices()
    assert [c.name for c in tries] == ["cpu"] and "not installed" in why
    assert gpu.status()["installed"] is None and gpu.status()["setting"] == "auto"


@needs_sh
def test_the_gpu_build_comes_first_when_it_sees_a_graphics_card(tmp_path, cpu_server):
    fake_gpu_build(tmp_path)
    assert gpu.list_devices(gpu.server_exe()) == ["Vulkan0: Test GPU (8192 MiB, 8000 MiB free)"]
    tries, why = gpu.choices()
    assert [c.name for c in tries] == ["gpu", "cpu"] and not why
    assert tries[0].args == ["-ngl", "99"] and tries[0].device.startswith("Vulkan0: Test GPU")
    assert tries[1].args == ["-ngl", "0"]
    gpu.set_device("cpu")  # (saved in the user settings)
    assert [c.name for c in gpu.choices()[0]] == ["cpu"]
    gpu.set_device("auto")
    with pytest.raises(RecapError, match="choose one of"):
        gpu.set_device("tpu")


@needs_sh
def test_no_graphics_card_means_the_cpu_build_unless_set_to_gpu(tmp_path, cpu_server):
    fake_gpu_build(tmp_path, devices="")
    tries, why = gpu.choices()
    assert [c.name for c in tries] == ["cpu"] and "no graphics card" in why
    gpu.set_device("gpu")
    assert [c.name for c in gpu.choices()[0]] == ["gpu", "cpu"]


@needs_sh
def test_the_gpu_build_starts_with_all_layers_on_the_graphics_card(tmp_path, cpu_server, model_file):
    fake_gpu_build(tmp_path)
    srv = local.LocalServer(model_file)
    try:
        srv.start(60)
        assert srv.choice.name == "gpu" and srv.fallback is None
        args = (tmp_path / "gpu-args.txt").read_text(encoding="utf-8").split()
        assert args[args.index("-ngl") + 1] == "99" and args[args.index("-m") + 1] == str(model_file)
    finally:
        srv.stop()


@needs_sh
def test_a_gpu_build_that_does_not_start_falls_back_to_the_cpu_and_is_remembered(
    tmp_path, cpu_server, model_file, monkeypatch
):
    fake_gpu_build(tmp_path, starts=False)
    args_file = tmp_path / "cpu-args.json"
    monkeypatch.setenv("FAKE_LLAMA_ARGS", str(args_file))
    srv = local.LocalServer(model_file)
    try:
        srv.start(60)
        assert srv.choice.name == "cpu" and "did not start" in srv.fallback
        cpu_args = json.loads(args_file.read_text(encoding="utf-8"))
        assert cpu_args[cpu_args.index("-ngl") + 1] == "0"
        log = Path(srv.log.name).read_text(encoding="utf-8")
        assert "device lost" in log and "recap uses the CPU build" in log
    finally:
        srv.stop()
    assert gpu.failure() and gpu.status()["failed"]
    tries, why = gpu.choices()  # the next start does not wait for the GPU build again
    assert [c.name for c in tries] == ["cpu"] and "did not start here before" in why
    assert run_cli("ai", "gpu", "use", "auto").exit_code == 0  # tries it again
    assert gpu.failure() is None and [c.name for c in gpu.choices()[0]] == ["gpu", "cpu"]


@needs_sh
def test_model_check_says_what_the_model_ran_on_and_how_fast(tmp_path, cpu_server, monkeypatch):
    data = b"GGUF" + bytes(range(256)) * 64
    f = tmp_path / "usb" / "model.gguf"
    f.parent.mkdir()
    f.write_bytes(data)
    monkeypatch.setattr(
        local, "MODEL", dataclasses.replace(local.MODEL, sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    )
    local.install(f)
    fake_gpu_build(tmp_path)
    res = local.check()
    assert res["build"] == "gpu" and res["runs_on"].startswith("Vulkan0") and res["why_not_gpu"] is None
    assert res["writes_per_s"] == 12.5 and res["reads_per_s"] == 300
    gpu.set_device("cpu")
    res = local.check()
    assert res["build"] == "cpu" and "processor" in res["why_not_gpu"]


def _release_file(name: str) -> bytes:
    """A GPU build release file, like llama.cpp's: a zip (Windows) or a .tar.gz with a folder."""
    buf = io.BytesIO()
    if name.endswith(".zip"):
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("llama-server.exe", b"MZ")
            z.writestr("ggml-vulkan.dll", b"MZ")
    else:
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            files = ((f"llama-{gpu.BUILD}/llama-server", 0o755), (f"llama-{gpu.BUILD}/libggml-vulkan.so", 0o644))
            for n, mode in files:
                info = tarfile.TarInfo(n)
                info.size, info.mode = 2, mode
                t.addfile(info, io.BytesIO(b"\x7fE"))
    return buf.getvalue()


@pytest.fixture
def small_build(tmp_path, monkeypatch):
    """This computer's GPU build replaced by a small file of the same name (same checks)."""
    system = "windows" if sys.platform == "win32" else "linux"
    b = gpu.BUILDS[system]
    data = _release_file(b.file)
    monkeypatch.setattr(gpu, "this_system", lambda: system)
    monkeypatch.setitem(
        gpu.BUILDS, system, dataclasses.replace(b, sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    )
    f = tmp_path / "usb" / b.file
    f.parent.mkdir()
    f.write_bytes(data)
    return f, data


def test_the_gpu_build_installs_from_its_file_or_a_download(small_build, tmp_path):
    f, data = small_build
    exe = gpu.install(f)
    assert exe == gpu.server_exe() and exe.is_file() and gpu.status()["installed"] == str(exe)
    if sys.platform != "win32":
        assert exe.stat().st_mode & 0o111
    gpu.remember_failure("old")
    assert gpu.remove() and gpu.server_exe() is None
    other = tmp_path / "other.zip"
    other.write_bytes(data)
    with pytest.raises(RecapError, match="is not the GPU build for this computer"):
        gpu.install(other)
    wrong = tmp_path / "x" / f.name
    wrong.parent.mkdir()
    wrong.write_bytes(data + b"x")
    with pytest.raises(RecapError, match="SHA-256 differs"):
        gpu.install(wrong)
    seen = []
    transport = httpx.MockTransport(lambda r: seen.append(str(r.url)) or httpx.Response(200, content=data))
    exe = gpu.install(None, transport=transport)
    assert exe.is_file() and seen == [gpu.url(gpu.build_for())] and gpu.failure() is None
    assert not list(gpu.root().glob("*.partial"))
    # a release (or kit) copy of the file, for recap Setup
    out = gpu.fetch("linux-64" if sys.platform != "win32" else "win-64", tmp_path / "dist", transport)
    assert out.read_bytes() == data and out.name == gpu.build_for().file


def test_the_cli_installs_and_reports_the_gpu_build(small_build, monkeypatch):
    f, _ = small_build
    out = run_cli("ai", "gpu", "status")
    assert out.exit_code == 0 and "installed: no" in out.output and "setting: auto" in out.output
    monkeypatch.setattr(gpu, "list_devices", lambda exe, timeout=60: ["Vulkan0: Test GPU"])
    out = run_cli("ai", "gpu", "install", str(f))
    assert out.exit_code == 0 and "Installed" in out.output and "Vulkan0: Test GPU" in out.output
    assert "graphics: Vulkan0: Test GPU" in run_cli("ai", "gpu", "status").output

    def broken(exe, timeout=60):
        raise RecapError("the GPU build does not run here (exit 3)")

    monkeypatch.setattr(gpu, "list_devices", broken)
    out = run_cli("ai", "gpu", "status")
    assert out.exit_code == 1 and "recap uses the processor" in out.output
    assert run_cli("ai", "gpu", "use", "cpu").exit_code == 0 and gpu.device_setting() == "cpu"
    assert run_cli("ai", "gpu", "use", "fast").exit_code == 1
    assert "Removed" in run_cli("ai", "gpu", "remove").output and gpu.server_exe() is None
    assert "GPU build" in run_cli("ai", "model", "status").output


def test_the_pinned_gpu_builds_are_llama_cpps_release_files():
    for system, b in gpu.BUILDS.items():
        assert b.file.startswith(f"llama-{gpu.BUILD}-bin-") and len(b.sha256) == 64 and b.size > 10_000_000
        assert gpu.url(b) == f"https://github.com/ggml-org/llama.cpp/releases/download/{gpu.BUILD}/{b.file}"
        assert gpu.build_for(system) is b
    assert gpu.build_for("win-64") is gpu.BUILDS["windows"] and gpu.build_for("osx-arm64").kind == "Metal"


def test_a_downloaded_zip_is_unpacked_as_a_zip(tmp_path):
    """(A download is saved as <file>.partial: what it is comes from the build's file name. The
    Windows CI caught a zip being opened as a tar.)"""
    part = tmp_path / "llama-b1-bin-win-vulkan-x64.zip.partial"
    part.write_bytes(_release_file("x.zip"))
    gpu._unpack(part, tmp_path / "out", zipped=True)
    assert (tmp_path / "out" / "llama-server.exe").is_file()
    part = tmp_path / "llama-b1-bin-ubuntu-vulkan-x64.tar.gz.partial"
    part.write_bytes(_release_file("x.tar.gz"))
    gpu._unpack(part, tmp_path / "out2", zipped=False)
    assert (tmp_path / "out2" / f"llama-{gpu.BUILD}" / "llama-server").is_file()
