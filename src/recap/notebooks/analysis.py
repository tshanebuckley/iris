# recap notebook 7.0.0 (recap replaces its own notebooks when this line changes; the old one is kept)
import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium", app_title="recap: workspace results")


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt
    import pandas as pd

    from recap import notebook_data as nd

    return mo, nd, pd, plt


@app.cell
def _(mo, nd):
    ws = nd.find_workspace(mo.cli_args().get("workspace"), mo.notebook_dir())
    from recap.modules.manager import ModuleManager

    methods = [m.id for m in ModuleManager(ws.root).methods()]
    mo.md(f"# {ws.root.name}\n\nrecap workspace `{ws.root}`. Results of every image, every saved analysis.")
    return ModuleManager, methods, ws


@app.cell
def _(methods, mo, ws):
    method = mo.ui.dropdown(methods, value=ws.active_method(), label="Counting method")
    method
    return (method,)


@app.cell
def _(method, mo, nd, ws):
    imgs = nd.images(ws, method.value)
    batches = mo.ui.multiselect(sorted(imgs.batch.unique()), value=sorted(imgs.batch.unique()), label="Batches")
    batches
    return batches, imgs


@app.cell
def _(batches, imgs, mo, nd, ws):
    shown = imgs[imgs.batch.isin(batches.value)]
    table = nd.table(
        mo, shown.drop(columns=["sha256"]), ws=ws, selection="multi", label="Images (select some to plot only them)"
    )
    _meanings = nd.explain(nd.IMAGES_COLUMNS | nd.metadata_columns(ws), list(shown.columns))
    mo.vstack([
        mo.md(f"## Images ({len(shown)})"), table,
        mo.accordion({"What these columns mean": mo.ui.table(_meanings, selection=None, pagination=False)}),
        mo.accordion({
            "Data dictionary: every column of recap's tables": mo.vstack([
                mo.md("Rest the pointer on a column's header in any table of this notebook to read what it "
                      "means. All of them, for the per-nucleus and per-image tables:"),
                mo.ui.table(nd.counting_dictionary(), selection=None, page_size=15),
                mo.download(nd.counting_dictionary().to_csv(index=False).encode(),
                            filename="recap_data_dictionary.csv", label="Data dictionary (CSV)"),
            ]),
            "Working on this notebook with Claude": mo.md(nd.CLAUDE_NOTE),
        }),
    ])  # fmt: skip
    return shown, table


@app.cell
def _(method, mo, nd, shown, ws):
    # each image's results by who made the masks: the method, an assistant (if one worked on it), a person
    _by = nd.results_by_source(ws, method.value, list(shown.name))
    mo.vstack([
        mo.md(f"## Results by source ({_by.image.nunique()} images)\n\nOne row per image and source: "
              "**automatic** (the counting method's own masks), **assistant** (an AI agent's, where one worked "
              "on the image), **corrected** (what a person approved). Each keeps its own mask file; the rows are "
              "also saved as `results_by_source.csv` beside each image's results."),
        nd.table(mo, _by, nd.SOURCE_COLUMNS, ws=ws, label="One row per image and source"),
        mo.download(_by.to_csv(index=False).encode(), filename="results_by_source.csv", label="Download (CSV)"),
    ])  # fmt: skip
    return


@app.cell
def _(mo, plt, shown, table):
    _sel = table.value if len(table.value) else shown
    _fig, (_a1, _a2) = plt.subplots(1, 2, figsize=(10, 3.6))
    for _b, _g in _sel.groupby("batch"):
        _a1.scatter([_b] * len(_g), _g.pct_icp8_pos, alpha=0.7)
    _a1.set_ylabel("% ICP8+ per image")
    _a1.set_title("% ICP8+ by batch")
    _a1.tick_params(axis="x", rotation=30)
    _have = _sel.dropna(subset=["approved_nuclei", "n_nuclei"])
    if len(_have):
        _a2.scatter(_have.approved_nuclei.astype(float), _have.n_nuclei.astype(float))
        _lim = [0, float(max(_have.approved_nuclei.max(), _have.n_nuclei.max())) * 1.05]
        _a2.plot(_lim, _lim, "k--", lw=0.8)
        _a2.set_xlabel("approved corrected mask (nuclei)")
        _a2.set_ylabel("automatic masks (nuclei)")
        _a2.set_title("automatic vs corrected")
    else:
        _a2.text(0.5, 0.5, "no approved corrections yet", ha="center", va="center", transform=_a2.transAxes)
        _a2.set_axis_off()
    _fig.tight_layout()
    mo.vstack([mo.md("## Counts"), _fig])
    return


