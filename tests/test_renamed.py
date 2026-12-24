"""IRIS was called recap up to 6.x: what recap left on a computer is taken over (iris.renamed)."""

import json
import sqlite3
import subprocess
import sys

import pytest

from helpers import make_ws
from iris import renamed
from iris.errors import IrisError
from iris.workspace import Workspace, open_workspace, workspace_root


def _as_recap_left_it(root):
    """Turn a workspace IRIS made into one as recap 7.0.0 left it: its file names, and the database
    one migration back (the column and the key that were named after recap)."""
    from alembic import command
    from sqlalchemy import create_engine

    from iris import db

    engine = create_engine(f"sqlite:///{root / 'iris-data' / 'iris.db'}")
    with engine.begin() as conn:
        command.downgrade(db.alembic_config(conn), "0009")
    engine.dispose()
    for new, old in (("iris.db", "recap.db"),):
        (root / "iris-data" / new).rename(root / "iris-data" / old)
    for old, new in renamed.WORKSPACE_FILES:
        if (root / new).exists():
            (root / new).rename(root / old)


def test_a_recap_workspace_is_renamed_once_and_keeps_everything(synth_dir):
    ws = Workspace(make_ws(synth_dir))
    ws.scan()
    shas = [r["sha256"] for r in ws.status()]
    ws.set_stains(shas, {"dapi": 0, "icp8": 1}, by="ana")
    (synth_dir / ".irisignore").write_text("data/img6.tif\n", encoding="utf-8")
    before = [(r["name"], r["state"], r["stains"]) for r in ws.status()]
    ws.engine.dispose()
    _as_recap_left_it(synth_dir)
    assert (synth_dir / "recap.yaml").is_file() and (synth_dir / "recap-data" / "recap.db").is_file()
    assert not (synth_dir / "iris.yaml").exists() and renamed.is_old_workspace(synth_dir)
    con = sqlite3.connect(synth_dir / "recap-data" / "recap.db")
    assert "recap_version" in [r[1] for r in con.execute("PRAGMA table_info(runs)")]
    assert dict(con.execute("SELECT key, value FROM meta"))["recap_version"]
    con.close()

    assert workspace_root(synth_dir / "data") == synth_dir  # (found by recap's names)
    ws = open_workspace(synth_dir)
    assert ws.renamed[:2] == ["recap-data -> iris-data", "recap.yaml -> iris.yaml"]
    assert ".recapignore -> .irisignore" in ws.renamed and "iris-data/recap.db -> iris-data/iris.db" in ws.renamed
    assert not list(synth_dir.glob("recap*")) and not (synth_dir / ".recapignore").exists()
    assert [(r["name"], r["state"], r["stains"]) for r in ws.status()] == before
    assert ws.upgrade is not None and ws.upgrade.backup.is_file()  # (the database was backed up, then upgraded)
    con = sqlite3.connect(ws.db_path)
    assert "iris_version" in [r[1] for r in con.execute("PRAGMA table_info(runs)")]
    meta = dict(con.execute("SELECT key, value FROM meta"))
    con.close()
    assert "recap_version" not in meta and meta["iris_version"]
    ws.engine.dispose()
    again = open_workspace(synth_dir)  # the second time there is nothing to do
    assert again.renamed == [] and again.upgrade is None


def test_nothing_of_iris_is_replaced_by_what_recap_left(tmp_path):
    (tmp_path / "iris.yaml").write_text("input: {images: []}\n", encoding="utf-8")
    (tmp_path / "recap.yaml").write_text("input: {images: [old.tif]}\n", encoding="utf-8")
    (tmp_path / "iris-data").mkdir()  # (empty: made by a start that found nothing; recap's takes its place)
    (tmp_path / "recap-data").mkdir()
    (tmp_path / "recap-data" / "moves.csv").write_text("x\n", encoding="utf-8")
    done = renamed.move_workspace(tmp_path)
    assert done == ["recap-data -> iris-data"] and (tmp_path / "iris-data" / "moves.csv").is_file()
    assert (tmp_path / "recap.yaml").is_file() and "old.tif" not in (tmp_path / "iris.yaml").read_text()
    assert renamed.move_workspace(tmp_path / "nowhere") == []


