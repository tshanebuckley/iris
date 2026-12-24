"""Running recap: the batch and its run log.

`recap run` and the app's Run buttons both call run_workspace. It never prints; it logs (logger
"recap") and returns a RunResult, and raises ConfigError / Cancelled:

    from recap.runner import run_workspace
    from recap.workspace import open_workspace
    result = run_workspace(open_workspace(Path("my-experiment")), progress=lambda i, n, path, info: ...)

run_pipeline(path) does the same for a workspace given as its folder or recap.yaml. Every run
happens in a workspace (recap 5.0): a settings file of its own is a starting point for one
(`recap init FOLDER --from FILE`).
"""

from __future__ import annotations

import datetime as dt
import logging
import platform
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from recap import __version__
from recap.config import PipelineConfig, deprecation_notes, load_config
from recap.errors import ConfigError, RecapError
from recap.logs import span
from recap.pipeline import ProgressFn, Result, run_batch
from recap.runlog import close_logging, diff, dump_yaml, package_versions, setup_logging

log = logging.getLogger(__name__)

PACKAGES = [
    "numpy",
    "scikit-image",
    "scipy",
    "pandas",
    "tifffile",
    "pydantic",
    "typer",
    "pyyaml",
    "napari",
    "stardist",
    "tensorflow",
    "tensorflow-cpu",
    "torch",
]


@dataclass
class RunResult:
    status: str  # completed | counts_saved | cancelled
    out_dir: Path
    files: dict[str, str] = field(default_factory=dict)
    images: list[dict[str, Any]] = field(default_factory=list)
    config: PipelineConfig | None = None  # the settings actually applied


def new_stamp(out_dir: Path) -> str:
    """Date and time of a run; a suffix if a run in the same second already used it."""
    base = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    stamp, k = base, 1
    while any((Path(out_dir) / n).exists() for n in (f"run_log_{stamp}.yaml", f"run_{stamp}.log", stamp)):
        k += 1
        stamp = f"{base}_{k}"
    return stamp


def run_pipeline(
    path: Path,
    progress: ProgressFn | None = None,
    cancel: Callable[[], bool] | None = None,
    images: list[Path] | None = None,
) -> RunResult:
    """Run a workspace (its folder or its recap.yaml) end to end: run_workspace. A settings file
    that is not a workspace's recap.yaml is refused with how to make a workspace from it."""
    from recap.errors import RecapError
    from recap.workspace import SETTINGS_NAME, Workspace, workspace_root

    path = Path(path)
    if path.is_file() and path.name != SETTINGS_NAME:
        raise ConfigError(
            f"{path.name} is a settings file, not a workspace. Every run happens in a workspace: "
            f"recap init FOLDER --from {path} makes the folder of your images one, then recap run FOLDER."
        )
    root = workspace_root(path)
    if root is None:
        raise ConfigError(f"{path} is not a workspace: recap init {path} --from <settings file>")
    try:
        ws = Workspace(root)
    except RecapError as e:
        raise ConfigError(str(e)) from e
    return run_workspace(ws, images, progress, cancel)


def run_workspace(
    ws,
    images: list[Path] | None = None,
    progress: ProgressFn | None = None,
    cancel: Callable[[], bool] | None = None,
    settings_file: Path | None = None,
    method: str | None = None,
    jobs: int = 1,
) -> RunResult:
    """Run a workspace (all its images, or `images`) with each image's own settings (recap.yaml →
    batch → image); the results are recorded in the workspace.

    settings_file: a comparison run (e.g. another segmentation method). That file's settings take
    the place of recap.yaml's own sections (the batch and image settings still apply), the outputs
    go to its output.directory (relative to the workspace), and the run is not recorded as the
    images' results.

    method: the counting method (default: the workspace's active one); its results are kept apart
    from other methods' (its outputs in each image's methods/<method>/, recap's own in the image's
    folder). jobs > 1: count that many images at once, in worker processes.

    While it runs, the images it counts are busy (recap.busy): the app locks one that is open and
    shows it again afterwards; RecapError before anything is done when another process is changing
    one of them, or a person has one open in the app with corrections that are not saved."""
    import contextlib

    try:
        with contextlib.ExitStack() as held:
            return _run_workspace(ws, images, progress, cancel, settings_file, method, jobs, held)
    finally:
        from recap import busy

        busy.note_change(ws, "counted images")  # (the app's list of images follows: recap.busy)


