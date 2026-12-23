# 4. Results and notebooks

[← 3. One image, four steps](3-one-image.md) · [Guide](README.md) · [5. Assistants →](5-assistants.md)

## Step 4: an image's results

Step 4 opens once the image's masks are approved. Since 7.0 it has no table of its own: the
image's **report** opens as a notebook in a window of its own (by itself the first time, then with
**Open the report**). For recap's nuclei / ICP8 counting that is one report, *infection summary*:
the counts, % ICP8+, the nuclei's sizes, their ICP8+ fractions and a table of every nucleus.

### Three results are kept for every image

For each counting method recap keeps an image's results **by who made the masks**, so they can be
compared at any time:

| Source | What it is |
|---|---|
| **automatic** | The counting method's own masks, as its latest run made them |
| **assistant** | An AI agent's masks as it last saved them (only when one worked on the image) |
| **corrected** | The masks a person approved: corrected by hand, or the assistant's accepted unchanged |

Each has its own mask file (corrected masks are numbered versions; no source writes over another),
and its row of numbers: nuclei, ICP8+, % ICP8+, the stages, VRC+ and the measurements. The rows are
saved as `results_by_source.csv` beside the image's results after a run, when an assistant hands a
step over and when you accept or approve; the workspace's results notebook shows them for every
image (**Results by source**, with a CSV download). A person's correction that is not approved yet
is a fourth row, *draft*.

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
