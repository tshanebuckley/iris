# 2. Workspace and images

[← 1. Install](1-install.md) · [Guide](README.md) · [3. One image, four steps →](3-one-image.md)

## A workspace is a folder

Open it from Home (**Open...**; **New...** for a folder recap has not seen). recap sorts the files:

| In the folder | What it is |
|---|---|
| `raw/` | Your images, by staining batch. recap never changes them |
| `processed/.../<image>/` | Each image's masks, tables, `settings.yaml` and corrected masks |
| `notebooks/` | The workspace's notebooks ([page 4](4-results-and-notebooks.md)) |
| `recap.yaml`, `recap-data/` | What a new image starts from; recap's records |

One folder is one workspace: copy the whole folder to share or back it up.
Terminal: `recap init FOLDER`, `recap status`.

## Home

![Home](../images/home.png)

| On Home | What it does |
|---|---|
| The list | Every image: its stains (`?` until chosen), batch, counts (from its approved masks once there are any), the step it is at, its date |
| The three boxes above it | Find images by stain combination; show all or some; group by batch, step or a metadata field |
| Double-click, or **Open** | Opens the image. Select several and **Open** to have them side by side |
| **Add images** | Copies files or a folder into the workspace |
| Right-click an image | Set batch, set channels, set metadata, ignore, delete |
| **Assistant**, **AI setup** | [Page 5](5-assistants.md) |
| **Modules**, **Results** | [Page 6](6-models-and-modules.md), [page 4](4-results-and-notebooks.md) |

## Staining batches

A label for images stained together. It groups them on Home and in the folders, and a new image
starts from the settings last run in its batch. A batch holds no settings of its own.
Right-click > **Set batch...** (terminal: `recap batch assign NAME IMAGE...`).

## Choose the stains

**recap never guesses a stain.** A new image shows every channel as **?** and is not counted until
a person has chosen.

![An image whose stains nobody has chosen yet](../images/step2_channels_unknown.png)

Step 2 > **Choose stains...** (several images at once: select them on Home, right-click > **Set
channels...**):

![Choose stains](../images/channels_dialog.png)

| In the dialog | What it is |
|---|---|
| The previews | Each channel as it is in the file |
| The box under each | The stain: choose it from the list, or type a new name. **?**: not used. **dapi** and **icp8** are both needed: without them **Save** says what is missing |
| The list | Every stain this workspace has used; a name you type joins it on **Save** |
| **Marker mask from** | The stain the marker mask (step 3 D) is made from, or none |
| **Recorded as chosen by** | The name the choice is saved under; **Your name...** changes it. A save that fails says why here |

Terminal: `recap channels IMAGE... dapi=2 icp8=1 vimentin=0 --marker vimentin`.

## Methods for this image

Under the channels, **Methods for this image** lists the methods the image's stains allow, each
with a tick box. This is the only place methods are chosen.

| In the list | What it is |
|---|---|
| **hsv1-nuclei** | A counting method: it finds the nuclei (needs DAPI and ICP8). Ticked to begin with |
| **vimentin mask** | The mask of another stain you named (one line per stain; one at a time). It is the image's marker: step 3 gets a **D** sub-step for it |
| **hsv1-nuclei + vimentin: NPCs and neurons...** | A method made of others. It appears once what it needs is ticked, here hsv1-nuclei and a marker mask. Ticking it adds its module (npc-neurons, which comes with recap) to the workspace |

Ticking something ticks what it needs. Unticking something unticks what needed it, and says so.
**Run the ticked methods** counts. The analyses are chosen later, in [step 4](4-results-and-notebooks.md).

![Methods for this image](../images/plan_box.png)

Terminal: `recap plan IMAGE... [-m METHOD] [-m marker:STAIN] [-a MODULE/ANALYSIS]`; `recap run` does
what is ticked.

### The graph of an image

**Show as a graph...** (also Menu > **Graph of this image...**, and **Graph...** on step 4) draws
what leads to what for the open image: its stains on the left, the methods in the middle, the
analyses on the right, with a line for what needs what.

![The graph of an image](../images/graph_window.png)

| A box | Says |
|---|---|
| A stain | *chosen*, or `?` *no stain chosen* for a channel nobody named |
| A method | *can be chosen*, *chosen, not run yet*, *run*, *run, out of date*; *not offered* with what it lacks |
| An analysis | *after a method has run*, *waits* with what to accept first, *can be run*, *done* |

A tick (✓) and a thicker border mark what you chose; a dashed box is not in play now. Rest the
pointer on a box to read what it is. The window follows what you do in the app; it only shows:
methods are ticked on step 2, analyses on step 4.

## recap is already running

Starting recap a second time asks: **Close it and start here** closes the running one (corrections
that are not saved are kept as a draft first; one that does not answer is ended) and starts the new
one. **Cancel** brings the running one to the front.

## Metadata, and the mobile device link

Metadata is what you know about an image that the pixels do not say (viral strain, MOI, age,
treatment). It is shown on Home, in step 1 and in every results table, and never changes a result.

| How | Where |
|---|---|
| Type it | Step 1 > **Edit metadata...** |
| From a phone or tablet (the lablink app, over Bluetooth) | Step 1 > **Mobile device link (lablink)...**: recap checks this computer's Bluetooth, shows a QR code to scan, says when the device is connected, and shows what arrived for you to accept |

If the link stays at *waiting*: keep the lablink screen open on the device, with Bluetooth on and
allowed for the app. A computer without a working Bluetooth adapter shows no code and says why.
