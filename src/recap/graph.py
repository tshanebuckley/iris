"""What can be done with an image, as a dependency graph: its stains, the methods that work on
them, and the analyses of what the methods made.

    stains  ->  methods  ->  analyses
                 |  ^          |  ^
                 +--+          +--+        (a method can need methods; an analysis can need analyses)

Each thing (a node) says what it needs. What a person can choose follows from what is there:

- a **counting method** is offered when the image has its stains (hsv1-nuclei: dapi and icp8);
- a **marker mask** is offered for every other stain of the image (vimentin: "vimentin mask"); at
  most one is chosen (it is the image's marker);
- a **method made of others** is offered once everything it needs is chosen. A module says so in
  its recap-module.yaml (`needs: [method:hsv1-nuclei, marker]`): with hsv1-nuclei and a marker mask
  chosen, npc-neurons ("NPCs and neurons by ICP8 status") appears; choosing it adds that module to
  the workspace if it is one that comes with recap;
- an **analysis** is shown once a counting method chosen for the image has been run and its
  module is in play (a standard module, or one whose method is chosen) and the image has its
  stains. It can be run when what it needs is there: the masks accepted, the analyses it builds on.

Dependencies are pulled, never pushed: choosing something chooses what it needs (pull()); taking
something away takes away what needed it (dependents()). Nothing is chosen because something else was.

    of(ws, sha)                  the image's graph (Graph)
    Graph.methods()              the methods offered now, each {"key", "id", "title", "needs", "ticked", "kind"}
    Graph.analyses()             the analyses shown now, each {"key", "title", "needs", "ticked",
                                 "state": "ready" | "waiting" | "done", "why", "saved"}
    Graph.pull(keys) / Graph.dependents(key)

The image's plan (recap.plan) stores what is chosen; this module only says what can be.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from recap.errors import RecapError

MARKER = "marker"  # in a module's needs: any marker mask; as a method id: "marker:<stain>"


@dataclass
class Node:
    key: str  # "method:hsv1-nuclei", "method:marker:vimentin", "method:npc-neurons", "analysis:quantify/spots"
    kind: str  # counting | marker | made_of | analysis
    title: str
    description: str = ""
    needs: tuple[str, ...] = ()  # keys of other nodes; "stain:NAME"; "marker" (any marker mask)
    module: str | None = None
    adds: str | None = None  # a module that comes with recap, added to the workspace when this is chosen
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        """The name it is ticked under in the image's plan."""
        return self.key.split(":", 1)[1]


def _manifest_nodes(mm) -> list[Node]:
    """Methods made of others: every module (the workspace's, and those that come with recap) whose
    recap-module.yaml has `needs`."""
    from recap.modules.loader import builtin_folder, builtin_names
    from recap.modules.spec import read_manifest

    have = set(mm.spec().modules)
    found = {}
    for name in builtin_names():
        folder = builtin_folder(name)
        if folder is None:
            continue
        try:
            man = read_manifest(folder)
        except (RecapError, ValueError, OSError):
            continue
        if man.needs:
            found[name] = Node(f"method:{name}", "made_of", man.title or name, " ".join(man.description.split()),
                               tuple(man.needs), name, None if name in have else name)  # fmt: skip
    for name, lm in mm.load_all().items():
        if lm.manifest.needs:
            found[name] = Node(f"method:{name}", "made_of", lm.manifest.title or name,
                               " ".join(lm.manifest.description.split()), tuple(lm.manifest.needs), name)  # fmt: skip
    return list(found.values())


