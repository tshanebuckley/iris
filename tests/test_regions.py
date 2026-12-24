"""Regions to check (recap.regions): the low-confidence places of an image's masks, listed when an
assistant hands a step over (recap's own checks, what the assistant says it is unsure of) or by a
person; each with a picture; cleared, shown, or sent to the assistant from the app."""

from pathlib import Path

import pandas as pd
import pytest

from helpers import make_ws
from recap import agentwork, regions
from recap.ai import tools
from recap.errors import RecapError
from recap.workspace import Workspace


@pytest.fixture
def ws(synth_dir):
    return Workspace(make_ws(synth_dir))


def ctx(ws):
    from types import SimpleNamespace

    return SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)


def test_recaps_own_checks_find_odd_sizes_dented_outlines_and_means_close_to_the_threshold():
    t = pd.DataFrame({
        "label": range(1, 9),
        "area": [400, 410, 390, 405, 395, 1100, 90, 400],
        "solidity": [0.97, 0.96, 0.98, 0.97, 0.95, 0.82, 0.97, 0.7],
        "icp8_mean_norm": [0.02, 0.03, 0.11, 0.13, 0.5, 0.6, 0.01, 0.125],
    })  # fmt: skip
    found = {f["nuclei"][0]: f for f in regions.found_in(t, "nuclei")}
    assert {k: f["kind"] for k, f in found.items()} == {6: "merged", 7: "small", 8: "shape"}
    assert found[6]["question"] == "How many nuclei are here?" and "2.8 times" in found[6]["reason"]
    assert regions.found_in(t, "nuclei")[0]["nuclei"] == [6]  # (the most doubtful first)
    assert regions.found_in(t.head(4), "nuclei") == []  # (too few nuclei to compare sizes)
    near = regions.found_in(t, "icp8", 0.12, by_hand=[4])
    assert [f["nuclei"][0] for f in near] == [8, 3] and all(f["kind"] == "threshold" for f in near)
    assert (
        "called ICP8-, but only just" in near[1]["reason"] and near[0]["question"] == "Is this nucleus ICP8 positive?"
    )
    assert regions.found_in(t, "vrc", 0.12) == [] and regions.found_in(None, "nuclei") == []
    big = pd.DataFrame({"label": range(1, 41), "area": [400] * 20 + [1500] * 20, "solidity": [0.97] * 40})
    assert len(regions.found_in(big, "icp8")) == 0 and len(regions.found_in(big, "nuclei")) <= regions.MAX_FOUND


