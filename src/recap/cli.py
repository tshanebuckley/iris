"""Command line interface. Only argument parsing, messages and exit codes live here; all work is
done by the library modules (see docs/architecture.md)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Annotated

import typer
import yaml
from pydantic import ValidationError

from recap import __version__
from recap.config import TEMPLATE, deprecation_notes, load_config
from recap.errors import ConfigError, RecapError

app = typer.Typer(
    add_completion=False,
    rich_markup_mode=None,
    no_args_is_help=True,
    help="recap (Reconstruction of Cellular Architecture and Phenotypes): count nuclei and score "
    "HSV-1 infection (ICP8+) in fluorescence images.\n\n"
    "A workspace is a folder of images with a settings file (recap.yaml: what new images start from; each "
    "image then keeps its own settings), a database (recap-data/recap.db: runs, counts, masks, models) and "
    "optionally .recapignore (images to leave out). Start with `recap init FOLDER` (or `recap gui` and "
    "New... on Home), say which stain is in which channel (`recap channels`: recap never guesses), then "
    "`recap run`. Commands use the workspace of the current folder when none is given. Run `recap COMMAND "
    "--help` for details; the guide is docs/guide/README.md.",
)


def _version(value: bool) -> None:
    if value:
        typer.echo(f"recap {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    ctx: typer.Context,
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show the version and exit.")
    ] = False,
    log_level: Annotated[
        str | None,
        typer.Option(
            "--log-level",
            envvar="RECAP_LOG_LEVEL",
            help="Messages in the terminal: DEBUG, INFO, WARNING (default: INFO for gui, run, train).",
        ),
    ] = None,
) -> None:
    # Windows consoles redirected to a file use a legacy code page; never crash on a "−" or "≥".
    for stream in (sys.stdout, sys.stderr):
        if (getattr(stream, "encoding", "") or "").lower().replace("-", "") != "utf8":
            try:
                stream.reconfigure(errors="replace")
            except (AttributeError, ValueError):
                pass
    from recap import busy, logs

    if ctx.invoked_subcommand not in (None, "gui", "mcp"):  # (who an image is busy with, told to the others)
        busy.set_actor("A terminal")  # (who: the command it ran is said with what it did)
        ctx.call_on_close(lambda: _says_it_changed(sys.argv[1:]))

    # (`recap gui` on Windows only starts the app as a process of its own and returns: that process
    # has the start's log file, this one writes a line to the shared one)
    hands_over = (ctx.invoked_subcommand == "gui" and sys.platform == "win32" and "--foreground" not in sys.argv
                  and os.environ.get("RECAP_GUI_CHILD") != "1")  # fmt: skip
    try:
        logs.configure(log_level, command=ctx.invoked_subcommand, file="shared" if hands_over else True)
    except ValueError as e:
        _fail(f"ERROR: {e}")
    logs.log_startup(ctx.invoked_subcommand)


ConfigArg = Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True, help="YAML configuration file.")]
WsArg = Annotated[
    Path,
    typer.Argument(exists=True, help="Workspace folder or its recap.yaml (default: the current folder's workspace)."),
]


def _fail(msg: str, code: int = 1) -> None:
    typer.echo(msg, err=True)
    raise typer.Exit(code)


# ---------------------------------------------------------------- template / validate / run
@app.command()
def template(
    path: Annotated[Path, typer.Argument(help="Where to write the template.")] = Path("config.yaml"),
    force: Annotated[bool, typer.Option("--force", help="Overwrite an existing file.")] = False,
) -> None:
    """Write a commented settings file, to start workspaces from: `recap init FOLDER --from FILE`.

    Every setting is listed with its default and a short explanation. (A new workspace without
    --from gets the same settings.)
    """
    if path.exists() and not force:
        _fail(f"{path} exists; use --force to overwrite.")
    path.write_text(TEMPLATE, encoding="utf-8")
    typer.echo(f"Template written to {path}")


# ---------------------------------------------------------------- workspaces
def _announce(ws):
    if ws.upgrade is not None:
        typer.echo(ws.upgrade.message(), err=True)
    return ws


def _ws(path: Path = Path("."), settings: bool = True):
    """The workspace of a folder, recap.yaml or image; with settings=True it must have recap.yaml."""
    from recap.workspace import open_workspace

    try:
        ws = _announce(open_workspace(path))
        if settings:
            ws.settings()
    except (RecapError, ConfigError) as e:
        _fail(f"ERROR: {e}")
    _OPENED.append(ws)  # (for _says_it_changed: the app follows what a command changed)
    return ws


_OPENED: list = []  # the workspaces this command opened
# Commands that change nothing in a workspace: the first word, or the last word of a group's command
_ONLY_READ = {"template", "init", "validate", "status", "health", "logs", "files", "compare", "gui", "mcp",
              "notebook", "desktop-icon", "uninstall", "stable-launcher", "remove-older"}  # fmt: skip
_ONLY_READ_LAST = {"list", "show", "export", "history", "results", "test", "status", "publish", "github-login",
                   "compare", "new", "review", "science-skills", "assistant"}  # fmt: skip


def _says_it_changed(words: list[str]) -> None:
    """When a command that can change a workspace is done: say so (recap.busy.note_change), so that
    the app, if it has the workspace open, shows things as they are now without being asked."""
    names = [w for w in words if not w.startswith("-")][:3]
    if not names or names[0] in _ONLY_READ or not _OPENED:
        return
    group = names[0] in ("batch", "settings", "metadata", "models", "modules", "ai", "agent")
    if group and any(w in _ONLY_READ_LAST for w in names[1:3]):
        return
    from recap import busy

    if busy._noted:  # (the command said what it changed in its own words: recap plan, recap run)
        return
    said = " ".join(names[:2] if group else names[:1])
    for ws in {id(w): w for w in _OPENED}.values():
        busy.note_change(ws, f"ran `recap {said}`")


def _is_workspace_target(path: Path) -> bool:
    from recap.workspace import SETTINGS_NAME

    p = Path(path)
    if p.is_dir():  # a workspace or a folder inside one (_ws finds it, or says how to make one)
        return True
    return p.name == SETTINGS_NAME


@app.command()
def init(
    folder: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="Folder with the images.")] = Path("."),
    from_: Annotated[
        Path | None,
        typer.Option("--from", exists=True, dir_okay=False, help="Start from this settings file (copied)."),
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Replace an existing recap.yaml.")] = False,
) -> None:
    """Make a folder of images a workspace: its settings file recap.yaml and recap-data/.

    \b
    recap.yaml holds the settings images start from (list images to leave out in .recapignore:
    recap ignore). Settings then belong to each image: what an image is run with is kept with it
    (the app's Masks step, or recap settings set); there is no batch level. The images are moved
    into raw/unbatched/ (raw/batches/<batch>/ once they are in a batch), and recap's outputs go
    to processed/. Starting from an existing settings file copies it.
    Example:
      recap init experiment --from old_settings.yaml
    """
    from recap.workspace import init_workspace

    try:
        ws = _announce(init_workspace(folder, from_, force))
    except (RecapError, ConfigError, ValidationError) as e:
        _fail(f"ERROR: {e}")
    n = len(ws.status())
    typer.echo(f"Workspace ready: {ws.root}\n  settings: {ws.settings_path}\n  database: {ws.db_path}\n  {n} image(s)")
    if from_ is None:
        typer.echo(
            "Say which stain is in which channel of each image before running (recap never guesses): "
            "recap channels IMAGE... dapi=N icp8=M, or the app (open an image: step 2, Channels)."
        )


def _interactive() -> bool:
    """A person at a terminal (questions can be asked)."""
    return sys.stdin.isatty()


def _ask_batch(ws, n: int) -> tuple[str | None, str | None]:
    """Which batch the new images go into: an existing one, a new one, or none. (name, note)"""
    batches = [b["name"] for b in ws.batches()]
    typer.echo(f"Which staining batch are these {n} image(s) from?")
    for k, name in enumerate(batches, 1):
        typer.echo(f"  {k}) {name}")
    typer.echo("  n) a new batch\n  0) no batch")
    while True:
        choice = typer.prompt("Choice", default="n").strip().lower()
        if choice == "0":
            return None, None
        if choice == "n":
            name = typer.prompt("Name of the new batch (e.g. 'stain 2026-11-24')").strip()
            if name:
                return name, typer.prompt("Note (optional)", default="", show_default=False).strip() or None
        elif choice.isdigit() and 1 <= int(choice) <= len(batches):
            return batches[int(choice) - 1], None
        typer.echo("Please answer with a number from the list, n or 0.")


@app.command()
def add(
    sources: Annotated[list[Path], typer.Argument(exists=True, help="Image files and/or folders of images.")],
    workspace: Annotated[
        Path,
        typer.Option("--workspace", "-w", exists=True, file_okay=False, help="Workspace (default: current folder's)."),
    ] = Path("."),
    batch: Annotated[str | None, typer.Option(help="Put them in this staining batch (created if new).")] = None,
    no_batch: Annotated[bool, typer.Option("--no-batch", help="Add without a batch.")] = False,
    note: Annotated[str | None, typer.Option(help="Note for a new batch.")] = None,
) -> None:
    """Add images to a workspace: files, or every image in folders (.tif, .tiff, .nd2; subfolders included).

    \b
    Images from outside the workspace are copied into raw/batches/<batch>/ (raw/unbatched/
    without a batch). Images whose content is already in the workspace are not copied again. Without
    --batch or --no-batch, recap asks which staining batch they belong to (an existing one, a
    new one, or none). The app's Add images does the same.
    Examples:
      recap add ~/scans/2026-11-24/ --batch "stain 2026-11-24"
      recap add new_image.tif
    """
    ws = _ws(workspace, settings=False)
    from recap.workspace import image_files_in

    files = image_files_in(sources)
    if not files:
        _fail("No images (.tif, .tiff, .nd2) found in what was given.")
    if batch and no_batch:
        _fail("Give --batch or --no-batch, not both.")
    if not batch and not no_batch:
        if not _interactive():
            _fail("Say which batch: --batch NAME, or --no-batch.")
        typer.echo(f"{len(files)} image(s) found.")
        batch, ask_note = _ask_batch(ws, len(files))
        note = note or ask_note
    try:
        res = ws.add_images(files, batch, note)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    typer.echo(res.message())
    typer.echo("Run them with: recap run --out-of-date")


@app.command()
def ignore(
    paths: Annotated[list[Path] | None, typer.Argument(help="Images or folders inside the workspace.")] = None,
    workspace: Annotated[
        Path,
        typer.Option("--workspace", "-w", exists=True, file_okay=False, help="Workspace (default: current folder's)."),
    ] = Path("."),
) -> None:
    """Leave images (or whole folders) out of the workspace; without paths, list what is ignored.

    \b
    They are written to the workspace's .recapignore (one path or pattern per line; edit it by hand
    for patterns such as *_bad.tif). Ignored images are not run, counted, tuned or trained on and
    are not in reports; what recap knows about them is kept. The app's Ignore does the same.
    Examples:
      recap ignore data/day79_03.tif
      recap ignore old_exports/
      recap unignore data/day79_03.tif
    """
    ws = _ws(paths[0] if paths else workspace, settings=False)
    if not paths:
        rules = ws.ignore_list.rules()
        ignored = [r for r in ws.status() if r["state"] == "ignored"]
        typer.echo(f"{ws.ignore_list.path}: " + (", ".join(rules) if rules else "nothing ignored"))
        for r in ignored:
            typer.echo(f"  {r['path']}")
        return
    try:
        done = ws.ignore(paths)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"Ignored: {', '.join(done)}" if done else "Already ignored.")


@app.command()
def unignore(
    paths: Annotated[list[Path], typer.Argument(help="Ignored images or folders inside the workspace.")],
) -> None:
    """Bring ignored images (or folders) back into the workspace (see `recap ignore`)."""
    ws = _ws(paths[0], settings=False)
    try:
        done = ws.unignore(paths)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"Back in the workspace: {', '.join(done)}" if done else "None of them was ignored.")


@app.command()
def delete(
    images: Annotated[list[Path], typer.Argument(help="Images of the workspace (any path recap had for them).")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask first.")] = False,
) -> None:
    """Take images out of the workspace for good (recoverably): the app's right-click > Delete...

    \b
    Each image's raw file and its folder under processed/ (outputs, corrected masks, earlier runs)
    move to recap-data/deleted/<date_time>/, with deleted.json recording its batch, own settings,
    masks and results. The images then leave the database and recap.yaml.
    To leave an image out but keep everything in place, use `recap ignore` instead.
    Example:
      recap delete raw/unbatched/day79_03.tif
    """
    ws = _ws(images[0], settings=False)
    try:
        shas = [ws.sha_of(p) for p in images]
    except RecapError as e:
        _fail(f"ERROR: {e}")
    rows = {r["sha256"]: r for r in ws.status()}
    for sha in shas:
        r = rows.get(sha, {})
        extra = f"  ({r['edited_masks']} corrected mask(s))" if r.get("edited_masks") else ""
        typer.echo(f"  {r.get('path', sha[:12])}{extra}")
    if not yes and not typer.confirm(f"Delete these {len(shas)} image(s) from the workspace?"):
        raise typer.Exit(1)
    try:
        dest = ws.delete_images(shas)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"Deleted {len(shas)} image(s). Their files and records are kept in {dest}")


@app.command()
def threshold(
    image: Annotated[Path, typer.Argument(help="An image file (any recap reads), in a workspace or not.")],
    channel: Annotated[list[int], typer.Option("--channel", "-c", help="Channel; repeat to merge several.")],
    weight_channel: Annotated[
        int | None, typer.Option(help="With several channels: the one multiplied by --weight.")
    ] = None,
    weight: Annotated[float, typer.Option(help="Multiplies --weight-channel before merging.")] = 1.0,
    method: Annotated[str, typer.Option(help="otsu, li or triangle.")] = "otsu",
    diameter: Annotated[float, typer.Option(help="Typical object diameter, px (sets the defaults below).")] = 40.0,
    sigma: Annotated[float, typer.Option(help="Smoothing before the threshold, px.")] = 2.0,
    min_area: Annotated[int | None, typer.Option(help="Smallest object, px (default: a diameter/2 disk).")] = None,
    h: Annotated[float | None, typer.Option(help="Watershed seed height (default: diameter/8).")] = None,
    split: Annotated[bool, typer.Option("--split/--no-split", help="Separate touching objects by watershed.")] = True,
    out: Annotated[Path | None, typer.Option("--out", "-o", help="Save the objects as a label image (.tif).")] = None,
) -> None:
    """Threshold one channel, or a merge of channels, and count the objects: the app's Raw image tab.

    \b
    The classical method on any channel: smooth, threshold (Otsu's method by default), fill holes,
    drop small objects, then split touching ones by watershed. Several --channel options merge
    the channels first (each stretched to 0-1, --weight-channel multiplied by --weight, the
    brightest kept at each pixel; DAPI and ICP8 with the weight on ICP8 is recap's recovery step).
    Nothing in the workspace changes.
    Examples:
      recap threshold raw/unbatched/day79_03.tif -c 0
      recap threshold day79_03.tif -c 0 -c 1 --weight-channel 1 --weight 1.5 -o merged_objects.tif
    """
    import tifffile

    from recap.config import SegmentationConfig
    from recap.explore import merge
    from recap.explore import threshold as run_threshold
    from recap.io import load_channels

    try:
        img = load_channels(image)
        seg = SegmentationConfig(diameter=diameter, sigma=sigma, threshold_method=method, min_area=min_area, h=h)
        if len(channel) > 1 or weight_channel is not None:
            a, stretched = merge(img, channel, weight_channel, weight), True
        else:
            if not 0 <= channel[0] < len(img):
                raise ConfigError(
                    f"{image.name} has {len(img)} channel(s) (0-{len(img) - 1}); no channel {channel[0]}."
                )
            a, stretched = img[channel[0]], False
        res = run_threshold(a, seg, split=split, stretched=stretched)
    except (RecapError, ValidationError, OSError) as e:
        _fail(f"ERROR: {e}")
    what = f"channel {channel[0]}" if not stretched else "merge of channels " + ", ".join(map(str, channel))
    typer.echo(f"{image.name}, {what}: {res.n} object(s); {method} threshold {res.threshold:.3f} (0-1 scale); "
               f"min area {res.seg.min_area} px" + (f", watershed h {res.seg.h:g}" if split else ""))  # fmt: skip
    if out is not None:
        tifffile.imwrite(out, res.labels, compression="zlib")
        typer.echo(f"Objects saved to {out}")


@app.command()
def validate(target: WsArg = Path(".")) -> None:
    """Check a workspace's settings (or a settings file to start one from) without running anything.

    Prints every setting as it will be used (defaults and derived values filled in) and, for a
    workspace, the number of images (and of ignored ones). Exits with status 1 if the settings
    are invalid.
    """
    ws = None
    if _is_workspace_target(target):
        ws = _ws(target)
        cfg = ws.settings()
        ws.scan()
        paths = ws.images(cfg)
    else:
        try:
            _, cfg, _ = load_config(target)
        except (ValidationError, ConfigError) as e:
            _fail(f"Invalid configuration:\n{e}")
    for note in deprecation_notes(cfg):
        typer.echo(f"note: {note}", err=True)
    resolved = cfg.model_dump(mode="json")
    resolved["segmentation"] = cfg.segmentation.resolved().model_dump(mode="json")
    typer.echo(yaml.safe_dump(resolved, sort_keys=False, default_flow_style=None))
    if ws is None:
        typer.echo(f"OK. Start a workspace from it: recap init FOLDER --from {target}")
        return
    n_ignored = len(ws.image_files(include_ignored=True)) - len(paths)
    typer.echo(f"OK: {len(paths)} image(s) found" + (f", {n_ignored} ignored (.recapignore)." if n_ignored else "."))


@app.command()
def run(
    target: WsArg = Path("."),
    image: Annotated[
        list[Path] | None,
        typer.Option("--image", "-i", dir_okay=False, help="Only this image (repeatable; an old path works)."),
    ] = None,
    out_of_date: Annotated[
        bool,
        typer.Option(
            "--out-of-date", help="Only images not run yet, or whose settings or counting module changed since."
        ),
    ] = False,
    settings: Annotated[
        Path | None,
        typer.Option(
            "--settings",
            exists=True,
            dir_okay=False,
            help="Comparison run: this settings file instead of recap.yaml's own sections.",
        ),  # fmt: skip
    ] = None,
    method: Annotated[
        list[str] | None,
        typer.Option(
            "--method",
            "-m",
            help="Counting method (repeatable; 'all': every method). "
            "Default: the workspace's active method (recap modules list).",
        ),  # fmt: skip
    ] = None,
    jobs: Annotated[int, typer.Option("--jobs", "-j", min=1, hidden=True, help="Count this many images at once.")] = 1,
    every: Annotated[
        bool,
        typer.Option("--all", hidden=True, help="Every image in one run (recap's own tests; not for analysis)."),
    ] = False,
) -> None:
    """Run recap on one image of a workspace, with that image's own settings: recap run FOLDER -i IMAGE.

    \b
    Settings belong to the image. The first time, it starts from the settings last run in its
    staining batch (else in the workspace, else recap.yaml); what it is run with is saved beside
    its results (settings.yaml) and used for it from then on. Change them with
    recap settings set KEY=VALUE --image IMAGE, then run it again.

    \b
    Every image: segment, measure, filter, call ICP8+ and find the VRC. Each image's tables, label
    images and QC overlay go to its folder,
    processed/batches/<batch>/<image>/ (or processed/unbatched/<image>/); the run's summary with QC
    flags and count ranges, run log and final config go to processed/runs/<date>/. The results are
    recorded in the workspace. See docs/output_columns.md for every column. Images in the
    workspace's .recapignore are left out.

    \b
    Counting methods: every pipeline of the workspace's modules is a method (recap modules list);
    each keeps its own results. --method NAME counts with that one (repeat it, or --method all, for
    several: one run each); recap's own is hsv1-nuclei. --jobs N counts N images at a time, in
    worker processes (each holds its own copy of the model: about N times the memory).

    \b
    Comparing settings: recap run FOLDER --settings other.yaml runs the same images (with their batch
    and image settings) using other.yaml instead of recap.yaml's own sections, into
    processed/comparisons/<other.yaml's output.directory>/, without replacing the images' results
    (recap compare shows two label images side by side).
    """
    from recap.io import file_sha256
    from recap.runner import run_workspace

    if not _is_workspace_target(target):
        _fail(f"{target.name} is a settings file, not a workspace. Every run happens in a workspace:\n"
              f"  recap init FOLDER --from {target}    (FOLDER: the folder of your images)\n"
              f"  recap run FOLDER")  # fmt: skip
    ws = _ws(target)
    cfg = ws.settings()
    from recap.modules.manager import ModuleManager

    if not every and not settings and len(image or []) != 1:
        _fail("recap runs one image at a time, each with its own settings:\n"
              "  recap run FOLDER -i IMAGE\n"
              "(recap status FOLDER lists the images and which are not run yet.)")  # fmt: skip
    try:
        methods = [None]
        ticked: dict[str, list[Path]] = {}  # what each image's plan says to count it with (recap plan)
        planned: list[str] = []
        if method:
            known = [m.id for m in ModuleManager(ws.root).methods()]
            methods = known if "all" in method else list(dict.fromkeys(method))
        elif not settings:
            from recap import plan

            ws.scan()
            planned = [ws.sha_of(ws.current_path(p)) for p in (image or ws.images(cfg))]
            planned = [h for h in planned if not ws.is_ignored(ws.image_path(h))]
            by = plan.by_method(ws, planned)
            if any(plan.get(ws, h)["own"] for h in planned) and by:
                ticked = {m: [ws.image_path(h) for h in mine] for m, mine in by.items()}
                methods = list(ticked)
        result = None
        for m in methods:
            images = list(ticked[m]) if ticked else list(image or [])
            label = f" ({m})" if m else ""
            if out_of_date:
                ws.scan()
                stale = set(ws.out_of_date(m))
                images = [ws.current_path(p) for p in (images or ws.images(cfg))]
                images = [p for p in images if file_sha256(p) in stale]
                if not images:
                    typer.echo(f"Every image is up to date{label}.")
                    continue
                typer.echo(f"{len(images)} image(s) not run yet or out of date{label}.")
            result = run_workspace(ws, images or None, settings_file=settings, method=m, jobs=jobs)
            if result.status == "cancelled":
                break
        if planned and (result is None or result.status != "cancelled"):
            from recap import plan

            for r in plan.run_analyses(ws, planned):  # (the analyses ticked for these images)
                what = f"skipped: {r['skipped']}" if r.get("skipped") else "done"
                typer.echo(f"{r['image']}: {r['analysis']}: {what}")
    except ConfigError as e:
        _fail(f"Invalid configuration:\n{e}")
    except RecapError as e:
        _fail(f"ERROR: {e}")
    if result is not None and result.status == "cancelled":
        raise typer.Exit(1)


@app.command()
def status(
    target: WsArg = Path("."),
    method: Annotated[
        str | None, typer.Option("--method", "-m", help="Counting method (default: the active one).")
    ] = None,
) -> None:
    """List the images in a workspace and what has been done to each.

    Scans the folder (images and `recap run` outputs) into recap-data/recap.db, then prints one
    line per image for one method (default: the active one): batch, that method's latest run,
    whether it is up to date with its settings, the step it is at (channels, settings, masks,
    approved), corrected masks, own settings and QC flags.
    """
    ws = _ws(target, settings=False)
    found = ws.scan()
    try:
        if method:
            from recap.modules.manager import ModuleManager

            ModuleManager(ws.root).method(method)  # (an unknown method: say so)
        rows = ws.status(method)
    except RecapError as e:
        _fail(str(e))
    typer.echo(f"{ws.root}  ({len(rows)} images; new or changed: {found['images']} images, {found['runs']} runs)")
    typer.echo(f"counting method: {method or ws.active_method()}")
    if not ws.has_settings:
        typer.echo(f"No recap.yaml yet: recap init {ws.root} --from <settings file>")
    from recap import workflow

    typer.echo(f"\n{'image':36} {'batch':14} {'run':>12} {'state':11} {'step':9} {'edited':>6} own  qc")
    for r in rows:
        prog = f"{r['n_nuclei']} / {r['n_icp8_pos']}+" if r["n_nuclei"] is not None else "-"
        typer.echo(
            f"{r['name'][:36]:36} {(r['batch'] or '-')[:14]:14} {prog:>12} {r['state']:11} {workflow.progress(r):9} "
            f"{r['edited_masks'] or '-':>6} {'yes' if r['own_settings'] else '-':3}  {r['qc_flags'] or ''}"
        )


# ---------------------------------------------------------------- counting


# ---------------------------------------------------------------- health and logs
@app.command()
def health(
    target: WsArg = Path("."),
    as_json: Annotated[bool, typer.Option("--json", help="As JSON (for scripts).")] = False,
) -> None:
    """Whether recap's parts are up and agree: the app, the assistant and its connection (on this
    workspace? this version of recap?), images locked by an agent or a run, the notebook server,
    the database, the logs and the last crash.

    One line per check: ok (fine), !! (needs attention, with what to do), no mark (for
    information). Exit code 1 when something needs attention. The app has the same under Menu >
    Health check... Without a workspace in FOLDER, only what does not need one is checked.
    """
    import json

    from recap import health as h
    from recap.workspace import open_workspace

    try:  # (no workspace here is no error for this command: it then checks what needs none)
        ws = open_workspace(target)
    except (RecapError, ConfigError):
        ws = None
    checks = h.report(ws)
    typer.echo(json.dumps(checks, indent=1) if as_json else h.as_text(checks))
    if any(c["ok"] is False for c in checks):
        raise typer.Exit(1)


@app.command()
def logs(
    max_age_days: Annotated[
        float | None, typer.Option("--max-age-days", help="Keep log files this many days (saved in settings.yaml).")
    ] = None,
    max_total_mb: Annotated[
        float | None,
        typer.Option("--max-total-mb", help="All log files together may take this many megabytes (saved)."),
    ] = None,
    prune: Annotated[bool, typer.Option("--prune", help="Delete what is over the limits now.")] = False,
) -> None:
    """recap's log files: where they are, what each start of the app, a run, a training and an AI
    app's connection wrote, and how long they are kept.

    Every start has a file of its own, named by when it started
    (recap-gui-20261223-141502-4312.log); the short commands share recap.log. A crash is in the
    file of the start it happened in: where each thread was, and what the app printed last.
    Files older than logs.max_age_days (default 7) are deleted at each start, then the oldest until
    all together are under logs.max_total_mb (default 10); both are in recap's settings.yaml and
    can be set here.

    \b
      recap logs                               the folder, the limits, the files (newest first)
      recap logs --max-age-days 30 --max-total-mb 100
      recap logs --prune
    """
    import datetime as dt

    from recap import logs as L

    if max_age_days is not None or max_total_mb is not None:
        try:
            L.set_limits(max_age_days, max_total_mb)
        except ValueError as e:
            _fail(str(e))
    age, total = L.limits()
    if prune:
        gone = L.prune()
        typer.echo(f"Deleted {len(gone)} file(s).")
    files = L.log_files()
    size = sum(p.stat().st_size for p in files) / 1024 / 1024
    typer.echo(f"{L.log_dir()}")
    typer.echo(f"kept {age:g} days, at most {total:g} MB together (now {len(files)} file(s), {size:.1f} MB)")
    for p in files[:40]:
        st = p.stat()
        typer.echo(f"  {dt.datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}  {st.st_size / 1024:8.0f} KB  {p.name}")
    if len(files) > 40:
        typer.echo(f"  ... and {len(files) - 40} older")


# ---------------------------------------------------------------- files
@app.command()
def files(
    target: WsArg = Path("."),
    image: Annotated[
        str | None,
        typer.Option("--image", "-i", help="Only this image's files (its name; `workspace`: the workspace's own)."),
    ] = None,
    kind: Annotated[
        str | None, typer.Option("--kind", "-k", help="Only this kind (nuclei_table, labels, ...; --kinds lists them).")
    ] = None,
    text: Annotated[str | None, typer.Option("--find", help="Only paths containing this text.")] = None,
    kinds: Annotated[bool, typer.Option("--kinds", help="List the kinds of file and what each is, then stop.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="As JSON (for scripts).")] = False,
    refresh: Annotated[bool, typer.Option("--refresh", help="Read the folders again first.")] = False,
) -> None:
    """Where the workspace's files are: each image's file, its tables, masks and pictures, and the
    workspace's own (settings, database, notebooks, the latest run's summary).

    Answered from the workspace database (kept up to date from the folders: a changed folder is
    read again), so nothing has to search the file system. One line per file: its kind, the
    image, the full path.

    \b
      recap files                         every file recap knows
      recap files -i day79_04.tif         one image's files
      recap files -k nuclei_table         every image's per-nucleus table
      recap files -i workspace            the workspace's own files
      recap files --kinds                 what each kind is
    """
    import json

    from recap import fileindex

    if kinds:
        for k, what in fileindex.KINDS.items():
            typer.echo(f"{k:22} {what}")
        return
    ws = _ws(target, settings=False)
    try:
        if refresh:
            ws.scan()
        rows = fileindex.find(ws, image, kind, text, refresh_first=refresh)
    except RecapError as e:
        _fail(str(e))
    if as_json:
        typer.echo(json.dumps(rows, indent=1))
        return
    if not rows:
        typer.echo("No such file is recorded (recap files --kinds lists the kinds; --refresh reads the folders again).")
        return
    for r in rows:
        typer.echo(f"{r['kind']:20} {r['image'] or '(workspace)':28} {r['path']}")


# ---------------------------------------------------------------- compare
@app.command()
def compare(
    run_a: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="Output folder of run A.")],
    run_b: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="Output folder of run B.")],
    names: Annotated[tuple[str, str], typer.Option(help="Labels for the two runs.")] = ("A", "B"),
    iou: Annotated[float, typer.Option(min=0.05, max=1.0, help="Min overlap to match nuclei.")] = 0.5,
    out: Annotated[Path, typer.Option(help="Folder for comparison.csv and overlays.")] = Path("compare"),
) -> None:
    """Compare two runs on the same images.

    Reports counts, matched nuclei and ICP8+ agreement.

    Typical use: StarDist vs classical, i.e. a run of the workspace (processed/runs/DATE) and a
    comparison run (processed/comparisons/NAME); each image's files are found through the run log.
    Per image: counts and ICP8+ calls of both runs, nuclei found by both (matched by overlap),
    nuclei found by only one, infection agreement on matched nuclei, and an overlay PNG
    (run A magenta, run B green).
    """
    from recap.compare import compare_runs

    compare_runs(run_a, run_b, names, iou, out)


# ---------------------------------------------------------------- desktop app
@app.command()
def gui(
    path: Annotated[
        Path | None,
        typer.Argument(
            exists=True,
            help="A workspace folder (default: the last one used, else the example workspace).",
        ),
    ] = None,
    foreground: Annotated[
        bool,
        typer.Option(
            "--foreground",
            help="Windows: keep the app attached to this terminal (its messages here) until it closes. By default "
            "the app runs on its own, with no terminal window.",
        ),
    ] = False,
) -> None:
    """Open the recap desktop app.

    Home lists the workspace's images; opening one shows it with its four steps: Image, Channels
    (choose the stains), Masks (settings with a preview, Run, correct, Accept) and Results (the
    report). Only one copy of the app runs at a time: starting it again brings its window to the front.
    """
    if sys.platform == "win32" and not foreground and os.environ.get("RECAP_GUI_CHILD") != "1":
        from recap.gui.launch import start_detached

        start_detached(path)
        typer.echo("recap opens in its own window. Its messages: the logs folder in recap's settings folder "
                   "(recap logs).")  # fmt: skip
        return
    from recap import supervise

    if supervise.wanted():  # this process watches the app, which is a process of its own (recap.supervise)
        raise typer.Exit(supervise.watch(path))
    try:
        from recap.gui.app import run as run_app
    except ImportError as e:
        _fail(f"The desktop app needs napari and Qt ({e}). They are in both pixi environments: pixi install")
    try:
        started = run_app(path)
    except (ConfigError, ValidationError) as e:
        _fail(f"Cannot open the app:\n{e}")
    if not started:
        typer.echo("recap is already running: its window was brought to the front.")


@app.command("desktop-icon")
def desktop_icon(
    remove: Annotated[bool, typer.Option("--remove", help="Only remove recap's icons; create none.")] = False,
) -> None:
    """Put a recap icon on the desktop that opens the app (`recap gui`).

    Old recap icons are removed first, so running this again (e.g. after moving the recap folder)
    leaves exactly one. Linux: desktop and applications menu. Windows: desktop and Start menu.
    macOS: recap.app on the desktop. Run it from the environment the icon should use
    (e.g. `pixi run recap desktop-icon`).
    """
    from recap import desktop
    from recap.errors import RecapError

    try:
        if remove:
            removed, created = desktop.remove_icons(desktop.usual_places(sys.platform)), []
        else:
            removed, created = desktop.install_icon()
    except RecapError as e:
        _fail(str(e))
    for p in removed:
        typer.echo(f"removed: {p}")
    for p in created:
        typer.echo(f"created: {p}")
    if not removed and not created:
        typer.echo("No recap icons found.")
    elif created:
        typer.echo(f"The icon runs: {' '.join(desktop.launch_command().argv)}")


@app.command()
def uninstall(
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask first.")] = False,
    all_versions: Annotated[
        bool, typer.Option("--all-versions", help="Also delete older installed versions next to this one.")
    ] = False,
    remove_settings: Annotated[
        bool,
        typer.Option(
            "--remove-settings",
            help="Also your recap settings (name, logs, saved sign-ins, downloaded modules).",
        ),
    ] = False,
    remove_model: Annotated[
        bool,
        typer.Option(
            "--remove-model",
            help="Also the pretrained StarDist model in ~/.keras (shared by every recap install) and what recap "
            "before 5.17 installed for its own chat (its AI model).",
        ),
    ] = False,
) -> None:
    """Remove the installed recap: the program, its desktop icons and its Settings > Apps entry.

    \b
    Your workspaces (images, counts, corrected masks, settings, trained models) are never touched.
    The program's folder is deleted a moment after recap closes. On Windows the same from
    Settings > Apps > recap > Uninstall. From a source folder (pixi) only the icons are removed.
    Example:
      recap uninstall --all-versions
    """
    from recap import uninstall as u

    p = u.plan(all_versions, remove_settings, remove_model)
    try:
        u.check_not_source(p)
    except RecapError as e:
        _fail(str(e))
    typer.echo("This removes:")
    for line in p.lines():
        typer.echo(f"  {line}")
    if p.install is None:
        typer.echo("  (recap runs from a source folder here: that folder is not deleted)")
    elif not all_versions and u.other_versions(p.install):
        typer.echo(f"  (kept: {len(u.other_versions(p.install))} older version(s); --all-versions removes them too)")
    typer.echo("Your workspaces are not touched.")
    if not yes and not typer.confirm("Uninstall?"):
        raise typer.Exit(1)
    try:
        done = u.uninstall(p)
    except (RecapError, OSError) as e:
        _fail(f"ERROR: {e}")
    for line in done:
        typer.echo(f"  {line}")
    typer.echo("recap is uninstalled. You can close this window.")


@app.command("stable-launcher", hidden=True)
def stable_launcher_cmd() -> None:
    """Write the script AI apps start recap with (the installers run this), and print its path."""
    from recap.desktop import stable_launcher

    typer.echo(str(stable_launcher()))


@app.command("remove-older")
def remove_older() -> None:
    """Delete older installed versions of recap next to this one (the installers run this).

    Also what older versions left inside this install (the Cellpose add-on, removed in 5.14). Your
    workspaces, settings and trained models are never touched.
    """
    from recap import uninstall as u

    for line in u.remove_older():
        typer.echo(line)


# ---------------------------------------------------------------- batches and settings levels
batch_app = typer.Typer(rich_markup_mode=None)
app.add_typer(
    batch_app,
    name="batch",
    help="Staining batches: a label for images stained together (it holds no settings since 6.0).",
)
settings_app = typer.Typer(rich_markup_mode=None)
app.add_typer(
    settings_app,
    name="settings",
    help="Settings per level: workspace (recap.yaml) → staining batch → image (the most specific wins).",
)
WorkspaceOpt = Annotated[
    Path | None,
    typer.Option("--workspace", "-w", exists=True, help="Workspace folder (default: the current folder's)."),
]


metadata_app = typer.Typer(rich_markup_mode=None)
app.add_typer(
    metadata_app,
    name="metadata",
    help="Facts about the images (viral strain, MOI, organoid age...): any fields, per workspace, batch or image.",
)


@metadata_app.command("set")
def metadata_set(
    pairs: Annotated[list[str], typer.Argument(help="field=value, e.g. viral_strain=KOS moi=1 (field= removes it)")],
    batch: Annotated[str | None, typer.Option(help="For this staining batch.")] = None,
    image: Annotated[list[Path] | None, typer.Option(dir_okay=False, help="For this image (may be repeated).")] = None,
    workspace: WorkspaceOpt = None,
) -> None:
    """Record facts about the images: for the whole workspace, a batch (--batch) or images (--image).

    Any field names. A batch's and an image's fields add to, or replace, the workspace's. They are
    shown in the images table, notebooks and saved analyses, and never make a result out of date.

    \b
    Examples:
      recap metadata set viral_strain=KOS organoid_age_days=79
      recap metadata set --batch "stain 2026-11-03" moi=1
      recap metadata set --image img07.tif treatment="acyclovir 50 uM"
      recap metadata set --image img07.tif treatment=
    """
    ws = _ws((image[0] if image else None) or workspace or Path("."))
    if batch and image:
        _fail("Give --batch or --image, not both.")
    values = {k: (None if v is None else v) for k, v in _parse_pairs(pairs).items()}
    try:
        if image:
            said = ws.set_metadata(_shas(ws, image), "image", values)
        elif batch:
            ws.scan()
            shas = [s for s, b in ws.image_batches().items() if b == batch]
            if not shas:
                _fail(f"No batch {batch!r} with images (recap batch list).")
            said = ws.set_metadata(shas[:1], "batch", values)
        else:
            said = ws.set_metadata([], "workspace", values)
    except (RecapError, ConfigError, ValueError) as e:
        _fail(f"ERROR: {e}")
    for line in said:
        typer.echo(line)


@metadata_app.command("export")
def metadata_export(
    file: Annotated[Path, typer.Argument(dir_okay=False, help="The YAML file to write.")],
    every_image: Annotated[bool, typer.Option("--template", help="List every image, to fill in.")] = False,
    workspace: WorkspaceOpt = None,
) -> None:
    """Write the workspace's metadata as a YAML file (workspace, batches, images): to fill in or share."""
    from recap import metadata_io

    ws = _ws(workspace or Path("."))
    ws.scan()
    doc = metadata_io.template(ws) if every_image else metadata_io.export(ws)
    file.write_text(metadata_io.dump(doc), encoding="utf-8")
    typer.echo(f"Wrote {file} ({len(doc.get('images', {}))} image(s), {len(doc.get('batches', {}))} batch(es)).")


