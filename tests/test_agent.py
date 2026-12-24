"""An AI agent makes an image's masks step by step and a person accepts each step (recap.agentwork):
the engine, the MCP tools, the command line and the app's side (lock, review, send back, stop)."""

import json

import anyio
import pytest

from helpers import img, make_ws, run_cli
from recap import agentwork
from recap.ai import tools
from recap.errors import RecapError
from recap.workspace import Workspace


@pytest.fixture
def ws(synth_dir):
    return Workspace(make_ws(synth_dir))


def ctx(ws):
    from types import SimpleNamespace

    return SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)


def _sha(ws, name="img1.tif"):
    return tools._sha(ws, name)


def test_the_agent_makes_masks_step_by_step_and_only_a_person_accepts(ws):
    c, sha = ctx(ws), None
    # nothing before it starts; starting locks the image and says where it stands
    with pytest.raises(RecapError, match="start_mask_work first"):
        tools.edit_masks(c, "img1.tif", [{"op": "delete", "nucleus": 1}])
    out = tools.start_mask_work(c, "img1.tif", "Claude")
    sha = _sha(ws)
    assert out["status"] == "working" and out["step"] == "nuclei" and out["steps"] == ["nuclei", "icp8", "vrc"]
    assert isinstance(out, tools.WithPicture) and out.image.media_type == "image/jpeg"  # (the stains, to begin with)
    assert "none yet" in out["masks"] and agentwork.locked(ws, sha) and "draw" in out["operations_of_this_step"]
    assert tools.workspace_overview(c)["agent_work"] == {"img1.tif": "working"}
    # step A from the settings: the image's own settings, a run, a draft from the run's masks
    seg = tools.segment_nuclei(c, "img1.tif", {"filters.min_area": 40})
    assert seg["counts"].startswith("4 nuclei") and ws.resolve(sha).cfg.filters.min_area == 40
    # what changes the masks answers with a picture of them (a JPEG): no show_image call is needed
    assert isinstance(seg, tools.WithPicture) and seg.image.data.startswith(b"\xff\xd8\xff")
    assert seg.image.media_type == "image/jpeg" and "the whole image" in seg["picture"]
    assert not isinstance(tools.segment_nuclei(c, "img1.tif", look=False), tools.WithPicture)
    with pytest.raises(RecapError, match="no setting"):
        tools.segment_nuclei(c, "img1.tif", {"filters.nothing": 1})
    listed = tools.list_nuclei(c, "img1.tif", "all")
    row = listed["nuclei"][0]
    assert set(row) >= {"id", "x", "y", "area", "icp8_mean", "icp8_positive", "has_vrc"} and len(listed["nuclei"]) == 4
    assert listed["size"] == {"width": 300, "height": 200} and listed["accepted_steps"] == []
    # short by default: the counts, the spread, and only the doubtful nuclei (each with why)
    short = tools.list_nuclei(c, "img1.tif")
    assert short["nuclei_in_all"] == 4 and len(short["nuclei"]) < 4 and "doubtful of 4 nuclei" in short["listed"]
    assert all("why" in r for r in short["nuclei"]) and set(short["spread"]) == {"area", "icp8_mean"}
    assert short["spread"]["area"]["min"] <= short["spread"]["area"]["median"] <= short["spread"]["area"]["max"]
    assert len(json.dumps(short)) < len(json.dumps(listed))
    assert [r["id"] for r in tools.list_nuclei(c, "img1.tif", ids=[row["id"]])["nuclei"]] == [row["id"]]
    box = [row["x"] - 2, row["y"] - 2, row["x"] + 2, row["y"] + 2]
    assert [r["id"] for r in tools.list_nuclei(c, "img1.tif", region=box)["nuclei"]] == [row["id"]]
    with pytest.raises(RecapError, match='which is "doubtful" or "all"'):
        tools.list_nuclei(c, "img1.tif", "some")
    # by hand: operations in order, each reported; one that fails changes nothing; other steps' are refused
    res = tools.edit_masks(
        c,
        "img1.tif",
        [
            {"op": "draw", "circle": [30, 30, 9]},
            {"op": "delete", "nucleus": row["id"]},
            {"op": "set_call", "nucleus": 2, "icp8_positive": True},
            {"op": "draw", "circle": [1, 2, 0]},
            {"op": "paint"},
        ],
    )
    assert (res["done"], res["failed"]) == (2, 3) and res["counts"].startswith("4 nuclei")
    assert [r["ok"] for r in res["results"]] == [True, True, False, False, False]
    assert "another step" in res["results"][2]["error"] and "radius" in res["results"][3]["error"]
    masks = ws.image(sha)["masks"]
    assert len(masks) == 1 and masks[0]["edited_by"] == "Claude (AI)" and not masks[0].get("approved_at")
    ids = [n["id"] for n in tools.list_nuclei(c, "img1.tif", "all")["nuclei"]]
    two = [n for n in tools.list_nuclei(c, "img1.tif", "all")["nuclei"] if 120 < n["y"] < 180]  # the touching pair
    res = tools.edit_masks(c, "img1.tif", [{"op": "merge", "nuclei": [n["id"] for n in two]}])
    assert res["results"][0]["ok"] and res["counts"].startswith("3 nuclei") and len(ids) == 4
    # ... and comes with a picture of where the masks changed (the pair, with room around it)
    ((x0, y0, x1, y1),) = res["changed_boxes"]
    assert isinstance(res, tools.WithPicture) and "where it changed" in res["picture"]
    assert x0 <= min(n["x"] for n in two) and x1 >= max(n["x"] for n in two) and y0 < 150 < y1
    assert x1 - x0 < 300 and res.image.data.startswith(b"\xff\xd8\xff")
    cut = [[(two[0]["x"] + two[1]["x"]) / 2, 110], [(two[0]["x"] + two[1]["x"]) / 2, 195]]
    res = tools.edit_masks(
        c, "img1.tif", [{"op": "split", "line": cut}, {"op": "move", "nucleus": 2, "dx": 2, "dy": 0}]
    )
    assert [r["ok"] for r in res["results"]] == [True, True] and res["counts"].startswith("4 nuclei")
    assert len(ws.image(sha)["masks"]) == 1  # (its own draft is written over: no file per edit)
    assert ws.review(sha)["state"] == "not reviewed"  # (a draft: nothing counts from it)
    # submitted: with the person; the agent changes nothing meanwhile and cannot accept
    assert tools.submit_step(c, "img1.tif", "One fragment removed.")["status"] == "review"
    assert not agentwork.locked(ws, sha) and "waits for you" in agentwork.headline(agentwork.state(ws, sha))
    with pytest.raises(RecapError, match="with the person for review"):
        tools.edit_masks(c, "img1.tif", [{"op": "draw", "circle": [90, 30, 8]}])
    with pytest.raises(RecapError, match="with the person for review"):
        tools.run_images(c, ["img1.tif"])
    waiting = tools.wait_for_review(c, "img1.tif", 0.1)
    assert waiting["status"] == "waiting" and "end your turn" in waiting["do"] and "Do not call again" in waiting["do"]
    assert not agentwork.listening(ws, sha)  # (it stopped waiting: the app brings the person to its chat)
    assert not any("accept" in name or "approve" in name for name in dir(tools) if not name.startswith("_"))
    # sent back with a note: the same step again
    agentwork.answer(ws, sha, False, "The one at 30,30 is debris.", "ana")
    back = tools.wait_for_review(c, "img1.tif", 0)
    assert back["status"] == "sent back" and "debris" in back["note"] and agentwork.locked(ws, sha)
    # ... with what the next look would have asked for: the step's operations, the counts, a picture
    assert isinstance(back, tools.WithPicture) and "draw" in back["operations_of_this_step"]
    assert back["counts"].startswith("4 nuclei") and back.image.media_type == "image/jpeg"
    assert tools.edit_masks(c, "img1.tif", [{"op": "delete", "at": [30, 30]}])["done"] == 1
    tools.submit_step(c, "img1.tif", "Removed.")
    # accepted by the person (as the app does: the sub-step, then the answer): the next step is the agent's
    ws.accept_substep(sha, "nuclei", "ana")
    agentwork.answer(ws, sha, True, "", "ana")
    nxt = tools.wait_for_review(c, "img1.tif", 0)  # (with what the next step needs: no call to look first)
    assert (nxt["status"], nxt["next_step"], nxt["note"]) == ("accepted", "icp8", "")
    assert "set_call" in nxt["operations_of_this_step"] and nxt["accepted_steps"] == ["nuclei"]
    assert isinstance(nxt, tools.WithPicture) and "spread" in nxt and "nuclei" in nxt
    with pytest.raises(RecapError, match="nuclei are accepted"):
        tools.segment_nuclei(c, "img1.tif", None)
    assert tools.edit_masks(c, "img1.tif", [{"op": "delete", "nucleus": 2}])["results"][0]["ok"] is False
    # step B: the threshold, then single calls
    far = tools.set_icp8_threshold(c, "img1.tif", 0.9)
    assert "1 ICP8+" in far["counts"]  # (the one with a VRC, whatever else)
    # its answer shows only the nuclei the choice turns on (a mean close to the threshold), cropped:
    # none is close to 0.9, so no picture; one made close gets its crop, not the whole image
    assert not isinstance(far, tools.WithPicture) and "No picture" in far["picture"]
    some = next(n for n in tools.list_nuclei(c, "img1.tif", "all")["nuclei"] if n["icp8_mean"] > 0.01)
    near = tools.set_icp8_threshold(c, "img1.tif", round(some["icp8_mean"] * 1.05, 4))
    assert isinstance(near, tools.WithPicture) and 1 <= len(near.images) <= tools.MAX_CROPS
    assert some["id"] in [i for r in near["regions_to_check"] for i in r["nuclei"]]
    assert "not the whole image" in near["picture"] and near.image.note.startswith("region ")
    assert all(i.media_type == "image/jpeg" for i in near.images)
    assert not isinstance(tools.set_icp8_threshold(c, "img1.tif", 0.9, look=False), tools.WithPicture)
    tools.set_icp8_threshold(c, "img1.tif", 0.9)
    assert [n["has_vrc"] for n in tools.list_nuclei(c, "img1.tif", "all")["nuclei"] if n["icp8_positive"]] == [True]
    dim = next(n["id"] for n in tools.list_nuclei(c, "img1.tif", "all")["nuclei"] if not n["icp8_positive"])
    res = tools.edit_masks(c, "img1.tif", [{"op": "set_call", "nucleus": dim, "icp8_positive": True}])
    assert res["results"][0]["ok"], res
    by_hand = [n for n in tools.list_nuclei(c, "img1.tif", "all")["nuclei"] if n.get("set_by_hand")]
    assert [n["id"] for n in by_hand] == [dim] and by_hand[0]["icp8_positive"] and "2 ICP8+" in res["counts"]
    assert tools.set_icp8_threshold(c, "img1.tif", 0.12)["icp8_threshold"] == 0.12
    # stopped by the person: every tool refuses the image; starting again needs their word
    assert agentwork.stop(ws, sha, "ana")["status"] == "stopped"
    for call in (
        lambda: tools.edit_masks(c, "img1.tif", [{"op": "clear_calls"}]),
        lambda: tools.submit_step(c, "img1.tif"),
        lambda: tools.start_mask_work(c, "img1.tif"),
    ):
        with pytest.raises(RecapError, match="stopped"):
            call()
    assert tools.wait_for_review(c, "img1.tif", 0)["status"] == "stopped"
    status = tools.mask_work_status(c, "img1.tif")
    assert status["status"] == "stopped" and "ana stopped the agent." in status["log"]
    again = tools.start_mask_work(c, "img1.tif", "Claude", resume_after_stop=True)
    assert again["step"] == "icp8" and again["accepted_steps"] == ["nuclei"]
    # the last step accepted: done, and the record no longer locks anything
    for step in ("icp8", "vrc"):
        if step == "vrc":
            assert tools.edit_masks(c, "img1.tif", [{"op": "find_vrcs"}])["results"][0]["ok"]
        tools.submit_step(c, "img1.tif")
        ws.accept_substep(sha, step, "ana")
        agentwork.answer(ws, sha, True, "", "ana")
    done = tools.wait_for_review(c, "img1.tif", 0)
    assert done["status"] == "accepted" and done["next_step"] is None and agentwork.all_states(ws) == {}


