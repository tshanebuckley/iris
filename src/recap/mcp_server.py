"""recap as an MCP server: AI assistants (Claude Desktop, Claude Code, VS Code Copilot, any MCP
client) work with a recap workspace through the same tools as recap's own assistant
(recap.ai.tools): look at images, counts and settings, run images, run analyses (spots,
colocalization, localization...), and read recap's skills.

    recap mcp [WORKSPACE]            serve over stdio (what a client starts)
    recap mcp --read-only            no tool that changes settings or counts images
    recap mcp --config               print the configuration to give a client

Who decides what: the client asks the person before each call of a tool that changes something
(each tool says whether it is read-only, so clients can tell); recap's data policy still decides
whether pixels may leave the computer (image_preview: refused under "numbers only"; otherwise the
client's own approval of the call is the person's yes). Nothing goes anywhere else.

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
settings, counts, manual counts and corrected masks.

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
   it before saving it. The person opens them with the app's Results button or
   `recap notebook NAME`.
5. New image processing (another way of segmenting or counting, a new per-image measurement) is a
   module: create_module_draft, write_draft_file, test_draft (the skill write-a-module). A person
   enables it (Modules > Drafts, or `recap ai drafts enable NAME`); then it runs like recap's own.

6. Anything else recap's command line does: recap_command (["status"], ["report"],
   ["COMMAND", "--help"]); it runs in the workspace's folder.

Rules: report numbers that tools returned; never invent values. Settings changes and runs need
the person's approval. Channels are named by role (dapi, icp8, marker) or number: check
get_settings or image_statistics before choosing. The skills (resources recap://skills/...)
explain recap's methods and good practice; read the relevant one before advising.
"""

READ = {"read_only_hint": True, "open_world_hint": False}
WRITES_RESULTS = {"read_only_hint": False, "destructive_hint": False, "idempotent_hint": True, "open_world_hint": False}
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
    # notebooks: analyses that combine and plot results (checked, then saved; the old version kept)
    "list_notebooks": READ,
    "read_notebook": READ,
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
CHANGING = {"change_settings", "run_images", "write_notebook", "create_module_draft", "edit_module",
            "write_draft_file", "test_draft", "recap_command"}  # fmt: skip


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
        if root is not None:
            self.open(root)

    def open(self, root: Path) -> dict:
        from recap.ai import config, tools
        from recap.counts import default_counter_name
        from recap.workspace import Workspace

        root = Path(root).expanduser().resolve()
        if not (root / "recap.yaml").is_file():
            raise RecapError(f"{root} is not a recap workspace (no recap.yaml): `recap init` makes one")
        ws = Workspace(root)
        policy = config.load().policy or "numbers"  # (not chosen yet: the safe default)
        self.root, self._deps = (
            root,
            tools.Deps(ws=ws, policy=policy, allow_preview=lambda image: True, who=default_counter_name()),
        )
        return {"workspace": str(root), "data_policy": policy}

    @property
    def deps(self):
        if self._deps is None:
            raise RecapError("no workspace is open: call open_workspace with the folder of a recap workspace")
        return self._deps


def _quiet(fn):
    """Run a tool with recap's own printing sent to stderr (stdout carries the protocol), and recap's
    own errors (an unknown image, a bad value...) given back as the tool's error message, which the
    AI reads and can act on (anything else would be reported as a crash of the server)."""
    from mcp.server.mcpserver.exceptions import ToolError

    @functools.wraps(fn)
    def run(*a, **k):
        with contextlib.redirect_stdout(sys.stderr):
            try:
                return fn(*a, **k)
            except (RecapError, ValueError, KeyError, FileNotFoundError) as e:
                raise ToolError(str(e)) from e

    return run


def _wrap(name: str, session: Session):
    """The shared tool `name` as an MCP tool: same parameters without ctx, same docstring."""
    from recap.ai import tools

    fn = getattr(tools, name)
    hints = typing.get_type_hints(fn)
    params = [p.replace(annotation=hints.get(p.name, Any)) for p in list(inspect.signature(fn).parameters.values())[1:]]

    def call(**kwargs):
        out = fn(_Ctx(session.deps), **kwargs)
        return _image(out) if name == "image_preview" else out

    call.__name__, call.__doc__ = name, fn.__doc__
    call.__signature__ = inspect.Signature(params, return_annotation=hints.get("return", Any))
    return _quiet(call)


def _image(out):
    """image_preview's picture as MCP image content (its refusals stay text)."""
    if isinstance(out, str):
        return out
    from mcp.server.mcpserver import Image

    return Image(data=out.data, format="png")


def build_server(root: Path | None = None, read_only: bool = False):
    """The MCP server for a workspace (root), with every shared tool (or the read-only ones)."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    session = Session(root)
    server = MCPServer(name="recap", title="recap", instructions=INSTRUCTIONS, version=__version__)
    for name, hint in TOOLS.items():
        if read_only and name in CHANGING:
            continue
        server.tool(name=name, annotations=ToolAnnotations(**hint))(_wrap(name, session))

    @server.tool(annotations=ToolAnnotations(**READ))
    @_quiet
    def image_preview(image: str, max_size: int = 512):
        """A small picture of an image (DAPI blue, ICP8 green, marker red), if the person's data
        policy allows images (it may be numbers only). Your client asks the person first."""
        from recap.ai import tools

        return _image(tools.image_preview(_Ctx(session.deps), image, max_size))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
    @_quiet
    def open_workspace(folder: str) -> dict:
        """Work on another recap workspace (a folder with a recap.yaml). Returns its path and the
        person's data policy."""
        return session.open(Path(folder))

    _skill_resources(server, session)
    return server


def _skill_resources(server, session: Session) -> None:
    """recap's skills (and those of the workspace's modules) as resources recap://skills/<name>."""
    from recap.ai.agent import SKILLS_DIR

    folders = {d.name: d for d in SKILLS_DIR.iterdir() if (d / "SKILL.md").is_file()}
    if session.root is not None:
        from recap.modules.manager import ModuleManager

        try:
            for mod, lm in ModuleManager(session.root).load_all().items():
                sd = lm.skills_dir()
                for d in sorted(sd.iterdir()) if sd else []:
                    if (d / "SKILL.md").is_file():
                        folders[f"{mod}-{d.name}"] = d
        except RecapError:
            pass
    for name, d in sorted(folders.items()):
        text = (d / "SKILL.md").read_text(encoding="utf-8")
        lines = [ln for ln in text.splitlines() if ln.startswith("description:")]
        desc = lines[0].split(":", 1)[1].strip().strip('"') if lines else ""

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
    build_server(root, read_only=read_only).run("stdio")


def client_config(root: Path | None, read_only: bool = False) -> dict:
    """What a client needs to start this server: the command and its arguments, through recap's
    launcher like the desktop icon (installed copy: its launcher; pixi checkout: pixi run; else
    this Python)."""
    from recap.desktop import launch_command

    argv = launch_command().argv[:-1]  # (without "gui")
    argv += ["mcp"] + ([str(Path(root).resolve())] if root else []) + (["--read-only"] if read_only else [])
    return {"command": argv[0], "args": argv[1:]}