@metadata_app.command("import")
def metadata_import(
    file: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="A YAML file as `recap metadata export` writes.")
    ],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Say what it would set, and set nothing.")] = False,
    workspace: WorkspaceOpt = None,
) -> None:
    """Set metadata from a YAML file: for the workspace, batches by name and images by file name or pattern.

    \b
    recap_metadata: 1
    workspace: {viral_strain: KOS}
    batches: {"stain 2026-11-03": {moi: 1}}
    images:
      day79_01.tif: {treatment: mock}
      "day79_1*.tif": {treatment: "acyclovir 50 uM"}

    A null value removes the field at that level. No result goes out of date.
    """
    from recap import metadata_io

    ws = _ws(workspace or Path("."))
    ws.scan()
    try:
        p = metadata_io.import_file(ws, file, dry_run)
    except (RecapError, ConfigError, ValueError) as e:
        _fail(f"ERROR: {e}")
    typer.echo(("Would set: " if dry_run else "Set: ") + p.summary())
    for s in p.steps:
        typer.echo(
            f"  {s.label}: " + ", ".join(f"{k} = {v}" if v is not None else f"{k} removed" for k, v in s.values.items())
        )


@metadata_app.command("show")
def metadata_show(target: WsArg = Path(".")) -> None:
    """Every image's metadata, one line per image."""
    ws = _ws(target)
    ws.scan()
    rows = [r for r in ws.status() if r["state"] != "ignored"]
    if not ws.metadata_fields():
        typer.echo("No metadata yet (recap metadata set viral_strain=KOS moi=1).")
        return
    for r in rows:
        meta = ", ".join(f"{k}={v}" for k, v in (r.get("metadata") or {}).items()) or "-"
        typer.echo(f"{r['name'][:44]:44} {(r['batch'] or '-')[:14]:14} {meta}")


