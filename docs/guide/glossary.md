# Glossary

[← Guide](README.md)

| Word | Meaning |
|---|---|
| **workspace** | A folder of images with one settings file (`recap.yaml`, all levels of the settings), an optional `.recapignore` (images left out) and recap's folder `recap-data/` (database `recap.db`, model versions, backups, `moves.csv`). The images are in `raw/`, everything recap makes from them (including corrected masks and reports) in `processed/`. |
| **raw/, processed/** | The workspace's two mirrored trees: `raw/batches/<batch>/` holds the images as acquired, `processed/batches/<batch>/<image>/` everything recap made from each (outputs, corrected masks); `unbatched/` in both for images in no batch; `processed/runs/`, `comparisons/`, `reports/` for runs and reports. |
| **previous/, previous_runs/** | In an image's folder under `processed/`: the outputs of the run before the latest, and each earlier run's outputs zipped as `<date_time>.zip`. Corrected masks are never moved there. |
| **ignored image** | An image listed in `.recapignore`: kept in the folder and in the database, but not run, trained on or shown in results. `recap ignore` / `unignore`, or Ignore in the app. |
| **recap.yaml** | The workspace's settings, for every image. The workspace level of the settings. |
| **batch** (staining batch) | Images stained together. A batch can change some settings for its images. |
| **own settings** | Settings saved for one image only, with a reason. |
| **level** | Where a setting comes from: workspace → batch → image; the most specific wins. |
| **state** | Whether recap's count for an image is *up to date* with its current settings and model, *out of date*, *not run*, or *unknown* (invalid recap.yaml). |
| **run** | recap processing images: each image's outputs in its folder under `processed/`, the run's summary and log in `processed/runs/<date>/`, recorded in the workspace. |
| **recovery** | Combining DAPI and ICP8 into the image the model sees, so infected nuclei with weak DAPI are still found ([details](../pipeline.md#1-recovery)). |
| **segmentation** | Finding the nuclei's outlines (StarDist by default). |
| **channel** | One stain in the image file, numbered from 0 (for RGB exports red = 0, green = 1, blue = 2). Which stain a channel holds is chosen by a person for each image (step 2, Choose stains...; `recap channels`); recap never guesses it, and an image is not counted until it is chosen. |
| **Otsu's method** | Choosing a threshold automatically: the brightness that best separates the pixels into a dark and a bright group. recap's classical method and the Raw image tab use it. |
| **watershed** | Splitting touching objects along the valleys between them, from one seed per object (the peaks of the distance to the background). |
| **deleted images** | Images taken out of the workspace with Delete: their files, outputs and records are moved to `recap-data/deleted/<date_time>/`, so they can be recovered by hand. |
| **fragments** | Pieces of one nucleus that the model split; recap can rejoin them. |
| **filters** | Rules that drop outlines that are not whole, in-focus nuclei (focus, roundness, area, border). |
| **ICP8+ / ICP8−** | A nucleus whose mean ICP8 reaches the threshold you set (Masks, sub-step B: *ICP8+ when mean ICP8 is at least*) is ICP8+ (infected, magenta); below it, ICP8− (ICP8 free, cyan). A nucleus that holds a VRC is ICP8+ whatever else. |
| **manual count** | Nuclei counted by a person by clicking. Removed in 5.11: a corrected mask gives the counts and the areas. Counts made before stay in the database, unread. |
| **corrected mask** | recap's outlines for an image after a person fixed them; what training learns from and model versions are compared on. |
| **approved mask** | An image's masks after a person looked at them in step 3 and accepted each: as recap made them, or corrected. Results and training use approved masks. |
| **F1** | The score of model versions (training, `recap models compare`), 0 to 1: high when recap finds the real nuclei of the corrected masks and adds few extra ones. |
| **telemetry** | recap's log messages and timings sent to an OpenTelemetry server the lab names (`OTEL_EXPORTER_OTLP_ENDPOINT`); off unless set. |
| **model version** | A StarDist model trained on the workspace's corrected masks: `v1`, `v2`, ... |
| **Raw image / Masks tabs** | Looking at an image in the app: every channel of the file (with thresholding), or the saved mask over the stains with ICP8+ and ICP8− apart. |
| **the four steps** | How the app takes one image from file to numbers: Image, Channels, Masks (nuclei, VRC, marker), Results; a step opens when the one before is done ([page 12](3-one-image.md)). |
| **QC flags** | Warnings per image (saturation, blur, few nuclei...) in the last column of the table and the image summary. |
| **module** | A folder of code that adds analyses or a way of counting to recap, with its own version, skill files and tests. Every workspace has the built-in `hsv1-nuclei` (recap's DAPI + ICP8 counting) and `quantify` (measurements, [page 10](4-results-and-notebooks.md)). [Page 9](6-models-and-modules.md); writing one: [modules.md](../modules.md). |
| **analysis** | Something a module computes from an image's results (numbers, a table), saved in the image's `modules/` folder. Never changes recap's counts. |
| **counting method** | A way of counting an image: recap's own (`hsv1-nuclei`) or a module's pipeline (`module` or `module:pipeline`). An image can be counted by several; each keeps its own results ([US-47](6-models-and-modules.md)). |
| **active method** | The counting method the app shows and `recap run` uses unless told otherwise (top bar > Method; `pipeline:` in recap-modules.yaml). |
| **ICP8 flip** | Your own ICP8+ or ICP8− for one nucleus, where the threshold is wrong: click it with **Flip ICP8+ / ICP8-** (Masks, sub-step B). A dot marks it; right-click lets the threshold decide again. |
| **recap-modules.yaml, recap-modules.lock** | The modules a workspace uses (and version ranges) / the exact versions, commits and content hashes recap locked, so a run can be repeated with the same code. A copy of the lock goes into each run folder. |
| **.recapmod file** | A module packed as one file (with its hash), to share without GitHub or internet. |
| **release** | A version of a module (`1.2.0`): tests pass, then a commit and a git tag `v1.2.0`. |
| **assistant** | An AI app you ask about a workspace: Claude (the default), OpenCode or Claude Code. It works through recap's tools and asks before changing anything. recap has no chat of its own since 5.17 ([page 5](5-assistants.md)). |
| **plugin (for Claude)** | `recap.plugin`: one file recap saves (AI setup > the other ways > Save its plugin file instead) and you upload in Claude (Customize > Plugins > Add plugin > Upload plugin). It tells Claude how to start this computer's recap and carries recap's skills. |
| **VRC (viral replication compartment)** | The place in an infected nucleus where HSV-1 replicates its DNA, seen as ICP8 staining: early on as scattered **puncta**, later as one large compartment. recap calls a nucleus ICP8+ when enough of it is ICP8-positive, and `quantify / vrc_per_nucleus` says which of the two patterns each nucleus shows ([US-58](4-results-and-notebooks.md)). |
| **ND2** | The file Nikon's NIS-Elements writes. recap reads .nd2 files like TIFFs ([US-57](4-results-and-notebooks.md)). |
| **NPC** | Neural progenitor cell: in recap (module npc-neurons), a nucleus that the marker channel (Vimentin) surrounds. Every other nucleus is counted as a **neuron** ([US-56](4-results-and-notebooks.md)). |
| **colocalization** | Whether two channels' signals occur in the same place: *pixel-based* (do intensities go together: Pearson, Manders) or *object-based* (do A's spots or objects sit on B's). [US-49](4-results-and-notebooks.md). |
| **N/C ratio** | A signal's mean in the nucleus over its mean in a ring of cytoplasm around it, after background ([US-49](4-results-and-notebooks.md)). |
| **marimo notebook** | A reactive Python notebook, stored as a plain `.py` file, that opens in a window of its own: the workspace's results and your own analyses (the app's Results button, `recap notebook`; [US-50](4-results-and-notebooks.md)). |
| **MCP** | Model Context Protocol: how AI apps such as Claude, OpenCode, Claude Code or VS Code use other programs' functions. `recap mcp` offers recap's to them ([page 5](5-assistants.md)). |
| **agent work** | An AI agent making one image's masks step by step. The image is locked in the app while it works; each step it submits waits for a person, who accepts it or sends it back. Its masks are drafts until accepted. |
| **data policy** | Removed in 5.20 (it limited an AI app to numbers, previews or anything). An AI app is now given what recap's tools return, pictures included. |
| **approval** | Your Yes or No, asked by the AI app, when it wants to change settings, run images or write a notebook; it waits for it. |
| **skill file** | `SKILL.md`: instructions an AI reads to know when and how to use something (recap's own, and each module's). |
| **draft** | A module the assistant is writing or changing, in `modules/drafts/`. It runs nowhere until it is enabled: by you after reviewing it (Modules > Drafts), or automatically when its tests pass if you chose that for the draft (`recap ai drafts auto`). |