def test_a_file_that_cannot_be_renamed_says_to_close_recap(tmp_path, monkeypatch):
    (tmp_path / "recap.yaml").write_text("input: {images: []}\n", encoding="utf-8")
    from pathlib import Path

    def refuse(self, target):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "rename", refuse)
    with pytest.raises(IrisError, match="close it and try again"):
        Workspace(tmp_path)
    assert (tmp_path / "recap.yaml").is_file()


def test_recaps_settings_are_copied_once_without_its_logs_and_launcher(tmp_path):
    old, new = tmp_path / "recap", tmp_path / "iris"
    (old / "logs").mkdir(parents=True)
    (old / "logs" / "recap.log").write_text("x")
    (old / "settings.yaml").write_text("counter_name: ana\n", encoding="utf-8")
    (old / "secrets.json").write_text("{}")
    (old / "recap.cmd").write_text("old launcher")
    (old / "recap.ico").write_text("old icon")
    assert renamed.copy_settings(new) is True
    assert sorted(p.name for p in new.iterdir()) == ["secrets.json", "settings.yaml"]
    assert (old / "settings.yaml").is_file()  # (recap's own folder is left as it is)
    (old / "settings.yaml").write_text("counter_name: changed\n", encoding="utf-8")
    assert renamed.copy_settings(new) is False and "ana" in (new / "settings.yaml").read_text()
    assert renamed.copy_settings(tmp_path / "elsewhere" / "iris") is False  # (no recap folder next to it)


OLD_MODULE = """
from recap.errors import RecapError
from recap.explore import threshold
from recap.modules.api import Module, make_result, measure_objects

MODULE = Module()


@MODULE.pipeline(description="Otsu threshold of DAPI, nothing infected")
def count(ctx):
    if ctx is None:
        raise RecapError("no image")
    labels = threshold(ctx.channel("dapi")).labels
    return make_result(labels, measure_objects(labels, ctx.channels), ctx.channels)
"""


def test_a_module_written_for_recap_still_loads(tmp_path):
    from iris.modules import loader, store
    from iris.modules.spec import manifest_file, read_manifest

    folder = tmp_path / "old-one"
    folder.mkdir()
    text = 'name: old-one\nversion: 1.0.0\napi: 2\nrecap: ">=5.9"\n'
    (folder / "recap-module.yaml").write_text(text, encoding="utf-8")
    (folder / "module.py").write_text(OLD_MODULE, encoding="utf-8")
    assert manifest_file(folder).name == "recap-module.yaml"
    man = read_manifest(folder)
    assert man.name == "old-one" and man.iris == ">=5.9"
    loaded = loader.load(folder, store.tree_hash(folder))
    assert loaded is not None
    (folder / "iris-module.yaml").write_text("name: old-one\nversion: 2.0.0\n", encoding="utf-8")
    assert manifest_file(folder).name == "iris-module.yaml"  # (IRIS's own name wins when both are there)