def _run_workspace(ws, images, progress, cancel, settings_file, method, jobs, held) -> RunResult:
    from recap.modelpath import use_model_root

    use_model_root(ws.root)  # trained models named in its settings: this workspace's (recap-data/models/...)
    config_path = Path(settings_file) if settings_file else ws.settings_path
    try:
        raw, cfg, sha = load_config(config_path)
    except (ValidationError, OSError) as e:
        raise ConfigError(f"{config_path}: {e}") from e
    except Exception as e:  # noqa: BLE001  (RecapError: no recap.yaml)
        raise ConfigError(str(e)) from e
    shas = [ws.sha_of(p) for p in images] if images else None  # (before scan may move them into raw/)
    ws.scan()
    paths = [ws.image_path(h) for h in shas] if shas else ws.images(cfg)
    ignored = [p for p in paths if ws.is_ignored(p)]
    if ignored:
        raise ConfigError(
            f"{', '.join(p.name for p in ignored)}: ignored in this workspace (.recapignore). "
            "Bring it back first: recap unignore IMAGE, or Stop ignoring in the app."
        )
    if not paths:
        raise ConfigError(f"No images to run in {ws.root}.")
    # only images whose channels a person chose are counted: no stain is guessed (recap 7)
    chosen_ok = ws.channels_chosen([ws.sha_of(p) for p in paths])
    waiting = [p for p in paths if not chosen_ok.get(ws.sha_of(p))]
    if waiting:
        names = ", ".join(p.name for p in waiting[:8]) + (f" and {len(waiting) - 8} more" if len(waiting) > 8 else "")
        how = ("Choose them first: open the image in the app (step 2, Channels), or "
               "recap channels IMAGE dapi=N icp8=M [STAIN=K ...].")  # fmt: skip
        if shas or len(waiting) == len(paths):
            raise ConfigError(f"Nobody has said which channel holds which stain for: {names}. {how}")
        log.warning("Not counted, their channels are not chosen yet: %s. %s", names, how)
        paths = [p for p in paths if p not in waiting]
    if not settings_file:  # (a comparison run changes no image's results)
        from recap import busy

        held.enter_context(busy.hold(ws, [ws.sha_of(p) for p in paths], "counting it again"))
    from recap.layout import COMPARISONS, RUNS

    image_dir = None
    chosen: dict = {"method": None}  # (the counting method, known once the modules are loaded)
    rotated = None  # an Organizer: the images' earlier outputs moved during this run (recorded at the end)
    if settings_file:  # a comparison run: one flat folder of its own, under processed/comparisons/
        out_dir = ws.output_dir() / COMPARISONS / Path(cfg.output.directory).name
        stamp = new_stamp(out_dir)
    else:  # processed/runs/<stamp>/, and each image's outputs in its own folder
        from recap.layout import Organizer

        stamp = new_stamp(ws.output_dir() / RUNS)
        out_dir = ws.run_dir(stamp)
        folders: dict[Path, Path] = {}
        rotated = Organizer(ws)

        def image_dir(p: Path) -> Path:
            if p not in folders:  # (called once per image, just before its new outputs are written)
                from recap.io import file_sha256

                sha_p = file_sha256(p)
                # current -> previous/, previous -> previous_runs/<date>.zip (of this method's outputs)
                ws.keep_previous_outputs(sha_p, rotated, chosen["method"])
                folders[p] = ws.method_folder(sha_p, chosen["method"])
            return folders[p]

    log_file = setup_logging(out_dir, stamp)
    from recap.modules.manager import ModuleManager
    from recap.pipeline import use_pipeline

    try:
        mm = ModuleManager(ws.root)
        m = mm.method(method)  # (checked against recap-modules.lock)
        chosen["method"] = m.id
        if m.module is not None:
            log.info("Counting with %s (module %s %s, %s)", m.id, m.module.name, m.module.manifest.version,
                     m.module.hash[:19])  # fmt: skip
        try:
            mm.check_current()  # (recap's own modules only: locked now, so the run folder has the lock)
        except RecapError:
            pass
        mm.copy_lock_to(out_dir)  # which modules this run used
        counter = m.counter(ws.root)
        own_fp, used = {}, {}  # per image: its fingerprint when not the newest version; the version it is counted with
        if counter is not None:  # each image with its own version of the module (recap.steps: pinned per image)
            from recap import steps as _steps

            for p in paths:
                try:
                    one = ws.sha_of(p)
                    _steps.pin(ws, one, m.module.name)
                    mine = _steps.loaded_for(ws, one).get(m.module.name)
                    if mine is not None:
                        used[Path(p).name] = f"{m.module.name} {mine.manifest.version} {mine.hash}"
                    if mine is not None and mine.hash != m.module.hash:
                        counter.per_image[Path(p).name] = (str(mine.folder), mine.hash)
                        own_fp[Path(p).name] = f"{m.id}={mine.manifest.version}:{mine.hash}"
                        log.info("%s: counted with its own version of %s (%s)", Path(p).name, m.module.name,
                                 mine.manifest.version)  # fmt: skip
                except (RecapError, OSError, ValueError) as e:
                    log.warning("%s: its version of %s could not be worked out (%s)", Path(p).name, m.module.name, e)
        with (
            span("run {stamp}", stamp=stamp, images=len(paths)),
            use_pipeline(counter, mm.fingerprint(m.id), m.id, own_fp, used),
        ):
            result = _run(config_path, raw, cfg, sha, paths, stamp, out_dir, log_file, progress, cancel, ws,
                          comparison=settings_file is not None, image_dir=image_dir, jobs=jobs)  # fmt: skip
    finally:
        close_logging()
        if rotated is not None:  # (also after a cancel or an error: the records follow the files moved)
            rotated._record(keep_logs={out_dir / f"run_log_{stamp}.yaml"})  # (this run's log names its new outputs)
    if settings_file:
        return result
    ws.record_run(out_dir / f"run_log_{stamp}.yaml")
    ws.scan()
    if result.status != "cancelled":  # each image's results by source, the method's own among them (stats.record)
        from recap import stats

        for p in paths:
            try:
                stats.record_quietly(ws, ws.sha_of(ws.current_path(p)), m.id)
            except (RecapError, OSError):
                pass
    if images is not None and len(paths) == 1 and result.status != "cancelled":
        # one image, run on purpose: the settings it was run with are its own from now on, and what
        # the next image of its staining batch starts from (Workspace.save_image_settings)
        from recap.io import file_sha256

        try:
            one = file_sha256(ws.current_path(paths[0]))
            ws.save_image_settings(one, ws.resolve(one, method=m.id).cfg, m.id)
        except (RecapError, OSError) as e:
            log.warning("The image's settings could not be saved beside its results: %s", e)
    return result


