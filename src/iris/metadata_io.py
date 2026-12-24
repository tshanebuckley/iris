"""Metadata in and out of a workspace as one YAML document: to fill in elsewhere (a text editor, another
program, a phone at the microscope) and bring back.

    iris_metadata: 1
    workspace: {viral_strain: KOS}                 # every image
    batches:
      "stain 2026-11-03": {moi: 1}                 # every image of a staining batch
    images:
      day79_01.tif: {treatment: mock}              # by file name ...
      "day79_1*.tif": {treatment: "acyclovir 50 uM"}   # ... or a pattern (* and ?), each matching image

Any of workspace, batches and images may be left out. A value of null (or empty) removes the field at
that level. Applying it changes metadata only (iris.settings: metadata.<field>), so no result goes
out of date. `plan` says what a document would do, and what in it matches nothing, before `apply`.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from iris.errors import IrisError

VERSION = 1


@dataclass
class Step:
    level: str  # workspace | batch | image
    target: str  # "" | the batch's name | the image's sha256
    label: str  # for people: "workspace", "batch stain A", "img1.tif"
    values: dict[str, Any]


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # names that match nothing, values that cannot be stored

    def summary(self) -> str:
        n = {lv: sum(s.level == lv for s in self.steps) for lv in ("workspace", "batch", "image")}
        fields = sorted({k for s in self.steps for k in s.values})
        parts = [f"{n['image']} image(s)"] if n["image"] else []
        parts += [f"{n['batch']} batch(es)"] if n["batch"] else []
        parts += ["the workspace"] if n["workspace"] else []
        text = f"Metadata for {', '.join(parts) or 'nothing'}" + (f": {', '.join(fields)}" if fields else "")
        return text + (f". Not used: {'; '.join(self.problems)}" if self.problems else "")


def export(ws) -> dict[str, Any]:
    """The workspace's metadata as a document: what each level itself holds (not what it inherits)."""
    from iris.levels import METADATA

    doc: dict[str, Any] = {"iris_metadata": VERSION}
    own = dict(ws.settings().metadata)
    if own:
        doc["workspace"] = own
    lv = ws._levels()
    batches = {name: dict(e[METADATA]) for name, e in (lv.get("batches") or {}).items() if (e or {}).get(METADATA)}
    if batches:
        doc["batches"] = batches
    names = {r["path"]: r["name"] for r in ws.status()}
    images = {names.get(path, Path(path).name): dict(e[METADATA])
              for path, e in (lv.get("images") or {}).items() if (e or {}).get(METADATA)}  # fmt: skip
    if images:
        doc["images"] = images
    return doc


def template(ws) -> dict[str, Any]:
    """export(), with every image listed (its own fields, or none yet): a table to fill in."""
    doc = export(ws)
    own = doc.get("images", {})
    doc["images"] = {r["name"]: own.get(r["name"], {}) for r in ws.status() if r["state"] != "ignored"}
    return doc


def dump(doc: dict[str, Any]) -> str:
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)


def load(text: str) -> dict[str, Any]:
    """A document from YAML text, checked: its version and its shape."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise IrisError(f"not valid YAML: {e}") from e
    if isinstance(doc, dict) and "recap_metadata" in doc and "iris_metadata" not in doc:
        doc["iris_metadata"] = doc.pop("recap_metadata")  # (a document written before IRIS 7, when it was recap)
    if not isinstance(doc, dict) or "iris_metadata" not in doc:
        raise IrisError("not an IRIS metadata document: it needs a first line `iris_metadata: 1`")
    if doc["iris_metadata"] != VERSION:
        raise IrisError(f"iris_metadata: {doc['iris_metadata']} is not a version this IRIS reads ({VERSION})")
    extra = set(doc) - {"iris_metadata", "workspace", "batches", "images"}
    if extra:
        raise IrisError(f"unknown section(s): {', '.join(sorted(map(str, extra)))} (workspace, batches, images)")
    for section in ("workspace", "batches", "images"):
        if doc.get(section) is not None and not isinstance(doc[section], dict):
            raise IrisError(f"{section}: must be a mapping")
    return doc


def _values(raw, where: str, problems: list[str]) -> dict[str, Any]:
    from iris.config import metadata_field

    out: dict[str, Any] = {}
    if raw is None:
        return out
    if not isinstance(raw, dict):
        problems.append(f"{where}: its fields must be a mapping")
        return out
    for k, v in raw.items():
        try:
            name = metadata_field(k)
        except ValueError as e:
            problems.append(f"{where}: {e}")
            continue
        if v is not None and not isinstance(v, (str, int, float, bool)):
            problems.append(f"{where}: {name} must be text, a number or yes/no")
            continue
        out[name] = v
    return out


def plan(ws, doc: dict[str, Any]) -> Plan:
    """What applying a document would set, level by level, and what in it cannot be used."""
    p = Plan()
    if v := _values(doc.get("workspace"), "workspace", p.problems):
        p.steps.append(Step("workspace", "", "workspace", v))
    known = {b["name"] for b in ws.batches()}
    for name, raw in (doc.get("batches") or {}).items():
        if str(name) not in known:
            p.problems.append(f"no batch {name!r}")
        elif v := _values(raw, f"batch {name}", p.problems):
            p.steps.append(Step("batch", str(name), f"batch {name}", v))
    rows = [r for r in ws.status() if r["state"] != "ignored"]
    per_image: dict[str, tuple[str, dict]] = {}
    for pattern, raw in (doc.get("images") or {}).items():
        pat = str(pattern)
        hits = [r for r in rows if r["name"] == pat or r["path"] == pat] or [
            r for r in rows if fnmatch.fnmatchcase(r["name"], pat)
        ]
        if not hits:
            p.problems.append(f"no image named {pat!r}")
            continue
        v = _values(raw, pat, p.problems)
        for r in hits:  # (a later entry adds to, or replaces, an earlier one for the same image)
            per_image.setdefault(r["sha256"], (r["name"], {}))[1].update(v)
    for sha, (name, v) in per_image.items():
        if v:
            p.steps.append(Step("image", sha, name, v))
    return p


def apply(ws, p: Plan) -> list[str]:
    """Carry out a plan; returns one line per level written."""
    said = []
    for s in p.steps:
        if s.level == "workspace":
            said += ws.set_metadata([], "workspace", s.values)
        elif s.level == "batch":
            sha = next((x for x, b in ws.image_batches().items() if b == s.target), None)
            if sha is None:
                said.append(f"batch {s.target}: no images, nothing set")
                continue
            said += ws.set_metadata([sha], "batch", s.values)
        else:
            said += ws.set_metadata([s.target], "image", s.values)
    return said


def import_file(ws, path: Path, dry_run: bool = False) -> Plan:
    p = plan(ws, load(Path(path).read_text(encoding="utf-8")))
    if not dry_run:
        apply(ws, p)
    return p
