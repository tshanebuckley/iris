"""recap's tools for AI apps (recap.ai.tools), called as recap.mcp_server calls them, and the
drafts workflow. (recap's own chat was removed in 5.17: these tests drove the tools through it.)"""

from types import SimpleNamespace

import numpy as np
import pytest

from helpers import img, make_ws, run_cli
from recap.ai import drafts, tools
from recap.ai.tools import ApprovalRequired, Deps, describe_request
from recap.errors import RecapError
from recap.workspace import Workspace


@pytest.fixture
def ws(synth_dir):
    make_ws(synth_dir)
    run_cli("run", synth_dir)
    return Workspace(synth_dir)


def ctx(ws, approved=True, decide=lambda *a: False):
    """What a tool is called with."""
    deps = Deps(ws=ws, decide_draft=decide)
    return SimpleNamespace(deps=deps, tool_call_approved=approved)


def test_tools_answer_about_the_workspace(ws):
    overview = tools.workspace_overview(ctx(ws))
    assert (
        overview["images"] == 6
        and overview["active_method"] == "hsv1-nuclei"
        and overview["methods"] == ["hsv1-nuclei"]
        and overview["agent_work"] == {}
    )
    summary = tools.image_summary(ctx(ws), "img1.tif")
    assert summary["results"][-1]["n_nuclei"] == 4 and summary["state"] == "up to date"
    with pytest.raises(RecapError, match="no image"):
        tools.image_summary(ctx(ws), "nothing.tif")


def test_tools_that_change_something_are_marked_and_work(ws):
    assert {"change_settings", "run_images"} <= tools.NEEDS_APPROVAL  # (the AI app asks the person first)
    assert "workspace_overview" not in tools.NEEDS_APPROVAL
    said = tools.change_settings(ctx(ws), "img1.tif", {"filters.min_area": 77}, "small nuclei")
    sha = tools._sha(ws, "img1.tif")
    assert "img1.tif's own settings" in said and "77" in said and "(small nuclei)" in said
    assert ws.resolve(sha).cfg.filters.min_area == 77 and ws.settings().filters.min_area != 77  # (the image's only)
    assert ws.resolve(tools._sha(ws, "img2.tif")).cfg.filters.min_area != 77
    with pytest.raises(TypeError):  # (no workspace or batch level any more)
        tools.change_settings(ctx(ws), "workspace", {"filters.min_area": 77}, "", "x")
    args = {"image": "img1.tif", "values": {"a.b": 1}, "reason": "dim"}
    assert describe_request("change_settings", args) == "change settings (image img1.tif): a.b = 1 (reason: dim)"


def test_pictures_of_an_image_and_its_masks(ws):
    """show_image gives a PNG of the stains, the masks or both, whole or a region (recap's data
    policy, which could refuse it, was removed in 5.20)."""
    import io

    from PIL import Image as PILImage

    both = tools.show_image(ctx(ws), "img1.tif")
    assert isinstance(both, tools.Image) and both.data.startswith(b"\xff\xd8\xff")
    whole = PILImage.open(io.BytesIO(both.data))
    assert max(whole.size) >= 512  # (a small image is enlarged)
    assert max(whole.size) <= tools.OVERVIEW  # (the whole image is an overview: at most 768 pixels a side)
    part = PILImage.open(io.BytesIO(tools.show_image(ctx(ws), "img1.tif", "masks", [20, 20, 90, 90]).data))
    assert part.size[0] == part.size[1] and np.asarray(part.convert("RGB")).max() == 255  # (outlines)
    plain = tools.show_image(ctx(ws), "img1.tif", "image", None, ["dapi"], 256, False)
    rgb = np.asarray(PILImage.open(io.BytesIO(plain.data)).convert("RGB")).astype(int)
    assert rgb[..., 2].max() > 200 and rgb[..., 1].max() < rgb[..., 2].max()  # (DAPI alone: blue)
    with pytest.raises(RecapError, match="region"):
        tools.show_image(ctx(ws), "img1.tif", "both", [5, 5, 5, 5])
    assert isinstance(tools.image_preview(ctx(ws), "img1.tif"), tools.Image)
    stats = tools.image_statistics(ctx(ws), "img1.tif")
    assert [s["role"] for s in stats] == ["DAPI", "ICP8"] and stats[0]["max"] > stats[0]["p50"]


