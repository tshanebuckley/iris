# How recap counts: the pipeline

[Guide](guide/README.md) · [Guided settings](guide/3-one-image.md) · [Output columns](output_columns.md)

This page explains what recap does to one image, from the file to the counts, and why. It is
for lab members who want to know what a setting really changes, and for developers who need to
find the code. The **recovery** step gets the most space, because it is the step that is
specific to HSV-1 and the one most likely to need attention for each staining batch.

The same code runs everywhere: `recap run`, the app's **Run** buttons, the **Settings** tab's
live preview and training's scoring all call `recap.pipeline`.

This pipeline is the built-in module **hsv1-nuclei** (`src/recap/modules/builtin/hsv1-nuclei/`,
which calls `recap.pipeline`): recap's own counting method. Modules can add other methods
([modules](modules.md#a-pipeline-a-counting-method)); an image can be counted by several, each
keeping its own results, and `recap run --method NAME` chooses one (default: the active method).
The lock file in each run folder, and `method_module` in its run log, record which method and
version counted the images. `recap run --jobs N` counts N images at once in worker processes.

```mermaid
flowchart TD
    L["0. Load<br/>channels, blank excluded regions"] --> R["1. Recovery<br/>combined = max(DAPI, w × ICP8)"]
    R --> S["2. Segmentation<br/>StarDist / classical"]
    S --> F["3. Clean-up and fragments<br/>merge, fill, rejoin, drop small"]
    F --> M["4. Measure<br/>each nucleus, on the raw channels"]
    M --> X["5. Filters<br/>border, size, roundness, focus"]
    X --> I["6. Infection call<br/>ICP8+ / ICP8−"]
    I --> Q["7. Quality checks<br/>flags, count range"]
    Q --> O["8. Output files"]
    classDef slow fill:#fde7c8,stroke:#b9770e
    class L,R,S slow
```

Steps 0–2 (shaded) are the **slow stage** (`segment_stage`): they run the model. Steps 3–7 are
the **fast stage** (`finish_stage`) and take about a second. This is why, in the app (step 3, A Nuclei),
changing the recovery or segmentation settings shows *Segmenting...* while changing a filter or
the infection call updates almost at once
(`pipeline.MODEL_STAGE_SETTINGS` lists the settings that need the slow stage again).

Every image uses its own **resolved settings**: the workspace's (`recap.yaml`), then its staining
batch's, then its own, the most specific winning
([levels](guide/3-one-image.md)).

## 0. Load

`io.load_channels`

- Reads the TIFF. A Fiji hyperstack (Z, C, Y, X) is reduced to one plane by a **maximum
  projection** over Z; an RGB export (Y, X, C) is turned into channels.
- Picks the channels named in `input:` (`dapi_channel`, `vrc_channel` = ICP8, optional
  `neuron_channel`), after the batch's and the image's own settings: images exported differently
  can have their own channels ([US-33](guide/2-workspace-and-images.md)).
  An image with fewer channels than these stops with a message naming the fix
  (`pipeline.check_channels`).
- Sets every `input.exclude_regions` box to 0 in all channels: burned-in timestamps and scale
  bars are not nuclei. Nuclei touching these boxes are treated like nuclei at the image edge
  (step 5).

## 1. Recovery

`segment.combine` · the app: step 3 A Nuclei, *More settings* · `normalization:` in recap.yaml

### Why this step exists

The segmentation model looks for nuclei in one grey image. Normally that image would be DAPI.
In HSV-1 infection that fails for exactly the nuclei we want to count: as replication
compartments grow, the viral ICP8 protein fills the nucleus and the host chromatin is pushed to
the rim and condensed. An infected nucleus can therefore be **dim, patchy or ring-shaped in
DAPI** while being bright and solid in ICP8. A model fed DAPI alone misses many of them, or
cuts them into pieces, and the infected percentage comes out too low.

Recovery builds the image the model sees from both channels, so that a nucleus bright in
**either** DAPI or ICP8 is visible. Weak-DAPI infected nuclei are *recovered* into the image
before segmentation.

![Recovery on the day-79 example image](images/recovery.png)

The picture is a region of the lab's day-79 example with the example workspace's settings.
recap's own outlines found the circled nuclei. Their DAPI is dim, because the chromatin is pushed
aside, but their ICP8 is bright, so they are clear in the combined image. Nuclei with good DAPI
look the same in the first and last panels.

### What it does

1. **DAPI is scaled per image.** Its 1st and 99.8th percentiles (`normalization.dapi_percentiles`)
   become 0 and 1; values outside are clipped. → `dapi_n`
2. **ICP8 is scaled to a range.** With a fixed `normalization.vrc_range: [min, max]`, the raw
   value *min* becomes 0 and *max* becomes 1, clipped, the same for every image. With
   `vrc_range: null` it uses each image's own 1st and 99.8th percentiles. → `vrc_n`
3. **The two are combined pixel by pixel:**

   ```
   combined = max(dapi_n, vrc_weight × vrc_n)
   ```

   (`normalization.vrc_weight`, default 1.0).

Taking the **maximum**, not the sum, means each pixel takes the brighter of the two signals: an
uninfected nucleus looks as it does in DAPI, an infected nucleus with weak DAPI looks as it
does in ICP8, and background stays dark because both channels are dark there. A sum would make
infected nuclei with good DAPI much brighter than the rest and blur the edges where the two
signals overlap.

**A worked example** with the example workspace's `vrc_range: [3, 25]`:

| Pixel | DAPI (scaled) | ICP8 raw → scaled | Combined (weight 1) |
|---|---|---|---|
| Uninfected nucleus | 0.60 | 3 → 0.00 | **0.60** (from DAPI) |
| Infected, chromatin pushed aside | 0.15 | 20 → (20 − 3) / (25 − 3) = 0.77 | **0.77** (recovered from ICP8) |
| Background | 0.02 | 2 → 0.00 | **0.02** |

In DAPI alone the infected nucleus is barely brighter than background; in the combined image it
is as clear as the uninfected one.

The combined image is only what the model **sees**. Measurements (step 4) are made on the
original DAPI and ICP8 values, and before StarDist runs, the combined image is stretched once
more to its own 1st–99.8th percentiles, as StarDist expects.

### The two settings

**ICP8 range** (`normalization.vrc_range`) — *fix it for each imaging session or staining
batch.*

- It decides which raw ICP8 values count as "no ICP8" (min) and "full ICP8" (max).
- **min** should sit just above the ICP8 background of uninfected cells: around the 95th
  percentile of background. Too low, and background haze enters the combined image and can
  look like nuclei. Too high, and weakly infected nuclei are not recovered.
- **max** should be about the brightness of a clearly infected nucleus in an infected control
  from the same session. Too high, and ICP8 never gets bright enough to help; too low only
  saturates bright nuclei, which is mostly harmless for recovery.
- **Why fixed rather than per image:** with `null`, every image is stretched to its own
  brightest pixels. An image with few or no infected cells is then stretched until its
  background noise looks like ICP8, which recovers false nuclei and, because the infection call
  uses the same scaled ICP8 (step 6), calls false ICP8+ nuclei. A fixed range makes "ICP8+" mean
  the same in every image of a session. recap flags images run without one
  (`vrc_range_not_fixed`).
- Images stained or imaged on different days usually need different ranges: save the range
  for the **staining batch**, not the whole workspace.

**ICP8 weight** (`normalization.vrc_weight`, 0.1–3) — *how much ICP8 can contribute.*

- 1.0 treats both channels equally once scaled. This is right for most batches.
- **Raise it** (1.2–2) when infected nuclei are still missed or broken up: their ICP8 signal
  then wins over their weak DAPI.
- **Lower it** (0.5–0.8) when ICP8 spills outside nuclei (cytoplasmic or diffuse staining) and
  outlines start following that signal instead of the nuclear edge, or when neighbouring
  infected nuclei merge into one outline.

### How to check it

- In the **Settings** tab, turn on the **recovered (DAPI + ICP8)** layer in the Show bar (it is
  off by default; see the [guide page 3](guide/3-one-image.md)):
  it is exactly the combined image. It redraws instantly as you change the two
  settings. Infected nuclei should look as solid and well-edged as uninfected ones, with dark
  background between nuclei.
- Then compare the magenta (ICP8+) and cyan (ICP8−) outlines of the preview with what you see: a
  missed or broken infected nucleus usually means the weight is too low or the range minimum
  too high.
- To try other combinations, `recap threshold IMG -c 2 -c 1 --weight-channel 1 --weight 1.3`
  merges any channels the same way (each scaled 0 to 1, one weighted, the brightest kept) and
  thresholds the result with Otsu's method and watershed. Its ICP8 is
  scaled by its own percentiles, not `vrc_range`, so it is a guide, not the exact combined image.
- After a run, the `high_vrc_background` flag (median scaled ICP8 outside nuclei above
  `qc.vrc_background_max`) usually means the range minimum is too low for that image.

From a terminal, the same settings:

```
recap settings set --batch "stain 2026-11-03" normalization.vrc_range=[3,25]
recap settings set --batch "stain 2026-11-03" normalization.vrc_weight=1.3
```

## 2. Segmentation

`segment.model_labels`, `segment.make_mask` · the app: step 3 A Nuclei · `segmentation:`

Finds the outline of every nucleus in the combined image. `segmentation.method`:

- **`stardist`** (the lab's choice): a model that predicts star-convex shapes. `stardist_model` is
  a pretrained name (`2D_versatile_fluo`) or a model the lab trained (`recap train`, under
  `recap-data/models/stardist/`). `stardist_scale` resizes the image first (below 1 for large
  nuclei; the example uses 0.75). `prob_thresh` (how sure the model must be; lower finds more)
  and `nms_thresh` (how much two nuclei may overlap; raise for crowded tissue) default to the
  model's own values. In the app, StarDist runs in a separate helper process; the result is the
  same.
- **`classical`**: smoothing (`sigma`), a threshold (`otsu`, `li`, `triangle`), closing, hole
  filling, then a watershed on the distance map to split touching nuclei (`h`). No model needed;
  useful for testing.

`segmentation.diameter` is the typical nucleus width in pixels. Several defaults are derived
from it, notably the smallest object kept (`min_area`, default the area of a disk of diameter/2).

## 3. Clean-up and fragments

`segment.finish_labels` · the app: step 3 A Nuclei, *More settings*

In order:

1. **Weak-border merge** (`segmentation.merge`, `merge_ratio`): joins touching regions whose shared
   border is about as bright as the dimmer region. Meant for the classical method; set
   `merge: false` with StarDist, which otherwise fuses touching nuclei.
2. **Fill holes** in each nucleus (ring-shaped infected nuclei become solid).
3. **Fragment merge** (`segmentation.fragment_merge`: `off`, `shape`, `shape_vrc`; thresholds in
   `fragments:`): a small or irregular piece is joined to the neighbour that gives the most
   convex, ellipse-like result of a normal size. `shape_vrc` also requires ICP8 across the join,
   for infected nuclei split along a replication compartment. Repeated up to three times. Each
   merge is listed in `<image>_merges.csv`.
4. **Small bodies** below `min_area` are removed (debris, apoptotic bodies); their number is
   `n_small_bodies` in the summary.

## 4. Measure

`measure.measure_nuclei`, `measure.object_features`

For each nucleus, on the **original** channel values (not the combined image): position, area,
solidity, DAPI and ICP8 totals and means, number of chromatin fragments, the share of its
pixels that are ICP8+ (`icp8_area_fraction`, step 6), and the mean of the optional third channel in
a ring around the nucleus. On the combined image: roundness, a focus score (1.0 = the image's
median nucleus; measured on the combined image so infected nuclei with dim DAPI are not
mistaken for blurred ones), and whether it touches the edge or an excluded region, with an
estimate of how much of it is cut off. Every column is in [output_columns.md](output_columns.md).

## 5. Filters

`filters.apply_filters` · the app: step 3 A Nuclei, *More settings* · `filters:`

Removes outlines that are not whole, real, in-focus nuclei. Each removed nucleus keeps its
reason (`border`, `too_small`, `too_large`, `irregular`, `out_of_focus`) in
`<image>_excluded.csv` and is shown grey in the preview. A filter set to *off* (`null`) does
nothing.

- `exclude_border` drops nuclei cut by the edge or an excluded box; with `border_max_missing`
  (e.g. 0.15), a border nucleus is kept when it is estimated to be at most that much cut off and
  its shape and size are normal.
- `min_area` / `max_area`: infected nuclei swell, so keep `max_area` generous.
- `min_circularity` drops crescents and pieces; `min_focus` drops blurred nuclei.

## 6. Infection call

`measure.measure_nuclei` · the app: step 3 Masks, B ICP8+ · `measurement:`

A nucleus is **ICP8+** when the mean of its **scaled** ICP8 (`vrc_n`, from step 1; column
`icp8_mean_norm`, 0 to 1) is at least `measurement.icp8_min_mean` (default 0.12); otherwise ICP8−.
One threshold, set in Masks > B ICP8+, where single nuclei can also be flipped by hand
(`icp8_marked`; `icp8_call` keeps what the threshold said). A nucleus that holds a VRC (below) is
ICP8+ whatever else. Because the call uses the scaled ICP8, the ICP8 range from step 1 affects it
too: check both after changing the range.

Before 5.18 the call was "at least `infected_fraction` of the nucleus's pixels above
`vrc_threshold`, or at least `early_min_puncta` puncta". Those two settings are no longer used
for the call (`vrc_threshold` still defines `icp8_area_fraction` and which pixels can hold
puncta). A nucleus with a few small puncta and little ICP8 otherwise has a low mean, so whether it
is ICP8+ (early) now depends on the threshold; `icp8_puncta` is still counted. The default (0.12)
is not validated against a person's calls: set it per image. Results made before 5.18 keep the
call they were made with until the image is run or its masks are saved again.

### Stages of infection

`measure.count_puncta`, `measure.find_vrcs`, `measure.stage_of` · `measurement:`

ICP8 is the virus's single-strand DNA binding protein. Where it sits in the nucleus changes as
infection goes on, and recap reads the stage of each nucleus from it. Everything is measured
inside the nucleus mask; only nuclei and VRCs have masks, puncta are counted.

| Stage | What ICP8 looks like | What it means | How recap calls it |
| --- | --- | --- | --- |
| **ICP8 free** (ICP8−) | none | no infection seen | not ICP8+ |
| **Early** (prereplicative) | many small puncta | infected, not yet replicating: the replication proteins assemble, before DNA synthesis | ICP8+ and no VRC |
| **Mid** (mature VRC) | one to a few large globular compartments | replication has begun: compartments start, grow and fuse | 1 to `vrc_max_objects` (4) VRCs |
| **Late** (nuclear filling) | one domain that fills the nucleus, DAPI pushed to the rim | DNA synthesis goes on, capsids are packaged | the largest VRC covers at least `late_fraction` (0.5) of the nucleus |

**Active replication** is mid and late together.

- **Puncta** (`icp8_puncta`): local maxima of the scaled ICP8 after a difference of Gaussians
  (`puncta_sigma`, default 1.2 px, and 2.5 times that), which keeps spots of about that radius and
  flattens both noise and broad compartments. A maximum counts when it stands at least
  `puncta_contrast` (0.06) above its surroundings and lies on an ICP8+ pixel.
- **VRCs** (`has_vrc`, `vrc_objects`, `vrc_area`, `vrc_fraction`): the scaled ICP8 is smoothed
  (`vrc_sigma`) and cut at `vrc_level`; thin bridges and specks are opened away and holes filled.
  Pieces of at least `vrc_min_area` px that together cover at least `vrc_min_fraction` of the
  nucleus are its VRCs. More than `vrc_max_objects` pieces with none of them large are puncta, not
  compartments. A person can draw and delete VRCs in the app (step 3, C VRC); a drawn VRC decides.
- **Per nucleus** the table also has the ICP8 intensity (`icp8_mean`, `icp8_integrated`) and
  `dapi_rim_ratio` (DAPI in the outer band over DAPI in the core), which rises when chromatin is
  pushed to the edge. It is reported, not used for the call.
- **Per image**: nuclei in each stage, active replication (count and %), the median number of
  puncta in an early nucleus and the mean number of VRCs in a mid nucleus.

The defaults were set on one lab image and have not been checked against a person's staging:
look at the masks (the app's step 3) before relying on the split between early, mid and late. The stage settings are
not part of a result's fingerprint, so changing them does not mark results out of date; run the
image again to apply them.

Where the stages come from. ICP8 first forms many punctate prereplicative sites and then
replication compartments
([Burkham 1998](https://doi.org/10.1128/jvi.72.12.10100-10107.1998) (not read in full);
[Lukonis 1997](https://doi.org/10.1128/jvi.71.6.4771-4781.1997) (not read in full)).
Compartments form small and merge into larger ones
([Taylor 2003](https://doi.org/10.1016/s0042-6822%2803%2900107-7) (not read in full)), and nuclei have
been scored by ICP8 pattern as diffuse, small compartments or large compartments, with viral DNA
synthesis in both kinds of compartment
([McNamee 2000](https://doi.org/10.1128/jvi.74.21.10122-10131.2000)). Compartments have been
segmented by thresholding the viral channel inside thresholded nuclei and counted per nucleus, a
few per nucleus at 6 hours after infection
([Tomer 2019](https://doi.org/10.1096/fj.201900032R)). Late compartments fill the nucleus and
press host chromatin to its edge
([Simpson-Holley 2004](https://doi.org/10.1128/jvi.78.11.5591-5600.2004) (not read in full)).
None of these papers gives the numeric cut-offs recap uses; those are recap's own. McNamee 2000
and Tomer 2019 were read through an automatic account of their full text, so check an exact
number against the paper before reusing it.

### Overlapping nuclei

`recap.overlap` · `segmentation.allow_overlap` · the app: step 3 A Nuclei, *may overlap*

A mask is a label image (one nucleus per pixel: the one on top) plus, where nuclei overlap, the
labels hidden beneath it (`<name>_under.tif`). A nucleus is one mask: all pixels of its label, on
top or under. Overlaps come from drawing in the app (step 3) and, with `segmentation.allow_overlap`, from
StarDist, whose predicted shapes may overlap. A widefield image is a projection: where k nuclei
lie over each other a pixel holds the sum of all of them. recap gives each nucleus 1/k of a shared
pixel's DAPI and ICP8 (`dapi_*`, `icp8_*`, the ICP8+ call, the puncta) and keeps the undivided
values in the `*_raw` columns; `overlap_area` is the shared part of a nucleus. An equal share is
an assumption: the nuclei need not be equally bright. Compare the two sets of columns where it
matters.

### Marker mask and cell types

`measure.find_marker_mask`, `measure.cell_type_columns` · `input.neuron_channel`, `measurement.marker_*`

Masks are made in order, each from the ones before: the nuclei, then inside each nucleus its VRCs
and puncta, and from the marker channel a marker mask that names each nucleus's cell type. The
marker channel is scaled to its 1st to 99.8th percentile and smoothed (`marker_sigma`); pixels
above `marker_level` (or Otsu's threshold when it is null) are the mask, pieces under
`marker_min_area` are dropped. A nucleus is marker-positive when at least `marker_min_fraction`
(0.3) of it and of a ring `neuron_ring_px` wide around it lies in the mask: a filament stain such
as Vimentin surrounds the nucleus more than it covers it. With Vimentin, marker-positive nuclei
are NPCs and the others neurons (`marker_positive`, `marker_negative`). The mask is a starting
point, corrected in the app (step 3, D); the defaults have not been checked against a person's call. The
summary counts the stages for each cell type.

## 7. Quality checks

`qc.image_qc`, `qc.batch_qc` · `qc:`

Warnings in the `qc_flags` column of the summary: saturated channels, few nuclei, many nuclei
filtered or out of focus, high ICP8 background, no fixed ICP8 range, and images much blurrier
than the rest of the run. The **count range** (`n_nuclei_low/high`, `n_icp8_pos_low/high`) shows
how sensitive the counts are: each active cutoff is moved down and up a little and the lowest
and highest counts are reported, without re-running the model. A wide range means the count
depends heavily on a setting and is worth checking by hand.

## 8. Output files

Per image, in `processed/batches/<batch>/<image>/` (or `processed/unbatched/<image>/`): the
nuclei table, merges, excluded nuclei, label images and a QC picture (white = ICP8−, red = ICP8+,
blue = excluded). Each image folder also keeps the outputs of the run before in `previous/`
and older runs zipped in `previous_runs/<date>.zip`. For the run as a whole, in
`processed/runs/<date>/`: all nuclei, the per-image summary and the run log. Columns: [output_columns.md](output_columns.md).

## Where the code is

| Step | Function |
|---|---|
| One image, both stages | `pipeline.process_image` = `finish_stage(segment_stage(...))` |
| 0 | `io.load_channels` |
| 1 | `segment.combine`, `segment.normalize`, `segment.vrc_range_for` |
| 2 | `segment.model_labels`, `segment.stardist_labels` (→ `stardist_worker` in the app), `segment.make_mask`, `segment.watershed_split` |
| 3 | `segment.finish_labels`, `segment.fragment_merge` |
| 4, 6 | `measure.measure_nuclei`, `measure.object_features` |
| 5 | `filters.apply_filters` |
| 7 | `qc.image_qc`, `qc.batch_qc`, `qc.count_range` |
| 8 | `pipeline.run_batch` (`--jobs`: `pipeline._counted`, one process per image), `runner` |
| Which method counts | `pipeline.count_image`, `pipeline.use_pipeline` (set by `runner.run_workspace` from `ModuleManager.method()`; `--method` picks another) |
| Mask and table of an image | `corrected.mask_and_table` (the corrected mask, else the method's latest run) |
| Live preview | `gui.preview` (`recovered()` = step 1 only); a module's method: `ModuleManager.preview`, `gui.method_settings` |
