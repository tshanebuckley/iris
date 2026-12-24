"""recap as an MCP server: AI assistants (Claude Desktop, OpenCode, Claude Code, VS Code Copilot, any
MCP client, with whichever model they use) work with a recap workspace through recap's tools
(recap.ai.tools): look at images, counts and settings, run images, run analyses (spots,
colocalization, localization...), and read recap's skills.

    recap mcp [WORKSPACE]            serve over stdio (what a client starts)
    recap mcp --read-only            no tool that changes settings or runs images
    recap mcp --config [APP]         print what to give an AI app (claude-desktop, opencode, ...)
    recap mcp --plugin [FILE]        Claude: save recap's plugin (default: Downloads/recap.plugin);
                                     in Claude, Customize > Plugins > Add plugin > Upload plugin
    recap mcp --connect [APP]        add recap to another AI app. OpenCode: recap writes its settings
                                     file. Claude Code: `claude mcp add`. claude-desktop: an extension
                                     file (.mcpb) that Claude Desktop installs (the older way).
    recap mcp --connect claude-desktop --how settings    write Claude Desktop's settings file instead
    recap mcp --disconnect APP       take it out of the app's settings file again

stdio only: the AI app starts recap on this computer and talks to it directly. recap does not
listen on the network (no HTTP), so nothing else can reach a workspace through it.

Who decides what: the client asks the person before each call of a tool that changes something
(each tool says whether it is read-only, so clients can tell). show_image gives the AI app pictures
of images and masks (recap's own data policy was removed in 5.20). Masks an agent makes are drafts
until a person accepts them in recap's app (recap.agentwork). Nothing goes anywhere else.

stdout belongs to the MCP protocol: everything recap prints while a tool runs goes to stderr.
"""

from __future__ import annotations

import contextlib
import functools
import inspect
import sys
import typing
from pathlib import Path
from typing import Any

from recap import __version__
from recap.errors import RecapError

INSTRUCTIONS = """\
recap counts and measures nuclei in fluorescence microscopy images (by default HSV-1 infected
nuclei: DAPI + ICP8). You are connected to one recap workspace: a folder of images with their
settings, masks (automatic, and corrected and approved by a person) and results.

The workspace: the one recap was started on; if none was named, the folder it was started in, else the
workspace the person has open in recap's app (it follows them when they open another). workspace_overview
says which. open_workspace changes to another folder.

Notebooks: the workspace's results are marimo notebooks. list_notebooks / read_notebook /
write_notebook work on their files; data_dictionary says what every column means. To show one
to the person, call open_notebook: it opens the way recap's app opens a report, in a window of
its own, as a report with the code hidden (edit=true only when they ask for the code). Never start
marimo yourself, never give a browser address or a localhost link, and do not tell the person to
open it themselves when you can open it.
notebook_live_tools and notebook_live_call reach marimo itself, to see what a notebook the person
has open shows now (cells, outputs, errors, variables).

When a chat starts, or the person says only "go" or pastes a request from recap: call
workspace_overview. If it shows request_from_the_person (they pressed "Ask the assistant" on an image
in recap's app), do what its prompt says.

Be quick: before the first step of a task, read the one skill for it with read_skill (one call; it
is the short way through the task and saves many calls): make-masks (an image's masks),
write-a-module (a new analysis, module or mask step), write-a-notebook (plots and tables),
recap-basics (anything else about a workspace). read_skill() without a name lists them all,
the modules' own too, and general science skills (science-statistical-analysis,
science-experimental-design, science-scientific-visualization, science-scientific-writing...):
read one of those when the person asks for statistics, a figure, a design or a text. Then go
straight to the tools the skill names; do not explore tools one by one.

Files: never list or search folders, and never run a script, to find an image's files or
results. image_files gives the full path of every file recap knows (an image's own file, its
per-nucleus table, masks, pictures, the settings it was run with; the workspace's settings,
database, notebooks, latest run), from recap's database; `recap files` is the same in a terminal.
Segmentation models are classical and stardist only: there is no Cellpose in recap (do not offer
it, look for it or try to install it).

Stains: recap never guesses which stain is in which channel, and neither do you. An image is
counted only once a person chose its stains (recap's app: step 2 Channels; or `recap channels`).
image_plan says whether they are chosen, what fits them and what is ticked to run; set_plan ticks.
If they are not chosen, ask the person to choose them; do not set input.* channels yourself.

Pictures: snapshot takes a picture for the person (whole image, single channels, single masks, a
region; snapshot_options lists what can be switched on) and keeps it as a PNG in the workspace's
snapshots folder. Use it whenever you show or explain something on an image, and say the file's name.
show_image is for you to look closely while you work.

Typical work:
1. workspace_overview, then list_images (state: 'not run', 'out of date', 'up to date').
2. run_images counts images (asks the person first; can take minutes).
3. describe_analyses lists what can be measured and each analysis's parameters; run_analysis
   runs one on images: spots per nucleus or cell, pixel-based colocalization (Pearson, Manders,
   Costes), object-based colocalization, nuclear vs cytoplasmic localization, radial profiles
   (module quantify), ICP8 across the image (icp8_signal, icp8_map, icp8_around_infected), counts
   and sizes (module hsv1-nuclei). Results are saved next to each image; tables' columns are
   returned.
4. Plots and comparisons across images are marimo notebooks in the workspace (list_notebooks,
   read_notebook, write_notebook; the skill write-a-notebook): recap checks a notebook by running
   it before saving it. Then open_notebook shows it to the person (a report, the code hidden);
   an image's report is open_notebook with module and analysis.
5. New image processing (another way of segmenting or counting, a new per-image measurement) is a
   module: create_module_draft, write_draft_file, test_draft (the skill write-a-module). A person
   enables it (Modules > Drafts, or `recap ai drafts enable NAME`); then it runs like recap's own.

6. The masks of one image, with the person accepting each step in recap's app (the skill
   make-masks): start_mask_work locks the image for you and answers with the counts, the doubtful
   nuclei and a picture; then for each step (nuclei, icp8, vrc, marker) make the mask
   (segment_nuclei with settings first, edit_masks for what is left, set_icp8_threshold: each
   answers with the new counts and a picture, so call show_image or list_nuclei only for something
   else), submit_step, wait_for_review once. Be quick: few calls, every edit you have in one
   edit_masks call. If wait_for_review says waiting, tell the person the step waits for them in
   recap and end your turn; go on when they write to you. The person
   watches in the app, can stop you, and is the only one who accepts. With submit_step, say where
   you are unsure (unsure: nuclei or a box, a reason, a question): the person sees those regions,
   and recap's own doubts, as pictures in the app, and sends one back to you with "Correct with AI".
   If the picture does not settle it, ask them in the chat (how many nuclei are here?) before you
   change anything, and change only that region.
7. Anything else recap's command line does: recap_command (["status"],
   ["COMMAND", "--help"]); it runs in the workspace's folder.

Rules: report numbers that tools returned; never invent values. Settings changes and runs need
the person's approval. The tools that change masks answer with a picture: look at it; show_image
gives any other view. Show the person the pictures that explain what you did. Channels are named
by their stain (dapi, icp8, a name the person chose) or number: check image_plan or
snapshot_options before choosing. The skills (read_skill; also resources recap://skills/...)
explain recap's methods and good practice.
"""

