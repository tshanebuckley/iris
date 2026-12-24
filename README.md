# IRIS 7.0.0

**IRIS: Image Reasoning and Interpretation System.** Counts nuclei and scores HSV-1
infection (ICP8+) in fluorescence images, with a person checking every mask.

IRIS was called **recap** up to version 6. Workspaces, settings and modules made with recap are
taken over the first time IRIS opens them ([coming from recap](docs/install.md#coming-from-recap)).

> [!WARNING]
> **Under development.** IRIS is research software: its results were checked by eye on a few
> images, and commands and file formats may still change. Check its masks yourself before relying
> on its numbers, and keep copies of your images. It is provided "as is" ([MIT license](LICENSE)).

![The image window: the image with its masks, and the four steps](docs/images/window.png)

*The pictures in these pages show a made-up example image, drawn by
[`docs/images/make_screenshots.py`](docs/images/make_screenshots.py).*

## What it does

| | |
|---|---|
| **Counts** | Nuclei (StarDist or a classical threshold, on DAPI combined with ICP8 so infected nuclei stay whole), ICP8+ and ICP8-, replication compartments (VRCs), stages, cell types from a marker |
| **A person decides** | You choose each image's stains, correct each mask and accept it. Numbers come from accepted masks |
| **Results** | One report per image and a results notebook for the workspace ([marimo](https://marimo.io)); CSV tables with every column described |
| **Assistants** | Claude Desktop, OpenCode, Copilot or Claude Code can make masks step by step, write analyses and notebooks; you accept each step |
| **Modules** | Counting methods and analyses are modules: add, write, pin and share them |

## Start

| | |
|---|---|
| **Install** | Lab computers: [guide page 1](docs/guide/1-install.md). From source: `pixi install`, then `pixi run iris gui` ([every way](docs/install.md)) |
| **Use the app** | [The user guide](docs/guide/README.md): six short pages with pictures |
| **Use a terminal** | `iris init FOLDER`, `iris channels IMAGE dapi=2 icp8=1`, `iris run` ([commands](docs/command-line.md)) |

## The four steps

| 1 Image | 2 Channels | 3 Masks | 4 Results |
|---|---|---|---|
| ![Step 1](docs/images/step1_image.png) | ![Step 2](docs/images/step2_channels.png) | ![Step 3](docs/images/step3_vrc.png) | ![Step 4](docs/images/step4_results.png) |
| Look; add metadata | Choose the stains; tick what to run | Nuclei, ICP8+, VRCs, marker: correct and accept each | The report opens |

## More

| Page | What it is |
|---|---|
| [User guide](docs/guide/README.md) | The app, step by step |
| [How IRIS counts](docs/pipeline.md) | Every number, from the pixels |
| [Output columns](docs/output_columns.md) | Every column of every table |
| [Modules](docs/modules.md) | Writing counting methods and analyses |
| [Command line](docs/command-line.md), [the assistant's tools](docs/assistant-tools.md), [install](docs/install.md) | Reference |
| [Architecture](docs/architecture.md), [the app's code](docs/gui.md), [contributing](CONTRIBUTING.md) | For developers |
| [Changelog](CHANGELOG.md) | What changed in each version |
| [Roadmap](docs/roadmap.md) | What is planned, in which order, and why |

## Known limitations

- Checked on one image only (the total count against one made by hand, before 5.11). Checking
  the masks nucleus by nucleus on more images is
  needed before relying on the cutoffs (focus 0.65, circularity 0.65, border clipping 15%,
  infection 5%), which were set by eye on that image.
- "ICP8+" means detectable replication compartments, not all infected cells.
- The VRC mask's rule (5.11) was set on one image and has not been judged by the lab.
- Adding IRIS to Claude (the plugin file; the older extension and settings-file ways) and to
  OpenCode was tested on the files and with an MCP client, not with the apps themselves.
- Windows and macOS are covered by the test suite in CI, not by a real-image run; the app and
  desktop icons were checked on Linux.
- 8-bit RGB exports limit intensity measurements; raw 16-bit channels are preferable.
- AIs make mistakes: check their numbers, and review modules whose results matter.
- Publishing modules to GitHub was tested against a local repository; creating a GitHub
  repository (`iris modules publish` the first time) has not been run against github.com.

## Acknowledgements

Thanks to Leonardo D'Aiuto for the test images, manual counts and biological guidance used to
develop and validate IRIS.

## License

IRIS (Image Reasoning and Interpretation System) is © 2026 Shane Buckley and
released under the MIT license (see `LICENSE`): provided "as is", without warranty; see the
development status at the top of this file. To cite IRIS, use `CITATION.cff` (GitHub: "Cite
this repository").
