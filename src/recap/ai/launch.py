"""Which assistant the app's Assistant button opens, adding recap to it, and opening it.

    claude-desktop   Claude Desktop (the default): recap is added as an extension it installs itself
    opencode         OpenCode, in a terminal in the workspace's folder, with whichever model it uses
    claude-code      Claude Code, in a terminal in the workspace's folder
    recap            recap's own chat window (the AI chosen in AI setup)

The three apps use recap through `recap mcp` (recap.mcp_server), started by them on this computer.
recap is added without a workspace of its own: it then works on the folder it is started in when
that is a workspace (the terminal assistants), else on the workspace open in recap's app, so the
assistant is always on the workspace the person is looking at.

The choice is the person's (recap's user settings, `ai.assistant`), not the workspace's.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from recap.errors import RecapError

ASSISTANTS = {
    "claude-desktop": "Claude Desktop",
    "opencode": "OpenCode",
    "claude-code": "Claude Code",
    "recap": "recap's own chat",
}
PROGRAM = {"opencode": "opencode", "claude-code": "claude"}  # the terminal assistants' commands
ABOUT = {
    "claude-desktop": "Anthropic's desktop app. recap is added to it in one step; you ask there.",
    "opencode": "A terminal assistant that works with many AI models. It opens in the workspace's folder.",
    "claude-code": "Anthropic's terminal assistant. It opens in the workspace's folder.",
    "recap": "A chat window inside recap, with the AI you choose in the next tab.",
}


def chosen() -> str:
    from recap.ai import config

    name = config.load().assistant
    return name if name in ASSISTANTS else "claude-desktop"


def choose(name: str) -> None:
    from recap.ai import config

    if name not in ASSISTANTS:
        raise RecapError(f"unknown assistant {name!r}: one of {', '.join(ASSISTANTS)}")
    s = config.load()
    s.assistant = name
    config.save(s)


def is_added(name: str) -> bool:
    """Whether recap was added to this app from here (recap's own chat needs nothing added)."""
    from recap.ai import config

    return name == "recap" or config.load().extra.get(f"added_{name}") == "yes"


def mark_added(name: str, added: bool = True) -> None:
    from recap.ai import config

    s = config.load()
    if added:
        s.extra[f"added_{name}"] = "yes"
    else:
        s.extra.pop(f"added_{name}", None)
    config.save(s)


def _run(argv: list[str], timeout: float = 60) -> tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return r.returncode, (r.stdout + r.stderr).strip()


def add(name: str, read_only: bool = False, opener=None, runner=None) -> str:
    """Add recap to an assistant app, in the one step that app allows. Returns what to tell the
    person; RecapError (with what to do instead) when it could not be done."""
    from recap import mcp_server

    if name == "recap":
        return "recap's own chat needs nothing added: choose its AI in the next tab."
    if name == "claude-desktop":
        path, opened = mcp_server.add_to_claude_desktop(None, read_only, opener)
        if not opened:
            raise RecapError(
                f"Nothing on this computer opened recap's extension file ({path}). Is Claude Desktop installed "
                "(claude.ai/download)? With it installed: drag that file into Claude Desktop's window, or use "
                "'Write its settings file instead' under the other ways."
            )
        mark_added(name)
        return (
            "Claude Desktop is opening recap: press <b>Install</b> there. From then on the Assistant button "
            "opens Claude Desktop, and it works on the workspace open in recap."
        )
    if name == "opencode":
        files = mcp_server.connect("opencode", None, read_only)
        mark_added(name)
        where = ", ".join(str(f) for f in files)
        return f"recap is in OpenCode's settings ({where}). The Assistant button now opens OpenCode."
    if name == "claude-code":
        exe = shutil.which(PROGRAM[name])
        if not exe:
            raise RecapError(
                "Claude Code was not found on this computer (the `claude` command). Install it, or copy the command "
                "under the other ways and run it where Claude Code is."
            )
        c = mcp_server.client_config(None, read_only)
        run = runner or _run
        run([exe, "mcp", "remove", "--scope", "user", "recap"])  # (an earlier entry, if any: replaced)
        code, out = run([exe, "mcp", "add", "--scope", "user", "recap", "--", c["command"], *c["args"]])
        if code != 0:
            raise RecapError(
                f"Claude Code did not take it ({out[-300:] or 'no message'}). The command is under the other ways."
            )
        mark_added(name)
        return "recap is added to Claude Code (for every folder). The Assistant button now opens Claude Code."
    raise RecapError(f"unknown assistant {name!r}")


def _system() -> str:
    return "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"


def claude_desktop_command() -> list[str] | None:
    """How to bring up Claude Desktop on this computer, or None if recap cannot find it."""
    home = Path.home()
    if _system() == "mac":
        apps = [Path("/Applications/Claude.app"), home / "Applications" / "Claude.app"]
        return ["open", "-a", "Claude"] if any(a.exists() for a in apps) else None
    if _system() == "windows":
        menus = [
            Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("PROGRAMDATA") or "C:/ProgramData") / "Microsoft/Windows/Start Menu/Programs",
        ]
        for menu in menus:
            for link in sorted(menu.glob("**/Claude*.lnk")) if menu.is_dir() else []:
                return ["cmd.exe", "/c", "start", "", str(link)]
        exe = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "AnthropicClaude" / "claude.exe"
        if exe.is_file():
            return [str(exe)]
        packages = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "Packages"
        if packages.is_dir() and any(packages.glob("Claude_*")):  # (from the Store: started by its link)
            return ["cmd.exe", "/c", "start", "", "claude://"]
        return None
    for name in ("claude-desktop", "claude-desktop-bin"):
        exe = shutil.which(name)
        if exe:
            return [exe]
    return None


