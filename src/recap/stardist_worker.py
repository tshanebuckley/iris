"""StarDist (TensorFlow) in a helper process, so the app's own process never loads TensorFlow.

Why: in the app, TensorFlow loaded next to Qt and OpenGL caused three problems. On Linux without a
GPU, Mesa's fast llvmpipe renderer crashes once TensorFlow (which also carries LLVM) is loaded, so
recap had to force the slow softpipe renderer (seconds per redraw, DEF-006). The program could
stall while exiting after TensorFlow had run. And on Windows the window froze ("Not Responding",
0% CPU) right after the first segmentation of a session started in a background thread, the
pattern of a deadlock while TensorFlow's libraries load next to the window's thread.

How: the app calls `use_worker()` once; from then on `recap.segment.stardist_labels` sends the
image to `python -m recap.stardist_worker` (started on first use, kept running, restarted if it
stops) and gets the labels back. Training from the app runs there too (`Worker.call("train", ...)`),
with its progress messages passed back. The command line keeps running StarDist in its own process,
as before (no window, none of these problems).

Cellpose (PyTorch) runs the same way, in a helper process of its own: in the app always, and
from the command line when this Python has no Cellpose. TensorFlow and PyTorch live in separate
pixi environments (`default` and `cellpose`), so that helper is started with the `cellpose`
environment's Python (next to this one, in .pixi/envs/), or $RECAP_CELLPOSE_PYTHON: one
installation offers both models, and the Settings tab chooses between them.

Protocol: pickled frames on the worker's stdin / stdout, each a length (8 bytes) and the pickle. A
request is {"op": ..., ...}; the worker answers {"progress": text} frames, then {"ok": result} or
{"error": text, "traceback": text}. stdout is kept for the frames: everything printed (StarDist and
TensorFlow print) goes to stderr, which is the log file recap_stardist_worker.log next to recap.log
(recap.logs.log_dir).
"""

from __future__ import annotations

import logging
import os
import pickle
import re
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

LOG_NAME = "recap_stardist_worker.log"


def _send(stream, obj: Any) -> None:
    data = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    stream.write(struct.pack("<Q", len(data)) + data)
    stream.flush()


def _recv(stream) -> Any:
    head = stream.read(8)
    if len(head) < 8:
        raise EOFError("the StarDist helper process stopped")
    (n,) = struct.unpack("<Q", head)
    data = stream.read(n)
    if len(data) < n:
        raise EOFError("the StarDist helper process stopped")
    return pickle.loads(data)  # noqa: S301 (our own child process, same program)


class WorkerError(RuntimeError):
    """The helper process stopped, or the work it was given failed."""


def has_cellpose() -> bool:
    """Whether this Python has the Cellpose package. A folder that is merely named `cellpose` on
    Python's path does not count: an installed recap keeps its Cellpose add-on in <install>/cellpose,
    which Python offers as an (empty) package when recap is started in the install folder. recap took
    that for Cellpose itself, ran Cellpose in its own Python and failed with "cannot import name
    'models' from 'cellpose' (unknown location)" (5.8 to 5.11.0)."""
    import importlib.util

    try:
        spec = importlib.util.find_spec("cellpose")
    except (ImportError, ValueError):
        return False
    return spec is not None and bool(spec.origin) and spec.origin != "namespace"


def cellpose_python() -> str | None:
    """A Python with Cellpose: this one, $RECAP_CELLPOSE_PYTHON, or the `cellpose` pixi environment
    next to this one; None if there is none."""
    if has_cellpose():
        return sys.executable
    given = os.environ.get("RECAP_CELLPOSE_PYTHON")
    if given:
        return given if Path(given).is_file() else None
    exe = "python.exe" if sys.platform == "win32" else "bin/python"
    here = Path(sys.prefix).parent
    places = [
        here / "cellpose" / "env" / exe
    ]  # an installed recap: <install>/env and the add-on's <install>/cellpose/env
    if here.name == "envs":  # pixi: .pixi/envs/default next to .pixi/envs/cellpose
        # (cellpose-gpu first: PyTorch for NVIDIA cards, which also runs on the processor)
        places += [here / "cellpose-gpu" / exe, here / "cellpose" / exe, here / "cellpose-helper" / exe]
    return next((str(p) for p in places if p.is_file()), None)


