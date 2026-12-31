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

#: labdomain's document version, as labtrack and LabelForge write it (`lab: 1`).
LAB_VERSION = 1

#: A stain whose target is one of these is a control, not a protein the slide was stained for.
NOT_A_PROTEIN = {"no primary", "none", "secondary only", "unstained"}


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


def _mapping(value: Any) -> dict[str, Any]:
    """`value` if it is a mapping, else an empty one. The document is another program's and may be hand
    edited, so a part of it that is not the shape it should be is passed over rather than thrown at the
    person as a traceback."""
    return value if isinstance(value, dict) else {}


def _listing(value: Any) -> list[Any]:
    """`value` if it is a list, else an empty one. As `_mapping`."""
    return value if isinstance(value, list) else []


def stained_for(item: dict[str, Any]) -> list[str]:
    """The proteins a slide was stained for, as IRIS names stains (lower case), in the order met and
    without repeats. A slide carries a stain for each of its regions (left, middle, right) and the
    image does not say which region it is, so all of them are offered. Controls are left out: "no
    primary" is not a protein anyone stained for."""
    out: dict[str, None] = {}
    for x in _listing(_mapping(item).get("stains")):
        for section in _listing(_mapping(_mapping(x).get("record")).get("sections")):
            for stain in _listing(_mapping(section).get("stains")):
                target = str(_mapping(stain).get("target") or "").strip()
                if target and target.lower() not in NOT_A_PROTEIN:
                    try:
                        out.setdefault(metadata_field_name(target), None)
                    except ValueError:
                        continue
    return list(out)


def made_from(item: dict[str, Any]) -> list[str]:
    """What the thing was made from, as the codes written on those things, in the order given.

    A source is a code and, where the code is a plate's, the well within it, so `P-0001 A5` names
    one well of one plate. labdomain carried this as a line of text under `details` until it became
    a list of sources, and IRIS never read the text form: the codes were joined with commas and a
    well joined to its code with a space, so nothing could tell a well from a code with a space in
    it. Now that each part is its own, an image can say what the slide in it came from."""
    out: list[str] = []
    for source in _listing(_mapping(item).get("made_from")):
        parts = _mapping(source)
        code = str(parts.get("code") or "").strip()
        if not code:
            continue
        well = str(parts.get("well") or "").strip()
        out.append(f"{code} {well}" if well else code)
    return out


def metadata_field_name(name: str) -> str:
    """`iris.config.metadata_field`, imported here so that this module is read without a workspace."""
    from iris.config import metadata_field

    return metadata_field(name)


def from_labdomain(doc: dict[str, Any]) -> dict[str, Any]:
    """A labdomain document (what labtrack's QR codes hold and its metadata file writes) as an IRIS
    metadata document. Each item becomes a pattern matching the images with its code in their file
    name, as in day79_SL-0004_01.tif, and its details become fields.

    Nothing is worked out here that the document itself does not say, beyond putting a stain's
    targets under `stained_for`: what the gap between an infection and the fixation means is the
    reader's business, and both ends of it are kept so that reader can say."""
    images: dict[str, Any] = {}
    for item in _listing(_mapping(doc).get("items")):
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "").strip()
        if not code:
            continue
        fields: dict[str, Any] = {"code": code}
        for key, value in _mapping(item.get("of")).items():
            _put(fields, key, value)
        for key in ("age_days", "collected", "fixed", "made", "label"):
            if item.get(key) not in (None, ""):
                _put(fields, key, item[key])
        for x in _listing(item.get("exposures")):
            if not isinstance(x, dict):
                continue
            condition = str(x.get("condition") or "").strip()
            if not condition:
                continue
            record = _mapping(x.get("record"))
            said = x.get("text") or record.get("name")
            _put(fields, condition, said)
            _put(fields, f"{condition}_from", x.get("from"))
            for key, value in record.items():
                # What the condition is already called is not written twice under its own key.
                if isinstance(value, (str, int, float, bool)) and value != said:
                    _put(fields, f"{condition}_{key}", value)
        proteins = stained_for(item)
        if proteins:
            fields["stained_for"] = ", ".join(proteins)
        sources = made_from(item)
        if sources:
            fields["made_from"] = ", ".join(sources)
        images[f"*{code}*"] = fields
    return {"iris_metadata": VERSION, "images": images}


def _put(fields: dict[str, Any], name: str, value: Any) -> None:
    """One field, under a name IRIS can store it as; anything else is left out rather than refused,
    because the document is another program's and may hold more than IRIS has a name for."""
    if value in (None, "") or not isinstance(value, (str, int, float, bool)):
        return
    try:
        fields[metadata_field_name(name)] = value
    except ValueError:
        return


def load(text: str) -> dict[str, Any]:
    """A document from YAML text, checked: its version and its shape. A labdomain document (`lab: 1`),
    as labtrack and LabelForge write, is read as well and turned into this one's shape."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise IrisError(f"not valid YAML: {e}") from e
    if isinstance(doc, dict) and "lab" in doc and "iris_metadata" not in doc:
        if doc["lab"] != LAB_VERSION:
            raise IrisError(f"lab: {doc['lab']} is not a labdomain version this IRIS reads ({LAB_VERSION})")
        if not isinstance(doc.get("items"), list):
            raise IrisError("a labdomain document needs a list of items")
        return from_labdomain(doc)
    if not isinstance(doc, dict) or "iris_metadata" not in doc:
        raise IrisError("not an IRIS metadata document: it needs a first line `iris_metadata: 1` (or `lab: 1`)")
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
