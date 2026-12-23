---
name: write-a-notebook
description: "Write or change a marimo notebook in the workspace for an analysis that combines, compares or plots results (by batch, per nucleus, across images), or links them to the image with a clickable widget. Use when the person asks for a plot, a comparison, a summary table or a custom analysis of results recap already has. New segmentation, counting or per-image measurements are modules instead (write-a-module)."
---

# Notebooks: the workspace's own analyses

**Notebook or module?** A *module* adds image processing that recap runs for every image and
saves: a way of segmenting or counting (a pipeline), or a per-image measurement (an analysis).
A *notebook* uses what is there: it reads saved results and images, combines and plots them,
and can run any module's analysis on one image without saving. If the person wants a new number
for every image, write the module first (or use one: describe_analyses), then a notebook that
shows it.

**Steps.** list_notebooks; read_notebook the closest one (the person's own, or recap's
`starter`: it has every piece below); write_notebook the whole new text. recap checks it
(`marimo check`, then a run from top to bottom on this workspace) and saves it only if both
pass, keeping the version it replaces; if not, read the errors, fix, write again. Then
**open_notebook(name)** and tell the person its name.
Never change `analysis` or `measure` (recap's own) unless asked: write a new notebook.

**Showing a notebook.** open_notebook is the only way: it opens the notebook the way recap's app
opens a report, in a window of its own on the person's screen, as a **report** (controls and
results; the code is hidden). Do not start marimo yourself (no `marimo edit`, `marimo run`,
`recap notebook`, no shell), do not give a browser address or a localhost link, and do not ask
the person to open it when you can. An image's report is open_notebook(module=..., analysis=...);
the workspace's Results notebook is open_notebook("analysis"). Pass edit=true only when the
person asks to see or change the code. A notebook that is already open shows a new version at
once: do not open it a second time after write_notebook.

## marimo rules (the check fails otherwise)

- The file: `import marimo`, `__generated_with = "0.26.1"`, `app = marimo.App(width="medium",
  app_title="...")`, cells as `@app.cell(hide_code=True)` functions (the code stays folded away
  when someone opens the notebook to edit, too; a report never shows it), and at the end
  `if __name__ == "__main__":\n    app.run()`.
- It is read as a report: every cell that shows something shows a result a person can read (a
  sentence of `mo.md` saying what the plot or table is, then the plot or table), never code,
  raw dicts or debug prints.
- A cell's parameters are the names it uses from other cells; it `return`s a tuple of the names
  it defines for others. Each name is defined in **one cell only**; names starting with `_` are
  private to their cell (use them for loop variables, figures, temporaries).
- The last expression of a cell is what it shows (a figure, `mo.md(...)`, `mo.ui.table(df)`,
  `mo.vstack([...])`). `mo.stop(condition, mo.md("why"))` stops a cell (no data yet).
- Controls: `mo.ui.dropdown(options, value=..., label=...)`, `mo.ui.slider`, `mo.ui.multiselect`,
  `mo.ui.run_button` (for slow work); read `.value` in **another** cell.
- Plots: matplotlib (`plt.subplots`), one figure per cell, `fig.tight_layout()`, then the figure as
  the last expression.

## recap's pieces

```python
from recap import notebook_data as nd, quantify as q, widgets

ws = nd.find_workspace(mo.cli_args().get("workspace"), mo.notebook_dir())  # (always this)
imgs = nd.images(ws)  # name, batch, state, n_nuclei, n_icp8_pos, pct_icp8_pos, approved_nuclei, sha256
numbers, rows = nd.load_analysis(ws, "quantify", "icp8_signal")  # saved: per image / per nucleus (image, batch columns)
ctx = nd.image_context(
    ws, "img.tif"
)  # ctx.channel("icp8"|"dapi"|"marker"|N), ctx.require_labels(), ctx.require_table()
out = nd.run_live(ctx, "quantify", "icp8_map", {"tile_px": 64}, ws=ws)  # out.numbers (dict), out.table
view = mo.ui.anywidget(widgets.image_view(ctx, values=series_by_label, points=spots_df, cmap="magma"))
view.value["selected"]  # (in another cell) the nucleus label last clicked, 0 = none
```

`recap.quantify` on arrays: `vrc_status`, `signal_per_nucleus`, `signal_summary`, `signal_map`,
`signal_around`, `detect_spots`, `count_spots`, `pixel_colocalization`, `segment_objects`,
`object_colocalization`, `localization`, `radial_profile`, `regions`, `background`.

## Good practice

- Group by `batch` (staining batches are the unit of comparison); show the points, not only a
  mean; say how many images each group has.
- Only images with results have numbers (`imgs.n_nuclei.notna()`); say when some are missing.
- Slow work (an analysis on every image) behind a `mo.ui.run_button`; save it with
  `recap.modules.manager.ModuleManager(ws.root).run_analysis(ws, module, analysis, shas, params)`
  so the Results notebook and other notebooks see it too.
- Offer a download of the table you show (`mo.download(df.to_csv(index=False).encode(), filename=...)`).