# ---- a snapshot in the chat (MCP Apps, https://github.com/modelcontextprotocol/ext-apps) ---------------
# An AI app that shows MCP Apps (Claude Desktop does) reads the tool's _meta.ui.resourceUri, loads this
# page in a sandboxed frame and hands it the tool's result: the page shows the picture the tool returned
# and the note under it. Other AI apps ignore it: the tool's result is the same either way. The page is
# self-contained (inline script, the picture as a data: address), so it needs no network and no CSP entry.
SNAPSHOT_URI = "ui://recap/snapshot.html"
SNAPSHOT_VIEW = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="color-scheme" content="light dark"><title>recap snapshot</title>
<style>
  body { font: 13px system-ui, sans-serif; margin: 0; padding: 8px; }
  img { display: block; max-width: 100%; height: auto; margin: 0 auto 8px; border-radius: 6px; background: #000; }
  #note { margin: 8px 2px 2px; white-space: pre-wrap; overflow-wrap: anywhere; opacity: .85; }
</style></head>
<body>
<div id="pictures"></div>
<div id="note">Waiting for the snapshot...</div>
<script>
  // The View's side of MCP Apps, by hand: JSON-RPC 2.0 over postMessage with the host.
  const pending = new Map(); let next = 0, ready = false;
  const send = (m) => window.parent.postMessage(Object.assign({ jsonrpc: "2.0" }, m), "*");
  const request = (method, params) => new Promise((ok, fail) => {
    const id = ++next; pending.set(id, [ok, fail]); send({ id, method, params });
  });
  const size = () => ready && send({ method: "ui/notifications/size-changed",
    params: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight } });
  function show(result) {
    const parts = (result && result.content) || [];
    const pictures = parts.filter((p) => p.type === "image" && p.data);
    let text = parts.filter((p) => p.type === "text").map((p) => p.text).join("\\n");
    const box = document.getElementById("pictures");
    box.textContent = "";
    for (const picture of pictures) {  // (a snapshot: one; the regions to check: one each, in their order)
      const img = document.createElement("img");
      img.alt = "recap picture";
      img.onload = size;
      img.src = "data:" + (picture.mimeType || "image/png") + ";base64," + picture.data;
      box.appendChild(img);
    }
    try {  // (the regions' answer is JSON: say why each is listed, in the pictures' order)
      const d = JSON.parse(text);
      if (d && Array.isArray(d.regions_to_check))
        text = d.regions_to_check.length
          ? d.regions_to_check.map((r) => "Region " + r.region + " (" + r.step + "): " + r.why).join("\\n")
          : "No regions to check.";
    } catch (e) { /* (a snapshot's note is plain text) */ }
    document.getElementById("note").textContent = text || (pictures.length ? "" : "No picture in this result.");
    size();
  }
  window.addEventListener("message", (ev) => {
    const m = ev.data;
    if (!m || m.jsonrpc !== "2.0") return;
    if (m.method === "ui/notifications/tool-result") return show(m.params);
    if (m.method === undefined && m.id !== undefined && pending.has(m.id)) {
      const [ok, fail] = pending.get(m.id); pending.delete(m.id);
      return m.error ? fail(m.error) : ok(m.result);
    }
    if (m.method !== undefined && m.id !== undefined) send({ id: m.id, result: {} });  // (ping, teardown)
  });
  request("ui/initialize", { protocolVersion: "2026-01-26", appInfo: { name: "recap snapshot", version: "1" },
    clientInfo: { name: "recap snapshot", version: "1" }, appCapabilities: {} })
    .then(() => { send({ method: "ui/notifications/initialized", params: {} }); ready = true; size(); })
    .catch(() => { document.getElementById("note").textContent = "This app did not start the snapshot view."; });
  new ResizeObserver(size).observe(document.body);
