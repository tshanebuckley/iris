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

import builtins
from typing import Any

from recap import safewrite
from recap.errors import RecapError

FILE = "plan.json"


def _mm(ws):
    from recap.modules.manager import ModuleManager

    return ModuleManager(ws.root)


def _key(module: str, analysis: str) -> str:
    return f"{module}/{analysis}"


def options(ws, sha: str) -> dict[str, Any]:
    """Everything that could be run on an image, with what is ticked (recap.graph): {"chosen": a
    person chose its stains, "stains": [...], "methods": [{"id", "kind": counting | marker | made_of,
    "title", "needs", "fits": it is offered now, "why": why not, "ticked"}], "analyses": [{"key":
    "module/analysis", "module", "analysis", "description", "needs": the analyses it builds on, "fits":
    the image has its stains, "why", "shown": a counting method was run and its module is in play,
    "state": ready | waiting | done (when shown), "ticked"}], "own": a plan was saved for it}."""
    from recap import graph

    mm = _mm(ws)
    g = graph.of(ws, sha)
    chosen = g.chosen
    wait = "choose the image's stains first"
    now = get(ws, sha) if chosen else {"methods": [], "analyses": [], "own": False}
    fits = mm.fits(ws, sha)["analyses"] if chosen else {}
    shown = {a["key"]: a for a in g.analyses()} if chosen else {}
    analyses = []
    for name, lm in sorted(g._in_play().items() if chosen else mm.load_all().items()):
        for aname, fn in lm.module.analyses.items():
            key = _key(name, aname)
            why = fits.get((name, aname)) if chosen else wait
            a = shown.get(key, {})
            analyses.append({"key": key, "module": name, "analysis": aname,
                             "description": getattr(fn, "description", "") or "",
                             "needs": [n.split(":", 1)[1] for n in fn.needs if n.startswith("analysis:")],
                             "fits": chosen and why is None, "why": why if why else a.get("why"),
                             "shown": key in shown, "state": a.get("state"),
                             "ticked": key in now["analyses"]})  # fmt: skip
    return {"chosen": chosen, "stains": g.named, "methods": g.methods(all_of_them=True), "analyses": analyses,
            "own": now["own"]}  # fmt: skip


def _stored(ws, sha: str) -> dict | None:
    d = safewrite.read_json(ws.image_folder(sha) / FILE)
    return d if isinstance(d, dict) else None


def _marker_of(ws, sha: str) -> str | None:
    """The image's marker as a method ("marker:vimentin"), from its settings: the one place it is kept."""
    try:
        inp = ws.resolve(sha).cfg.input
    except (RecapError, ValueError):
        return None
    if inp.neuron_channel is None:
        return None
    by_channel = {ch: s for s, ch in inp.stains.items()}
    return f"marker:{by_channel.get(inp.neuron_channel, 'marker')}"  # ("marker": a channel nobody named a stain for)


