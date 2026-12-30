"""An image's stains are chosen by a person, never guessed (IRIS 7): not from the file's name, not
from what the file calls its channels, not from iris.yaml. Until then the image is not counted."""

import numpy as np
import pytest
import tifffile

from conftest import make_synthetic
from helpers import make_ws, run_cli
from iris.errors import IrisError
from iris.runner import run_workspace
from iris.workspace import Workspace

pytestmark = pytest.mark.real_channels


def _ws(synth_dir):
    make_ws(synth_dir)
    ws = Workspace(synth_dir)
    ws.scan()
    return ws, {r["name"]: r["sha256"] for r in ws.status()}


def test_an_image_is_counted_only_once_a_person_chose_its_channels(synth_dir):
    ws, sha = _ws(synth_dir)
    assert set(ws.channels_chosen(list(sha.values())).values()) == {False}
    assert all(r["stains"] is None and not r["channels_ok"] for r in ws.status())
    with pytest.raises(IrisError, match="Nobody has said which channel holds which stain for: img1.tif, img2.tif"):
        run_workspace(ws)
    r = run_cli("run", synth_dir)
    assert r.exit_code != 0 and "iris channels IMAGE dapi=N icp8=M" in r.output
    # chosen for two of them: those are counted, the others are named and left
    said = ws.set_stains([sha["img1.tif"], sha["img2.tif"]], {"DAPI": 0, "icp8": 1}, by="ana")
    assert said[0].startswith("img1.tif: DAPI 0, ICP8 1") and ws.unchosen(list(sha.values())) == [
        "img3.tif", "img4.tif", "img5.tif", "img6.tif"]  # fmt: skip
    res = run_workspace(ws)
    assert res.status == "completed"
    rows = {r["name"]: r for r in ws.status()}
    assert (
        rows["img1.tif"]["state"] == rows["img2.tif"]["state"] == "up to date"
        and rows["img3.tif"]["state"] == "not run"
    )
    assert rows["img1.tif"]["stains"] == "dapi, icp8" and rows["img3.tif"]["stains"] is None
    with pytest.raises(IrisError, match="img3.tif"):  # (asked for by name: refused, not skipped)
        run_workspace(ws, [ws.image_path(sha["img3.tif"])])
    # an image counted before (IRIS 6 and earlier) keeps the channels it was counted with
    assert ws.channels_chosen([sha["img1.tif"]]) == {sha["img1.tif"]: True}


def test_what_the_file_calls_its_channels_is_not_its_stains(synth_dir):
    from iris import stains

    named = synth_dir / "data" / "DAPI_ICP8_vimentin.tif"  # (its name says nothing either)
    tifffile.imwrite(named, make_synthetic(seed=9), imagej=True, metadata={"axes": "CYX", "Labels": ["ICP8", "DAPI"]})
    ws, sha = _ws(synth_dir)
    row = next(r for r in ws.status() if r["name"] == named.name)
    assert stains.file_info(ws.image_path(row["sha256"]))["channels"] == ["ICP8", "DAPI"]
    assert stains.of_image(ws, row)["key"] == "Unknown" and row["stains"] is None
    assert ws.unchosen([row["sha256"]]) == [named.name]


def test_iris_channels_on_the_command_line(synth_dir):
    ws, sha = _ws(synth_dir)
    one, two = ws.image_path(sha["img1.tif"]), ws.image_path(sha["img2.tif"])
    r = run_cli("channels", one)
    assert r.exit_code == 0 and "img1.tif: ? (not chosen: not counted yet)" in r.output
    assert run_cli("channels", one, "dapi=0").exit_code != 0  # (icp8 is needed too)
    assert "own channel" in run_cli("channels", one, "dapi=0", "icp8=0").output
    assert "has 2 channel" in run_cli("channels", one, "dapi=0", "icp8=1", "map2=2").output
    r = run_cli("channels", one, two, "dapi=1", "icp8=0", "--by", "ana", "--reason", "exported swapped")
    assert r.exit_code == 0 and "Chosen for 2 image(s)" in r.output
    inp = Workspace(synth_dir).resolve(sha["img1.tif"]).cfg.input
    assert (inp.dapi_channel, inp.vrc_channel) == (1, 0)
    assert "img1.tif: dapi, icp8" in run_cli("channels", one).output
    assert run_cli("run", synth_dir, "-i", one).exit_code == 0