def _run(config_path, raw, cfg, sha, paths, stamp, out_dir, log_file, progress, cancel, ws,
         comparison: bool = False, image_dir=None, jobs: int = 1) -> RunResult:  # fmt: skip
    log.info("recap %s | config %s | %d image(s)", __version__, config_path, len(paths))
    for note in deprecation_notes(cfg):
        log.warning(note)

    validated = cfg.model_dump(mode="json")
    resolved = PipelineConfig.model_validate(
        {**cfg.model_dump(), "segmentation": cfg.segmentation.resolved().model_dump()}
    )
    if cfg.segmentation.method != "classical" and cfg.segmentation.merge:
        log.warning(
            "segmentation.merge is true with method=%s; boundary merging tends to fuse touching "
            "nuclei in model output. Consider merge: false.",
            cfg.segmentation.method,
        )

    final = resolved
    if cfg.normalization.vrc_range is None:
        log.warning(
            "vrc_range is null: ICP8 is percentile-normalised per image, which amplifies "
            "background in fields without infected cells. Set a fixed range."
        )

    settings_for = workspace_settings(final, ws, _counting_method(), own=not comparison)
    cache: dict[Path, Result] = {}
    status, files = "completed", {"log": str(log_file)}
    images_log = run_batch(final, paths, out_dir, stamp, cache, progress, cancel, settings_for, image_dir, jobs=jobs,
                           model_root=ws.root if ws is not None else None)  # fmt: skip
    if any("cancelled" in d for d in images_log):
        status = "cancelled"
    if any("n_nuclei" in d for d in images_log):
        files["all_nuclei"] = str(out_dir / f"all_nuclei_{stamp}.csv")
        files["image_summary"] = str(out_dir / f"image_summary_{stamp}.csv")
        from recap.dictionary import write_run

        files["data_dictionary"] = str(write_run(out_dir, stamp))  # what every column of those tables means

    final_json = final.model_dump(mode="json")
    final_cfg_path = out_dir / f"final_config_{stamp}.yaml"
    reusable = final.model_dump(mode="json")  # the settings applied: a starting point for recap init --from
    reusable["output"]["directory"] = str(out_dir.resolve())
    dump_yaml(final_cfg_path, reusable)
    files["final_config"] = str(final_cfg_path)

    dump_yaml(
        out_dir / f"run_log_{stamp}.yaml",
        {
            "run": {
                "status": status,
                "timestamp": stamp,
                "tool": "recap",
                "version": __version__,
                "command": " ".join(sys.argv),
                "comparison": comparison,  # run with another settings file: not the images' results
                "method_module": _counting_method(),  # the counting method (a module's pipeline)
                "pins": _pins(ws),  # the exact modules that made these results (recap.modules.pins)
                "jobs": jobs,
                "python": sys.version.split()[0],
                "platform": platform.platform(),
                "packages": package_versions(PACKAGES),
            },
            "config_file": {"path": str(config_path.resolve()), "sha256": sha},
            "input_yaml": raw,  # exactly as written by the user
            "validated_config": validated,  # after pydantic defaults and type coercion
            "resolved_config": resolved.model_dump(mode="json"),  # derived values filled in
            "final_config": final_json,  # what was actually applied
            "changes_from_input": diff(validated, final_json),
            "deprecations": deprecation_notes(cfg),
            "image_files": [str(p.resolve()) for p in paths],  # every image of the run (report, compare)
            "images": images_log,
            "files": files,
        },
    )
    log.info("Done (%s). Run log and final_config written to %s", status, out_dir)
    return RunResult(status, out_dir, files, images_log, final)


