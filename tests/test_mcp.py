"""IRIS as an MCP server, used by a real MCP client over stdio (as Claude Desktop or Claude Code
would start it), and in-process."""

import json
import os
import sys
from pathlib import Path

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
            command=sys.executable, args=["-m", "iris", "mcp", str(root)], env=dict(os.environ)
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
            preview = await s.call_tool("show_image", {"image": one})
            skills = [r.uri for r in (await s.list_resources()).resources]
            options = _json(await s.call_tool("snapshot_options", {"image": one}))
            snap = await s.call_tool("snapshot", {"image": one, "channels": ["dapi"], "masks": ["nuclei"]})
            view = await s.read_resource("ui://iris/snapshot.html")
            nope = await s.call_tool("snapshot", {"image": one, "channels": ["gfp"]})
            return init, tools, overview, analyses, spots, bad, preview, skills, (options, snap, view, nope)

    init, tools, overview, analyses, loc, bad, preview, skills, snaps = anyio.run(go)
    # a snapshot: a PNG in the workspace's snapshots folder, the picture and where it is in the result,
    # and a view (an MCP App) for AI apps that draw it in the chat
    options, snap, view, nope = snaps
    assert [c["name"] for c in options["channels"]] == ["dapi", "icp8"] and options["size"] == [300, 200]
    assert [m["name"] for m in options["masks"]] == ["nuclei", "vrc", "marker"] and options["masks"][0]["there"]
    assert [c.type for c in snap.content] == ["image", "text"] and snap.content[0].mime_type == "image/png"
    (file,) = (root / "snapshots").glob("*.png")
    assert file.name.startswith("img1_dapi-nuclei_") and str(file) in snap.content[1].text
    assert "Shows channels: dapi; masks: nuclei." in snap.content[1].text
    assert tools["snapshot"].meta == {"ui": {"resourceUri": "ui://iris/snapshot.html"}}
    assert tools["show_image"].meta is None and tools["snapshot"].annotations.destructive_hint is False
    (page,) = view.contents
    assert page.mime_type == "text/html;profile=mcp-app" and "ui/notifications/tool-result" in page.text
    assert "ui/initialize" in page.text and "http" not in page.text.split("<body>")[1]  # (no network: self-contained)
    # the regions to check are drawn by the same view (every picture of an answer, in order)
    assert tools["submit_step"].meta == tools["regions_to_check"].meta == tools["snapshot"].meta
    # the view's script is valid JavaScript (a line break inside a "..." of it once stopped the whole view)
    script = page.text.split("<script>")[1].split("</script>")[0]
    for line in script.splitlines():
        assert line.count('"') % 2 == 0, line
    import shutil
    import subprocess

    if shutil.which("node"):
        js = root / "view.js"
        js.write_text(script, encoding="utf-8")
        assert subprocess.run(["node", "--check", str(js)], capture_output=True).returncode == 0
        js.unlink()
    assert nope.is_error and "No channel named gfp in this image. It has: dapi, icp8." in _text(nope)
    assert init.server_info.name == "iris" and "colocalization" in init.instructions
    assert {"workspace_overview", "run_analysis", "describe_analyses", "run_images", "change_settings"} <= set(tools)
    assert tools["list_images"].annotations.read_only_hint is True
    assert (
        tools["run_images"].annotations.destructive_hint is True
        and tools["change_settings"].annotations.read_only_hint is False
    )
    assert overview["images"] == 6 and overview["agent_work"] == {} and "quantify" in overview["modules"]
    assert {a["analysis"] for a in analyses} >= {"spots", "colocalization", "object_colocalization", "localization"}
    assert loc[0]["numbers"]["cells"] == 4 and "nc_ratio" in loc[0]["table"]["columns"]
    assert bad.is_error and "no image" in _text(bad)
    assert preview.content[0].type == "image"  # (a picture of the image, for the AI app to look at)
    assert any(str(u).startswith("iris://skills/quantify-") for u in skills)


def test_read_only_leaves_out_tools_that_change_things(synth_dir):
    from iris.mcp_server import build_server

    root = _workspace(synth_dir)
    names = {t.name for t in anyio.run(build_server(root, read_only=True).list_tools)}
    assert "run_images" not in names and "change_settings" not in names and "run_analysis" in names
    assert "list_notebooks" in names and "read_notebook" in names and "list_drafts" in names
    assert not names & {"write_notebook", "create_module_draft", "write_draft_file", "test_draft", "edit_module"}


def test_pictures_are_given_and_workspaces_can_be_opened(synth_dir, tmp_path):
    from iris.mcp_server import build_server

    root = _workspace(synth_dir)
    server = build_server(None)

    async def call(name, args):
        try:
            return await server.call_tool(name, args)
        except Exception as e:  # (in-process, a tool's error is raised; a client gets it as the result)
            return e

    async def go():
        no_ws = await call("workspace_overview", {})
        opened = await call("open_workspace", {"folder": str(root)})
        pic = await call("show_image", {"image": img(root, "img1.tif").name, "max_size": 128})
        not_ws = await call("open_workspace", {"folder": str(tmp_path / "nothing")})
        return no_ws, opened, pic, not_ws

    no_ws, opened, pic, not_ws = anyio.run(go)
    blob = json.dumps([c.model_dump() if hasattr(c, "model_dump") else str(c) for c in pic], default=str)
    # (the folder comes back inside JSON, where Windows' backslashes are escaped: compare its name)
    assert "open_workspace" in str(no_ws) and root.name in str(opened)
    assert "image/jpeg" in blob  # (what an assistant looks at is a JPEG: smaller, so faster)
    assert "not an IRIS workspace" in str(not_ws)


def test_config_prints_what_clients_need(synth_dir):
    root = _workspace(synth_dir)
    res = run_cli("mcp", root, "--config", "--read-only")
    assert res.exit_code == 0 and '"mcp"' in res.output and "--read-only" in res.output
    assert "claude mcp add IRIS --" in res.output and '"type": "stdio"' in res.output
    assert run_cli("mcp", synth_dir / "data", "--config").exit_code == 1  # (not a workspace)


def test_an_ai_app_writes_a_notebook_and_a_module_draft(synth_dir):
    """Through MCP an AI app writes notebooks (checked before saving) and module drafts, which stay
    drafts until a person enables them."""
    from iris import notebook
    from iris.mcp_server import build_server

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
    # (the answer's JSON is written with or without spaces, by the mcp package's version)
    assert '"passed":true' in text.replace(" ", "") and "mine" in text and "ring-area" in text
    assert (root / "notebooks" / "mine.py").is_file() and (root / "modules" / "drafts" / "ring-area").is_dir()
    from iris.modules.manager import ModuleManager

    assert "ring-area" not in {m["name"] for m in ModuleManager(root).status()}  # (a person enables it)


