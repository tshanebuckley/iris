"""The reference pages name everything the program has: a command, a tool of the assistant or a
source file that is added without a line in the documentation fails here."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def _commands() -> list[str]:
    import typer

    from iris.cli import app

    out = []

    def walk(cmd, prefix):
        for name, sub in sorted(getattr(cmd, "commands", {}).items()):
            if getattr(sub, "hidden", False):
                continue
            full = f"{prefix} {name}"
            if getattr(sub, "commands", None):
                walk(sub, full)
                if sub.callback is None or not sub.invoke_without_command:
                    continue
            out.append(full)

    walk(typer.main.get_command(app), "iris")
    return out


def test_every_command_is_in_the_command_line_page():
    page = (DOCS / "command-line.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"^\| `(iris [a-z -]+)` \|", page, flags=re.M))
    commands = set(_commands())
    assert commands - listed == set(), "add to docs/command-line.md (Every command)"
    assert listed - commands == set(), "no longer commands: take out of docs/command-line.md"


def test_every_tool_of_the_assistant_is_in_its_page():
    from iris import mcp_server
    from iris.ai import tools

    page = (DOCS / "assistant-tools.md").read_text(encoding="utf-8")
    listed = re.findall(r"^\| `([a-z_0-9]+)`( \*)? \|", page, flags=re.M)
    assert {n for n, _ in listed} == set(mcp_server.TOOLS), "docs/assistant-tools.md and mcp_server.TOOLS differ"
    assert {n for n, star in listed if star} == set(tools.NEEDS_APPROVAL) & set(mcp_server.TOOLS)


def test_every_source_file_is_in_the_developer_pages():
    arch = (DOCS / "architecture.md").read_text(encoding="utf-8")
    gui = (DOCS / "gui.md").read_text(encoding="utf-8")
    src = ROOT / "src" / "iris"
    missing = [p.stem for p in sorted(src.glob("*.py")) if not p.stem.startswith("__") and p.stem not in arch]
    assert missing == [], "add to the table in docs/architecture.md"
    missing = [p.name for p in sorted((src / "gui").glob("*.py")) if not p.stem.startswith("__") and p.stem not in gui]
    assert missing == [], "add to the table in docs/gui.md"


def test_the_pages_link_to_files_that_exist():
    pages = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", *DOCS.rglob("*.md")]
    broken = []
    for page in pages:
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("mailto:"):
                continue
            if not (page.parent / target).exists():
                broken.append(f"{page.relative_to(ROOT)}: {target}")
    assert broken == []


def test_every_environment_variable_is_in_the_command_line_page():
    page = (DOCS / "command-line.md").read_text(encoding="utf-8")
    used = set()
    for folder in ("src/iris", "packaging"):
        for f in (ROOT / folder).rglob("*"):
            if f.suffix in (".py", ".sh", ".ps1") and "science_skills" not in f.parts:
                used |= set(re.findall(r"\bIRIS_[A-Z][A-Z_]+\b", f.read_text(encoding="utf-8")))
    used -= {"IRIS_AI_MODELS"}  # (of a version before 5.17: only looked at when uninstalling)
    assert sorted(v for v in used if v not in page) == [], "add to Environment variables in docs/command-line.md"
