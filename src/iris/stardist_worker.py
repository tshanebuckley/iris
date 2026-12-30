"""StarDist (TensorFlow) in a helper process, so the app's own process never loads TensorFlow.

Why: in the app, TensorFlow loaded next to Qt and OpenGL caused three problems. On Linux without a
GPU, Mesa's fast llvmpipe renderer crashes once TensorFlow (which also carries LLVM) is loaded, so
IRIS had to force the slow softpipe renderer (seconds per redraw, DEF-006). The program could
stall while exiting after TensorFlow had run. And on Windows the window froze ("Not Responding",
0% CPU) right after the first segmentation of a session started in a background thread, the
pattern of a deadlock while TensorFlow's libraries load next to the window's thread.

How: the app calls `use_worker()` once; from then on `iris.segment.stardist_labels` sends the
image to `python -m iris.stardist_worker` (started, and its model loaded, when the
app starts: load_ahead; kept running, restarted if it
stops) and gets the labels back. Training from the app runs there too (`Worker.call("train", ...)`),
with its progress messages passed back. The command line keeps running StarDist in its own process,
as before (no window, none of these problems).

(Cellpose ran the same way in a helper of its own until 5.14, when it was removed from iris.)

Protocol: pickled frames on the worker's stdin / stdout, each a length (8 bytes) and the pickle. A
request is {"op": ..., ...}; the worker answers {"progress": text} frames, then {"ok": result} or
{"error": text, "traceback": text}. stdout is kept for the frames: everything printed (StarDist and
TensorFlow print) goes to stderr, which is the log file iris_stardist_worker.log next to iris.log
(iris.logs.log_dir).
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

LOG_NAME = "iris_stardist_worker.log"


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


class Worker:
    """The client: one helper process, used by one request at a time."""

    def __init__(self, family: str = "stardist", python: str | None = None) -> None:
        self.family = family
        self.python = python or sys.executable
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._busy: tuple[str, float, int] | None = None  # the request going on: (op, started, the log's size then)
        self._waiting = 0  # requests somebody waits for (a model loaded ahead of time is not one)
        self._stopped = False  # (stop() is final: a request still queued must not start the process again)
        self.asked: set[str] = set()  # the models this process has loaded, or has been asked to (load_ahead)
        from iris.logs import log_dir

        # next to iris.log (Menu > Logs folder), not in the temp folder, where nobody finds it
        self.log_path = log_dir() / (LOG_NAME if family == "stardist" else f"iris_{family}_worker.log")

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
            [self.python, "-P", "-m", "iris.stardist_worker"],  # (-P: a file named iris in this folder is not IRIS)
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, env=env, creationflags=flags,
        )  # fmt: skip
        err.close()
        self.asked.clear()  # (a new process has loaded nothing)
        log.info("%s helper process started (pid %s; log %s)", "StarDist" if self.family == "stardist" else
                 self.family.capitalize(), self._proc.pid, self.log_path)  # fmt: skip
        return self._proc

    def call(self, op: str, progress: Callable[[str], None] | None = None, **kwargs) -> Any:
        """Run op in the helper process and return its result (raises WorkerError if it failed)."""
        if op == "load":
            return self._call(op, progress, **kwargs)
        self._waiting += 1
        try:
            return self._call(op, progress, **kwargs)
        finally:
            self._waiting -= 1

    def _call(self, op: str, progress: Callable[[str], None] | None = None, **kwargs) -> Any:
        with self._lock:
            if self._stopped:
                raise WorkerError("the StarDist helper process was stopped (IRIS is closing)")
            fresh = self._proc is None or self._proc.poll() is not None
            proc = self._start()
            if self._stopped:  # (stopped in the moment it was starting)
                self._kill()
                raise WorkerError("the StarDist helper process was stopped (IRIS is closing)")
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
        if op.removeprefix("start:") == "load" and not self._waiting:
            return None  # (loading ahead of time: nobody waits for it, whatever else goes on)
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
                said = "starting (TensorFlow loads; up to a minute)"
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
        the shapes (iris.overlap), planes of labels."""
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
        """End the helper process (closing its input ends it; killed if it does not end), for good."""
        self._stopped = True
        if self._proc is None:
            return
        busy = self._busy
        if busy is not None and busy[0].removeprefix("start:") == "load":
            return self._kill()  # (loading ahead, for nobody now: the app does not wait for it to close)
        try:
            self._proc.stdin.close()
            self._proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self._kill()
        self._proc = None


