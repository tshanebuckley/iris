"""Widgets for marimo notebooks (anywidget): the image with recap's outlines, linked to results.

    from recap import widgets
    view = mo.ui.anywidget(widgets.image_view(ctx, values=per_nucleus.set_index("label")["mean"],
                                              points=spots))
    view                                  # the image, nuclei coloured by their value, spots on top
    view.value["selected"]                # (another cell) the nucleus last clicked: its label, 0 = none

Clicking a nucleus selects it (the widget's `selected`), so other cells can show its row, its
profile, or anything computed for it: the way an analysis's results connect to the image and to
custom analyses. Works in marimo (mo.ui.anywidget) and Jupyter.
"""

from __future__ import annotations

import base64
import io

import anywidget
import numpy as np
import pandas as pd
import traitlets

_ESM = r"""
function render({ model, el }) {
  const wrap = document.createElement("div");
  wrap.style.position = "relative";
  wrap.style.display = "inline-block";
  wrap.style.maxWidth = "100%";
  const img = document.createElement("img");
  const over = document.createElement("img");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const e of [img, over]) { e.style.width = "100%"; e.style.display = "block"; e.draggable = false; }
  over.style.position = "absolute"; over.style.left = "0"; over.style.top = "0"; over.style.pointerEvents = "none";
  svg.style.position = "absolute"; svg.style.left = "0"; svg.style.top = "0"; svg.style.width = "100%";
  svg.style.height = "100%"; svg.style.pointerEvents = "none";
  const info = document.createElement("div");
  info.style.font = "12px sans-serif"; info.style.marginTop = "4px";
  wrap.append(img, over, svg);
  el.append(wrap, info);
  function draw() {
    img.src = model.get("image");
    over.src = model.get("overlay");
    const [h, w] = model.get("shape");
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    svg.innerHTML = "";
    for (const [x, y, colour] of model.get("points")) {
      const c = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      c.setAttribute("cx", x); c.setAttribute("cy", y); c.setAttribute("r", Math.max(w, h) / 250);
      c.setAttribute("fill", "none"); c.setAttribute("stroke", colour || "red");
      c.setAttribute("stroke-width", Math.max(w, h) / 900);
      svg.append(c);
    }
    info.textContent = model.get("caption");
  }
  img.addEventListener("click", (ev) => {
    const r = img.getBoundingClientRect();
    const [h, w] = model.get("shape");
    const x = Math.floor((ev.clientX - r.left) / r.width * w);
    const y = Math.floor((ev.clientY - r.top) / r.height * h);
    model.set("click", [x, y]);
    model.save_changes();
  });
  model.on("change", draw);
  draw();
}
export default { render };
"""


def _png(rgb: np.ndarray) -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _colours(values: pd.Series, cmap: str) -> dict[int, tuple[int, int, int]]:
    import matplotlib

    v = pd.to_numeric(values, errors="coerce").dropna()
    if v.empty:
        return {}
    lo, hi = float(v.min()), float(v.max())
    cm = matplotlib.colormaps[cmap]
    span = hi - lo or 1.0
    return {int(k): tuple(int(255 * c) for c in cm((x - lo) / span)[:3]) for k, x in v.items()}


class ImageView(anywidget.AnyWidget):
    """The image with an overlay and points; `selected` is the label under the last click."""

    _esm = _ESM
    image = traitlets.Unicode("").tag(sync=True)
    overlay = traitlets.Unicode("").tag(sync=True)
    shape = traitlets.List([1, 1]).tag(sync=True)
    points = traitlets.List([]).tag(sync=True)
    caption = traitlets.Unicode("").tag(sync=True)
    click = traitlets.List([]).tag(sync=True)
    selected = traitlets.Int(0).tag(sync=True)
    selected_value = traitlets.Float(allow_none=True, default_value=None).tag(sync=True)

    def __init__(self, labels: np.ndarray, values: dict | None = None, **kw):
        super().__init__(**kw)
        self._labels = np.asarray(labels)
        self._values = values or {}

    @traitlets.observe("click")
    def _clicked(self, change) -> None:
        if len(change["new"]) == 2:
            x, y = change["new"]
            h, w = self._labels.shape
            lab = int(self._labels[min(max(y, 0), h - 1), min(max(x, 0), w - 1)])
            self.selected = lab
            v = self._values.get(lab)
            self.selected_value = None if v is None or pd.isna(v) else float(v)
            self.caption = f"nucleus {lab}" + (f": {v:.4g}" if self.selected_value is not None else "") if lab else ""


def image_view(ctx, values: pd.Series | dict | None = None, points: pd.DataFrame | None = None,
               cmap: str = "viridis", vrc_colours: bool = True, outline_px: int = 1,
               colours: dict | None = None, caption: str | None = None) -> ImageView:  # fmt: skip
    """The image (a context from recap.notebook_data.image_context) with its nuclei outlined:
    coloured by `values` (label -> number, e.g. each nucleus's ICP8 mean) if given, or by
    `colours` (label -> (r, g, b), e.g. by cell type), else ICP8+ magenta / ICP8- cyan; `points` (a
    table with x, y, optional colour) drawn on top; `caption` replaces the default one."""
    from skimage.segmentation import find_boundaries

    from recap import notebook_data as nd
    from recap import quantify as q

    labels = ctx.require_labels()
    rgb = (np.clip(nd.composite(ctx), 0, 1) * 255).astype(np.uint8)
    edge = find_boundaries(labels, mode="inner")
    if outline_px > 1:
        from scipy import ndimage as ndi

        edge = ndi.binary_dilation(edge, iterations=outline_px - 1) & (labels > 0)
    over = np.zeros((*labels.shape, 4), np.uint8)
    if colours is not None:
        series = pd.Series(dtype=float)
        caption = caption or "nuclei coloured by group; click one"
    elif values is not None:
        series = pd.Series(values)
        colours = _colours(series, cmap)
        caption = caption or f"nuclei coloured by value ({cmap}: low to high); click one"
    else:
        series = pd.Series(dtype=float)
        vrc = q.vrc_status(labels, ctx.table, ctx.vrc_marks) if vrc_colours else {}
        colours = {k: ((255, 0, 255) if v else (0, 255, 255)) for k, v in vrc.items()}
        caption = caption or "ICP8+ magenta, ICP8- cyan; click a nucleus"
    lut = np.zeros((int(labels.max()) + 1, 4), np.uint8)
    lut[1:] = (255, 255, 255, 255)
    for k, c in colours.items():
        if 0 < k < len(lut):
            lut[k] = (*c, 255)
    over[edge] = lut[labels[edge]]
    pts = []
    if points is not None and len(points):
        col = points["colour"] if "colour" in points else pd.Series(["red"] * len(points), index=points.index)
        pts = [[float(x), float(y), str(c)] for x, y, c in zip(points["x"], points["y"], col, strict=True)]
    return ImageView(labels, values=series.to_dict(), image=_png(rgb), overlay=_png(over),
                     shape=list(labels.shape), points=pts, caption=caption)  # fmt: skip
