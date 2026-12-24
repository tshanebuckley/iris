# The assistant's tools

What an AI app can do through IRIS (`iris mcp`), one line each. People do not call these: the
assistant does, and the app shows what it did ([guide page 5](guide/5-assistants.md)). There is
no tool that accepts masks, chooses stains or deletes images: a person does those.
A tool marked * asks you first, each time it is used.
(This list is checked against the program by `tests/test_reference_docs.py`.)

## Looks

Nothing changes.

| Tool | What it does |
|---|---|
| `workspace_overview` | The workspace: how many images in each state (of the active counting method) and batch, its modules, its counting methods and which one is active |
| `list_images` | Images with their batch, stains, metadata (strain, MOI, age... as the lab entered them; set with change_settings and metadata.<field> keys), state, counts and the step each is at, for... |
| `image_summary` | One image: IRIS's latest counts and QC flags, whether its masks are approved, corrected masks, where its settings come from, and its last results |
| `get_settings` | The settings an image uses (with each value's level: workspace, batch or image), or the workspace's settings (iris.yaml) without an image |
| `nucleus_statistics` | Statistics of an image's per-nucleus table (area, shape, intensities...): for each numeric column, count, mean, std, min, quartiles and max, for all, ICP8+ and ICP8- nuclei |
| `image_statistics` | Pixel statistics of each channel of an image (no pixels): role, shape, min, max, mean, percentiles 1/50/99/99.9, and the share of pixels at the maximum (saturation) |
| `list_modules` | The workspace's modules: version, source, what they offer (pipelines, analyses) |
| `describe_analyses` | Every analysis of the workspace's modules (or of one module) with what it does and its parameters (type, default, description), to choose one and its params for run_analysis |
| `read_module_file` | Read a file of one of the workspace's modules (to learn from it or build on it) |
| `image_plan` | What can be run on an image and what is ticked for it: its stains (chosen by a person; IRIS never guesses them) and a dependency graph of methods and analyses. "methods": each with... |
| `image_files` | Where the workspace's files are, with full paths: an image's own file, its per-nucleus table (nuclei_table), masks (labels, vrc_mask, corrected_mask, step_mask), QC picture, the settings... |
| `show_image` | A picture of an image and its masks, for you to look at (and to show the person in the chat, to compare with what IRIS's app shows). show: "image" (the stains: DAPI blue, ICP8 green,... |
| `snapshot_options` | What can be switched on or off in a snapshot of an image, the same things IRIS's app has boxes for: its size in pixels, its channels (the stains a person chose, by name, with the colour... |
| `list_nuclei` | The image's masks in numbers, as they are now (a draft too): the counts, the ICP8+ threshold, the steps a person accepted, how the nuclei's areas and ICP8 means are spread (min, p10,... |
| `mask_work_status` | Where the agent's work stands: for one image {status: working \| review \| stopped \| done, step, the person's last answer, what was done}, or, without an image, every image in work |
| `wait_for_review` | The person's answer to the step you submitted, waiting up to wait_seconds (at most 50) for it |
| `regions_to_check` | The low-confidence regions of the image's masks that the person has not cleared yet, with their pictures: each {region (its id), step, box [x0, y0, x1, y1] in image pixels, nuclei (ids... |
| `data_dictionary` | What every column of IRIS's tables means: [{table, column, label, unit, meaning}] |
| `list_notebooks` | The workspace's marimo notebooks (notebooks/ folder): IRIS's analysis (Results) and measure notebooks and the person's own |
| `read_notebook` | The text of one of the workspace's notebooks (or IRIS's version of analysis / measure / starter) |
| `open_notebook` | Open a notebook on the person's screen, the way IRIS's app opens a report: in a window of its own, as a report (controls and results, the code hidden) |
| `list_drafts` | Module drafts in this workspace, and their files |
| `read_draft_file` | Read a file of a draft |

## Writes results

Adds results or files; nothing a person made is changed.

| Tool | What it does |
|---|---|
| `run_analysis` | Run a module's analysis on images; returns its numbers per image (tables are saved next to the image's results; their size and columns are returned) |
| `set_plan` | Tick what to run on an image: methods (ids from image_plan: a counting method, "marker:STAIN", a method made of others) and analyses ("module/analysis"); each list replaces what was... |
| `snapshot` | Take a picture of an image for the person: saved as a PNG file in the workspace's snapshots folder (they can open it, or drag it into the chat or a document), shown in the chat where the... |
| `create_module_draft` | Start a new module draft (lower-case-with-dashes name) from IRIS's template: iris-module.yaml, module.py, skills/<name>/SKILL.md and tests/test_module.py |
| `edit_module` | Change one of the workspace's own modules (one kept in its modules/ folder, e.g. one you wrote before): makes a draft copy to edit with write_draft_file; enabling it replaces the module... |
| `write_draft_file` | Write a whole file of a draft (path inside the draft, e.g. module.py, tests/test_module.py, skills/<name>/SKILL.md) |

## Drafts masks

Changes only the assistant's own draft masks of an image it started on. Nothing counts until you accept it.

| Tool | What it does |
|---|---|
| `start_mask_work` | Start (or go on with) making one image's masks, step by step: nuclei, icp8 (which nuclei are ICP8+), vrc, marker (only with a marker channel), and any step a module of the workspace... |
| `segment_nuclei` * | Step A from the settings: make `settings` this image's own (e.g. {"segmentation.diameter": 45, "filters.min_area": 80}; get_settings lists them with their values), segment the image (can... |
| `edit_masks` * | Correct the image's masks by hand, as a person does with the drawing tools: a list of operations, done in order (each reports what it did; one that fails changes nothing) |
| `set_icp8_threshold` * | Step B: a nucleus is ICP8+ when its mean normalised ICP8 (icp8_mean in list_nuclei, 0 to 1) is at least this |
| `use_current_module` * | An image keeps the version of each module its work started with |
| `submit_step` * | Hand the step you are on to the person: IRIS's app shows it to them for review with your message (what you did: one or two sentences). unsure: the places you are not sure of, each... |

## Changes

Changes the workspace.

| Tool | What it does |
|---|---|
| `change_settings` * | Change one image's own settings (the person approves first). values: {"filters.min_area": 50} (get_settings lists them) |
| `run_images` * | Count images (the person approves first) with a counting method (default: the active one): the given ones, or every out-of-date and not-run image |
| `write_notebook` * | Write a whole marimo notebook into the workspace (new, or a changed version of one): IRIS checks it (marimo check, then a run from top to bottom on this workspace) and saves it only if... |
| `test_draft` | Run a draft's tests (pytest, on made-up images, in a separate process) |
| `iris_command` | Run one of IRIS's own commands on this workspace, as the person would in a terminal (in the workspace's folder): args are the words after `iris`, e.g. ["status"], ["modules", "list"],... |
