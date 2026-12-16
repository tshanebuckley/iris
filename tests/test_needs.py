"""What an analysis needs first (recap.modules.api: needs): recap checks each image before running,
skips the images that are not ready with the reason and what to do, and modules that need other
modules bring recap's own along."""

import shutil

import numpy as np
import pytest
import tifffile

from helpers import img, make_ws, run_cli
from recap import notebook_data as nd
from recap.errors import RecapError
from recap.modules.api import Module, check_need
from recap.modules.manager import ModuleManager


def _shas(ws):
    return [r["sha256"] for r in ws.status()]


def test_need_declarations_are_checked():
    for ok in ("nuclei", "vrc", "channel:marker", "channel:{channel_a}", "analysis:quantify/spots"):
        assert check_need(ok) == ok
    assert check_need("channel:vimentin")  # (any stain name)
    for bad in ("counts", "channel:Two Words", "analysis:quantify", "channel:{Bad}"):
        with pytest.raises(RecapError, match="needs:"):
            check_need(bad)
    m = Module()
    with pytest.raises(RecapError, match="needs:"):
        m.analysis(needs=["nuclie"])(lambda ctx: {})


def test_an_image_must_be_counted_and_have_the_channels_first(synth_dir):
    make_ws(synth_dir)
    mm = ModuleManager(synth_dir)
    mm.add("builtin:npc-neurons")
    ws = nd.find_workspace(str(synth_dir))
    checks = mm.readiness(ws, "npc-neurons", "npc_neurons", _shas(ws))
    assert len(checks) == 6 and all(not c.ready and c.fix == "count" for c in checks)
    assert "not counted yet: run the VRC counting first" in checks[0].message()
    res = run_cli("modules", "run", "npc-neurons", "npc_neurons", img(synth_dir, "img1.tif"), "-w", synth_dir)
    assert res.exit_code == 1 and "cannot run yet" in res.output and "VRC counting first" in res.output
    assert "not counted" in nd.not_ready(ws, "npc-neurons", "npc_neurons")

    assert run_cli("run", synth_dir).exit_code == 0
    checks = mm.readiness(ws, "npc-neurons", "npc_neurons", _shas(ws))  # counted; no marker channel set
    assert all(c.fix == "settings" and "it has no vimentin stain" in c.message() for c in checks)
    assert all(c.ready for c in mm.readiness(ws, "npc-neurons", "npc_neurons", _shas(ws), {"channel": "1"}))
    assert all(c.ready and not c.warnings for c in mm.readiness(ws, "quantify", "icp8_signal", _shas(ws)))
    assert nd.not_ready(ws, "quantify", "icp8_signal") == ""

    res = run_cli("settings", "set", "filters.min_focus=0.5", "-w", synth_dir)  # the counts are now old
    assert res.exit_code == 0, res.output
    checks = mm.readiness(ws, "quantify", "icp8_signal", _shas(ws))  # still ready, with a warning
    assert all(c.ready and c.fix == "count" and "out of date" in c.warnings[0] for c in checks)
    assert "out of date" in nd.not_ready(ws, "quantify", "icp8_signal")


def test_images_that_are_not_ready_are_skipped_with_the_reason(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    new = synth_dir / "img7.tif"  # an image added after the run: not counted
    data = tifffile.imread(img(synth_dir, "img1.tif"))
    tifffile.imwrite(new, (data + np.ones_like(data)).astype(data.dtype))
    assert run_cli("status", synth_dir).exit_code == 0  # (recap finds it)
    res = run_cli("modules", "run", "quantify", "icp8_signal", "-w", synth_dir)  # (every image with results)
    assert res.exit_code == 0 and "skipped" not in res.output
    ws = nd.find_workspace(str(synth_dir))
    out = ModuleManager(synth_dir).run_analysis(ws, "quantify", "icp8_signal", _shas(ws))
    skipped = [r for r in out if "skipped" in r]
    assert len(out) == 7 and [r["image"] for r in skipped] == ["img7.tif"] and skipped[0]["fix"] == "count"
    assert sum("numbers" in r for r in out) == 6
    res = run_cli("modules", "run", "quantify", "icp8_signal", img(synth_dir, "img7.tif"), img(synth_dir, "img2.tif"),
                  "-w", synth_dir)  # fmt: skip
    assert res.exit_code == 0 and "img7.tif: skipped: not counted yet" in res.output and "1 of 2" in res.output


NEEDER = """
from recap.modules.api import Module

MODULE = Module()


@MODULE.analysis(description="Spots per nucleus, doubled", needs=["analysis:quantify/spots"])
def doubled(ctx):
    return {"ok": 1}
"""


def _module(root, name, requires):
    d = root / "modules" / name
    (d / "tests").mkdir(parents=True)
    (d / "recap-module.yaml").write_text(
        f"name: {name}\nversion: 1.0.0\ntitle: {name}\napi: 1\nentry: module.py\nrequires: {requires}\n",
        encoding="utf-8",
    )
    (d / "module.py").write_text(NEEDER, encoding="utf-8")
    return d


def test_modules_that_need_others(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    mm = ModuleManager(synth_dir)
    _module(synth_dir, "needer", "{npc-neurons: '>=1.0'}")
    name, _ = mm.add("modules/needer")  # recap's own requirement comes along
    assert name == "needer" and {"needer", "npc-neurons"} <= set(mm.spec().modules)
    with pytest.raises(RecapError, match="needer need.* npc-neurons: remove needer first"):
        mm.remove("npc-neurons")
    rows = {r["name"]: r for r in mm.status()}
    assert rows["needer"]["requires"] == {"npc-neurons": ">=1.0"} and rows["npc-neurons"]["needed_by"] == ["needer"]
    mm.remove("needer")
    mm.remove("npc-neurons")
    shutil.rmtree(synth_dir / "modules" / "needer")
    _module(synth_dir, "lonely", "{someone-elses: '>=2'}")
    with pytest.raises(RecapError, match="needs module someone-elses .* add someone-elses first"):
        mm.add("modules/lonely")
    assert "lonely" not in mm.spec().modules
    # an analysis that needs another analysis's saved results
    _module(synth_dir, "needer2", "{}")
    mm.add("modules/needer2")
    ws = nd.find_workspace(str(synth_dir))
    one = [ws.status()[0]["sha256"]]
    c = mm.readiness(ws, "needer2", "doubled", one)[0]
    assert not c.ready and c.fix == "analysis:quantify/spots" and "quantify / spots has not been run" in c.message()
    mm.run_analysis(ws, "quantify", "spots", one)
    assert mm.readiness(ws, "needer2", "doubled", one)[0].ready


def test_a_workspace_with_only_recaps_modules_locks_itself(synth_dir):
    """(The example workspace in a fresh clone: recap-modules.yaml lists npc-neurons, and the lock
    is not in git.)"""
    from recap.modules.spec import LOCK

    make_ws(synth_dir)
    ModuleManager(synth_dir).add("builtin:npc-neurons")
    (synth_dir / LOCK).unlink()
    lk = ModuleManager(synth_dir).check_current()
    assert "npc-neurons" in lk.modules and (synth_dir / LOCK).is_file()
