"""Which assistant the app's Assistant button opens, adding IRIS to it, and opening it.

    claude-desktop   Claude (the default): IRIS is added as a plugin file the person uploads there
    opencode         OpenCode with whichever model it uses (free ones too): its desktop app (OpenCode 2)
                     opened on the workspace's folder, else the terminal one in that folder
    claude-code      Claude Code, in a terminal in the workspace's folder

The three apps use IRIS through `iris mcp` (iris.mcp_server), started by them on this computer.
IRIS is added without a workspace of its own: it then works on the folder it is started in when
that is a workspace (the terminal assistants), else on the workspace open in IRIS's app, so the
assistant is always on the workspace the person is looking at.

The choice is the person's (IRIS's user settings, `ai.assistant`), not the workspace's.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from iris.errors import IrisError

ASSISTANTS = {
    "claude-desktop": "Claude",
    "copilot": "GitHub Copilot (VS Code)",
    "opencode": "OpenCode",
    "claude-code": "Claude Code",
}
PROGRAM = {"opencode": "opencode", "claude-code": "claude"}  # the terminal assistants' commands
ABOUT = {
    "claude-desktop": "Anthropic's desktop app. IRIS finds its settings file, keeps a copy of it, and adds itself "
    "(old IRIS entries are taken out). You then quit Claude and start it again.",
    "copilot": "GitHub's assistant inside VS Code; free for verified students (GitHub Education). IRIS adds "
    "itself to Copilot's settings; VS Code opens in the workspace's folder.",
    "opencode": "An open-source assistant that works with many AI models, free ones too. Its desktop app "
    "(OpenCode 2) opens on the workspace's folder; without it, the terminal one opens there.",
    "claude-code": "Anthropic's terminal assistant. It opens in the workspace's folder.",
}


def chosen() -> str:
    from iris.ai import config

    name = config.load().assistant
    return name if name in ASSISTANTS else "claude-desktop"


def choose(name: str) -> None:
    from iris.ai import config

    if name not in ASSISTANTS:
        raise IrisError(f"unknown assistant {name!r}: one of {', '.join(ASSISTANTS)}")
    s = config.load()
    s.assistant = name
    config.save(s)


def is_added(name: str) -> bool:
    """Whether IRIS was added to this app from here."""
    from iris.ai import config

    return config.load().extra.get(f"added_{name}") == "yes"


def mark_added(name: str, added: bool = True) -> None:
    from iris.ai import config

    s = config.load()
    if added:
        s.extra[f"added_{name}"] = "yes"
    else:
        s.extra.pop(f"added_{name}", None)
    config.save(s)


def _run(argv: list[str], timeout: float = 60) -> tuple[int, str]:
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # (Windows: no console window flashes up)
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return r.returncode, (r.stdout + r.stderr).strip()


def claude_file() -> Path | None:
    """The Claude Desktop the person chose in AI setup (its settings file), if it is still found here."""
    from iris import mcp_server
    from iris.ai import config

    kept = config.load().extra.get("claude_desktop_file")
    return Path(kept) if kept and Path(kept) in mcp_server.claude_desktop_installs() else None


def choose_claude_file(file: Path | None) -> None:
    """Keep which Claude Desktop IRIS is added to (None: every one found). Until one is chosen,
    AI setup offers the one last used."""
    from iris.ai import config

    s = config.load()
    if file is None:
        s.extra["claude_desktop_file"] = "all"
    else:
        s.extra["claude_desktop_file"] = str(file)
    config.save(s)


def add(name: str, read_only: bool = False, opener=None, runner=None, only: Path | None = None) -> str:
    """Add IRIS to an assistant app, in the one step that app allows. only: of several Claude
    Desktops, the one settings file to write. Returns what to tell the person; IrisError (with what
    to do instead) when it could not be done."""
    from iris import mcp_server

    if name in ("claude-desktop", "copilot"):
        done = mcp_server.setup(name, None, read_only, only=only if name == "claude-desktop" else None)
        mark_added(name)
        return done.html()
    if name == "opencode":
        files = mcp_server.connect("opencode", None, read_only)
        mark_added(name)
        where = ", ".join(str(f) for f in files)
        how = "its desktop app" if opencode_desktop_command(Path.home()) else "it"
        return (
            f"IRIS is in OpenCode's settings ({where}), with IRIS's skills. Quit OpenCode and start it again; the "
            f"Assistant button now opens {how} on the workspace."
        )
    if name == "claude-code":
        exe = shutil.which(PROGRAM[name])
        if not exe:
            raise IrisError(
                "Claude Code was not found on this computer (the `claude` command). Install it, or copy the command "
                "under the other ways and run it where Claude Code is."
            )
        c = mcp_server.client_config(None, read_only)
        run = runner or _run
        run([exe, "mcp", "remove", "--scope", "user", "iris"])  # (an earlier entry, if any: replaced)
        code, out = run([exe, "mcp", "add", "--scope", "user", "iris", "--", c["command"], *c["args"]])
        if code != 0:
            raise IrisError(
                f"Claude Code did not take it ({out[-300:] or 'no message'}). The command is under the other ways."
            )
        mark_added(name)
        return "IRIS is added to Claude Code (for every folder). The Assistant button now opens Claude Code."
    raise IrisError(f"unknown assistant {name!r}")


def save_plugin(read_only: bool = False, opener=None) -> str:
    """Claude the other way: IRIS's plugin file, saved for the person to upload in Claude (an
    organization can switch plugin uploads off). Returns what to tell them."""
    from iris import mcp_server

    path = mcp_server.write_plugin(None, read_only)
    (opener or mcp_server.show_in_folder)(path)
    mark_added("claude-desktop")
    return (
        f"IRIS's plugin is saved: <b>{path}</b>. In Claude: <b>Customize &gt; Plugins &gt; Add plugin &gt; "
        "Upload plugin</b>, and choose that file."
    )


def save_skills(opener=None) -> str:
    """IRIS's skills as files to upload in Claude, for where a plugin cannot be (Settings >
    Capabilities > Skills). Returns what to tell the person."""
    from iris import mcp_server

    files = mcp_server.write_skills()
    (opener or mcp_server.show_in_folder)(files[0])
    return (
        f"IRIS's {len(files)} skills are saved in <b>{files[0].parent}</b>. In Claude: <b>Settings &gt; "
        "Capabilities &gt; Skills &gt; Upload skill</b>, one file at a time. (Not needed for IRIS to work: the "
        "assistant reads the same skills through IRIS's tools. Uploaded, Claude has them from the first word.)"
    )


def science_skills_state() -> str:
    """What to say about the science skills in AI setup."""
    from iris.ai import science

    n, own = len(science.folders()), len(science.bundled())
    more = f" and {n - own} more you downloaded" if science.is_fetched() else ""
    return (
        f"{own} general science skills come with IRIS{more} (statistics, plots, experimental design, image "
        "analysis, writing; Scientific Agent Skills by K-Dense, MIT). The assistant reads them through IRIS."
    )


def fetch_science_skills(download=None) -> str:
    """Get the whole collection of science skills (iris.ai.science.fetch). Returns what to tell the person."""
    from iris.ai import science

    got = science.fetch(download)
    return f"All {got['skills']} science skills are in <b>{got['folder']}</b>. The assistant reads them through IRIS."


def ask(name: str, prompt: str, folder: Path | None, starter=None, copy=None) -> str:
    """Hand the assistant a request made in IRIS's app. IRIS cannot type into another app's chat:
    the prompt is put on the clipboard (copy(text)) and the app is opened, so the person pastes it
    and presses Enter. Claude Code takes the prompt as it starts, so nothing is pasted there. The
    request is also kept for the agent (iris.agentwork.ask): typing "go" is enough.
    Returns what to tell the person."""
    if copy is not None:
        copy(prompt)
    label = ASSISTANTS[name]
    if name == "claude-code" and folder is not None and shutil.which(PROGRAM[name]):
        said = prompt.replace('"', "'")
        argv = terminal_command(f'{PROGRAM[name]} "{said}"', Path(folder))
        if argv is not None:
            start = starter or (lambda a, cwd: subprocess.Popen(a, cwd=cwd, close_fds=True))  # noqa: S603
            start(argv, str(folder))
            return f"{label} is opening with your request. The image locks when it starts."
    if name == "claude-desktop":
        # Claude's desktop app opens a new chat with the request already written in it (its claude://
        # link): the person presses Enter there. Without the link (an older Claude, or it is not
        # registered) the app is opened as before and the person pastes.
        argv = claude_chat_command(prompt)
        if argv is not None:
            start = starter or (lambda a, cwd: subprocess.Popen(a, cwd=cwd, close_fds=True))  # noqa: S603
            try:
                start(argv, None)
                return (f"{label} is opening a new chat with your request written in it: press Enter there. "
                        "(If the box is empty, paste: the request is copied too.) The image locks when the "
                        "assistant starts.")  # fmt: skip
            except OSError:
                pass
    opened = open_app(name, folder, starter)
    how = "press Ctrl+V (Mac: Cmd+V) in its chat and Enter, or just type: go" if copy is not None else "type: go"
    return f"{opened.split('.')[0]}. Your request is copied: {how}. The image locks when the assistant starts."


def nudge(name: str, text: str, folder: Path | None, starter=None, copy=None) -> str:
    """The person answered the assistant (accepted a step, sent one back) and it is not waiting: it
    ended its turn, as it is told to, so that it does not spend turns asking. Its chat has the whole
    work in it, so no new chat is opened: what to go on with is copied, a desktop app is brought to
    the front, and the person writes "go" there (or pastes). Returns what to tell the person."""
    if copy is not None:
        copy(text)
    label = ASSISTANTS[name]
    how = 'type "go" in its chat and press Enter (what to go on with is copied too: Ctrl+V, Mac Cmd+V)'
    try:  # (an app with a window: opening it again brings the one that runs to the front; a terminal
        # assistant would get a new terminal, a new session without the work in it: not opened)
        window = name in ("claude-desktop", "copilot") or (
            name == "opencode" and folder is not None and bool(opencode_desktop_command(Path(folder)))
        )
    except (IrisError, OSError):
        window = False
    if window:
        try:
            open_app(name, folder, starter)
            return f"{label} is in front: {how}."
        except (IrisError, OSError):
            pass
    return f"The assistant ({label}) goes on when you write to it: {how}."


LINK_LIMIT = 1800  # characters of a claude:// link IRIS sends (Windows cuts longer links short)
SHORT_REQUEST = (
    "Do the request I made in IRIS's app: call IRIS's workspace_overview tool, it shows the request "
    "(request_from_the_person). Start now."
)


def claude_chat_link(prompt: str) -> str:
    """The link that opens a new chat in Claude's desktop app with `prompt` written in its box
    (claude://claude.ai/new?q=...; the person reviews it and presses Enter). A request too long for
    a link is replaced by a short one that sends the assistant to the request IRIS keeps for it."""
    from urllib.parse import quote

    url = "claude://claude.ai/new?q=" + quote(prompt, safe="")
    return url if len(url) <= LINK_LIMIT else "claude://claude.ai/new?q=" + quote(SHORT_REQUEST, safe="")


def claude_chat_command(prompt: str) -> list[str] | None:
    """How to open Claude's desktop app on a new chat with the prompt written in it, or None when
    this computer does not know the claude:// link (then: open the app, the person pastes)."""
    url = claude_chat_link(prompt)
    if _system() == "mac":
        return ["open", url] if claude_desktop_command() is not None else None
    if _system() == "windows":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "claude") as key:
                winreg.QueryValueEx(key, "URL Protocol")
        except (ImportError, OSError):
            return None
        return ["rundll32.exe", "url.dll,FileProtocolHandler", url]  # (the link's handler; no shell reads the link)
    opener = shutil.which("xdg-open")
    mime = shutil.which("xdg-mime")
    if not opener or not mime:
        return None
    code, out = _run([mime, "query", "default", "x-scheme-handler/claude"], timeout=10)
    return [opener, url] if code == 0 and out.strip() else None


