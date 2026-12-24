# Installing IRIS: every way

Lab computers: use **IRIS Setup** or the release zip ([guide page 1](guide/1-install.md)). This page is for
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

pixi installs Python, TensorFlow and napari, and installs IRIS in **editable** mode, so the `iris` command is available in
every environment. Tested with pixi 0.84.2 (Python 3.12). Install pixi first:

- Linux, Mac, WSL2: `curl -fsSL https://pixi.sh/install.sh | sh`
- Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm -useb https://pixi.sh/install.ps1 | iex"`

Then, in a terminal (on Windows: PowerShell or Windows Terminal) in the unpacked folder:

```bash
cd iris                     # the unpacked folder (iris-<version> from a release zip)
pixi install                 # default environment: StarDist + desktop app + IRIS
pixi run test                # tests, under a minute
```

Use `pixi run iris ...`, or `pixi shell` and then plain `iris ...`.
Commit the `pixi.lock` that the first install writes: it covers all three systems,
so every machine gets the same packages.

**Windows notes.** Keep the project in a short path such as `C:\Users\you\iris`: TensorFlow
has deeply nested files, and if an install stops with a path-length error, enable Windows long-path
support (a one-time administrator setting; ask IT if you cannot change it). In settings files,
write Windows paths with forward slashes (`C:/Users/you/data/*.tif`), which avoids YAML's
backslash escapes. GPU TensorFlow is not available on native Windows; StarDist runs on the CPU
(fine for this pipeline), or use WSL2 for GPU.

