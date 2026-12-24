"""What an assistant does is seen in the app without the person doing anything: the app looks once
a second (AgentBar.tick). Here another process does each kind of thing an assistant's tools can do
(its own process, as the assistant's connection is), the app takes its look, and what it shows is
checked."""

import json
import subprocess
import sys

import pytest

pytest.importorskip("qtpy")
from qtpy.QtCore import Qt  # noqa: E402

from recap import plan  # noqa: E402
from test_window import _open, win  # noqa: E402, F401

ASSISTANT = """
import json, sys
from types import SimpleNamespace
from recap.ai import tools
from recap.workspace import Workspace
ws = Workspace(sys.argv[1])
c = SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)
for name, kwargs in json.loads(sys.argv[2]):
    out = getattr(tools, name)(c, **kwargs)
print("did")
"""


def assistant(root, *calls):
    """The assistant's process makes these tool calls: [(tool, {arguments}), ...]."""
    argv = [sys.executable, "-c", ASSISTANT, str(root), json.dumps(calls)]
    p = subprocess.run(argv, capture_output=True, text=True, timeout=300)
    assert p.stdout.strip().endswith("did"), p.stderr[-1500:]


def test_what_the_assistant_does_is_shown_without_asking(win, synth_dir):  # noqa: F811
    from recap.gui import common

    w = win
    sha = _open(w, "img1.tif")
    ws = common.STATE.workspace
    w.agent.tick()
    w.show_tab("masks")
    ws.accept_substep(sha, "nuclei", "ana")
    w.update_steps()
    w.show_tab("results")
    r = w.results
    assert r.ticked() == [] and r.item("quantify/spots").text().endswith("ready")
    g = w.show_graph()

    # 1. it ticks an analysis for the open image: the Results list and the graph show the tick
    assistant(synth_dir, ("set_plan", {"image": "img1.tif", "analyses": ["quantify/spots"]}))
    w.agent.tick()
    assert r.ticked() == ["quantify/spots"] and g.boxes["quantify/spots"]["ticked"]

    # 2. it runs that analysis: the list and the graph say done
    assistant(synth_dir, ("run_analysis", {"module": "quantify", "analysis": "spots", "images": ["img1.tif"]}))
    w.agent.tick()
    assert r.item("quantify/spots").text().endswith("\u2713 done") and g.boxes["quantify/spots"]["state"] == "done"

    # 3. it changes a setting of the open image: the settings panel shows the new value
    w.show_tab("masks")
    assistant(synth_dir, ("change_settings", {"image": "img1.tif", "values": {"filters.min_area": 77}}))
    w.agent.tick()
    assert ws.resolve(sha).cfg.filters.min_area == 77
    assert w.guided.current().filters.min_area == 77

    # 4. it counts another image: Home's list shows it counted
    def listed(name: str) -> dict:
        tb = w.images.table
        row = next(k for k in range(tb.rowCount()) if tb.item(k, 0).text() == name)
        return {c: tb.item(row, k).text() for k, c in enumerate(w.images.COLUMNS) if tb.item(row, k) is not None}

    assert not listed("img2.tif")["nuclei"].strip().isdigit()
    two = next(x["sha256"] for x in ws.status() if x["name"] == "img2.tif")
    ws.set_stains([two], {"dapi": 0, "icp8": 1}, by="ana")
    assistant(synth_dir, ("run_images", {"images": ["img2.tif"]}))
    w.agent.tick()
    assert listed("img2.tif")["nuclei"].strip().isdigit() and "counted images" in w.msg.text()

    # 5. it ticks a method for the open image's plan: step 2's list shows it
    w.show_tab("channels")
    assert w.plan_box.ticked("methods") == ["hsv1-nuclei"]
    assistant(synth_dir, ("set_plan", {"image": "img1.tif", "methods": []}))
    w.agent.tick()
    assert w.plan_box.ticked("methods") == [] and plan.get(ws, sha)["methods"] == []
    assert Qt is not None


def test_a_terminal_and_mask_work_from_outside_are_followed_too(win, synth_dir):  # noqa: F811
    """`recap plan` and `recap run` typed in a terminal, and an assistant making masks from its own
    process: the app locks the open image, shows the masks as they change, and unlocks for review."""
    from recap.gui import common

    w = win
    sha = _open(w, "img1.tif")
    ws = common.STATE.workspace
    w.agent.tick()
    w.show_tab("masks")
    cli = [sys.executable, "-m", "recap"]
    rel = ws.rel(ws.image_path(sha))
    done = subprocess.run([*cli, "plan", rel, "-a", "quantify/spots"], cwd=synth_dir, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-800:]
    w.agent.tick()
    assert "changed what is ticked for img1.tif" in w.msg.text() and w.results.ticked() == ["quantify/spots"]

    # other commands typed in a terminal: an image left out, one's own settings changed
    done = subprocess.run([*cli, "ignore", "img2.tif"], cwd=synth_dir, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-800:]
    w.agent.tick()
    tb = w.images.table
    names = [tb.item(k, 0).text() for k in range(tb.rowCount())]
    assert (
        "A terminal ran `recap ignore`: shown as it is now." in w.msg.text()
        and "img2.tif" not in names
        and "img1.tif" in names
    )
    done = subprocess.run([*cli, "settings", "set", "--image", rel, "filters.min_area=66"], cwd=synth_dir,
                          capture_output=True, text=True)  # fmt: skip
    assert done.returncode == 0, done.stderr[-800:]
    w.agent.tick()
    assert ws.resolve(sha).cfg.filters.min_area == 66 and w.guided.current().filters.min_area == 66
    # a setting the person is changing and has not saved is theirs: what comes from outside waits
    w.guided.rows["measurement.icp8_min_mean"].edit.setValue(0.33)
    assert w.guided.unsaved()
    done = subprocess.run([*cli, "settings", "set", "--image", rel, "filters.min_area=88"], cwd=synth_dir,
                          capture_output=True, text=True)  # fmt: skip
    assert done.returncode == 0, done.stderr[-800:]
    w.agent.tick()
    assert ws.resolve(sha).cfg.filters.min_area == 88  # (saved by the terminal)
    assert abs(w.guided.current().measurement.icp8_min_mean - 0.33) < 1e-9 and w.guided.unsaved()
    w.guided.discard()
    w.agent.follow_image()
    assert w.guided.current().filters.min_area == 88 and not w.guided.unsaved()
    done = subprocess.run([*cli, "status"], cwd=synth_dir, capture_output=True, text=True)  # (a look: no change)
    said = w.msg.text()
    w.agent.tick()
    assert done.returncode == 0 and w.msg.text() == said

    # an assistant starts on the open image: locked; it deletes a nucleus: the masks shown are the new ones
    before = int(w.outlines.edit.n_nuclei)
    assistant(synth_dir, ("start_mask_work", {"image": "img1.tif", "agent": "Claude"}))
    w.agent.tick()
    assert w.agent.locked and "Claude" in w.agent.text.text()
    assistant(synth_dir, ("edit_masks", {"image": "img1.tif", "operations": [{"op": "delete", "nucleus": 1}]}))
    w.agent.tick()
    assert int(w.outlines.edit.n_nuclei) == before - 1
    assistant(synth_dir, ("submit_step", {"image": "img1.tif", "message": "one piece of debris removed"}))
    w.agent.tick()
    assert not w.agent.locked and w.agent.reviewing == "nuclei" and "your review" in w.msg.text()
