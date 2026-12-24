"""An AI agent's work on one image's masks, step by step, with a person accepting each step.

The agent (an AI app, through recap's MCP tools) and the person (in recap's app) are two programs
on the same workspace. What ties them together is one small file per image,
recap-data/agent/<sha>.json:

    status   working    the agent is on a step: the app shows the image locked (no editing, no runs)
             review     the agent submitted the step: the person looks, corrects if they like, then
                        accepts it (the next step opens for the agent) or sends it back with a note
             stopped    the person stopped the agent: every tool of the agent's refuses this image
             done       every step was accepted (the image's masks are approved)
    step     the sub-step of Masks the agent is on (recap.workflow.SUBSTEPS)
    answer   the person's answer to the last submitted step: {accepted, note, by, at, step}
    log      what the agent did, newest last (shown in the app)
    beat     when the agent last did something (the app shows how long ago)

The agent's masks are always a draft (Workspace.save_mask(approve=False)): nothing counts until a
person accepts. Only the app accepts: there is no tool and no command that does.

Everything here is plain numpy and files (no Qt): the MCP tools, the command line and the app use it.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from recap import steps as _steps
from recap.errors import RecapError
from recap.workflow import SUB_LABELS

FOLDER = "agent"  # in recap-data/
ACTIVE = ("working", "review")
LOG_KEPT = 60
MAX_OPS = 200  # operations in one edit call
MAX_ROWS = 400  # nuclei listed in one answer
JPEG_QUALITY = 85  # of the pictures sent to an assistant


# ---- the file ------------------------------------------------------------------------------------
def _file(ws, sha: str) -> Path:
    from recap.workspace import DATA_DIR

    return Path(ws.root) / DATA_DIR / FOLDER / f"{sha}.json"


def _now() -> str:
    from recap.workspace import now

    return now()


def state(ws, sha: str) -> dict | None:
    """The agent's work on an image as recorded, or None if there is none."""
    from recap import safewrite

    d = safewrite.read_json(_file(ws, sha))
    return d if isinstance(d, dict) and d.get("status") else None


def _write(ws, sha: str, d: dict) -> dict:
    f = _file(ws, sha)
    f.parent.mkdir(parents=True, exist_ok=True)
    d["log"] = list(d.get("log") or [])[-LOG_KEPT:]
    from recap import safewrite

    safewrite.write_json(f, d, indent=1)  # (the app reads it once a second: recap.safewrite)
    return d


def _changing(ws, sha: str):
    """For as long as the block runs, nobody else changes the image's agent record: the app (the
    person stops the agent, answers it, sends it a region) and the assistant's process (its notes,
    its hand-over) both read it, change it and write it back. Done at the same moment, the one that
    wrote last undid the other: a Stop pressed while the assistant noted an edit was lost (4 times
    in 12, in a test), the image stayed locked and the assistant went on. Read inside the block."""
    from recap import safewrite

    return safewrite.one_at_a_time(_file(ws, sha).with_name(_file(ws, sha).name + ".changing"), 30.0, 30.0)


def _record(ws, sha: str, text: str, change=None) -> dict:
    """The agent notes what it did: the record as it is now (not as it was when the work began; the
    person may have stopped it meanwhile, which check() then says), with the note and `change(d)`."""
    with _changing(ws, sha):
        d = check(ws, sha)
        if change is not None:
            change(d)
        _log(d, text)
        return _write(ws, sha, d)


def stamp(ws, sha: str) -> float:
    """When the image's agent file last changed (0: there is none). The app watches this."""
    try:
        return float(_file(ws, sha).stat().st_mtime_ns)
    except OSError:
        return 0.0


def all_states(ws) -> dict[str, dict]:
    """{sha: state} of every image an agent is on now (working, or waiting for a person)."""
    from recap.workspace import DATA_DIR

    out = {}
    folder = Path(ws.root) / DATA_DIR / FOLDER
    for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if f.name == REQUEST:
            continue
        d = state(ws, f.stem)
        if d and d["status"] in ACTIVE:
            out[f.stem] = d
    return out


def locked(ws, sha: str) -> bool:
    """The agent is working on the image now: a person does not edit or run it (they can stop it)."""
    d = state(ws, sha)
    return bool(d) and d["status"] == "working"


def _name(ws, sha: str) -> str:
    return ws.image(sha)["image"]["name"]


def _log(d: dict, text: str) -> None:
    d.setdefault("log", []).append({"at": _now(), "text": " ".join(str(text).split())[:300]})
    d["beat"] = _now()


# ---- a request from the person (the app's "Ask the assistant" button) -------------------------------
REQUEST = "request.json"  # in recap-data/agent/: the latest request that no agent has taken up yet


def prompt_for(ws, sha: str, steps: list[str] | None = None) -> str:
    """What the person asks the assistant for one image, in words (one line, no quotes: it is
    also passed to assistants on their command line)."""
    name = _name(ws, sha)
    todo = [s for s in (steps or available_steps(ws, sha)) if s not in ws.substeps(sha)] or available_steps(ws, sha)
    titles = {s.name: s.title for s in _steps.for_image(ws, sha)}
    names = ", ".join(titles.get(s, s) for s in todo)
    return (
        f"Use recap to make the masks of the image {name} in the workspace {Path(ws.root).name}, step by step "
        f"({names}): call start_mask_work, work on each step, submit it and wait for my review in recap before the "
        "next one. Show me a picture of what you did at each step."
    )


def ask(ws, sha: str, by: str | None = None, text: str | None = None) -> str:
    """Record the person's request for an image and return the prompt for the assistant. An agent
    sees it in workspace_overview; it is forgotten once an agent starts on that image. text: the
    request in words (recap.ai.prompts; default: make the image's masks step by step)."""
    text = text or prompt_for(ws, sha)
    f = _file(ws, sha).with_name(REQUEST)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"sha": sha, "image": _name(ws, sha), "by": by, "at": _now(), "prompt": text}, indent=1),
                 encoding="utf-8")  # fmt: skip
    return text


