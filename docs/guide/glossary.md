# Glossary

[← Guide](README.md)

| Word | Meaning |
|---|---|
| **workspace** | A folder of images with everything recap makes from them: `raw/`, `processed/`, `notebooks/`, `recap.yaml`, `recap-data/` |
| **Home** | The window that lists the workspace's images; where you move between them |
| **the four steps** | Image, Channels, Masks, Results: how the app takes one image from file to numbers. A step opens when the one before is done |
| **channel** | One layer of the image file, numbered from 0 |
| **stain** | What a channel shows (DAPI, ICP8, a marker). A person chooses each image's stains; recap never guesses, and counts no image before |
| **batch** (staining batch) | A label for images stained together. A new image starts from the settings last run in its batch |
| **metadata** | What you know about an image that the pixels do not say (strain, MOI, age). Never changes a result |
| **ignored image** | Listed in `.recapignore`: kept in the folder, not counted or shown in results |
| **run** | recap counting an image with that image's settings |
| **settings** | How an image is processed. They belong to the image and are saved beside its results (`settings.yaml`) |
| **counting method** | A way of counting an image: recap's own (`hsv1-nuclei`) or a module's |
| **segmentation** | Finding the nuclei's outlines (StarDist, or a classical threshold and watershed) |
| **recovery** | Combining DAPI and ICP8 into the image the model sees, so infected nuclei with weak DAPI are found whole ([details](../pipeline.md#1-recovery)) |
| **fragments**, **filters** | Pieces of one nucleus that recap rejoins; rules that drop outlines that are not whole, in-focus nuclei |
| **mask** | The outlines of one kind of thing in an image: nuclei, VRCs, the marker |
| **sub-step** | One mask of step 3 (A Nuclei, B ICP8+, C VRC, D marker), with its own settings, tools and **Accept** |
| **ICP8+ / ICP8-** | A nucleus whose mean ICP8 reaches the threshold (magenta) or not (cyan). A nucleus with a VRC is ICP8+ |
| **ICP8 flip** | Your own call for one nucleus where the threshold is wrong; a dot marks it |
| **VRC** (viral replication compartment) | Where HSV-1 replicates its DNA in a nucleus: a solid domain of bright ICP8 |
| **puncta** | Small scattered ICP8 spots (early infection). Counted, not drawn |
| **stage** | ICP8 free, early, mid, late; mid and late together are active replication |
| **marker mask** | Where a marker stain (such as Vimentin) is positive; it names the cell type of the nuclei in it |
| **NPC** | Neural progenitor cell: a nucleus the marker surrounds. The others are counted as neurons |
| **draft** | Corrections saved but not approved; also a module an assistant is still writing |
| **accept**, **approved** | Your decision that a mask stands. When every sub-step is accepted the image's masks are approved, and its numbers come from them |
| **results by source** | An image's numbers kept three ways: from the automatic masks, an assistant's, and the ones a person approved |
| **report** | An image's results as a notebook, opened in a window of its own with the code hidden |
| **marimo notebook** | A reactive Python notebook stored as a `.py` file in the workspace's `notebooks/` folder |
| **analysis** | Something a module measures per image beyond the counts (spots, colocalization, ICP8 signal). Never changes the counts |
| **colocalization**, **N/C ratio** | Whether two channels' signals occur in the same place; a signal's mean in the nucleus over its mean in the cytoplasm around it |
| **module** | A folder of code that adds counting methods, analyses or mask steps, with its own version, skills and tests |
| **recap-modules.yaml / .lock** | The modules a workspace uses / the exact versions pinned, so a run can be repeated |
| **model version** | A StarDist model trained on the workspace's corrected masks: `v1`, `v2`, ... Scored by **F1** (0 to 1) |
| **assistant** | An AI app you ask about a workspace (Claude Desktop, OpenCode, Copilot, Claude Code). It uses recap's tools; recap has no chat of its own |
| **MCP** | Model Context Protocol: how AI apps use other programs' functions. `recap mcp` offers recap's |
| **agent work** | An assistant making an image's masks step by step. The image is locked while it works; you accept each step |
| **region to check** | A low-confidence place of an assistant's masks, shown as a small picture: accept it, go to it, or send it back |
| **snapshot** | A picture of an image the assistant takes for you: a PNG in the workspace's `snapshots` folder |
| **skill** | Short instructions an assistant reads to know how to do one kind of task in recap |
| **telemetry** | recap's log messages sent to an OpenTelemetry server the lab names; off unless set |
