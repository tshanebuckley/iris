# recap notebook 5.15.1 (recap replaces its own notebooks when this line changes; the old one is kept)
import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium", app_title="recap: my analysis")


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    from recap import notebook_data as nd
    from recap import quantify as q
    from recap import widgets

    return mo, nd, np, pd, plt, q, widgets


@app.cell
def _(mo, nd):
    ws = nd.find_workspace(mo.cli_args().get("workspace"), mo.notebook_dir())
    imgs = nd.images(ws)
    mo.md(
        f"""
        # My analysis: {ws.root.name}

        This notebook is yours (it lives in the workspace's `notebooks/` folder; the app's
        **Results** button lists it). Useful pieces:

        - `nd.images(ws)`: every image with its batch, state, step, counts, % ICP8+ and approved counts
        - `nd.load_analysis(ws, "quantify", "icp8_signal")`: saved results of an analysis, across the
          workspace: (one row per image, every image's per-nucleus rows)
        - `nd.image_context(ws, "name.tif")`: one image's channels (`ctx.channel("icp8")`), mask
          (`ctx.require_labels()`) and per-nucleus table (`ctx.require_table()`)
        - `nd.run_live(ctx, "quantify", "icp8_map", {{"tile_px": 64}}, ws=ws)`: any module's analysis on
          one image, not saved (`.numbers`, `.table`)
        - `recap.quantify` (`q`): the measurements on arrays (spots, colocalization, localization, ICP8
          across the image)
        - `widgets.image_view(ctx, values=...)`: the image with its nuclei, clickable (below)

        To write or change it with an AI: ask recap's Assistant, or an AI app connected with
        `recap mcp` (it checks the notebook before saving it).
        """
    )
    return imgs, ws


@app.cell
def _(imgs, mo):
    _have = imgs[imgs.n_nuclei.notna()].name.tolist()
    image = mo.ui.dropdown(_have, value=_have[0] if _have else None, label="Image")
    image
    return (image,)


@app.cell
def _(image, mo, nd, q, widgets, ws):
    mo.stop(image.value is None, mo.md("_Count some images first (open one from Home and go through its steps)._"))
    ctx = nd.image_context(ws, image.value)
    _labels = ctx.require_labels()
    per_nucleus = q.signal_per_nucleus(ctx.channel("icp8"), _labels, q.vrc_status(_labels, ctx.table, ctx.vrc_marks))
    view = mo.ui.anywidget(widgets.image_view(ctx, values=per_nucleus.set_index("label")["mean"], cmap="magma"))
    view
    return ctx, per_nucleus, view


@app.cell
def _(mo, nd, per_nucleus, view):
    _lab = (view.value or {}).get("selected", 0)
    nd.table(mo, per_nucleus if not _lab else per_nucleus[per_nucleus.label == _lab])
    return


if __name__ == "__main__":
    app.run()
