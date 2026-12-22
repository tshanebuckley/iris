"""What to run on an image: the counting methods and analyses a person ticked for it, among those
that fit its stains.

Once an image's stains are chosen (step 2, Channels; `recap channels`), recap knows which counting
methods and analyses fit it (ModuleManager.fits). A person ticks the ones wanted: in the app under
the channels, with `recap plan`, or an assistant with the tool set_plan. Run then does the ticked
ones. Nothing ticked yet: the workspace's own counting method, if it fits, and no analysis (as
before recap 7).

The plan is the image's own: plan.json in its folder, {"methods": [...], "analyses":
["module/analysis", ...], "by", "at"}.
"""

from __future__ import annotations

import json
from typing import Any

from recap.errors import RecapError

FILE = "plan.json"


def _mm(ws):
    from recap.modules.manager import ModuleManager

    return ModuleManager(ws.root)


def _key(module: str, analysis: str) -> str:
    return f"{module}/{analysis}"


def options(ws, sha: str) -> dict[str, Any]:
    """Everything that could be run on an image, with what is ticked: {"chosen": a person chose its
    stains, "stains": [...], "methods": [{"id", "title", "fits", "why", "ticked"}], "analyses":
    [{"key": "module/analysis", "module", "analysis", "description", "fits", "why", "ticked"}],
    "own": a plan was saved for it}."""
    mm = _mm(ws)
    chosen = bool(ws.channels_chosen([sha]).get(sha))
    fits = mm.fits(ws, sha) if chosen else {"stains": [], "methods": {}, "analyses": {}}
    wait = "choose the image's stains first"
    now = get(ws, sha, _fits=fits) if chosen else {"methods": [], "analyses": [], "own": False}
    methods = [
        {"id": m.id, "title": m.title, "fits": chosen and fits["methods"].get(m.id) is None,
         "why": fits["methods"].get(m.id) if chosen else wait, "ticked": m.id in now["methods"]}
        for m in mm.methods()
    ]  # fmt: skip
    analyses = []
    for name, lm in sorted(mm.load_all().items()):
        for aname, fn in lm.module.analyses.items():
            why = fits["analyses"].get((name, aname)) if chosen else wait
            analyses.append({"key": _key(name, aname), "module": name, "analysis": aname,
                             "description": getattr(fn, "description", "") or "", "fits": chosen and why is None,
                             "why": why, "ticked": _key(name, aname) in now["analyses"]})  # fmt: skip
    return {"chosen": chosen, "stains": fits["stains"], "methods": methods, "analyses": analyses, "own": now["own"]}


def _stored(ws, sha: str) -> dict | None:
    try:
        d = json.loads((ws.image_folder(sha) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def get(ws, sha: str, _fits: dict | None = None) -> dict[str, Any]:
    """The image's plan: {"methods": [ids], "analyses": ["module/analysis"], "own": saved for this
    image (else the default: the workspace's counting method if it fits its stains)}."""
    d = _stored(ws, sha)
    if d is not None:
        return {"methods": [str(m) for m in d.get("methods") or []],
                "analyses": [str(a) for a in d.get("analyses") or []], "own": True,
                "by": d.get("by"), "at": d.get("at")}  # fmt: skip
    if _fits is None and not ws.channels_chosen([sha]).get(sha):
        return {"methods": [], "analyses": [], "own": False}  # (its stains are not chosen: nothing can be run)
    mm = _mm(ws)
    default = mm.default_method()
    try:
        fits = _fits or mm.fits(ws, sha)
        ok = fits["methods"].get(default) is None
    except (RecapError, ValueError):
        ok = True
    return {"methods": [default] if ok else [], "analyses": [], "own": False}


def set(ws, sha: str, methods: list[str] | None = None, analyses: list[str] | None = None, by: str | None = None):  # noqa: A001
    """Tick what to run on an image (None: left as it is). Refused, with the reason, for an image
    whose stains nobody chose, a name recap does not know, or something that does not fit the
    image's stains. Returns the plan."""
    from recap.usersettings import default_counter_name
    from recap.workspace import now

    name = ws.image(sha)["image"]["name"]
    if not ws.channels_chosen([sha]).get(sha):
        raise RecapError(f"{name}: choose its stains first (step 2, Channels; recap channels): what fits goes by them.")
    opts = options(ws, sha)
    cur = get(ws, sha)
    out = {"methods": list(cur["methods"]), "analyses": list(cur["analyses"])}
    for kind, wanted, key in (("methods", methods, "id"), ("analyses", analyses, "key")):
        if wanted is None:
            continue
        known = {o[key]: o for o in opts[kind]}
        picked = list(dict.fromkeys(str(w).strip() for w in wanted))
        if unknown := [w for w in picked if w not in known]:
            what = "counting method" if kind == "methods" else "analysis (module/analysis)"
            raise RecapError(f"No {what} named {', '.join(unknown)}. There are: {', '.join(known) or 'none'}.")
        if unfit := [w for w in picked if not known[w]["fits"]]:
            raise RecapError(f"{name}: {unfit[0]} does not fit its stains ({known[unfit[0]]['why']}).")
        out[kind] = picked
    folder = ws.image_folder(sha)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / FILE).write_text(
        json.dumps({**out, "by": by or default_counter_name(), "at": now()}, indent=1), encoding="utf-8"
    )
    return get(ws, sha)


def by_method(ws, shas: list[str]) -> dict[str, list[str]]:
    """{counting method: the images it is ticked for}, in the methods' own order."""
    out: dict[str, list[str]] = {}
    for sha in shas:
        for m in get(ws, sha)["methods"]:
            out.setdefault(m, []).append(sha)
    order = [m.id for m in _mm(ws).methods()]
    return {m: out[m] for m in sorted(out, key=lambda m: order.index(m) if m in order else len(order))}


def run_analyses(ws, shas: list[str]) -> list[dict[str, Any]]:
    """Run every analysis ticked for these images. One entry per image and analysis: {"image",
    "analysis": "module/analysis", "numbers" | "skipped": why (e.g. not counted yet), "fix"}."""
    mm = _mm(ws)
    wanted: dict[str, list[str]] = {}
    for sha in shas:
        for a in get(ws, sha)["analyses"]:
            wanted.setdefault(a, []).append(sha)
    out = []
    for key, mine in wanted.items():
        module, analysis = key.split("/", 1)
        try:
            for r in mm.run_analysis(ws, module, analysis, mine):
                out.append({"analysis": key, **{k: r.get(k) for k in ("image", "numbers", "skipped", "fix") if k in r}})
        except (RecapError, ValueError, KeyError) as e:
            out += [{"analysis": key, "image": ws.image(s)["image"]["name"], "skipped": str(e)} for s in mine]
    return out


def run(ws, shas: list[str], progress=None, cancel=None) -> dict[str, Any]:
    """Do what is ticked for these images: each counting method on the images it is ticked for, then
    the ticked analyses (one that needs approved masks is skipped until they are, and says so).
    Returns {"methods": {method: status}, "analyses": run_analyses()}."""
    from recap.runner import run_workspace

    done: dict[str, str] = {}
    for method, mine in by_method(ws, shas).items():
        res = run_workspace(ws, [ws.image_path(s) for s in mine], progress, cancel, method=method)
        done[method] = res.status
        if res.status == "cancelled":
            return {"methods": done, "analyses": []}
    return {"methods": done, "analyses": run_analyses(ws, shas)}
