"""Tests that need neither Fiji nor StarDist. Run from the project folder:  pytest   (or: pixi run test)"""

import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

import iris
from helpers import BASE, img, run_cli, runs, summary  # noqa: F401


# ----------------------------------------------------------------- command line entry points
def test_version_option():
    res = run_cli("--version")
    assert res.exit_code == 0 and res.output.strip() == f"IRIS {iris.__version__}"


@pytest.mark.skipif(shutil.which("iris") is None, reason="IRIS not installed (pip install -e .)")
def test_installed_command():
    out = subprocess.run(["iris", "--version"], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == f"IRIS {iris.__version__}"


def test_compare_two_runs(write_config, synth_dir):
    run_cli("run", write_config(BASE))
    run_cli("run", write_config(BASE + "filters: {min_circularity: 0.8}\n"))
    ra, rb = runs(synth_dir)  # (each image's outputs are those of its latest run: copy a run's before rerunning)
    res = run_cli("run", synth_dir, "--settings", write_config(BASE + "output: {directory: all}\n", "all.yaml"))
    assert res.exit_code == 0
    comp = synth_dir / "processed" / "comparisons" / "all"
    res = run_cli("compare", comp, rb, "--names", "all", "strict", "--out", synth_dir / "cmp")
    assert res.exit_code == 0
    df = pd.read_csv(synth_dir / "cmp" / "comparison.csv").iloc[0]
    assert (df.all_nuclei, df.strict_nuclei, df.matched, df.only_all, df.only_strict) == (4, 3, 3, 1, 0)
    assert (synth_dir / "cmp" / "img1_compare.png").exists()


def test_comparison_run_with_another_settings_file(synth_dir, tmp_path_factory):
    from helpers import make_ws
    from iris.workspace import Workspace

    make_ws(synth_dir)
    assert run_cli("run", synth_dir, "-i", synth_dir / "data" / "img1.tif").exit_code == 0  # moved into raw/ first
    one = img(synth_dir, "img1.tif")
    assert one == synth_dir / "raw" / "unbatched" / "img1.tif"
    other = tmp_path_factory.mktemp("other") / "strict.yaml"
    other.write_text("input: {}\nnormalization: {vrc_range: [150, 3000]}\nfilters: {min_area: 100000}\n"
                     "output: {directory: strict}\n", encoding="utf-8")  # fmt: skip
    res = run_cli("run", synth_dir, "-i", one, "--settings", other)
    assert res.exit_code == 0
    comp = synth_dir / "processed" / "comparisons" / "strict"  # its own flat folder
    assert summary(comp).n_nuclei.tolist() == [0] and (comp / "img1_labels.tif").is_file()
    ws = Workspace(synth_dir)
    ws.scan()  # (also finds the comparison run's log in the folder: still not the image's result)
    row = next(r for r in ws.status() if r["name"] == "img1.tif")
    assert row["n_nuclei"] == 4 and row["state"] == "up to date"
    res = run_cli("run", other)
    assert res.exit_code == 1 and "iris init FOLDER --from" in res.output
    res = run_cli("settings", "show", synth_dir / "raw" / "unbatched" / "never_here.tif")
    assert res.exit_code == 1 and "not an image IRIS has moved" in res.output
    assert run_cli("settings", "show", synth_dir / "data" / "img1.tif").exit_code == 0  # an old path: followed


def test_logging_start_up_message_level_and_log_file(tmp_path, monkeypatch, capsys):
    """The terminal gets structured start-up details; nothing is exported without an OTLP server."""
    import logging

    from iris import logs

    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    info = logs.startup_info("run")
    assert info["telemetry"] == "local only" and info["command"] == "run"
    assert logs.otlp_endpoint({"OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": "http://lab-server:4318/v1/logs"})
    assert logs._level(None, "gui") == logging.INFO and logs._level(None, "status") == logging.WARNING
    with pytest.raises(ValueError, match="log level"):
        logs._level("loud", None)
    res = run_cli("--log-level", "INFO", "template", tmp_path / "t.yaml")
    assert res.exit_code == 0 and "iris" in res.output and "starting" in res.output
    assert "telemetry='local only'" in res.output
    res = run_cli("--log-level", "WARNING", "template", tmp_path / "t2.yaml")
    assert "starting" not in res.output
    with logs.span("nothing to time {x}", x=1):  # no server: a no-op
        pass


def test_a_file_called_iris_in_the_folder_iris_is_started_in_is_not_run_in_its_place(tmp_path, monkeypatch):
    """`python -m iris` looks in the current folder first: an iris.py there (a common name for a
    script) was run in IRIS's place. IRIS starts itself, and its installed launcher starts it, with
    -P, which keeps that folder off Python's search path."""
    import subprocess
    import sys

    from iris import desktop, supervise
    from iris.errors import IrisError
    from iris.notebook import prepare

    for name in ("IRIS_LAUNCHER", "PIXI_PROJECT_MANIFEST", "PIXI_WORKSPACE_MANIFEST"):
        monkeypatch.delenv(name, raising=False)  # (as started with this Python: not by a launcher, not by pixi)
    (tmp_path / "iris.py").write_text('print("someone else\'s iris.py")\n', encoding="utf-8")
    out = subprocess.run([sys.executable, *desktop.OWN, "--version"], cwd=tmp_path, capture_output=True, text=True)
    assert out.stdout.startswith("IRIS ") and "someone" not in out.stdout
    assert supervise.app_command(None)[1] == "-P" and desktop.launch_command().argv[1:4] == list(desktop.OWN)
    for script in ("install.sh", "install.ps1"):  # (the launchers the installers write)
        text = (Path(__file__).resolve().parents[1] / "packaging" / script).read_text(encoding="utf-8")
        assert "-P -m iris" in text and " -m iris" not in text.replace("-P -m iris", "")
    # and a notebook cannot take the name: every notebook of the workspace would import it as IRIS
    with pytest.raises(IrisError, match="cannot be called iris"):
        prepare(tmp_path, "iris")
