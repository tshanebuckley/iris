"""What to run on an image: the counting methods and analyses ticked for it, among those that fit
its stains (recap.plan; the app's box under the channels; recap plan; the tools image_plan, set_plan)."""

import json

import pytest

from helpers import make_ws, run_cli
from recap import plan
from recap.errors import RecapError
from recap.modules.manager import ModuleManager
from recap.workspace import Workspace

pytestmark = pytest.mark.real_channels


def _ws(synth_dir):
    make_ws(synth_dir)
    ws = Workspace(synth_dir)
    ws.scan()
    return ws, {r["name"]: r["sha256"] for r in ws.status()}


def test_what_fits_an_image_goes_by_its_chosen_stains(synth_dir):
    ws, sha = _ws(synth_dir)
    ModuleManager(synth_dir).add("builtin:npc-neurons")
    one = sha["img1.tif"]
    o = plan.options(ws, one)
    assert not o["chosen"] and o["stains"] == [] and not any(m["fits"] or m["ticked"] for m in o["methods"])
    assert {a["why"] for a in o["analyses"]} == {"choose the image's stains first"}
    with pytest.raises(RecapError, match="choose its stains first"):
        plan.set(ws, one, ["hsv1-nuclei"])
    ws.set_stains([one], {"dapi": 0, "icp8": 1}, by="ana")
    o = plan.options(ws, one)
    assert o["chosen"] and o["stains"] == ["dapi", "icp8"] and not o["own"]
    methods = {m["id"]: m for m in o["methods"]}
    assert methods["hsv1-nuclei"]["fits"] and methods["hsv1-nuclei"]["ticked"]  # (the workspace's own: the default)
    analyses = {a["key"]: a for a in o["analyses"]}
    assert analyses["hsv1-nuclei/infection_summary"]["fits"] and not analyses["hsv1-nuclei/infection_summary"]["ticked"]
    assert (
        not analyses["npc-neurons/npc_neurons"]["fits"]
        and "needs vimentin" in analyses["npc-neurons/npc_neurons"]["why"]
    )
    # ticked: saved as the image's own; what does not fit, or is not there, is refused with the reason
    got = plan.set(ws, one, analyses=["hsv1-nuclei/infection_summary", "quantify/icp8_signal"], by="ana")
    assert got["own"] and got["methods"] == ["hsv1-nuclei"] and got["by"] == "ana"
    assert got["analyses"] == ["hsv1-nuclei/infection_summary", "quantify/icp8_signal"]
    assert json.loads((ws.image_folder(one) / plan.FILE).read_text())["analyses"] == got["analyses"]
    with pytest.raises(RecapError, match="does not fit its stains .needs vimentin"):
        plan.set(ws, one, analyses=["npc-neurons/npc_neurons"])
    with pytest.raises(RecapError, match="No counting method named cellpose"):
        plan.set(ws, one, methods=["cellpose"])
    assert plan.get(ws, one)["analyses"] == got["analyses"]  # (a refused change leaves the plan as it was)


def test_run_does_what_is_ticked(synth_dir):
    ws, sha = _ws(synth_dir)
    one, two = sha["img1.tif"], sha["img2.tif"]
    ws.set_stains([one, two], {"dapi": 0, "icp8": 1}, by="ana")
    plan.set(ws, one, analyses=["hsv1-nuclei/infection_summary"])
    assert plan.by_method(ws, [one, two]) == {"hsv1-nuclei": [one, two]}
    res = plan.run(ws, [one])
    assert res["methods"] == {"hsv1-nuclei": "completed"}
    (a,) = res["analyses"]
    assert a["analysis"] == "hsv1-nuclei/infection_summary" and a["image"] == "img1.tif"
    assert a.get("skipped") or a["numbers"]["nuclei"] == 4  # (an analysis of unapproved masks may wait)
    rows = {r["name"]: r for r in ws.status()}
    assert rows["img1.tif"]["state"] == "up to date" and rows["img2.tif"]["state"] == "not run"
    # nothing ticked: nothing is counted
    plan.set(ws, two, methods=[], analyses=[])
    assert plan.run(ws, [two]) == {"methods": {}, "analyses": []}


def test_recap_plan_on_the_command_line(synth_dir):
    ws, sha = _ws(synth_dir)
    one = ws.image_path(sha["img1.tif"])
    r = run_cli("plan", one)
    assert r.exit_code == 0 and "stains ? (not chosen)" in r.output and "[x]" not in r.output
    assert run_cli("plan", one, "-a", "quantify/icp8_signal").exit_code != 0  # (its stains are not chosen)
    assert run_cli("channels", one, "dapi=0", "icp8=1").exit_code == 0
    r = run_cli("plan", one, "-a", "quantify/icp8_signal")
    assert r.exit_code == 0 and "[x] hsv1-nuclei" in r.output and "[x] quantify/icp8_signal" in r.output
    assert "[ ] hsv1-nuclei/infection_summary" in r.output
    r = run_cli("run", synth_dir, "-i", one)
    assert r.exit_code == 0 and "img1.tif: quantify/icp8_signal:" in r.output
    assert "[ ] quantify/icp8_signal" in run_cli("plan", one, "--no-analyses").output


def test_the_plan_box_under_the_channels(synth_dir, monkeypatch):
    pytest.importorskip("qtpy")
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QApplication

    from recap.gui import common
    from recap.gui.planbox import PlanBox

    app = QApplication.instance() or QApplication([])  # noqa: F841
    ws, sha = _ws(synth_dir)
    one = sha["img1.tif"]
    said = []

    class Win:
        images = None

        def say(self, text):
            said.append(text)

        def open_row(self):
            return next(r for r in ws.status() if r["sha256"] == one)

        def use_method(self, m):
            said.append(f"method {m}")

    monkeypatch.setattr(common.STATE, "workspace", ws)
    box = PlanBox(Win())
    box.refresh(Win().open_row())
    assert box.list.isHidden() and not box.run_btn.isEnabled() and "Choose this image's stains first" in box.head.text()
    ws.set_stains([one], {"dapi": 0, "icp8": 1}, by="ana")
    box.refresh(Win().open_row())
    assert not box.list.isHidden() and "<b>dapi, icp8</b>" in box.head.text() and box.run_btn.isEnabled()
    assert box.ticked("methods") == ["hsv1-nuclei"] and box.ticked("analyses") == []
    fit = box.item("hsv1-nuclei/infection_summary")
    assert fit.flags() & Qt.ItemFlag.ItemIsEnabled and fit.text().strip() == "hsv1-nuclei / infection summary"
    unfit = box.item("quantify/colocalization")  # (needs a marker stain this image does not have)
    assert not unfit.flags() & Qt.ItemFlag.ItemIsEnabled and "Does not fit this image: needs marker" in unfit.toolTip()
    fit.setCheckState(Qt.CheckState.Checked)  # (saved at once)
    assert plan.get(ws, one)["analyses"] == ["hsv1-nuclei/infection_summary"] and plan.get(ws, one)["own"]
    assert box.ticked("analyses") == ["hsv1-nuclei/infection_summary"] and said == []
    box.item("hsv1-nuclei").setCheckState(Qt.CheckState.Unchecked)
    assert plan.get(ws, one)["methods"] == [] and box.run_btn.isEnabled()  # (an analysis is still ticked)