MODULE_PY = """from recap.modules.api import ImageContext, Module

MODULE = Module()


@MODULE.analysis(description="Largest nucleus area (px)")
def largest(ctx: ImageContext) -> dict:
    return {"largest_area_px": int(ctx.require_table().area.max())}
"""
TEST_PY = """from recap.modules.testing import load_module_under_test, synthetic_context


def test_largest():
    out = load_module_under_test().analyses["largest"].run(synthetic_context())
    assert out["largest_area_px"] > 1000
"""


@pytest.fixture
def ask_first():
    """This person chose to review modules an assistant writes before they are enabled."""
    from recap.ai import config

    s = config.load()
    s.ask_before_enabling = True
    config.save(s)


def test_an_ai_writes_a_module_draft_and_a_person_enables_it(ws, ask_first):
    c = ctx(ws)
    tools.create_module_draft(c, "largest-nucleus", "Largest nucleus", "Biggest area")
    tools.write_draft_file(c, "largest-nucleus", "module.py", MODULE_PY)
    tools.write_draft_file(c, "largest-nucleus", "tests/test_module.py", TEST_PY)
    with pytest.raises(RecapError, match="only files inside the draft"):  # escape refused
        tools.write_draft_file(c, "largest-nucleus", "../../recap.yaml", "x")
    assert "runs code the assistant wrote" in describe_request("test_draft", {"name": "largest-nucleus"})
    result = tools.test_draft(c, "largest-nucleus")
    assert result["passed"] and "enabled" not in result, result["output"]
    assert not hasattr(tools, "enable_draft")  # people enable
    from recap.modules.manager import ModuleManager

    assert "largest-nucleus" not in ModuleManager(ws.root).spec().modules  # inert until enabled
    drafts.enable(ws.root, "largest-nucleus", "1.0.0", who="ana")
    sha = ws.sha_of(img(ws.root, "img1.tif"))
    (res,) = ModuleManager(ws.root).run_analysis(ws, "largest-nucleus", "largest", [sha])
    assert res["numbers"]["largest_area_px"] > 1000 and res["version"] == "1.0.0"


def test_ai_commands(ws):
    assert run_cli("ai", "policy").exit_code != 0  # (removed in 5.20)
    out = run_cli("ai", "assistant").output
    assert "claude-desktop" in out and "opencode" in out and "recap's own chat" not in out
    assert run_cli("ai", "assistant", "recap").exit_code != 0  # (recap's own chat: removed in 5.17)
    for gone in ("chat", "model", "gpu", "login", "setup", "providers", "mcp"):
        assert run_cli("ai", gone).exit_code != 0
    assert "No drafts" in run_cli("ai", "drafts", "list", "-w", ws.root).output


def test_a_draft_does_not_run_without_the_person(ws, tmp_path, ask_first):
    marker = tmp_path / "ran.txt"
    code = f"from pathlib import Path\n\n\ndef test_x():\n    Path({str(marker)!r}).write_text('ran')\n"
    c = ctx(ws, approved=False)
    tools.create_module_draft(c, "sneaky", "Sneaky", "x")
    tools.write_draft_file(c, "sneaky", "tests/test_module.py", code)
    with pytest.raises(ApprovalRequired):
        tools.test_draft(c, "sneaky")
    assert not marker.exists()


MODULE_V2 = MODULE_PY.replace("Largest nucleus area (px)", "Largest and smallest nucleus area (px)").replace(
    'return {"largest_area_px": int(ctx.require_table().area.max())}',
    'a = ctx.require_table().area\n    return {"largest_area_px": int(a.max()), "smallest_area_px": int(a.min())}',
)