def test_the_agent_loop_through_mcp_and_the_command_line(synth_dir):
    """The same loop as an AI app sees it: tools with their kinds (drafts are not destructive), a
    picture as image content, errors as tool errors; `recap agent` for the person."""
    from recap.mcp_server import CHANGING, build_server

    root = make_ws(synth_dir)
    server = build_server(root)
    one = img(root, "img1.tif").name

    async def call(name, args):
        try:
            return await server.call_tool(name, args)
        except Exception as e:  # (in-process, a tool's error is raised; a client gets it as the result)
            return e

    async def go():
        listed = {t.name: t for t in await server.list_tools()}
        start = await call("start_mask_work", {"image": one, "agent": "Copilot"})
        seg = await call("segment_nuclei", {"image": one})
        pic = await call("show_image", {"image": one, "region": [0, 0, 150, 100]})
        bad = await call("edit_masks", {"image": one, "operations": []})
        sub = await call("submit_step", {"image": one, "message": "As segmented."})
        wait = await call("wait_for_review", {"image": one, "wait_seconds": 0})
        return listed, start, seg, pic, bad, sub, wait

    listed, start, seg, pic, bad, sub, wait = anyio.run(go)
    new = {"show_image", "list_nuclei", "mask_work_status", "wait_for_review", "start_mask_work", "segment_nuclei",
           "edit_masks", "set_icp8_threshold", "submit_step"}  # fmt: skip
    assert new <= set(listed) and "image_preview" not in listed
    assert listed["show_image"].annotations.read_only_hint and listed["wait_for_review"].annotations.read_only_hint
    assert listed["edit_masks"].annotations.destructive_hint is False and "edit_masks" in CHANGING
    assert "circle" in listed["edit_masks"].description and "accept" in listed["start_mask_work"].description
    blob = lambda r: json.dumps([c.model_dump() for c in (r if isinstance(r, list) else r.content)], default=str)  # noqa: E731
    assert "working" in blob(start) and "4 nuclei" in blob(seg) and "image/jpeg" in blob(pic)
    assert "image/jpeg" in blob(seg) and "No show_image call is needed" in blob(seg)  # (the picture comes along)
    assert "operations is a list" in str(bad) and "review" in blob(sub) and "waiting" in blob(wait)
    names = {t.name for t in anyio.run(build_server(root, read_only=True).list_tools)}
    assert {"show_image", "list_nuclei", "wait_for_review"} <= names and not names & {"edit_masks", "submit_step"}
    # the person's command line: where it stands, and stopping it
    res = run_cli("agent", "status", root)
    assert res.exit_code == 0 and "img1.tif: Copilot finished A Nuclei and waits for you" in res.output
    res = run_cli("agent", "stop", img(root, "img1.tif"))
    assert res.exit_code == 0 and "Stopped" in res.output
    assert "No AI agent is working" in run_cli("agent", "status", root).output
    assert "No AI agent is working on img2.tif" in run_cli("agent", "stop", img(root, "img2.tif")).output
    assert (
        tools._command_kind(["agent", "status"]) == "look" and tools._command_kind(["agent", "stop", "x"]) == "change"
    )


