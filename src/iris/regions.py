"""Regions to check: the places of an image's masks that nobody is sure of yet.

When an assistant hands a step to the person (iris.agentwork.submit), the low-confidence places of
that step's masks are listed for the person:

    IRIS's own checks    a nucleus much larger or smaller than the others, an outline with deep dents
                          (merged? split?), an ICP8 mean close to the threshold
    the assistant         what it says it is unsure of (submit_step's `unsure`), with its reason
    a person              a place they flag themselves in the app, to have the assistant fix it

Each region has a box in image pixels, the nuclei in it, why it is listed, a question the assistant
may ask about it, and a picture (a PNG in the workspace's snapshots/regions/ folder: the app's
carousel shows it, and the assistant is sent it). A person clears a region ("accepted"), goes to it
and corrects it by hand, or sends it to the assistant ("sent"); what the assistant corrected comes
back for the person to look at ("open", corrected). Nothing here changes a mask or accepts a step.

    iris-data/agent/regions/<sha>.json     {"next": id, "regions": [...]}
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import numpy as np

from iris.errors import IrisError

FOLDER = "regions"  # in iris-data/agent/
PICTURES = "regions"  # in the workspace's snapshots/ folder
MAX_FOUND = 12  # regions IRIS's own checks list for one step (the most doubtful first)
MAX_SENT = 8  # pictures sent to the assistant in one answer
MIN_NUCLEI = 5  # sizes are compared with the others' only when there are this many
NEAR = 0.15  # an ICP8 mean within this share of the threshold is close to it
PAD = 30  # pixels around the nuclei of a region, at least
OPEN, ACCEPTED, SENT = "open", "accepted", "sent"
IRIS, ASSISTANT, PERSON = "iris", "assistant", "person"


# ---- the record ----------------------------------------------------------------------------------------
def _file(ws, sha: str) -> Path:
    from iris.workspace import DATA_DIR

    return Path(ws.root) / DATA_DIR / "agent" / FOLDER / f"{sha}.json"


def _read(ws, sha: str) -> dict:
    try:
        d = json.loads(_file(ws, sha).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"next": 1, "regions": []}
    if not (isinstance(d, dict) and isinstance(d.get("regions"), list)):
        return {"next": 1, "regions": []}
    for r in d["regions"]:  # (flagged by IRIS's own check before IRIS 7, when it was recap)
        if isinstance(r, dict) and r.get("by") == "recap":
            r["by"] = IRIS
    return d


def _write(ws, sha: str, d: dict) -> None:
    f = _file(ws, sha)
    f.parent.mkdir(parents=True, exist_ok=True)
    from iris import safewrite

    safewrite.write_json(f, d, indent=1)  # (the app and the assistant both read and write it)


def _one_change(fn):
    """The image's regions are read, changed and written back as one step: the app (the person
    accepts a region, sends one) and the assistant's process (it lists the regions again after an
    edit) both do it, and the one that wrote last undid the other."""
    import functools

    @functools.wraps(fn)
    def wrapped(ws, sha, *args, **kwargs):
        from iris import safewrite

        f = _file(ws, sha)
        with safewrite.one_at_a_time(f.with_name(f.name + ".changing"), 30.0, 30.0):
            return fn(ws, sha, *args, **kwargs)

    return wrapped


def stamp(ws, sha: str) -> float:
    """When the image's regions last changed (0: it has none)."""
    try:
        return _file(ws, sha).stat().st_mtime
    except OSError:
        return 0.0


def listing(ws, sha: str, step: str | None = None, status: str | None = OPEN) -> list[dict]:
    """The image's regions (default: those still to check), in the order they were listed."""
    return [
        r
        for r in _read(ws, sha)["regions"]
        if (status is None or r["status"] == status) and (step is None or r["step"] == step)
    ]


def get(ws, sha: str, rid: int) -> dict:
    for r in _read(ws, sha)["regions"]:
        if r["id"] == int(rid):
            return r
    raise IrisError(f"this image has no region {rid} to check")


def _now() -> str:
    from iris.workspace import now

    return now()


