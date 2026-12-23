# 1. Install, open, uninstall

[← Guide](README.md) · Next: [2. Workspace →](2-workspace-and-images.md)

## Install

No administrator and, on the lab PC, no internet is needed. recap needs about 12 GB free while
installing (7 GB once installed).

| System | With recap Setup (easiest) | By hand |
|---|---|---|
| **Windows** | On a computer with internet: run `recap-setup-windows.exe` from the release, tick the systems under *Download for offline use*, **Download for offline use**, then **Copy to a flash drive...**. On each lab PC: run it from the drive and press **Install** | Unzip `recap-<version>-win-64.zip`, double-click **Install recap.exe** |
| **Mac** (Apple silicon, macOS 13.3 or later) | The same with *recap Setup.app* | Unzip `recap-<version>-osx-arm64.zip`, double-click **Install recap.command** |
| **Developers** | | [From source](../install.md): `pixi install`, `pixi run recap gui` |

A message box says at the end that recap is installed (and where), or that it is not and why. A
**recap** icon is on the desktop.

| Watch out for | |
|---|---|
| Windows: "Windows protected your PC" / *Unknown publisher* | The installer is not signed yet: **More info** > **Run anyway**. Publisher: Shane Buckley |
| Mac: the installer is blocked | Right-click > **Open** > **Open** |
| Long paths (Windows) | Unzip to a short path such as `C:\Users\you\recap` |

## Open the app

Double-click the icon (or `recap gui`). recap opens on **Home** with the last workspace you used;
the first time it asks you to open a folder. Double-clicking again brings the open window to the
front. An old icon left over after moving recap: run `recap desktop-icon` once.

![Home](../images/home.png)

## Update

Install the new version the same way. The installer removes older versions next to the new one
(set `RECAP_KEEP_OLDER=1` to keep them). Your workspaces, settings and trained models are never
touched, and AI apps that recap was added to keep working.

## When something goes wrong

| What | Where |
|---|---|
| An action could not be finished | A window says what failed; recap goes on. The details are in the log |
| recap closed by itself | It starts again and says so, with the log of that start. What was saved (accepted masks, drafts, settings) is intact |
| The log files | **Menu > Logs folder**, or `recap logs`. One file per start, named by its date and time (`recap-gui-20261223-141502-4312.log`) |
| How long they are kept | 7 days, and at most 10 MB together: `logs.max_age_days` and `logs.max_total_mb` in recap's `settings.yaml` (`recap logs --max-age-days 30 --max-total-mb 100`) |
| Is everything connected? | **Menu > Health check...**, or `recap health`: the app, the assistant and its connection, locked images, the last crash |

## Uninstall

| Where | How |
|---|---|
| Windows | Settings > Apps > **recap** > Uninstall |
| A terminal (any system) | `recap uninstall` (`--all-versions`, `--remove-settings`, `--remove-model`) |

The app itself has no uninstall button (7.0.0).

It removes the program, its icons and its Settings > Apps entry; optionally older versions, your
recap settings and the downloaded StarDist model. **Your workspaces are never touched.** The
program's folder goes a moment after recap closes (on Windows this can take a few minutes; if it
stays, `recap-uninstall-<number>.log` in `%TEMP%` says why). From a source checkout only the icons
are removed.