def vscode_command() -> str | None:
    """VS Code's `code` command on this computer, or None."""
    exe = shutil.which("code") or shutil.which("code-insiders")
    if exe:
        return exe
    home = Path.home()
    spots = {
        "windows": [
            Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
            / "Programs/Microsoft VS Code/bin/code.cmd",
            Path(os.environ.get("PROGRAMFILES") or "C:/Program Files") / "Microsoft VS Code/bin/code.cmd",
        ],
        "mac": [
            Path("/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"),
            home / "Applications/Visual Studio Code.app/Contents/Resources/app/bin/code",
        ],
        "linux": [Path("/usr/bin/code"), Path("/snap/bin/code")],
    }[_system()]
    return next((str(s) for s in spots if s.is_file()), None)


def _system() -> str:
    return "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"


def _open_program(path: Path) -> list[str] | None:
    """How to start a program a person pointed at: an .app, a shortcut, a .desktop entry, a file to run."""
    if not path.exists():
        return None
    low = path.name.lower()
    if _system() == "mac":
        return ["open", str(path)] if low.endswith(".app") else [str(path)]
    if _system() == "windows":
        return [str(path)] if low.endswith(".exe") else ["cmd.exe", "/c", "start", "", str(path)]
    if low.endswith(".desktop"):
        launcher = shutil.which("gtk-launch")
        return [launcher, path.stem] if launcher else None
    return [str(path)] if path.is_file() else None


