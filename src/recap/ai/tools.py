"""recap's tools for AI apps (given to them by recap.mcp_server): what they can look at and do in a workspace.

Tools return numbers and text; show_image returns a picture of an image and its masks (recap's
data policy was removed in 5.20: what the AI app is given is what its tools return).
The AI app asks the person before each call of a tool that changes the workspace (settings, runs;
recap.mcp_server marks them). Module drafts are enabled by a person (Modules > Drafts), unless they
chose automatic enabling for that draft.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from recap import agentwork
from recap.ai import drafts
from recap.compat import read_table
from recap.errors import RecapError


@dataclass
class Deps:
    ws: Any  # recap.workspace.Workspace
    who: str | None = None
    # asks the person, when a draft is started: enable it automatically once its tests pass?
    # (name, title, what it does, the module it changes or None) -> bool
    decide_draft: Callable[[str, str, str, str | None], bool] = field(default=lambda *a: False)


class RunContext:
    """What a tool is called with: `deps` (the workspace) and whether the person
    approved this call (recap.mcp_server's calls are: the AI app asked them)."""

    deps: Deps
    tool_call_approved: bool = True

    def __class_getitem__(cls, item):
        return cls


class ApprovalRequired(RecapError):
    """The person has to approve this call first."""


@dataclass
class Image:
    """A picture a tool returns: its bytes (a JPEG where it is only looked at: smaller, so faster
    to send and read; a PNG otherwise)."""

    data: bytes
    media_type: str = "image/png"
    note: str = ""  # what to say with it (a snapshot: where its file is, what it shows)


class WithPicture(dict):
    """A tool's answer (a dict, as before) that comes with pictures of the masks as they are now
    (`images`; `image`: the first): recap.mcp_server sends the answer and the pictures, so the
    assistant needs no call of its own to look."""

    images: list[Image]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.images = []

    @property
    def image(self) -> Image | None:
        return self.images[0] if self.images else None


NEEDS_APPROVAL: set[str] = set()  # tools that change something


# The tools that change nothing in the workspace. Every other tool says, when it is done, that
# something changed (recap.busy.note_change): the app looks once a second and shows things as they
# are now, so what an assistant does is seen without the person doing anything. A new tool is
# taken to change something unless it is named here.
ONLY_READS = frozenset({
    "workspace_overview", "list_images", "image_summary", "get_settings", "nucleus_statistics", "image_statistics",
    "snapshot_options", "image_preview", "image_files", "image_plan", "mask_work_status", "list_nuclei", "show_image",
    "regions_to_check", "wait_for_review", "list_modules", "describe_analyses", "read_module_file", "read_draft_file",
    "list_drafts", "list_notebooks", "read_notebook", "data_dictionary", "open_notebook", "test_draft", "snapshot",
})  # fmt: skip
DID = {  # what a tool did, in words for the app's status line
    "set_plan": "changed what is ticked for {image}",
    "run_analysis": "ran the analysis {module} / {analysis}",
    "change_settings": "changed settings",
    "run_images": "counted images",
    "start_mask_work": "started on {image}",
    "segment_nuclei": "found the nuclei of {image} again",
    "edit_masks": "changed the masks of {image}",
    "set_icp8_threshold": "set the ICP8+ threshold of {image}",
    "submit_step": "handed a step of {image} over",
    "write_notebook": "wrote a notebook",
    "create_module_draft": "started a module",
    "edit_module": "started changing a module",
    "write_draft_file": "wrote a file of a module it is making",
    "recap_command": "ran a recap command",
}


def _says_it_changed(f):
    """The tool, saying when it is done (also when it stopped half-way with an error) that something
    in the workspace changed."""
    import functools

    @functools.wraps(f)
    def run(ctx, *args, **kwargs):
        try:
            return f(ctx, *args, **kwargs)
        finally:
            try:
                from recap import busy

                names = dict(zip(list(inspect.signature(f).parameters)[1:], args, strict=False)) | kwargs
                what = DID.get(f.__name__, f.__name__.replace("_", " "))
                try:
                    what = what.format_map({k: v for k, v in names.items() if isinstance(v, (str, int, float))})
                except (KeyError, IndexError, ValueError):
                    what = what.split(" {")[0].split(" of {")[0]
                busy.note_change(ctx.deps.ws, what)
            except Exception:  # noqa: BLE001  (a note that could not be written never fails a tool)
                pass

    return run


class _Tools:
    """Marks recap's tools (and those that need the person's approval)."""

    def tool(self, fn=None, requires_approval: bool = False):
        def wrap(f):
            if requires_approval:
                NEEDS_APPROVAL.add(f.__name__)
            return f if f.__name__ in ONLY_READS else _says_it_changed(f)

        return wrap(fn) if fn is not None else wrap


toolset_builder = _Tools()


DRAFT_QUESTION = "When it is finished and its tests pass, enable it automatically?"


def describe_draft(name: str, title: str, what: str, revises: str | None) -> str:
    """The question asked when the assistant starts writing (or changing) a module."""
    head = (
        f"The assistant is changing the module {name} ({title}): {what}"
        if revises
        else f"The assistant is writing a new module, {name} ({title}): {what}"
    )
    return (
        f"{head}\n\n{DRAFT_QUESTION}\n\n"
        "Yes: once its tests pass it is enabled (as a new version) and can be run on your images; you need "
        "not read its code. Its code runs on this computer with your permissions.\n"
        "No: you review it first (Modules > Drafts > Review) and enable it yourself; its tests run only "
        "when you allow it.\n\nYou can change this later in Modules > Drafts."
    )


def describe_request(tool: str, args: dict) -> str:
    """What a tool that needs approval will do, in words for the person."""
    if tool == "change_settings":
        where = f"image {args.get('image') or args.get('target') or '?'}"
        values = ", ".join(f"{k} = {v}" for k, v in (args.get("values") or {}).items())
        reason = f" (reason: {args['reason']})" if args.get("reason") else ""
        return f"change settings ({where}): {values}{reason}"
    if tool == "run_images":
        what = ", ".join(args["images"]) if args.get("images") else "every out-of-date image"
        return f"run recap on {what}" + (f" with the method {args['method']}" if args.get("method") else "")
    if tool == "test_draft":
        return (
            f"run the tests of its draft module {args.get('name')}. This runs code the assistant wrote, on this "
            "computer, with your permissions. To read it first: Modules > Drafts > Review."
        )
    if tool == "recap_command":
        return f"run `recap {' '.join(str(a) for a in args.get('args') or [])}` in this workspace's folder"
    if tool == "write_notebook":
        lines = len(str(args.get("content", "")).splitlines())
        return (
            f"write the notebook {args.get('name')} ({lines} lines) into the workspace's notebooks/ folder. recap "
            "runs it once to check it (its code runs on this computer); the version it replaces is kept."
        )
    return f"use {tool} with {args}"


def _sha(ws, image: str) -> str:
    sha = ws.sha_named(image)  # (not the whole list of images: this is asked in every call)
    if sha is None:
        raise RecapError(f"no image {image!r} in this workspace (list_images shows them)")
    return sha


def _round(v):
    if isinstance(v, float | np.floating):
        return round(float(v), 4)
    return v.item() if hasattr(v, "item") else v


@toolset_builder.tool
def workspace_overview(ctx: RunContext[Deps]) -> dict:
    """The workspace: how many images in each state (of the active counting method) and batch,
    its modules, its counting methods and which one is active."""
    from recap.modules.manager import ModuleManager

    ws = ctx.deps.ws
    rows = ws.status()
    states, batches = {}, {}
    for r in rows:
        states[r["state"]] = states.get(r["state"], 0) + 1
        batches[r.get("batch") or "(none)"] = batches.get(r.get("batch") or "(none)", 0) + 1
    mm = ModuleManager(ws.root)
    return {
        "workspace": ws.root.name,
        "images": len(rows),
        "states": states,
        "batches": batches,
        "active_method": mm.shown(),
        "default_method": mm.default_method(),
        "methods": [m.id for m in mm.methods()],
        "modules": [m["name"] for m in mm.status()],
        "agent_work": {d["image"]: d["status"] for d in agentwork.all_states(ws).values()},
        # what the person asked for with recap's "Ask the assistant" button, if it is not started yet
        "request_from_the_person": agentwork.request(ws),
    }


@toolset_builder.tool
def list_images(
    ctx: RunContext[Deps],
    state: str | None = None,
    batch: str | None = None,
    limit: int = 100,
    method: str | None = None,
) -> list[dict]:
    """Images with their batch, stains, metadata (strain, MOI, age... as the lab entered them; set with
    change_settings and metadata.<field> keys), state, counts and the step each is at, for one
    method (default: the active one; each method keeps its own counts and states).
    state: 'up to date', 'out of date', 'not run', 'ignored'."""
    out = []
    for r in ctx.deps.ws.status(method):
        if (state and r["state"] != state) or (batch and r.get("batch") != batch):
            continue
        out.append(
            {
                k: r.get(k)
                for k in (
                    "name",
                    "batch",
                    "stains",
                    "metadata",
                    "state",
                    "n_nuclei",
                    "n_icp8_pos",
                    "review",
                    "qc_flags",
                )
            }
        )
    return out[:limit]


@toolset_builder.tool
def image_summary(ctx: RunContext[Deps], image: str) -> dict:
    """One image: recap's latest counts and QC flags, whether its masks are approved, corrected masks,
    where its settings come from, and its last results."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    info = ws.image(sha)
    res = ws.resolve(sha)
    row = next(iter(ws.status(only=[sha])))
    return {
        "image": image,
        "batch": row.get("batch"),
        "state": row["state"],
        "results": [
            {k: r.get(k) for k in ("run_id", "n_nuclei", "n_icp8_pos", "n_nuclei_low", "n_nuclei_high", "qc_flags")}
            for r in info["results"][-3:]
        ],
        "masks": row.get("review"),  # approved (corrected) | approved (automatic) | not reviewed | None
        "approved_counts": row.get("approved_counts"),
        "corrected_masks": len(info["masks"]),
        "settings_from": res.sources if hasattr(res, "sources") else {},
        "own_settings_reason": getattr(res, "reason", None),
    }


@toolset_builder.tool
def get_settings(ctx: RunContext[Deps], image: str | None = None) -> dict:
    """The settings an image uses (with each value's level: workspace, batch or image), or the
    workspace's settings (recap.yaml) without an image."""
    ws = ctx.deps.ws
    if image is None:
        return ws.settings().model_dump(mode="json")
    res = ws.resolve(_sha(ws, image))
    return {"settings": res.cfg.model_dump(mode="json"), "from": res.sources}


@toolset_builder.tool(requires_approval=True)
def change_settings(ctx: RunContext[Deps], image: str, values: dict[str, Any], reason: str = "") -> str:
    """Change one image's own settings (the person approves first). values: {"filters.min_area": 50}
    (get_settings lists them). Settings belong to the image: there is no workspace or batch level to
    change. The image becomes out of date; it is counted again when someone runs it (in the mask
    loop use segment_nuclei, which does both)."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    cfg = agentwork.set_values(ws, sha, values, ctx.deps.who or "assistant")
    kept = {k: v for k, v in ws._own_keys(cfg, ws.active_method()).items() if k in values}
    return f"saved as {ws.image(sha)['image']['name']}'s own settings: {kept}" + (f" ({reason})" if reason else "")


@toolset_builder.tool(requires_approval=True)
def run_images(ctx: RunContext[Deps], images: list[str] | None = None, method: str | None = None) -> dict:
    """Count images (the person approves first) with a counting method (default: the active one):
    the given ones, or every out-of-date and not-run image. Can take minutes."""
    from recap.runner import run_workspace

    ws = ctx.deps.ws
    for i in images or []:  # (an image a person is reviewing, or stopped you on, is theirs)
        d = agentwork.state(ws, _sha(ws, i))
        if d and d["status"] in ("review", "stopped"):
            agentwork.check(ws, _sha(ws, i))
    paths = [ws.image_path(_sha(ws, i)) for i in images] if images else None
    if paths is None:
        paths = [ws.image_path(r["sha256"]) for r in ws.status(method) if r["state"] in ("out of date", "not run")]
    if not paths:
        return {"counted": 0}
    res = run_workspace(ws, images=paths, method=method)
    return {"counted": len(paths), "method": method or ws.active_method(), "status": getattr(res, "status", "done")}


@toolset_builder.tool
def nucleus_statistics(ctx: RunContext[Deps], image: str) -> dict:
    """Statistics of an image's per-nucleus table (area, shape, intensities...): for each numeric
    column, count, mean, std, min, quartiles and max, for all, ICP8+ and ICP8- nuclei. The table
    belongs to its corrected mask if it has one (ICP8: a person's marks, else recap's call), else
    to the active method's latest run."""
    from recap.modules.manager import image_context

    t = image_context(ctx.deps.ws, _sha(ctx.deps.ws, image)).require_table()
    num = t.select_dtypes("number").drop(columns=["label"], errors="ignore")
    out = {"n": len(t), "columns": list(num.columns)}
    for name, part in (("all", num), ("icp8_pos", num[t.icp8_pos.values]), ("icp8_neg", num[~t.icp8_pos.values])):
        d = part.describe().round(4)
        out[name] = {c: {k: _round(v) for k, v in d[c].items()} for c in d.columns}
    return out


@toolset_builder.tool
def image_statistics(ctx: RunContext[Deps], image: str) -> list[dict]:
    """Pixel statistics of each channel of an image (no pixels): role, shape, min, max, mean,
    percentiles 1/50/99/99.9, and the share of pixels at the maximum (saturation)."""
    from recap.modules.manager import image_context

    c = image_context(ctx.deps.ws, _sha(ctx.deps.ws, image))
    roles = {}
    if c.cfg is not None:
        roles = {c.cfg.input.dapi_channel: "DAPI", c.cfg.input.vrc_channel: "ICP8"}
        if c.cfg.input.neuron_channel is not None:
            roles[c.cfg.input.neuron_channel] = "marker"
    out = []
    for i, ch in enumerate(c.channels):
        p = np.percentile(ch, (1, 50, 99, 99.9))
        out.append(
            {
                "channel": i,
                "role": roles.get(i),
                "shape": list(ch.shape),
                "min": _round(ch.min()),
                "max": _round(ch.max()),
                "mean": _round(ch.mean()),
                "p1": _round(p[0]),
                "p50": _round(p[1]),
                "p99": _round(p[2]),
                "p99_9": _round(p[3]),
                "at_max": _round(float(np.mean(ch >= ch.max()))),
            }
        )
    return out


@toolset_builder.tool
def show_image(
    ctx: RunContext[Deps],
    image: str,
    show: str = "both",
    region: list[float] | None = None,
    channels: list[str] | None = None,
    max_size: int | None = None,
    ids: bool = True,
):
    """A picture of an image and its masks, for you to look at (and to show the person in the chat,
    to compare with what recap's app shows). show: "image" (the stains: DAPI blue, ICP8 green, marker
    red), "masks" (the outlines over black) or "both". region: [x0, y0, x1, y1] in image pixels to
    look closely at a part (x across, y down): prefer a region, it shows more detail in a smaller
    picture. Without one: the whole image, downsized to max_size (768 for an overview; a region:
    up to 1024).
    channels: which stains, e.g. ["dapi"]. Outlines: magenta = ICP8+ nucleus, cyan = ICP8-, orange =
    VRC, yellow = marker mask; ids: each nucleus's id is written on it (the ids of list_nuclei and
    edit_masks). The masks are the ones being worked on (a draft too)."""
    ws = ctx.deps.ws
    size = int(max_size) if max_size else (CROP if region else OVERVIEW)
    return Image(agentwork.picture(ws, _sha(ws, image), show, region, channels, size, ids), JPEG)


JPEG = "image/jpeg"
OVERVIEW = 768  # pixels (the longer side) of a picture of the whole image: to find one's way, not to judge
CROP = 1024  # ... of a picture of a region, at most
MAX_CROPS = 6  # pictures of doubtful regions sent with one answer


def _look(ws, sha: str, out: dict, regions: list | None = None, look: bool = True, why: str = "where it changed"):
    """A tool's answer with pictures of the masks as they are now (the stains, the outlines, each
    nucleus's id), so that no separate show_image call is needed (WithPicture): one picture per
    region ([[x0, y0, x1, y1], ...]), or the whole image, small. The answer alone with look=False,
    or when no picture can be drawn."""
    if not look:
        return out
    pictures = []
    try:
        sc = agentwork.scene(ws, sha)  # (several crops of one image: read and measured once)
        for box in regions or [None]:
            size = min(CROP, OVERVIEW if len(regions or []) > 1 else CROP) if box else OVERVIEW
            data = agentwork.render(ws, sha, None, None, box, size, True, scene=sc, fmt="jpeg")
            pictures.append(Image(data, JPEG, note=f"region {[int(v) for v in box]}" if box else ""))
    except (RecapError, ValueError, OSError):
        if not pictures:
            return out
    where = (f"{len(pictures)} region(s) ({why}): {[[int(v) for v in b] for b in regions[: len(pictures)]]}" if regions
             else "the whole image, small (an overview: show_image with a region shows detail)")  # fmt: skip
    out["picture"] = (f"Follows: {where}, as the masks are now. Outlines: magenta ICP8+, cyan ICP8-, orange VRC, "
                      "yellow marker. No show_image call is needed unless you want another part.")  # fmt: skip
    out = WithPicture(out)
    out.images.extend(pictures)
    return out


def _look_doubtful(ws, sha: str, out: dict, step: str, whole_if_none: bool = True, look: bool = True):
    """A tool's answer with pictures of the step's doubtful places only (the regions recap lists
    for the person: the same boxes), not the whole image again: where a decision is to be made.
    None listed: the whole image, small (whole_if_none), or no picture."""
    from recap import regions

    if not look:
        return out
    try:
        if step == "icp8" and not regions.listing(ws, sha, step):
            regions.recheck(ws, sha, step)  # (the nuclei close to the threshold, as it is now)
        listed = regions.listing(ws, sha, step)
    except (RecapError, OSError, ValueError, KeyError):
        listed = []
    if not listed:
        if whole_if_none:
            return _look(ws, sha, out)
        out["picture"] = "No picture: recap finds no doubtful place in this step's masks. show_image shows any part."
        return out
    sent = listed[:MAX_CROPS]
    out["regions_to_check"] = [regions.brief(r) for r in listed]
    out["picture"] = (
        f"Follow: {len(sent)} picture(s) of this step's doubtful places, in the order of regions_to_check"
        + (f" (the first {len(sent)} of {len(listed)})" if len(listed) > len(sent) else "")
        + ", not the whole image: look there first. Outlines: magenta ICP8+, cyan ICP8-, orange VRC, yellow marker."
    )
    out = WithPicture(out)
    for r in sent:
        data = regions.picture(ws, sha, r, fresh=True)
        if data:
            out.images.append(Image(agentwork.as_jpeg(data), JPEG, note=f"region {r['id']}"))
    return out


@toolset_builder.tool
def snapshot_options(ctx: RunContext[Deps], image: str) -> dict:
    """What can be switched on or off in a snapshot of an image, the same things recap's app has
    boxes for: its size in pixels, its channels (the stains a person chose, by name, with the colour
    each is drawn in; a channel nobody named is "channel N") and its masks (nuclei, vrc, marker, and
    the masks of steps that modules added; "there": whether it exists yet)."""
    ws = ctx.deps.ws
    return agentwork.view_options(ws, _sha(ws, image))


@toolset_builder.tool
def snapshot(
    ctx: RunContext[Deps],
    image: str,
    channels: list[str] | None = None,
    masks: list[str] | None = None,
    region: list[float] | None = None,
    max_size: int = 1024,
    ids: bool = False,
    title: str = "",
):
    """Take a picture of an image for the person: saved as a PNG file in the workspace's snapshots
    folder (they can open it, or drag it into the chat or a document), shown in the chat where the
    AI app can show it, and returned to you to look at. Switch on what it should show, as with the
    boxes of recap's app (snapshot_options lists what this image has):
    channels: stains by name, e.g. ["dapi"], ["icp8", "vimentin"], or "channel 2"; omit for every
    channel; [] for none (the masks over black).
    masks: "nuclei" (outlines: magenta ICP8+, cyan ICP8-), "vrc" (orange), "marker" (yellow), a
    module step's name; omit for every mask there is; [] for the image alone.
    region: [x0, y0, x1, y1] in image pixels for a part (x across, y down); omit for the whole image.
    ids: write each nucleus's id on it. title: a caption. max_size: the longer side of the picture
    you get back (the file is kept at up to 4096 pixels).
    One mask or one channel at a time: call it once per picture. Tell the person the file's name; you
    cannot attach the file to the chat yourself."""
    ws = ctx.deps.ws
    got = agentwork.snapshot(ws, _sha(ws, image), channels, masks, region, max_size, ids, title)
    shows = got["shows"]
    note = (
        f"{got['title']}\nSaved as {got['file']} (the workspace's snapshots folder; recap's app: Menu > Snapshots "
        f"folder). Shows channels: {', '.join(shows['channels']) or 'none'}; masks: "
        f"{', '.join(shows['masks']) or 'none'}"
    )
    note += (f"; region {shows['region']}" if shows["region"] else "") + "."
    return Image(got["png"], note=note)  # (a PNG: this one is for the person, exact to the pixel)


def image_preview(ctx: RunContext[Deps], image: str, max_size: int = 512):
    """The image's stains as a small picture (the name of show_image before recap 5.20)."""
    return show_image(ctx, image, "image", None, None, max_size, False)


# ---- where the files are: from the database, not by searching the folders -----------------------------
@toolset_builder.tool
def image_files(ctx: RunContext[Deps], image: str = "", kind: str = "", contains: str = "") -> dict:
    """Where the workspace's files are, with full paths: an image's own file, its per-nucleus table
    (nuclei_table), masks (labels, vrc_mask, corrected_mask, step_mask), QC picture, the settings it
    was run with, pictures taken of it, and the workspace's own files (settings, database,
    notebooks, the latest run's summary). image: an image's name ("" for every image and the
    workspace; "workspace" for the workspace's own only). kind: one kind only ("kinds" in the
    answer lists them). contains: only paths with this text. Use this instead of listing or
    searching folders or running scripts to find files: it is answered from recap's database, which
    recap keeps up to date from the folders. To read numbers, prefer the tools that return them
    (image_statistics, nucleus_statistics, list_nuclei, data_dictionary); a path from here is for code you write (a
    notebook, a module) or to name a file to the person."""
    from recap import fileindex

    ws = ctx.deps.ws
    rows = fileindex.find(ws, image.strip() or None, kind.strip() or None, contains.strip() or None)
    keep = ("path", "kind", "image", "method", "size", "modified")
    out = {"workspace": str(ws.root), "files": [{k: r[k] for k in keep if r[k] is not None} for r in rows[:400]]}
    if len(rows) > 400:
        out["more"] = f"{len(rows) - 400} more: name an image or a kind"
    if not kind:
        out["kinds"] = {k: fileindex.KINDS[k] for k in sorted({r["kind"] for r in rows})}
    return out


# ---- what to run on an image: the methods and analyses ticked for it, among those that fit its stains
@toolset_builder.tool
def image_plan(ctx: RunContext[Deps], image: str) -> dict:
    """What can be run on an image and what is ticked for it: its stains (chosen by a person; recap
    never guesses them) and a dependency graph of methods and analyses. "methods": each with
    "kind" (counting: counts nuclei; marker: the mask of another stain, id "marker:STAIN", one at a
    time; made_of: built on other methods, offered once those are ticked), "needs", "fits" (offered
    now; else "why") and "ticked". "analyses": each with "needs" (analyses it builds on), "fits",
    "shown" (a ticked method has been run), "state" (ready, waiting with "why", done) and "ticked".
    "chosen": false means nobody chose the image's stains yet: it cannot be counted, and only the
    person can choose them (recap's app: open the image, step 2 Channels; or `recap channels`)."""
    from recap import plan

    ws = ctx.deps.ws
    return plan.options(ws, _sha(ws, image))


@toolset_builder.tool
def set_plan(
    ctx: RunContext[Deps], image: str, methods: list[str] | None = None, analyses: list[str] | None = None
) -> dict:
    """Tick what to run on an image: methods (ids from image_plan: a counting method, "marker:STAIN",
    a method made of others) and analyses ("module/analysis"); each list replaces what was ticked,
    None leaves it. What something needs is ticked with it (dependencies are pulled); what needed
    something no longer ticked is unticked. Only what the image's stains allow is accepted; the
    reason is returned otherwise. Nothing is run by this: run_images counts, run_analysis measures."""
    from recap import plan

    ws = ctx.deps.ws
    sha = _sha(ws, image)
    plan.set(ws, sha, methods, analyses, by=f"{ctx.deps.who or 'assistant'} (AI)")
    return plan.options(ws, sha)


# ---- the masks, step by step, with a person accepting each step (recap.agentwork) -------------------
def _agent(ctx: RunContext[Deps], ws, sha: str) -> str:
    """Who the masks are saved by: the agent's name as it gave it when it started."""
    d = agentwork.state(ws, sha) or {}
    return f"{d.get('agent') or 'AI agent'} (AI)"


@toolset_builder.tool
def start_mask_work(
    ctx: RunContext[Deps], image: str, agent: str = "AI agent", step: str | None = None, resume_after_stop: bool = False
):
    """Start (or go on with) making one image's masks, step by step: nuclei, icp8 (which nuclei are
    ICP8+), vrc, marker (only with a marker channel), and any step a module of the workspace adds, at
    the place it says (the answer lists this image's steps in order, with their labels). From now the
    image is locked in recap's app: the person watches what you do there and can stop you at any
    time. agent: your name as the
    person knows you ("Claude", "Copilot"). You start at the first step no person has accepted
    (step: another one, e.g. "vrc" when asked to redo only that).

    The answer comes with the counts, the doubtful nuclei and a picture of the image as it is: you
    need no list_nuclei or show_image call to begin. The loop, for each step: make the mask
    (segment_nuclei with settings first; then edit_masks for what the settings leave wrong; each
    answers with the new counts and a picture), then submit_step with a short note on what you did
    and what you are unsure of. wait_for_review (once) tells you the person's answer: accepted (go on
    with next_step; its picture comes with it), sent back with a note (fix it, submit again),
    stopped (leave the image alone) or waiting (end your turn; the person writes to you when they
    have answered). Only the person accepts, in recap's app: you cannot. Your masks are a draft
    until then: nothing is counted from them."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    d = agentwork.begin(ws, sha, str(agent)[:40] or "AI agent", step, resume_after_stop)
    out = {"image": d["image"], "status": d["status"], "step": d["step"], "steps": agentwork.available_steps(ws, sha),
           "operations_of_this_step": list(agentwork.ops_for(ws, sha, d["step"])),
           "step_labels": d.get("labels")}  # fmt: skip
    try:
        out.update(agentwork.nuclei(ws, sha))
    except RecapError:
        out["masks"] = "none yet: segment_nuclei makes them"
    return _look(ws, sha, out)


@toolset_builder.tool
def mask_work_status(ctx: RunContext[Deps], image: str | None = None) -> dict:
    """Where the agent's work stands: for one image {status: working | review | stopped | done, step,
    the person's last answer, what was done}, or, without an image, every image in work."""
    ws = ctx.deps.ws
    if image is None:
        work = agentwork.all_states(ws).values()
        return {"in_work": [{k: d.get(k) for k in ("image", "status", "step")} for d in work]}
    d = agentwork.state(ws, _sha(ws, image))
    if d is None:
        return {"image": image, "status": "none"}
    return {k: d.get(k) for k in ("image", "agent", "status", "step", "note", "answer", "stop")} | {
        "log": [e["text"] for e in (d.get("log") or [])[-12:]]
    }


@toolset_builder.tool
def list_nuclei(
    ctx: RunContext[Deps],
    image: str,
    which: str = "doubtful",
    ids: list[int] | None = None,
    region: list[float] | None = None,
) -> dict:
    """The image's masks in numbers, as they are now (a draft too): the counts, the ICP8+ threshold,
    the steps a person accepted, how the nuclei's areas and ICP8 means are spread (min, p10, p25,
    median, p75, p90, max), and rows of nuclei. which: "doubtful" (the default: those recap's checks
    find doubtful, each with "why": an odd size or outline, an ICP8 mean close to the threshold, a
    call set by hand) or "all" (every nucleus: long). ids: only these; region [x0, y0, x1, y1]: only
    those whose centre is inside. A row: id, x / y of its centre (image pixels, x across, y down),
    area (pixels), icp8_mean (its mean normalised ICP8, 0 to 1), icp8_positive, set_by_hand (its
    call was set, not left to the threshold), has_vrc. Ids change after edits: list again before
    you use them."""
    ws = ctx.deps.ws
    return agentwork.nuclei(ws, _sha(ws, image), which, ids, region)


@toolset_builder.tool(requires_approval=True)
def segment_nuclei(ctx: RunContext[Deps], image: str, settings: dict[str, Any] | None = None, look: bool = True):
    """Step A from the settings: make `settings` this image's own (e.g. {"segmentation.diameter": 45,
    "filters.min_area": 80}; get_settings lists them with their values), segment the image (can take
    a minute) and start the draft from the new masks. Try settings before editing by hand: what the
    settings get right needs no edits, and they carry over to the next image of the batch. Hand
    edits made before are replaced by the new run's masks. Needs start_mask_work first. The answer
    comes with a picture of the whole image with the new outlines (look=False: without it)."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    return _look(ws, sha, agentwork.segment(ws, sha, settings, _agent(ctx, ws, sha)), look=look)


@toolset_builder.tool(requires_approval=True)
def edit_masks(ctx: RunContext[Deps], image: str, operations: list[dict[str, Any]], look: bool = True):
    """Correct the image's masks by hand, as a person does with the drawing tools: a list of
    operations, done in order (each reports what it did; one that fails changes nothing). Coordinates
    are image pixels, [x, y] with x across and y down. A closed shape is "points": [[x, y], ...] (a
    polygon) or "circle": [x, y, radius]. Only the operations of the step you are on are taken:

    nuclei:  {"op": "draw", shape}                    what the shape encloses becomes a nucleus
             {"op": "erase", shape}                   taken away from the nuclei it touches
             {"op": "delete", "nucleus": id}          or "nuclei": [ids], or a shape around several
             {"op": "split", "line": [[x, y], ...]}   cut along a line from outside to outside; or a
                                                      shape: what it encloses becomes its own nucleus
             {"op": "merge", "nuclei": [id, id]}      or a shape touching the pieces
             {"op": "move", "nucleus": id, "dx": 3, "dy": -2}
             {"op": "wand", "at": [x, y], "tolerance": 0.5}   outline the bright DAPI object there
    icp8:    {"op": "set_call", "nucleus": id, "icp8_positive": true | false | null (the threshold)}
             {"op": "clear_calls"}                    (the threshold itself: set_icp8_threshold)
    vrc:     {"op": "find_vrcs"} (from the settings), "draw_vrc" / "erase_vrc" with a shape,
             {"op": "delete_vrc", "at": [x, y]}, {"op": "move_vrc", "at": [x, y], "dx": .., "dy": ..},
             {"op": "wand_vrc", "at": [x, y]}
    marker:  "find_marker", "draw_marker" / "erase_marker" with a shape, "delete_marker", "move_marker",
             "wand_marker" (with "at")
    a step a module added (its name is "<module>-<step>"):
             {"op": "make"} (the module's function makes the mask), "draw_mask" / "erase_mask" with a
             shape, {"op": "delete_piece", "at": [x, y]}

    The result is saved as your draft and shown in recap's app at once. The answer comes with the
    new counts and a picture of each place where the masks changed ("changed_boxes"; look=False:
    without them), so check it there: no show_image call is needed. Give every operation you have
    in one call."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    out = agentwork.edit_masks(ws, sha, operations, _agent(ctx, ws, sha))
    return _look(ws, sha, out, out.get("changed_boxes") or None, look and bool(out.get("done")))


@toolset_builder.tool(requires_approval=True)
def set_icp8_threshold(ctx: RunContext[Deps], image: str, threshold: float, look: bool = True):
    """Step B: a nucleus is ICP8+ when its mean normalised ICP8 (icp8_mean in list_nuclei, 0 to 1)
    is at least this. Set the threshold that fits most nuclei, then set_call (edit_masks) for the
    few it gets wrong. A nucleus with a VRC is ICP8+ whatever else. The answer comes with pictures
    of the nuclei whose mean is close to the threshold (the ones the choice turns on), not the whole
    image; none close: no picture (look=False: never)."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    out = agentwork.set_threshold(ws, sha, threshold, _agent(ctx, ws, sha))
    return _look_doubtful(ws, sha, out, "icp8", whole_if_none=False, look=look)


@toolset_builder.tool(requires_approval=True)
def use_current_module(ctx: RunContext[Deps], image: str, module: str) -> dict:
    """An image keeps the version of each module its work started with. A module you change
    (edit_module) becomes a new version that no image uses yet: images already started keep theirs,
    and new images go on starting with the workspace's default until the person promotes yours.
    After you changed a module because THIS image needs it (a new step, a fix), call this to move
    this image, and only this one, to the newest version. Returns the
    image's steps as they now are. Masks already made stay, each recorded with the version that made
    it; make a step again if its function changed."""
    ws = ctx.deps.ws
    return agentwork.use_current_module(ws, _sha(ws, image), module)


@toolset_builder.tool(requires_approval=True)
def submit_step(ctx: RunContext[Deps], image: str, message: str = "", unsure: list[dict] | None = None):
    """Hand the step you are on to the person: recap's app shows it to them for review with your
    message (what you did: one or two sentences). unsure: the places you are not sure of, each
    {"nuclei": [ids]} or {"region": [x0, y0, x1, y1]} (image pixels), "reason" (what is doubtful)
    and "question" (what you would ask the person about it, e.g. "How many nuclei are here?"). Be
    honest: list every place you guessed. recap adds its own checks (odd sizes and outlines, ICP8
    means close to the threshold). The person sees these regions as pictures in the app and, for
    each, clears it, corrects it, or sends it back to you ("Correct with AI": wait_for_review then
    says "sent back" with the region; ask them the question in the chat if the picture does not
    settle it, fix only that region, submit again). Returns the regions with their pictures (PNG
    files in the workspace's snapshots/regions folder too): show them to the person in the chat.
    Then call wait_for_review once."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    d = agentwork.submit(ws, sha, message, unsure)
    out = {"image": d["image"], "status": "review", "step": d["step"],
           "do": "Call wait_for_review once. If it says waiting, tell the person the step waits for them in "
                 "recap and end your turn: do not call it again until they write to you."}  # fmt: skip
    return _with_regions(ws, sha, out, d["step"])


def _with_regions(ws, sha: str, out: dict, step: str | None = None):
    """A tool's answer with the image's regions to check: the answer alone when there are none, else
    [answer, picture, picture...] (at most regions.MAX_SENT pictures, in the regions' order)."""
    from recap import regions

    listed = regions.listing(ws, sha, step)
    out["regions_to_check"] = [regions.brief(r) for r in listed]
    if not listed:
        return out
    out["about_the_regions"] = (
        f"{len(listed)} low-confidence region(s); the person sees them in recap's app (pictures in the same order "
        f"follow{'; the first ' + str(regions.MAX_SENT) if len(listed) > regions.MAX_SENT else ''}). Show them the "
        "pictures and say why each is listed. Do not change them unless the person sends one back."
    )
    pictures = [regions.picture(ws, sha, r) for r in listed[: regions.MAX_SENT]]
    return [out, *[Image(agentwork.as_jpeg(p), JPEG, note=f"region {r['id']}")
                   for p, r in zip(pictures, listed, strict=False) if p]]  # fmt: skip


@toolset_builder.tool
def regions_to_check(ctx: RunContext[Deps], image: str):
    """The low-confidence regions of the image's masks that the person has not cleared yet, with
    their pictures: each {region (its id), step, box [x0, y0, x1, y1] in image pixels, nuclei (ids
    now in it), why, listed_by (recap's checks, the assistant, or a person who flagged it),
    you_may_ask}. They are listed when a step is submitted (submit_step) and when a person flags a
    place in recap's app. Looking changes nothing; correct a region only when the person asks."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    return _with_regions(ws, sha, {"image": agentwork._name(ws, sha)})


@toolset_builder.tool
def wait_for_review(ctx: RunContext[Deps], image: str, wait_seconds: float = 40):
    """The person's answer to the step you submitted, waiting up to wait_seconds (at most 50) for
    it. Call it once after submit_step, and again only when the person writes to you:
    "waiting": they have not answered. Do not call again: tell them in the chat that the step waits
    for them in recap, and end your turn (recap's app brings them back to this chat when they answer).
    "accepted": go on with next_step; its operations, the counts, the doubtful nuclei and pictures
    of that step's doubtful places come with the answer (none listed: the whole image, small).
    No next_step: every mask is accepted, the image is done.
    "sent back": note says what to fix; pictures of the step's open regions come with it; fix it and
    submit again.
    "stopped": leave the image alone."""
    ws = ctx.deps.ws
    sha = _sha(ws, image)
    out = agentwork.review(ws, sha, min(max(float(wait_seconds), 0.0), 50.0))
    step = out.get("next_step") if out["status"] == "accepted" else out.get("step")
    if out["status"] not in ("accepted", "sent back") or not step:
        return out
    try:  # (what the next look would have asked for: one turn less)
        out["operations_of_this_step"] = list(agentwork.ops_for(ws, sha, step))
        out.update({k: v for k, v in agentwork.nuclei(ws, sha).items() if k != "image"})
    except RecapError:
        return out
    sent = (agentwork.state(ws, sha) or {}).get("region")
    if out["status"] == "sent back" and sent:  # (one region the person sent: that place, nothing else)
        from recap import regions

        try:
            return _look(ws, sha, out, [regions.get(ws, sha, int(sent))["box"]], why="the region sent to you")
        except (RecapError, KeyError, ValueError, TypeError):
            pass
    return _look_doubtful(ws, sha, out, step)


@toolset_builder.tool
def list_modules(ctx: RunContext[Deps]) -> list[dict]:
    """The workspace's modules: version, source, what they offer (pipelines, analyses)."""
    from recap.modules.manager import ModuleManager

    keep = ("name", "version", "source", "title", "pipeline", "pipelines", "analyses", "state", "error")
    return [{k: m[k] for k in keep} for m in ModuleManager(ctx.deps.ws.root).status()]


@toolset_builder.tool
def describe_analyses(ctx: RunContext[Deps], module: str | None = None) -> list[dict]:
    """Every analysis of the workspace's modules (or of one module) with what it does and its
    parameters (type, default, description), to choose one and its params for run_analysis."""
    from recap.modules.manager import ModuleManager

    out = []
    for name, lm in ModuleManager(ctx.deps.ws.root).load_all().items():
        if module and name != module:
            continue
        for aname, fn in lm.module.analyses.items():
            params = {}
            if fn.params is not None:
                schema = fn.params.model_json_schema()
                for pname, prop in schema.get("properties", {}).items():
                    kind = prop.get("type") or " | ".join(
                        str(a.get("type", a.get("enum", a.get("const", "?")))) for a in prop.get("anyOf", [])
                    )
                    params[pname] = {
                        k: v
                        for k, v in {
                            "type": kind or ("one of " + ", ".join(map(str, prop["enum"])) if "enum" in prop else None),
                            "choices": prop.get("enum"),
                            "default": prop.get("default"),
                            "description": prop.get("description"),
                        }.items()
                        if v is not None
                    }
            out.append({"module": name, "analysis": aname, "description": fn.description, "params": params,
                        "needs": list(fn.needs)})  # fmt: skip
    if module and not out:
        raise RecapError(f"no module {module} with analyses in this workspace")
    return out


@toolset_builder.tool
def run_analysis(
    ctx: RunContext[Deps], module: str, analysis: str, images: list[str], params: dict | None = None
) -> list[dict]:
    """Run a module's analysis on images; returns its numbers per image (tables are saved next to
    the image's results; their size and columns are returned). Images that are not ready (e.g. not
    counted yet: the analysis needs the counting first) come back as {"image", "skipped": why,
    "fix"}: tell the person what to do first (fix "count": run the counting; "settings": a channel
    is not set), or run it for them if they agree."""
    from recap.modules.manager import ModuleManager

    ws = ctx.deps.ws
    out = ModuleManager(ws.root).run_analysis(ws, module, analysis, [_sha(ws, i) for i in images], params)
    return [
        {"image": r["image"], "skipped": r["skipped"], "fix": r.get("fix")}
        if "skipped" in r
        else {"image": r["image"], "numbers": r["numbers"], "table": _table_info(ws, r.get("table"))}
        for r in out
    ]


def _table_info(ws, rel: str | None) -> dict | None:
    """Where an analysis's table was saved, with its size and columns (not its values)."""
    if not rel:
        return None

    try:
        t = read_table(ws.root / rel)
    except (OSError, ValueError):
        return {"file": rel}
    return {"file": rel, "rows": len(t), "columns": [str(c) for c in t.columns]}


@toolset_builder.tool
def read_module_file(ctx: RunContext[Deps], module: str, path: str = "module.py") -> str:
    """Read a file of one of the workspace's modules (to learn from it or build on it)."""
    from recap.modules.manager import ModuleManager

    for r in ModuleManager(ctx.deps.ws.root).sync():
        if r.name == module:
            p = (r.folder / path).resolve()
            if not p.is_relative_to(r.folder.resolve()) or not p.is_file():
                raise RecapError(f"{path}: no such file in module {module}")
            return p.read_text(encoding="utf-8", errors="replace")[:60_000]
    raise RecapError(f"no module {module}")


# ---- writing modules: drafts (inert until enabled) ------------------------------------------------------
def _decided(ctx: RunContext[Deps], name: str, title: str, what: str, revises: str | None) -> dict:
    from recap.ai import config

    # enabled when its tests pass, unless the person chose to be asked (AI setup, `recap ai drafts ask-first`)
    auto = not config.load().ask_before_enabling or bool(ctx.deps.decide_draft(name, title, what, revises))
    drafts.set_choice(ctx.deps.ws.root, name, auto, ctx.deps.who, revises=revises)
    return {
        "draft": name,
        "files": drafts.files(ctx.deps.ws.root, name),
        "enable_when_ready": auto,
        "note": (
            "It is enabled automatically as soon as test_draft passes (the person's setting)."
            if auto
            else "The person chose to review it first: when its tests pass, tell them to review and enable it "
            "(Modules window > Drafts)."
        ),
    }


@toolset_builder.tool
def create_module_draft(ctx: RunContext[Deps], name: str, title: str, description: str) -> dict:
    """Start a new module draft (lower-case-with-dashes name) from recap's template: recap-module.yaml,
    module.py, skills/<name>/SKILL.md and tests/test_module.py. Edit them with write_draft_file.
    The module is enabled as soon as its tests pass, unless the person chose to review modules first
    (the result says which): then it stays a draft until they enable it."""
    drafts.create(ctx.deps.ws.root, name, title, description)
    return _decided(ctx, name, title, description, None)


@toolset_builder.tool
def edit_module(ctx: RunContext[Deps], name: str, change: str) -> dict:
    """Change one of the workspace's own modules (one kept in its modules/ folder, e.g. one you wrote
    before): makes a draft copy to edit with write_draft_file; enabling it replaces the module with
    the next version. change: what you will change and why, in a sentence for the person. The change
    is enabled as soon as its tests pass, unless the person chose to review modules first."""
    from recap.modules.spec import read_manifest

    folder = drafts.revise(ctx.deps.ws.root, name, ctx.deps.who)
    return _decided(ctx, name, read_manifest(folder).title, change, name)


@toolset_builder.tool
def write_draft_file(ctx: RunContext[Deps], name: str, path: str, content: str) -> str:
    """Write a whole file of a draft (path inside the draft, e.g. module.py, tests/test_module.py,
    skills/<name>/SKILL.md). Each write is a commit the person can review."""
    return drafts.write_file(ctx.deps.ws.root, name, path, content)


@toolset_builder.tool
def read_draft_file(ctx: RunContext[Deps], name: str, path: str) -> str:
    """Read a file of a draft."""
    return drafts.read_file(ctx.deps.ws.root, name, path)


@toolset_builder.tool
def list_drafts(ctx: RunContext[Deps]) -> list[dict]:
    """Module drafts in this workspace, and their files."""
    root = ctx.deps.ws.root
    return [{**d, "files": drafts.files(root, d["name"]) if "error" not in d else []} for d in drafts.list_drafts(root)]


@toolset_builder.tool
def test_draft(ctx: RunContext[Deps], name: str) -> dict:
    """Run a draft's tests (pytest, on made-up images, in a separate process). This runs the code you
    wrote on the person's computer: unless they chose to enable the draft automatically, they are
    asked first; if they decline, stop and tell them how to review it (Modules > Drafts > Review).
    Fix and repeat until the tests pass. If they chose automatic enabling, a passing run enables
    the module (the result says which version): tell them, and how to run its analyses."""
    root = ctx.deps.ws.root
    auto = drafts.choice(root, name).get("enable_when_ready", False)
    if not auto and not ctx.tool_call_approved:
        raise ApprovalRequired()
    ok, out = drafts.test(root, name)
    result = {"passed": ok, "output": out[-4000:]}
    if ok and auto:
        try:
            version = drafts.enable(root, name, who="assistant", automatic=True)
            result["enabled"] = f"{name} {version} is now one of the workspace's modules (enabled automatically)"
        except RecapError as e:
            result["enabled"] = f"not enabled: {e}"
    return result


# ---- notebooks: the workspace's analyses beyond recap's own ------------------------------------------
@toolset_builder.tool
def list_notebooks(ctx: RunContext[Deps]) -> list[dict]:
    """The workspace's marimo notebooks (notebooks/ folder): recap's analysis (Results) and measure
    notebooks and the person's own. Analyses that combine or plot results belong in a notebook;
    new segmentation, counting or per-image measurements belong in a module (create_module_draft)."""
    from recap import notebook_authoring

    return notebook_authoring.list_notebooks(ctx.deps.ws.root)


@toolset_builder.tool
def read_notebook(ctx: RunContext[Deps], name: str) -> str:
    """The text of one of the workspace's notebooks (or recap's version of analysis / measure / starter)."""
    from recap import notebook_authoring

    return notebook_authoring.read(ctx.deps.ws.root, name)


@toolset_builder.tool
def open_notebook(
    ctx: RunContext[Deps], name: str = "", module: str = "", analysis: str = "", edit: bool = False
) -> dict:
    """Open a notebook on the person's screen, the way recap's app opens a report: in a window of
    its own, as a report (controls and results, the code hidden). This is the only way to show a
    notebook: never start marimo yourself, never give a browser address, never use `recap notebook`.
    name: one of list_notebooks ("analysis" is the workspace's Results notebook; a notebook you just
    wrote). Or module + analysis (describe_analyses): that analysis's own notebook, which is an
    image's report (hsv1-nuclei / infection_summary). Neither: the list of the workspace's notebooks.
    edit true only when the person asks to see or change the code (marimo edit; the code shows)."""
    from recap import notebook

    if bool(module) != bool(analysis):
        raise RecapError("give module and analysis together (describe_analyses lists them), or a notebook's name")
    if name and module:
        raise RecapError("give a notebook's name, or module and analysis, not both")
    return notebook.open_for_person(ctx.deps.ws.root, name or None, (module, analysis) if module else None, edit=edit)


@toolset_builder.tool
def data_dictionary(ctx: RunContext[Deps], table: str | None = None) -> list[dict]:
    """What every column of recap's tables means: [{table, column, label, unit, meaning}]. Tables:
    "nuclei" (one row per nucleus), "image_summary" (one row per image of a run), "images" (the
    workspace's images, as notebooks load them: notebook_data.images) and "<module>/<analysis>" for
    each analysis of the workspace's modules. table: only the tables whose name contains this text.
    Read it before writing a notebook or explaining a number, instead of guessing from a name."""
    from recap import notebook_data as nd

    ws = ctx.deps.ws
    rows = nd.counting_dictionary().to_dict("records")
    meta = nd.metadata_columns(ws)
    rows += [{"table": "images", "column": k, "label": k, "unit": "", "meaning": v}
             for k, v in (nd.IMAGES_COLUMNS | meta).items()]  # fmt: skip
    for a in nd.analyses(ws):
        try:
            d = nd.dictionary(ws, a["module"], a["analysis"])
        except (RecapError, KeyError, ValueError):
            continue
        for r in d.to_dict("records"):
            rows.append(r | {"table": f"{a['module']}/{a['analysis']} ({r['table']})"})
    if table:
        rows = [r for r in rows if table.lower() in str(r["table"]).lower()]
    return [{k: ("" if v is None or v != v else v) for k, v in r.items()} for r in rows]


@toolset_builder.tool(requires_approval=True)
def write_notebook(ctx: RunContext[Deps], name: str, content: str) -> dict:
    """Write a whole marimo notebook into the workspace (new, or a changed version of one): recap
    checks it (marimo check, then a run from top to bottom on this workspace) and saves it only if
    both pass, keeping the version it replaces; otherwise the errors come back: fix and write it
    again. Follow the skill write-a-notebook. The person approves each write (its code runs).
    When it is saved, show it to the person with open_notebook (a report: the code hidden)."""
    from recap import notebook_authoring

    return notebook_authoring.write(ctx.deps.ws.root, name, content)


# ---- recap's command line ----------------------------------------------------------------------------
# Commands that only look (run without asking); every other one asks the person first.
LOOK_ONLY = {("status",), ("validate",), ("modules", "list"), ("settings", "show"), ("batch", "list"),
             ("models", "list"), ("ai", "drafts", "list"), ("metadata", "show"), ("agent", "status")}  # fmt: skip
# Commands the assistant cannot run: they open windows or servers, sign in, or remove recap itself.
NOT_FOR_THE_AI = {"gui", "desktop-icon", "uninstall", "mcp", "notebook", "template",
                  # a person's own decisions: which stain is in which channel (recap never guesses, and neither
                  # does an assistant), and taking an image out of the workspace
                  "channels", "delete"}  # fmt: skip
NOT_FOR_THE_AI_AI = {"assistant"}  # (recap ai ...: the person's own settings)
COMMAND_TIMEOUT_S = 1800


def _command_kind(args: list[str]) -> str:
    """ "look", "change" or "refused" for `recap ARGS`."""
    words = [a for a in args if not a.startswith("-")]
    if not words:
        return "look"  # (recap --help, --version)
    if words[0] in NOT_FOR_THE_AI or (words[0] == "ai" and len(words) > 1 and words[1] in NOT_FOR_THE_AI_AI):
        return "refused"
    if "--help" in args or any(tuple(words[: len(k)]) == k for k in LOOK_ONLY):
        return "look"
    return "change"


@toolset_builder.tool
def recap_command(ctx: RunContext[Deps], args: list[str]) -> dict:
    """Run one of recap's own commands on this workspace, as the person would in a terminal (in the
    workspace's folder): args are the words after `recap`, e.g. ["status"], ["modules", "list"],
    ["modules", "lock", "--update", "quantify"], ["run", "--out-of-date"],
    ["modules", "run", "quantify", "icp8_signal", "--param", "channel=icp8"]. ["COMMAND", "--help"]
    shows a command's options. Commands that only look run at once; others ask the person first
    (say what it will do). Not available: gui, notebook, mcp, template, uninstall, desktop-icon,
    channels and delete (the person chooses stains and removes images themselves), and the person's
    own choice of assistant (ai assistant). Use the dedicated tools when there is one
    (masks: start_mask_work and the tools it names; there is no command that accepts masks)."""
    args = [str(a) for a in args]
    if args[:1] == ["recap"]:
        args = args[1:]
    kind = _command_kind(args)
    if kind == "refused":
        raise RecapError(f"`recap {' '.join(args)}` is not available to the assistant: ask the person to run it")
    if kind == "change" and not ctx.tool_call_approved:
        raise ApprovalRequired()
    import subprocess
    import sys

    root = ctx.deps.ws.root
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    import os

    env = {**os.environ, "COLUMNS": "120", "NO_COLOR": "1", "RECAP_LOG_LEVEL": "WARNING"}
    try:
        res = subprocess.run(
            [sys.executable, "-m", "recap", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_S,
            creationflags=flags,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise RecapError(f"`recap {' '.join(args)}` took longer than {COMMAND_TIMEOUT_S // 60} minutes") from None
    out = (res.stdout + ("\n" + res.stderr if res.stderr.strip() else "")).strip()
    return {"command": "recap " + " ".join(args), "exit_code": res.returncode, "output": out[-6000:]}
