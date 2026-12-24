"""recap is now IRIS. This small package only keeps older code running: a notebook or a module
written before IRIS 7 that says `import recap`, `from recap import ...` or
`from recap.modules.api import ...` gets the same thing from `iris`. New code imports `iris`.
(See iris.renamed for everything else that is taken over from recap.)
"""

import importlib
import importlib.abc
import importlib.util
import sys

import iris

_OLD, _NEW = "recap", "iris"


class _PassOn(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """`recap.x.y` is the module `iris.x.y` itself (one module, two names), not a copy of it."""

    def find_spec(self, name, path=None, target=None):
        if name.startswith(_OLD + "."):
            return importlib.util.spec_from_loader(name, self)
        return None

    def create_module(self, spec):
        module = importlib.import_module(_NEW + spec.name[len(_OLD) :])
        self._own_spec = module.__spec__
        return module

    def exec_module(self, module):
        module.__spec__ = self._own_spec  # (Python has just put recap's name on it: it stays iris's module)


if not any(isinstance(f, _PassOn) for f in sys.meta_path):
    sys.meta_path.insert(0, _PassOn())

__version__ = iris.__version__
__path__ = []  # (a package, so `recap.x` is looked for: by the finder above)


def __getattr__(name):
    return getattr(iris, name)


def __dir__():
    return sorted(set(dir(iris)))