def request(ws) -> dict | None:
    """The person's request that no agent has taken up yet: {image, prompt, at}, or None."""
    from recap.workspace import DATA_DIR

    try:
        d = json.loads((Path(ws.root) / DATA_DIR / FOLDER / REQUEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {k: d.get(k) for k in ("image", "prompt", "at")} if isinstance(d, dict) and d.get("image") else None


def _taken(ws, sha: str) -> None:
    """An agent started on the image the person asked for: the request is done with."""
    f = _file(ws, sha).with_name(REQUEST)
    try:
        if json.loads(f.read_text(encoding="utf-8")).get("sha") == sha:
            f.unlink()
    except (OSError, ValueError):
        pass


# ---- the agent's side -------------------------------------------------------------------------------
def available_steps(ws, sha: str) -> list[str]:
    """The steps of this image's masks, in order: recap's own (the marker only with a marker channel)
    and the ones the workspace's modules add (recap.steps)."""
    return [s.name for s in _steps.for_image(ws, sha)]


def lab(d: dict, step: str | None = None) -> str:
    """A step's label for people ("B ICP8+"), as it was when the agent started on the image."""
    step = step or d.get("step") or ""
    return (d.get("labels") or {}).get(step) or SUB_LABELS.get(step, step)


def ops_for(ws, sha: str, step: str) -> tuple[str, ...]:
    """The operations of edit_masks that belong to a step."""
    return STEP_OPS.get(step) or MODULE_STEP_OPS


def begin(ws, sha: str, agent: str = "AI agent", step: str | None = None, resume_after_stop: bool = False) -> dict:
    """Start (or go on with) an agent's work on an image: see _begin. The record is read, decided on
    and written as one step (the person may be stopping the agent, or sending it a region, now)."""
    with _changing(ws, sha):
        out = _begin(ws, sha, agent, step, resume_after_stop)
    from recap import busy

    # The app looks once a second. Wait until the one that has this image open has locked it and
    # kept what the person had not saved (a draft), so that nothing the agent does next can meet a
    # stroke the person is still drawing.
    busy.wait_until_seen(ws, sha, stamp(ws, sha))
    return out


def _begin(ws, sha: str, agent: str, step: str | None, resume_after_stop: bool) -> dict:
    """The agent starts (or goes on with) an image: it is locked in the app from now. step: where to
    start (default: the first sub-step no person has accepted). A person stopped the agent on this
    image: refused unless resume_after_stop (the person asked for it)."""
    if not ws.channels_chosen([sha]).get(sha):
        raise RecapError(
            f"{_name(ws, sha)}: nobody has said which stain is in which channel yet, and recap does not guess. Ask "
            "the person to choose them (recap's app: open the image, step 2 Channels, Choose stains...), then start "
            "again."
        )
    d = state(ws, sha)
    if d and d["status"] == "stopped" and not resume_after_stop:
        raise RecapError(
            f"{_name(ws, sha)}: {d.get('stop', {}).get('by') or 'the person'} stopped the agent's work on this image. "
            "Go on with it only if they ask you to (then: resume_after_stop=true)."
        )
    steps = available_steps(ws, sha)
    accepted = ws.substeps(sha)
    asked = d if d and d["status"] == "working" and d.get("region") else None  # (a region a person sent: its step)
    step = step or (asked["step"] if asked else None) or next((s for s in steps if s not in accepted), steps[0])
    if step not in steps:
        raise RecapError(f"{_name(ws, sha)} has no step {step!r}: one of {', '.join(steps)}")
    spec = _steps.find(ws, sha, step)
    missing = [n for n in spec.needs if n not in accepted]
    if missing:
        raise RecapError(
            f"{spec.title} needs {', '.join(missing)} first: a person accepts them before the masks made from them."
        )
    new = {
        "sha": sha,
        "image": _name(ws, sha),
        "agent": agent,
        "status": "working",
        "step": step,
        "note": "",
        "started": (d or {}).get("started") if d and d["status"] in ACTIVE else _now(),
        "answer": None,
        "stop": None,
        "labels": _steps.labels(_steps.for_image(ws, sha)),
        "log": (d or {}).get("log", []) if d and d["status"] in ACTIVE else [],
    }
    new["started"] = new["started"] or _now()
    if asked and asked["step"] == step:
        new["region"] = asked["region"]  # (the bar goes on saying which region it is on)
    for s in _steps.for_image(ws, sha):  # (the image keeps the modules' versions its work starts with)
        if not s.own:
            _steps.pin(ws, sha, s.module)
    _log(new, f"{agent} started on {lab(new)}.")
    _taken(ws, sha)
    return _write(ws, sha, new)


def reserve(ws, sha: str, step: str, region: int, by: str | None = None, agent: str | None = None) -> dict:
    """A person sent a region to the assistant while none was on the image (recap.regions.send): the
    image is locked from now, as while an agent works, until the assistant takes it up
    (start_mask_work), hands the step over, or the person presses Stop. The state is "working" with
    "pending": the assistant has not started yet."""
    d = state(ws, sha)
    new = {
        "sha": sha,
        "image": _name(ws, sha),
        "agent": agent or (d or {}).get("agent") or "The assistant",
        "status": "working",
        "step": step,
        "note": "",
        "started": _now(),
        "answer": None,
        "stop": None,
        "labels": _steps.labels(_steps.for_image(ws, sha)),
        "log": (d or {}).get("log", []),
        "region": int(region),
        "pending": True,
    }
    with _changing(ws, sha):
        new["log"] = (state(ws, sha) or {}).get("log", new["log"])  # (as it is now)
        _log(new, f"{by or 'The person'} sent region {region} of {lab(new)} to the assistant. The image is locked.")
        return _write(ws, sha, new)


def check(ws, sha: str, working: bool = True) -> dict:
    """The agent's state for an image it is about to change; RecapError when it may not go on (not
    started, stopped by the person, or waiting for the person's answer)."""
    d = state(ws, sha)
    name = _name(ws, sha)
    if d is None or d["status"] == "done":
        raise RecapError(f"{name}: call start_mask_work first (the image is then locked for the person).")
    if d["status"] == "stopped":
        who = (d.get("stop") or {}).get("by") or "The person"
        raise RecapError(f"{name}: {who} stopped your work on this image. Do not go on with it unless they ask you to.")
    if working and d["status"] == "review":
        raise RecapError(
            f"{name}: {lab(d)} is with the person for review. Call wait_for_review; change nothing "
            "until they accept it or send it back."
        )
    if working and d.get("pending"):  # (a region a person sent while no agent was on the image: it has started)
        with _changing(ws, sha):
            d = state(ws, sha) or d
            if d.get("pending") and d["status"] == "working":
                d.pop("pending")
                d = _write(ws, sha, d)
    return d


def note(ws, sha: str, text: str) -> None:
    """Record what the agent did (the app shows it)."""
    with _changing(ws, sha):
        d = state(ws, sha)
        if d:
            _log(d, text)
            _write(ws, sha, d)


def submit(ws, sha: str, message: str = "", unsure: list[dict] | None = None) -> dict:
    """The agent hands the step to the person: the app unlocks the image for review. The step's
    low-confidence places are listed for the person (recap.regions: recap's own checks, and `unsure`,
    what the agent says it is not sure of)."""
    from recap import regions

    d = check(ws, sha)
    listed = regions.refresh(ws, sha, d["step"], unsure, d.get("agent"))  # (a wrong `unsure` is refused here)
    with _changing(ws, sha):
        d = check(ws, sha)  # (as it is now: the person may have stopped it while the regions were drawn)
        d["status"], d["note"], d["answer"] = "review", str(message)[:1000], None
        d.pop("region", None)
        d.pop("pending", None)
        _log(d, f"Submitted {lab(d)} for review" + (f": {message}" if message else ".")
             + (f" {len(listed)} region(s) to check." if listed else ""))  # fmt: skip
        out = _write(ws, sha, d)
    from recap import stats

    stats.record_quietly(ws, sha)  # (what the assistant made, kept as a row of the image's results)
    return out


def review(ws, sha: str, wait_s: float = 0, tick: float = 0.5) -> dict:
    """What the person answered to the submitted step, waiting up to wait_s seconds for it:
    {"status": "waiting"} | {"status": "accepted", "next_step": ... or None (all done)} |
    {"status": "sent back", "note": ...} | {"status": "stopped"}."""
    end = time.monotonic() + max(0.0, float(wait_s))
    heard = 0.0
    while True:
        if time.monotonic() - heard > 3:  # (the app sees that the assistant is listening: listening())
            heard = time.monotonic()
            _hears(ws, sha)
        d = state(ws, sha)
        if d is None:
            raise RecapError(f"{_name(ws, sha)}: no agent work is recorded for this image.")
        if d["status"] == "stopped":
            return {"status": "stopped", "by": (d.get("stop") or {}).get("by"), "do": "Stop working on this image."}
        a = d.get("answer")
        if d["status"] == "done":
            return {"status": "accepted", "next_step": None, "note": (a or {}).get("note", ""), "all_done": True}
        if d["status"] == "working" and a:
            if a.get("accepted"):
                return {"status": "accepted", "next_step": d["step"], "note": a.get("note", "")}
            return {"status": "sent back", "step": d["step"], "note": a.get("note", ""), "do": "Fix it, submit again."}
        if d["status"] == "working":
            return {"status": "working", "step": d["step"], "do": "Nothing is submitted: work, then submit_step."}
        if time.monotonic() >= end:
            try:  # (it stops listening now: the app tells the person to write to it when they answer)
                _ear(ws, sha).unlink()
            except OSError:
                pass
            do = (
                f"The person has not answered yet. Do not call again now: tell them in the chat that {lab(d)} "
                "waits for them in recap, and end your turn. When they answer, recap's app brings them back to "
                "this chat to write to you (go): call wait_for_review then."
            )
            return {"status": "waiting", "step": d["step"], "do": do}
        time.sleep(tick)


def go_on(ws, sha: str) -> str:
    """What to tell an assistant that stopped waiting, so that it goes on with an image: in words
    for its chat (the app writes them into its box; recap.gui.agentbar.wake)."""
    d = state(ws, sha) or {}
    a = d.get("answer") or {}
    name = _name(ws, sha)
    if d.get("pending"):
        what = f"I sent you region {d.get('region')} of {lab(d)} to correct"
    elif a and not a.get("accepted"):
        what = f"I sent {lab(d, a.get('step'))} back to you" + (f": {a['note']}" if a.get("note") else "")
    elif a:
        what = f"I accepted {lab(d, a.get('step'))}; {lab(d)} is next"
    else:
        what = f"you were working on {lab(d)}"
    return (
        f"Go on with the image {name} in recap: {what}. Call recap's wait_for_review for {name} (or "
        "mask_work_status) to see where it stands, then do what it says. The image is locked for you in recap's app."
    )


def _ear(ws, sha: str) -> Path:
    return _file(ws, sha).with_suffix(".listening")


def _hears(ws, sha: str) -> None:
    """The assistant is waiting for the person's answer right now (wait_for_review): noted in a file
    of its own, so that writing it can never undo an answer the person gives at the same moment."""
    try:
        f = _ear(ws, sha)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(_now(), encoding="utf-8")
    except OSError:
        pass


def listening(ws, sha: str, within: float = 10.0) -> bool:
    """Whether the assistant waited for the person's answer within the last `within` seconds
    (while it waits, it says so every 3 seconds; when it stops waiting, the note is taken away). An
    assistant in a chat answers only while its turn runs: once it stopped waiting (it gave up, the
    chat ended its turn), nothing the person does in recap reaches it until they write to it again.
    False then: the app opens the assistant with what to go on with (RecapWindow.wake_assistant)."""
    try:
        return time.time() - _ear(ws, sha).stat().st_mtime <= within
    except OSError:
        return False


# ---- the person's side (the app, or `recap agent`) ---------------------------------------------------
def answer(ws, sha: str, accepted: bool, note_text: str = "", by: str | None = None) -> dict | None:
    """The person's answer to the step in review. Accepted: the agent goes on with the next sub-step
    no person has accepted (none left: done). Sent back: the agent works on the same step again."""
    with _changing(ws, sha):
        return _answer(ws, sha, accepted, note_text, by)


def _answer(ws, sha: str, accepted: bool, note_text: str, by: str | None) -> dict | None:
    d = state(ws, sha)
    if d is None or d["status"] != "review":
        return d
    step = d["step"]
    d["answer"] = {"accepted": bool(accepted), "note": str(note_text)[:1000], "by": by, "at": _now(), "step": step}
    who = by or "The person"
    if accepted:
        done = {**ws.substeps(sha), step: {}}
        order = _steps.for_image(ws, sha)
        st = _steps.states(order, done, ran=True)
        nxt = next((s.name for s in order if st[s.name] == "todo"), None)
        _log(d, f"{who} accepted {lab(d, step)}.")
        d["status"], d["step"] = ("working", nxt) if nxt else ("done", step)
    else:
        _log(d, f"{who} sent {lab(d, step)} back" + (f": {note_text}" if note_text else "."))
        d["status"] = "working"
    return _write(ws, sha, d)


def stop(ws, sha: str, by: str | None = None) -> dict | None:
    """The person stops the agent on an image: it is theirs again, with the agent's draft as it is."""
    with _changing(ws, sha):
        d = state(ws, sha)
        if d is None or d["status"] not in ACTIVE:
            return d
        d["status"], d["stop"] = "stopped", {"by": by, "at": _now()}
        d.pop("pending", None)
        d.pop("region", None)
        _log(d, f"{by or 'The person'} stopped the agent.")
        out = _write(ws, sha, d)
    from recap import regions

    try:
        regions.give_back(ws, sha)  # (what was sent to it is the person's to check again)
    except OSError:
        pass
    if d.get("step"):
        regions.recheck(ws, sha, d["step"])  # (its masks as it left them: what to look at first)
    return out


def clear(ws, sha: str) -> None:
    """Forget the agent's record for an image (its masks stay)."""
    _file(ws, sha).unlink(missing_ok=True)


def ago(d: dict) -> str:
    """How long ago the agent last did something, for people."""
    from datetime import datetime

    try:
        s = (datetime.now() - datetime.fromisoformat(str(d.get("beat")).replace("Z", ""))).total_seconds()
    except (TypeError, ValueError):
        return ""
    s = max(0, int(s))
    return "just now" if s < 20 else f"{s} s ago" if s < 120 else f"{s // 60} min ago"


def headline(d: dict) -> str:
    """One line on where the agent's work on an image stands, for people."""
    step = lab(d)
    agent = d.get("agent") or "The agent"
    if d["status"] == "working" and d.get("pending"):
        return (
            f"Waiting for {agent[0].lower() + agent[1:] if agent.startswith('The ') else agent} to start on region "
            f"{d.get('region')} of {step} (asked {ago(d) or '?'}). The image is locked: press Enter in the chat "
            "that opened (the request is written there; if not, paste it), or Stop the agent to have the image back."
        )
    if d["status"] == "working":
        what = f"correcting region {d['region']} of {step}" if d.get("region") else f"working on {step}"
        return (f"{agent} is {what} (last activity {ago(d) or '?'}). The image is locked. If its chat is idle, "
                "type go there; no answer? Open the assistant.")  # fmt: skip
    if d["status"] == "review":
        said = f' It says: "{d["note"]}"' if d.get("note") else ""
        return f"{agent} finished {step} and waits for you: look, correct if needed, then accept or send back.{said}"
    if d["status"] == "stopped":
        return f"{agent} was stopped on {step}. Its masks are a draft you can go on from."
    return f"{agent}'s work on this image is done."


# ---- the masks, without the app ---------------------------------------------------------------------
def _channels(ws, sha: str) -> np.ndarray:
    from recap.io import load_channels

    return load_channels(ws.image_path(sha))


def load_edit(ws, sha: str, source: str = "latest"):
    """(OutlineEdit, channels, cfg) of the image's masks as the app's editor would open them: the
    latest correction (a draft too), else the counting method's run. source "run": the run's own
    masks, whatever was corrected since (after the image was run again). RecapError: not run yet."""
    import tifffile

    from recap import overlap
    from recap.corrected import mask_extras, saved_marker, vrc_mask
    from recap.gui.editing import OutlineEdit

    cfg = ws.resolve(sha).cfg
    img = _channels(ws, sha)
    edited, program, _ = ws.latest_masks(sha)
    info = ws.corrected_mask(sha, drafts=True) if source != "run" else None
    if info is not None and Path(info["path"]).is_file():
        path, marks = Path(info["path"]), dict(info["vrc"])
        vrc = vrc_mask(ws, sha, img, cfg, drafts=True)
        under, marker = mask_extras(ws, sha, img, cfg)
    elif program is not None and Path(program).is_file():
        path, marks = Path(program), {}
        vrc = vrc_mask(ws, sha, img, cfg, source="run")
        under, marker = overlap.load(path), saved_marker(path)
        if marker is None and cfg.input.neuron_channel is not None and cfg.input.neuron_channel < len(img):
            from recap.measure import find_marker_mask

            marker = find_marker_mask(img[cfg.input.neuron_channel], cfg.measurement)
    else:
        raise RecapError(f"{_name(ws, sha)} has no masks yet: segment it first (segment_nuclei).")
    labels = np.asarray(tifffile.imread(path)).astype(np.int32)
    edit = OutlineEdit(labels, marks, vrc, under, marker)
    edit.allow_overlap = True
    return edit, img, cfg


def save_edit(ws, sha: str, edit, by: str) -> Path:
    """Save the agent's masks as a draft (not used until a person accepts). The agent's own latest
    draft is replaced, so a session does not leave a file per edit."""
    edit.tidy_vrc()
    return ws.save_mask(sha, edit.labels, edited_by=by, vrc=edit.current_marks(), approve=False, vrc_labels=edit.vrc,
                        under=edit.under, marker=edit.marker, replace_draft=True)  # fmt: skip


def table(edit, img, cfg):
    from recap import stats

    return stats.mask_table(edit.labels, img, cfg, edit.current_marks(), edit.vrc, edit.under, edit.marker)


def summary(ws, sha: str, edit=None, img=None, cfg=None, rows: bool = True) -> dict:
    """The image's masks in numbers: counts, and one row per nucleus (id, centre x / y, area in pixels,
    mean normalised ICP8, ICP8+?, set by hand?, has a VRC?)."""
    from recap import stats

    if edit is None:
        edit, img, cfg = load_edit(ws, sha)
    t = table(edit, img, cfg)
    marks = edit.current_marks()
    out: dict[str, Any] = {
        "image": _name(ws, sha),
        "size": {"width": int(edit.labels.shape[1]), "height": int(edit.labels.shape[0])},
        "counts": stats.count_line(stats.of_table(t)),
        "icp8_threshold": float(cfg.measurement.icp8_min_mean),
        "accepted_steps": sorted(ws.substeps(sha)),
    }
    if edit.marker is not None:
        out["marker_mask_share"] = round(float(np.mean(edit.marker)), 4)
    added = {}
    for s in _steps.for_image(ws, sha):
        if not s.own:
            m = _steps.load_mask(ws, sha, s.name)
            added[s.name] = {"title": s.title, "module": s.module, "made": m is not None,
                             "pixels": int((m > 0).sum()) if m is not None else 0,
                             "made_with_version": _steps.made_with(ws, sha, s.name).get("version")}  # fmt: skip
            opts = _steps.options(s, ws, sha)
            if opts:  # (change them with change_settings: {"modules.<module>.<option>": value}, then make again)
                added[s.name]["settings"] = {f"modules.{s.module}.{k}": v["value"] for k, v in opts.items()}
    if added:
        out["module_steps"] = added
    pinned = _steps.versions(ws, sha)
    if (
        pinned
    ):  # (this image's versions of the modules; "default": what new images start with; "newest": the latest made)
        out["module_versions"] = pinned
    if rows:
        col = {c: c for c in t.columns}
        lab = next((c for c in ("label", "nucleus", "id") if c in col), None)
        listed = []
        for _, r in t.head(MAX_ROWS).iterrows():
            i = int(r[lab]) if lab else len(listed) + 1
            row = {"id": i}
            for key, names in (("x", ("x", "centroid_x")), ("y", ("y", "centroid_y")), ("area", ("area", "area_px"))):
                c = next((n for n in names if n in col), None)
                if c is not None:
                    row[key] = round(float(r[c]), 1)
            if "icp8_mean_norm" in col:
                row["icp8_mean"] = round(float(r["icp8_mean_norm"]), 4)
            if "icp8_pos" in col:
                row["icp8_positive"] = bool(r["icp8_pos"])
            if i in marks:
                row["set_by_hand"] = True
            if "has_vrc" in col:
                row["has_vrc"] = bool(r["has_vrc"])
            listed.append(row)
        out["nuclei"] = listed
        if len(t) > MAX_ROWS:
            out["note"] = f"the first {MAX_ROWS} of {len(t)} nuclei are listed"
    return out


# ---- operations ---------------------------------------------------------------------------------------
def _yx(points) -> np.ndarray:
    """[[x, y], ...] (as the agent gives them: x across, y down, pixels) as the editor's [(y, x), ...]."""
    a = np.asarray(points, float)
    if a.ndim != 2 or a.shape[1] != 2 or len(a) < 2:
        raise RecapError("points are [[x, y], [x, y], ...] in image pixels (x across, y down), at least two")
    return a[:, ::-1]


def _region(op: dict, need: int = 3) -> np.ndarray:
    """The closed shape of an operation: "points" (a polygon) or "circle": [x, y, radius]."""
    if op.get("circle") is not None:
        x, y, r = (float(v) for v in op["circle"])
        if r <= 0:
            raise RecapError("circle is [x, y, radius] with a radius above 0")
        a = np.linspace(0, 2 * np.pi, 48, endpoint=False)
        return np.column_stack([y + r * np.sin(a), x + r * np.cos(a)])
    if op.get("points") is None:
        raise RecapError(f'{op.get("op")}: give "points": [[x, y], ...] or "circle": [x, y, radius]')
    pts = _yx(op["points"])
    if len(pts) < need:
        raise RecapError(f"{op.get('op')}: a shape needs at least {need} points")
    return pts


def _at(edit, op: dict) -> tuple[float, float]:
    """The (y, x) an operation points at: "at": [x, y], or a pixel of "nucleus": id."""
    if op.get("at") is not None:
        x, y = (float(v) for v in op["at"])
        return y, x
    lab = op.get("nucleus")
    if lab is None:
        raise RecapError(f'{op.get("op")}: give "nucleus": id or "at": [x, y]')
    yx = np.argwhere(edit.labels == int(lab))
    if not len(yx):
        raise RecapError(f"there is no nucleus {lab} (ids change after edits: list the nuclei again)")
    y, x = yx[len(yx) // 2]
    return float(y), float(x)


NUCLEI_OPS = ("draw", "erase", "delete", "split", "merge", "move", "wand")
STEP_OPS = {
    "nuclei": NUCLEI_OPS,
    "icp8": ("set_call", "clear_calls"),
    "vrc": ("find_vrcs", "draw_vrc", "erase_vrc", "delete_vrc", "move_vrc", "wand_vrc"),
    "marker": ("find_marker", "draw_marker", "erase_marker", "delete_marker", "move_marker", "wand_marker"),
}
# a step a module added: made by the module's function, then corrected as any mask
MODULE_STEP_OPS = ("make", "draw_mask", "erase_mask", "delete_piece")
ALL_OPS = tuple(o for ops in STEP_OPS.values() for o in ops) + MODULE_STEP_OPS


def _module_step_op(ws, sha: str, step: str, mask, edit, op: dict):
    """One operation on a module step's mask; returns (the mask, what happened)."""
    from skimage import measure as _measure

    kind = op.get("op")
    if kind == "make":
        mask = _steps.make(ws, sha, step, edit.labels, {"vrc": edit.vrc, "marker": edit.marker})
        return (
            mask,
            f"made by the module: {int((mask > 0).sum())} pixels in {int(_measure.label(mask > 0).max())} pieces",
        )
    if mask is None:
        raise RecapError('this mask is not made yet: {"op": "make"} first')
    if kind in ("draw_mask", "erase_mask"):
        region = edit._inside(_region(op))
        if region is None or not region.any():
            raise RecapError(f"{kind}: the shape is empty")
        if kind == "erase_mask" and not (mask[region] > 0).any():
            raise RecapError("erase_mask: the shape touches nothing of the mask")
        mask = mask.copy()
        mask[region] = (int(mask.max()) + 1) if kind == "draw_mask" else 0
        return mask, "added to the mask" if kind == "draw_mask" else "taken out of the mask"
    if kind == "delete_piece":
        x, y = (float(v) for v in op.get("at") or (-1, -1))
        r, c = int(round(y)), int(round(x))
        if not (0 <= r < mask.shape[0] and 0 <= c < mask.shape[1]) or not mask[r, c]:
            raise RecapError('delete_piece: "at": [x, y] must be on a piece of the mask')
        pieces = _measure.label(mask > 0)
        mask = mask.copy()
        mask[pieces == pieces[r, c]] = 0
        return mask, "piece deleted"
    raise RecapError(f"unknown operation {kind!r}: one of {', '.join(MODULE_STEP_OPS)}")


def _wand(edit, img, cfg, op: dict, stain: str):
    from recap.gui.editing import wand

    inp = cfg.input
    index = {"dapi": inp.dapi_channel, "icp8": inp.vrc_channel, "marker": inp.neuron_channel}[stain]
    if index is None or index >= len(img):
        raise RecapError(f"this image has no {stain} channel")
    y, x = _at(edit, op)
    region = wand(img[index], y, x, float(op.get("tolerance", 0.5)))
    if region is None:
        raise RecapError(f"wand at x={x:.0f}, y={y:.0f}: nothing bright there")
    if region.sum() > 0.2 * region.size:
        raise RecapError("wand: that takes in a large part of the image; lower the tolerance")
    return region


def apply_one(edit, img, cfg, op: dict) -> str:
    """Do one operation on the masks; returns what happened (RecapError: nothing was changed)."""
    from recap.segment import combine

    kind = op.get("op")
    if kind == "draw":
        lab = edit.draw(_region(op))
        if not lab:
            raise RecapError("draw: nothing was added (the shape is empty, or lies on a nucleus)")
        return f"nucleus {lab} drawn"
    if kind == "erase":
        n = edit.erase(_region(op))
        if not n:
            raise RecapError("erase: the shape touches no nucleus")
        return f"erased from {n} nuclei"
    if kind == "delete":
        if op.get("nuclei") is not None:
            gone = [edit.delete_at(*_at(edit, {"op": kind, "nucleus": i})) for i in op["nuclei"]]
            return f"deleted nuclei {', '.join(str(g) for g in gone)}"
        if op.get("points") is not None or op.get("circle") is not None:
            n = edit.delete_in(_region(op))
            if not n:
                raise RecapError("delete: no nucleus lies mostly inside the shape")
            return f"deleted {n} nuclei"
        lab = edit.delete_at(*_at(edit, op))
        if not lab:
            raise RecapError("delete: there is no nucleus there")
        return f"deleted nucleus {lab}"
    if kind == "split":
        if op.get("line") is not None:
            new = edit.split(_yx(op["line"]))
        else:
            new = edit.split_lasso(_region(op))
        if not new:
            raise RecapError('split: nothing was cut ("line" must cross the nucleus from outside to outside)')
        return f"split: new nuclei {', '.join(str(n) for n in new)}"
    if kind == "merge":
        if op.get("nuclei") is not None:
            ids = [int(i) for i in op["nuclei"]]
            if len(set(ids)) < 2 or any(not edit.full(i).any() for i in ids):
                raise RecapError("merge: give at least two ids of nuclei that exist")
            edit._push()
            return f"merged into nucleus {edit._join(ids)}"
        lab = edit.merge_lasso(_region(op))
        if not lab:
            raise RecapError("merge: the shape has to touch at least two nuclei")
        return f"merged into nucleus {lab}"
    if kind == "move":
        lab = int(op.get("nucleus") or 0)
        if not edit.move(lab, float(op.get("dy", 0)), float(op.get("dx", 0))):
            raise RecapError("move: give a nucleus id and dx / dy in pixels (not both 0)")
        return f"nucleus {lab} moved"
    if kind == "wand":
        y, x = _at(edit, op)
        if edit.label_at(y, x):
            raise RecapError("wand: that spot is outlined already")
        lab = edit.draw(_wand(edit, img, cfg, op, "dapi"))
        if not lab:
            raise RecapError("wand: nothing was added")
        return f"nucleus {lab} outlined by the wand"
    if kind == "set_call":
        lab = int(op.get("nucleus") or 0)
        if not (edit.labels == lab).any():
            raise RecapError(f"set_call: there is no nucleus {lab}")
        value = op.get("icp8_positive")
        if value is None:
            edit.marks.pop(lab, None)
            return f"nucleus {lab}: the threshold decides again"
        edit.marks[lab] = bool(value)
        return f"nucleus {lab} set to ICP8{'+' if value else '-'}"
    if kind == "clear_calls":
        return f"{edit.clear_marks()} calls set by hand cleared: the threshold decides all"
    if kind == "find_vrcs":
        from recap.measure import find_vrcs

        _, vrc_n, _ = combine(img[cfg.input.dapi_channel], img[cfg.input.vrc_channel], cfg.normalization)
        edit.set_vrc(find_vrcs(edit.labels, vrc_n, cfg.measurement))
        return f"VRCs found in {edit.n_vrc()} nuclei"
    if kind == "find_marker":
        from recap.measure import find_marker_mask

        if cfg.input.neuron_channel is None:
            raise RecapError("this image has no marker channel")
        edit.set_marker(find_marker_mask(img[cfg.input.neuron_channel], cfg.measurement))
        return "marker mask found"
    if kind in ("draw_vrc", "wand_vrc"):
        lab = edit.draw_vrc(_region(op) if kind == "draw_vrc" else _wand(edit, img, cfg, op, "icp8"))
        if not lab:
            raise RecapError(f"{kind}: the shape is on no nucleus (a VRC lies inside a nucleus)")
        return f"VRC added to nucleus {lab}"
    if kind == "erase_vrc":
        if not edit.erase_vrc(_region(op)):
            raise RecapError("erase_vrc: the shape touches no VRC")
        return "VRC erased there"
    if kind == "delete_vrc":
        lab = edit.delete_vrc(*_at(edit, op))
        if not lab:
            raise RecapError("delete_vrc: no nucleus with a VRC there")
        return f"VRC of nucleus {lab} deleted"
    if kind in ("move_vrc", "move_marker"):
        y, x = _at(edit, op)
        if not edit.move_piece(kind[5:], y, x, float(op.get("dy", 0)), float(op.get("dx", 0))):
            raise RecapError(f'{kind}: "at" must be on the piece, with dx / dy in pixels (a VRC stays in its nucleus)')
        return "piece moved"
    if kind in ("draw_marker", "wand_marker"):
        if edit.marker is None:
            raise RecapError("this image has no marker mask")
        if not edit.draw_marker(_region(op) if kind == "draw_marker" else _wand(edit, img, cfg, op, "marker")):
            raise RecapError(f"{kind}: nothing was added")
        return "added to the marker mask"
    if kind == "erase_marker":
        if edit.marker is None or not edit.erase_marker(_region(op)):
            raise RecapError("erase_marker: the shape touches no marker mask")
        return "taken out of the marker mask"
    if kind == "delete_marker":
        y, x = _at(edit, op)
        if not edit.delete_marker(y, x):
            raise RecapError("delete_marker: no piece of the marker mask there")
        return "piece of the marker mask deleted"
    raise RecapError(f"unknown operation {kind!r}: one of {', '.join(ALL_OPS)}")


def edit_masks(ws, sha: str, ops: list[dict], by: str) -> dict:
    """Apply the agent's operations to the image's draft masks, in order; each one's result is
    reported, and one that fails changes nothing and does not stop the others. Only operations of
    the step the agent is on are taken (nuclei are not changed while it works on the VRCs)."""
    d = check(ws, sha)
    if not isinstance(ops, list) or not ops:
        raise RecapError('operations is a list like [{"op": "delete", "nucleus": 12}, ...]')
    if len(ops) > MAX_OPS:
        raise RecapError(f"at most {MAX_OPS} operations in one call")
    allowed = ops_for(ws, sha, d["step"])
    edit, img, cfg = load_edit(ws, sha)
    results, changed = [], 0
    own = d["step"] in STEP_OPS  # (else a module's step: its mask is a file of its own)
    extra = None if own else _steps.load_mask(ws, sha, d["step"])
    before = (edit.labels.copy(), edit.vrc.copy(), None if edit.marker is None else edit.marker.copy(),
              None if extra is None else extra.copy())  # fmt: skip
    for k, op in enumerate(ops, 1):
        try:
            if not isinstance(op, dict) or op.get("op") not in ALL_OPS:
                raise RecapError(f"unknown operation: one of {', '.join(allowed)}")
            if op["op"] not in allowed:
                raise RecapError(f"{op['op']} belongs to another step; you are on {lab(d)} ({', '.join(allowed)})")
            if own:
                said = apply_one(edit, img, cfg, op)
            else:
                extra, said = _module_step_op(ws, sha, d["step"], extra, edit, op)
            results.append({"n": k, "ok": True, "result": said})
            changed += 1
        except (RecapError, ValueError, TypeError, KeyError, IndexError) as e:
            results.append({"n": k, "ok": False, "error": str(e)})
    if changed:
        if own:
            save_edit(ws, sha, edit, by)
        else:
            _steps.save_mask(ws, sha, d["step"], extra)
        # (the person may have stopped it meanwhile: said now, the draft is kept)
        _record(ws, sha, f"{changed} edit(s) on {lab(d)}: " + "; ".join(r["result"] for r in results if r["ok"]))
    out = summary(ws, sha, edit, img, cfg, rows=False)
    boxes = _changed_boxes(before, edit, extra, ops) if changed else []
    return {"done": changed, "failed": len(ops) - changed, "results": results, "changed_boxes": boxes, **out}


def _changed_boxes(before, edit, extra, ops: list[dict], pad: int = 60, least: int = 256, most: int = 4) -> list:
    """Where the masks changed in an edit: boxes [x0, y0, x1, y1] with room around them (at least
    `least` pixels a side), one per place (changes far apart get a box each, at most `most`; more
    places than that: one box around all), for the pictures that go back with the answer. Compared
    by what is outlined, not by the nuclei's ids (which can be renumbered). A call set without a
    change of pixels: around those nuclei. []: nothing to point at."""
    from scipy import ndimage as ndi
    from skimage.segmentation import find_boundaries

    labels, vrc, marker, old_extra = before
    diff = ((labels > 0) != (edit.labels > 0)) | (vrc != edit.vrc)
    diff |= find_boundaries(labels, mode="inner") != find_boundaries(edit.labels, mode="inner")
    if marker is not None and edit.marker is not None:
        diff |= marker != edit.marker
    if old_extra is not None and extra is not None and old_extra.shape == np.shape(extra):
        diff |= old_extra != extra
    if not diff.any():
        named = [i for op in ops if isinstance(op, dict)
                 for i in ([op["nucleus"]] if "nucleus" in op else op.get("nuclei") or [])]  # fmt: skip
        ids = [int(i) for i in named if str(i).isdigit()]
        diff = np.isin(edit.labels, ids) if ids else diff
        if not diff.any():
            return []
    h, w = diff.shape
    k = 16  # (places are told apart on a coarse grid: changes closer than about 2 * pad are one place)
    coarse = np.zeros((-(-h // k), -(-w // k)), bool)
    ys, xs = np.nonzero(diff)
    coarse[ys // k, xs // k] = True
    near = ndi.binary_dilation(coarse, iterations=max(1, 2 * pad // k))
    found = ndi.find_objects(ndi.label(near)[0])
    if len(found) > most:
        found = [(slice(int(ys.min()) // k, int(ys.max()) // k + 1), slice(int(xs.min()) // k, int(xs.max()) // k + 1))]
    boxes = []
    for sy, sx in found:
        part = coarse[sy, sx]
        py, px = np.nonzero(part.any(axis=1))[0], np.nonzero(part.any(axis=0))[0]
        y0, y1 = (sy.start + int(py[0])) * k - pad, (sy.start + int(py[-1]) + 1) * k + pad
        x0, x1 = (sx.start + int(px[0])) * k - pad, (sx.start + int(px[-1]) + 1) * k + pad
        if x1 - x0 < least:
            x0, x1 = (x0 + x1 - least) // 2, (x0 + x1 + least) // 2
        if y1 - y0 < least:
            y0, y1 = (y0 + y1 - least) // 2, (y0 + y1 + least) // 2
        boxes.append([max(0, x0), max(0, y0), min(w, x1), min(h, y1)])
    return boxes


def nuclei(ws, sha: str, which: str = "doubtful", ids: list[int] | None = None,
           region: list[float] | None = None) -> dict:  # fmt: skip
    """The image's nuclei in numbers, short by default (list_nuclei). The counts and how the areas
    and ICP8 means are spread always; rows (as summary()) for: which="doubtful" the nuclei recap's
    own checks find doubtful (odd size or outline, an ICP8 mean close to the threshold; each with
    "why") and those whose call was set by hand; which="all" every nucleus; ids: these nuclei;
    region [x0, y0, x1, y1]: the nuclei whose centre is inside it."""
    from recap import regions

    if which not in ("doubtful", "all"):
        raise RecapError('which is "doubtful" or "all"')
    edit, img, cfg = load_edit(ws, sha)
    out = summary(ws, sha, edit, img, cfg, rows=True)
    rows = out.pop("nuclei", [])
    t = table(edit, img, cfg)
    spread = {}
    for key, col in (("area", "area"), ("icp8_mean", "icp8_mean_norm")):
        if col in t.columns and len(t):
            v = t[col].to_numpy(dtype=float)
            q = np.quantile(v, [0, 0.1, 0.25, 0.5, 0.75, 0.9, 1])
            places = 4 if key == "icp8_mean" else 0
            names = ("min", "p10", "p25", "median", "p75", "p90", "max")
            spread[key] = {n: round(float(x), places) for n, x in zip(names, q, strict=True)}
    out["nuclei_in_all"], out["spread"] = len(t), spread
    if ids is not None or region is not None:
        keep = {int(i) for i in ids or []}
        if region is not None:
            x0, y0, x1, y1 = (float(v) for v in region)
            keep |= {r["id"] for r in rows if min(x0, x1) <= r.get("x", -1) <= max(x0, x1)
                     and min(y0, y1) <= r.get("y", -1) <= max(y0, y1)}  # fmt: skip
        out["nuclei"] = [r for r in rows if r["id"] in keep]
        out["listed"] = "the nuclei asked for"
    elif which == "all":
        out["nuclei"], out["listed"] = rows, "every nucleus"
    else:
        thr = float(cfg.measurement.icp8_min_mean)
        marks = edit.current_marks()
        why: dict[int, str] = {}
        for step in ("nuclei", "icp8"):
            for f in regions.found_in(t, step, thr, marks):
                why.setdefault(int(f["nuclei"][0]), f["reason"])
        for i in marks:
            why.setdefault(int(i), "its ICP8 call was set by hand")
        out["nuclei"] = [{**r, "why": why[r["id"]]} for r in rows if r["id"] in why]
        out["listed"] = (
            f"{len(out['nuclei'])} doubtful of {len(t)} nuclei (odd size or outline, ICP8 mean close to the "
            'threshold, call set by hand). The others: which="all", ids=[...] or region=[x0, y0, x1, y1].'
        )
    return out


def use_current_module(ws, sha: str, module: str) -> dict:
    """The agent's image moves on to the workspace's current version of a module (after the agent
    changed the module for this image: a new step, a fix). Other images keep theirs. The image's
    steps are worked out again; masks already made stay, each with the version that made it."""
    d = check(ws, sha)
    was = (_steps.pins(ws, sha).get(module) or {}).get("now", {}).get("version")
    p = _steps.use_current(ws, sha, module)

    def change(d: dict) -> None:
        d["labels"] = _steps.labels(_steps.for_image(ws, sha))
        if d["step"] not in d["labels"]:  # (the step it was on is gone in this version: the first open one)
            st = _steps.states(_steps.for_image(ws, sha), ws.substeps(sha), ran=True)
            d["step"] = next((k for k, v in st.items() if v == "todo"), d["step"])

    d = _record(ws, sha, f"This image now uses {module} {p['now']['version']} (was {was or 'not pinned'}).", change)
    return {"module": module, "was": was, "now": p["now"]["version"], "first": p["first"]["version"],
            "steps": available_steps(ws, sha), "step": d["step"], "step_labels": d["labels"]}  # fmt: skip


def set_values(ws, sha: str, values: dict[str, Any], by: str):
    """Make some settings the image's own (as the app's settings page does); returns the settings."""

    values = dict(values or {})
    method_module = ws.active_method().split(":", 1)[0]
    other = {k: v for k, v in values.items() if k.startswith("modules.") and k.split(".")[1] != method_module}
    if other:  # (settings of a module that adds a step: kept with the image in recap.yaml)
        ws.update_level("image", sha, other, reason="set by the assistant", by=by)
        values = {k: v for k, v in values.items() if k not in other}
    cfg = ws.resolve(sha).cfg
    if not values:
        return cfg
    from recap import busy

    with busy.hold(ws, [sha], "changing its settings"):  # (the app shows the image again afterwards)
        return _set_values(ws, sha, values, by, cfg)


def _set_values(ws, sha: str, values: dict[str, Any], by: str, cfg):
    from recap.config import PipelineConfig

    d = cfg.model_dump(mode="json")
    for key, value in (values or {}).items():
        node = d
        parts = str(key).split(".")
        for p in parts[:-1]:
            if not isinstance(node.get(p), dict):
                raise RecapError(f"no setting {key!r} (get_settings lists them)")
            node = node[p]
        if parts[-1] not in node:
            raise RecapError(f"no setting {key!r} (get_settings lists them)")
        node[parts[-1]] = value
    try:
        new = PipelineConfig.model_validate(d)
    except ValueError as e:
        raise RecapError(f"those values are not valid: {e}") from e
    ws.save_image_settings(sha, new, by=by)
    return new


def segment(ws, sha: str, values: dict[str, Any] | None, by: str) -> dict:
    """Step A from the settings: make `values` the image's own settings, run the image, and start the
    draft again from that run's masks."""
    d = check(ws, sha)
    if d["step"] != "nuclei":
        raise RecapError(f"The nuclei are accepted; you are on {lab(d)}. A person reopens the nuclei.")
    from recap.runner import run_workspace

    if values:
        set_values(ws, sha, values, by)
    _record(ws, sha, "Segmenting the image" + (f" with {values}" if values else "") + "...")
    res = run_workspace(ws, images=[ws.image_path(sha)])
    edit, img, cfg = load_edit(ws, sha, source="run")
    save_edit(ws, sha, edit, by)
    _record(ws, sha, f"Segmented: {edit.n_nuclei} nuclei.")
    out = {"run": getattr(res, "status", "done"), **summary(ws, sha, edit, img, cfg, rows=False)}
    return _checked(ws, sha, "nuclei", out)


def _checked(ws, sha: str, step: str, out: dict) -> dict:
    """An answer with what recap's own checks found in the masks just made: the low-confidence
    regions are listed for the person at once (the app shows them), not only at submit_step."""
    from recap import regions

    n = regions.recheck(ws, sha, step)
    if n:
        out["regions_to_check"] = (
            f"recap lists {n} low-confidence region(s) of these masks for the person (regions_to_check shows "
            "them to you, with pictures). Look at them: fix what is clearly wrong, and name what you are "
            "still unsure of in submit_step's `unsure`."
        )
    return out


def set_threshold(ws, sha: str, value: float, by: str) -> dict:
    """Step B: the ICP8+ threshold (mean normalised ICP8 of a nucleus, 0 to 1) as the image's setting."""
    d = check(ws, sha)
    if d["step"] != "icp8":
        raise RecapError(f"You are on {lab(d)}: the threshold belongs to {lab(d, 'icp8')}.")
    set_values(ws, sha, {"measurement.icp8_min_mean": float(value)}, by)
    edit, img, cfg = load_edit(ws, sha)
    save_edit(ws, sha, edit, by)  # (the draft's numbers are made again with it)
    _record(ws, sha, f"ICP8+ threshold set to {float(value):g}.")
    return _checked(ws, sha, "icp8", summary(ws, sha, edit, img, cfg, rows=False))


# ---- pictures -----------------------------------------------------------------------------------------
COLOURS = {"dapi": (60, 110, 255), "icp8": (60, 255, 90), "marker": (255, 70, 70)}
SPARE = ((255, 70, 70), (255, 220, 60), (230, 90, 255), (60, 230, 230), (200, 200, 200))  # other stains, in turn
POS, NEG, VRC, MARK = (255, 0, 255), (0, 255, 255), (255, 170, 0), (255, 255, 0)
MASKS = ("nuclei", "vrc", "marker")  # recap's own masks (a module's step masks are named by the step)
SNAPSHOTS = "snapshots"  # in the workspace's folder: the pictures taken (snapshot)


def view_options(ws, sha: str) -> dict[str, Any]:
    """Everything that can be switched on or off in a picture of this image, as in the app: {"size":
    [width, height], "channels": [{"name", "channel", "colour"}] (the stains a person chose, then
    the channels nobody named as "channel N"), "masks": [{"name", "what", "there"}] (recap's masks
    and the masks of steps that modules added), "chosen": its stains were chosen by a person}."""
    img = _channels(ws, sha)
    chosen = bool(ws.channels_chosen([sha]).get(sha))
    named: dict[int, str] = {}
    marker = None
    if chosen:
        inp = ws.resolve(sha).cfg.input
        named = {ch: n for n, ch in inp.stains.items()} | {inp.dapi_channel: "dapi", inp.vrc_channel: "icp8"}
        marker = inp.neuron_channel
        if marker is not None:
            named.setdefault(marker, "marker")
    spare = iter(SPARE)
    channels = []
    for k in range(len(img)):
        name = named.get(k, f"channel {k}")
        colour = COLOURS.get("marker" if k == marker and name not in COLOURS else name) or next(spare, SPARE[-1])
        channels.append({"name": name, "channel": k, "colour": "#{:02x}{:02x}{:02x}".format(*colour)})
    try:
        edit, _, _ = load_edit(ws, sha)
    except RecapError:
        edit = None
    masks = [
        {"name": "nuclei", "what": "outlines: magenta ICP8+, cyan ICP8-", "there": edit is not None},
        {"name": "vrc", "what": "the VRC mask, filled orange", "there": edit is not None and bool(edit.vrc.any())},
        {"name": "marker", "what": "the marker mask, yellow outline",
         "there": edit is not None and edit.marker is not None},
    ]  # fmt: skip
    for st in _steps.for_image(ws, sha):
        if not st.own:
            there = _steps.load_mask(ws, sha, st.name) is not None
            masks.append({"name": st.name, "what": f"{st.title} (module {st.module}), white outline", "there": there})
    h, w = img.shape[1:]
    return {"image": _name(ws, sha), "size": [int(w), int(h)], "chosen": chosen, "channels": channels, "masks": masks}


def picture(ws, sha: str, show: str = "both", region: list[float] | None = None, channels: list[str] | None = None,
            max_size: int = 1024, ids: bool = True, fmt: str = "jpeg") -> bytes:  # fmt: skip
    """A picture of the image and/or its masks for an assistant to look at (show_image), as a JPEG:
    a quarter of a PNG's size or less, so it is sent and read faster. show: "image", "masks" (the
    masks over black) or "both"; the rest as render()."""
    if show not in ("image", "masks", "both"):
        raise RecapError('show is "image", "masks" or "both"')
    return render(ws, sha, [] if show == "masks" else channels, [] if show == "image" else None, region, max_size, ids,
                  fmt=fmt)  # fmt: skip


def as_jpeg(data: bytes | None) -> bytes | None:
    """A PNG picture as a JPEG (what is sent to an assistant; the files people keep stay PNG)."""
    import io

    from PIL import Image

    if not data:
        return data
    buf = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").save(buf, "JPEG", quality=JPEG_QUALITY, subsampling=0)
    return buf.getvalue()


def scene(ws, sha: str, edit=None, img=None, cfg=None, table=None) -> dict[str, Any]:
    """What render() needs of an image, to draw several pictures of it without reading and measuring
    it again for each (the regions to check): pass it as render(..., scene=...). What is given here
    (the masks, the channels, the settings, the nuclei's table) is used as it is; the rest is read
    when a picture first needs it and kept."""
    return {"edit": edit, "img": img, "cfg": cfg, "table": table, "levels": {}}


def render(
    ws,
    sha: str,
    channels: list[str] | None = None,
    masks: list[str] | None = None,
    region: list[float] | None = None,
    max_size: int = 1024,
    ids: bool = True,
    limit: int = 1568,
    scene: dict | None = None,
    fmt: str = "png",
) -> bytes:
    """A PNG (fmt "jpeg": a JPEG) of the image as the app would show it with these things switched on. channels: names
    from view_options (a stain: "dapi", "icp8", "vimentin", ...; "marker"; or "channel N"); None:
    every channel; []: none (the masks over black). masks: "nuclei", "vrc", "marker" and the names of
    module steps; None: all there are; []: none. region: [x0, y0, x1, y1] in image pixels (default:
    the whole image). max_size: the longer side, in pixels (64 to limit). ids: each nucleus's id is
    written on it (with the nuclei shown). Colours: view_options."""
    import io

    from PIL import Image, ImageDraw
    from skimage.segmentation import find_boundaries

    sc = scene if scene is not None else {"levels": {}}
    cfg = sc.get("cfg") if sc.get("cfg") is not None else ws.resolve(sha).cfg
    img = sc.get("img") if sc.get("img") is not None else _channels(ws, sha)
    if "opts" not in sc:
        sc["opts"] = view_options(ws, sha)
    opts = sc["opts"]
    sc["cfg"], sc["img"] = cfg, img
    h, w = img.shape[1:]
    x0, y0, x1, y1 = (0, 0, w, h) if not region else (int(round(float(v))) for v in region)
    x0, y0, x1, y1 = max(0, min(x0, x1)), max(0, min(y0, y1)), min(w, max(x0, x1)), min(h, max(y0, y1))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise RecapError(f"region is [x0, y0, x1, y1] inside the image ({w} x {h} pixels)")
    known = {c["name"]: c for c in opts["channels"]} | {f"channel {c['channel']}": c for c in opts["channels"]}
    if opts["chosen"] and cfg.input.neuron_channel is not None:
        known.setdefault("marker", next(c for c in opts["channels"] if c["channel"] == cfg.input.neuron_channel))
    wanted = [c["name"] for c in opts["channels"]] if channels is None else [str(c).strip().lower() for c in channels]
    if unknown := [c for c in wanted if c not in known]:
        raise RecapError(f"No channel named {', '.join(unknown)} in this image. It has: "
                         f"{', '.join(c['name'] for c in opts['channels'])}.")  # fmt: skip
    mask_names = [m["name"] for m in opts["masks"]]
    on = mask_names if masks is None else [str(m).strip().lower() for m in masks]
    if unknown := [m for m in on if m not in mask_names]:
        raise RecapError(f"No mask named {', '.join(unknown)} for this image. It has: {', '.join(mask_names)}.")
    rgb = np.zeros((y1 - y0, x1 - x0, 3), np.float32)
    for k in dict.fromkeys(known[c]["channel"] for c in wanted):
        colour = next(c["colour"] for c in opts["channels"] if c["channel"] == k)
        if k not in sc["levels"]:  # (of the whole image: a region looks as it does in the app)
            # (of a large image: every few pixels in each direction, a million in all, which gives the
            # same two levels to the eye and is found many times faster)
            every = max(1, int(np.ceil(np.sqrt(img[k].size / 1e6))))
            sc["levels"][k] = tuple(float(v) for v in np.percentile(img[k][::every, ::every], (0.5, 99.8)))
        lo, hi = sc["levels"][k]
        part = np.clip((img[k][y0:y1, x0:x1].astype(np.float32) - lo) / max(hi - lo, 1e-6), 0, 1)
        rgb += part[..., None] * (np.asarray([int(colour[i : i + 2], 16) for i in (1, 3, 5)], np.float32) / 255)
    out = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
    scale = min(1.0, max(64, min(int(max_size), int(limit))) / max(out.shape[:2]))
    centres = []
    edit = None
    if on:
        if sc.get("edit") is None and not sc.get("no_edit"):
            try:
                sc["edit"], _, _ = load_edit(ws, sha)
            except RecapError:
                sc["no_edit"] = True
        edit = sc.get("edit")
    if edit is not None:
        lab = edit.labels[y0:y1, x0:x1]
        if "marker" in on and edit.marker is not None:
            out[find_boundaries(edit.marker[y0:y1, x0:x1], mode="inner")] = MARK
        if "vrc" in on:
            vrc = edit.vrc[y0:y1, x0:x1] > 0
            out[vrc] = (0.45 * out[vrc] + 0.55 * np.asarray(VRC)).astype(np.uint8)
        if "nuclei" in on:
            if sc.get("table") is None:
                sc["table"] = table(edit, img, cfg)
            t = sc["table"]
            pos = (
                set(t.loc[t["icp8_pos"].astype(bool), "label"].astype(int))
                if "icp8_pos" in t and "label" in t
                else set()
            )
            edge = find_boundaries(lab, mode="inner") & (lab > 0)
            is_pos = np.isin(lab, list(pos))
            out[edge & is_pos], out[edge & ~is_pos] = POS, NEG
            for plane in edit.under:  # (the hidden parts of overlapping nuclei: their outlines too)
                p = plane[y0:y1, x0:x1]
                e = find_boundaries(p, mode="inner") & (p > 0)
                out[e & np.isin(p, list(pos))], out[e & ~np.isin(p, list(pos))] = POS, NEG
            if ids:
                from scipy import ndimage as ndi

                whole = (x0, y0, x1, y1) == (0, 0, w, h) and {"label", "x", "y"} <= set(t.columns)
                if whole:  # (the whole image: each nucleus's centre is in the table already)
                    for i, cx, cy in zip(t["label"], t["x"], t["y"], strict=True):
                        centres.append((int(i), float(cx) * scale, float(cy) * scale))
                else:
                    found = [int(v) for v in np.unique(lab) if v]
                    for i, (cy, cx) in zip(found, ndi.center_of_mass(lab > 0, lab, found), strict=True):
                        centres.append((i, cx * scale, cy * scale))
    for name in on:  # (masks of steps that modules added: white outlines)
        if name not in MASKS:
            m = _steps.load_mask(ws, sha, name)
            if m is not None:
                out[find_boundaries(m[y0:y1, x0:x1], mode="inner") & (m[y0:y1, x0:x1] > 0)] = (255, 255, 255)
    im = Image.fromarray(out)
    if max(out.shape[:2]) < 512:  # (a small image: enlarged, so outlines and ids can be told apart)
        scale = float(max(2, 512 // max(out.shape[:2])))
        centres = [(i, cx * scale, cy * scale) for i, cx, cy in centres]
        im = im.resize((round(out.shape[1] * scale), round(out.shape[0] * scale)), Image.NEAREST)
    if scale < 1:
        im = im.resize((max(1, round(out.shape[1] * scale)), max(1, round(out.shape[0] * scale))), Image.LANCZOS)
    if centres and len(centres) <= 400:
        pen = ImageDraw.Draw(im)
        for i, cx, cy in centres:
            pen.text(
                (cx - 3 * len(str(i)), cy - 5), str(i), fill=(255, 255, 255), stroke_width=1, stroke_fill=(0, 0, 0)
            )
    buf = io.BytesIO()
    if fmt == "jpeg":  # (full colour resolution: thin coloured outlines keep their colour)
        im.convert("RGB").save(buf, "JPEG", quality=JPEG_QUALITY, subsampling=0)
    else:
        im.save(buf, "PNG", compress_level=3)
    return buf.getvalue()


def snapshot(
    ws,
    sha: str,
    channels: list[str] | None = None,
    masks: list[str] | None = None,
    region: list[float] | None = None,
    max_size: int = 1024,
    ids: bool = False,
    title: str = "",
) -> dict:
    """Take a picture of the image with these things switched on (render) and keep it as a PNG file
    in the workspace's snapshots/ folder, at up to 4096 pixels. Returns {"file": its path, "name",
    "png": the picture at max_size (for the assistant and the chat), "shows": what is switched on,
    "title"}."""
    import re

    opts = view_options(ws, sha)
    small = render(ws, sha, channels, masks, region, max_size, ids)
    full = render(ws, sha, channels, masks, region, 4096, ids, limit=4096)
    shown_c = [c["name"] for c in opts["channels"]] if channels is None else [str(c).strip().lower() for c in channels]
    shown_m = [m["name"] for m in opts["masks"] if m["there"]] if masks is None else [str(m).lower() for m in masks]
    what = "-".join([*shown_c, *shown_m]) or "blank"
    folder = ws.root / SNAPSHOTS
    folder.mkdir(exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{Path(_name(ws, sha)).stem}_{what}")[:90]
    stamp = _now().replace(":", "").replace("-", "")
    f = folder / f"{stem}_{stamp}.png"
    n = 1
    while f.exists():
        n += 1
        f = folder / f"{stem}_{stamp}_{n}.png"
    f.write_bytes(full)
    return {
        "file": str(f),
        "name": f.name,
        "png": small,
        "title": title or f"{_name(ws, sha)}: {', '.join([*shown_c, *shown_m]) or 'nothing switched on'}",
        "shows": {"channels": shown_c, "masks": shown_m, "region": region, "ids": bool(ids)},
    }
