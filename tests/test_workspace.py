"""The workspace database: scanning a folder, counts, edited masks, models and tuning records."""

import shutil
from pathlib import Path

import numpy as np

from helpers import BASE, img, run_cli, runs
from iris.workspace import Workspace


def _run(write_config):
    cfg = write_config(BASE + "output: {save_labels: true}\n")
    assert run_cli("run", cfg).exit_code == 0
    return cfg


def test_scan_status_and_image_details(write_config, synth_dir):
    _run(write_config)
    ws = Workspace(synth_dir)
    found = ws.scan()
    assert found == {"images": 0, "runs": 0}  # the run indexed the images and itself
    rows = {r["name"]: r for r in ws.status()}
    assert len(rows) == 6 and "img1_labels.tif" not in rows  # labels / excluded_labels are not images
    assert rows["img2.tif"]["state"] == "ignored"  # BASE listed only img1: the others went to .irisignore
    assert rows["img1.tif"]["n_nuclei"] == 4 and "manual_nuclei" not in rows["img1.tif"]
    assert rows["img2.tif"]["n_nuclei"] is None  # img2 not in run
    assert rows["img1.tif"]["size"] == "300x200x2"
    info = ws.image(rows["img1.tif"]["sha256"])
    assert info["results"][0]["labels_path"].endswith("img1_labels.tif") and "counts" not in info
    res = run_cli("status", synth_dir)
    assert res.exit_code == 0 and "img1.tif" in res.output


def test_masks_and_moving_the_folder(write_config, synth_dir, tmp_path):
    _run(write_config)
    ws = Workspace(synth_dir)
    ws.scan()
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    labels = np.zeros((200, 300), np.uint16)
    labels[10:20, 10:20], labels[50:60, 50:60] = 1, 7
    p1 = ws.save_mask(sha, labels, edited_by="ben")
    p2 = ws.save_mask(sha, labels)
    assert p1 != p2 and p1.exists() and p2.name == "img1_corrected_2.tif"  # earlier versions kept
    assert p2.parent == synth_dir / "processed" / "unbatched" / "img1"  # next to the image's outputs
    assert ws.reference_masks() == {sha: p2}
    edited, program, excluded = ws.latest_masks(sha)
    assert edited == p2 and program.name == "img1_labels.tif"
    assert ws.image(sha)["masks"][0]["n_nuclei"] == 2
    moved = tmp_path / "moved"
    shutil.copytree(synth_dir, moved)  # paths are relative: the copy works on its own
    ws2 = Workspace(moved)
    assert ws2.reference_masks()[sha].parent == moved / "processed" / "unbatched" / "img1"
    assert ws2.image_path(sha) == moved / "raw" / "unbatched" / "img1.tif"


def test_model_records(synth_dir):
    ws = Workspace(synth_dir)
    assert ws.next_model_version("stardist") == 1
    d = ws.model_dir("stardist", 1)
    ws.register_model("stardist", 1, d, parent="2D_versatile_fluo", metrics={"f1": 0.9}, train_images=["a"])
    assert ws.next_model_version("stardist") == 2
    ws.set_model_metrics("stardist", 1, {"f1": 0.95})
    (m,) = ws.models("stardist")
    assert m["metrics"] == {"f1": 0.95} and m["parent"] == "2D_versatile_fluo" and m["path"] == str(d)


def test_init_from_settings_file_drops_input_images(synth_dir):
    old = synth_dir / "old.yaml"
    old.write_text("input: {images: [data/*.tif], dapi_channel: 0}  # my images\nimages: {x.tif: {reason: r}}\n"
                   "output: {directory: res}\n", encoding="utf-8")  # fmt: skip
    res = run_cli("init", synth_dir, "--from", old)
    assert res.exit_code == 0 and "6 image(s)" in res.output
    text = (synth_dir / "iris.yaml").read_text(encoding="utf-8")
    assert "images:" not in text and "x.tif" not in text and "# my images" in text  # not copied; comments kept
    assert run_cli("init", synth_dir, "--from", old).exit_code == 1  # iris.yaml exists: not replaced
    assert run_cli("validate", synth_dir).output.strip().endswith("OK: 6 image(s) found.")


