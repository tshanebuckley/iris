"""recap-fast gives what the plain library gives, value for value. Needs only numpy, scipy and
scikit-image beside the built module (no recap), so it runs wherever the module is built."""

import numpy as np
import pytest
from skimage.morphology import grayreconstruct

recap_fast = pytest.importorskip("recap_fast")


def both(image, h):
    seed = image - h - 2 * np.finfo(image.dtype).resolution * np.abs(image)
    return grayreconstruct.reconstruction(seed, image, method="dilation"), recap_fast.reconstruction(seed, image)


@pytest.mark.parametrize("shape", [(1, 1), (1, 9), (7, 1), (2, 2), (37, 53), (160, 240)])
def test_reconstruction_is_skimages_bit_for_bit(shape):
    rng = np.random.default_rng(sum(shape))
    for k in range(12):
        image = rng.random(shape) if k % 2 else np.round(rng.random(shape) * 4)  # (plateaus and ties too)
        plain, fast = both(image, (0.05, 0.3, 1.0)[k % 3])
        assert fast.dtype == plain.dtype and fast.shape == plain.shape and np.array_equal(plain, fast)


def test_on_a_distance_image_as_recap_makes_it():
    from scipy import ndimage as ndi
    from skimage import filters

    rng = np.random.default_rng(3)
    n = 400
    yy, xx = np.mgrid[:n, :n]
    mask = np.zeros((n, n), bool)
    for _ in range(40):
        cy, cx = rng.integers(20, n - 20, 2)
        mask |= (yy - cy) ** 2 + (xx - cx) ** 2 < rng.integers(8, 20) ** 2
    dist = filters.gaussian(ndi.distance_transform_edt(mask), 2)
    plain, fast = both(dist, 1.0)
    assert np.array_equal(plain, fast)
    assert np.array_equal(*both(np.asfortranarray(dist), 1.0))  # (any memory layout)
    assert np.array_equal(*both(dist[::2, ::3], 1.0))  # (a view with strides)


def test_what_it_refuses():
    a = np.zeros((3, 3))
    with pytest.raises(ValueError, match="same shape"):
        recap_fast.reconstruction(a, np.zeros((3, 4)))
    with pytest.raises(ValueError, match="nowhere above"):
        recap_fast.reconstruction(a + 1, a)
    with pytest.raises(ValueError, match="NaN"):
        recap_fast.reconstruction(a, np.full((3, 3), np.nan))
    assert recap_fast.reconstruction(np.zeros((0, 4)), np.zeros((0, 4))).shape == (0, 4)
    assert isinstance(recap_fast.__version__, str)


@pytest.mark.parametrize("shape", [(1, 1), (1, 9), (9, 1), (2, 3), (17, 31), (64, 64), (120, 200)])
def test_the_distance_transform_is_scipys_bit_for_bit(shape):
    from scipy import ndimage as ndi

    rng = np.random.default_rng(3)
    for share in (0.02, 0.3, 0.7, 0.97, 0.999) * 4:
        mask = rng.random(shape) < share
        got = recap_fast.distance_transform_edt(mask)
        if mask.all():
            assert got is None  # (nothing to measure to: the caller asks scipy)
        else:
            assert got.dtype == np.float64 and np.array_equal(got, ndi.distance_transform_edt(mask))
    strided = (rng.random((shape[0] * 2, shape[1] * 2)) < 0.8)[::2, ::2]
    if not strided.all():
        assert np.array_equal(recap_fast.distance_transform_edt(strided), ndi.distance_transform_edt(strided))
    fortran = np.asfortranarray(strided)
    if not fortran.all():
        assert np.array_equal(recap_fast.distance_transform_edt(fortran), ndi.distance_transform_edt(fortran))
