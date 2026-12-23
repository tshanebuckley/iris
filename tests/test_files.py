"""Where a workspace's files are (recap.fileindex, `recap files`, the image_files tool): answered from
the workspace database, kept up to date from the folders, so nothing searches the file system."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from helpers import img, make_ws, run_cli
from recap import exports, fileindex
from recap.ai import tools
from recap.db import FileRow
from recap.errors import RecapError
from recap.runner import run_workspace
from recap.workspace import Workspace


@pytest.fixture
def ws(synth_dir):
    w = Workspace(make_ws(synth_dir))
    run_workspace(w, [img(w.root, "img1.tif")])
    return w


def _rows(ws):
    from sqlmodel import select

    with ws.session() as s:
        return list(s.exec(select(FileRow)))


def test_an_images_files_come_from_the_database_and_follow_the_folders(ws):
    assert _rows(ws) == []  # (nothing recorded until it is asked for)
    found = fileindex.find(ws, "img1.tif")
    kinds = {r["kind"]: r for r in found}
    assert {"image", "nuclei_table", "labels", "qc_picture", "settings_as_run"} <= set(kinds)
    assert all(Path(r["path"]).is_absolute() and Path(r["path"]).is_file() for r in found)
    assert kinds["nuclei_table"]["path"].endswith("img1_nuclei.csv") and kinds["nuclei_table"]["image"] == "img1.tif"
    assert kinds["image"]["path"] == str(img(ws.root, "img1.tif")) and kinds["labels"]["method"] == "hsv1-nuclei"
    assert found[0]["kind"] == "image" and kinds["labels"]["what"].startswith("the nuclei mask")
    assert fileindex.find(ws, "img1") == found and fileindex.find(ws, kinds["image"]["relative"][:0] + "img1.tif")
    recorded = {r.path for r in _rows(ws)}
    assert kinds["labels"]["relative"] in recorded and len(recorded) == len(found)
    # asked again: the same rows, straight from the table (no folder is read: nothing changed)
    import time

    time.sleep(fileindex.SLACK_S + 0.3)  # (folders that changed a moment before the rows were made are read again)
    fileindex.find(ws, "img1.tif")
    at = {r.path: r.indexed_at for r in _rows(ws)}
    assert fileindex.find(ws, "img1.tif", kind="labels") == [kinds["labels"]]
    assert {r.path: r.indexed_at for r in _rows(ws)} == at
    # a file added to the image's folder is found the next time (its folder changed), one removed is gone
    extra = Path(kinds["labels"]["path"]).with_name("notes.txt")
    extra.write_text("x")
    again = fileindex.find(ws, "img1.tif")
    assert (
        str(extra) in [r["path"] for r in again]
        and next(r for r in again if r["path"] == str(extra))["kind"] == "output"
    )
    extra.unlink()
    assert str(extra) not in [r["path"] for r in fileindex.find(ws, "img1.tif")]
    # a picture taken of the image, and a corrected mask, are its files too
    from recap import agentwork

    shot = agentwork.snapshot(ws, ws.sha_of(img(ws.root, "img1.tif")))
    edit, _, _ = agentwork.load_edit(ws, ws.sha_of(img(ws.root, "img1.tif")))
    agentwork.save_edit(ws, ws.sha_of(img(ws.root, "img1.tif")), edit, "ana")
    kinds = {r["kind"] for r in fileindex.find(ws, "img1.tif")}
    assert {"snapshot", "corrected_mask"} <= kinds
    assert [r["path"] for r in fileindex.find(ws, "img1.tif", kind="snapshot")] == [shot["file"]]
    assert fileindex.find(ws, "img1.tif", text="NUCLEI.CSV")[0]["kind"] == "nuclei_table"
    # an image not run yet has its own file only; the workspace's own files are listed apart
    assert [r["kind"] for r in fileindex.find(ws, "img2.tif")] == ["image"]
    own = {r["kind"] for r in fileindex.find(ws, fileindex.WORKSPACE)}
    assert {"settings", "database", "run_summary", "run_nuclei", "run_log"} <= own
    assert all(r["image"] is None for r in fileindex.find(ws, fileindex.WORKSPACE))
    everything = fileindex.find(ws)
    assert {r["image"] for r in everything} >= {"img1.tif", "img2.tif", None}
    assert len(fileindex.find(ws, kind="image")) == 6
    with pytest.raises(RecapError, match="no image of this workspace"):
        fileindex.find(ws, "nothing.tif")
    with pytest.raises(RecapError, match="No kind of file named 'tables'. Kinds: image, nuclei_table"):
        fileindex.find(ws, kind="tables")


def test_recap_files_and_the_assistants_tool_answer_from_it(ws):
    out = run_cli("files", str(ws.root), "-i", "img1.tif")
    assert out.exit_code == 0 and "nuclei_table" in out.output and "img1_nuclei.csv" in out.output
    rows = json.loads(run_cli("files", str(ws.root), "-k", "nuclei_table", "--json").output)
    assert [Path(r["path"]).name for r in rows] == ["img1_nuclei.csv"] and rows[0]["image"] == "img1.tif"
    assert "(workspace)" in run_cli("files", str(ws.root), "-i", "workspace").output
    kinds = run_cli("files", "--kinds").output
    assert "nuclei_table" in kinds and "corrected_mask" in kinds and "one row per nucleus" in kinds
    assert "No such file is recorded" in run_cli("files", str(ws.root), "-i", "img2.tif", "-k", "labels").output
    bad = run_cli("files", str(ws.root), "-i", "nope.tif")
    assert bad.exit_code != 0 and "no image of this workspace" in bad.output
    assert run_cli("files", str(ws.root), "--refresh", "--find", "recap.yaml").output.count("recap.yaml") >= 1
    # the tool an AI assistant has (recap mcp): full paths, the kinds explained, no folder search needed
    c = SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)
    got = tools.image_files(c, "img1.tif")
    assert got["workspace"] == str(ws.root) and "nuclei_table" in got["kinds"]
    table = next(f for f in got["files"] if f["kind"] == "nuclei_table")
    assert Path(table["path"]).is_file() and table["image"] == "img1.tif"
    assert [f["kind"] for f in tools.image_files(c, "", "image")["files"]] == ["image"] * 6
    assert {f["kind"] for f in tools.image_files(c, "workspace")["files"]} >= {"settings", "database"}
    from recap import mcp_server

    assert mcp_server.TOOLS["image_files"] == mcp_server.READ
    assert "image_files" in mcp_server.INSTRUCTIONS and "never run a script" in mcp_server.INSTRUCTIONS
    assert "no Cellpose" in mcp_server.INSTRUCTIONS


def test_nothing_recap_tells_an_assistant_offers_cellpose():
    """Cellpose was removed in 5.14; a skill still named it as a way to segment, and an assistant
    believed it. What assistants read names the two models there are, and says there is no Cellpose."""
    import recap

    root = Path(recap.__file__).parent
    for f in [*root.glob("ai/skills/*/SKILL.md"), *root.glob("modules/builtin/*/skills/*/SKILL.md")]:
        for line in f.read_text(encoding="utf-8").splitlines():
            assert "cellpose" not in line.lower() or "no cellpose" in line.lower(), f"{f}: {line}"


def test_a_mask_is_saved_alone_as_it_is_now(ws, tmp_path):
    sha = ws.sha_of(img(ws.root, "img1.tif"))
    names = exports.masks(ws, sha)
    assert list(names)[:2] == ["nuclei", "icp8"] and names["nuclei"] == "Nuclei"
    assert exports.masks(ws, ws.sha_of(img(ws.root, "img2.tif"))) == {}  # (not run: no masks)
    nuclei, pos = exports.mask(ws, sha, "nuclei"), exports.mask(ws, sha, "icp8")
    assert nuclei.dtype == np.int32 and nuclei.max() == 4 and pos.dtype == np.int32
    assert set(np.unique(pos)) <= set(np.unique(nuclei)) and 0 < (pos > 0).sum() < (nuclei > 0).sum()
    f = exports.save_mask(tmp_path / "out" / "mine", nuclei)
    import tifffile

    assert f.name == "mine.tif" and np.array_equal(tifffile.imread(f), nuclei)
    with pytest.raises(RecapError, match="no mask named 'cells'"):
        exports.mask(ws, sha, "cells")
