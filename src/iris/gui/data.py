"""What the app shows: one image's channels and the masks a previous run saved for it.

No Qt or napari here, so this part is tested on every system without a display.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import tifffile

from iris.config import PipelineConfig
from iris.errors import ConfigError, IrisError
from iris.io import load_channels

# Workspace opened when `iris gui` gets none and none was used before: the day-79 organoid image.
EXAMPLE_WORKSPACE = Path("examples")


@dataclass
class ImageView:
    """Everything one napari window needs for one image."""

    image: Path
    channels: dict[str, tuple[np.ndarray, str]]  # layer name -> (2D array, napari colormap)
    labels: np.ndarray | None  # counted nuclei (`*_labels.tif`), editable
    excluded: np.ndarray | None  # nuclei removed by the filters (`*_excluded_labels.tif`)
    labels_path: Path | None  # where the mask comes from
    messages: list[str] = field(default_factory=list)  # shown to the user in the window
    sha256: str | None = None
    edited: bool = False  # labels are a hand-edited mask (else the program's)
    icp8_pos: list[int] | None = None  # the mask's ICP8+ / ICP8- nuclei (None: not known, e.g. invalid settings)
    icp8_neg: list[int] | None = None
    vrc: np.ndarray | None = None  # the VRC mask that goes with labels (each VRC under its nucleus's label)
    under: np.ndarray | None = None  # the parts of nuclei hidden beneath others (iris.overlap)
    marker: np.ndarray | None = None  # the marker mask (e.g. Vimentin), bool
    marker_name: str = "marker"  # what the marker stain is called


def project_root() -> Path:
    """The IRIS folder (with pixi.toml) for an editable install, else the current folder."""
    here = Path(__file__).resolve()
    for d in here.parents:
        if (d / "pixi.toml").is_file() and (d / "src" / "iris").is_dir():
            return d
    return Path.cwd()


def example_workspace() -> Path | None:
    for base in (Path.cwd(), project_root()):
        if (base / EXAMPLE_WORKSPACE / "iris.yaml").is_file():
            return base / EXAMPLE_WORKSPACE
    return None


def named_channels(img: np.ndarray, cfg: PipelineConfig | None) -> dict[str, tuple[np.ndarray, str]]:
    """Channels as napari layers: named by the settings if given (the stains a person chose), else
    channel 0, 1, ... (nothing is guessed: an image whose stains nobody chose has no DAPI or ICP8)."""
    if cfg is None:
        colours = ["red", "green", "blue"] if len(img) == 3 else ["gray", "green", "magenta", "cyan", "yellow"]
        return {f"channel {i}": (img[i], colours[i % len(colours)]) for i in range(len(img))}
    inp = cfg.input
    channels: dict[str, tuple[np.ndarray, str]] = {}
    # the channel numbers are in the names, so a wrong channel in the settings shows at a glance
    if inp.neuron_channel is not None:
        channels[f"marker (ch {inp.neuron_channel})"] = (img[inp.neuron_channel], "red")
    channels[f"ICP8 (ch {inp.vrc_channel})"] = (img[inp.vrc_channel], "green")
    channels[f"DAPI (ch {inp.dapi_channel})"] = (img[inp.dapi_channel], "blue")
    return channels


SAMPLE = 512  # rows and columns looked at for a channel's display brightness


def display_limits(a: np.ndarray) -> tuple[float, float]:
    """The brightness a channel is shown with: its 0.5th to 99.8th percentile, like IRIS's
    normalization. Of a large image an even sample of the pixels is looked at (every channel is
    drawn when an image opens, and sorting all of them took most of that time). For the picture on
    the screen only: nothing is counted with it."""
    step = max(1, min(a.shape[-2:]) // SAMPLE)
    lo, hi = np.percentile(a[..., ::step, ::step], (0.5, 99.8))
    return float(lo), float(hi)


def view_from_workspace(ws, sha: str, cfg: PipelineConfig | None = None) -> ImageView:
    """An image of a workspace with its newest mask (hand-edited if any), excluded nuclei and latest count.
    Channels are named by the image's settings (iris.yaml, its batch, itself)."""
    if cfg is None and ws.has_settings:
        try:
            cfg = ws.resolve(sha).cfg
        except (ValueError, IrisError):
            cfg = None
    path = ws.image_path(sha)
    if path is None or not path.is_file():
        raise ConfigError(f"image file missing: {path}")
    edited, program, excluded = ws.latest_masks(sha)
    mask = edited or program
    img = load_channels(path)
    if cfg is not None and not _channels_fit(cfg, len(img)):
        cfg = None  # (named channel 0, 1, ...; Images > right-click > Set channels... to fix)
    chosen = bool(ws.channels_chosen([sha]).get(sha)) or mask is not None  # (counted before IRIS 7: its run's)
    view = ImageView(
        image=path,
        channels=named_channels(img, cfg if chosen else None),
        labels=tifffile.imread(mask) if mask and mask.is_file() else None,
        excluded=tifffile.imread(excluded) if excluded and excluded.is_file() else None,
        labels_path=mask,
        sha256=sha,
        edited=edited is not None,
    )
    if view.labels is not None and cfg is not None:
        classify_view(view, img, cfg)
        from iris.corrected import vrc_mask

        try:  # (of the mask shown: the latest correction, a draft too, else the method's run)
            view.vrc = vrc_mask(ws, sha, img, cfg, drafts=True)
        except (IrisError, ValueError, OSError, IndexError):
            view.vrc = None
        from iris.corrected import mask_extras

        try:
            view.under, view.marker = mask_extras(ws, sha, img, cfg)
        except (IrisError, ValueError, OSError, IndexError):
            view.under, view.marker = None, None
        for extra in ("under", "marker"):  # (of another size: not this mask's)
            a = getattr(view, extra)
            if a is not None and a.shape[-2:] != view.labels.shape:
                setattr(view, extra, None)
        n = cfg.input.neuron_channel
        view.marker_name = (
            next((k for k, c in cfg.input.stains.items() if c == n), "marker") if n is not None else "marker"
        )
    return view


def _channels_fit(cfg: PipelineConfig, n: int) -> bool:
    inp = cfg.input
    return all(c is None or 0 <= c < n for c in (inp.dapi_channel, inp.vrc_channel, inp.neuron_channel))


def classify_view(view: ImageView, img: np.ndarray, cfg: PipelineConfig) -> None:
    """The infection call for the view's mask (edited or IRIS's), so outlines can show ICP8+ / ICP8-."""
    from iris.explore import classify

    try:
        pos, neg = classify(view.labels, img, cfg)
    except (ValueError, IrisError):
        return
    view.icp8_pos = [int(i) for i in np.unique(pos[pos > 0])]
    view.icp8_neg = [int(i) for i in np.unique(neg[neg > 0])]
