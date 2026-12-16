"""recap's marimo notebooks: what they read (recap.notebook_data), how they are opened
(recap.notebook, `recap notebook`), and the notebooks themselves, run from top to bottom."""

import importlib.util
import sys

import numpy as np
import pandas as pd
import pytest

from helpers import img, make_ws, run_cli
from recap import notebook
from recap import notebook_data as nd
from recap.errors import RecapError

pytest.importorskip("marimo")


@pytest.fixture
def ws(synth_dir):
    from recap.workspace import Workspace

    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    for analysis, extra in (("localization", ["--param", "channel=icp8"]), ("spots", ["--param", "channel=dapi"])):
        assert run_cli("modules", "run", "quantify", analysis, "-w", synth_dir, *extra).exit_code == 0
    return Workspace(synth_dir)


def test_notebook_data_reads_the_workspace(ws):
    imgs = nd.images(ws)
    assert len(imgs) == 6 and set(imgs.pct_icp8_pos.dropna()) == {25.0}  # (1 of 4 nuclei infected)
    saved = nd.saved_analyses(ws)
    assert set(zip(saved.module, saved.analysis)) == {("quantify", "localization"), ("quantify", "spots")}
    numbers, table = nd.load_analysis(ws, "quantify", "localization")
    assert len(numbers) == 6 and (numbers.cells == 4).all() and '"channel": "icp8"' in numbers.params.iloc[0]
    assert len(table) == 24 and list(table.columns[:3]) == ["image", "batch", "source"]
    assert nd.load_analysis(ws, "quantify", "spots", source="corrected")[0].empty
    offered = {(a["module"], a["analysis"]): a for a in nd.analyses(ws)}
    fields = {f["name"]: f for f in offered[("quantify", "colocalization")]["params"]}
    assert fields["thresholds"]["choices"] == ["costes", "otsu", "none"] and fields["cell_channel"]["optional"]
    assert fields["randomizations"]["type"] == "integer" and fields["randomizations"]["maximum"] == 1000


def test_one_image_live_and_overlays(ws):
    ctx = nd.image_context(ws, "img1.tif")
    out = nd.run_live(ctx, "quantify", "localization", {"channel": "icp8", "cell_channel": ""}, ws=ws)
    assert out.numbers["cells"] == 4 and len(out.table) == 4
    rgb = nd.composite(ctx)
    assert rgb.shape == (*ctx.channels.shape[1:], 3) and 0 <= rgb.min() and rgb.max() <= 1
    assert nd.outlines(ctx.require_labels()).any()
    lay = nd.overlay(ctx, "object_colocalization", {"channel_a": "icp8", "channel_b": "dapi", "objects": "otsu"})
    assert [n for n, _ in lay["masks"]] == ["nuclei", "cell", "objects A", "objects B"]
    assert nd.overlay(ctx, "spots", {"channel": "dapi"})["points"] is not None
    with pytest.raises(RecapError, match="no image"):
        nd.image_context(ws, "nope.tif")
    with pytest.raises(RecapError, match="no analysis"):
        nd.run_live(ctx, "quantify", "nothing", ws=ws)


