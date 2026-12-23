"""What the Masks step does to the data, without Qt (tested on its own).

A label image edited one nucleus at a time: draw a new one, grow or erase one, delete, split, merge,
move, reshape, set ICP8+ / ICP8-; a VRC mask and a marker mask drawn, erased or deleted; undo. The
page turns mouse clicks and drags into these calls.

A region is what a tool encloses: a closed outline [(y, x), ...] (lasso, polygon, oval: polygon(),
oval()) or a bool image (a brush stroke: stroke(); the wand: wand()). Every call that takes a path
takes either.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from skimage import draw, measure, morphology

from recap import fast

UNDO_STEPS = 30


# ---- regions: what the drawing tools enclose --------------------------------------------------------
def oval(start, end, circle: bool = False, points: int = 72) -> np.ndarray:
    """The outline of the oval in the box dragged from start to end ((y, x) each); circle: the
    largest circle in it, from the start corner."""
    (y0, x0), (y1, x1) = np.asarray(start, float), np.asarray(end, float)
    ry, rx = (y1 - y0) / 2, (x1 - x0) / 2
    if circle:
        r = min(abs(ry), abs(rx))
        ry, rx = np.sign(ry) * r, np.sign(rx) * r
    a = np.linspace(0, 2 * np.pi, points, endpoint=False)
    return np.stack([y0 + ry + abs(ry) * np.sin(a), x0 + rx + abs(rx) * np.cos(a)], axis=1)


def stroke(path, radius: float, shape: tuple[int, int]) -> np.ndarray:
    """What a round brush of this radius (px) covers along a path [(y, x), ...]: a bool image."""
    path = np.asarray(path, float).reshape(-1, 2)
    out = np.zeros(shape, bool)
    if not len(path):
        return out
    r = max(float(radius), 0.5)
    pad = int(np.ceil(r)) + 1
    y0, x0 = np.floor(path.min(0)).astype(int) - pad
    y1, x1 = np.ceil(path.max(0)).astype(int) + pad + 1
    y0, x0, y1, x1 = max(y0, 0), max(x0, 0), min(y1, shape[0]), min(x1, shape[1])
    if y1 <= y0 or x1 <= x0:
        return out
    line = np.zeros((y1 - y0, x1 - x0), bool)
    pts = np.round(path).astype(int) - (y0, x0)
    for (ya, xa), (yb, xb) in zip(pts, [*pts[1:], pts[-1]], strict=True):
        rr, cc = draw.line(int(ya), int(xa), int(yb), int(xb))
        ok = (rr >= 0) & (rr < line.shape[0]) & (cc >= 0) & (cc < line.shape[1])
        line[rr[ok], cc[ok]] = True
    out[y0:y1, x0:x1] = fast.distance_transform_edt(~line) <= r
    return out


def wand(image: np.ndarray, y: float, x: float, tolerance: float = 0.5, sigma: float = 1.0) -> np.ndarray | None:
    """Fiji's wand, for bright objects: the connected area around the clicked point where the
    (lightly smoothed) image is at least (1 - tolerance) times as far above the image's dark level as
    the clicked point is; holes filled. None: the point is outside the image or at the dark level."""
    r, c = int(round(y)), int(round(x))
    if not (0 <= r < image.shape[0] and 0 <= c < image.shape[1]):
        return None
    sm = ndi.gaussian_filter(np.asarray(image, np.float32), sigma) if sigma > 0 else np.asarray(image, np.float32)
    dark = float(np.percentile(sm, 5))
    height = float(sm[r, c]) - dark
    if height <= 0:
        return None
    bright = sm >= dark + (1 - float(np.clip(tolerance, 0.01, 0.99))) * height
    pieces = measure.label(bright, connectivity=1)
    return ndi.binary_fill_holes(pieces == pieces[r, c])


def outline_of(mask: np.ndarray, most: int = 40) -> np.ndarray | None:
    """The outline of a nucleus as a few corner points [(y, x), ...] to drag (the largest piece of a
    bool image; at most `most` points), or None for an empty one."""
    if not mask.any():
        return None
    sl = ndi.find_objects(mask.astype(np.uint8))[0]
    y0, x0 = max(sl[0].start - 1, 0), max(sl[1].start - 1, 0)
    crop = np.pad(mask[y0 : sl[0].stop + 1, x0 : sl[1].stop + 1], 1)
    contours = measure.find_contours(crop.astype(float), 0.5)
    if not contours:
        return None
    line = max(contours, key=len)
    tol, pts = 0.8, line
    while True:
        pts = measure.approximate_polygon(line, tol)
        if len(pts) <= most + 1 or tol > 20:
            break
        tol *= 1.5
    pts = pts[:-1] if len(pts) > 3 and np.allclose(pts[0], pts[-1]) else pts
    return pts + (y0 - 1, x0 - 1)


class OutlineEdit:
    """Corrections to a label image (one integer per nucleus, 0 = background)."""

    def __init__(
        self,
        labels: np.ndarray,
        marks: dict[int, bool] | None = None,
        vrc: np.ndarray | None = None,
        under: np.ndarray | None = None,
        marker: np.ndarray | None = None,
    ):
        from recap import overlap

        self.labels = np.asarray(labels).astype(np.int32, copy=True)
        # nuclei may overlap: `labels` is the view from above (where two overlap, the smaller is on
        # top), `under` the parts hidden beneath (recap.overlap). A nucleus is all pixels of its label.
        self.under = overlap.tidy(self.labels, under)
        self.allow_overlap = True  # Draw keeps what lies over other nuclei (False: fills background only)
        # the marker mask (e.g. Vimentin; bool), or None when the image has no marker channel
        self.marker = None if marker is None else np.asarray(marker).astype(bool, copy=True)
        self.marks: dict[int, bool] = dict(marks or {})  # a person's ICP8+ (True) / ICP8- (False) per nucleus
        # the VRC mask: each nucleus's VRCs (one to a few) under the nucleus's label, 0 elsewhere
        self.vrc = np.zeros(self.labels.shape, np.int32) if vrc is None else np.asarray(vrc).astype(np.int32, copy=True)
        self._undo: list[tuple] = []
        self.changed = False

    def _state(self) -> tuple:
        marker = None if self.marker is None else self.marker.copy()
        return (self.labels.copy(), dict(self.marks), self.vrc.copy(), self.under.copy(), marker)

    def _push(self) -> None:
        self._undo = [*self._undo[-(UNDO_STEPS - 1) :], self._state()]
        self.changed = True

    def undo(self) -> bool:
        if not self._undo:
            return False
        self.labels, self.marks, self.vrc, self.under, self.marker = self._undo.pop()
        return True

    def tidy_vrc(self) -> None:
        """A VRC lies inside its own nucleus (on top or under another): after nuclei were changed,
        what no longer does is dropped. The hidden parts are put in order too."""
        from recap import overlap

        self.under = overlap.tidy(self.labels, self.under)
        own = self.vrc == self.labels
        if len(self.under):
            own |= (self.under == self.vrc[None]).any(0)
        self.vrc[~own] = 0

    def full(self, lab: int) -> np.ndarray:
        """Every pixel of a nucleus, on top or under another."""
        from recap import overlap

        return overlap.full_mask(self.labels, self.under, lab)

    def n_overlapping(self) -> int:
        """Nuclei that share pixels with another."""
        if not len(self.under):
            return 0
        shared = (self.under > 0).any(0)
        return len(set(np.unique(self.labels[shared]).tolist()) | set(np.unique(self.under).tolist()) - {0})

    def set_vrc(self, vrc: np.ndarray) -> None:
        """Replace the VRC mask (found again from the nuclei with new settings); one undo step."""
        self._push()
        self.vrc = np.asarray(vrc).astype(np.int32, copy=True)
        self.tidy_vrc()

    def set_marker(self, marker: np.ndarray) -> None:
        """Replace the marker mask (found again with new settings); one undo step."""
        self._push()
        self.marker = np.asarray(marker).astype(bool, copy=True)

    def draw_marker(self, path: np.ndarray) -> bool:
        """Add what a region encloses to the marker mask."""
        inside = self._inside(path)
        if inside is None or self.marker is None or (inside & ~self.marker).sum() == 0:
            return False
        self._push()
        self.marker |= inside
        return True

    def erase_marker(self, path: np.ndarray) -> bool:
        """Take what a closed freehand outline encloses out of the marker mask."""
        inside = self._inside(path)
        if inside is None or self.marker is None or not (inside & self.marker).any():
            return False
        self._push()
        self.marker &= ~inside
        return True

    def delete_marker(self, y: float, x: float) -> bool:
        """Take the connected piece of the marker mask at a point away."""
        r, c = int(round(y)), int(round(x))
        if self.marker is None or not (0 <= r < self.marker.shape[0] and 0 <= c < self.marker.shape[1]):
            return False
        if not self.marker[r, c]:
            return False
        self._push()
        pieces = measure.label(self.marker)
        self.marker[pieces == pieces[r, c]] = False
        return True

    def piece_at(self, kind: str, y: float, x: float) -> np.ndarray | None:
        """The connected piece of a mask at a point, as a bool image: kind "vrc" (one VRC of the nucleus
        there) or "marker". None where there is none."""
        r, c = int(round(y)), int(round(x))
        if not (0 <= r < self.labels.shape[0] and 0 <= c < self.labels.shape[1]):
            return None
        if kind == "vrc":
            own = (self.vrc == self.vrc[r, c]) if self.vrc[r, c] else None
        else:
            own = self.marker if self.marker is not None and self.marker[r, c] else None
        if own is None:
            return None
        pieces = measure.label(own)
        return pieces == pieces[r, c]

    def move_piece(self, kind: str, y: float, x: float, dy: float, dx: float) -> bool:
        """Move the piece of a mask at (y, x) by (dy, dx) pixels. A VRC stays a VRC of its nucleus:
        what would leave the nucleus is cut off (and nothing moves if all of it would). What would
        leave the image is cut off."""
        piece = self.piece_at(kind, y, x)
        dy, dx = int(round(dy)), int(round(dx))
        if piece is None or (dy == 0 and dx == 0):
            return False
        moved = np.zeros_like(piece)
        h, w = piece.shape
        ys, xs = slice(max(dy, 0), min(h + dy, h)), slice(max(dx, 0), min(w + dx, w))
        yo, xo = slice(max(-dy, 0), min(h - dy, h)), slice(max(-dx, 0), min(w - dx, w))
        moved[ys, xs] = piece[yo, xo]
        if kind == "vrc":
            lab = int(self.vrc[int(round(y)), int(round(x))])
            moved &= self.full(lab)
            if moved.sum() < 3:
                return False
            self._push()
            self.vrc[piece] = 0
            self.vrc[moved] = lab
        else:
            if moved.sum() < 3:
                return False
            self._push()
            self.marker[piece] = False
            self.marker[moved] = True
        return True

    def n_vrc(self) -> int:
        """Nuclei that hold at least one VRC."""
        return int(len(np.unique(self.vrc)) - (1 if (self.vrc == 0).any() else 0))

    def _inside(self, path: np.ndarray) -> np.ndarray | None:
        """The pixels of a region as a bool image: inside a closed outline [(y, x), ...], or the bool
        image itself (None: nothing enclosed)."""
        if isinstance(path, np.ndarray) and path.dtype == bool and path.shape == self.labels.shape:
            return path if path.sum() >= 3 else None
        path = np.asarray(path, float)
        if path.ndim != 2 or path.shape[1] != 2 or len(path) < 3:
            return None
        rr, cc = draw.polygon(path[:, 0], path[:, 1], self.labels.shape)
        if len(rr) < 3:
            return None
        inside = np.zeros(self.labels.shape, bool)
        inside[rr, cc] = True
        return inside

    def draw_vrc(self, path: np.ndarray) -> int | None:
        """A VRC of a nucleus, from a closed freehand outline [(y, x), ...]: what of the outline lies
        inside the nucleus it covers most becomes a VRC of that nucleus, beside those it has (a nucleus
        can hold several). Returns the nucleus's label, or None if the outline is on no nucleus."""
        region = self._inside(path)
        if region is None:
            return None
        inside = self.labels[region]
        inside = inside[inside > 0]
        if len(inside) < 3:
            return None
        lab = int(np.bincount(inside).argmax())
        self._push()
        self.vrc[region & (self.labels == lab)] = lab
        return lab

    def erase_vrc(self, path: np.ndarray) -> bool:
        """Take what a region encloses out of the VRC mask."""
        region = self._inside(path)
        if region is None or not (region & (self.vrc > 0)).any():
            return False
        self._push()
        self.vrc[region] = 0
        return True

    def delete_vrc(self, y: float, x: float) -> int | None:
        """Take a VRC away: the one at the point, or, clicked beside them, every VRC of that nucleus.
        Returns the nucleus's label, or None if there is no nucleus, or it has no VRC."""
        lab = self.label_at(y, x)
        if not lab or not (self.vrc == lab).any():
            return None
        self._push()
        own = self.vrc == lab
        r, c = int(round(y)), int(round(x))
        if own[r, c]:
            pieces = measure.label(own)
            self.vrc[pieces == pieces[r, c]] = 0
        else:
            self.vrc[own] = 0
        return lab

    def toggle(self, y: float, x: float, calls: dict[int, bool]) -> tuple[int, bool] | None:
        """Flip the nucleus at (y, x): ICP8+ becomes ICP8-, ICP8- becomes ICP8+ (calls: what each
        nucleus is now, by label). Flipped back to what the threshold says, the person's choice is
        dropped. Returns (label, what it is now), or None if there is no nucleus there."""
        lab = self.label_at(y, x)
        if not lab:
            return None
        now = not calls.get(lab, False)
        self._push()
        self.marks[lab] = now
        return lab, now

    def clear_marks(self) -> int:
        """Drop every choice a person made for single nuclei (the threshold decides again)."""
        n = len(self.current_marks())
        if n:
            self._push()
            self.marks = {}
        return n

    def mark(self, y: float, x: float, vrc: bool | None) -> int | None:
        """Mark the nucleus at (y, x) ICP8+ (True) or ICP8- (False), or clear its mark (None:
        recap's call again). Returns its label, or None if there is no nucleus there."""
        lab = self.label_at(y, x)
        if not lab:
            return None
        if self.marks.get(lab) is vrc or (vrc is None and lab not in self.marks):
            return lab
        self._push()
        if vrc is None:
            self.marks.pop(lab, None)
        else:
            self.marks[lab] = vrc
        return lab

    def current_marks(self) -> dict[int, bool]:
        """The marks of nuclei that are still in the mask."""
        present = set(np.unique(self.labels).tolist())
        return {k: v for k, v in self.marks.items() if k in present}

    def label_at(self, y: float, x: float) -> int:
        r, c = int(round(y)), int(round(x))
        if 0 <= r < self.labels.shape[0] and 0 <= c < self.labels.shape[1]:
            return int(self.labels[r, c])
        return 0

    def next_id(self) -> int:
        return int(max(self.labels.max(), self.under.max() if self.under.size else 0)) + 1

    @property
    def n_nuclei(self) -> int:
        from recap import overlap

        return overlap.n_nuclei(self.labels, self.under)

    def draw(self, path: np.ndarray, sliver: float = 0.08) -> int | None:
        """A new nucleus inside a closed freehand outline [(y, x), ...]: everything the outline
        encloses, also where it crosses or lies inside another nucleus (the two then overlap, the
        smaller on top). A crossing that is nowhere three pixels thick, or less than `sliver` of the
        outline's area and 10 pixels, is a line drawn a little too far, not an overlap: those pixels
        stay the neighbour's.
        With allow_overlap off only background is filled. Returns the new label, or None if nothing
        was filled."""
        from recap import overlap

        inside = self._inside(path)
        if inside is None:
            return None
        free = inside & (self.labels == 0)
        over = {}
        if self.allow_overlap:
            hit, n = np.unique(self.labels[inside], return_counts=True)
            least = max(10, sliver * int(inside.sum()))
            over = {
                int(v): int(k)
                for v, k in zip(hit, n, strict=True)
                # (at least three pixels thick somewhere: a line drawn one or two pixels too far is not an overlap)
                if v and k >= least and ndi.binary_erosion(inside & (self.labels == v), np.ones((3, 3), bool)).any()
            }
        if free.sum() + sum(over.values()) < 3:
            return None
        self._push()
        new = self.next_id()
        size = int(free.sum() + sum(over.values()))
        self.labels[free] = new
        for lab in over:
            shared = inside & (self.labels == lab)
            if size <= int(self.full(lab).sum()):  # the smaller one on top
                self.under = overlap.put_under(self.under, shared, lab)
                self.labels[shared] = new
            else:
                self.under = overlap.put_under(self.under, shared, new)
        self.under = overlap.tidy(self.labels, self.under)
        return new

    def grow(self, lab: int, path: np.ndarray) -> bool:
        """Add the empty space a region covers to nucleus lab (the brush, started inside it)."""
        region = self._inside(path)
        if region is None or not lab or not (self.labels == lab).any():
            return False
        free = region & (self.labels == 0)
        if not free.any():
            return False
        self._push()
        self.labels[free] = lab
        return True

    def erase(self, path: np.ndarray, min_px: int = 5) -> int:
        """Take what a region covers away from the nuclei it touches (the part on top; what was hidden
        under it shows again). A nucleus left with fewer than min_px pixels is gone; one cut in two
        keeps its largest piece under its label and the others become nuclei of their own. Returns how
        many nuclei were changed."""
        from recap import overlap

        region = self._inside(path)
        if region is None:
            return 0
        hit = [int(v) for v in np.unique(self.labels[region]) if v]
        if not hit:
            return 0
        self._push()
        gone = region & (self.labels > 0)
        self.labels[gone] = 0
        for k in range(len(self.under)):  # the nuclei hidden under what was erased come to the top
            up = gone & (self.labels == 0) & (self.under[k] > 0)
            self.labels[up] = self.under[k][up]
            self.under[k][up] = 0
        for lab in hit:
            obj = self.labels == lab
            if obj.sum() < min_px and not (len(self.under) and (self.under == lab).any()):
                self.labels[obj] = 0
                continue
            pieces = measure.label(obj, connectivity=1)
            if pieces.max() > 1:
                sizes = np.bincount(pieces.ravel())
                sizes[0] = 0
                keep = int(sizes.argmax())
                for k in range(1, int(pieces.max()) + 1):
                    if k == keep:
                        continue
                    part = pieces == k
                    if sizes[k] < min_px:
                        self.labels[part] = 0
                    else:
                        nid = self.next_id()
                        self.labels[part] = nid
                        self.vrc[part & (self.vrc == lab)] = nid
                        if lab in self.marks:
                            self.marks[nid] = self.marks[lab]
        self.under = overlap.tidy(self.labels, self.under)
        self.tidy_vrc()
        return len(hit)

    def reshape(self, lab: int, path: np.ndarray) -> bool:
        """Give nucleus lab a new shape (a region): it keeps its label, its ICP8 choice and the part
        of its VRCs that still lies inside it. Where the new shape lies over another nucleus the two
        overlap, as with Draw."""
        from recap import overlap

        region = self._inside(path)
        if region is None or not lab or not self.full(lab).any():
            return False
        self._push()
        allow, self.allow_overlap = self.allow_overlap, True
        old_vrc = self.vrc == lab
        was = self.labels == lab
        self.labels[was] = 0
        if len(self.under):
            self.under[self.under == lab] = 0
            for k in range(len(self.under)):
                up = was & (self.labels == 0) & (self.under[k] > 0)
                self.labels[up] = self.under[k][up]
                self.under[k][up] = 0
        size = int(region.sum())
        free = region & (self.labels == 0)
        self.labels[free] = lab
        for other in [int(v) for v in np.unique(self.labels[region]) if v and v != lab]:
            shared = region & (self.labels == other)
            if size <= int(self.full(other).sum()):  # the smaller one on top
                self.under = overlap.put_under(self.under, shared, other)
                self.labels[shared] = lab
            else:
                self.under = overlap.put_under(self.under, shared, lab)
        self.under = overlap.tidy(self.labels, self.under)
        self.vrc[old_vrc] = 0
        self.vrc[old_vrc & region] = lab
        self.allow_overlap = allow
        self.tidy_vrc()
        return True

    def move(self, lab: int, dy: float, dx: float) -> bool:
        """Move nucleus lab by (dy, dx) pixels; its VRCs go with it. What would leave the image is cut off."""
        full = self.full(lab)
        dy, dx = int(round(dy)), int(round(dx))
        if not lab or not full.any() or (dy == 0 and dx == 0):
            return False

        def shifted(a: np.ndarray) -> np.ndarray:
            out = np.zeros_like(a)
            h, w = a.shape
            ys, xs = slice(max(dy, 0), min(h + dy, h)), slice(max(dx, 0), min(w + dx, w))
            yo, xo = slice(max(-dy, 0), min(h - dy, h)), slice(max(-dx, 0), min(w - dx, w))
            out[ys, xs] = a[yo, xo]
            return out

        vrc = shifted(self.vrc == lab)
        target = shifted(full)
        if target.sum() < 3:
            return False
        if not self.reshape(lab, target):
            return False
        self.vrc[vrc & self.full(lab)] = lab
        return True

    def delete_at(self, y: float, x: float) -> int | None:
        """Delete the nucleus at a point (the one on top); what was hidden under it shows again."""
        from recap import overlap

        lab = self.label_at(y, x)
        if not lab:
            return None
        self._push()
        gone = self.labels == lab
        self.labels[gone] = 0
        if len(self.under):
            self.under[self.under == lab] = 0
            for k in range(len(self.under)):  # the nuclei hidden under it come to the top
                up = gone & (self.labels == 0) & (self.under[k] > 0)
                self.labels[up] = self.under[k][up]
                self.under[k][up] = 0
            self.under = overlap.tidy(self.labels, self.under)
        return lab

    def delete_in(self, path: np.ndarray) -> int:
        """Delete every nucleus that lies mostly (at least half of what shows of it) inside a region.
        One step to undo. Returns how many were deleted."""
        from recap import overlap

        inside = self._inside(path)
        if inside is None:
            return 0
        hit, n_in = np.unique(self.labels[inside], return_counts=True)
        total = np.bincount(self.labels.ravel())
        labs = [int(v) for v, n in zip(hit, n_in, strict=True) if v and n >= 0.5 * total[v]]
        if not labs:
            return 0
        self._push()
        gone = np.isin(self.labels, labs)
        self.labels[gone] = 0
        if len(self.under):
            self.under[np.isin(self.under, labs)] = 0
            for k in range(len(self.under)):  # the nuclei hidden under them come to the top
                up = gone & (self.labels == 0) & (self.under[k] > 0)
                self.labels[up] = self.under[k][up]
                self.under[k][up] = 0
            self.under = overlap.tidy(self.labels, self.under)
        self.tidy_vrc()
        return len(labs)

    def split(self, line: np.ndarray, width: int = 1) -> list[int]:
        """Cut every nucleus the drawn line [(y, x), ...] crosses. The largest piece keeps the
        nucleus's label, the others get new ones; the cut itself becomes background.
        Returns the labels of the new pieces ([] if nothing was split)."""
        line = np.asarray(line, float)
        if len(line) < 2:
            return []
        cut = np.zeros(self.labels.shape, bool)
        for (y0, x0), (y1, x1) in zip(line[:-1], line[1:], strict=True):
            rr, cc = draw.line(int(round(y0)), int(round(x0)), int(round(y1)), int(round(x1)))
            ok = (rr >= 0) & (rr < cut.shape[0]) & (cc >= 0) & (cc < cut.shape[1])
            cut[rr[ok], cc[ok]] = True
        if width > 0:
            cut = ndi.binary_dilation(cut, morphology.disk(width))
        crossed = [int(v) for v in np.unique(self.labels[cut]) if v]
        new_ids: list[int] = []
        before = self._state()
        for lab in crossed:
            obj = (self.labels == lab) & ~cut
            pieces = measure.label(obj, connectivity=1)
            if pieces.max() < 2:
                continue
            sizes = np.bincount(pieces.ravel())
            sizes[0] = 0
            keep = int(sizes.argmax())
            self.labels[(self.labels == lab) & cut] = 0
            for k in range(1, int(pieces.max()) + 1):
                if k != keep and sizes[k]:
                    nid = self.next_id()
                    self.labels[pieces == k] = nid
                    new_ids.append(nid)
        if new_ids:
            self._undo = [*self._undo[-(UNDO_STEPS - 1) :], before]
            self.changed = True
        else:
            self.labels = before[0]
        return new_ids

    def split_lasso(self, path: np.ndarray, min_px: int = 5) -> list[int]:
        """Cut with a closed freehand outline [(y, x), ...]: of every nucleus the outline takes a part
        of (at least min_px pixels inside it and as many left outside), the part inside becomes a
        nucleus of its own. Nothing is lost at the cut; a nucleus wholly inside stays as it is; a VRC
        goes with the piece it lies in. Returns the new labels ([] if nothing was split)."""
        inside = self._inside(path)
        if inside is None:
            return []
        hit = [int(v) for v in np.unique(self.labels[inside]) if v]
        new_ids: list[int] = []
        pushed = False
        for lab in hit:
            obj = self.labels == lab
            part = obj & inside
            if part.sum() < min_px or (obj & ~inside).sum() < min_px:
                continue
            if not pushed:
                self._push()
                pushed = True
            nid = self.next_id()
            self.labels[part] = nid
            if len(self.under):
                self.under[(self.under == lab) & inside[None]] = nid
            self.vrc[inside & (self.vrc == lab)] = nid
            if lab in self.marks:
                self.marks[nid] = self.marks[lab]
            new_ids.append(nid)
        return new_ids

    def _join(self, labs: list[int], within: np.ndarray | None = None, reach: int = 6) -> int:
        """Make the nuclei labs one (the largest keeps its label), shaped like one nucleus made of
        them rather than the pieces with a thin bridge.

        A nucleus is every pixel of its label, on top or hidden under another (recap.overlap), so a
        nucleus that lies inside or under another one is a piece like any other. The pieces are
        joined by a closing with a disk as large as the smaller piece (larger by half the gap
        between them, so it spans it): a disk that fits nowhere between the pieces without touching
        two of them fills that place. Two touching round pieces become one body with a smooth
        waist; a small piece becomes a bump on the large one; a piece inside another, or a ring
        around it, becomes solid; fragments that cover less than 60% of their convex hull (the
        crescents of an infected nucleus) become the whole body they outline. The result stays
        inside the pieces' convex hull, never takes a pixel of another nucleus, loses no pixel of
        the pieces, has no holes (but where another nucleus lies), and is one piece.
        within (a lasso or a brush stroke): what it encloses between the pieces is filled too.
        reach: the least radius of the closing, in pixels."""
        from recap import overlap

        pieces = [self.full(lab) for lab in labs]
        sizes = {lab: int(p.sum()) for lab, p in zip(labs, pieces, strict=True)}
        keep = max(sizes, key=sizes.get)
        union = np.logical_or.reduce(pieces)
        # how far apart the pieces are: each one's distance to the nearest other one (the largest of them)
        gap = 0.0
        if len(pieces) > 1:
            for n, piece in enumerate(pieces):
                others = np.logical_or.reduce([q for m, q in enumerate(pieces) if m != n])
                sl = ndi.find_objects((piece | others).astype(np.int32))[0]
                gap = max(gap, float(fast.distance_transform_edt(~others[sl])[piece[sl]].min()))
        small = float(np.sqrt(min(sizes.values()) / np.pi))  # the smaller piece's radius, were it round
        radius = float(np.clip(max(small + gap / 2, reach), 2, 80))
        sl = ndi.find_objects(union.astype(np.int32))[0]
        r = int(np.ceil(radius)) + 2
        pad = tuple(slice(max(a.start - r, 0), a.stop + r) for a in sl)
        mine = union[pad]
        free = (self.labels[pad] == 0) | mine  # (never another nucleus's pixels)
        # closing by a disk, through distances (fast for any radius): grow by the radius, shrink by it.
        # The crop is padded with background first: at the image's edge a nucleus must not grow along it.
        grown = fast.distance_transform_edt(~np.pad(mine, r)) <= radius
        closed = (fast.distance_transform_edt(grown) > radius)[r:-r, r:-r]
        hull = morphology.convex_hull_image(mine)
        if mine.sum() < 0.6 * hull.sum():
            closed = hull  # (fragments, e.g. the crescents of an infected nucleus: the whole body)
        fill = mine | (closed & hull)
        if within is not None:
            fill |= within[pad] & hull
        fill = ndi.binary_fill_holes(fill & free | mine) & free | mine
        parts = measure.label(fill)
        ids = np.unique(parts[mine])
        if len(ids) > 1:  # (another nucleus lies between them: joined along the straight way that is free)
            fill |= hull & free
            parts = measure.label(fill)
            ids = np.unique(parts[mine])
        fill = np.isin(parts, ids)
        # the outline smoothed where it was added (a pixel of the pieces is never lost)
        smooth = ndi.binary_opening(fill, morphology.disk(max(1, int(round(min(radius, 6) / 3)))))
        fill = mine | (smooth & free)
        fill = np.isin(measure.label(fill), np.unique(measure.label(fill)[mine]))
        for lab in labs:
            if lab != keep:
                self.vrc[self.vrc == lab] = keep
                self.under[self.under == lab] = keep
                self.marks.pop(lab, None)
        self.labels[pad][fill] = keep
        self.under = overlap.tidy(self.labels, self.under)
        return keep

    def labels_at(self, y: float, x: float) -> list[int]:
        """Every nucleus at a pixel: the one on top first, then those hidden under it."""
        r, c = int(round(y)), int(round(x))
        if not (0 <= r < self.labels.shape[0] and 0 <= c < self.labels.shape[1]):
            return []
        found = (
            [int(self.labels[r, c]), *(int(v) for v in self.under[:, r, c])]
            if len(self.under)
            else [int(self.labels[r, c])]
        )
        return list(dict.fromkeys(v for v in found if v))

    def pair_at(self, first: list[int], second: list[int]) -> tuple[int, int] | None:
        """The two nuclei meant by two clicks, each given as the nuclei at its pixel (labels_at): the
        ones on top where they differ, else one on top and one hidden under it (a nucleus that lies
        inside another: both clicks land on the outer one's pixels)."""
        for a in first:
            for b in second:
                if a != b:
                    return a, b
        return None

    def merge(self, a: int, b: int, gap: int = 6) -> bool:
        """Make nucleus b part of nucleus a (two clicks): one nucleus shaped of both (_join)."""
        if not a or not b or a == b:
            return False
        self._push()
        self._join([a, b], reach=gap)
        return True

    def merge_lasso(self, path: np.ndarray) -> int | None:
        """Make one nucleus of the pieces a region touches: every nucleus with at least min(5 pixels,
        half its area) inside it, on top or hidden under another, so a small loop or a brush stroke
        across the seam between two pieces joins them, as a lasso around both does, and a nucleus
        inside another is joined with it. Returns the nucleus's label, or None with fewer than two
        pieces touched."""
        inside = self._inside(path)
        if inside is None:
            return None
        planes = [self.labels, *self.under] if len(self.under) else [self.labels]
        n_in: dict[int, int] = {}
        total: dict[int, int] = {}
        for plane in planes:
            for v, n in zip(*np.unique(plane[inside], return_counts=True), strict=True):
                n_in[int(v)] = n_in.get(int(v), 0) + int(n)
            for v, n in zip(*np.unique(plane, return_counts=True), strict=True):
                total[int(v)] = total.get(int(v), 0) + int(n)
        labs = [v for v, n in n_in.items() if v and n >= min(5, 0.5 * total[v])]
        if len(labs) < 2:
            return None
        self._push()
        return self._join(labs, within=inside)