@app.cell
def _(mo, nd, shown, ws):
    measure_icp8 = mo.ui.run_button(label="Measure ICP8 on the images with no (or out-of-date) ICP8 numbers")
    _wait = nd.not_ready(ws, "quantify", "icp8_signal", shown.name.tolist())
    mo.vstack([
        mo.md("## Nuclei, infected nuclei and ICP8 across the images\n\nThe lab's standard question: how "
              "many nuclei, how many infected (ICP8+), and how much ICP8 each image has and where "
              "(`quantify / icp8_signal`)."),
        measure_icp8,
        mo.callout(mo.md(_wait), kind="warn") if _wait else mo.md(""),
    ])  # fmt: skip
    return (measure_icp8,)


@app.cell
def _(ModuleManager, measure_icp8, mo, nd, pd, shown, ws):
    def _saved_icp8():
        _n, _ = nd.load_analysis(ws, "quantify", "icp8_signal")
        return _n

    if measure_icp8.value:
        _s = _saved_icp8()
        _done = set(_s[_s.state == "current"].image) if len(_s) else set()
        _todo = shown[shown.n_nuclei.notna() & ~shown.name.isin(_done)].sha256.tolist()
        with mo.status.spinner(title=f"Measuring ICP8 on {len(_todo)} image(s)..."):
            if _todo:
                ModuleManager(ws.root).run_analysis(ws, "quantify", "icp8_signal", _todo)
    icp8 = _saved_icp8()
    _cols = {
        "total": "ICP8 total",
        "mean": "ICP8 mean",
        "positive_area_fraction": "ICP8+ area",
        "fraction_in_nuclei": "ICP8 in nuclei",
        "fraction_in_icp8_pos_nuclei": "ICP8 in ICP8+ nuclei",
        "mean_icp8_pos_nuclei": "ICP8 mean, ICP8+ nuclei",
        "mean_icp8_neg_nuclei": "ICP8 mean, ICP8- nuclei",
    }
    summary = shown[["name", "batch", "n_nuclei", "n_icp8_pos", "pct_icp8_pos"]].rename(
        columns={"name": "image", "n_nuclei": "nuclei", "n_icp8_pos": "ICP8+", "pct_icp8_pos": "% ICP8+"}
    )
    if len(icp8):
        summary = summary.merge(
            icp8[["image", "state", *[c for c in _cols if c in icp8]]].rename(
                columns={**_cols, "state": "ICP8 numbers"}
            ),
            on="image",
            how="left",
        )
    mo.vstack([
        nd.table(mo, summary, ws=ws, label="One row per image"),
        mo.accordion({"What the ICP8 numbers mean": mo.ui.table(
            nd.explain(nd.dictionary(ws, "quantify", "icp8_signal", None, icp8), list(_cols)),
            selection=None, pagination=False)}),
        mo.download(summary.to_csv(index=False).encode(), filename="nuclei_vrc_icp8.csv", label="Download (CSV)"),
    ])  # fmt: skip
    return (summary,)