def _windows_claude() -> list[str] | None:
    """Claude Desktop on Windows, wherever it was installed: a shortcut (Start menu, desktop,
    taskbar), the program Windows has registered for it (App Paths, or the claude:// link every
    install registers), the folders installers use, or the one that is running now."""
    home = Path.home()
    appdata = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    menus = [
        appdata / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA") or "C:/ProgramData") / "Microsoft/Windows/Start Menu/Programs",
        appdata / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar",
    ]
    # (a desktop, OneDrive's among them: its own shortcuts only, not the folders of data people keep there)
    desktops = [home / "Desktop", *sorted(home.glob("OneDrive*/Desktop")),
                Path(os.environ.get("PUBLIC") or "C:/Users/Public") / "Desktop"]  # fmt: skip
    for menu, where in [*((m, "**/Claude*.lnk") for m in menus), *((d, "Claude*.lnk") for d in desktops)]:
        for link in sorted(menu.glob(where)) if menu.is_dir() else []:
            if "code" not in link.stem.lower():  # (Claude Code is another program)
                return ["cmd.exe", "/c", "start", "", str(link)]
    try:
        import winreg

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                key = r"Software\Microsoft\Windows\CurrentVersion\App Paths\claude.exe"
                exe = Path(str(winreg.QueryValue(hive, key)).strip('"'))
                if exe.is_file():
                    return [str(exe)]
            except OSError:
                pass
    except ImportError:
        winreg = None
    system = [Path(os.environ[k]) / "Claude" for k in ("PROGRAMFILES", "PROGRAMFILES(X86)") if os.environ.get(k)]
    folders = [local / "AnthropicClaude", local / "Programs" / "Claude", local / "Programs" / "claude-desktop", *system]
    for folder in folders:
        for exe in (folder / "claude.exe", folder / "Claude.exe", *sorted(folder.glob("app-*/claude.exe"))[-1:]):
            if exe.is_file():
                return [str(exe)]
    if winreg is not None:  # (the link every install registers, from the Store too: Windows knows where it is)
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "claude") as key:
                winreg.QueryValueEx(key, "URL Protocol")
            return ["cmd.exe", "/c", "start", "", "claude://"]
        except OSError:
            pass
    packages = local / "Packages"
    if packages.is_dir() and any(packages.glob("*Claude*")):
        return ["cmd.exe", "/c", "start", "", "claude://"]
    code, out = _run(  # (running now, from anywhere: a portable copy, another drive)
        ["powershell", "-NoProfile", "-Command", "(Get-Process claude -ErrorAction SilentlyContinue | "
         "Where-Object {$_.MainWindowHandle -ne 0 -and $_.Path -notmatch 'claude-code|\\\\\\.local\\\\'} | "
         "Select-Object -First 1).Path"], timeout=10)  # (Claude Code's program has the same name)  # fmt: skip
    exe = Path(out.strip().splitlines()[-1]) if code == 0 and out.strip() else None
    if exe is not None and exe.is_file() and exe.name.lower() == "claude.exe":
        return [str(exe)]
    return None


