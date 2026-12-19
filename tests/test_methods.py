"""Counting methods (5.6): several per image, each with its own results; their settings, preview,
tuning and training; parallel runs; corrected masks with ICP8 marks and tables that match them."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import tifffile

from helpers import img, make_ws, run_cli
from recap.errors import RecapError
from recap.modules.manager import ModuleManager
from recap.workspace import Workspace

# A method with everything a module can offer: options, preview, tuning, training, two pipelines.
METHOD_MODULE = """
import json
from pathlib import Path
import re

import numpy as np
from pydantic import BaseModel, Field
from skimage.filters import threshold_otsu
from skimage.measure import label
from recap.modules.api import Module, make_result, measure_objects


class Options(BaseModel):
    min_area: int = Field(20, ge=0, description="Leave out objects smaller than this (px)")
    scale: float = Field(1.0, gt=0, description="Otsu threshold times this")


MODULE = Module(options=Options, tuning={"min_area": [5, 20, 60], "scale": [0.8, 1.0]})


def _threshold(a, scale):
    a = a.astype(float)
    return label(a > threshold_otsu(a) * scale).astype(np.int32)


def _objects(ctx, scale):
    labels = _threshold(ctx.channel("dapi"), scale)
    for lab in range(1, labels.max() + 1):
        if (labels == lab).sum() < ctx.options.min_area:
            labels[labels == lab] = 0
    return labels


def _scale(ctx):
    if ctx.model_path is not None:  # a trained version: its own scale
        return json.loads((ctx.model_path / "model.json").read_text())["scale"]
    return ctx.options.scale


@MODULE.pipeline(description="Otsu, objects of at least min_area")
def otsu(ctx):
    labels = _objects(ctx, _scale(ctx))
    return make_result(labels, measure_objects(labels, ctx.channels), ctx.channels)


@MODULE.pipeline(description="Everything bright, no size limit")
def bright(ctx):
    labels = _threshold(ctx.channel("dapi"), 0.5)
    return make_result(labels, measure_objects(labels, ctx.channels), ctx.channels)


PREVIEWS = []


@MODULE.preview
def quick(ctx):
    PREVIEWS.append(ctx.options.min_area)
    return otsu(ctx)


@MODULE.train
def learn(examples, out, options, progress):
    progress(1, 1)
    (out / "model.json").write_text(json.dumps({"scale": 1.0, "n": len(examples),
                                                "vrc": sum(sum(e.vrc.values()) for e in examples)}))
    return {"examples": len(examples)}