@app.cell
def _(mo, plt, summary):
    mo.stop("ICP8 total" not in summary or summary["ICP8 total"].isna().all(),
            mo.md("_No ICP8 numbers yet: press the button above._"))  # fmt: skip
    _fig, _axes = plt.subplots(1, 3, figsize=(12, 3.4))
    for _ax, _col in zip(_axes, ["% ICP8+", "ICP8 total", "ICP8 in ICP8+ nuclei"], strict=True):
        _groups = [(k, g[_col].dropna()) for k, g in summary.groupby("batch")]
        for _i, (_, _g) in enumerate(_groups):
            _ax.scatter([_i] * len(_g), _g, alpha=0.75)
            if len(_g):
                _ax.hlines(_g.median(), _i - 0.25, _i + 0.25, color="k")
        _ax.set_xticks(range(len(_groups)), [k for k, _ in _groups], rotation=30, ha="right")
        _ax.set_xlim(-0.6, len(_groups) - 0.4)
        _ax.set_title(_col + " (line: median)")
    _fig.tight_layout()
    _fig
    return


@app.cell
def _(mo, shown):
    _have = shown[shown.n_nuclei.notna()].name.tolist()
    map_image = mo.ui.dropdown(_have, value=_have[0] if _have else None, label="Image")
    tile = mo.ui.slider(16, 256, value=64, step=16, label="Tile (px)")
    mo.vstack([mo.md("### Where the ICP8 is: one image"), mo.hstack([map_image, tile], justify="start")])
    return map_image, tile


@app.cell
def _(map_image, method, mo, nd, ws):
    mo.stop(map_image.value is None)
    from recap import widgets

    map_ctx = nd.image_context(ws, map_image.value, method.value)
    nuc = nd.run_live(map_ctx, "quantify", "icp8_signal", {}, ws=ws).table
    view = mo.ui.anywidget(widgets.image_view(map_ctx, values=nuc.set_index("label")["mean"], cmap="magma"))
    mo.vstack([mo.md("Each nucleus coloured by its mean ICP8 (dark: low, bright: high). **Click a nucleus**: "
                     "its numbers appear below."), view])  # fmt: skip
    return map_ctx, nuc, view


@app.cell
def _(mo, nd, nuc, view):
    _lab = (view.value or {}).get("selected", 0)
    mo.md("_No nucleus selected._") if not _lab else mo.vstack([
        mo.md(f"**Nucleus {_lab}**"), nd.table(mo, nuc[nuc.label == _lab])])  # fmt: skip
    return


@app.cell
def _(map_ctx, mo, nd, plt, tile, ws):
    _map = nd.run_live(map_ctx, "quantify", "icp8_map", {"tile_px": tile.value}, ws=ws)
    _around = nd.run_live(map_ctx, "quantify", "icp8_around_infected", {}, ws=ws)
    _fig, (_a2, _a3) = plt.subplots(1, 2, figsize=(10, 3.8))
    _grid = _map.table.pivot(index="row", columns="col", values="mean")
    _im = _a2.imshow(_grid, cmap="magma")
    _fig.colorbar(_im, ax=_a2, fraction=0.046, label="mean ICP8 per tile")
    _a2.set_title(f"ICP8 map ({tile.value} px tiles)")
    _a2.set_axis_off()
    _t = _around.table
    if len(_t):
        _a3.plot(_t.distance_px, _t["mean"], marker="o", ms=3)
        _a3.set_xlabel("distance from the nearest ICP8+ nucleus (px; 0: inside)")
        _a3.set_ylabel("mean ICP8")
        _half = _around.numbers.get("half_falloff_px")
        _a3.set_title("fall-off" + (f": half by {_half:.0f} px" if _half else ""))
    else:
        _a3.text(0.5, 0.5, "no ICP8+ nucleus", ha="center", va="center", transform=_a3.transAxes)
    _fig.tight_layout()
    mo.vstack([mo.md("Where the ICP8 is (left) and how it falls off around infected nuclei (right)."), _fig])
    return