def _make_44_database(ws: Workspace, rows: list[tuple], notes: dict[str, str]) -> None:
    """Turn a workspace's database back into IRIS 4.4's: settings per level in level_settings,
    batch notes in batches.note."""
    import json
    import sqlite3

    ws.engine.dispose()
    con = sqlite3.connect(ws.db_path)
    con.execute("CREATE TABLE level_settings (id INTEGER PRIMARY KEY, level TEXT NOT NULL, target TEXT NOT NULL, "
                "overrides JSON, reason TEXT, updated_by TEXT, updated_at TEXT)")  # fmt: skip
    con.execute("ALTER TABLE batches ADD COLUMN note TEXT")
    con.execute("ALTER TABLE runs DROP COLUMN module")  # (5.6)
    con.execute("ALTER TABLE runs DROP COLUMN pins")  # (5.7.4)
    con.execute("ALTER TABLE masks DROP COLUMN vrc")
    con.execute("ALTER TABLE masks DROP COLUMN counts")  # (5.11)
    con.execute("ALTER TABLE masks DROP COLUMN approved_by")  # (5.10)
    con.execute("ALTER TABLE masks DROP COLUMN approved_at")
    con.execute("ALTER TABLE masks DROP COLUMN vrc_path")
    con.execute("DROP TABLE reviews")
    con.execute("DROP TABLE files")  # (7.0.0)
    for was, now_ in (
        ("n_infected", "n_icp8_pos"),
        ("n_infected_low", "n_icp8_pos_low"),
        ("n_infected_high", "n_icp8_pos_high"),
    ):
        con.execute(f"ALTER TABLE results RENAME COLUMN {now_} TO {was}")
    con.execute("ALTER TABLE counts RENAME COLUMN icp8_pos TO infected")
    for level, target, overrides, reason in rows:
        con.execute("INSERT INTO level_settings (level, target, overrides, reason, updated_by, updated_at) "
                    "VALUES (?, ?, ?, ?, 'ana', '2026-11-20T10:00:00')",
                    (level, target, json.dumps(overrides), reason))  # fmt: skip
    for name, note in notes.items():
        con.execute("UPDATE batches SET note = ? WHERE name = ?", (note, name))
    con.execute("UPDATE alembic_version SET version_num = '0003'")
    con.execute("UPDATE meta SET value = '4.4.0' WHERE key = 'iris_version'")
    con.commit()
    con.close()


def test_44_workspace_settings_move_into_iris_yaml(synth_dir):
    import sqlite3

    import yaml

    from helpers import make_ws

    make_ws(synth_dir, "# my comment\n")
    ws = Workspace(synth_dir)
    ws.scan()
    sha = {r["name"]: r["sha256"] for r in ws.status()}
    ws.assign_batch([sha["img1.tif"], sha["img2.tif"]], "stain A")
    ws.assign_batch([sha["img3.tif"]], "stain B")
    _make_44_database(ws, [
        ("workspace", "", {"filters.min_focus": 0.6}, None),  # (4.2)
        ("batch", "stain A", {"filters.min_area": 50, "normalization.vrc_range": [3, 22]}, None),
        ("image", sha["img2.tif"], {"normalization.vrc_weight": 1.4}, "weak DAPI"),
    ], {"stain A": "control slide 4", "stain B": "no settings, just a note"})  # fmt: skip
    ws = Workspace(synth_dir)  # opening it with 5.0: moved into iris.yaml, then the database is upgraded
    assert ws.upgrade is not None and ws.upgrade.from_version == "4.4.0"
    text = (synth_dir / "iris.yaml").read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    assert "# my comment" in text and doc["filters"]["min_focus"] == 0.6
    assert doc["batches"]["stain A"] == {"note": "control slide 4", "filters": {"min_area": 50},
                                         "normalization": {"vrc_range": [3, 22]}}  # fmt: skip
    assert doc["batches"]["stain B"] == {"note": "no settings, just a note"}
    assert doc["images"]["raw/batches/stain A/img2.tif"] == {"reason": "weak DAPI", "by": "ana", "date": "2026-11-20",
                                              "normalization": {"vrc_weight": 1.4}}  # fmt: skip
    assert list(doc)[-2:] == ["batches", "images"]  # after the workspace's own sections
    r = ws.resolve(sha["img2.tif"])
    assert (r.batch, r.reason, r.cfg.filters.min_area, r.cfg.normalization.vrc_weight) == (
        "stain A",
        "weak DAPI",
        None,  # (6.0: the batch's old values in iris.yaml are no longer read)
        1.4,
    )
    assert {b["name"]: b["note"] for b in ws.batches()} == {"stain A": "control slide 4",
                                                             "stain B": "no settings, just a note"}  # fmt: skip
    con = sqlite3.connect(ws.db_path)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "level_settings" not in tables and "note" not in [c[1] for c in con.execute("PRAGMA table_info(batches)")]
    con.close()
    assert list((synth_dir / "iris-data" / "backups").glob("*4.4.0*"))  # the 4.4 database was backed up


