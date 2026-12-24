# 1. Install, open, uninstall

[← Guide](README.md) · Next: [2. Workspace →](2-workspace-and-images.md)

## Install

No administrator and, on the lab PC, no internet is needed. IRIS needs about 12 GB free while
installing (7 GB once installed).

| System | With IRIS Setup (easiest) | By hand |
|---|---|---|
| **Windows** | On a computer with internet: run `iris-setup-windows.exe` from the release, tick the systems under *Download for offline use*, **Download for offline use**, then **Copy to a flash drive...**. On each lab PC: run it from the drive and press **Install** | Unzip `iris-<version>-win-64.zip`, double-click **Install IRIS.exe** |
| **Mac** (Apple silicon, macOS 13.3 or later) | The same with *IRIS Setup.app* | Unzip `iris-<version>-osx-arm64.zip`, double-click **Install IRIS.command** |
| **Developers** | | [From source](../install.md): `pixi install`, `pixi run iris gui` |

A message box says at the end that IRIS is installed (and where), or that it is not and why. A
**IRIS** icon is on the desktop.

| Watch out for | |
|---|---|
| Windows: "Windows protected your PC" / *Unknown publisher* | The installer is not signed yet: **More info** > **Run anyway**. Publisher: Shane Buckley |
| Mac: the installer is blocked | Right-click > **Open** > **Open** |
| Long paths (Windows) | Unzip to a short path such as `C:\Users\you\iris` |

## Coming from recap

IRIS is recap under a new name (from version 7). Install IRIS as above; nothing has to be done first.

| What you had | What happens |
|---|---|
| The recap program and its desktop icon | The installer removes them, as it does an older version |
| A workspace | The first time IRIS opens it, its files are renamed (`recap.yaml` → `iris.yaml`, `recap-data` → `iris-data`, and so on) and a message lists them. Images, masks, counts and settings are unchanged. recap can no longer open it |
| Your settings and saved sign-ins | Copied to IRIS's settings folder the first time IRIS starts |
| recap in Claude or another AI app | **Menu > AI setup... > Add IRIS** once: it replaces recap's entry |
| Modules and notebooks written for recap | They keep working as they are |

In a terminal the command is now `iris` (`iris gui`, `iris run`), not `recap`.
[The details](../install.md#coming-from-recap).

## Open the app

Double-click the icon (or `iris gui`). IRIS opens on **Home** with the last workspace you used;
the first time it asks you to open a folder. Double-clicking again brings the open window to the
front. An old icon left over after moving IRIS: run `iris desktop-icon` once.

![Home](../images/home.png)

## Update

Install the new version the same way. The installer removes older versions next to the new one
(set `IRIS_KEEP_OLDER=1` to keep them). Your workspaces, settings and trained models are never
touched, and AI apps that IRIS was added to keep working.

## When something goes wrong

| What | Where |
|---|---|
| An action could not be finished | A window says what failed; IRIS goes on. The details are in the log |
| IRIS closed by itself | It starts again and says so, with the log of that start. What was saved (accepted masks, drafts, settings) is intact |
| The log files | **Menu > Logs folder**, or `iris logs`. One file per start, named by its date and time (`iris-gui-20261223-141502-4312.log`) |
| How long they are kept | 7 days, and at most 10 MB together: `logs.max_age_days` and `logs.max_total_mb` in IRIS's `settings.yaml` (`iris logs --max-age-days 30 --max-total-mb 100`) |
| Is everything connected? | **Menu > Health check...**, or `iris health`: the app, the assistant and its connection, locked images, the last crash |

## Uninstall

| Where | How |
|---|---|
| Windows | Settings > Apps > **IRIS** > Uninstall |
| A terminal (any system) | `iris uninstall` (`--all-versions`, `--remove-settings`, `--remove-model`) |

The app itself has no uninstall button (7.0.0).

It removes the program, its icons and its Settings > Apps entry; optionally older versions, your
iris settings and the downloaded StarDist model. **Your workspaces are never touched.** The
program's folder goes a moment after IRIS closes (on Windows this can take a few minutes; if it
stays, `iris-uninstall-<number>.log` in `%TEMP%` says why). From a source checkout only the icons
are removed.
