"""What recap works out from an image alone, kept for the next time it is asked for.

After every correction of a mask recap measures the nuclei again. Part of that work does not
depend on the mask at all: the normalised channels, the smoothed ICP8 the puncta and VRCs are
found in, the marker mask. keep() holds such results in memory, by the content of the arrays they
were made from and the settings used, so the next measurement of the same image takes them as
they are. The values are the same as without it: a kept result is the very array that was
computed, and an array with other content (or other settings) is another key.

    keep(key, make)   the result kept under key, or make() (then kept)
    digest(array)     an array's content as a key part (its bytes, shape and type; about 10 ms
                      for a 2048 px channel)
    forget()          drop everything kept

Kept arrays are read-only (a caller that wants to change one copies it). At most RECAP_KEEP_MB
megabytes are kept (default 256; 0: nothing is kept), the least recently used go first. One store
per process, safe to use from several threads.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

import numpy as np

_kept: OrderedDict[tuple, tuple[Any, int]] = OrderedDict()
_lock = threading.Lock()


def limit() -> int:
    """How many bytes may be kept (RECAP_KEEP_MB, default 256; a value that is no number: the default)."""
    try:
        mb = float(os.environ.get("RECAP_KEEP_MB", "").strip() or 256)
    except ValueError:
        mb = 256
    return max(int(mb * 1024 * 1024), 0)


def digest(array) -> bytes:
    """The content of an array as bytes to put in a key: equal for arrays with the same values,
    shape and type, whatever their memory layout."""
    a = np.ascontiguousarray(array)
    h = hashlib.sha256(f"{a.dtype.str}{a.shape}".encode())
    h.update(memoryview(a).cast("B") if a.size else b"")
    return h.digest()


def _arrays(value):
    if isinstance(value, np.ndarray):
        yield value
    elif isinstance(value, (tuple, list)):
        for v in value:
            yield from _arrays(v)


def keep(key: tuple, make: Callable[[], Any]):
    """The result kept under key; else make(), which is then kept (when it fits). The result is one
    array or a tuple of arrays; they are made read-only."""
    with _lock:
        if key in _kept:
            _kept.move_to_end(key)
            return _kept[key][0]
    value = make()
    most = limit()
    if not most:
        return value
    size = 0
    for a in _arrays(value):
        a.flags.writeable = False
        size += a.nbytes
    if size > most:
        return value
    with _lock:
        _kept[key] = (value, size)
        _kept.move_to_end(key)
        while sum(s for _, s in _kept.values()) > most:
            _kept.popitem(last=False)
    return value


def forget() -> None:
    with _lock:
        _kept.clear()


def kept_bytes() -> int:
    with _lock:
        return sum(s for _, s in _kept.values())
