# 1. Install, open, uninstall

[← Guide](README.md) · Next: [2. Workspace →](2-workspace-and-images.md)

## Install from a flash drive (Windows)

*As a lab member, I install recap from a flash drive on the lab PC without admin rights or internet.*

**With recap Setup (easiest):** on a computer with internet, download `recap-setup-windows.exe`
from the release and run it (Windows may warn: **More info** > **Run anyway**). Tick what the lab
PCs need (recap is ticked; the assistant's built-in AI model, 3 GB, and its
graphics-card build are optional and not ticked: tick them only if the assistant should work
offline with recap's own model), tick *Windows* (and *Mac*
for the Mac) under *Download for offline use*, press **Download for offline use**, then **Copy to
a flash drive...** and choose the drive. On each lab PC, run `recap-setup-windows.exe` from the
drive and press **Install**: everything installs from the drive's kit, with no internet.

**By hand (the bundle's own installer):**

1. Copy `recap-<version>-win-64.zip` from the GitHub release to a USB drive, and with it the
   assistant's built-in AI model, which the release carries as two files of 1.4 GB
   (`Qwen_Qwen3.5-4B-Q4_K_M.gguf.part1of2` and `.part2of2`), in the same folder as the zip.
2. On the PC: copy them all into one folder, unzip the zip(s) there (right-click > *Extract
   All...*), then double-click **Install recap.exe** in the unzipped recap folder.
3. When it finishes, a **recap** icon is on the desktop, and recap is listed in Settings > Apps
   (publisher: Shane Buckley). Nothing else needs the internet. The installer installs the AI
   model from the two parts and ends by checking that the built-in AI works on this PC (a minute
   or two).

**Done when:** the installer finished without asking for an administrator, the icon opens the
app, it works with Wi-Fi off, and the installer's last check says *the built-in AI works on this
computer*. Without the model parts recap installs and works the same; the assistant's model can
be added later.

**Watch out for:**
- Windows may say it cannot verify the publisher ("Windows protected your PC", or *Unknown
  publisher*): the installer is not yet signed with a code-signing certificate. Click **More
  info** > **Run anyway** (or **Run**). Its Properties > Details show the publisher, Shane Buckley.
- Disk space: recap needs about 12 GB free while installing (about 7 GB once installed), and
  3 GB more for the AI model. Unzip to
  a short path such as `C:\Users\you\recap`; very long paths can fail on Windows.

## Install on a Mac

*As a Mac user, I install and open recap the same way.*

1. Unzip `recap-<version>-osx-arm64.zip`, with the two AI model parts in the same folder as
   the zip (as for Windows).
2. Double-click **Install recap.command**. If macOS blocks it: right-click > Open > Open.
3. Open **recap.app** on the desktop.

**Done when:** the app opens. Only Apple-silicon Macs with macOS 13.3 or later are supported
(Apple menu > About This Mac says "Apple M…" and the macOS version). Write down every security prompt macOS shows, for the README.

**Developers** install from the repository instead: install [pixi](https://pixi.sh), then
`pixi install` and `pixi run recap gui` in the recap folder (see the main README).

## Open the app

*As a lab member, I open recap from the desktop icon and always get the same single window.*

Double-click the icon (or `recap gui` in a terminal). It opens the last workspace you used; the
very first time, the example workspace if this copy of recap has one (installs from the
repository do), otherwise it asks you to open a folder. Double-clicking again brings the open
window to the front instead of starting a second copy. recap opens on **Home**: the workspace
and its images, grouped by staining. Double-click an image to open the image window: the image on
the left and its four steps on the right ([page 3](3-one-image.md)).

**Done when:** Home, on your last workspace. If an old icon is left over after moving
recap, run `recap desktop-icon` once: it removes recap's old icons and makes one new one.

## Uninstall recap

*As a lab member, I uninstall recap (for example before installing a new version, or on a
computer that no longer needs it) without losing any workspace.*

| In the app | In a terminal |
|---|---|
| Images tab > More > **Uninstall recap...**: tick what else should go, **Uninstall and close recap** | `recap uninstall` (asks first; `--yes` does not) |
| Windows: Settings > Apps > **recap** > Uninstall (runs the same, in a terminal window) | `--all-versions`, `--remove-settings`, `--remove-model` |

It removes the installed program (its folder: a moment after recap closes, since a running
program cannot delete itself), its desktop and Start-menu icons, and its Settings > Apps entry.
Optionally also older installed versions next to it, your recap settings (your
name, recent workspaces, logs, the assistant's saved keys and sign-ins, the GitHub token, and
downloaded modules) and the pretrained StarDist model in `~/.keras` (shared by every
recap installation on the computer).

**Your workspaces are never touched**: images, counts, corrected masks, settings and trained
models stay in their folders. Install a new version and open them again.

**Done when:** the icons are gone at once, the program's folder is gone after recap closed
(about 7 GB of files: on Windows this can take a few minutes), recap is no longer in Settings >
Apps, and your workspaces are unchanged.

**Watch out for:** in a source checkout (pixi, for developers) only the icons are removed; delete
the folder yourself. On Windows, if the folder is still there after a few minutes,
`recap-uninstall-<number>.log` in your temp folder (type `%TEMP%` in File Explorer's address bar)
says what happened, such as a file still in use; close that program and delete the folder. Each installed version takes about 7 GB: `--all-versions` (or the tick box)
removes old ones too.

## Updating

Install the new version the same way (recap Setup, or the release's zip and **Install recap**).
The installer removes older versions of recap next to the new one, and what they left behind (the
Cellpose add-on of recap before 5.14). If the folder you install into already holds a recap, that
one is replaced: close recap first. Your workspaces, settings, trained models and the AI model are
never touched. To keep an older version, set `RECAP_KEEP_OLDER=1` before running the installer;
`recap remove-older` does the same clean-up by hand.
