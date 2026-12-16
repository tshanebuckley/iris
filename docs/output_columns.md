# Output columns

Every CSV that recap (Reconstruction of Cellular Architecture and Phenotypes) writes, column by column. `tests/test_docs.py` fails if a file gains or
loses a column without this page being updated.

Where the files are (in a workspace; see the README's *Workspaces*): per image in
`processed/batches/<batch>/<image>/` (or `processed/unbatched/<image>/`): `<image>_nuclei.csv`,
`<image>_excluded.csv`, `<image>_merges.csv`; per run in `processed/runs/<date>/`:
`all_nuclei_<stamp>.csv`, `image_summary_<stamp>.csv`, `spot_check_<stamp>.csv`,
`manual_counts_<stamp>.csv`; `recap report` in `processed/reports/<date>/`; `recap compare` where
`--out` says. A comparison run (`recap run --settings`) writes all of its files into
`processed/comparisons/<name>/`.

Counting methods (see [modules.md](modules.md)): recap's own (`hsv1-nuclei`) writes the per-image
files above into the image's folder; another method writes them into the image's
`methods/<method>/` folder (`:` in a method's name becomes `+`), with the columns its module gives.
Its runs' summaries are in `processed/runs/<date>/` like recap's, with `counting_method` saying
which method made them. A module's analyses write `<analysis>.json` (and `<analysis>.csv` if it
returns a table) into the image's `modules/<module>/<corrected or method>/`; those columns are the
module's own.

Conventions

- **infected = ICP8+**: a nucleus with detectable viral replication compartments (ICP8 above
  threshold over at least `measurement.infected_fraction` of its area). It does not capture
  immediate-early or latent infection. Files written before 5.10 call it `infected` or `vrc_pos`; recap reads them under the new name.
- Coordinates and areas are in **pixels**; `y` runs down from the top edge, `x` to the right.
- Intensities called *raw* are in the units of the image file; *normalised* values are 0–1 after
  the `normalization` settings.
- Empty cells mean "not applicable" or "not recorded" (e.g. clipping columns for nuclei away
  from the border, point-based columns when only totals were counted).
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
| `icp8_integrated` | Sum of raw VRC (ICP8) in the nucleus. |
| `icp8_area_fraction` | Fraction of nucleus pixels with normalised ICP8 above `measurement.vrc_threshold`. |
| `n_chromatin_fragments` | Separate bright DAPI regions inside the nucleus (marginalised chromatin gives several). |
| `icp8_pos` | True if `icp8_area_fraction` >= `measurement.infected_fraction` (ICP8+). |
| `has_vrc` | True if the nucleus holds a VRC (VRC+): its largest connected piece of ICP8+ pixels covers at least `measurement.vrc_min_fraction` of it and is at least `measurement.vrc_dominance` of all its pieces of `measurement.vrc_min_area` px or more. At most one VRC per nucleus; scattered puncta are ICP8+ without a VRC. In a corrected mask saved with a VRC mask, the person's VRCs decide. |
| `vrc_area` | Area of the nucleus's VRC in px (0: none). |
| `neuron_ring_mean` | *(optional: `input.neuron_channel`)* Mean of that channel in a ring `neuron_ring_px` wide around the nucleus. |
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
| `manual_counts` | How many manual counts the image had when it was run (by anyone; 0: none). |
| `n_nuclei` | Counted nuclei. |
| `n_icp8_pos` | ICP8+ nuclei. |
| `n_icp8_neg` | ICP8− nuclei. |
| `pct_icp8_pos` | ICP8+ as % of counted nuclei. |
| `n_vrc` | Nuclei with a VRC (VRC+). |
| `pct_vrc` | VRC+ as % of counted nuclei. |
| `n_nuclei_low` | Lowest count when each filter cutoff is moved down/up by the `qc` deltas (one at a time). |
| `n_nuclei_high` | Highest count over the same variations. |
| `n_icp8_pos_low` | Lowest ICP8+ count over the variations (including `infected_fraction` ÷/× `qc.infected_fraction_factor`). |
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

## `manual_counts*.csv`

Manual counts, from the spot check (`manual_counts_<stamp>.csv`) or `recap import-counts`. One
row per image and counter.

| column | meaning |
|---|---|
| `image` | Image path when counted or imported. |
| `image_name` | Image file name. |
| `sha256` | Hash of the image file: how counts are matched to images (names may change). |
| `nuclei` | Nuclei counted. |
| `icp8_pos` | ICP8+ counted (empty = infection not recorded). |
| `points` | Clicked positions as JSON `[[x, y, c], ...]` in px; `c` = 1 ICP8+, 0 ICP8−. Empty for typed totals. |
| `source` | `new` (counted in the spot check), `previous` (reused) or `imported`. |
| `counted_at` | Date and time. |
| `counted_by` | Counter's name (`--by`), for comparing counters. |
| `origin` | File the counts were imported from, or `typed`. |
| `tool` | How the count was made: `fiji` (recap count / spot check), `napari`, `cell-counter`, `multipoint-csv`, `typed`. |

## `spot_check_<stamp>.csv`

Program vs manual for each spot-checked image. Point-based columns need clicked points.

| column | meaning |
|---|---|
| `image_name` | Image file name. |
| `source` | Where the manual count came from (see `manual_counts`). |
| `manual_nuclei` | Manual count. |
| `program_nuclei` | Program count. |
| `difference` | Program − manual. |
| `pct_difference` | Difference as % of the manual count. |
| `manual_icp8_pos` | Manual ICP8+. |
| `program_icp8_pos` | Program ICP8+. |
| `manual_icp8_neg` | Manual ICP8−. |
| `program_icp8_neg` | Program ICP8−. |
| `manual_pct_icp8_pos` | Manual % ICP8+. |
| `program_pct_icp8_pos` | Program % ICP8+. |
| `matched` | Program nuclei containing exactly one manual point. |
| `missed` | Manual points on background or on an excluded nucleus (program missed it). |
| `merged` | Program nuclei containing two or more points (nuclei fused). |
| `extra` | Program nuclei with no point (fragment or false positive). |
| `both_icp8_pos` | Matched nuclei ICP8+ in both. |
| `both_icp8_neg` | Matched nuclei ICP8− in both. |
| `manual_inf_program_uninf` | Manual ICP8+, program ICP8− (program too strict). |
| `manual_uninf_program_inf` | Manual ICP8−, program ICP8+ (program too lenient). |
| `infection_agreement` | Fraction of matched nuclei with the same call. |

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

## `recap report` files

### `program_counts.csv`

| column | meaning |
|---|---|
| `image` | Image file name. |
| `method` | Run name (`--name`); for a workspace, `recap` and, when its runs used several counting methods, `recap: <method>` for each. |
| `n_nuclei` | As in `image_summary`. |
| `n_icp8_pos` | As in `image_summary`. |
| `pct_icp8_pos` | As in `image_summary`. |
| `n_nuclei_low` | As in `image_summary`. |
| `n_nuclei_high` | As in `image_summary`. |
| `n_icp8_pos_low` | As in `image_summary`. |
| `n_icp8_pos_high` | As in `image_summary`. |
| `qc_flags` | As in `image_summary`. |

### `vs_manual.csv`

One row per image, method and counter. Same comparison columns as `spot_check` (from
`manual_nuclei` to `infection_agreement`), plus:

| column | meaning |
|---|---|
| `image` | Image file name. |
| `method` | Run name. |
| `counted_by` | Counter (empty if not given). |
| `manual_within_range` | True if the manual count lies within the program's `n_nuclei_low`–`n_nuclei_high`. |

### `method_agreement.csv`

| column | meaning |
|---|---|
| `image` | Image file name. |
| `method_a` | First run. |
| `method_b` | Second run. |
| `n_a` | Nuclei in run A. |
| `n_b` | Nuclei in run B. |
| `matched` | Nuclei found by both (overlap IoU >= `--iou`). |
| `only_a` | Found only by A. |
| `only_b` | Found only by B. |
| `mean_iou_matched` | Mean overlap of matched nuclei. |
| `infection_agreement` | Fraction of matched nuclei with the same ICP8+ call. |

### `inter_rater.csv`

Images counted by more than one person.

| column | meaning |
|---|---|
| `image` | Image file name. |
| `counter_a` | First counter. |
| `counter_b` | Second counter. |
| `nuclei_a` | Count by A. |
| `nuclei_b` | Count by B. |
| `difference` | B − A. |
| `pct_difference` | Difference as % of A. |
| `icp8_pos_a` | ICP8+ by A. |
| `icp8_pos_b` | ICP8+ by B. |

### `summary.csv`

One row per method, over all image × counter comparisons.

| column | meaning |
|---|---|
| `method` | Run name. |
| `n_comparisons` | Image × counter pairs compared. |
| `n_images` | Distinct images. |
| `manual_total` | Sum of manual counts. |
| `program_total` | Sum of program counts. |
| `total_pct_difference` | (program_total − manual_total) as % of manual_total. |
| `mean_difference` | Mean per-image (program − manual): the bias. |
| `sd_difference` | SD of the per-image differences. |
| `loa_low` | Lower 95% limit of agreement (mean − 1.96 SD). |
| `loa_high` | Upper 95% limit of agreement (mean + 1.96 SD). |
| `mean_abs_pct_difference` | Mean absolute per-image % difference. |
| `max_abs_pct_difference` | Largest absolute per-image % difference. |
| `manual_pct_icp8_pos` | Pooled manual % ICP8+ (images where infection was recorded). |
| `program_pct_icp8_pos` | Pooled program % ICP8+ on the same images. |
| `pct_icp8_pos_difference` | Program − manual, percentage points. |
| `images_with_points` | Comparisons with clicked points. |
| `matched` | Total matched nuclei (with points). |
| `missed` | Total missed. |
| `merged` | Total merged. |
| `extra` | Total extra. |
| `both_icp8_pos` | Matched nuclei ICP8+ in both. |
| `both_icp8_neg` | Matched nuclei ICP8− in both. |
| `manual_pos_program_neg` | Manual ICP8+, program ICP8−. |
| `manual_neg_program_pos` | Manual ICP8−, program ICP8+. |
| `infection_agreement` | Fraction of matched nuclei with the same call. |
| `images_manual_within_range` | Comparisons where the manual count lies in the program's count range. |
