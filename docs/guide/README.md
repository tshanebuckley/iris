# recap user guide

How to use recap from start to finish, for the lab and for the undergrads who test and develop
it. Each page follows one stage of the workflow and is organised by the **user stories** of the
test plan (US-01 to US-68): what you want to do, how to do it in the app and in a terminal, how
to tell it worked, and what tends to go wrong.

```mermaid
flowchart LR
    A["1. Get started<br/>install"] --> B["2. Workspace<br/>folder, batches"]
    B --> C["3. First pass<br/>run, look,<br/>correct masks"]
    C --> D["4. Guided settings<br/>per batch, per image"]
    D --> E["12. Approve<br/>masks and results"]
    E --> F["6. Train and run all<br/>model versions"]
    F --> G["7. Keep and share<br/>move, update, import"]
    C -.-> H["9. Modules and assistant<br/>analyses, AI, sharing"]
    C -.-> M["10. Measure, notebooks, AI apps<br/>spots, colocalization, marimo, MCP"]
    D -.-> C
    E -.-> C
```

> [!IMPORTANT]
> **The app changed in 5.11.** Home now lists the images and the image window takes one image through
> five steps. Counting by hand, Fiji, the recap-vs-manual report and tuning were **removed** (the app
> and the commands `recap count`, `import-counts`, `report`, `tune`, `fiji`).
> [Page 12](12-one-image-five-steps.md) describes the app as it is now. Pages 1 to 11 still describe
> the earlier tabs and top bar where they talk about the app; the other commands, settings files,
> modules and notebooks are unchanged.

> [!WARNING]
> recap is **under development**. Check its masks yourself (step 4, Masks) before relying on its numbers,
> and keep copies of your images; you use it at your own risk (see the README and the MIT license).

The lab's workflow is: **choose settings on the first image of a staining as a starting point; run;
correct and approve the masks; then, once a few images have approved corrected masks, train and run
everything.** The dotted arrows are normal: you go back to correcting whenever the settings change.

