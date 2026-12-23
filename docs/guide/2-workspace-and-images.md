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

## What to run on an image

Under the channels, **What to run on this image** lists every counting method and analysis. Tick
what you want; what does not fit the image's stains is greyed, with the reason as its tooltip.
**Run what is ticked** does it. Nothing ticked: the workspace's own counting method.

![What to run on this image](../images/plan_box.png)

Terminal: `recap plan IMAGE... [-m METHOD] [-a MODULE/ANALYSIS]`; `recap run` does what is ticked.

## Metadata, and the mobile device link

Metadata is what you know about an image that the pixels do not say (viral strain, MOI, age,
treatment). It is shown on Home, in step 1 and in every results table, and never changes a result.

| How | Where |
|---|---|
| Type it | Step 1 > **Edit metadata...** |
| From a phone or tablet (the lablink app, over Bluetooth) | Step 1 > **Mobile device link (lablink)...**: recap checks this computer's Bluetooth, shows a QR code to scan, says when the device is connected, and shows what arrived for you to accept |

If the link stays at *waiting*: keep the lablink screen open on the device, with Bluetooth on and
allowed for the app. A computer without a working Bluetooth adapter shows no code and says why.
