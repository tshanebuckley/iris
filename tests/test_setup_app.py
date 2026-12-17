"""recap Setup (packaging/setup/recap_setup.py): a release served from this computer (a stand-in
for GitHub, Fiji's and Cellpose's sites, with resumable downloads), the kit, installing from it
with no server, and copying it to another folder (a flash drive)."""

import hashlib
import importlib.util
import json
import os
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in installers are shell scripts")


def _setup():
    spec = importlib.util.spec_from_file_location("recap_setup", ROOT / "packaging" / "setup" / "recap_setup.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["recap_setup"] = mod  # (its dataclasses look themselves up there)
    spec.loader.exec_module(mod)
    return mod


FAKE_INSTALL = """#!/bin/sh
# stand-in for recap's install.sh: a launcher that records what it is asked
set -e
mkdir -p "$1"
cat > "$1/recap" <<EOS
#!/bin/sh
echo "\\$@" >> "$1/calls.txt"
EOS
chmod +x "$1/recap"
HERE="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$(dirname "$HERE")/recap-9.9.9-linux-64-cellpose" ]; then echo "Cellpose is installed"; fi
GPU="$(dirname "$HERE")/recap-9.9.9-linux-64-cellpose-gpu"
if [ -d "$GPU" ]; then echo "Cellpose for graphics cards is installed"; fi
echo "recap installed in $1"
"""


def _zip(path: Path, top: str, files: dict[str, str]) -> bytes:
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            info = zipfile.ZipInfo(f"{top}/{name}")
            info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
            z.writestr(info, text)
    return path.read_bytes()


def _halves(data: bytes) -> tuple[bytes, bytes]:
    return data[: len(data) // 2], data[len(data) // 2 :]


@pytest.fixture
def server(tmp_path):
    files = {
        "recap-9.9.9-linux-64.zip": _zip(tmp_path / "a.zip", "recap-9.9.9-linux-64", {"install.sh": FAKE_INSTALL}),
        "recap-9.9.9-linux-64-cellpose.zip": _zip(tmp_path / "b.zip", "recap-9.9.9-linux-64-cellpose",
                                                  {"install-cellpose.sh": "#!/bin/sh\n"}),
        # the add-on for NVIDIA cards: too large for one release file, so in two parts (Linux only here)
        **dict(zip(("recap-9.9.9-linux-64-cellpose-gpu.zip.part1of2", "recap-9.9.9-linux-64-cellpose-gpu.zip.part2of2"),
                   _halves(_zip(tmp_path / "g.zip", "recap-9.9.9-linux-64-cellpose-gpu",
                                {"install-cellpose.sh": "#!/bin/sh\n"})), strict=True)),
        "recap-9.9.9-win-64.zip": b"windows bundle",
        "recap-9.9.9-win-64-cellpose.zip": b"windows cellpose",
        "Qwen.gguf.part1of2": os.urandom(3000),
        "Qwen.gguf.part2of2": os.urandom(2000),
        "recap-setup-linux": b"#!/bin/sh\necho setup\n",
        "llama-b1-bin-ubuntu-vulkan-x64.tar.gz": b"llama.cpp's GPU build",  # (none for Windows: skipped)
    }  # fmt: skip
    extra = {"cpsam": os.urandom(4000)}
    older = {n.replace("9.9.9", "9.9.8"): b for n, b in files.items()}  # an earlier, complete release
    served = {**files, **extra, **older}
    # the releases GitHub serves, newest first: (tag, the files it carries). A test can replace them,
    # e.g. with a release whose bundles were never built.
    state = {"releases": [("v9.9.9", list(files))]}
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits.append((self.path, self.headers.get("Range")))
            if "/releases" in self.path:
                base = f"http://127.0.0.1:{self.server.server_port}/dl/"

                def rel(tag, names):
                    return {"tag_name": tag, "draft": False, "assets": [
                        {"name": n, "browser_download_url": base + n, "size": len(served[n]),
                         "digest": "sha256:" + hashlib.sha256(served[n]).hexdigest()} for n in names]}  # fmt: skip

                rels = state["releases"]
                if self.path.endswith("/releases/latest"):
                    return self._send(200, json.dumps(rel(*rels[0])).encode())
                if "/releases/tags/" in self.path:
                    tag = self.path.rsplit("/", 1)[-1]
                    hit = next((r for r in rels if r[0] == tag), None)
                    return self._send(200, json.dumps(rel(*hit)).encode()) if hit else self._send(404, b"")
                return self._send(200, json.dumps([rel(*r) for r in rels]).encode())  # the list
            name = self.path.rsplit("/", 1)[-1]
            if name not in served:
                return self._send(404, b"")
            data, start = served[name], 0
            rng = self.headers.get("Range")
            if rng:
                start = int(rng.split("=")[1].split("-")[0])
            self._send(206 if rng else 200, data[start:])

        def _send(self, code, body):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    yield {"base": base, "files": files, "extra": extra, "hits": hits, "state": state}
    srv.shutdown()


@pytest.fixture
def rs(server, monkeypatch):
    mod = _setup()
    monkeypatch.setattr(mod, "API", server["base"] + "/api")
    monkeypatch.setattr(mod, "CELLPOSE_WEIGHTS", server["base"] + "/dl/cpsam")
    return mod


ALL = ["recap", "cellpose", "cellpose-weights", "ai-model", "ai-gpu"]


def test_the_kit_downloads_checks_and_resumes(rs, server, tmp_path):
    rel = rs.find_release("o/recap")
    assert rel.version == "9.9.9" and rel.assets["Qwen.gguf.part1of2"]["sha256"]
    parts = rs.plan(rel, ["linux-64", "win-64"], ALL)
    names = {p.rel for p in parts}
    assert {
        "linux-64/recap-9.9.9-linux-64.zip",
        "win-64/recap-9.9.9-win-64-cellpose.zip",
        "common/cpsam",
        "common/Qwen.gguf.part2of2",
        "linux-64/recap-setup-linux",
        "linux-64/llama-b1-bin-ubuntu-vulkan-x64.tar.gz",
    } <= names
    assert not any(n.startswith("win-64/llama-") for n in names)  # (a release without it: recap on the CPU)
    kit = rs.Kit(tmp_path / "recap-kit")
    part1 = next(p for p in parts if p.name == "Qwen.gguf.part1of2")
    partial = kit.path(part1).with_name(part1.name + ".partial")  # (an interrupted download)
    partial.parent.mkdir(parents=True)
    partial.write_bytes(server["files"][part1.name][:1000])
    said = []
    rs.fill(kit, rel, parts, said.append)
    assert all(kit.has(p) for p in parts) and "The kit is complete." in said
    assert ("/dl/Qwen.gguf.part1of2", "bytes=1000-") in server["hits"]  # (resumed)
    assert kit.path(part1).read_bytes() == server["files"][part1.name] and not partial.exists()
    meta = json.loads((kit.folder / "kit.json").read_text())
    assert meta["version"] == "9.9.9" and len(meta["parts"]) == len(parts)
    rs.fill(kit, rel, parts, said.append)
    assert said[-1] == "The kit already has everything."
    bad = rs.Part("recap", "linux-64", "x.zip", server["base"] + "/dl/recap-setup-linux", sha256="0" * 64)
    with pytest.raises(rs.SetupError, match="SHA-256 differs"):
        rs.download(bad, tmp_path / "x.zip")
    with pytest.raises(rs.SetupError, match="has no recap-9.9.9-osx-arm64.zip"):
        rs.plan(rel, ["osx-arm64"], ["recap"])


def test_it_installs_from_the_kit_with_no_internet(rs, server, tmp_path, monkeypatch):
    kit = rs.Kit(tmp_path / "recap-kit")
    rel = rs.find_release("o/recap")
    rs.fill(kit, rel, rs.plan(rel, ["linux-64"], ALL), lambda t: None)
    monkeypatch.setattr(rs, "API", "http://127.0.0.1:9/api")  # (no server: offline)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    said = []
    target = tmp_path / "apps" / "recap-{version}"
    rs.install(rs.Kit(kit.folder), target, ALL, "linux-64", said.append)
    installed = tmp_path / "apps" / "recap-9.9.9"
    calls = (installed / "calls.txt").read_text().splitlines()
    assert "Cellpose is installed" in said and f"recap installed in {installed}" in said
    assert calls[0] == f"ai model install {kit.folder / 'common' / 'Qwen.gguf.part1of2'}"
    assert calls[1] == f"ai gpu install {kit.folder / 'linux-64' / 'llama-b1-bin-ubuntu-vulkan-x64.tar.gz'}"
    assert len(calls) == 2 and not (tmp_path / "home" / "Fiji").exists()  # (no Fiji since 5.11)
    assert (tmp_path / "home" / ".cellpose" / "models" / "cpsam").read_bytes() == server["extra"]["cpsam"]
    with pytest.raises(rs.SetupError, match="no recap for Mac"):
        rs.install(rs.Kit(kit.folder), target, ALL, "osx-arm64", said.append)


def test_the_kit_goes_to_a_flash_drive(rs, server, tmp_path):
    kit = rs.Kit(tmp_path / "recap-kit")
    rel = rs.find_release("o/recap")
    rs.fill(kit, rel, rs.plan(rel, ["linux-64", "win-64"], ["recap", "ai-model"]), lambda t: None)
    drive = tmp_path / "drive"
    drive.mkdir()
    out = rs.copy_to(rs.Kit(kit.folder), drive, ["win-64"], lambda t: None)
    copy = rs.Kit(out)
    assert copy.available("win-64")["recap"] and copy.available("win-64")["ai-model"]
    assert not copy.available("linux-64")["recap"]  # (only the systems asked for)
    assert copy.version == "9.9.9"


def test_the_command_line(rs, server, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    kit = tmp_path / "kit"
    monkeypatch.setattr(rs, "this_system", lambda: "linux-64")  # (the stand-in release is for Linux)
    assert rs.main(["--repo", "o/recap", "--kit", str(kit), "--download", "--with", "recap,ai-model"]) == 0
    assert rs.main(["--repo", "o/recap", "--kit", str(kit), "--list"]) == 0
    out = capsys.readouterr().out
    assert "recap 9.9.9" in out and "Linux: recap, ai-model" in out and "release: v9.9.9" in out
    assert rs.main(["--repo", "o/recap", "--kit", str(kit), "--install", str(tmp_path / "r"), "--with", "recap"]) == 0
    assert (tmp_path / "r" / "recap").is_file()
    assert rs.main(["--kit", str(tmp_path / "none"), "--install", str(tmp_path / "r2"), "--repo", "x/none"]) == 1
    assert "the kit has no recap for Linux" in capsys.readouterr().err


def test_a_release_whose_bundles_were_not_built_falls_back_to_the_newest_one_that_has_them(rs, server, tmp_path):
    """v5.7.0's release carried the Setup apps and nothing else (its bundle jobs failed), so Setup
    stopped with "has no recap-5.7.0-win-64.zip". It now says so and installs the newest release
    that does have them."""
    broken = [n for n in server["files"] if n.startswith("recap-setup")]
    server["state"]["releases"] = [("v9.9.9", broken), ("v9.9.8", [n.replace("9.9.9", "9.9.8")
                                                                   for n in server["files"]])]  # fmt: skip
    said = []
    rel = rs.release_to_install("o/recap", None, ["linux-64"], said.append)
    assert rel.version == "9.9.8" and "9.9.9's release has no files for Linux" in said[0]
    assert "installing 9.9.8" in said[0]
    assert rs.find_release("o/recap").version == "9.9.9"  # (the latest, whatever it holds)
    assert rs.release_to_install("o/recap", "v9.9.9", ["linux-64"], said.append).version == "9.9.9"  # --tag wins
    kit = rs.Kit(tmp_path / "recap-kit")
    rs.fill(kit, rel, rs.plan(rel, ["linux-64"], ["recap"]), lambda t: None)
    assert kit.version == "9.9.8" and kit.available("linux-64")["recap"]
    # nothing usable anywhere: a message that says what to do, not a traceback
    server["state"]["releases"] = [("v9.9.9", broken)]
    with pytest.raises(rs.SetupError, match="no files for Linux.*Try again later"):
        rs.release_to_install("o/recap", None, ["linux-64"], said.append)
    with pytest.raises(rs.SetupError, match="were not built"):
        rs.plan(rs.find_release("o/recap"), ["linux-64"], ["recap"])


def test_the_built_in_model_is_not_installed_unless_asked(rs, server, tmp_path, monkeypatch):
    """The default choice leaves out the assistant's built-in model and its GPU build (and Fiji is gone)."""
    assert rs.DEFAULT == ("recap", "cellpose", "cellpose-weights") and "fiji" not in rs.COMPONENTS
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(rs, "this_system", lambda: "linux-64")
    kit, target = tmp_path / "kit", tmp_path / "r"
    assert rs.main(["--repo", "o/recap", "--kit", str(kit), "--download"]) == 0  # (no --with: the default)
    assert rs.main(["--repo", "o/recap", "--kit", str(kit), "--install", str(target)]) == 0
    names = {p["name"] for p in json.loads((kit / "kit.json").read_text())["parts"]}
    assert "cpsam" in names and not any(".gguf" in n or n.startswith("llama-") for n in names)
    calls = target / "calls.txt"
    assert not calls.exists() or "ai model install" not in calls.read_text()


def test_cellpose_for_nvidia_cards_replaces_the_standard_add_on_where_the_release_has_it(
    rs, server, tmp_path, monkeypatch
):
    """Not ticked by default. Chosen: its parts are downloaded in place of the standard add-on, joined
    and installed; a system whose release has none (here Windows; always a Mac) gets the standard one."""
    assert "cellpose-gpu" in rs.COMPONENTS and "cellpose-gpu" not in rs.DEFAULT
    rel = rs.find_release("o/recap")
    want = ["recap", "cellpose", "cellpose-gpu"]
    names = {p.rel for p in rs.plan(rel, ["linux-64", "win-64"], want)}
    assert {
        "linux-64/recap-9.9.9-linux-64-cellpose-gpu.zip.part1of2",
        "linux-64/recap-9.9.9-linux-64-cellpose-gpu.zip.part2of2",
        "win-64/recap-9.9.9-win-64-cellpose.zip",
    } <= names and "linux-64/recap-9.9.9-linux-64-cellpose.zip" not in names
    assert not any("cellpose-gpu" in n for n in (p.rel for p in rs.plan(rel, ["linux-64"], ["recap", "cellpose"])))
    kit = rs.Kit(tmp_path / "recap-kit")
    rs.fill(kit, rel, rs.plan(rel, ["linux-64"], want), lambda t: None)
    assert kit.available("linux-64")["cellpose-gpu"] and not kit.available("linux-64")["cellpose"]
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    said = []
    rs.install(rs.Kit(kit.folder), tmp_path / "r", want, "linux-64", said.append)
    assert "Cellpose for graphics cards is installed" in said and "Cellpose is installed" not in said
    # a kit with the standard add-on only: that one is installed, and said
    kit2 = rs.Kit(tmp_path / "kit2")
    rs.fill(kit2, rel, rs.plan(rel, ["linux-64"], ["recap", "cellpose"]), lambda t: None)
    said.clear()
    rs.install(rs.Kit(kit2.folder), tmp_path / "r2", want, "linux-64", said.append)
    assert "Cellpose is installed" in said and any("no Cellpose add-on for graphics cards" in t for t in said)
    whole = rs.joined([tmp_path / "g.zip"], tmp_path / "x.zip")
    assert whole == tmp_path / "g.zip"  # (a whole file is used as it is)
