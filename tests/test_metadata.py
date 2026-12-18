"""Metadata: open fields per image (viral strain, MOI, organoid age...), set for the workspace, a batch
or an image; shown with the images and saved analyses; never part of a result's fingerprint."""

import json

import pandas as pd
import pytest
import yaml

from helpers import img, make_ws, run_cli
from recap import notebook_data as nd
from recap.config import PipelineConfig, metadata_field
from recap.levels import allowed, settings_hash
from recap.modules.manager import ModuleManager


def test_field_names_and_values():
    assert metadata_field("Viral strain") == "viral_strain" and metadata_field("MOI") == "moi"
    for bad in ("", "9lives", "__"):
        with pytest.raises(ValueError):
            metadata_field(bad)
    cfg = PipelineConfig.model_validate({"input": {}, "metadata": {"Viral strain": " KOS ", "moi": 0.1, "gone": ""}})
    assert cfg.metadata == {"viral_strain": "KOS", "moi": 0.1}  # (names tidied, empty fields dropped)
    assert allowed("metadata.moi") and not allowed("metadata.Bad Name")
    other = cfg.model_copy(update={"metadata": {"moi": 5}})
    assert settings_hash(cfg) == settings_hash(other)  # (metadata changes no fingerprint)


def test_levels_add_to_each_other_and_results_stay_up_to_date(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = nd.find_workspace(str(synth_dir))
    rows = {r["name"]: r for r in ws.status()}
    a, b = rows["img1.tif"]["sha256"], rows["img2.tif"]["sha256"]
    ws.assign_batch([a, b], "stain A")
    assert ws.set_metadata([], "workspace", {"Viral strain": "KOS", "organoid_age_days": 79}) == [
        "workspace: viral_strain = KOS, organoid_age_days = 79"
    ]
    # (6.0: no batch level: "for the batch" writes each of its images' own value)
    assert ws.set_metadata([a], "batch", {"moi": 1}) == ["img1.tif: moi = 1", "img2.tif: moi = 1"]
    said = ws.set_metadata([a], "image", {"moi": 0.1, "treatment": "mock"})  # (no reason needed)
    assert said == ["img1.tif: moi = 0.1, treatment = mock"]
    rows = {r["name"]: r for r in ws.status()}
    assert rows["img1.tif"]["metadata"] == {"viral_strain": "KOS", "organoid_age_days": 79, "moi": 0.1,
                                            "treatment": "mock"}  # fmt: skip
    assert rows["img2.tif"]["metadata"] == {"viral_strain": "KOS", "organoid_age_days": 79, "moi": 1}
    assert rows["img3.tif"]["metadata"] == {"viral_strain": "KOS", "organoid_age_days": 79}
    assert not rows["img1.tif"]["own_settings"]  # (metadata alone is not "settings of its own")
    assert {r["state"] for r in rows.values()} == {"up to date"}
    assert ws.metadata_sources(a) == {"viral_strain": "workspace", "organoid_age_days": "workspace",
                                      "moi": "image", "treatment": "image"}  # fmt: skip
    assert ws.metadata_fields() == ["viral_strain", "organoid_age_days", "moi", "treatment"]
    doc = yaml.safe_load((synth_dir / "recap.yaml").read_text(encoding="utf-8"))
    assert doc["metadata"] == {"viral_strain": "KOS", "organoid_age_days": 79}
    entry = next(iter(doc["images"].values()))
    assert entry == {"metadata": {"moi": 0.1, "treatment": "mock"}}  # (no reason, by or date for metadata)
    # removing: an emptied field goes at that level, and the level above shows again
    ws.set_metadata([a], "image", {"moi": None, "treatment": ""})
    ws.set_metadata([], "workspace", {"organoid_age_days": None})
    assert ws.metadata([a])[a] == {"viral_strain": "KOS"} and ws.metadata([b])[b]["moi"] == 1
    assert len(yaml.safe_load((synth_dir / "recap.yaml").read_text(encoding="utf-8"))["images"]) == 1  # (img2's)
    with pytest.raises(Exception, match="In no batch"):
        ws.set_metadata([rows["img3.tif"]["sha256"]], "batch", {"moi": 2})
    # real settings for one image still need a reason, with or without metadata beside them
    with pytest.raises(Exception, match="need a reason"):
        ws.update_level("image", a, {"filters.min_focus": 0.5, "metadata.moi": 3})


def test_metadata_in_tables_notebooks_and_saved_analyses(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    r = run_cli("metadata", "set", "viral_strain=KOS", "moi=1", "-w", synth_dir)
    assert r.exit_code == 0 and "workspace: viral_strain = KOS, moi = 1" in r.output
    r = run_cli("metadata", "set", "--image", img(synth_dir, "img2.tif"), "moi=10", "treatment=acyclovir 50 uM")
    assert r.exit_code == 0, r.output
    r = run_cli("metadata", "show", synth_dir)
    assert "viral_strain=KOS, moi=10, treatment=acyclovir 50 uM" in r.output and r.output.count("moi=1\n") == 5
    r = run_cli("settings", "set", "metadata.passage=4", "-w", synth_dir)  # (the settings commands work too)
    assert r.exit_code == 0, r.output
    ws = nd.find_workspace(str(synth_dir))
    imgs = nd.images(ws).set_index("name")
    assert list(imgs.columns[:6]) == ["batch", "stains", "viral_strain", "moi", "passage", "treatment"]
    assert imgs.loc["img2.tif", "moi"] == 10 and imgs.loc["img1.tif", "moi"] == 1
    assert pd.isna(imgs.loc["img1.tif", "treatment"])
    meta = nd.metadata(ws)
    assert list(meta.columns) == ["image", "batch", "viral_strain", "moi", "passage", "treatment"] and len(meta) == 6
    assert "Multiplicity of infection" in nd.metadata_columns(ws)["moi"]
    assert nd.metadata_columns(ws)["passage"] == "Metadata the lab entered for the image."
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img2.tif")
    out = ModuleManager(synth_dir).run_analysis(ws, "quantify", "icp8_signal", [sha])[0]
    assert out["metadata"] == {"viral_strain": "KOS", "moi": 10, "treatment": "acyclovir 50 uM", "passage": 4}
    saved = json.loads(next(synth_dir.rglob("icp8_signal.json")).read_text(encoding="utf-8"))
    assert saved["metadata"]["treatment"] == "acyclovir 50 uM"
    numbers, _ = nd.load_analysis(ws, "quantify", "icp8_signal")
    assert numbers.loc[0, "moi"] == 10 and numbers.loc[0, "viral_strain"] == "KOS"
    d = nd.dictionary(ws, "quantify", "icp8_signal", None, numbers).set_index("column")
    assert d.loc["moi", "meaning"].startswith("Metadata: Multiplicity of infection")
    ws.set_metadata([sha], "image", {"moi": 5})  # (a table shows metadata as it is now)
    numbers, _ = nd.load_analysis(ws, "quantify", "icp8_signal")
    assert numbers.loc[0, "moi"] == 5 and numbers.loc[0, "state"] == "current"


def test_metadata_yaml_export_and_import_commands(synth_dir, tmp_path):
    make_ws(synth_dir)
    assert run_cli("metadata", "set", "viral_strain=KOS", "-w", synth_dir).exit_code == 0
    out = tmp_path / "m.yaml"
    r = run_cli("metadata", "export", out, "--template", "-w", synth_dir)
    assert r.exit_code == 0 and "6 image(s)" in r.output
    doc = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert (
        doc["recap_metadata"] == 1 and doc["workspace"] == {"viral_strain": "KOS"} and doc["images"]["img1.tif"] == {}
    )
    doc["images"]["img1.tif"] = {"moi": 1}
    doc["images"]["img*.tif"] = {"organoid_age_days": 79}
    out.write_text(yaml.safe_dump(doc), encoding="utf-8")
    r = run_cli("metadata", "import", out, "--dry-run", "-w", synth_dir)
    assert r.exit_code == 0 and r.output.startswith("Would set: Metadata for 6 image(s), the workspace")
    ws = nd.find_workspace(str(synth_dir))
    assert not any(row["metadata"].get("moi") for row in ws.status())  # (a dry run sets nothing)
    r = run_cli("metadata", "import", out, "-w", synth_dir)
    assert r.exit_code == 0 and "img1.tif: " in r.output
    meta = {row["name"]: row["metadata"] for row in nd.find_workspace(str(synth_dir)).status()}
    assert meta["img1.tif"] == {"viral_strain": "KOS", "moi": 1, "organoid_age_days": 79}
    assert meta["img6.tif"] == {"viral_strain": "KOS", "organoid_age_days": 79}
    out.write_text("just: text", encoding="utf-8")
    r = run_cli("metadata", "import", out, "-w", synth_dir)
    assert r.exit_code == 1 and "not a recap metadata document" in r.output
