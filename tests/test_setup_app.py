"""IRIS Setup (packaging/setup/iris_setup.py): a release served from this computer (a stand-in
for GitHub, with resumable downloads), the kit, installing from it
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
    spec = importlib.util.spec_from_file_location("iris_setup", ROOT / "packaging" / "setup" / "iris_setup.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["iris_setup"] = mod  # (its dataclasses look themselves up there)
    spec.loader.exec_module(mod)
    return mod


FAKE_INSTALL = """#!/bin/sh
# stand-in for IRIS's install.sh: a launcher that records what it is asked
set -e
mkdir -p "$1"
cat > "$1/iris" <<EOS
#!/bin/sh
echo "\\$@" >> "$1/calls.txt"
EOS
chmod +x "$1/iris"
HERE="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$(dirname "$HERE")/iris-9.9.9-linux-64-cellpose" ]; then echo "Cellpose is installed"; fi
GPU="$(dirname "$HERE")/iris-9.9.9-linux-64-cellpose-gpu"
if [ -d "$GPU" ]; then echo "Cellpose for graphics cards is installed"; fi
echo "quiet=${IRIS_QUIET_INSTALL:-0}"
echo "IRIS installed in $1"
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
        "iris-9.9.9-linux-64.zip": _zip(tmp_path / "a.zip", "iris-9.9.9-linux-64", {"install.sh": FAKE_INSTALL}),
        "iris-9.9.9-linux-64-cellpose.zip": _zip(tmp_path / "b.zip", "iris-9.9.9-linux-64-cellpose",
                                                  {"install-cellpose.sh": "#!/bin/sh\n"}),
        # the add-on for NVIDIA cards: too large for one release file, so in two parts (Linux only here)
        **dict(zip(("iris-9.9.9-linux-64-cellpose-gpu.zip.part1of2", "iris-9.9.9-linux-64-cellpose-gpu.zip.part2of2"),
                   _halves(_zip(tmp_path / "g.zip", "iris-9.9.9-linux-64-cellpose-gpu",
                                {"install-cellpose.sh": "#!/bin/sh\n"})), strict=True)),
        "iris-9.9.9-win-64.zip": b"windows bundle",
        "iris-9.9.9-win-64-cellpose.zip": b"windows cellpose",
        # (a release before 5.17 also carried the built-in AI model's parts and llama.cpp's GPU build)
        "Qwen.gguf.part1of2": os.urandom(3000),
        "Qwen.gguf.part2of2": os.urandom(2000),
        "iris-setup-linux": b"#!/bin/sh\necho setup\n" + os.urandom(3000),
        "llama-b1-bin-ubuntu-vulkan-x64.tar.gz": b"llama.cpp's GPU build",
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
    return mod


ALL = ["iris"]


def test_the_kit_downloads_checks_and_resumes(rs, server, tmp_path):
    rel = rs.find_release("o/iris")
    assert rel.version == "9.9.9" and rel.assets["iris-setup-linux"]["sha256"]
    parts = rs.plan(rel, ["linux-64", "win-64"], ALL)
    names = {p.rel for p in parts}
    assert names == {
        "linux-64/iris-9.9.9-linux-64.zip",
        "win-64/iris-9.9.9-win-64.zip",
        "linux-64/iris-setup-linux",
    }  # (no AI model, no llama.cpp: IRIS's own chat was removed in 5.17)
    kit = rs.Kit(tmp_path / "iris-kit")
    part1 = next(p for p in parts if p.name == "iris-setup-linux")
    partial = kit.path(part1).with_name(part1.name + ".partial")  # (an interrupted download)
    partial.parent.mkdir(parents=True)
    partial.write_bytes(server["files"][part1.name][:1000])
    said = []
    rs.fill(kit, rel, parts, said.append)
    assert all(kit.has(p) for p in parts) and "The kit is complete." in said
    assert ("/dl/iris-setup-linux", "bytes=1000-") in server["hits"]  # (resumed)
    assert kit.path(part1).read_bytes() == server["files"][part1.name] and not partial.exists()
    meta = json.loads((kit.folder / "kit.json").read_text())
    assert meta["version"] == "9.9.9" and len(meta["parts"]) == len(parts)
    rs.fill(kit, rel, parts, said.append)
    assert said[-1] == "The kit already has everything."
    bad = rs.Part("iris", "linux-64", "x.zip", server["base"] + "/dl/iris-setup-linux", sha256="0" * 64)
    with pytest.raises(rs.SetupError, match="SHA-256 differs"):
        rs.download(bad, tmp_path / "x.zip")
    with pytest.raises(rs.SetupError, match="has no iris-9.9.9-osx-arm64.zip"):
        rs.plan(rel, ["osx-arm64"], ["iris"])