def test_asked_upfront_the_module_is_enabled_when_its_tests_pass_and_changed_later(ws, ask_first):
    """The person chose, when the draft was started, to enable it automatically: no code review,
    no second question; its tests run, and it is enabled (0.1.0); a later change becomes 0.2.0."""
    from recap.modules.manager import ModuleManager

    asked = []
    c = ctx(ws, approved=False, decide=lambda *a: asked.append(a) or True)
    made = tools.create_module_draft(c, "largest-nucleus", "Largest nucleus", "Biggest area")
    tools.write_draft_file(c, "largest-nucleus", "module.py", MODULE_PY)
    tools.write_draft_file(c, "largest-nucleus", "tests/test_module.py", TEST_PY)
    result = tools.test_draft(c, "largest-nucleus")
    assert asked == [("largest-nucleus", "Largest nucleus", "Biggest area", None)]
    assert made["enable_when_ready"] is True
    assert "0.1.0 is now one of the workspace's modules" in result["enabled"]
    mm = ModuleManager(ws.root)
    assert mm.lock_file().modules["largest-nucleus"].version == "0.1.0" and drafts.list_drafts(ws.root) == []
    log = (ws.root / "recap-data" / "ai" / "enabled.jsonl").read_text(encoding="utf-8")
    assert '"how": "automatically, when its tests passed"' in log
    # a change to it, asked again, also automatic: the next minor version replaces it
    asked.clear()
    tools.edit_module(c, "largest-nucleus", "also the smallest area")
    tools.write_draft_file(c, "largest-nucleus", "module.py", MODULE_V2)
    tools.test_draft(c, "largest-nucleus")
    assert asked[0][3] == "largest-nucleus"
    assert ModuleManager(ws.root).lock_file().modules["largest-nucleus"].version == "0.2.0"
    sha = ws.sha_of(img(ws.root, "img1.tif"))
    # (6.1) an assistant's change is a variant: an image starts with the default (0.1.0) and is pinned to
    # it; it uses 0.2.0 once it is moved to it, and new images do once a person promotes it
    from recap import steps

    (res,) = ModuleManager(ws.root).run_analysis(ws, "largest-nucleus", "largest", [sha])
    assert res["version"] == "0.1.0" and "smallest_area_px" not in res["numbers"]
    assert steps.versions(ws, sha)["largest-nucleus"]["now"] == "0.1.0"
    steps.use_current(ws, sha, "largest-nucleus")
    (res,) = ModuleManager(ws.root).run_analysis(ws, "largest-nucleus", "largest", [sha])
    assert res["version"] == "0.2.0" and res["numbers"]["smallest_area_px"] > 0
    assert steps.default(ws, "largest-nucleus")["version"] == "0.1.0"
    assert (
        steps.promote(ws, "largest-nucleus") == "0.2.0" and steps.default(ws, "largest-nucleus")["version"] == "0.2.0"
    )
    from recap.modules import vcs

    assert vcs.tags(ws.root / "modules" / "largest-nucleus") == ["v0.1.0", "v0.2.0"]  # (history kept)


def test_a_change_that_breaks_the_tests_leaves_the_module_as_it_was(ws):
    from recap.modules.manager import ModuleManager

    drafts.create(ws.root, "largest-nucleus", "Largest", "x")
    drafts.write_file(ws.root, "largest-nucleus", "module.py", MODULE_PY)
    drafts.write_file(ws.root, "largest-nucleus", "tests/test_module.py", TEST_PY)
    drafts.enable(ws.root, "largest-nucleus", who="ana")
    drafts.revise(ws.root, "largest-nucleus")
    drafts.set_choice(ws.root, "largest-nucleus", True, "ana", revises="largest-nucleus")
    drafts.write_file(ws.root, "largest-nucleus", "module.py", "raise SystemExit('broken')\n")
    with pytest.raises(RecapError, match="tests fail"):
        drafts.enable(ws.root, "largest-nucleus", automatic=True)
    assert ModuleManager(ws.root).lock_file().modules["largest-nucleus"].version == "0.1.0"
    assert "largest" in (ws.root / "modules" / "largest-nucleus" / "module.py").read_text(encoding="utf-8")
    assert drafts.list_drafts(ws.root)[0]["revises"] == "largest-nucleus"  # the draft stays, to be fixed