STAGE = "iris-stage: "  # a line the helper writes to its log to say what it starts now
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
    return _WORKER.stage() if _WORKER is not None else None


_WORKER: Worker | None = None  # StarDist's (the app)


def load_ahead(model: str) -> threading.Thread | None:
    """Have the helper load TensorFlow and a StarDist model now, in the background, so that the first
    run or preview does not wait for it (7 s on a fast computer, up to a minute on a slow one; it
    then keeps about 700 MB of memory until the app closes). The app does this when it starts, and
    when an image that uses another model is opened. Once per model; nothing is downloaded for it;
    a run asked for meanwhile goes on as soon as it is done. IRIS_NO_PRELOAD=1 turns it off.
    Returns the thread that waits for it (None: not needed)."""
    from iris.modelpath import model_path
    from iris.segment import model_is_here

    w = _WORKER
    if w is None or os.environ.get("IRIS_NO_PRELOAD") == "1" or not model_is_here(model):
        return None
    found = model_path(model)
    name = str(found) if found else model
    if name in w.asked:
        return None

    def go() -> None:
        started = time.monotonic()
        try:
            w.call("load", model=name)
            took = time.monotonic() - started
            log.info("StarDist's model %s is loaded, ready for the first run (%.0f s)", name, took)
        except (WorkerError, OSError) as e:  # (the run itself will say what is wrong, if it still is)
            w.asked.discard(name)
            if _WORKER is w:
                log.warning("StarDist's model could not be loaded ahead of time: %s", e)

    w.asked.add(name)
    t = threading.Thread(target=go, name="iris-load-stardist", daemon=True)
    t.start()
    return t


def use_worker(on: bool = True) -> Worker | None:
    """From now on, run StarDist in a helper process (the app calls this at start)."""
    global _WORKER
    if on and _WORKER is None:
        _WORKER = Worker()
    elif not on:
        if _WORKER is not None:
            _WORKER.stop()
        _WORKER = None
    return _WORKER


def worker(family: str = "stardist") -> Worker | None:
    """StarDist's helper process, or None to run it in this process."""
    return _WORKER


# ---- the helper process ---------------------------------------------------------------------------------
def _predict(req: dict) -> Any:
    _say("loading its model")
    from csbdeep.utils import normalize

    from iris.segment import stardist_model

    model = stardist_model(req["model"])
    _say("segmenting")
    lab, details = model.predict_instances(normalize(req["img"], 1, 99.8), scale=req["scale"],
                                           prob_thresh=req["prob_thresh"], nms_thresh=req["nms_thresh"])  # fmt: skip
    import numpy as np

    lab = lab.astype(np.int32)
    if req.get("overlap"):
        from iris.segment import stardist_under

        return np.concatenate([lab[None], stardist_under(lab, details)])
    return lab


def _load(req: dict) -> dict:
    """The model in memory, and used once on an empty picture (TensorFlow prepares itself on first use)."""
    import numpy as np

    _say("loading its model")
    from iris.segment import stardist_model

    stardist_model(req["model"]).predict_instances(np.zeros((64, 64), np.float32))
    return {"loaded": req["model"]}


def _say(text: str) -> None:
    """A line in the helper's log that the app shows to the person waiting (Worker.stage)."""
    print(STAGE + text, file=sys.stderr, flush=True)


def _train(req: dict, progress: Callable[[str], None]) -> Any:
    from iris.train import train
    from iris.workspace import Workspace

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
            elif op == "load":
                result = _load(req)
            elif op == "predict":
                result = _predict(req)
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
