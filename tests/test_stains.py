"""Stains: each image's channels are named, and what fits an image (counting methods, analyses)
goes by its stains."""

import pytest
import yaml

from helpers import make_ws, run_cli
from recap import notebook_data as nd
from recap.config import InputConfig
from recap.modules.manager import ModuleManager


def test_an_images_stains_come_from_its_channel_settings():
    inp = InputConfig(dapi_channel=2, vrc_channel=1, neuron_channel=0, stains={"Vimentin": 0, "map2": 3})
    assert inp.stain_channels() == {"dapi": 2, "icp8": 1, "vrc": 1, "marker": 0, "vimentin": 0, "map2": 3}
    assert inp.stain_list() == ["dapi", "icp8", "vimentin", "map2"]
    assert InputConfig(neuron_channel=2).stain_list() == ["dapi", "icp8", "marker"]  # (a marker with no name)
    for bad in ({"dapi": 0}, {"two words": 2}, {"x": -1}):
        with pytest.raises(ValueError):
            InputConfig(stains=bad)


def test_methods_and_analyses_are_offered_by_the_images_stains(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    mm = ModuleManager(synth_dir)
    mm.add("builtin:npc-neurons")
    ws = nd.find_workspace(str(synth_dir))
    rows = ws.status()
    sha = rows[0]["sha256"]
    assert rows[0]["stains"] == "dapi, icp8" and "stains" in nd.images(ws).columns
    fits = mm.fits(ws, sha)
    assert fits["stains"] == ["dapi", "icp8"] and fits["methods"] == {"hsv1-nuclei": None}
    assert fits["analyses"][("quantify", "icp8_signal")] is None
    why = fits["analyses"][("npc-neurons", "npc_neurons")]
    assert "needs vimentin" in why and "this image has dapi, icp8" in why
    assert "needs marker" in fits["analyses"][("quantify", "colocalization")]
    r = mm.readiness(ws, "npc-neurons", "npc_neurons", [sha])[0]
    assert not r.ready and "it has no vimentin stain" in r.message() and r.fix == "settings"
    # (the synthetic images have two channels: a stain named on a channel they lack does not count)
    said = ws.set_channels([sha], "workspace", 0, 1, None, stains={"vimentin": 5})
    assert "stains: dapi, icp8, vimentin" in said[0]
    assert "needs vimentin" in mm.fits(ws, sha)["analyses"][("npc-neurons", "npc_neurons")]
    ws.set_channels([sha], "workspace", 0, 1, None, stains={"vimentin": 1})  # (ICP8 stands in for it here)
    doc = yaml.safe_load((synth_dir / "recap.yaml").read_text(encoding="utf-8"))
    assert doc["input"]["stains"] == {"vimentin": 1}
    assert {r["state"] for r in ws.status()} == {"up to date"}  # (naming a stain changes no count)
    assert mm.fits(ws, sha)["analyses"][("npc-neurons", "npc_neurons")] is None
    out = mm.run_analysis(ws, "npc-neurons", "npc_neurons", [sha])[0]
    assert out["numbers"]["nuclei"] == 4 and out["params"]["channel"] == "vimentin"