| Stage | Page | Stories |
|---|---|---|
| 1. Get started | [Install, open the app, uninstall](01-get-started.md) | US-01 to US-04, US-37 |
| 2. Set up the workspace | [Your folder of images, adding, leaving out or deleting images, where files live, staining batches, channels](02-workspace.md) | US-05, US-29, US-30, US-34, US-31, US-06, US-33 |
| 3. First pass | [Run, look at the channels and the mask, correct](03-first-pass.md) | US-07, US-08, US-35, US-36, US-09 to US-12, US-48 |
| 4. Guided settings | [Settings for a batch or one image, with a live preview](04-guided-settings.md) | US-13 to US-16 |
| 5. Tuning | [Removed in 5.11: what takes its place](05-tuning.md) | US-17 (withdrawn) |
| 6. Train and run all | [Model versions, the full run](06-train-and-run-all.md) | US-18 to US-20 |
| 7. Keep and share work | [Import, move, share settings and models, update, terminal and app together](07-keep-and-share.md) | US-21, US-22, US-32, US-23 to US-25, US-28 |
| 9. Modules and the assistant | [Analyses, adding and sharing modules, writing your own, the AI assistant and its drafts, the built-in model and the graphics card](09-modules-and-assistant.md) | US-39 to US-47, US-55 |
| 10. Measuring, notebooks and AI apps | [Spots, colocalization, localization and ICP8 across the image (analysis window); results and your own analyses as marimo notebooks; asking an AI for new pipelines and analyses; Claude Desktop, Claude Code or VS Code through MCP](10-measure-notebooks-and-ai-apps.md) | US-49 to US-53, US-56 to US-58 |
| 11. Home, windows and metadata | [The main menu and images by staining, a window per counting method and per analysis, open images side by side, metadata per image](11-home-windows-and-metadata.md) | US-59 to US-63 |
| 12. One image, five steps (5.11) | [Home lists the images; the image window takes one through Image, Channels, Settings, Masks, Results](12-one-image-five-steps.md) | US-66 |
| 13. Connect AI apps and tools (5.11) | [Choose your assistant (Claude Desktop, OpenCode, Claude Code, recap's own chat); recap's chat uses other programs' tools](13-connect-ai-apps.md) | US-67, US-68 |
| Handoff and testing | [Using the test plan, recap's logs, reporting problems](08-testing-and-handoff.md) | US-38, US-26, US-27 |
| How recap counts | [The pipeline step by step, and the recovery step in detail](../pipeline.md) | |
| Words used | [Glossary](glossary.md) | |

## Three things to know first

1. **A workspace is a folder of images.** The images are in `raw/`, everything recap makes from
   them in `processed/`, both with a folder per staining batch (`batches/<batch>/`). recap adds
   one settings file, `recap.yaml` (every setting: the workspace's, each batch's, each single
   image's), and one folder, `recap-data/` (with the database `recap.db`: runs, counts, which
   image is in which batch, model versions). An optional `.recapignore` lists images to leave
   out. Copy the folder and you copy all of it.
2. **The app and the terminal are the same program.** Every button calls the same code as a
   command (the table in [`docs/gui.md`](../gui.md) lists them), and both read and write the
   same workspace. Use whichever you like; mix them freely.
3. **Settings come in levels:** the workspace (`recap.yaml`, every image) → a staining batch →
   one image. The most specific wins. Images stained together share a batch's settings; a valid
   image with weak staining can get its own, with a written reason.

## The recap window at a glance

![The recap window: the image on the left, the tabs on the right](../images/window.png)

recap opens on **Home** (the workspace and its images by staining, US-59); **Open images** there
shows this window.

1. **Home** (where the workspace is chosen) and **Add images**: image files or a folder, into a
   staining batch (US-29).
2. **Tools** (Modules, notebooks) and **Assistant**: each in its own window (US-39 to US-46,
   US-50); **Methods** and **Analyses**: each counting method (its settings, tuning and
   training: US-17, US-18) and each analysis in a window of its own (US-60); **Showing:** the
   counting method the window shows (US-47). **Results** opens the workspace's results and your
   analyses as notebooks in a window of their own (US-50). Under the top bar: the **open
   images** as thumbnails, and **Compare** (US-61). *(This picture shows the 5.6 top bar.)*
3. **The open image**: its name, state, stains and metadata; choose another in the open images or the Images tab (Page Up / Page Down step).
4. **The tabs**: **Images** (the workspace, its images, running recap), **Raw image** (every
   channel of the file, thresholding), **Masks** (the mask over the stains, ICP8+ and ICP8− apart),
   **Count** (count by clicking), **Fix outlines** (correct recap's outlines), **Settings**
   (settings with a live preview). Each tab's page in this guide shows it with its buttons
   numbered the same way.
5. **Show**: each stain on or off (the channel number is in its name), extras of the current tab
   such as *excluded nuclei*, and the brightness.
6. **The lock** and **the outline width**: the lock stops panning and zooming (clicks still count
   and draw), so the image stays put while you draw outlines; the width (1 to 8 px) applies to
   every outline (US-08).
7. **The legend**: what the colours on the image mean in the current tab.

The image is the lab's day-79 organoid example: DAPI blue, ICP8 green, the marker red, recap's
outlines in thin lines, magenta for ICP8+ nuclei and cyan for ICP8−. Scroll to zoom, drag to pan.

Each tab shows only what it needs: no recap outlines while you count, only the preview in
Settings. Ctrl+1 to Ctrl+6 switch tabs. `recap gui --napari` opens the older layout (full
napari with recap's panels) if you need napari's own tools.

**State** tells you whether recap's count for an image is still valid: *up to date*, *out of
date* (its settings or the model changed since it was run), *not run*, or *unknown* (recap.yaml
is invalid). **Run out-of-date** fixes all of them at once.

## For the undergrads

- The test plan (a shared sheet with *User stories* and *Technical checks* tabs) uses the same
  story numbers as these pages. Testing = following a page and marking the story Pass / Fail.
- Developers: [`CONTRIBUTING.md`](../../CONTRIBUTING.md), [`docs/architecture.md`](../architecture.md)
  and [`docs/gui.md`](../gui.md). New features follow the same rule as the rest of recap: a library
  function first, then its command, then its button, then a line in these pages.
