"""The steps of working on one image, and where it stands in each: what the app's step strip shows.

    1 Image      the image as it is: what is known about it (metadata), each of its channels, and
                 which channel is which stain (chosen by a person)       submitted with: Choose stains...
    2 Masks      one mask after the other, each from the ones before it; every sub-step has its
                 settings, its automatic mask, the tools to correct it, and its own Accept:
                   A Nuclei              recovery, model, filters; Run; draw, erase, wand, select, split, merge
                   B ICP8+               one threshold on each nucleus's mean ICP8; single nuclei flipped by a click
                   C VRC                 VRC settings; the VRCs inside the accepted nuclei
                   D Marker (Vimentin)   only with a marker channel; the marker mask, for cell types
                 B, C and D open once A is accepted, in any order. Accepting the last one approves
                 the image's masks. Nuclei changed after the others were accepted: what still fits is
                 kept, and they are to check again.
    3 Results    counts and measurements from the approved masks

A step is done, to do, or locked. The steps are strictly in order: a step is locked until the one
before it has been submitted, and the first step to do is the only one that is "to do".
"""

from __future__ import annotations

from dataclasses import dataclass

STEPS = ("image", "masks", "results")
LABELS = {"image": "Image", "masks": "Masks", "results": "Results"}
SUBMIT = {"image": "Choose stains...", "masks": "Accept"}  # (what submits a step)
SUBSTEPS = ("nuclei", "icp8", "vrc", "marker")  # of Masks; marker only for an image with a marker channel
SUB_LABELS = {"nuclei": "A Nuclei", "icp8": "B ICP8+", "vrc": "C VRC", "marker": "D Marker"}
LATER = SUBSTEPS[1:]  # the ones made from the nuclei: to check again when the nuclei change
# (the Settings step of IRIS before 5.16 is part of Masks; Channels, a step of its own before 7.0, of Image)
ALIASES = {"settings": "masks", "channels": "image"}


def substeps(accepted: dict | None, has_marker: bool, ran: bool, approved_all: bool = False) -> dict[str, str]:
    """The state of each sub-step of Masks: {"nuclei": done | todo | locked, "icp8": ..., "vrc": ...,
    "marker": ...} (marker only with a marker channel). accepted: {sub-step: anything} for the ones a
    person accepted (Workspace.substeps); approved_all: the image's masks are approved (all done)."""
    names = [n for n in SUBSTEPS if n != "marker" or has_marker]
    if approved_all:
        return dict.fromkeys(names, "done")
    accepted = accepted or {}
    out = {"nuclei": "done" if "nuclei" in accepted else "todo"}
    for n in names[1:]:
        out[n] = "locked" if out["nuclei"] != "done" else "done" if n in accepted else "todo"
    if not ran:
        out = {"nuclei": "todo", **dict.fromkeys(names[1:], "locked")}
    return out


@dataclass
class Step:
    key: str
    number: int
    state: str  # done | todo | locked
    hint: str  # what the state means for this image, for a tooltip

    @property
    def label(self) -> str:
        return f"{self.number} {LABELS[self.key]}" + (" ✓" if self.state == "done" and self.key != "results" else "")


def has_run(row: dict) -> bool:
    return row.get("state") in ("up to date", "out of date")


def approved(row: dict) -> bool:
    review = row.get("review") or ""
    return review.startswith("approved") and not row.get("review_draft")


def steps(row: dict | None) -> list[Step]:
    """Where an image stands (row: its Workspace.status row for the method shown; None: no image open)."""

    def step(key: str, state: str, hint: str) -> Step:
        return Step(key, STEPS.index(key) + 1, state, hint)

    if row is None:
        return [step(k, "todo" if k == "image" else "locked", "Open an image from Home.") for k in STEPS]
    ran = has_run(row)
    ok = bool(row.get("channels_ok")) or ran  # (an image counted before IRIS 7 keeps the channels it was run with)
    check = "Chosen." if ok else "Look at each channel and choose its stain: nothing is guessed."
    out = [step("image", "done" if ok else "todo", f"The image as it is. Stains: {row.get('stains') or '?'}. {check}")]
    if not ok:
        out.append(step("masks", "locked", "Choose the stains of its channels first."))
    elif ran and approved(row):
        out.append(step("masks", "done", f"Masks {row.get('review')}."))
    elif ran:
        draft = "A correction is saved as a draft. " if row.get("review_draft") else ""
        out.append(step("masks", "todo", draft + "Check each mask, correct it if needed, and accept it."))
    else:
        out.append(step("masks", "todo", "A Nuclei: check the preview, adjust the settings if needed, then run."))
    if ran and approved(row):
        out.append(step("results", "done", "Counts and measurements from the approved masks."))
    elif ran and row.get("analyses_ready"):  # (said by the app for the open image: iris.graph.Graph.any_ready)
        out.append(step("results", "todo", "Some analyses can be run already; the others wait for their masks."))
    else:
        out.append(step("results", "locked", "Accept the nuclei first: an analysis can be run from then on."))
    return out


def next_step(found: list[Step]) -> Step | None:
    """The step to do now (None: every step is done)."""
    return next((s for s in found if s.state == "todo"), None)


def progress(row: dict) -> str:
    """One word for a list of images: what an image is waiting at (stains, masks, results), or "approved"."""
    if row.get("state") == "ignored":
        return "ignored"
    nxt = next_step(steps(row))
    if nxt is not None and nxt.key == "image":
        return "stains"  # (what the Image step waits for: a person chooses its stains)
    return "approved" if nxt is None else LABELS[nxt.key].lower()
