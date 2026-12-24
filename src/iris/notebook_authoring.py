"""Notebooks written by an AI (the assistant, or an AI app through `iris mcp`): checked before
they replace anything.

A workspace's analyses beyond IRIS's own are marimo notebooks in its notebooks/ folder (they
read results with iris.notebook_data, compute with iris.quantify or the modules' analyses, and
show plots, tables and widgets). New image processing (a way of segmenting or counting, a
measurement saved for every image) is a module instead: see iris.ai.drafts.

write() puts the new text in notebooks/.drafts/<name>.py, checks it (`marimo check`, then a run
from top to bottom against the workspace, in its own process), and only if both pass moves it to
notebooks/<name>.py, keeping the version it replaces in notebooks/.kept/. A draft that fails
stays in .drafts/ with the errors, for the next try.
"""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

from iris.errors import IrisError
from iris.notebook import _NAME, available

TIMEOUT_S = 300


def _name(name: str) -> str:
    name = name.strip().removesuffix(".py")
    if not _NAME.match(name):
        raise IrisError(f"{name!r} is not a notebook name: letters, digits, - and _ only, starting with a letter")
    from iris.notebook import check_not_a_package

    check_not_a_package(name)
    return name


def folder(root: Path) -> Path:
    return Path(root) / "notebooks"


def list_notebooks(root: Path) -> list[dict]:
    """The workspace's notebooks (IRIS's own are there once opened): name, what it is, size."""
    out = []
    for name, what in available(root).items():
        p = folder(root) / f"{name}.py"
        out.append({"name": name, "about": what, "lines": len(p.read_text(encoding="utf-8").splitlines())
                    if p.is_file() else None, "in_workspace": p.is_file()})  # fmt: skip
    return out


def read(root: Path, name: str) -> str:
    from iris.notebook import template

    name = _name(name)
    p = folder(root) / f"{name}.py"
    if p.is_file():
        return p.read_text(encoding="utf-8")
    try:
        return template(name).read_text(encoding="utf-8")
    except IrisError:
        raise IrisError(f"no notebook {name} in this workspace (list_notebooks)") from None


def check(path: Path, root: Path, timeout: float = TIMEOUT_S) -> tuple[bool, str]:
    """`marimo check`, then the notebook run from top to bottom on the workspace (no browser)."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = {**os.environ, "MPLBACKEND": "Agg"}
    lint = subprocess.run([sys.executable, "-P", "-m", "marimo", "check", str(path)], capture_output=True, text=True,
                          timeout=120, creationflags=flags, env=env)  # fmt: skip
    if lint.returncode != 0:
        return False, "marimo check:\n" + (lint.stdout + lint.stderr)[-4000:]
    try:
        run = subprocess.run([sys.executable, str(path), "--workspace", str(Path(root).resolve())],
                             capture_output=True, text=True, timeout=timeout, cwd=str(root), creationflags=flags,
                             env=env)  # fmt: skip
    except subprocess.TimeoutExpired:
        return False, f"running it took longer than {timeout:.0f} s"
    if run.returncode != 0:
        return False, "running it from top to bottom:\n" + (run.stdout + run.stderr)[-4000:]
    return True, "marimo check passed; it ran from top to bottom on this workspace"


def write(root: Path, name: str, content: str) -> dict:
    """Check `content` as notebook `name`; if it passes, it becomes notebooks/<name>.py (the old one
    kept in notebooks/.kept/). Returns {"saved": path | None, "passed": bool, "output": ...}."""
    name = _name(name)
    if "marimo.App(" not in content or "@app.cell" not in content:
        raise IrisError("not a marimo notebook: it needs `app = marimo.App(...)` and `@app.cell` functions")
    drafts = folder(root) / ".drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    draft = drafts / f"{name}.py"
    draft.write_text(content, encoding="utf-8")
    ok, out = check(draft, root)
    if not ok:
        return {"saved": None, "passed": False, "draft": str(draft), "output": out}
    target = folder(root) / f"{name}.py"
    kept = None
    if target.is_file():
        (folder(root) / ".kept").mkdir(exist_ok=True)
        kept = folder(root) / ".kept" / f"{name}.{dt.datetime.now():%Y%m%d_%H%M%S}.py"
        target.replace(kept)
    draft.replace(target)
    return {"saved": str(target), "passed": True, "kept_previous": str(kept) if kept else None, "output": out}