@app.cell
def _(ModuleManager, mo, nd, shown, ws):
    has_npc = "npc-neurons" in ModuleManager(ws.root).spec().modules
    add_npc = mo.ui.run_button(label="Add npc-neurons to this workspace")
    count_npc = mo.ui.run_button(label="Count NPCs and neurons on the images with no (or out-of-date) counts")
    _wait = nd.not_ready(ws, "npc-neurons", "npc_neurons", shown.name.tolist()) if has_npc else ""
    mo.vstack([
        mo.md("## NPCs and neurons, ICP8+ and ICP8-\n\nAn **NPC** is a nucleus that the marker channel "
              "(Vimentin) surrounds; every other nucleus is a **neuron**. ICP8+ / ICP8- comes from the "
              "counting method (`npc-neurons / npc_neurons`)."),
        count_npc if has_npc else add_npc,
        mo.callout(mo.md(_wait), kind="warn") if _wait else mo.md(""),
    ])  # fmt: skip
    return add_npc, count_npc, has_npc


@app.cell
def _(ModuleManager, add_npc, count_npc, has_npc, mo, nd, pd, shown, ws):
    if add_npc.value and not has_npc:
        ModuleManager(ws.root).add("builtin:npc-neurons")

    def _saved_npc():
        _n, _ = nd.load_analysis(ws, "npc-neurons", "npc_neurons")
        return _n

    if count_npc.value:
        _s = _saved_npc()
        _done = set(_s[_s.state == "current"].image) if len(_s) else set()
        _todo = [n for n in shown[shown.n_nuclei.notna()].name if n not in _done]
        with mo.status.spinner(title=f"Counting NPCs and neurons on {len(_todo)} image(s)..."):
            if _todo:
                ModuleManager(ws.root).run_analysis(ws, "npc-neurons", "npc_neurons", _todo)
    npc = _saved_npc()
    _cols = ["npc_icp8_pos", "npc_icp8_neg", "neuron_icp8_pos", "neuron_icp8_neg"]
    mo.stop(not len(npc) or not set(_cols) <= set(npc.columns),
            mo.md("_No NPC counts yet: add the module (if needed), then press the button above._"))  # fmt: skip
    npc = npc[npc.image.isin(shown.name)] if "image" in npc else npc
    npc_batch = npc.groupby("batch")[["nuclei", "npc", "neuron", *_cols]].sum().reset_index()

    def _pct(a, b):
        return (100 * a / b.where(b > 0)).round(1)

    npc_batch["% ICP8+ of NPCs"] = _pct(npc_batch.npc_icp8_pos, npc_batch.npc_icp8_pos + npc_batch.npc_icp8_neg)
    npc_batch["% ICP8+ of neurons"] = _pct(
        npc_batch.neuron_icp8_pos, npc_batch.neuron_icp8_pos + npc_batch.neuron_icp8_neg
    )
    npc_batch["% NPCs"] = _pct(npc_batch.npc, npc_batch.nuclei)
    _per_image = npc[["image", "batch", "state", "nuclei", "npc", "neuron", *_cols,
                      "pct_icp8_pos_of_npc", "pct_icp8_pos_of_neuron", "why"]]  # fmt: skip
    _npc_dict = nd.dictionary(ws, "npc-neurons", "npc_neurons", None, _per_image)
    mo.vstack([
        mo.md(f"**By batch** ({len(npc_batch)})"), nd.table(mo, npc_batch, ws=ws),
        mo.md(f"**By image** ({len(npc)})"), nd.table(mo, _per_image, _npc_dict, ws=ws),
        mo.accordion({"What these columns mean": mo.ui.table(
            nd.explain(_npc_dict, list(_per_image.columns)),
            selection=None, pagination=False)}),
        mo.hstack([
            mo.download(npc_batch.to_csv(index=False).encode(), filename="npc_neurons_by_batch.csv",
                        label="By batch (CSV)"),
            mo.download(_per_image.to_csv(index=False).encode(), filename="npc_neurons_by_image.csv",
                        label="By image (CSV)"),
        ], justify="start"),
    ])  # fmt: skip
    return (npc_batch,)