def environment_of(python: str, env: dict[str, str]) -> dict[str, str]:
    """The variables for running another environment's Python: its own folders first on PATH (its
    libraries, not this environment's: PyTorch's DLLs on Windows), CONDA_PREFIX set to it."""
    exe = Path(python)
    prefix = exe.parent if sys.platform == "win32" else exe.parent.parent
    if sys.platform == "win32":
        dirs = [prefix, prefix / "Library" / "mingw-w64" / "bin", prefix / "Library" / "usr" / "bin",
                prefix / "Library" / "bin", prefix / "Scripts"]  # fmt: skip
    else:
        dirs = [prefix / "bin"]
    out = {**env, "CONDA_PREFIX": str(prefix)}
    out["PATH"] = os.pathsep.join([str(d) for d in dirs] + [env.get("PATH", "")])
    for k in ("PYTHONHOME", "PIXI_ENVIRONMENT_NAME"):
        out.pop(k, None)
    return out


NO_CELLPOSE = (
    "Cellpose is not installed with this recap. An installed recap: run the Cellpose add-on's installer "
    "(recap-<version>-<system>-cellpose.zip from the release, or -cellpose-gpu for NVIDIA graphics cards). With "
    "pixi: `pixi install -e cellpose` (once; `-e cellpose-gpu` for an NVIDIA card). "
    "Or set RECAP_CELLPOSE_PYTHON to a Python that has cellpose and recap."
)