def test_batch_folders_follow_assign_rename_delete_and_hand_moves(synth_dir):
    import yaml

    from helpers import make_ws

    make_ws(synth_dir)
    ws = Workspace(synth_dir)  # opening it puts every image into raw/unbatched/
    assert sorted(p.name for p in (synth_dir / "raw" / "unbatched").iterdir()) == [f"img{i}.tif" for i in range(1, 7)]
    assert not (synth_dir / "data").exists()
    sha = {r["name"]: r["sha256"] for r in ws.status()}
    ws.save_mask(sha["img1.tif"], np.ones((200, 300), np.uint16))
    ws.assign_batch([sha["img1.tif"], sha["img2.tif"]], "A", note="first")
    raw, proc = synth_dir / "raw" / "batches", synth_dir / "processed" / "batches"
    assert sorted(p.name for p in (raw / "A").iterdir()) == ["img1.tif", "img2.tif"]
    assert (proc / "A" / "img1" / "img1_corrected_1.tif").is_file()  # its outputs moved along
    assert not (synth_dir / "processed" / "unbatched" / "img1").exists()
    ws.update_level("image", sha["img1.tif"], {"filters.min_focus": 0.5}, reason="blurry corner")
    ws.rename_batch("A", "A2")
    assert not (raw / "A").exists() and (raw / "A2" / "img1.tif").is_file()
    assert (proc / "A2" / "img1" / "img1_corrected_1.tif").is_file() and not (proc / "A").exists()
    assert ws.reference_masks()[sha["img1.tif"]] == proc / "A2" / "img1" / "img1_corrected_1.tif"
    doc = yaml.safe_load((synth_dir / "iris.yaml").read_text(encoding="utf-8"))
    assert doc["batches"] == {"A2": {"note": "first"}} and list(doc["images"]) == ["raw/batches/A2/img1.tif"]
    # moved by hand inside the workspace: put back into its batch folder at the next scan
    (raw / "A2" / "img1.tif").rename(synth_dir / "loose.tif")
    ws.scan()
    assert (raw / "A2" / "loose.tif").is_file() and ws.resolve(sha["img1.tif"]).cfg.filters.min_focus == 0.5
    assert ws.current_path(synth_dir / "loose.tif") == raw / "A2" / "loose.tif"  # IRIS's move, in moves.csv
    ws.delete_batch("A2")
    assert not (raw / "A2").exists() and (synth_dir / "raw" / "unbatched" / "loose.tif").is_file()
    assert (synth_dir / "processed" / "unbatched" / "loose" / "img1_corrected_1.tif").is_file()
    moves = (synth_dir / "iris-data" / "moves.csv").read_text(encoding="utf-8")
    assert "raw/batches/A/img1.tif,raw/batches/A2/img1.tif" in moves