# ---- IRIS's own checks ----------------------------------------------------------------------------------
def found_in(table, step: str, threshold: float | None = None, by_hand=()) -> list[dict]:
    """The doubtful nuclei of a step's masks, from their table (one row per nucleus: label, area,
    solidity, icp8_mean_norm): [{nuclei: [id], kind, reason, question, score}], the most doubtful
    first, at most MAX_FOUND. Step "nuclei": sizes and outlines; "icp8": means close to the
    threshold (nuclei whose call a person or the assistant set by hand are not listed)."""
    out: dict[int, dict] = {}

    def add(lab: int, kind: str, reason: str, question: str, score: float) -> None:
        if lab not in out or score > out[lab]["score"]:
            out[lab] = {"nuclei": [lab], "kind": kind, "reason": reason, "question": question, "score": float(score)}

    if table is None or not len(table) or "label" not in table.columns:
        return []
    if step == "nuclei" and "area" in table.columns and len(table) >= MIN_NUCLEI:
        med = float(np.median(table["area"]))
        for r in table.itertuples():
            lab, ratio = int(r.label), float(r.area) / max(med, 1.0)
            dents = float(getattr(r, "solidity", 1.0) or 1.0)
            if ratio >= 1.8 and dents < 0.9:
                add(lab, "merged", f"{ratio:.1f} times the usual size with a dented outline: perhaps several nuclei "
                    "drawn as one", "How many nuclei are here?", 2 + ratio)  # fmt: skip
            elif ratio >= 2.5:
                add(lab, "large", f"{ratio:.1f} times the usual size: one large nucleus, or several drawn as one",
                    "How many nuclei are here?", 1 + ratio)  # fmt: skip
            elif ratio <= 0.3:
                add(lab, "small", f"much smaller than the others ({ratio:.2f} of the usual size): a piece of a "
                    "nucleus, or debris", "Is this a nucleus, a piece of its neighbour, or debris to delete?",
                    1 + 1 / max(ratio, 0.05) / 4)  # fmt: skip
            elif dents < 0.8:
                add(lab, "shape", f"its outline has deep dents (solidity {dents:.2f}): two nuclei, or a wrong border",
                    "Is this one nucleus, and where is its border?", 1 + (0.8 - dents) * 5)  # fmt: skip
    if step == "icp8" and threshold and "icp8_mean_norm" in table.columns:
        hand = {int(i) for i in by_hand}
        for r in table.itertuples():
            lab, v = int(r.label), float(r.icp8_mean_norm)
            off = abs(v - threshold) / threshold
            if lab not in hand and off < NEAR:
                call = "ICP8+" if v >= threshold else "ICP8-"
                add(lab, "threshold", f"its ICP8 mean ({v:.3f}) is close to the threshold ({threshold:.3f}): called "
                    f"{call}, but only just", "Is this nucleus ICP8 positive?", 1 + (NEAR - off) / NEAR)  # fmt: skip
    return sorted(out.values(), key=lambda r: -r["score"])[:MAX_FOUND]


def _box(edit, nuclei: list[int], box=None) -> list[int]:
    """The region's box [x0, y0, x1, y1] in image pixels: given, or around its nuclei with room to see."""
    h, w = edit.labels.shape
    if box is not None:
        try:
            x0, y0, x1, y1 = (float(v) for v in box)
        except (TypeError, ValueError):
            raise IrisError("a region is [x0, y0, x1, y1] in image pixels") from None
        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    else:
        ys, xs = np.nonzero(np.any([edit.full(int(i)) for i in nuclei], axis=0)) if nuclei else ((), ())
        if not len(ys):
            raise IrisError(f"no nucleus {', '.join(str(i) for i in nuclei) or '(none)'} in this image's masks")
        pad = max(PAD, 0.6 * max(ys.max() - ys.min(), xs.max() - xs.min()))
        x0, x1, y0, y1 = xs.min() - pad, xs.max() + pad, ys.min() - pad, ys.max() + pad
    x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(w, int(np.ceil(x1))), min(h, int(np.ceil(y1)))
    if x1 - x0 < 4 or y1 - y0 < 4:
        raise IrisError("the region is outside the image, or smaller than 4 pixels")
    return [x0, y0, x1, y1]


def _inside(edit, box: list[int]) -> list[int]:
    """The nuclei that reach into the box."""
    x0, y0, x1, y1 = box
    part = edit.labels[y0:y1, x0:x1]
    return sorted(int(i) for i in np.unique(part) if i)


def _key(r: dict) -> tuple:
    """What makes two regions the same place and doubt (ids change after edits: the box's middle is used)."""
    x0, y0, x1, y1 = r["box"]
    return (r["step"], r["kind"], round((x0 + x1) / 2 / 24), round((y0 + y1) / 2 / 24))


def _picture_file(ws, sha: str, r: dict) -> Path:
    from iris import agentwork

    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(agentwork._name(ws, sha)).stem)[:60]
    return Path(ws.root) / agentwork.SNAPSHOTS / PICTURES / f"{stem}_{r['step']}_region{r['id']}.png"


