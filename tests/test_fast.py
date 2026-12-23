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


def test_what_depends_on_the_image_alone_is_kept_and_the_table_is_the_same(monkeypatch):
    from scipy import ndimage as ndi

    from recap import memo
    from recap.config import MeasurementConfig, NormalizationConfig
    from recap.measure import count_puncta, find_vrcs

    rng = np.random.default_rng(5)
    mask, _ = distance_image(160)
    labels = ndi.label(mask)[0].astype(np.int32)
    dapi = (rng.random(mask.shape) * 200 + mask * 900).astype(np.uint16)
    icp8 = (rng.random(mask.shape) * 300 + mask * rng.random(mask.shape) * 3000).astype(np.uint16)
    norm, meas = NormalizationConfig(), MeasurementConfig()

    def everything(lab):
        _, vrc_n, comb = segment.combine(dapi, icp8, norm)
        return vrc_n.copy(), comb.copy(), count_puncta(lab, vrc_n, meas), find_vrcs(lab, vrc_n, meas)

    def same(a, b):
        return all(np.array_equal(x, y) if isinstance(x, np.ndarray) else x == y for x, y in zip(a, b, strict=True))

    monkeypatch.setenv("RECAP_KEEP_MB", "0")  # nothing kept: the plain computation
    memo.forget()
    plain = everything(labels)
    assert memo.kept_bytes() == 0
    monkeypatch.delenv("RECAP_KEEP_MB")
    first = everything(labels)
    held = memo.kept_bytes()
    assert held > 0 and same(plain, first)
    assert same(plain, everything(labels)) and memo.kept_bytes() == held  # taken from what was kept
    # another mask of the same image: the kept parts serve it, and the answer is that mask's own
    fewer = np.where(labels > 3, labels, 0).astype(np.int32)
    monkeypatch.setenv("RECAP_KEEP_MB", "0")
    want = everything(fewer)
    monkeypatch.delenv("RECAP_KEEP_MB")
    assert same(want, everything(fewer)) and memo.kept_bytes() == held
    # another image, or other settings, is another key: nothing kept answers for it
    other = segment.combine(dapi[::-1], icp8, norm)
    assert np.array_equal(other[0], segment.combine(dapi, icp8, norm)[0][::-1]) and memo.kept_bytes() > held
    wide = segment.combine(dapi, icp8, NormalizationConfig(vrc_weight=norm.vrc_weight * 2))
    assert not np.array_equal(wide[2], segment.combine(dapi, icp8, norm)[2])
    # kept arrays cannot be changed by a caller, and the store stays within its limit
    with pytest.raises(ValueError, match="read-only"):
        segment.combine(dapi, icp8, norm)[1][0, 0] = 5
    monkeypatch.setenv("RECAP_KEEP_MB", "0.2")
    memo.keep(("small",), lambda: np.zeros(1000))
    assert memo.kept_bytes() <= 0.2 * 1024 * 1024
    assert memo.keep(("too large",), lambda: np.zeros(100_000)).size == 100_000 and memo.kept_bytes() <= 209_716
    memo.forget()
    assert memo.kept_bytes() == 0


def test_a_qc_picture_has_the_same_pixels_at_the_faster_compression(tmp_path):
    from PIL import Image

    from recap.pipeline import save_png

    rgb = np.random.default_rng(2).integers(0, 255, (90, 120, 3), dtype=np.uint8)
    save_png(tmp_path / "a.png", rgb[:, ::-1])  # (also an array that is not contiguous)
    back = Image.open(tmp_path / "a.png")
    assert back.mode == "RGB" and np.array_equal(np.asarray(back), rgb[:, ::-1])
