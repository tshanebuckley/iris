"""`iris ai ...`: what AI apps may see, which one the Assistant button opens, and the modules an AI
drafted. Registered in cli.py. (IRIS's own chat and its commands were removed in 5.17.)"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from iris.errors import IrisError

ai_app = typer.Typer(rich_markup_mode=None, no_args_is_help=True)
drafts_app = typer.Typer(rich_markup_mode=None, no_args_is_help=True)
ai_app.add_typer(drafts_app, name="drafts", help="Modules an AI wrote: review, enable, discard.")


def _fail(msg: str):
    typer.echo(f"ERROR: {msg}", err=True)
    raise typer.Exit(1)


def _who() -> str | None:
    from iris.usersettings import default_counter_name

    try:
        return default_counter_name()
    except Exception:  # noqa: BLE001
        return None


@drafts_app.command("list")
def drafts_list(workspace: Annotated[Path, typer.Option("--workspace", "-w")] = Path(".")) -> None:
    """The workspace's module drafts."""
    from iris.ai import drafts
    from iris.cli import _ws

    ws = _ws(workspace, settings=False)
    rows = drafts.list_drafts(ws.root)
    if not rows:
        typer.echo("No drafts.")
    for d in rows:
        what = f"changes module {d['revises']}" if d.get("revises") else "new module"
        when = "enabled automatically when its tests pass" if d.get("enable_when_ready") else "you review and enable it"
        typer.echo(f"{d['name']}: {d.get('title') or d.get('error')} ({what}; {d.get('commits', 0)} change(s); {when})")


@drafts_app.command("review")
def drafts_review(name: str, workspace: Annotated[Path, typer.Option("--workspace", "-w")] = Path(".")) -> None:
    """Show a draft: its history and every file, to read before enabling it."""
    from iris.ai import drafts
    from iris.cli import _ws
    from iris.modules import vcs

    ws = _ws(workspace, settings=False)
    try:
        folder = drafts.draft_folder(ws.root, name)
    except IrisError as e:
        _fail(str(e))
    for e in vcs.log(folder):
        typer.echo(f"{e['commit']}  {e['message']}  ({e['author'].split(' <')[0]})")
    for rel in drafts.files(ws.root, name):
        typer.echo(f"\n===== {rel} =====\n{drafts.read_file(ws.root, name, rel)}")


@drafts_app.command("enable")
def drafts_enable(
    name: str,
    version: Annotated[
        str | None, typer.Option(help="Default: 0.1.0 for a new module, the next minor version for a change.")
    ] = None,
    workspace: Annotated[Path, typer.Option("--workspace", "-w")] = Path("."),
) -> None:
    """Make a draft one of the workspace's modules (after you have read it): tests, release, lock."""
    from iris.ai import drafts
    from iris.cli import _ws

    ws = _ws(workspace, settings=False)
    try:
        version = drafts.enable(ws.root, name, version, who=_who())
    except IrisError as e:
        _fail(str(e))
    typer.echo(f"{name} {version} enabled: modules/{name}, locked in iris-modules.lock.")


@drafts_app.command("ask-first")
def drafts_ask_first(
    on: Annotated[str | None, typer.Argument(help="yes or no (nothing: show the setting).")] = None,
) -> None:
    """Whether a module an assistant writes waits for you (yes), or is enabled when its tests pass (no, default)."""
    from iris.ai import config

    s = config.load()
    if on is not None:
        if on.lower() not in ("yes", "no", "on", "off"):
            _fail("say yes or no")
        s.ask_before_enabling = on.lower() in ("yes", "on")
        config.save(s)
    typer.echo(
        "Modules an assistant writes: "
        + ("wait for you to review and enable them." if s.ask_before_enabling else "enabled when their tests pass.")
    )


@drafts_app.command("auto")
def drafts_auto(
    name: str,
    on: Annotated[bool, typer.Option("--on/--off", help="Enable it automatically when its tests pass.")] = True,
    workspace: Annotated[Path, typer.Option("--workspace", "-w")] = Path("."),
) -> None:
    """Change what happens when a draft's tests pass: enable it automatically (--on), or wait for you (--off)."""
    from iris.ai import drafts
    from iris.cli import _ws

    ws = _ws(workspace, settings=False)
    try:
        drafts.draft_folder(ws.root, name)
    except IrisError as e:
        _fail(str(e))
    drafts.set_choice(ws.root, name, on, _who())
    typer.echo(f"{name}: " + ("enabled automatically when its tests pass." if on else "you review and enable it."))


@drafts_app.command("discard")
def drafts_discard(name: str, workspace: Annotated[Path, typer.Option("--workspace", "-w")] = Path(".")) -> None:
    """Delete a draft."""
    from iris.ai import drafts
    from iris.cli import _ws

    ws = _ws(workspace, settings=False)
    try:
        drafts.discard(ws.root, name)
    except IrisError as e:
        _fail(str(e))
    typer.echo(f"Draft {name} deleted.")


@ai_app.command("science-skills")
def ai_science_skills(
    fetch: Annotated[
        bool, typer.Option("--fetch", help="Download the whole collection (177 skills, about 27 MB) from GitHub.")
    ] = False,
    remove: Annotated[bool, typer.Option("--remove", help="Take the downloaded collection away again.")] = False,
) -> None:
    """General science skills for the assistant: iris ai science-skills [--fetch | --remove]

    IRIS carries 17 skills from Scientific Agent Skills by K-Dense (MIT): statistics, statistical
    power, experimental design, plots, exploratory data analysis, microscopy image analysis,
    scientific writing. The assistant reads them through IRIS (read_skill, as science-NAME);
    nothing is installed. --fetch adds the rest of the collection, in IRIS's settings folder.
    Without an option: what is there."""
    from iris.ai import science

    try:
        if fetch:
            got = science.fetch()
            typer.echo(f"Fetched {got['skills']} science skills into {got['folder']}.")
        elif remove:
            typer.echo("Removed the downloaded collection." if science.remove() else "Nothing was downloaded.")
    except IrisError as e:
        typer.echo(f"ERROR: {e}", err=True)
        raise typer.Exit(1) from None
    found = science.folders()
    own = science.bundled()
    typer.echo(f"{len(found)} science skills ({len(own)} come with IRIS"
               + (f", {len(found) - len(own)} more downloaded: {science.fetched_dir()}" if science.is_fetched()
                  else "; the rest: iris ai science-skills --fetch") + "):")  # fmt: skip
    for n in own:
        typer.echo(f"  science-{n}")
    typer.echo(f"From https://github.com/{science.REPO} (MIT), commit {science.COMMIT[:12]}.")


@ai_app.command("assistant")
def ai_assistant(
    name: Annotated[str | None, typer.Argument(help="claude-desktop (Claude), opencode or claude-code.")] = None,
) -> None:
    """Which assistant the app's Assistant button opens (no NAME: show it)."""
    from iris.ai import launch

    if name is not None:
        try:
            launch.choose(name)
        except IrisError as e:
            _fail(str(e))
    for key, label in launch.ASSISTANTS.items():
        mark = "*" if key == launch.chosen() else " "
        added = "  (IRIS added)" if launch.is_added(key) else "  (IRIS not added yet)"
        typer.echo(f" {mark} {key:15} {label}{added}")
    typer.echo("Add IRIS to one: iris mcp --connect claude-desktop | copilot | opencode | claude-code")