def draw(ws, sha: str, r: dict, max_size: int = 512, scene: dict | None = None) -> bytes | None:
    """The region's picture as the masks are now, kept as its PNG file. None if it cannot be drawn.
    scene (iris.agentwork.scene): for several regions of one image, so it is read and measured once."""
    from iris import agentwork

    try:
        # (the nuclei, and the mask of the region's own step: the other masks would only be in the way)
        own = {"vrc": ["nuclei", "vrc"], "marker": ["nuclei", "marker"]}.get(r["step"], ["nuclei"])
        if r["step"] not in ("nuclei", "icp8", "vrc", "marker"):
            own = ["nuclei", r["step"]]
        try:
            png = agentwork.render(ws, sha, None, own, [float(v) for v in r["box"]], max_size, True, scene=scene)
        except IrisError:  # (a mask of that name is not there: the nuclei alone)
            png = agentwork.render(ws, sha, None, ["nuclei"], [float(v) for v in r["box"]], max_size, True, scene=scene)
        f = _picture_file(ws, sha, r)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(png)
    except (IrisError, OSError, ValueError):
        return None
    r["picture"] = str(f.relative_to(ws.root)).replace("\\", "/")
    return png


def picture(ws, sha: str, r: dict, fresh: bool = False) -> bytes | None:
    """The region's PNG (drawn now if its file is gone). fresh: drawn again if the image's masks
    were saved after the picture was made (a person corrected them since), so it shows them as they are."""
    try:
        f = Path(ws.root) / r["picture"]
        if fresh and _masks_changed_at(ws, sha) > f.stat().st_mtime:
            return draw(ws, sha, dict(r)) or f.read_bytes()
        return f.read_bytes()
    except (OSError, KeyError, TypeError):
        return draw(ws, sha, dict(r))


def _masks_changed_at(ws, sha: str) -> float:
    """When the image's latest masks (corrected, else its run's) were written; 0 if unknown."""
    try:
        info = ws.image(sha)
        last = info["masks"][-1] if info["masks"] else (info["results"][-1] if info["results"] else {})
        path = last.get("path") or last.get("labels_path")
        return Path(ws.abs(path)).stat().st_mtime if path else 0.0
    except (IrisError, OSError, KeyError, TypeError):
        return 0.0


def _new(d: dict, step: str, box: list[int], nuclei: list[int], kind: str, reason: str, question: str, source: str,
         by: str | None) -> dict:  # fmt: skip
    r = {
        "id": int(d["next"]),
        "step": step,
        "box": [int(v) for v in box],
        "nuclei": [int(i) for i in nuclei],
        "kind": kind,
        "reason": " ".join(str(reason).split())[:400] or "to be looked at",
        "question": " ".join(str(question).split())[:200],
        "source": source,
        "by": by,
        "status": OPEN,
        "corrected": False,
        "at": _now(),
    }
    d["next"] = r["id"] + 1
    d["regions"].append(r)
    return r


def _step_of(ws, sha: str, step: str | None) -> str:
    from iris import agentwork

    steps = agentwork.available_steps(ws, sha)
    if step is None:
        d = agentwork.state(ws, sha)
        step = d["step"] if d and d.get("step") in steps else steps[0]
    if step not in steps:
        raise IrisError(f"this image has no step {step!r}: one of {', '.join(steps)}")
    return step


@_one_change
def flag(ws, sha: str, box=None, nuclei=None, reason: str = "", question: str = "", by: str | None = None,
         source: str = PERSON, step: str | None = None) -> dict:  # fmt: skip
    """List a place to check: a box [x0, y0, x1, y1] in image pixels, or the nuclei with these ids.
    reason: what is doubtful there. Returns the region."""
    from iris import agentwork

    edit, _, _ = agentwork.load_edit(ws, sha)
    nuclei = [int(i) for i in (nuclei or [])]
    b = _box(edit, nuclei, box)
    d = _read(ws, sha)
    r = _new(d, _step_of(ws, sha, step), b, nuclei or _inside(edit, b), "flagged",
             reason or "flagged to be looked at", question, source, by)  # fmt: skip
    draw(ws, sha, r)
    _write(ws, sha, d)
    return r


def recheck(ws, sha: str, step: str) -> int:
    """IRIS's own checks on a step's masks as they are now, whenever the assistant made or changed
    them (not only when it hands the step over): IRIS's earlier doubts are replaced, the
    assistant's and the person's stay. Never stops the work: 0 when it cannot be done. Returns how
    many regions the step has to check."""
    try:
        return len(refresh(ws, sha, step, keep_assistant=True))
    except (IrisError, OSError, ValueError, KeyError):
        return 0


