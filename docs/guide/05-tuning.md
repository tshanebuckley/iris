# 5. Tuning (removed in 5.11)

[← 4. Guided settings](04-guided-settings.md) · [Guide](README.md) · Next: [6. Train and run all →](06-train-and-run-all.md)

## US-17 Let recap find better settings (withdrawn)

Tuning tried many settings and kept those whose counts came closest to counts made by hand. recap
5.11 removed counting by hand (in the app, in Fiji and imported), and tuning with it: `recap tune`
and the Tuning panel no longer exist.

What takes its place:

| You want | Do this |
|---|---|
| Good masks for an image | Step 3 **Settings** (a starting point, with a live preview), then step 4 **Masks**: correct what is wrong and approve ([page 12](12-one-image-five-steps.md)) |
| The same starting point for the next images | **Run** in step 3 keeps the settings as the default for the image's batch (or the workspace); new images start from them |
| recap to learn from your corrections | Train a model version on the approved corrected masks ([page 6](06-train-and-run-all.md)) |
| To compare two sets of settings | `recap run --settings other.yaml`, then `recap compare RUN_A RUN_B` |

Settings are no longer the answer for an image; the approved mask is. A workspace made before 5.11
keeps its old tuning results in `recap-data/` and its manual counts in the database; recap does not
read them any more.