def test_stain_names_are_registered_when_saved_and_offered_next_time(synth_dir):
    three = synth_dir / "data" / "three.tif"
    a = make_synthetic(seed=3)
    tifffile.imwrite(three, [a[0], a[1], a[1]])
    ws, sha = _ws(synth_dir)
    assert ws.markers() == ["dapi", "icp8"]
    with pytest.raises(IrisError, match="lower-case"):
        ws.set_stains([sha["three.tif"]], {"dapi": 0, "icp8": 1, "two words": 2})
    with pytest.raises(IrisError, match="one of the other stains"):
        ws.set_stains([sha["three.tif"]], {"dapi": 0, "icp8": 1, "map2": 2}, marker="vimentin")
    assert ws.markers() == ["dapi", "icp8"]  # (nothing is registered by a choice that was not saved)
    ws.set_stains([sha["three.tif"]], {"dapi": 0, "icp8": 1, "Vimentin": 2}, marker="vimentin", by="ana")
    inp = ws.resolve(sha["three.tif"]).cfg.input
    assert (
        inp.stains == {"vimentin": 2} and inp.neuron_channel == 2 and inp.stain_list() == ["dapi", "icp8", "vimentin"]
    )
    assert Workspace(synth_dir).markers() == ["dapi", "icp8", "vimentin"]
    ws.set_stains([sha["three.tif"]], {"dapi": 0, "icp8": 1, "map2": 2}, by="ana")  # (changed: no marker mask now)
    assert ws.resolve(sha["three.tif"]).cfg.input.neuron_channel is None
    assert ws.markers() == ["dapi", "icp8", "map2", "vimentin"]  # (a name once used stays in the list)


