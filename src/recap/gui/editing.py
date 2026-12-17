"""What the Masks step does to the data, without Qt (tested on its own).

A label image edited one nucleus at a time: draw a new one, delete, split with a line, merge two,
mark ICP8+ / ICP8-; a VRC mask drawn or deleted per nucleus; undo. The page turns mouse clicks and
drags into these calls.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from skimage import draw, measure, morphology

UNDO_STEPS = 30


class OutlineEdit:
    """Corrections to a label image (one integer per nucleus, 0 = background)."""

    def __init__(self, labels: np.ndarray, marks: dict[int, bool] | None = None, vrc: np.ndarray | None = None):
        self.labels = np.asarray(labels).astype(np.int32, copy=True)
        self.marks: dict[int, bool] = dict(marks or {})  # a person's ICP8+ (True) / ICP8- (False) per nucleus
        # the VRC mask: each nucleus's VRCs (one to a few) under the nucleus's label, 0 elsewhere
        self.vrc = np.zeros(self.labels.shape, np.int32) if vrc is None else np.asarray(vrc).astype(np.int32, copy=True)
        self._undo: list[tuple[np.ndarray, dict[int, bool], np.ndarray]] = []
        self.changed = False

    def _push(self) -> None:
        self._undo = [*self._undo[-(UNDO_STEPS - 1) :], (self.labels.copy(), dict(self.marks), self.vrc.copy())]
        self.changed = True

    def undo(self) -> bool:
        if not self._undo:
            return False
        self.labels, self.marks, self.vrc = self._undo.pop()
        return True

    def tidy_vrc(self) -> None:
        """A VRC lies inside its own nucleus: after nuclei were changed, what no longer does is dropped."""
        self.vrc[self.vrc != self.labels] = 0

    def n_vrc(self) -> int:
        """Nuclei that hold at least one VRC."""
        return int(len(np.unique(self.vrc)) - (1 if (self.vrc == 0).any() else 0))

    def _inside(self, path: np.ndarray) -> np.ndarray | None:
        """The pixels inside a closed freehand outline [(y, x), ...] as a bool image (None: no outline)."""
        path = np.asarray(path, float)
        if len(path) < 3:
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
        path = np.asarray(path, float)
        if len(path) < 3:
            return None
        rr, cc = draw.polygon(path[:, 0], path[:, 1], self.labels.shape)
        inside = self.labels[rr, cc]
        inside = inside[inside > 0]
        if len(inside) < 3:
            return None
        lab = int(np.bincount(inside).argmax())
        keep = self.labels[rr, cc] == lab
        self._push()
        self.vrc[rr[keep], cc[keep]] = lab
        return lab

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
        return int(self.labels.max()) + 1

    @property
    def n_nuclei(self) -> int:
        return int(len(np.unique(self.labels)) - (1 if (self.labels == 0).any() else 0))

    def draw(self, path: np.ndarray) -> int | None:
        """A new nucleus inside a closed freehand outline [(y, x), ...]. Only background is filled,
        so neighbouring nuclei are not overwritten. Returns its label, or None if nothing was filled."""
        path = np.asarray(path, float)
        if len(path) < 3:
            return None
        rr, cc = draw.polygon(path[:, 0], path[:, 1], self.labels.shape)
        free = self.labels[rr, cc] == 0
        if free.sum() < 3:
            return None
        self._push()
        new = self.next_id()
        self.labels[rr[free], cc[free]] = new
        return new

    def delete_at(self, y: float, x: float) -> int | None:
        lab = self.label_at(y, x)
        if not lab:
            return None
        self._push()
        self.labels[self.labels == lab] = 0
        return lab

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
        before = self.labels.copy()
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
            self._undo = [*self._undo[-(UNDO_STEPS - 1) :], (before, dict(self.marks), self.vrc.copy())]
            self.changed = True
        else:
            self.labels = before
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
            self.vrc[part & (self.vrc == lab)] = nid
            if lab in self.marks:
                self.marks[nid] = self.marks[lab]
            new_ids.append(nid)
        return new_ids

    def _join(self, labs: list[int], within: np.ndarray | None = None, reach: int = 6) -> int:
        """Make the nuclei labs one (the largest keeps its label) and fill the background between
        them: inside their convex hull, and inside `within` (a lasso) or, without one, within `reach`
        pixels of two of the pieces. Other nuclei are never overwritten."""
        sizes = {lab: int((self.labels == lab).sum()) for lab in labs}
        keep = max(sizes, key=sizes.get)
        pieces = [self.labels == lab for lab in labs]
        union = np.logical_or.reduce(pieces)
        sl = ndi.find_objects(union.astype(np.int32))[0]
        pad = tuple(slice(max(s.start - reach, 0), s.stop + reach) for s in sl)
        hull = morphology.convex_hull_image(union[pad])
        if within is not None:
            room = within[pad]
        else:
            near = sum(ndi.binary_dilation(p[pad], morphology.disk(reach)).astype(np.int8) for p in pieces)
            room = near >= 2
        fill = ndi.binary_fill_holes(union[pad] | (hull & room & (self.labels[pad] == 0)))
        fill &= (self.labels[pad] == 0) | union[pad]
        # (only what hangs together with the pieces: no islands)
        parts = measure.label(fill)
        fill = np.isin(parts, np.unique(parts[union[pad]]))
        for lab in labs:
            if lab != keep:
                self.vrc[self.vrc == lab] = keep
                self.marks.pop(lab, None)
        self.labels[union] = keep
        self.labels[pad][fill] = keep
        return keep

    def merge(self, a: int, b: int, gap: int = 6) -> bool:
        """Make nucleus b part of nucleus a (two clicks), filling the seam between them."""
        if not a or not b or a == b:
            return False
        self._push()
        self._join([a, b], reach=gap)
        return True

    def merge_lasso(self, path: np.ndarray) -> int | None:
        """Make one nucleus of the pieces a closed freehand outline [(y, x), ...] goes around: every
        nucleus with at least half its area inside it. The background between them, inside the
        outline, is filled. Returns the nucleus's label, or None with fewer than two pieces inside."""
        inside = self._inside(path)
        if inside is None:
            return None
        hit, n_in = np.unique(self.labels[inside], return_counts=True)
        total = np.bincount(self.labels.ravel())
        labs = [int(v) for v, n in zip(hit, n_in, strict=True) if v and n >= 0.5 * total[v]]
        if len(labs) < 2:
            return None
        self._push()
        return self._join(labs, within=inside)