class Graph:
    """One image's graph, with what is chosen for it (see the module's text)."""

    def __init__(self, ws, sha: str, ticked_methods: list[str], ticked_analyses: list[str]):
        from recap.modules.manager import ModuleManager

        self.ws, self.sha = ws, sha
        self.mm = ModuleManager(ws.root)
        self.chosen = bool(ws.channels_chosen([sha]).get(sha))
        try:
            self.inp = ws.resolve(sha).cfg.input if self.chosen else None
        except (RecapError, ValueError):
            self.inp = None
        n = ws.image(sha)["image"].get("channels") or 0
        chans = self.inp.stain_channels() if self.inp is not None else {}
        self.stains = {s for s, ch in chans.items() if not n or ch < n}
        self.named = [s for s in (self.inp.stain_list() if self.inp is not None else []) if s in self.stains]
        fixed = set(ws.FIXED_STAINS)
        self.marker = None  # the stain the image's marker mask is made from
        if self.inp is not None and self.inp.neuron_channel is not None:
            by_channel = {ch: s for s, ch in self.inp.stains.items()}
            self.marker = by_channel.get(self.inp.neuron_channel, MARKER)
        self.nodes: dict[str, Node] = {}
        self.counting = self.mm.methods()
        for m in self.counting:
            self.nodes[f"method:{m.id}"] = Node(f"method:{m.id}", "counting", m.title,
                                                needs=tuple(f"stain:{s}" for s in m.stains))  # fmt: skip
        for s in [x for x in self.named if x not in fixed]:
            self.nodes[f"method:{MARKER}:{s}"] = Node(
                f"method:{MARKER}:{s}",
                "marker",
                f"{s} mask",
                f"The mask of where {s} is positive (step D of Masks); nuclei that lie in it are {s}-positive.",
                (f"stain:{s}",),
            )
        if self.marker == MARKER:  # (a marker channel nobody named a stain for: images counted before 7.0)
            self.nodes[f"method:{MARKER}:{MARKER}"] = Node(
                f"method:{MARKER}:{MARKER}", "marker", "marker mask",
                "The mask of the image's marker channel (step D of Masks).",
            )  # fmt: skip
        for node in _manifest_nodes(self.mm):
            self.nodes[node.key] = node
        self.ticked = {f"method:{m}" for m in ticked_methods}
        self.ticked = {k for k in self.ticked if not k.startswith(f"method:{MARKER}:")}  # (the marker: by the settings)
        if self.marker is not None and f"method:{MARKER}:{self.marker}" in self.nodes:
            self.ticked.add(f"method:{MARKER}:{self.marker}")
        self.ticked_analyses = list(ticked_analyses)
        self._ran: bool | None = None

    # ---- methods ---------------------------------------------------------------------------------------
    def _met(self, need: str, among: set[str]) -> bool:
        """Whether one need of a method is met by what is chosen (`among`: keys) and the image's stains."""
        if need.startswith("stain:"):
            return need.split(":", 1)[1] in self.stains
        if need == MARKER:
            return any(k.startswith(f"method:{MARKER}:") for k in among)
        return need in among

    def why_not(self, node: Node) -> str | None:
        """Why a method is not offered now (None: it is), in the person's words."""
        if not self.chosen:
            return "choose the image's stains first"
        lacking = [n for n in node.needs if not self._met(n, self.ticked)]
        if not lacking:
            return None
        stains = [n.split(":", 1)[1] for n in lacking if n.startswith("stain:")]
        if stains:
            return (f"needs {', '.join(stains)}; this image has {', '.join(self.named) or 'no known stains'} "
                    "(an image's stains are chosen in step 2, Channels)")  # fmt: skip
        words = ["a marker mask" if n == MARKER else self.nodes[n].title if n in self.nodes else n for n in lacking]
        return f"needs {' and '.join(words)} chosen first"

    def methods(self, all_of_them: bool = False) -> list[dict]:
        """The methods offered now (with all_of_them: every method, with why one is not offered), in
        the order they build on each other: counting methods, marker masks, methods made of others."""
        order = {"counting": 0, "marker": 1, "made_of": 2}
        out = []
        for node in sorted((n for n in self.nodes.values() if n.kind != "analysis"), key=lambda n: order[n.kind]):
            why = self.why_not(node)
            if why is not None and not all_of_them:
                continue
            title = node.title
            if node.kind == "made_of" and why is None:
                parts = [self.nodes[n].id if n in self.nodes else n for n in node.needs if n != MARKER]
                if MARKER in node.needs and self.marker:
                    parts.append(self.marker)
                title = f"{' + '.join(parts)}: {node.title}"
            out.append({"key": node.key, "id": node.id, "kind": node.kind, "title": title,
                        "description": node.description, "needs": list(node.needs), "fits": why is None, "why": why,
                        "ticked": node.key in self.ticked and why is None, "adds": node.adds})  # fmt: skip
        return out

    def pull(self, keys: list[str]) -> list[str]:
        """These and everything they need, the needed first (methods; for analyses see pull_analyses)."""
        out: list[str] = []

        def add(key: str, seen: tuple = ()) -> None:
            if key in out or key in seen or key not in self.nodes:
                return
            for need in self.nodes[key].needs:
                if need in self.nodes:
                    add(need, (*seen, key))
                elif need == MARKER and not any(k.startswith(f"method:{MARKER}:") for k in [*out, *keys]):
                    markers = [k for k in self.nodes if k.startswith(f"method:{MARKER}:")]
                    if len(markers) == 1:  # (the image has one other stain: that is the marker meant)
                        add(markers[0], (*seen, key))
            out.append(key)

        for k in keys:
            add(k)
        return out

    def dependents(self, key: str, among: set[str] | None = None) -> list[str]:
        """What (among the chosen) needs this, directly or through something else."""
        among = set(self.ticked if among is None else among)
        out: list[str] = []
        grew = True
        gone = {key}
        while grew:
            grew = False
            for k in sorted(among - gone):
                node = self.nodes.get(k)
                if node is None:
                    continue
                left = among - gone
                if any(n in gone for n in node.needs) or (
                    MARKER in node.needs and not any(x.startswith(f"method:{MARKER}:") for x in left)
                ):
                    gone.add(k)
                    out.append(k)
                    grew = True
        return out

    # ---- analyses --------------------------------------------------------------------------------------
    def ran(self) -> bool:
        """Whether a counting method chosen for the image has been run on it."""
        if self._ran is None:
            ids = {k.split(":", 1)[1] for k in self.ticked} or {m.id for m in self.counting}
            results = self.ws.image(self.sha)["results"]
            self._ran = any((r.get("counting_method") or "hsv1-nuclei") in ids for r in results) or bool(
                self.ws.image(self.sha)["masks"]
            )
        return self._ran

    def _in_play(self) -> dict:
        """The modules whose analyses belong to this image: the workspace's modules, without those
        that are a method made of others and not chosen."""
        made = {n.module: n for n in self.nodes.values() if n.kind == "made_of"}
        on = {name for name, n in made.items() if n.key in self.ticked and self.why_not(n) is None}
        return {name: lm for name, lm in self.mm.load_all().items() if name not in made or name in on}

    def analyses(self) -> list[dict]:
        """The analyses shown for the image now (see the module's text), each with what it builds
        on ("needs": analyses), whether it is ticked, and where it stands: "done" (a current result
        is saved), "ready", or "waiting" with why."""
        if not self.chosen or not self.ran():
            return []
        fits = self.mm.fits(self.ws, self.sha)["analyses"]
        accepted = set(self.ws.substeps(self.sha))
        try:
            approved = self.ws.review(self.sha)["state"] == "approved"
        except (RecapError, KeyError):
            approved = False
        saved = {(r["module"], r["analysis"]): r for r in self.mm.saved_results(self.ws)
                 if r["sha256"] == self.sha}  # fmt: skip
        marked = {n.module for n in self.nodes.values() if n.kind == "made_of" and MARKER in n.needs}
        out = []
        for name, lm in sorted(self._in_play().items()):
            for aname, fn in lm.module.analyses.items():
                if fits.get((name, aname)) is not None:
                    continue  # (the image lacks a stain it needs: not shown)
                key = f"{name}/{aname}"
                needs = [n.split(":", 1)[1] for n in fn.needs if n.startswith("analysis:")]
                why = None
                waiting = [m for m in ("nuclei", "vrc") if m in fn.needs and not approved and m not in accepted]
                if waiting:
                    why = f"accept the {' and the '.join('VRCs' if m == 'vrc' else m for m in waiting)} first (step 3)"
                elif name in marked and not approved and MARKER not in accepted:
                    # (a method made of a marker mask: its analyses count by that mask)
                    why = "accept the marker mask first (step 3 D)"
                else:
                    try:
                        r = self.mm.readiness(self.ws, name, aname, [self.sha])[0]
                        why = None if r.ready else r.message()
                    except (RecapError, ValueError, KeyError) as e:
                        why = str(e)
                got = saved.get((name, aname))
                state = "waiting" if why else "done" if got and got["state"] == "current" else "ready"
                out.append({"key": key, "module": name, "analysis": aname, "title": aname.replace("_", " "),
                            "description": getattr(fn, "description", "") or "", "needs": needs,
                            "ticked": key in self.ticked_analyses, "state": state, "why": why,
                            "saved": bool(got), "out_of_date": bool(got) and got["state"] != "current"})  # fmt: skip
        return out

    def pull_analyses(self, keys: list[str]) -> list[str]:
        """These analyses and the ones they build on, those first (the order to run them in)."""
        needs = {a["key"]: a["needs"] for a in self.analyses()}
        out: list[str] = []

        def add(key: str, seen: tuple = ()) -> None:
            if key in out or key in seen:
                return
            for n in needs.get(key, []):
                add(n, (*seen, key))
            out.append(key)

        for k in keys:
            add(k)
        return out

    def analyses_needing(self, key: str, among: list[str]) -> list[str]:
        """The analyses among these that build on this one, directly or through another."""
        needs = {a["key"]: a["needs"] for a in self.analyses()}
        out: list[str] = []
        gone = {key}
        grew = True
        while grew:
            grew = False
            for k in among:
                if k not in gone and any(n in gone for n in needs.get(k, [])):
                    gone.add(k)
                    out.append(k)
                    grew = True
        return out

    def any_ready(self) -> bool:
        """Whether at least one analysis can be run on the image now (the Results step opens)."""
        return any(a["state"] in ("ready", "done") for a in self.analyses())