def test_code_that_imports_recap_gets_iris():
    code = (
        "import recap, iris, recap.workspace, iris.workspace\n"
        "from recap import notebook_data as nd\n"
        "from recap.errors import RecapError\n"
        "import iris.notebook_data, iris.errors\n"
        "assert recap.workspace is iris.workspace and nd is iris.notebook_data\n"
        "assert RecapError is iris.errors.IrisError and recap.__version__ == iris.__version__\n"
        "assert iris.workspace.__spec__.name == 'iris.workspace' and recap.process_image is iris.process_image\n"
        "print('ok')\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.stdout.strip() == "ok", out.stderr[-2000:]


def test_what_recap_installed_is_found_by_its_old_names(tmp_path):
    from iris import desktop, mcp_server, uninstall

    def install(folder, launcher):
        (folder / "env").mkdir(parents=True)
        (folder / launcher).write_text("x")
        return folder

    new = install(tmp_path / "share" / "iris" / "7.0.0", "iris")
    old = install(tmp_path / "share" / "recap" / "6.1.0", "recap")
    assert uninstall.is_install(old) and uninstall.other_versions(new) == [old]
    mac_new = install(tmp_path / "Applications" / "iris-7.0.0", "iris")
    mac_old = install(tmp_path / "Applications" / "recap-6.1.0", "recap")
    assert uninstall.other_versions(mac_new) == [mac_old]
    said = uninstall.remove_older(new)
    assert not old.exists() and not old.parent.exists() and any("removed the older" in s for s in said)
    # recap's desktop icon is ours to remove; its entry in an AI app is replaced like an older IRIS's
    icon = tmp_path / "recap.desktop"
    icon.write_text("[Desktop Entry]\nX-Recap-Desktop-Icon=true\n", encoding="utf-8")
    assert desktop._is_ours(icon)
    assert mcp_server._is_iris("recap", {"command": "x"}) and mcp_server._is_iris("iris", {})
    assert mcp_server._is_iris("nuclei", {"command": "C:/x/recap.cmd", "args": ["mcp"]})
    assert mcp_server._is_iris("nuclei", {"command": "python", "args": ["-m", "recap", "mcp"]})
    assert not mcp_server._is_iris("other", {"command": "python", "args": ["-m", "other", "mcp"]})


def test_values_saved_under_recaps_name_are_read(tmp_path, synth_dir):
    from iris import regions
    from iris.modules import store

    # a region IRIS's own check flagged, saved by recap
    ws = Workspace(make_ws(synth_dir))
    ws.scan()
    sha = ws.status()[0]["sha256"]
    f = regions._file(ws, sha)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"next": 2, "regions": [{"id": 1, "by": "recap", "state": "open"}]}), encoding="utf-8")
    assert regions._read(ws, sha)["regions"][0]["by"] == regions.IRIS
    # the option value that means "IRIS's own ICP8+ cut-off"
    sys.path.insert(0, str(store.Path(regions.__file__).parent / "modules" / "builtin" / "quantify"))
    try:
        import importlib

        quantify_module = importlib.import_module("module")
        assert quantify_module.CompartmentOptions(threshold="recap").threshold == "iris"
    finally:
        sys.path.pop(0)
        sys.modules.pop("module", None)
    # a module archive exported by recap (.recapmod, recapmod.json inside)
    import zipfile

    arch = tmp_path / "cell-area-1.0.0.recapmod"
    with zipfile.ZipFile(arch, "w") as z:
        z.writestr("recapmod.json", json.dumps({"name": "cell-area", "version": "1.0.0", "hash": "x"}))
    assert store.archive_info(arch)["name"] == "cell-area" and arch.suffix in store.ARCHIVE_SUFFIXES


def test_a_metadata_document_written_for_recap_is_read():
    from iris import metadata_io

    doc = metadata_io.load("recap_metadata: 1\nworkspace: {moi: 1}\n")  # (the first line recap wrote)
    assert doc["workspace"] == {"moi": 1}


def test_a_recap_workspace_is_not_turned_away_before_it_is_opened(tmp_path):
    """The places that ask "is this a workspace?" before making one (the assistant's connection, the
    app's Open, `iris ai`) looked for iris.yaml only: a recap workspace was "not an IRIS workspace"."""
    (tmp_path / "recap.yaml").write_text("input: {images: []}\n", encoding="utf-8")
    assert renamed.has_settings(tmp_path) and (tmp_path / "iris.yaml").is_file()
    ws = Workspace(tmp_path)
    assert ws.renamed == ["recap.yaml -> iris.yaml"]  # (still said, though it was renamed a moment before)
    assert Workspace(tmp_path).renamed == [] and not renamed.has_settings(tmp_path / "nowhere")
