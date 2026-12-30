"""A workspace: a folder of images with one settings file and one database.

    my-experiment/
        iris.yaml                 THE settings of this workspace: every image, then under batches:
                                   and images: what a staining batch or a single image changes
        .irisignore               images to leave out (optional; see iris.ignore)
        raw/batches/<batch>/       the images as acquired, by staining batch (raw/unbatched/: no batch)
        processed/batches/<batch>/<image>/   everything IRIS makes from an image: outputs, corrected masks
        processed/runs/<date>/     one run each: run log, summaries
        iris-data/
            iris.db               SQLite index (iris/db.py): images, runs, masks, models
            moves.csv              every file IRIS moved to keep the layout (iris/layout.py)
            backups/               copies made before each upgrade to a new IRIS version
            models/<family>/vN/    trained model versions (never overwritten)

The database is the index that answers "what has been done to which image": it is rebuilt from
the files by scan() (images, runs), and is the only record of the corrected masks and approvals
made in the app. Images are identified by content (SHA-256), so renamed or
moved files keep their history. Paths inside the folder are stored relative to it, so the whole
folder can be moved or copied to another computer.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import tifffile
import yaml
from sqlalchemy import func
from sqlmodel import Session, select

from iris import safewrite, yamlio
from iris.db import (
    BatchRow,
    CountRow,
    ImageBatchRow,
    ImageRow,
    MaskRow,
    ModelRow,
    ResultRow,
    ReviewRow,
    RunRow,
    open_database,
)
from iris.errors import IrisError
from iris.ignore import IgnoreList
from iris.io import ND2, file_sha256
from iris.usersettings import default_counter_name

_LOOK = threading.local()  # (Workspace.one_look: what one look at a workspace has worked out, per thread)

log = logging.getLogger(__name__)

DATA_DIR = "iris-data"
DB_NAME = "iris.db"
SETTINGS_NAME = "iris.yaml"
IMAGE_SUFFIXES = (".tif", ".tiff", ".nd2")  # what iris.io.load_channels reads
DERIVED_SUFFIXES = ("_labels", "_excluded_labels")  # IRIS outputs, not images to analyse


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def image_metadata(path: Path) -> dict[str, Any]:
    """Shape, type and pixel size from the file's header (pixels are not read)."""
    if Path(path).suffix.lower() == ND2:
        from iris.io import nd2_metadata

        return nd2_metadata(Path(path))
    with tifffile.TiffFile(path) as tf:
        series = tf.series[0]
        shape, axes = series.shape, series.axes
        page = tf.pages[0]
        pixel_size = None
        try:
            xres = page.tags["XResolution"].value
            unit = page.tags.get("ResolutionUnit")
            if xres and xres[0]:
                px = xres[1] / xres[0]  # units per pixel
                unit_val = getattr(unit.value, "value", unit.value) if unit is not None else 1
                if tf.imagej_metadata and tf.imagej_metadata.get("unit") in ("micron", "um", "µm"):
                    pixel_size = px
                elif unit_val == 3:  # centimetre
                    pixel_size = px * 1e4
        except (KeyError, ZeroDivisionError, TypeError, AttributeError):
            pass
    height, width = shape[axes.index("Y")], shape[axes.index("X")]
    other = [n for a, n in zip(axes, shape) if a not in "YX"]
    if "S" in axes or "C" in axes:  # RGB samples or labelled channels
        channels = shape[axes.index("S" if "S" in axes else "C")]
    else:  # unlabelled extra axis (e.g. a plain (2, y, x) stack) = channels
        channels = other[0] if len(other) == 1 else 1
    return dict(width=width, height=height, channels=channels, dtype=str(series.dtype), pixel_size=pixel_size)


@dataclass
class AddResult:
    added: list[Path]  # new images now in the workspace
    already: list[Path]  # chosen files whose content was already in the workspace
    copied: list[Path]  # where copies were made (subset of added)
    batch: str | None
    folder: Path  # where copies go

    def message(self) -> str:
        parts = [f"{len(self.added)} image(s) added"]
        if self.copied:
            parts = [*parts[:1], f"copied to {_from_top(self.folder)}/"]
        if self.already:
            parts.append(f"{len(self.already)} already in the workspace")
        if self.batch:
            parts.append(f"batch {self.batch!r}")
        return ", ".join(parts) + "."


def _from_top(folder: Path) -> str:
    """raw/batches/NAME from an absolute path (for messages)."""
    parts = folder.parts
    return "/".join(parts[parts.index("raw") :]) if "raw" in parts else folder.name


def image_files_in(sources: list[Path]) -> list[Path]:
    """Image files among the given files and in the given folders (IRIS outputs and iris-data skipped)."""
    out: list[Path] = []
    for src in sources:
        src = Path(src)
        cands = [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.is_file())
        for p in cands:
            if p.suffix.lower() not in IMAGE_SUFFIXES or DATA_DIR in p.parts:
                continue
            if p.stem.endswith(DERIVED_SUFFIXES) or "_edited_" in p.stem or "_corrected_" in p.stem \
                    or p.stem.endswith("_for_counting"):  # fmt: skip
                continue
            out.append(p)
    seen, unique = set(), []
    for p in out:
        if p.resolve() not in seen:
            seen.add(p.resolve())
            unique.append(p)
    return unique


def safe_folder_name(name: str) -> str:
    keep = "".join(c if c.isalnum() or c in " -_." else "_" for c in name).strip(" .")
    return keep or "images"


def unique_path(p: Path) -> Path:
    """p, or p with _2, _3 ... before the suffix if a file of that name exists."""
    k, out = 1, p
    while out.exists():
        k += 1
        out = p.with_name(f"{p.stem}_{k}{p.suffix}")
    return out


def workspace_root(path: Path) -> Path | None:
    """The workspace a file or folder belongs to: the nearest folder at or above it with a
    iris.yaml or an iris-data/iris.db. None if there is none."""
    p = Path(path).resolve()
    if p.is_file() and p.name == SETTINGS_NAME:
        return p.parent
    start = p if p.is_dir() else p.parent
    for d in (start, *start.parents):
        if (d / SETTINGS_NAME).is_file() or (d / DATA_DIR / DB_NAME).is_file():
            return d
    return None


def open_workspace(path: Path) -> Workspace:
    """The workspace that a folder, its iris.yaml or one of its images belongs to."""
    root = workspace_root(path)
    if root is None:
        raise IrisError(
            f"{path} is not in an IRIS workspace. Make its folder one first: iris init FOLDER "
            "(or New... in the IRIS panel in the app)."
        )
    return Workspace(root)


def init_workspace(folder: Path, settings_from: Path | None = None, force: bool = False) -> Workspace:
    """Make a folder a workspace: iris.yaml (a copy of settings_from, else the template) and
    iris-data/. An existing iris.yaml is kept unless force."""
    from iris.config import load_config, workspace_template

    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise IrisError(f"folder not found: {folder}")
    target = folder / SETTINGS_NAME
    if target.exists() and not force and settings_from is not None:
        raise IrisError(f"{target} exists already (use --force to replace it).")
    if settings_from is not None:
        settings_from = Path(settings_from).resolve()
        raw, cfg, _ = load_config(settings_from)
        text = settings_from.read_text(encoding="utf-8")
        target.write_text(text, encoding="utf-8")
        from iris.settingsfile import remove_keys

        gone = remove_keys(target, ["input.images", "input.use_workspace_settings"], sections=("images",))
        if gone:
            log.info("Not copied from %s: %s (a workspace is every image in its folder; images: "
                     "are another workspace's single-image settings)", settings_from.name, ", ".join(gone))  # fmt: skip
    elif not target.exists() or force:
        target.write_text(workspace_template(), encoding="utf-8")
    from iris.modules.manager import ModuleManager

    ModuleManager(folder).ensure_files()  # iris-modules.yaml and .lock: IRIS's own module
    ws = Workspace(folder)
    ws.scan()
    return ws


def _relative_to(p: Path, base: Path) -> str:
    import os

    try:
        return Path(os.path.relpath(p.resolve(), base)).as_posix()
    except ValueError:  # another drive on Windows
        return p.resolve().as_posix()


def run_method(run) -> str:
    """The counting method of a run (runs from before 5.6: IRIS's own, hsv1-nuclei)."""
    from iris.modules.spec import DEFAULT_PIPELINE

    return getattr(run, "module", None) or DEFAULT_PIPELINE