def test_iris_connects_itself_to_claude_desktop_and_opencode(synth_dir, tmp_path, monkeypatch):
    """`iris mcp --connect APP` writes IRIS's server into the app's own settings and keeps the rest."""
    from iris import mcp_server

    root = _workspace(synth_dir)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(mcp_server.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(mcp_server, "_system", lambda: "linux")  # (where the files are: the same test everywhere)
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: None)  # (no OpenCode installed: v2)
    (claude,) = mcp_server.client_files("claude-desktop")
    assert claude == tmp_path / "cfg" / "Claude" / "claude_desktop_config.json"
    claude.parent.mkdir(parents=True)
    claude.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}), encoding="utf-8")
    res = run_cli("mcp", root, "--connect", "claude-desktop", "--how", "settings", "--read-only")
    assert res.exit_code == 0 and str(claude) in res.output and "Start Claude Desktop again" in res.output
    data = json.loads(claude.read_text(encoding="utf-8"))
    entry = data["mcpServers"]["iris"]
    assert data["theme"] == "dark" and data["mcpServers"]["other"] == {"command": "x"}  # (the rest is kept)
    assert entry["args"][-3:] == ["mcp", str(root.resolve()), "--read-only"] and entry["command"]
    assert json.loads((claude.parent / (claude.name + ".before-iris")).read_text())["theme"] == "dark"
    assert mcp_server.connected("claude-desktop")[0][0] == claude
    # OpenCode: a new file in the current (v2) shape; an existing v1 file keeps its shape
    assert run_cli("mcp", "--connect", "opencode").exit_code == 0
    (oc,) = mcp_server.client_files("opencode")
    data = json.loads(oc.read_text(encoding="utf-8"))
    assert data["$schema"] == "https://opencode.ai/config.json"
    assert data["mcp"]["servers"]["iris"]["type"] == "local" and data["mcp"]["servers"]["iris"]["command"][-1] == "mcp"
    # OpenCode 2 (its desktop app too): IRIS's tools on the model's own list, and IRIS's skills folder
    assert data["mcp"]["servers"]["iris"]["codemode"] is False
    (skills_dir,) = data["skills"]
    assert (Path(skills_dir) / "make-masks" / "SKILL.md").is_file()
    data["skills"].insert(0, "~/mine")
    oc.write_text(json.dumps(data), encoding="utf-8")
    assert run_cli("mcp", "--connect", "opencode").exit_code == 0  # (again: not listed twice, theirs kept)
    assert json.loads(oc.read_text(encoding="utf-8"))["skills"] == ["~/mine", skills_dir]
    assert run_cli("mcp", "--disconnect", "opencode").exit_code == 0
    data = json.loads(oc.read_text(encoding="utf-8"))
    assert data["skills"] == ["~/mine"] and "iris" not in data["mcp"]["servers"]
    # a file with commas before closing brackets (as OpenCode's own examples) is read; nothing is lost
    oc.write_text('{\n  "model": "m,}",\n  "mcp": {"servers": {"jira": {"type": "remote", "url": "u",},},},\n}\n')
    assert run_cli("mcp", "--connect", "opencode").exit_code == 0
    data = json.loads(oc.read_text(encoding="utf-8"))
    assert data["model"] == "m,}" and data["mcp"]["servers"]["jira"]["url"] == "u" and "iris" in data["mcp"]["servers"]
    # pictures in OpenCode's chat: on as it comes, off when the person says so; IRIS takes out only what it put in
    assert data["experimental"] == {"mcp_apps": True}
    res = run_cli("mcp", "--connect", "opencode", "--no-pictures-in-chat")
    assert "experimental" not in json.loads(oc.read_text(encoding="utf-8")) and "does not show a picture" in res.output
    assert run_cli("mcp", "--connect", "opencode").exit_code == 0  # (the choice is kept)
    assert "experimental" not in json.loads(oc.read_text(encoding="utf-8"))
    monkeypatch.setattr(mcp_server, "opencode_version", lambda: (2, 4))  # (older than 2.5: it has no such setting)
    assert run_cli("mcp", "--connect", "opencode", "--pictures-in-chat").exit_code == 0
    assert "experimental" not in json.loads(oc.read_text(encoding="utf-8"))
    monkeypatch.setattr(mcp_server, "opencode_version", lambda: (2, 5))
    res = run_cli("mcp", "--connect", "opencode")
    data = json.loads(oc.read_text(encoding="utf-8"))
    assert data["experimental"] == {"mcp_apps": True} and "pictures are drawn in the chat" in res.output
    assert '"mcp_apps": true' in run_cli("mcp", root, "--config").output
    assert run_cli("mcp", "--connect", "opencode").exit_code == 0  # (the choice is kept)
    assert json.loads(oc.read_text(encoding="utf-8"))["experimental"] == {"mcp_apps": True}
    assert run_cli("mcp", "--connect", "opencode", "--no-pictures-in-chat").exit_code == 0
    assert "experimental" not in json.loads(oc.read_text(encoding="utf-8"))
    data = json.loads(oc.read_text(encoding="utf-8")) | {"experimental": {"mcp_apps": True, "other": 1}}
    oc.write_text(json.dumps(data), encoding="utf-8")  # (their own setting: IRIS leaves it, on or off)
    assert run_cli("mcp", "--connect", "opencode", "--pictures-in-chat").exit_code == 0
    assert run_cli("mcp", "--disconnect", "opencode").exit_code == 0
    assert json.loads(oc.read_text(encoding="utf-8"))["experimental"] == {"mcp_apps": True, "other": 1}
    assert run_cli("mcp", "--connect", "opencode", "--no-pictures-in-chat").exit_code == 0
    assert run_cli("mcp", "--disconnect", "opencode").exit_code == 0
    oc.write_text(json.dumps({"mcp": {"jira": {"type": "remote", "url": "https://x"}}, "model": "m"}), encoding="utf-8")
    assert run_cli("mcp", root, "--connect", "opencode").exit_code == 0
    data = json.loads(oc.read_text(encoding="utf-8"))
    assert data["mcp"]["iris"] == {"type": "local", "command": data["mcp"]["iris"]["command"], "enabled": True}
    assert data["mcp"]["jira"]["url"] == "https://x" and data["model"] == "m" and "servers" not in data["mcp"]
    assert "skills" not in data and "codemode" not in data["mcp"]["iris"]  # (OpenCode 1 knows neither)
    assert data["mcp"]["iris"]["command"][-2:] == ["mcp", str(root.resolve())]
    # the server it wrote starts and answers (what the app will do)
    cmd = data["mcp"]["iris"]["command"]
    from helpers import mcp_tool_names

    args = ["-m", "iris", *cmd[cmd.index("mcp") :]]  # (this Python as the launcher, not pixi run)
    names = mcp_tool_names(sys.executable, args)
    assert "workspace_overview" in names and "run_images" in names
    # taken out again; a file with comments is left alone, with what to paste instead
    res = run_cli("mcp", "--disconnect", "opencode")
    assert res.exit_code == 0 and "iris" not in json.loads(oc.read_text(encoding="utf-8"))["mcp"]
    assert "did not have IRIS" in run_cli("mcp", "--disconnect", "opencode").output
    assert "Settings > Extensions > IRIS" in run_cli("mcp", "--disconnect", "claude-desktop").output
    oc.write_text('{\n  // my servers\n  "mcp": {}\n}\n', encoding="utf-8")
    res = run_cli("mcp", "--connect", "opencode")
    assert res.exit_code == 1 and "leaves it alone" in res.output and "// my servers" in oc.read_text(encoding="utf-8")
    assert run_cli("mcp", "--connect", "vscode").exit_code == 1 and run_cli("mcp", "--connect", "nope").exit_code == 1
    out = run_cli("mcp", root, "--config").output
    assert "Claude Desktop" in out and "OpenCode" in out and "opencode mcp add iris --global --" in out
    assert "iris mcp --connect claude-desktop | copilot" in out and "Copilot Global" in out
    assert "claude mcp add IRIS --" in out and '"type": "stdio"' in out


