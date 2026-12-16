"""Data dictionaries: every table an analysis or a counting run makes says what its columns mean."""

import csv
import json

import pandas as pd

from helpers import img, make_ws, run_cli, runs
from recap import dictionary as D
from recap import notebook_data as nd
from recap.modules.api import Col, Module
from recap.modules.manager import ModuleManager


def test_an_analysis_describes_its_columns_and_numbers():
    m = Module()

    @m.analysis(columns={"area_px": Col("area", "Area of the nucleus.", "px2"), "pct_*": ("share", "A share.", "%")},
                numbers={"n": "How many."})  # fmt: skip
    def sizes(ctx):
        return {}

    m.describe("sizes", columns={"extra": "Added later."})
    d = {(e["table"], e["column"]): e for e in m.analyses["sizes"].dictionary(
        ["label", "area_px", "pct_big", "extra", "mystery"], ["n", "nuclei"])}  # fmt: skip
    assert d[("table", "area_px")]["unit"] == "px2" and d[("table", "pct_big")]["label"] == "share"
    assert d[("table", "label")]["meaning"].startswith("The nucleus's number")  # (recap describes the common ones)
    assert d[("numbers", "n")]["meaning"] == "How many." and d[("numbers", "nuclei")]["unit"] == "count"
    assert d[("table", "extra")]["meaning"] == "Added later." and d[("table", "mystery")]["meaning"] == ""


def test_every_built_in_analysis_documents_everything_it_returns(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    mm = ModuleManager(synth_dir)
    mm.add("builtin:npc-neurons")
    ws = nd.find_workspace(str(synth_dir))
    one = [ws.status()[0]["sha256"]]
    undocumented = []
    for name, lm in mm.load_all().items():
        for a in lm.module.analyses:
            params = {"channel": "1"} if name == "npc-neurons" else ({"channel_b": "dapi"} if "coloc" in a else {})
            rec = mm.run_analysis(ws, name, a, one, params)[0]
            undocumented += [f"{name}/{a}: {e['table']} {e['column']}" for e in rec["dictionary"] if not e["meaning"]]
    assert undocumented == []
    # saved next to the table, for whoever opens the CSV
    folder = next(synth_dir.rglob("modules/quantify/*/vrc_per_nucleus.json")).parent
    rows = list(csv.DictReader(open(folder / "vrc_per_nucleus.dictionary.csv", encoding="utf-8")))
    table = pd.read_csv(folder / "vrc_per_nucleus.csv")
    assert [r["column"] for r in rows if r["table"] == "table"] == list(table.columns)
    assert next(r for r in rows if r["column"] == "compartment_area_px")["unit"] == "px2"
    assert json.loads((folder / "vrc_per_nucleus.json").read_text())["dictionary"][0]["table"] == "numbers"
    # in notebooks: the loaded tables' own columns (image, batch, state, ... too)
    numbers, rows_ = nd.load_analysis(ws, "quantify", "vrc_per_nucleus")
    d = nd.dictionary(ws, "quantify", "vrc_per_nucleus", rows_, numbers)
    assert set(d.column) >= {"image", "batch", "state", "cell_id", "pattern"} and (d.meaning != "").all()
    assert list(nd.explain(d[d.table == "table"], ["pattern", "cell_id"]).column) == ["pattern", "cell_id"]


def test_a_counting_run_writes_the_dictionary_of_its_tables(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    run = runs(synth_dir)[-1]
    rows = list(csv.DictReader(open(next(run.glob("data_dictionary_*.csv")), encoding="utf-8")))
    described = {(r["table"], r["column"]) for r in rows if r["meaning"]}
    nuclei = pd.read_csv(next(run.glob("all_nuclei_*.csv")))
    summary = pd.read_csv(next(run.glob("image_summary_*.csv")))
    assert [c for c in nuclei.columns if ("nuclei", c) not in described] == []
    assert [c for c in summary.columns if ("image_summary", c) not in described] == []
    assert D.tips(D.rows("nuclei", D.NUCLEI))["area"] == "area [px2]: Area of the nucleus."
    assert set(nd.IMAGES_COLUMNS) >= set(nd.images(nd.find_workspace(str(synth_dir))).columns) - {"sha256"}
    assert img(synth_dir, "img1.tif").is_file()
