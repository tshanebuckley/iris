"""recap.fast: the compiled steps (the optional recap-fast package) and the plain ones give the
same results; recap works the same without the package."""

import numpy as np
import pytest
from skimage import morphology

from recap import fast, segment
from recap.config import SegmentationConfig

HAVE = fast.available()


def distance_image(n=300, seed=1):
    from scipy import ndimage as ndi
    from skimage import filters

    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:n, :n]
    mask = np.zeros((n, n), bool)
    for _ in range(30):
        cy, cx = rng.integers(15, n - 15, 2)
        mask |= (yy - cy) ** 2 + (xx - cx) ** 2 < rng.integers(8, 18) ** 2
    return mask, filters.gaussian(ndi.distance_transform_edt(mask), 2)


def test_without_the_compiled_package_recap_uses_the_plain_step(monkeypatch):
    monkeypatch.setenv("RECAP_FAST", "0")
    assert fast.native() is None and not fast.available() and "plain steps" in fast.describe()
    _, dist = distance_image()
    assert np.array_equal(fast.h_maxima(dist, 1.0), morphology.h_maxima(dist, 1.0))


def test_inputs_the_compiled_step_does_not_serve_go_to_the_plain_one():
    _, dist = distance_image(120)
    for image in (dist.astype(np.float32), (dist * 10).astype(np.int32), np.stack([dist, dist])):
        assert np.array_equal(fast.h_maxima(image, 1), morphology.h_maxima(image, 1))
    assert not fast.h_maxima(dist, 1e9).any() and fast.h_maxima(dist, 1e9).dtype == np.uint8
    with pytest.raises(ValueError, match="h = 0"):
        fast.h_maxima(dist, 0)


@pytest.mark.skipif(
    not HAVE, reason="recap-fast is not installed (it is optional; the Rust workflow builds and tests it)"
)
def test_the_compiled_step_gives_the_same_seeds_and_the_same_nuclei(monkeypatch):
    assert "compiled steps" in fast.describe()
    rng = np.random.default_rng(0)
    for k in range(10):
        image = rng.random((60, 90)) if k % 2 else np.round(rng.random((60, 90)) * 4)
        for h in (0.05, 0.4, 1.0):
            assert np.array_equal(fast.h_maxima(image, h), morphology.h_maxima(image, h))
    mask, dist = distance_image()
    assert np.array_equal(fast.h_maxima(dist, 1.0), morphology.h_maxima(dist, 1.0))
    # the classical segmentation's watershed: the same label image with and without it
    seg = SegmentationConfig(h=2.0)
    with_it = segment.watershed_split(mask, seg)
    monkeypatch.setenv("RECAP_FAST", "0")
    assert np.array_equal(with_it, segment.watershed_split(mask, seg)) and with_it.max() > 10


def test_the_distance_transform_is_the_same_with_and_without_the_compiled_package(monkeypatch):
    from scipy import ndimage as ndi

    mask, _ = distance_image(200)
    labels = ndi.label(mask)[0]
    cases = (mask, ~mask, labels, labels.astype(float), np.ones((5, 7), bool), np.zeros((5, 7), bool),
             np.zeros((0, 4), bool), np.ones((3, 4, 5), bool), mask[::2, ::3])  # fmt: skip
    for case in cases:
        got = fast.distance_transform_edt(case)
        assert got.dtype == np.float64 and np.array_equal(got, ndi.distance_transform_edt(case))
    monkeypatch.setenv("RECAP_FAST", "0")
    assert np.array_equal(fast.distance_transform_edt(mask), ndi.distance_transform_edt(mask))
