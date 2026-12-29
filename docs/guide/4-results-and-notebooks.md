# 4. Results and notebooks

[← 3. One image, three steps](3-one-image.md) · [Guide](README.md) · [5. Assistants →](5-assistants.md)

## Step 3: the analyses

Step 3 opens as soon as one analysis can be run on the image: after you accept the nuclei, for
the analyses that need only those. It lists the analyses of the image's methods, each with a tick
box and where it stands:

| In the list | Means |
|---|---|
| **ready** | What it needs is there: it can be run |
| **waits: accept the VRCs first (step 2)** | The reason it cannot be run yet |
| **✓ done** | A current result is saved for this image |

Tick the ones to perform; an analysis that builds on another ticks that one too. One that waits
is not run, in the app or by `iris run` in a terminal: both say what to accept first. The results are
notebooks ([marimo](https://marimo.io)), each in a window of its own.

![Step 3](../images/step3_results.png)

| Button | Does |
|---|---|
| **Run ticked analyses** | Performs them on this image, in the order they build on each other |
| **Open** | The notebook of the analysis selected in the list |
| **Open the report** | The image's report: the first ticked analysis, else its counting method's own. For IRIS's nuclei / ICP8 counting: *infection summary* (counts, % ICP8+, sizes, ICP8+ fractions, a table of every nucleus, the image with its outlines). It opens by itself when you accept the image's last mask |
| **All images...** | The workspace's results: every image, by batch, with plots and CSV downloads |

![The report](../images/notebook_report.png)

In a notebook: change a parameter and the result follows; **Save this result** keeps it for the
image; **Run on every image with results** does them all. Rest the pointer on a column's header to
read what it means. **Outline width** sets how thick the outlines on the image are.

## Three results are kept for every image

| Source | The masks of |
|---|---|
| **automatic** | The counting method's latest run |
| **assistant** | An AI agent, as it last saved them (only if one worked on the image) |
| **corrected** | A person: approved, by hand or the assistant's accepted unchanged |

Each has its own mask file and its row in `results_by_source.csv` beside the image's results. The
workspace's results notebook shows them for every image (**Results by source**). A correction not
approved yet is a fourth row, *draft*.

## The files

`processed/.../<image>/` holds `<image>_nuclei.csv` (one row per nucleus), the masks
(`_labels.tif`, `_vrc.tif`, `_marker.tif`), `settings.yaml` and your corrected masks. Every column
is described in [output columns](../output_columns.md).

## Notebooks of your own

| To | Do |
|---|---|
| Start one, or change one | **Menu > Notebooks > Edit or write a notebook...** (a new name starts from a template; not `iris`, which Python would load in place of IRIS); `iris notebook NAME --edit` |
| Have an assistant write one | [Page 5](5-assistants.md#notebooks) |

IRIS's own notebooks are replaced when a new IRIS brings a new version (yours is kept in
`notebooks/.kept/`). Notebooks you made are never replaced.

Terminal: `iris notebook analysis`, `iris notebook --analysis quantify spots`,
`iris modules run MODULE ANALYSIS`.

## Compare images

Select several images on Home and **Open**: they are in the image window's tray. **Compare** in
the tray (or **Menu > Compare open images**) shows them side by side, with the same brightness and
linked views.

![Images side by side](../images/compare_window.png)