def _linux_claude() -> list[str] | None:
    """Claude Desktop on Linux (there is no official build: a community package, a Nix package, an
    AppImage, a Flatpak): its command, its desktop entry, an AppImage, or the claude:// link."""
    for name in ("claude-desktop", "claude-desktop-bin", "claude-desktop-native", "claude-desktop-fhs"):
        exe = shutil.which(name)
        if exe:
            return [exe]
    home = Path.home()
    data = [Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share"),
            *(Path(d) for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d),
            home / ".nix-profile/share", Path("/run/current-system/sw/share"),
            Path(f"/etc/profiles/per-user/{os.environ.get('USER', '')}/share"),
            home / ".local/share/flatpak/exports/share", Path("/var/lib/flatpak/exports/share")]  # fmt: skip
    launcher = shutil.which("gtk-launch")
    for folder in data:
        apps = folder / "applications"
        for entry in sorted(apps.glob("*[Cc]laude*.desktop")) if apps.is_dir() else []:
            if "code" in entry.stem.lower():
                continue
            if launcher:
                return [launcher, entry.stem]
            try:
                line = next(x for x in entry.read_text(encoding="utf-8", errors="replace").splitlines()
                            if x.startswith("Exec="))  # fmt: skip
            except (OSError, StopIteration):
                continue
            argv = [a for a in line[5:].split() if not a.startswith("%")]
            if argv and (shutil.which(argv[0]) or Path(argv[0]).is_file()):
                return argv
    for folder in (home / "Applications", home / "AppImages", home / ".local/bin", home / "Downloads"):
        for image in sorted(folder.glob("[Cc]laude*.AppImage")) if folder.is_dir() else []:
            if os.access(image, os.X_OK):
                return [str(image)]
    opener, mime = shutil.which("xdg-open"), shutil.which("xdg-mime")
    if opener and mime:
        code, out = _run([mime, "query", "default", "x-scheme-handler/claude"], timeout=10)
        if code == 0 and out.strip():
            return [opener, "claude://"]
    return None