@app.cell
def _(mo, npc_batch, plt):
    _groups = [("npc_icp8_pos", "NPC ICP8+", "#d6604d"), ("npc_icp8_neg", "NPC ICP8-", "#f4a582"),
               ("neuron_icp8_pos", "neuron ICP8+", "#4393c3"),
               ("neuron_icp8_neg", "neuron ICP8-", "#92c5de")]  # fmt: skip
    _fig, (_a1, _a2) = plt.subplots(1, 2, figsize=(10, 3.8))
    _x = range(len(npc_batch))
    _bottom = [0] * len(npc_batch)
    for _col, _label, _c in _groups:
        _a1.bar(_x, npc_batch[_col], bottom=_bottom, label=_label, color=_c, edgecolor="white")
        _bottom = [b + v for b, v in zip(_bottom, npc_batch[_col], strict=True)]
    _a1.set_xticks(list(_x), npc_batch.batch, rotation=30, ha="right")
    _a1.set_ylabel("nuclei")
    _a1.set_title("NPCs and neurons, ICP8+ and ICP8-")
    _a1.legend(fontsize=8, frameon=False)
    _w = 0.38
    _a2.bar([i - _w / 2 for i in _x], npc_batch["% ICP8+ of NPCs"], _w, label="NPCs", color="#d6604d")
    _a2.bar([i + _w / 2 for i in _x], npc_batch["% ICP8+ of neurons"], _w, label="neurons", color="#4393c3")
    _a2.set_xticks(list(_x), npc_batch.batch, rotation=30, ha="right")
    _a2.set_ylabel("% ICP8+")
    _a2.set_ylim(0, 100)
    _a2.set_title("% infected (ICP8+) by cell type")
    _a2.legend(fontsize=8, frameon=False)
    _fig.tight_layout()
    _fig
    return


@app.cell
def _(mo, npc_batch, shown):
    _have = shown[shown.n_nuclei.notna()].name.tolist() if len(npc_batch) else []  # (once there are counts)
    npc_image = mo.ui.dropdown(_have, value=_have[0] if _have else None, label="Image")
    surround = mo.ui.slider(0.1, 1.0, value=0.5, step=0.05, label="NPC when the marker surrounds at least")
    mo.vstack([mo.md("### NPCs and neurons: one image"), mo.hstack([npc_image, surround], justify="start")])
    return npc_image, surround


@app.cell
def _(method, mo, nd, npc_image, surround, ws):
    mo.stop(npc_image.value is None)
    from recap import widgets as _widgets

    _ctx = nd.image_context(ws, npc_image.value, method.value)
    npc_cells = nd.run_live(_ctx, "npc-neurons", "npc_neurons", {"min_surround": surround.value}, ws=ws)
    _palette = {"NPC ICP8+": (255, 80, 40), "NPC ICP8-": (255, 220, 0), "neuron ICP8+": (255, 0, 255),
                "neuron ICP8-": (0, 255, 255)}  # fmt: skip
    _t = npc_cells.table
    _colours = {int(lb): _palette.get(g, (255, 255, 255)) for lb, g in zip(_t.label, _t.group, strict=True)}
    npc_view = mo.ui.anywidget(_widgets.image_view(
        _ctx, colours=_colours, outline_px=2,
        caption="NPC ICP8+ orange, NPC ICP8- yellow, neuron ICP8+ magenta, neuron ICP8- cyan; click one"))  # fmt: skip
    _n = npc_cells.numbers
    mo.vstack([
        mo.md(f"{_n['npc']} NPCs ({_n['npc_icp8_pos']} ICP8+, {_n['npc_icp8_neg']} ICP8-) and {_n['neuron']} neurons "
              f"({_n['neuron_icp8_pos']} ICP8+, {_n['neuron_icp8_neg']} ICP8-) with this setting (not saved: the "
              "counts above use the saved ones). **Click a nucleus**: its numbers appear below."),
        npc_view,
    ])  # fmt: skip
    return npc_cells, npc_view


