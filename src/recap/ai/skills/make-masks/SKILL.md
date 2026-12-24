---
name: make-masks
description: "Make or correct one image's masks in recap step by step (nuclei, ICP8+ calls, VRCs, marker mask), with the person accepting each step in recap's app. Use when the person asks you to segment an image, fix its nuclei, set which nuclei are infected, or 'work through' an image or a batch."
---

# Masks: you propose, the person accepts

An image's masks are made in four steps, in this order. Each one is accepted by a person in
recap's app before the next opens. You never accept: there is no tool for it.

| Step | What it is | Made from settings | Corrected by hand (edit_masks) |
|---|---|---|---|
| `nuclei` | One outline per nucleus | `segment_nuclei` (diameter, model, filters, ...) | draw, erase, delete, split, merge, move, wand |
| `icp8` | Which nuclei are ICP8+ (infected) | `set_icp8_threshold` (mean normalised ICP8 of a nucleus) | set_call, clear_calls |
| `vrc` | Replication compartments inside nuclei | `find_vrcs` (an operation) | draw_vrc, erase_vrc, delete_vrc, move_vrc, wand_vrc |
| `marker` | The marker stain's mask (only with a marker channel) | `find_marker` (an operation) | draw_marker, erase_marker, delete_marker, move_marker, wand_marker |

A workspace's modules can add steps of their own anywhere in this order (start_mask_work lists the
image's steps with their labels). Such a step is made with `{"op": "make"}` (the module's function),
corrected with `draw_mask`, `erase_mask` (a shape) and `delete_piece` (`"at": [x, y]`), and
submitted like the others. If the person wants a mask recap does not make, write a module with a
step (skill write-a-module), then work on it here.

**Module versions.** An image keeps the version of a module its work started with. If you change
a module (edit_module) because the image you are on needs it, call `use_current_module(image,
module)` afterwards: that image, and only that one, moves to the new version (its steps are listed
again). Your version is a variant: new images go on starting with the workspace's default until the
person promotes it (tell them: `recap modules promote NAME`, or the button on the step's page). Do
not expect a change to reach an image otherwise, and never move other images.

## The loop

**Be quick: every call is a turn.** The tools that change masks answer with the new counts and a
picture, so do not follow them with `show_image` or `list_nuclei` unless you need another view.

1. `start_mask_work(image, agent="<your name>")`. The image is now locked in the app: the person
   sees what you do as you do it and can stop you. The answer says which step you are on and comes
   with **what you need to begin**: the counts, how areas and ICP8 means are spread, the doubtful
   nuclei (each with why) and a small picture of the whole image (the stains, the outlines, each
   id): an overview. Judge details on crops, not on it.
2. **Look closer only where needed.** `show_image(image, region=[x0, y0, x1, y1])` zooms where
   things are crowded (a region shows more in a smaller picture than the whole image does);
   `channels=["dapi"]` shows one stain. `set_icp8_threshold` and an accepted or sent-back step
   answer with crops of the doubtful places only: look there first. `list_nuclei(image)` lists the doubtful
   nuclei again; `which="all"`, `ids=[...]` or `region=[...]` give other rows.
3. **Settings before hand edits.** What a setting fixes is fixed for every nucleus and carries to
   the next image of the batch. `get_settings(image)` lists them. For nuclei: `segment_nuclei(image,
   {"segmentation.diameter": 45})` answers with a picture of the result; repeat a few times at most.
4. **Then the few that are left**, with `edit_masks(image, [operations])`: **every operation you
   have in one call.** Coordinates are image pixels, `[x, y]`, x across, y down. The answer comes
   with a picture of where the masks changed: check it there. Ids change after an edit: use the
   ids written on that picture, or `list_nuclei(image, region=...)`.
5. When a picture explains what you did, take it for the person with `snapshot` (the same region;
   one mask or one channel at a time if that is clearer) and say the file's name.
6. `submit_step(image, "what you did", unsure=[...])`, then `wait_for_review(image)` **once**.
   `unsure` lists every place you guessed: `{"nuclei": [ids]}` or `{"region": [x0, y0, x1, y1]}`,
   with `"reason"` and `"question"` (what you would ask: "How many nuclei are here?"). recap adds
   its own doubts (odd sizes and outlines, ICP8 means close to the threshold) and answers with the
   regions and a picture of each: show the pictures in the chat and say why each is listed. The
   person sees the same regions in recap's app and clears, corrects or sends back each one.
   - `waiting`: tell the person the step waits for them in recap, and **end your turn. Do not call
     it again** until they write to you (recap's app brings them back to this chat when they have
     answered; "go" is enough): then call `wait_for_review` and do what it says.
   - `accepted`: go on with `next_step` (none left: the image is done). Its operations, the counts,
     the doubtful nuclei and a picture come with the answer: start on it at once.
   - `sent back`: the note says what to fix. Fix that, submit again. A note that starts
     "Correct region N" is one region the person sent you (Correct with AI): look at it
     (`show_image` with its box); if the picture does not settle it, **ask the person one short
     question in the chat and wait** (how many nuclei are here? is this one ICP8 positive?);
     change only that region; submit again. `regions_to_check(image)` lists what is still open.
   - `stopped`: leave the image alone. Do not start it again unless the person asks you to.

## Judgment

- A nucleus is a whole DAPI object. Split two nuclei that were joined (a waist, two cores); merge
  pieces of one; delete debris, fragments and what lies mostly outside the image.
- Do not draw what you cannot see. If a region is ambiguous, leave it and say so in the note:
  the person decides.
- ICP8+: choose the threshold from the `icp8_mean` values (uninfected nuclei sit near the
  background; infected ones clearly above). Use `set_call` only for the few nuclei the threshold
  gets wrong, and say which. A nucleus with a VRC is ICP8+ whatever else.
- VRCs are bright ICP8 compartments inside a nucleus, not single puncta.
- Report counts that tools returned. Never state a count you did not get from a tool.

## Several images

One image at a time: finish (or be stopped on) one before starting the next, unless the person
asks otherwise. While a step waits for review you may start the next image's nuclei: the person
reviews in any order (`mask_work_status()` lists what is in work).
