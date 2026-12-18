# 2. Workspace and images

[← 1. Install](1-install.md) · [Guide](README.md) · [3. One image, five steps →](3-one-image.md)

## A workspace is a folder

A **workspace** is the folder that holds your images and everything recap makes from them. Open it
from Home (**Open...**; **New...** for a folder recap has not seen). recap adds a `recap.yaml`
(what a new image starts from), a `recap-data/` folder (its records) and sorts the files:

| Folder | What is in it |
|---|---|
| `raw/batches/<staining batch>/`, `raw/unbatched/` | Your images. recap never changes them. |
| `processed/.../<image>/` | Each image's masks, tables, `settings.yaml` and corrected masks. |
| `notebooks/` | The workspace's marimo notebooks (page 4). |

One folder is one workspace. Copy or move the whole folder to share or back it up.
Terminal: `recap init FOLDER`, `recap status FOLDER`.

## Home

Home lists every image with where it stands: its stains, its step (channels, settings, masks,
approved) and its counts once approved. Images are grouped by **staining batch**. Double-click an
image to open it; select several and **Open** to have them side by side in the image window's tray.
Right-click an image for: set batch, set channels, set metadata, ignore, delete.

## Staining batches

A staining batch records which images were stained together. It groups them on Home and in the
folders, and it is where a new image looks first for its starting settings: the settings last run
on an image of the same batch ([page 3](3-one-image.md#settings-belong-to-the-image)). Select
images > right-click > **Set batch...** (terminal: `recap batch assign NAME IMAGE...`). A batch
holds no processing settings of its own.

## Channels and stains

recap needs to know which channel holds DAPI, which ICP8 and, if there is one, the marker (for
example Vimentin). Step 2 of an image shows every channel and asks you to confirm; right-click >
**Set channels...** sets them for several images or a whole batch at once.
Terminal: `recap settings set --batch NAME input.dapi_channel=2 input.vrc_channel=1 input.neuron_channel=0`.

## Metadata, and the phone link (lablink)

Metadata is what you know about an image that the pixels do not say: viral strain, MOI, organoid
age, treatment. It is shown on Home, in step 1 and in every results table, and never changes a
result. Step 1 > **Edit metadata...** types it in. **Phone link (lablink)...** (step 1, or the
Menu) takes it from the lablink phone app instead, for the image that is open: recap shows a QR
code, the phone scans it and then the slide's label, and what it sends is shown for you to accept
or discard. Nothing is saved before you accept. The link is Bluetooth, between the phone and this
computer only.
