"""`recap ai ...`: what AI apps may see, which one the Assistant button opens, and the modules an AI
drafted. Registered in cli.py. (recap's own chat and its commands were removed in 5.17.)"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from recap.errors import RecapError

ai_app = typer.Typer(rich_markup_mode=None, no_args_is_help=True)
drafts_app = typer.Typer(rich_markup_mode=None, no_args_is_help=True)
ai_app.add_typer(drafts_app, name="drafts", help="Modules an AI wrote: review, enable, discard.")


def _fail(msg: str):
    typer.echo(f"ERROR: {msg}", err=True)
    raise typer.Exit(1)


def _who() -> str | None:
    from recap.usersettings import default_counter_name

    try:
        return default_counter_name()
    except Exception:  # noqa: BLE001
        return None


@ai_app.command("policy")
def ai_policy(
    choice: Annotated[str | None, typer.Argument(help="numbers, previews or anything.")] = None,
) -> None:
    """What the AI may see: numbers only (default), small previews when you allow each, or anything."""
    from recap.ai import config

    s = config.load()
    if choice is None:
        for k, text in config.POLICY_TEXT.items():
            typer.echo(f"{'*' if s.policy == k else ' '} {k:9} {text}")
        return
    if choice not in config.POLICY_TEXT:
        _fail("choose numbers, previews or anything")
    s.policy = choice
    config.save(s)
    typer.echo(f"Data policy: {config.POLICY_TEXT[choice]}.")


@drafts_app.command("list")
def drafts_list(workspace: Annotated[Path, typer.Option("--workspace", "-w")] = Path(".")) -> None:
    """The workspace's module drafts."""
    from recap.ai import drafts
    from recap.cli import _ws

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
    from recap.ai import drafts
    from recap.cli import _ws
    from recap.modules import vcs

    ws = _ws(workspace, settings=False)
    try:
        folder = drafts.draft_folder(ws.root, name)
    except RecapError as e:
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
    from recap.ai import drafts
    from recap.cli import _ws

    ws = _ws(workspace, settings=False)
    try:
        version = drafts.enable(ws.root, name, version, who=_who())
    except RecapError as e:
        _fail(str(e))
    typer.echo(f"{name} {version} enabled: modules/{name}, locked in recap-modules.lock.")


@drafts_app.command("auto")
def drafts_auto(
    name: str,
    on: Annotated[bool, typer.Option("--on/--off", help="Enable it automatically when its tests pass.")] = True,
    workspace: Annotated[Path, typer.Option("--workspace", "-w")] = Path("."),
) -> None:
    """Change what happens when a draft's tests pass: enable it automatically (--on), or wait for you (--off)."""
    from recap.ai import drafts
    from recap.cli import _ws

    ws = _ws(workspace, settings=False)
    try:
        drafts.draft_folder(ws.root, name)
    except RecapError as e:
        _fail(str(e))
    drafts.set_choice(ws.root, name, on, _who())
    typer.echo(f"{name}: " + ("enabled automatically when its tests pass." if on else "you review and enable it."))


@drafts_app.command("discard")
def drafts_discard(name: str, workspace: Annotated[Path, typer.Option("--workspace", "-w")] = Path(".")) -> None:
    """Delete a draft."""
    from recap.ai import drafts
    from recap.cli import _ws

    ws = _ws(workspace, settings=False)
    try:
        drafts.discard(ws.root, name)
    except RecapError as e:
        _fail(str(e))
    typer.echo(f"Draft {name} deleted.")


@ai_app.command("assistant")
def ai_assistant(
    name: Annotated[str | None, typer.Argument(help="claude-desktop (Claude), opencode or claude-code.")] = None,
) -> None:
    """Which assistant the app's Assistant button opens (no NAME: show it)."""
    from recap.ai import launch

    if name is not None:
        try:
            launch.choose(name)
        except RecapError as e:
            _fail(str(e))
    for key, label in launch.ASSISTANTS.items():
        mark = "*" if key == launch.chosen() else " "
        added = "  (recap added)" if launch.is_added(key) else "  (recap not added yet)"
        typer.echo(f" {mark} {key:15} {label}{added}")
    typer.echo("Add recap to one: recap mcp --connect claude-desktop | copilot | opencode | claude-code")
