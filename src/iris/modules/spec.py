"""The files that say which modules exist and which a workspace uses.

iris-module.yaml (in each module):

    name: cell-area                 lower case, digits and dashes
    version: 1.2.0                  semantic version; a release is tagged v1.2.0 in its git repository
    title: Cell area
    description: Area of each nucleus and of the cell around it.
    api: 1                          the module API it is written for (iris.modules.api.API_VERSION)
    IRIS: ">=5.6"                  the IRIS versions it works with
    entry: module.py                the file that defines MODULE
    requires: {other-module: ">=1.0"}   modules it needs
    stains: [dapi, icp8]            stains an image must have for its counting methods
    needs: [method:hsv1-nuclei, marker]   a method made of others (iris.graph): offered for an image
                                    once these are chosen for it; its analyses belong to the image then
    python: [scikit-image]          Python packages it imports (checked, not installed: IRIS
                                    runs offline, so they must be in IRIS's environment)
    skills: skills                  folder of SKILL.md folders for the assistant
    tests: tests                    folder of pytest tests

iris-modules.yaml (in each workspace; you edit it, or IRIS does with `iris modules add`):

    pipeline: hsv1-nuclei           the active counting method: what the app shows and `iris run`
                                    uses unless told otherwise (a module, or module:pipeline when
                                    the module has several). Every method keeps its own results.
    modules:
      hsv1-nuclei: {builtin: true}                          comes with IRIS
      cell-area: {github: lab/iris-cell-area, version: ">=1.2,<2"}   GitHub releases (tags v1.2.0, ...)
      other: {git: https://git.example.org/x.git, version: "1.*"}     any git repository
      mine: {path: modules/mine}                            a folder in the workspace (yours, or the assistant's)
      shared: {archive: modules/archives/shared-1.0.0.irismod}       a file someone gave you

iris-modules.lock (written by IRIS; keep it with the workspace's settings): the exact
version, commit and content hash of every module, so an experiment reruns with exactly the same
code on any computer, offline too (`iris modules sync`).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from iris import yamlio
from iris.errors import IrisError

MANIFEST = "iris-module.yaml"
OLD_MANIFEST = "recap-module.yaml"  # (what the file was called before IRIS 7: still read)


def manifest_file(folder: Path) -> Path:
    """A module's manifest: iris-module.yaml, or recap-module.yaml in a module written before the
    rename (read as it is: renaming it would change the module's pinned contents)."""
    new, old = Path(folder) / MANIFEST, Path(folder) / OLD_MANIFEST
    return old if old.is_file() and not new.is_file() else new


SPEC = "iris-modules.yaml"
LOCK = "iris-modules.lock"
LOCK_VERSION = 1
DEFAULT_PIPELINE = "hsv1-nuclei"
STANDARD = ("quantify",)
# Built-in modules every workspace has, IRIS's standard library of analyses (spots,
# colocalization, localization): added to a workspace's modules when they are read, so workspaces
# made before a module joined the list get it too. They cannot be removed.


def method_module(method: str) -> str:
    """The module of a counting method ("module" or "module:pipeline")."""
    return method.split(":", 1)[0]


def method_folder_name(method: str) -> str:
    """A method as a folder name (no ':' on Windows)."""
    return method.replace(":", "+")


NAME_RE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")


def check_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise ValueError(f"module names are lower case letters, digits and dashes (like cell-area), not {name!r}")
    return name


def check_specifier(s: str) -> str:
    try:
        SpecifierSet(s)
    except InvalidSpecifier as e:
        raise ValueError(f"not a version range: {s!r} (examples: '>=1.2', '>=1,<2', '==1.0.3')") from e
    return s


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    version: str
    title: str = ""
    description: str = ""
    api: int = Field(1, ge=1)  # the module API it is written for (1 when missing: written for IRIS 5.6)
    # (a module written before the rename says `recap: ">=5.6"`: read as the same thing)
    iris: str = Field(">=5.6", validation_alias=AliasChoices("iris", "recap"))
    entry: str = "module.py"
    requires: dict[str, str] = Field(default_factory=dict)
    # the stains an image must have for the module's counting methods (its pipelines), e.g. [dapi, icp8];
    # analyses say theirs with needs=["channel:NAME"] (iris.modules.api)
    stains: list[str] = Field(default_factory=list)
    # what must be chosen for an image before this module is offered for it as a method made of
    # others (iris.graph): "method:NAME" (a counting method), "marker" (any marker mask). Empty: the
    # module is not such a method (its analyses are always in play).
    needs: list[str] = Field(default_factory=list)
    python: list[str] = Field(default_factory=list)
    skills: str | None = "skills"
    tests: str | None = "tests"
    authors: list[str] = Field(default_factory=list)
    license: str | None = None

    _name = field_validator("name")(lambda cls, v: check_name(v))
    _iris = field_validator("iris")(lambda cls, v: check_specifier(v))

    @field_validator("needs")
    @classmethod
    def _needs(cls, v: list[str]) -> list[str]:
        for need in v:
            if need != "marker" and not re.fullmatch(r"method:[a-z0-9][a-z0-9:-]*", need):
                raise ValueError(f"needs: {need!r} is not method:NAME or marker")
        return v

    @field_validator("version")
    @classmethod
    def _version(cls, v: str) -> str:
        try:
            Version(v)
        except InvalidVersion as e:
            raise ValueError(f"not a version: {v!r} (use 1.0.0)") from e
        return v

    @field_validator("requires")
    @classmethod
    def _requires(cls, v: dict[str, str]) -> dict[str, str]:
        for k, s in v.items():
            check_name(k)
            check_specifier(s or "")
        return v


def read_manifest(folder: Path) -> Manifest:
    path = manifest_file(folder)
    if not path.is_file():
        raise IrisError(f"{folder} is not an IRIS module: no {MANIFEST}")
    try:
        return Manifest.model_validate(yamlio.load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValueError) as e:
        raise IrisError(f"{path}: {e}") from e


class Source(BaseModel):
    """Where a workspace gets a module from: exactly one of builtin, path, archive, github, git."""

    model_config = ConfigDict(extra="forbid")
    builtin: bool = False
    path: str | None = None
    archive: str | None = None
    github: str | None = None  # owner/repo
    git: str | None = None  # any git URL
    version: str = ""  # a version range, for github/git (and checked for the others)

    _version = field_validator("version")(lambda cls, v: check_specifier(v))

    @model_validator(mode="after")
    def _one(self) -> Source:
        given = [k for k in ("builtin", "path", "archive", "github", "git") if getattr(self, k)]
        if len(given) != 1:
            raise ValueError("give exactly one of builtin, path, archive, github or git")
        if self.github and not re.match(r"^[\w.-]+/[\w.-]+$", self.github):
            raise ValueError(f"github: OWNER/REPO, not {self.github!r}")
        return self

    @property
    def kind(self) -> str:
        return next(k for k in ("builtin", "path", "archive", "github", "git") if getattr(self, k))

    def label(self) -> str:
        k = self.kind
        return "built in" if k == "builtin" else f"{k}: {getattr(self, k)}"


class WorkspaceModules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pipeline: str = DEFAULT_PIPELINE
    modules: dict[str, Source] = Field(default_factory=lambda: {DEFAULT_PIPELINE: Source(builtin=True)})

    @model_validator(mode="after")
    def _standard_modules(self) -> WorkspaceModules:
        for name in STANDARD:
            self.modules.setdefault(name, Source(builtin=True))
        return self

    @model_validator(mode="after")
    def _pipeline_listed(self) -> WorkspaceModules:
        for k in self.modules:
            check_name(k)
        if method_module(self.pipeline) not in self.modules:
            raise ValueError(f"pipeline: {self.pipeline} is not a method of the modules listed")
        return self


class Locked(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str
    source: str  # Source.label()
    hash: str  # sha256 of the module's files (store.tree_hash)
    commit: str | None = None  # git commit (github/git, and path modules in a git repository)
    requires: dict[str, str] = Field(default_factory=dict)
    # the exact modules it needs, pinned when it was locked: {name: "version sha256:hash"}, all the
    # way down (a module that needs one that needs another pins both)
    pins: dict[str, str] = Field(default_factory=dict)

    def pin(self) -> str:
        return f"{self.version} {self.hash}"


class Lock(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lock_version: int = LOCK_VERSION
    iris: str = Field("", validation_alias=AliasChoices("iris", "recap"))  # ("recap": a lock written before the rename)
    pipeline: str = DEFAULT_PIPELINE
    modules: dict[str, Locked] = Field(default_factory=dict)


SPEC_HEADER = """\
# Modules this workspace uses (IRIS 5.6+). iris-modules.lock pins their exact versions:
# change this file, then `iris modules lock` (or the Modules window). See docs/modules.md.
"""
LOCK_HEADER = "# Written by IRIS: the exact modules this workspace uses. Do not edit; keep it with the workspace.\n"


def read_spec(root: Path) -> WorkspaceModules:
    path = Path(root) / SPEC
    if not path.is_file():
        return WorkspaceModules()
    try:
        return WorkspaceModules.model_validate(yamlio.load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValueError) as e:
        raise IrisError(f"{path}: {e}") from e


def _dump(d: dict[str, Any]) -> str:
    return yaml.safe_dump(d, sort_keys=False, default_flow_style=False, allow_unicode=True)


def write_spec(root: Path, spec: WorkspaceModules) -> Path:
    path = Path(root) / SPEC
    mods = {k: {f: v for f, v in s.model_dump().items() if v not in (None, False, "")} for k, s in spec.modules.items()}
    from iris import safewrite

    # (in one step: the app, the assistant's connection and a terminal read it while one writes it)
    safewrite.write_text(path, SPEC_HEADER + _dump({"pipeline": spec.pipeline, "modules": mods}))
    return path


def read_lock(root: Path) -> Lock | None:
    path = Path(root) / LOCK
    if not path.is_file():
        return None
    try:
        lock = Lock.model_validate(yamlio.load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValueError) as e:
        raise IrisError(f"{path} is damaged ({e}): run `iris modules lock` to write it again") from e
    if lock.lock_version > LOCK_VERSION:
        raise IrisError(f"{path} was written by a newer IRIS (lock version {lock.lock_version}): update IRIS")
    return lock


def write_lock(root: Path, lock: Lock) -> Path:
    path = Path(root) / LOCK
    from iris import safewrite

    safewrite.write_text(path, LOCK_HEADER + _dump(lock.model_dump(exclude_none=True)))
    return path


def satisfies(version: str, spec: str) -> bool:
    return not spec or Version(version) in SpecifierSet(spec, prereleases=True)
