"""The steps of working on one image, and where it stands in each: what the app's step strip shows.

    1 Images      the workspace and its images                (done once a workspace is open)
    2 Channels    which channel is which stain; metadata      (to check until the image has been counted)
    3 Count       a manual count                              (optional)
    4 Settings    segmentation and counting settings          (to check until a run is up to date)
    5 Run         segment and count                           (a button, not a page)
    6 Masks       adjust the masks, then approve them         (approved | draft | not reviewed)
    7 Statistics  automatic vs adjusted vs manual             (once it has been counted)

States: done, todo (the next thing to do is the first of these), optional (may be skipped), waiting
(needs an earlier step first: its page is locked until then). What locks what: Count, Settings and Run
wait until the image's channels are confirmed (or it has been counted already); Masks and Statistics
wait until it has been counted.
"""

from __future__ import annotations

from dataclasses import dataclass

STEPS = ("images", "channels", "count", "settings", "run", "masks", "statistics")
LABELS = {"images": "Images", "channels": "Channels", "count": "Count", "settings": "Settings", "run": "Run",
          "masks": "Masks", "statistics": "Statistics"}  # fmt: skip
MARK = {"done": "✓", "todo": "●", "optional": "○", "waiting": "·"}


@dataclass
class Step:
    key: str
    number: int
    state: str  # done | todo | optional | waiting
    hint: str  # what the state means for this image, for a tooltip

    @property
    def label(self) -> str:
        return f"{self.number} {LABELS[self.key]} {MARK[self.state]}"


def steps(row: dict | None) -> list[Step]:
    """Where an image stands (row: its Workspace.status row for the counting method shown; None: no image open)."""

    def step(key: str, state: str, hint: str) -> Step:
        return Step(key, STEPS.index(key) + 1, state, hint)

    if row is None:
        hints = {"images": "Open an image: double-click it in the table."}
        return [step(k, "todo" if k == "images" else "waiting", hints.get(k, "Open an image first.")) for k in STEPS]
    state, review = row.get("state"), row.get("review")
    counted = state in ("up to date", "out of date")
    ok = bool(row.get("channels_ok")) or counted
    first = "Confirm the channels first (step 2)."
    out = [step("images", "done", "The workspace is open and this image is in it.")]
    meta = "its metadata is filled in" if row.get("metadata") else "no metadata yet (optional: Set metadata...)"
    check = ("Confirmed." if ok else "Look at each channel, name the stains if needed (Set channels...), then press "
             "Channels are right: the next steps open then.")  # fmt: skip
    out.append(step("channels", "done" if ok else "todo", f"Stains: {row.get('stains') or 'unknown'}; {meta}. {check}"))
    n = row.get("manual_counts") or 0
    if not ok:
        out.append(step("count", "waiting", first))
        out.append(step("settings", "waiting", first))
        out.append(step("run", "waiting", first))
    else:
        out.append(step("count", "done" if n else "optional",
                        f"{n} manual count(s)." if n else "Optional: count by hand (compare, tune)."))  # fmt: skip
        if state == "up to date":
            out.append(step("settings", "done", "Counted with the current settings."))
            out.append(step("run", "done", f"Counted: {row.get('n_nuclei')} nuclei, {row.get('n_icp8_pos')} ICP8+."))
        else:
            why = row.get("why") or ("not counted yet" if state == "not run" else state or "")
            out.append(step("settings", "todo" if state != "out of date" else "done",
                            "Look at the preview and adjust the settings, then run." if state != "out of date"
                            else f"The settings are saved; the counts are out of date ({why})."))  # fmt: skip
            out.append(step("run", "todo", f"Count this image ({why})."))
    if not counted:
        out.append(step("masks", "waiting", "Count the image first: there are no masks yet."))
        out.append(step("statistics", "waiting", "Count the image first."))
        return out
    draft = " A newer correction is a draft: approve it to use it." if row.get("review_draft") else ""
    if review and review.startswith("approved") and not row.get("review_draft"):
        out.append(step("masks", "done", f"Masks {review}: statistics and analyses use them."))
    else:
        out.append(step("masks", "todo",
                        ("Masks " + (review or "not reviewed") + ".") + draft
                        + " Look at them, adjust if needed, then approve."))  # fmt: skip
    out.append(step("statistics", "done" if review and review.startswith("approved") else "todo",
                    "From the approved masks." if review and review.startswith("approved")
                    else "From the automatic masks, not reviewed: approve the masks to settle them."))  # fmt: skip
    return out


def next_step(found: list[Step]) -> Step | None:
    """The first step still to do (optional steps are never the next one)."""
    return next((s for s in found if s.state == "todo"), None)