@app.cell
def _(mo, nd, npc_cells, npc_view):
    _lab = (npc_view.value or {}).get("selected", 0)
    _t = npc_cells.table
    mo.md("_No nucleus selected._") if not _lab else nd.table(mo, _t[_t.label == _lab])
    return


@app.cell
def _(mo, nd, ws):
    saved = nd.saved_analyses(ws)
    kinds = sorted({f"{m} / {a}" for m, a in zip(saved.module, saved.analysis)}) if len(saved) else []
    which = mo.ui.dropdown(kinds, value=kinds[0] if kinds else None, label="Saved analysis")
    mo.vstack([
        mo.md("## Analyses\n\nResults saved by `recap modules run`, the Modules window, the assistant or the "
              "**measure** notebook (`recap notebook measure`)."),
        which if kinds else mo.md("_No analysis saved yet._ Run one, e.g. `recap modules run quantify spots`."),
    ])  # fmt: skip
    return (which,)


@app.cell
def _(batches, mo, nd, which, ws):
    mo.stop(which.value is None)
    _module, _analysis = [s.strip() for s in which.value.split("/")]
    numbers, rows = nd.load_analysis(ws, _module, _analysis)
    numbers = numbers[numbers.batch.isin(batches.value)]
    rows = rows[rows.batch.isin(batches.value)] if len(rows) else rows
    _dict = nd.dictionary(ws, _module, _analysis, rows if len(rows) else None, numbers)
    mo.vstack([
        mo.md(f"**Per image** ({len(numbers)})"), nd.table(mo, numbers, _dict, ws=ws),
        mo.accordion({"What these numbers mean": mo.ui.table(
            nd.explain(_dict[_dict.table == "numbers"]), selection=None, pagination=False)}),
        mo.md(f"**Per object** ({len(rows)} rows)"), nd.table(mo, rows, _dict, ws=ws, page_size=10),
        mo.accordion({"What these columns mean": mo.ui.table(
            nd.explain(_dict[_dict.table == "table"]), selection=None, pagination=False)}),
        mo.download(_dict.to_csv(index=False).encode(), filename=f"{_module}_{_analysis}_dictionary.csv",
                    label="Data dictionary (CSV)"),
    ])  # fmt: skip
    return numbers, rows


@app.cell
def _(mo, rows):
    mo.stop(rows is None or len(rows) == 0)
    num_cols = [c for c in rows.select_dtypes("number").columns if c not in ("label", "y", "x", "a_id")]
    column = mo.ui.dropdown(num_cols, value=num_cols[0] if num_cols else None, label="Plot column")
    group = mo.ui.dropdown(["batch", "image"], value="batch", label="Group by")
    mo.hstack([column, group], justify="start")
    return column, group


@app.cell
def _(column, group, mo, plt, rows):
    mo.stop(column.value is None)
    _fig, _ax = plt.subplots(figsize=(8, 3.6))
    _groups = [(k, g[column.value].dropna()) for k, g in rows.groupby(group.value)]
    _ax.boxplot([g for _, g in _groups], showfliers=False)
    for _i, (_, _g) in enumerate(_groups, start=1):
        _ax.scatter([_i] * len(_g), _g, s=6, alpha=0.4)
    _ax.set_xticks(range(1, len(_groups) + 1), [k for k, _ in _groups], rotation=30, ha="right")
    _ax.set_ylabel(column.value)
    _ax.set_title(f"{column.value} per object, by {group.value}")
    _fig.tight_layout()
    _fig
    return


@app.cell
def _(mo, numbers, rows, which):
    _name = which.value.replace(" / ", "_")
    mo.hstack([
        mo.download(numbers.to_csv(index=False).encode(), filename=f"{_name}_per_image.csv", label="Per image (CSV)"),
        mo.download(rows.to_csv(index=False).encode(), filename=f"{_name}_per_object.csv", label="Per object (CSV)"),
    ], justify="start")  # fmt: skip
    return


if __name__ == "__main__":
    app.run()
