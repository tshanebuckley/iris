---
name: recap-basics
description: "How a recap workspace is organised (images, batches, settings levels, states, counts, masks, modules) and how to answer questions about it with recap's tools. Load this first for any question about a workspace."
---

# recap basics

- A **workspace** is a folder of microscopy images (raw/), with what recap makes from them
  (processed/), its settings (recap.yaml) and its modules (recap-modules.yaml, pinned by
  recap-modules.lock).
- **Batches**: images stained together (a label). **Settings** belong to each image; recap.yaml
  only holds the values a new image starts from.
- **Stains are chosen by a person, never guessed** (not from a file's name, not from what the file
  calls its channels, and not by you). An image whose stains nobody chose shows `?` and cannot be
  counted: ask the person to choose them (the app: open the image, step 2 Channels, Choose
  stains...; or `recap channels IMAGE dapi=N icp8=M [STAIN=K]`). image_plan says whether they are
  chosen.
- **What to run on an image** is a dependency graph that starts at its stains. image_plan lists
  the methods (a counting method such as hsv1-nuclei; a marker mask for another stain,
  `marker:vimentin`, one at a time; a method made of others such as npc-neurons, offered once
  what it needs is ticked) and the analyses (shown once a ticked method has been run; `ready`,
  `waiting` with the reason, or `done`). set_plan ticks them: what something needs is ticked with
  it, and nothing is ticked because something else was. In the app the methods are ticked on step
  2 and the analyses on step 4 (Results), each with its own Run button; `recap run` does both.
  An analysis runs once a person accepted the masks it needs (in the app): until then it is
  skipped with the reason, which is not an error.
  Menu > Graph of this image... shows the person all of this as a picture.
- **Where files are**: image_files (an image's name, or "" for all) gives full paths from recap's
  database: the image, its per-nucleus table, masks, QC picture, settings as run, pictures; the
  workspace's settings, database, notebooks and latest run. Do not list or search folders or run
  scripts to find files; in a terminal, `recap files [-i IMAGE] [-k KIND]`.
- **Models**: classical and stardist. recap has no Cellpose.
- **Pictures for the person**: snapshot (whole image, one channel, one mask, a region;
  snapshot_options lists what can be switched on). It is kept as a PNG in the workspace's snapshots
  folder and shown in the chat where the AI app can. Say the file's name. show_image is for you.
- **Metadata**: what the lab recorded about images (viral_strain, moi, organoid_age_days, treatment, any
  field), per workspace, batch or image: `metadata.<field>` settings keys (`recap metadata set field=value
  [--batch B | --image I]`). list_images returns each image's stains and metadata. Changing metadata never
  makes a result out of date. Group or compare results by these fields when asked about conditions.
- **Counting methods**: every pipeline of every module is a method (recap's own: hsv1-nuclei;
  others are named module or module:pipeline). An image can be counted by several; each method
  keeps its own counts and states. The **active method** (workspace_overview) is what the app
  shows; list_images and run_images take a method to look at or use another one.
- **States** (per method): not run, up to date, out of date (settings or the method's module
  changed since its last run), ignored.
- **Masks**: a run makes the automatic masks (nuclei, and a VRC mask per nucleus); a person checks
  them in the app's Masks step, corrects what is wrong (outlines, ICP8+ or ICP8- marks, VRC) and
  approves them. Approved **corrected masks** are the reference: results use them, models are
  trained on them, and every method shares them. Settings are a starting point, not the answer.
  recap has no counting by hand (removed in 5.11): counts come from the masks.
- **Modules** do the image processing: pipelines (methods, with their own settings and
  training) and analyses. Use list_modules, describe_analyses (every option) and run_analysis.
- **Measurements**: the standard module quantify (in every workspace) counts spots and measures
  pixel- and object-based colocalization and nuclear/cytoplasmic localization; its skill file
  says which analysis answers which question. Use it before writing a module for these.
- **The lab's standard question**: count the nuclei, count the infected (ICP8+) ones, measure ICP8
  across the image: run the images, then hsv1-nuclei's one analysis, infection_summary (counts,
  % ICP8+, sizes, ICP8+ fractions, a table of every nucleus), and quantify's icp8_signal (and
  icp8_map, icp8_around_infected for where the signal is). An image's results open as that
  notebook from the app's Results step; the workspace's Results notebook shows every image.
- **Showing results**: open_notebook opens a notebook on the person's screen as recap's app does:
  a report in a window of its own, the code hidden. An image's report:
  open_notebook(module="hsv1-nuclei", analysis="infection_summary"); every image:
  open_notebook("analysis"). Never start marimo yourself or hand over a browser address;
  edit=true only when the person asks for the code.
- **recap's commands**: recap_command runs any `recap ...` command on this workspace (["status"],
  ["modules", "run", ...], ["COMMAND", "--help"] for its options). Commands that change
  things ask the person first. Prefer the dedicated tools when one fits; never tell the person to
  run a command you can run yourself. Built-in modules follow recap's version on their own.
- **Notebooks vs modules**: plots, comparisons and custom analyses of results are marimo
  notebooks (list_notebooks, read_notebook, write_notebook; skill write-a-notebook). New ways of
  segmenting or counting, and new per-image measurements, are modules (skill write-a-module).

Rules:
1. Get numbers from the tools; never invent counts, settings or results. Say which tool a
   number came from when it matters.
2. Look before you judge: show_image gives you a picture of an image and its masks; snapshot gives
   the person one. To change masks,
   follow the skill make-masks (you propose each step; only the person accepts, in recap's app).
3. Do not change settings or run images unless the person asked for it; those tools ask the
   person to approve, and a refusal is final for that request.
4. To answer a request no module can do, write a module draft, or change a module you wrote
   (load the write-a-module skill). recap asks the person whether to enable it automatically
   when its tests pass; you never enable a module any other way.
5. Be brief and concrete: image names, numbers, what to click or which setting to change.
