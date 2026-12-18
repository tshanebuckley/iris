# Output columns

Every CSV that recap (Reconstruction of Cellular Architecture and Phenotypes) writes, column by column. `tests/test_docs.py` fails if a file gains or
loses a column without this page being updated.

Where the files are (in a workspace; see the README's *Workspaces*): per image in
`processed/batches/<batch>/<image>/` (or `processed/unbatched/<image>/`): `<image>_nuclei.csv`,
`<image>_excluded.csv`, `<image>_merges.csv`; per run in `processed/runs/<date>/`:
`all_nuclei_<stamp>.csv`, `image_summary_<stamp>.csv`; `recap compare` where `--out` says. A comparison run (`recap run --settings`) writes all of its files into
`processed/comparisons/<name>/`.

Counting methods (see [modules.md](modules.md)): recap's own (`hsv1-nuclei`) writes the per-image
files above into the image's folder; another method writes them into the image's
`methods/<method>/` folder (`:` in a method's name becomes `+`), with the columns its module gives.
Its runs' summaries are in `processed/runs/<date>/` like recap's, with `counting_method` saying
which method made them. A module's analyses write `<analysis>.json` (and `<analysis>.csv` if it
returns a table) into the image's `modules/<module>/<corrected or method>/`; those columns are the
module's own.

Conventions

- **infected = ICP8+**: a nucleus whose mean ICP8 reaches one threshold (`measurement.icp8_min_mean`,
  on the normalised 0 to 1 scale), or that a person set to ICP8+, or that holds a VRC. It does not capture
  immediate-early or latent infection. Files written before 5.10 call it `infected` or `vrc_pos`; recap reads them under the new name.
- Coordinates and areas are in **pixels**; `y` runs down from the top edge, `x` to the right.
- Intensities called *raw* are in the units of the image file; *normalised* values are 0–1 after
  the `normalization` settings.
- Empty cells mean "not applicable" or "not recorded" (e.g. clipping columns for nuclei away
  from the border).
- Columns marked *(optional)* appear only when the setting named in brackets is used.

## `<image>_nuclei.csv`

One row per counted nucleus (kept by all filters). Written by `recap run`.

| column | meaning |
|---|---|
| `image` | Image file name. |
| `label` | Nucleus id: its pixel value in `<image>_labels.tif`. |
| `y` | Centroid row (px). |
| `x` | Centroid column (px). |
| `area` | Area (px). |
| `solidity` | Area / area of the convex hull (1 = convex). |
| `dapi_integrated` | Sum of raw DAPI in the nucleus. |
| `dapi_mean` | Mean raw DAPI in the nucleus. |
| `icp8_integrated` | Sum of raw ICP8 in the nucleus. |
| `icp8_mean` | Mean ICP8 over the nucleus's pixels: the ICP8 intensity of the nucleus. Where nuclei overlap, the signal of a shared pixel is divided by the number of nuclei there (so are `dapi_*`, `icp8_integrated`, the ICP8+ call and the puncta). |
| `dapi_integrated_raw` | Sum of raw DAPI with shared pixels counted in full (undivided). The `_raw` columns equal the ones without `_raw` for a nucleus that overlaps no other. |
| `dapi_mean_raw` | Mean raw DAPI, undivided. |
| `icp8_integrated_raw` | Sum of raw ICP8, undivided. |
| `icp8_mean_raw` | Mean raw ICP8, undivided. |
| `overlap_area` | Pixels of the nucleus shared with another nucleus (0: none). `area` is the whole nucleus, shared pixels included. |
| `icp8_mean_norm` | Mean of normalised ICP8 (0 to 1; `normalization.vrc_range`) over the nucleus: what the ICP8+ call is made from. Results from before 5.18 do not have it. |
| `icp8_area_fraction` | Fraction of nucleus pixels with normalised ICP8 above `measurement.vrc_threshold`. |
| `icp8_puncta` | ICP8 puncta in the nucleus (prereplicative sites): local maxima of band-passed ICP8 (`measurement.puncta_sigma`) at least `measurement.puncta_contrast` above their surroundings, on ICP8+ pixels. Counted, not masked. |
| `dapi_rim_ratio` | Mean DAPI in the nucleus's outer band over mean DAPI in its core; above 1 when chromatin is pushed to the edge, as late replication compartments do. |
| `n_chromatin_fragments` | Separate bright DAPI regions inside the nucleus (marginalised chromatin gives several). |
| `icp8_pos` | True if the nucleus is ICP8+ (infected): `icp8_mean_norm` >= `measurement.icp8_min_mean`, or a person set it to ICP8+ (Masks, sub-step B), or it holds a VRC. False: ICP8− (ICP8 free). Results from before 5.18 keep the call they were made with (the share of ICP8-bright pixels, or the number of puncta). |
| `has_vrc` | True if the nucleus holds at least one VRC: solid domains of bright ICP8 (smoothed by `measurement.vrc_sigma`, at or above `measurement.vrc_level`, each at least `measurement.vrc_min_area` px) that together cover at least `measurement.vrc_min_fraction` of it; at most `measurement.vrc_max_objects` count. Or a person drew one. |
| `vrc_area` | Area of the nucleus's VRCs together in px (0: none). |
| `vrc_objects` | How many separate VRCs the nucleus holds. |
| `vrc_fraction` | The VRCs' area as a share of the nucleus's area. |
| `stage` | `ICP8 free` (ICP8−); `early` (ICP8+ without a VRC: infected, not yet replicating; typically many puncta); `mid` (one to a few VRCs); `late` (the largest VRC covers at least `measurement.late_fraction` of the nucleus). Mid and late are active replication. See [pipeline](pipeline.md#stages-of-infection). |
| `neuron_ring_mean` | *(optional: `input.neuron_channel`)* Mean of that channel in a ring `neuron_ring_px` wide around the nucleus. |
| `marker_fraction` | *(optional: `input.neuron_channel`)* Share of the nucleus and of a ring `neuron_ring_px` wide around it that lies in the marker mask (the marker channel above `measurement.marker_level`, or Otsu's threshold; corrected by hand in step 4). |
| `marker_pos` | *(optional)* True if `marker_fraction` >= `measurement.marker_min_fraction`. |
| `cell_type` | *(optional)* `measurement.marker_positive` (default `NPC`) for a marker-positive nucleus, else `measurement.marker_negative` (default `neuron`). |
| `circularity` | 4π·area / perimeter² (1 = circle). Filter: `filters.min_circularity`. |
| `focus_edge` | Mean intensity gradient along the nucleus edge in the combined image (absolute; higher = sharper). |
| `focus_detail` | Fine internal detail (band-passed signal) inside the nucleus (absolute). |
| `touches_border` | True if the nucleus touches the image edge or an `exclude_regions` box. |
| `focus_score` | Mean of `focus_edge` and `focus_detail`, each divided by its median in this image (1.0 = typical nucleus). Filter: `filters.min_focus`. |
| `clip_missing` | Border nuclei: estimated fraction cut off (mean of the two estimates below). Filter: `filters.border_max_missing`. |
| `clip_missing_ellipse` | Estimate from an ellipse fitted to the uncut part of the outline. |
| `clip_missing_chord` | Estimate from the cut-edge length and the visible area. |
| `clip_fit_error` | How well the uncut outline fits an ellipse (median relative deviation; 0 = perfect). |
| `clip_pred_area` | Predicted full area of the nucleus (px). |
| `clip_chord_px` | Length of the cut edge (px). |

## `<image>_excluded.csv`

Nuclei removed by the final filters: the same columns as `<image>_nuclei.csv` (labels refer to
`<image>_excluded_labels.tif`), plus:

| column | meaning |
|---|---|
| `exclusion` | Reason(s), semicolon-separated: `border`, `too_small`, `too_large`, `irregular`, `out_of_focus`. |

## `all_nuclei_<stamp>.csv`

All `<image>_nuclei.csv` files of the run in one table (same columns).

## `<image>_merges.csv`

Written only when `segmentation.fragment_merge` joined pieces. Labels refer to the segmentation
*before* merging, so they do not appear in the saved label images.

| column | meaning |
|---|---|
| `iteration` | Merge round (a nucleus split in three needs two). |
| `piece` | Label of the small or irregular piece. |
| `into` | Label of the neighbour it was joined to. |
| `piece_area` | Area of the piece (px). |
| `into_area` | Area of the neighbour (px). |
| `merged_area` | Area after merging (px). |
| `merged_solidity` | Solidity of the merged nucleus. |
| `merged_fit_error` | Ellipse-fit error of the merged outline. |
| `vrc_bridge` | Median normalised ICP8 across the junction (used by mode `shape_vrc`). |
| `y` | Centroid row of the merged nucleus (px). |
| `x` | Centroid column of the merged nucleus (px). |
| `image` | Image file name. |

## `image_summary_<stamp>.csv`

One row per image. Written by `recap run`.

| column | meaning |
|---|---|
| `image` | Image path as given in the settings. |
| `counting_method` | The method that counted it: `hsv1-nuclei` (recap's own) or a module's pipeline (`module` or `module:pipeline`). |
| `n_nuclei` | Counted nuclei. |
| `n_icp8_pos` | ICP8+ nuclei. |
| `n_icp8_neg` | ICP8− nuclei. |
| `pct_icp8_pos` | ICP8+ as % of counted nuclei. |
| `n_vrc` | Nuclei with a VRC (VRC+). |
| `pct_vrc` | VRC+ as % of counted nuclei. |
| `n_stage_free` | ICP8 free nuclei (ICP8−). |
| `n_stage_early` | Early nuclei: ICP8+ without a VRC (infected, not yet replicating). |
| `n_stage_mid` | Mid nuclei: one to a few VRCs. |
| `n_stage_late` | Late nuclei: a VRC fills most of the nucleus. |
| `n_active` | Mid and late nuclei together: active replication. |
| `pct_active` | Active replication as % of counted nuclei. |
| `puncta_early_median` | Median number of ICP8 puncta in an early nucleus. |
| `vrc_mid_mean` | Mean number of VRCs in a mid nucleus. |
| `icp8_mean_median` | Median over nuclei of the mean raw ICP8 in a nucleus. |
| `n_marker_pos` | *(with a marker channel)* Marker-positive nuclei (Vimentin: NPCs). |
| `n_marker_neg` | Marker-negative nuclei (Vimentin: neurons). |
| `pct_marker_pos` | Marker-positive nuclei as % of counted nuclei. |
| `n_marker_pos_free` | Marker-positive nuclei that are ICP8 free. |
| `n_marker_pos_early` | Marker-positive nuclei that are early. |
| `n_marker_pos_mid` | Marker-positive nuclei that are mid. |
| `n_marker_pos_late` | Marker-positive nuclei that are late. |
| `n_marker_neg_free` | Marker-negative nuclei that are ICP8 free. |
| `n_marker_neg_early` | Marker-negative nuclei that are early. |
| `n_marker_neg_mid` | Marker-negative nuclei that are mid. |
| `n_marker_neg_late` | Marker-negative nuclei that are late. |
| `n_overlapping` | Nuclei that share pixels with another nucleus. |
| `n_nuclei_low` | Lowest count when each filter cutoff is moved down/up by the `qc` deltas (one at a time). |
| `n_nuclei_high` | Highest count over the same variations. |
| `n_icp8_pos_low` | Lowest ICP8+ count over the variations (including `icp8_min_mean` ÷/× `qc.infected_fraction_factor`). |
| `n_icp8_pos_high` | Highest ICP8+ count over the variations. |
| `qc_flags` | Warnings, semicolon-separated (empty = none): `saturated_dapi`, `saturated_vrc`, `few_nuclei`, `high_exclusion`, `many_out_of_focus`, `high_vrc_background`, `vrc_range_not_fixed`, `blurry_vs_batch`. Thresholds in the `qc` settings. |
| `n_small_bodies` | Objects below `segmentation.min_area`, removed before the filters (mostly apoptotic or pyknotic bodies). |
| `n_fragment_merges` | Pieces joined by `segmentation.fragment_merge`. |
| `n_filtered` | Nuclei removed by the final filters (any reason). |
| `n_excluded_border` | Removed as cut off by the image edge or an excluded region. |
| `n_excluded_too_small` | Removed by `filters.min_area`. |
| `n_excluded_too_large` | Removed by `filters.max_area`. |
| `n_excluded_irregular` | Removed by `filters.min_circularity`. |
| `n_excluded_out_of_focus` | Removed by `filters.min_focus`. A nucleus failing several filters counts under each. |
| `saturated_dapi_fraction` | Fraction of DAPI pixels at the channel's ceiling (255, 4095 or 65535); 0 if the channel never reaches one. |
| `saturated_vrc_fraction` | Same for VRC. |
| `vrc_background` | Median normalised ICP8 outside nuclei. |
| `median_edge_sharpness` | Median `focus_edge` over all nuclei (kept and excluded); compared across the batch for `blurry_vs_batch`. |
| `settings` | Where the image's settings came from: `workspace` (its recap.yaml), plus `batch:<name>` and `image` for each level that changed something; `settings file` only when `run_batch` is called from Python without a workspace. |
| `overridden` | Settings changed for this image's batch or for the image itself (`;`-separated); empty if none. |
| `settings_reason` | Why the image has its own settings (required when they are saved). |

## `comparison.csv` (`recap compare`)

`<A>` and `<B>` are the `--names` given (default `A`, `B`).

| column | meaning |
|---|---|
| `image` | Image file stem. |
| `<A>_nuclei` | Count in run A. |
| `<B>_nuclei` | Count in run B. |
| `<A>_icp8_pos` | ICP8+ in run A. |
| `<B>_icp8_pos` | ICP8+ in run B. |
| `<A>_pct_icp8_pos` | % ICP8+ in run A. |
| `<B>_pct_icp8_pos` | % ICP8+ in run B. |
| `matched` | Nuclei found by both (one-to-one, overlap IoU >= `--iou`). |
| `only_<A>` | Nuclei found only by A (missed, split or merged by B). |
| `only_<B>` | Nuclei found only by B. |
| `mean_iou_matched` | Mean overlap of matched nuclei (1 = identical outlines). |
| `infection_agreement` | Fraction of matched nuclei with the same ICP8+ call. |

## Files recap no longer writes

Up to 5.10 recap also wrote `manual_counts*.csv`, `spot_check_<stamp>.csv` and the `recap report`
files (`program_counts.csv`, `vs_manual.csv`, `method_agreement.csv`, `inter_rater.csv`,
`summary.csv`), and `image_summary` had a `manual_counts` column. Counting by hand was removed in
5.11: masks are corrected and approved in the app instead, and the approved mask's own table
(`<image>_corrected_<n>_nuclei.csv`, the columns of `<image>_nuclei.csv`) is the reference. Files
of those kinds in an older workspace stay where they are; recap does not read them.