@pytest.mark.parametrize("name", ["analysis", "measure", "starter"])
def test_each_notebook_runs_top_to_bottom(ws, name, monkeypatch):
    monkeypatch.setenv("MPLBACKEND", "Agg")
    monkeypatch.setattr(sys, "argv", [name, "--workspace", str(ws.root)])
    spec = importlib.util.spec_from_file_location(f"nb_{name}", notebook.template(name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _, defs = mod.app.run()  # (a cell that fails raises here)
    assert defs["ws"].root == ws.root
    if name == "analysis":
        assert len(defs["numbers"]) == 6 and len(defs["rows"]) > 0
    if name == "measure":
        assert defs["result"].numbers and defs["error"] is None


def test_opening_notebooks(ws, monkeypatch):
    root = ws.root
    assert set(notebook.available(root)) == {"analysis", "measure"}
    p = notebook.prepare(root, "analysis")
    assert p == root / "notebooks" / "analysis.py" and p.read_text(encoding="utf-8") == notebook.template(
        "analysis"
    ).read_text(encoding="utf-8")
    p.write_text(p.read_text(encoding="utf-8") + "\n# mine\n", encoding="utf-8")
    assert "# mine" in notebook.prepare(root, "analysis").read_text(encoding="utf-8")  # (yours is kept)
    notebook.prepare(root, "analysis", reset=True)
    assert "# mine" not in p.read_text(encoding="utf-8") and len(list((p.parent / ".kept").glob("analysis.*.py"))) == 1
    mine = notebook.prepare(root, "my-analysis")
    assert "My analysis" in mine.read_text(encoding="utf-8") and "my-analysis" in notebook.available(root)
    for bad in ("../x", "a.b", "-x", ""):
        with pytest.raises(RecapError, match="not a notebook name"):
            notebook.prepare(root, bad)
    argv = notebook.command(mine, root, edit=True, mcp=True, port=2719, browser=False)
    assert argv[2:4] == ["marimo", "edit"] and "--mcp" in argv and argv[-2:] == ["--workspace", str(root)]
    with pytest.raises(RecapError, match="--edit"):
        notebook.command(mine, root, mcp=True)
    started = []
    monkeypatch.setattr(notebook.subprocess, "Popen", lambda argv, cwd: started.append(argv) or type("P", (), {
        "wait": lambda self: 0})())  # fmt: skip
    res = run_cli("notebook", "measure", "-w", root, "--no-browser")
    assert res.exit_code == 0 and started[-1][3] == "run" and "--headless" in started[-1]
    listing = run_cli("notebook", "-w", root)
    assert "measure" in listing.output and "my-analysis" in listing.output


def test_quantify_runs_on_raw_arrays_from_a_notebook(ws):
    from recap import quantify as q

    ctx = nd.image_context(ws, img(ws.root, "img2.tif").name)
    t = q.pixel_colocalization(ctx.channel("dapi"), ctx.channel("icp8"), ctx.require_labels())
    assert len(t) == 4 and np.isfinite(t.pearson).all()


def test_the_app_reuses_one_notebook_server(ws, monkeypatch):
    import urllib.request

    try:
        url = notebook.serve(ws.root, "analysis")
        assert notebook.serve(ws.root, "measure").split("&file=")[0] == url.split("&file=")[0]  # (one server)
        assert "access_token=" in url and url.endswith("&file=analysis.py") and len(notebook._OPEN) == 1
        assert urllib.request.urlopen(url, timeout=20).status == 200
        assert notebook.serve(ws.root).endswith(url.split("&file=")[0].split("/?")[1])  # (the list of notebooks)
        shown = []
        monkeypatch.setattr(notebook, "app_window_command", lambda u: None)
        monkeypatch.setattr("webbrowser.open", lambda u: shown.append(u))
        notebook.show(url)
        assert shown == [url]
    finally:
        notebook.stop_all()
    assert notebook._OPEN == {}


def test_image_widget_links_a_click_to_the_nucleus(ws):
    from recap import quantify as q
    from recap import widgets

    ctx = nd.image_context(ws, "img1.tif")
    labels = ctx.require_labels()
    per = q.signal_per_nucleus(ctx.channel("icp8"), labels, q.vrc_status(labels, ctx.table))
    view = widgets.image_view(ctx, values=per.set_index("label")["mean"], points=pd.DataFrame({"x": [5], "y": [6]}))
    assert view.image.startswith("data:image/png") and view.shape == list(labels.shape)
    assert view.points == [[5.0, 6.0, "red"]]
    ys, xs = np.nonzero(labels == 2)
    view.click = [int(xs[0]), int(ys[0])]
    assert view.selected == 2 and view.selected_value == pytest.approx(per.set_index("label").loc[2, "mean"])
    view.click = [0, 0]
    assert view.selected == 0 and view.caption == ""
    plain = widgets.image_view(ctx)  # (ICP8+ / ICP8- colours)
    assert "ICP8+ magenta" in plain.caption


def test_an_ai_written_notebook_is_checked_before_it_is_saved(ws):
    from recap import notebook_authoring as na

    good = notebook.template("starter").read_text(encoding="utf-8")
    out = na.write(ws.root, "icp8-by-batch", good)
    assert out["passed"] and out["saved"].endswith("icp8-by-batch.py") and out["kept_previous"] is None
    assert "icp8-by-batch" in {n["name"] for n in na.list_notebooks(ws.root)}
    broken = good.replace("    _lab = (view.value", "    imgs = 0\n    _lab = (view.value")  # (2 cells: imgs)
    out = na.write(ws.root, "icp8-by-batch", broken)
    assert not out["passed"] and out["saved"] is None and "marimo check" in out["output"]
    assert na.read(ws.root, "icp8-by-batch") == good  # (the saved one is untouched)
    fails = good.replace('ctx.channel("icp8")', 'ctx.channel("nothing")')
    out = na.write(ws.root, "icp8-by-batch", fails)
    assert not out["passed"] and "running it" in out["output"] and "nothing" in out["output"]
    better = good.replace("My analysis", "ICP8 by batch")
    out = na.write(ws.root, "icp8-by-batch", better)
    assert out["passed"] and out["kept_previous"] and "ICP8 by batch" in na.read(ws.root, "icp8-by-batch")
    with pytest.raises(RecapError, match="not a marimo notebook"):
        na.write(ws.root, "x", "print(1)")
    with pytest.raises(RecapError, match="not a notebook name"):
        na.write(ws.root, "../x", good)
    assert set(notebook.available(ws.root)) == {"analysis", "measure", "icp8-by-batch"}  # (no drafts, no kept)
