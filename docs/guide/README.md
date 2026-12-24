# IRIS user guide

Six short pages, in the order you meet things.

```mermaid
flowchart LR
    A["1. Install"] --> B["2. Workspace<br/>and images"]
    B --> C["3. One image,<br/>four steps"]
    C --> D["4. Results<br/>and notebooks"]
    D -.-> E["5. Assistants"]
    C -.-> F["6. Models<br/>and modules"]
```

| Page | What it covers |
|---|---|
| [1. Install, open, uninstall](1-install.md) | IRIS Setup or the release zip, the first start, updating, uninstalling |
| [2. Workspace and images](2-workspace-and-images.md) | The folder, Home, batches, choosing stains, what to run, metadata |
| [3. One image, four steps](3-one-image.md) | Image, Channels, Masks (nuclei, ICP8+, VRC, marker), Results; the drawing tools |
| [4. Results and notebooks](4-results-and-notebooks.md) | The report, the files, notebooks, analyses |
| [5. Assistants](5-assistants.md) | Claude Desktop, OpenCode, Copilot, Claude Code; an agent makes the masks and you accept each step; regions to check |
| [6. Models and modules](6-models-and-modules.md) | Training StarDist; adding methods and analyses |
| [Glossary](glossary.md) | The words IRIS uses |

**The workflow:** open a workspace; open an image; choose its stains; make its masks one after the
other, each with its own **Accept**; read the report. IRIS works on one image at a time, and
nothing you do to one image changes another.

![Home: the workspace's images](../images/home.png)

![The image window](../images/window.png)

> [!WARNING]
> IRIS is under development. Check its masks yourself (step 3) before relying on its numbers, and
> keep copies of your images. The stage and cell-type calls have not been validated against a
> person's calls yet.

The pictures show a made-up example image, not lab data
([how they are made](../images/make_screenshots.py)).

Reference: [how IRIS counts](../pipeline.md), [output columns](../output_columns.md),
[command line](../command-line.md), [the assistant's tools](../assistant-tools.md), [modules](../modules.md), [architecture](../architecture.md).
