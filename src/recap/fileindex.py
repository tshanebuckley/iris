"""Where the files of a workspace are, from the database instead of a search of the folders.

A workspace keeps an image's file in raw/, its outputs in processed/<batch or unbatched>/<image>/,
corrected masks beside them, pictures in snapshots/, run summaries in processed/runs/<date>/. To
find one of them, a person, a script or an AI assistant asks recap: find() answers from the
`files` table of the workspace database (recap.db.FileRow), one row per file with what it is (kind).

    find(ws, image=None, kind=None, text=None)   the files, as rows (absolute path, kind, image...)
    refresh(ws, shas=None)                       read the folders again into the table
    KINDS                                        what each kind is

The file system stays the truth. An image's rows are read again from its folders when a folder
changed since they were made (one look at each folder's time), when a recorded file is gone, or
when nothing is recorded yet, so the answer is as fresh as a search and costs a query.

    recap files [FOLDER] [-i IMAGE] [--kind KIND] [--json]      the same from a terminal
    image_files                                                the same for an AI assistant (recap mcp)
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from recap.errors import RecapError

KINDS = {
    "image": "the image file itself (never changed by recap)",
    "nuclei_table": "one row per nucleus of the latest run (CSV; docs/output_columns.md)",
    "labels": "the nuclei mask of the latest run (label image, TIFF: 0 background, 1..n nuclei)",
    "vrc_mask": "the VRC mask of the latest run (TIFF: each VRC carries its nucleus's label)",
    "excluded_labels": "the nuclei the latest run's filters dropped (label image, TIFF; only when there are any)",
    "qc_picture": "the QC overlay of the latest run (PNG)",
    "settings_as_run": "the settings the image was last run with (YAML)",
    "results_by_source": "the image's counts by source: automatic, assistant, corrected (CSV)",
    "corrected_mask": "a corrected nuclei mask a person or an assistant saved (the latest approved one is used)",
    "corrected_vrc_mask": "the VRC mask saved with a corrected mask",
    "step_mask": "the mask of a step a module adds (TIFF)",
    "method_output": "an output of another counting method (in methods/<method>/)",
    "analysis_output": "a saved result of an analysis",
    "snapshot": "a picture taken of the image (snapshots/)",
    "region_picture": "the picture of a region to check (snapshots/regions/)",
    "output": "another file in the image's folder",
    "settings": "the workspace's settings (recap.yaml)",
    "database": "the workspace database (recap-data/recap.db)",
    "notebook": "a marimo notebook of the workspace (notebooks/)",
    "run_summary": "the per-image summary of a run (CSV, in processed/runs/<date>/)",
    "run_nuclei": "every nucleus of a run in one table (CSV)",
    "run_log": "what a run did (YAML log, text log, the settings it used, the column dictionary)",
    "module": "a file of one of the workspace's own modules (modules/)",
}
WORKSPACE = "workspace"  # find(image=WORKSPACE): the workspace's own files
SKIP = {"previous", "previous_runs", "__pycache__"}  # (earlier runs' outputs: kept, not listed)


SLACK_S = 2.0  # a folder changed this close before its rows were made is read again (coarse file times)


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="microseconds")


def _row(ws, f: Path, kind: str, sha: str | None, method: str | None = None) -> dict | None:
    try:
        st = f.stat()
    except OSError:
        return None
    return {"path": ws.rel(f), "sha256": sha, "kind": kind, "method": method, "size": int(st.st_size),
            "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}  # fmt: skip


def _walk(folder: Path):
    """Every file under a folder, without the folders of earlier runs."""
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return
    for p in entries:
        if p.is_dir():
            if p.name not in SKIP and not p.name.startswith("."):
                yield from _walk(p)
        elif p.is_file():
            yield p


def _kind_in_image_folder(ws, folder: Path, f: Path, stem: str) -> tuple[str, str | None]:
    rel = f.relative_to(folder).parts
    name = f.name
    if rel[0] == "methods" and len(rel) > 2:
        return "method_output", rel[1]
    if len(rel) > 1 and rel[0] in ("steps", "masks") and f.suffix.lower() in (".tif", ".tiff"):
        return "step_mask", None
    if len(rel) > 1 and rel[0] in ("analyses", "analysis"):
        return "analysis_output", None
    for end, kind in ((f"{stem}_nuclei.csv", "nuclei_table"), (f"{stem}_labels.tif", "labels"),
                      (f"{stem}_vrc.tif", "vrc_mask"), (f"{stem}_qc.png", "qc_picture"),
                      (f"{stem}_excluded_labels.tif", "excluded_labels")):  # fmt: skip
        if name == end:
            return kind, ws.active_method() if len(rel) == 1 else None
    if name == "settings.yaml":
        return "settings_as_run", None
    if name == "results_by_source.csv":
        return "results_by_source", None
    return "output", None


def _image_folders(ws, sha: str) -> list[Path]:
    """The folders an image's files are in (the ones whose change means: read again)."""
    out = [ws.image_path(sha).parent]
    try:
        out.append(ws.image_folder(sha))
    except RecapError:
        pass
    out += [ws.root / "snapshots", ws.root / "snapshots" / "regions"]
    return out


