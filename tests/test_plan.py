"""What to run on an image: the counting methods and analyses ticked for it, among those that fit
its stains (iris.plan; the app's box under the channels; iris plan; the tools image_plan, set_plan)."""

import json

import pytest

from helpers import make_ws, run_cli
from iris import plan
from iris.errors import IrisError
from iris.modules.manager import ModuleManager
from iris.workspace import Workspace

pytestmark = pytest.mark.real_channels


def _ws(synth_dir):
    make_ws(synth_dir)
    ws = Workspace(synth_dir)
    ws.scan()
    return ws, {r["name"]: r["sha256"] for r in ws.status()}


def _three(synth_dir):
    """A workspace whose first image has a third channel, named vimentin by a person."""
    import numpy as np
    import tifffile

    from conftest import make_synthetic

    a = make_synthetic(0)
    tifffile.imwrite(synth_dir / "data" / "three.tif", np.stack([a[0], a[1], a[1][::-1]]))
    ws, sha = _ws(synth_dir)
    ws.set_stains([sha["three.tif"]], {"dapi": 0, "icp8": 1, "vimentin": 2}, by="ana")
    return ws, sha["three.tif"]


def test_what_fits_an_image_goes_by_its_chosen_stains(synth_dir):
    ws, sha = _ws(synth_dir)
    one = sha["img1.tif"]
    o = plan.options(ws, one)
    assert not o["chosen"] and o["stains"] == [] and not any(m["fits"] or m["ticked"] for m in o["methods"])
    assert {m["why"] for m in o["methods"]} == {"choose the image's stains first"}
    with pytest.raises(IrisError, match="choose its stains first"):
        plan.set(ws, one, ["hsv1-nuclei"])
    ws.set_stains([one], {"dapi": 0, "icp8": 1}, by="ana")
    o = plan.options(ws, one)
    assert o["chosen"] and o["stains"] == ["dapi", "icp8"] and not o["own"]
    methods = {m["id"]: m for m in o["methods"]}
    assert methods["hsv1-nuclei"]["fits"] and methods["hsv1-nuclei"]["ticked"]  # (the workspace's own: the default)
    assert methods["hsv1-nuclei"]["kind"] == "counting" and not any(m["kind"] == "marker" for m in o["methods"])
    assert not methods["npc-neurons"]["fits"] and "a marker mask chosen first" in methods["npc-neurons"]["why"]
    analyses = {a["key"]: a for a in o["analyses"]}
    assert analyses["hsv1-nuclei/infection_summary"]["fits"] and not analyses["hsv1-nuclei/infection_summary"]["ticked"]
    assert not any(a["shown"] for a in o["analyses"])  # (nothing has been run: no analysis is shown yet)
    assert "npc-neurons/npc_neurons" not in analyses  # (its module is not in play for this image)
    assert (
        not analyses["quantify/colocalization"]["fits"] and "needs marker" in analyses["quantify/colocalization"]["why"]
    )
    # ticked: saved as the image's own; what does not fit, or is not there, is refused with the reason
    got = plan.set(ws, one, analyses=["hsv1-nuclei/infection_summary", "quantify/icp8_signal"], by="ana")
    assert got["own"] and got["methods"] == ["hsv1-nuclei"] and got["by"] == "ana"
    assert got["analyses"] == ["hsv1-nuclei/infection_summary", "quantify/icp8_signal"]
    assert json.loads((ws.image_folder(one) / plan.FILE).read_text())["analyses"] == got["analyses"]
    with pytest.raises(IrisError, match="does not fit its stains .needs marker"):
        plan.set(ws, one, analyses=["quantify/colocalization"])
    with pytest.raises(IrisError, match="No method named cellpose"):
        plan.set(ws, one, methods=["cellpose"])
    with pytest.raises(IrisError, match="npc-neurons does not fit .needs a marker mask chosen first"):
        plan.set(ws, one, methods=["npc-neurons"])
    assert plan.get(ws, one)["analyses"] == got["analyses"]  # (a refused change leaves the plan as it was)