def test_claude_desktop_from_the_store_keeps_its_settings_elsewhere_on_windows(tmp_path, monkeypatch):
    from iris import mcp_server

    monkeypatch.setattr(mcp_server.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(mcp_server, "_system", lambda: "windows")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    plain = tmp_path / "Roaming" / "Claude" / "claude_desktop_config.json"
    assert mcp_server.client_files("claude-desktop") == [plain]
    packaged = tmp_path / "Local" / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude"
    packaged.mkdir(parents=True)
    assert mcp_server.client_files("claude-desktop") == [packaged / plain.name]
    plain.parent.mkdir(parents=True)  # both exist: both are written, the one the app reads first
    assert mcp_server.client_files("claude-desktop") == [packaged / plain.name, plain]


def test_a_packaged_claude_desktop_that_has_no_settings_folder_yet_gets_one(tmp_path, monkeypatch):
    # Store, WinGet or claude-setup.exe: the app reads Packages/Claude_*/LocalCache/Roaming/Claude, and
    # that folder and the file may not exist yet. IRIS writes there, not only in AppData/Roaming.
    from iris import mcp_server

    monkeypatch.setattr(mcp_server.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(mcp_server, "_system", lambda: "windows")
    monkeypatch.setattr(mcp_server, "claude_desktop_running", lambda: False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert not mcp_server.claude_desktop_found()
    package = tmp_path / "Local" / "Packages" / "Claude_pzs8sxrjxfjjc"
    package.mkdir(parents=True)
    file = package / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json"
    assert mcp_server.client_files("claude-desktop") == [file] and not file.parent.exists()
    assert mcp_server.claude_desktop_found() and mcp_server.claude_desktop_active() == file
    done = mcp_server.setup("claude-desktop")
    assert done.files == [file] and "iris" in json.loads(file.read_text(encoding="utf-8"))["mcpServers"]
    # an older install's folder in AppData/Roaming beside it: both are written, the package's too
    plain = tmp_path / "Roaming" / "Claude" / "claude_desktop_config.json"
    plain.parent.mkdir(parents=True)
    file.unlink()
    assert mcp_server.setup("claude-desktop").files == [file, plain] and file.is_file() and plain.is_file()
    # an installed IRIS starts through IRIS's stable launcher (a .cmd in its settings folder, which
    # names the installed version's iris.bat): an AI app can only run that through cmd.exe
    from iris import desktop
    from iris.usersettings import settings_path

    launcher = tmp_path / "5.17.0" / "iris.bat"
    launcher.parent.mkdir()
    launcher.write_text("", encoding="utf-8")
    monkeypatch.setenv("IRIS_LAUNCHER", str(launcher))
    monkeypatch.setattr(desktop, "_windows", lambda: True)
    assert len(mcp_server.connect("claude-desktop")) == 2
    entry = json.loads(plain.read_text(encoding="utf-8"))["mcpServers"]["iris"]
    stable = settings_path().parent / "iris.cmd"
    assert entry == {"command": "cmd.exe", "args": ["/c", str(stable), "mcp"]}
    assert f'"{launcher}" %*' in stable.read_text(encoding="utf-8")
    # the next version's installer rewrites that script: the AI app's entry stays as it is
    newer = tmp_path / "5.18.0" / "iris.bat"
    newer.parent.mkdir()
    newer.write_text("", encoding="utf-8")
    monkeypatch.setenv("IRIS_LAUNCHER", str(newer))
    assert desktop.stable_launcher() == stable and f'"{newer}" %*' in stable.read_text(encoding="utf-8")
    assert mcp_server.client_config(None) == entry


def test_claude_desktop_gets_iris_as_an_extension_it_installs_itself(synth_dir, tmp_path, monkeypatch):
    """The older way: one file (.mcpb) that Claude Desktop opens with an Install button. Its
    settings there (the workspace, only look) reach IRIS as an argument and an environment variable."""
    import zipfile

    from iris import __version__, mcp_server

    root = _workspace(synth_dir)
    opened = []
    monkeypatch.setattr(mcp_server, "open_file", lambda path: opened.append(path) or True)
    monkeypatch.setattr(mcp_server.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    res = run_cli("mcp", root, "--connect", "claude-desktop", "--how", "extension")
    assert res.exit_code == 0 and "press Install there" in res.output
    (path,) = opened
    assert path.name == "iris-for-claude-desktop.mcpb" and not list(
        (tmp_path / "cfg").rglob("claude_desktop_config.json")
    )
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        m = json.loads(z.read("manifest.json"))
        script = z.read(m["server"]["entry_point"]).decode()
        assert z.read("icon.png")[:4] == b"\x89PNG"
    assert {"manifest.json", "icon.png", m["server"]["entry_point"]} == names
    assert m["manifest_version"] == "0.3" and m["name"] == "iris" and m["version"] == __version__
    assert m["author"]["name"] and m["description"] and m["server"]["type"] == "binary"
    cfg = m["server"]["mcp_config"]
    assert cfg["args"][-2:] == ["mcp", "${user_config.workspace}"] and "${__dirname}" not in json.dumps(cfg)
    assert cfg["env"] == {"IRIS_MCP_READ_ONLY": "${user_config.read_only}"}
    assert m["user_config"]["workspace"] == {
        "type": "directory", "title": "Workspace", "required": False, "default": str(root.resolve()),
        "description": m["user_config"]["workspace"]["description"],
    }  # fmt: skip
    assert m["user_config"]["read_only"]["type"] == "boolean" and m["user_config"]["read_only"]["default"] is False
    assert cfg["command"] in script and "mcp" in script
    # what Claude Desktop then starts: the command with the settings filled in. An empty workspace
    # setting is no workspace; "true" for only look leaves out the changing tools.
    from helpers import mcp_tool_names

    def tools(workspace: str, only_look: str) -> list[str]:
        args = [a.replace("${user_config.workspace}", workspace) for a in cfg["args"]]
        args = ["-m", "iris", *args[args.index("mcp") :]]  # (this Python as the launcher, not pixi run)
        return mcp_tool_names(sys.executable, args, {**os.environ, "IRIS_MCP_READ_ONLY": only_look})

    full = tools(str(root), "false")
    assert "run_images" in full and "workspace_overview" in full
    looking = tools("", "true")
    assert "run_images" not in looking and "open_workspace" in looking
    # Claude Desktop passes a setting nobody filled in as the placeholder itself: no workspace, not a folder
    unfilled = tools("${user_config.workspace}", "${user_config.read_only}")
    assert "run_images" in unfilled and "open_workspace" in unfilled
    # nothing opens the file: said, with what to do, and the settings-file way named
    monkeypatch.setattr(mcp_server, "open_file", lambda path: False)
    res = run_cli("mcp", "--connect", "claude-desktop", "--how", "extension")
    assert (
        res.exit_code == 1
        and "Nothing on this computer opens" in res.output
        and "--connect claude-desktop" in res.output
    )
    assert run_cli("mcp", "--connect", "claude-desktop", "--how", "magic").exit_code == 1


def test_claude_gets_iris_as_a_plugin_file_the_person_uploads(synth_dir, tmp_path, monkeypatch):
    """The way for Claude: IRIS saves one file (iris.plugin, in Downloads) and the person uploads it in
    Claude. It holds IRIS's server (started through the stable launcher) and IRIS's skills."""
    import zipfile

    from iris import __version__, mcp_server
    from iris.ai import launch
    from iris.usersettings import settings_path

    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setattr(mcp_server.Path, "home", lambda: home)
    res = run_cli("mcp", "--plugin")
    path = home / "Downloads" / "iris.plugin"
    assert res.exit_code == 0 and str(path) in res.output and "Upload plugin" in res.output
    assert launch.is_added("claude-desktop")
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        manifest = json.loads(z.read(".claude-plugin/plugin.json"))
        servers = json.loads(z.read(".mcp.json"))
        skill = z.read("skills/iris-basics/SKILL.md").decode()
    assert manifest == {
        "name": "iris", "version": __version__, "description": manifest["description"],
        "author": {"name": "Shane Buckley"},
    }  # fmt: skip
    assert {"README.md", "skills/write-a-module/SKILL.md", "skills/write-a-notebook/SKILL.md"} <= names
    assert not any(n.startswith("bin/") for n in names)  # (Claude refuses a plugin with a bin/ folder)
    assert skill.startswith("---\nname: iris-basics\n")
    entry = servers["mcpServers"]["iris"]
    if os.name == "nt":  # (a .cmd, which an AI app can only start through cmd.exe)
        stable = settings_path().parent / "iris.cmd"
        assert entry == {"command": "cmd.exe", "args": ["/c", str(stable), "mcp"]} and stable.is_file()
    else:
        stable = settings_path().parent / "iris"
        assert entry == {"command": str(stable), "args": ["mcp"]} and os.access(stable, os.X_OK)
    # what Claude then starts: the stable launcher, which starts this IRIS
    from helpers import mcp_tool_names

    assert "workspace_overview" in mcp_tool_names(entry["command"], entry["args"], dict(os.environ))
    # "default" is the plugin too; --to names the file or folder; only look leaves out the changing tools
    assert run_cli("mcp", "--connect", "default", "--to", tmp_path, "--read-only").exit_code == 0
    with zipfile.ZipFile(tmp_path / "iris.plugin") as z:
        assert json.loads(z.read(".mcp.json"))["mcpServers"]["iris"]["args"][-2:] == ["mcp", "--read-only"]


def test_without_a_workspace_iris_serves_the_folder_it_starts_in_or_the_one_open_in_the_app(
    synth_dir, tmp_path_factory, monkeypatch
):
    """An assistant app adds IRIS once, with no workspace: a terminal assistant starts it in the
    project's folder; Claude Desktop gets the workspace open in IRIS's app, and follows it."""
    import shutil

    from iris.mcp_server import Session
    from iris.usersettings import load_settings, save_settings

    root = _workspace(synth_dir)
    other = tmp_path_factory.mktemp("second") / "other"
    shutil.copytree(root, other)
    monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))  # (no workspace here, none open in the app)
    s = Session(None)
    assert s.follow and s.root is None
    with pytest.raises(Exception, match="open one in IRIS's app"):
        _ = s.deps

    def app_opens(folder):
        d = load_settings()
        d["recent_workspaces"] = [str(folder)] + [p for p in d.get("recent_workspaces", []) if p != str(folder)]
        save_settings(d)

    app_opens(root)
    assert s.deps.ws.root == root.resolve()  # the workspace open in the app
    app_opens(other)
    assert s.deps.ws.root == other.resolve()  # ... and the next one the person opens there
    s.follow = False  # (what open_workspace does: the person asked for one, stay on it)
    app_opens(root)
    assert s.deps.ws.root == other.resolve()
    monkeypatch.chdir(root)  # started in a workspace's folder (OpenCode, Claude Code): that one, fixed
    t = Session(None)
    assert not t.follow and t.root == root.resolve()
    assert run_cli("ai", "assistant").output.splitlines()[0].startswith(" * claude-desktop")
    out = run_cli("ai", "assistant", "opencode").output
    assert " * opencode" in out and "(IRIS not added yet)" in out
    assert run_cli("ai", "assistant", "nope").exit_code == 1


def test_ai_apps_reach_marimo_through_iris(synth_dir):
    """Claude Desktop and OpenCode are connected to IRIS; IRIS passes marimo's own tools on (the
    notebooks open now: cells, outputs, errors), so nothing more is set up in the AI app."""
    pytest.importorskip("marimo")
    from iris import notebook
    from iris.mcp_server import CHANGING, build_server

    _workspace(synth_dir)
    server = build_server(synth_dir)

    async def go():
        tools = {t.name for t in await server.list_tools()}
        assert {"notebook_live_tools", "notebook_live_call", "data_dictionary", "write_notebook"} <= tools
        listed = _json(await server.call_tool("notebook_live_tools", {}))
        names = {t["name"] for t in listed["tools"]}
        assert "get_active_notebooks" in names and listed["open"].startswith("http://127.0.0.1:")
        assert "access_token=" in listed["open"] and "Nobody has a notebook open" in listed["note"]
        active = _text(await server.call_tool("notebook_live_call", {"tool": "get_active_notebooks",
                                                                  "arguments": {"args": {}}}))  # fmt: skip
        again = _json(await server.call_tool("notebook_live_tools", {}))
        return active, again

    try:
        active, again = anyio.run(go)
        assert "notebook" in active.lower() and again["note"] == ""  # (the same server, found again)
        live = notebook.live_server(synth_dir, start=False)
        assert live["mcp"].endswith("/mcp/server") and (synth_dir / "iris-data" / notebook.LIVE_FILE).is_file()
        assert not {"notebook_live_tools", "notebook_live_call"} & CHANGING  # (they only look: also when read-only)
    finally:
        notebook.stop_all()
    with pytest.raises(Exception, match="No notebook is open for editing"):
        notebook.live_server(synth_dir, start=False)


def test_setup_finds_the_settings_file_keeps_a_copy_and_takes_old_iris_entries_out(tmp_path, monkeypatch):
    """`iris mcp --connect claude-desktop` (and AI setup's button): the settings file of the Claude
    Desktop in use is found, a dated copy is kept beside it, every old entry of IRIS's goes (by name
    or by what it starts), the current one is written, and the steps that follow are said. A file that
    is not plain JSON is left alone. GitHub Copilot gets its own file, and VS Code's older one is cleaned."""
    import os
    import time

    from iris import mcp_server
    from iris.errors import IrisError

    home = tmp_path / "home"
    monkeypatch.setattr(mcp_server.Path, "home", lambda: home)
    monkeypatch.setattr(mcp_server, "_system", lambda: "windows")
    monkeypatch.setattr(mcp_server, "claude_desktop_running", lambda: True)
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.delenv("COPILOT_HOME", raising=False)
    plain = home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    store = home / "AppData/Local/Packages/Claude_pzs8sxrjxfjjc/LocalCache/Roaming/Claude/claude_desktop_config.json"
    # no Claude Desktop: said, nothing written
    with pytest.raises(IrisError, match="start it once"):
        mcp_server.setup("claude-desktop")
    assert not plain.exists() and mcp_server.claude_desktop_active() is None
    # two installs' folders: both are written; the one last used is named as the one in use
    for f in (plain, store):
        f.parent.mkdir(parents=True)
    past = time.time() - 86400
    os.utime(plain.parent, (past, past))
    (store.parent / "config.json").write_text("{}", encoding="utf-8")
    assert mcp_server.claude_desktop_active() == store
    old = {
        "preferences": {"sidebarMode": "chat"},
        "mcpServers": {
            "iris": {"command": "C:\\iris\\5.14.0\\iris.bat", "args": ["mcp"]},
            "iris-5.16": {
                "command": "cmd.exe",
                "args": ["/c", "C:\\Users\\t\\iris\\5.16.0\\iris.bat", "mcp", "D:\\ws"],
            },
            "nuclei": {"command": "C:/py/python.exe", "args": ["-m", "iris", "mcp", "--read-only"]},
            "irisscan": {"command": "irisscan.exe", "args": ["mcp"]},
            "iris-db": {"command": "npx", "args": ["-y", "iris-db-server"]},  # (another program's: kept)
            "files": {"command": "npx", "args": ["-y", "server-filesystem", "C:/iris/mcp"]},
        },
    }
    store.write_text(json.dumps(old), encoding="utf-8")
    done = mcp_server.setup("claude-desktop", None, read_only=True)
    assert done.files == [store, plain] and done.active == store and done.changed == {store: True, plain: True}
    data = json.loads(store.read_text(encoding="utf-8"))
    assert (
        set(data["mcpServers"]) == {"iris", "irisscan", "iris-db", "files"}
        and data["preferences"] == old["preferences"]
    )
    assert data["mcpServers"]["iris"] == mcp_server.client_config(None, True)
    assert data["mcpServers"]["iris"]["args"][-2:] == ["mcp", "--read-only"]
    assert sorted(done.removed[store]) == ["iris-5.16", "nuclei"] and done.removed[plain] == []
    backup = done.backups[store]
    assert backup.name.startswith("claude_desktop_config.iris-backup-") and json.loads(backup.read_text()) == old
    assert json.loads((store.parent / (store.name + ".before-iris")).read_text()) == old
    assert done.backups[plain] is None  # (there was no file to copy)
    text = done.text()
    assert "(the Claude Desktop in use)" in text and "old IRIS entries taken out: " in text and str(backup) in text
    assert "1. Claude Desktop is running now. Quit Claude Desktop completely: right-click" in text
    assert "2. Start Claude Desktop again." in text and "mcp-server-iris.log" in text and "<ol><li>" in done.html()
    # again: nothing to change, no new copy
    again = mcp_server.setup("claude-desktop", None, read_only=True)
    assert again.changed == {store: False, plain: False} and "already right" in again.text()
    assert len(list(store.parent.glob("*.iris-backup-*.json"))) == 1
    # each change keeps a dated copy; only the newest few stay (the first, .before-iris, always)
    for i in range(mcp_server.BACKUPS_KEPT + 3):
        mcp_server.setup("claude-desktop", None, read_only=i % 2 == 0)
    assert len(list(store.parent.glob("*.iris-backup-*.json"))) == mcp_server.BACKUPS_KEPT
    assert json.loads((store.parent / (store.name + ".before-iris")).read_text()) == old
    # a file that is not plain JSON is left exactly as it is
    plain.write_text('{"mcpServers": {  // mine\n}}', encoding="utf-8")
    with pytest.raises(IrisError, match="not plain JSON"):
        mcp_server.setup("claude-desktop")
    assert "// mine" in plain.read_text(encoding="utf-8")
    plain.unlink()
    # IRIS's older extension inside Claude Desktop is pointed out
    (store.parent / "Claude Extensions" / "local.mcpb.shane-buckley.iris").mkdir(parents=True)
    assert any("older extension" in n for n in mcp_server.setup("claude-desktop").notes)
    # out again: every entry of IRIS's
    assert mcp_server.disconnect("claude-desktop") == [store, plain]
    assert set(json.loads(store.read_text())["mcpServers"]) == {"irisscan", "iris-db", "files"}
    # GitHub Copilot: its own file; VS Code's older per-user file loses its IRIS entry (with a copy)
    profile = home / "AppData" / "Roaming" / "Code" / "User" / "mcp.json"
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps({"servers": {"iris": {"type": "stdio", "command": "x"}, "gh": {"url": "u"}}}))
    res = run_cli("mcp", "--connect", "copilot")
    file = home / ".copilot" / "mcp-config.json"
    assert res.exit_code == 0 and str(file) in res.output and "Developer: Reload Window" in res.output
    entry = json.loads(file.read_text(encoding="utf-8"))["mcpServers"]["iris"]
    assert entry == {"type": "stdio", **mcp_server.client_config(None), "tools": ["*"]}
    assert json.loads(profile.read_text()) == {"servers": {"gh": {"url": "u"}}} and str(profile) in res.output
    assert mcp_server.connected("copilot")[0][0] == file and "copilot" in mcp_server.CONNECT
    assert "Copilot Global" in mcp_server.client_text("copilot", None)


def test_the_assistant_reads_skills_with_a_tool_and_is_offered_ready_requests(synth_dir, tmp_path):
    """An AI app's model cannot open a server's resources by itself: the skills are a tool too
    (read_skill). And the requests of the app's Ask the assistant menu are prompts of the server,
    each with its skill's text, so the assistant starts with the way through the task."""
    import zipfile

    from iris import mcp_server
    from iris.ai import prompts

    root = _workspace(synth_dir)
    server = mcp_server.build_server(root)

    async def go():
        listed = await server.call_tool("read_skill", {})
        one = await server.call_tool("read_skill", {"name": "make-masks"})
        try:
            await server.call_tool("read_skill", {"name": "nope"})
            bad = ""
        except Exception as e:  # noqa: BLE001 (in-process a tool's error is raised)
            bad = str(e)
        found = {p.name: p for p in await server.list_prompts()}
        analysis = await server.get_prompt("analysis", {"what": "counts ICP8+ nuclei near the edge."})
        masks = await server.get_prompt("masks", {"image": "img1.tif"})
        return listed, one, bad, found, analysis, masks

    listed, one, bad, found, analysis, masks = anyio.run(go)
    listed, one = _text(listed), _text(one)
    assert "- make-masks: " in listed and "- write-a-module: " in listed and "- quantify-" in listed
    assert one.startswith("---\nname: make-masks") and "start_mask_work" in one
    assert "No skill named nope. There are: hsv1-nuclei-check-a-count" in bad and "make-masks" in bad
    assert "read_skill" in mcp_server.INSTRUCTIONS and "never guesses which stain" in mcp_server.INSTRUCTIONS
    assert list(found) == [p.key for p in prompts.PROMPTS] and found["analysis"].title == "An analysis that..."
    text = analysis.messages[0].content.text
    assert text.startswith("Use IRIS to give me an analysis that counts ICP8+ nuclei near the edge, in the workspace")
    assert "--- IRIS's skill write-a-module (follow it) ---" in text and "create_module_draft" in text
    assert "make the masks of the image img1.tif" in masks.messages[0].content.text
    assert "IRIS's skill make-masks" in masks.messages[0].content.text
    # the same skills as files to upload in Claude, where a plugin cannot be
    files = mcp_server.write_skills(tmp_path / "skills")
    names = ["iris-basics", "make-masks", "write-a-module", "write-a-notebook"]
    assert [f.name for f in files] == [f"{n}.skill" for n in names]
    assert zipfile.ZipFile(files[0]).namelist() == ["iris-basics/SKILL.md"]
    r = run_cli("mcp", "--skills", "--to", str(tmp_path / "again"))
    assert r.exit_code == 0 and "make-masks.skill" in r.output and (tmp_path / "again" / "iris-basics.skill").is_file()


def test_ready_requests_in_words():
    from types import SimpleNamespace

    from iris.ai import prompts
    from iris.errors import IrisError

    ws = SimpleNamespace(root="/data/day79")
    text = prompts.text("module", ws, None, "  segments nuclei   with a watershed. ")
    assert text.startswith("Use IRIS to add a module that segments nuclei with a watershed, in the workspace day79.")
    assert "on one image" in prompts.text("analysis", ws, None, "x")
    with pytest.raises(IrisError, match="What should the analysis measure"):
        prompts.text("analysis", ws, None, " ")
    with pytest.raises(IrisError, match="Open an image first"):
        prompts.text("explain", ws, None)
    with pytest.raises(IrisError, match="No request named dance"):
        prompts.text("dance", ws, None)
    assert all(p.button.endswith("...") == bool(p.ask) for p in prompts.PROMPTS)  # (... means: you type the rest)
    assert all(
        not p.skill or f"skill {p.skill}" in p.template or p.key in ("masks", "explain") for p in prompts.PROMPTS
    )


def test_general_science_skills_come_with_iris_and_the_rest_on_request(synth_dir, tmp_path, monkeypatch):
    """17 skills of Scientific Agent Skills (K-Dense, MIT) are inside IRIS: statistics, plots,
    experimental design, image analysis, writing. An assistant reads them through read_skill, as
    science-NAME. The whole collection is fetched on request into IRIS's settings folder."""
    import zipfile

    from iris import mcp_server
    from iris.ai import launch, science
    from iris.errors import IrisError

    own = science.bundled()
    assert len(own) == 17 and {"statistical-analysis", "experimental-design", "scientific-visualization",
                               "scientific-writing", "cellprofiler", "statsmodels"} <= set(own)  # fmt: skip
    assert "MIT License" in (science.BUNDLED / "LICENSE.md").read_text(encoding="utf-8")
    assert science.COMMIT[:12] in (science.BUNDLED / "NOTICE.md").read_text(encoding="utf-8")
    assert not science.is_fetched() and science.fetched_dir() == tmp_path / "user-settings" / "science-skills"
    server = mcp_server.build_server(_workspace(synth_dir))

    async def call(args):
        try:
            return _text(await server.call_tool("read_skill", args))
        except Exception as e:  # noqa: BLE001 (in-process a tool's error is raised)
            return f"ERROR {e}"

    async def go():
        return [await call(a) for a in (
            {}, {"name": "science-statistical-analysis"},
            {"name": "science-statistical-analysis", "file": "references/test_selection_guide.md"},
            {"name": "science-statsmodels", "file": "../../launch.py"}, {"name": "science-astrology"},
        )]  # fmt: skip

    listed, skill, ref, outside, missing = anyio.run(go)
    assert listed.startswith("IRIS's skills") and "- make-masks: " in listed and "General science skills" in listed
    assert "- science-statistical-analysis: " in listed and "K-Dense" in listed and len(listed) < 6000
    assert skill.startswith("---\nname: statistical-analysis") and len(ref) > 500 and not ref.startswith("ERROR")
    assert "has no file" in outside and "No science skill named science-astrology" in missing
    # the rest, on request: fetched from the collection's archive (here: one made for the test)
    archive = tmp_path / "collection.zip"
    with zipfile.ZipFile(archive, "w") as z:
        top = f"scientific-agent-skills-{science.COMMIT}"
        z.writestr(f"{top}/LICENSE.md", "MIT License")
        z.writestr(f"{top}/README.md", "not a skill")
        z.writestr(f"{top}/skills/qutip/SKILL.md", "---\nname: qutip\ndescription: Quantum physics.\n---\n# QuTiP\n")
        z.writestr(f"{top}/skills/qutip/references/a.md", "more")
        z.writestr(f"{top}/skills/statsmodels/SKILL.md", "---\nname: statsmodels\ndescription: Newer.\n---\n")
        z.writestr(f"{top}/../outside.txt", "no")
    asked = []
    got = science.fetch(lambda url, file: asked.append(url) or file.write_bytes(archive.read_bytes()))
    assert asked == [science.URL] and got["skills"] == 2 and science.is_fetched()
    assert (
        not (science.fetched_dir().parent / "outside.txt").exists()
        and not (science.fetched_dir() / "README.md").exists()
    )
    assert len(science.folders()) == 18 and science.read("science-qutip").endswith("# QuTiP\n")
    assert "Newer." in science.read("science-statsmodels")  # (a fetched skill takes the place of IRIS's copy)
    assert "and 1 more (read one to see what it is for): science-qutip" in science.listing()
    assert "and 1 more you downloaded" in launch.science_skills_state()
    r = run_cli("ai", "science-skills")
    assert r.exit_code == 0 and "18 science skills (17 come with IRIS, 1 more downloaded" in r.output
    assert "Removed the downloaded collection." in run_cli("ai", "science-skills", "--remove").output
    assert not science.is_fetched() and len(science.folders()) == 17

    def no_network(url, file):
        raise OSError("no route to host")

    with pytest.raises(IrisError, match="could not be fetched .*no route to host.*17 go on working"):
        science.fetch(no_network)
    assert not science.is_fetched() and not science.fetched_dir().with_name("science-skills.iris-tmp").exists()
    # with IRIS's skills as files for Claude: the science ones in a folder of their own
    files = mcp_server.write_skills(tmp_path / "out")
    assert len(files) == 4 and len(list((tmp_path / "out" / "science").glob("*.skill"))) == 17
    names = zipfile.ZipFile(tmp_path / "out" / "science" / "statistical-analysis.skill").namelist()
    assert "statistical-analysis/SKILL.md" in names and all(n.startswith("statistical-analysis/") for n in names)


def test_an_assistant_opens_a_notebook_as_iris_does(synth_dir, monkeypatch):
    """open_notebook: the workspace's notebook server and a window of its own, as the app opens a
    report: report mode (the code hidden) unless the person asked for the code."""
    from iris import mcp_server, notebook
    from iris.ai import tools
    from iris.errors import IrisError
    from iris.workspace import Workspace

    root = _workspace(synth_dir)
    ws = Workspace(root)
    calls = []

    def serve(r, name=None, edit=False, quiet=False):
        calls.append(("serve", name, edit, quiet))
        return f"http://127.0.0.1:1/?access_token=t&file={name}.py"

    monkeypatch.setattr(notebook, "serve", serve)
    monkeypatch.setattr(notebook, "show", lambda url, quiet=False: calls.append(("show", url, quiet)) or True)
    ctx = mcp_server._Ctx(type("D", (), {"ws": ws})())
    out = tools.open_notebook(ctx, "analysis")
    assert calls == [("serve", "analysis", False, True), ("show", calls[1][1], True)]
    assert out["mode"].startswith("report") and "code hidden" in out["mode"] and "window of its own" in out["opened_in"]
    calls.clear()
    out = tools.open_notebook(ctx, module="hsv1-nuclei", analysis="infection_summary")  # (an image's report)
    assert calls[0] == ("serve", "hsv1-nuclei-infection_summary", False, True) and out["file"].endswith(".py")
    assert (root / "notebooks" / "hsv1-nuclei-infection_summary.py").is_file()
    calls.clear()
    assert tools.open_notebook(ctx, "analysis.py", edit=True)["mode"].startswith("edit") and calls[0][2] is True
    for bad in ({"name": "nope"}, {"module": "quantify"}, {"name": "analysis", "module": "a", "analysis": "b"}):
        with pytest.raises(IrisError):
            tools.open_notebook(ctx, **bad)
    # offered to every assistant, also read-only; and the texts say to use it, not marimo or a browser
    assert mcp_server.TOOLS["open_notebook"] == mcp_server.READ and "open_notebook" not in mcp_server.CHANGING
    assert "write_notebook" in tools.NEEDS_APPROVAL and "data_dictionary" not in tools.NEEDS_APPROVAL
    text = mcp_server.skills(None)["write-a-notebook"]["text"]
    assert "open_notebook" in text and "code is hidden" in text and "hide_code=True" in text
    assert "open_notebook" in mcp_server.INSTRUCTIONS and "Never start" in mcp_server.INSTRUCTIONS
    # the command a report is served with shows no code (marimo run, without --include-code)
    argv = notebook.command(root / "notebooks", root, browser=False)
    assert argv[4] == "run" and "--include-code" not in argv and "--headless" in argv


def test_the_assistant_button_opens_opencodes_desktop_app(tmp_path, monkeypatch):
    from iris.ai import launch
    from iris.errors import IrisError

    folder = tmp_path / "my ws"
    folder.mkdir()
    monkeypatch.setattr(launch, "_system", lambda: "mac")
    monkeypatch.setattr(launch.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(launch.shutil, "which", lambda name, *a, **k: None)
    assert launch.opencode_desktop_command(folder) is None
    with pytest.raises(IrisError, match="desktop app"):
        launch.open_app("opencode", folder, starter=lambda a, cwd: None)
    (tmp_path / "Applications" / "OpenCode.app").mkdir(parents=True)
    argv = launch.opencode_desktop_command(folder)
    assert argv[0] == "open" and argv[1].startswith("opencode://open-project?directory=") and "my%20ws" in argv[1]
    started = []
    said = launch.open_app("opencode", folder, starter=lambda a, cwd: started.append((a, cwd)))
    assert started == [(argv, str(folder))] and "desktop app" in said
    copied = []
    said = launch.ask("opencode", "do it", folder, starter=lambda a, cwd: None, copy=copied.append)
    assert copied == ["do it"] and "Ctrl+V" in said


def test_a_claude_desktop_somewhere_else_is_found_once_the_person_says_where(tmp_path, monkeypatch):
    """A Claude Desktop that keeps its settings, or its program, where IRIS does not look by itself
    (another folder or drive, a portable copy, a Linux package): the person says where, in AI setup
    or with an environment variable, and IRIS adds itself there and opens that program."""
    import pytest

    from iris import mcp_server
    from iris.ai import launch
    from iris.errors import IrisError

    home = tmp_path / "home"
    home.mkdir()
    for mod in (mcp_server, launch):
        monkeypatch.setattr(mod.Path, "home", lambda: home)
        monkeypatch.setattr(mod, "_system", lambda: "linux")
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "IRIS_CLAUDE_DESKTOP", "IRIS_CLAUDE_DESKTOP_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "nothing"))
    monkeypatch.setattr(launch.shutil, "which", lambda name: None)
    usual = home / ".config" / "Claude" / "claude_desktop_config.json"
    assert mcp_server.client_files("claude-desktop") == [usual] and not mcp_server.claude_desktop_found()
    assert launch.claude_desktop_command() is None
    # its settings folder, said in AI setup: first in the list, found, labelled, and written to
    other = tmp_path / "D" / "Portable" / "Claude-data"
    with pytest.raises(IrisError, match="is not a folder"):
        mcp_server.set_claude_desktop_place(other)
    other.mkdir(parents=True)
    file = mcp_server.set_claude_desktop_place(other)
    assert file == other / "claude_desktop_config.json"
    assert mcp_server.client_files("claude-desktop") == [file, usual] and mcp_server.claude_desktop_found()
    assert mcp_server.claude_desktop_installs() == [file] and "where you said" in mcp_server.claude_desktop_label(file)
    assert mcp_server.set_claude_desktop_place(file) == file  # (the file itself is as good as its folder)
    # ... or with the environment variable (a file or a folder), which comes first
    env = tmp_path / "E" / "Claude"
    env.mkdir(parents=True)
    monkeypatch.setenv("IRIS_CLAUDE_DESKTOP_CONFIG", str(env))
    assert mcp_server.client_files("claude-desktop")[:2] == [env / "claude_desktop_config.json", file]
    monkeypatch.delenv("IRIS_CLAUDE_DESKTOP_CONFIG")
    mcp_server.set_claude_desktop_place(None)
    assert mcp_server.client_files("claude-desktop") == [usual]
    # a Flatpak's own settings folder is looked in without being told
    boxed = home / ".var" / "app" / "com.anthropic.Claude" / "config" / "Claude"
    boxed.mkdir(parents=True)
    assert mcp_server.client_files("claude-desktop") == [usual, boxed / "claude_desktop_config.json"]

    # its program: an AppImage in a folder of the person's own
    image = tmp_path / "D" / "Portable" / "Claude.AppImage"
    with pytest.raises(IrisError, match="not a program IRIS can start"):
        launch.set_claude_desktop_program(image)
    image.write_text("#!/bin/sh\n")
    image.chmod(0o755)
    launch.set_claude_desktop_program(image)
    assert launch.claude_desktop_command() == [str(image)]
    launch.set_claude_desktop_program(None)
    assert launch.claude_desktop_command() is None
    monkeypatch.setenv("IRIS_CLAUDE_DESKTOP", str(image))
    assert launch.claude_desktop_command() == [str(image)]
    monkeypatch.delenv("IRIS_CLAUDE_DESKTOP")
    # found by itself: a desktop entry (a Nix profile, a package), an AppImage in ~/Applications
    apps = home / ".local" / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "claude-code-url-handler.desktop").write_text("[Desktop Entry]\nExec=claude %u\n")  # (not the desktop app)
    assert launch.claude_desktop_command() is None
    (apps / "claude-desktop.desktop").write_text(f"[Desktop Entry]\nName=Claude\nExec={image} %U\n")
    assert launch.claude_desktop_command() == [str(image)]
    monkeypatch.setattr(launch.shutil, "which", lambda name: "/usr/bin/gtk-launch" if name == "gtk-launch" else None)
    assert launch.claude_desktop_command() == ["/usr/bin/gtk-launch", "claude-desktop"]
    (apps / "claude-desktop.desktop").unlink()
    monkeypatch.setattr(launch.shutil, "which", lambda name: None)
    (home / "Applications").mkdir()
    (home / "Applications" / "Claude-1.2.3.AppImage").write_text("#!/bin/sh\n")
    if sys.platform != "win32":  # (Windows marks no file as a program)
        assert launch.claude_desktop_command() is None  # (not marked as a program: not started)
    (home / "Applications" / "Claude-1.2.3.AppImage").chmod(0o755)
    assert launch.claude_desktop_command() == [str(home / "Applications" / "Claude-1.2.3.AppImage")]

    # Windows: a shortcut on the desktop, an installer's folder on another path
    monkeypatch.setattr(launch, "_system", lambda: "windows")
    monkeypatch.setattr(launch, "_run", lambda argv, timeout=60: (1, ""))
    for name in ("APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PUBLIC", "PROGRAMFILES", "PROGRAMFILES(X86)"):
        monkeypatch.setenv(name, str(tmp_path / "win" / name))
    assert launch.claude_desktop_command() is None
    exe = tmp_path / "win" / "PROGRAMFILES" / "Claude" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert launch.claude_desktop_command() == [str(exe)]
    (home / "Desktop").mkdir()
    (home / "Desktop" / "Claude Code.lnk").write_text("")  # (another program)
    assert launch.claude_desktop_command() == [str(exe)]
    (home / "Desktop" / "lab data").mkdir()
    (home / "Desktop" / "lab data" / "Claude.lnk").write_text("")  # (folders kept on a desktop are not searched)
    assert launch.claude_desktop_command() == [str(exe)]
    (home / "OneDrive - Lab" / "Desktop").mkdir(parents=True)  # (where Windows keeps it for many)
    (home / "OneDrive - Lab" / "Desktop" / "Claude.lnk").write_text("")
    assert launch.claude_desktop_command()[-1] == str(home / "OneDrive - Lab" / "Desktop" / "Claude.lnk")
    (home / "OneDrive - Lab" / "Desktop" / "Claude.lnk").unlink()
    (home / "Desktop" / "Claude.lnk").write_text("")
    assert launch.claude_desktop_command() == ["cmd.exe", "/c", "start", "", str(home / "Desktop" / "Claude.lnk")]
    monkeypatch.setattr(launch, "_run", lambda argv, timeout=60: (0, str(exe) + "\n"))
    (home / "Desktop" / "Claude.lnk").unlink()
    moved = tmp_path / "X" / "claude.exe"
    moved.parent.mkdir()
    exe.rename(moved)
    monkeypatch.setattr(launch, "_run", lambda argv, timeout=60: (0, str(moved) + "\n"))
    assert launch.claude_desktop_command() == [str(moved)]  # (the one that is running now, wherever it is)
