# 11. Home, open images, method and analysis windows, metadata, the steps of one image

From 5.10 recap is laid out around the image you are working on: a small main menu, an image
window that lists images stained the same way, and a window of its own for each counting method
and each analysis.

## US-59 Open the images that were stained the same way

*As a lab member, I open the images of one staining (for example DAPI + ICP8 + vimentin) together,
because the same counting methods and analyses apply to all of them.*

| In the app | In a terminal |
|---|---|
| recap opens on **Home** (with only one staining in the workspace it goes straight to the image you last had open; **Home** in the top bar brings the menu): choose the workspace, then the row with the stains you want > **Open images** (or double-click the row) | `recap status` lists every image; the stains come from each image's channel settings (US-33) |
| In the image window: **Home** (top bar) brings the menu back; another row > **Open images** switches | |

![Home: the workspace and its images by what they are stained with](../images/home.png)

1. **Workspace**: the recent ones, **Open...** and **New...** as in the Images tab.
2. **The table**: one row per stain combination (a *context*): how many images, how many are up
   to date for the counting method shown, which counting methods fit, how many analyses fit, and
   the metadata recorded for them (US-62). With more than one combination, the first row is
   *(every image)*.
3. **Open images**: shows the image window with those images only; its title names the stains,
   and ◀ ▶, the image list and the Images table stay within them.
4. **Assistant**, **Modules**, **Results**: the same windows as in the image window.

An image's stains are whatever its channel settings name: DAPI, ICP8, and the names you give the
other channels in **Set channels...** (US-33). Name a channel there and the image moves to the
row of its new combination; no count changes.

**Done when:** the image window lists only the images of the row you opened, and coming back to
a row opens the image you last had open in it.

**Watch out for:**
- Closing the image window returns to Home. Closing Home closes recap (it asks about unsaved
  counts, outlines and settings first).
- *unknown stains* is the row of images whose settings are not valid yet (for example a channel
  the file does not have): fix their channels.

## US-60 Open a counting method or an analysis in a window of its own

*As a lab member, I see everything that belongs to one counting method in one place (what it is,
its settings, its training), and I keep an analysis open beside the image.*

| In the app | In a terminal |
|---|---|
| Top bar > **Methods** > a method | `recap modules list` (the methods), `recap settings show IMG` (the values) |
| Top bar > **Analyses** > an analysis | `recap modules run MODULE ANALYSIS [IMG] --param K=V` |

**Methods** lists every counting method of the workspace. One whose stains the open image lacks
is greyed; point at it to see which stain is missing. A method's window has four tabs:

![A counting method's window: its settings for the open image and where each comes from](../images/method_window.png)

1. **About**: what it does, the module and version it comes from, the stains an image needs,
   whether it can be trained, and how many images it has counted (up to date, out of date, not
   yet).
2. **Settings**: its values for the open image and where each comes from (default, workspace,
   batch, image). **Edit with a live preview...** shows the method in the image window and opens
   its Settings tab (US-13).
3. **Training** (US-18): of this method only. Two methods' windows can
   be open at once.

Above the tabs: **Show in the image window** (the same as choosing it under **Showing:**; the
view only), **Count the open image** (the image window then shows this method, where its results
appear), and **Use by default**: the workspace's default method,
which `recap run` counts with and the image window shows when the workspace opens.

**Analyses** lists every analysis by module; in italics where the open image lacks a stain the
analysis needs with its usual options (it still opens: another channel can be chosen). An
analysis's window holds that one analysis: options, **Measure this image**,
**Save for this image**, **Run on every image**. It measures the image in the active view and
follows it when you open another; its overlay stays on the image whichever tab is open.

**Done when:** the method's window names the method in its title and its Training
tab says which method it runs; an analysis window shows a result for the open image.

**Watch out for:** **Showing:** decides whose counts and outlines the image window shows, for
this session only; it is not saved. Opening a method's window does not change it; **Show in the
image window** does. The default method changes only with **Use by default**.

## US-61 Keep several images open and compare them

*As a lab member, I keep the images I am looking at within reach, choose which one is in the
view where I count and correct, and look at them side by side.*

| In the app | In a terminal |
|---|---|
| Open images as usual: each joins the **open images** (thumbnails above the image, shown from two images on; **Open images** in the top bar shows them earlier) | (looking needs the app) |
| Double-click a thumbnail: that image goes into the active view (Page Up / Page Down: the previous / next image of the list) | |
| **Add** (or Images tab: right-click > **Add to the open images**): more images, without leaving the active one | |
| Select thumbnails (Ctrl-click) > **Compare** | |

1. **The thumbnails**: each image's stains as colours (DAPI blue, ICP8 green, the marker or the
   first other named stain red). The one marked ● is in the active view. Point at one for its
   stains, metadata and counts.