class Worker:
    """The client: one helper process, used by one request at a time."""

    def __init__(self, family: str = "stardist", python: str | None = None) -> None:
        self.family = family
        self.python = python or sys.executable
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._busy: tuple[str, float, int] | None = None  # the request going on: (op, started, the log's size then)
        from recap.logs import log_dir

        # next to recap.log (Menu > Logs folder), not in the temp folder, where nobody finds it
        self.log_path = log_dir() / (LOG_NAME if family == "stardist" else f"recap_{family}_worker.log")

    def _start(self) -> subprocess.Popen:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if self.log_path.is_file() and self.log_path.stat().st_size > 2_000_000:  # (kept small)
            self.log_path.write_bytes(self.log_path.read_bytes()[-200_000:])
        err = self.log_path.open("ab")
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        env.pop("GALLIUM_DRIVER", None)  # (the helper draws nothing)
        if Path(self.python).resolve() != Path(sys.executable).resolve():
            env = environment_of(self.python, env)
        self._proc = subprocess.Popen(
            [self.python, "-m", "recap.stardist_worker"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, env=env, creationflags=flags,
        )  # fmt: skip
        err.close()
        log.info("%s helper process started (pid %s; log %s)", "StarDist" if self.family == "stardist" else
                 self.family.capitalize(), self._proc.pid, self.log_path)  # fmt: skip
        return self._proc

    def call(self, op: str, progress: Callable[[str], None] | None = None, **kwargs) -> Any:
        """Run op in the helper process and return its result (raises WorkerError if it failed)."""
        with self._lock:
            fresh = self._proc is None or self._proc.poll() is not None
            proc = self._start()
            size = self.log_path.stat().st_size if self.log_path.is_file() else 0
            self._busy = ("start:" + op if fresh else op, time.monotonic(), size)
            try:
                _send(proc.stdin, {"op": op, **kwargs})
                while True:
                    msg = _recv(proc.stdout)
                    if "progress" in msg:
                        if progress is not None:
                            progress(msg["progress"])
                        continue
                    break
            except (EOFError, OSError, pickle.UnpicklingError) as e:
                self._busy = None
                self._kill()
                raise WorkerError(
                    f"{e}{self.last_lines()} (the whole log: {self.log_path}); it is started again on the next try"
                ) from e
            finally:
                self._busy = None
        if "error" in msg:
            log.debug("helper traceback:\n%s", msg.get("traceback"))
            raise WorkerError(msg["error"])
        return msg["ok"]

    def stage(self) -> str | None:
        """What the helper is doing for the request going on, for people: read from what it has
        written to its log since the request began (a download's progress, the model loading, the
        processor or the graphics card), with the time so far. None when it is idle."""
        busy = self._busy
        if busy is None:
            return None
        op, started, size = busy
        name = "StarDist" if self.family == "stardist" else self.family.capitalize()
        said = None
        try:
            with self.log_path.open("rb") as f:
                f.seek(size)
                new = f.read()[-20_000:].decode("utf-8", errors="replace")
            for line in reversed(new.replace("\r", "\n").splitlines()):
                said = explain(line)
                if said:
                    break
        except OSError:
            pass
        if said is None:
            if op.startswith("start:"):
                said = (
                    "starting (PyTorch loads; the first start can take a minute or two)"
                    if self.family == "cellpose"
                    else "starting (TensorFlow loads; up to a minute)"
                )
            else:
                said = "training" if op == "train" else "working"
        secs = int(time.monotonic() - started)
        return f"{name}: {said} · {secs // 60}:{secs % 60:02d}"

    def last_lines(self, n: int = 6) -> str:
        """The end of the helper's log, for an error message (what it printed before it stopped)."""
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-n:]
        except OSError:
            return ""
        return (". Its last lines: " + " | ".join(ln.strip()[:200] for ln in lines if ln.strip())) if lines else ""

    def predict(self, img, model: str, scale: float, prob_thresh, nms_thresh, overlap: bool = False):
        """The label image; overlap: a stack, the label image first and under it the hidden parts of
        the shapes (recap.overlap), planes of labels."""
        return self.call("predict", img=img, model=model, scale=scale, prob_thresh=prob_thresh,
                         nms_thresh=nms_thresh, overlap=overlap)  # fmt: skip

    def _kill(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
                self._proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        self._proc = None

    def stop(self) -> None:
        """End the helper process (closing its input ends it; killed if it does not end)."""
        if self._proc is None:
            return
        try:
            self._proc.stdin.close()
            self._proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self._kill()
        self._proc = None


STAGE = "recap-stage: "  # a line the helper writes to its log to say what it starts now
_TQDM = re.compile(r"(\d+)%\|[^|]*\|\s*([\d.]+\w*)/([\d.]+\w+)\s*\[[^<\]]*<([\d:?]+)")


def explain(line: str) -> str | None:
    """A line of a helper's log in words for the person waiting, or None if it says nothing to them."""
    line = line.strip()
    if STAGE in line:
        return line.split(STAGE, 1)[1].strip() or None
    m = _TQDM.search(line)
    if m:
        pct, done, total, left = m.groups()
        return f"downloading its model (once), {pct}% of {total}" + (f", {left} left" if "?" not in left else "")
    if "Downloading:" in line:
        return "downloading its model (once, about 1.2 GB)"
    if ">>>> using CPU" in line:
        return "loading its model for the processor"
    if "using GPU" in line:
        return "loading its model for the graphics card"
    if "loading model" in line:
        return "loading its model"
    return None


def stage() -> str | None:
    """What a helper process is doing right now, if one is at work (the app shows it while it waits)."""
    for w in (_CELLPOSE, _WORKER):
        if w is not None:
            text = w.stage()
            if text:
                return text
    return None


_WORKER: Worker | None = None  # StarDist's (the app)
_CELLPOSE: Worker | None = None


def use_worker(on: bool = True) -> Worker | None:
    """From now on, run StarDist (and Cellpose) in helper processes (the app calls this at start)."""
    global _WORKER, _CELLPOSE
    if on and _WORKER is None:
        _WORKER = Worker()
    elif not on:
        for w in (_WORKER, _CELLPOSE):
            if w is not None:
                w.stop()
        _WORKER = _CELLPOSE = None
    return _WORKER


def worker(family: str = "stardist") -> Worker | None:
    """The helper process for a model family, or None to run it in this process."""
    return _WORKER if family == "stardist" else cellpose_worker()


def cellpose_worker() -> Worker | None:
    """Cellpose's helper process: in the app always; elsewhere only when this Python has no Cellpose
    (then the `cellpose` environment's). None: run Cellpose here."""
    global _CELLPOSE
    if _CELLPOSE is not None:
        return _CELLPOSE
    here = has_cellpose()
    if here and _WORKER is None:
        return None
    python = cellpose_python()
    if python is None:
        from recap.errors import RecapError

        raise RecapError(NO_CELLPOSE)
    _CELLPOSE = Worker("cellpose", python)
    return _CELLPOSE


# ---- the helper process ---------------------------------------------------------------------------------
def _predict(req: dict) -> Any:
    _say("loading StarDist and its model")
    from csbdeep.utils import normalize

    from recap.segment import stardist_model

    model = stardist_model(req["model"])
    _say("segmenting")
    lab, details = model.predict_instances(normalize(req["img"], 1, 99.8), scale=req["scale"],
                                           prob_thresh=req["prob_thresh"], nms_thresh=req["nms_thresh"])  # fmt: skip
    import numpy as np

    lab = lab.astype(np.int32)
    if req.get("overlap"):
        from recap.segment import stardist_under

        return np.concatenate([lab[None], stardist_under(lab, details)])
    return lab


def _versions() -> dict:
    """Cellpose's helper: what it runs with (imports Cellpose and PyTorch, as segmenting would)."""
    import cellpose
    import torch

    from recap import __version__

    weights = Path.home() / ".cellpose" / "models" / "cpsam"
    version = getattr(cellpose, "__version__", None)
    if version is None:
        from importlib.metadata import version as _v

        version = _v("cellpose")
    from recap.segment import cellpose_device

    gpu, device = cellpose_device()
    # (plain strings only: torch.__version__ is a torch class, which the app, without PyTorch, cannot unpickle)
    return {"python": sys.executable, "recap": str(__version__), "cellpose": str(version),
            "torch": str(torch.__version__), "gpu": bool(gpu), "device": str(device),
            "weights": str(weights) if weights.is_file() else None}  # fmt: skip


def _cellpose(req: dict) -> Any:
    _say("loading Cellpose and PyTorch")
    from recap.segment import cellpose_eval

    out = cellpose_eval(req["model"], req["img"], req["diameter"], _say)
    _say("done")
    return out


def _say(text: str) -> None:
    """A line in the helper's log that the app shows to the person waiting (Worker.stage)."""
    print(STAGE + text, file=sys.stderr, flush=True)


def _train(req: dict, progress: Callable[[str], None]) -> Any:
    from recap.train import train
    from recap.workspace import Workspace

    res = train(Workspace(Path(req["workspace"])), req["family"], req.get("start"), req["epochs"],
                note=req.get("note"), progress=progress)  # fmt: skip
    return res


def serve(inp=None, out=None) -> None:
    """The helper's loop: answer requests until its input closes."""
    import traceback

    if inp is None:
        out = os.fdopen(os.dup(sys.stdout.fileno()), "wb")  # the frames' own copy of stdout
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())  # anything printed goes to the log instead
        sys.stdout = sys.stderr
        inp = sys.stdin.buffer
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s worker %(message)s")
    while True:
        try:
            req = _recv(inp)
        except EOFError:
            return
        try:
            op = req.get("op")
            if op == "ping":
                result: Any = {"pid": os.getpid(), "tensorflow_loaded": "tensorflow" in sys.modules,
                               "torch_loaded": "torch" in sys.modules, "python": sys.executable}  # fmt: skip
            elif op == "predict":
                result = _predict(req)
            elif op == "cellpose":
                result = _cellpose(req)
            elif op == "versions":
                result = _versions()
            elif op == "train":
                result = _train(req, lambda text: _send(out, {"progress": text}))
            elif op == "fail":  # (tests)
                raise ValueError(req.get("message", "failed on purpose"))
            elif op == "exit":  # (tests: the process stops without answering)
                os._exit(3)
            else:
                raise ValueError(f"unknown request {op!r}")
            _send(out, {"ok": result})
        except Exception as e:  # noqa: BLE001 (sent back to the app, which shows it)
            _send(out, {"error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()})


if __name__ == "__main__":
    serve()