def test_it_installs_from_the_kit_with_no_internet(rs, server, tmp_path, monkeypatch):
    kit = rs.Kit(tmp_path / "iris-kit")
    rel = rs.find_release("o/iris")
    rs.fill(kit, rel, rs.plan(rel, ["linux-64"], ALL), lambda t: None)
    monkeypatch.setattr(rs, "API", "http://127.0.0.1:9/api")  # (no server: offline)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    said = []
    target = tmp_path / "apps" / "iris-{version}"
    where = rs.install(rs.Kit(kit.folder), target, ALL, "linux-64", said.append)
    installed = tmp_path / "apps" / "iris-9.9.9"
    assert where == installed and (installed / "iris").is_file()  # (the folder: named for the version in it)
    assert "Cellpose is installed" not in said and f"IRIS installed in {installed}" in said  # (removed in 5.14)
    assert "quiet=1" in said  # (the bundle's installer shows no message of its own: Setup says how it went)
    assert said[-1] == f"IRIS 9.9.9 is installed in {installed}."
    assert not (installed / "calls.txt").exists()  # (nothing else is installed: no AI model, no GPU build)
    assert not (tmp_path / "home" / "Fiji").exists() and not (tmp_path / "home" / ".cellpose").exists()
    with pytest.raises(rs.SetupError, match="no IRIS for Mac"):
        rs.install(rs.Kit(kit.folder), target, ALL, "osx-arm64", said.append)


def test_the_kit_goes_to_a_flash_drive(rs, server, tmp_path):
    kit = rs.Kit(tmp_path / "iris-kit")
    rel = rs.find_release("o/iris")
    rs.fill(kit, rel, rs.plan(rel, ["linux-64", "win-64"], ["iris"]), lambda t: None)
    drive = tmp_path / "drive"
    drive.mkdir()
    out = rs.copy_to(rs.Kit(kit.folder), drive, ["win-64"], lambda t: None)
    copy = rs.Kit(out)
    assert copy.available("win-64") == {"iris": True}
    assert not copy.available("linux-64")["iris"]  # (only the systems asked for)
    assert copy.version == "9.9.9"