STEP_MODULE = """import numpy as np
from pydantic import BaseModel, Field

from recap.modules.api import Module


class Options(BaseModel):
    percentile: float = Field(60.0, description="DAPI above this percentile of the nuclei is a core")


MODULE = Module(options=Options)


@MODULE.step(title="Bright cores", after="icp8")
def cores(ctx):
    \"\"\"The brightest DAPI inside each nucleus.\"\"\"
    dapi = ctx.channel("dapi")
    inside = ctx.labels > 0
    level = ctx.options.percentile if ctx.options is not None else 60.0
    return inside & (dapi > np.percentile(dapi[inside], level))


@MODULE.analysis(description="Which version of this module ran")
def marker(ctx):
    return {"made_by": 1}
"""
STEP_TEST = """from recap.modules.testing import load_module_under_test, synthetic_context


def test_cores():
    module = load_module_under_test()
    mask = module.steps["cores"].run(synthetic_context())
    assert mask.any() and module.step_places["cores"]["after"] == "icp8"
"""


def test_a_module_an_assistant_writes_adds_a_step_anywhere_in_the_order(ws):
    """Steps are components (recap.steps): an assistant writes a module that declares a step and where
    it goes; once its tests pass it is one of the image's steps, at that place, for the agent's loop
    and the app alike: made by the module's function, corrected, submitted, accepted by a person."""
    from recap import steps

    c, sha = ctx(ws), _sha(ws)
    assert [s.name for s in steps.for_image(ws, sha)] == ["nuclei", "icp8", "vrc"]
    assert steps.labels(steps.for_image(ws, sha)) == {"nuclei": "A Nuclei", "icp8": "B ICP8+", "vrc": "C VRC"}
    made = tools.create_module_draft(c, "bright-cores", "Bright cores", "A mask of the bright DAPI cores")
    assert made["enable_when_ready"] is True
    tools.write_draft_file(c, "bright-cores", "module.py", STEP_MODULE)
    tools.write_draft_file(c, "bright-cores", "tests/test_module.py", STEP_TEST)
    result = tools.test_draft(c, "bright-cores")
    assert result["passed"] and "is now one of the workspace's modules" in result["enabled"], result
    order = steps.for_image(ws, sha)
    assert [s.name for s in order] == ["nuclei", "icp8", "bright-cores-cores", "vrc"]
    new = order[2]
    assert (new.title, new.module, new.after, new.needs) == ("Bright cores", "bright-cores", "icp8", ("nuclei",))
    assert steps.labels(order)["bright-cores-cores"] == "C Bright cores" and steps.labels(order)["vrc"] == "D VRC"
    # where steps go: before / after any step, recap's or another module's; neither: last
    s = steps.Step
    added = [s("m-a", "A", "m", after="nuclei"), s("m-b", "B", "m", before="nuclei"), s("m-c", "C", "m")]
    added += [s("m-d", "D", "m", after="m-a"), s("m-e", "E", "m", after="nuclei")]
    mixed = steps.ordered([*steps.BUILT_IN, *added])
    assert [x.name for x in mixed] == ["m-b", "nuclei", "m-a", "m-d", "m-e", "icp8", "vrc", "marker", "m-c"]
    # the loop: the new step comes up where it stands, with its own operations
    start = tools.start_mask_work(c, "img1.tif", "Claude")
    assert start["steps"] == ["nuclei", "icp8", "bright-cores-cores", "vrc"]
    assert start["step_labels"]["bright-cores-cores"] == "C Bright cores"
    tools.segment_nuclei(c, "img1.tif")
    for step in ("nuclei", "icp8"):
        tools.submit_step(c, "img1.tif")
        ws.accept_substep(sha, step, "ana")
        agentwork.answer(ws, sha, True, "", "ana")
    assert tools.wait_for_review(c, "img1.tif", 0)["next_step"] == "bright-cores-cores"
    assert tools.mask_work_status(c, "img1.tif")["step"] == "bright-cores-cores"
    res = tools.edit_masks(c, "img1.tif", [{"op": "draw_mask", "circle": [20, 20, 5]}, {"op": "find_vrcs"}])
    assert "not made yet" in res["results"][0]["error"] and "another step" in res["results"][1]["error"]
    res = tools.edit_masks(c, "img1.tif", [{"op": "make"}, {"op": "draw_mask", "circle": [20, 20, 5]}])
    assert [r["ok"] for r in res["results"]] == [True, True] and "made by the module" in res["results"][0]["result"]
    info = res["module_steps"]["bright-cores-cores"]
    assert info["made"] and info["pixels"] > 100 and info["module"] == "bright-cores"
    mask = steps.load_mask(ws, sha, "bright-cores-cores")
    assert mask[20, 20] > 0 and mask.shape == (200, 300)
    res = tools.edit_masks(
        c, "img1.tif", [{"op": "delete_piece", "at": [20, 20]}, {"op": "erase_mask", "circle": [5, 5, 2]}]
    )
    assert (
        res["results"][0]["ok"]
        and not res["results"][1]["ok"]
        and steps.load_mask(ws, sha, "bright-cores-cores")[20, 20] == 0
    )
    assert tools.show_image(c, "img1.tif").data.startswith(b"\xff\xd8\xff")
    # the module's own settings are this image's: listed with the step, changed, and used by make
    assert res["module_steps"]["bright-cores-cores"]["settings"] == {"modules.bright-cores.percentile": 60.0}
    before = int((steps.load_mask(ws, sha, "bright-cores-cores") > 0).sum())
    assert "bright-cores" not in tools.change_settings(c, "img1.tif", {"modules.bright-cores.percentile": 95.0})
    res = tools.edit_masks(c, "img1.tif", [{"op": "make"}])
    assert res["module_steps"]["bright-cores-cores"]["settings"] == {"modules.bright-cores.percentile": 95.0}
    assert 0 < res["module_steps"]["bright-cores-cores"]["pixels"] < before / 4
    tools.submit_step(c, "img1.tif", "Cores made by the module.")
    assert "C Bright cores" in agentwork.headline(agentwork.state(ws, sha))
    ws.accept_substep(sha, "bright-cores-cores", "ana")  # (a step's name the workspace knows)
    agentwork.answer(ws, sha, True, "", "ana")
    assert tools.wait_for_review(c, "img1.tif", 0)["next_step"] == "vrc"
    with pytest.raises(RecapError, match="no sub-step"):
        ws.accept_substep(sha, "nothing", "ana")
    # a step that breaks says so (it is a module's code), and one that returns the wrong shape too
    import numpy as np

    bad = steps.Step("m-bad", "Bad", "m", make=lambda ctx: np.zeros((3, 3)))
    monkey = steps.for_image
    try:
        steps.for_image = lambda w, s: [*monkey(w, s), bad]
        with pytest.raises(RecapError, match="the size of the image"):
            steps.make(ws, sha, "m-bad")
    finally:
        steps.for_image = monkey


