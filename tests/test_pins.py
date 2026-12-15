"""Pins: every run and every saved analysis records exactly what made it (modules, the modules they
need, the counting it used, the analyses it used), and recap says when a saved result no longer
matches what the workspace would make now."""

import json

import yaml

from helpers import img, make_ws, run_cli, runs
from recap import notebook_data as nd
from recap.errors import RecapError
from recap.modules.manager import ModuleManager
from recap.modules.spec import LOCK

NEEDER = """
from recap.modules.api import Module

MODULE = Module()


@MODULE.analysis(description="Uses the spots", needs=["vrc", "analysis:quantify/spots"])
def doubled(ctx):
    return {"ok": 1}
"""


def _module(root, name, requires="{}"):
    d = root / "modules" / name
    d.mkdir(parents=True)
    (d / "recap-module.yaml").write_text(
        f"name: {name}\nversion: 1.0.0\ntitle: {name}\napi: 1\nentry: module.py\nrequires: {requires}\n",
        encoding="utf-8",
    )
    (d / "module.py").write_text(NEEDER, encoding="utf-8")


def test_the_lock_pins_what_each_module_needs(synth_dir):
    import pytest

    make_ws(synth_dir)
    mm = ModuleManager(synth_dir)
    _module(synth_dir, "needer", "{npc-neurons: '>=1.0'}")
    mm.add("modules/needer")
    lk = mm.lock_file()
    npc = lk.modules["npc-neurons"]
    assert lk.modules["needer"].pins == {"npc-neurons": f"{npc.version} {npc.hash}"}
    assert lk.modules["quantify"].pins == {}
    mm.check_current()
    lock = yaml.safe_load((synth_dir / LOCK).read_text(encoding="utf-8"))  # someone edits the lock
    lock["modules"]["needer"]["pins"]["npc-neurons"] = "0.9.0 sha256:old"
    (synth_dir / LOCK).write_text(yaml.safe_dump(lock), encoding="utf-8")
    with pytest.raises(RecapError, match="locked with npc-neurons 0.9.0.*pin them again"):
        mm.check_current()
    mm.lock()  # pins them again
    mm.check_current()


