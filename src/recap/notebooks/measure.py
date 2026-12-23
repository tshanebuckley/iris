# recap notebook 7.0.0 (recap replaces its own notebooks when this line changes; the old one is kept)
import marimo

__generated_with = "0.26.1"
app = marimo.App(width="full", app_title="recap: measure")


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np

    from recap import notebook_data as nd

    return mo, nd, np, plt


@app.cell
def _(mo, nd):
    ws = nd.find_workspace(mo.cli_args().get("workspace"), mo.notebook_dir())
    imgs = nd.images(ws)
    ready = imgs[imgs.n_nuclei.notna()] if "n_nuclei" in imgs else imgs.iloc[0:0]
    offered = {f"{a['module']} / {a['analysis']}": a for a in nd.analyses(ws)}
    mo.md(
        f"# Measure: {ws.root.name}\n\nPick an image and an analysis, adjust its parameters and watch the "
        "result; then save it, or run it on every image. Uses each image's mask (its corrected mask if it "
        "has one, else the active counting method's latest run)."
    )
    return imgs, offered, ready, ws


@app.cell
def _(mo, offered, ready):
    mo.stop(len(ready) == 0, mo.md("_No image has results yet: run the images first (`recap run`)._"))
    image = mo.ui.dropdown(list(ready.name), value=ready.name.iloc[0], label="Image")
    keys = sorted(offered)
    analysis = mo.ui.dropdown(keys, value="quantify / spots" if "quantify / spots" in keys else keys[0],
                              label="Analysis")  # fmt: skip
    mo.hstack([image, analysis], justify="start")
    return analysis, image


@app.cell
def _(image, nd, ws):
    ctx = nd.image_context(ws, image.value)
    return (ctx,)


@app.cell
def _(ctx, mo, nd):
    # how thick the outlines are drawn on the image below: by default easy to see at the figure's size
    try:
        _labels = ctx.require_labels()
    except Exception:
        _labels = None
    _width = nd.outline_width(ctx.channels[0].shape, labels=_labels)
    outline = mo.ui.slider(1, 25, value=_width, label="Outline width (image pixels)", show_value=True)
    return (outline,)


@app.cell
def _(analysis, ctx, mo, offered):
    chosen = offered[analysis.value]
    _roles = [r for r in ("dapi", "icp8", "marker") if has_channel(ctx, r)]
    _channels = _roles + [str(i) for i in range(len(ctx.channels))]

    def control(f):
        label = f["name"].replace("_", " ")
        if f["choices"]:
            return mo.ui.dropdown(f["choices"], value=f["default"], label=label)
        if "channel" in f["name"]:
            opts = ([""] if f["optional"] else []) + _channels
            value = f["default"] if f["default"] in opts else opts[0]
            return mo.ui.dropdown(opts, value=value, label=label)
        if f["type"] in ("number", "integer"):
            step = 1 if f["type"] == "integer" else 0.1
            return mo.ui.number(start=f["minimum"], stop=f["maximum"], value=f["default"], step=step, label=label)
        if f["type"] == "boolean":
            return mo.ui.checkbox(value=bool(f["default"]), label=label)
        return mo.ui.text(value="" if f["default"] is None else str(f["default"]), label=label)

    # (the controls one under the other, as a form: a report shows no braces or quoted names)
    _controls = {f["name"]: control(f) for f in chosen["params"]}
    params = mo.md("\n\n".join("{" + _n + "}" for _n in _controls) or "&nbsp;").batch(**_controls)
    mo.vstack([mo.md(f"**{analysis.value}**: {chosen['description']}"), params])
    return chosen, params


@app.function
def has_channel(ctx, role):
    try:
        ctx.channel(role)
        return True
    except Exception:
        return False


@app.cell
def _(chosen, ctx, mo, nd, params, ws):
    try:
        result = nd.run_live(ctx, chosen["module"], chosen["analysis"], params.value, ws=ws)
        error = None
    except Exception as e:  # (shown, not raised: the parameters are being tried out)
        result, error = None, str(e)
    mo.stop(error is not None, mo.callout(mo.md(f"**Could not run it:** {error}"), kind="danger"))
    _nums = mo.ui.table([{"measure": k, "value": v} for k, v in result.numbers.items()], selection=None)
    _tab = nd.table(mo, result.table, page_size=8) if result.table is not None else mo.md("")
    mo.vstack([mo.md("### Result"), _nums, _tab])
    return (result,)


@app.cell
def _(chosen, ctx, mo, nd, np, outline, params, plt):
    _fig, _ax = plt.subplots(figsize=(7, 7))
    _ax.imshow(nd.composite(ctx))
    _colors = {"nuclei": "white", "cell": "yellow", "cytoplasm": "yellow", "objects A": "magenta", "objects B": "cyan"}
    _layers = {"masks": [("nuclei", ctx.require_labels())], "points": None}
    if chosen["module"] == "quantify":
        try:
            _layers = nd.overlay(ctx, chosen["analysis"], params.value)
        except Exception:
            pass
    for _name, _lab in _layers["masks"]:
        _edge = nd.outlines(_lab, outline.value)
        _rgba = np.zeros((*_edge.shape, 4))
        _rgba[_edge] = plt.matplotlib.colors.to_rgba(_colors.get(_name, "white"))
        _ax.imshow(_rgba, interpolation="nearest")
    if _layers["points"] is not None and len(_layers["points"]):
        _ax.scatter(_layers["points"].x, _layers["points"].y, s=40, facecolors="none", edgecolors="red", linewidths=1.5)
    _ax.set_axis_off()
    _ax.set_title(
        ", ".join(n for n, _ in _layers["masks"]) + (", spots (red)" if _layers["points"] is not None else "")
    )
    _fig.tight_layout()
    mo.vstack([outline, _fig])
    return


@app.cell
def _(mo):
    save = mo.ui.run_button(label="Save this result")
    run_all = mo.ui.run_button(label="Run on every image with results")
    mo.hstack([save, run_all], justify="start")
    return run_all, save


@app.cell
def _(chosen, ctx, mo, params, ready, run_all, save, ws):
    from recap.modules.manager import ModuleManager

    mo.stop(not (save.value or run_all.value))
    _mm = ModuleManager(ws.root)
    _clean = {k: v for k, v in params.value.items() if v not in ("", None)}
    _shas = [ctx.sha256] if save.value else list(ready.sha256)
    _done = []
    for _sha in mo.status.progress_bar(_shas, title="Measuring", remove_on_exit=True):
        _done += _mm.run_analysis(ws, chosen["module"], chosen["analysis"], [_sha], _clean)
    mo.callout(
        mo.md(f"Saved for {len(_done)} image(s), next to each image's results. The **analysis** notebook "
              "(`recap notebook analysis`) pools them across the workspace."),
        kind="success",
    )  # fmt: skip
    return


if __name__ == "__main__":
    app.run()