@_one_change
def refresh(ws, sha: str, step: str, unsure: list[dict] | None = None, by: str | None = None,
            keep_assistant: bool = False) -> list[dict]:  # fmt: skip
    """The step's regions after the assistant handed it over: IRIS's checks on the masks as they
    are now and what the assistant is unsure of (unsure: [{"nuclei": [ids]} or {"region": [x0, y0,
    x1, y1]}, "reason", "question"]) replace its earlier ones; what a person cleared stays cleared;
    what a person flagged stays; what was sent to the assistant comes back, marked corrected, for
    the person to look at. Returns the step's regions to check."""
    from iris import agentwork

    wrong = 'each entry of unsure is {"nuclei": [ids]} or {"region": [x0, y0, x1, y1]}, with "reason"'
    if unsure is not None and not isinstance(unsure, list | tuple):
        raise IrisError(wrong)
    said, unsure = list(unsure or [])[:MAX_FOUND], []
    for u in said:
        if not isinstance(u, dict) or not (u.get("nuclei") or u.get("region")):
            raise IrisError(wrong)
        ids = u.get("nuclei") or []
        try:
            ids = [int(i) for i in (ids if isinstance(ids, list | tuple) else [ids])]
        except (TypeError, ValueError):
            raise IrisError(wrong + " (ids are the numbers list_nuclei gives)") from None
        unsure.append({**u, "nuclei": ids})
    try:
        edit, img, cfg = agentwork.load_edit(ws, sha)
    except IrisError:
        if unsure:
            raise
        return []  # (no masks to look at yet: nothing to list)
    d = _read(ws, sha)
    cleared = {_key(r) for r in d["regions"] if r["status"] == ACCEPTED}
    kept = []
    for r in d["regions"]:
        if r["step"] != step or r["status"] == ACCEPTED:
            kept.append(r)
        elif r["status"] == SENT:  # (the assistant worked on it: the person looks at what it did)
            r.update(status=OPEN, corrected=True, nuclei=_inside(edit, r["box"]), at=_now())
            kept.append(r)
        elif r["source"] == PERSON or r.get("corrected") or (keep_assistant and r["source"] == ASSISTANT):
            kept.append(r)
        else:  # (IRIS's or the assistant's earlier doubt about this step: listed anew below, its picture with it)
            try:
                (Path(ws.root) / r["picture"]).unlink(missing_ok=True)
            except (OSError, KeyError, TypeError):
                pass
    d["regions"] = kept
    there = {_key(r) for r in kept if r["step"] == step}
    try:
        table = agentwork.table(edit, img, cfg)
    except (IrisError, ValueError, KeyError):
        table = None
    found = found_in(table, step, float(cfg.measurement.icp8_min_mean), edit.current_marks())
    new = []  # (what the assistant is unsure of first, then IRIS's own doubts, the most doubtful first)
    for u in unsure:
        new.append((ASSISTANT, by, {"nuclei": [int(i) for i in u.get("nuclei") or []], "box": u.get("region"),
                                    "kind": "unsure", "reason": u.get("reason") or "the assistant is not sure here",
                                    "question": u.get("question") or ""}))  # fmt: skip
    new += [(IRIS, None, f) for f in found]
    for source, who, f in new:
        b = _box(edit, f["nuclei"], f.get("box"))
        r = {"step": step, "kind": f["kind"], "box": b}
        if _key(r) in cleared or _key(r) in there:
            continue
        there.add(_key(r))
        _new(d, step, b, f["nuclei"] or _inside(edit, b), f["kind"], f["reason"], f["question"], source, who)
    sc = agentwork.scene(ws, sha, edit, img, cfg, table)  # (the image is read and measured once for them all)
    for r in d["regions"]:
        if r["step"] == step and r["status"] == OPEN:
            draw(ws, sha, r, scene=sc)  # (as the masks are now)
    _write(ws, sha, d)
    return [r for r in d["regions"] if r["step"] == step and r["status"] == OPEN]


@_one_change
def resolve(ws, sha: str, rid: int, status: str = ACCEPTED, by: str | None = None) -> dict:
    """A person clears a region (accepted), or it goes to the assistant (sent). Returns the region."""
    if status not in (OPEN, ACCEPTED, SENT):
        raise IrisError("a region is open, accepted or sent")
    d = _read(ws, sha)
    for r in d["regions"]:
        if r["id"] == int(rid):
            r.update(status=status, answered_by=by, answered_at=_now())
            _write(ws, sha, d)
            return r
    raise IrisError(f"this image has no region {rid} to check")