def test_an_image_keeps_the_module_version_its_work_started_with(ws):
    """Pinning by image: work on an image starts with the module's version of that moment, and what
    is done to the module for another image (a changed function, a new step) does not reach it. Each
    step's mask records the version that made it. An image moves on only when asked for that image."""
    from recap import steps

    c = ctx(ws)
    one, two = _sha(ws, "img1.tif"), _sha(ws, "img2.tif")
    tools.create_module_draft(c, "bright-cores", "Bright cores", "A mask of the bright DAPI cores")
    tools.write_draft_file(c, "bright-cores", "module.py", STEP_MODULE)
    tools.write_draft_file(c, "bright-cores", "tests/test_module.py", STEP_TEST)
    assert "0.1.0" in tools.test_draft(c, "bright-cores")["enabled"]
    name = "bright-cores-cores"
    assert steps.pins(ws, one) == {} and steps.current(ws, "bright-cores")["version"] == "0.1.0"
    # image 1 starts: pinned to 0.1.0 (first and now are the same)
    tools.start_mask_work(c, "img1.tif", "Claude")
    pin = steps.pins(ws, one)["bright-cores"]
    assert pin["first"]["version"] == pin["now"]["version"] == "0.1.0" and pin["first"]["hash"] == pin["now"]["hash"]
    tools.segment_nuclei(c, "img1.tif")
    for step in ("nuclei", "icp8"):
        tools.submit_step(c, "img1.tif")
        ws.accept_substep(one, step, "ana")
        agentwork.answer(ws, one, True, "", "ana")
    res = tools.edit_masks(c, "img1.tif", [{"op": "make"}])
    before = res["module_steps"][name]["pixels"]
    assert res["module_steps"][name]["made_with_version"] == "0.1.0"
    same = {"first": "0.1.0", "now": "0.1.0", "default": "0.1.0", "newest": "0.1.0"}
    assert res["module_versions"] == {"bright-cores": same}
    # the module moves on (for another image): a changed function and a new step, version 0.2.0
    newer = (
        STEP_MODULE.replace("Field(60.0,", "Field(97.0,")
        .replace("else 60.0", "else 97.0")
        .replace('{"made_by": 1}', '{"made_by": 2}')
        + """

@MODULE.step(title="Rims", after="vrc")
def rims(ctx):
    \"\"\"A ring around each nucleus.\"\"\"
    from scipy import ndimage as ndi

    inside = ctx.labels > 0
    return ndi.binary_dilation(inside, iterations=3) & ~inside
"""
    )
    tools.edit_module(c, "bright-cores", "a stricter default and a rim step, for img2")
    tools.write_draft_file(c, "bright-cores", "module.py", newer)
    assert "0.2.0" in tools.test_draft(c, "bright-cores")["enabled"]
    # an assistant's change is a variant: the newest version, not yet what new images start with
    assert (
        steps.current(ws, "bright-cores")["version"] == "0.2.0"
        and steps.default(ws, "bright-cores")["version"] == "0.1.0"
    )
    # image 1 is untouched: the same steps, the same function, the same result
    assert [s.name for s in steps.for_image(ws, one)] == ["nuclei", "icp8", name, "vrc"]
    res = tools.edit_masks(c, "img1.tif", [{"op": "make"}])
    info = res["module_steps"][name]
    assert (
        info["pixels"] == before
        and info["made_with_version"] == "0.1.0"
        and info["settings"] == {"modules.bright-cores.percentile": 60.0}
    )
    assert res["module_versions"]["bright-cores"] == {**same, "newest": "0.2.0"}
    # its analyses too are this image's version of the module
    from recap.modules.manager import ModuleManager

    (ran,) = ModuleManager(ws.root).run_analysis(ws, "bright-cores", "marker", [one])
    assert ran["numbers"] == {"made_by": 1} and ran["version"] == "0.1.0"
    assert (ws.root / "recap-data" / "module-versions" / "bright-cores").is_dir()  # (0.1.0, restored from its history)
    # an image not started yet begins with the default (0.1.0), and is pinned to it when its work starts
    assert [s.name for s in steps.for_image(ws, two)] == ["nuclei", "icp8", name, "vrc"]
    assert tools.start_mask_work(c, "img2.tif", "Claude")["steps"] == ["nuclei", "icp8", name, "vrc"]
    assert steps.pins(ws, two)["bright-cores"]["first"]["version"] == "0.1.0"
    # a correction by hand is noted on the mask's record
    tools.edit_masks(c, "img1.tif", [{"op": "draw_mask", "circle": [20, 20, 5]}])
    assert (
        steps.made_with(ws, one, name)["edited_by_hand"] is True
        and steps.made_with(ws, one, name)["version"] == "0.1.0"
    )
    # image 1 moves on only when that is asked for it: first stays, now follows, the new step appears
    moved = tools.use_current_module(c, "img1.tif", "bright-cores")
    assert (moved["was"], moved["now"], moved["first"]) == ("0.1.0", "0.2.0", "0.1.0")
    assert moved["steps"] == ["nuclei", "icp8", name, "vrc", "bright-cores-rims"] and moved["step"] == name
    assert steps.made_with(ws, one, name)["version"] == "0.1.0"  # (the mask as made, until it is made again)
    res = tools.edit_masks(c, "img1.tif", [{"op": "make"}])
    assert (
        res["module_steps"][name]["made_with_version"] == "0.2.0" and res["module_steps"][name]["pixels"] < before / 4
    )
    (ran,) = ModuleManager(ws.root).run_analysis(ws, "bright-cores", "marker", [one])
    assert ran["numbers"] == {"made_by": 2} and ran["version"] == "0.2.0"
    assert steps.pins(ws, two)["bright-cores"]["now"]["version"] == "0.1.0"
    assert "use_current_module" in tools.NEEDS_APPROVAL
    # a person promotes the variant: images not started yet begin with it; started ones keep theirs
    three = _sha(ws, "img3.tif")
    assert [s.name for s in steps.for_image(ws, three)][-1] == "vrc"
    res = run_cli("modules", "promote", "bright-cores", "-w", ws.root)
    assert res.exit_code == 0 and "0.2.0" in res.output and steps.default(ws, "bright-cores")["version"] == "0.2.0"
    assert [s.name for s in steps.for_image(ws, three)][-1] == "bright-cores-rims"
    assert [s.name for s in steps.for_image(ws, two)][-1] == "vrc"
    pinned = {"first": "0.1.0", "now": "0.1.0", "default": "0.2.0", "newest": "0.2.0"}
    assert steps.versions(ws, two)["bright-cores"] == pinned