**Linux notes.** The app draws with OpenGL. On NixOS, `iris gui` finds the system's graphics
driver in `/run/opengl-driver` by itself (it needs `hardware.graphics.enable = true;`); a VM or
remote desktop without a GPU needs Mesa. Details: [`gui.md`](gui.md#code) (OpenGL).

**Automatic activation with direnv** (optional; Linux, Mac, WSL2): the repo includes an
`.envrc` that activates the default pixi environment whenever you `cd` into the folder, so
`iris`, `pytest` and `ruff` work without `pixi run`. It reloads when `pixi.lock` changes.
Allow it once per clone:

```bash
direnv allow
```

(Install direnv and its shell hook first: https://direnv.net. On Windows, use
`pixi shell` instead.)

### IRIS Setup (the easiest; online or from a flash drive)

Each GitHub Release has a small installer app per system: `iris-setup-windows.exe`,
`iris-setup-macos.zip` (*IRIS Setup.app*) and `iris-setup-linux`. Run it and press **Install**.
It downloads what is missing into a **kit**, the folder `iris-kit/` next to itself (each file
checked against its SHA-256, interrupted downloads resumed), and runs IRIS's own installer. IRIS
goes into a folder named for the version installed, older versions next to it are removed, and a
message box says at the end that IRIS is installed (and where), or that it is not and why.

**For computers without internet:** tick the systems under *Download for offline use* (Windows,
Mac, Linux), press **Download for offline use**, then **Copy to a flash drive...**: it copies the
kit and the Setup app for each of those systems. On the other computer, run Setup from the drive:
it installs from the kit, with no internet. The kit for one system is about 1.4 GB.

From a terminal: `iris-setup --download --system win-64 --system osx-arm64`, `--install
[FOLDER]`, `--copy-to /media/usb`, `--list`. The
app is not code-signed yet: Windows asks *More info > Run anyway*; on a Mac, right-click *IRIS
Setup* > *Open* the first time. Source: `packaging/setup/` (Python's standard library and tkinter,
built with PyInstaller by `packaging/setup/build.py`).

### Offline bundle (flash drive)

For computers without pixi or internet: each GitHub Release has one zip per system
(`iris-<version>-win-64.zip`, `-osx-arm64.zip`, `-linux-64.zip`, about 1.4 GiB each) with
everything IRIS needs, including the StarDist model. Copy the zip to the drive, unzip it on the
target computer and double-click **Install IRIS.exe** (Windows; publisher Shane Buckley, not yet
signed, so Windows asks: More info > Run anyway) or **Install IRIS.command** (Mac), or run
`./install.sh` (Linux). It installs into the user's folder without administrator rights, puts a
IRIS icon on the desktop, removes older versions next to it, takes a few minutes, and ends with a
message that IRIS is installed (or that it is not, and why). It needs about 12 GB free while
installing (7 GB once installed). Build a bundle yourself with `pixi run bundle win-64` (or `osx-arm64`,
`linux-64`; any system can build any of them), into `dist/`.





### pip + venv (tested with Python 3.13 on Linux)

```bash
python3 -m venv .venv && source .venv/bin/activate     # Windows: py -m venv .venv; .venv\Scripts\activate
pip install -r requirements.txt      # pinned, tested versions (StarDist, TensorFlow CPU)
pip install -e .                     # installs the iris command (editable)
pytest -q
```

`requirements.txt` picks `tensorflow-cpu` on Linux/Windows and `tensorflow` on Mac (no
`tensorflow-cpu` for Mac). Add `pip install -e ".[gui]"` for the desktop app (napari, Qt).

### conda

```bash
conda env create -f environment.yml && conda activate iris && pip install -e ".[gui]"
```

## Coming from recap

IRIS was called recap up to 6.x. IRIS 7 takes over what recap left on a computer; all of it is in
`src/iris/renamed.py` and the places it names.

| What | recap | IRIS | When |
|---|---|---|---|
| The command, the Python package | `recap`, `import recap` | `iris`, `import iris` | Code that says `import recap` still runs: a small `recap` package installed with IRIS passes it on |
| A workspace's settings | `recap.yaml` | `iris.yaml` | Renamed the first time IRIS opens the workspace |
| Its data folder and database | `recap-data/recap.db` | `iris-data/iris.db` | Renamed then; the database is backed up and upgraded (one column and one key were named after recap) |
| Its modules | `recap-modules.yaml`, `recap-modules.lock` | `iris-modules.yaml`, `iris-modules.lock` | Renamed then |
| Images left out | `.recapignore` | `.irisignore` | Renamed then |
| A module's manifest | `recap-module.yaml`, `recap: ">=5.9"` | `iris-module.yaml`, `iris: ">=5.9"` | Read as it is (renaming it would change the module's pinned contents) |
| A packed module | `.recapmod` | `.irismod` | Both are read |
| An exported model or settings + model | `recap_model.yaml`, `recap_settings.yaml` inside | `iris_model.yaml`, `iris_settings.yaml` | Both are read |
| A metadata document | `recap_metadata: 1` | `iris_metadata: 1` | Both are read |
| The settings folder | `%APPDATA%\recap`, `~/.config/recap` | `%APPDATA%\iris`, `~/.config/iris` | Copied once, without recap's logs; recap's folder is left |
| Saved sign-ins (password store) | service `recap` | service `iris` | Read from recap's where IRIS has none |
| Installed program | `%LOCALAPPDATA%\recap\<version>` | `%LOCALAPPDATA%\iris\<version>` | The installer removes recap's installs, icons and Settings > Apps entry |
| Environment variables | `RECAP_...` | `IRIS_...` | The old names are not read |
| AI apps | a server called `recap` | `iris` | Adding IRIS replaces recap's entry (AI setup, or `iris mcp --connect APP`) |
| The repository | `tshanebuckley/recap` | `tshanebuckley/iris` | GitHub forwards the old address |

A workspace that IRIS has opened cannot be opened by recap again (its files have new names and
its database is newer). If recap is open on the workspace, close it first: IRIS says so when a
file cannot be renamed, and changes nothing.

From a source checkout: `git pull`, then `pixi install` (the package is now `iris`; pixi removes
the old one). With pip: `pip uninstall recap`, then `pip install -e .`.

