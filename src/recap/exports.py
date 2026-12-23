"""An image's masks as files a person asks for, and what they are called.

The masks recap works with live in the workspace (the run's label images, corrected masks, the
masks of steps that modules add; `recap files` says where). This is for handing one to someone or
to another program: each mask alone, as it is now, written where the person chooses.

    masks(ws, sha, edit=None)            {key: title} of the masks the image has now
    mask(ws, sha, key, edit=None)        that mask as an array
    save_mask(path, array)               write it (TIFF)

A label image (nuclei, icp8, vrc) is int32: 0 is background, each nucleus (or the VRC of a
nucleus) carries its number, the same in every one of them and in the image's per-nucleus table.
icp8: the nuclei called ICP8+ only. A marker mask or a module step's mask is 0 / 255 (uint8) unless
the step itself made labels. edit: the masks as the app holds them now (corrections not yet saved
included); None: the image's latest saved masks.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from recap.errors import RecapError


def _edit(ws, sha: str, edit):
    from recap import agentwork

    if edit is not None:
        cfg = ws.resolve(sha).cfg
        from recap.io import load_channels

        return edit, load_channels(ws.image_path(sha)), cfg
    return agentwork.load_edit(ws, sha)


def masks(ws, sha: str, edit=None) -> dict[str, str]:
    """The masks this image has now: {"nuclei": "Nuclei", "icp8": ..., "vrc": ..., "marker": ...,
    "<step>": its title}; empty when the image has no masks yet."""
    from recap import steps

    try:
        e, _img, _cfg = _edit(ws, sha, edit)
    except RecapError:
        return {}
    out: dict[str, str] = {}
    if e.labels.max() > 0:
        out["nuclei"] = "Nuclei"
        out["icp8"] = "ICP8+ nuclei"
    if e.vrc.max() > 0:
        out["vrc"] = "VRCs"
    if e.marker is not None and e.marker.any():
        out["marker"] = "Marker mask"
    for s in steps.for_image(ws, sha):
        if not s.own and steps.load_mask(ws, sha, s.name) is not None:
            out[s.name] = s.title
    return out


def mask(ws, sha: str, key: str, edit=None) -> np.ndarray:
    """One mask of the image as an array (see the module's text for what the numbers mean)."""
    from recap import agentwork, steps

    e, img, cfg = _edit(ws, sha, edit)
    if key == "nuclei":
        return e.labels.astype(np.int32)
    if key == "icp8":
        t = agentwork.table(e, img, cfg)
        pos = t.loc[t["icp8_pos"].astype(bool), "label"].to_numpy() if len(t) else []
        return np.where(np.isin(e.labels, pos), e.labels, 0).astype(np.int32)
    if key == "vrc":
        return e.vrc.astype(np.int32)
    if key == "marker":
        if e.marker is None:
            raise RecapError("This image has no marker mask.")
        return (np.asarray(e.marker) > 0).astype(np.uint8) * 255
    m = steps.load_mask(ws, sha, key)
    if m is None:
        raise RecapError(f"This image has no mask named {key!r} (it has: {', '.join(masks(ws, sha, edit)) or 'none'}).")
    m = np.asarray(m)
    return (m > 0).astype(np.uint8) * 255 if m.dtype == bool or m.max() <= 1 else m


def save_mask(path: Path | str, array: np.ndarray) -> Path:
    """Write a mask as a TIFF file (.tif is added to a name without it). Returns the file."""
    import tifffile

    path = Path(path)
    if path.suffix.lower() not in (".tif", ".tiff"):
        path = path.with_name(path.name + ".tif")
    path.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(path, np.asarray(array), compression="zlib")
    return path