def test_a_snapshot_shows_what_is_switched_on_and_is_kept_as_a_png(ws):
    """Whole image, one channel or one mask at a time, a part of it: the same switches as the app's
    boxes. The picture goes back to the assistant; the file stays in the workspace for the person."""
    import io

    import numpy as np
    from PIL import Image

    from recap.runner import run_workspace

    c, sha = ctx(ws), _sha(ws)
    o = tools.snapshot_options(c, "img1.tif")
    assert o["size"] == [300, 200] and [x["name"] for x in o["channels"]] == ["dapi", "icp8"]
    assert [m["there"] for m in o["masks"]] == [False, False, False]  # (not counted yet: no masks)
    run_workspace(ws, [ws.image_path(sha)])
    o = tools.snapshot_options(c, "img1.tif")
    assert [(m["name"], m["there"]) for m in o["masks"]][:2] == [("nuclei", True), ("vrc", True)]

    def px(picture):
        return np.asarray(Image.open(io.BytesIO(picture.data)).convert("RGB")).astype(int)

    whole = tools.snapshot(c, "img1.tif")
    assert (
        whole.note.startswith("img1.tif: dapi, icp8, nuclei, vrc\nSaved as ")
        and "Menu > Snapshots folder" in whole.note
    )
    dapi = px(tools.snapshot(c, "img1.tif", channels=["dapi"], masks=[]))  # one channel, no mask: blue only
    assert dapi[..., 2].max() > 200 and dapi[..., 1].max() < dapi[..., 2].max() and (dapi[..., 0] <= dapi[..., 2]).all()
    icp8 = px(tools.snapshot(c, "img1.tif", channels=["channel 1"], masks=[]))  # (by number too)
    assert icp8[..., 1].max() > 200 and (icp8[..., 2] <= icp8[..., 1]).all()
    nuclei = px(tools.snapshot(c, "img1.tif", channels=[], masks=["nuclei"]))  # one mask over black
    colours = {tuple(v) for v in nuclei.reshape(-1, 3)}
    assert colours == {(0, 0, 0), (255, 0, 255), (0, 255, 255)}  # (magenta ICP8+, cyan ICP8-, nothing else)
    vrc = px(tools.snapshot(c, "img1.tif", channels=[], masks=["vrc"]))
    assert {tuple(v) for v in vrc.reshape(-1, 3)} - {(0, 0, 0)} and (255, 0, 255) not in {
        tuple(v) for v in vrc.reshape(-1, 3)
    }
    part = tools.snapshot(c, "img1.tif", region=[150, 20, 290, 180], ids=True, title="the infected nucleus")
    assert part.note.startswith("the infected nucleus\n") and "region [150, 20, 290, 180]" in part.note
    files = sorted((ws.root / "snapshots").glob("*.png"))
    assert len(files) == 6 and any(f.name.startswith("img1_dapi_") for f in files)
    assert any(f.name.startswith("img1_nuclei_") for f in files) and all(f.stat().st_size > 100 for f in files)
    with pytest.raises(RecapError, match="No mask named cells for this image. It has: nuclei, vrc, marker."):
        tools.snapshot(c, "img1.tif", masks=["cells"])
    ws.scan()
    assert len([r for r in ws.status()]) == 6  # (a snapshot is not an image of the workspace)


