"""The steps of working on one image, and where it stands in each: what the app's step strip shows.

    1 Image      the image as it is, and what is known about it (metadata)
    2 Channels   which channel is which stain                    submitted with: Confirm channels
    3 Settings   the method and its settings, with a preview     submitted with: Run
    4 Masks      the nucleus and VRC masks, corrected if needed  submitted with: Approve
    5 Results    counts and measurements from the approved masks

A step is done, to do, or locked. The steps are strictly in order: a step is locked until the one
before it has been submitted, and the first step to do is the only one that is "to do". Settings are
a starting point, not a verdict: an image that has been run stays done when the settings change later
(for the next image); what settles an image is the approval of its masks.
"""

from __future__ import annotations

from dataclasses import dataclass

STEPS = ("image", "channels", "settings", "masks", "results")
LABELS = {"image": "Image", "channels": "Channels", "settings": "Settings", "masks": "Masks", "results": "Results"}
SUBMIT = {"channels": "Confirm channels", "settings": "Run", "masks": "Approve"}  # (what submits a step)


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
    ok = bool(row.get("channels_ok")) or ran  # (an image run before channels were confirmed counts as confirmed)
    out = [step("image", "done", "The image as it is, and its metadata.")]
    check = "Confirmed." if ok else "Check each channel, then confirm."
    check = "Confirmed." if ok else "Check each channel, then confirm."
    out.append(step("channels", "done" if ok else "todo", f"Stains: {row.get('stains') or 'unknown'}. {check}"))
    if not ok:
        out.append(step("settings", "locked", "Confirm the channels first."))
    elif ran:
        out.append(step("settings", "done", f"Run: {row.get('n_nuclei')} nuclei, {row.get('n_icp8_pos')} ICP8+."))
    else:
        out.append(step("settings", "todo", "Check the preview, adjust if needed, then run."))
    if not ran:
        out.append(step("masks", "locked", "Run the image first."))
    elif approved(row):
        out.append(step("masks", "done", f"Masks {row.get('review')}."))
    else:
        draft = "A correction is saved as a draft. " if row.get("review_draft") else ""
        out.append(step("masks", "todo", draft + "Check the masks, correct them if needed, then approve."))
    if ran and approved(row):
        out.append(step("results", "done", "Counts and measurements from the approved masks."))
    else:
        out.append(step("results", "locked", "Approve the masks first."))
    return out


def next_step(found: list[Step]) -> Step | None:
    """The step to do now (None: every step is done)."""
    return next((s for s in found if s.state == "todo"), None)


def progress(row: dict) -> str:
    """One word for a list of images: the step an image is waiting at, or "approved"."""
    if row.get("state") == "ignored":
        return "ignored"
    nxt = next_step(steps(row))
    return "approved" if nxt is None else LABELS[nxt.key].lower()