def test_methods_and_analyses_are_a_graph_of_what_they_need(synth_dir):
    """Stains -> methods -> analyses: a method made of others appears once those are ticked; what
    something needs is pulled with it, and what needed something goes when that is unticked."""
    from iris import graph

    ws, three = _three(synth_dir)
    methods = {m["id"]: m for m in plan.options(ws, three)["methods"]}
    assert list(methods) == ["hsv1-nuclei", "marker:vimentin", "npc-neurons"]
    assert [methods[m]["kind"] for m in methods] == ["counting", "marker", "made_of"]
    assert methods["marker:vimentin"]["fits"] and not methods["marker:vimentin"]["ticked"]
    assert methods["npc-neurons"]["needs"] == ["method:hsv1-nuclei", "marker"] and not methods["npc-neurons"]["fits"]
    assert [m["id"] for m in graph.of(ws, three).methods()] == ["hsv1-nuclei", "marker:vimentin"]  # (the offered)
    assert "npc-neurons" not in ModuleManager(synth_dir).load_all()  # (not in the workspace yet)
    # a marker mask is the image's marker (its settings); with it and hsv1-nuclei, npc-neurons is offered
    got = plan.set(ws, three, ["hsv1-nuclei", "marker:vimentin"], by="ana")
    assert got["methods"] == ["hsv1-nuclei", "marker:vimentin"]
    assert ws.resolve(three).cfg.input.neuron_channel == 2
    made = {m["id"]: m for m in plan.options(ws, three)["methods"]}["npc-neurons"]
    assert made["fits"] and not made["ticked"] and made["title"].startswith("hsv1-nuclei + vimentin: ")
    got = plan.set(ws, three, ["hsv1-nuclei", "marker:vimentin", "npc-neurons"], by="ana")
    assert got["methods"] == ["hsv1-nuclei", "npc-neurons", "marker:vimentin"]
    assert "npc-neurons" in ModuleManager(synth_dir).load_all()  # (it comes with IRIS: added by the tick)
    keys = {a["key"] for a in plan.options(ws, three)["analyses"]}
    assert {"npc-neurons/npc_neurons", "npc-neurons/icp8_by_cell_type", "quantify/colocalization"} <= keys
    # pulled: ticking only the method made of others brings what it needs (one other stain: that marker)
    plan.set(ws, three, [])
    assert plan.get(ws, three)["methods"] == [] and ws.resolve(three).cfg.input.neuron_channel is None
    assert plan.set(ws, three, ["npc-neurons"])["methods"] == ["hsv1-nuclei", "npc-neurons", "marker:vimentin"]
    g = graph.of(ws, three)
    assert [g.nodes[k].id for k in g.dependents("method:marker:vimentin")] == ["npc-neurons"]
    assert [g.nodes[k].id for k in g.dependents("method:hsv1-nuclei")] == ["npc-neurons"]
    assert g.dependents("method:npc-neurons") == [] and not g.ran() and not g.any_ready()
    # analyses are shown once a ticked method has been run; they wait for their masks to be accepted
    plan.set(ws, three, analyses=["npc-neurons/npc_neurons"])
    res = plan.run(ws, [three], analyses=False)
    assert res == {"methods": {"hsv1-nuclei": "completed"}, "analyses": []}
    shown = {a["key"]: a for a in graph.of(ws, three).analyses()}
    assert shown["npc-neurons/npc_neurons"]["ticked"] and shown["npc-neurons/npc_neurons"]["state"] == "waiting"
    assert "accept the" in shown["quantify/spots"]["why"] and not graph.of(ws, three).any_ready()
    # a refused change leaves everything as it was: the methods, the image's marker, the analyses
    was = plan.get(ws, three)
    with pytest.raises(IrisError, match="No analysis .module/analysis. named quantify/nothing"):
        plan.set(ws, three, ["hsv1-nuclei"], ["quantify/nothing"])
    assert plan.get(ws, three) == was and ws.resolve(three).cfg.input.neuron_channel == 2
    # what is counted by the marker mask waits for that mask too (step 3 D), not only for the VRCs
    for step in ("nuclei", "icp8", "vrc"):
        ws.accept_substep(three, step, "ana")
    shown = {a["key"]: a for a in graph.of(ws, three).analyses()}
    assert shown["npc-neurons/npc_neurons"]["why"] == "accept the marker mask first (step 2 D)"
    assert shown["hsv1-nuclei/infection_summary"]["state"] == "ready" and graph.of(ws, three).any_ready()
    (skipped,) = plan.run_analyses(ws, [three])
    assert skipped["analysis"] == "npc-neurons/npc_neurons" and "marker mask" in skipped["skipped"]
    ws.accept_substep(three, "marker", "ana")
    assert {a["key"]: a for a in graph.of(ws, three).analyses()}["npc-neurons/npc_neurons"]["state"] == "ready"
    # the method made of others unticked: its module's analyses go with it
    got = plan.set(ws, three, ["hsv1-nuclei", "marker:vimentin"])
    assert got["analyses"] == [] and "npc-neurons/npc_neurons" not in {a["key"] for a in graph.of(ws, three).analyses()}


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
    # nobody accepted the masks it needs: it waits, here as in the app (said, not run, nothing saved)
    assert a["skipped"] == "accept the VRCs first (step 2)" and a["fix"] == "accept"
    assert "numbers" not in a and not ModuleManager(synth_dir).saved_results(ws, "hsv1-nuclei")
    # accepted by a person: it runs; an analysis that needs only the nuclei runs once those are accepted
    plan.set(ws, one, analyses=["quantify/spots", "hsv1-nuclei/infection_summary"])
    ws.accept_substep(one, "nuclei", "ana")
    got = {a["analysis"]: a for a in plan.run_analyses(ws, [one])}
    assert (
        "numbers" in got["quantify/spots"]
        and "accept the VRCs first" in got["hsv1-nuclei/infection_summary"]["skipped"]
    )
    for step in ("icp8", "vrc"):
        ws.accept_substep(one, step, "ana")
    (b,) = plan.run_analyses(ws, [one], only=["hsv1-nuclei/infection_summary"])
    assert b["numbers"]["nuclei"] == 4 and not b.get("skipped")
    plan.set(ws, one, analyses=["hsv1-nuclei/infection_summary"])
    rows = {r["name"]: r for r in ws.status()}
    assert rows["img1.tif"]["state"] == "up to date" and rows["img2.tif"]["state"] == "not run"
    # nothing ticked: nothing is counted
    plan.set(ws, two, methods=[], analyses=[])
    assert plan.run(ws, [two]) == {"methods": {}, "analyses": []}