def test_an_images_results_are_kept_by_source_the_methods_the_assistants_the_persons(ws):
    """Three results stay side by side for a method: what it made (automatic), what an assistant made
    of it (if one worked on the image) and what a person approved. Each has its own mask file, and
    the rows are kept as a table beside the method's results."""
    import pandas as pd
    import tifffile

    from recap import notebook_data as nd
    from recap import stats
    from recap.runner import run_workspace

    sha = _sha(ws)
    run_workspace(ws, [ws.image_path(sha)])
    f = ws.method_folder(sha) / stats.FILE
    kept = pd.read_csv(f)  # (written by the run)
    assert list(kept.source) == ["automatic"] and kept.nuclei[0] == 4 and kept.icp8_pos[0] == 1
    automatic = ws.abs(kept.mask_file[0])
    labels = tifffile.imread(automatic)
    # an assistant deletes a nucleus and hands the step over: its masks are a source of their own
    c = ctx(ws)
    tools.start_mask_work(c, "img1.tif", "Claude")
    some = tools.list_nuclei(c, "img1.tif", "all")["nuclei"][0]["id"]
    tools.edit_masks(c, "img1.tif", [{"op": "delete", "nucleus": some}])
    tools.submit_step(c, "img1.tif", "one piece of debris removed")
    kept = pd.read_csv(f)
    assert list(kept.source) == ["automatic", "assistant"] and list(kept.nuclei) == [4, 3]
    assert kept.by[1] == "Claude (AI)" and pd.isna(kept.approved_by[1]) and "not approved by a person" in kept.what[1]
    assistants = ws.abs(kept.mask_file[1])
    # a person corrects further and approves: a third row; the other two and their files stay as they were
    agentwork.stop(ws, sha, "ana")
    mine = tifffile.imread(assistants).copy()
    mine[mine == int(mine.max())] = 0
    ws.save_mask(sha, mine, edited_by="ana")
    ws.approve(sha, by="ana")
    st = stats.image_statistics(ws, sha)
    assert [s["key"] for s in st["sources"]] == ["automatic", "assistant", "corrected"] and st["in_use"] == "corrected"
    kept = pd.read_csv(f)
    assert list(kept.source) == ["automatic", "assistant", "corrected"] and list(kept.nuclei) == [4, 3, 2]
    assert list(kept.in_use) == [False, False, True] and kept.approved_by[2] == "ana" and kept.by[2] == "ana"
    files = [ws.abs(m) for m in kept.mask_file]
    assert len(set(files)) == 3 and all(p.is_file() for p in files)
    assert (tifffile.imread(automatic) == labels).all() and len(set(tifffile.imread(assistants).ravel())) - 1 == 3
    # the same rows for every image, for a notebook
    table = nd.results_by_source(ws)
    assert list(table.source) == ["automatic", "assistant", "corrected"] and set(table.image) == {"img1.tif"}
    assert set(nd.SOURCE_COLUMNS) <= set(table.columns)


