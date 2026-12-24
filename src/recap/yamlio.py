"""Reading YAML fast. recap reads its settings, modules' manifests and lock many times for one
action (an assistant's edit read them 45 times: a fifth of a second with PyYAML's own reader).
The same reader in C (libyaml, in the PyYAML recap ships with) reads them about ten times faster
and gives the same data and the same errors (yaml.YAMLError); without it, PyYAML's own is used."""

from __future__ import annotations

from typing import Any

import yaml

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load(text: str) -> Any:
    """As yaml.safe_load(text)."""
    return yaml.load(text, Loader=LOADER)  # noqa: S506  (a safe loader, either way)