def _sha(ws, image: Path) -> str:
    """The image a path names (also a path recap has moved it from since), or a clear error."""
    try:
        return ws.sha_of(image)
    except RecapError as e:
        _fail(f"ERROR: {e} (not in this workspace, and not an image recap has moved)")


def _shas(ws, images: list[Path]) -> list[str]:
    ws.scan()
    return [_sha(ws, p) for p in images]


@batch_app.command("assign")
def batch_assign(
    name: Annotated[str, typer.Argument(help="Batch name, e.g. 'stain 2026-11-03'. Created if new.")],
    images: Annotated[list[Path], typer.Argument(dir_okay=False, help="Images in this batch.")],
    note: Annotated[str | None, typer.Option(help="Note for a new batch.")] = None,
) -> None:
    """Put images in a staining batch (an image is in at most one).

    Their raw files move to raw/batches/<batch>/ and their outputs to processed/batches/<batch>/."""
    ws = _ws(images[0], settings=False)
    ws.assign_batch(_shas(ws, images), name, note)
    typer.echo(f"{len(images)} image(s) in batch {name!r}.")


@batch_app.command("remove")
def batch_remove(images: Annotated[list[Path], typer.Argument(dir_okay=False)]) -> None:
    """Take images out of their batch."""
    ws = _ws(images[0], settings=False)
    ws.assign_batch(_shas(ws, images), None)
    typer.echo(f"{len(images)} image(s) taken out of their batch.")


