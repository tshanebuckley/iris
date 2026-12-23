# Installing recap: every way

Lab computers: use **recap Setup** or the release zip ([guide page 1](guide/1-install.md)). This page is for
installing from source and for building bundles.

| System | Status |
|---|---|
| Linux x86-64 | Supported; developed and validated here |
| Windows 10/11 (x64), native | Supported (pixi or pip). StarDist/TensorFlow come from PyPI on Windows |
| Windows via WSL2 | Supported: it is Linux. Keep images in the Linux filesystem (`~/data`), not `/mnt/c` |
| Mac with Apple silicon (M1 or later), macOS 13.3 or later | Supported |
| Intel Mac, Windows on ARM | Not supported (no TensorFlow 2.21 builds) |

Windows and macOS are tested by CI only; the real-image validation was done on Linux.

### pixi (recommended, all systems)

pixi installs Python, TensorFlow and napari, and installs recap in **editable** mode, so the `recap` command is available in
every environment. Tested with pixi 0.84.2 (Python 3.12). Install pixi first:

- Linux, Mac, WSL2: `curl -fsSL https://pixi.sh/install.sh | sh`
- Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm -useb https://pixi.sh/install.ps1 | iex"`

Then, in a terminal (on Windows: PowerShell or Windows Terminal) in the unpacked folder:

```bash
cd recap                     # the unpacked folder (recap-<version> from a release zip)
pixi install                 # default environment: StarDist + desktop app + recap
pixi run test                # tests, under a minute
```

Use `pixi run recap ...`, or `pixi shell` and then plain `recap ...`.
Commit the `pixi.lock` that the first install writes: it covers all three systems,
so every machine gets the same packages.

**Windows notes.** Keep the project in a short path such as `C:\Users\you\recap`: TensorFlow
has deeply nested files, and if an install stops with a path-length error, enable Windows long-path
support (a one-time administrator setting; ask IT if you cannot change it). In settings files,
write Windows paths with forward slashes (`C:/Users/you/data/*.tif`), which avoids YAML's
backslash escapes. GPU TensorFlow is not available on native Windows; StarDist runs on the CPU
(fine for this pipeline), or use WSL2 for GPU.

**Linux notes.** The app draws with OpenGL. On NixOS, `recap gui` finds the system's graphics
driver in `/run/opengl-driver` by itself (it needs `hardware.graphics.enable = true;`); a VM or
remote desktop without a GPU needs Mesa. Details: [`gui.md`](gui.md#code) (OpenGL).

**Automatic activation with direnv** (optional; Linux, Mac, WSL2): the repo includes an
`.envrc` that activates the default pixi environment whenever you `cd` into the folder, so
`recap`, `pytest` and `ruff` work without `pixi run`. It reloads when `pixi.lock` changes.
Allow it once per clone:

```bash
direnv allow
```

(Install direnv and its shell hook first: https://direnv.net. On Windows, use
`pixi shell` instead.)

### recap Setup (the easiest; online or from a flash drive)

Each GitHub Release has a small installer app per system: `recap-setup-windows.exe`,
`recap-setup-macos.zip` (*recap Setup.app*) and `recap-setup-linux`. Run it and press **Install**.
It downloads what is missing into a **kit**, the folder `recap-kit/` next to itself (each file
checked against its SHA-256, interrupted downloads resumed), and runs recap's own installer. recap
goes into a folder named for the version installed, older versions next to it are removed, and a
message box says at the end that recap is installed (and where), or that it is not and why.

**For computers without internet:** tick the systems under *Download for offline use* (Windows,
Mac, Linux), press **Download for offline use**, then **Copy to a flash drive...**: it copies the
kit and the Setup app for each of those systems. On the other computer, run Setup from the drive:
it installs from the kit, with no internet. The kit for one system is about 1.4 GB.

From a terminal: `recap-setup --download --system win-64 --system osx-arm64`, `--install
[FOLDER]`, `--copy-to /media/usb`, `--list`. The
app is not code-signed yet: Windows asks *More info > Run anyway*; on a Mac, right-click *recap
Setup* > *Open* the first time. Source: `packaging/setup/` (Python's standard library and tkinter,
built with PyInstaller by `packaging/setup/build.py`).

### Offline bundle (flash drive)

For computers without pixi or internet: each GitHub Release has one zip per system
(`recap-<version>-win-64.zip`, `-osx-arm64.zip`, `-linux-64.zip`, about 1.4 GiB each) with
everything recap needs, including the StarDist model. Copy the zip to the drive, unzip it on the
target computer and double-click **Install recap.exe** (Windows; publisher Shane Buckley, not yet
signed, so Windows asks: More info > Run anyway) or **Install recap.command** (Mac), or run
`./install.sh` (Linux). It installs into the user's folder without administrator rights, puts a
recap icon on the desktop, removes older versions next to it, takes a few minutes, and ends with a
message that recap is installed (or that it is not, and why). It needs about 12 GB free while
installing (7 GB once installed). Build a bundle yourself with `pixi run bundle win-64` (or `osx-arm64`,
`linux-64`; any system can build any of them), into `dist/`.





### pip + venv (tested with Python 3.13 on Linux)

```bash
python3 -m venv .venv && source .venv/bin/activate     # Windows: py -m venv .venv; .venv\Scripts\activate
pip install -r requirements.txt      # pinned, tested versions (StarDist, TensorFlow CPU)
pip install -e .                     # installs the recap command (editable)
pytest -q
```

`requirements.txt` picks `tensorflow-cpu` on Linux/Windows and `tensorflow` on Mac (no
`tensorflow-cpu` for Mac). Add `pip install -e ".[gui]"` for the desktop app (napari, Qt).

### conda

```bash
conda env create -f environment.yml && conda activate recap && pip install -e ".[gui]"
```
