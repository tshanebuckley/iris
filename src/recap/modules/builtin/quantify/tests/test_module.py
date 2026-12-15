"""The quantify module's analyses on synthetic images whose answers are known."""

from pathlib import Path

import numpy as np

from recap.modules.testing import load_module_under_test

MODULE = load_module_under_test(Path(__file__).resolve().parents[1])


def test_vrc_per_nucleus():
    """Nucleus 1 has three ICP8 spots (puncta), nucleus 2 has two: with no settings, a number says
    which pixels count."""
    numbers, table = MODULE.analyses["vrc_per_nucleus"].run(Ctx(), threshold="30", min_area_px=3)
    assert numbers["nuclei"] == 2 and numbers["none_nuclei"] == 0
    assert list(table.cell_id) == [1, 2] and list(table.pattern) == ["puncta", "puncta"]
    assert list(table.compartments) == [3, 2] and (table.compartment_area_px > 0).all()
    assert table.area_px.iloc[0] > table.compartment_area_px.iloc[0]  # (the spots are inside the nucleus)
    assert "area_um2" not in table  # (no pixel size given)
    assert MODULE.analyses["vrc_per_nucleus"].needs == ("vrc", "channel:{channel}")


def _image():
    """Two round nuclei; channel 0 DAPI, 1 'icp8' with spots, 2 'marker' that copies them in nucleus 1."""
    h = w = 160
    yy, xx = np.mgrid[:h, :w]
    labels = np.zeros((h, w), np.int32)
    labels[(yy - 45) ** 2 + (xx - 45) ** 2 < 20**2] = 1
    labels[(yy - 115) ** 2 + (xx - 115) ** 2 < 20**2] = 2
    rng = np.random.default_rng(0)
    ch = rng.normal(10, 1, (3, h, w))
    ch[0][labels > 0] += 100

    def spot(c, y, x):
        ch[c] += 200 * np.exp(-((yy - y) ** 2 + (xx - x) ** 2) / (2 * 1.5**2))

    for y, x in [(40, 40), (50, 50), (40, 52)]:  # 3 spots in nucleus 1, copied in channel 2
        spot(1, y, x)
        spot(2, y, x)
    for y, x in [(110, 110), (120, 118)]:  # 2 in nucleus 2, not in channel 2
        spot(1, y, x)
    return ch, labels


class Ctx:  # (what recap gives an analysis: channels by number, the mask, parameters)
    def __init__(self):
        self.channels, self.labels = _image()
        self.params, self.name, self.cfg = None, "synthetic.tif", None
        self.table, self.vrc_marks, self.pixel_size = None, {}, None

    def channel(self, role):
        return self.channels[int({"dapi": 0, "icp8": 1, "marker": 2}.get(role, role))]

    def require_labels(self):
        return self.labels


def run(name, **params):
    return MODULE.analyses[name].run(Ctx(), **params)


def test_spots_per_nucleus():
    numbers, table = run("spots", channel="icp8")
    assert numbers["spots"] == 5 and table.set_index("label").n_spots.to_dict() == {1: 3, 2: 2}


def test_pixel_colocalization_finds_the_copied_spots():
    numbers, table = run("colocalization", channel_a="icp8", channel_b="marker", randomizations=30)
    t = table.set_index("label")
    assert t.loc[1, "pearson"] > 0.9 and t.loc[1, "costes_p"] < 0.05
    assert abs(t.loc[2, "pearson"]) < 0.3


def test_object_colocalization():
    numbers, cells = run("object_colocalization", channel_a="icp8", channel_b="marker", region="nucleus")
    c = cells.set_index("label")
    assert c.loc[1, "fraction_colocalized"] == 1.0 and c.loc[2, "n_b"] == 0
    assert numbers["pct_a_colocalized"] == 60.0  # (3 of 5)


def test_localization_dapi_is_nuclear():
    numbers, table = run("localization", channel="dapi", ring_px=6)
    assert numbers["median_fraction_nuclear"] > 0.9 and (table.nc_ratio > 5).all()


def test_radial_profile_and_spot_positions():
    numbers, table = run("radial_profile", channel="dapi", ring_px=6)
    assert table.distance_px.min() < 0 < table.distance_px.max() and numbers["cells"] == 2
    numbers, pos = run("spot_positions", channel="icp8")
    assert numbers["spots"] == 5 and numbers["pct_in_nucleus"] == 100.0