def test_runs_and_analyses_record_what_made_them_and_say_when_they_are_out_of_date(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = nd.find_workspace(str(synth_dir))
    log = yaml.safe_load(next(runs(synth_dir)[-1].glob("run_log_*.yaml")).read_text(encoding="utf-8"))
    pins = log["run"]["pins"]
    assert pins["module"] == "hsv1-nuclei" and pins["modules"]["hsv1-nuclei"]["version"]
    assert pins["modules"]["quantify"]["hash"].startswith("sha256:")
    run_id = ws.image(ws.status()[0]["sha256"])["results"][-1]["run_id"]
    assert ws.run_pins(run_id) == pins  # (in the database too)

    one = img(synth_dir, "img1.tif")
    assert run_cli("modules", "run", "quantify", "icp8_signal", one, "-w", synth_dir).exit_code == 0
    rec_path = next(synth_dir.rglob("modules/quantify/*/icp8_signal.json"))
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    p = rec["pins"]
    assert p["module"]["version"] == ModuleManager(synth_dir).lock_file().modules["quantify"].version
    assert p["counting"]["kind"] == "run" and p["counting"]["method"] == "hsv1-nuclei"
    assert p["counting"]["module"] == pins["modules"]["hsv1-nuclei"] and rec["sha256"]
    mm = ModuleManager(synth_dir)
    assert [r["state"] for r in mm.saved_results(ws, "quantify", "icp8_signal")] == ["current"]

    assert run_cli("run", synth_dir).exit_code == 0  # counted again: the saved result is out of date
    res = mm.saved_results(ws, "quantify", "icp8_signal")
    assert res[0]["state"] == "out of date" and "counted again" in res[0]["why"]
    out = run_cli("modules", "results", "quantify", "-w", synth_dir).output
    assert "out of date (the image was counted again" in out and "1 out of date" in out
    numbers, _ = nd.load_analysis(ws, "quantify", "icp8_signal")
    assert list(numbers.state) == ["out of date"]
    out = run_cli("modules", "run", "quantify", "icp8_signal", "--out-of-date", "-w", synth_dir).output
    assert out.count("[hsv1-nuclei run") == 6  # (img1's was out of date, the others missing)
    assert {r["state"] for r in mm.saved_results(ws, "quantify", "icp8_signal")} == {"current"}
    out = run_cli("modules", "run", "quantify", "icp8_signal", "--out-of-date", "-w", synth_dir).output
    assert "nothing to run" in out

    rec = json.loads(rec_path.read_text(encoding="utf-8"))  # a result made by another version of the module
    rec["pins"]["module"]["version"] = "0.1.0"
    rec_path.write_text(json.dumps(rec), encoding="utf-8")
    assert "the module changed (0.1.0 ->" in mm.saved_state(ws, rec_path)[0]
    del rec["pins"]
    rec_path.write_text(json.dumps(rec), encoding="utf-8")
    assert "saved before recap recorded" in mm.saved_state(ws, rec_path)[0]


def test_an_analysis_that_uses_another_is_out_of_date_when_that_one_is_saved_again(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    _module(synth_dir, "needer")
    mm = ModuleManager(synth_dir)
    mm.add("modules/needer")
    ws = nd.find_workspace(str(synth_dir))
    one = [ws.status()[0]["sha256"]]
    mm.run_analysis(ws, "quantify", "spots", one)
    mm.run_analysis(ws, "needer", "doubled", one)
    rec = json.loads(next(synth_dir.rglob("modules/needer/*/doubled.json")).read_text(encoding="utf-8"))
    assert list(rec["pins"]["inputs"]) == ["quantify/spots"] and rec["pins"]["inputs"]["quantify/spots"]["record"]
    assert [r["state"] for r in mm.saved_results(ws, "needer")] == ["current"]
    mm.run_analysis(ws, "quantify", "spots", one, {"k": 3})  # the spots it used are saved again
    why = mm.saved_results(ws, "needer")[0]["why"]
    assert "quantify / spots, which it uses, was saved again" in why
    assert mm.readiness(ws, "needer", "doubled", one)[0].ready  # (still runs: its input is current)
    assert run_cli("run", synth_dir).exit_code == 0  # now the spots are out of date: needer says so
    c = mm.readiness(ws, "needer", "doubled", one)[0]
    assert c.ready and c.fix == "analysis:quantify/spots" and "which it uses, is out of date" in c.warnings[-1]


def test_only_a_major_version_changes_results():
    from recap.modules.pins import code_change

    a = {"version": "1.2.0", "hash": "sha256:a"}
    assert code_change(a, {"version": "1.2.3", "hash": "sha256:b"}) is None  # a patch: results stand
    assert code_change(a, {"version": "1.3.0", "hash": "sha256:b"}) is None  # a minor one too
    assert code_change({"version": "1.3.0"} | {"hash": "x"}, {"version": "1.2.0", "hash": "y"}) is None
    assert code_change(a, {"version": "2.0.0", "hash": "sha256:b"}) == "1.2.0 -> 2.0.0"
    assert code_change(a, {"version": "1.2.0", "hash": "sha256:b"}) == "its files changed"  # (no new version)
    assert code_change(a, dict(a)) is None


def test_counts_are_out_of_date_when_the_counting_module_changed(synth_dir):
    from sqlmodel import Session, select

    from recap.db import RunRow

    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = nd.find_workspace(str(synth_dir))
    assert {r["state"] for r in ws.status()} == {"up to date"}
    now = ModuleManager(synth_dir).lock_file().modules["hsv1-nuclei"].version

    def counted_with(version: str) -> None:  # (as if an earlier hsv1-nuclei had counted them)
        with Session(ws.engine) as s:
            for row in s.exec(select(RunRow)).all():
                pins = dict(row.pins)
                pins["modules"] = {**pins["modules"], "hsv1-nuclei": {**pins["modules"]["hsv1-nuclei"],
                                                                      "version": version}}  # fmt: skip
                row.pins = pins
                s.add(row)
            s.commit()

    major, minor, _ = (int(x) for x in now.split("."))
    counted_with(f"{major}.{minor}.9")  # a patch apart: the counts stand
    assert {r["state"] for r in ws.status()} == {"up to date"}
    counted_with(f"{major}.{minor + 1}.0")  # a minor apart: they stand too
    assert {r["state"] for r in ws.status()} == {"up to date"}
    counted_with(f"{major + 1}.0.0")  # a major apart: out of date
    rows = ws.status()
    assert {r["state"] for r in rows} == {"out of date"}
    assert "the counting module changed since it was run" in rows[0]["why"] and len(ws.out_of_date()) == 6
    res = run_cli("run", synth_dir, "--out-of-date")
    assert res.exit_code == 0
    assert {r["state"] for r in ws.status()} == {"up to date"}
