"""recap's logging: structlog renders every message (recap's `logging` calls too) in the terminal
and in log files; Logfire turns messages and timed steps (spans) into OpenTelemetry, which goes
only to an OpenTelemetry server you name. Nothing is ever sent to Logfire's own service.

    RECAP_LOG_LEVEL                 DEBUG, INFO or WARNING for the terminal (or --log-level).
                                    Default: INFO for gui, run and train, WARNING otherwise.
    RECAP_LOG_FILE=0                no log file in the user settings folder (the tests set it)
    OTEL_EXPORTER_OTLP_ENDPOINT     e.g. http://localhost:4318 (OTLP over HTTP): send logs and spans
                                    there too. The other standard OTEL_* variables apply
                                    (OTEL_EXPORTER_OTLP_HEADERS for a token, ..._LOGS_ENDPOINT, ...).

Where messages go:
    terminal (stderr)               coloured when it is a terminal, from the level above
    <user settings folder>/logs/    INFO and up (Menu > Logs folder; `recap logs`):
        recap-<command>-<date>-<time>-<pid>.log   one file per start of the app (gui), a run, a
                                    training and an AI app's connection (mcp): named by when it
                                    started. The app and the process that watches it (recap.supervise)
                                    write to the same file.
        recap.log                   every other command (short ones), 3 x 512 KB kept
    Old files are deleted at each start: older than logs.max_age_days (default 7), then the oldest
    until all together are under logs.max_total_mb (default 10); both in the user settings file
    (settings.yaml; `recap logs --max-age-days N --max-total-mb M` sets them).
    processed/runs/<date>/run_<date>.log    each run (runlog.setup_logging)
    the OpenTelemetry server        if OTEL_EXPORTER_OTLP_ENDPOINT (or a per-signal endpoint) is set

Library code keeps using `logging.getLogger(__name__)`; new code may use `get_logger()` for
key-value messages (`log.info("image counted", nuclei=472)`). `span(name, **attributes)` times a
step (a run, an image, a tuning trial) for the OpenTelemetry server; without one it costs nothing.
"""

from __future__ import annotations

import contextlib
import logging
import logging.handlers
import os
import platform
import sys
from pathlib import Path
from typing import Any

ROOT = "recap"
LONG_COMMANDS = ("gui", "run", "train")
SESSION_COMMANDS = ("gui", "run", "train", "mcp")  # each start has a log file of its own
SESSION_ENV = "RECAP_SESSION_LOG"  # the log file of this start, handed to the processes it starts
MAX_AGE_DAYS, MAX_TOTAL_MB = 7.0, 10.0  # (defaults of logs.max_age_days / logs.max_total_mb)
_state: dict[str, Any] = {"configured": False, "logfire": None, "console": None, "file": None, "fault": None,
                          "on_error": None}  # fmt: skip


def otlp_endpoint(environ=None) -> str | None:
    """The OpenTelemetry server named by the standard variables, or None (nothing is sent)."""
    env = os.environ if environ is None else environ
    for k in ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
        if env.get(k):
            return env[k]
    return None


def log_dir() -> Path:
    from recap.usersettings import settings_path

    return settings_path().parent / "logs"


def _level(level: str | int | None, command: str | None) -> int:
    level = level or os.environ.get("RECAP_LOG_LEVEL") or ("INFO" if command in LONG_COMMANDS else "WARNING")
    if isinstance(level, int):
        return level
    value = logging.getLevelName(str(level).upper())
    if not isinstance(value, int):
        raise ValueError(f"log level must be DEBUG, INFO, WARNING or ERROR, not {level!r}")
    return value


def _shared() -> list:
    import structlog

    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="%Y-%m-%d %H:%M:%S", utc=False),
    ]


def _formatter(colours: bool) -> logging.Formatter:
    import structlog

    return structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[*_shared(), structlog.stdlib.ExtraAdder()],
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.dev.ConsoleRenderer(colors=colours, pad_event_to=0),
        ],
    )


class _Stderr(logging.StreamHandler):
    """Writes to whatever sys.stderr is at the time (tests and the app may replace it)."""

    @property
    def stream(self):
        return sys.stderr

    @stream.setter
    def stream(self, _value) -> None:
        pass


def limits() -> tuple[float, float]:
    """(days a log file is kept, megabytes all log files may take together): logs.max_age_days and
    logs.max_total_mb of the user settings file, else 7 days and 10 MB. A value that is no positive
    number counts as the default."""
    from recap.usersettings import load_settings

    d = load_settings().get("logs")
    d = d if isinstance(d, dict) else {}

    def number(key: str, default: float) -> float:
        try:
            v = float(d.get(key, default))
        except (TypeError, ValueError):
            return default
        return v if v > 0 else default

    return number("max_age_days", MAX_AGE_DAYS), number("max_total_mb", MAX_TOTAL_MB)