def of(ws, sha: str) -> Graph:
    """The image's graph with what its plan has chosen."""
    from recap import plan

    try:
        now = plan.get(ws, sha)
    except RecapError:
        now = {"methods": [], "analyses": []}
    return Graph(ws, sha, now["methods"], now["analyses"])


# ---- the graph as a picture's data (recap.gui.graphview draws it; no Qt here) --------------------------
STATES = {  # state: what it says under a box
    "chosen": "chosen",
    "unnamed": "no stain chosen",
    "offered": "can be chosen",
    "not offered": "not offered",
    "ticked": "chosen, not run yet",
    "old": "run, out of date",
    "run": "run",
    "hidden": "after a method has run",
    "unfit": "does not fit",
    "waiting": "waits",
    "ready": "can be run",
    "done": "done",
}


def diagram(ws, sha: str) -> dict[str, Any]:
    """One image's graph for a picture: three columns (its stains, the methods, the analyses), each a
    list of boxes {"key", "label", "state" (a key of STATES), "ticked": chosen by a person, "note":
    why it stands where it does, "tip"}, and "edges": [(from key, to key)]: what needs what.

    A stain: chosen (a channel nobody named: unnamed). A method: not offered (the image lacks what
    it needs), offered, ticked (chosen, not run), run, old (run, out of date). An analysis: unfit,
    hidden (no method has run yet), waiting, ready, done."""
    from recap import plan

    g = of(ws, sha)
    o = plan.options(ws, sha)
    name = ws.image(sha)["image"]["name"]
    n = int(ws.image(sha)["image"].get("channels") or 0)
    chans = g.inp.stain_channels() if g.inp is not None else {}
    by_channel: dict[int, str] = {}
    for stain in g.named:  # (dapi, icp8, the named ones: one name per channel, the person's)
        if stain in chans:
            by_channel.setdefault(int(chans[stain]), stain)
    stains = []
    for ch in range(max(n, (max(by_channel) + 1) if by_channel else 0)):
        if ch in by_channel:
            s = by_channel[ch]
            tip = f"Channel {ch} was named {s} by a person (step 2, Choose stains...)."
            stains.append({"key": f"stain:{s}", "label": f"{s}  (channel {ch})", "state": "chosen", "ticked": True,
                           "note": "", "tip": tip})  # fmt: skip
        else:
            stains.append({"key": f"channel:{ch}", "label": f"?  (channel {ch})", "state": "unnamed", "ticked": False,
                           "note": "", "tip": f"Nobody chose a stain for channel {ch}: it is not used."})  # fmt: skip
    try:
        from recap import agentwork

        there = {m["name"] for m in agentwork.view_options(ws, sha)["masks"] if m.get("there")}
    except (RecapError, ValueError, KeyError, OSError):
        there = set()
    counted: dict[str, str] = {}
    for m in g.counting:
        try:
            row = next((r for r in ws.status(m.id) if r["sha256"] == sha), None)
        except (RecapError, ValueError, KeyError):
            row = None
        counted[m.id] = (row or {}).get("state", "not run")
    methods, edges = [], []
    markers = [m["key"] for m in o["methods"] if m["kind"] == "marker"]
    for m in o["methods"]:
        if not m["fits"]:
            state, note = "not offered", m["why"] or ""
        elif not m["ticked"]:
            state, note = "offered", ""
        elif m["kind"] == "counting":
            how = counted.get(m["id"], "not run")
            state = "run" if how == "up to date" else "ticked" if how == "not run" else "old"
            note = "" if state != "old" else how
        elif m["kind"] == "marker":
            state, note = ("run", "its mask is made") if "marker" in there else ("ticked", "made in step 3 D")
        else:
            state, note = ("run" if g.ran() else "ticked"), "its analyses are in the last column"
        label = m["title"] if m["kind"] == "marker" else m["id"]
        methods.append({"key": m["key"], "label": label, "state": state, "ticked": bool(m["ticked"]), "note": note,
                        "tip": m["title"] + (f"\n{m['description']}" if m.get("description") else "")})  # fmt: skip
        for need in m["needs"]:
            if need == MARKER:
                ticked = [k for k in markers if k in g.ticked]
                edges += [(k, m["key"]) for k in (ticked or markers)]
            else:
                edges.append((need, m["key"]))
    made = {node.module: node.key for node in g.nodes.values() if node.kind == "made_of"}
    active = [f"method:{m.id}" for m in g.counting if f"method:{m.id}" in g.ticked] or [
        f"method:{m.id}" for m in g.counting[:1]
    ]
    mods = g.mm.load_all()
    analyses = []
    for a in o["analyses"]:
        if not a["fits"]:
            state, note = "unfit", a["why"] or ""
        elif not a["shown"]:
            state, note = "hidden", ""
        else:
            state, note = a["state"], (a["why"] or "") if a["state"] == "waiting" else ""
        analyses.append({"key": a["key"], "label": f"{a['module']} / {a['analysis'].replace('_', ' ')}",
                         "state": state, "ticked": bool(a["ticked"]), "note": note,
                         "tip": a["description"] or a["key"]})  # fmt: skip
        try:
            fn = mods[a["module"]].module.analyses[a["analysis"]]
            needs = list(fn.needs)
            opts = fn.options(None)  # ("channel:{channel}": the stain its option names, as it comes)
            needs = [
                n if "{" not in n else f"channel:{getattr(opts, n.split('{', 1)[1].rstrip('}'), '')}" for n in needs
            ]
        except (KeyError, AttributeError, RecapError, ValueError, TypeError):
            needs = []
        src: list[str] = []
        if a["module"] in made:
            src.append(made[a["module"]])
        elif f"method:{a['module']}" in g.nodes:
            src.append(f"method:{a['module']}")
        elif any(x in ("nuclei", "vrc") for x in needs) or not needs:
            src += active
        for need in needs:
            if need.startswith("channel:"):
                want = str(need.split(":", 1)[1]).strip().lower()
                k = f"method:{MARKER}:{g.marker if want == MARKER else want}"
                if k in g.nodes:
                    src.append(k)
            elif need.startswith("analysis:"):
                src.append(need.split(":", 1)[1])
        edges += [(s, a["key"]) for s in dict.fromkeys(src)]
    keys = {b["key"] for col in (stains, methods, analyses) for b in col}
    return {
        "image": name,
        "chosen": g.chosen,
        "columns": [
            {"title": "Stains", "boxes": stains},
            {"title": "Methods", "boxes": methods},
            {"title": "Analyses", "boxes": analyses},
        ],  # fmt: skip
        "edges": [e for e in dict.fromkeys(edges) if e[0] in keys and e[1] in keys],
    }