def scan_image(ws, sha: str) -> list[dict]:
    """An image's files as they are in the folders now."""
    from recap.db import MaskRow

    rows: dict[str, dict] = {}

    def add(f: Path, kind: str, method: str | None = None) -> None:
        r = _row(ws, f, kind, sha, method)
        if r is not None:
            rows[r["path"]] = r

    path = ws.image_path(sha)
    add(path, "image")
    stem = path.stem
    with ws.session() as s:
        from sqlmodel import select

        masks = list(s.exec(select(MaskRow).where(MaskRow.sha256 == sha)))
    corrected = {}
    for m in masks:
        for p, kind in ((m.path, "corrected_mask"), (m.vrc_path, "corrected_vrc_mask")):
            if p:
                f = Path(p) if Path(p).is_absolute() else ws.root / p
                corrected[f.resolve()] = kind
    try:
        folder = ws.image_folder(sha)
    except RecapError:
        folder = None
    if folder is not None and folder.is_dir():
        for f in _walk(folder):
            if f.resolve() in corrected:
                continue
            kind, method = _kind_in_image_folder(ws, folder, f, stem)
            add(f, kind, method)
    for f, kind in corrected.items():
        add(f, kind)
    shots = ws.root / "snapshots"
    for f in sorted(shots.glob(f"{stem}_*.png")) if shots.is_dir() else []:
        add(f, "snapshot")
    for f in sorted((shots / "regions").glob(f"{stem}_*.png")) if (shots / "regions").is_dir() else []:
        add(f, "region_picture")
    return list(rows.values())


def scan_workspace(ws) -> list[dict]:
    """The workspace's own files: settings, database, notebooks, modules, and the latest run's files."""
    from recap.layout import PROCESSED, RUNS

    rows = []

    def add(f: Path, kind: str) -> None:
        r = _row(ws, f, kind, None)
        if r is not None:
            rows.append(r)

    add(ws.root / "recap.yaml", "settings")
    add(ws.root / "recap-data" / "recap.db", "database")
    for f in sorted((ws.root / "notebooks").glob("*.py")) if (ws.root / "notebooks").is_dir() else []:
        add(f, "notebook")
    if (ws.root / "modules").is_dir():
        for f in _walk(ws.root / "modules"):
            add(f, "module")
    runs = ws.root / PROCESSED / RUNS
    latest = sorted(p for p in runs.iterdir() if p.is_dir()) if runs.is_dir() else []
    for f in sorted(latest[-1].iterdir()) if latest else []:
        if f.is_file():
            kind = ("run_summary" if f.name.startswith("image_summary_") else
                    "run_nuclei" if f.name.startswith("all_nuclei_") else "run_log")  # fmt: skip
            add(f, kind)
    return rows


def _newest(folders: list[Path]) -> float:
    """The latest change time among folders (adding or removing a file changes its folder's time)."""
    times = [0.0]
    for d in folders:
        try:
            times.append(d.stat().st_mtime)
        except OSError:
            pass
    return max(times)


