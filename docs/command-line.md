# The command line

Everything the app does is an `iris` command on the same workspace; `iris COMMAND --help` explains
each. Commands use the workspace of the current folder when none is given.

| To | Command |
|---|---|
| Make a folder of images a workspace | `iris init FOLDER [--from FILE]` |
| Add images, leave some out, take some out | `iris add FILES --batch NAME`, `iris ignore PATH`, `iris delete IMAGE` |
| Say which stain is in which channel (IRIS never guesses) | `iris channels IMAGE... dapi=N icp8=M [STAIN=K] [--marker STAIN]` |
| Tick what to run on an image | `iris plan IMAGE... [-m METHOD] [-a MODULE/ANALYSIS]` |
| Count (each image with its own settings; what is ticked for it) | `iris run [FOLDER] [-i IMAGE] [-m METHOD]` |
| See where every image stands | `iris status [FOLDER]` |
| Find a file (an image's table, masks, pictures; the workspace's own) | `iris files [FOLDER] [-i IMAGE] [-k KIND] [--json]`, `iris files --kinds` |
| Staining batches, metadata | `iris batch assign NAME IMAGE...`, `iris metadata set KEY=VALUE --image IMAGE` |
| An image's settings | `iris settings show --image IMAGE`, `iris settings set KEY=VALUE --image IMAGE` |
| Notebooks (results, analyses) | `iris notebook analysis`, `iris notebook --analysis MODULE ANALYSIS` |
| Modules and analyses | `iris modules list`, `iris modules run MODULE ANALYSIS` |
| Train and choose models | `iris train [FOLDER]`, `iris models list`, `iris models use VERSION` |
| AI apps | `iris mcp --connect claude-desktop` (also `opencode`, `copilot`, `claude-code`), `iris agent status` |
| Is everything up and connected; the log files | `iris health [FOLDER]`, `iris logs [--prune] [--max-age-days N] [--max-total-mb M]` |
| The app, its icon, uninstalling | `iris gui [FOLDER]`, `iris desktop-icon`, `iris uninstall` |

## Settings overview

See `config_template.yaml` (or `iris template`) for every key with comments.

| Section | Main settings |
|---|---|
| `input` | channel indices, `exclude_regions` (blank burned-in timestamps / scale bars); which images: every image in the workspace except `.irisignore` |
| `normalization` | `vrc_range`: fix it per imaging session from an infected control |
| `segmentation` | `method` (`stardist` recommended; `classical`), `diameter`, `merge` (false for StarDist), `fragment_merge` |
| `fragments` | thresholds for `fragment_merge` |
| `measurement` | ICP8+ call: `icp8_min_mean` (one threshold on the nucleus's mean ICP8); VRC, stage and marker settings |
| `filters` | `min_focus`, `min_circularity`, `min_area` / `max_area`, `exclude_border` + `border_max_missing` |
| `qc` | warning thresholds and count-range steps |
| `output` | label images, QC images; the folder of a comparison run (`iris run --settings`) |

## Logs

Every command and the app print their start-up details in the terminal (version, where IRIS is
installed, Python, system, the log file, where telemetry goes), and `gui`, `run` and `train` also what they do. `--log-level DEBUG|INFO|WARNING` (or `IRIS_LOG_LEVEL`) changes how
much. Everything is also kept in `logs/iris.log` in the user settings folder (Windows
`%APPDATA%\iris`, Mac and Linux `~/.config/iris`), and each run has its own log in
`processed/runs/<date>/`.

Nothing is sent anywhere unless you name an OpenTelemetry server:

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 iris gui   # messages and timings (runs, images)
```

IRIS uses Pydantic's Logfire SDK and structlog for this (`src/iris/logs.py`), with Logfire's own
service switched off: any OpenTelemetry collector, Jaeger, Grafana or similar receives it.

## Using IRIS from Python

```python
from pathlib import Path
from iris import process_file
from iris.runner import run_workspace
from iris.workspace import open_workspace

ws = open_workspace(Path("examples"))
img = ws.status()[0]  # images: name, batch, counts, state, ...
cfg = ws.resolve(img["sha256"]).cfg  # its settings: iris.yaml → batch → image
res = process_file(cfg, ws.image_path(img["sha256"]))  # labels, per-nucleus table, exclusions
run = run_workspace(ws, progress=lambda i, n, path, info: print(i, n))
```

The library never prints; see [`architecture.md`](architecture.md) for the module
map, the stable interface, progress/cancel hooks and settings schemas for GUI forms.