def test_iris_plan_on_the_command_line(synth_dir):
    ws, sha = _ws(synth_dir)
    one = ws.image_path(sha["img1.tif"])
    r = run_cli("plan", one)
    assert r.exit_code == 0 and "stains ? (not chosen)" in r.output and "[x]" not in r.output
    assert run_cli("plan", one, "-a", "quantify/icp8_signal").exit_code != 0  # (its stains are not chosen)
    assert run_cli("channels", one, "dapi=0", "icp8=1").exit_code == 0
    r = run_cli("plan", one, "-a", "quantify/icp8_signal")
    assert r.exit_code == 0 and "[x] hsv1-nuclei" in r.output and "[x] quantify/icp8_signal" in r.output
    assert "[ ] hsv1-nuclei/infection_summary" in r.output
    r = run_cli("run", synth_dir, "-i", one)  # (counted; the analysis waits for a person to accept its masks)
    assert r.exit_code == 0 and "img1.tif: quantify/icp8_signal: skipped: accept the" in r.output
    assert "(waiting: accept the" in run_cli("plan", one).output  # (iris plan says the same)
    assert "[ ] quantify/icp8_signal" in run_cli("plan", one, "--no-analyses").output


def test_the_plan_box_under_the_channels(synth_dir, monkeypatch):
    pytest.importorskip("qtpy")
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QApplication

    from iris.gui import common
    from iris.gui.planbox import PlanBox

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
    assert box.ticked("methods") == ["hsv1-nuclei"] and box.list.count() == 1  # (methods only, the offered ones)
    assert box.item("hsv1-nuclei/infection_summary") is None and box.item("npc-neurons") is None
    box.item("hsv1-nuclei").setCheckState(Qt.CheckState.Unchecked)  # (saved at once)
    assert plan.get(ws, one)["methods"] == [] and plan.get(ws, one)["own"] and not box.run_btn.isEnabled()
    assert said == []


