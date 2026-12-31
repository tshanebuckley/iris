"""Metadata: open fields per image (viral strain, MOI, organoid age...), set for the workspace, a batch
or an image; shown with the images and saved analyses; never part of a result's fingerprint."""

import json

import pandas as pd
import pytest
import yaml

from helpers import img, make_ws, run_cli
from iris import notebook_data as nd
from iris.config import PipelineConfig, metadata_field
from iris.levels import allowed, settings_hash
from iris.modules.manager import ModuleManager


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
    doc = yaml.safe_load((synth_dir / "iris.yaml").read_text(encoding="utf-8"))
    assert doc["metadata"] == {"viral_strain": "KOS", "organoid_age_days": 79}
    entry = next(iter(doc["images"].values()))
    assert entry == {"metadata": {"moi": 0.1, "treatment": "mock"}}  # (no reason, by or date for metadata)
    # removing: an emptied field goes at that level, and the level above shows again
    ws.set_metadata([a], "image", {"moi": None, "treatment": ""})
    ws.set_metadata([], "workspace", {"organoid_age_days": None})
    assert ws.metadata([a])[a] == {"viral_strain": "KOS"} and ws.metadata([b])[b]["moi"] == 1
    assert len(yaml.safe_load((synth_dir / "iris.yaml").read_text(encoding="utf-8"))["images"]) == 1  # (img2's)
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
    assert doc["iris_metadata"] == 1 and doc["workspace"] == {"viral_strain": "KOS"} and doc["images"]["img1.tif"] == {}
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
    assert r.exit_code == 1 and "not an IRIS metadata document" in r.output


# A labdomain document, as labtrack's metadata file and its QR codes hold it: a slide stained for
# ICP8 and SOX2 on its left region and ICP8 and MAP2 on its middle one, with a no-primary control
# on the right. Written out here so the test says what it is reading.
LABDOMAIN_DOC = """
lab: 1
kind: labels
from: labtrack 0.11.0
name: Cortical organoids, HSV-1 and acyclovir
items:
  - what: slide
    code: SL-0004
    type: Slide
    of: {cell_line: H9, organoid_type: Cortical}
    made_from:
      - {code: P-0001, well: A5, taken: 50000}
    age_days: 71
    fixed: "2026-12-16T16:28"
    exposures:
      - condition: virus_infection
        record: {virus: Herpes simplex virus 1, strain: KOS, moi: "0.1"}
        from: "2026-12-12T16:28"
      - condition: treatment
        text: Acyclovir 50 uM
        record: {name: Acyclovir 50 uM}
        from: "2026-12-11T09:00"
    stains:
      - condition: panel
        record:
          name: ICP8 / neural
          sections:
            - position: Left
              stains: [{target: ICP8, color: Green}, {target: SOX2, color: Red}]
            - position: Middle
              stains: [{target: ICP8, color: Green}, {target: MAP2, color: Far red}]
            - position: Right
              stains: [{target: No primary, color: Green}]
        from: "2026-12-22T16:28"
"""


def test_a_labdomain_document_is_read_as_metadata():
    """labtrack names no program and maps nothing to IRIS's field names, so IRIS reads its document."""
    from iris.metadata_io import load, stained_for

    doc = load(LABDOMAIN_DOC)
    assert doc["iris_metadata"] == 1 and set(doc) == {"iris_metadata", "images"}
    # One entry per item, matching the images with that code in their file name.
    fields = doc["images"]["*SL-0004*"]
    assert fields["code"] == "SL-0004" and fields["cell_line"] == "H9" and fields["age_days"] == 71
    # Both ends of the four days are kept; IRIS is not handed "days post infection" worked out.
    assert fields["virus_infection_from"] == "2026-12-12T16:28" and fields["fixed"] == "2026-12-16T16:28"
    assert fields["virus_infection_strain"] == "KOS" and fields["virus_infection_moi"] == "0.1"
    assert fields["treatment"] == "Acyclovir 50 uM"  # (what it is called, not repeated under treatment_name)
    assert "treatment_name" not in fields
    # Every region's proteins, in the order met, without the control.
    assert fields["stained_for"] == "icp8, sox2, map2"
    assert stained_for(yaml.safe_load(LABDOMAIN_DOC)["items"][0]) == ["icp8", "sox2", "map2"]
    # What it was made from, by the codes written on those things.
    assert fields["made_from"] == "P-0001 A5"


