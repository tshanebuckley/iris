"""A workspace's modules: adding, locking, syncing, loading, running, versioning and sharing them.

    lock    read recap-modules.yaml, find a version of every module that fits (and of what they
            require), and write recap-modules.lock: version, source, commit and content hash.
            Locked versions are kept unless asked to update (update=[names] or update=True).
    sync    make every locked module available on this computer, exactly as locked: from the
            cache, the workspace, an archive or (online) its git repository. Offline, a module
            that is not in the cache must be imported from a .recapmod file.
    load    import the locked modules (after sync); the pipeline module counts the images.

Modules are code that runs on the lab's computers: only modules a person added or enabled are
used, and every run records the lock it used (processed/runs/<date>/recap-modules.lock).
"""

from __future__ import annotations

import csv
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.version import Version

from recap import safewrite
from recap.errors import RecapError
from recap.modules import github, store, vcs
from recap.modules.api import API_VERSION, Function, legacy_table
from recap.modules.loader import LoadedModule, builtin_folder, load
from recap.modules.spec import (
    DEFAULT_PIPELINE,
    LOCK,
    SPEC,
    STANDARD,
    Lock,
    Locked,
    Source,
    WorkspaceModules,
    check_name,
    method_module,
    read_lock,
    read_manifest,
    read_spec,
    satisfies,
    write_lock,
    write_spec,
)

log = logging.getLogger(__name__)


@dataclass
class Method:
    """A counting method: a module's pipeline (module None: recap's own, the built-in hsv1-nuclei)."""

    id: str
    module: LoadedModule | None
    function: Function | None

    @property
    def builtin(self) -> bool:
        return self.module is None

    @property
    def title(self) -> str:
        if self.module is None:
            return "HSV-1 nuclei counting (DAPI + ICP8), recap's own"
        return self.module.manifest.title or self.id

    @property
    def stains(self) -> list[str]:
        """The stains an image must have to be counted with it."""
        return ["dapi", "icp8"] if self.module is None else list(self.module.manifest.stains)

    @property
    def options_model(self):
        return None if self.module is None else self.module.module.options_model

    @property
    def can_train(self) -> bool:
        return self.module is None or self.module.module.train_fn is not None

    @property
    def family(self) -> str:
        """Where its trained model versions are kept (recap-data/models/<family>/vN)."""
        return f"module-{self.module.name}" if self.module is not None else ""

    def options(self, cfg) -> Any:
        """The module's validated settings for an image's settings (its recap.yaml `modules:` entry)."""
        if self.module is None:
            return None
        values = dict(module_settings(cfg, self.module.name))
        values.pop("model", None)
        return self.module.module.options(values)

    def counter(self, root: Path, preview: bool = False) -> ModuleCounter | None:
        """fn(cfg, channels, name) -> Result counting with this method (None: recap's own pipeline).
        Picklable, so worker processes can count with it too."""
        if self.module is None:
            return None
        return ModuleCounter(str(self.module.folder), self.module.hash, self.module.name, self.function.name,
                             str(root), preview)  # fmt: skip


def module_settings(cfg, module: str) -> dict:
    """A module's entry in an image's settings (recap.yaml `modules: {<module>: {...}}`, all levels)."""
    return dict((getattr(cfg, "modules", None) or {}).get(module) or {})


@dataclass
class ModuleCounter:
    """Counts one image with a module's pipeline (or its preview): builds the ImageContext (the
    module's options for this image, the model version in use) and checks the result."""

    folder: str
    digest: str
    module: str
    function: str
    root: str
    preview: bool = False
    # {image file name: (module folder, hash)}: images that use another version of the module than
    # the newest (the one they are pinned to, or the workspace's default: recap.steps.loaded_for)
    per_image: dict = field(default_factory=dict)

    def __call__(self, cfg, channels, name: str = "image"):
        from recap.modules.api import ImageContext
        from recap.pipeline import Result

        folder, digest = self.per_image.get(name, (self.folder, self.digest))
        mod = load(Path(folder), digest).module
        settings = module_settings(cfg, self.module)
        model = settings.pop("model", None)
        model_path = None
        if model:
            model_path = Path(model) if Path(model).is_absolute() else Path(self.root) / model
        try:
            options = mod.options(settings)
        except ValueError as e:
            raise RecapError(f"{name}: the settings of module {self.module} are invalid: {e}") from e
        ctx = ImageContext(name=name, channels=channels, cfg=cfg, options=options, model_path=model_path)
        fn = mod.functions[self.function].fn
        if self.preview and mod.preview_fn is not None:
            fn = mod.preview_fn
        res = fn(ctx)
        if not isinstance(res, Result):
            raise RecapError(f"{name}: module {self.module} returned {type(res).__name__}, not a Result (make_result)")
        return res


MODULES_DIR = "modules"  # in a workspace: its own modules (modules/<name>/), archives (modules/archives/)


@dataclass
class Resolved:
    name: str
    folder: Path
    locked: Locked


SHOWN: dict[str, str] = {}  # in this process only: {workspace root: the counting method being looked at}


