"""The steps of an image's masks, as components.

A step makes one mask (or one set of calls) of an image; a person accepts it before anything is
counted from it. recap's own steps are the nuclei, the ICP8+ calls, the VRCs and the marker mask.
A module adds a step by declaring it:

    @MODULE.step(title="Nucleoli", after="nuclei", needs=("nuclei",))
    def nucleoli(ctx):                      # ctx: recap.modules.api.ImageContext
        return mask                         # a 2-D array the size of the image; what is not 0 is in it

    after / before: the step it comes after or before (any step's name, recap's or another
    module's: "nuclei", "icp8", "vrc", "marker", "<module>-<step>"). Neither: after the last step.
    needs: the steps that must be accepted before this one opens (default: the nuclei).
    ctx.labels are the image's nuclei as they are being worked on; ctx.masks holds the masks of the
    other steps by name ("vrc", "marker", and module steps already made).

Every step, recap's or a module's, has the same interface: a name, a title, where it stands in the
order, what it needs, how it is made from settings (make), and the mask it leaves (for a module's
step: one file, <image's folder>/steps/<name>.tif). The app's Masks tab and the agent's loop
(recap.agentwork) both walk the same list: steps.for_image(ws, sha).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from recap import safewrite
from recap.errors import RecapError

log = logging.getLogger(__name__)
FOLDER = "steps"  # in an image's folder for the method: a module step's mask, <name>.tif


@dataclass(frozen=True)
class Step:
    """One step of an image's masks."""

    name: str  # "nuclei", "icp8", "vrc", "marker"; a module's: "<module>-<function>"
    title: str  # for people: "Nuclei", "Nucleoli"
    module: str | None = None  # the module it comes from (None: recap's own)
    after: str | None = None
    before: str | None = None
    needs: tuple[str, ...] = ()
    description: str = ""
    make: Callable[[Any], Any] | None = None  # a module's step: fn(ctx) -> mask
    owner: Any = None  # the module's Module object (its settings model: owner.options_model)

    @property
    def own(self) -> bool:
        """One of recap's own steps (its mask is part of the image's corrected masks)."""
        return self.module is None


BUILT_IN = (
    Step("nuclei", "Nuclei", description="One outline per nucleus."),
    Step("icp8", "ICP8+", needs=("nuclei",), description="Which nuclei are ICP8+ (infected)."),
    Step("vrc", "VRC", needs=("nuclei",), description="Replication compartments inside nuclei."),
    Step("marker", "Marker", needs=("nuclei",), description="The marker stain's mask (with a marker channel)."),
)
NAMES = tuple(s.name for s in BUILT_IN)


def ordered(steps: list[Step]) -> list[Step]:
    """recap's steps in their order, then each module step put where it says: after / before the step
    it names (one that is not there: at the end). Steps that ask for the same place keep the order
    they were given in."""
    out = [s for s in steps if s.own]
    for s in (s for s in steps if not s.own):
        names = [o.name for o in out]
        if s.before in names:
            out.insert(names.index(s.before), s)
        elif s.after in names:
            k = names.index(s.after) + 1
            anchor_own = out[k - 1].own
            while k < len(out) and not out[k].own and (anchor_own or out[k].after == s.after):
                k += 1  # (after the module steps already placed there)
            out.insert(k, s)
        else:
            out.append(s)
    return out


# ---- an image's own versions of the modules ---------------------------------------------------------
# An image is pinned to the version of a module its work started with ("first") and to the one it uses
# now ("now", the same until this image itself moves on: use_current). What other images or the
# workspace do to the module never changes an image's pin, so a person's accepted masks stay what they
# were made with. New images start from the workspace's current version.
PINS = "module_pins.json"  # in the image's folder


DEFAULTS = "module-defaults.json"  # in recap-data/: versions new images start from, where not the newest


def _root(ws) -> Path:
    """A workspace's folder, given the workspace or the folder (a Path has a .root of its own: "/")."""
    return Path(ws) if isinstance(ws, str | Path) else Path(ws.root)


def current(ws, module: str) -> dict | None:
    """The newest version of a module in the workspace: {"version", "hash", "commit", "source"}, or
    None if it has none."""
    from recap.modules.manager import ModuleManager

    lock = ModuleManager(_root(ws)).lock_file()
    locked = lock.modules.get(module) if lock is not None else None
    if locked is None:
        return None
    return {"version": locked.version, "hash": locked.hash, "commit": locked.commit, "source": locked.source}