</script>
</body></html>
"""

VIEWED = ("snapshot", "submit_step", "regions_to_check")  # tools whose pictures the view draws in the chat

READ = {"read_only_hint": True, "open_world_hint": False}
WRITES_RESULTS = {"read_only_hint": False, "destructive_hint": False, "idempotent_hint": True, "open_world_hint": False}
# changes only the agent's own draft masks of an image it started on (nothing counts until a person accepts)
DRAFTS = {"read_only_hint": False, "destructive_hint": False, "idempotent_hint": False, "open_world_hint": False}
CHANGES = {"read_only_hint": False, "destructive_hint": True, "idempotent_hint": False, "open_world_hint": False}

# the assistant's tools offered here, and what each does to the workspace
TOOLS: dict[str, dict] = {
    "workspace_overview": READ,
    "list_images": READ,
    "image_summary": READ,
    "get_settings": READ,
    "nucleus_statistics": READ,
    "image_statistics": READ,
    "list_modules": READ,
    "describe_analyses": READ,
    "read_module_file": READ,
    "run_analysis": WRITES_RESULTS,
    "change_settings": CHANGES,
    "run_images": CHANGES,
    # what to run on an image: the counting methods and analyses ticked for it (recap.plan)
    "image_plan": READ,
    "image_files": READ,  # where files are, from the database (recap.fileindex)
    "set_plan": WRITES_RESULTS,
    # the masks of one image, step by step, a person accepting each step in the app (recap.agentwork)
    "show_image": READ,
    # a picture for the person: a PNG in the workspace's snapshots folder, drawn in the chat (SNAPSHOT_VIEW)
    "snapshot_options": READ,
    "snapshot": WRITES_RESULTS,
    "list_nuclei": READ,
    "mask_work_status": READ,
    "wait_for_review": READ,
    "start_mask_work": DRAFTS,
    "segment_nuclei": DRAFTS,
    "edit_masks": DRAFTS,
    "set_icp8_threshold": DRAFTS,
    "use_current_module": DRAFTS,
    "submit_step": DRAFTS,
    # the low-confidence places of the masks, as pictures (recap.regions): the person clears each in the app
    "regions_to_check": READ,
    # notebooks: analyses that combine and plot results (checked, then saved; the old version kept)
    "data_dictionary": READ,  # what every column of the tables means (the same text the notebooks show)
    "list_notebooks": READ,
    "read_notebook": READ,
    # shows a notebook to the person as recap's app does: a report in a window of its own, the code hidden
    "open_notebook": READ,
    "write_notebook": CHANGES,
    # modules: new segmentation / counting pipelines and per-image measurements, written as drafts;
    # a person enables them (Modules > Drafts, or `recap ai drafts enable`)
    "list_drafts": READ,
    "read_draft_file": READ,
    "create_module_draft": WRITES_RESULTS,
    "edit_module": WRITES_RESULTS,
    "write_draft_file": WRITES_RESULTS,
    "test_draft": CHANGES,
    # recap's command line (commands that change things: the AI app asks the person)
    "recap_command": CHANGES,
}
CHANGING = {"change_settings", "run_images", "set_plan", "write_notebook", "create_module_draft", "edit_module",
            "write_draft_file", "test_draft", "recap_command", "start_mask_work", "segment_nuclei", "edit_masks",
            "set_icp8_threshold", "submit_step", "use_current_module"}  # fmt: skip


class _Ctx:
    """What the shared tools read from their context (pydantic-ai's RunContext): deps."""

    def __init__(self, deps):
        self.deps = deps
        # the AI app asks the person before a tool marked as changing the workspace (its own
        # approval setting), so recap does not ask again
        self.tool_call_approved = True


class Session:
    """The workspace the server works on (open_workspace can change it) and the person's settings."""

    def __init__(self, root: Path | None):
        self.root: Path | None = None
        self._deps = None
        # no workspace named: the folder recap was started in if it is one (a terminal assistant
        # starts recap in the project's folder), else whichever workspace recap's app has open
        self.follow = False
        if root is not None:
            self.open(root)
        elif (Path.cwd() / "recap.yaml").is_file():
            self.open(Path.cwd())
        else:
            self.follow = True
            self._follow()

    def _follow(self) -> None:
        """Work on the workspace recap's app has open (or opened last), if that changed."""
        root = app_workspace()
        if root is not None and root != self.root:
            try:
                self.open(root)
            except RecapError:
                pass  # (keep the one in use)

    def open(self, root: Path) -> dict:
        from recap.ai import tools
        from recap.usersettings import default_counter_name
        from recap.workspace import Workspace

        root = Path(root).expanduser().resolve()
        if not (root / "recap.yaml").is_file():
            raise RecapError(f"{root} is not a recap workspace (no recap.yaml): `recap init` makes one")
        ws = Workspace(root)
        self.root, self._deps = root, tools.Deps(ws=ws, who=default_counter_name())
        return {"workspace": str(root)}

    @property
    def deps(self):
        if self.follow:
            self._follow()
        if self._deps is None:
            raise RecapError(
                "no workspace is open: open one in recap's app, or call open_workspace with the folder of a recap "
                "workspace"
            )
        return self._deps


def app_workspace() -> Path | None:
    """The workspace recap's app has open, or opened last (the first of its recent workspaces)."""
    from recap.usersettings import load_settings

    for p in load_settings().get("recent_workspaces", [])[:1]:
        root = Path(p)
        if (root / "recap.yaml").is_file():
            return root.resolve()
    return None


def _quiet(fn):
    """Run a tool with recap's own printing sent to stderr (stdout carries the protocol), and recap's
    own errors (an unknown image, a bad value...) given back as the tool's error message, which the
    AI reads and can act on (anything else would be reported as a crash of the server)."""
    import logging
    import time

    from mcp.server.mcpserver.exceptions import ToolError

    log = logging.getLogger("recap.mcp.tools")

    @functools.wraps(fn)
    def run(*a, **k):
        name, began = getattr(fn, "__name__", "tool"), time.monotonic()
        with contextlib.redirect_stdout(sys.stderr):
            try:
                out = fn(*a, **k)
            except (RecapError, ValueError, KeyError, FileNotFoundError) as e:
                log.info("%s refused after %.1f s: %s", name, time.monotonic() - began, e)
                raise ToolError(str(e)) from e
            except Exception as e:
                if type(e).__name__ == "ApprovalRequired":
                    raise  # (the AI app asks the person: no error)
                # (anything else is recap's own fault: in the log with its traceback, and said plainly)
                log.exception("%s failed after %.1f s", name, time.monotonic() - began)
                raise ToolError(f"recap had an internal error in {name}: {type(e).__name__}: {e}. It is in recap's "
                                "log; tell the person, and do not try the same call again.") from e  # fmt: skip
            log.info("%s done in %.1f s", name, time.monotonic() - began)
            return out

    return run


def _wrap(name: str, session: Session):
    """The shared tool `name` as an MCP tool: same parameters without ctx, same docstring."""
    from recap.ai import tools

    fn = getattr(tools, name)
    hints = typing.get_type_hints(fn)
    params = [p.replace(annotation=hints.get(p.name, Any)) for p in list(inspect.signature(fn).parameters.values())[1:]]

    def call(**kwargs):
        return _image(fn(_Ctx(session.deps), **kwargs))

    call.__name__, call.__doc__ = name, fn.__doc__
    call.__signature__ = inspect.Signature(params, return_annotation=hints.get("return", Any))
    return _quiet(call)


def _image(out):
    """A tool's picture (show_image) as MCP image content; anything else as it is."""
    from recap.ai import tools

    if isinstance(out, tools.WithPicture) and out.image is not None:  # (an answer and the picture to look at)
        out = [dict(out), out.image]
    if isinstance(out, list) and any(isinstance(o, tools.Image) for o in out):
        # an answer with pictures (the regions to check): the answer as text, then each picture
        import json

        from mcp.server.mcpserver import Image

        return [Image(data=o.data, format=o.media_type.split("/")[-1]) if isinstance(o, tools.Image)
                else o if isinstance(o, str) else json.dumps(o, default=str) for o in out]  # fmt: skip
    if not isinstance(out, tools.Image):
        return out
    from mcp.server.mcpserver import Image

    picture = Image(data=out.data, format=out.media_type.split("/")[-1])
    return [picture, out.note] if out.note else picture  # (a snapshot: the picture, then where its file is)


def build_server(root: Path | None = None, read_only: bool = False):
    """The MCP server for a workspace (root), with every shared tool (or the read-only ones)."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    session = Session(root)
    server = MCPServer(name="recap", title="recap", instructions=INSTRUCTIONS, version=__version__)
    for name, hint in TOOLS.items():
        if read_only and name in CHANGING:
            continue
        # (a snapshot is also drawn in the chat by AI apps that show MCP Apps: its view, SNAPSHOT_VIEW)
        meta = {"ui": {"resourceUri": SNAPSHOT_URI}} if name in VIEWED else None
        server.tool(name=name, annotations=ToolAnnotations(**hint), meta=meta)(_wrap(name, session))

    @server.resource(
        SNAPSHOT_URI,
        name="recap snapshot",
        description="Shows a snapshot (the tool snapshot) in the chat",
        mime_type="text/html;profile=mcp-app",
        meta={"ui": {"prefersBorder": True}},
    )
    def snapshot_view() -> str:
        return SNAPSHOT_VIEW

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
    @_quiet
    def open_workspace(folder: str) -> dict:
        """Work on another recap workspace (a folder with a recap.yaml). Returns its path.
        (Without it, recap works on the workspace it was started on, else on the one open in recap's app.)"""
        session.follow = False  # (the person asked for this one: stay on it)
        return session.open(Path(folder))

    async def _marimo(root: Path, call):
        """Run call(client) on the workspace's notebook server (marimo's MCP server; notebook.live_server)."""
        from fastmcp import Client
        from fastmcp.client.transports import StreamableHttpTransport

        from recap import notebook

        with contextlib.redirect_stdout(sys.stderr):  # (stdout carries the protocol)
            live = notebook.live_server(root)
        transport = StreamableHttpTransport(live["mcp"], headers={"Authorization": f"Bearer {live['token']}"})
        async with Client(transport) as client:
            return live, await call(client)

    @server.tool(annotations=ToolAnnotations(**READ))
    async def notebook_live_tools() -> dict:
        """marimo's own tools for the notebooks that are open right now (marimo is the notebook app
        recap's results open in): which notebooks are open, their cells with code, outputs, errors
        and variables, the tables in memory, a lint. Returns {"tools": [{name, description,
        input_schema}], "open": the address where the person opens the notebooks}. Call a tool with
        notebook_live_call. They look at live sessions: if no notebook is open, ask the person to open
        one for editing (recap: Home > Results, then Edit; or the "open" address in a browser).
        To change a notebook use write_notebook; an open notebook shows the new version at once."""
        try:
            live, tools = await _marimo(session.deps.ws.root, lambda c: c.list_tools())
        except RecapError as e:
            raise ValueError(str(e)) from None
        return {
            "tools": [{"name": t.name, "description": t.description, "input_schema": t.inputSchema} for t in tools],
            "open": live["open"],
            "note": "Nobody has a notebook open in this server yet." if live["started_now"] else "",
        }

    @server.tool(annotations=ToolAnnotations(**READ))
    async def notebook_live_call(tool: str, arguments: dict | None = None) -> str:
        """Call one of marimo's tools (notebook_live_tools lists them with their arguments; most take
        {"args": {...}}, e.g. get_active_notebooks with {"args": {}}). Returns the tool's answer as text."""
        try:
            _, result = await _marimo(
                session.deps.ws.root, lambda c: c.call_tool(tool, arguments or {}, raise_on_error=False)
            )
        except RecapError as e:
            raise ValueError(str(e)) from None
        parts = [getattr(c, "text", None) or str(c) for c in (getattr(result, "content", None) or [])]
        return "\n".join(parts) or str(getattr(result, "data", result))

    _skill_resources(server, session)
    _skill_tool(server, session)
    _prompts(server, session)
    server._recap_session = session  # (serve: its heartbeat says which workspace it is on)
    return server


def skills(root: Path | None) -> dict[str, dict[str, str]]:
    """recap's skills and those of the workspace's modules: {name: {"description", "text"}} (a
    module's skill is named <module>-<skill>)."""
    from recap.ai import SKILLS_DIR

    folders = {d.name: d for d in SKILLS_DIR.iterdir() if (d / "SKILL.md").is_file()}
    if root is not None:
        from recap.modules.manager import ModuleManager

        try:
            for mod, lm in ModuleManager(root).load_all().items():
                sd = lm.skills_dir()
                for d in sorted(sd.iterdir()) if sd else []:
                    if (d / "SKILL.md").is_file():
                        folders[f"{mod}-{d.name}"] = d
        except RecapError:
            pass
    out = {}
    for name, d in sorted(folders.items()):
        text = (d / "SKILL.md").read_text(encoding="utf-8")
        lines = [ln for ln in text.splitlines() if ln.startswith("description:")]
        out[name] = {"description": lines[0].split(":", 1)[1].strip().strip('"') if lines else "", "text": text}
    return out


def _skill_tool(server, session: Session) -> None:
    """read_skill: the skills as a tool (an AI app's model cannot open a server's resources by itself)."""
    from mcp.types import ToolAnnotations

    @server.tool(annotations=ToolAnnotations(**READ))
    @_quiet
    def read_skill(name: str = "", file: str = "") -> str:
        """A skill: the short, tested way through one kind of task (which tools, in which order, what
        to check). Read the one for your task before its first step: make-masks (an image's masks,
        step by step), write-a-module (a new analysis, module or mask step), write-a-notebook (plots and
        tables), recap-basics (how a workspace is organised). Without a name: the list of every skill,
        each with what it is for: recap's own, the modules', and general science skills named
        science-... (statistics, statistical power, experimental design, plots, exploratory data
        analysis, microscopy image analysis, scientific writing). file: another text file of a science
        skill, as its text names it (e.g. "references/test_selection.md")."""
        from recap.ai import science

        found = skills(session.root)
        if not name:
            own = "\n".join(f"- {n}: {v['description']}" for n, v in found.items())
            return (
                f"recap's skills (the way through a task in recap):\n{own}\n\nGeneral science skills (statistics, "
                "plots, experimental design, image analysis, writing; from Scientific Agent Skills by K-Dense, "
                f"MIT). Read one when the task calls for its subject:\n{science.listing()}"
            )
        key = name.strip().lower().removeprefix("recap://skills/")
        try:
            if key.startswith(science.PREFIX):
                return science.read(key, file)
            if key not in found:
                raise RecapError(f"No skill named {name}. There are: {', '.join(found)}; science skills: "
                                 f"{', '.join(science.PREFIX + n for n in science.folders())}.")  # fmt: skip
        except RecapError as e:
            raise ValueError(str(e)) from None
        return found[key]["text"]


def _prompts(server, session: Session) -> None:
    """The requests of the app's Ask the assistant menu as prompts of this server (recap.ai.prompts):
    an AI app offers them itself (Claude: + > recap), each with its skill's text, so the assistant
    starts with the way through the task in front of it."""
    from recap.ai import prompts

    def make(p):
        def prompt(image: str = "", what: str = "") -> str:
            ws = session.deps.ws
            sha = None
            if p.image:
                from recap.ai import tools

                sha = tools._sha(ws, image) if image else None
                if sha is None:
                    raise ValueError(f"Which image? Give its file name (list_images lists them): {p.button}.")
            text = prompts.text(p.key, ws, sha, what)
            skill = skills(session.root).get(p.skill)
            return text + (f"\n\n--- recap's skill {p.skill} (follow it) ---\n{skill['text']}" if skill else "")

        prompt.__name__ = f"recap_{p.key}"
        prompt.__doc__ = p.tip
        return prompt

    for p in prompts.PROMPTS:
        args = ("image: the image's file name. " if p.image else "") + (f"what: {p.ask} " if p.ask else "")
        server.prompt(name=p.key, title=p.button, description=f"{p.tip}. {args}".strip())(make(p))


def _skill_resources(server, session: Session) -> None:
    """recap's skills (and those of the workspace's modules) as resources recap://skills/<name>."""
    for name, found in skills(session.root).items():
        text, desc = found["text"], found["description"]

        def reader(text: str):
            def read() -> str:
                return text

            return read

        server.resource(f"recap://skills/{name}", name=name, description=desc[:300], mime_type="text/markdown")(
            reader(text)
        )


def serve(root: Path | None = None, read_only: bool = False) -> None:
    """Run the server over stdio until the client closes it."""
    import logging

    for h in logging.getLogger().handlers:  # (log lines to stderr, never stdout)
        if getattr(h, "stream", None) is sys.stdout:
            h.setStream(sys.stderr)
    from recap import busy, health

    busy.set_actor("The assistant")  # (who the app says is changing an image: recap.busy)
    server = build_server(root, read_only=read_only)
    session = getattr(server, "_recap_session", None)
    # the connection's heartbeat: the app and `recap health` see that it is open, on which workspace
    # and with which recap (recap.health)
    health.beat("mcp", lambda: {"workspace": str(session.root) if session is not None and session.root else None,
                                "read_only": read_only})  # fmt: skip
    logging.getLogger(__name__).info("the connection for AI apps is open (workspace: %s)",
                                     session.root if session is not None else root)  # fmt: skip
    server.run("stdio")


def client_config(root: Path | None, read_only: bool = False) -> dict:
    """What a client needs to start this server: the command and its arguments. The command is
    recap's stable launcher (recap.desktop.stable_launcher: a script in recap's settings folder that
    starts the installed recap and is rewritten by each new version's installer), so the entry keeps
    working after an update. On Windows it is started through cmd.exe: AI apps start programs
    directly and cannot run a batch file by itself."""
    from recap.desktop import stable_launcher

    argv = [str(stable_launcher())]
    if _system() == "windows" and Path(argv[0]).suffix.lower() in (".bat", ".cmd"):
        argv = ["cmd.exe", "/c", *argv]
    argv += ["mcp"] + ([str(Path(root).resolve())] if root else []) + (["--read-only"] if read_only else [])
    return {"command": argv[0], "args": argv[1:]}


# ---- connecting AI apps ---------------------------------------------------------------------------
# Each AI app keeps its MCP servers in a file of its own. recap can print the entry for it (to paste)
# or, for the apps in CONNECT, write it into that file itself (the file as it was is kept next to it).
CLIENTS = {
    "claude-desktop": "Claude Desktop",
    "opencode": "OpenCode",
    "claude-code": "Claude Code",
    "copilot": "GitHub Copilot (VS Code)",
    "vscode": "VS Code (its older mcp.json)",
}
CONNECT = ("claude-desktop", "opencode", "copilot")  # recap writes these apps' files (`recap mcp --connect`)
DEFAULT_CLIENT = "claude-desktop"  # the AI app recap offers first, everywhere
OPENCODE_SCHEMA = "https://opencode.ai/config.json"
OPENCODE_SKILLS = Path(__file__).resolve().parent / "ai" / "skills"  # recap's skills, for OpenCode 2's `skills`


def opencode_pictures() -> bool:
    """Whether recap also switches on OpenCode's drawing of a tool's view in the chat when it adds
    itself: yes, unless the person switched it off (AI setup, or recap mcp --connect opencode
    --no-pictures-in-chat). OpenCode's desktop app does not show a picture a tool returns; with its
    experimental setting `experimental.mcp_apps` (OpenCode 2.5 or newer) it draws recap's view, as
    Claude does: a snapshot, and the regions to check. The setting is in OpenCode's published
    settings schema (experimental.mcp_apps, a boolean), and OpenCode 2 ignores a setting it does not
    know, so an older desktop app (whose version recap cannot ask) is not harmed by it; it is still
    not written for an `opencode` command known to be older than 2.5 (opencode_version)."""
    from recap.ai import config

    if config.load().extra.get("opencode_pictures") == "no":
        return False
    v = opencode_version()
    return v is None or v >= (2, 5)


def opencode_version() -> tuple[int, int] | None:
    """The installed OpenCode's version (its `opencode` command), or None when it is not found (the
    desktop app alone has no command to ask)."""
    import re
    import shutil
    import subprocess

    exe = shutil.which("opencode")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"(\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _mark_mcp_apps(put_in: bool | None = None) -> bool:
    """Whether it was recap that switched OpenCode's experimental.mcp_apps on (kept in recap's own
    settings, not in OpenCode's file); put_in: record that it did, or no longer does."""
    from recap.ai import config

    s = config.load()
    if put_in is not None:
        if put_in:
            s.extra["opencode_set_mcp_apps"] = "yes"
        else:
            s.extra.pop("opencode_set_mcp_apps", None)
        config.save(s)
    return s.extra.get("opencode_set_mcp_apps") == "yes"


def set_opencode_pictures(on: bool) -> None:
    from recap.ai import config

    s = config.load()
    if on:
        s.extra.pop("opencode_pictures", None)  # (on is how it comes)
    else:
        s.extra["opencode_pictures"] = "no"
    config.save(s)


def _is_recap_skills(entry) -> bool:
    """Whether an entry of OpenCode's `skills` list is a recap's skills folder (this one or an older one)."""
    return isinstance(entry, str) and entry.replace("\\", "/").rstrip("/").endswith("recap/ai/skills")


def _client(client: str) -> str:
    if client not in CLIENTS:
        raise RecapError(f"unknown AI app {client!r}: one of {', '.join(CLIENTS)}")
    return client


def _system() -> str:
    """ "windows", "mac" or "linux"."""
    import os
    import sys

    return "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"


def client_files(client: str) -> list[Path]:
    """The file(s) of an AI app that list its MCP servers on this computer, for this user. More than
    one for Claude Desktop on Windows: installed from the Microsoft Store, WinGet or claude-setup.exe
    (a package), it reads a copy under AppData/Local/Packages/Claude_*/LocalCache/Roaming/Claude, not
    the one in AppData/Roaming. The package's folder is enough: the settings folder inside it and the
    file may not exist yet (recap makes them)."""
    import os

    home = Path.home()
    if _client(client) == "claude-desktop":
        name = "claude_desktop_config.json"
        if _system() == "windows":
            roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "Claude"
            local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "Packages"
            packages = sorted(p for p in local.glob("Claude_*") if p.is_dir()) if local.is_dir() else []
            packaged = [p / "LocalCache" / "Roaming" / "Claude" for p in packages]
            folders = [*packaged, roaming] if packaged and roaming.is_dir() else (packaged or [roaming])
            return [f / name for f in folders]
        if _system() == "mac":
            return [home / "Library" / "Application Support" / "Claude" / name]
        return [Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "Claude" / name]
    if client == "opencode":
        if os.environ.get("OPENCODE_CONFIG"):
            return [Path(os.environ["OPENCODE_CONFIG"])]
        folder = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "opencode"
        jsonc = folder / "opencode.jsonc"
        return [jsonc if jsonc.is_file() and not (folder / "opencode.json").is_file() else folder / "opencode.json"]
    if client == "copilot":  # Copilot's own file, read by VS Code's Copilot sessions and by Copilot's CLI
        return [Path(os.environ.get("COPILOT_HOME") or home / ".copilot") / "mcp-config.json"]
    raise RecapError(f"recap does not write {CLIENTS[client]}'s settings: use `recap mcp --config {client}` and paste")


def _read_json(path: Path) -> dict:
    """An AI app's settings file as a dict ({} if there is none yet). Files with comments (.jsonc)
    are read, but recap refuses to rewrite them: the comments would be lost."""
    if not path.is_file() or not path.read_text(encoding="utf-8-sig").strip():
        return {}
    import json

    text = path.read_text(encoding="utf-8-sig")
    try:
        data = json.loads(text)
    except ValueError as e:
        plain, comments = _plain_json(text)
        if not comments:  # (only commas before a closing bracket, as OpenCode's own examples have: nothing is lost)
            try:
                data = json.loads(plain)
            except ValueError:
                data = None
            if isinstance(data, dict):
                return data
        raise RecapError(
            f"{path} is not plain JSON (comments or a mistake: {e}). recap leaves it alone: paste the entry "
            "yourself (`recap mcp --config` prints it)."
        ) from e
    if not isinstance(data, dict):
        raise RecapError(f"{path} does not hold a settings object; recap leaves it alone")
    return data


def _plain_json(text: str) -> tuple[str, bool]:
    """A settings file's text without what JSON does not allow but .jsonc files have: (the text
    without comments and without commas before a closing bracket, whether it had comments)."""
    out, i, n, comments = [], 0, len(text), False
    while i < n:
        c = text[i]
        if c == '"':  # (a string: copied as it is)
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
        elif text.startswith("//", i):
            comments = True
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            comments = True
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "]}":
                i += 1  # (a comma before a closing bracket: left out)
            else:
                out.append(c)
                i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out), comments


BACKUPS_KEPT = 5  # dated copies recap keeps of a settings file it changed (besides the first, .before-recap)


def _write_json(path: Path, data: dict) -> Path | None:
    """Write an AI app's settings file. Before it is changed, the file as it is now is copied beside
    it: <name>.before-recap the first time (never overwritten), and <stem>.recap-backup-<date_time>.json
    every time (the newest BACKUPS_KEPT are kept). Nothing is written, and None returned, when the
    file already holds exactly this. Returns the dated copy, or None if there was no file before."""
    import json
    import shutil
    from datetime import datetime

    text = json.dumps(data, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if path.is_file():
        try:
            if json.loads(path.read_text(encoding="utf-8-sig") or "{}") == data:
                return None
        except ValueError:
            pass
        first = path.with_name(path.name + ".before-recap")
        if not first.exists():  # (the file as it was before recap first changed it)
            shutil.copy2(path, first)
        backup = path.with_name(f"{path.stem}.recap-backup-{datetime.now():%Y%m%d-%H%M%S}.json")
        n = 1
        while backup.exists():  # (two changes within a second)
            n += 1
            backup = path.with_name(f"{path.stem}.recap-backup-{datetime.now():%Y%m%d-%H%M%S}-{n}.json")
        shutil.copy2(path, backup)
        old = sorted(path.parent.glob(f"{path.stem}.recap-backup-*.json"), key=lambda f: f.stat().st_mtime)
        for f in old[:-BACKUPS_KEPT]:
            f.unlink(missing_ok=True)
    tmp = path.with_name(path.name + ".recap-tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    json.loads(path.read_text(encoding="utf-8"))  # (what was written is read back: it is valid JSON)
    return backup


def opencode_format(data: dict | None = None) -> str:
    """ "v2" (servers under mcp.servers) or "v1" (servers directly under mcp): by what the file already
    holds, else by the installed OpenCode's version, else v2 (the current one)."""
    mcp = (data or {}).get("mcp")
    if isinstance(mcp, dict) and mcp:
        servers = mcp.get("servers")
        if isinstance(servers, dict) and "type" not in servers and "command" not in servers:
            return "v2"
        return "v1"
    v = opencode_version()
    return "v1" if v is not None and v[0] < 2 else "v2"


def client_entry(client: str, root: Path | None, read_only: bool = False, fmt: str | None = None) -> dict:
    """The settings of an AI app with only recap's server in them (what to merge into its file)."""
    c = client_config(root, read_only)
    if _client(client) in ("claude-desktop", "claude-code"):
        return {"mcpServers": {"recap": c}}
    if client == "vscode":
        return {"servers": {"recap": {"type": "stdio"} | c}}
    if client == "copilot":
        return {"mcpServers": {"recap": {"type": "stdio"} | c | {"tools": ["*"]}}}
    line = [c["command"], *c["args"]]
    if (fmt or "v2") == "v1":
        return {"$schema": OPENCODE_SCHEMA, "mcp": {"recap": {"type": "local", "command": line, "enabled": True}}}
    # OpenCode 2 (its desktop app too). codemode false: recap's tools are on the model's own tool list
    # and not behind OpenCode's Code Mode, so a picture a tool returns (snapshot, show_image) reaches
    # the model as a picture, and a small free model calls the tools directly. skills: recap's
    # skills folder, which OpenCode lists by itself (the same texts read_skill returns).
    entry = {
        "$schema": OPENCODE_SCHEMA,
        "mcp": {"servers": {"recap": {"type": "local", "command": line, "codemode": False}}},
        "skills": [str(OPENCODE_SKILLS)],
    }
    if opencode_pictures():  # (the person's choice: OpenCode draws recap's view in the chat; experimental there)
        entry["experimental"] = {"mcp_apps": True}
    return entry


def client_text(client: str, root: Path | None, read_only: bool = False, fmt: str | None = None) -> str:
    """What to do by hand for an AI app: where its file is and what goes into it."""
    import json

    block = json.dumps(client_entry(client, root, read_only, fmt), indent=2)
    c = client_config(root, read_only)
    quoted = " ".join(json.dumps(a) for a in [c["command"], *c["args"]])
    if _client(client) == "claude-desktop":
        where = " or ".join(str(f) for f in client_files(client))
        return (
            "Claude Desktop, by hand (recap does this for you: recap mcp --connect claude-desktop). Quit it, put "
            f"this entry into {where} (Settings > Developer > Edit Config), start it again:\n{block}"
        )
    if client == "copilot":
        return (
            f"GitHub Copilot in VS Code, by hand: merge this into {client_files(client)[0]} (in VS Code: MCP: Add "
            f"Server > Global > Copilot Global), then reload VS Code:\n{block}"
        )
    if client == "opencode":
        return (
            f"OpenCode ({fmt or 'v2'} settings): merge this into {client_files(client)[0]} (every project) or "
            f"opencode.json in a project folder:\n{block}\n"
            f"or, with OpenCode 2: opencode mcp add recap --global -- {quoted}"
        )
    if client == "claude-code":
        return f"Claude Code:\n  claude mcp add recap -- {quoted}"
    return f"VS Code, older versions (.vscode/mcp.json in a folder, or MCP: Open User Configuration):\n{block}"


# ---- a plugin for Claude --------------------------------------------------------------------------
# Claude takes a plugin from one file (Customize > Plugins > Add plugin > Upload plugin): a zip with
# .claude-plugin/plugin.json, .mcp.json (recap's server, started on this computer) and recap's skills.
# recap writes that file for this computer and the person gives it to Claude: nothing is edited or
# opened behind their back. Claude starts a plugin's local server where it runs on the person's own
# computer (its desktop app); a chat in a web browser has the skills but not the tools.
PLUGIN_NAME = "recap.plugin"


def plugin_files(read_only: bool = False) -> dict[str, str]:
    """The plugin's files by their path in the zip (text)."""
    import json

    from recap.ai import SKILLS_DIR

    manifest = {
        "name": "recap",
        "version": __version__,
        "description": "Work with a recap workspace on this computer: its images, masks, results, settings, "
        "runs, analyses and notebooks.",
        "author": {"name": "Shane Buckley"},
    }
    files = {
        ".claude-plugin/plugin.json": json.dumps(manifest, indent=2) + "\n",
        ".mcp.json": json.dumps({"mcpServers": {"recap": client_config(None, read_only)}}, indent=2) + "\n",
        "README.md": PLUGIN_README.format(version=__version__, command=client_config(None, read_only)["command"]),
    }
    for d in sorted(SKILLS_DIR.iterdir()):
        if (d / "SKILL.md").is_file():
            files[f"skills/{d.name}/SKILL.md"] = (d / "SKILL.md").read_text(encoding="utf-8")
    return files


PLUGIN_README = """\
# recap for Claude

Made by recap {version} on this computer, for this computer.

- **Tools**: recap's own (`recap mcp`), started by Claude on this computer through `{command}`.
  They work on the workspace open in recap's app. Claude asks before each tool that changes something.
  Claude can be shown pictures of your images and masks (the tool show_image).
- **Skills**: how a workspace is organised, writing a module, writing a notebook.

The tools run where Claude runs on this computer (Claude's desktop app). In a web browser Claude
has the skills only.

Updating recap does not need a new plugin. After moving recap's settings folder, or on another
computer: save the plugin again there (recap: Menu > AI setup, or `recap mcp --plugin`).
"""


def default_plugin_path() -> Path:
    """Where recap saves the plugin: the person's Downloads folder (else recap's settings folder)."""
    from recap.usersettings import settings_path

    downloads = Path.home() / "Downloads"
    return (downloads if downloads.is_dir() else settings_path().parent) / PLUGIN_NAME


def write_plugin(path: Path | None = None, read_only: bool = False) -> Path:
    """Write recap's plugin for Claude (default: Downloads/recap.plugin). Returns its path."""
    import zipfile

    path = Path(path) if path else default_plugin_path()
    if path.is_dir():
        path = path / PLUGIN_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".recap-tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in plugin_files(read_only).items():
            z.writestr(name, text)
    tmp.replace(path)
    return path


def write_skills(folder: Path | None = None) -> list[Path]:
    """Write each of recap's skills as a file Claude takes by itself (<name>.skill: a zip of the
    skill's folder), in `folder` (default: Downloads/recap-skills). For Claude where a plugin cannot
    be uploaded: Settings > Capabilities > Skills > Upload skill, one file at a time. The skills are
    also read by the assistant itself through recap's tool read_skill, with nothing to upload."""
    import zipfile

    from recap.ai import SKILLS_DIR

    folder = Path(folder) if folder else default_plugin_path().parent / "recap-skills"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for d in sorted(SKILLS_DIR.iterdir()):
        if not (d / "SKILL.md").is_file():
            continue
        path = folder / f"{d.name}.skill"
        tmp = path.with_name(path.name + ".recap-tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(d.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts:
                    z.write(f, f"{d.name}/{f.relative_to(d).as_posix()}")
        tmp.replace(path)
        out.append(path)
    from recap.ai import science

    extra = folder / "science"  # (general science skills, from Scientific Agent Skills: recap.ai.science)
    extra.mkdir(exist_ok=True)
    for name, d in science.folders().items():
        if name not in science.bundled():
            continue  # (the whole collection, where fetched, is not written out again: upload from its folder)
        path = extra / f"{name}.skill"
        tmp = path.with_name(path.name + ".recap-tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(d.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts:
                    z.write(f, f"{d.name}/{f.relative_to(d).as_posix()}")
        tmp.replace(path)
    return out


def show_in_folder(path: Path) -> bool:
    """Open the file manager on a file's folder (Windows and Mac: with the file selected)."""
    import shutil
    import subprocess

    try:
        if _system() == "windows":
            subprocess.Popen(["explorer.exe", f"/select,{path}"])  # noqa: S603, S607
        elif _system() == "mac":
            subprocess.run(["open", "-R", str(path)], check=True, timeout=30)
        else:
            if not shutil.which("xdg-open"):
                return False
            subprocess.Popen(["xdg-open", str(path.parent)])  # noqa: S603, S607
    except (OSError, subprocess.SubprocessError):
        return False
    return True


# ---- a Claude Desktop extension (the older way) -------------------------------------------------------------------
# Claude Desktop installs a local MCP server from one file (.mcpb: a zip with a manifest.json) through
# its own window: the person sees what it is, presses Install, and can change its settings or remove
# it under Settings > Extensions. Nobody edits a settings file, and it does not matter where Claude
# Desktop keeps its files. recap writes that file for this computer (it names this recap's launcher)
# and opens it.
EXTENSION_NAME = "recap-for-claude-desktop.mcpb"
READ_ONLY_ENV = "RECAP_MCP_READ_ONLY"  # "true": as --read-only (set by the extension's own setting)


def extension_manifest(root: Path | None = None, read_only: bool = False) -> dict:
    """The extension's manifest.json (MCPB manifest 0.3). The workspace and "only look" are settings
    of the extension in Claude Desktop, with what was chosen here as their defaults. The command is
    this recap's launcher by its full path: nothing inside the extension has to be found again."""
    import sys

    c = client_config(None)
    workspace = {
        "type": "directory",
        "title": "Workspace",
        "description": "The recap workspace to open (the folder with recap.yaml). Empty: ask Claude to open one.",
        "required": False,
    }
    if root is not None:
        workspace["default"] = str(Path(root).resolve())
    return {
        "manifest_version": "0.3",
        "name": "recap",
        "display_name": "recap",
        "version": __version__,
        "description": "Work with a recap workspace: its images, masks, results, settings, runs and analyses.",
        "author": {"name": "Shane Buckley"},
        "icon": "icon.png",
        "server": {
            "type": "binary",
            "entry_point": "server/recap-mcp.cmd" if _system() == "windows" else "server/recap-mcp.sh",
            "mcp_config": {
                "command": c["command"],
                "args": [*c["args"], "${user_config.workspace}"],
                "env": {READ_ONLY_ENV: "${user_config.read_only}"},
            },
        },
        "user_config": {
            "workspace": workspace,
            "read_only": {
                "type": "boolean",
                "title": "Only look",
                "description": "Leave out recap's tools that change settings, run images or write files.",
                "default": bool(read_only),
            },
        },
        "compatibility": {"platforms": [{"windows": "win32", "mac": "darwin"}.get(_system(), sys.platform)]},
    }


def write_extension(path: Path | None = None, root: Path | None = None, read_only: bool = False) -> Path:
    """Write the extension file (default: in recap's settings folder). Returns its path."""
    import json
    import zipfile
    from importlib import resources

    from recap.usersettings import settings_path

    path = Path(path) if path else settings_path().parent / EXTENSION_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = extension_manifest(root, read_only)
    c = manifest["server"]["mcp_config"]
    words = [c["command"], *c["args"][:-1]]
    if _system() == "windows":  # (the same start as a script, for people and for the manifest's entry_point)
        script = "@echo off\r\n" + " ".join(f'"{w}"' for w in words) + " %*\r\n"
    else:
        script = "#!/bin/sh\nexec " + " ".join("'" + w.replace("'", "'\\''") + "'" for w in words) + ' "$@"\n'
    tmp = path.with_name(path.name + ".recap-tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
        z.writestr("icon.png", (resources.files("recap") / "assets" / "recap.png").read_bytes())
        info = zipfile.ZipInfo(manifest["server"]["entry_point"])
        info.external_attr = 0o755 << 16
        z.writestr(info, script)
    tmp.replace(path)
    return path


def open_file(path: Path) -> bool:
    """Open a file with the program this computer uses for it (an .mcpb: Claude Desktop). False when
    nothing opens it."""
    import os
    import shutil
    import subprocess

    try:
        if _system() == "windows":
            os.startfile(str(path))  # noqa: S606  (the person's own file association)
        elif _system() == "mac":
            subprocess.run(["open", str(path)], check=True, timeout=30)
        else:
            if not shutil.which("xdg-open"):
                return False
            subprocess.run(["xdg-open", str(path)], check=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def _claude_package(file: Path) -> Path | None:
    """The folder of Claude Desktop's Windows package that a settings file belongs to
    (.../Packages/Claude_*/LocalCache/Roaming/Claude/<file>), if that package is installed."""
    up = file.parents
    ok = len(up) > 4 and up[4].name == "Packages" and up[3].name.startswith("Claude_") and up[3].is_dir()
    return up[3] if ok else None


def _claude_there(file: Path) -> bool:
    """Whether the Claude Desktop this settings file belongs to is on this computer: its settings
    folder exists, or (Windows package) the package's folder does and the rest can be made."""
    return file.parent.is_dir() or _claude_package(file) is not None


def claude_desktop_found() -> bool:
    """Whether Claude Desktop looks installed for this user (a settings folder, or its Windows package)."""
    return any(_claude_there(f) for f in client_files("claude-desktop"))


def add_to_claude_desktop(root: Path | None = None, read_only: bool = False, opener=None) -> tuple[Path, bool]:
    """Write the extension and hand it to Claude Desktop (its install window opens). Returns the
    file and whether something opened it."""
    path = write_extension(None, root, read_only)
    return path, bool((opener or open_file)(path))


# ---- recap's entry in an AI app's settings file: found, backed up, old ones removed, written ------------
def _is_recap(key: str, entry) -> bool:
    """Whether a server entry of an AI app's settings is recap's: by its name (recap, recap-5.16,
    recap_old, ...) or by what it starts (a program or script named recap, followed by `mcp`; or
    `-m recap ... mcp`). An entry of an older recap version points at a folder that an update may have
    removed, and two recap entries give the app every tool twice: both are taken out before the
    current entry is written."""
    import re

    if re.fullmatch(r"recap([ ._-].*)?", str(key).strip().lower()):
        return True
    if not isinstance(entry, dict):
        return False
    cmd = entry.get("command")
    line = [str(c) for c in (cmd if isinstance(cmd, list) else [cmd, *(entry.get("args") or [])]) if c]
    for i, token in enumerate(line):
        name = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
        stem = name.rsplit(".", 1)[0] if name.rsplit(".", 1)[-1] in ("exe", "cmd", "bat", "sh", "py") else name
        if "mcp" in line[i + 1 :] and (stem == "recap" or (token == "-m" and line[i + 1 : i + 2] == ["recap"])):
            return True
    return False


def _places(client: str, data: dict, make: bool = False) -> list[dict]:
    """The objects of a settings file that hold MCP servers by name (made if `make`)."""
    if client == "opencode":
        mcp = data.setdefault("mcp", {}) if make else data.get("mcp")
        if not isinstance(mcp, dict):
            return []
        servers = mcp.get("servers")
        v2 = isinstance(servers, dict) and "type" not in servers and "command" not in servers
        return [mcp, servers] if v2 else [mcp]
    key = "servers" if client == "vscode" else "mcpServers"
    place = data.setdefault(key, {}) if make else data.get(key)
    return [place] if isinstance(place, dict) else []


def _take_out(client: str, data: dict) -> list[str]:
    """Remove every entry of recap's from a settings object. Returns their names."""
    gone = []
    for place in _places(client, data):
        for key in [k for k, v in place.items() if k != "servers" or client != "opencode" if _is_recap(k, v)]:
            del place[key]
            gone.append(key)
    exp = data.get("experimental") if client == "opencode" else None
    if isinstance(exp, dict) and exp.get("mcp_apps") and _mark_mcp_apps():  # (the setting recap switched on)
        exp.pop("mcp_apps", None)
        if not exp:
            del data["experimental"]
        _mark_mcp_apps(False)
        gone.append("recap's pictures in the chat")
    elif client == "opencode" and not (isinstance(exp, dict) and exp.get("mcp_apps")) and _mark_mcp_apps():
        _mark_mcp_apps(False)  # (the person took the setting out themselves: it is no longer recap's)
    if client == "opencode" and isinstance(data.get("skills"), list):  # (recap's skills folder, OpenCode 2)
        kept = [s for s in data["skills"] if not _is_recap_skills(s)]
        if len(kept) != len(data["skills"]):
            data["skills"] = kept
            if not kept:
                del data["skills"]
            gone.append("recap's skills folder")
    return gone


def vscode_profile_files() -> list[Path]:
    """VS Code's older per-user mcp.json files that exist on this computer (VS Code and Insiders)."""
    import os

    home = Path.home()
    base = {
        "windows": Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming"),
        "mac": home / "Library" / "Application Support",
        "linux": Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config"),
    }[_system()]
    return [f for f in (base / n / "User" / "mcp.json" for n in ("Code", "Code - Insiders")) if f.is_file()]


def claude_desktop_active() -> Path | None:
    """The settings file of the Claude Desktop that is in use on this computer: of the folders that
    exist, the one something was last written in (the app writes its own files and logs there). None
    if Claude Desktop has no settings folder here (not installed, or never started)."""

    def last(folder: Path) -> float:
        try:
            return max([folder.stat().st_mtime, *(f.stat().st_mtime for f in folder.iterdir())])
        except OSError:
            return 0.0

    def used(file: Path) -> float:  # (a package whose settings folder is not made yet: the package's own)
        return last(file.parent) if file.parent.is_dir() else last(_claude_package(file) or file.parent)

    found = [f for f in client_files("claude-desktop") if _claude_there(f)]
    return max(found, key=used) if found else None


def claude_desktop_installs() -> list[Path]:
    """The settings file of every Claude Desktop found on this computer, the one last used first."""
    active = claude_desktop_active()
    found = [f for f in client_files("claude-desktop") if _claude_there(f)]
    return ([active] if active else []) + [f for f in found if f != active]


def claude_desktop_label(file: Path) -> str:
    """Which install a settings file belongs to, in words."""
    if _claude_package(file) is not None:
        return "Claude from the Microsoft Store, WinGet or claude-setup.exe"
    return "Claude from the older installer" if _system() == "windows" else "Claude Desktop"


def claude_desktop_running() -> bool | None:
    """Whether Claude Desktop is running now (None: recap could not tell)."""
    import subprocess

    try:
        if _system() == "windows":
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq claude.exe", "/NH"], capture_output=True, text=True, timeout=10
            ).stdout
            return "claude.exe" in out.lower()
        if _system() == "mac":
            return subprocess.run(["pgrep", "-x", "Claude"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def claude_extension_folders() -> list[Path]:
    """Folders of recap's older extension (.mcpb) inside Claude Desktop's settings folders, if any."""
    out = []
    for f in client_files("claude-desktop"):
        for ext in f.parent.glob("Claude Extensions*") if f.parent.is_dir() else []:
            out += [p for p in ext.iterdir() if p.is_dir() and "recap" in p.name.lower()]
    return out


class Setup:
    """What recap did to an AI app's settings: for each file, whether it changed, the copy kept of
    it and the old recap entries taken out; and what the person does next."""

    def __init__(self, client: str):
        self.client = client
        self.files: list[Path] = []  # written (or already right)
        self.changed: dict[Path, bool] = {}
        self.backups: dict[Path, Path | None] = {}
        self.removed: dict[Path, list[str]] = {}  # old entries of recap's taken out (other than "recap")
        self.active: Path | None = None  # Claude Desktop: the file of the app in use
        self.notes: list[str] = []
        self.steps: list[str] = []  # what the person does next, in order

    def lines(self) -> list[str]:
        out = []
        for f in self.files:
            mark = " (the Claude Desktop in use)" if f == self.active and len(self.files) > 1 else ""
            if not self.changed.get(f):
                out.append(f"{f}{mark}: recap's entry was already right; nothing changed.")
                continue
            out.append(f"recap added to {f}{mark}")
            if self.backups.get(f):
                out.append(f"  the file as it was: {self.backups[f]}")
            if self.removed.get(f):
                out.append(f"  old recap entries taken out: {', '.join(self.removed[f])}")
        return out + self.notes

    def text(self) -> str:
        steps = [f"{i}. {s}" for i, s in enumerate(self.steps, 1)]
        return "\n".join([*self.lines(), *(["Next:"] if steps else []), *steps])

    def html(self) -> str:
        from html import escape

        steps = "".join(f"<li>{escape(s)}</li>" for s in self.steps)
        return "<br>".join(escape(line) for line in self.lines()) + (f"<ol>{steps}</ol>" if steps else "")


def setup(
    client: str, root: Path | None = None, read_only: bool = False, fmt: str | None = None, only: Path | None = None
) -> Setup:
    """Put recap's server into an AI app's own settings file (CONNECT): the file is found (Claude
    Desktop: every settings folder it has here; the one in use is named), a copy of it is kept, every
    old entry of recap's is taken out, the current one is written and read back; everything else in
    the file stays. only: of several Claude Desktops found, the one settings file to write (one of
    claude_desktop_installs()). RecapError, with what to do, when the file cannot be found or is not
    plain JSON."""
    import copy

    out = Setup(_client(client))
    files = client_files(client)
    if client == "claude-desktop":
        looked = files
        files = [f for f in files if _claude_there(f)]
        if not files:
            raise RecapError(
                "recap found no Claude Desktop settings folder on this computer (looked for "
                + " and ".join(str(f.parent) for f in looked)
                + "). Install Claude Desktop, start it once and sign in, then do this again."
            )
        out.active = claude_desktop_active()
        if only is not None:
            if Path(only) not in files:
                raise RecapError(f"{only} is not the settings file of a Claude Desktop found on this computer.")
            files = [Path(only)]
    for path in files:
        data = _read_json(path)
        before = copy.deepcopy(data)
        use = fmt or (opencode_format(data) if client == "opencode" else None)
        entry = client_entry(client, root, read_only, use)
        own = ("recap", "recap's skills folder", "recap's pictures in the chat")
        out.removed[path] = [k for k in _take_out(client, data) if k not in own]
        if client == "opencode":
            data.setdefault("$schema", OPENCODE_SCHEMA)
            mcp = data.setdefault("mcp", {})
            if use == "v1":
                mcp["recap"] = entry["mcp"]["recap"]
            else:
                mcp.setdefault("servers", {})["recap"] = entry["mcp"]["servers"]["recap"]
                if isinstance(data.get("skills", []), list):  # (v2's list; an older {paths, urls} is left alone)
                    data["skills"] = [s for s in data.get("skills", []) if not _is_recap_skills(s)] + entry["skills"]
                exp = data.get("experimental")
                if opencode_pictures() and isinstance(exp if exp is not None else {}, dict):
                    if not (exp or {}).get("mcp_apps"):  # (recap remembers it put it in, to take out only that)
                        data.setdefault("experimental", {})["mcp_apps"] = True
                        _mark_mcp_apps(True)
        else:
            data.setdefault("mcpServers", {})["recap"] = entry["mcpServers"]["recap"]
        out.changed[path] = data != before or not path.is_file()
        out.backups[path] = _write_json(path, data) if out.changed[path] else None
        out.files.append(path)
    c = client_config(None)
    launcher = Path(c["args"][1] if c["command"] == "cmd.exe" else c["command"])
    if not launcher.exists():
        out.notes.append(f"Note: recap's launcher {launcher} does not exist yet; install recap with its installer.")
    if client == "copilot":
        for path in vscode_profile_files():  # (an older entry there would show recap's tools twice)
            try:
                data = _read_json(path)
            except RecapError:
                out.notes.append(f"{path} may hold an older recap entry; recap could not read it (comments).")
                continue
            gone = _take_out("vscode", data)
            if gone:
                backup = _write_json(path, data)
                out.notes.append(f"Older recap entries taken out of {path}: {', '.join(gone)} (copy: {backup})")
        out.steps = [
            "In VS Code, sign in to GitHub with the account that has Copilot (students: GitHub Education).",
            "Reload VS Code: Ctrl+Shift+P (Mac: Cmd+Shift+P), then 'Developer: Reload Window'.",
            "Open Copilot Chat, choose Agent, and ask: 'What is open in recap?'. Allow recap's tools when asked.",
            "If recap is missing: Ctrl+Shift+P, 'MCP: List Servers', choose recap, Start (its output shows why not).",
        ]
    elif client == "claude-desktop":
        if claude_extension_folders():
            out.notes.append(
                "recap's older extension is also installed in Claude Desktop: remove it there (Settings > "
                "Extensions > recap > Uninstall), or every tool appears twice."
            )
        running = claude_desktop_running()
        quit_how = (
            "right-click Claude's icon in the system tray (bottom right, perhaps under the ^ arrow) and choose Quit"
            if _system() == "windows"
            else "choose Claude > Quit Claude (Cmd+Q)"
            if _system() == "mac"
            else "quit it from its menu or tray icon"
        )
        out.steps = [
            ("Claude Desktop is running now. " if running else "")
            + f"Quit Claude Desktop completely: {quit_how}. Closing its window is not enough.",
            "Start Claude Desktop again.",
            "In a new chat, ask: 'What is open in recap?'. Allow recap's tools when Claude asks.",
            "If recap is missing: Settings > Developer lists recap with its error, and Open Logs Folder has "
            "mcp-server-recap.log.",
        ]
    else:
        out.steps = [
            "Quit OpenCode (its desktop app or the terminal one) and start it again; recap's Assistant button "
            "opens it on the workspace.",
            "In a new session, ask: 'What is open in recap?'. recap's tools are in its list (Settings > MCP shows "
            "recap as connected), and its skills are listed too.",
            "Ready-worded requests are slash commands there: /recap:masks, /recap:check, /recap:snapshot, "
            "/recap:analysis, /recap:module, /recap:notebook.",
            (
                "recap's pictures are drawn in the chat (OpenCode's experimental setting mcp_apps is on; OpenCode 2.5 "
                "or newer; an older OpenCode 2 ignores the setting, and the pictures are then only files). "
                if opencode_pictures()
                else "OpenCode's chat does not show a picture a tool returns: "
                "snapshots and regions are in the workspace's snapshots folder. AI setup switches on drawing them "
                "in the chat (experimental, OpenCode 2.5 or newer). "
            ),
            "Free models: choose one in OpenCode's model list. Choose one that takes pictures if you want it to "
            "look at masks; one that does not can still run counts, analyses and notebooks.",
        ]
    return out


def connect(client: str, root: Path | None = None, read_only: bool = False, fmt: str | None = None) -> list[Path]:
    """As setup(); returns only the files."""
    return setup(client, root, read_only, fmt).files


def disconnect(client: str) -> list[Path]:
    """Take recap's server (every entry of recap's) out of an AI app's settings. Returns the files changed."""
    changed = []
    for path in client_files(client):
        data = _read_json(path)
        if _take_out(client, data):
            _write_json(path, data)
            changed.append(path)
    return changed


def connected(client: str) -> list[tuple[Path, str]]:
    """Where an AI app already has recap's server: [(file, the command it starts)]."""
    out = []
    for path in client_files(client):
        try:
            data = _read_json(path)
        except RecapError:
            continue
        mcp = data.get("mcp") if isinstance(data.get("mcp"), dict) else {}
        for place in (data.get("mcpServers"), mcp, mcp.get("servers")):
            e = place.get("recap") if isinstance(place, dict) else None
            if isinstance(e, dict) and e.get("command"):
                cmd = e["command"] if isinstance(e["command"], list) else [e["command"], *(e.get("args") or [])]
                out.append((path, " ".join(str(c) for c in cmd)))
                break
    return out