def test_regions_are_listed_when_the_assistant_hands_a_step_over_and_a_person_answers_each(ws, monkeypatch):
    c = ctx(ws)
    tools.start_mask_work(c, "img1.tif", "Claude")
    sha = tools._sha(ws, "img1.tif")
    tools.segment_nuclei(c, "img1.tif", None)
    ids = [r["id"] for r in tools.list_nuclei(c, "img1.tif", "all")["nuclei"]]
    assert regions.listing(ws, sha) == [] and tools.regions_to_check(c, "img1.tif")["regions_to_check"] == []
    # a wrong `unsure` is refused and nothing is submitted
    with pytest.raises(RecapError, match="each entry of unsure"):
        tools.submit_step(c, "img1.tif", "done", unsure=[{"reason": "?"}])
    for bad in ("nucleus 3", [{"nuclei": ["three"], "reason": "?"}]):
        with pytest.raises(RecapError, match="each entry of unsure"):
            tools.submit_step(c, "img1.tif", "done", unsure=bad)
    assert agentwork.state(ws, sha)["status"] == "working"
    # the assistant says where it guessed: regions with pictures, sent back to it and kept as PNG files
    out = tools.submit_step(
        c, "img1.tif", "segmented",
        unsure=[{"nuclei": [ids[0]], "reason": "may be two nuclei", "question": "How many nuclei are here?"},
                {"region": [200, 100, 260, 160], "reason": "something faint here"}],
    )  # fmt: skip
    answer, *pictures = out
    listed = answer["regions_to_check"]
    mine = [r for r in listed if r["listed_by"] == "assistant"]
    assert len(mine) == 2 and mine[0]["nuclei"] == [ids[0]] and mine[0]["you_may_ask"] == "How many nuclei are here?"
    assert (
        mine[1]["box"] == [200, 100, 260, 160]
        and answer["status"] == "review"
        and "Show them" in answer["about_the_regions"]
    )
    assert len(pictures) == len(listed) and all(p.data[:3] == b"\xff\xd8\xff" for p in pictures)
    for r in listed:
        f = ws.root / r["picture"]
        assert f.is_file() and f.parent == ws.root / "snapshots" / "regions"
    assert "region(s) to check" in agentwork.state(ws, sha)["log"][-1]["text"]
    one, two = (r["region"] for r in mine)
    assert listed[:2] == mine  # (what the assistant is unsure of comes first)
    # several pictures of one image read and measure it once (a scene), and look the same
    sc = agentwork.scene(ws, sha)
    box = [float(v) for v in mine[0]["box"]]
    plain = agentwork.render(ws, sha, None, None, box, 512, True)
    assert agentwork.render(ws, sha, None, None, box, 512, True, scene=sc) == plain and sc["table"] is not None
    measured, real = [], agentwork.table
    monkeypatch.setattr(agentwork, "table", lambda *a: measured.append(1))
    assert agentwork.render(ws, sha, None, None, box, 512, True, scene=sc) == plain and not measured
    monkeypatch.setattr(agentwork, "table", real)
    # through MCP: the answer as text, then each picture
    from recap import mcp_server

    sent = mcp_server._image(out)
    assert isinstance(sent[0], str) and '"regions_to_check"' in sent[0] and len(sent) == len(out)
    assert all(type(s).__name__ == "Image" for s in sent[1:])
    # the person: Accept clears one; Correct with AI sends the other back to the waiting assistant
    regions.resolve(ws, sha, two, regions.ACCEPTED, "ana")
    assert two not in [r["id"] for r in regions.listing(ws, sha)]
    went = regions.send(ws, sha, one, 'these are "two" nuclei', "ana")
    assert went["how"] == "sent back" and regions.get(ws, sha, one)["status"] == "sent"
    back = tools.wait_for_review(c, "img1.tif", 0)
    assert back["status"] == "sent back" and back["note"].startswith(f"Correct region {one} of img1.tif")
    assert "these are 'two' nuclei" in back["note"] and "ask the person one short question" in back["note"]
    assert "How many nuclei are here?" in back["note"]
    with pytest.raises(RecapError, match="working on this image now"):
        regions.send(ws, sha, one, "", "ana")
    # it corrects and hands over again: its region is back, marked corrected; the cleared one stays cleared
    out = tools.submit_step(
        c, "img1.tif", "split it", unsure=[{"region": [200, 100, 260, 160], "reason": "still faint"}]
    )
    answer = out[0]
    by_id = {r["region"]: r for r in answer["regions_to_check"]}
    kept = {f.name for f in (ws.root / "snapshots" / "regions").glob("*.png")}
    assert kept == {Path(r["picture"]).name for r in regions.listing(ws, sha, status=None) if r.get("picture")}
    assert by_id[one].get("corrected") and two not in by_id
    assert not [r for r in by_id.values() if r["box"] == [200, 100, 260, 160]]  # (the person accepted that place)
    # a person flags a place themselves; it survives the assistant's next hand-over
    r = regions.flag(ws, sha, [10, 10, 80, 70], None, "a nucleus is missing here", by="ana", step="nuclei")
    assert r["source"] == "person" and r["kind"] == "flagged" and (ws.root / r["picture"]).is_file()
    with pytest.raises(RecapError, match="outside the image"):
        regions.flag(ws, sha, [900, 900, 950, 950], None, "x")
    with pytest.raises(RecapError, match="no nucleus"):
        regions.flag(ws, sha, None, [999], "x")
    assert tools.regions_to_check(c, "img1.tif")[0]["regions_to_check"][-1]["listed_by"] == "person"
    # no assistant waiting (the person took over): the request is one to hand over, with where to start
    agentwork.stop(ws, sha, "ana")
    went = regions.send(ws, sha, r["id"], "", "ana")
    assert went["how"] == "request" and "start_mask_work on step nuclei" in went["prompt"]
    assert f"Correct region {r['id']}" in went["prompt"]
    # ... and the image is locked from now, before the assistant has started: until it hands over, or Stop
    d = agentwork.state(ws, sha)
    assert d["status"] == "working" and d["pending"] and d["region"] == r["id"] and agentwork.locked(ws, sha)
    assert agentwork.headline(d).startswith(f"Waiting for Claude to start on region {r['id']} of A Nuclei")
    assert "sent region" in d["log"][-1]["text"]
    started = tools.start_mask_work(c, "img1.tif", "Claude")  # (no resume_after_stop needed: the person asked)
    d = agentwork.state(ws, sha)
    assert started["step"] == "nuclei" and "pending" not in d and d["region"] == r["id"]
    assert agentwork.headline(d).startswith(f"Claude is correcting region {r['id']} of A Nuclei")
    tools.submit_step(c, "img1.tif", "drew it")
    d = agentwork.state(ws, sha)
    assert d["status"] == "review" and "region" not in d and not agentwork.locked(ws, sha)
    assert regions.get(ws, sha, r["id"])["corrected"]
    # the person can have the image back while the assistant has not come: the region is theirs again
    other = regions.flag(ws, sha, [10, 10, 80, 70], None, "again", by="ana", step="nuclei")
    agentwork.stop(ws, sha, "ana")
    regions.send(ws, sha, other["id"], "", "ana")
    assert agentwork.locked(ws, sha) and regions.get(ws, sha, other["id"])["status"] == "sent"
    agentwork.stop(ws, sha, "ana")
    d = agentwork.state(ws, sha)
    assert not agentwork.locked(ws, sha) and d["status"] == "stopped" and "pending" not in d and "region" not in d
    assert regions.get(ws, sha, other["id"])["status"] == "open"
    # an assistant that starts changing without start_mask_work has started all the same
    regions.send(ws, sha, other["id"], "", "ana")
    assert agentwork.state(ws, sha)["pending"]
    tools.edit_masks(c, "img1.tif", [{"op": "draw", "circle": [40, 40, 9]}])
    assert "pending" not in agentwork.state(ws, sha)
    # a region of a step whose earlier steps nobody accepted cannot be sent: nothing is locked for it
    agentwork.stop(ws, sha, "ana")
    late = regions.flag(ws, sha, [10, 10, 80, 70], None, "call?", by="ana", step="icp8")
    with pytest.raises(RecapError, match="accepted first"):
        regions.send(ws, sha, late["id"], "", "ana")
    assert not agentwork.locked(ws, sha) and regions.get(ws, sha, late["id"])["status"] == "open"
    # a region of another step than the one in review: the assistant is told where to start
    ws.accept_substep(sha, "nuclei", "ana")
    tools.start_mask_work(c, "img1.tif", "Claude", resume_after_stop=True)
    assert agentwork.state(ws, sha)["step"] == "icp8"
    tools.submit_step(c, "img1.tif", "threshold set")
    went = regions.send(ws, sha, other["id"], "", "ana")
    back = tools.wait_for_review(c, "img1.tif", 0)
    assert went["how"] == "sent back" and back["note"].startswith("Start with start_mask_work on step nuclei. Correct")
    assert tools.start_mask_work(c, "img1.tif", "Claude", step="nuclei")["step"] == "nuclei"
    tools.submit_step(c, "img1.tif", "fixed")
    assert regions.get(ws, sha, other["id"])["corrected"]
    assert regions.stamp(ws, sha) > 0
    regions.forget(ws, sha)
    assert regions.listing(ws, sha, status=None) == [] and regions.stamp(ws, sha) == 0