def _defaults(ws) -> dict:
    import json

    from recap.workspace import DATA_DIR

    try:
        d = json.loads((_root(ws) / DATA_DIR / DEFAULTS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _save_defaults(ws, d: dict) -> None:
    import json

    from recap.workspace import DATA_DIR

    f = _root(ws) / DATA_DIR / DEFAULTS
    f.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(f, json.dumps(d, indent=1))


def default(ws, module: str) -> dict | None:
    """The version of a module an image starts with: the workspace's default. It is the newest
    version unless a newer one was made since and not promoted (an assistant changed the module for
    one image: that version is a variant until a person makes it the default)."""
    held = _defaults(ws).get(module)
    cur = current(ws, module)
    if held and cur and held.get("hash") != cur["hash"]:
        return held
    return cur


def hold_default(ws, module: str, previous: dict | None) -> None:
    """A newer version of a module was made that is not the default yet: new images go on starting
    with `previous` (the version that was the default) until promote()."""
    d = _defaults(ws)
    if previous and module not in d:
        d[module] = {k: previous.get(k) for k in ("version", "hash", "commit", "source")}
        _save_defaults(ws, d)


def promote(ws, module: str) -> str:
    """Make the newest version of a module the default: what images not started yet begin with.
    Images already started keep their own version. Returns the version."""
    cur = current(ws, module)
    if cur is None:
        raise RecapError(f"the workspace has no module {module}")
    d = _defaults(ws)
    if d.pop(module, None) is not None:
        _save_defaults(ws, d)
    return cur["version"]


def pins(ws, sha: str) -> dict[str, dict]:
    """{module: {"first": {version, hash, commit, at}, "now": {...}}} of one image ({}: none yet)."""
    import json

    try:
        d = json.loads((ws.image_folder(sha) / PINS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _save_pins(ws, sha: str, d: dict) -> None:
    import json

    f = ws.image_folder(sha) / PINS
    f.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(f, json.dumps(d, indent=1))


def pin(ws, sha: str, module: str) -> dict | None:
    """The image's pin of a module, made now from the workspace's current version if it has none."""
    from recap.workspace import now

    d = pins(ws, sha)
    if module not in d:
        cur = default(ws, module)
        if cur is None or cur.get("source") == "built in":  # (recap's own modules come with recap's version)
            return None
        cur = {k: cur.get(k) for k in ("version", "hash", "commit")}
        d[module] = {"first": {**cur, "at": now()}, "now": {**cur, "at": now()}}
        _save_pins(ws, sha, d)
    return d[module]


def use_current(ws, sha: str, module: str) -> dict:
    """This image moves on to the workspace's current version of a module (its "now"; "first" stays).
    Only something done for this image calls this. Returns the pin."""
    from recap.workspace import now

    cur = current(ws, module)
    if cur is None:
        raise RecapError(f"the workspace has no module {module}")
    cur = {k: cur.get(k) for k in ("version", "hash", "commit")}
    d = pins(ws, sha)
    entry = d.get(module) or {"first": {**cur, "at": now()}}
    entry["now"] = {**cur, "at": now()}
    d[module] = entry
    _save_pins(ws, sha, d)
    return entry


def versions(ws, sha: str) -> dict[str, dict]:
    """For people: {module: {"first", "now", "workspace"}} (version numbers) of the image's pinned modules."""
    out = {}
    for module, p in pins(ws, sha).items():
        cur = current(ws, module) or {}
        out[module] = {"first": p["first"]["version"], "now": p["now"]["version"],
                       "default": (default(ws, module) or {}).get("version"), "newest": cur.get("version")}  # fmt: skip
    return out


def _at_version(ws, module: str, want: dict, folder: Path):
    """A module as it was at a pinned version (its files written once into recap-data/module-versions/)."""
    from recap.modules import vcs
    from recap.modules.loader import load
    from recap.workspace import DATA_DIR

    if not want.get("commit") or not vcs.is_repo(folder):
        raise RecapError(f"version {want.get('version')} of {module} cannot be restored (the module has no history)")
    dest = _root(ws) / DATA_DIR / "module-versions" / module / str(want["commit"])[:16]
    if not (dest / "recap-module.yaml").is_file():
        vcs.export(folder, want["commit"], dest)
    return load(dest, want["hash"])


def loaded_for(ws, sha: str | None = None) -> dict:
    """The workspace's modules, each at the version this image uses: the one it is pinned to, else
    the workspace's default (an image not started, or no image). {name: LoadedModule}. Everything a
    module provides for an image (its steps, its counting method, its analyses) is taken from here."""
    from recap.modules.manager import ModuleManager

    mm = ModuleManager(_root(ws))
    resolved = {r.name: r for r in mm.sync()}
    loaded = mm.load_all()
    mine = pins(ws, sha) if sha else {}
    for name in list(loaded):
        want = (mine.get(name) or {}).get("now") or _defaults(ws).get(name)
        if want and want.get("hash") != resolved[name].locked.hash:
            try:  # (the module has moved on: this image keeps its version; a new image starts with the default)
                loaded[name] = _at_version(ws, name, want, resolved[name].folder)
            except (RecapError, OSError, ValueError, KeyError) as e:
                log.warning("Version %s of %s could not be loaded (%s); the newest one is used", want.get("version"),
                            name, e)  # fmt: skip
    return loaded


def module_steps(ws, sha: str | None = None) -> list[Step]:
    """The steps the workspace's modules declare; for an image (sha), each module at the version the
    image uses (loaded_for). A module that does not load is skipped, and said."""
    out: list[Step] = []
    try:
        loaded = loaded_for(ws, sha)
    except (RecapError, OSError, ValueError) as e:
        log.warning("The modules' steps could not be read: %s", e)
        return out
    for name, mod in loaded.items():
        module = getattr(mod, "module", None)
        for fn_name, place in (getattr(module, "step_places", None) or {}).items():
            fn = module.functions[fn_name]
            out.append(
                Step(
                    f"{name}-{fn_name}".replace("_", "-"),
                    place["title"],
                    name,
                    place.get("after"),
                    place.get("before"),
                    tuple(place.get("needs") or ("nuclei",)),
                    fn.description,
                    fn.fn,
                    module,
                )
            )
    return out


def for_image(ws, sha: str) -> list[Step]:
    """The steps of one image, in order: recap's (the marker only with a marker channel) and the
    modules'."""
    try:
        marker = ws.resolve(sha).cfg.input.neuron_channel is not None
    except (RecapError, ValueError):
        marker = False
    own = [s for s in BUILT_IN if s.name != "marker" or marker]
    return ordered([*own, *module_steps(ws, sha)])


def labels(steps: list[Step]) -> dict[str, str]:
    """{name: "A Nuclei", "B ICP8+", ...}: each step's letter (its place in the order) and title."""
    return {s.name: f"{chr(ord('A') + k)} {s.title}" if k < 26 else s.title for k, s in enumerate(steps)}


def states(steps: list[Step], accepted, ran: bool, approved_all: bool = False) -> dict[str, str]:
    """{name: "done" | "todo" | "locked"}: a step is open once the steps it needs are accepted (the
    first one: once the image was run)."""
    accepted = accepted or {}
    out: dict[str, str] = {}
    for k, s in enumerate(steps):
        if not ran:
            out[s.name] = "locked"
        elif approved_all or s.name in accepted:
            out[s.name] = "done"
        elif k == 0 or all(n in accepted for n in s.needs):
            out[s.name] = "todo"
        else:
            out[s.name] = "locked"
    return out


def find(ws, sha: str, name: str) -> Step:
    for s in for_image(ws, sha):
        if s.name == name:
            return s
    raise RecapError(f"this image has no step {name!r}")


def options(step: Step, ws, sha: str) -> dict[str, dict]:
    """The settings of a module step's module, for a form: {name: {"value", "default", "type",
    "description"}} with this image's values ({} if the module has none)."""
    model = getattr(step.owner, "options_model", None)
    if model is None:
        return {}
    from recap.modules.manager import module_settings

    try:
        now = step.owner.options(module_settings(ws.resolve(sha).cfg, step.module)).model_dump()
    except (RecapError, ValueError):
        now = {}
    out = {}
    for name, f in model.model_fields.items():
        kind = f.annotation if f.annotation in (bool, int, float, str) else None
        out[name] = {"value": now.get(name, f.default), "default": f.default,
                     "type": getattr(kind, "__name__", "text"), "description": f.description or ""}  # fmt: skip
    return out


def set_options(ws, sha: str, step: Step, values: dict[str, Any], by: str | None = None) -> None:
    """Make values of a step's module settings this image's own (modules.<module>.<option>)."""
    if values:
        ws.update_level("image", sha, {f"modules.{step.module}.{k}": v for k, v in values.items()},
                        reason=f"settings of the step {step.title}", by=by)  # fmt: skip


# ---- a module step's mask ------------------------------------------------------------------------------
def mask_file(ws, sha: str, name: str) -> Path:
    return ws.method_folder(sha) / FOLDER / f"{name}.tif"


def load_mask(ws, sha: str, name: str) -> np.ndarray | None:
    """A module step's mask as it is saved (labels: 0 is outside), or None if it was not made yet."""
    import tifffile

    f = mask_file(ws, sha, name)
    return np.asarray(tifffile.imread(f)).astype(np.int32) if f.is_file() else None


def made_with(ws, sha: str, name: str) -> dict:
    """What made a module step's mask: {"module", "version", "hash", "made", "edited_by_hand"} ({}: unknown)."""
    import json

    try:
        return json.loads(mask_file(ws, sha, name).with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_mask(ws, sha: str, name: str, mask, made: bool = False) -> Path:
    """Save a module step's mask. made: by the module's function (its version is recorded beside it);
    else a correction by hand or by an assistant (noted on that record)."""
    import json

    import tifffile

    from recap.workspace import now

    f = mask_file(ws, sha, name)
    f.parent.mkdir(parents=True, exist_ok=True)
    record = made_with(ws, sha, name)
    if made:
        step = find(ws, sha, name)
        p = (pin(ws, sha, step.module) or {}).get("now") or {}
        record = {"module": step.module, "version": p.get("version"), "hash": p.get("hash"), "made": now(),
                  "edited_by_hand": False}  # fmt: skip
    elif record:
        record["edited_by_hand"] = True
    if record:
        safewrite.write_text(f.with_suffix(".json"), json.dumps(record, indent=1))
    a = np.asarray(mask)
    tifffile.imwrite(f, (a > 0).astype(np.uint16) if a.dtype == bool else a.astype(np.uint16))
    return f


def make(ws, sha: str, name: str, nuclei=None, masks: dict | None = None) -> np.ndarray:
    """Make a module step's mask with the module's function and save it. nuclei / masks: the image's
    nuclei and other masks as they are being worked on (default: as saved)."""
    from recap.modules.manager import image_context

    step = find(ws, sha, name)
    if step.own or step.make is None:
        raise RecapError(f"{step.title} is one of recap's own steps: it is made from its settings")
    pin(ws, sha, step.module)  # (from now this image keeps this version of the module)
    ctx = image_context(ws, sha)
    if nuclei is not None:
        ctx.labels = np.asarray(nuclei)
    if step.owner is not None and getattr(step.owner, "options_model", None) is not None:
        from recap.modules.manager import module_settings

        try:  # the module's settings for this image (modules.<module>.<option>; defaults for the rest)
            ctx.options = step.owner.options(module_settings(ctx.cfg, step.module))
        except ValueError as e:
            raise RecapError(f"the settings of the module {step.module} are not valid: {e}") from e
    have = {s.name: load_mask(ws, sha, s.name) for s in for_image(ws, sha) if not s.own and s.name != name}
    ctx.masks = {**{k: v for k, v in have.items() if v is not None}, **(masks or {})}
    try:
        out = np.asarray(step.make(ctx))
    except RecapError:
        raise
    except Exception as e:  # noqa: BLE001 (a module's code: whatever goes wrong in it is said, not raised as a crash)
        raise RecapError(f"the step {step.title} of the module {step.module} failed: {type(e).__name__}: {e}") from e
    want = tuple(ctx.channels.shape[1:])
    if out.ndim != 2 or tuple(out.shape) != want:
        raise RecapError(f"the step {step.title} must return a 2-D mask the size of the image {want}, not {out.shape}")
    save_mask(ws, sha, name, out, made=True)
    return load_mask(ws, sha, name)