2. **Add**, **Compare**, **Close** (takes the selected ones out; the active one stays).
3. **The Compare window**: the pictures side by side. **Show** turns each stain on or off;
   **Outlines** draws the counted nuclei (ICP8+ magenta, ICP8- cyan, as in the active view: the corrected mask if the
   image has one, else the latest run of the method shown); **Same brightness** draws every image with one
   brightness range per stain, so a stain that is brighter in one image looks brighter (off:
   each image stretched on its own, to see dim images); **Link views** zooms and moves all
   pictures together, one micrometre as long in each (wheel: zoom; drag: move); **Fit** shows
   them whole. Each picture has a scale bar. Under each: its
   stains, metadata and counts, and **Show in the active view**.

**Done when:** two images are side by side with their outlines and counts, zooming one zooms the
other to the same place, and **Show in the active view** under one puts it in the image window.

**Watch out for:**
- Images are counted, corrected and previewed in the active view only (one image at a time).
  The side-by-side pictures are for looking: nothing can be edited there.
- Brightness is comparable only between images taken with the same microscope settings; with
  **Same brightness** off it is not comparable at all.
- Up to 9 images are compared at once; select fewer thumbnails to choose which.
- The pictures are reduced to about 1000 pixels on their longer side; zoom in the active view
  to judge single pixels.

## US-62 Record what is known about the images (metadata)

*As a lab member, I record the viral strain, the MOI, the organoid's age and anything else I know
about my images, so every table and result carries it.*

| In the app | In a terminal |
|---|---|
| Images tab: select images > right-click > **Set metadata...** | `recap metadata set viral_strain=KOS moi=1` (every image) |
| choose a field (or type a new one) > **Add field**, type its value | `recap metadata set --batch "stain 2026-11-03" moi=10` |
| *These images only*, *Their staining batch(es)* or *Every image* > **OK** | `recap metadata set --image raw/unbatched/day79_07.tif treatment="acyclovir 50 uM"` |
| empty a value to remove the field at that level | `recap metadata set --image raw/unbatched/day79_07.tif treatment=` ; `recap metadata show` |

1. **The rows**: what the first selected image has now, and where each value comes from
   (workspace, batch, image).
2. **Add field**: `viral_strain`, `moi`, `organoid_age_days`, `hours_post_infection` and
   `treatment` are suggested; any name of your own works (lower case, words joined by `_`).
3. **Where to save**: only the rows you changed are saved, at the level you choose. A batch's
   or an image's value adds to, or replaces, the workspace's.

**Many images at once:** Images > **More** > **Metadata table...** shows every image as a row
and every field as a column. Type in the cells, or copy a block of cells in Excel and paste it
(Ctrl+V) from the selected cell down and right; **Add column** adds a field; grey italics are
values from the workspace or the batch. **Save** writes the changed cells. **Export YAML...**
writes the same as a file with every image listed, to fill in elsewhere; **Import YAML...**
(or `recap metadata import FILE`, `--dry-run` to look first) sets it, by image file name or a
`*` pattern, after saying what it will set and which names match nothing:

```yaml
recap_metadata: 1
workspace: {viral_strain: KOS}
batches: {"stain 2026-11-03": {moi: 1}}
images:
  day79_01.tif: {treatment: mock}
  "day79_1*.tif": {treatment: "acyclovir 50 uM"}
```

**From a phone, off the slide's label:** select the image(s) > right-click > **Metadata from a
phone...** shows a QR code. Scan it with the phone app (LabelForge), then scan the slide's label
with the phone. What the phone sends appears as a table: each field, its value, what the first
image has now, and what the field means (as the phone described it). **Apply** saves the fields
as those images' own metadata and tells the phone; **Refuse** saves nothing. The link is
Bluetooth, from the phone to this computer only: no network, no pairing, encrypted with a key
that exists only in the code, which stops working after five minutes (**New code** for another).
It needs Bluetooth switched on at both ends. Fields recap cannot store (a name that is not
letters, digits and `_`) are left out and listed.

