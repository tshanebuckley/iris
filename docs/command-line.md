# The command line

Everything the app does is a `recap` command on the same workspace; `recap COMMAND --help` explains
each. Commands use the workspace of the current folder when none is given.

| To | Command |
|---|---|
| Make a folder of images a workspace | `recap init FOLDER [--from FILE]` |
| Add images, leave some out, take some out | `recap add FILES --batch NAME`, `recap ignore PATH`, `recap delete IMAGE` |
| Say which stain is in which channel (recap never guesses) | `recap channels IMAGE... dapi=N icp8=M [STAIN=K] [--marker STAIN]` |
| Tick what to run on an image | `recap plan IMAGE... [-m METHOD] [-a MODULE/ANALYSIS]` |
| Count (each image with its own settings; what is ticked for it) | `recap run [FOLDER] [-i IMAGE] [-m METHOD]` |
| See where every image stands | `recap status [FOLDER]` |
| Find a file (an image's table, masks, pictures; the workspace's own) | `recap files [FOLDER] [-i IMAGE] [-k KIND] [--json]`, `recap files --kinds` |
| Staining batches, metadata | `recap batch assign NAME IMAGE...`, `recap metadata set KEY=VALUE --image IMAGE` |
| An image's settings | `recap settings show --image IMAGE`, `recap settings set KEY=VALUE --image IMAGE` |
| Notebooks (results, analyses) | `recap notebook analysis`, `recap notebook --analysis MODULE ANALYSIS` |
| Modules and analyses | `recap modules list`, `recap modules run MODULE ANALYSIS` |
| Train and choose models | `recap train [FOLDER]`, `recap models list`, `recap models use VERSION` |
| AI apps | `recap mcp --connect claude-desktop` (also `opencode`, `copilot`, `claude-code`), `recap agent status` |
| Is everything up and connected; the log files | `recap health [FOLDER]`, `recap logs [--prune] [--max-age-days N] [--max-total-mb M]` |
| The app, its icon, uninstalling | `recap gui [FOLDER]`, `recap desktop-icon`, `recap uninstall` |

## Settings overview

See `config_template.yaml` (or `recap template`) for every key with comments.

| Section | Main settings |
|---|---|
| `input` | channel indices, `exclude_regions` (blank burned-in timestamps / scale bars); which images: every image in the workspace except `.recapignore` |
| `normalization` | `vrc_range`: fix it per imaging session from an infected control |
| `segmentation` | `method` (`stardist` recommended; `classical`), `diameter`, `merge` (false for StarDist), `fragment_merge` |
| `fragments` | thresholds for `fragment_merge` |
| `measurement` | ICP8+ call: `icp8_min_mean` (one threshold on the nucleus's mean ICP8); VRC, stage and marker settings |
| `filters` | `min_focus`, `min_circularity`, `min_area` / `max_area`, `exclude_border` + `border_max_missing` |
| `qc` | warning thresholds and count-range steps |
| `output` | label images, QC images; the folder of a comparison run (`recap run --settings`) |

## Logs

Every command and the app print their start-up details in the terminal (version, where recap is
installed, Python, system, the log file, where telemetry goes), and `gui`, `run` and `train` also what they do. `--log-level DEBUG|INFO|WARNING` (or `RECAP_LOG_LEVEL`) changes how
much. Everything is also kept in `logs/recap.log` in the user settings folder (Windows
`%APPDATA%\recap`, Mac and Linux `~/.config/recap`), and each run has its own log in
`processed/runs/<date>/`.

Nothing is sent anywhere unless you name an OpenTelemetry server:

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 recap gui   # messages and timings (runs, images)
```

recap uses Pydantic's Logfire SDK and structlog for this (`src/recap/logs.py`), with Logfire's own
service switched off: any OpenTelemetry collector, Jaeger, Grafana or similar receives it.

## Using recap from Python

```python
from pathlib import Path
from recap import process_file
from recap.runner import run_workspace
from recap.workspace import open_workspace

ws = open_workspace(Path("examples"))
img = ws.status()[0]  # images: name, batch, counts, state, ...
cfg = ws.resolve(img["sha256"]).cfg  # its settings: recap.yaml → batch → image
res = process_file(cfg, ws.image_path(img["sha256"]))  # labels, per-nucleus table, exclusions
run = run_workspace(ws, progress=lambda i, n, path, info: print(i, n))
```

The library never prints; see [`architecture.md`](architecture.md) for the module
map, the stable interface, progress/cancel hooks and settings schemas for GUI forms.