def test_the_plan_box_offers_methods_as_what_they_need_is_ticked(synth_dir, monkeypatch):
    pytest.importorskip("qtpy")
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QApplication

    from iris.gui import common
    from iris.gui.planbox import PlanBox

    app = QApplication.instance() or QApplication([])  # noqa: F841
    ws, three = _three(synth_dir)
    said = []

    class Win:
        images = None

        def say(self, text):
            said.append(text)

        def open_row(self):
            return next(r for r in ws.status() if r["sha256"] == three)

        def use_method(self, m):
            said.append(f"method {m}")

    monkeypatch.setattr(common.STATE, "workspace", ws)
    monkeypatch.setattr(common.STATE, "sha", three)
    box = PlanBox(Win())
    box.refresh(Win().open_row())
    assert box.item("hsv1-nuclei") and box.item("marker:vimentin") and box.item("npc-neurons") is None
    assert box.item("marker:vimentin").text() == "vimentin mask" and box.ticked("methods") == ["hsv1-nuclei"]
    box.item("marker:vimentin").setCheckState(Qt.CheckState.Checked)
    assert ws.resolve(three).cfg.input.neuron_channel == 2  # (the image's marker, in its settings)
    made = box.item("npc-neurons")  # (appears: everything it needs is ticked)
    assert made is not None and made.text().startswith("hsv1-nuclei + vimentin: ")
    assert made.checkState() == Qt.CheckState.Unchecked and "adds the module npc-neurons" in made.toolTip()
    made.setCheckState(Qt.CheckState.Checked)
    assert set(plan.get(ws, three)["methods"]) == {"hsv1-nuclei", "marker:vimentin", "npc-neurons"}
    assert "npc-neurons" in ModuleManager(synth_dir).load_all()
    # unticking what it needs takes it away (and says so); it is no longer offered
    box.item("marker:vimentin").setCheckState(Qt.CheckState.Unchecked)
    assert plan.get(ws, three)["methods"] == ["hsv1-nuclei"] and box.item("npc-neurons") is None
    assert any("Also unticked, since it needs marker:vimentin: npc-neurons" in s for s in said)
    # while an AI agent works on the image (or a run changes it) its methods stay as they are

    class Images:
        def locked_names(self, shas):
            return ["three.tif"]

    box.win.images = Images()
    box.item("marker:vimentin").setCheckState(Qt.CheckState.Checked)
    assert plan.get(ws, three)["methods"] == ["hsv1-nuclei"] and ws.resolve(three).cfg.input.neuron_channel is None
    assert box.item("marker:vimentin").checkState() == Qt.CheckState.Unchecked
    # ... and from outside the app, not while another IRIS is changing the image
    from iris import busy

    monkeypatch.setattr(busy, "holder", lambda ws, sha: {"pid": -1, "who": "iris run", "what": "counting"})
    monkeypatch.setattr(busy, "mine", lambda h: False)
    with pytest.raises(IrisError, match="is busy: iris run is counting"):
        plan.set(ws, three, ["hsv1-nuclei", "marker:vimentin"])
    assert plan.get(ws, three)["methods"] == ["hsv1-nuclei"]