@_one_change
def give_back(ws, sha: str) -> list[int]:
    """The assistant will not correct what was sent to it (the person stopped it): those regions are
    the person's to check again. Returns their ids."""
    d = _read(ws, sha)
    back = [r for r in d["regions"] if r["status"] == SENT]
    for r in back:
        r.update(status=OPEN, at=_now())
    if back:
        _write(ws, sha, d)
    return [r["id"] for r in back]


def forget(ws, sha: str) -> None:
    """Drop the image's regions (its masks stay)."""
    _file(ws, sha).unlink(missing_ok=True)


# ---- for the assistant -------------------------------------------------------------------------------------
def brief(r: dict) -> dict[str, Any]:
    """A region as the assistant is told of it."""
    out = {"region": r["id"], "step": r["step"], "box": r["box"], "nuclei": r["nuclei"], "why": r["reason"],
           "listed_by": r["source"], "picture": r.get("picture")}  # fmt: skip
    if r.get("question"):
        out["you_may_ask"] = r["question"]
    if r.get("corrected"):
        out["corrected"] = True
    return out


def request(ws, sha: str, r: dict, note: str = "") -> str:
    """What the assistant is asked when a person presses "Correct with AI" on a region: one paragraph."""
    from iris import agentwork

    x0, y0, x1, y1 = r["box"]
    ids = f" (nuclei {', '.join(str(i) for i in r['nuclei'][:20])})" if r["nuclei"] else ""
    said = " ".join(str(note).replace('"', "'").split())
    ask = r.get("question") or "What should be here?"
    return (
        f"Correct region {r['id']} of {agentwork._name(ws, sha)} in IRIS, step {r['step']}: the box "
        f"[{x0}, {y0}, {x1}, {y1}]{ids}. Why it is listed: {r['reason']}. "
        + (f"The person says: {said}. " if said else "")
        + "Look at it first (show_image and list_nuclei, each with this region). If the picture does not tell you "
        f"what is right, ask the person one short question in the chat before you change anything (for example: "
        f"'{ask}') and wait for the answer. Then change only this region, submit_step and wait_for_review."
    )


def _may_start(ws, sha: str, step: str) -> None:
    """IrisError (for the person) when an assistant could not start on this step of the image, so
    that nothing is locked for a request it would have to refuse."""
    from iris import agentwork
    from iris import steps as _steps

    if step not in agentwork.available_steps(ws, sha):
        raise IrisError(f"This image has no step {step} any more: Accept the region, or correct it by hand.")
    spec = _steps.find(ws, sha, step)
    missing = [n for n in spec.needs if n not in ws.substeps(sha)]
    if missing:
        raise IrisError(f"{spec.title} needs {', '.join(missing)} accepted first: accept that step, then send this.")


def send(ws, sha: str, rid: int, note: str = "", by: str | None = None) -> dict:
    """A person sends a region to the assistant. While the assistant waits for the review of that
    image, the step goes back to it with the request (it hears of it at once: {"how": "sent back"});
    otherwise the request is to be handed over as any other ({"how": "request", "prompt": ...};
    iris.agentwork.ask, the app's Ask the assistant). Either way the image is locked in the app
    from now, as while an agent works, until the assistant hands the step over or the person
    presses Stop. An assistant that is working cannot be sent one (IrisError)."""
    from iris import agentwork

    r = get(ws, sha, rid)
    d = agentwork.state(ws, sha)
    if d and d["status"] == "working":
        raise IrisError("The assistant is working on this image now: send it the region when it hands the step over.")
    text = request(ws, sha, r, note)
    start = f"Start with start_mask_work on step {r['step']}. "
    if d and d["status"] == "review":
        if d["step"] != r["step"]:  # (the region is of another step than the one in review: it goes there first)
            _may_start(ws, sha, r["step"])
            text = start + text
        with agentwork._changing(ws, sha):  # (the answer and the region as one change of the record)
            agentwork.answer(ws, sha, False, text, by)
            now = agentwork.state(ws, sha)
            now["region"] = r["id"]  # (the bar says which region it is on)
            agentwork._write(ws, sha, now)
        resolve(ws, sha, rid, SENT, by)
        return {"how": "sent back", "prompt": text, "region": r["id"]}
    # no assistant is on the image: it is locked from now, until the assistant takes it up and hands the
    # step over, or the person presses Stop (iris.agentwork.reserve)
    _may_start(ws, sha, r["step"])
    agentwork.reserve(ws, sha, r["step"], r["id"], by)
    resolve(ws, sha, rid, SENT, by)
    return {"how": "request", "prompt": start + text, "region": r["id"]}