def get(ws, sha: str, _fits: dict | None = None) -> dict[str, Any]:
    """The image's plan: {"methods": [ids: counting methods, "marker:STAIN" (the image's marker
    mask, from its settings), methods made of others], "analyses": ["module/analysis"], "own": saved
    for this image (else the default: the workspace's counting method if it fits its stains)}."""
    d = _stored(ws, sha)
    marker = _marker_of(ws, sha)
    if d is not None:
        methods = [str(m) for m in d.get("methods") or [] if not str(m).startswith("marker:")]
        return {"methods": methods + ([marker] if marker else []),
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
    return {"methods": ([default] if ok else []) + ([marker] if marker else []), "analyses": [], "own": False}


def set(ws, sha: str, methods: list[str] | None = None, analyses: list[str] | None = None, by: str | None = None):  # noqa: A001
    """Choose what to run on an image (None: left as it is); each list replaces what was chosen.

    Dependencies are pulled (recap.graph): a method brings the methods it needs, an analysis the
    analyses it builds on; what needed something that is no longer chosen goes with it. A marker
    mask ("marker:STAIN", at most one) becomes the image's marker in its settings. A method made of
    others that comes with recap adds its module to the workspace. Refused, with the reason, for
    an image whose stains nobody chose, a name recap does not know, or something the image's
    stains do not allow. Returns the plan."""
    from recap.usersettings import default_counter_name

    name = ws.image(sha)["image"]["name"]
    if not ws.channels_chosen([sha]).get(sha):
        raise RecapError(f"{name}: choose its stains first (step 2, Channels; recap channels): what fits goes by them.")
    cur = get(ws, sha)
    file = ws.image_folder(sha) / FILE
    before = file.read_bytes() if file.is_file() else None
    try:
        out = _set(ws, sha, name, cur, methods, analyses, by)
        from recap import busy

        busy.note_change(ws, f"changed what is ticked for {name}", sha)  # (the app shows it: recap.busy)
        return out
    except RecapError:
        # A refused change leaves everything as it was: the plan's file (the methods are written
        # before the analyses are checked, since which analyses there are goes by them) and the
        # image's marker.
        if before is None:
            file.unlink(missing_ok=True)
        else:
            file.write_bytes(before)
        was = _marker_of(ws, sha)
        want = next((m for m in cur["methods"] if m.startswith("marker:")), None)
        if was != want:
            inp = ws.resolve(sha).cfg.input
            stains = {"dapi": inp.dapi_channel, "icp8": inp.vrc_channel, **inp.stains}
            ws.set_stains([sha], stains, want.split(":", 1)[1] if want else None, reason="change refused",
                          by=by or default_counter_name())  # fmt: skip
        raise


def _set(ws, sha: str, name: str, cur: dict, methods, analyses, by):
    """set(), once the image is known to have its stains (set() puts things back if this refuses)."""
    from recap import graph
    from recap.usersettings import default_counter_name
    from recap.workspace import now

    out = {"methods": list(cur["methods"]), "analyses": list(cur["analyses"])}
    g = graph.of(ws, sha)
    if methods is not None:
        picked = list(dict.fromkeys(str(w).strip() for w in methods))
        known = {n.id: n for n in g.nodes.values()}
        if unknown := [w for w in picked if w not in known]:
            raise RecapError(f"No method named {', '.join(unknown)}. There are: {', '.join(known) or 'none'}.")
        markers = [w for w in picked if w.startswith("marker:")]
        if len(markers) > 1:
            raise RecapError(f"{name}: one marker mask at a time ({', '.join(m.split(':', 1)[1] for m in markers)}).")
        keys = g.pull([f"method:{w}" for w in picked])  # (what they need comes with them)
        g.ticked = builtins.set(keys)
        for k in keys:
            why = g.why_not(g.nodes[k])
            if why is not None:
                raise RecapError(f"{name}: {g.nodes[k].id} does not fit ({why}).")
        marker = next((g.nodes[k].id.split(":", 1)[1] for k in keys if g.nodes[k].kind == "marker"), None)
        if marker != g.marker:
            from recap import busy

            # (the image's settings change: not while another process changes the image, or a person
            # has it open elsewhere with corrections that are not saved)
            busy.may_change(ws, sha)
            inp = ws.resolve(sha).cfg.input
            stains = {"dapi": inp.dapi_channel, "icp8": inp.vrc_channel, **inp.stains}
            with busy.hold(ws, [sha], "choosing its marker mask"):
                ws.set_stains([sha], stains, marker, reason="marker mask chosen" if marker else "no marker mask",
                              by=by or default_counter_name())  # fmt: skip
        mm = _mm(ws)
        for k in keys:
            if g.nodes[k].adds:  # (a module that comes with recap: the workspace has it from now on)
                mm.add(f"builtin:{g.nodes[k].adds}")
        out["methods"] = [g.nodes[k].id for k in keys]
        g = None  # (what is in play may have changed: read again for the analyses)
    if analyses is not None:
        picked = list(dict.fromkeys(str(w).strip() for w in analyses))
        folder = ws.image_folder(sha)
        folder.mkdir(parents=True, exist_ok=True)
        # (the methods first: which modules are in play goes by them)
        safewrite.write_json(folder / FILE, {**out, "by": by or default_counter_name(), "at": now()}, indent=1)
        known = {o["key"]: o for o in options(ws, sha)["analyses"]}
        if unknown := [w for w in picked if w not in known]:
            raise RecapError(f"No analysis (module/analysis) named {', '.join(unknown)}. There are: "
                             f"{', '.join(known) or 'none'}.")  # fmt: skip
        if unfit := [w for w in picked if not known[w]["fits"]]:
            raise RecapError(f"{name}: {unfit[0]} does not fit its stains ({known[unfit[0]]['why']}).")
        pulled: list[str] = []

        def add(key: str, seen: tuple = ()) -> None:
            if key in pulled or key in seen:
                return
            for need in known.get(key, {}).get("needs", []):
                add(need, (*seen, key))
            pulled.append(key)

        for w in picked:
            add(w)
        out["analyses"] = pulled
    else:  # (analyses of a module that is no longer in play go with it)
        in_play = {o["key"] for o in options(ws, sha)["analyses"]} if methods is not None else None
        if in_play is not None:
            (ws.image_folder(sha)).mkdir(parents=True, exist_ok=True)
            safewrite.write_json(
                ws.image_folder(sha) / FILE, {**out, "by": by or default_counter_name(), "at": now()}, indent=1
            )
            in_play = {o["key"] for o in options(ws, sha)["analyses"]}
            out["analyses"] = [a for a in out["analyses"] if a in in_play]
    folder = ws.image_folder(sha)
    folder.mkdir(parents=True, exist_ok=True)
    safewrite.write_json(folder / FILE, {**out, "by": by or default_counter_name(), "at": now()}, indent=1)
    return get(ws, sha)


def by_method(ws, shas: list[str]) -> dict[str, list[str]]:
    """{counting method: the images it is ticked for}, in the methods' own order."""
    out: dict[str, list[str]] = {}
    order = [m.id for m in _mm(ws).methods()]
    for sha in shas:
        for m in get(ws, sha)["methods"]:
            if m in order:  # (a marker mask and a method made of others are not runs of their own)
                out.setdefault(m, []).append(sha)
    return {m: out[m] for m in sorted(out, key=order.index)}


def run_analyses(ws, shas: list[str], only: list[str] | None = None) -> list[dict[str, Any]]:
    """Run every analysis ticked for these images (only: these of them). One that waits (the masks
    it needs are not accepted by a person, an analysis it builds on is not there) is not run, and
    says why: the same in the app, `recap run` and for an assistant. One entry per image and
    analysis: {"image", "analysis": "module/analysis", "numbers" | "skipped": why, "fix"}."""
    mm = _mm(ws)
    wanted: dict[str, list[str]] = {}
    for sha in shas:  # (in the order they build on each other: set() keeps what is needed first)
        for a in get(ws, sha)["analyses"]:
            if only is None or a in only:
                wanted.setdefault(a, []).append(sha)
    needs: dict[str, list[str]] = {}
    for sha in shas:
        try:
            needs.update({o["key"]: o.get("needs", []) for o in options(ws, sha)["analyses"] if o["key"] in wanted})
        except (RecapError, ValueError, KeyError):
            pass
    order: list[str] = []

    def first(key: str, seen: tuple = ()) -> None:  # (what an analysis builds on is run before it)
        if key in order or key in seen:
            return
        for need in needs.get(key, []):
            if need in wanted:
                first(need, (*seen, key))
        order.append(key)

    for key in wanted:
        first(key)
    from recap import graph

    if wanted:
        from recap import busy

        busy.note_change(ws, "is running analyses")
    out = []
    for key in order:
        mine = []
        for sha in wanted[key]:
            # An analysis whose masks no person accepted waits, here as in the app: said, not run.
            # (Looked at now, not before: one that builds on an analysis just run is ready by now.)
            try:
                a = next((x for x in graph.of(ws, sha).analyses() if x["key"] == key), None)
            except (RecapError, ValueError, KeyError):
                a = None
            if a is not None and a["state"] == "waiting":
                out.append({"analysis": key, "image": ws.image(sha)["image"]["name"], "skipped": a["why"],
                            "fix": "accept"})  # fmt: skip
            else:
                mine.append(sha)
        if not mine:
            continue
        module, analysis = key.split("/", 1)
        try:
            for r in mm.run_analysis(ws, module, analysis, mine):
                out.append({"analysis": key, **{k: r.get(k) for k in ("image", "numbers", "skipped", "fix") if k in r}})
        except (RecapError, ValueError, KeyError) as e:
            out += [{"analysis": key, "image": ws.image(s)["image"]["name"], "skipped": str(e)} for s in mine]
    if wanted:
        busy.note_change(ws, "ran analyses")  # (the app's Results list and graph follow: recap.busy)
    return out


def run(ws, shas: list[str], progress=None, cancel=None, analyses: bool = True) -> dict[str, Any]:
    """Do what is ticked for these images: each counting method on the images it is ticked for, then
    (with analyses) the ticked analyses (one that needs approved masks is skipped until they are,
    and says so). Returns {"methods": {method: status}, "analyses": run_analyses()}."""
    from recap.runner import run_workspace

    done: dict[str, str] = {}
    for method, mine in by_method(ws, shas).items():
        res = run_workspace(ws, [ws.image_path(s) for s in mine], progress, cancel, method=method)
        done[method] = res.status
        if res.status == "cancelled":
            return {"methods": done, "analyses": []}
    return {"methods": done, "analyses": run_analyses(ws, shas) if analyses else []}