def test_the_graph_of_an_image_as_data_and_as_a_window(synth_dir, monkeypatch):
    """Stains -> methods -> analyses with what is chosen, run and done (iris.graph.diagram), and the
    window that draws it (Menu > Graph of this image...)."""
    from iris import graph

    ws, three = _three(synth_dir)
    d = graph.diagram(ws, three)
    stains, methods, analyses = (c["boxes"] for c in d["columns"])
    assert [c["title"] for c in d["columns"]] == ["Stains", "Methods", "Analyses"] and d["chosen"]
    assert [(b["key"], b["state"]) for b in stains] == [
        ("stain:dapi", "chosen"), ("stain:icp8", "chosen"), ("stain:vimentin", "chosen")]  # fmt: skip
    assert stains[2]["label"] == "vimentin  (channel 2)"
    by = {b["key"]: b for b in [*methods, *analyses]}
    assert (by["method:hsv1-nuclei"]["state"], by["method:hsv1-nuclei"]["ticked"]) == ("ticked", True)
    assert by["method:marker:vimentin"]["state"] == "offered" and by["method:npc-neurons"]["state"] == "not offered"
    assert "a marker mask chosen first" in by["method:npc-neurons"]["note"]
    assert by["hsv1-nuclei/infection_summary"]["state"] == "hidden"  # (no method has run yet)
    assert ("stain:dapi", "method:hsv1-nuclei") in d["edges"] and ("stain:vimentin", "method:marker:vimentin") in d[
        "edges"
    ]
    assert ("method:hsv1-nuclei", "method:npc-neurons") in d["edges"]
    assert ("method:marker:vimentin", "method:npc-neurons") in d["edges"]
    assert ("method:hsv1-nuclei", "hsv1-nuclei/infection_summary") in d["edges"]
    # chosen, run, accepted, an analysis done: each box says so
    plan.set(ws, three, ["npc-neurons"], ["quantify/spots"])
    plan.run(ws, [three], analyses=False)
    ws.accept_substep(three, "nuclei", "ana")
    plan.run_analyses(ws, [three])
    d = graph.diagram(ws, three)
    by = {b["key"]: b for c in d["columns"] for b in c["boxes"]}
    assert by["method:hsv1-nuclei"]["state"] == "run" and by["method:npc-neurons"]["ticked"]
    assert by["quantify/spots"]["state"] == "done" and by["quantify/spots"]["ticked"]
    assert by["quantify/spot_positions"]["state"] == "ready" and not by["quantify/spot_positions"]["ticked"]
    assert by["hsv1-nuclei/infection_summary"]["state"] == "waiting"
    assert "accept the VRCs first" in by["hsv1-nuclei/infection_summary"]["note"]
    assert ("method:npc-neurons", "npc-neurons/npc_neurons") in d["edges"]
    assert ("method:marker:vimentin", "quantify/colocalization") in d["edges"]
    assert set(b["state"] for b in by.values()) <= set(graph.STATES)
    # an image whose stains nobody chose: every channel is "?", nothing is offered
    other = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    d = graph.diagram(ws, other)
    assert not d["chosen"] and {b["state"] for b in d["columns"][0]["boxes"]} == {"unnamed"}
    assert {b["state"] for b in d["columns"][1]["boxes"]} == {"not offered"}

    pytest.importorskip("qtpy")
    from qtpy.QtWidgets import QApplication, QWidget

    from iris.gui import common, graphview

    app = QApplication.instance() or QApplication([])  # noqa: F841
    monkeypatch.setattr(common.STATE, "workspace", ws)
    monkeypatch.setattr(common.STATE, "sha", three)
    host = QWidget()
    w = graphview.GraphWindow(host)
    w.refresh()
    assert set(w.boxes) == set(by) and len(w.edges) == len(graph.diagram(ws, three)["edges"]) > 10
    assert w.boxes["quantify/spots"]["words"] == "done" and "three.tif" in w.head.text()
    assert w.boxes["hsv1-nuclei/infection_summary"]["words"] == "waits: accept the VRCs first (step 2)"
    cols = {k: b["rect"].x() for k, b in w.boxes.items()}
    assert cols["stain:dapi"] < cols["method:hsv1-nuclei"] < cols["quantify/spots"]  # (left to right)
    monkeypatch.setattr(common.STATE, "sha", other)
    w.refresh()
    assert "Its stains are not chosen yet" in w.head.text() and w.boxes["channel:0"]["words"] == "no stain chosen"
    # it follows by itself: drawn again when what it shows changed (here, by an assistant, in a
    # terminal), and only then; a change to the same image leaves the view where the person put it
    monkeypatch.setattr(common.STATE, "sha", three)
    assert w.follow() and "three.tif" in w.head.text() and not w.follow()  # (another image: drawn, once)
    w.view.scale(1.5, 1.5)
    zoom = w.view.transform().m11()
    before = dict(w.boxes)
    assert not w.follow() and w.boxes is not None and w.boxes == before  # (nothing changed: nothing redrawn)
    plan.set(ws, three, analyses=[a for a in plan.get(ws, three)["analyses"] if a != "quantify/spots"])  # (elsewhere)
    assert w.follow() and w.boxes["quantify/spots"] is not before["quantify/spots"]  # (drawn again)
    assert w.view.transform().m11() == zoom and not w.follow()
    w.show()
    assert w.timer.isActive() and w.timer.interval() == 2000
    w.hide()
    assert not w.timer.isActive()  # (a window that is not shown works nothing out)
    with monkeypatch.context() as m:  # (whatever goes wrong is said in the window, not raised every two seconds)
        m.setattr(graph, "diagram", lambda *a: (_ for _ in ()).throw(RuntimeError("the database is gone")))
        assert w.follow() and "could not be drawn" in w.head.text() and not w.follow()
    assert w.follow() and "three.tif" in w.head.text()
    monkeypatch.setattr(common.STATE, "sha", None)
    w.refresh()
    assert w.boxes == {} and "Open an image" in w.head.text()


def test_a_listener_whose_window_is_gone_does_not_stop_the_others():
    """A window that Qt has deleted may still be listed to hear of changes. Calling it raised an
    error in a Qt slot (which ends the app) and the listeners after it never heard of the change."""
    pytest.importorskip("qtpy")
    from iris.gui.common import SharedState

    heard = []

    def gone(*_):
        raise RuntimeError("wrapped C/C++ object of type QComboBox has been deleted")

    def broken():
        raise RuntimeError("something else")

    st = SharedState()
    st.on_changed += [gone, lambda: heard.append("a")]
    st.changed()
    assert heard == ["a"] and gone not in st.on_changed  # (dropped: not called again)
    st.on_open += [gone, lambda sha: heard.append(sha)]
    st.tell(st.on_open, "abc")
    assert heard == ["a", "abc"]
    st.on_changed.insert(0, broken)  # (any other error is a real one: raised as before)
    with pytest.raises(RuntimeError, match="something else"):
        st.changed()
