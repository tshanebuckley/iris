# 3. One image, four steps

[← 2. Workspace and images](2-workspace-and-images.md) · [Guide](README.md) · [4. Results and notebooks →](4-results-and-notebooks.md)

The app is two windows. **Home** lists the workspace's images and is where you move between them.
The **image window** shows one image and the four steps of working on it.

## Take one image from the raw file to approved results

*As a lab member, I open an image and am led through it in order; I cannot skip a step, and each
step ends with one button.*

| Step | What you do | The button that submits it |
|---|---|---|
| **1 Image** | Look at the image as it is. Optionally record what you know about it (**Edit metadata...**, or **Phone link (lablink)...**). | **Next** |
| **2 Channels** | Switch each channel on and off; check that DAPI, ICP8 and the marker are where their names say. **Set channels...** renames them. | **Confirm channels** |
| **3 Masks** | Make the image's masks one after the other (below). | **Accept**, once per mask |
| **4 Results** | Read the counts and the measurements. **Export CSV...**; **Analyses** opens further measurements. | (the last step) |

### Step 3: the masks, one from the other

The VRCs lie inside nuclei, and a nucleus's cell type is read from the marker around it, so the
nuclei come first. Step 3 has a sub-step per mask, shown as buttons at its top. Each has its own
settings, its automatic mask, the tools to correct that mask, the counts, and its own **Accept**.

| Sub-step | Settings | Making the mask | Tools | Accept |
|---|---|---|---|---|
| **A Nuclei** | Method, model, nucleus size; recovery, fragments and filters under *Advanced* | A changed setting shows a preview; **Run** segments the image | Draw, Delete, Split, Merge | **Accept nuclei** |
| **B VRC** | ICP8 call, VRC mask | **Find VRCs with these settings**: instant, inside the nuclei as they are | Draw, Delete, ICP8+/- | **Accept VRCs** |
| **C Vimentin** (only with a marker channel) | Marker mask | **Find the mask with these settings** | Add, Erase, Delete | **Accept ... mask** |

- **B and C are locked until A is accepted**, then open in either order. A tick on a sub-step's
  button means it is accepted.
- **Accepting the last one approves the image's masks** and opens the results.
- **Find** replaces that mask, hand-drawn parts included; **Undo** brings the one before back.
- **Going back.** You can change the nuclei after B or C were accepted. When you accept the nuclei
  again, the VRCs that still lie in a nucleus are kept, B and C are to check and accept again, and
  the results lock until they are.
- While a changed nuclei setting shows its preview, the drawing tools wait: **Run**, or **Undo
  changes**, first.
- **Save draft** keeps unfinished corrections; **Withdraw** takes an approval back.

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

**Phone link (lablink).** The lablink phone app sends a slide's metadata to recap over Bluetooth,
for the image that is open: step 1 > **Phone link (lablink)...** (or Menu > **Phone link
(lablink)...**). Scan the QR code, check what arrived, accept.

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