def claude_desktop_program() -> Path | None:
    """Claude Desktop's program where the person said it is: the environment variable
    IRIS_CLAUDE_DESKTOP, or the one chosen in AI setup (kept in IRIS's AI settings)."""
    from iris.ai import config

    try:
        kept = config.load().extra.get("claude_desktop_app")
    except Exception:  # noqa: BLE001
        kept = None
    said = os.environ.get("IRIS_CLAUDE_DESKTOP") or kept
    return Path(str(said).strip()).expanduser() if said and str(said).strip() else None


def set_claude_desktop_program(path: Path | None) -> None:
    """Keep where Claude Desktop's program is (None: forget it). IrisError if IRIS cannot start it."""
    from iris.ai import config

    s = config.load()
    if path is None:
        s.extra.pop("claude_desktop_app", None)
    else:
        if _open_program(Path(path).expanduser()) is None:
            raise IrisError(f"{path} is not a program IRIS can start")
        s.extra["claude_desktop_app"] = str(Path(path).expanduser())
    config.save(s)


def claude_desktop_command() -> list[str] | None:
    """How to bring up Claude Desktop on this computer, or None if IRIS cannot find it. Where the
    person said its program is (claude_desktop_program) comes first; then every place it is known
    to be installed to, and what the system has registered for it."""
    said = claude_desktop_program()
    if said is not None:
        argv = _open_program(said)
        if argv is not None:
            return argv
    home = Path.home()
    if _system() == "mac":
        apps = [Path("/Applications/Claude.app"), home / "Applications" / "Claude.app"]
        if any(a.exists() for a in apps):
            return ["open", "-a", "Claude"]
        # anywhere else (another folder, another disk): Spotlight knows the app by what it is
        code, out = _run(["mdfind", "kMDItemCFBundleIdentifier == 'com.anthropic.claudefordesktop'"], timeout=10)
        there = [line for line in out.splitlines() if line.endswith(".app") and Path(line).exists()]
        if code == 0 and there:
            return ["open", there[0]]
        for folder in (Path("/Applications"), home / "Applications", home / "Desktop", home / "Downloads"):
            for app in sorted(folder.glob("*/Claude.app")) if folder.is_dir() else []:
                return ["open", str(app)]
        return None
    if _system() == "windows":
        return _windows_claude()
    return _linux_claude()


