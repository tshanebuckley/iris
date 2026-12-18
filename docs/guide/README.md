# recap user guide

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
| [1. Install, open, uninstall](1-install.md) | recap Setup or the release zip, the first start, updating (older versions are removed), uninstalling |
| [2. Workspace and images](2-workspace-and-images.md) | The folder, Home, staining batches, channels, metadata and the mobile device link (lablink) |
| [3. One image, four steps](3-one-image.md) | Image, Channels, Masks (nuclei, then VRC and Vimentin), Results; stages, overlapping nuclei, the marker mask; settings belong to the image |
| [4. Results and notebooks](4-results-and-notebooks.md) | Step 4, the files, marimo notebooks and their data dictionary, analyses |
| [5. Assistants](5-assistants.md) | Claude Desktop (recap edits its settings file), GitHub Copilot in VS Code, OpenCode, Claude Code; an agent makes the masks and you accept each step; what an AI may see; Claude and the notebooks |
| [6. Models and modules](6-models-and-modules.md) | Training StarDist on corrected masks; adding methods and analyses |
| [Glossary](glossary.md) | The words recap uses |

The workflow in one paragraph: open a workspace; open an image; confirm its channels; make its
masks one after the other (nuclei, then VRCs and the marker mask), each with its settings, its
corrections and its **Accept**; read the results. The next image of the same staining starts from the settings you just used. recap works on
one image at a time, and nothing you do to one image changes another.

> [!WARNING]
> recap is under development. Check its masks yourself (step 3) before relying on its numbers, and
> keep copies of your images. The stage and cell-type calls have not been validated against a
> person's calls yet.

Reference pages: [pipeline](../pipeline.md) (how each number is made),
[output columns](../output_columns.md), [modules](../modules.md), [architecture](../architecture.md).
The lab's test plan (user stories and technical checks) is kept as a separate sheet.