def test_the_channels_dialog_shows_each_channel_with_a_question_mark_until_chosen(synth_dir, monkeypatch):
    pytest.importorskip("qtpy")
    from qtpy.QtWidgets import QApplication, QDialogButtonBox

    from iris.gui import common, dialogs

    app = QApplication.instance() or QApplication([])  # noqa: F841
    three = synth_dir / "data" / "three.tif"
    a = make_synthetic(seed=3).astype("uint16")
    tifffile.imwrite(
        three, np.stack([a[0], a[1], a[1]]), imagej=True, metadata={"axes": "CYX", "Labels": ["DAPI", "ICP8", "Vim"]}
    )
    ws, sha = _ws(synth_dir)
    ws.register_markers(["map2"])
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: "ana")
    d = dialogs.ChannelsDialog(ws, [sha["three.tif"], sha["img1.tif"]])
    save = d.buttons.button(QDialogButtonBox.StandardButton.Save)
    # every channel is "?" (the file's own names are a hint in the preview's tooltip, and choose nothing)
    # Save can always be pressed (greyed out it looked the same and a click did nothing): with
    # something missing it says what, in a window of its own, and saves nothing
    told = []
    monkeypatch.setattr(dialogs.messages, "warning", lambda parent, title, text, *a, **k: told.append(text))
    assert [b.currentText() for b in d.picks] == ["?", "?", "?"] and save.isEnabled()
    save.click()
    assert len(told) == 1 and "dapi and icp8" in told[0] and not d.result() and "Cannot be saved yet" in save.toolTip()
    assert set(ws.channels_chosen([sha["three.tif"]]).values()) == {False}
    assert [c.text() for c in d.captions] == [f"channel {i}: <b>?</b>" for i in range(3)]
    assert [d.picks[0].itemText(i) for i in range(d.picks[0].count())] == ["?", "None", "dapi", "icp8", "map2"]
    tips = [w.toolTip() for w in d.thumbs.findChildren(type(d.captions[0])) if "of the file" in w.toolTip()]
    assert len(tips) == 3 and "The file calls it: Vim (not used to choose the stain)" in tips[2]
    assert "dapi and icp8" in d.note.text() and not hasattr(d, "marker")  # (the marker mask: the Image page's list)
    d.picks[0].setCurrentText("dapi")
    assert "icp8" in d.note.text() and "dapi" not in d.note.text().split(":")[0]
    d.picks[1].setCurrentText("dapi")
    assert "more than one channel" in d.note.text()
    save.click()
    assert "more than one channel" in told[-1] and not d.result()
    d.picks[1].setCurrentText("icp8")
    # every channel is said before it is saved: one that was not stained is None, not left at "?"
    assert d.note.text() == "Channel 2: choose its stain, or None if it was not stained." and not d._check()
    d.picks[2].setCurrentText("None")
    assert not d.note.text() and d.stains() == {"dapi": 0, "icp8": 1}  # (channel 2: not used)
    assert d.captions[2].text() == "channel 2: <b>None</b>" and save.toolTip() == d.SAVE_TIP
    d.picks[2].setEditText("Two Words")
    assert "lower-case" in d.note.text() and not d._check()
    d.picks[2].setEditText("Vimentin")  # (typed: a new name)
    assert d._check() and d.captions[2].text() == "channel 2: <b>vimentin</b>" and len(told) == 2
    assert d.marker_stain() is None  # (a new choice has no marker mask: it is ticked on the Image page)
    assert "vimentin" not in ws.markers()  # (registered on save, not before)
    d._accept()  # (one of the selected images has no channel 2: said, and nothing is saved)
    assert not d.result() and "Not saved: img1.tif has 2 channel" in d.note.text() and "vimentin" not in ws.markers()
    d.shas = [sha["three.tif"]]
    # Save never asks anything and never does nothing: the name is shown in the dialog (changed with
    # its button), and whatever stops the save is said. (Save used to ask for the name in a window of
    # its own; closed or not seen, Save then did nothing, without a word.)
    asked = []
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: asked.append(ask) or "ana")
    assert "chosen by <b>" in d.by_label.text() and d.by
    d.by_btn.click()
    assert asked == [True] and d.by == "ana" and d.by_label.text() == "Recorded as chosen by <b>ana</b>"
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: None)  # (the question closed: as it was)
    d.by_btn.click()
    assert d.by == "ana"

    def locked(*a, **k):
        raise PermissionError(13, "Permission denied: iris.yaml")

    real = type(ws).set_stains
    monkeypatch.setattr(type(ws), "set_stains", locked)
    save.click()  # (a real click on Save, with a failure IRIS does not expect)
    assert not d.result() and d.note.text().startswith("Not saved: PermissionError") and "iris.log" in d.note.text()
    monkeypatch.setattr(type(ws), "set_stains", real)
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: pytest.fail("Save asked for the name"))
    save.click()
    assert d.result() and "vimentin" in ws.markers()
    with ws.session() as s:
        from iris.db import ReviewRow

        assert s.get(ReviewRow, (sha["three.tif"], ws.CHANNELS)).approved_by == "ana"
    assert ws.channels_confirmed([sha["three.tif"]]) == {sha["three.tif"]: True}
    inp = ws.resolve(sha["three.tif"]).cfg.input
    assert (inp.dapi_channel, inp.vrc_channel, inp.neuron_channel, inp.stains) == (0, 1, None, {"vimentin": 2})
    # the marker mask is one of the things to run (the Image page's list, iris.plan): chosen there, it
    # is kept when the stains are saved again, for as long as its stain is still chosen
    from iris import plan

    plan.set(ws, sha["three.tif"], methods=[*plan.get(ws, sha["three.tif"])["methods"], "marker:vimentin"])
    assert ws.resolve(sha["three.tif"]).cfg.input.neuron_channel == 2
    # opened again: what the person chose is shown, and the new name is in every list
    d2 = dialogs.ChannelsDialog(ws, [sha["three.tif"]])
    assert [b.currentText() for b in d2.picks] == ["dapi", "icp8", "vimentin"] and d2.marker_stain() == "vimentin"
    assert d2.picks[0].itemText(0) == "None"  # (chosen before: no "?", a channel without a stain says None)
    d2.picks[2].setCurrentText("None")
    assert d2._check() and d2.marker_stain() is None  # (its stain is gone: so is the marker mask)
    d2.picks[2].setCurrentText("vimentin")
    assert d2.marker_stain() == "vimentin"
    assert "vimentin" in [d2.picks[0].itemText(i) for i in range(d2.picks[0].count())]