def refresh(ws, shas: list[str] | None = None, workspace: bool = True) -> int:
    """Read the folders again into the table: these images' files (None: every image's) and, with
    workspace, the workspace's own. Returns how many files are recorded for them now."""
    from sqlmodel import delete

    from recap.db import FileRow

    if shas is None:
        shas = [r["sha256"] for r in ws.status() if r["state"] != "ignored"]
    found: list[dict] = []
    for sha in shas:
        try:
            found += scan_image(ws, sha)
        except (RecapError, OSError):
            continue
    own = scan_workspace(ws) if workspace else []
    at = _now()
    with ws.session() as s:
        for sha in shas:
            s.exec(delete(FileRow).where(FileRow.sha256 == sha))
        if workspace:
            s.exec(delete(FileRow).where(FileRow.sha256.is_(None)))
        for r in {r["path"]: r for r in found + own}.values():  # (a path once, also when two images share it)
            s.merge(FileRow(**r, indexed_at=at))
        s.commit()
    return len(found) + len(own)


def _stale(ws, sha: str | None, rows: list) -> bool:
    """Whether what is recorded for an image (None: the workspace) no longer matches the folders."""
    if not rows:
        return True
    try:
        at = min(dt.datetime.fromisoformat(r.indexed_at).timestamp() for r in rows)
    except (TypeError, ValueError):
        return True
    if sha is None:
        from recap.layout import PROCESSED, RUNS

        folders = [ws.root, ws.root / "notebooks", ws.root / "modules", ws.root / PROCESSED / RUNS]
    else:
        try:
            folders = _image_folders(ws, sha)
            folders += [p for p in ws.image_folder(sha).iterdir() if p.is_dir() and p.name not in SKIP]
        except (RecapError, OSError):
            return True
    if _newest(folders) >= at - SLACK_S:  # (with slack: file systems keep times to a second or two)
        return True
    return any(not (Path(r.path) if Path(r.path).is_absolute() else ws.root / r.path).exists() for r in rows)


def find(ws, image: str | None = None, kind: str | None = None, text: str | None = None,
         refresh_first: bool = False) -> list[dict[str, Any]]:  # fmt: skip
    """The workspace's files, from the database: [{"path" (absolute), "relative", "kind", "what",
    "image" (its name, or None for the workspace's own), "method", "size", "modified"}].

    image: an image's name or the start of its SHA-256 (WORKSPACE: the workspace's own files; None:
    everything). kind: one of KINDS. text: only paths containing it (any case). An image's rows are
    read again from its folders first when they changed (see the module's text); refresh_first
    reads them again whatever."""
    from sqlmodel import select

    from recap.db import FileRow

    if kind is not None and kind not in KINDS:
        raise RecapError(f"No kind of file named {kind!r}. Kinds: {', '.join(KINDS)}")
    names = {r["sha256"]: r["name"] for r in ws.status() if r["state"] != "ignored"}
    if image is None:
        wanted: list[str | None] = [*names, None]
    elif image == WORKSPACE:
        wanted = [None]
    else:
        hits = [s for s, n in names.items() if image in (n, Path(n).stem) or (len(image) >= 6 and s.startswith(image))]
        if len(hits) != 1:
            raise RecapError(f"{image!r} is {'more than one image' if hits else 'no image'} of this workspace "
                             "(recap status lists them)")  # fmt: skip
        wanted = [hits[0]]
    out = []
    for sha in wanted:
        with ws.session() as s:
            cond = FileRow.sha256.is_(None) if sha is None else FileRow.sha256 == sha
            rows = list(s.exec(select(FileRow).where(cond)))
        if refresh_first or _stale(ws, sha, rows):
            refresh(ws, [] if sha is None else [sha], workspace=sha is None)
            with ws.session() as s:
                rows = list(s.exec(select(FileRow).where(cond)))
        for r in sorted(rows, key=lambda r: (list(KINDS).index(r.kind) if r.kind in KINDS else 99, r.path)):
            if (kind and r.kind != kind) or (text and text.lower() not in r.path.lower()):
                continue
            p = Path(r.path) if Path(r.path).is_absolute() else ws.root / r.path
            out.append({"path": str(p), "relative": r.path, "kind": r.kind, "what": KINDS.get(r.kind, ""),
                        "image": names.get(sha) if sha else None, "method": r.method, "size": r.size,
                        "modified": r.modified})  # fmt: skip
    return out