def opencode_desktop_command(folder: Path) -> list[str] | None:
    """How to open OpenCode's desktop app (OpenCode 2) on a folder, or None if it is not found on
    this computer. The app registers the opencode:// link; opencode://open-project?directory=<folder>
    opens that folder as a project (in the running app, if it is running), so IRIS, started there by
    the app, works on that workspace."""
    from urllib.parse import quote

    url = "opencode://open-project?directory=" + quote(str(Path(folder)), safe="")
    home = Path.home()
    if _system() == "mac":
        apps = [Path("/Applications/OpenCode.app"), home / "Applications" / "OpenCode.app"]
        return ["open", url] if any(a.exists() for a in apps) else None
    if _system() == "windows":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "opencode") as key:
                winreg.QueryValueEx(key, "URL Protocol")
        except (ImportError, OSError):
            return None
        return ["rundll32.exe", "url.dll,FileProtocolHandler", url]  # (the link's handler; no shell reads the link)
    opener = shutil.which("xdg-open")
    mime = shutil.which("xdg-mime")
    if not opener or not mime:
        return None
    code, out = _run([mime, "query", "default", "x-scheme-handler/opencode"], timeout=10)
    return [opener, url] if code == 0 and out.strip() else None


def terminal_command(program: str, folder: Path) -> list[str] | None:
    """A new terminal window in `folder` running `program` (which stays open when it ends), or None
    if IRIS knows no terminal on this computer."""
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
            return [exe, *args, "sh", "-c", f'cd "$1" && {program}; exec "${{SHELL:-sh}}"', "iris", str(folder)]
    return None


def open_app(name: str, folder: Path | None, starter=None) -> str:
    """Open the assistant app (the terminal ones in `folder`, the workspace). Returns what to tell the
    person; IrisError with what to do when it cannot be opened."""
    label = ASSISTANTS[name]
    start = starter or (lambda argv, cwd: subprocess.Popen(argv, cwd=cwd, close_fds=True))  # noqa: S603
    desktop = False
    if name == "claude-desktop":
        argv = claude_desktop_command()
        if argv is None:
            raise IrisError(
                "IRIS could not find Claude's desktop app to open it. Open it yourself: IRIS is in its tools, and it "
                "works on the workspace open here. To have IRIS open it: Menu > AI setup > Claude is somewhere "
                "else..., and choose its program."
            )
        cwd = None
    elif name == "copilot":
        if folder is None:
            raise IrisError("Open a workspace first: VS Code opens its folder.")
        code = vscode_command()
        if code is None:
            raise IrisError(
                "VS Code was not found on this computer. Install it (code.visualstudio.com), sign in to GitHub in "
                "it, and press this again."
            )
        argv = (["cmd.exe", "/c"] if code.lower().endswith((".cmd", ".bat")) else []) + [code, str(folder)]
        cwd = str(folder)
    elif name == "opencode" and folder is not None and opencode_desktop_command(Path(folder)):
        argv = opencode_desktop_command(Path(folder))  # (its desktop app, when this computer has it)
        cwd = str(folder)
        desktop = True
    elif name in PROGRAM:
        if folder is None:
            raise IrisError(f"Open a workspace first: {label} starts in its folder.")
        if not shutil.which(PROGRAM[name]):
            extra = " (nor its desktop app: opencode.ai/download)" if name == "opencode" else ""
            raise IrisError(
                f"{label} was not found on this computer (the `{PROGRAM[name]}` command{extra}). Install it, or "
                "choose another assistant in AI setup."
            )
        argv = terminal_command(PROGRAM[name], Path(folder))
        if argv is None:
            raise IrisError(f"IRIS found no terminal to open. Open one in {folder} and run `{PROGRAM[name]}`.")
        cwd = str(folder)
    else:
        raise IrisError(f"unknown assistant {name!r}")
    try:
        start(argv, cwd)
    except OSError as e:
        raise IrisError(f"{label} did not open ({e}). Open it yourself: IRIS is in its tools.") from e
    if name == "copilot":
        return (
            f"VS Code is opening {Path(folder).name}. Open Copilot Chat there, choose Agent, and ask about this "
            "workspace."
        )
    if desktop:
        return (
            f"OpenCode's desktop app is opening on {Path(folder).name}. Ask it about this workspace: it uses "
            "IRIS's tools."
        )
    where = f" in {Path(folder).name}" if name in PROGRAM else ""
    return f"{label} is opening{where}. Ask it about this workspace: it uses IRIS's tools."