def set_limits(max_age_days: float | None = None, max_total_mb: float | None = None) -> tuple[float, float]:
    """Write the limits into the user settings file (None: left as it is). Returns them."""
    from recap.usersettings import load_settings, save_settings

    for v in (max_age_days, max_total_mb):
        if v is not None and not v > 0:
            raise ValueError("a limit is a number above 0 (days, megabytes)")
    d = load_settings()
    logs = d.get("logs") if isinstance(d.get("logs"), dict) else {}
    if max_age_days is not None:
        logs["max_age_days"] = max_age_days
    if max_total_mb is not None:
        logs["max_total_mb"] = max_total_mb
    d["logs"] = logs
    save_settings(d)
    return limits()


def log_files() -> list[Path]:
    """recap's log files, the newest first (everything in the logs folder that is a file)."""
    try:
        files = [p for p in log_dir().iterdir() if p.is_file()]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def prune(max_age_days: float | None = None, max_total_mb: float | None = None, keep: tuple = ()) -> list[Path]:
    """Delete log files that are too old, then the oldest until all together fit (limits()). The
    file this process writes (and `keep`) stays, and so does a file another program holds open (it
    goes the next time). Returns what was deleted."""
    import time

    age, total = limits()
    age = age if max_age_days is None else max_age_days
    total = total if max_total_mb is None else max_total_mb
    mine = {Path(p).resolve() for p in (*keep, _state["file"]) if p}
    gone = []

    def remove(p: Path) -> bool:
        try:
            p.unlink()
        except OSError:
            return False
        gone.append(p)
        return True

    files = [p for p in log_files() if p.resolve() not in mine]
    cut = time.time() - age * 86400
    left = []
    for p in files:
        try:
            old = p.stat().st_mtime < cut
        except OSError:
            continue
        if not (old and remove(p)):
            left.append(p)
    kept = sum(p.stat().st_size for p in mine if p.exists())
    sizes = []
    for p in left:  # (the newest first)
        try:
            sizes.append((p, p.stat().st_size))
        except OSError:
            pass
    used = kept + sum(s for _, s in sizes)
    for p, size in reversed(sizes):  # the oldest first
        if used <= total * 1024 * 1024:
            break
        if remove(p):
            used -= size
    return gone


def session_file(command: str) -> Path:
    """A new log file's path for this start: recap-<command>-<date>-<time>-<pid>.log (not made yet)."""
    import datetime as dt

    return log_dir() / f"recap-{command}-{dt.datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}.log"


def current_file() -> Path | None:
    """The log file this process writes to, or None (no file: tests, a read-only folder)."""
    return _state["file"]


def _file_for(command: str | None, file) -> tuple[Path, bool]:
    """(the log file of this process, whether it is this start's own)."""
    handed = os.environ.get(SESSION_ENV)
    if handed:
        return Path(handed), True
    if file != "shared" and command in SESSION_COMMANDS:
        return session_file(command), True
    return log_dir() / "recap.log", False