def test_the_command_line(rs, server, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    kit = tmp_path / "kit"
    monkeypatch.setattr(rs, "this_system", lambda: "linux-64")  # (the stand-in release is for Linux)
    # (--with ai-model, as scripts written for Setup before 1.2 pass it: said to be gone, and ignored)
    assert rs.main(["--repo", "o/iris", "--kit", str(kit), "--download", "--with", "iris,ai-model"]) == 0
    assert rs.main(["--repo", "o/iris", "--kit", str(kit), "--list"]) == 0
    out = capsys.readouterr().out
    assert "--with ai-model: no longer part of IRIS" in out
    assert "IRIS 9.9.9" in out and "Linux: iris\n" in out and "release: v9.9.9" in out
    assert not list(kit.rglob("*.gguf*")) and not list(kit.rglob("llama-*"))
    assert rs.main(["--repo", "o/iris", "--kit", str(kit), "--install", str(tmp_path / "r"), "--with", "iris"]) == 0
    assert (tmp_path / "r" / "iris").is_file()
    # how it ended is said in one plain line: installed and where, or not done and why
    assert f"INSTALLED: IRIS 9.9.9 in {tmp_path / 'r'}" in capsys.readouterr().out
    assert rs.main(["--kit", str(tmp_path / "none"), "--install", str(tmp_path / "r2"), "--repo", "x/none"]) == 1
    err = capsys.readouterr().err
    assert "NOT DONE" in err and "the kit has no IRIS for Linux" in err


def test_the_folder_is_named_for_the_version_that_is_installed(rs, server, tmp_path, monkeypatch):
    """Setup's kit still held an older IRIS (9.9.8) when it started, so the folder it proposed was named
    9.9.8; it then downloaded and installed 9.9.9 into that folder (5.16.0 ended up in iris\\5.11.0).
    The folder is now named when IRIS is installed, for the version the kit then holds."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(rs, "this_system", lambda: "linux-64")
    older = [n.replace("9.9.9", "9.9.8") for n in server["files"]]
    server["state"]["releases"] = [("v9.9.8", older)]
    kit = tmp_path / "kit"
    template = tmp_path / "apps" / "iris" / "{version}"
    assert rs.main(["--repo", "o/iris", "--kit", str(kit), "--download", "--install", str(template)]) == 0
    assert (tmp_path / "apps" / "iris" / "9.9.8" / "iris").is_file() and rs.Kit(kit).version == "9.9.8"
    server["state"]["releases"] = [("v9.9.9", list(server["files"])), ("v9.9.8", older)]
    assert rs.main(["--repo", "o/iris", "--kit", str(kit), "--download", "--install", str(template)]) == 0
    assert (tmp_path / "apps" / "iris" / "9.9.9" / "iris").is_file() and rs.Kit(kit).version == "9.9.9"
    assert rs.target_for(template, "9.9.9") == tmp_path / "apps" / "iris" / "9.9.9"
    assert rs.target_for(tmp_path / "my folder", "9.9.9") == tmp_path / "my folder"  # (a chosen folder: kept)
    assert "{version}" in str(rs.default_target("win-64")) and "{version}" in str(rs.default_target("osx-arm64"))
    # an installer that ends without a launcher is not "installed"
    broken = rs.Kit(kit)
    zip_path = broken.path(broken.find("iris", "linux-64")[0])
    import zipfile as zf

    with zf.ZipFile(zip_path, "w") as z:
        info = zf.ZipInfo("iris-9.9.9-linux-64/install.sh")
        info.external_attr = 0o755 << 16
        z.writestr(info, "#!/bin/sh\necho nothing done\n")
    for part in broken.meta["parts"]:  # (the kit's record of that file: its new size)
        if part["name"] == zip_path.name:
            part["size"] = zip_path.stat().st_size
    with pytest.raises(rs.SetupError, match="ended without making"):
        rs.install(broken, tmp_path / "apps" / "x", None, "linux-64", lambda t: None)


def test_a_release_whose_bundles_were_not_built_falls_back_to_the_newest_one_that_has_them(rs, server, tmp_path):
    """v5.7.0's release carried the Setup apps and nothing else (its bundle jobs failed), so Setup
    stopped with "has no iris-5.7.0-win-64.zip". It now says so and installs the newest release
    that does have them."""
    broken = [n for n in server["files"] if n.startswith("iris-setup")]
    server["state"]["releases"] = [("v9.9.9", broken), ("v9.9.8", [n.replace("9.9.9", "9.9.8")
                                                                   for n in server["files"]])]  # fmt: skip
    said = []
    rel = rs.release_to_install("o/iris", None, ["linux-64"], said.append)
    assert rel.version == "9.9.8" and "9.9.9's release has no files for Linux" in said[0]
    assert "installing 9.9.8" in said[0]
    assert rs.find_release("o/iris").version == "9.9.9"  # (the latest, whatever it holds)
    assert rs.release_to_install("o/iris", "v9.9.9", ["linux-64"], said.append).version == "9.9.9"  # --tag wins
    kit = rs.Kit(tmp_path / "iris-kit")
    rs.fill(kit, rel, rs.plan(rel, ["linux-64"], ["iris"]), lambda t: None)
    assert kit.version == "9.9.8" and kit.available("linux-64")["iris"]
    # nothing usable anywhere: a message that says what to do, not a traceback
    server["state"]["releases"] = [("v9.9.9", broken)]
    with pytest.raises(rs.SetupError, match="no files for Linux.*Try again later"):
        rs.release_to_install("o/iris", None, ["linux-64"], said.append)
    with pytest.raises(rs.SetupError, match="were not built"):
        rs.plan(rs.find_release("o/iris"), ["linux-64"], ["iris"])


def test_a_release_candidate_installs_its_own_files(rs, server, tmp_path):
    """The tag v9.9.9-rc.1 carries files built as 9.9.9 (iris-9.9.9-<system>.zip). Setup took the
    version from the tag, found "no files", and installed an older release instead (5.16.0-rc.1)."""
    server["state"]["releases"] = [("v9.9.9-rc.1", list(server["files"])),
                                   ("v9.9.8", [n.replace("9.9.9", "9.9.8") for n in server["files"]])]  # fmt: skip
    said = []
    rel = rs.release_to_install("o/iris", None, ["linux-64", "win-64"], said.append)
    assert rel.tag == "v9.9.9-rc.1" and rel.version == "9.9.9" and said == []
    assert rs.usable(rel, "linux-64") and rs.usable(rel, "win-64")
    parts = rs.plan(rel, ["linux-64"], ["iris"])
    assert [p.name for p in parts if p.component == "iris"] == ["iris-9.9.9-linux-64.zip"]


def test_setup_installs_iris_and_nothing_for_an_ai(rs, server, tmp_path, monkeypatch):
    """IRIS is the only component: no built-in AI model, no GPU build (5.17), no Cellpose, no Fiji."""
    assert rs.DEFAULT == ("iris",) and set(rs.COMPONENTS) == {"iris"}
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(rs, "this_system", lambda: "linux-64")
    kit, target = tmp_path / "kit", tmp_path / "r"
    assert rs.main(["--repo", "o/iris", "--kit", str(kit), "--download"]) == 0  # (no --with: the default)
    assert rs.main(["--repo", "o/iris", "--kit", str(kit), "--install", str(target)]) == 0
    names = {p["name"] for p in json.loads((kit / "kit.json").read_text())["parts"]}
    assert (
        "cpsam" not in names
        and not any(n.endswith("cellpose.zip") for n in names)
        and not any(".gguf" in n or n.startswith("llama-") for n in names)
    )
    assert not (target / "calls.txt").exists()  # (the installed IRIS was asked to do nothing more)


def test_the_windows_setup_says_what_it_is():
    """Windows Defender guesses at a program with nothing in Properties > Details; Setup's build
    fills them in (PyInstaller reads this text with its own classes of these names)."""
    spec = importlib.util.spec_from_file_location("setup_build", ROOT / "packaging" / "setup" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)

    def kind(*names):
        return lambda *a, **kw: {**dict(zip(names, a, strict=False)), **kw}

    classes = {"VSVersionInfo": kind("ffi", "kids"), "FixedFileInfo": kind(), "StringFileInfo": kind("kids"),
               "StringTable": kind("name", "kids"), "StringStruct": lambda name, val: (name, val),
               "VarFileInfo": kind("kids"), "VarStruct": kind("name", "kids")}  # fmt: skip
    version = build.setup_version()
    info = eval(build.version_info(version, build.publisher(), "someone/iris"), classes)  # noqa: S307
    assert set(info["ffi"]) == {"filevers", "prodvers", "mask", "flags", "OS", "fileType", "subtype", "date"}
    assert info["ffi"]["filevers"] == (*map(int, version.split(".")), 0) and len(info["ffi"]["filevers"]) == 4
    said = dict(info["kids"][0]["kids"][0]["kids"])
    assert said["ProductName"] == "IRIS Setup" and said["FileVersion"] == version
    assert said["CompanyName"] == build.publisher() != ""
    assert said["OriginalFilename"] == "iris-setup-windows.exe" and "someone/iris" in said["Comments"]
    assert all(said.values())
    text = (ROOT / "packaging" / "setup" / "build.py").read_text(encoding="utf-8")
    assert '"--version-file"' in text and '"--noupx"' in text
    # the release builds PyInstaller's loader itself on Windows (bundle.yml), and so does the check
    for flow in ("bundle.yml", "setup-windows.yml"):
        assert "PYINSTALLER_COMPILE_BOOTLOADER" in (ROOT / ".github" / "workflows" / flow).read_text(encoding="utf-8")