@batch_app.command("list")
def batch_list(target: WsArg = Path(".")) -> None:
    """Batches, their images and their settings."""
    ws = _ws(target, settings=False)
    rows = ws.batches()
    if not rows:
        typer.echo("No batches yet (recap batch assign).")
    for b in rows:
        st = ws.level_settings("batch", b["name"])
        typer.echo(f"{b['name']}: {b['n_images']} image(s)" + (f"  ({b['note']})" if b["note"] else ""))
        for k, v in st.items():
            typer.echo(f"    {k}: {v}")


@batch_app.command("rename")
def batch_rename(old: str, new: str, workspace: WorkspaceOpt = None) -> None:
    """Rename a batch (its images and settings stay)."""
    ws = _ws(workspace or Path("."), settings=False)
    try:
        ws.rename_batch(old, new)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"Batch {old!r} is now {new!r}.")


@batch_app.command("delete")
def batch_delete(name: str, workspace: WorkspaceOpt = None) -> None:
    """Delete a batch and its settings; its images stay, in no batch."""
    ws = _ws(workspace or Path("."), settings=False)
    ws.delete_batch(name)
    typer.echo(f"Batch {name!r} deleted.")


def _parse_pairs(pairs: list[str]) -> dict:
    out = {}
    for p in pairs:
        if "=" not in p:
            _fail(f"Expected key=value, got {p!r} (e.g. filters.min_focus=0.6)")
        k, v = p.split("=", 1)
        out[k.strip()] = yaml.safe_load(v)
    return out