def configure(level: str | int | None = None, command: str | None = None, file: bool | str = True) -> None:
    """Set up logging once per process (again with another level: only the level changes).
    file: True (this start's own file for the app, a run, a training, an AI app's connection; the
    shared recap.log for other commands), "shared" (recap.log whatever the command), False (none)."""
    import structlog

    root = logging.getLogger(ROOT)
    lvl = _level(level, command)
    if _state["configured"]:
        _state["console"].setLevel(lvl)
        return
    root.setLevel(logging.DEBUG)
    console = _Stderr()
    console.setLevel(lvl)
    console.setFormatter(_formatter(colours=bool(getattr(sys.stderr, "isatty", lambda: False)())))
    console._recap = True  # (runlog.close_logging leaves it)
    root.addHandler(console)
    _state["console"] = console
    if file and os.environ.get("RECAP_LOG_FILE", "1") != "0":
        try:
            log_dir().mkdir(parents=True, exist_ok=True)
            path, own = _file_for(command, file)
            if own:
                fh = logging.FileHandler(path, encoding="utf-8")  # (appends: the app and its watcher share it)
            else:
                fh = logging.handlers.RotatingFileHandler(path, maxBytes=2**19, backupCount=2, encoding="utf-8")
            fh.setLevel(logging.INFO)
            fh.setFormatter(_formatter(colours=False))
            fh._recap = True
            root.addHandler(fh)
            _state["file"] = path
            if own:
                os.environ[SESSION_ENV] = str(path)  # (the processes this one starts write here too)
                catch_crashes(path)
            prune()
        except OSError:
            pass  # (a read-only home folder: the terminal still gets everything)
    structlog.configure(
        processors=[
            *_shared(),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],  # fmt: skip
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    if otlp_endpoint():
        _start_logfire(root)
    _state["configured"] = True


def _start_logfire(root: logging.Logger) -> None:
    """Logfire's SDK as a plain OpenTelemetry client: it exports to OTEL_EXPORTER_OTLP_ENDPOINT
    (the standard variables) and never to Logfire's service (send_to_logfire=False)."""
    try:
        import logfire

        from recap import __version__

        logfire.configure(send_to_logfire=False, console=False, service_name="recap", service_version=__version__,
                          inspect_arguments=False, metrics=False)  # fmt: skip
        handler = logfire.LogfireLoggingHandler(level=logging.INFO)
        handler._recap = True
        root.addHandler(handler)
        _state["logfire"] = logfire
    except Exception as e:  # noqa: BLE001  (telemetry must never stop recap)
        logging.getLogger(__name__).warning("OpenTelemetry export is off: %s", e)


def is_configured() -> bool:
    return _state["configured"]


def get_logger(name: str = ROOT):
    """A structlog logger (key-value messages) that goes wherever recap's logging goes."""
    import structlog

    return structlog.get_logger(name if name.startswith(ROOT) else f"{ROOT}.{name}")


def span(template: str, /, **attributes):
    """Time a step for the OpenTelemetry server (a no-op without one). template: its name, with
    {attribute} placeholders, as Logfire's spans."""
    lf = _state["logfire"]
    return lf.span(template, **attributes) if lf is not None else contextlib.nullcontext()


def startup_info(command: str | None = None) -> dict[str, Any]:
    """What is useful at the top of a log: which recap, from where, which Python and system."""
    from recap import __version__, fast
    from recap.usersettings import settings_path

    launcher = os.environ.get("RECAP_LAUNCHER")
    return {
        "recap": __version__,
        "command": command or "",
        "python": platform.python_version(),
        "system": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "installed": str(Path(launcher).parent) if launcher else f"from source ({Path(__file__).parents[2]})",
        "settings": str(settings_path().parent),
        "log_file": str(current_file() or log_dir() / "recap.log"),
        "steps": fast.describe(),  # (whether the compiled package recap-fast is in use)
        "telemetry": f"OpenTelemetry to {otlp_endpoint()}" if otlp_endpoint() else "local only",
    }


# ---- crashes and errors nobody caught ------------------------------------------------------------------
def catch_crashes(path: Path) -> None:
    """Whatever ends or breaks this process leaves its trace in the log file:
    - a crash below Python (a segmentation fault, an abort in Qt, OpenGL or TensorFlow, a Windows
      access violation): faulthandler writes where every thread was, at the end of the file;
    - an error nobody caught (in the main thread or another): logged with its traceback. In the
      app, Qt would end the program on such an error in a button's handler; with this in place the
      app goes on, and on_error() tells the person (recap.gui.app).
    """
    import faulthandler
    import threading

    try:
        _state["fault"] = open(path, "a", encoding="utf-8")  # noqa: SIM115  (kept open for the process's life)
        faulthandler.enable(file=_state["fault"], all_threads=True)
    except (OSError, ValueError):
        pass
    before = sys.excepthook

    def uncaught(kind, value, trace) -> None:
        if issubclass(kind, KeyboardInterrupt):
            return before(kind, value, trace)
        logging.getLogger("recap.error").critical(
            "an error nobody caught: %s: %s", kind.__name__, value, exc_info=(kind, value, trace)
        )
        tell = _state["on_error"]
        if tell is None:
            return before(kind, value, trace)
        try:
            tell(kind, value, trace)
        except Exception:  # noqa: BLE001  (telling must not fail in turn)
            before(kind, value, trace)

    def in_thread(args) -> None:
        if args.exc_type is not SystemExit:
            name = args.thread.name if args.thread else "a thread"
            logging.getLogger("recap.error").critical(
                "an error nobody caught in %s: %s: %s", name, args.exc_type.__name__, args.exc_value,
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )  # fmt: skip

    sys.excepthook = uncaught
    threading.excepthook = in_thread


def on_error(tell) -> None:
    """tell(kind, value, traceback) is called for an error nobody caught, after it is logged,
    instead of ending the program (the app shows it and goes on). None: Python's own way again."""
    _state["on_error"] = tell


def log_startup(command: str | None = None) -> None:
    info = startup_info(command)
    log = get_logger("recap.start")
    log.info(f"recap {info.pop('recap')} starting", **info)


def shutdown() -> None:
    """Flush the OpenTelemetry export (if any) before the process ends."""
    lf = _state["logfire"]
    if lf is not None:
        with contextlib.suppress(Exception):
            lf.force_flush()
