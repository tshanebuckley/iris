# Contributing to IRIS

IRIS: Image Reasoning and Interpretation System.

## Setup

```bash
pixi install            # default environment (StarDist), IRIS installed in editable mode
pixi run test           # pytest: about 340 tests, about ten minutes, no display needed
pixi run lint           # ruff check + format check (what CI runs)
pixi run format         # apply formatting and safe lint fixes
```

With direnv (Linux, Mac, WSL2), run `direnv allow` once: the default environment then activates whenever you
`cd` into the repo (`.envrc` re-evaluates when `pixi.lock` changes), and `iris`, `pytest` and
`ruff` work directly.

With Nix: `nix develop` or `devenv shell` gives the same pixi CI uses (`nix/pixi.nix`) and
activates the environment once `pixi install` has made it. When the workflows' `pixi-version`
changes, change `version` and the two hashes in `nix/pixi.nix` with it (`tests/test_nix.py` fails
until the versions agree; `nix build .#pixi` prints the hash it expected). The Nix package
people install (`nix/bundle.nix`) is a release's bundle unpacked into the store, named with its
hash in `nix/bundles.json`: a release's last job (`nix` in `bundle.yml`) writes it with `python packaging/nix_bundles.py
TAG`, commits it to the main branch and starts the Nix workflow on it, so `nix run` installs a
release once its bundles are attached (if that job fails, run the script and commit the file). `iris-pixi`
(`nix/iris.nix`) is IRIS from the flake's own commit. The Nix workflow
(`.github/workflows/nix.yml`) builds both and runs IRIS from them whenever the Nix files or the
environment change; the tests here only check their scripts with stand-ins.

`pixi.lock` is committed so everyone (and CI) gets the same packages. CI installs with
`locked: true`: after changing `pixi.toml` or `pyproject.toml`, run `pixi install` and commit the
lock file with the change, or CI stops at the install.

## Where things go

See `docs/architecture.md`. In short: commands in `cli.py` only parse arguments and print;
all work happens in library modules, which log and raise `IrisError`s instead of printing or
exiting.

**Logging.** Modules log with `logging.getLogger(__name__)` (or `iris.logs.get_logger()` for
key-value messages); `iris.logs` renders them with structlog in the terminal and
`logs/iris.log`. Time a step for the OpenTelemetry export with `with span("step {name}",
name=...)`. While developing, `iris --log-level DEBUG ...` shows everything, and a local
collector (for example `docker run -p 4318:4318 jaegertracing/jaeger` with
`OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318`) shows runs as timelines. Never set it on a lab
computer to a server outside the lab.

## Common changes

**A new setting**
1. Add a field with a description and range to the model in `src/iris/config.py`.
2. Add it, with a comment, to `TEMPLATE` in the same file (`iris template` writes it), then
   `pixi run iris template config_template.yaml --force` (a test checks the two match). If a
   staining batch or a single image may change it, add its section to `SECTIONS` in `levels.py`.
3. Use it; add a test (including an invalid value if it has a range).
4. Mention it in `docs/command-line.md` (Settings overview) if users will change it; add a
   `CHANGELOG.md` line.

**A new output column**
1. Write it in the code.
2. Add it to `docs/output_columns.md`. `tests/test_docs.py` fails until you do.

**A new command**
1. Put the logic in a library module (testable without the CLI).
2. Add a thin Typer command in `cli.py`: first docstring line short (shown in `iris --help`),
   then a paragraph with details. Check `iris --help` and `iris COMMAND --help`, and add its line
   to *Every command* in `docs/command-line.md` (`tests/test_reference_docs.py` fails until you do).
3. If people need it in the app, add the button in `src/iris/gui/` calling the same library
   function (never its own copy of the logic), and add a row to the table in `docs/gui.md`.
4. Test the library function and the command (`tests/helpers.py: run_cli`, `make_ws` for a
   workspace) and the button (`tests/test_panels.py`).

**A new analysis or counting method**
Usually a module, not a change to IRIS: `iris modules new NAME` in a test workspace, then
[`docs/modules.md`](docs/modules.md). A module that every lab member should have can become
built-in (`src/iris/modules/builtin/<name>/`, listed by `loader.builtin_names`); changes to the
built-in `hsv1-nuclei` raise its version in `iris-module.yaml` like any module's. Changing
`iris/modules/api.py` or `iris/modules/testing.py` in a way that could break existing modules
(removing, renaming, changing what something means) raises `API_VERSION` there: see *Module API
versions* in docs/modules.md.

**Something the assistant can do**
Add a tool to `src/iris/ai/tools.py` that calls a library function and returns numbers or
text; mark it `requires_approval=True` if the person must say yes each time. A tool that only
looks goes in `ONLY_READS`; any other is shown in the app as something that changed (give it a
few words in `DID`). Say when to use it in `src/iris/ai/skills/` (skill descriptions in quotes,
at most 1024 characters). Test it by calling it with a workspace (`tests/test_ai.py`), never
with a real AI or a real account.
The tools are offered to AI apps by `iris mcp` (`src/iris/mcp_server.py`): add the new tool's
name to `TOOLS` there with its kind (`READ`, `WRITES_RESULTS`, `DRAFTS` or `CHANGES`; a changing
tool also goes in `CHANGING`, left out by `--read-only`), and its line to
`docs/assistant-tools.md` (`tests/test_reference_docs.py` fails until you do). Errors a person
should read are `IrisError`s (the server turns them into MCP tool errors). `tests/test_mcp.py`
runs a real MCP client against the server. No tool accepts masks, chooses stains or deletes
images: those are a person's.

**A new measurement** (spots, colocalization, localization)
Write it as a function on arrays in `src/iris/quantify.py` with a known-answer test
(`tests/test_quantify.py`), then an analysis in the standard module
(`src/iris/modules/builtin/quantify/module.py`: a Pydantic options model with a `description`
on every field, since notebooks and AI apps build forms from them), raise its MINOR version and
say when to use it in its skill file.

**Notebooks** (`src/iris/notebooks/`, marimo)
Edit with `pixi run marimo edit src/iris/notebooks/NAME.py -- --workspace examples` and check
with `pixi run marimo check src/iris/notebooks`. Each name is defined in one cell only (prefix
cell-local names with `_`); data comes from `iris.notebook_data`, never from reading
iris-data's files directly. `tests/test_notebooks.py` runs each notebook top to bottom on a
synthetic workspace.
Results belong in notebooks, not in the app's Qt code: the app does image work; a new view of
results is a notebook (IRIS's `analysis`, or a new
template in `notebook.TEMPLATES`). Widgets for notebooks go in `src/iris/widgets.py`
(anywidget: Python traits plus a small ES module; test them by setting their traits, as
`tests/test_notebooks.py` does). Notebooks an AI writes go through `notebook_authoring.write`.

**Changing results** (segmentation, filters, measurements)
Run the same images before and after the change (the lab's example image is not in the
repository: use a workspace of your own, and the synthetic images of `tests/conftest.py`) and
note the counts in the pull request; validated settings depend on these numbers.

## Tests

- `tests/conftest.py` makes synthetic images with known content (4 nuclei, 1 VRC+).
- The app is tested with Qt off-screen (`QT_QPA_PLATFORM=offscreen`) and a stand-in viewer.
  StarDist training is marked slow (`IRIS_SLOW_TESTS=1`).
- Tests must pass in any order: a window a test opens is closed by it, and nothing is left
  registered with the app's shared state.
- Keep tests fast; anything needing StarDist weights or real data belongs in a separately
  marked test, not the default run.

## The compiled steps (optional)

`rust/iris-fast` holds Rust versions of IRIS's slowest steps ([roadmap](docs/roadmap.md#rust-pyo3-now)).
IRIS works the same without it. To build it into your environment (needs Rust: rustup.rs):

```bash
pip install maturin
maturin develop --release --manifest-path rust/iris-fast/Cargo.toml
python -m pytest tests/test_fast.py rust/iris-fast/tests     # the two give the same results
```

`IRIS_FAST=0` switches it off. A new compiled step gets its plain twin in `src/iris/fast.py` and
a test that compares the two. The offline bundles build the wheel and install it with IRIS
(`fast_wheel` in `packaging/build_bundle.py`; `IRIS_REQUIRE_FAST=1` makes a failed build an error
instead of a warning). The first line of IRIS's log says which steps are in use.

Work that depends on the image alone (not on the mask) can be kept between measurements with
`iris.memo.keep(key, make)`: the key holds `memo.digest()` of every array the result is made from
and every setting used; kept arrays are read-only.

## Changing the database

The workspace database tables are SQLModel classes in `src/iris/db.py`; Alembic migrations in
`src/iris/migrations/versions/` bring older databases up to date. To change a table:

1. Edit the class in `db.py`.
2. `pixi run db-revision "add notes to masks"` writes the migration; read it and fix anything
   Alembic guessed wrong (renames look like a drop plus an add).
3. `pixi run test`: `tests/test_db.py` fails if the classes and the migrations disagree, and
   tests upgrading a database from IRIS 4.0.0.
4. Bump the version. Every version change backs the database up before upgrading it, so a bad
   migration can be undone by copying the backup back.

SQLite cannot alter most columns in place; migrations run in Alembic's batch mode (copy the
table, change it, swap it in), which `env.py` turns on.

## Releases and offline bundles

Pushing a tag `vX.Y.Z` runs `.github/workflows/bundle.yml`: each system builds its bundle
(`packaging/build_bundle.py`, with pixi-pack), installs it as a test, and attaches it to the
GitHub Release. Bundles are not kept as run artifacts unless you start the workflow by hand and
tick "keep artifacts" (they are larger than the free plan's Actions storage). Each bundle's test
installs it into a temporary folder, runs `iris --version`, saves IRIS's plugin for Claude
(`iris mcp --plugin`), makes a workspace (`iris init`, `iris status`), warns if the compiled steps
(`iris-fast`) are not in the bundle, imports `labdomain` and `lablink` from the installed program
(IRIS starts without them, so only this notices a bundle that left them out), and uninstalls it again (`iris uninstall --yes`): a release
fails if any of these fails on one of the systems.

The `setup` job builds IRIS Setup for each system (`python packaging/setup/build.py
OWNER/REPO`: PyInstaller, with the repository written into the app) and attaches
`iris-setup-windows.exe`, `iris-setup-macos.zip` and `iris-setup-linux`. Setup finds a release's
files by their names (`iris-<version>-<system>.zip` and the setup files): keep those names.
`tests/test_setup_app.py` runs it against a release served from the test.

On Windows, Setup is built to look less like the unwanted programs that are also made with
PyInstaller, which is what Windows Defender's guess at an unknown file goes by: the workflow builds
PyInstaller's loader itself (`PYINSTALLER_COMPILE_BOOTLOADER=1 pip install --no-binary pyinstaller
pyinstaller`), `build.py` gives the program its name, version and publisher and leaves UPX out,
and `packaging/setup/defender_scan.ps1` scans the result with the runner's Defender (the build
fails if it names a threat). The *Setup for Windows* workflow (`setup-windows.yml`) does the same
on a change to `packaging/setup/` or by hand, keeps the program with the run for 3 days, and can
scan a release's Setup for comparison (`compare_with`). Keep these when changing the build; only
code signing removes the alarm for certain.

The icon is drawn by `packaging/make_icon.py` (`src/iris/assets/iris.png`); the installers and
the desktop icon make their `.ico` and `.icns` from it.

## The desktop app

Start with [`docs/gui.md`](docs/gui.md): how to run it, the code layout, rules (the GUI calls the
library, Qt-free logic stays testable without a screen) and a list of next steps.

The pictures in `docs/images/` are made by `docs/images/make_screenshots.py` from a made-up
example image (no lab data): it builds a demo workspace in a temporary folder, opens the app and
captures each window. `recovery.png` (docs/pipeline.md) is not made by it.
After changing a tab's buttons, run it again (on Linux without a screen:
`xvfb-run -a -s "-screen 0 1700x1100x24" pixi run python docs/images/make_screenshots.py IMAGE`)
and update the numbered keys in the guide pages that show the pictures.

## Modules and the assistant: data and secrets

- Module repositories may be public: no images, counts or paths to lab data in a module, its
  tests or its history. Tests use `iris.modules.testing` (made-up images).
- Keys and tokens go through `iris.secrets` (the system's password store), never into a
  workspace, the settings file, a log or a test fixture.
- Tests never reach the network: `tests/conftest.py` gives each test its own module cache and
  secrets file; GitHub is replaced by local bare repositories and Copilot by
  `httpx.MockTransport`.

## Linux, Windows and macOS

CI runs the tests on all three, so code has to be portable:

- Open text files with `encoding="utf-8"` (`read_text`, `write_text`, `open`): Windows otherwise
  uses a legacy code page and fails on characters such as "−" and "≥".
- Use `pathlib` for paths; never split on `"/"` or build paths with string concatenation. In
  tests that write a path into YAML, use `path.as_posix()` (backslashes are YAML escapes).
- No symlinks, `chmod`, shell scripts or POSIX-only folders in tests unless the test is
  skipped elsewhere (`@pytest.mark.skipif(sys.platform == "win32", ...)`).
- OS differences belong in one place each: icons and launchers in `desktop.py`, uninstalling in
  `uninstall.py`, Windows-only packages as `target.win-64` sections in `pixi.toml`.
- IRIS starts itself with `python -P -m iris` (`desktop.OWN`), never plain `-m iris`: without
  `-P` a file named `iris.py` in the folder it is started in would be run in its place.

## Versions and releases

**The Windows installer** is `Install IRIS.exe`, built by `packaging/build_bundle.py` from
`packaging/installer.cs` with the publisher's name (`PUBLISHER` in `src/iris/desktop.py`) in its
file properties and in Settings > Apps. It is not code-signed, so Windows shows the publisher as
unverified. To sign it later, get a code-signing certificate in the same name (for example Azure
Artifact Signing, or a certificate file) and sign `Install IRIS.exe` and `install.ps1` with
`signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 ...`: as a step in
`build_bundle.py` between building the exe and writing the zip.

Semantic versioning, set in `src/iris/__init__.py` (and `pixi.toml`, `CITATION.cff` and the
README's title):
major = a change to the public interface (`docs/architecture.md`) or to existing output
columns; minor = new features, settings or columns; patch = fixes. Every release gets a
`CHANGELOG.md` entry. Tag releases `vX.Y.Z`.

## Pull requests

One change per pull request, with tests and a changelog line. CI must pass (lint, and tests on
Linux, Windows and macOS).