def terminal_command(program: str, folder: Path) -> list[str] | None:
    """A new terminal window in `folder` running `program` (which stays open when it ends), or None
    if recap knows no terminal on this computer."""
    if _system() == "windows":
        return ["cmd.exe", "/c", "start", "", "/d", str(folder), "cmd.exe", "/k", program]
    if _system() == "mac":
        script = f'tell application "Terminal" to do script "cd " & quoted form of "{folder}" & " && {program}"'
        return ["osascript", "-e", script, "-e", 'tell application "Terminal" to activate']
    for term, args in (
        ("x-terminal-emulator", ["-e"]),
        ("gnome-terminal", ["--"]),
        ("konsole", ["-e"]),
        ("xfce4-terminal", ["-x"]),
        ("kitty", []),
        ("alacritty", ["-e"]),
        ("xterm", ["-e"]),
    ):
        exe = shutil.which(term)
        if exe:
            return [exe, *args, "sh", "-c", f'cd "$1" && {program}; exec "${{SHELL:-sh}}"', "recap", str(folder)]
    return None


def open_app(name: str, folder: Path | None, starter=None) -> str:
    """Open the assistant app (the terminal ones in `folder`, the workspace). Returns what to tell the
    person; RecapError with what to do when it cannot be opened."""
    label = ASSISTANTS[name]
    start = starter or (lambda argv, cwd: subprocess.Popen(argv, cwd=cwd, close_fds=True))  # noqa: S603
    if name == "claude-desktop":
        argv = claude_desktop_command()
        if argv is None:
            raise RecapError(
                "recap could not find Claude Desktop to open it. Open it yourself: recap is in its tools, and it "
                "works on the workspace open here."
            )
        cwd = None
    elif name in PROGRAM:
        if folder is None:
            raise RecapError(f"Open a workspace first: {label} starts in its folder.")
        if not shutil.which(PROGRAM[name]):
            raise RecapError(
                f"{label} was not found on this computer (the `{PROGRAM[name]}` command). Install it, or choose "
                "another assistant in AI setup."
            )
        argv = terminal_command(PROGRAM[name], Path(folder))
        if argv is None:
            raise RecapError(f"recap found no terminal to open. Open one in {folder} and run `{PROGRAM[name]}`.")
        cwd = str(folder)
    else:
        raise RecapError(f"{label} opens inside recap")
    try:
        start(argv, cwd)
    except OSError as e:
        raise RecapError(f"{label} did not open ({e}). Open it yourself: recap is in its tools.") from e
    where = f" in {Path(folder).name}" if name in PROGRAM else ""
    return f"{label} is opening{where}. Ask it about this workspace: it uses recap's tools."