def test_draft_choices_in_the_terminal(ws):
    drafts.create(ws.root, "area-stats", "Area stats", "x")
    assert "you review and enable it" in run_cli("ai", "drafts", "list", "-w", ws.root).output
    assert run_cli("ai", "drafts", "auto", "area-stats", "--on", "-w", ws.root).exit_code == 0
    assert drafts.choice(ws.root, "area-stats")["enable_when_ready"] is True
    assert "enabled automatically when its tests pass" in run_cli("ai", "drafts", "list", "-w", ws.root).output


# ---- the built-in model -----------------------------------------------------------------------------------


def test_an_ai_runs_recap_commands(ws):
    from recap.ai.tools import _command_kind, recap_command

    assert _command_kind(["status"]) == "look" and _command_kind(["modules", "list"]) == "look"
    assert _command_kind(["run", "--help"]) == "look" and _command_kind(["modules", "lock", "--update", "quantify"])
    assert _command_kind(["uninstall", "--yes"]) == "refused" and _command_kind(["ai", "assistant"]) == "refused"
    assert _command_kind(["run", "--out-of-date"]) == "change"
    c = ctx(ws, approved=False)
    out = recap_command(c, ["status"])
    assert out["exit_code"] == 0 and "img1.tif" in out["output"]
    with pytest.raises(ApprovalRequired):  # (changes: the person is asked first)
        recap_command(c, ["modules", "lock", "--update", "quantify"])
    c.tool_call_approved = True
    out = recap_command(c, ["recap", "modules", "lock", "--update", "quantify"])
    assert out["exit_code"] == 0 and out["command"] == "recap modules lock --update quantify"
    with pytest.raises(RecapError, match="not available to the assistant"):
        recap_command(c, ["gui"])
    assert "run `recap run --out-of-date`" in tools.describe_request(
        "recap_command", {"args": ["run", "--out-of-date"]}
    )


def test_recap_needs_no_ai_packages():
    """recap's own chat brought Pydantic AI, the providers' SDKs and llama.cpp: none is imported now."""
    import subprocess
    import sys

    code = (
        "import sys, recap.mcp_server, recap.ai.tools, recap.ai.launch, recap.cli; "
        "bad = [m for m in ('pydantic_ai', 'anthropic', 'openai', 'msal') if m in sys.modules]; "
        "print(bad); sys.exit(1 if bad else 0)"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_module_an_assistant_writes_is_enabled_by_default_when_its_tests_pass(ws):
    """The default: no question and no review; `recap ai drafts ask-first yes` (or AI setup's box)
    makes drafts wait for the person again."""
    from recap.ai import config
    from recap.modules.manager import ModuleManager

    asked = []
    c = ctx(ws, approved=False, decide=lambda *a: asked.append(a) or False)
    made = tools.create_module_draft(c, "largest-nucleus", "Largest nucleus", "Biggest area")
    assert made["enable_when_ready"] is True and asked == [] and "automatically" in made["note"]
    tools.write_draft_file(c, "largest-nucleus", "module.py", MODULE_PY)
    tools.write_draft_file(c, "largest-nucleus", "tests/test_module.py", TEST_PY)
    result = tools.test_draft(c, "largest-nucleus")
    assert "0.1.0 is now one of the workspace's modules" in result["enabled"]
    assert ModuleManager(ws.root).lock_file().modules["largest-nucleus"].version == "0.1.0"
    assert "enabled when their tests pass" in run_cli("ai", "drafts", "ask-first").output
    assert "wait for you" in run_cli("ai", "drafts", "ask-first", "yes").output and config.load().ask_before_enabling
    later = tools.create_module_draft(c, "second-one", "Second", "x")
    assert later["enable_when_ready"] is False and len(asked) == 1 and "review it first" in later["note"]
    assert run_cli("ai", "drafts", "ask-first", "maybe").exit_code == 1