@app.command("channels")
def channels_cmd(
    args: Annotated[
        list[str],
        typer.Argument(help="Image file(s), then STAIN=CHANNEL pairs, e.g. img1.tif img2.tif dapi=2 icp8=1 vimentin=0"),
    ],
    marker: Annotated[
        str | None, typer.Option(help="The stain the marker mask is made from (one of the stains given).")
    ] = None,
    reason: Annotated[str | None, typer.Option(help="A note kept with the image's settings (optional).")] = None,
    by: Annotated[str | None, typer.Option(help="Who chose them (default: your name in recap's settings).")] = None,
    workspace: WorkspaceOpt = None,
) -> None:
    """Say which stain is in which channel of images: recap channels IMAGE... dapi=N icp8=M [STAIN=K ...]

    recap does not guess stains: not from a file's name, not from what the file calls its channels.
    An image is counted only once a person has chosen its channels, here or in the app (open the
    image: step 2, Channels). Channels count from 0. dapi and icp8 are needed; a channel left out
    is not used. A new stain name joins the workspace's list (the app offers it for the next image).

    \b
    Without pairs: show each image's stains (? where nobody has chosen them).

    \b
    Examples:
      recap channels raw/plate1/img07.tif dapi=2 icp8=1 vimentin=0 --marker vimentin
      recap channels raw/plate1/*.tif dapi=0 icp8=1
      recap channels raw/plate1/img07.tif
    """
    files = [Path(a) for a in args if "=" not in a]
    pairs = [a for a in args if "=" in a]
    if not files:
        _fail("Name the image(s) first: recap channels IMAGE... dapi=N icp8=M")
    ws = _ws(workspace or files[0])
    ws.scan()
    try:
        shas = _shas(ws, files)
        if not pairs:
            ok = ws.channels_chosen(shas)
            stains = ws.stains(shas)
            for f, sha in zip(files, shas, strict=True):
                typer.echo(f"{f.name}: {stains.get(sha) if ok.get(sha) else '? (not chosen: not counted yet)'}")
            return
        values = _parse_pairs(pairs)
        said = ws.set_stains(shas, values, marker, reason=reason or "chosen from the terminal", by=by)
    except (RecapError, ConfigError, ValueError) as e:
        _fail(f"ERROR: {e}")
    for line in said:
        typer.echo(line)
    typer.echo(f"Chosen for {len(shas)} image(s): they can be counted now (recap run).")


