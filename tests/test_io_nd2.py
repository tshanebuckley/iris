"""Nikon ND2 images: read like TIFFs, as (channel, y, x), a Z stack projected; a file with several
time points or positions, and a missing `nd2` package, say what to do.

The `nd2` package reads real ND2 files (IRIS installs it); ND2 files cannot be written, so these
tests use a stand-in for it, and real ones are checked by hand (test plan: US-57).
"""

import sys
import types

import numpy as np
import pytest

from iris.errors import IrisError
from iris.io import load_channels, nd2_channels, nd2_info


def fake_nd2(monkeypatch, array, sizes, channels=(), um=None):
    """A stand-in for the nd2 package: one file, with what IRIS asks it for."""

    class File:
        def __init__(self, path):
            self.path, self.sizes = path, sizes

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        @property
        def dtype(self):
            return array.dtype

        def asarray(self):
            return array

        @property
        def metadata(self):
            chans = [types.SimpleNamespace(channel=types.SimpleNamespace(name=n)) for n in channels]
            return types.SimpleNamespace(channels=chans)

        def voxel_size(self):
            return types.SimpleNamespace(x=um, y=um, z=um)

    mod = types.ModuleType("nd2")
    mod.ND2File = File
    monkeypatch.setitem(sys.modules, "nd2", mod)
    return mod


def test_an_nd2_file_is_read_like_a_tiff(tmp_path, monkeypatch):
    f = tmp_path / "day79.nd2"
    f.write_bytes(b"ND2")
    a = np.zeros((2, 5, 20, 30), np.uint16)  # C, Z, Y, X
    a[1, 3, 4, 5] = 700
    fake_nd2(monkeypatch, a, {"C": 2, "Z": 5, "Y": 20, "X": 30}, ("DAPI", "ICP8"), um=0.203)
    img = load_channels(f)
    assert img.shape == (2, 20, 30) and img.dtype == np.float32
    assert img[1, 4, 5] == 700  # the brightest pixel of the Z column
    assert load_channels(f, exclude=[(0, 10, 0, 30)])[1].max() == 0  # (excluded regions blanked, as TIFFs)
    assert nd2_info(f) == {"channels": ["DAPI", "ICP8"], "colours": ["", ""], "pixel_size_um": 0.203}


def test_nd2_axes_become_channel_y_x():
    assert nd2_channels(np.zeros((3, 4, 40, 50)), {"C": 3, "Z": 4, "Y": 40, "X": 50}).shape == (3, 40, 50)
    assert nd2_channels(np.zeros((4, 3, 40, 50)), {"Z": 4, "C": 3, "Y": 40, "X": 50}).shape == (3, 40, 50)
    assert nd2_channels(np.zeros((40, 50)), {"Y": 40, "X": 50}).shape == (1, 40, 50)  # one channel
    assert nd2_channels(np.zeros((40, 50)), {"T": 1, "C": 1, "Y": 40, "X": 50}).shape == (1, 40, 50)
    with pytest.raises(IrisError, match="3 time points.*Export them as separate images"):
        nd2_channels(np.zeros((3, 2, 40, 50)), {"T": 3, "C": 2, "Y": 40, "X": 50}, "t.nd2")
    with pytest.raises(IrisError, match="4 stage positions"):
        nd2_channels(np.zeros((4, 2, 40, 50)), {"P": 4, "C": 2, "Y": 40, "X": 50}, "p.nd2")
    with pytest.raises(IrisError, match="without Y and X"):
        nd2_channels(np.zeros((4, 2)), {"C": 4, "Z": 2}, "x.nd2")


def test_without_the_nd2_package_the_message_says_what_to_do(tmp_path, monkeypatch):
    f = tmp_path / "day79.nd2"
    f.write_bytes(b"ND2")
    monkeypatch.setitem(sys.modules, "nd2", None)  # (an import of it raises)
    with pytest.raises(IrisError, match="needs the `nd2` package"):
        load_channels(f)
    assert nd2_info(f) == {}  # (the names are a nicety: no package, no error)


def test_nd2_files_are_images_of_a_workspace(tmp_path_factory, monkeypatch, synth_dir):
    """The whole way in: Add images, a rescan and the file dialog's filter all take .nd2 files."""
    from iris.gui.dialogs import file_channel_names
    from iris.workspace import IMAGE_SUFFIXES, Workspace, image_files_in

    assert ".nd2" in IMAGE_SUFFIXES
    a = np.zeros((2, 16, 16), np.uint16)
    a[0] = 300
    fake_nd2(monkeypatch, a, {"C": 2, "Y": 16, "X": 16}, ("DAPI", "ICP8"))
    nd2_file = tmp_path_factory.mktemp("incoming") / "day79_04.nd2"  # (outside the workspace)
    nd2_file.write_bytes(b"ND2")
    assert image_files_in([nd2_file.parent]) == [nd2_file]
    ws = Workspace(synth_dir)
    ws.scan()
    res = ws.add_images([nd2_file], batch=None)
    assert len(res.added) == 1
    row = next(r for r in ws.status() if r["name"] == "day79_04.nd2")
    assert row["size"] == "16x16x2" and load_channels(ws.image_path(row["sha256"])).shape == (2, 16, 16)
    # what the file calls its channels is a hint beside each preview, never the image's stains
    assert file_channel_names(ws.image_path(row["sha256"]), 2) == ["DAPI", "ICP8"]
