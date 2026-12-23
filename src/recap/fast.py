"""Faster versions of recap's slowest steps, with the same results.

The compiled package recap-fast (Rust, in rust/recap-fast of the repository) is optional. Each
function here gives exactly what its plain version gives, value for value: with recap-fast
installed it is computed there, without it (or with RECAP_FAST=0) by the library recap has always
used. So nothing depends on recap-fast but the time a step takes, and a result never tells which
of the two made it. tests/test_fast.py compares the two.

    h_maxima(image, h)     skimage.morphology.h_maxima; the seeds of the classical segmentation's
                           watershed (recap.segment.watershed_split). About 20 times faster on a
                           2048 px image (2.6 s to 0.12 s).
    distance_transform_edt(mask)
                           scipy.ndimage.distance_transform_edt; how far each pixel of a mask is
                           from its edge (the watershed's distance image, outlines, margins, the
                           brush). About 4 times faster (0.6 s to 0.16 s at 2048 px).
"""

from __future__ import annotations

import os

import numpy as np


def native():
    """The compiled module, or None when it is not installed or switched off (RECAP_FAST=0)."""
    if os.environ.get("RECAP_FAST", "").strip().lower() in ("0", "no", "off", "false"):
        return None
    try:
        import recap_fast
    except ImportError:
        return None
    return recap_fast


def available() -> bool:
    return native() is not None


def describe() -> str:
    """One line for `recap --version` and the logs: whether the compiled steps are in use."""
    mod = native()
    return f"recap-fast {mod.__version__} (compiled steps)" if mod else "recap-fast not installed (plain steps)"


def h_maxima(image: np.ndarray, h: float) -> np.ndarray:
    """skimage.morphology.h_maxima(image, h): 1 where the image has a maximum at least h above its
    surroundings (uint8). The compiled version serves a 2D float64 image (what recap passes); any
    other input goes to skimage."""
    from skimage import morphology

    mod = native()
    image = np.asarray(image)
    if mod is None or image.ndim != 2 or image.dtype != np.float64 or not np.isfinite(image).all():
        return morphology.h_maxima(image, h)
    # The same steps as skimage's h_maxima, with the reconstruction (nearly all of its time) compiled.
    if h == 0:
        return morphology.h_maxima(image, h)  # (skimage's own error)
    if h > np.ptp(image):
        return np.zeros(image.shape, dtype=np.uint8)
    resolution = 2 * np.finfo(image.dtype).resolution * np.abs(image)
    shifted = image - h - resolution
    rec = mod.reconstruction(np.ascontiguousarray(shifted), np.ascontiguousarray(image))
    return (image - rec >= h).astype(np.uint8)


def distance_transform_edt(mask: np.ndarray) -> np.ndarray:
    """scipy.ndimage.distance_transform_edt(mask): each nonzero pixel's distance to the nearest
    zero pixel (float64; 0 on the zero pixels). The compiled version serves a 2D mask that has a
    zero pixel; anything else goes to scipy. The distances are exact in both (the square root of a
    whole number), so the two agree bit for bit."""
    from scipy import ndimage as ndi

    mod = native()
    mask = np.asarray(mask)
    if mod is None or mask.ndim != 2 or mask.size == 0 or max(mask.shape) > 1 << 20:
        return ndi.distance_transform_edt(mask)
    out = mod.distance_transform_edt(np.ascontiguousarray(mask if mask.dtype == np.bool_ else mask != 0))
    return ndi.distance_transform_edt(mask) if out is None else out
