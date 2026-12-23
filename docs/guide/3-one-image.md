# 3. One image, four steps

[← 2. Workspace and images](2-workspace-and-images.md) · [Guide](README.md) · [4. Results and notebooks →](4-results-and-notebooks.md)

The app is two windows. **Home** lists the workspace's images and is where you move between them.
The **image window** shows one image and the four steps of working on it.

## Take one image from the raw file to approved results

*As a lab member, I open an image and am led through it in order; I cannot skip a step, and each
step ends with one button.*

| Step | What you do | The button that submits it |
|---|---|---|
| **1 Image** | Look at the image as it is. Optionally record what you know about it (**Edit metadata...**, or **Mobile device link (lablink)...**). | **Next** |
| **2 Channels** | Switch each channel on and off, then say which stain each one holds: recap guesses nothing, and every channel shows **?** until you choose ([page 2](2-workspace-and-images.md#channels-and-stains)). Below them, tick what to run on the image among what fits its stains. **Change stains...** opens the dialog again. | **Choose stains...**, then **Next** |
| **3 Masks** | Make the image's masks one after the other (below). | **Accept**, once per mask |
| **4 Results** | The results are a notebook (marimo), not a table in the app: the image's report opens in a window of its own the first time you reach this step. For recap's nuclei / ICP8 counting it is one report, *infection summary*: the counts, % ICP8+, the nuclei's sizes, their ICP8+ fractions and a table of every nucleus. Analyses you ticked in step 2 each have a button. **All images...** opens the workspace's results; **Analyses** every analysis. | **Open the report** |

### Step 3: the masks, one from the other

The VRCs lie inside nuclei, and a nucleus's cell type is read from the marker around it, so the
nuclei come first. Step 3 has a sub-step per mask, shown as buttons at its top. Each has its own
settings, its automatic mask, the tools to correct that mask, the counts, and its own **Accept**.

| Sub-step | Settings | Making the mask | Tools | Accept |
|---|---|---|---|---|
| **A Nuclei** | Method, model, nucleus size; recovery, fragments and filters under *Advanced* | A changed setting shows a preview; **Run** segments the image | Draw, Erase, Wand, Select, Delete, Split, Merge | **Accept nuclei** |
| **B ICP8+** | One threshold: *ICP8+ when mean ICP8 is at least* | Nothing to press: the colours (magenta ICP8+, cyan ICP8-) and the counts follow the threshold | **Flip ICP8+ / ICP8-**: click a nucleus | **Accept ICP8+ calls** |
| **C VRC** | VRC mask | **Find VRCs with these settings**: instant, inside the nuclei as they are | Draw, Erase, Wand, Move, Delete | **Accept VRCs** |
| **D Vimentin** (only with a marker channel) | Marker mask | **Find the mask with these settings** | Add, Erase, Wand, Move, Delete | **Accept ... mask** |

- **B, C and D are locked until A is accepted**, then open in any order. A tick on a sub-step's
  button means it is accepted.
- **Accepting the last one approves the image's masks** and opens the results.
- **Find** replaces that mask, hand-drawn parts included; **Undo** brings the one before back.
- **Going back.** You can change the nuclei after the others were accepted. When you accept the
  nuclei again, the VRCs that still lie in a nucleus are kept, B, C and D are to check and accept
  again, and the results lock until they are.
- While a changed nuclei setting shows its preview, the drawing tools wait: **Run**, or **Undo
  changes**, first.
- **Save draft** keeps unfinished corrections; **Withdraw** takes an approval back.

### ICP8+ and ICP8- (sub-step B)

A nucleus is **ICP8+** when its **mean ICP8** reaches one threshold, and ICP8- below it. The mean
is on a scale of 0 to 1 (0: the image's dark level, 1: its bright level). Under the tools recap
shows the lowest, middle and highest mean of the image's nuclei, to choose the threshold by. Where
the threshold is wrong for a nucleus, click it with **Flip ICP8+ / ICP8-**: a dot marks every
nucleus you set yourself (orange ICP8+, blue ICP8-); right-click one, or **Threshold decides all**,
to let the threshold decide again. A nucleus that holds a VRC is ICP8+ whatever else.

The hand-marking button of recap before 5.18 and its two settings (pixel threshold and area
fraction) are gone. A nucleus with only a few small puncta has a low mean: whether it counts as
ICP8+ (early stage) now depends on where you set the threshold. The number of puncta per nucleus
is still measured. Images approved before 5.18 keep their numbers.

### Drawing tools

The tools that enclose something work with a **Shape**, as selections do in Fiji. Each tool offers
only the shapes that mean something for it:

| Tool | Lasso | Polygon | Oval | Brush | Line | A click |
|---|---|---|---|---|---|---|
| **Draw** (and Draw / Add for VRC and marker) | yes | yes | yes | yes | | |
| **Erase** | yes | yes | yes | yes | | |
| **Delete** | every nucleus mostly inside | | the same | | | deletes that one |
| **Split** | cuts off what is inside | the same | | | cuts along the line | |
| **Merge** | joins every nucleus it touches | | the same | the same | | one piece, then the other |

Delete and Merge leave the polygon out because they also act on a plain click, and a polygon's
clicks are its corners.

| Shape | How |
|---|---|
| **Lasso** | Drag around it; it closes when you let go. |
| **Polygon** | Click its corners; double-click, click the first corner again, or press Enter to finish. Esc starts over. |
| **Oval** | Drag from one corner of its box to the opposite one. Shift makes a circle. |
| **Line** (Split only) | Drag across the nucleus, from outside it to outside it. Shift makes it straight. |
| **Brush** | Paint over it (set the brush's size beside it). With Draw, a stroke that starts inside a nucleus grows that nucleus; one that starts on empty space makes a new one. |

| Tool | What it does |
|---|---|
| **Draw** | What you enclose becomes a nucleus (*may overlap*: it may lie over another one). |
| **Erase** | What you enclose is taken away from the nuclei it touches. |
| **Wand** | Click a bright object: recap outlines the connected bright area around the click. *Tolerance* sets how much dimmer than the clicked point still belongs. In sub-step C it looks at ICP8, in D at the marker. |
| **Select** | Click a nucleus to hold it: drag it to move it, drag one of its corner points to reshape it, **Alt + an arrow key** moves it one pixel (with Shift: five), for a drawing that is a little off or a piece to line up after a split; Delete removes it, Esc lets go. The list under the tools shows every nucleus by number with its size and ICP8 call (as Fiji's ROI Manager lists selections): click a row to select that nucleus and go to it. |
| **Delete** | Click an object to delete it, or enclose several (lasso or oval): every nucleus that lies mostly inside goes, in one step. |
| **Split** | Draw a line across a nucleus to cut it in two, or enclose the part to cut off (lasso or polygon): it becomes a nucleus of its own. |
| **Merge** | Enclose the pieces, or just draw a small loop or a brush stroke across the seam between them: every nucleus the shape touches becomes one. Or click one piece, then the other. The result is one nucleus **shaped of the pieces**, not the pieces with a thin bridge: two touching pieces get a smooth waist, a small piece becomes a bump on the large one, fragments around a gap (the crescents of an infected nucleus) become the whole body, and a ring with a piece inside becomes solid. No pixel of the pieces is lost and no other nucleus is touched. **A nucleus inside another** (its outline shows within the outer one, also when it is hidden under it): click it, then the outer one, or draw a loop over it. |
| **Move** (VRC and marker) | Drag one VRC, or one piece of the marker mask, to where it belongs. A VRC stays inside its nucleus. |

While a tool that drags is in use, dragging does not move the image: use the arrow keys, the
scroll wheel, or a tool that only clicks (Wand). Ctrl+Z undoes any of them.

**The view.** The **Lock** button is the first thing in the row under the image, always in the same
place: locked, the mouse no longer pans or zooms (clicks still draw). The arrow keys still move the
image (Shift: three times as far), and **Ctrl + Up** zooms in and **Ctrl + Down** zooms out, locked or not.

Under the image, each mask has a switch that says how it is shown, **Filled** or **Outline**:
click it to change.

On **Home**, the *step* column shows where every image stands (channels, masks, approved), and
*nuclei* and *ICP8+* show an approved image's approved numbers.

## Counting and measuring

*Counting* says how many: nuclei, ICP8+ nuclei, VRC+ nuclei, and their percentages. *Measuring* says
how large: the area of a nucleus, the area of its VRC, the share of a nucleus above the ICP8
threshold. Both come from the masks, so the Results step lists them under **Counts** and
**Measurements**, the automatic masks beside the corrected ones when both exist.

Counting by hand (clicking nuclei, counting in Fiji, importing counts) was removed from recap, the
app and the commands: a click count has no areas, and a corrected mask gives both. Counts saved
before 5.11 stay in the workspace's database; recap does not read them.

## The VRC mask

A nucleus is **VRC+** when it holds a replication compartment: a solid domain of bright ICP8.
recap smooths the ICP8 channel and keeps what is still bright, so a compartment stays and scattered
puncta do not; the solid pieces are the nucleus's VRCs (one to a few) when together they cover
enough of the nucleus. Three settings shape it (step 3, *VRC mask*): **VRC brightness**, **VRC
smoothing** and **VRC min share of nucleus**. The mask is a starting point: redraw it in sub-step B.

## Stages

Every nucleus gets a stage (since 5.12), shown in step 4 (Results) and written to the tables:

| Stage | What you see | Meaning |
|---|---|---|
| **ICP8 free** (ICP8−) | no ICP8 | no infection seen |
| **Early** | ICP8+, many small puncta, no VRC | infected, not yet active |
| **Mid** | one to a few VRCs | replication has begun |
| **Late** | one VRC filling the nucleus | replication and packaging |

**Active replication** is mid and late together. Results also gives the puncta per early nucleus,
the VRCs per mid nucleus and the ICP8 intensity per nucleus. Puncta are counted, not drawn: only
nuclei and VRCs have masks. Details and settings: [pipeline](../pipeline.md#stages-of-infection).

## Settings belong to the image

Since 5.14 how an image is processed is the image's own. Step 3 shows its settings; **Run** saves
them beside its results (`settings.yaml` in the image's folder) and uses them for that image from
then on. An image that has not been run starts from the settings last run in its staining batch
(else anywhere in the workspace, else recap's defaults); the grey line next to Run says which.
Nothing done to one image changes another, and results never go "out of date".

Approved masks keep the exact settings they were made with. If the image's settings were changed
afterwards, step 3 shows **Approved masks' settings**, which loads them again.

Staining batches still group the images that were stained together, on Home and in the folders,
and may hold which channel is which stain; they no longer hold processing settings in the app.
recap runs one image at a time, in the app and in the terminal (`recap run FOLDER -i IMAGE`).
Cellpose was removed in 5.14: StarDist (which can keep overlapping nuclei) and the classical
method remain; settings that named Cellpose load with StarDist.

**Mobile device link (lablink).** The lablink app on a phone or a tablet sends a slide's metadata to
recap over Bluetooth, for the image that is open: step 1 > **Mobile device link (lablink)...** (or
the Menu). recap checks this computer's Bluetooth, shows the QR code, says when the device is
connected, and shows what arrived for you to accept ([page 2](2-workspace-and-images.md)).

## Counts while you work

Sub-step A shows the counts the settings give: as run, and, once you change a setting, with the new
settings beside the last run. Under the tools there are two lines: **Now**, the masks as they are, counted
again after every change, and **From the settings (as run)**, what the automatic masks gave.
When you save or approve, the numbers of those masks are written beside them and kept: nothing
you or a newer recap do later changes them, until you save the masks again.

## Overlapping nuclei and the marker mask

Since 5.13, Draw in sub-step A keeps what lies over or inside another nucleus: both nuclei stay whole
and overlap (untick **may overlap** to fill empty space only). The signal of the shared pixels is
split between them; the `*_raw` columns hold the undivided values. StarDist can keep overlapping
shapes too (step 3, *StarDist: nuclei may overlap*).

With a marker channel such as Vimentin, step 3 has a third sub-step for the marker mask (tick its box
under the image to see it; **Add**, **Erase** and **Delete** correct it). Nuclei that lie in it are
NPCs, the others neurons, and Results counts the stages for each. Details:
[pipeline](../pipeline.md#marker-mask-and-cell-types).