def test_irisignore_and_old_input_images(synth_dir):
    from helpers import make_ws

    make_ws(synth_dir)
    ws = Workspace(synth_dir)
    assert len(ws.images()) == 6
    unb = synth_dir / "raw" / "unbatched"
    (synth_dir / "old").mkdir()
    (unb / "img6.tif").rename(synth_dir / "old" / "img6.tif")
    assert ws.ignore([unb / "img1.tif", synth_dir / "old"]) == ["raw/unbatched/img1.tif", "old/"]
    assert ws.ignore([unb / "img1.tif"]) == []  # already
    ws.scan()  # ignored images are not moved into raw/
    assert (synth_dir / "old" / "img6.tif").is_file()
    names = sorted(p.name for p in ws.images())
    assert names == ["img2.tif", "img3.tif", "img4.tif", "img5.tif"]
    states = {r["name"]: r["state"] for r in ws.status()}
    assert states["img1.tif"] == states["img6.tif"] == "ignored" and len(states) == 6  # still listed, as ignored
    assert ws.unignore([synth_dir / "old" / "img6.tif"]) == ["old/img6.tif"]  # inside an ignored folder: !path
    assert "!old/img6.tif" in (synth_dir / ".irisignore").read_text(encoding="utf-8")
    assert ws.unignore([unb / "img1.tif"]) == ["raw/unbatched/img1.tif"]
    ws.scan()
    assert len(ws.images()) == 6 and (unb / "img6.tif").is_file()  # brought back: into raw/ now
    # command line, and runs refuse ignored images
    assert run_cli("ignore", unb / "img2.tif").exit_code == 0
    assert "raw/unbatched/img2.tif" in run_cli("ignore", "-w", synth_dir).output
    res = run_cli("run", synth_dir, "-i", unb / "img2.tif")
    assert res.exit_code == 1 and "ignored" in res.output
    assert run_cli("unignore", unb / "img2.tif").exit_code == 0
    # an old iris.yaml listing images: the others become ignored, the key goes
    (synth_dir / ".irisignore").unlink()
    (synth_dir / "iris.yaml").write_text("input: {images: [raw/unbatched/img1.tif, raw/unbatched/img2.tif]}\n",
                                          encoding="utf-8")  # fmt: skip
    ws = Workspace(synth_dir)
    assert sorted(p.name for p in ws.images()) == ["img1.tif", "img2.tif"]
    assert "images" not in (synth_dir / "iris.yaml").read_text(encoding="utf-8")


def test_add_images_files_folders_batches_and_duplicates(synth_dir, tmp_path, monkeypatch):
    import shutil

    from helpers import make_ws, run_cli

    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    make_ws(ws_dir)
    src = synth_dir / "data"
    extra = tmp_path / "scans" / "day2"
    extra.mkdir(parents=True)
    shutil.copy(src / "img3.tif", extra / "img3.tif")
    shutil.copy(src / "img4.tif", extra / "img4.tif")
    (extra / "img4_labels.tif").write_bytes((src / "img4.tif").read_bytes())  # an IRIS output: skipped
    ws = Workspace(ws_dir)
    res = ws.add_images([src / "img1.tif"], batch="stain A", note="first")
    raw = ws_dir / "raw"
    assert [p.name for p in res.added] == ["img1.tif"] and (raw / "batches" / "stain A" / "img1.tif").is_file()
    assert "copied to raw/batches/stain A/" in res.message()
    res = ws.add_images([tmp_path / "scans"], batch="stain B")  # a folder: subfolders included
    assert sorted(p.name for p in res.added) == ["img3.tif", "img4.tif"] and res.already == []
    res = ws.add_images([src / "img1.tif", src / "img2.tif"], batch="stain B")  # img1: same content
    assert [p.name for p in res.added] == ["img2.tif"] and [p.name for p in res.already] == ["img1.tif"]
    assert "1 already in the workspace" in res.message()
    batches = {r["name"]: r["batch"] for r in ws.status()}
    assert batches == {"img1.tif": "stain B", "img2.tif": "stain B", "img3.tif": "stain B", "img4.tif": "stain B"}
    assert sorted(p.name for p in (raw / "batches" / "stain B").iterdir()) == [f"img{i}.tif" for i in (1, 2, 3, 4)]
    assert not (raw / "batches" / "stain A").exists()  # img1 moved with its new batch
    inside = ws_dir / "loose.tif"
    shutil.copy(src / "img5.tif", inside)
    res = ws.add_images([inside])  # already in the folder: not copied, moved into raw/unbatched/
    assert res.added == [inside] and res.copied == [] and (raw / "unbatched" / "loose.tif").is_file()
    res = ws.add_images([src / "img6.tif"])
    assert (raw / "unbatched" / "img6.tif").is_file()  # no batch: raw/unbatched/
    # the command: asks which batch when not told
    assert run_cli("add", src / "img2.tif", "-w", ws_dir).exit_code == 1  # not interactive: must say
    monkeypatch.setattr("iris.cli._interactive", lambda: True)
    res = run_cli("add", tmp_path / "scans", "-w", ws_dir, input="1\n")  # 1) the first batch listed
    assert res.exit_code == 0 and "Which staining batch" in res.output and "2 already in the workspace" in res.output
    res = run_cli("add", src / "img1.tif", "-w", ws_dir, "--batch", "stain C")
    assert res.exit_code == 0 and "0 image(s) added" in res.output
    assert {r["name"]: r["batch"] for r in Workspace(ws_dir).status()}["img1.tif"] == "stain C"