def test_the_stains_a_slide_was_stained_for_are_offered_first_and_in_bold(synth_dir, monkeypatch):
    """What arrived over the link is a hint, never the choice (IRIS 7): the `stained_for` names
    iris.metadata_io writes from a labdomain document go to the top of every channel's list and are
    shown in bold, in the order the metadata gives them and lower-cased, with a name this workspace
    has never used kept so a new stain is offered too. Every channel still starts at "?"."""
    pytest.importorskip("qtpy")
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QApplication

    from iris.gui import common, dialogs

    app = QApplication.instance() or QApplication([])  # noqa: F841
    ws, sha = _ws(synth_dir)
    ws.register_markers(["vimentin"])
    assert "sox2" not in ws.markers()  # (the slide names a stain this workspace has never used)
    ws.set_metadata([sha["img1.tif"]], "image", {"stained_for": "SOX2, Map2"})
    monkeypatch.setattr(common, "counter_name", lambda parent, ask=False: "ana")

    d = dialogs.ChannelsDialog(ws, [sha["img1.tif"]])
    for box in d.picks:  # (every channel's list, not just the first)
        items = [box.itemText(i) for i in range(box.count())]
        bold = [t for i, t in enumerate(items) if (f := box.itemData(i, Qt.ItemDataRole.FontRole)) and f.bold()]
        assert items[:4] == ["?", "None", "sox2", "map2"]  # the order the metadata gave, lower-cased, above the rest
        assert sorted(items[4:]) == sorted(n for n in ws.markers() if n != "map2")
        assert bold == ["sox2", "map2"]  # bold marks what the slide says; "?" and the rest are not
    assert [b.currentText() for b in d.picks] == ["?"] * len(d.picks)  # a hint chooses nothing

    # an image the link said nothing about: the list is the workspace's own, in its own order, none bold
    d2 = dialogs.ChannelsDialog(ws, [sha["img2.tif"]])
    plain = [d2.picks[0].itemText(i) for i in range(d2.picks[0].count())]
    assert plain == ["?", "None"] + ws.markers()
    assert not [i for i in range(len(plain)) if d2.picks[0].itemData(i, Qt.ItemDataRole.FontRole)]


def test_none_is_not_a_stain_name(synth_dir):
    """The channels window calls a channel without a stain None; `iris channels ... none=2` made a
    stain of that name, which that window then took for no stain."""
    make_ws(synth_dir)
    ws = Workspace(synth_dir)
    sha = ws.status()[0]["sha256"]
    with pytest.raises(IrisError, match="none is not a stain's name"):
        ws.set_stains([sha], {"dapi": 0, "icp8": 1, "None": 2})
    ws.register_markers(["none", "map2"])  # (a name an earlier IRIS kept: not offered)
    assert "none" not in ws.markers() and "map2" in ws.markers()


def test_saving_the_stains_of_several_images_leaves_each_its_own_marker_mask(tmp_path):
    """The channels window does not ask for the marker mask: saved for several images at once, the
    first one's (often none) became every image's, and a marker mask was gone without a word."""
    pytest.importorskip("qtpy")
    from qtpy import QtWidgets

    from iris.gui import dialogs

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    for n in ("a", "b", "c"):
        tifffile.imwrite(tmp_path / f"{n}.tif", np.random.default_rng(ord(n)).integers(0, 9000, (3, 64, 64), np.uint16))
    ws = Workspace(make_ws(tmp_path))
    ws.scan()
    shas = {r["name"]: r["sha256"] for r in ws.status()}
    a, b, c = (shas[f"{n}.tif"] for n in "abc")
    all_three = {"dapi": 0, "icp8": 1, "vimentin": 2}
    ws.set_stains([b], all_three, "vimentin")
    ws.set_stains([c], all_three)

    def marker():
        return [ws.resolve(sha).cfg.input.neuron_channel for sha in (a, b, c)]

    assert marker() == [None, 2, None]
    d = dialogs.ChannelsDialog(ws, [a, b, c])  # (a: nobody chose its stains yet)
    for box, name in zip(d.picks, all_three, strict=True):
        box.setCurrentText(name)
    d._accept()
    assert marker() == [None, 2, None] and all(ws.channels_chosen([a, b, c]).values())
    d2 = dialogs.ChannelsDialog(ws, [b, a, c])  # (the image with a marker first: the others get none)
    d2._accept()
    assert marker() == [None, 2, None]
    d2 = dialogs.ChannelsDialog(ws, [a, b, c])
    d2.picks[2].setCurrentText("None")
    d2._accept()
    assert marker() == [None, None, None]  # (its stain is gone)
    with pytest.raises(IrisError, match="one of the other stains"):
        ws.set_stains([a, b], all_three, {a: None, b: "map2"})
