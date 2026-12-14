"""recap as an MCP server, used by a real MCP client over stdio (as Claude Desktop or Claude Code
would start it), and in-process."""

import json
import os
import sys

import anyio
import pytest

from helpers import img, make_ws, run_cli

pytest.importorskip("mcp")


def _workspace(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    return synth_dir


def _text(result) -> str:
    return "".join(getattr(c, "text", "") for c in result.content)


def _json(result):
    """A tool's result as data (lists come back as {"result": [...]})."""
    sc = result.structured_content
    if sc is not None:
        return sc["result"] if set(sc) == {"result"} else sc
    return json.loads(_text(result))


def test_a_client_lists_tools_and_measures_over_stdio(synth_dir):
    root = _workspace(synth_dir)
    one = img(root, "img1.tif").name

    async def go():
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=sys.executable, args=["-m", "recap", "mcp", str(root)], env=dict(os.environ)
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as s:
            init = await s.initialize()
            tools = {t.name: t for t in (await s.list_tools()).tools}
            overview = _json(await s.call_tool("workspace_overview", {}))
            analyses = _json(await s.call_tool("describe_analyses", {"module": "quantify"}))
            spots = _json(
                await s.call_tool("run_analysis", {"module": "quantify", "analysis": "localization",
                                                   "images": [one], "params": {"channel": "icp8"}})
            )  # fmt: skip
            bad = await s.call_tool("image_summary", {"image": "nope.tif"})
            preview = await s.call_tool("image_preview", {"image": one})
            skills = [r.uri for r in (await s.list_resources()).resources]
            return init, tools, overview, analyses, spots, bad, preview, skills

    init, tools, overview, analyses, loc, bad, preview, skills = anyio.run(go)
    assert init.server_info.name == "recap" and "colocalization" in init.instructions
    assert {"workspace_overview", "run_analysis", "describe_analyses", "run_images", "change_settings"} <= set(tools)
    assert tools["list_images"].annotations.read_only_hint is True
    assert (
        tools["run_images"].annotations.destructive_hint is True
        and tools["change_settings"].annotations.read_only_hint is False
    )
    assert overview["images"] == 6 and overview["data_policy"] == "numbers" and "quantify" in overview["modules"]
    assert {a["analysis"] for a in analyses} >= {"spots", "colocalization", "object_colocalization", "localization"}
    assert loc[0]["numbers"]["cells"] == 4 and "nc_ratio" in loc[0]["table"]["columns"]
    assert bad.is_error and "no image" in _text(bad)
    assert "numbers only" in _text(preview)  # (the data policy: no pixels)
    assert any(str(u).startswith("recap://skills/quantify-") for u in skills)


def test_read_only_leaves_out_tools_that_change_things(synth_dir):
    from recap.mcp_server import build_server

    root = _workspace(synth_dir)
    names = {t.name for t in anyio.run(build_server(root, read_only=True).list_tools)}
    assert "run_images" not in names and "change_settings" not in names and "run_analysis" in names
    assert "list_notebooks" in names and "read_notebook" in names and "list_drafts" in names
    assert not names & {"write_notebook", "create_module_draft", "write_draft_file", "test_draft", "edit_module"}


def test_previews_follow_the_data_policy_and_workspaces_can_be_opened(synth_dir, tmp_path):
    from recap.ai import config
    from recap.mcp_server import build_server

    root = _workspace(synth_dir)
    s = config.load()
    s.policy = "previews"
    config.save(s)
    server = build_server(None)

    async def call(name, args):
        try:
            return await server.call_tool(name, args)
        except Exception as e:  # (in-process, a tool's error is raised; a client gets it as the result)
            return e

    async def go():
        no_ws = await call("workspace_overview", {})
        opened = await call("open_workspace", {"folder": str(root)})
        pic = await call("image_preview", {"image": img(root, "img1.tif").name, "max_size": 128})
        not_ws = await call("open_workspace", {"folder": str(tmp_path / "nothing")})
        return no_ws, opened, pic, not_ws

    no_ws, opened, pic, not_ws = anyio.run(go)
    blob = json.dumps([c.model_dump() if hasattr(c, "model_dump") else str(c) for c in pic], default=str)
    assert "open_workspace" in str(no_ws) and "previews" in str(opened)
    assert "image/png" in blob  # (allowed: the client asked the person)
    assert "not a recap workspace" in str(not_ws)


def test_config_prints_what_clients_need(synth_dir):
    root = _workspace(synth_dir)
    res = run_cli("mcp", root, "--config", "--read-only")
    assert res.exit_code == 0 and '"mcp"' in res.output and "--read-only" in res.output
    assert "claude mcp add recap --" in res.output and '"type": "stdio"' in res.output
    assert run_cli("mcp", synth_dir / "data", "--config").exit_code == 1  # (not a workspace)


def test_an_ai_app_writes_a_notebook_and_a_module_draft(synth_dir):
    """Through MCP an AI app writes notebooks (checked before saving) and module drafts, which stay
    drafts until a person enables them."""
    from recap import notebook
    from recap.mcp_server import build_server

    root = _workspace(synth_dir)
    server = build_server(root)
    good = notebook.template("starter").read_text(encoding="utf-8")

    async def go():
        out = {}
        for name, args in (
            ("write_notebook", {"name": "mine", "content": good}),
            ("list_notebooks", {}),
            ("create_module_draft", {"name": "ring-area", "title": "Ring area", "description": "area of a ring"}),
            ("list_drafts", {}),
        ):
            res = await server.call_tool(name, args)
            out[name] = res
        return out

    out = anyio.run(go)
    text = str(out)
    assert '"passed": true' in text and "mine" in text and "ring-area" in text
    assert (root / "notebooks" / "mine.py").is_file() and (root / "modules" / "drafts" / "ring-area").is_dir()
    from recap.modules.manager import ModuleManager

    assert "ring-area" not in {m["name"] for m in ModuleManager(root).status()}  # (a person enables it)