"""


def _ws_with_method(synth_dir) -> tuple[Workspace, ModuleManager]:
    make_ws(synth_dir)
    ModuleManager(synth_dir).ensure_files()
    ws = Workspace(synth_dir)
    folder = synth_dir / "modules" / "otsu-plus"
    (folder / "tests").mkdir(parents=True)
    (folder / "recap-module.yaml").write_text("name: otsu-plus\nversion: 1.0.0\n", encoding="utf-8")
    (folder / "module.py").write_text(METHOD_MODULE, encoding="utf-8")
    mm = ModuleManager(ws.root)
    mm.add(str(folder))
    return ws, mm


def test_every_pipeline_is_a_method_and_each_keeps_its_own_results(synth_dir):
    ws, mm = _ws_with_method(synth_dir)
    assert [m.id for m in mm.methods()] == ["hsv1-nuclei", "otsu-plus:otsu", "otsu-plus:bright"]
    with pytest.raises(RecapError, match="several pipelines; name one"):
        mm.method("otsu-plus")
    assert run_cli("run", synth_dir, "--method", "all").exit_code == 0  # one run per method
    own, otsu = ws.status(), ws.status("otsu-plus:otsu")
    assert {r["state"] for r in own} == {"up to date"} and {r["state"] for r in otsu} == {"up to date"}
    assert {r["counting_method"] for r in otsu} == {"otsu-plus:otsu"}
    sha = own[0]["sha256"]
    folder = ws.image_folder(sha)
    assert (folder / "methods" / "otsu-plus+otsu").is_dir() and (folder / "methods" / "otsu-plus+bright").is_dir()
    # a module setting changes only that method's state
    ws.update_level("workspace", "", {"modules.otsu-plus.min_area": 30})
    assert {r["state"] for r in ws.status()} == {"up to date"}
    assert {r["state"] for r in ws.status("otsu-plus:otsu")} == {"up to date"}  # (5.14: results keep their settings)
    assert {r["state"] for r in ws.status("otsu-plus:bright")} == {"up to date"}
    with pytest.raises(RecapError, match="no setting nope"):
        ws.update_level("workspace", "", {"modules.otsu-plus.nope": 1})
    with pytest.raises(RecapError, match="invalid setting"):
        ws.update_level("workspace", "", {"modules.otsu-plus.min_area": -1})
    # the active method is what the app shows; switching keeps every method's results
    mm.use_pipeline("otsu-plus:otsu")
    assert ws.active_method() == "otsu-plus:otsu" and ws.status()[0]["counting_method"] == "otsu-plus:otsu"
    res = run_cli("status", synth_dir)
    assert "counting method: otsu-plus:otsu" in res.output
    assert run_cli("status", synth_dir, "--method", "nope").exit_code == 1
    res = run_cli("modules", "list", "-w", synth_dir)
    assert "* otsu-plus:otsu" in res.output and "(settings, training)" in res.output
    # a new batch moves every method's outputs with the image, and the results still open
    ws.assign_batch([sha], "stain B")
    moved = ws.method_folder(sha, "otsu-plus:bright")
    assert "stain B" in str(moved) and (moved / "img1_nuclei.csv").is_file()
    assert ws.latest_masks(sha, "otsu-plus:bright")[1].is_file() and ws.latest_masks(sha, "hsv1-nuclei")[1].is_file()


def test_parallel_runs_give_the_same_results(synth_dir, tmp_path_factory):
    import shutil

    other = tmp_path_factory.mktemp("copy")
    shutil.copytree(synth_dir / "data", other / "data")
    ws_a, _ = _ws_with_method(synth_dir)
    ws_b, _ = _ws_with_method(other)
    assert run_cli("run", synth_dir, "--method", "otsu-plus:otsu").exit_code == 0
    res = run_cli("run", other, "--method", "otsu-plus:otsu", "--jobs", "2")
    assert res.exit_code == 0, res.output
    a = {r["name"]: (r["n_nuclei"], r["n_icp8_pos"]) for r in ws_a.status("otsu-plus:otsu")}
    b = {r["name"]: (r["n_nuclei"], r["n_icp8_pos"]) for r in ws_b.status("otsu-plus:otsu")}
    assert a == b and len(a) == 6
    run = sorted((other / "processed" / "runs").iterdir())[-1]
    log = (run / next(p.name for p in run.iterdir() if p.name.startswith("run_log"))).read_text(encoding="utf-8")
    assert "method_module: otsu-plus:otsu" in log and "jobs: 2" in log
    # recap's own method in two worker processes too
    assert run_cli("run", other, "--jobs", "2").exit_code == 0
    assert {r["state"] for r in ws_b.status()} == {"up to date"}


def test_training_a_modules_method(synth_dir):
    from recap.train import compare_method_models, method_model_in_use, train_method, use_method_model

    ws, mm = _ws_with_method(synth_dir)
    # training: corrected masks with their ICP8 calls, a version, scored, chosen
    run_cli("run", synth_dir)
    r = ws.status()[0]
    lab = tifffile.imread(ws.latest_masks(r["sha256"])[1])
    ws.save_mask(r["sha256"], lab, edited_by="ana", vrc={1: True, 2: False})
    t = train_method(ws, "otsu-plus:otsu")
    model = json.loads((t.path / "model.json").read_text())
    assert t.family == "module-otsu-plus" and model["n"] == 1 and "f1" in t.metrics["new"]
    assert use_method_model(ws, "otsu-plus:otsu", t.version).endswith("v1")
    assert method_model_in_use(ws, "otsu-plus:otsu") == 1
    assert {s["state"] for s in ws.status("otsu-plus:otsu")} == {"not run"}  # (never run with it yet)
    rows = compare_method_models(ws, "otsu-plus:otsu")
    assert [x["model"] for x in rows] == ["without a trained version", "v1"]
    with pytest.raises(RecapError, match="trains StarDist"):
        train_method(ws, "hsv1-nuclei")
    res = run_cli("models", "list", synth_dir)
    assert "module-otsu-plus v1  [in use]" in res.output


def test_a_methods_preview_uses_its_settings(synth_dir):
    from recap.modules.manager import preview

    ws, mm = _ws_with_method(synth_dir)
    sha = ws.status()[0]["sha256"]
    res = preview(ws, sha, "otsu-plus:otsu", {"modules.otsu-plus.min_area": 7})
    mod = mm.method("otsu-plus:otsu").module.module
    assert res.labels.max() >= 1 and len(mod.functions) == 2
    import importlib

    pkg = importlib.import_module(mm.method("otsu-plus:otsu").module.package)
    assert pkg.PREVIEWS[-1] == 7  # the preview function, with the unsaved value
    with pytest.raises(RecapError, match="recap's own method"):
        preview(ws, sha, "hsv1-nuclei", {})


def test_a_corrected_mask_has_vrc_marks_and_a_table_that_matches_it(synth_dir):
    from recap.corrected import counts, measure_mask
    from recap.modules.manager import image_context

    make_ws(synth_dir)
    ModuleManager(synth_dir).ensure_files()
    ws = Workspace(synth_dir)
    run_cli("run", synth_dir)
    r = ws.status()[0]
    labels = tifffile.imread(ws.latest_masks(r["sha256"])[1])
    before = image_context(ws, r["sha256"])
    assert before.source.startswith("hsv1-nuclei run") and set(before.table.label) == set(np.unique(labels)) - {0}
    calls = dict(zip(before.table.label, before.table.icp8_pos, strict=True))
    flip = next(int(k) for k, v in calls.items() if not v)  # an ICP8- nucleus the person says is ICP8+
    labels2 = labels.copy()
    labels2[labels2 == max(calls)] = 0  # and one nucleus deleted
    path = ws.save_mask(r["sha256"], labels2, edited_by="ana", vrc={flip: True, 999: False})
    info = ws.corrected_mask(r["sha256"])
    assert info["vrc"] == {flip: True} and info["path"] == path  # (a mark for a label not in the mask: dropped)
    ctx = image_context(ws, r["sha256"])
    assert ctx.source == "corrected mask 1 (ana)" and ctx.vrc_marks == {flip: True}
    assert set(ctx.table.label) == set(np.unique(ctx.labels)) - {0}  # one row per nucleus of this mask
    row = ctx.table.set_index("label").loc[flip]
    assert row.icp8_pos and not row.icp8_call and row.icp8_marked
    c = counts(ctx.table)
    assert c["nuclei"] == len(calls) - 1 and c["marked"] == 1
    assert image_context(ws, r["sha256"], source="run").source.startswith("hsv1-nuclei run")
    # the same table as measured directly
    t = measure_mask(ctx.labels, ctx.channels, ctx.cfg, {flip: True})
    pd.testing.assert_frame_equal(t, ctx.table)


def test_an_image_is_counted_with_its_own_version_of_the_method(synth_dir):
    """Pinning by image (recap.steps): an image that was run with a module's counting method keeps
    that version of the module; a later version of the module counts only images started after it."""
    from recap import steps
    from recap.modules.manager import release

    make_ws(synth_dir)
    ModuleManager(synth_dir).ensure_files()
    ws = Workspace(synth_dir)
    folder = synth_dir / "modules" / "otsu-plus"
    (folder / "tests").mkdir(parents=True)
    (folder / "recap-module.yaml").write_text("name: otsu-plus\nversion: 0.0.1\n", encoding="utf-8")
    (folder / "module.py").write_text(METHOD_MODULE, encoding="utf-8")
    (folder / "tests" / "test_module.py").write_text("def test_it():\n    assert True\n", encoding="utf-8")
    release(folder, "1.0.0", "ana")
    mm = ModuleManager(ws.root)
    mm.add(str(folder))
    one, two = img(synth_dir, "img1.tif"), img(synth_dir, "img2.tif")
    assert run_cli("run", synth_dir, "-i", one, "--method", "otsu-plus:otsu").exit_code == 0
    sha1 = ws.sha_of(one)
    first = {r["sha256"]: r for r in ws.status("otsu-plus:otsu")}[sha1]["n_nuclei"]
    assert first > 0 and steps.versions(ws, sha1)["otsu-plus"]["now"] == "1.0.0"
    # the module moves on: its method now finds nothing
    (folder / "module.py").write_text(
        METHOD_MODULE.replace("return label(a > threshold_otsu(a) * scale).astype(np.int32)",
                              "return np.zeros(a.shape, np.int32)"), encoding="utf-8")  # fmt: skip
    release(folder, "1.1.0", "ana")
    ModuleManager(ws.root).lock(update=["otsu-plus"])
    assert steps.current(ws, "otsu-plus")["version"] == "1.1.0"
    one, two = img(synth_dir, "img1.tif"), img(synth_dir, "img2.tif")
    res = run_cli("run", synth_dir, "-i", one, "-i", two, "--method", "otsu-plus:otsu")
    assert res.exit_code == 0, res.output
    rows = {r["name"]: r for r in ws.status("otsu-plus:otsu")}
    assert rows["img1.tif"]["n_nuclei"] == first  # (its own version: 1.0.0)
    assert rows["img2.tif"]["n_nuclei"] == 0  # (started after the change: 1.1.0)
    assert steps.versions(ws, ws.sha_of(two))["otsu-plus"]["first"] == "1.1.0"
    # the run's log says which version each image was counted with (not only the workspace's newest)
    import yaml

    from helpers import runs

    doc = yaml.safe_load(next(runs(synth_dir)[-1].glob("run_log_*.yaml")).read_text(encoding="utf-8"))
    said = doc["run"]["pins"]["images"]
    assert said["img1.tif"].startswith("otsu-plus 1.0.0 sha256:") and said["img2.tif"].startswith("otsu-plus 1.1.0 ")
    by_name = {Path(i["image"]).name: i for i in doc["images"]}
    assert by_name["img1.tif"]["counting_module"] == said["img1.tif"]
    assert by_name["img2.tif"]["counting_module"] == said["img2.tif"]
    assert by_name["img1.tif"]["settings_hash"] != by_name["img2.tif"]["settings_hash"]
    # ... and what the workspace says the image's fingerprint is now agrees with what it was run with
    now = ws.current_hashes([sha1, ws.sha_of(two)], "otsu-plus:otsu")
    assert (
        now[sha1] == by_name["img1.tif"]["settings_hash"]
        and now[ws.sha_of(two)] == by_name["img2.tif"]["settings_hash"]
    )
