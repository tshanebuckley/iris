# 3. One image, three steps

[← 2. Workspace and images](2-workspace-and-images.md) · [Guide](README.md) · [4. Results and notebooks →](4-results-and-notebooks.md)

The image window shows one image and leads you through three steps in order. Each ends with one
button.

![The image window](../images/window.png)

| Step | What you do | Ends with |
|---|---|---|
| **1 Image** | Look at each channel as it is (on / off, colour, brightness). Optionally add metadata. Choose the stains; tick what to run ([page 2](2-workspace-and-images.md#choose-the-stains)) | **Choose stains...**, then **Next** |
| **2 Masks** | Make the masks one after the other | **Accept**, once per mask |
| **3 Results** | Read the report ([page 4](4-results-and-notebooks.md)) | **Open the report** |

![Step 1](../images/step1_image.png)

**While something takes a while** (a run: StarDist loads, then finds the nuclei; the analyses), a
bar above the steps says what is going on, a line moves in it, and the image's pages are locked
until it is done. A run has a **Cancel** there. Another image opened meanwhile is not locked.

**Under the image:** **Lock** stops the mouse from panning and zooming (the arrow keys still move
the image; Ctrl + Up / Down zoom). Each channel and mask has a tick box, and each mask a switch
between **Filled** and **Outline**. On step 2, **recovered** shows the combined DAPI + ICP8 image
the model sees; **excluded** shows the nuclei the filters dropped, and is greyed out when there are
none (its tooltip says so).

| To keep | Menu |
|---|---|
| One mask alone, as it is now (a TIFF) | **Save a mask as...** > Nuclei, ICP8+ nuclei, VRCs, the marker mask |
| A picture of the view as it is shown | **Save a picture of this view...** (offered in the workspace's `snapshots/` folder) |

## Step 2: the masks, one from the other

The nuclei come first: the other masks are made from them.

| Sub-step | Settings | The mask is made by | Accept |
|---|---|---|---|
| **A Nuclei** | Method, model, nucleus size; more under *More settings* | **Run** (a changed setting shows a preview first) | **Accept nuclei** |
| **B ICP8+** | One threshold on a nucleus's mean ICP8 | Nothing to press: colours and counts follow the threshold | **Accept ICP8+ calls** |
| **C VRC** | VRC brightness, smoothing, minimum share of the nucleus | **Find VRCs with these settings** | **Accept VRCs** |
| **D marker** (only with a marker stain) | Marker brightness, minimum share | **Find the mask with these settings** | **Accept ... mask** |

- B, C and D open once A is accepted. A tick on a sub-step's button means it is accepted.
- Accepting the last one approves the image's masks and opens the results.
- **Find** replaces that mask, hand-drawn parts included; **Undo** brings it back.
- Change the nuclei later, and B, C and D are to accept again.
- **Save draft** keeps unfinished corrections.

**A Nuclei.** Cyan outlines are ICP8-, magenta ICP8+.

![A Nuclei, close up](../images/masks_close.png)

**B ICP8+.** A nucleus is ICP8+ when its mean ICP8 (0 to 1) reaches the threshold. Where the
threshold is wrong for one nucleus, click it with **Flip ICP8+ / ICP8-**; a dot marks the ones you
set. **Threshold decides all** undoes that. A nucleus with a VRC is ICP8+ whatever else.

![B ICP8+](../images/step2_icp8.png)

**C VRC.** A replication compartment is a solid domain of bright ICP8 inside a nucleus (scattered
puncta are not one).

![C VRC](../images/step2_vrc.png)

**D marker.** Nuclei that lie in the marker mask are one cell type (with Vimentin: NPCs), the
others the other (neurons).

![D marker](../images/step2_marker.png)

## Drawing tools

| Tool | What it does |
|---|---|
| **Draw** | What you enclose becomes a nucleus (*may overlap*: it may lie over another) |
| **Erase** | What you enclose is taken away |
| **Wand** | Click a bright object: IRIS outlines it. *Tolerance* sets how much dimmer still belongs |
| **Select** | Click a nucleus to hold it: drag to move, drag a corner point to reshape, Alt + arrow keys nudge. The list under the tools shows every nucleus; click a row to go to it |
| **Delete** | Click one, or enclose several |
| **Split** | Draw a line across a nucleus, or enclose the part to cut off |
| **Merge** | Enclose the pieces, draw across the seam, or click one piece and then the other. The result is one nucleus shaped of the pieces. A nucleus inside or under another can be merged with it the same way |
| **Move** (VRC, marker) | Drag one piece to where it belongs |

| Shape | How |
|---|---|
| **Lasso** | Drag around it |
| **Polygon** | Click its corners; double-click or Enter to finish, Esc to start over |
| **Oval** | Drag across its box; Shift makes a circle |
| **Brush** | Paint over it |
| **Line** (Split) | Drag across the nucleus |

While you drag with a tool, the image does not move: use the arrow keys or the scroll wheel.
Ctrl+Z undoes.

## Counts while you work

Under the tools: **Now** (the masks as they are, counted again after every change) and **From the
settings (as run)** (what the automatic masks gave).

## Settings belong to the image

**Run** saves the image's settings beside its results and uses them for that image from then on.
An image not run yet starts from the settings last run in its staining batch (else in the
workspace, else IRIS's defaults); the grey line next to Run says which. Approved masks keep the
exact settings they were made with.

## Stages

| Stage | What you see |
|---|---|
| **ICP8 free** | No ICP8 |
| **Early** | ICP8+, small puncta, no VRC |
| **Mid** | One to a few VRCs |
| **Late** | One VRC filling the nucleus |

Active replication is mid and late together. Details: [how IRIS counts](../pipeline.md#stages-of-infection).

## Overlapping nuclei

Draw keeps what lies over another nucleus: both stay whole (untick **may overlap** to fill empty
space only). The signal of shared pixels is split between them; the `*_raw` columns hold the
undivided values.