def _make_50_workspace(synth_dir):
    """A 5.0 workspace: images anywhere, run outputs flat in results/, corrected masks in iris-data/masks/.
    Returns (sha of img1, run stamp)."""
    import tifffile
    import yaml

    from helpers import make_ws
    from iris import __version__
    from iris.db import MaskRow, open_database
    from iris.io import file_sha256

    make_ws(synth_dir)
    d, res = synth_dir / "data", synth_dir / "results"
    res.mkdir()
    lab = np.zeros((200, 300), np.uint16)
    lab[10:20, 10:20] = 1
    stamp = "20261120_100000"
    entries = []
    for name in ("img1", "img2"):
        outs = {"labels": res / f"{name}_labels.tif", "table": res / f"{name}_nuclei.csv", "qc": res / f"{name}_qc.png"}
        tifffile.imwrite(outs["labels"], lab)
        outs["table"].write_text("label\n1\n", encoding="utf-8")
        outs["qc"].write_bytes(b"png")
        entries.append({"image": str(d / f"{name}.tif"), "n_nuclei": 1, "n_icp8_pos": 0,
                        "outputs": {k: str(v) for k, v in outs.items()}})  # fmt: skip
    for kind in ("image_summary", "all_nuclei"):
        (res / f"{kind}_{stamp}.csv").write_text("image\nx\n", encoding="utf-8")
    (res / f"run_{stamp}.log").write_text("log\n", encoding="utf-8")
    run_log = {"run": {"status": "completed", "timestamp": stamp, "version": "5.0.0"},
               "final_config": {"segmentation": {"method": "classical"}}, "images": entries,
               "image_files": [e["image"] for e in entries]}  # fmt: skip
    (res / f"run_log_{stamp}.yaml").write_text(yaml.safe_dump(run_log), encoding="utf-8")
    masks = synth_dir / "iris-data" / "masks"
    masks.mkdir(parents=True)
    sha1 = file_sha256(d / "img1.tif")
    tifffile.imwrite(masks / f"img1__{sha1[:8]}_edited_1.tif", lab)
    engine, _ = open_database(synth_dir / "iris-data" / "iris.db", __version__)
    from sqlmodel import Session

    with Session(engine) as s:
        s.add(
            MaskRow(
                sha256=sha1,
                path=f"iris-data/masks/img1__{sha1[:8]}_edited_1.tif",
                n_nuclei=1,
                approved_at="2026-01-01",
            )
        )
        s.commit()
    engine.dispose()

    return sha1, stamp


