# 10. Measuring, notebooks and AI apps

Beyond counting nuclei and infected (ICP8+) nuclei, recap measures the ICP8 signal across each
image, and what is *in* and *around* each nucleus: spots (puncta), whether two channels
colocalize, whether a signal is nuclear or cytoplasmic. These are the analyses of **quantify**, a
module that is part of recap and in every workspace (US-49). Results, and your own analyses, are
**marimo notebooks** opened from the app (US-50). An AI app such as Claude Desktop, Claude Code
or VS Code can do the same work through recap's own functions (US-51), and an AI can write new
pipelines and analyses for you (US-53). NPCs and neurons, ICP8+ and ICP8-, are counted by the
optional module **npc-neurons** (US-56).

All of them use the outlines recap already has: the image's corrected mask if it has one, else the
latest run of the active counting method (as every analysis does, US-39). Run or correct an
image first.

## US-49 Count spots and measure colocalization or localization

*As a lab member, I measure puncta per cell, the colocalization of two markers, or the
nuclear/cytoplasmic distribution of a protein, in the nuclei recap found, without writing code.*

**Which analysis:**

| You want to know | Analysis | Main options |
|---|---|---|
| How many puncta per nucleus or cell | `spots` | `channel`, `sigma` (spot size), `k` (threshold), `region` |
| Where the spots are (nucleus, its edge, cytoplasm) | `spot_positions` | as `spots`, plus `pixel_size` for µm |
| Whether two channels' intensities go together | `colocalization` (pixel-based) | `channel_a`, `channel_b`, `thresholds` (costes, otsu, none), `randomizations` |
| How many of A's objects sit on B's | `object_colocalization` | `objects` (spots or otsu), `max_distance_px`, `randomizations` |
| Nuclear or cytoplasmic | `localization` | `channel`, `ring_px` (cytoplasm ring), `cell_channel` |
| How a signal falls off from the nuclear edge | `radial_profile` | as `localization`, plus `bin_px` |
| How much ICP8 each nucleus (ICP8+ vs ICP8-) and the whole image has; how much is inside nuclei | `icp8_signal` | `channel` (icp8), `threshold` (otsu or a number) |
| Where the ICP8 is in the image (a map) | `icp8_map` | `tile_px` |
| How far ICP8 reaches from the infected nuclei | `icp8_around_infected` | `bin_px`, `max_px` |
| What the ICP8 looks like in each nucleus: one compartment (VRC) or puncta, and how big | `vrc_per_nucleus` | `threshold` (recap, otsu, triangle, a number), `min_area_px`, `vrc_fraction`, `dominance`, `pixel_size` (US-58) |

