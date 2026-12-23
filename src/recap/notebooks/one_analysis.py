# recap notebook 7.0.0 (recap replaces its own notebooks when this line changes; the old one is kept)
import marimo

__generated_with = "0.26.1"
app = marimo.App(width="full", app_title="recap: an analysis")


@app.cell
def _():
    # The analysis this notebook is for. recap writes these two names when it makes the notebook
    # (Menu > Analyses of every image, or `recap notebook --analysis MODULE ANALYSIS`).
    MODULE, ANALYSIS = "quantify", "spots"
    return ANALYSIS, MODULE


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np

    from recap import notebook_data as nd

    return mo, nd, np, plt


@app.cell
def _(ANALYSIS, MODULE, mo, nd):
    ws = nd.find_workspace(mo.cli_args().get("workspace"), mo.notebook_dir())
    imgs = nd.images(ws)
    ready = imgs[imgs.n_nuclei.notna()] if "n_nuclei" in imgs else imgs.iloc[0:0]
    _found = [a for a in nd.analyses(ws) if a["module"] == MODULE and a["analysis"] == ANALYSIS]
    mo.stop(
        not _found,
        mo.callout(mo.md(f"This workspace has no analysis **{MODULE} / {ANALYSIS}** (is the module added?)."),
                   kind="danger"),
    )  # fmt: skip
    chosen = _found[0]
    mo.md(
        f"# {MODULE} / {ANALYSIS.replace('_', ' ')}\n\n{chosen['description']}\n\n"
        f"Workspace **{ws.root.name}**. Pick an image, adjust the parameters and watch the result; then save "
        "it for this image, or run it on every image. It uses each image's approved masks (else the "
        "counting method's latest run)."
    )
    return chosen, ready, ws


@app.cell
def _(ANALYSIS, MODULE, mo, nd, ws):
    _wait = nd.not_ready(ws, MODULE, ANALYSIS)
    mo.callout(mo.md(_wait), kind="warn") if _wait else None
    return


@app.cell
def _(mo, nd, ready, ws):
    mo.stop(len(ready) == 0, mo.md("_No image has results yet: run an image in recap first._"))
    _names = list(ready.name)
    _open = nd.open_image(ws)  # (the image open in recap, or opened last)
    image = mo.ui.dropdown(_names, value=_open if _open in _names else _names[0], label="Image")
    image
    return (image,)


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
def _(chosen, ctx, mo):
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
    _help = "\n".join(f"- **{f['name'].replace('_', ' ')}**: {f['description']}" for f in chosen["params"]
                      if f["description"])  # fmt: skip
    mo.vstack([
        mo.md("### Parameters" if chosen["params"] else "_This analysis has no parameters._"),
        params,
        mo.accordion({"What each parameter means": mo.md(_help)}) if _help else mo.md(""),
    ])  # fmt: skip
    return (params,)


@app.function
def has_channel(ctx, role):
    try:
        ctx.channel(role)
        return True
    except Exception:
        return False


@app.cell
def _(ANALYSIS, MODULE, ctx, mo, nd, params, ws):
    try:
        result = nd.run_live(ctx, MODULE, ANALYSIS, params.value, ws=ws)
        error = None
    except Exception as e:  # (shown, not raised: the parameters are being tried out)
        result, error = None, str(e)
    mo.stop(error is not None, mo.callout(mo.md(f"**Could not run it:** {error}"), kind="danger"))
    _meanings = nd.dictionary(ws, MODULE, ANALYSIS, result.table)
    _nums = mo.ui.table([{"measure": k, "value": v} for k, v in result.numbers.items()], selection=None)
    _tab = nd.table(mo, result.table, _meanings, page_size=8) if result.table is not None else mo.md("")
    mo.vstack([mo.md("### Result for this image (not saved yet)"), _nums, _tab])
    return (result,)


@app.cell
def _(ANALYSIS, MODULE, ctx, mo, nd, np, outline, params, plt, result):
    _fig, _ax = plt.subplots(figsize=(7, 7))
    _ax.imshow(nd.composite(ctx))
    _colors = {"nuclei": "white", "cell": "yellow", "cytoplasm": "yellow", "objects A": "magenta", "objects B": "cyan"}
    _layers = {"masks": [("nuclei", ctx.require_labels())], "points": None}
    try:
        if MODULE == "quantify":
            _layers = nd.overlay(ctx, ANALYSIS, params.value)
        elif result.table is not None and {"label", "group"} <= set(result.table.columns):
            _layers = nd.group_overlay(ctx, result.table)
    except Exception:
        pass
    _cycle = ["white", "magenta", "cyan", "yellow", "orange", "lime"]
    for _i, (_name, _lab) in enumerate(_layers["masks"]):
        _edge = nd.outlines(_lab, outline.value)
        _rgba = np.zeros((*_edge.shape, 4))
        _rgba[_edge] = plt.matplotlib.colors.to_rgba(_colors.get(_name, _cycle[_i % len(_cycle)]))
        _ax.imshow(_rgba, interpolation="nearest")
    if _layers.get("points") is not None and len(_layers["points"]):
        _ax.scatter(_layers["points"].x, _layers["points"].y, s=40, facecolors="none", edgecolors="red", linewidths=1.5)
    _ax.set_axis_off()
    _ax.set_title(
        ", ".join(n for n, _ in _layers["masks"]) + (", spots (red)" if _layers.get("points") is not None else "")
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
def _(ANALYSIS, MODULE, ctx, mo, params, ready, run_all, save, ws):
    from recap.modules.manager import ModuleManager

    mo.stop(not (save.value or run_all.value))
    _mm = ModuleManager(ws.root)
    _clean = {k: v for k, v in params.value.items() if v not in ("", None)}
    _shas = [ctx.sha256] if save.value else list(ready.sha256)
    _done, _failed = [], []
    for _sha in mo.status.progress_bar(_shas, title="Measuring", remove_on_exit=True):
        try:
            _done += _mm.run_analysis(ws, MODULE, ANALYSIS, [_sha], _clean)
        except Exception as _e:  # (one image that cannot be measured does not stop the others)
            _failed.append(str(_e))
    saved = len(_done)
    mo.callout(
        mo.md(f"Saved for {saved} image(s), next to each image's results."
              + (f" Not measured: {len(_failed)} ({_failed[0]})." if _failed else "")),
        kind="success" if not _failed else "warn",
    )  # fmt: skip
    return (saved,)


@app.cell
def _(mo):
    refresh = mo.ui.run_button(label="Show the saved results again")
    return (refresh,)


@app.cell
def _(ANALYSIS, MODULE, mo, nd, refresh, ws):
    refresh.value  # (pressed after saving: the tables below are read again)
    _numbers, _table = nd.load_analysis(ws, MODULE, ANALYSIS)
    _meanings = nd.dictionary(ws, MODULE, ANALYSIS, _table, _numbers)
    mo.vstack([
        mo.md("### Saved results, every image"),
        refresh,
        nd.table(mo, _numbers, _meanings, page_size=10) if len(_numbers) else mo.md("_Nothing saved yet._"),
        nd.table(mo, _table, _meanings, page_size=10) if _table is not None and len(_table) else mo.md(""),
    ])  # fmt: skip
    return


if __name__ == "__main__":
    app.run()
