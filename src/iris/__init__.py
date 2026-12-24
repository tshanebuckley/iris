"""IRIS (Image Reasoning and Interpretation System).

Nuclear segmentation, counting and HSV-1 infection scoring (DAPI + ICP8).

Library use (no printing; see docs/architecture.md):

    from iris.workspace import open_workspace
    from iris.runner import run_workspace
    ws = open_workspace(Path("experiment"))             # iris.yaml + iris-data/iris.db
    run = run_workspace(ws)                             # what `iris run` and the app's Run all do
    result = process_file(ws.resolve(sha).cfg, path)    # one image with its own settings
"""

import os as _os

# pydantic loads every plugin installed beside it when its first model is made. Logfire (IRIS's
# OpenTelemetry client, used only when an OTLP endpoint is set) installs one that IRIS does not
# use, and loading it costs each command about 0.3 s. Named here so that pydantic leaves it out;
# a value already set (also an empty one) is kept as it is.
_os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "logfire-plugin")

__version__ = "7.0.0"

_API = {
    "load_config": "iris.config",
    "PipelineConfig": "iris.config",
    "process_image": "iris.pipeline",
    "process_file": "iris.pipeline",
    "run_batch": "iris.pipeline",
    "Result": "iris.pipeline",
    "run_pipeline": "iris.runner",
    "RunResult": "iris.runner",
    "IrisError": "iris.errors",
    "ConfigError": "iris.errors",
    "Cancelled": "iris.errors",
}
__all__ = ["__version__", *_API]


def __getattr__(name):  # lazy: `iris --version` does not import numpy & co.
    if name in _API:
        import importlib

        return getattr(importlib.import_module(_API[name]), name)
    raise AttributeError(f"module 'iris' has no attribute {name!r}")