@app.command("plan")
def plan_cmd(
    images: Annotated[list[Path], typer.Argument(help="Image file(s).")],
    method: Annotated[
        list[str] | None, typer.Option("--method", "-m", help="A method to tick: NAME or marker:STAIN (repeatable).")
    ] = None,
    analysis: Annotated[
        list[str] | None, typer.Option("--analysis", "-a", help="An analysis to tick: MODULE/ANALYSIS (repeatable).")
    ] = None,
    none: Annotated[bool, typer.Option("--no-analyses", help="Untick every analysis.")] = False,
    workspace: WorkspaceOpt = None,
) -> None:
    """What to run on images: recap plan IMAGE... [-m METHOD ...] [-a MODULE/ANALYSIS ...]

    Once an image's stains are chosen (recap channels), recap knows which methods fit it: counting
    methods (hsv1-nuclei), a marker mask for another stain (marker:vimentin; one at a time), and
    methods made of those (npc-neurons, offered once hsv1-nuclei and a marker mask are ticked).
    Analyses are shown once a ticked method has been run, and run once the masks they need are
    accepted by a person (in the app: step 3); until then recap run skips them and says why.
    What something needs is ticked with it; what needed something you untick goes with it.
    recap run then does what is ticked. What an image's stains do not allow is refused, with the reason.

    \b
    Without options: show what fits each image and what is ticked ([x]).
    With -m or -a: the ticked methods, or analyses, become exactly the ones given.

    \b
    Examples:
      recap plan raw/plate1/img07.tif
      recap plan raw/plate1/img07.tif -m hsv1-nuclei -a hsv1-nuclei/infection_summary -a quantify/icp8_map
    """
    from recap import plan

    ws = _ws(workspace or images[0])
    try:
        shas = _shas(ws, images)
        for f, sha in zip(images, shas, strict=True):
            if method or analysis or none:
                plan.set(ws, sha, method or None, [] if none and not analysis else analysis or None)
            o = plan.options(ws, sha)
            typer.echo(f"{f.name}: stains {', '.join(o['stains']) or '? (not chosen)'}")
            typer.echo("  methods:")
            for x in o["methods"]:
                mark = "[x]" if x["ticked"] else "[ ]"
                what = "" if x["kind"] == "counting" else f"   {x['title']}"
                typer.echo(f"    {mark} {x['id']}{what}" + ("" if x["fits"] else f"   (not offered: {x['why']})"))
            typer.echo("  analyses:")
            for x in o["analyses"]:
                mark = "[x]" if x["ticked"] else "[ ]"
                if not x["fits"]:
                    where = f"does not fit: {x['why']}"
                elif not x["shown"]:
                    where = "shown once a ticked method has been run"
                else:
                    where = x["state"] + (f": {x['why']}" if x["state"] == "waiting" and x.get("why") else "")
                typer.echo(f"    {mark} {x['key']}   ({where})")
    except (RecapError, ConfigError, ValueError) as e:
        _fail(f"ERROR: {e}")


def _level(ws, batch: str | None, image: Path | None) -> tuple[str, str, str]:

    if batch and image:
        _fail("Give --batch or --image, not both.")
    if image:
        ws.scan()
        return "image", _sha(ws, image), str(image)
    if batch:
        _fail(
            "Since recap 6.0 settings belong to images: there is no batch level. Use --image IMAGE (once per "
            "image), or no option for recap.yaml's starting values."
        )
    return "workspace", "", f"the workspace ({ws.settings_path.name})"


@settings_app.command("set")
def settings_set(
    pairs: Annotated[list[str], typer.Argument(help="key=value, e.g. filters.min_focus=0.6")],
    batch: Annotated[str | None, typer.Option(help="Set for this staining batch.")] = None,
    image: Annotated[Path | None, typer.Option(dir_okay=False, help="Set for this image.")] = None,
    reason: Annotated[str | None, typer.Option(help="A note on why (optional).")] = None,
    workspace: WorkspaceOpt = None,
) -> None:
    """Set an image's settings: recap settings set --image IMAGE KEY=VALUE ...

    Values are YAML: normalization.vrc_range=[5,30], filters.min_focus=0.6, filters.min_circularity=null.
    How an image is processed (normalization, segmentation, fragments, measurement, filters) is the
    image's own: saved beside its results and used for it from then on (the app's step 3 saves the
    same way). Run it again to apply: recap run FOLDER -i IMAGE.

    \b
    Without --image the values go into recap.yaml: what an image starts from when nothing has been
    run yet in its staining batch or workspace. Images that were run keep their own settings.
    Which channel holds which stain (input.*) is set for an image, or in recap.yaml as the starting value.
    (There is no batch level since recap 6.0.)

    \b
    Examples:
      recap settings set --image img07.tif measurement.vrc_threshold=0.25
      recap settings set --image img07.tif input.neuron_channel=0
    """
    from recap.levels import MODULES, SECTIONS, set_path

    ws = _ws(image or workspace or Path("."))
    level, target, what = _level(ws, batch, image)
    values = _parse_pairs(pairs)
    try:
        own = (
            {k: v for k, v in values.items() if k.split(".", 1)[0] in (*SECTIONS, MODULES)} if level == "image" else {}
        )
        rest = {k: v for k, v in values.items() if k not in own}
        if own:
            from recap.config import PipelineConfig

            d = ws.resolve(target).cfg.model_dump(mode="json")
            for k, v in own.items():
                set_path(d, k, v)
            ws.save_image_settings(target, PipelineConfig.model_validate(d))
        if rest:
            ws.update_level(
                level, target, rest, reason=reason or ("set from the terminal" if level == "image" else None)
            )
    except (RecapError, ConfigError, ValueError) as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"Saved for {what}: {values}")
    if level != "image" and any(k.split(".", 1)[0] in SECTIONS for k in values):
        typer.echo("(What an image starts from; images already run keep their own settings.)")


@settings_app.command("unset")
def settings_unset(
    keys: Annotated[list[str], typer.Argument(help="Keys to remove, e.g. filters.min_focus")],
    batch: Annotated[str | None, typer.Option(help="From this staining batch.")] = None,
    image: Annotated[Path | None, typer.Option(dir_okay=False, help="From this image.")] = None,
    workspace: WorkspaceOpt = None,
) -> None:
    """Remove values from a batch or an image: the level above applies again."""
    ws = _ws(image or workspace or Path("."))
    level, target, what = _level(ws, batch, image)
    if level == "workspace":
        _fail("Give --batch or --image (the workspace's values are recap.yaml: set them instead).")
    ws.update_level(level, target, {}, remove=keys)
    typer.echo(f"Removed from {what}: {', '.join(keys)}")


@settings_app.command("clear")
def settings_clear(
    batch: Annotated[str | None, typer.Option(help="This staining batch.")] = None,
    image: Annotated[Path | None, typer.Option(dir_okay=False, help="This image.")] = None,
    workspace: WorkspaceOpt = None,
) -> None:
    """Remove all of a batch's or an image's settings (the app: Guided mode > Clear this image's settings)."""
    ws = _ws(image or workspace or Path("."))
    level, target, what = _level(ws, batch, image)
    if level == "workspace":
        _fail("Give --batch or --image.")
    ws.set_level_settings(level, target, {})
    typer.echo(f"Settings of {what} cleared.")


@settings_app.command("export")
def settings_export(
    dest: Annotated[Path, typer.Argument(dir_okay=False, help="The file to write (.yaml; .zip with --with-model).")],
    workspace: WorkspaceOpt = None,
    with_images: Annotated[bool, typer.Option("--with-images", help="Also the single-image settings.")] = False,
    with_model: Annotated[
        bool, typer.Option("--with-model", help="A .zip with the settings and the trained model they use.")
    ] = False,
    force: Annotated[bool, typer.Option("--force", help="Replace an existing file.")] = False,
) -> None:
    """Write the workspace's whole settings file (recap.yaml) to share or reuse.

    \b
    Batch settings go with it; single-image settings only with --with-images (they name this
    workspace's files). Use it elsewhere with recap settings import FILE or recap init FOLDER --from FILE.
    If the settings use one of this workspace's trained models, --with-model puts both in one .zip:
    importing it adds the model to the other workspace and makes its settings use it.
    """
    from recap.transfer import export_settings

    ws = _ws(workspace or Path("."))
    try:
        res = export_settings(ws, dest, images=with_images, force=force, with_model=with_model)
    except (RecapError, ConfigError) as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"Settings written to {res.path}")
    for n in res.notes:
        typer.echo(f"note: {n}")


@settings_app.command("import")
def settings_import(
    src: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="A settings file (.yaml), or settings + model (.zip).")
    ],
    workspace: WorkspaceOpt = None,
    with_batches: Annotated[bool, typer.Option("--with-batches", help="Also take the file's batch settings.")] = False,
    with_images: Annotated[
        bool, typer.Option("--with-images", help="Also take the file's single-image settings.")
    ] = False,
) -> None:
    """Make a settings file the workspace's settings (recap.yaml is backed up first).

    \b
    The file's sections replace recap.yaml's own (every image's settings). The workspace keeps its
    batch and single-image settings unless --with-batches / --with-images (then the file's entries
    replace those of the same name). Images whose settings changed are out of date: recap run --out-of-date.
    The backup is in recap-data/settings_backups/. A .zip from settings export --with-model also adds its
    model as the next version and uses it; a plain file that names a trained model this workspace does
    not have leaves the workspace's model as it is.
    """
    from recap.transfer import import_settings

    ws = _ws(workspace or Path("."), settings=False)
    try:
        res = import_settings(ws, src, batches=with_batches, images=with_images)
    except (RecapError, ConfigError) as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"{src.name} is now the workspace's settings ({res.path})."
               + (f" Previous recap.yaml saved as {res.backup}." if res.backup else ""))  # fmt: skip
    for n in res.notes:
        typer.echo(f"note: {n}")
    typer.echo("Run the images whose settings changed: recap run --out-of-date")


@settings_app.command("show")
def settings_show(image: Annotated[Path, typer.Argument(dir_okay=False)]) -> None:
    """An image's effective settings: what differs from recap.yaml, and which level set it."""
    from recap.levels import get_path

    ws = _ws(image)
    ws.scan()
    base = ws.settings()
    r = ws.resolve(_sha(ws, image), base)
    typer.echo(f"{image.name}: {r.label}" + (f"   batch: {r.batch}" if r.batch else ""))
    if r.reason:
        typer.echo(f"reason for its own settings: {r.reason}")
    b, eff = base.model_dump(mode="json"), r.cfg.model_dump(mode="json")
    if not r.sources:
        typer.echo("  (no batch or image settings: recap.yaml applies as is)")
    for k, src in sorted(r.sources.items()):
        typer.echo(f"  {k}: {get_path(eff, k)}   (recap.yaml: {get_path(b, k)}; set by {src})")