def test_older_workspace_is_organized_into_raw_and_processed_when_opened(synth_dir):
    import yaml

    sha1, stamp = _make_50_workspace(synth_dir)
    d, res, masks = synth_dir / "data", synth_dir / "results", synth_dir / "iris-data" / "masks"
    ws = Workspace(synth_dir)  # opened by 5.1: everything moves, once
    assert sorted(p.name for p in (synth_dir / "raw" / "unbatched").iterdir()) == [f"img{i}.tif" for i in range(1, 7)]
    assert not d.exists() and not res.exists() and not masks.exists()  # emptied folders are removed
    own = synth_dir / "processed" / "unbatched" / "img1"
    expected = ["img1_labels.tif", "img1_nuclei.csv", "img1_qc.png", f"img1__{sha1[:8]}_edited_1.tif"]
    assert sorted(p.name for p in own.iterdir()) == sorted(expected)
    run = synth_dir / "processed" / "runs" / stamp
    assert sorted(p.name for p in run.iterdir()) == sorted(
        [f"all_nuclei_{stamp}.csv", f"image_summary_{stamp}.csv", f"run_{stamp}.log", f"run_log_{stamp}.yaml"]
    )
    log = yaml.safe_load((run / f"run_log_{stamp}.yaml").read_text(encoding="utf-8"))
    assert log["images"][0]["image"] == str(synth_dir / "raw" / "unbatched" / "img1.tif")  # the run log follows
    assert log["images"][0]["outputs"]["labels"] == str(own / "img1_labels.tif")
    row = next(r for r in ws.status() if r["name"] == "img1.tif")
    assert row["n_nuclei"] == 1 and row["edited_masks"] == 1
    edited, program, _ = ws.latest_masks(sha1)
    assert edited.parent == own and program == own / "img1_labels.tif"
    assert ws.reference_masks() == {sha1: edited}
    assert ws.run_folders() == [("iris", [run])]
    assert len((synth_dir / "iris-data" / "moves.csv").read_text(encoding="utf-8").splitlines()) == 1 + 6 + 7 + 4
    assert Workspace(synth_dir).organize() == []  # done once; nothing left to move


def test_a_copied_older_workspace_takes_nothing_from_the_original(synth_dir, tmp_path_factory):
    import shutil

    import yaml

    sha1, stamp = _make_50_workspace(synth_dir)
    copy = tmp_path_factory.mktemp("elsewhere") / "copy"
    shutil.copytree(synth_dir, copy)  # its run log still names the original's files
    before = sorted(p.relative_to(synth_dir) for p in synth_dir.rglob("*"))
    ws = Workspace(copy)
    assert sorted(p.relative_to(synth_dir) for p in synth_dir.rglob("*")) == before  # the original is untouched
    own = copy / "processed" / "unbatched" / "img1"
    assert (own / "img1_labels.tif").is_file() and (own / "img1_qc.png").is_file()
    assert not (copy / "results").exists()
    log = yaml.safe_load((copy / "processed" / "runs" / stamp / f"run_log_{stamp}.yaml").read_text(encoding="utf-8"))
    assert log["images"][0]["image"] == str(copy / "raw" / "unbatched" / "img1.tif")
    assert log["images"][0]["outputs"]["labels"] == str(own / "img1_labels.tif")
    assert ws.latest_masks(sha1)[1] == own / "img1_labels.tif"