def test_what_a_thing_was_made_from_comes_through():
    """Lineage travelled as a line of text under `details` until labdomain made it a list of sources,
    and IRIS never read the text form: the codes were joined with commas and a well joined to its
    code with a space, so nothing could tell a well from a code with a space in it."""
    from iris.metadata_io import from_labdomain, made_from

    doc = {
        "lab": 1,
        "kind": "samples",
        "items": [
            {"what": "slide", "code": "SL-0004", "made_from": [{"code": "P-0001", "well": "A5", "taken": 50000}]},
            {
                "what": "tube",
                "code": "PL-0001",
                "made_from": [{"code": "P-0001", "well": "B1"}, {"code": "P-0002", "well": "B2"}],
            },
            {"what": "tube", "code": "BL-0002", "made_from": [{"code": "FL-0001"}]},
            {"what": "tube", "code": "RL-0009"},
        ],
    }
    images = from_labdomain(doc)["images"]
    assert images["*SL-0004*"]["made_from"] == "P-0001 A5"
    # Several sources stay several, which the joined line could not promise.
    assert images["*PL-0001*"]["made_from"] == "P-0001 B1, P-0002 B2"
    assert images["*BL-0002*"]["made_from"] == "FL-0001"  # no well: the code alone
    assert "made_from" not in images["*RL-0009*"]  # nothing recorded is not an empty answer

    # A source with no code is passed over rather than throwing: the document is another program's.
    assert made_from({"made_from": [{"well": "A5"}, {"code": "P-0003"}]}) == ["P-0003"]


def test_a_labdomain_document_is_checked_and_an_iris_one_still_read():
    from iris.errors import IrisError
    from iris.metadata_io import load

    assert load("iris_metadata: 1\nimages: {a.tif: {moi: 1}}")["images"] == {"a.tif": {"moi": 1}}
    for bad, says in [
        ("lab: 9\nitems: []", "not a labdomain version"),
        ("lab: 1\nkind: labels", "needs a list of items"),
        ("hello: 1", "iris_metadata: 1"),
    ]:
        with pytest.raises(IrisError, match=says):
            load(bad)
    # A slide with only a control on it was stained for no protein anyone would pick.
    doc = load("lab: 1\nitems: [{code: SL-1, stains: [{record: {sections: [{stains: [{target: No primary}]}]}}]}]")
    assert "stained_for" not in doc["images"]["*SL-1*"]


def test_a_misshapen_labdomain_document_is_passed_over_not_thrown():
    """The document is another program's and may be hand edited or come from a labdomain that has moved
    on. A part of it that is not the shape it should be is skipped, so the reader gets what it can and
    nobody is shown a traceback."""
    from iris.metadata_io import load

    for text in (
        "lab: 1\nitems: [{code: A, of: [1, 2]}]",
        "lab: 1\nitems: [{code: A, exposures: [{condition: medium, record: hello}]}]",
        "lab: 1\nitems: [{code: A, exposures: {condition: medium}}]",
        "lab: 1\nitems: [{code: A, stains: [{record: nope}]}]",
        "lab: 1\nitems: [{code: A, stains: [{record: {sections: oops}}]}]",
        "lab: 1\nitems: [{code: A, stains: [{record: {sections: ['left']}}]}]",
        "lab: 1\nitems: [{code: A, stains: [{record: {sections: [{stains: nope}]}}]}]",
        "lab: 1\nitems: [{code: A, stains: [{record: {sections: [{stains: ['ICP8']}]}}]}]",
        "lab: 1\nitems: [{code: A, stains: [{record: {sections: [{stains: [{color: Green}]}]}}]}]",
    ):
        assert load(text)["images"] == {"*A*": {"code": "A"}}, text
    # An item that is not a mapping, or has no code, is not an entry at all.
    assert load("lab: 1\nitems: ['hello', {no_code: 1}]")["images"] == {}