def _pins(ws) -> dict | None:
    """recap's version, the counting module, and every module of the workspace pinned from its lock."""
    if ws is None:
        return None
    from recap.errors import RecapError
    from recap.modules.manager import ModuleManager
    from recap.modules.pins import lock_pins
    from recap.modules.spec import method_module

    try:
        lock = ModuleManager(ws.root).check_current()  # (a workspace with recap's modules only: locked now)
    except RecapError:
        lock = None
    from recap.pipeline import _PIPELINE

    out = {"recap": __version__, "module": method_module(_counting_method()), "modules": lock_pins(lock)}
    if _PIPELINE["versions"]:
        # the version of the counting module each image was counted with (its own: pinned per image;
        # "modules" above is the workspace's newest, which an image started earlier does not use)
        out["images"] = dict(_PIPELINE["versions"])
    return out


def _counting_method() -> str:
    from recap.pipeline import _PIPELINE

    return _PIPELINE["method"]


def workspace_settings(cfg: PipelineConfig, ws, method: str | None = None, own: bool = True):
    """settings_for(path) giving an image's settings (Workspace.resolve): its own once it has been
    run with the method, else the ones it starts from. own=False: cfg's (a comparison run)."""
    if ws is None:
        return None
    from recap.io import file_sha256

    if ws.upgrade is not None:
        log.warning(ws.upgrade.message())
    log.info("Workspace %s: each image with its batch and image settings", ws.root)
    done: dict[Path, object] = {}

    def settings_for(p: Path):
        if p not in done:
            done[p] = ws.resolve(file_sha256(p), cfg, method=method, own=own)
        return done[p]

    return settings_for