`region` is `nucleus`, `cell` (the nucleus grown by `ring_px` pixels, kept inside
`cell_channel`'s foreground if you name one) or `cytoplasm` (the cell without the nucleus).

**In the app:** open the image, then the **Analyses** list (top bar): choose the analysis (quantify's come
first); its options appear as controls (channels as names: dapi, icp8, marker, or numbers).
**Measure this image** shows the numbers, the per-nucleus or per-cell table and an overlay on
the image (cells yellow, objects magenta and cyan, spots red), without saving. **Save for this
image** keeps it; **Run on every image** runs it with these options on every image with results.
The saved results appear in the Results notebook (US-50). (Also: **Tools > Modules** > *Run an
analysis*, with the options as JSON.)

**In a terminal:**

```bash
recap modules run quantify spots --param channel=icp8 --param k=5
recap modules run quantify colocalization --param channel_a=icp8 --param channel_b=marker --param randomizations=100
recap modules run quantify object_colocalization --param objects=otsu --param max_distance_px=2
recap modules run quantify localization --param channel=icp8 --param ring_px=8
```

**Reading the numbers:** Pearson near 1 means the two intensities rise and fall together, near 0
that they are independent. Manders M1 is the fraction of A's intensity where B is above its
threshold (M2 the reverse). With `randomizations` > 0, `costes_p` is the chance that blocks of
B placed at random correlate as well: below 0.05, the colocalization is unlikely to be chance.
For objects, `fraction_colocalized` is compared with `expected_fraction` from random placements
(`p_value`). The N/C ratio is the nucleus mean over the cytoplasm mean, after background.

**Done when:** each image has a row of numbers and, per nucleus or cell, a table
(`modules/quantify/<source>/<analysis>.csv` in the image's folder).

**Watch out for:**
- `spots` is for punctate signal. On large, flat compartments (such as VRCs) it finds "spots"
  along their edges: measure those with `object_colocalization` (`objects=otsu`),
  `localization`, or recap's own ICP8 call.
- Bleed-through between channels makes colocalization look stronger: check single-stained
  controls, and compare with the randomized p-value rather than a fixed Pearson cut-off.
- Background is subtracted from outside the cells (`background=outside`); on images where the
  cells fill the field, use `background=none` and say so.
- `ring_px` is in pixels: keep it the same across images taken at the same magnification.

## US-50 Look at results and build your own analyses (notebooks)

*As a lab member, I see each image's nuclei, infected nuclei and ICP8 by staining batch, look at
where the ICP8 is, and add analyses of my own, all from recap.*

**In the app:** top bar > **Results**. The workspace's notebooks open in a window of their own
(Edge or Chrome as an app window; otherwise your browser), starting with **analysis**:

- **Images**: counts and % ICP8+ by batch, the automatic masks against your approved corrected masks.
- **Nuclei, infected nuclei and ICP8 across the images**: one row per image (nuclei, ICP8+,
  % ICP8+, ICP8 total and mean, ICP8+ area, the share of ICP8 in nuclei and in ICP8+ nuclei, mean
  ICP8 of ICP8+ and ICP8- nuclei), plotted by batch; **Measure ICP8 on the images that have no ICP8
  numbers yet** fills it in. Download it as CSV.
- **Where the ICP8 is, one image**: its nuclei coloured by ICP8 (click one: its numbers appear
  below), the ICP8 map, and how ICP8 falls off around infected nuclei.
- **Analyses**: every saved analysis (analysis window, Modules, `recap modules run`), per image and
  per nucleus / cell, plotted by batch, with CSV downloads.

**Your own analyses:** **Tools > Edit or write a notebook...** (a new name starts from a
template with every piece: reading results, an image with clickable nuclei), or ask the
Assistant: *"Make a notebook that compares the ICP8 of ICP8+ nuclei between batches"* (US-53).
The notebook list (**Tools > All the workspace's notebooks**) shows them all. One notebook server
runs per workspace, on this computer only, while recap is open.

**In a terminal:**

```bash
recap notebook                          # the workspace's notebooks
recap notebook analysis -w WORKSPACE
recap notebook measure
recap notebook my-analysis --edit       # your own notebook, starting from a template
recap notebook analysis --reset         # recap's version again; yours is kept in notebooks/.kept/
```

The first time, a notebook is copied into the workspace's `notebooks/` folder: it is yours to
change (`--edit`), and it travels with the workspace.

**Done when:** Results opens in its own window within a few seconds with every image (the counts the Images tab shows); the ICP8 table fills in after its button; clicking a nucleus shows its numbers; a notebook of your own appears in the list.

**Watch out for:** a notebook opened from a terminal runs while that terminal is open (Ctrl+C
stops it); one opened from the app, while the app is open. A notebook made by a newer recap may use functions an older recap lacks: `--reset`
brings back the version that goes with your recap.

## US-51 Use recap from Claude Desktop, Claude Code or VS Code

> Since 5.11 recap can write itself into Claude Desktop's or OpenCode's settings (`recap mcp --connect`,
> or **Menu > Connect AI apps...**): see [page 13](13-connect-ai-apps.md).

*As a lab member who uses an AI app, I ask it about a workspace, or have it measure images,
and it uses recap's own functions rather than guessing.*

**Set it up once:**

```bash
recap mcp WORKSPACE --config            # prints what to paste for Claude Desktop, OpenCode, Claude Code and VS Code
```

- **Claude Desktop:** Settings > Developer > Edit Config, and paste the `recap` entry into
  `mcpServers`; restart Claude Desktop.
- **Claude Code:** run the `claude mcp add recap -- ...` line it prints.
- **VS Code:** paste the entry into `.vscode/mcp.json`, under `servers`.

Add `--read-only` so the AI app can read and measure but not change settings or run images.

**Using it:** ask, for example, *"Which batch has the highest % ICP8+?"* or *"Measure ICP8 and
marker colocalization in every image with results and tell me which images differ."* The AI app
lists recap's tools; `describe_analyses` tells it every analysis and option, and recap's skill
files (`recap://skills/...`) how to choose between them.

**Done when:** the AI app shows recap's tools, and its answer quotes numbers recap gave it.

**Watch out for:**
- What the AI may see follows the workspace's AI policy (`recap ai policy`): numbers only by
  default; image previews only with `previews` or `anything`. With an online AI app, those
  numbers go to that app's company.
- Which tool calls need your approval is set in the AI app. recap marks each tool read-only,
  writes results, or changes the workspace, so that the app can ask before the last kind.
- One workspace per server: to work on another, ask the AI to open it (`open_workspace`), or
  add a second server.

## US-53 Ask an AI for a new pipeline or a new analysis

*As a lab member, I describe in plain words a way of segmenting or counting, or an analysis of
my results, and the AI writes it into recap, checked before I use it.*

**Which it writes:**

- **A module** for new image processing: another way of segmenting or counting (a *pipeline*,
  then a counting method next to recap's own, US-47) or a new per-image measurement (an
  *analysis*, saved for every image like quantify's). It is a draft until it is enabled (US-45).
- **A notebook** for an analysis of results: plots, comparisons between batches, summary tables,
  the image with clickable nuclei. recap checks it (marimo check, then a run on this workspace)
  and saves it only if it works, keeping the version it replaces in `notebooks/.kept/`.

**In the app:** **Assistant**, e.g. *"Count nuclei with a watershed on DAPI instead of StarDist,
as a new counting method"* (a module) or *"Make a notebook with the ICP8 of ICP8+ nuclei by
batch, and a scatter of % ICP8+ against ICP8 total"* (a notebook). Writing a notebook asks you
first (its code runs once to check it). The notebook then opens from **Results**.

**From an AI app:** Claude Code, Claude Desktop or VS Code connected with `recap mcp` (US-51) have
the same tools (`write_notebook`, `create_module_draft`, `write_draft_file`, `test_draft`); with
`--read-only` they cannot write. A module an AI app writes is always reviewed by a person
(Tools > Modules > Drafts, or `recap ai drafts enable NAME`).

**Done when:** the notebook opens from Results and shows what you asked for; the module draft's
tests pass, and once enabled its method or analysis runs like recap's own.

**Watch out for:** the built-in model (offline, small) manages small notebooks and changes; for a
new pipeline or a long notebook, use Claude (in the Assistant or through `recap mcp`). Check a new
method against your corrected masks (step 5, Results) before using its numbers.

## US-56 Count ICP8+ and ICP8- NPCs and neurons

*As a lab member, I want to know how many of the infected (ICP8+) and uninfected nuclei are NPCs,
the cells whose nucleus Vimentin surrounds, and how many are neurons (all the others), image by
image and batch by batch.*

The marker channel of the workspace's settings (**Settings > Channels > Marker**; channel 0, red,
in the example) is Vimentin. The module **npc-neurons** comes with recap; add it to a workspace
once.

**In the app:** **Tools > Modules > Add > Comes with recap > npc-neurons**. Then:

- **Analyses** > *npc neurons* (one image) > **Measure this image**: the numbers, a row per
  nucleus (`surround` 0-1, `cell_type`, `icp8_pos`, `group`), and a layer per group on the image
  (*NPC ICP8+*, *NPC ICP8-*, *neuron ICP8+*, *neuron ICP8-*). **Save for this image** keeps it.
- **Results** (every image): the section *NPCs and neurons, ICP8+ and ICP8-*: **Count NPCs and
  neurons...** for the images that have no counts yet, then the counts by batch and by image (CSV
  downloads), a stacked bar of the four groups and *% ICP8+ of NPCs* against *% ICP8+ of neurons*
  by batch, and one image with each nucleus coloured by its group (the slider tries another
  `min_surround`, not saved).

**In a terminal:**

```bash
recap modules add builtin:npc-neurons
recap modules run npc-neurons npc_neurons                         # every image, saved
recap modules run npc-neurons npc_neurons --param min_surround=0.6 # stricter: the marker further round
recap modules run npc-neurons icp8_by_cell_type                    # ICP8 in each nucleus, by group
```

**Done when:** the four counts add up to the image's nuclei and the ICP8+ ones to its ICP8+ count
(the example: 30 NPCs, 20 ICP8+ and 10 ICP8-; 442 neurons, 228 ICP8+ and 214 ICP8-); in the Measure
tab, the *NPC* layers sit on nuclei inside a red cell body, not on nuclei with a red speck beside
them.

**When results go out of date:** every saved result records exactly what made it (the module
versions, the counting run or corrected mask, the analyses it used). If you count an image again,
correct it, or a module changes, its saved NPC counts are marked *out of date* (with why) in the
Results notebook and in `recap modules results`; **Count NPCs and neurons...** and `recap modules run
npc-neurons npc_neurons --out-of-date` redo just those.

**If an image is not ready:** npc-neurons needs the image counted (its nuclei and ICP8 calls) and a
marker channel. The analysis's window says so in a yellow bar (*not counted yet: run the counting
first*, *no marker channel in its settings*) with a button that does it (**Run the counting on this
image**, **Open Settings**), and Measure stays off until then; the Results notebook lists the
images that are not ready; `recap modules run` skips them and says why. Every analysis works this
way (recap's own too: they need the counting).

**Watch out for:** the calls depend on the marker's threshold (`threshold`: triangle, otsu or a
number) and on `min_surround`; if NPCs are missed or nuclei next to a Vimentin cell are counted,
look at the layers, change one setting, and note which in your results. A nucleus whose own
Vimentin cell is out of the focal plane is called a neuron. Percentages of small groups (a few
dozen NPCs) are uncertain.

## US-57 Count nuclei in Nikon ND2 files

*As a lab member, I add the .nd2 files the microscope writes and recap counts them like the TIFFs
I export today.*

recap reads Nikon ND2 files wherever it reads TIFFs: **Add images**, a folder rescan, `recap add`,
running, correcting, the analysis's window and every analysis. A Z stack is projected (the brightest
pixel of each column), as a Fiji hyperstack is. A file that holds several **time points or stage
positions** is refused with a message saying so: export them as separate images first
(NIS-Elements: File > Export; Fiji: Image > Stacks > Tools > Make Substack).

**In the app:** **Add images > Image files...** (the dialog lists .tif, .tiff and .nd2) or drop
the folder in. Then **Settings > Channels**: an ND2 file names its own channels, so the list reads
*channel 0: DAPI*, *channel 1: ICP8* and so on; pick which is which as usual.

**In a terminal:** `recap add day79_01.nd2`, then `recap run`.

**Done when:** the image appears with its size and channel count, the channels show the right
stains in the Raw tab, and a run counts nuclei as it does for the same field exported as TIFF
(compare both for one image the first time).

**Watch out for:** ND2 files keep every channel the microscope recorded, so check the channel
settings before the first run. recap reads the pixel size from the file when it is there (it
shows in the image's summary), so spot distances and areas can be given in micrometres without
typing it in.

## US-58 See what the ICP8 looks like in each infected nucleus

*As the PI, I want per-cell numbers: how big each nucleus is, how much ICP8 it holds, and whether
that ICP8 has formed one replication compartment (VRC) or is still scattered as puncta.*

**In the app:** open the image > **Analyses** list (top bar) > *vrc per nucleus (quantify)* > **Measure this
image**. The numbers say how many nuclei are *vrc*, *puncta* or *none*; the table has one row per
nucleus; the image gets a layer per group (VRC, puncta, no ICP8) and one for the ICP8
compartments themselves. **Save for this image**, or **Run on every image**, keeps it.

**In a terminal:**

```bash
recap modules run quantify vrc_per_nucleus                      # every image, saved
recap modules run quantify vrc_per_nucleus --param pixel_size=0.203   # areas in square micrometres too
recap modules run quantify vrc_per_nucleus --param threshold=otsu     # another ICP8 cut-off
```

**The table** (`modules/quantify/<source>/vrc_per_nucleus.csv`), one row per nucleus:

| Column | What it is |
|---|---|
| `cell_id` | 1, 2, 3 ... within the image, to refer to a cell by; `label` is its number in the mask |
| `y`, `x`, `area_px` (`area_um2`) | where the nucleus is and how big it is |
| `signal_mean`, `signal_integrated` | its ICP8, background subtracted |
| `compartments` | how many separate pieces of ICP8 it holds (at least `min_area_px` pixels each) |
| `compartment_area_px` (`_um2`) | all of them together: the VRC's area, or the puncta's summed area |
| `largest_compartment_px` (`_um2`), `largest_of_nucleus`, `largest_of_compartments` | the biggest piece, and its share of the nucleus and of all the pieces |
| `occupancy` | how much of the nucleus the ICP8 covers |
| `pattern` | `vrc` (one dominant compartment), `puncta` (scattered), `none` (no real ICP8) |
| `icp8_pos` | recap's own ICP8+ / ICP8- call for that nucleus |

**How the pattern is decided:** the ICP8 above the workspace's own ICP8+ level (the `recap`
threshold: `normalization.vrc_range` with `measurement.vrc_threshold`, the same pixels the ICP8+
count is made of) is split into pieces of at least `min_area_px` pixels. A nucleus is *none* when
they cover less than `min_signal_fraction` of it; *vrc* when the largest piece covers at least
`vrc_fraction` of the nucleus and is at least `dominance` of all the pieces; *puncta* otherwise.

**Done when:** the three counts add up to the image's nuclei, every *none* nucleus is ICP8- and
every *vrc* nucleus is ICP8+, and the layers sit where the ICP8 is. On the day-79 example (472
nuclei, 248 ICP8+): 169 *vrc*, 91 *puncta* (79 of them ICP8+), 212 *none*.

**Watch out for:** `vrc_fraction` and `dominance` are where the line between one compartment and
puncta sits; look at the overlay before changing them, and say in your results which you used. A
nucleus with one bright punctum and nothing else can land either side of the line.