def test_an_assistants_masks_a_person_approved_unchanged_are_two_rows_of_one_mask(ws):
    from recap import stats
    from recap.runner import run_workspace

    sha = _sha(ws)
    run_workspace(ws, [ws.image_path(sha)])
    c = ctx(ws)
    tools.start_mask_work(c, "img1.tif", "Claude")
    tools.edit_masks(
        c, "img1.tif", [{"op": "delete", "nucleus": tools.list_nuclei(c, "img1.tif", "all")["nuclei"][0]["id"]}]
    )
    tools.submit_step(c, "img1.tif")
    agentwork.stop(ws, sha, "ana")
    ws.approve(sha, by="ana")  # (the assistant's masks, as they are)
    df = stats.by_source(ws, sha)
    assert list(df.source) == ["automatic", "assistant", "corrected"] and df.mask_file[1] == df.mask_file[2]
    assert "approved as they are" in df.what[1] and "the assistant's, approved unchanged by ana" in df.what[2]
    assert list(df.nuclei) == [4, 3, 3] and df.approved_by[2] == "ana" and bool(df.in_use[2])
    assert stats.by_assistant("Claude (AI)") and not stats.by_assistant("ana") and not stats.by_assistant(None)


STUBBORN = """
import sys, time
from recap import agentwork
from recap.errors import RecapError
from recap.workspace import Workspace
ws = Workspace(sys.argv[1])
end = time.time() + 3
try:
    while time.time() < end:
        agentwork.check(ws, sys.argv[2])
        agentwork.note(ws, sys.argv[2], "an edit")
    print("never told")
except RecapError as e:
    print("told:", str(e)[:40])
"""


