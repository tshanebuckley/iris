"""Which stains an image holds, and when it was taken, for finding images (Home groups them by it).

An image's stains are known when a person chose them (step 1, Image; `iris channels`). Nothing
is guessed: not from the file's name, and not from what the file calls its channels (those names
are only shown beside each channel's preview, as a hint). Until then the image waits in the Unknown
group and is not counted.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

UNKNOWN = "Unknown"
_cache: dict[tuple[str, float], dict] = {}


def file_info(path: Path) -> dict:
    """What the file says: {"channels": [names] or [], "colours": the colour the file shows each
    channel in ("#rrggbb", "" where it gives none; [] if it gives none at all), "date": when it was
    taken (ISO) or None, "modified": the file's own date (ISO)}. Nothing is read but the header."""
    path = Path(path)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {"channels": [], "colours": [], "date": None, "modified": None}
    key = (str(path), mtime)
    if key in _cache:
        return _cache[key]
    modified = dt.datetime.fromtimestamp(mtime).isoformat(timespec="seconds")
    out = {"channels": [], "colours": [], "date": None, "modified": modified}
    try:
        if path.suffix.lower() == ".nd2":
            from iris.io import nd2_info

            said = nd2_info(path)
            out["channels"] = [c for c in said.get("channels") or [] if c]
            out["colours"] = list(said.get("colours") or [])
        else:
            import tifffile

            with tifffile.TiffFile(path) as tif:
                ome = tif.ome_metadata or ""
                names = re.findall(r"<Channel\b[^>]*\bName=\"([^\"]*)\"", ome)
                if not names and tif.imagej_metadata:
                    labels = tif.imagej_metadata.get("Labels") or []
                    names = [str(x) for x in ([labels] if isinstance(labels, str) else labels)]
                out["channels"] = [n for n in names if n.strip()]
                out["colours"] = _tiff_colours(ome, tif.imagej_metadata)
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


def _tiff_colours(ome: str, imagej: dict | None) -> list[str]:
    """Each channel's display colour in a TIFF: OME's Color (a signed RGBA number) or ImageJ's
    LUTs (the colour its brightest value is shown in). "" for a channel without one; [] if none."""
    out: list[str] = []
    for tag in re.findall(r"<Channel\b[^>]*>", ome or ""):
        m = re.search(r"\bColor=\"(-?\d+)\"", tag)
        if m is None:
            out.append("")
            continue
        v = int(m.group(1)) & 0xFFFFFFFF
        out.append(f"#{(v >> 24) & 0xFF:02x}{(v >> 16) & 0xFF:02x}{(v >> 8) & 0xFF:02x}")
    if not any(out):
        out = []
        for lut in (imagej or {}).get("LUTs") or []:
            try:
                r, g, b = (int(lut[k][-1]) for k in range(3))
                out.append(f"#{r:02x}{g:02x}{b:02x}")
            except (IndexError, TypeError, ValueError):
                out.append("")
    # (white or black says nothing: a grey channel)
    out = ["" if c in ("#ffffff", "#000000") else c for c in out]
    return out if any(out) else []


def colour_name(colour: str) -> str:
    """The nearest of the colours IRIS draws a channel in (red, green, blue, cyan, magenta, yellow;
    gray for none), for "#rrggbb"."""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour or ""):
        return "gray"
    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    top = max(r, g, b)
    if top < 40 or top - min(r, g, b) < 40:
        return "gray"
    on = tuple(v >= top * 0.6 for v in (r, g, b))
    names = {(True, False, False): "red", (False, True, False): "green", (False, False, True): "blue",
             (False, True, True): "cyan", (True, False, True): "magenta", (True, True, False): "yellow"}  # fmt: skip
    return names.get(on, "gray")


def of_image(ws, row: dict) -> dict:
    """{"key": "dapi, icp8" or "Unknown", "from": "confirmed" | "file" | "", "date": ISO} for one
    row of Workspace.status(): its stains as Home groups by them, and the date it is sorted by (when
    it was taken, else the file's date)."""
    try:
        info = file_info(ws.image_path(row["sha256"]))
    except Exception:  # noqa: BLE001
        info = {"channels": [], "colours": [], "date": None, "modified": None}
    date = info["date"] or info["modified"] or ""
    if row.get("channels_ok") and row.get("stains"):
        return {"key": str(row["stains"]), "from": "confirmed", "date": date}
    return {"key": UNKNOWN, "from": "", "date": date}  # (what the file calls its channels is not used: IRIS 7)


def groups(ws, rows: list[dict]) -> dict[str, list[dict]]:
    """{stain combination: its rows}, most images first, Unknown last."""
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(of_image(ws, r)["key"], []).append(r)
    order = sorted(out, key=lambda k: (k == UNKNOWN, -len(out[k]), k))
    return {k: out[k] for k in order}


def applies(ws, sha: str) -> dict[str, list[str]]:
    """What can be done with an image's stains: {"methods": [...], "analyses": ["module / analysis", ...]}."""
    from iris.modules.manager import ModuleManager

    fits = ModuleManager(ws.root).fits(ws, sha)
    return {
        "methods": [m for m, why in fits["methods"].items() if why is None],
        "analyses": [f"{mod} / {name}" for (mod, name), why in fits["analyses"].items() if why is None],
    }
