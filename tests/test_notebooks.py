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
    # outlines are easy to see by default: as thick as the image is large (a figure is about 700 px wide)
    assert nd.outline_width((200, 300)) == 1 and nd.outline_width((3, 2048, 2048)) == 7
    assert nd.outline_width((512, 512)) == 2 and nd.outline_width((20000, 20000)) == 25
    big = np.zeros((1000, 1000), np.int32)
    big[200:500, 200:500] = 1
    big[500:800, 500:800] = 2
    thin, easy = nd.outlines(big, 1), nd.outlines(big)
    assert thin.sum() == 2 * (4 * 300 - 4) and easy.sum() > 3.5 * thin.sum()  # (4 px at this size)
    assert not easy[big == 0].any() and easy[203, 350] and not easy[205, 350] and not thin[201, 350]
    small = np.zeros((2048, 2048), np.int32)  # (small nuclei in a large image: not mostly outline)
    small[100:120, 100:120] = 1
    assert nd.outline_width(small.shape, labels=small) == 4 and not nd.outlines(small)[110, 110]
    assert (nd.outlines(big, 4) == easy).all() and not nd.outlines(np.zeros((50, 50), int)).any()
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


@pytest.mark.parametrize(("module", "analysis"), [("quantify", "spots"), ("hsv1-nuclei", "infection_summary")])
def test_every_analysis_has_a_notebook_of_its_own(ws, module, analysis, monkeypatch):
    """An analysis opens as a marimo notebook (recap has no analysis window): recap's template with the
    module and the analysis written in, made in the workspace's notebooks/ folder. It runs the analysis
    on an image with its parameters as controls, and shows what is saved for every image."""
    monkeypatch.setenv("MPLBACKEND", "Agg")
    path = notebook.prepare_analysis(ws.root, module, analysis)
    assert path == ws.root / "notebooks" / f"{module}-{analysis}.py"
    text = path.read_text(encoding="utf-8")
    assert (
        f"MODULE, ANALYSIS = {module!r}, {analysis!r}" in text and f'app_title="recap: {module} / {analysis}"' in text
    )
    assert notebook.available(ws.root)[path.stem] == f"the analysis {module} / {analysis}"
    monkeypatch.setattr(sys, "argv", [path.name, "--workspace", str(ws.root)])
    spec = importlib.util.spec_from_file_location("nb_" + path.stem.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _, defs = mod.app.run()  # (a cell that fails raises here)
    assert defs["ws"].root == ws.root and defs["result"].numbers and defs["error"] is None
    assert defs["chosen"]["module"] == module and defs["image"].value in set(defs["ready"].name)
    # the one notebook of the analysis, for every image; as recap made it, it is kept for reference
    original = ws.root / "notebooks" / ".original" / path.name
    assert original.read_text(encoding="utf-8") == text and notebook.prepare_analysis(ws.root, module, analysis) == path
    # untouched, it follows a newer recap (the one before goes to .kept/)
    older = text.replace("# recap notebook", "# recap notebook (older)", 1)
    path.write_text(older, encoding="utf-8")
    original.write_text(older, encoding="utf-8")
    assert notebook.prepare_analysis(ws.root, module, analysis).read_text(encoding="utf-8") == text
    kept = list((ws.root / "notebooks" / ".kept").glob(f"{path.stem}.*.py"))
    assert len(kept) == 1 and original.read_text(encoding="utf-8") == text
    # changed by a person or an assistant, it is the workspace's own: never replaced, the original stays beside it
    original.write_text(older, encoding="utf-8")
    path.write_text(older + "\n# mine\n", encoding="utf-8")
    again = notebook.prepare_analysis(ws.root, module, analysis)
    assert "# mine" in again.read_text(encoding="utf-8") and original.read_text(encoding="utf-8") == older
    assert len(list((ws.root / "notebooks" / ".kept").glob(f"{path.stem}.*.py"))) == 1
    with pytest.raises(RecapError, match="not a notebook name"):
        notebook.prepare_analysis(ws.root, "bad name", "x")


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
        # A notebook made after the server started (an analysis opened for the first time, one an
        # assistant wrote): that server answers "File not found" for it, which showed as an empty
        # window. recap starts a server that has it; the one before stays for its open windows.
        first = notebook._OPEN[(str(ws.root.resolve()), "*", False)][0]
        name = notebook.prepare_analysis(ws.root, "hsv1-nuclei", "infection_summary").stem
        later = notebook.serve(ws.root, name)
        assert later.split("&file=")[0] != url.split("&file=")[0] and later.endswith(f"&file={name}.py")
        assert urllib.request.urlopen(later, timeout=20).status == 200
        assert first.poll() is None and urllib.request.urlopen(url, timeout=20).status == 200
        assert notebook._EARLIER == [first] and len(notebook._OPEN) == 1
        assert notebook.serve(ws.root, name) == later and notebook.serve(ws.root, "measure").startswith(
            later.split("&file=")[0]
        )  # (and that one is reused from then on)
    finally:
        notebook.stop_all()
    assert notebook._OPEN == {} and notebook._EARLIER == [] and notebook._SERVES == {}
    assert first.wait(timeout=20) is not None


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


def test_notebooks_explain_their_columns_and_assistants_get_the_dictionary(synth_dir):
    """Tables in notebooks carry what each column means (header tooltips); the same dictionary is a
    tool for Claude and the other assistants, and marimo's own AI panel is told where it is."""
    import marimo as mo
    import pandas as pd

    from helpers import make_ws, run_cli
    from recap import notebook
    from recap import notebook_data as nd
    from recap.ai import tools
    from recap.mcp_server import CHANGING, TOOLS
    from recap.workspace import Workspace

    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = Workspace(synth_dir)
    imgs = nd.images(ws)
    tips = nd.tooltips(imgs, ws=ws)
    assert "ICP8+" in tips["n_icp8_pos"] and "state" in tips and "sha256" not in tips
    nuclei = pd.DataFrame({"label": [1], "stage": ["mid"], "icp8_mean": [3.0], "mine": [1]})
    tips = nd.tooltips(nuclei, {"mine": "A column of my own."})
    assert "active replication" in tips["stage"] and tips["mine"] == "A column of my own." and "icp8_mean" in tips
    assert type(nd.table(mo, nuclei)).__name__ == "table" and type(nd.table(mo, [{"a": 1}])).__name__ == "table"
    # the assistants' tool: every table, or the ones asked for
    assert "data_dictionary" in TOOLS and "data_dictionary" not in CHANGING

    class Ctx:
        deps = type("D", (), {"ws": ws})()

    rows = tools.data_dictionary(Ctx())
    assert {"nuclei", "image_summary", "images"} <= {r["table"] for r in rows}
    stage = next(r for r in tools.data_dictionary(Ctx(), "nuclei") if r["column"] == "stage")
    assert "early" in stage["meaning"] and len(tools.data_dictionary(Ctx(), "image_summary")) < len(rows)
    # marimo's own AI panel: rules in the workspace's .marimo.toml, written once and never over a person's file
    f = notebook.marimo_config(synth_dir)
    assert f == synth_dir / ".marimo.toml" and "nd.counting_dictionary()" in f.read_text(encoding="utf-8")
    import tomllib

    assert "rules" in tomllib.loads(f.read_text(encoding="utf-8"))["ai"]
    f.write_text("# mine\n", encoding="utf-8")
    assert notebook.marimo_config(synth_dir) is None and f.read_text(encoding="utf-8") == "# mine\n"
    # recap's own notebooks are replaced when recap's version of them changes (the old one is kept)
    dest = notebook.prepare(synth_dir, "analysis")
    assert dest.read_text(encoding="utf-8").startswith("# recap notebook") and "nd.table(" in dest.read_text("utf-8")
    dest.write_text("# recap notebook 5.0 (older)\nimport marimo\n", encoding="utf-8")
    assert "nd.table(" in notebook.prepare(synth_dir, "analysis").read_text("utf-8")
    assert len(list((synth_dir / "notebooks" / ".kept").glob("analysis.*.py"))) == 1
    mine = notebook.prepare(synth_dir, "my-own")
    mine.write_text("# mine\n", encoding="utf-8")
    assert notebook.prepare(synth_dir, "my-own").read_text("utf-8") == "# mine\n"  # (a person's notebook: never)
    argv = notebook.command(dest, synth_dir, edit=True)
    assert "--watch" in argv  # (what an assistant saves is shown at once)


def test_a_module_ships_the_notebook_of_its_analysis(synth_dir, monkeypatch):
    """A module that has notebooks/<analysis>.py says what its analysis shows: that file becomes the
    workspace's notebook of the analysis (else recap's template is used)."""
    from types import SimpleNamespace

    from recap import notebook

    root = make_ws(synth_dir)
    folder = synth_dir / "a-module"
    (folder / "notebooks").mkdir(parents=True)
    (folder / "notebooks" / "largest.py").write_text("import marimo\n\napp = marimo.App()\n", encoding="utf-8")
    from recap.modules import manager

    monkeypatch.setattr(manager.ModuleManager, "sync", lambda self: [SimpleNamespace(name="mine", folder=folder)])
    assert notebook.module_notebook(root, "mine", "largest") == folder / "notebooks" / "largest.py"
    assert notebook.module_notebook(root, "mine", "other") is None
    path = notebook.prepare_analysis(root, "mine", "largest")
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# recap notebook: the analysis mine / largest; from the module\nimport marimo")
    assert (root / "notebooks" / ".original" / "mine-largest.py").read_text(encoding="utf-8") == text
    assert notebook.available(root)["mine-largest"] == "the analysis mine / largest"
    other = notebook.prepare_analysis(root, "mine", "other")  # (no notebook of its own: recap's template)
    assert "MODULE, ANALYSIS = 'mine', 'other'" in other.read_text(encoding="utf-8")