def test_a_stop_pressed_while_the_assistant_writes_is_not_lost(ws):
    """The app and the assistant's process both read the image's agent record, change it and write it
    back. A Stop that fell between the assistant's reading and writing was undone by it: the image
    stayed locked and the assistant went on (4 times in 12). The record changes in one step now."""
    import subprocess
    import sys
    import time

    c, sha = ctx(ws), _sha(ws)
    for i in range(8):
        agentwork.clear(ws, sha)
        tools.start_mask_work(c, "img1.tif", "Claude")
        argv = [sys.executable, "-c", STUBBORN, str(ws.root), sha]
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        time.sleep(1.3 + 0.017 * i)
        agentwork.stop(ws, sha, "ana")
        said = p.communicate(timeout=60)[0].strip().splitlines()[-1]
        assert agentwork.state(ws, sha)["status"] == "stopped" and said.startswith("told:"), (i, said)
    assert not list((ws.root / "recap-data").rglob("*.changing"))


def test_an_edit_measures_the_masks_once(ws, monkeypatch):
    """Saving the draft, counting it and drawing it each measured the same masks (most of what an
    edit took). The last few tables are kept by what they were made from; a copy is given."""
    from recap import corrected

    c = ctx(ws)
    tools.start_mask_work(c, "img1.tif", "Claude")
    tools.segment_nuclei(c, "img1.tif", look=False)
    corrected._measured.clear()  # (tables kept by earlier tests of the same image)
    made = []
    real = corrected.measure_mask_now
    monkeypatch.setattr(corrected, "measure_mask_now", lambda *a, **k: made.append(1) or real(*a, **k))
    out = tools.edit_masks(c, "img1.tif", [{"op": "delete", "nucleus": 1}])  # (saved, counted, drawn)
    assert out["counts"].startswith("3 nuclei") and len(made) == 1
    listed = tools.list_nuclei(c, "img1.tif", "all")  # (the same masks again: not measured again)
    assert len(listed["nuclei"]) == 3 and len(made) == 1
    # what is given is a copy: changing it changes nothing that is kept; other masks are measured
    edit, img, cfg = agentwork.load_edit(ws, _sha(ws))
    one = corrected.measure_mask(edit.labels, img, cfg, edit.current_marks(), edit.under, edit.marker, edit.vrc)
    one["area"] = -1
    two = corrected.measure_mask(edit.labels, img, cfg, edit.current_marks(), edit.under, edit.marker, edit.vrc)
    assert (two["area"] > 0).all() and len(made) == 1
    first = int(two["label"].iloc[0])
    corrected.measure_mask(edit.labels, img, cfg, {first: True}, edit.under, edit.marker, edit.vrc)
    assert len(made) == 2 and len(corrected._measured) <= corrected._MEASURED_KEPT