class ModuleManager:
    def __init__(self, root: Path, online: bool | None = None):
        self.root = Path(root).resolve()
        self.online = (os.environ.get("RECAP_OFFLINE") != "1") if online is None else online

    # ---- which counting method: the workspace's default, and the one being looked at ---------------
    def default_method(self) -> str:
        """The workspace's default counting method (`pipeline:` in recap-modules.yaml): what `recap run`
        counts with and what the app shows when it opens the workspace."""
        return self.spec().pipeline

    def shown(self) -> str:
        """The counting method this process works with when none is named: the one the app is showing
        (show(); kept in memory only, never written to the workspace), else the default."""
        spec = self.spec()
        name = SHOWN.get(str(self.root))
        if name and method_module(name) in spec.modules:
            return name
        return spec.pipeline

    def show(self, name: str | None) -> None:
        """Look at another counting method in this process (None: the default again). Nothing is
        written: the workspace's default and what `recap run` uses stay as they are."""
        if name is None or name == self.spec().pipeline:
            SHOWN.pop(str(self.root), None)
            return
        self.method(name)  # (an unknown method: say so)
        SHOWN[str(self.root)] = name

    # ---- the two files ---------------------------------------------------------------------------
    def spec(self) -> WorkspaceModules:
        return read_spec(self.root)

    def lock_file(self) -> Lock | None:
        lk = read_lock(self.root)
        if lk is not None:  # (a lock written before a standard module joined recap: pin it as shipped)
            for name in STANDARD:
                if name not in lk.modules and (folder := builtin_folder(name)) is not None:
                    man = read_manifest(folder)
                    lk.modules[name] = Locked(
                        version=man.version, source=Source(builtin=True).label(), hash=store.tree_hash(folder)
                    )
        return lk

    def save_spec(self, spec: WorkspaceModules) -> None:
        write_spec(self.root, spec)

    def ensure_files(self) -> None:
        """A workspace without the files gets the default ones (recap's own module only)."""
        if not (self.root / SPEC).exists():
            self.save_spec(WorkspaceModules())
        if not (self.root / LOCK).exists():
            self.lock()

    # ---- resolving ---------------------------------------------------------------------------------
    def _source_folder(self, name: str, src: Source, want: Locked | None = None) -> tuple[Path, str | None]:
        """A folder holding a version of the module that fits src (the locked one, if want).
        Returns (folder, commit)."""
        kind = src.kind
        if kind == "builtin":
            folder = builtin_folder(name)
            if folder is None:
                raise RecapError(f"recap has no built-in module called {name}")
            return folder, None
        if kind == "path":
            folder = (self.root / src.path).resolve()
            if not (folder / "recap-module.yaml").is_file():
                raise RecapError(f"module {name}: no module at {src.path} (recap-module.yaml missing)")
            commit = vcs.head(folder) if vcs.is_repo(folder) and not vcs.dirty(folder) else None
            return folder, commit
        if kind == "archive":
            path = (self.root / src.archive).resolve()
            if want and (hit := store.cached(name, want.version, want.hash)):
                return hit, None
            if not path.is_file():
                raise RecapError(f"module {name}: archive {src.archive} not found")
            folder, _, _ = store.import_archive(path)
            return folder, None
        # github / git
        url = github.url(src.github) if kind == "github" else src.git
        if want is not None:
            hit = store.cached(name, want.version, want.hash)
            if hit:
                return hit, want.commit
        if not self.online:
            raise RecapError(
                f"module {name} ({src.label()}) is not on this computer and recap is offline. On a computer with "
                f"internet: `recap modules export {name}`, then here `recap modules import FILE`."
            )
        tok = github.token() if kind == "github" else None
        if want is not None and want.commit:
            ref = f"v{want.version}"
        else:
            tags = vcs.remote_tags(url, tok)
            versions = {}
            for t in tags:
                try:
                    versions[Version(t.lstrip("v"))] = t
                except ValueError:
                    continue
            fits = sorted(v for v in versions if satisfies(str(v), src.version))
            if not fits:
                raise RecapError(
                    f"module {name}: no release of {url} fits {src.version or 'any version'} "
                    f"(tags found: {', '.join(sorted(tags)) or 'none'})"
                )
            ref = versions[fits[-1]]
        with tempfile.TemporaryDirectory() as tmp:
            commit = vcs.fetch_tree(url, ref, Path(tmp), tok)
            if want is not None and want.commit and commit != want.commit:
                raise RecapError(
                    f"module {name}: tag {ref} of {url} now points to another commit "
                    f"({commit[:12]}, locked {want.commit[:12]}): someone moved the tag"
                )
            folder, _, _ = store.add_to_cache(Path(tmp), want.hash if want else None)
        return folder, commit

    def lock(self, update: bool | list[str] = False) -> Lock:
        """Write recap-modules.lock for recap-modules.yaml. Locked versions stay unless updated."""
        from recap import __version__

        spec, old = self.spec(), self.lock_file()
        out = Lock(recap=__version__, pipeline=spec.pipeline)
        for name, src in spec.modules.items():
            prev = old.modules.get(name) if old else None
            keep = (
                prev is not None
                and prev.source == src.label()
                and satisfies(prev.version, src.version)
                and not (update is True or (isinstance(update, list) and name in update))
            )
            if keep and src.kind in ("github", "git", "archive"):
                out.modules[name] = prev
                continue
            folder, commit = self._source_folder(name, src)
            man = read_manifest(folder)
            if man.name != name:
                raise RecapError(f"{src.label()} holds module {man.name}, not {name}")
            if not satisfies(man.version, src.version):
                raise RecapError(f"module {name} is version {man.version}, outside {src.version}")
            out.modules[name] = Locked(
                version=man.version,
                source=src.label(),
                hash=store.tree_hash(folder),
                commit=commit,
                requires=man.requires,
            )
        for name, lk in out.modules.items():  # what they require must be there, in range
            for req, rng in lk.requires.items():
                if req not in out.modules:
                    raise RecapError(f"module {name} needs module {req} ({rng or 'any version'}): add it")
                if not satisfies(out.modules[req].version, rng):
                    raise RecapError(f"module {name} needs {req} {rng}; the workspace has {out.modules[req].version}")
        from recap.modules.pins import code_change, requires_closure

        for name, lk in out.modules.items():  # ... and is pinned, all the way down
            pins = {req: f"{p['version']} {p['hash']}" for req, p in requires_closure(out, name).items()}
            before = old.modules.get(name).pins if old and name in old.modules else {}
            for req, pin in pins.items():
                if before.get(req) and before[req] != pin:
                    then, now = before[req].split(maxsplit=1), pin.split(maxsplit=1)
                    change = code_change({"version": then[0], "hash": then[-1]}, {"version": now[0], "hash": now[-1]})
                    log.log(logging.WARNING if change else logging.INFO,
                            "module %s now uses %s %s (was %s)%s", name, req, now[0], then[0],
                            f": its saved results are out of date ({change})" if change else "")  # fmt: skip
            out.modules[name] = lk.model_copy(update={"pins": pins})
        write_lock(self.root, out)
        return out

    def check_current(self) -> Lock:
        """The lock, if it matches recap-modules.yaml (else an error saying to lock again)."""
        spec, lk = self.spec(), self.lock_file()
        if lk is None:
            if all(s.builtin for s in spec.modules.values()):
                return self.lock()  # only modules that come with recap: locked without asking
            raise RecapError(f"{SPEC} lists modules but there is no {LOCK}: run `recap modules lock`.")
        changed = (
            set(spec.modules) ^ set(lk.modules)
            or spec.pipeline != lk.pipeline
            or any(lk.modules[n].source != s.label() for n, s in spec.modules.items())
        )
        if changed:
            raise RecapError(
                f"{SPEC} changed since {LOCK} was written: run `recap modules lock` (Modules window: Lock)."
            )
        for name, locked in lk.modules.items():  # what each module needs is what it was locked with
            for req, pin in locked.pins.items():
                have = lk.modules.get(req)
                if have is None or have.pin() != pin:
                    raise RecapError(
                        f"module {name} was locked with {req} {pin.split()[0]}, but {LOCK} now has "
                        f"{req} {have.version if have else 'missing'}: run `recap modules lock` to pin them again"
                    )
        return lk

    def update_builtins(self) -> list[str]:
        """Built-in modules come with recap: when this recap has a newer version of one with the same
        MAJOR version (new analyses, fixes that change no result), the lock follows it without
        asking; logged and returned. A new MAJOR version (results can change) waits for
        `recap modules lock --update NAME`."""

        def behind() -> tuple[list[str], dict[str, str]]:
            lk, spec = self.check_current(), self.spec()
            names = []
            for name, locked in lk.modules.items():
                src = spec.modules[name]
                if src.kind != "builtin":
                    continue
                new = Version(read_manifest(builtin_folder(name)).version)
                old = Version(locked.version)
                if new > old and new.major == old.major:
                    names.append(name)
            return names, {n: lk.modules[n].version for n in names}

        names, _ = behind()
        if not names:
            return []
        from recap import safewrite
        from recap.workspace import DATA_DIR

        # One process at a time: after recap was updated, the app and the assistant's connection
        # start on the workspace in the same moment, and each found the lock the other was writing.
        with safewrite.one_at_a_time(self.root / DATA_DIR / "modules.updating"):
            names, before = behind()  # (looked at again: another process may have done it)
            if names:
                after = self.lock(update=names)
                for n in names:
                    log.info("built-in module %s updated with recap: %s -> %s (lock updated)", n, before[n],
                             after.modules[n].version)  # fmt: skip
        return names

    def sync(self) -> list[Resolved]:
        """Every locked module, available and checked against its hash."""
        self.update_builtins()
        lk = self.check_current()
        spec = self.spec()
        out = []
        for name, locked in lk.modules.items():
            src = spec.modules[name]
            folder, _ = self._source_folder(name, src, want=locked)
            man = read_manifest(folder)
            if src.kind == "builtin":
                if man.version != locked.version:
                    raise RecapError(
                        f"this recap's built-in {name} is version {man.version}; the workspace locked {locked.version}"
                        " (a new MAJOR version: its results can differ). To use the new one: "
                        f"`recap modules lock --update {name}` (Modules window: Update)."
                    )
            elif store.tree_hash(folder) != locked.hash:
                raise RecapError(
                    f"module {name} changed since it was locked ({src.label()}): lock again to use the change "
                    f"(`recap modules lock`), or undo it."
                )
            out.append(Resolved(name, folder, locked))
        return out

    # ---- loading and running -----------------------------------------------------------------------
    def load_all(self) -> dict[str, LoadedModule]:
        return {r.name: load(r.folder, r.locked.hash) for r in self.sync()}

    def methods(self) -> list[Method]:
        """Every counting method of the workspace: each pipeline of each module (recap's own first)."""
        spec = self.spec()
        out = []
        if DEFAULT_PIPELINE in spec.modules and spec.modules[DEFAULT_PIPELINE].builtin:
            out.append(Method(DEFAULT_PIPELINE, None, None))
        for name, mod in self.load_all().items():
            if name == DEFAULT_PIPELINE and spec.modules[name].builtin:
                continue
            pipes = list(mod.module.pipelines.values())
            for f in pipes:
                out.append(Method(name if len(pipes) == 1 else f"{name}:{f.name}", mod, f))
        return out

    def method(self, method: str | None = None) -> Method:
        """A counting method by name (default: the one shown in this process, else the workspace's default)."""
        want = method or self.shown()
        src = self.spec().modules.get(DEFAULT_PIPELINE)
        if want == DEFAULT_PIPELINE and src is not None and src.builtin:
            return Method(DEFAULT_PIPELINE, None, None)  # (without loading anything)
        found = {m.id: m for m in self.methods()}
        if want in found:
            return found[want]
        if want in found.keys() | {m.module.name for m in found.values() if m.module}:
            several = ", ".join(k for k in found if k.startswith(want + ":"))
            raise RecapError(f"module {want} has several pipelines; name one: {several}")
        raise RecapError(
            f"no counting method {want} in this workspace (methods: {', '.join(found) or 'none'}); "
            "add its module first (Modules window, or `recap modules add`)"
        )

    def pipeline_module(self) -> LoadedModule | None:
        """The active method's module if it is not recap's own (None: recap's built-in pipeline)."""
        return self.method().module

    def fingerprint(self, method: str | None = None) -> str:
        """'' for recap's own pipeline; else the method's name, version and hash (so its changes make
        the images it counted out of date)."""
        try:
            m = self.method(method)
        except RecapError:
            return f"{method or ''}=unavailable"
        if m.builtin:
            return ""
        lk = self.lock_file()
        locked = lk.modules.get(m.module.name) if lk else None
        return f"{m.id}={locked.version}:{locked.hash}" if locked else f"{m.id}=unlocked"

    def copy_lock_to(self, folder: Path) -> None:
        if (self.root / LOCK).is_file():
            shutil.copy2(self.root / LOCK, Path(folder) / LOCK)

    # ---- changing the workspace's list -------------------------------------------------------------------
    def add(self, source: str, name: str | None = None, version: str = "") -> tuple[str, Locked]:
        """source: builtin:NAME (one that comes with recap), github:OWNER/REPO, a git URL, a folder,
        or a .recapmod file. Adds it and locks."""
        if source.startswith("builtin:"):
            name = source.split(":", 1)[1].strip()
            if builtin_folder(name) is None:
                from recap.modules.loader import builtin_names

                raise RecapError(f"recap has no built-in module {name!r} (it has: {', '.join(builtin_names())})")
            src = Source(builtin=True)
        elif source.startswith("github:"):
            src = Source(github=source.split(":", 1)[1], version=version)
        elif source.startswith(("https://", "http://", "git@", "ssh://", "file://")) or source.endswith(".git"):
            src = Source(git=source, version=version)
        else:
            path = Path(source).expanduser()
            if not path.is_absolute():  # relative: in the workspace if it is there, else from here
                path = self.root / path if (self.root / path).exists() else Path.cwd() / path
            if path.suffix == store.ARCHIVE_SUFFIX:
                dest = self.root / MODULES_DIR / "archives" / path.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                if path.resolve() != dest.resolve():
                    shutil.copy2(path, dest)
                src = Source(archive=dest.relative_to(self.root).as_posix(), version=version)
                name = name or store.archive_info(dest)["name"]
            elif (path / "recap-module.yaml").is_file():
                man = read_manifest(path)
                name = name or man.name
                if not path.resolve().is_relative_to(self.root):  # a module from elsewhere: copied in
                    dest = self.root / MODULES_DIR / name
                    if dest.exists():
                        raise RecapError(f"{dest} exists already")
                    shutil.copytree(path, dest, ignore=shutil.ignore_patterns(*store.SKIP_DIRS, "*.pyc"))
                    path = dest
                src = Source(path=path.resolve().relative_to(self.root).as_posix(), version=version)
            else:
                raise RecapError(f"{source}: not github:OWNER/REPO, a git URL, a module folder or a .recapmod file")
        folder, _ = self._source_folder(name or "?", src)
        man = read_manifest(folder)
        name = name or man.name
        check_name(name)
        spec = self.spec()
        added = self._add_requirements(spec, name, man.requires)
        spec.modules[name] = src
        self.save_spec(spec)
        try:
            lk = self.lock(update=[name, *added])
        except RecapError:
            for n in (name, *added):
                spec.modules.pop(n, None)
            self.save_spec(spec)
            raise
        if added:
            log.info("added %s too: module %s needs it", ", ".join(added), name)
        return name, lk.modules[name]

    def _add_requirements(self, spec, name: str, requires: dict[str, str]) -> list[str]:
        """Modules `name` needs that the workspace lacks: recap's own are added (returned); for any
        other, an error saying what to add first (a person decides where it comes from)."""
        added = []
        for req, rng in requires.items():
            if req in spec.modules:
                continue
            folder = builtin_folder(req)
            if folder is not None and satisfies(read_manifest(folder).version, rng):
                spec.modules[req] = Source(builtin=True)
                added.append(req)
            else:
                raise RecapError(
                    f"module {name} needs module {req} ({rng or 'any version'}), which this workspace does not have: "
                    f"add {req} first (recap modules add ..., or the Modules window's Add)"
                )
        return added

    def remove(self, name: str) -> None:
        spec = self.spec()
        if name not in spec.modules:
            raise RecapError(f"this workspace has no module {name}")
        if name in STANDARD:
            raise RecapError(f"{name} is part of recap (its standard analyses) and cannot be removed")
        if method_module(spec.pipeline) == name:
            raise RecapError(f"{name} is the active counting method: choose another one first")
        lk = self.lock_file()
        needed_by = [m for m, locked in (lk.modules.items() if lk else []) if name in locked.requires and m != name]
        if needed_by:
            raise RecapError(f"{', '.join(needed_by)} need(s) {name}: remove {' and '.join(needed_by)} first")
        del spec.modules[name]
        self.save_spec(spec)
        self.lock()

    def use_pipeline(self, name: str) -> None:
        """Make a counting method the workspace's default (what `recap run` uses and the app opens on)."""
        spec = self.spec()
        if method_module(name) not in spec.modules:
            raise RecapError(f"add module {method_module(name)} first")
        before = spec.pipeline
        spec.pipeline = name
        self.save_spec(spec)
        SHOWN.pop(str(self.root), None)  # (the new default is what this process looks at, too)
        try:
            self.lock()
            self.method(name)
        except RecapError:
            spec.pipeline = before
            self.save_spec(spec)
            self.lock()
            raise

    def status(self) -> list[dict[str, Any]]:
        """For people: each module, where it is from, its locked version and what it offers."""
        spec, lk = self.spec(), self.lock_file()
        rows = []
        for name, src in spec.modules.items():
            locked = lk.modules.get(name) if lk else None
            row = {
                "name": name,
                "source": src.label(),
                "wanted": src.version or "any",
                "pipeline": name == method_module(spec.pipeline),  # (the active method's module)
                "version": locked.version if locked else None,
                "commit": (locked.commit or "")[:12] if locked else "",
                "state": "locked" if locked and locked.source == src.label() else "not locked",
                "title": "",
                "pipelines": [],
                "analyses": [],
                "api": None,
                "requires": {},
                "needed_by": [],
                "error": None,
            }
            try:
                folder, _ = self._source_folder(name, src, want=locked)
                man = read_manifest(folder)
                row["title"] = man.title or man.description
                row["api"] = man.api
                row["requires"] = dict(man.requires)
                if locked and src.kind not in ("builtin",) and store.tree_hash(folder) != locked.hash:
                    row["state"] = "changed since locked"
                mod = load(folder, store.tree_hash(folder))
                row["pipelines"], row["analyses"] = list(mod.module.pipelines), list(mod.module.analyses)
            except RecapError as e:
                row["error"] = str(e)
            rows.append(row)
        for row in rows:  # (the other way round: which modules need this one)
            row["needed_by"] = [r["name"] for r in rows if row["name"] in r["requires"]]
        return rows

    # ---- analyses ------------------------------------------------------------------------------
    def run_analysis(
        self,
        ws,
        module: str,
        analysis: str,
        shas: list[str],
        params: dict | None = None,
        method: str | None = None,
        source: str = "auto",
    ) -> list[dict]:
        """Run a module's analysis on images; each result saved in the image's folder under
        modules/<module>/<source>/ (<analysis>.json, and .csv for a table), where source is
        "corrected" or the counting method whose results it used. Returns one summary per image.
        source: "auto" (the image's corrected mask if it has one, else the method's latest run),
        "corrected" or "run"; method: the counting method (default: the active one)."""
        from recap.modules.api import normalise_output

        mods = self.load_all()
        fn = self._analysis(mods, module, analysis)
        p = fn.options(params)
        lock = self.lock_file()
        out = []
        from recap.modules.spec import method_folder_name

        method = method or self.shown()
        checks = {r.sha: r for r in self.readiness(ws, module, analysis, shas, p, method, source)}
        if shas and not any(r.ready for r in checks.values()):
            first = next(iter(checks.values()))
            more = f" (and {len(checks) - 1} other image(s))" if len(checks) > 1 else ""
            raise RecapError(f"{module} / {analysis} cannot run yet: {first.name}: {first.message()}{more}")
        for sha in shas:
            if not checks[sha].ready:
                out.append({"image": checks[sha].name, "module": module, "analysis": analysis,
                            "skipped": checks[sha].message(), "fix": checks[sha].fix})  # fmt: skip
                continue
            from recap import steps as _steps

            # (the image's own version of the module: the one it is pinned to, pinned now if it was not)
            _steps.pin(ws, sha, module)
            mine = _steps.loaded_for(ws, sha)
            mods_i = mine if module in mine else mods
            fn_i = self._analysis(mods_i, module, analysis)
            pins = self._pins_now(ws, sha, module, fn, lock, method, source)
            ctx = image_context(ws, sha, p, method=method, source=source)
            ctx.table = legacy_table(ctx.table, mods_i[module].manifest.api)  # (API 1: `infected` too)
            res = normalise_output(fn_i.fn(ctx))
            used = "corrected" if ctx.source.startswith("corrected") else method_folder_name(method)
            folder = ws.image_folder(sha) / "modules" / module / used
            folder.mkdir(parents=True, exist_ok=True)
            numbers = {k: _plain(v) for k, v in res.numbers.items()}
            record = {
                "image": ctx.name,
                "sha256": sha,
                "module": module,
                "version": mods_i[module].manifest.version,
                "analysis": analysis,
                "params": p.model_dump(mode="json") if p else {},
                "source": ctx.source,  # the mask and table it used, which belong together
                "metadata": ws.metadata([sha]).get(sha, {}),  # strain, MOI, age... as they were when it ran
                "numbers": numbers,
                "pins": pins,  # exactly what made it (recap.modules.pins): see saved_state
            }
            record["dictionary"] = fn.dictionary(
                list(res.table.columns) if res.table is not None else [], list(numbers)
            )  # what every number and column means (also <analysis>.dictionary.csv, to go with the CSV)
            safewrite.write_text((folder / f"{analysis}.json"), json.dumps(record, indent=2))
            with open(folder / f"{analysis}.dictionary.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, ["table", "column", "label", "unit", "meaning"])
                w.writeheader()
                w.writerows(record["dictionary"])
            if res.table is not None:
                res.table.to_csv(folder / f"{analysis}.csv", index=False)
                record["table"] = str(ws.rel(folder / f"{analysis}.csv"))
            out.append(record)
        return out

    def _pins_now(self, ws, sha: str, module: str, fn, lock, method: str, source: str = "auto") -> dict:
        """What an analysis of this image would be made from now: its module and the modules it
        needs, pinned, the counting it uses, and the saved analyses it uses."""
        from recap.modules import pins as P
        from recap.modules.spec import method_folder_name

        counting = P.counting_pin(ws, sha, method, source)  # (also for analyses that do not declare needs)
        inputs = {}
        for need in fn.needs:
            if need.startswith("analysis:"):
                ref = need.split(":", 1)[1]
                m, a = ref.split("/")
                base = ws.image_folder(sha) / "modules" / m
                for used in ("corrected", method_folder_name(method)):
                    if (base / used / f"{a}.json").is_file():
                        inputs[ref] = P.input_pin(base / used / f"{a}.json")
                        break
        return P.analysis_pins(lock, module, fn.needs, counting, inputs)

    def _check_input_current(self, ws, sha: str, ref: str, method: str, r) -> None:
        from recap.modules.spec import method_folder_name

        module, analysis = ref.split("/")
        base = ws.image_folder(sha) / "modules" / module
        for used in ("corrected", method_folder_name(method)):
            if (base / used / f"{analysis}.json").is_file():
                why = self.saved_state(ws, base / used / f"{analysis}.json", method)
                if why:
                    r.warnings.append(f"{module} / {analysis}, which it uses, is out of date ({'; '.join(why)})")
                    r.fix = r.fix or f"analysis:{ref}"
                return

    def saved_state(self, ws, record_path: Path, method: str | None = None, _cache: dict | None = None) -> list[str]:
        """Why a saved analysis result (its JSON) no longer matches what the workspace would make
        now ([] when it still does): its module or a module it needs changed, the image was counted
        again or corrected, or an analysis it uses was saved again."""
        from recap.modules import pins as P

        rec = json.loads(Path(record_path).read_text(encoding="utf-8"))
        module, analysis = rec.get("module"), rec.get("analysis")
        cache = _cache if _cache is not None else {}
        if "mods" not in cache:
            cache["mods"], cache["lock"] = self.load_all(), self.lock_file()
        try:
            fn = self._analysis(cache["mods"], module, analysis)
        except RecapError as e:
            return [str(e)]
        sha = rec.get("sha256")
        if sha is None:  # (records from before 5.7.4: the image whose folder it is in)
            folder = Path(record_path).resolve().parents[3]
            sha = next((r["sha256"] for r in ws.status() if ws.image_folder(r["sha256"]).resolve() == folder), None)
        if sha is None:
            return ["the image is no longer in the workspace"]
        source = "corrected" if str(rec.get("source", "")).startswith("corrected") else "run"
        made_with = ((rec.get("pins") or {}).get("counting") or {}).get("method")  # (the method it used)
        now = self._pins_now(ws, sha, module, fn, cache["lock"], made_with or method or self.shown(), source)
        why = P.compare(rec.get("pins"), now)
        if source == "run" and ws.corrected_mask(sha) is not None:
            why.append("the image has a corrected mask now")
        return why

    def saved_results(self, ws, module: str | None = None, analysis: str | None = None) -> list[dict[str, Any]]:
        """Every saved analysis result (of one module / analysis, if given) with whether it still
        matches what the workspace would make now: state "current" or "out of date", and why."""
        out, cache = [], {}
        for row in ws.status():
            folder = ws.image_folder(row["sha256"]) / "modules"
            for js in sorted(folder.glob("*/*/*.json")) if folder.is_dir() else []:
                m, used, a = js.parts[-3], js.parts[-2], js.stem
                if (module and m != module) or (analysis and a != analysis):
                    continue
                why = self.saved_state(ws, js, _cache=cache)
                out.append({"module": m, "analysis": a, "image": row["name"], "sha256": row["sha256"],
                            "source": used, "state": "out of date" if why else "current", "why": "; ".join(why),
                            "json": js})  # fmt: skip
        return out

    def fits(self, ws, sha: str) -> dict[str, Any]:
        """What fits one image, by its stains: {"stains": [names], "methods": {method id: None or why
        not}, "analyses": {(module, analysis): None or why not}}. A counting method fits when the image
        has its module's stains; an analysis when it has the channels it needs (with its default
        options: another channel can still be chosen)."""
        try:
            inp = ws.resolve(sha).cfg.input
        except (RecapError, ValueError):
            inp = None
        n = (ws.image(sha)["image"].get("channels") or 0) if inp is not None else 0
        have = {s for s, ch in inp.stain_channels().items() if not n or ch < n} if inp is not None else set()
        shown = [s for s in inp.stain_list() if s in have] if inp is not None else []

        def lacking(wanted: list[str]) -> str | None:
            missing = [s for s in wanted if s not in have]
            if inp is None:
                return "the image has no valid settings"
            if not missing:
                return None
            return (f"needs {', '.join(missing)}; this image has {', '.join(shown) or 'no known stains'} "
                    "(an image's stains are chosen in step 2, Channels)")  # fmt: skip

        out: dict[str, Any] = {"stains": shown, "methods": {}, "analyses": {}}
        for m in self.methods():
            out["methods"][m.id] = lacking(m.stains)
        for name, lm in self.load_all().items():
            for aname, fn in lm.module.analyses.items():
                p = fn.options(None)
                wanted = []
                for need in fn.needs:
                    if need.startswith("channel:"):
                        what = need.split(":", 1)[1]
                        if what.startswith("{"):
                            what = str(getattr(p, what.strip("{}"), "") or "")
                        if what and not what.isdigit():
                            wanted.append(what.lower())
                out["analyses"][(name, aname)] = lacking(wanted)
        return out

    def _analysis(self, mods: dict, module: str, analysis: str):
        if module not in mods:
            raise RecapError(f"this workspace has no module {module} (add it in the Modules window)")
        fn = mods[module].module.analyses.get(analysis)
        if fn is None:
            raise RecapError(
                f"module {module} has no analysis {analysis} (it has: {', '.join(mods[module].module.analyses)})"
            )
        return fn

    def readiness(
        self,
        ws,
        module: str,
        analysis: str,
        shas: list[str],
        params=None,
        method: str | None = None,
        source: str = "auto",
    ) -> list[Readiness]:
        """For each image: can the analysis run on it yet (what it `needs`: recap.modules.api)? If
        not, what is missing and what to do first; warnings for results that are out of date."""
        fn = self._analysis(self.load_all(), module, analysis)
        p = fn.options(params) if params is None or not hasattr(params, "model_dump") else params
        method = method or self.shown()
        needs = list(fn.needs)
        if "vrc" in needs and "nuclei" not in needs:
            needs.insert(0, "nuclei")
        rows = {r["sha256"]: r for r in ws.status(method)} if any(n in ("nuclei", "vrc") for n in needs) else {}
        out = []
        for sha in shas:
            r = Readiness(sha, ws.image_path(sha).name)
            for need in needs:
                if need in ("nuclei", "vrc"):
                    if need == "vrc" and (r.missing or r.fix == "count"):
                        continue
                    _check_counted(ws, sha, rows.get(sha), method, source, r)
                elif need.startswith("channel:"):
                    _check_channel(ws, sha, need.split(":", 1)[1], p, r)
                elif need.startswith("analysis:"):
                    _check_saved(ws, sha, need.split(":", 1)[1], method, r)
                    self._check_input_current(ws, sha, need.split(":", 1)[1], method, r)
            out.append(r)
        return out

    # ---- making and versioning modules ---------------------------------------------------------------------
    def new(
        self, name: str, title: str = "", where: Path | None = None, who: str | None = None, add: bool = False
    ) -> Path:
        """A new module from the template, as a git repository with a first commit; with add, also
        one of the workspace's modules (so it can be tested, run and released straight away)."""
        check_name(name)
        folder = Path(where) if where else self.root / MODULES_DIR / name
        if folder.exists():
            raise RecapError(f"{folder} exists already")
        template = Path(__file__).parent / "template"
        shutil.copytree(template, folder, ignore=shutil.ignore_patterns("__pycache__"))
        for p in [
            folder / "recap-module.yaml",
            folder / "skills" / "TEMPLATE" / "SKILL.md",
            folder / "module.py",
            folder / "tests" / "test_module.py",
        ]:
            p.write_text(
                p.read_text(encoding="utf-8")
                .replace("TEMPLATE_TITLE", title or name)
                .replace("TEMPLATE_API", str(API_VERSION))
                .replace("TEMPLATE", name),
                encoding="utf-8",
            )
        (folder / "skills" / "TEMPLATE").rename(folder / "skills" / name)
        vcs.commit(folder, f"New module {name}", who)
        if add:
            try:
                self.add(str(folder))
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                raise
        return folder


def module_folder(ws_root: Path, name: str) -> Path:
    """The folder of a workspace's own module (path source), for editing, testing and versioning."""
    mm = ModuleManager(ws_root)
    src = mm.spec().modules.get(name)
    if src is not None and src.kind == "path":
        return (mm.root / src.path).resolve()
    folder = mm.root / MODULES_DIR / name
    if (folder / "recap-module.yaml").is_file():
        return folder
    raise RecapError(f"{name} is not one of this workspace's own modules (modules/{name})")


def check_skills(folder: Path) -> list[str]:
    """Problems with a module's SKILL.md files (Agent Skills format), which assistants would
    otherwise skip without saying: frontmatter YAML, name (= its folder; lower case, single
    hyphens, at most 64 characters) and description (at most 1024 characters)."""
    import re

    import yaml

    man = read_manifest(folder)
    sd = folder / (man.skills or "skills")
    problems = []
    for d in sorted(p for p in sd.iterdir() if p.is_dir()) if sd.is_dir() else []:
        f = d / "SKILL.md"
        if not f.is_file():
            problems.append(f"{d.name}: no SKILL.md")
            continue
        m = re.match(r"---\n(.*?)\n---\n", f.read_text(encoding="utf-8"), re.S)
        try:
            meta = yaml.safe_load(m.group(1)) if m else None
        except yaml.YAMLError as e:
            problems.append(f"{d.name}/SKILL.md: invalid frontmatter ({str(e).splitlines()[0]}; quote the description)")
            continue
        if not isinstance(meta, dict):
            problems.append(f"{d.name}/SKILL.md: starts without a --- frontmatter --- block")
            continue
        if (
            meta.get("name") != d.name
            or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", str(meta.get("name")))
            or len(d.name) > 64
        ):
            problems.append(f"{d.name}/SKILL.md: name must be {d.name!r} (lower case, single hyphens, <= 64)")
        if not meta.get("description") or len(str(meta["description"])) > 1024:
            problems.append(f"{d.name}/SKILL.md: a description (at most 1024 characters) is needed")
    return problems


def run_module_tests(folder: Path, timeout: int = 600) -> tuple[bool, str]:
    """Check a module's skills and run its tests (pytest, in a separate process). Returns (passed, output)."""
    man = read_manifest(folder)
    problems = check_skills(folder)
    if problems:
        return False, "Skill files to fix:\n" + "\n".join(f"- {p}" for p in problems)
    tests = folder / (man.tests or "tests")
    if not tests.is_dir() or not any(tests.glob("test_*.py")):
        return False, f"module {man.name} has no tests ({man.tests}/test_*.py): every module needs at least one."
    env = {**os.environ, "RECAP_MODULE_UNDER_TEST": str(folder)}
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "-W",
        "ignore::DeprecationWarning",
        "--rootdir",
        str(folder),
        str(tests),
    ]
    try:
        r = subprocess.run(cmd, cwd=folder, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"the tests took longer than {timeout} s"
    return r.returncode == 0, (r.stdout + r.stderr)[-6000:]


def release(folder: Path, version: str, who: str | None = None) -> str:
    """Set the module's version, commit and tag it v<version> (after its tests pass)."""
    import re

    Version(version)
    ok, out = run_module_tests(folder)
    if not ok:
        raise RecapError(f"not released: the tests fail.\n{out}")
    man_path = folder / "recap-module.yaml"
    text = man_path.read_text(encoding="utf-8")
    man_path.write_text(re.sub(r"(?m)^version:.*$", f"version: {version}", text, count=1), encoding="utf-8")
    vcs.commit(folder, f"Version {version}", who)
    return vcs.tag(folder, version)


def publish(folder: Path, repo: str, private: bool = True) -> str:
    """Push a module (its commits and version tags) to GitHub owner/repo, creating the repository."""
    tok = github.token()
    if not tok:
        raise RecapError("no GitHub token: `recap modules github-login` (or set GITHUB_TOKEN, or `gh auth login`)")
    man = read_manifest(folder)
    if vcs.dirty(folder):
        raise RecapError(f"{man.name} has uncommitted changes: release a version first")
    tags = vcs.tags(folder)
    if not tags:
        raise RecapError(f"{man.name} has no released version yet: `recap modules release {man.name} 1.0.0`")
    github.ensure_repo(repo, tok, man.description or man.title, private)
    from dulwich.repo import Repo

    with Repo(str(folder)) as r:
        branch = r.refs.follow(b"HEAD")[0][-1].decode()
    vcs.push(folder, github.url(repo), tok, [branch] + [f"refs/tags/{t}" for t in tags])
    return f"https://github.com/{repo}"


def image_context(ws, sha: str, params=None, method: str | None = None, source: str = "auto"):
    """An ImageContext for one of a workspace's images: its channels, settings, and a mask with the
    table that belongs to it. source "auto": the image's corrected mask if it has one (its table
    measured by recap, the ICP8 call from the person's marks or else recap's call), else the latest run of
    the counting method (default: the active one), whose mask and table were made together;
    "corrected" or "run" to choose."""
    from recap.corrected import mask_and_table
    from recap.io import load_channels
    from recap.modules.api import ImageContext

    path = ws.image_path(sha)
    try:
        cfg = ws.resolve(sha).cfg
    except (RecapError, ValueError):
        cfg = None
    channels = load_channels(path)
    labels, table, used, marks = mask_and_table(ws, sha, channels, cfg, method, source)
    return ImageContext(
        name=path.name,
        pixel_size=ws.image(sha)["image"].get("pixel_size"),
        channels=channels,
        cfg=cfg,
        labels=labels,
        table=table,
        path=path,
        sha256=sha,
        params=params,
        source=used,
        vrc_marks=marks,
    )


def _plain(v: Any) -> Any:
    return v.item() if hasattr(v, "item") else v


def preview(ws, sha: str, method: str, values: dict | None = None):
    """A module method's preview of one image (its @MODULE.preview, else its pipeline) with unsaved
    setting changes (values: {"modules.<module>.<option>": value}); for the Settings tab."""
    from recap import levels
    from recap.config import PipelineConfig
    from recap.io import load_channels

    m = ModuleManager(ws.root).method(method)
    if m.builtin:
        raise RecapError("recap's own method has its own preview (the Settings tab's guided steps)")
    cfg = ws.resolve(sha).cfg
    if values:
        d = cfg.model_dump(mode="json")
        for k, v in values.items():
            levels.set_path(d, k, v)
        cfg = PipelineConfig.model_validate(d)
    img = load_channels(ws.image_path(sha), cfg.input.exclude_regions)
    return m.counter(ws.root, preview=True)(cfg, img, ws.image_path(sha).name)


@dataclass
class Readiness:
    """Whether an analysis can run on one image: what is missing (people's words), what to do
    first (fix: "count", "settings" or "analysis:MODULE/NAME"), and warnings."""

    sha: str
    name: str
    missing: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fix: str | None = None

    @property
    def ready(self) -> bool:
        return not self.missing

    def message(self) -> str:
        return "; ".join(self.missing or self.warnings)


def _check_counted(ws, sha: str, row: dict | None, method: str, source: str, r: Readiness) -> None:
    from recap.modules.spec import DEFAULT_PIPELINE

    corrected = ws.corrected_mask(sha) if source in ("auto", "corrected") else None
    if corrected is not None and Path(corrected["path"]).is_file():
        return
    if source == "corrected":
        r.missing.append("it has no corrected mask")
        r.fix = r.fix or "correct"
        return
    what = "the counting" if method == DEFAULT_PIPELINE else f"the counting ({method})"
    state = (row or {}).get("state", "not run")
    if state == "ignored":
        r.missing.append("it is left out of this workspace (.recapignore)")
    elif state == "not run":
        r.missing.append(f"not counted yet: run {what} first")
        r.fix = r.fix or "count"
    elif state == "out of date":
        why = (row or {}).get("why") or "its settings changed since"
        r.warnings.append(f"its counts are out of date ({why}): run {what} again for current ones")
        r.fix = r.fix or "count"


def _check_channel(ws, sha: str, what: str, params, r: Readiness) -> None:
    if what.startswith("{"):
        what = str(getattr(params, what.strip("{}"), "") or "")
        if not what or what.isdigit():  # (a channel number: checked when the image is loaded)
            return
    try:
        cfg = ws.resolve(sha).cfg
    except (RecapError, ValueError):
        cfg = None
    if cfg is None:
        r.missing.append(f"no valid settings, so no {what} channel")
        r.fix = r.fix or "settings"
        return
    what = what.strip().lower()
    if cfg.input.stain_channels().get(what) is None:
        if what == "marker":
            r.missing.append(
                "no marker stain chosen: open the image, step 2 Channels > Change stains... (Marker mask from)"
            )
        else:
            r.missing.append(f"it has no {what} stain (its stains: {', '.join(cfg.input.stain_list())}): if a channel "
                             f"is {what}, name it in step 2 Channels > Change stains...")  # fmt: skip
        r.fix = r.fix or "settings"


def _check_saved(ws, sha: str, ref: str, method: str, r: Readiness) -> None:
    from recap.modules.spec import method_folder_name

    module, analysis = ref.split("/")
    base = ws.image_folder(sha) / "modules" / module
    if any((base / used / f"{analysis}.json").is_file() for used in ("corrected", method_folder_name(method))):
        return
    r.missing.append(f"{module} / {analysis} has not been run on it: run that first")
    r.fix = r.fix or f"analysis:{ref}"
