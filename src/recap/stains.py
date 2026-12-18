"""Which stains an image holds, and when it was taken, for finding images (Home groups them by it).

An image's stains are known when a person confirmed its channels (or it was run), or when the file
itself names its channels (OME-TIFF, ImageJ TIFF, ND2). Otherwise they are unknown: the image waits
in the Unknown group until its channels are named (open it: step 2, Channels).
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

UNKNOWN = "Unknown"
_cache: dict[tuple[str, float], dict] = {}
KNOWN = (("dapi", ("dapi", "hoechst", "405")), ("icp8", ("icp8",)), ("vimentin", ("vimentin", "vim")))


def stain_of(channel_name: str) -> str:
    """A channel's name as the file gives it, as a stain's name: "DAPI (405 nm)" -> "dapi"."""
    low = str(channel_name).strip().lower()
    for stain, words in KNOWN:
        if any(re.search(rf"(^|[^a-z0-9]){re.escape(w)}([^a-z0-9]|$)", low) for w in words):
            return stain
    return re.sub(r"[^a-z0-9]+", "-", low).strip("-")


def file_info(path: Path) -> dict:
    """What the file says: {"channels": [names] or [], "date": when it was taken (ISO) or None,
    "modified": the file's own date (ISO)}. Nothing is read but the header."""
    path = Path(path)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {"channels": [], "date": None, "modified": None}
    key = (str(path), mtime)
    if key in _cache:
        return _cache[key]
    out = {"channels": [], "date": None, "modified": dt.datetime.fromtimestamp(mtime).isoformat(timespec="seconds")}
    try:
        if path.suffix.lower() == ".nd2":
            from recap.io import nd2_info

            out["channels"] = [c for c in nd2_info(path).get("channels") or [] if c]
        else:
            import tifffile

            with tifffile.TiffFile(path) as tif:
                ome = tif.ome_metadata or ""
                names = re.findall(r"<Channel\b[^>]*\bName=\"([^\"]*)\"", ome)
                if not names and tif.imagej_metadata:
                    labels = tif.imagej_metadata.get("Labels") or []
                    names = [str(x) for x in ([labels] if isinstance(labels, str) else labels)]
                out["channels"] = [n for n in names if n.strip()]
                when = re.search(r"<AcquisitionDate>([^<]+)</AcquisitionDate>", ome)
                tag = tif.pages[0].tags.get("DateTime") if tif.pages else None
                if when:
                    out["date"] = when.group(1).strip()[:19]
                elif tag is not None and str(tag.value).strip():
                    out["date"] = str(tag.value).strip().replace(":", "-", 2).replace(" ", "T")[:19]
    except Exception:  # noqa: BLE001 (any unreadable header: the image is simply not described by its file)
        pass
    _cache[key] = out
    return out


def of_image(ws, row: dict) -> dict:
    """{"key": "dapi, icp8" or "Unknown", "from": "confirmed" | "file" | "", "date": ISO} for one
    row of Workspace.status(): its stains as Home groups by them, and the date it is sorted by (when
    it was taken, else the file's date)."""
    try:
        info = file_info(ws.image_path(row["sha256"]))
    except Exception:  # noqa: BLE001
        info = {"channels": [], "date": None, "modified": None}
    date = info["date"] or info["modified"] or ""
    if row.get("channels_ok") and row.get("stains"):
        return {"key": str(row["stains"]), "from": "confirmed", "date": date}
    named = [stain_of(c) for c in info["channels"]]
    if named and all(named):
        return {"key": ", ".join(named), "from": "file", "date": date}
    return {"key": UNKNOWN, "from": "", "date": date}


def groups(ws, rows: list[dict]) -> dict[str, list[dict]]:
    """{stain combination: its rows}, most images first, Unknown last."""
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(of_image(ws, r)["key"], []).append(r)
    order = sorted(out, key=lambda k: (k == UNKNOWN, -len(out[k]), k))
    return {k: out[k] for k in order}


def applies(ws, sha: str) -> dict[str, list[str]]:
    """What can be done with an image's stains: {"methods": [...], "analyses": ["module / analysis", ...]}."""
    from recap.modules.manager import ModuleManager

    fits = ModuleManager(ws.root).fits(ws, sha)
    return {
        "methods": [m for m, why in fits["methods"].items() if why is None],
        "analyses": [f"{mod} / {name}" for (mod, name), why in fits["analyses"].items() if why is None],
    }
