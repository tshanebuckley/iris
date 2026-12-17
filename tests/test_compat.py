"""Results and modules from before 5.10, when the per-nucleus ICP8 call was named "infected" / "VRC+"."""

import numpy as np
import pandas as pd

from helpers import make_ws, run_cli
from recap import compat
from recap import notebook_data as nd
from recap.modules import api
from recap.modules.manager import image_context
from recap.workspace import Workspace


def test_old_names_are_read_under_the_new_ones():
    old = pd.DataFrame({"label": [1, 2], "infected": [True, False], "vrc_area_fraction": [0.4, 0.0]})
    assert list(compat.modern(old).columns) == ["label", "icp8_pos", "icp8_area_fraction"]
    both = pd.DataFrame({"infected": [1], "icp8_pos": [0]})
    assert list(compat.modern(both).columns) == ["infected", "icp8_pos"]  # (never two columns of one name)
    assert compat.modern_keys({"n_nuclei": 4, "n_infected": 1, "pct_vrc_pos": 25.0}) == {
        "n_nuclei": 4, "n_icp8_pos": 1, "pct_icp8_pos": 25.0}  # fmt: skip


def test_a_workspace_counted_before_5_10_reads_as_before(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = Workspace(synth_dir)
    before = {r["name"]: (r["n_nuclei"], r["n_icp8_pos"], r["state"]) for r in ws.status()}
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    # as an older recap wrote them: run logs, per-nucleus tables and summaries with the old names
    ws.engine.dispose()
    for p in [*synth_dir.rglob("run_log_*.yaml"), *synth_dir.rglob("*_nuclei.csv"), *synth_dir.rglob("*_summary_*.csv"),
              *synth_dir.rglob("all_nuclei_*.csv")]:  # fmt: skip
        text = p.read_text(encoding="utf-8")
        for new, was in (("n_icp8_pos", "n_infected"), ("n_icp8_neg", "n_uninfected"), ("pct_icp8_pos", "pct_infected"),
                         ("icp8_area_fraction", "vrc_area_fraction"), ("icp8_integrated", "vrc_integrated"),
                         ("icp8_pos", "infected")):  # fmt: skip
            text = text.replace(new, was)
        p.write_text(text, encoding="utf-8")
    # the database is rebuilt from the files: in a copy of the folder without it (on Windows the file
    # cannot be deleted here, the run above still holds it open)
    import shutil

    old = synth_dir.with_name(synth_dir.name + "_as_before")
    shutil.copytree(synth_dir, old, ignore=shutil.ignore_patterns("recap.db*", "user-settings"))
    ws = Workspace(old)
    ws.scan()
    assert {r["name"]: (r["n_nuclei"], r["n_icp8_pos"], r["state"]) for r in ws.status()} == before
    table = image_context(ws, sha).table
    assert "icp8_pos" in table.columns and "infected" not in table.columns and int(table.icp8_pos.sum()) == 1
    assert nd.images(ws).set_index("name").loc["img1.tif", "pct_icp8_pos"] == 25.0


def test_a_module_written_for_api_1_still_gets_and_gives_infected():
    t = pd.DataFrame({"label": [1, 2], "area": [10, 12], "icp8_pos": [True, False]})
    old = api.legacy_table(t, 1)
    assert list(old.columns) == ["label", "area", "icp8_pos", "infected"] and old.infected.tolist() == [True, False]
    assert api.legacy_table(t, 2) is t and api.legacy_table(None, 1) is None
    labels = np.zeros((8, 8), np.int32)
    labels[1:3, 1:3], labels[5:7, 5:7] = 1, 2
    res = api.make_result(labels, pd.DataFrame({"label": [1, 2], "area": [4, 4], "infected": [True, False]}),
                          np.zeros((2, 8, 8)))  # fmt: skip
    assert list(res.table.columns) == ["label", "area", "icp8_pos"]
    assert api.measure_objects(labels, np.zeros((2, 8, 8)), icp8_pos=[True, False]).icp8_pos.tolist() == [True, False]
    assert api.API_VERSION == 2 and api.OLDEST_API == 1
