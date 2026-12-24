"""Pins: exactly which code and which data made each result, so a result can be reproduced and
IRIS can tell when one no longer matches what the workspace would make now.

    module pin       a module's version, content hash (and git commit): from iris-modules.lock
    requires pins    the pins of every module a module needs (its `requires`, all the way down)
    counting pin     the mask and ICP8 calls an analysis used: a counting run (method, run stamp,
                     and the pins of the module that counted, as the run recorded them) or a
                     corrected mask (its number, when it was saved, the person's ICP8 marks)
    input pins       for an analysis that needs another analysis's saved result: that result's
                     module pin and the SHA-256 of its record

Every run records the pins of the workspace's modules (run log `run.pins`, and the database's
runs.pins); every saved analysis records `pins` in its JSON. result_state() compares a saved
analysis with what the workspace has now.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from iris import __version__


def module_pin(locked) -> dict[str, Any]:
    """A locked module (iris.modules.spec.Locked) as a pin."""
    return {"version": locked.version, "hash": locked.hash, "commit": locked.commit, "source": locked.source}


def lock_pins(lock) -> dict[str, dict]:
    """Every module of a lock, pinned."""
    return {name: module_pin(lk) for name, lk in (lock.modules.items() if lock else [])}


def requires_closure(lock, name: str) -> dict[str, dict]:
    """The pins of every module `name` needs, directly or through another module."""
    out: dict[str, dict] = {}
    todo = list((lock.modules[name].requires if lock and name in lock.modules else {}).keys())
    while todo:
        req = todo.pop()
        if req in out or req not in lock.modules:
            continue
        out[req] = module_pin(lock.modules[req])
        todo.extend(lock.modules[req].requires)
    return dict(sorted(out.items()))


def code_change(a: dict | None, b: dict | None) -> str | None:
    """How module code changed from pin a (what made a result) to pin b (now), or None when the
    result still stands. By the module versioning rules (docs/modules.md: MAJOR when results
    change, MINOR for new analyses or options, PATCH for fixes that change no number), only a new
    MAJOR version changes results, so a MINOR or PATCH one is None; the same version with other
    files (code changed without a new version) is a change, as IRIS cannot tell what it did."""
    if not a or not b:
        return "unknown"
    va, vb = a.get("version"), b.get("version")
    if va == vb:
        return None if a.get("hash") == b.get("hash") else "its files changed"
    try:
        from packaging.version import Version

        pa, pb = Version(va), Version(vb)
        if pa.major == pb.major:
            return None  # (a MINOR or PATCH version: no result changes)
    except Exception:  # noqa: BLE001 (not a version number: a change)
        pass
    return f"{va} -> {vb}"


def same_code(a: dict | None, b: dict | None) -> bool:
    return code_change(a, b) is None


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def counting_pin(ws, sha: str, method: str, source: str = "auto") -> dict[str, Any] | None:
    """The mask and ICP8 calls an analysis of this image would use now (as mask_and_table chooses)."""
    corrected = ws.corrected_mask(sha) if source in ("auto", "corrected") else None
    if corrected is not None and Path(corrected["path"]).is_file():
        marks = json.dumps(corrected.get("vrc") or {}, sort_keys=True)
        return {"kind": "corrected", "mask": corrected["number"], "saved_at": corrected.get("edited_at"),
                "vrc_marks": hashlib.sha256(marks.encode()).hexdigest()[:16]}  # fmt: skip
    runs = [r for r in ws.image(sha)["results"] if r.get("counting_method") == method]
    if not runs:
        return None
    r = runs[-1]
    pin: dict[str, Any] = {"kind": "run", "method": method, "run": r.get("stamp"),
                           "settings": r.get("settings_hash")}  # fmt: skip
    pins = ws.run_pins(r["run_id"]) if hasattr(ws, "run_pins") else None
    if pins:
        pin["iris"] = pins.get("iris") or pins.get("recap")  # ("recap": a run made before IRIS 7)
        pin["module"] = (pins.get("modules") or {}).get(pins.get("module") or "")
    return pin


def same_counting(saved: dict | None, now: dict | None) -> bool:
    keys = ("kind", "method", "run", "mask", "saved_at", "vrc_marks")
    return bool(saved) and bool(now) and all(saved.get(k) == now.get(k) for k in keys)


def analysis_pins(lock, module: str, needs, counting: dict | None, inputs: dict[str, dict]) -> dict[str, Any]:
    """What a saved analysis records about how it was made."""
    return {
        "iris": __version__,
        "module": module_pin(lock.modules[module]) if lock and module in lock.modules else None,
        "requires": requires_closure(lock, module),
        "counting": counting,
        "inputs": inputs,
    }


def input_pin(record_path: Path) -> dict[str, Any]:
    rec = json.loads(Path(record_path).read_text(encoding="utf-8"))
    return {"version": rec.get("version"), "record": file_sha256(record_path)}


def compare(saved: dict | None, now: dict) -> list[str]:
    """Why a saved analysis (its pins) no longer matches what the workspace would make now; []
    when it still does. Records from before 5.7.4 have no pins: their reason says so."""
    if not saved:
        return ["it was saved before IRIS recorded what made it (IRIS 5.7.4): run it again to pin it"]
    why = []
    change = code_change(saved.get("module"), now.get("module"))
    if change:
        why.append(f"the module changed ({change})")
    for req, pin in (now.get("requires") or {}).items():
        change = code_change((saved.get("requires") or {}).get(req), pin)
        if change:
            why.append(f"the module it needs, {req}, changed ({change})")
    if (saved.get("counting") or now.get("counting")) and not same_counting(saved.get("counting"), now.get("counting")):
        s, n = saved.get("counting") or {}, now.get("counting") or {}
        if n.get("kind") == "corrected" and s.get("kind") != "corrected":
            why.append("the image has a corrected mask now")
        elif n.get("kind") == "corrected":
            why.append("its corrected mask changed")
        elif not n:
            why.append("its counts are gone")
        else:
            why.append(f"the image was counted again ({s.get('run') or '?'} -> {n.get('run')})")
    for ref, pin in (now.get("inputs") or {}).items():
        if (saved.get("inputs") or {}).get(ref, {}).get("record") != pin.get("record"):
            why.append(f"{ref.replace('/', ' / ')}, which it uses, was saved again")
    return why