def test_previous_run_kept_and_earlier_runs_zipped(synth_dir):
    import zipfile

    import yaml

    from helpers import make_ws

    make_ws(synth_dir)
    one = img(synth_dir, "img1.tif")
    for _ in range(3):
        assert run_cli("run", synth_dir, "-i", one).exit_code == 0
    first, second, third = runs(synth_dir)
    own = synth_dir / "processed" / "unbatched" / "img1"
    assert (own / "img1_labels.tif").is_file() and (own / "img1_qc.png").is_file()  # latest
    assert sorted(p.name for p in (own / "previous").iterdir()) == sorted(p.name for p in own.glob("img1_*"))
    (z,) = (own / "previous_runs").iterdir()  # the first run, zipped, named after its run
    assert z.name == f"{first.name}.zip" and "img1_labels.tif" in zipfile.ZipFile(z).namelist()
    ws = Workspace(synth_dir)
    sha = ws.sha_of(img(synth_dir, "img1.tif"))
    paths = {Path(r["run_id"]).parent.name: r["labels_path"] for r in ws.image(sha)["results"]}
    assert paths[third.name].endswith("img1/img1_labels.tif")
    assert paths[second.name].endswith("img1/previous/img1_labels.tif")
    assert paths[first.name].endswith(f"previous_runs/{first.name}.zip")
    log = yaml.safe_load(next(second.glob("run_log_*.yaml")).read_text(encoding="utf-8"))
    assert log["images"][0]["outputs"]["labels"] == str(own / "previous" / "img1_labels.tif")
    log = yaml.safe_load(next(third.glob("run_log_*.yaml")).read_text(encoding="utf-8"))
    assert log["images"][0]["outputs"]["labels"] == str(own / "img1_labels.tif")  # the latest run: its new files
    assert ws.latest_masks(sha)[1] == own / "img1_labels.tif"
    # a batch change moves the whole folder, previous/ and previous_runs/ included
    ws.save_mask(sha, np.ones((200, 300), np.uint16))
    ws.assign_batch([sha], "B")
    new = synth_dir / "processed" / "batches" / "B" / "img1"
    assert (
        not own.exists() and (new / "previous_runs" / z.name).is_file() and (new / "previous" / "img1_qc.png").is_file()
    )
    paths = {Path(r["run_id"]).parent.name: r["labels_path"] for r in ws.image(sha)["results"]}
    assert paths[second.name] == "processed/batches/B/img1/previous/img1_labels.tif"
    assert (new / "img1_corrected_1.tif").is_file() and not (new / "previous" / "img1_corrected_1.tif").exists()


def test_batch_folder_names_work_everywhere():
    from iris.layout import group, safe_name

    assert safe_name("stain 2026-10-03") == "stain 2026-10-03"
    assert safe_name("a/b: c?") == "a_b_ c_" and safe_name("  ..") == "batch"
    assert safe_name("CON") == "CON_" and safe_name("nul.tif") == "nul.tif_" and safe_name("COM10") == "COM10"
    assert group(None).as_posix() == "unbatched" and group("x/y").as_posix() == "batches/x_y"


SCANNER = """
import sys, time
from iris.workspace import Workspace
while time.time() < float(sys.argv[2]):
    pass
try:
    ws = Workspace(sys.argv[1])
    ws.scan()
    print("ok", len(ws.status()))
except Exception as e:  # noqa: BLE001
    print("FAILED", type(e).__name__, str(e).splitlines()[0][:140])
"""


def test_processes_that_look_for_new_images_together_do_it_one_after_the_other(synth_dir):
    """The app and the assistant's connection both look for new images when they open a workspace.
    Together, one stopped with an error (an image added twice, a file the other had just moved)."""
    import subprocess
    import sys
    import time

    from helpers import make_ws

    make_ws(synth_dir)
    go = str(time.time() + 6)
    argv = [sys.executable, "-c", SCANNER, str(synth_dir), go]
    procs = [subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) for _ in range(4)]
    said = [p.communicate(timeout=180)[0].strip().splitlines()[-1] for p in procs]
    n = len(Workspace(synth_dir).status())
    assert n >= 2 and said == [f"ok {n}"] * 4, said
    assert not list((synth_dir / "iris-data").glob("*.running"))