def test_a_step_without_masks_is_handed_over_with_nothing_listed(ws, monkeypatch):
    sha = tools._sha(ws, "img1.tif")

    def none(*a, **k):
        raise RecapError("no masks yet")

    monkeypatch.setattr(agentwork, "load_edit", none)
    assert regions.refresh(ws, sha, "nuclei") == [] and regions.stamp(ws, sha) == 0
    with pytest.raises(RecapError, match="no masks yet"):
        regions.refresh(ws, sha, "nuclei", [{"nuclei": [1], "reason": "?"}])


def test_recap_lists_its_doubts_as_soon_as_the_assistant_made_the_masks(ws, monkeypatch):
    """The regions to check used to be listed only when the assistant handed a step over
    (submit_step). An assistant that made the masks and stopped there left the person with none.
    recap's own checks now run when the assistant segments the image, sets the threshold, and when
    it is stopped; the assistant's and the person's own regions stay as they are."""
    c = ctx(ws)
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    seen = []
    real = regions.found_in

    def found(table, step, threshold=None, by_hand=()):
        seen.append(step)
        first = int(table["label"].iloc[0])
        return [{"nuclei": [first], "kind": "large", "reason": "made up for the test", "question": "?", "score": 3.0}]

    monkeypatch.setattr(regions, "found_in", found)
    tools.start_mask_work(c, "img1.tif", "Claude")
    out = tools.segment_nuclei(c, "img1.tif")
    assert seen == ["nuclei"] and "recap lists 1 low-confidence region" in out["regions_to_check"]
    listed = regions.listing(ws, sha)
    assert [(r["source"], r["kind"], r["step"]) for r in listed] == [("recap", "large", "nuclei")]
    assert (Path(ws.root) / listed[0]["picture"]).is_file()
    # the person's own region and the assistant's stay when recap looks again
    mine = regions.flag(ws, sha, [5, 5, 60, 60], reason="look here", by="ana", step="nuclei")
    tools.submit_step(c, "img1.tif", "done", unsure=[{"region": [10, 10, 80, 80], "reason": "blurred"}])
    assert {r["source"] for r in regions.listing(ws, sha)} == {"recap", "person", "assistant"}
    agentwork.answer(ws, sha, False, "again", "ana")
    assert regions.recheck(ws, sha, "nuclei") == 3
    assert {r["source"] for r in regions.listing(ws, sha)} == {"recap", "person", "assistant"}
    assert mine["id"] in [r["id"] for r in regions.listing(ws, sha)]
    # stopped: its masks as it left them are checked once more; nothing recap cannot do stops the work
    seen.clear()
    agentwork.stop(ws, sha, "ana")
    assert seen == ["nuclei"]
    monkeypatch.setattr(regions, "found_in", real)
    monkeypatch.setattr(regions, "refresh", lambda *a, **k: (_ for _ in ()).throw(RecapError("no masks")))
    assert regions.recheck(ws, sha, "nuclei") == 0
