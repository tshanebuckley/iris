"""npc-neurons on a synthetic image whose answer is known: two nuclei with a ring of marker
around them (NPCs), two without (neurons), one of which has a speck of marker on one side."""

from pathlib import Path

import numpy as np
import pandas as pd

from recap.modules.testing import load_module_under_test

MODULE = load_module_under_test(Path(__file__).resolve().parents[1])
CENTRES = {1: (40, 40), 2: (40, 120), 3: (120, 40), 4: (120, 120)}  # 1, 2: NPCs; 3, 4: neurons


def _image():
    h = w = 160
    yy, xx = np.mgrid[:h, :w]
    labels = np.zeros((h, w), np.int32)
    rng = np.random.default_rng(1)
    ch = rng.normal(5, 1, (3, h, w))  # 0 DAPI, 1 ICP8, 2 marker
    for lb, (cy, cx) in CENTRES.items():
        r = np.hypot(yy - cy, xx - cx)
        labels[r < 15] = lb
        ch[0][r < 15] += 100
        if lb in (1, 2):
            ch[2][(r >= 15) & (r < 26)] += 120  # a cell body of marker all round
    ch[2][(np.hypot(yy - 120, xx - 140) < 3)] += 200  # a speck beside neuron 4
    ch[1][labels == 1] += 50  # ICP8 in NPC 1 (ICP8+)
    ch[1][labels == 3] += 30  # and in neuron 3 (ICP8+)
    return ch, labels


class Ctx:
    def __init__(self, params=None):
        self.channels, self.labels = _image()
        self.params, self.name, self.cfg = params, "synthetic.tif", None
        self.table = pd.DataFrame({"label": [1, 2, 3, 4], "icp8_pos": [True, False, True, False]})
        self.vrc_marks = {}

    def channel(self, role):
        return self.channels[int({"dapi": 0, "icp8": 1, "marker": 2, "vimentin": 2}.get(role, role))]

    def require_labels(self):
        return self.labels


def test_npcs_and_neurons_by_vrc_status():
    numbers, table = MODULE.analyses["npc_neurons"].fn(Ctx())
    types = dict(zip(table["label"], table["cell_type"], strict=True))
    assert types == {1: "NPC", 2: "NPC", 3: "neuron", 4: "neuron"}  # (the speck does not make 4 an NPC)
    assert numbers["npc"] == 2 and numbers["neuron"] == 2
    assert (numbers["npc_icp8_pos"], numbers["npc_icp8_neg"]) == (1, 1)
    assert (numbers["neuron_icp8_pos"], numbers["neuron_icp8_neg"]) == (1, 1)
    assert numbers["pct_icp8_pos_of_npc"] == 50.0 and numbers["pct_npc_of_icp8_pos"] == 50.0
    assert set(table["group"]) == {"NPC ICP8+", "NPC ICP8-", "neuron ICP8+", "neuron ICP8-"}
    assert table.set_index("label").loc[1, "surround"] == 1.0 and table.set_index("label").loc[4, "surround"] < 0.5


def test_a_persons_marks_come_first_and_options_change_the_call():
    ctx = Ctx()
    ctx.vrc_marks = {2: True}
    numbers, _ = MODULE.analyses["npc_neurons"].fn(ctx)
    assert numbers["npc_icp8_pos"] == 2
    opts = MODULE.analyses["npc_neurons"].options({"threshold": "1000"})  # nothing is marker-positive
    numbers, _ = MODULE.analyses["npc_neurons"].fn(Ctx(opts))
    assert numbers["npc"] == 0 and numbers["neuron"] == 4


def test_icp8_by_cell_type():
    numbers, per = MODULE.analyses["icp8_by_cell_type"].fn(Ctx())
    assert numbers["npc_icp8_pos_n"] == 1 and numbers["npc_icp8_pos_mean"] > numbers["npc_icp8_neg_mean"] + 40
    assert numbers["neuron_icp8_pos_mean"] > numbers["neuron_icp8_neg_mean"] + 20
    assert set(per.columns) >= {"label", "mean", "cell_type", "icp8_pos", "group"}
