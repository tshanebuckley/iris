# 4. Results and notebooks

[← 3. One image, four steps](3-one-image.md) · [Guide](README.md) · [5. Assistants →](5-assistants.md)

## Step 4: an image's results

Step 4 opens once the image's masks are approved. It shows the image's numbers side by side for
each source (the automatic masks, your corrected masks, a draft), with the one in use ticked:

- **Counts**: nuclei, ICP8+ and ICP8−, the stages (ICP8 free, early, mid, late), active
  replication (mid + late), NPCs and neurons with a marker channel and the stages of each,
  overlapping nuclei, VRC+ nuclei.
- **Measurements**: nucleus area, ICP8+ share of a nucleus, puncta per early nucleus, VRCs per mid
  nucleus, ICP8 intensity per nucleus.

Rest the pointer on a row to read what it means. **Export** writes the table as CSV.

## The files

Every image's folder (`processed/.../<image>/`) holds `<image>_nuclei.csv` (one row per nucleus),
its masks (`_labels.tif`, `_vrc.tif`, `_marker.tif`, `_under.tif` when nuclei overlap), the
settings it was run with (`settings.yaml`) and your corrected masks with theirs. Every column of
every table is described in [output_columns.md](../output_columns.md).

## Notebooks

Home > **Results** opens the workspace's results as a [marimo](https://marimo.io) notebook, in a
window of its own: the images table, counts by batch, ICP8 signal, NPCs and neurons, and every
saved analysis, with plots and CSV downloads. **Menu > New notebook...** starts one of your own
from a template.

**Every analysis is a notebook.** **Analyses** (step 4, or the Menu) lists the analyses of the
workspace's modules: spots, colocalization, ICP8 signal, NPCs and neurons... Choosing one opens
its own notebook (recap has no analysis window any more): the image open in recap is chosen
already, the analysis's parameters are controls with what each means, the result and an overlay
on the image follow as you change them, **Save this result** keeps it for that image, **Run on
every image with results** does them all, and the saved results of every image are listed at the
bottom. The notebook is made in the workspace's `notebooks/` folder the first time
(`<module>-<analysis>.py`), so you can change it. The Modules window opens the same notebooks
(**Open its notebook**).

- **What a column means** is in the notebook itself: rest the pointer on a column's header in any
  table; **Data dictionary** under the images table lists every column of recap's tables and
  downloads the list as CSV.
- recap's own notebooks (analysis, measure) are replaced when a new recap brings a new version of
  them; the one you had is kept in `notebooks/.kept/`. Notebooks you made are never replaced.
- An assistant can write notebooks for you ([page 5](5-assistants.md#claude-and-the-notebooks)).

Terminal: `recap notebook analysis`, `recap notebook NAME --edit`,
`recap notebook --analysis quantify spots`; without a window: `recap modules run MODULE ANALYSIS`.

## Analyses

An analysis is a measurement a module adds per image, beyond the counts: ICP8 signal per nucleus,
spots, colocalization, NPCs and neurons from a marker. **Menu > Analyses** runs one on the open
image and saves its table; the results notebook shows every saved analysis.
