# 2. Workspace and images

[← 1. Install](1-install.md) · [Guide](README.md) · [3. One image, four steps →](3-one-image.md)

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

Home lists every image with where it stands: its stains, its step (channels, masks,
approved), its counts once approved and its date (when it was taken, else the file's date; newest
first).

**Find images by their stains.** The stain box above the list holds every stain combination among
the loaded images, with how many images each has:

| In the stain box | Which images |
|---|---|
| `dapi, icp8 (12)` and the like | Images whose stains are known: you confirmed their channels (step 2) or ran them, or the file itself names its channels (OME-TIFF, ImageJ TIFF, ND2) |
| `Unknown (5)` | Images whose channels nobody has named yet. Open one and name its channels (step 2): it joins its stains' group |
| `all stains` | Every image, in one list |

With a combination chosen, the list is in two halves: **To do** (a step is still open) and
**Analyzed** (every mask accepted), and the line above it names the counting methods and analyses
that fit those stains. Open an image; its **Method** box (Masks, A Nuclei) offers the methods.
You can still group by staining batch, step or a metadata field. Double-click an
image to open it; select several and **Open** to have them side by side in the image window's tray.
Right-click an image for: set batch, set channels, set metadata, ignore, delete.

## Staining batches

A staining batch is a label for images that were stained together. It can group them on Home and
in the folders, and it is where a new image looks first for its starting settings: the settings last run
on an image of the same batch ([page 3](3-one-image.md#settings-belong-to-the-image)). Select
images > right-click > **Set batch...** (terminal: `recap batch assign NAME IMAGE...`). A batch
holds no settings of its own (since 6.0: none at all; settings belong to images).

## Channels and stains

recap needs to know which channel holds DAPI, which ICP8 and, if there is one, the marker (for
example Vimentin). Step 2 of an image shows every channel and asks you to confirm; right-click >
**Set channels...** sets them for several selected images at once (each image keeps its own), or
as the starting values of new images (recap.yaml).
Terminal: `recap settings set --image IMAGE input.dapi_channel=2 input.vrc_channel=1 input.neuron_channel=0`.

## Metadata, and the mobile device link (lablink)

Metadata is what you know about an image that the pixels do not say: viral strain, MOI, organoid
age, treatment. It is shown on Home, in step 1 and in every results table, and never changes a
result. Step 1 > **Edit metadata...** types it in. **Mobile device link (lablink)...** (step 1, or
the Menu) takes it from the lablink app on a phone or a tablet instead, for the image that is open:

1. recap first checks this computer's Bluetooth (about two seconds). If it cannot be used (no
   adapter, switched off, not allowed), the window says so and shows **no code**; switch it on and
   press **Check again**.
2. With Bluetooth ready, recap shows a QR code. Scan it with the mobile device, then scan the
   slide's label.
3. The line above the code says how far the connection is: *waiting for the mobile device*,
   *found: connecting*, *Bluetooth connection made*, and in green **Connected to the mobile
   device**. The list under the code keeps every step with its time; the same lines are in
   recap's log (Menu > Logs folder).
4. What the device sends is shown for you to accept or discard. Nothing is saved before you accept.

The link is Bluetooth Low Energy, between the mobile device and this computer only. If the line
stays at *waiting* although the device scanned the code, the list says whether Bluetooth sees other
devices (then this computer is fine): on the mobile device keep the lablink screen open, with
Bluetooth on and the app allowed to use Bluetooth (nearby devices). computer only.