# ---------------------------------------------------------------- tuning and training


@app.command()
def train(
    target: WsArg = Path("."),
    method: Annotated[
        str,
        typer.Option(help="stardist (recap's own method), or a module's counting method."),
    ] = "stardist",
    start: Annotated[
        str | None,
        typer.Option(help="Model to start from: a version (v2), a name or a folder. Default: the one in use."),
    ] = None,
    epochs: Annotated[int, typer.Option(min=1)] = 20,
    steps: Annotated[int, typer.Option(min=1, help="Training steps per epoch (StarDist).")] = 50,
    val_fraction: Annotated[float, typer.Option(min=0.05, max=0.9, help="Share of images held out.")] = 0.2,
    note: Annotated[str | None, typer.Option(help="Stored with the version.")] = None,
    use: Annotated[bool, typer.Option("--use", help="Use the new version for this workspace right away.")] = False,
) -> None:
    """Fine-tune the segmentation model on your corrected masks; saved as a new version.

    Versions go to recap-data/models/<method>/vN and are never overwritten. Images are split into
    training and validation sets; the new model and the one it started from are scored on the
    validation images, so you can see whether training helped. Use a version with
    `recap models use vN` (or --use; the app: Training > Use selected version).
    Training runs on the CPU: expect minutes to an hour depending on images and epochs.

    A module's counting method that can learn (recap modules list: "training") trains with its
    own code on the same corrected masks, with each nucleus's ICP8+ / ICP8- (your marks, else
    recap's call); --start, --epochs and --steps are for StarDist only.
    """
    from recap.train import train as run_train
    from recap.train import train_method, use_method_model

    ws = _ws(target)
    own = method == "stardist"
    try:
        if own:
            res = run_train(ws, method, start, epochs, steps, val_fraction, note=note, progress=typer.echo)
        else:
            res = train_method(ws, method, val_fraction, note=note, progress=typer.echo)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    n, s0 = res.metrics["new"], res.metrics["start"]
    typer.echo(f"\nSaved {res.family} v{res.version}: {res.path}")
    typer.echo(f"Validation F1: new {n['f1']:.3f}, " + ("starting model" if own else "without it") + f" {s0['f1']:.3f}")
    if use:
        ws.use_model(res.family, res.version) if own else use_method_model(ws, method, res.version)
        typer.echo(f"This workspace now uses v{res.version}. Rerun: recap run --out-of-date")
    else:
        typer.echo(f"To use it:  recap models use v{res.version}" + ("" if own else f" --method {method}"))


models_app = typer.Typer(rich_markup_mode=None)
app.add_typer(models_app, name="models", help="List, compare and choose trained model versions.")


@models_app.command("list")
def models_list(target: WsArg = Path(".")) -> None:
    """Trained model versions in a workspace, with their validation scores and the one in use."""
    ws = _ws(target, settings=False)
    rows = ws.models()
    if not rows:
        typer.echo("No trained models yet (recap train).")
    in_use = {f: ws.model_in_use(f) for f in ("stardist",)} if ws.has_settings else {}
    if ws.has_settings:
        from recap.modules.manager import ModuleManager
        from recap.train import method_model_in_use

        for m in ModuleManager(ws.root).methods():
            if m.can_train and not m.builtin:
                in_use[m.family] = method_model_in_use(ws, m.id)
    for m in rows:
        new = (m["metrics"] or {}).get("new", {})
        cmp = (m["metrics"] or {}).get("compare", {})
        typer.echo(
            f"{m['family']} v{m['version']}{'  [in use]' if in_use.get(m['family']) == m['version'] else ''}  "
            f"{m['created_at']}  from {m['parent']}  train {len(m['train_images'])} / val {len(m['val_images'])} "
            f"images  val F1 {new.get('f1', '-')}"
            + (f"  compare F1 {cmp['f1']}" if cmp else "")
            + (f"  ({m['note']})" if m["note"] else "")
        )
        typer.echo(f"    {m['path']}")


@models_app.command("compare")
def models_compare(
    target: WsArg = Path("."),
    method: Annotated[str, typer.Option(help="stardist, or a module's counting method.")] = "stardist",
) -> None:
    """Score the model in use and every saved version on all images with corrected masks.

    n_trained_on counts images a version was trained on (its scores there are optimistic);
    f1_unseen_only scores only the others.
    """
    import pandas as pd

    from recap.train import compare_method_models, compare_models

    ws = _ws(target)
    try:
        if method == "stardist":
            rows = compare_models(ws, method, progress=typer.echo)
        else:
            rows = compare_method_models(ws, method, progress=typer.echo)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    df = pd.DataFrame(rows)
    out = ws.folder("models") / f"compare_{method.replace(':', '+')}.csv"
    df.to_csv(out, index=False)
    typer.echo("\n" + df.to_string(index=False) + f"\n\nSaved: {out}")


@models_app.command("use")
def models_use(
    version: Annotated[str, typer.Argument(help="A version (v2) or 'standard' for the model recap ships with.")],
    target: WsArg = Path("."),
    method: Annotated[str, typer.Option(help="stardist, or a module's counting method.")] = "stardist",
) -> None:
    """Segment the whole workspace with this model version (written into recap.yaml).

    For a module's counting method, 'standard' means without a trained version."""
    from recap.train import use_method_model

    ws = _ws(target)
    v = None if version.lower() == "standard" else version.lstrip("v")
    if v is not None and not v.isdigit():
        _fail("Give a version such as v2, or 'standard'.")
    try:
        if method != "stardist":
            value = use_method_model(ws, method, int(v) if v else None)
            typer.echo(f"recap.yaml: {method} uses {value or 'no trained version'}.\nIts images are now out of "
                       "date: recap run --out-of-date --method " + method)  # fmt: skip
            return
        value = ws.use_model(method, int(v) if v else None)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"recap.yaml: segmentation.method: {method}, model: {value}\nEvery image is now out of date: "
               "recap run --out-of-date")  # fmt: skip


@models_app.command("export")
def models_export(
    version: Annotated[str, typer.Argument(help="A version of this workspace, e.g. v2.")],
    dest: Annotated[Path, typer.Argument(dir_okay=False, help="The .zip to write.")],
    target: WsArg = Path("."),
    force: Annotated[bool, typer.Option("--force", help="Replace an existing file.")] = False,
) -> None:
    """Write a trained StarDist version (its weights, thresholds and config) to a .zip.

    The zip also holds recap_model.yaml: where it came from, its scores and the model it was
    trained from. Bring it into another workspace with recap models import FILE.zip.
    """
    from recap.transfer import export_model

    ws = _ws(target, settings=False)
    v = version.lstrip("v")
    if not v.isdigit():
        _fail("Give a version such as v2 (recap models list).")
    try:
        res = export_model(ws, int(v), dest, force=force)
    except RecapError as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"StarDist v{v} written to {res.path}")


@models_app.command("import")
def models_import(
    src: Annotated[
        Path, typer.Argument(exists=True, help="A .zip from recap models export, or a StarDist model folder or zip.")
    ],
    target: WsArg = Path("."),
    use: Annotated[bool, typer.Option("--use", help="Segment the workspace with it (recap.yaml).")] = False,
    note: Annotated[str | None, typer.Option(help="A note to keep with it.")] = None,
) -> None:
    """Bring in StarDist weights as the next version of this workspace.

    Accepts a zip made by recap models export, or any StarDist model (a folder or zip with
    config.json and weights_best.h5). recap models compare scores it on your corrected masks.
    """
    from recap.transfer import import_model

    ws = _ws(target, settings=use)
    try:
        res = import_model(ws, src, note=note, use=use)
    except (RecapError, ConfigError) as e:
        _fail(f"ERROR: {e}")
    typer.echo(f"Imported as StarDist v{res.version} ({ws.rel(res.path)}).")
    for n in res.notes:
        typer.echo(n)
    if use:
        typer.echo("Every image is now out of date: recap run --out-of-date")


from recap.cli_modules import modules_app  # noqa: E402

app.add_typer(modules_app, name="modules", help="Modules: what a workspace counts and analyses with, pinned, shared.")
from recap.cli_ai import ai_app  # noqa: E402

app.add_typer(ai_app, name="ai", help="AI apps: what they may see, which one the Assistant button opens, drafts.")


agent_app = typer.Typer(no_args_is_help=True)
app.add_typer(agent_app, name="agent", help="An AI agent's work on images' masks: where it stands, stopping it.")


@agent_app.command("status")
def agent_status(target: WsArg = Path(".")) -> None:
    """Every image an AI agent is working on, or has submitted a step of for your review."""
    from recap import agentwork

    ws = _ws(target, settings=False)
    work = agentwork.all_states(ws)
    if not work:
        typer.echo("No AI agent is working on an image of this workspace.")
        return
    for d in work.values():
        typer.echo(f"{d['image']}: {agentwork.headline(d)}")
    typer.echo("Accept or send back a step in the app (open the image). `recap agent stop IMAGE` stops the agent.")


@agent_app.command("stop")
def agent_stop(image: Annotated[Path, typer.Argument(dir_okay=False, help="An image of a workspace.")]) -> None:
    """Stop the AI agent's work on an image: it is yours again, with the agent's masks so far as a draft."""
    from recap import agentwork
    from recap.usersettings import default_counter_name

    ws = _ws(image, settings=False)
    sha = _sha(ws, image)
    d = agentwork.stop(ws, sha, default_counter_name())
    if d is None or d["status"] != "stopped":
        typer.echo(f"No AI agent is working on {image.name}.")
        return
    typer.echo(f"Stopped: {agentwork.headline(d)}")


