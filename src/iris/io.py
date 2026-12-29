"""Reading images (TIFF, hyperstacks, RGB exports, Nikon ND2), blanking excluded regions, file hashes.

Every image IRIS reads comes through `load_channels`, as (channel, y, x) in float32: TIFF files
with tifffile, Nikon's .nd2 with the `nd2` package. A Z stack is projected (the brightest pixel of
each column), as IRIS's TIFF hyperstacks are; a file with several time points or stage positions
is refused, saying to export them as separate images.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import numpy as np
import tifffile

from iris.errors import IrisError

log = logging.getLogger(__name__)
ND2 = ".nd2"


# =============================================================================
# Image processing
# =============================================================================
def load_channels(path: Path, exclude: list[tuple[int, int, int, int]] | None = None) -> np.ndarray:
    img = _read_channels(path)
    for y0, y1, x0, x1 in exclude or []:
        img[:, y0:y1, x0:x1] = 0
    return img


def _read_channels(path: Path) -> np.ndarray:
    if Path(path).suffix.lower() == ND2:
        return _read_nd2(Path(path))
    img = tifffile.imread(path)
    if img.ndim == 4:  # Fiji hyperstack Z, C, Y, X
        img = img.max(axis=0)
    if img.ndim == 3 and img.shape[-1] <= 6 and img.shape[0] > 6:
        img = np.moveaxis(img, -1, 0)  # Y, X, C -> C, Y, X
    if img.ndim != 3:
        raise ValueError(f"{path}: expected a multichannel 2D image, got shape {img.shape}")
    return img.astype(np.float32)


def _read_nd2(path: Path) -> np.ndarray:
    """A Nikon ND2 file as (channel, y, x). Needs the `nd2` package, which IRIS installs."""
    try:
        import nd2
    except ImportError as e:
        raise IrisError(
            f"{path.name} is a Nikon ND2 file, which needs the `nd2` package. It comes with IRIS; in a "
            "checkout: pixi install (or pip install nd2). Or export the images as TIFF from NIS-Elements."
        ) from e
    try:
        with nd2.ND2File(str(path)) as f:
            sizes, array = dict(f.sizes), f.asarray()
    except (OSError, ValueError, KeyError) as e:
        raise IrisError(f"{path.name} cannot be read as an ND2 file ({e})") from e
    return nd2_channels(array, sizes, path.name)


def nd2_channels(array: np.ndarray, sizes: dict[str, int], name: str = "the image") -> np.ndarray:
    """An ND2 file's array (its axes named by `sizes`, as the nd2 package gives them) as
    (channel, y, x) float32: Z projected, one channel if it has none."""
    axes = list(sizes)
    if "Y" not in axes or "X" not in axes:
        raise IrisError(f"{name}: an ND2 image without Y and X axes ({''.join(axes)})")
    if array.ndim != len(axes):  # (nd2 drops axes of size 1 in some files)
        axes = [a for a in axes if sizes[a] > 1 or a in ("Y", "X")]
    if array.ndim != len(axes):
        raise IrisError(f"{name}: ND2 axes {''.join(sizes)} do not match the image {array.shape}")
    many = [a for a in axes if a not in ("C", "Z", "Y", "X") and array.shape[axes.index(a)] > 1]
    if many:
        kinds = {"T": "time points", "P": "stage positions"}
        what = ", ".join(f"{array.shape[axes.index(a)]} {kinds.get(a, a)}" for a in many)
        raise IrisError(
            f"{name} holds {what}: IRIS counts one image at a time. Export them as separate images "
            "(NIS-Elements: File > Export, or Fiji: Image > Stacks > Tools > Make Substack)."
        )
    for a in [a for a in axes if a not in ("C", "Y", "X")]:  # Z: the brightest pixel of each column
        i = axes.index(a)
        array = array.max(axis=i) if a == "Z" else array.reshape(*array.shape[:i], *array.shape[i + 1 :])
        axes.pop(i)
    if "C" in axes:
        array = np.moveaxis(array, axes.index("C"), 0)
    else:
        array = array[np.newaxis]
    return np.asarray(array, dtype=np.float32)


def nd2_metadata(path: Path) -> dict:
    """An ND2 file's shape, type and pixel size, without reading its pixels (as the TIFF header is
    read in iris.workspace.image_metadata)."""
    try:
        import nd2
    except ImportError as e:
        raise IrisError(f"{Path(path).name} is a Nikon ND2 file, which needs the `nd2` package") from e
    with nd2.ND2File(str(path)) as f:
        sizes = dict(f.sizes)
        dtype, um = str(f.dtype), getattr(f.voxel_size(), "x", None)
    return {
        "width": sizes.get("X"), "height": sizes.get("Y"), "channels": sizes.get("C", 1),
        "dtype": dtype, "pixel_size": round(float(um), 5) if um else None,
    }  # fmt: skip


def nd2_info(path: Path) -> dict:
    """What an ND2 file says about itself: its channel names, their display colours ("#rrggbb" or "")
    and pixel size (um), where it has them."""
    try:
        import nd2
    except ImportError:
        return {}
    try:
        with nd2.ND2File(str(path)) as f:
            names = [str(getattr(c.channel, "name", "") or "") for c in f.metadata.channels or []]
            colours = [_nd2_colour(c.channel) for c in f.metadata.channels or []]
            um = getattr(f.voxel_size(), "x", None)
    except (OSError, ValueError, KeyError, AttributeError) as e:
        log.warning("%s: could not read the ND2 metadata (%s)", path.name, e)
        return {}
    return {"channels": names, "colours": colours, "pixel_size_um": round(float(um), 5) if um else None}


def _nd2_colour(channel) -> str:
    """An ND2 channel's display colour as "#rrggbb" ("" if the file gives none)."""
    c = getattr(channel, "color", None)  # (nd2 >= 0.9: r, g, b)
    if c is not None and all(hasattr(c, k) for k in "rgb"):
        return f"#{int(c.r):02x}{int(c.g):02x}{int(c.b):02x}"
    v = getattr(channel, "colorRGB", None)  # (older: one number, blue in its high byte)
    if isinstance(v, int) and v:
        return f"#{v & 0xFF:02x}{(v >> 8) & 0xFF:02x}{(v >> 16) & 0xFF:02x}"
    return ""


def exclusion_mask(shape: tuple[int, int], regions: list[tuple[int, int, int, int]]) -> np.ndarray:
    m = np.zeros(shape, bool)
    for y0, y1, x0, x1 in regions:
        m[y0:y1, x0:x1] = True
    return m


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