class Workspace:
    def __init__(self, root: Path):
        from iris import __version__

        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise IrisError(f"workspace folder not found: {root}")
        self.data = self.root / DATA_DIR
        self.data.mkdir(exist_ok=True)
        self.db_path = self.data / DB_NAME
        self.settings_path = self.root / SETTINGS_NAME
        self.ignore_list = IgnoreList(self.root)
        from iris.modelpath import use_model_root

        use_model_root(self.root)  # its trained models (iris-data/models/...) are found from any folder
        self._doc_cache: tuple[tuple[int, int], dict] | None = None
        self._fold_database_levels()  # (before the upgrade drops the table that held them)
        # backs up and upgrades a database from an older IRIS; self.upgrade says what was done (or None)
        self.engine, self.upgrade = open_database(self.db_path, __version__)
        self._fold_input_images()
        self._organize_on_open()

    # ---- the settings file -------------------------------------------------------------------------
    @property
    def has_settings(self) -> bool:
        return self.settings_path.is_file()

    # ---- one look at the workspace -----------------------------------------------------------------
    @contextlib.contextmanager
    def one_look(self):
        """For as long as the block runs, in this thread: iris.yaml, the batches and each image's
        settings are worked out once and kept. Listing the images (status) asked for every image's
        settings three times and for the batches some ten times per image (0.8 s for 120 images, at
        every step of the app and every tool call of an assistant). Only for reading: nothing is
        changed inside the block."""
        if getattr(_LOOK, "ws", None) is self:
            yield
            return
        _LOOK.ws, _LOOK.kept = self, {}
        try:
            yield
        finally:
            _LOOK.ws, _LOOK.kept = None, None

    def _once(self, key, make):
        if getattr(_LOOK, "ws", None) is not self:
            return make()
        if key not in _LOOK.kept:
            _LOOK.kept[key] = make()
        return _LOOK.kept[key]

    def settings(self):
        """iris.yaml as validated settings. Raises IrisError if the workspace has none yet."""
        return self._once("settings", self._settings)

    def _settings(self):
        from iris.config import load_config

        if not self.has_settings:
            raise IrisError(
                f"{self.root.name} has no settings file ({SETTINGS_NAME}) yet. Create it: "
                f"iris init {self.root} --from <your settings file>, or open the folder in the app."
            )
        try:
            return load_config(self.settings_path)[1]
        except (ValueError, OSError) as e:
            raise IrisError(f"{self.settings_path} is invalid:\n{e}") from e

    def output_dir(self, cfg=None) -> Path:
        """processed/: where IRIS writes everything it makes from the images (iris.yaml's
        output.directory is used only by comparison runs: iris run --settings)."""
        from iris.layout import PROCESSED

        return self.root / PROCESSED

    def run_dir(self, stamp: str) -> Path:
        from iris.layout import PROCESSED, RUNS

        return self.root / PROCESSED / RUNS / stamp

    def image_folder(self, sha: str) -> Path:
        """processed/<batches/BATCH or unbatched>/<image name>/: an image's outputs and corrected masks."""
        from iris.layout import Organizer

        with self.session() as s:
            row = s.get(ImageRow, sha)
        if row is None or not row.path:
            raise IrisError(f"image {sha[:12]} is not in this workspace")
        return Organizer(self).image_folder(self.image_batches().get(sha), Path(row.path).name)

    def keep_previous_outputs(self, sha: str, org=None, method: str | None = None) -> None:
        """Before a run writes an image's new outputs: its current outputs move to previous/, and
        what was in previous/ (the run before) is zipped into previous_runs/<date_time>.zip.
        Corrected masks stay where they are. The database and run logs follow (iris.layout)."""
        from iris.layout import OUTPUT_SUFFIXES, PREVIOUS, PREVIOUS_RUNS, Organizer

        folder = self.method_folder(sha, method)
        if not folder.is_dir():
            return
        stem = self.image_folder(sha).name
        current = [folder / f"{stem}{s}" for s in OUTPUT_SUFFIXES if (folder / f"{stem}{s}").is_file()]
        if not current:
            return
        own = org is None  # (a run passes one Organizer for all its images and records once, at the end)
        org = org or Organizer(self)
        prev = folder / PREVIOUS
        older = sorted(p for p in prev.glob("*") if p.is_file()) if prev.is_dir() else []
        if older:
            org.archive(older, folder / PREVIOUS_RUNS / f"{self._run_stamp_of(sha, older)}.zip")
        for f in current:
            org.move("output", f, prev / f.name)
        if own:
            org._record()

    def _run_stamp_of(self, sha: str, files: list[Path]) -> str:
        """The date and time of the run that wrote these outputs of an image (for the zip's name)."""
        rels = {self.rel(f) for f in files}
        with self.session() as s:
            q = select(ResultRow, RunRow).join(RunRow, ResultRow.run_id == RunRow.run_id).where(ResultRow.sha256 == sha)
            stamps = [run.stamp for res, run in s.exec(q)
                      if {res.labels_path, res.table_path, res.excluded_path} & rels and run.stamp]  # fmt: skip
        if stamps:
            return max(stamps)
        newest = max(f.stat().st_mtime for f in files)
        return "unknown_" + dt.datetime.fromtimestamp(newest).strftime("%Y%m%d_%H%M%S")

    def organize(self, full: bool = False) -> list:
        """Move images and their outputs into raw/ and processed/ by batch (see iris.layout)."""
        from iris.layout import Organizer

        moves = Organizer(self).organize(full=full)
        self._doc_cache = None
        return moves

    def _organize_on_open(self) -> None:
        """The first time IRIS 5.1 opens a workspace: everything into raw/ and processed/."""
        from iris import safewrite
        from iris.db import Meta
        from iris.layout import LAYOUT_VERSION

        def done() -> bool:
            with self.session() as s:
                row = s.get(Meta, "layout")
                return row is not None and row.value == LAYOUT_VERSION

        if done():
            return
        # (one process at a time, as for scan: another one may be opening it for the first time too)
        with safewrite.one_at_a_time(self.root / DATA_DIR / "scan.running", wait_s=600.0, stale_s=60.0):
            if done():
                return
            self.scan(organize=False)
            moves = self.organize(full=True)
            with self.session() as s:
                s.merge(Meta(key="layout", value=LAYOUT_VERSION))
                s.commit()
        if moves:
            log.warning("Workspace %s organized into raw/ and processed/ by batch: %d file(s) moved "
                        "(listed in iris-data/moves.csv).", self.root.name, len(moves))  # fmt: skip

    def images(self, cfg=None) -> list[Path]:
        """The workspace's images: every image in the folder except those in .irisignore."""
        return self.image_files()

    def _fold_database_levels(self) -> None:
        """IRIS 4.2 to 4.4 kept batch and image settings (and 4.2 workspace settings) in the database;
        IRIS 5.0 keeps them in iris.yaml. Copied here before the database upgrade removes them."""
        import json
        import sqlite3

        if not self.db_path.is_file():
            return
        con = sqlite3.connect(self.db_path)
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "level_settings" not in tables:
                return
            rows = con.execute("SELECT level, target, overrides, reason, updated_by, updated_at FROM level_settings")
            rows = [(lv, t, json.loads(o) if o else {}, r, by, at) for lv, t, o, r, by, at in rows]
            cols = [c[1] for c in con.execute("PRAGMA table_info(batches)")]
            notes = dict(con.execute("SELECT name, note FROM batches WHERE note IS NOT NULL")) if "note" in cols else {}
            paths = dict(con.execute("SELECT sha256, path FROM images")) if "images" in tables else {}
        finally:
            con.close()
        if not rows and not notes:
            return
        from iris.levels import nest
        from iris.settingsfile import set_entry, set_values

        if not self.has_settings:  # nowhere to put them: keep a copy next to the database
            dump = {"batches": {}, "images": {}}
            for lv, t, o, r, _by, _at in rows:
                key = "batches" if lv == "batch" else "images" if lv == "image" else "workspace"
                dump.setdefault(key, {})[paths.get(t, t) if lv == "image" else t] = {"reason": r, **nest(o)}
            out = self.data / "settings_from_database.yaml"
            out.write_text(yaml.safe_dump(dump, sort_keys=False), encoding="utf-8")
            log.warning("This workspace has no iris.yaml: its batch and image settings were saved to %s", out)
            return
        for lv, t, o, r, by, at in rows:
            if lv == "workspace" and o:
                set_values(self.settings_path, o)
            elif lv == "batch":
                set_entry(self.settings_path, "batches", t, {"note": notes.pop(t, None)}, nest(o))
            elif lv == "image":
                info = {"reason": r, "by": by, "date": (at or "")[:10] or None}
                set_entry(self.settings_path, "images", paths.get(t, t), info, nest(o))
        for name, note in notes.items():  # batches with a note and no settings
            set_entry(self.settings_path, "batches", name, {"note": note}, {})
        log.warning("Batch and image settings moved from the database into %s (IRIS 5.0).", self.settings_path.name)

    def _fold_input_images(self) -> None:
        """IRIS 5.0 removed input.images: a workspace is every image in its folder. An old list of
        images becomes .irisignore lines for the other images, so the workspace keeps the same images."""
        if not self.has_settings:
            return
        from iris.settingsfile import read, remove_keys

        try:
            raw = read(self.settings_path)
        except (OSError, yaml.YAMLError):
            return
        inp = raw.get("input") if isinstance(raw, dict) else None
        if not isinstance(inp, dict) or not ({"images", "use_workspace_settings"} & set(inp)):
            return
        patterns = [Path(p).as_posix() for p in inp.get("images") or []]
        if patterns:
            import fnmatch

            files = self.image_files()

            def listed(p: Path) -> bool:
                return any(fnmatch.fnmatch(self.rel(p), q) or fnmatch.fnmatch(p.as_posix(), q) for q in patterns)

            keep = [p for p in files if listed(p)]
            if keep:  # (a list matching nothing here leaves every image in)
                left_out = self.ignore([p for p in files if p not in keep])
                log.warning("input.images is gone (IRIS 5.0): %d other image(s) of the folder are now in "
                            ".irisignore", len(left_out))  # fmt: skip
        try:
            remove_keys(self.settings_path, ["input.images", "input.use_workspace_settings"])
        except (ValueError, OSError) as e:  # an invalid iris.yaml: say so where it is used
            log.warning("could not update %s: %s", self.settings_path.name, e)

    @classmethod
    def from_db(cls, db_path: Path) -> Workspace:
        return cls(Path(db_path).resolve().parent.parent)

    def session(self) -> Session:
        return Session(self.engine, expire_on_commit=False)

    # ---- paths: relative inside the workspace, absolute outside --------------------------------
    def rel(self, p: Path | str) -> str:
        p = Path(p).resolve()
        try:
            return p.relative_to(self.root).as_posix()
        except ValueError:
            return str(p)

    def abs(self, s: str | None) -> Path | None:
        if not s:
            return None
        p = Path(s)
        return p if p.is_absolute() else self.root / p

    def folder(self, name: str) -> Path:
        d = self.data / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ---- scanning ------------------------------------------------------------------------------
    def image_files(self, include_ignored: bool = False) -> list[Path]:
        """Every image below the folder (IRIS's own outputs left out), without the ignored ones
        unless include_ignored."""
        from iris.layout import PROCESSED

        out = []
        for p in sorted(self.root.rglob("*")):
            parts = p.relative_to(self.root).parts
            if p.suffix.lower() not in IMAGE_SUFFIXES or DATA_DIR in parts or parts[0] in (PROCESSED, "modules"):
                continue
            if p.stem.endswith(DERIVED_SUFFIXES) or "_edited_" in p.stem or "_corrected_" in p.stem:
                continue
            out.append(p)
        if include_ignored:
            return out
        keep = set(self.ignore_list.filter([self.rel(p) for p in out]))
        return [p for p in out if self.rel(p) in keep]

    # ---- ignored images ------------------------------------------------------------------------
    def is_ignored(self, path: Path | str) -> bool:
        return self.ignore_list.is_ignored(self.rel(path))

    def ignored_shas(self) -> set[str]:
        """The indexed images that .irisignore leaves out."""
        rules = self.ignore_list.rules()
        if not rules:
            return set()
        with self.session() as s:
            rows = s.exec(select(ImageRow.sha256, ImageRow.path)).all()
        return {sha for sha, path in rows if path and self.ignore_list.is_ignored(path, rules)}

    def _ignore_targets(self, paths: list[Path | str]) -> list[str]:
        out = []
        for p in paths:
            p = self.current_path(Path(p) if Path(p).is_absolute() else (Path.cwd() / p))
            rel = self.rel(p)
            if Path(rel).is_absolute():
                raise IrisError(f"{p} is not inside the workspace {self.root}")
            out.append(rel + "/" if p.is_dir() else rel)
        return out

    def ignore(self, paths: list[Path | str]) -> list[str]:
        """Leave images (or whole folders) out of the workspace: they are written to .irisignore.
        What IRIS knows about them is kept. Returns the paths newly ignored."""
        return self.ignore_list.ignore(self._ignore_targets(paths))

    def unignore(self, paths: list[Path | str]) -> list[str]:
        """Bring ignored images (or folders) back. Returns the paths brought back."""
        return self.ignore_list.unignore(self._ignore_targets(paths))

    # ---- deleting images --------------------------------------------------------------------------
    def delete_images(self, shas: list[str]) -> Path:
        """Take images out of the workspace for good, recoverably: each image's raw file and its
        folder under processed/ (outputs, corrected masks, earlier runs) move to
        iris-data/deleted/<date_time>/ (same paths below it), with deleted.json holding everything
        the database and iris.yaml knew about them (batch, own settings, corrected masks,
        results). The images then leave the database, iris.yaml and .irisignore.
        Runs and model versions are kept. Returns the folder they went to.
        (To leave an image out but keep it in place: ignore it instead.)"""
        import json

        from iris import __version__
        from iris.layout import Organizer

        shas = list(dict.fromkeys(shas))
        with self.session() as s:
            rows = {sha: s.get(ImageRow, sha) for sha in shas}
        missing = [sha[:12] for sha, r in rows.items() if r is None]
        if missing:
            raise IrisError(f"not in this workspace: {', '.join(missing)}")
        dest = self.data / "deleted" / dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        dest = unique_path(dest)
        batches = self.image_batches()
        org = Organizer(self)
        record = {"deleted_at": now(), "iris_version": __version__, "images": []}
        for sha, row in rows.items():
            folder = self.image_folder(sha)
            with self.session() as s:
                entry = {
                    "sha256": sha, "path": row.path, "name": row.name, "batch": batches.get(sha),
                    "settings": self.level_settings("image", sha), "reason": self.level_reason(sha),
                    # (manual counts made with IRIS before 5.11: kept with the record)
                    "counts": [c.model_dump() for c in s.exec(select(CountRow).where(CountRow.sha256 == sha))],
                    "masks": [m.model_dump() for m in s.exec(select(MaskRow).where(MaskRow.sha256 == sha))],
                    "results": [r.model_dump() for r in s.exec(select(ResultRow).where(ResultRow.sha256 == sha))],
                }  # fmt: skip
            record["images"].append(entry)
            if self.has_settings and entry["settings"]:
                self.set_level_settings("image", sha, {})
            if row.path and self.is_ignored(row.path):
                self.ignore_list.unignore([row.path])
            src = self.abs(row.path) if row.path else None
            if src is not None and src.is_file():
                org.move("deleted", src, dest / row.path)
            if folder.is_dir():
                org.move("deleted", folder, dest / self.rel(folder))
            with self.session() as s:
                for table in (CountRow, MaskRow, ResultRow, ImageBatchRow):
                    for r in s.exec(select(table).where(table.sha256 == sha)):
                        s.delete(r)
                s.delete(s.get(ImageRow, sha))
                s.commit()
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "deleted.json").write_text(json.dumps(record, indent=1, default=str), encoding="utf-8")
        org._record()
        log.info("Deleted %d image(s) from %s; kept in %s", len(rows), self.root, dest)
        return dest

    def scan(self, organize: bool = True) -> dict[str, int]:
        """Index images, run outputs and manual_counts CSVs below the folder (unchanged files are
        skipped), then put new images into raw/ by batch (organize).

        One process at a time: the app and the assistant's connection both look for new images when
        they open a workspace. Together, each found the files the other was moving into raw/, or
        added an image the other had just added, and one stopped with an error."""
        from iris import safewrite

        with safewrite.one_at_a_time(self.root / DATA_DIR / "scan.running", wait_s=600.0, stale_s=60.0):
            return self._scan(organize)

    def _scan(self, organize: bool = True) -> dict[str, int]:
        n_img = n_runs = 0
        with self.session() as s:
            known = {r.path: r for r in s.exec(select(ImageRow))}
            moved: list[tuple[str, str]] = []
            for p in self.image_files(include_ignored=True):  # (indexed, so the app can bring them back)
                try:
                    st = p.stat()
                except FileNotFoundError:
                    continue  # (moved or deleted since the folder was listed: the next look finds it)
                k = known.get(self.rel(p))
                if k and k.size_bytes == st.st_size and k.mtime == st.st_mtime:
                    continue
                try:
                    meta = image_metadata(p)
                except Exception as e:  # noqa: BLE001  (not a readable image: skip it)
                    log.warning("skipped %s: %s", p, e)
                    continue
                sha = file_sha256(p)
                before = s.get(ImageRow, sha)
                if (
                    before is not None
                    and before.path
                    and before.path != self.rel(p)
                    and not self.abs(before.path).is_file()
                ):
                    moved.append((before.path, self.rel(p)))  # a moved or renamed image keeps its own settings
                s.merge(ImageRow(sha256=sha, path=self.rel(p), name=p.name, size_bytes=st.st_size,
                                 mtime=st.st_mtime, seen_at=now(), **meta))  # fmt: skip
                n_img += 1
            s.commit()
        if moved and self.has_settings:
            from iris.settingsfile import rename_entry

            for old, new in moved:
                rename_entry(self.settings_path, "images", old, new)
        logs = set(self.root.rglob("run_log_*.yaml"))
        for log_file in sorted(logs):
            n_runs += self._index_run(log_file)
        if organize:
            self.organize()
        return {"images": n_img, "runs": n_runs}

    def current_path(self, path: Path | str) -> Path:
        """Where an image or output is now: the path itself if it exists, else where IRIS moved
        it (iris-data/moves.csv; e.g. a path typed before IRIS put the image into raw/)."""
        p = Path(path)
        if p.exists():
            return p
        moves_csv = self.data / "moves.csv"
        if not moves_csv.is_file():
            return p
        import csv

        with moves_csv.open(encoding="utf-8", newline="") as fh:
            moved = {r["from"]: r["to"] for r in csv.DictReader(fh)}
        rel = self.rel(p if p.is_absolute() else Path.cwd() / p)
        seen = set()
        while rel in moved and rel not in seen:
            seen.add(rel)
            rel = moved[rel]
        return self.abs(rel) or p

    def sha_of(self, path: Path | str) -> str:
        """The image a path names (even one IRIS has moved since), as its SHA-256."""
        p = self.current_path(path)
        sha = self._sha_for(str(p))
        if sha is None:
            raise IrisError(f"image not found: {path}")
        return sha

    def _sha_for(self, path: str) -> str | None:
        p = Path(path)
        with self.session() as s:
            row = s.exec(select(ImageRow).where(ImageRow.path == self.rel(p))).first()
        if row:
            return row.sha256
        return file_sha256(p) if p.is_file() else None

    def record_run(self, log_file: Path) -> int:
        """Record a run from its run log (also done by scan for logs inside the folder)."""
        return self._index_run(Path(log_file))

    def _index_run(self, log_file: Path) -> int:
        run_id = self.rel(log_file)
        with self.session() as s:
            if s.get(RunRow, run_id) is not None:
                return 0
        try:
            rl = yaml.safe_load(log_file.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as e:
            log.warning("skipped %s: %s", log_file, e)
            return 0
        run, seg = rl.get("run", {}), (rl.get("final_config") or {}).get("segmentation", {})
        if run.get("comparison"):
            return 0  # a comparison run (iris run --settings): not the images' results
        model = seg.get("stardist_model") if seg.get("method") == "stardist" else seg.get("cellpose_model")
        rows = []
        from iris.compat import modern_keys

        for d in rl.get("images") or []:
            d = modern_keys(d)  # (run logs from before 5.10: n_infected)
            if "n_nuclei" not in d:
                continue
            sha = self._sha_for(d["image"])
            if sha is None:
                continue
            outs = d.get("outputs", {})
            rows.append(
                ResultRow(
                    run_id=run_id, sha256=sha, image=d["image"], n_nuclei=d["n_nuclei"], n_icp8_pos=d["n_icp8_pos"],
                    n_nuclei_low=d.get("n_nuclei_low"), n_nuclei_high=d.get("n_nuclei_high"),
                    n_icp8_pos_low=d.get("n_icp8_pos_low"), n_icp8_pos_high=d.get("n_icp8_pos_high"),
                    qc_flags=", ".join(d.get("qc_flags") or []),
                    labels_path=self.rel(outs["labels"]) if outs.get("labels") else None,
                    excluded_path=self.rel(outs["excluded_labels"]) if outs.get("excluded_labels") else None,
                    table_path=self.rel(outs["table"]) if outs.get("table") else None,
                    settings_hash=d.get("settings_hash"),
                )
            )  # fmt: skip
        with self.session() as s:
            s.add(RunRow(run_id=run_id, out_dir=self.rel(log_file.parent), stamp=run.get("timestamp"),
                         status=run.get("status"), config_path=(rl.get("config_file") or {}).get("path"),
                         method=seg.get("method"), model=model, iris_version=run.get("version"),
                         log_path=self.rel(log_file), module=run.get("method_module"),
                         pins=run.get("pins")))  # fmt: skip
            for r in rows:
                s.merge(r)
            s.commit()
        return 1

    # ---- what the app shows ----------------------------------------------------------------------
    def status(self, method: str | None = None, only: list[str] | None = None) -> list[dict[str, Any]]:
        """One row per image for one counting method (default: the active one): metadata, that
        method's latest result and state, and corrected masks. only: just these images (their
        sha256): the open image's row is asked for at every step of the app."""
        with self.one_look():
            return self._status(method, only)

    def sha_named(self, image: str) -> str | None:
        """The sha256 of the image with this file name or path in the workspace (None: there is none).
        Asked straight from the database: an assistant names an image in every call it makes."""
        with self.session() as s:
            for col in (ImageRow.name, ImageRow.path):
                row = s.exec(select(ImageRow.sha256).where(col == image).order_by(ImageRow.path)).first()
                if row:
                    return row
        return None

    def _status(self, method: str | None, only: list[str] | None) -> list[dict[str, Any]]:
        method = method or self.active_method()
        with self.session() as s:
            images = s.exec(select(ImageRow).order_by(ImageRow.path)).all()
            if only is not None:
                images = [im for im in images if im.sha256 in set(only)]
            latest: dict[str, tuple] = {}
            q = select(ResultRow, RunRow).join(RunRow, ResultRow.run_id == RunRow.run_id).order_by(RunRow.stamp)
            for res, run in s.exec(q):
                if run_method(run) == method:
                    latest[res.sha256] = (res, run)  # later runs overwrite earlier ones: the latest wins
            masks = dict(s.exec(select(MaskRow.sha256, func.count()).group_by(MaskRow.sha256)).all())
            approvals: dict[str, list[bool]] = {}  # per image: is each of its corrected masks approved, oldest first
            said: dict[str, dict] = {}  # per image: what its latest approved corrected mask says
            for m in s.exec(select(MaskRow).order_by(MaskRow.id)):
                approvals.setdefault(m.sha256, []).append(bool(m.approved_at))
                if m.approved_at:
                    said[m.sha256] = dict(m.counts or {"nuclei": m.n_nuclei})
            reviewed = {r.sha256: r.run_id for r in s.exec(select(ReviewRow).where(ReviewRow.method == method))}
            batches = self.image_batches()
        own = {  # images with settings of their own (metadata alone does not count)
            k
            for k, e in (self._levels().get("images") or {}).items()
            if set(e or {}) - {"metadata", "reason", "by", "date"}
        }
        ignored = self.ignored_shas()
        stains = self.stains([im.sha256 for im in images if im.sha256 not in ignored])
        meta = self.metadata([im.sha256 for im in images if im.sha256 not in ignored])
        confirmed = self.channels_chosen([im.sha256 for im in images if im.sha256 not in ignored])
        rows = []
        for im in images:
            res, run = latest.get(im.sha256, (None, None))
            why = None
            if im.sha256 in ignored:
                state = "ignored"  # in .irisignore: not run, counted, tuned or trained on
            elif res is None:
                state = "not run"
            else:
                # (5.14: an image's results belong to the settings it was run with, which are its own;
                # nothing another image or iris.yaml does makes them out of date)
                state = "up to date"
            rows.append(
                {
                    "name": im.name,
                    "path": im.path,
                    "sha256": im.sha256,
                    "size": f"{im.width}x{im.height}x{im.channels}",
                    "segmented": run.stamp if run else None,
                    "method": run.method if run else None,  # (the segmentation: stardist, classical)
                    "counting_method": method,
                    "n_nuclei": res.n_nuclei if res else None,  # (of the method's latest run)
                    "n_icp8_pos": res.n_icp8_pos if res else None,
                    # what its approved corrected mask says, if it has one ({"nuclei", "icp8_pos", "vrc"}; the
                    # last two once its results have been worked out): what the image's numbers are
                    "approved_counts": said.get(im.sha256),
                    "qc_flags": res.qc_flags if res else None,
                    "edited_masks": masks.get(im.sha256, 0),
                    "batch": batches.get(im.sha256),
                    # its processing settings are its own (it was run or saved by itself: settings.yaml)
                    "own_settings": im.path in own or self.image_settings_file(im.sha256, method).is_file(),
                    # e.g. "dapi, icp8, vimentin": the stains a person chose (None until then: nothing is guessed)
                    "stains": stains.get(im.sha256) if confirmed.get(im.sha256) else None,
                    "metadata": meta.get(im.sha256, {}),  # e.g. {"viral_strain": "KOS", "moi": 1}
                    # the masks its numbers are made from (review()): approved (corrected) | approved (automatic)
                    # | not reviewed | None (not run); review_draft: a newer correction waits for approval
                    "review": (
                        "approved (corrected)"
                        if any(approvals.get(im.sha256, []))
                        else None
                        if res is None
                        else "approved (automatic)"
                        if reviewed.get(im.sha256) == res.run_id
                        else "not reviewed"
                    ),
                    "review_draft": bool(approvals.get(im.sha256)) and not approvals[im.sha256][-1],
                    # a person chose its channels (or it was counted before IRIS 7, with iris.yaml's)
                    "channels_ok": bool(confirmed.get(im.sha256)),
                    "state": state,  # up to date (run) | not run | ignored
                    "why": why,  # why it is out of date: its settings, or the counting module, changed
                }
            )
        return rows

    def _counting_module_pin(self, method: str) -> dict | None:
        """The counting module's pin in the lock now (None if unknown)."""
        from iris.modules.manager import ModuleManager
        from iris.modules.pins import module_pin
        from iris.modules.spec import method_module

        try:
            lock = ModuleManager(self.root).lock_file()
        except (IrisError, ValueError):
            return None
        name = method_module(method)
        return module_pin(lock.modules[name]) if lock and name in lock.modules else None

    def image(self, sha: str) -> dict[str, Any]:
        """Everything known about one image (for its summary page)."""
        with self.session() as s:
            im = s.get(ImageRow, sha)
            if im is None:
                raise IrisError(f"image {sha[:12]} is not in this workspace")
            q = (
                select(ResultRow, RunRow)
                .join(RunRow, ResultRow.run_id == RunRow.run_id)
                .where(ResultRow.sha256 == sha)
                .order_by(RunRow.stamp)
            )
            results = [
                {**r.model_dump(), "stamp": run.stamp, "method": run.method, "model": run.model,
                 "config_path": run.config_path, "counting_method": run_method(run)}
                for r, run in s.exec(q)
            ]  # fmt: skip
            masks = [m.model_dump() for m in s.exec(select(MaskRow).where(MaskRow.sha256 == sha).order_by(MaskRow.id))]
        return {"image": im.model_dump(), "results": results, "masks": masks}

    def run_pins(self, run_id: str) -> dict | None:
        """What made a run's results, pinned (iris.modules.pins); None for runs before 5.7.4."""
        with self.session() as s:
            row = s.get(RunRow, run_id)
        return row.pins if row is not None else None

    def image_path(self, sha: str) -> Path:
        return self.abs(self.image(sha)["image"]["path"])

    # ---- edited masks --------------------------------------------------------------------------------
    def save_mask(
        self,
        sha: str,
        labels: np.ndarray,
        edited_by: str | None = None,
        from_run: str | None = None,
        note=None,
        vrc: dict | None = None,
        approve: bool = True,
        vrc_labels: np.ndarray | None = None,
        under: np.ndarray | None = None,
        marker: np.ndarray | None = None,
        replace_draft: bool = False,
    ) -> Path:
        """Save a hand-edited mask as a new file (earlier versions are kept) and record it, with the
        person's ICP8 marks ({label: True for ICP8+, False for ICP8-}; unmarked nuclei: IRIS's call).
        approve=False saves a draft: kept and shown in the editor, but statistics, analyses and
        training go on using the last approved masks until it is approved (approve()).
        vrc_labels: the VRC mask that goes with it (each VRC under its nucleus's label), saved beside
        it; a nucleus is then VRC+ exactly when it has pixels there. None: IRIS finds the VRCs.
        under: the parts of nuclei hidden beneath others (iris.overlap), saved beside it when there
        are any. marker: the marker mask (e.g. Vimentin) as corrected, saved beside it.
        replace_draft: when the image's latest mask is a draft by the same editor, write over it
        instead of adding a version (an agent's many small edits: iris.agentwork)."""
        from iris.corrected import clean_marks

        name = Path(self.image(sha)["image"]["name"]).stem
        d = self.image_folder(sha)
        d.mkdir(parents=True, exist_ok=True)
        with self.session() as s:
            rows = s.exec(select(MaskRow).where(MaskRow.sha256 == sha)).all()
            k = 1 + len(rows)
            last = max(rows, key=lambda r: r.id or 0) if rows else None
        from iris.layout import unique_path as unique

        by_now = edited_by or default_counter_name()
        over = None  # the draft that is written over
        if replace_draft and not approve and last is not None and not last.approved_at and last.edited_by == by_now:
            old = self.abs(last.path)
            if old is not None and Path(old).is_file():
                over = last.id
        path = Path(self.abs(last.path)) if over is not None else unique(d / f"{name}_corrected_{k}.tif")
        if over is not None:  # (what belonged to the version written over)
            from iris import overlap as _overlap
            from iris.corrected import frozen_file as _frozen
            from iris.corrected import marker_file as _marker

            for stale in (path.with_name(path.stem + "_vrc.tif"), _frozen(path), _marker(path), _overlap.sidecar(path)):
                Path(stale).unlink(missing_ok=True)
        tifffile.imwrite(path, np.asarray(labels).astype(np.uint16))
        vrc_file = None
        if vrc_labels is not None:
            vrc_file = path.with_name(path.stem + "_vrc.tif")
            own = np.asarray(vrc_labels) == np.asarray(labels)  # (inside its own nucleus, on top or under)
            if under is not None and np.size(under):
                own |= (np.asarray(under) == np.asarray(vrc_labels)[None]).any(0) & (np.asarray(vrc_labels) > 0)
            keep = np.where(own, vrc_labels, 0)
            tifffile.imwrite(vrc_file, np.asarray(keep).astype(np.uint16))
        from iris import overlap
        from iris.corrected import marker_file

        overlap.save(path, np.asarray(labels), under)
        self._keep_settings_with(sha, self.mask_settings_file(path))  # the exact settings these masks were made with
        if marker is not None:
            tifffile.imwrite(marker_file(path), (np.asarray(marker) > 0).astype(np.uint8))
        n = overlap.n_nuclei(np.asarray(labels), under)
        with self.session() as s:
            by = edited_by or default_counter_name()
            marks = {str(k): v for k, v in clean_marks(vrc, labels).items()} or None
            when = now()
            row = s.get(MaskRow, over) if over is not None else None
            if row is not None:
                row.edited_at, row.n_nuclei, row.vrc, row.counts = when, n, marks, None
                row.vrc_path = self.rel(vrc_file) if vrc_file is not None else None
                s.add(row)
            else:
                s.add(MaskRow(sha256=sha, path=self.rel(path), from_run=from_run, edited_by=by, edited_at=when,
                              n_nuclei=n, note=note, vrc=marks, approved_by=by if approve else None,
                              vrc_path=self.rel(vrc_file) if vrc_file is not None else None,
                              approved_at=when if approve else None))  # fmt: skip
            s.commit()
        try:  # its numbers are made now, once, and kept beside it (corrected.frozen_file)
            from iris.corrected import freeze
            from iris.io import load_channels

            freeze({"path": path, "vrc": vrc}, load_channels(self.image_path(sha)), self.resolve(sha).cfg, vrc_file)
        except (IrisError, ValueError, OSError, IndexError) as e:
            log.warning("The corrected mask's table could not be made now (made when first shown): %s", e)
        return path

    def corrected_mask(self, sha: str, drafts: bool = False) -> dict[str, Any] | None:
        """The image's latest approved corrected mask: {path, number, edited_by, edited_at, vrc (marks),
        approved_by, approved_at}, or None. drafts=True: the latest one, approved or not (the editor)."""
        from iris.corrected import clean_marks

        masks = self.image(sha)["masks"]
        numbered = [(k + 1, m) for k, m in enumerate(masks) if drafts or m.get("approved_at")]
        if not numbered:
            return None
        k, m = numbered[-1]
        return {**m, "path": self.abs(m["path"]), "number": k, "vrc": clean_marks(m.get("vrc"))}

    # ---- channels confirmed: a person said each stain is in its channel -----------------------------
    CHANNELS = "(channels)"  # reviews.method of a channel confirmation; reviews.run_id: the channels confirmed

    def _channel_key(self, sha: str, base=None) -> str | None:
        """The image's channel assignment as one text (what a confirmation is for); None without valid settings."""
        try:
            inp = self.resolve(sha, base).cfg.input
        except (IrisError, ValueError):
            return None
        named = ",".join(f"{k}={v}" for k, v in sorted(inp.stains.items()))
        return f"dapi={inp.dapi_channel};icp8={inp.vrc_channel};marker={inp.neuron_channel};{named}"

    def confirm_channels(self, shas: list[str], by: str | None = None) -> int:
        """Record that a person checked these images' channels (each stain is in the channel the settings
        name). It holds until an image's channels are set differently. Returns how many were confirmed."""
        by = by or default_counter_name()
        n = 0
        with self.session() as s:
            for sha in shas:
                key = self._channel_key(sha)
                if key is None:
                    continue
                row = s.get(ReviewRow, (sha, self.CHANNELS)) or ReviewRow(sha256=sha, method=self.CHANNELS)
                row.run_id, row.approved_by, row.approved_at = key, by, now()
                s.add(row)
                n += 1
            s.commit()
        return n

    def channels_confirmed(self, shas: list[str]) -> dict[str, bool]:
        """Whether each image's channels, as they are set now, were confirmed by a person."""
        try:
            base = self.settings()
        except IrisError:
            return {}
        with self.session() as s:
            rows = {r.sha256: r.run_id for r in s.exec(select(ReviewRow).where(ReviewRow.method == self.CHANNELS))}
        return {sha: sha in rows and rows[sha] == self._channel_key(sha, base) for sha in shas}

    def channels_chosen(self, shas: list[str]) -> dict[str, bool]:
        """Whether a person chose each image's channels: only then is it counted (IRIS 7: no stain
        is guessed from a file's name or its channel names, and iris.yaml gives no starting
        channels). An image counted before IRIS 7 keeps the channels it was counted with."""
        ok = self.channels_confirmed(shas)
        with self.session() as s:
            counted = set(s.exec(select(ResultRow.sha256)).all())
        return {sha: bool(ok.get(sha)) or sha in counted for sha in shas}

    def unchosen(self, shas: list[str]) -> list[str]:
        """The names of the images among these whose channels nobody has chosen yet."""
        ok = self.channels_chosen(shas)
        return [self.image(s)["image"]["name"] for s in shas if not ok.get(s)]

    MARKERS = "markers.json"  # iris-data/: every stain name used in this workspace (the lists to choose from)
    FIXED_STAINS = ("dapi", "icp8")  # (always offered: IRIS's own counting needs both)

    def markers(self) -> list[str]:
        """Every stain name this workspace knows, for choosing an image's stains from: dapi, icp8, then
        the names registered when stains were saved and those in any image's settings."""
        import json

        names: set[str] = set()
        f = self.root / DATA_DIR / self.MARKERS
        try:
            names |= {str(n) for n in json.loads(f.read_text(encoding="utf-8"))} if f.is_file() else set()
        except (OSError, ValueError):
            pass
        try:
            for r in self.status():
                names |= {n for n in str(r.get("stains") or "").split(", ") if n and r["state"] != "ignored"}
        except (IrisError, ValueError):
            pass
        return [*self.FIXED_STAINS, *sorted(n for n in names if n not in (*self.FIXED_STAINS, "vrc", "marker", "none"))]

    def register_markers(self, names) -> None:
        """Add stain names to the workspace's list (they are offered for the next image)."""
        import json

        new = sorted({str(n).strip().lower() for n in names if str(n).strip()} - set(self.FIXED_STAINS))
        if not new:
            return
        f = self.root / DATA_DIR / self.MARKERS
        try:
            old = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []
        except (OSError, ValueError):
            old = []
        f.parent.mkdir(parents=True, exist_ok=True)
        safewrite.write_text(f, json.dumps(sorted(set(old) | set(new)), indent=1))

    def set_stains(
        self, shas: list[str], stains: dict[str, int], marker: str | dict[str, str | None] | None = None,
        reason: str | None = None, by: str | None = None,
    ) -> list[str]:  # fmt: skip
        """A person says which stain is in which channel of these images: {"dapi": 2, "icp8": 1,
        "vimentin": 0} (dapi and icp8 are needed; a channel left out is not used). marker: the stain
        the marker mask is made from (None: no marker mask; or {image: stain or None}, each image its
        own). The choice is recorded as theirs (by),
        the names are added to the workspace's list, and the images can be counted from now on."""
        from iris.config import InputConfig

        named = {str(k).strip().lower(): v for k, v in stains.items()}
        if missing := [n for n in self.FIXED_STAINS if n not in named]:
            raise IrisError(f"Say which channel holds {' and '.join(missing)}: IRIS's counting needs both.")
        if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in named.values()):
            raise IrisError("A channel is a number from 0 (the first channel of the file).")
        if len(set(named.values())) != len(named):
            raise IrisError("Each stain needs its own channel.")
        if "none" in named:  # (what the app's list calls a channel without a stain)
            raise IrisError("none is not a stain's name: a channel that was not stained is left out.")
        other = {k: v for k, v in named.items() if k not in self.FIXED_STAINS}
        markers = {sha: marker.get(sha) if isinstance(marker, dict) else marker for sha in shas}
        markers = {sha: str(m).strip().lower() if m is not None else None for sha, m in markers.items()}
        if any(m is not None and m not in other for m in markers.values()):
            raise IrisError(f"The marker mask's stain is one of the other stains chosen ({', '.join(other) or 'none'})")
        try:
            InputConfig.model_validate({"stains": other})
        except ValueError as e:
            errors = getattr(e, "errors", None)
            text = str(errors()[0].get("msg", e)) if callable(errors) and errors() else str(e)
            raise IrisError(text.removeprefix("Value error, ")) from e
        from iris.io import load_channels

        for sha in shas:
            n = len(load_channels(self.image_path(sha)))
            if max(named.values()) >= n:
                raise IrisError(f"{self.image(sha)['image']['name']} has {n} channel(s): 0 to {n - 1}.")
        said = []
        for m in dict.fromkeys(markers.values()):
            said += self.set_channels(
                [sha for sha in shas if markers[sha] == m], "image", named["dapi"], named["icp8"],
                other[m] if m else None, reason=reason or "stains chosen for this image", stains=other,
            )  # fmt: skip
        self.confirm_channels(shas, by=by)
        self.register_markers(other)
        return said

    # ---- review: a person approves the masks an image's numbers are made from ----------------------
    def review(self, sha: str, method: str | None = None) -> dict[str, Any]:
        """Where an image's masks stand for a counting method (default: the one shown):
        {"state": "approved" | "not reviewed" | "not run", "basis": "corrected" | "automatic" | None (what
        statistics and analyses use now), "draft": a newer correction waits for approval, "by", "at",
        "text": for people}. Approved corrected masks come first; else the method's automatic masks,
        approved if a person approved them as that run made them."""
        method = method or self.active_method()
        info = self.image(sha)
        masks = info["masks"]
        approved = [(k + 1, m) for k, m in enumerate(masks) if m.get("approved_at")]
        draft = bool(masks) and not masks[-1].get("approved_at")
        runs = [r for r in info["results"] if r.get("counting_method") == method]
        note = f"; corrected mask {len(masks)} is a draft (approve it to use it)" if draft else ""
        if approved:
            k, m = approved[-1]
            return {"state": "approved", "basis": "corrected", "draft": draft, "by": m.get("approved_by"),
                    "at": m.get("approved_at"),
                    "text": f"approved: corrected mask {k} ({m.get('approved_by') or '?'}){note}"}  # fmt: skip
        if not runs:
            return {"state": "not run", "basis": None, "draft": draft, "by": None, "at": None,
                    "text": "not counted yet" + note}  # fmt: skip
        with self.session() as s:
            row = s.get(ReviewRow, (sha, method))
        if row is not None and row.run_id == runs[-1].get("run_id"):
            return {"state": "approved", "basis": "automatic", "draft": draft, "by": row.approved_by,
                    "at": row.approved_at,
                    "text": f"approved: the automatic masks ({row.approved_by or '?'}){note}"}  # fmt: skip
        again = " (run again since they were approved)" if row is not None else ""
        return {"state": "not reviewed", "basis": "automatic", "draft": draft, "by": None, "at": None,
                "text": f"not reviewed: the automatic masks are used{again}{note}"}  # fmt: skip

    def approve(self, sha: str, by: str | None = None, method: str | None = None) -> str:
        """Approve the image's masks: its latest correction if it has one (a draft becomes the masks in
        use), else the counting method's automatic masks as its latest run made them. Returns what
        was approved, for people."""
        method = method or self.active_method()
        by = by or default_counter_name()
        info = self.image(sha)
        name = info["image"]["name"]
        if info["masks"]:
            last = info["masks"][-1]
            if not last.get("approved_at"):
                with self.session() as s:
                    row = s.get(MaskRow, last["id"])
                    row.approved_by, row.approved_at = by, now()
                    s.add(row)
                    s.commit()
            self._keep_results_by_source(sha, method)
            return f"{name}: corrected mask {len(info['masks'])} approved"
        runs = [r for r in info["results"] if r.get("counting_method") == method]
        if not runs:
            raise IrisError(f"{name} has no masks yet: run it first.")
        with self.session() as s:
            row = s.get(ReviewRow, (sha, method)) or ReviewRow(sha256=sha, method=method)
            row.run_id, row.approved_by, row.approved_at = runs[-1].get("run_id"), by, now()
            s.add(row)
            s.commit()
        self._keep_settings_with(sha, self.method_folder(sha, method) / self.APPROVED_SETTINGS, method)
        self._keep_results_by_source(sha, method)
        return f"{name}: the automatic masks of {method} approved"

    def _keep_results_by_source(self, sha: str, method: str | None = None) -> None:
        """Write the image's results by source (the method's own, an assistant's, a person's) beside
        the method's results: iris.stats.record. Called where one of them comes about."""
        from iris import stats

        stats.record_quietly(self, sha, method)

    def withdraw_approval(self, sha: str, method: str | None = None) -> str:
        """Take back the approval in force: the latest approved correction becomes a draft again, or
        the automatic masks go back to not reviewed."""
        method = method or self.active_method()
        info = self.image(sha)
        name = info["image"]["name"]
        approved = [m for m in info["masks"] if m.get("approved_at")]
        with self.session() as s:
            if approved:
                row = s.get(MaskRow, approved[-1]["id"])
                row.approved_by = row.approved_at = None
                s.add(row)
                s.commit()
                return f"{name}: the corrected mask is a draft again"
            row = s.get(ReviewRow, (sha, method))
            if row is None:
                raise IrisError(f"{name} has no approved masks.")
            s.delete(row)
            s.commit()
        return f"{name}: the automatic masks are not reviewed again"

    def remember_counts(self, sha: str, counts: dict[str, Any]) -> None:
        """Keep what an image's latest approved corrected mask says (nuclei, icp8_pos, vrc), for lists."""
        keep = {k: int(counts[k]) for k in ("nuclei", "icp8_pos", "vrc") if counts.get(k) is not None}
        with self.session() as s:
            rows = s.exec(select(MaskRow).where(MaskRow.sha256 == sha).order_by(MaskRow.id)).all()
            approved = [m for m in rows if m.approved_at]
            if approved and (approved[-1].counts or {}) != keep:
                approved[-1].counts = keep
                s.add(approved[-1])
                s.commit()

    def reference_masks(self) -> dict[str, Path]:
        """Latest edited mask per image: the reference for results, training and comparing models."""
        with self.session() as s:
            rows = s.exec(select(MaskRow).order_by(MaskRow.id)).all()
        ignored = self.ignored_shas()  # (approved masks only: a draft is not a reference yet)
        return {r.sha256: self.abs(r.path) for r in rows if r.sha256 not in ignored and r.approved_at}

    def latest_masks(self, sha: str, method: str | None = None) -> tuple[Path | None, Path | None, Path | None]:
        """(corrected mask, the method's mask, its excluded mask) for an image, from the method's
        latest run (default: the active method); None where missing. Corrected masks belong to
        the image, whatever method made the outlines that were corrected."""
        method = method or self.active_method()
        info = self.image(sha)
        edited = self.abs(info["masks"][-1]["path"]) if info["masks"] else None
        mine = [r for r in info["results"] if r.get("counting_method") == method]
        res = mine[-1] if mine else {}
        return edited, self.abs(res.get("labels_path")), self.abs(res.get("excluded_path"))

    # ---- models ----------------------------------------------------------------------------------
    def next_model_version(self, family: str) -> int:
        with self.session() as s:
            v = s.exec(select(func.max(ModelRow.version)).where(ModelRow.family == family)).one()
        return (v or 0) + 1

    def model_dir(self, family: str, version: int) -> Path:
        return self.folder(f"models/{family}") / f"v{version}"

    def register_model(self, family: str, version: int, path: Path, parent: str, **info: Any) -> None:
        with self.session() as s:
            s.add(ModelRow(family=family, version=version, path=self.rel(path), parent=parent, created_at=now(),
                           settings=info.get("settings", {}), train_images=info.get("train_images", []),
                           val_images=info.get("val_images", []), metrics=info.get("metrics", {}),
                           note=info.get("note")))  # fmt: skip
            s.commit()

    def set_model_metrics(self, family: str, version: int, metrics: dict[str, Any]) -> None:
        with self.session() as s:
            row = s.exec(select(ModelRow).where(ModelRow.family == family, ModelRow.version == version)).one()
            row.metrics = metrics
            s.add(row)
            s.commit()

    def models(self, family: str | None = None) -> list[dict[str, Any]]:
        q = select(ModelRow).order_by(ModelRow.family, ModelRow.version)
        if family:
            q = q.where(ModelRow.family == family)
        with self.session() as s:
            rows = [r.model_dump() for r in s.exec(q)]
        for r in rows:
            r["path"] = str(self.abs(r["path"]))
        return rows

    # ---- staining batches and settings per level -------------------------------------------------
    def _levels(self) -> dict[str, Any]:
        """iris.yaml's batches: and images: sections (re-read only when the file changes)."""
        if not self.has_settings:
            return {}
        st = self.settings_path.stat()
        key = (st.st_mtime_ns, st.st_size)
        if self._doc_cache is None or self._doc_cache[0] != key:
            from iris.settingsfile import read

            try:
                doc = read(self.settings_path)
            except (OSError, yaml.YAMLError):
                doc = {}
            levels = {k: doc.get(k) or {} for k in ("batches", "images")} if isinstance(doc, dict) else {}
            self._doc_cache = (key, levels)
        return self._doc_cache[1]

    def _image_key(self, sha: str) -> str:
        """An image's name in iris.yaml's images: section (its path in the workspace)."""
        with self.session() as s:
            row = s.get(ImageRow, sha)
        if row is None or not row.path:
            raise IrisError(f"image {sha[:12]} is not in this workspace (scan it first)")
        return row.path

    def batches(self) -> list[dict[str, Any]]:
        """Batches with their number of images and note."""
        with self.session() as s:
            rows = s.exec(select(BatchRow).order_by(BatchRow.name)).all()
            n = dict(s.exec(select(ImageBatchRow.batch_id, func.count()).group_by(ImageBatchRow.batch_id)).all())
        entries = self._levels().get("batches") or {}
        return [{**b.model_dump(), "n_images": n.get(b.id, 0), "note": (entries.get(b.name) or {}).get("note")}
                for b in rows]  # fmt: skip

    def image_batches(self) -> dict[str, str]:
        """sha256 -> batch name."""
        return self._once("batches", self._image_batches)

    def _image_batches(self) -> dict[str, str]:
        with self.session() as s:
            q = select(ImageBatchRow.sha256, BatchRow.name).join(BatchRow, ImageBatchRow.batch_id == BatchRow.id)
            return dict(s.exec(q).all())

    def assign_batch(self, shas: list[str], name: str | None, note: str | None = None) -> None:
        """Put images in a batch (created if new; a note goes into iris.yaml); name None takes them
        out of any batch."""
        created = False
        with self.session() as s:
            for sha in shas:
                old = s.get(ImageBatchRow, sha)
                if old is not None:
                    s.delete(old)
            s.flush()
            if name:
                batch = s.exec(select(BatchRow).where(BatchRow.name == name)).first()
                if batch is None:
                    batch = BatchRow(name=name, created_at=now())
                    s.add(batch)
                    s.flush()
                    created = True
                for sha in shas:
                    s.add(ImageBatchRow(sha256=sha, batch_id=batch.id))
            s.commit()
        if name and note and self.has_settings and (created or not self.batch_note(name)):
            self._write_batch(name, note=note)
        self.organize()  # their files move to raw/ and processed/ batches/<name> (or unbatched)

    def batch_note(self, name: str) -> str | None:
        return ((self._levels().get("batches") or {}).get(name) or {}).get("note")

    def _write_batch(self, name: str, values: dict[str, Any] | None = None, note: str | None = None) -> None:
        from iris.levels import nest
        from iris.settingsfile import set_entry

        self.settings()  # a clear message if there is no iris.yaml
        values = self.level_settings("batch", name) if values is None else values
        set_entry(self.settings_path, "batches", name, {"note": note or self.batch_note(name)}, nest(values))

    def rename_batch(self, old: str, new: str) -> None:
        with self.session() as s:
            if s.exec(select(BatchRow).where(BatchRow.name == new)).first() is not None:
                raise IrisError(f"a batch named {new!r} exists already")
            b = s.exec(select(BatchRow).where(BatchRow.name == old)).one()
            b.name = new
            s.add(b)
            s.commit()
        if self.has_settings:
            from iris.settingsfile import rename_entry

            rename_entry(self.settings_path, "batches", old, new)
        self.organize()  # the batch's folders get the new name

    def delete_batch(self, name: str) -> None:
        """Remove a batch and its settings; its images stay, in no batch."""
        with self.session() as s:
            b = s.exec(select(BatchRow).where(BatchRow.name == name)).first()
            if b is not None:
                for row in s.exec(select(ImageBatchRow).where(ImageBatchRow.batch_id == b.id)):
                    s.delete(row)
                s.delete(b)
                s.commit()
        if self.has_settings and name in (self._levels().get("batches") or {}):
            from iris.settingsfile import set_entry

            set_entry(self.settings_path, "batches", name, {}, {})
        self.organize()  # its images move to unbatched/

    NO_BATCH_LEVEL = (
        "Since IRIS 6.0 settings belong to images: there is no batch level. Set the value for the image(s); "
        "iris.yaml only gives a new image its starting values."
    )

    def _no_batch_level(self, level: str) -> None:
        if level == "batch":
            raise IrisError(self.NO_BATCH_LEVEL)

    def level_settings(self, level: str, target: str = "") -> dict[str, Any]:
        """The values a batch (target: its name) or an image (target: its sha256) changes ({} if none)."""
        from iris.levels import flatten

        if level == "batch":  # (IRIS 6.0: no batch level; a `batches:` section of an older iris.yaml is not read)
            return {}
        if level == "image":
            try:
                key = self._image_key(target)
            except IrisError:
                return {}
            return flatten((self._levels().get("images") or {}).get(key))
        return {}

    def level_reason(self, sha: str) -> str | None:
        try:
            key = self._image_key(sha)
        except IrisError:
            return None
        return ((self._levels().get("images") or {}).get(key) or {}).get("reason")

    def set_level_settings(
        self, level: str, target: str, overrides: dict[str, Any], reason: str | None = None, by: str | None = None
    ) -> None:
        """Replace a batch's or an image's values in iris.yaml ({} removes them). An image needs a
        reason. The workspace's own values: see update_level."""
        from iris.levels import check_overrides, nest
        from iris.settingsfile import set_entry

        self._no_batch_level(level)
        if level != "image":
            raise IrisError("set_level_settings stores an image's settings; iris.yaml's own: update_level")
        from iris.levels import is_metadata

        own = [k for k in overrides if not is_metadata(k)]  # (metadata says what an image is: no reason needed)
        if level == "image" and own and not (reason or self.level_reason(target) or "").strip():
            raise IrisError("Settings for a single image need a reason (e.g. 'weak DAPI staining').")
        check_overrides(overrides)
        self._check_combined(level, target, overrides)
        if level == "batch":
            self._write_batch(target, dict(overrides))
            return
        self.settings()
        info = {}
        if own:
            info = {"reason": reason or self.level_reason(target), "by": by or default_counter_name(),
                    "date": dt.date.today().isoformat()}  # fmt: skip
        set_entry(self.settings_path, "images", self._image_key(target), info, nest(overrides))

    def _check_combined(self, level: str, target: str, overrides: dict[str, Any]) -> None:
        """The settings an image would end up with must be valid together (e.g. two stains on one
        channel): checked for the image, or for every image of the batch with settings of its own."""
        from iris.levels import resolve

        if not any(k.startswith("input.") for k in overrides):
            return  # (other values are checked on their own by check_overrides)
        try:
            base = self.settings()
        except IrisError:
            return
        if level == "batch":
            cases = [[("batch", overrides)]]
            cases += [
                [("batch", overrides), ("image", self.level_settings("image", sha))]
                for sha, b in self.image_batches().items()
                if b == target and self.level_settings("image", sha)
            ]
        else:
            batch = self.image_batches().get(target)
            above = [(f"batch:{batch}", self.level_settings("batch", batch))] if batch else []
            cases = [[*above, ("image", overrides)]]
        for levels in cases:
            try:
                resolve(base, levels)
            except IrisError as e:
                raise IrisError(f"These {level} settings clash with the others for this image: {e}") from e

    def update_level(
        self,
        level: str,
        target: str = "",
        values: dict[str, Any] | None = None,
        remove: list[str] | tuple = (),
        reason: str | None = None,
        by: str | None = None,
    ) -> dict[str, Any]:
        """Set some values at a level and remove others (the rest of that level is kept). Every
        level is written into iris.yaml, its comments kept: the workspace's own sections, or the
        batch's / image's entry under batches: / images:.
        Returns what the level now holds (for the workspace: the values written)."""
        from iris.levels import check_overrides

        self._no_batch_level(level)
        values = dict(values or {})
        check_overrides(values)
        self.check_module_values(values)
        if level == "workspace":
            if remove:
                raise IrisError("The workspace's settings are iris.yaml: set a value instead of removing it.")
            if values:
                from iris.settingsfile import set_values

                self.settings()  # a clear message if there is no iris.yaml
                set_values(self.settings_path, values)
            return values
        stored = {k: v for k, v in self.level_settings(level, target).items() if k not in remove}
        stored.update(values)
        self.set_level_settings(level, target, stored, reason, by)
        if level == "image":  # (an image that has settings of its own: they follow, for every method that has them)
            from iris.levels import MODULES, SECTIONS

            mine = {k: v for k, v in values.items() if k.split(".", 1)[0] in (*SECTIONS, MODULES)}
            folder = self.image_folder(target)
            files = [folder / "settings.yaml", *folder.glob("methods/*/settings.yaml")] if mine else []
            for f in files:
                doc = yamlio.load(f.read_text(encoding="utf-8")) if f.is_file() else None
                if isinstance(doc, dict) and isinstance(doc.get("settings"), dict):
                    doc["settings"].update(mine)
                    safewrite.write_text(f, yaml.safe_dump(doc, sort_keys=False))
        return stored

    def check_module_values(self, values: dict[str, Any]) -> None:
        """Check modules.<module>.<option> values against each module's own settings."""
        from iris.modules.manager import ModuleManager

        wanted: dict[str, dict[str, Any]] = {}
        for k, v in values.items():
            if k.startswith("modules."):
                module, option = k.split(".", 2)[1:]
                wanted.setdefault(module, {})[option] = v
        if not wanted:
            return
        mods = ModuleManager(self.root).load_all()
        for module, opts in wanted.items():
            model = mods[module].module.options_model if module in mods else None
            if model is None:
                raise IrisError(f"module {module} is not in this workspace or has no settings")
            unknown = [o for o in opts if o not in model.model_fields]
            if unknown:
                raise IrisError(f"module {module} has no setting {', '.join(unknown)} "
                                 f"(it has: {', '.join(model.model_fields)})")  # fmt: skip
            try:
                model.model_validate(opts)
            except ValueError as e:
                raise IrisError(f"invalid setting for module {module}: {e}") from e

    def save_effective(self, level: str, sha: str, cfg, keys: list[str], reason: str | None = None):
        """Store the values of `keys` in cfg (an image's settings as edited, e.g. in Guided mode) at
        one level: workspace, the image's batch, or the image. Only what differs from the level
        above is stored; keys of this level that now equal the level above are removed.
        Returns (what the level holds now, keys a more specific level still overrides for this image)."""
        from iris.levels import get_path, resolve

        base = self.settings()
        batch = self.image_batches().get(sha)
        above = []
        if level == "image" and batch:
            above.append((f"batch:{batch}", self.level_settings("batch", batch)))
        if level == "batch" and not batch:
            raise IrisError("This image is in no batch: put it in one first.")
        parent = (
            resolve(base, above).cfg.model_dump(mode="json") if level != "workspace" else base.model_dump(mode="json")
        )
        new = cfg.model_dump(mode="json")
        changed = {k: get_path(new, k) for k in keys if get_path(new, k) != get_path(parent, k)}
        same = [k for k in keys if k not in changed]
        target = {"workspace": "", "batch": batch or "", "image": sha}[level]
        if level == "workspace":
            held = self.update_level("workspace", "", changed)
        else:
            held = self.update_level(level, target, changed, remove=same, reason=reason)
        below = []
        if level == "workspace" and batch:
            below += list(self.level_settings("batch", batch))
        if level in ("workspace", "batch"):
            below += list(self.level_settings("image", sha))
        return held, sorted(set(below) & set(keys))

    def set_channels(
        self, shas: list[str], level: str, dapi: int, vrc: int, marker: int | None = None, reason: str | None = None,
        stains: dict[str, int] | None = None,
    ) -> list[str]:  # fmt: skip
        """stains ({name: channel}, e.g. {"vimentin": 0}; None: left as they are): the names of the other
        stains, by which counting methods and analyses know whether they fit an image.
        Which channel holds DAPI, ICP8 and the marker (None: no marker), for the images (level
        "image"), their batches ("batch") or the whole workspace ("workspace"). Only what differs
        from the level above is stored. Returns one line per level written, naming any image
        whose own settings still choose other channels."""
        from iris.levels import CHANNEL_KEYS

        if dapi == vrc or marker in (dapi, vrc):
            raise IrisError("DAPI, ICP8 and the marker must be in different channels.")
        keys = list(CHANNEL_KEYS) + (["input.stains"] if stains is not None else [])
        if level == "image":
            targets = {sha: sha for sha in shas}
        elif level == "batch":
            self._no_batch_level(level)
            batches = self.image_batches()
            if missing := [self.image(s)["image"]["name"] for s in shas if not batches.get(s)]:
                raise IrisError(f"In no batch (set channels per image, or put them in a batch): {', '.join(missing)}")
            targets = {batches[s]: s for s in shas}  # one image of each batch
        else:
            targets = {"iris.yaml": shas[0]}
        said = []
        for name, sha in targets.items():
            cfg = self.resolve(sha).cfg
            new = {"dapi_channel": dapi, "vrc_channel": vrc, "neuron_channel": marker}
            if stains is not None:
                new["stains"] = type(cfg.input).model_validate({"stains": stains}).stains  # (names checked)
            cfg = cfg.model_copy(update={"input": cfg.input.model_copy(update=new)})
            self.save_effective(level, sha, cfg, keys, reason)
            label = self.image(sha)["image"]["name"] if level == "image" else f"{level} {name}"
            said.append(f"{label}: DAPI {dapi}, ICP8 {vrc}, marker {'none' if marker is None else marker}"
                        + (f"; stains: {', '.join(cfg.input.stain_list())}" if stains is not None else ""))  # fmt: skip
        # images this applies to whose batch or own settings still choose other channels
        rows = {r["sha256"]: r for r in self.status() if r["state"] != "ignored"}
        if level == "image":
            affected = list(shas)
        elif level == "batch":
            batches = self.image_batches()
            affected = [s for s in rows if batches.get(s) in targets]
        else:
            affected = list(rows)
        other = []
        for s in affected:
            inp = self.resolve(s).cfg.input
            if (inp.dapi_channel, inp.vrc_channel, inp.neuron_channel) != (dapi, vrc, marker):
                other.append(rows[s]["name"] if s in rows else s[:12])
        if other:
            said.append("other channels still chosen by their batch's or their own settings: " + ", ".join(other))
        return said

    # ---- settings are an image's own (5.14) --------------------------------------------------------
    # Once an image is run with a method, the settings it was run with are its own: saved beside its
    # outputs (settings.yaml) and used for it from then on, whatever other images or iris.yaml say.
    # An image not run yet starts from the settings last used with that method on an image of its
    # staining batch, else anywhere in the workspace, else iris.yaml. Which channel holds which
    # stain, the regions to blank and the metadata are not part of this (they say what the image
    # is, not how it is processed): they stay in iris.yaml (workspace, staining batch, image).
    LAST_SETTINGS = "last_settings.json"

    def image_settings_file(self, sha: str, method: str | None = None) -> Path:
        return self.method_folder(sha, method) / "settings.yaml"

    @staticmethod
    def _own_keys(cfg, method: str) -> dict[str, Any]:
        """The processing settings of a configuration, flat: every value of levels.SECTIONS, and the
        method's own module settings."""
        from iris.levels import MODULES, SECTIONS

        d = cfg.model_dump(mode="json")
        out = {f"{sec}.{k}": v for sec in SECTIONS for k, v in (d.get(sec) or {}).items()}
        module = method.split(":", 1)[0]
        for k, v in ((d.get(MODULES) or {}).get(module) or {}).items():
            out[f"{MODULES}.{module}.{k}"] = v
        return out

    def image_settings(self, sha: str, method: str | None = None) -> dict[str, Any] | None:
        """The image's own processing settings for a method ({key: value}, flat), or None: not run
        and not saved yet."""
        return self._read_settings(self.image_settings_file(sha, method))

    @staticmethod
    def _read_settings(f: Path) -> dict[str, Any] | None:
        if not f.is_file():
            return None
        try:
            doc = yamlio.load(f.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return None
        values = doc.get("settings") if isinstance(doc, dict) else None
        return dict(values) if isinstance(values, dict) else None

    def save_image_settings(self, sha: str, cfg, method: str | None = None, by: str | None = None) -> Path:
        """Make cfg's processing settings the image's own for a method, and the ones the next image
        of its staining batch (and of the workspace) starts from."""
        import json

        method = method or self.active_method()
        f = self.image_settings_file(sha, method)
        f.parent.mkdir(parents=True, exist_ok=True)
        doc = {
            "image": self.image(sha)["image"]["name"],
            "method": method,
            "saved": now(),
            "by": by or default_counter_name(),
            "iris": __import__("iris").__version__,
            "settings": self._own_keys(cfg, method),
        }
        safewrite.write_text(f, yaml.safe_dump(doc, sort_keys=False))
        index = self._last_settings()
        mine = index.setdefault(method, {})
        mine["*"] = self.rel(f)
        batch = self.image_batches().get(sha)
        if batch:
            mine[f"batch:{batch}"] = self.rel(f)
        safewrite.write_text((self.data / self.LAST_SETTINGS), json.dumps(index, indent=1))
        return f

    def clear_image_settings(self, sha: str, method: str | None = None) -> bool:
        """Forget the image's own settings for a method (it starts from the previous ones again)."""
        f = self.image_settings_file(sha, method)
        if not f.is_file():
            return False
        f.rename(f.with_name(f"settings.{now().replace(':', '').replace(' ', '_')}.yaml"))  # (kept, not used)
        return True

    def _last_settings(self) -> dict:
        import json

        try:
            d = json.loads((self.data / self.LAST_SETTINGS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def starting_settings(self, sha: str, method: str | None = None) -> tuple[dict[str, Any], str]:
        """What an image not run yet starts from: (processing settings, where from). The settings last
        used with the method on an image of its staining batch, else on any image of the workspace,
        else ({}, "iris.yaml")."""
        method = method or self.active_method()
        mine = self._last_settings().get(method) or {}
        batch = self.image_batches().get(sha)
        for key, said in ((f"batch:{batch}" if batch else None, f"the last image run in batch {batch}"),
                          ("*", "the last image run in this workspace")):  # fmt: skip
            f = self.abs(mine.get(key)) if key else None
            values = self._read_settings(f) if f is not None else None
            if values:
                return values, said
        return {}, "iris.yaml"

    # ---- the sub-steps of Masks: which of an image's masks a person has accepted (workflow.SUBSTEPS) ----
    SUBSTEPS_FILE = "substeps.json"  # in the image's folder for the method

    def substeps(self, sha: str, method: str | None = None) -> dict[str, dict]:
        """{sub-step: {"by", "at"}} for the masks of the image a person accepted (nuclei, vrc, marker)."""
        import json

        try:
            d = json.loads((self.method_folder(sha, method) / self.SUBSTEPS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}

    def accept_substep(self, sha: str, name: str, by: str | None = None, method: str | None = None,
                       reopen: tuple[str, ...] = ()) -> dict[str, dict]:  # fmt: skip
        """Record that a person accepted one of the image's masks; reopen: sub-steps that are to be
        checked again because of it (nuclei changed: the masks made from them)."""
        import json

        from iris import steps as _steps
        from iris.workflow import SUBSTEPS

        known = SUBSTEPS if name in SUBSTEPS else tuple(s.name for s in _steps.for_image(self, sha))
        if name not in known:
            raise IrisError(f"no sub-step {name!r} (one of {', '.join(known)})")
        d = {k: v for k, v in self.substeps(sha, method).items() if k not in reopen}
        d[name] = {"by": by or default_counter_name(), "at": now()}
        f = self.method_folder(sha, method) / self.SUBSTEPS_FILE
        f.parent.mkdir(parents=True, exist_ok=True)
        safewrite.write_text(f, json.dumps(d, indent=1))
        self._keep_results_by_source(sha, method)
        return d

    def reopen_substeps(self, sha: str, names: tuple[str, ...] | None = None, method: str | None = None) -> None:
        """Take back the acceptance of sub-steps (None: all of them): they are to check again."""
        import json

        d = {} if names is None else {k: v for k, v in self.substeps(sha, method).items() if k not in names}
        f = self.method_folder(sha, method) / self.SUBSTEPS_FILE
        if f.parent.is_dir():
            safewrite.write_text(f, json.dumps(d, indent=1))

    APPROVED_SETTINGS = "approved_settings.yaml"  # in a method's folder: the settings of its approved automatic masks

    def _keep_settings_with(self, sha: str, dest: Path, method: str | None = None) -> None:
        """Copy the image's settings as they are now to dest (beside masks that are being approved)."""
        try:
            f = self.image_settings_file(sha, method)
            if not f.is_file():  # (run before 5.14, or by a run of many images: what it resolves to now)
                f = self.save_image_settings(sha, self.resolve(sha, method=method).cfg, method)
            dest.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
        except (IrisError, OSError, ValueError) as e:
            log.warning("The settings could not be kept with the approved masks: %s", e)

    def approved_settings(self, sha: str, method: str | None = None) -> dict[str, Any] | None:
        """The exact processing settings the image's approved masks were made with ({key: value}),
        or None: no approved masks, or approved before 5.14."""
        corrected = self.corrected_mask(sha)
        if corrected is not None:
            return self._read_settings(self.mask_settings_file(corrected["path"]))
        r = self.review(sha, method) or {}
        if r.get("state") == "approved" and r.get("basis") == "automatic":
            return self._read_settings(self.method_folder(sha, method) / self.APPROVED_SETTINGS)
        return None

    def use_approved_settings(self, sha: str, method: str | None = None) -> bool:
        """Make the approved masks' settings the image's own again; False if there are none."""
        values = self.approved_settings(sha, method)
        if not values:
            return False
        from iris.config import PipelineConfig
        from iris.levels import set_path

        d = self.resolve(sha, method=method).cfg.model_dump(mode="json")
        for k, v in values.items():
            set_path(d, k, v)
        self.save_image_settings(sha, PipelineConfig.model_validate(d), method)
        return True

    def mask_settings_file(self, mask_path) -> Path:
        """Where the settings an approved or corrected mask was made with are kept (beside it)."""
        p = Path(mask_path)
        return p.with_name(p.stem + "_settings.yaml")

    def resolve(self, sha: str, base=None, method: str | None = None, own: bool = True):
        """An image's settings (see _resolve). Inside one_look(), worked out once per image."""
        if getattr(_LOOK, "ws", None) is self and (base is None or base is _LOOK.kept.get("settings")):
            return self._once(("resolve", sha, method, own), lambda: self._resolve(sha, base, method, own))
        return self._resolve(sha, base, method, own)

    def _resolve(self, sha: str, base=None, method: str | None = None, own: bool = True):
        """An image's settings. What the image is (channels, regions to blank, metadata): iris.yaml
        (or base) → its staining batch → itself. How it is processed: its own settings once it has
        been run or saved with the method (default: the active one), else the starting settings
        (starting_settings). Resolved.own says which: "image" | "previous" | "defaults".
        own=False: base's processing settings as they are (a comparison run with another file)."""
        from iris.levels import resolve, set_path

        base = base or self.settings()
        batch = self.image_batches().get(sha)  # (a label for grouping since 6.0: it holds no settings)
        levels = [("image", self.level_settings("image", sha))]
        r = resolve(base, levels)
        r.batch, r.reason = batch, self.level_reason(sha)
        r.own, r.own_from = "defaults", "iris.yaml"
        if not own:
            return r
        try:
            method = method or self.active_method()
            mine = self.image_settings(sha, method)
            if mine is not None:
                r.own, r.own_from = "image", "this image"
            elif any(self.method_folder(sha, method).glob("*_labels.tif")):
                # run before 5.14 (or in a run of many images): what iris.yaml, its batch and its own
                # entry say, which is what it was run with; they become its own when it is run again
                r.own, r.own_from = "defaults", "iris.yaml (as it was run)"
            else:
                mine, r.own_from = self.starting_settings(sha, method)
                r.own = "previous" if mine else "defaults"
        except (IrisError, OSError, KeyError):
            mine = None
        if mine:
            from iris.config import PipelineConfig

            d = r.cfg.model_dump(mode="json")
            for k, v in mine.items():
                try:
                    set_path(d, k, v)
                except (KeyError, TypeError):
                    continue  # (a setting this IRIS no longer has)
            try:
                r.cfg = PipelineConfig.model_validate(d)
                r.sources.update(dict.fromkeys(mine, r.own_from))
            except ValueError:
                pass  # (settings saved by another IRIS that no longer fit: the levels' own)
        return r

    def stains(self, shas: list[str]) -> dict[str, str | None]:
        """Each image's stains, from its settings ("dapi, icp8, vimentin"); None without valid settings."""
        try:
            base = self.settings()
        except IrisError:
            return {}
        out: dict[str, str | None] = {}
        for sha in shas:
            try:
                out[sha] = ", ".join(self.resolve(sha, base).cfg.input.stain_list())
            except (IrisError, ValueError):
                out[sha] = None
        return out

    def contexts(self, method: str | None = None) -> list[dict[str, Any]]:
        """The workspace's images grouped by what they are stained with: one entry per stain combination,
        most images first: {"key": "dapi, icp8, vimentin", "stains": [...], "images": [status rows],
        "methods": [counting methods that fit], "analyses": how many analyses fit, "metadata": {field:
        [its values among these images]}}. Images of one context can be counted, tuned, trained on and
        compared together; an image without valid settings is under "unknown stains"."""
        from iris.modules.manager import ModuleManager

        groups: dict[str, list[dict]] = {}
        for r in self.status(method):
            if r["state"] != "ignored":
                groups.setdefault(r.get("stains") or "unknown stains", []).append(r)
        try:
            mm = ModuleManager(self.root)
        except IrisError:
            mm = None
        out = []
        for key, rows in groups.items():
            fits: dict[str, Any] = {"methods": {}, "analyses": {}}
            if mm is not None and key != "unknown stains":
                try:
                    fits = mm.fits(self, rows[0]["sha256"])
                except (IrisError, ValueError):
                    pass
            meta: dict[str, list] = {}
            for r in rows:
                for k, v in (r.get("metadata") or {}).items():
                    if v not in meta.setdefault(k, []):
                        meta[k].append(v)
            out.append({
                "key": key,
                "stains": [] if key == "unknown stains" else key.split(", "),
                "images": rows,
                "methods": [m for m, why in fits["methods"].items() if not why],
                "analyses": sum(1 for why in fits["analyses"].values() if not why),
                "metadata": meta,
            })  # fmt: skip
        return sorted(out, key=lambda c: (-len(c["images"]), c["key"]))

    def metadata(self, shas: list[str]) -> dict[str, dict[str, Any]]:
        """Each image's metadata ({field: value}): the workspace's, then its batch's, then its own."""
        try:
            base = self.settings()
        except IrisError:
            return {}
        out: dict[str, dict[str, Any]] = {}
        for sha in shas:
            try:
                out[sha] = dict(self.resolve(sha, base).cfg.metadata)
            except (IrisError, ValueError):
                out[sha] = {}
        return out

    def metadata_fields(self) -> list[str]:
        """Every metadata field in use anywhere in the workspace, in the order first seen."""
        from iris.levels import METADATA

        seen: dict[str, None] = {}
        try:
            seen.update(dict.fromkeys(self.settings().metadata))
        except IrisError:
            pass
        lv = self._levels()
        for section in ("batches", "images"):
            for entry in (lv.get(section) or {}).values():
                seen.update(dict.fromkeys((entry or {}).get(METADATA) or {}))
        return list(seen)

    def metadata_sources(self, sha: str) -> dict[str, str]:
        """Where each of an image's metadata values comes from: {field: "workspace" | "batch:<name>" | "image"}."""
        r = self.resolve(sha)
        return {k: r.sources.get(f"metadata.{k}", "workspace") for k in r.cfg.metadata}

    def set_metadata(self, shas: list[str], level: str, values: dict[str, Any]) -> list[str]:
        """Set metadata fields ({field: value}; None or "" removes the field at that level) for the images
        (level "image"), their batches ("batch") or the whole workspace ("workspace"). Results stay up
        to date: metadata is not part of any fingerprint. Returns one line per level written."""
        from iris.config import metadata_field
        from iris.settingsfile import remove_keys

        clean = {metadata_field(k): (v.strip() if isinstance(v, str) else v) for k, v in values.items()}
        put = {f"metadata.{k}": v for k, v in clean.items() if v not in (None, "")}
        drop = [f"metadata.{k}" for k, v in clean.items() if v in (None, "")]
        for k, v in put.items():
            if not isinstance(v, (str, int, float, bool)):
                raise IrisError(f"{k}: a text, a number or yes/no, not {type(v).__name__}")
        if level == "image":
            targets = [(sha, self.image(sha)["image"]["name"]) for sha in shas]
        elif level == "batch":  # (6.0: no batch level; every image of these images' batches, each its own)
            batches = self.image_batches()
            if missing := [self.image(s)["image"]["name"] for s in shas if not batches.get(s)]:
                raise IrisError(f"In no batch (set it per image, or put them in a batch): {', '.join(missing)}")
            names = set(batches[s] for s in shas)
            level = "image"
            targets = [(s, self.image(s)["image"]["name"]) for s, b in batches.items() if b in names]
        elif level == "workspace":
            targets = [("", "workspace")]
        else:
            raise IrisError(f"level {level!r}: workspace, batch or image")
        said = []
        for target, label in targets:
            if level == "workspace":
                self.update_level("workspace", "", put)
                if drop:
                    remove_keys(self.settings_path, drop)
            else:
                self.update_level(level, target, put, remove=drop)
            parts = [f"{k.split('.', 1)[1]} = {v}" for k, v in put.items()]
            parts += [f"{k.split('.', 1)[1]} removed" for k in drop]
            said.append(f"{label}: {', '.join(parts)}")
        return said

    def current_hashes(self, shas: list[str], method: str | None = None) -> dict[str, str | None]:
        """Each image's settings fingerprint now for a counting method (default: the active one);
        None for all if there is no valid iris.yaml."""
        from iris.levels import settings_hash
        from iris.modules.manager import ModuleManager

        try:
            base = self.settings()
        except IrisError:
            return {}
        mm = ModuleManager(self.root)
        pipeline = mm.fingerprint(method)
        try:
            m = mm.method(method)
        except IrisError:
            m = None
        out = {}
        for sha in shas:
            try:
                fp = pipeline
                if m is not None and m.module is not None:  # (the image's own version of the module, if pinned)
                    from iris import steps as _steps

                    now = (_steps.pins(self, sha).get(m.module.name) or {}).get("now")
                    if now and now.get("hash") != m.module.hash:
                        fp = f"{m.id}={now['version']}:{now['hash']}"
                out[sha] = settings_hash(self.resolve(sha, base).cfg, fp)
            except (IrisError, ValueError):
                out[sha] = None
        return out

    def out_of_date(self, method: str | None = None) -> list[str]:
        """Images not run yet with a method (default: the active one), or run with settings that have changed since."""
        return [r["sha256"] for r in self.status(method) if r["state"] in ("not run", "out of date")]

    def active_method(self) -> str:
        """The counting method in use when none is named: the one the app is showing in this process
        (ModuleManager.show; never written to the workspace), else the workspace's default."""
        from iris.modules.manager import ModuleManager

        try:
            return ModuleManager(self.root).shown()
        except IrisError:
            from iris.modules.spec import DEFAULT_PIPELINE

            return DEFAULT_PIPELINE

    def default_method(self) -> str:
        """The workspace's default counting method (iris-modules.yaml `pipeline:`): what `iris run` uses."""
        from iris.modules.manager import ModuleManager

        try:
            return ModuleManager(self.root).default_method()
        except IrisError:
            from iris.modules.spec import DEFAULT_PIPELINE

            return DEFAULT_PIPELINE

    def method_folder(self, sha: str, method: str | None = None) -> Path:
        """Where a method's outputs of an image go: the image's folder for IRIS's own method,
        methods/<method>/ inside it for the others."""
        from iris.modules.spec import DEFAULT_PIPELINE, method_folder_name

        method = method or self.active_method()
        folder = self.image_folder(sha)
        return folder if method == DEFAULT_PIPELINE else folder / "methods" / method_folder_name(method)

    def run_folders(self) -> list[tuple[str, Path | list[Path]]]:
        """The methods a workspace report compares: "iris" (every run of the workspace, the latest
        result per image) and each comparison run folder (processed/comparisons/NAME)."""
        from iris.layout import COMPARISONS

        with self.session() as s:
            runs = s.exec(select(RunRow).order_by(RunRow.stamp)).all()
        own = []
        for r in runs:
            d = self.abs(r.out_dir)
            if d is not None and d.is_dir() and list(d.glob("image_summary_*.csv")) and d not in own:
                own.append(d)
        out: list[tuple[str, Path | list[Path]]] = [("iris", own)] if own else []
        comp = self.output_dir() / COMPARISONS
        if comp.is_dir():
            out += [(d.name, d) for d in sorted(comp.iterdir()) if list(d.glob("image_summary_*.csv"))]
        return out

    # ---- adding images -----------------------------------------------------------------------------
    def add_images(
        self,
        sources: list[Path],
        batch: str | None = None,
        note: str | None = None,
        progress=None,
    ) -> AddResult:
        """Bring image files, or every image in folders, into the workspace and (optionally) a batch.

        Files are copied into raw/batches/<batch>/ (raw/unbatched/ without a batch); files already
        inside the workspace folder are moved there. An image whose content is already in the
        workspace is not copied again, but goes into the batch. `batch` is created if new; None =
        no batch. `iris add` and the app's Add images both use this."""
        import shutil

        from iris.layout import Organizer

        files = image_files_in(sources)
        if not files:
            raise IrisError(f"No images found in what was chosen ({', '.join(IMAGE_SUFFIXES)}).")
        known = {r["sha256"]: r["name"] for r in self.status()}
        dest = Organizer(self).raw_folder(batch)
        added, existing, copied = [], [], []
        shas = []
        for k, src in enumerate(files, 1):
            if progress:
                progress(k, len(files), src)
            sha = file_sha256(src)
            if sha in known or sha in shas:
                existing.append(src)
                shas.append(sha)
                continue
            if src.resolve().is_relative_to(self.root):
                target = src  # already in the folder: organize() moves it into raw/
            else:
                dest.mkdir(parents=True, exist_ok=True)
                target = unique_path(dest / src.name)
                shutil.copy2(src, target)
                copied.append(target)
            added.append(target)
            shas.append(sha)
        self.scan(organize=not batch)
        if batch:
            self.assign_batch(shas, batch, note)  # (organizes)
        return AddResult(added, existing, copied, batch, dest)

    # ---- models in use -------------------------------------------------------------------------------
    def use_model(self, family: str, version: int | None) -> str:
        """Segment the whole workspace with a trained version (None: the standard model) by writing
        it into iris.yaml. Returns the model setting written."""
        from iris.settingsfile import set_values

        if version is None:
            value = "2D_versatile_fluo" if family == "stardist" else None
        else:
            m = next((m for m in self.models(family) if m["version"] == version), None)
            if m is None:
                raise IrisError(f"no {family} version v{version} in this workspace")
            value = self.rel(m["path"])
        key = "segmentation.stardist_model" if family == "stardist" else "segmentation.cellpose_model"
        set_values(self.settings_path, {"segmentation.method": family, key: value})
        return value

    def model_in_use(self, family: str) -> int | None:
        """The version iris.yaml uses for this family, or None (a standard or outside model)."""
        cfg = self.settings()
        current = cfg.segmentation.stardist_model if family == "stardist" else cfg.segmentation.cellpose_model
        if cfg.segmentation.method != family or not current:
            return None
        cur = self.abs(current).resolve() if not Path(current).is_absolute() else Path(current).resolve()
        for m in self.models(family):
            if Path(m["path"]).resolve() == cur:
                return m["version"]
        return None

    # ---- counts made elsewhere -----------------------------------------------------------------------


def _counting_changed(run, now: dict | None) -> str | None:
    """How the module that counted a run has changed since, if in a way that can change results (a
    new MAJOR version, or other files under the same version; a MINOR or PATCH one does not:
    iris.modules.pins.code_change), else None. Runs from before 5.7.4 recorded no pins: not
    counted as changed (IRIS cannot tell)."""
    from iris.modules.pins import code_change

    pins = getattr(run, "pins", None) or {}
    then = (pins.get("modules") or {}).get(pins.get("module") or "")
    return code_change(then, now) if then and now else None