@app.command("mcp")
def mcp_cmd(
    workspace: Annotated[
        str | None, typer.Argument(help="The workspace to serve (default: none; the AI app opens one).")
    ] = None,
    read_only: Annotated[
        bool, typer.Option("--read-only", help="Leave out the tools that change settings or run images.")
    ] = False,
    config: Annotated[
        bool,
        typer.Option("--config", help="Print what to give Claude Desktop, OpenCode, Claude Code or VS Code, and stop."),
    ] = False,
    plugin: Annotated[
        bool,
        typer.Option(
            "--plugin",
            help="Claude: save recap's plugin file (in Downloads, or --to FILE); upload it in Claude (Customize > "
            "Plugins > Add plugin > Upload plugin).",
        ),
    ] = False,
    to: Annotated[
        Path | None, typer.Option("--to", help="With --plugin or --skills: the file or folder to save in.")
    ] = None,
    skills: Annotated[
        bool,
        typer.Option(
            "--skills",
            help="Claude: save recap's skills as files (<name>.skill, in Downloads/recap-skills or --to FOLDER) to "
            "upload in Claude (Settings > Capabilities > Skills).",
        ),
    ] = False,
    connect: Annotated[
        str | None,
        typer.Option(
            "--connect",
            metavar="APP",
            help="Add recap to another AI app: opencode, claude-code, claude-desktop (its older extension file).",
        ),
    ] = None,
    how: Annotated[
        str | None,
        typer.Option("--how", help="For Claude Desktop: extension (default: its own Install window) or settings."),
    ] = None,
    disconnect: Annotated[
        str | None, typer.Option("--disconnect", metavar="APP", help="Take recap out of that app's settings file.")
    ] = None,
    opencode_format: Annotated[
        str | None,
        typer.Option(
            "--opencode-format", help="v1 or v2 settings (default: what the file or OpenCode's version says)."
        ),
    ] = None,
    pictures_in_chat: Annotated[
        bool | None,
        typer.Option(
            "--pictures-in-chat/--no-pictures-in-chat",
            help="With --connect opencode: whether recap also switches on OpenCode's experimental drawing of "
            "its pictures (snapshots, regions to check) in the chat (OpenCode 2.5 or newer). On unless switched "
            "off; kept until changed.",
        ),
    ] = None,
) -> None:
    """Let AI apps work with a workspace: recap as an MCP server (Claude Desktop, OpenCode, Claude Code...).

    \b
    recap mcp --connect claude-desktop      Claude Desktop: finds its settings file, keeps a copy, removes old
                                            recap entries, adds recap (then quit Claude and start it again)
    recap mcp --connect copilot             GitHub Copilot in VS Code (free for students), the same way
    recap mcp --skills                      Claude: saves recap's skills as files to upload (Settings >
                                            Capabilities > Skills); optional, the assistant reads them anyway
    recap mcp --plugin                      Claude, the other way: saves recap.plugin to upload in Claude
                                            (Customize > Plugins > Add plugin > Upload plugin)
    recap mcp --connect opencode            OpenCode, with whichever model you use there
    recap mcp WORKSPACE --connect APP       ... and opens that workspace straight away
    recap mcp --config                      print the entries instead, to paste yourself

    The app starts recap on this computer (stdio; recap does not listen on the network) and asks you
    before each tool call that changes something. Its tools can show it pictures of images and
    masks, and let it make masks as drafts that only a person accepts (in the app). recap's skills
    come as resources (and inside the plugin)."""
    import os

    from recap import mcp_server

    # no workspace: nothing given, "" or a placeholder nobody filled in (Claude Desktop passes an
    # extension's empty setting as the text ${user_config.workspace})
    named = bool(workspace and workspace.strip() and "${" not in workspace)
    root = Path(workspace) if named else None
    if os.environ.get(mcp_server.READ_ONLY_ENV, "").strip().lower() in ("1", "true", "yes", "on"):
        read_only = True
    if root is not None and not (root / "recap.yaml").is_file():
        _fail(f"{root} is not a recap workspace (no recap.yaml): `recap init {root}` makes one")
    if opencode_format not in (None, "v1", "v2"):
        _fail("--opencode-format is v1 or v2")
    if how not in (None, "extension", "settings"):
        _fail("--how is extension or settings")
    if connect == "default":
        plugin, connect = True, None
    try:
        if skills:
            files = mcp_server.write_skills(to)
            typer.echo(f"recap's skills for Claude, in {files[0].parent}:")
            for f in files:
                typer.echo(f"  {f.name}")
            typer.echo("In Claude: Settings > Capabilities > Skills > Upload skill, one file at a time.")
            typer.echo("(Optional: the assistant also reads them through recap's tool read_skill.)")
            return
        if plugin:
            from recap.ai import launch

            path = mcp_server.write_plugin(to, read_only)
            launch.mark_added("claude-desktop")
            typer.echo(f"recap's plugin for Claude: {path}")
            typer.echo("In Claude: Customize > Plugins > Add plugin > Upload plugin, and choose that file.")
            typer.echo("Its tools run in Claude's desktop app on this computer, on the workspace open in recap.")
            return
        if disconnect:
            changed = mcp_server.disconnect(disconnect)
            name = mcp_server.CLIENTS[disconnect]
            typer.echo(
                "\n".join(f"recap taken out of {f}" for f in changed) or f"{name}'s settings file did not have recap."
            )
            if disconnect == "claude-desktop":
                typer.echo("Added as an extension? Remove it in Claude Desktop: Settings > Extensions > recap.")
            return
        from recap.ai import launch

        if connect == "claude-code":
            typer.echo(launch.add("claude-code", read_only))
            return
        if connect == "claude-desktop" and how == "extension":
            path, opened = mcp_server.add_to_claude_desktop(root, read_only)
            if opened:
                launch.mark_added("claude-desktop")
                typer.echo(f"Claude Desktop is opening recap's extension ({path}): press Install there.")
                typer.echo(
                    "Its settings (the workspace, Only look) are in Claude Desktop: Settings > Extensions > recap."
                )
            else:
                typer.echo(f"Nothing on this computer opens {path}.")
                typer.echo("With Claude Desktop installed: Settings > Extensions > Advanced settings > Install")
                typer.echo("Extension..., and choose that file. Or: recap mcp --connect claude-desktop --how settings")
                raise typer.Exit(1)
            return
        if connect:
            if pictures_in_chat is not None:
                mcp_server.set_opencode_pictures(pictures_in_chat)
            done = mcp_server.setup(connect, root, read_only=read_only, fmt=opencode_format)
            launch.mark_added(connect)
            typer.echo(done.text())
            if not root:
                typer.echo(
                    "No workspace was named: it works on the folder it starts in, else on the one open in recap."
                )
            return
        if config:
            for client in mcp_server.CLIENTS:
                fmt = opencode_format if client == "opencode" else None
                typer.echo(mcp_server.client_text(client, root, read_only, fmt) + "\n")
            typer.echo("Or let recap do it: recap mcp --connect claude-desktop | copilot | opencode | claude-code")
            return
    except RecapError as e:
        _fail(str(e))
    mcp_server.serve(root, read_only=read_only)


@app.command("notebook")
def notebook_cmd(
    name: Annotated[
        str | None, typer.Argument(help="analysis, measure, or your own (a new name starts from the starter).")
    ] = None,
    workspace: Annotated[Path, typer.Option("--workspace", "-w", help="Workspace (default: current folder's).")] = Path(
        "."
    ),
    edit: Annotated[bool, typer.Option("--edit", help="Open it to change (marimo edit), not as an app.")] = False,
    mcp: Annotated[bool, typer.Option("--mcp", help="With --edit: let an AI assistant see it (marimo's MCP).")] = False,
    reset: Annotated[bool, typer.Option("--reset", help="Take recap's version again (yours is kept, dated).")] = False,
    analysis: Annotated[
        tuple[str, str] | None,
        typer.Option("--analysis", metavar="MODULE ANALYSIS", help="Open the notebook of one analysis of a module."),
    ] = None,
    port: Annotated[int | None, typer.Option(help="Port to serve it on (default: marimo's).")] = None,
    no_browser: Annotated[bool, typer.Option("--no-browser", help="Do not open a browser.")] = False,
) -> None:
    """Open a marimo notebook of a workspace: analysis (results across images: plots, tables, CSV),
    measure (try an analysis on one image, then save it or run it on all), or your own.

    recap's notebooks are copied to <workspace>/notebooks/ the first time, so your changes stay
    with the workspace. Without a name: lists them. Stop it with Ctrl+C.

    Every analysis of a module has a notebook of its own (the app's Analyses menu opens it):
    recap notebook --analysis quantify spots"""
    from recap import notebook
    from recap.workspace import workspace_root

    root = workspace_root(workspace)
    if analysis is not None:
        try:
            name = notebook.prepare_analysis(root, *analysis).stem
        except RecapError as e:
            _fail(str(e))
    if name is None:
        for k, what in notebook.available(root).items():
            typer.echo(f"  {k:<12} {what}")
        typer.echo("\nOpen one: recap notebook NAME  (--edit to change it; a new name starts from the starter)")
        return
    try:
        if reset:
            notebook.prepare(root, name, reset=True)
        path = notebook.prepare(root, name)
        typer.echo(f"{path} ({'editing' if edit else 'app'}); stop with Ctrl+C.")
        code = notebook.launch(root, name, edit=edit, mcp=mcp, port=port, browser=not no_browser)
    except RecapError as e:
        _fail(str(e))
    raise typer.Exit(code or 0)


if __name__ == "__main__":
    app()