def test_a_marker_being_taken_away_is_waited_for(tmp_path, monkeypatch):
    """On Windows a marker another process is deleting this instant is refused ("permission denied"),
    like a folder that cannot be written to. IRIS went on without a marker: two did it together."""
    from iris import safewrite

    marker, real, asked = tmp_path / "scan.running", safewrite.os.open, []

    def refused_twice(path, *a, **k):
        asked.append(path)
        if len(asked) <= 2:
            raise PermissionError(13, "Permission denied")
        return real(path, *a, **k)

    monkeypatch.setattr(safewrite.os, "open", refused_twice)
    monkeypatch.setattr(safewrite.sys, "platform", "win32")
    with safewrite.one_at_a_time(marker):
        assert marker.is_file() and len(asked) == 3
    assert not marker.exists()
    # a folder that really cannot be written to: without a marker, after a moment
    asked.clear()
    monkeypatch.setattr(safewrite, "REFUSED_S", 0.1)
    monkeypatch.setattr(safewrite.os, "open", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "no")))
    with safewrite.one_at_a_time(marker):
        assert not marker.exists()
    monkeypatch.setattr(safewrite, "REFUSED_S", 60.0)
    with safewrite.one_at_a_time(marker.with_name("other.writing")):
        pass  # (a folder known to be read-only is not waited for again)
    monkeypatch.setattr(safewrite.os, "open", real)
    with safewrite.one_at_a_time(marker):
        assert marker.is_file() and marker.parent not in safewrite._read_only


SETTER = """
import sys, time
from pathlib import Path
from iris import settingsfile
while time.time() < float(sys.argv[3]):
    pass
try:
    for i in range(10):
        settingsfile.set_entry(Path(sys.argv[1]), "images", f"sha{sys.argv[2]}x{i}", {"name": f"img{i}.tif"},
                               {"filters": {"min_area": 40 + i}})
    print("ok")
except Exception as e:  # noqa: BLE001
    print("FAILED", type(e).__name__, str(e).splitlines()[0][:140])
"""


def test_settings_saved_by_two_programs_at_once_are_all_kept(tmp_path):
    """iris.yaml is changed by reading it, changing one thing and writing it all back. The app
    saving one image's settings while the assistant saved another's lost one of the two without a
    word (of 60 changes by four programs, 15 were kept). One writer at a time, in one step."""
    import subprocess
    import sys
    import time

    import yaml

    ws = Workspace(tmp_path)
    ws.settings_path.write_text("input: {}\n", encoding="utf-8")
    go = str(time.time() + 5)
    quiet = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, "text": True}
    argv = [sys.executable, "-c", SETTER, str(ws.settings_path)]
    procs = [subprocess.Popen([*argv, str(k), go], **quiet) for k in range(4)]
    said = [p.communicate(timeout=120)[0].strip().splitlines()[-1] for p in procs]
    assert said == ["ok"] * 4, said
    images = yaml.safe_load(ws.settings_path.read_text(encoding="utf-8"))["images"]
    assert len(images) == 40 and images["sha3x9"]["filters"]["min_area"] == 49
    left = [p.name for p in tmp_path.iterdir() if p.name.endswith((".writing", ".tmp"))]
    assert left == []


def test_one_image_s_row_and_an_image_by_name_without_listing_them_all(synth_dir, monkeypatch):
    """The open image's row is asked for at every step of the app, and an assistant names an image
    in every call: neither lists every image any more, and a listing works each image's settings
    out once (they were worked out three times each)."""
    from helpers import make_ws

    make_ws(synth_dir)
    ws = Workspace(synth_dir)
    ws.scan()
    rows = ws.status()
    one = rows[1]
    assert ws.status(only=[one["sha256"]]) == [one] and ws.status(only=[]) == []
    assert ws.sha_named(one["name"]) == one["sha256"] == ws.sha_named(one["path"]) and ws.sha_named("no.tif") is None
    made = []
    real = Workspace._resolve
    monkeypatch.setattr(Workspace, "_resolve", lambda self, *a, **k: made.append(a[0]) or real(self, *a, **k))
    assert ws.status() == rows
    assert sorted(made) == sorted(r["sha256"] for r in rows)  # (once per image)
    # outside a listing nothing is kept: a change is seen at once
    made.clear()
    ws.resolve(one["sha256"])
    ws.resolve(one["sha256"])
    assert len(made) == 2
