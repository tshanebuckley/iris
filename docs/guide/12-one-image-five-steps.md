# 12. One image, five steps (recap 5.11)

From 5.11 the app is two windows. **Home** lists the workspace's images and is where you move
between them. The **image window** shows one image and the five steps of working on it. This page
replaces what pages 1 to 11 say about the app's tabs and top bar; what they say about commands,
settings files, modules and notebooks still holds.

## US-66 Take one image from the raw file to approved results

*As a lab member, I open an image and am led through it in order; I cannot skip a step, and each
step ends with one button.*

| Step | What you do | The button that submits it |
|---|---|---|
| **1 Image** | Look at the image as it is. Optionally record what you know about it (**Edit metadata...**, or **From a phone...**). | **Next** |
| **2 Channels** | Switch each channel on and off; check that DAPI, ICP8 and the marker are where their names say. **Set channels...** renames them. | **Confirm channels** |
| **3 Settings** | Choose the **Method**. Change a setting and the preview on the image follows: nucleus outlines (ICP8+ magenta, ICP8- cyan) and the VRC mask (orange). | **Run** |
| **4 Masks** | Correct the nucleus mask (Draw, Delete, Split, Merge, ICP8+/-) and the VRC mask (Draw, Delete). Draw, Split and Merge are lassos: drag around a missed nucleus, around the part to cut off, or around the pieces to join. A nucleus can hold several VRCs. **Save draft** keeps unfinished corrections. | **Approve** |
| **5 Results** | Read the counts and the measurements. **Export CSV...**; **Analyses** opens further measurements. | (the last step) |

1. On **Home**, select an image and press **Open** (or double-click it). The image window comes up
   on step 1 for a new image, or on the step the image is waiting at.
2. A step's tab is grey until the step before it has been submitted; its tooltip says what it waits
   for. Going back to an earlier step is always possible.
3. **Run** keeps the settings you see as the default and segments this image. **Approve** saves
   your corrections, if any, and approves the masks; the results open then.
4. Back on **Home**, the *step* column shows where every image stands (channels, settings, masks,
   approved), and *nuclei* and *ICP8+* show an approved image's approved numbers.

**Done when:** every tab but the last shows a tick, Home lists the image as *approved*, and
Results has a column marked with a tick.

**Watch out for:**
- **Settings are a starting point, not a verdict.** What you run is kept as the default for the
  images stained like this one: its batch's settings, or the workspace's when it is in no batch.
  The next image starts from them. Images already run keep their masks and their place in the
  steps; nothing is marked out of date in the app.
- **Withdraw** (step 4) takes an approval back; the results lock again until you approve.
- Running an image again makes new automatic masks: an approved *correction* stays approved, but
  approved *automatic* masks must be looked at again.
- If Settings shows no preview for an image that has been run, that is intended: it shows the
  masks of its last run until you change a setting.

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
smoothing** and **VRC min share of nucleus**. The mask is a starting point: redraw it in step 4.

## Stages

Every nucleus gets a stage (since 5.12), shown in step 5 and written to the tables:

| Stage | What you see | Meaning |
|---|---|---|
| **ICP8 free** (ICP8−) | no ICP8 | no infection seen |
| **Early** | ICP8+, many small puncta, no VRC | infected, not yet active |
| **Mid** | one to a few VRCs | replication has begun |
| **Late** | one VRC filling the nucleus | replication and packaging |

**Active replication** is mid and late together. Step 5 also gives the puncta per early nucleus,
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

**Phone link (lablink).** The lablink phone app sends a slide's metadata to recap over Bluetooth:
Home > **Phone link** (select the images first), step 1 > **Phone link (lablink)...**, or Menu >
**Phone link (lablink)...**. Scan the QR code, check what arrived, accept.

## Overlapping nuclei and the marker mask

Since 5.13, Draw in step 4 keeps what lies over or inside another nucleus: both nuclei stay whole
and overlap (untick **may overlap** to fill empty space only). The signal of the shared pixels is
split between them; the `*_raw` columns hold the undivided values. StarDist can keep overlapping
shapes too (step 3, *StarDist: nuclei may overlap*).

With a marker channel such as Vimentin, step 4 has a third mask: the marker mask (tick its box
under the image to see it; **Add**, **Erase** and **Delete** correct it). Nuclei that lie in it are
NPCs, the others neurons, and step 5 counts the stages for each. Details:
[pipeline](../pipeline.md#marker-mask-and-cell-types).

## What moved

| Before 5.11 | Now |
|---|---|
| Images tab | Home |
| Top bar: Add images, Tools, Results, Assistant, Methods, Analyses, Showing | Home (Add images, Assistant, Modules, Results); **Menu** in the image window; Method in step 3; Analyses in step 5 |
| 3 Count, Count in Fiji, Import counts, the recap-vs-manual report, the spot check | removed, with `recap count`, `import-counts`, `report`, `fiji` and the `validation` settings |
| 4 Settings and 5 Run | 3 Settings (ends with Run) |
| 6 Adjust masks, View masks | 4 Masks (the *nuclei* and *VRC* boxes under the image show each mask) |
| 7 Statistics | 5 Results |
| Save to: workspace / batch / this image | Run keeps the settings for the batch, or the workspace |
| Out-of-date banner, Run out-of-date | removed from the app (`recap status` and `recap run` still know) |
| Methods > Tuning | removed, with `recap tune` (it scored settings against manual counts; [page 5](05-tuning.md)) |
| `recap gui --napari` | removed |