**In the Images table** each field is a column you can sort by; the second box above the table
lists one value (*moi = 1*); the third groups the rows by batch, state or a field, each group
under a heading with its images, nuclei and % ICP8+ (click a heading to fold it).

Metadata is kept in `recap.yaml` (`metadata:`, also under a batch or an image) and shown beside
the image chooser, in the Images table, on Home, with the open images and in Compare. The
notebooks have a column per field (`nd.images(ws)`, `nd.metadata(ws)`, and the per-image numbers
of `nd.load_analysis`), each saved analysis keeps it in its JSON (`metadata`), and the assistant
sees it.

**Done when:** the Images table's *metadata* column shows the values, `recap metadata show`
lists them, every image is still *up to date*, and the Results notebook's Images table has a
column for each field.

**Watch out for:**
- recap never computes with metadata; changing it makes no result out of date, and an image
  with only metadata of its own needs no reason.
- Numbers are stored as numbers (`moi=1`), everything else as text. Use the same field name
  and the same spelling of values across images (KOS, not kos) so they group together.

## US-63 Work through one image step by step, approve its masks, read its statistics

> Replaced in 5.11 by five steps (Image, Channels, Settings, Masks, Results): see
> [page 12](12-one-image-five-steps.md). The text below describes 5.10; counting by hand (its step 3)
> was removed.

*As a lab member, I am led through one image in order, I say when its masks are right, and I see
its numbers from recap and from my corrections side by side.*

| In the app | In a terminal |
|---|---|
| Open an image and follow **Next: ...** above the tabs (or open any numbered tab) | `recap status`, `recap run -i IMG` |

The tabs are the steps, in order. Each shows where the open image stands: ✓ done, ● to do,
○ optional, · waits for an earlier step. A step that waits is **locked**: its tab is greyed, and
pointing at it says what it needs. Count, Settings and Run open when the channels are confirmed;
Adjust masks, View masks and Statistics open when the image has been counted.

1. **1 Images**: the workspace's images.
2. **2 Channels**: every channel of the file as it is. **Set channels...** names the stains;
   **Set metadata...** records what you know (optional). Press **Channels are right** when each
   stain is in its channel (OK in Set channels... confirms too): the next steps open.
3. **3 Count**: removed in 5.11.
4. **4 Settings**: the segmentation and counting settings with the live preview.
5. **5 Run**: **Count this image**; the page says what came out and any quality warnings.
6. **6 Adjust masks**: there are two masks, each a layer you can switch on or off under the
   image (**Show**: *nuclei*, *VRC*): the nucleus mask (outlines, ICP8+ magenta, ICP8- cyan) and
   the VRC mask (each nucleus's replication compartment, filled orange; at most one per
   nucleus). Correct the nuclei (Draw new, Delete, Split, Merge, ICP8+ / ICP8-) and the VRCs
   (**Draw VRC**: drag around the compartment inside a nucleus, replacing the one it had;
   **Delete VRC**: click the nucleus). What you save decides: a nucleus is VRC+ exactly when the
   saved VRC mask has a VRC for it. Then **Save and approve** (or **Save draft** to go
   on later). If nothing needs correcting, **Approve as they are**. **Withdraw approval** takes
   it back. *View masks* beside it shows the saved masks over the stains.
7. **7 Statistics**: one column per source: the automatic masks, your approved correction, a
   draft if one waits. **◀ in use** marks the one that statistics and
   analyses use; under the table, how the others differ. **Export CSV...** saves it.

Which masks are used: the latest **approved** corrected mask; if there is none, the automatic
masks, shown as *not reviewed* until you approve them. A draft is never used. Running the image
again makes approved automatic masks *not reviewed* again (they are new masks); an approved
correction stays.

**Done when:** every numbered tab of the image shows ✓ (3 may stay ○), Statistics marks the
approved masks as in use, and an analysis run on the image names the same source.

**Watch out for:**
- The app counts one image at a time (step 5): the Images tab has no Run button any more. Many
  images at once: `recap run` in a terminal, which does not ask for the channels to be confirmed.
- Approval is per image. Images whose masks nobody looked at still get numbers, from the
  automatic masks; the Images table's group headings and the notebooks do not yet say how many
  of an average's images were reviewed.
- Corrections saved before 5.10 count as approved, because they were already in use.
