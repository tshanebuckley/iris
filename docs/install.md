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

## Nix

With [Nix](https://nixos.org) (flakes enabled), on Linux (x86_64) or an Apple-silicon Mac:

```bash
nix run github:tshanebuckley/iris                 # start the app
nix run github:tshanebuckley/iris -- status       # any iris command after --
nix profile install github:tshanebuckley/iris     # the iris command, a desktop entry and the icon
nix run github:tshanebuckley/iris#iris-pixi       # IRIS as it is at this commit (see below)
```

What Nix installs is a release's offline bundle, the file a lab PC installs from, unpacked into
the Nix store: the same Python, TensorFlow, StarDist, napari and Qt as on every other system (so
the counts are the same), with IRIS and its compiled steps (`iris-fast`) in it. The build
downloads it once (1.5 GB, 7 GB unpacked); after that IRIS starts at once, with nothing to
install on the first run, no pixi and no internet. It is the newest release (`nix/bundles.json`
says which), not the commit the flake is at. To remove it: `nix profile remove iris`, then
`nix-collect-garbage`.

| | |
|---|---|
| **NixOS** | Nothing to set up: no nix-ld and no FHS environment. The bundle's programs are given Nix's loader when the package is built |
| **Graphics** | The app draws with OpenGL. The bundle brings everything but the graphics driver: IRIS uses the system's on a NixOS (`/run/opengl-driver`), then Nix's Mesa, which draws on any computer (in software if it must). `IRIS_NIX_GL=system` or `IRIS_NIX_GL=mesa` takes only one, if the window stays empty |
| **The StarDist model** | Copied to `~/.keras/models` the first time IRIS starts (kept if one is there), as the other installers do |
| **This commit, not a release** | `nix run github:tshanebuckley/iris#iris-pixi`: IRIS's source as the flake has it. Its first run has pixi install the environment `pixi.lock` names and build the compiled steps, in `~/.local/share/iris-nix` (several GB, from the internet; delete that folder to remove it). Its programs need a loader NixOS has only with nix-ld: without it this package runs itself in an FHS environment (`iris-fhs` always does; `IRIS_NIX_FHS=1` or `0` decides it for one run) |
| **Pinning** | The flake follows `nixos-unstable` for the few Nix packages it uses (a shell, coreutils, patchelf, Mesa). `nix flake lock` in a checkout writes `flake.lock` |
| **Developing** | `nix develop` or [devenv](https://devenv.sh) (`devenv shell`) gives the pixi that `pixi.lock` was written with, and activates IRIS's environment once `pixi install` has made it. See [CONTRIBUTING](../CONTRIBUTING.md) |

How it is made: `flake.nix`, `nix/bundle.nix` (the package people install), `nix/bundles.json`
(the release and its bundles' hashes; each release writes it with
`packaging/nix_bundles.py` once its bundles are attached), `nix/iris.nix` (`iris-pixi`), `nix/share.nix` (the desktop entry and icon) and
`nix/pixi.nix` (pixi itself, the release CI uses). `.github/workflows/nix.yml` builds both
packages and runs IRIS from them on Linux and a Mac.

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

**If Windows Defender stops the download or names a threat.** Setup is a program Defender has not
seen before, and it can take such a program for something unwanted (a detection whose name ends
in `!ml` is this kind of guess). Check that the file is the one the release built: in Command
Prompt, `certutil -hashfile iris-setup-windows.exe SHA256` must print the SHA-256 shown next to
the file on the release's page. If it does, the file is the release's own and can be allowed
(Windows Security > Protection history > the entry > Actions > Allow); if it does not, delete it.
Or install without Setup: download `iris-<version>-win-64.zip`, as below. Do not turn Defender
off.

### Offline bundle (flash drive)

For computers without pixi or internet: each GitHub Release has one zip per system
(`iris-<version>-win-64.zip`, `-osx-arm64.zip`, `-linux-64.zip`, about 1.4 GiB each) with
everything IRIS needs, including the StarDist model. Copy the zip to the drive, unzip it on the
target computer and double-click **Install IRIS.exe** (Windows; publisher Shane Buckley, not yet
signed, so Windows asks: More info > Run anyway) or **Install IRIS.command** (Mac), or run
`./install.sh` (Linux). It installs into the user's folder without administrator rights, puts an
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
