---
name: measure-spots-and-colocalization
description: "Choose and run recap's standard measurements on segmented images: spots (puncta) per nucleus or cell, pixel- or object-based colocalization of two channels, nuclear vs cytoplasmic localization, radial profiles, ICP8 (any channel) across the whole image, and the ICP8 compartments inside each nucleus (one replication compartment or scattered puncta). Use when someone asks how many spots or compartments, whether two stains colocalize, where a signal sits in the cell, how much ICP8 an image has and where, or what each infected nucleus looks like."
---

# Spots, colocalization and localization (module quantify)

Every analysis works on an image's mask (its corrected mask if it has one, else the active
counting method's latest run), so the image must be run (or corrected) first. Channels are named
by role (`dapi`, `icp8`, `marker`, from the image's channel settings) or by number. Check which
channel holds which stain (the workspace overview, or ask) before choosing.

## Which analysis

| Question | Analysis | Key options |
|---|---|---|
| How many spots/puncta per nucleus or cell? | `spots` | channel, region, sigma (spot size), k (threshold) |
| Where are the spots (inside/outside the nucleus, how far)? | `spot_positions` | channel, pixel_size |
| Do two stains overlap pixel by pixel? | `colocalization` | channel_a, channel_b, region, thresholds, randomizations |
| Do objects of A sit on or next to objects of B? | `object_colocalization` | channel_a, channel_b, objects (spots or otsu), max_distance_px, randomizations |
| Is a signal nuclear or cytoplasmic? | `localization` | channel, ring_px |
| How does a signal change from the nucleus outwards? | `radial_profile` | channel, ring_px, bin_px |
| How much ICP8 per nucleus (ICP8+ vs ICP8-) and in the whole image; how much is inside nuclei? | `icp8_signal` | channel (default icp8), threshold (otsu or a number) |
| Where is the ICP8 in the image (a map)? | `icp8_map` | tile_px |
| How far does ICP8 reach from the infected (ICP8+) nuclei? | `icp8_around_infected` | bin_px, max_px |
| What does the ICP8 look like in each nucleus: one replication compartment (VRC) or scattered puncta? How big is it? | `vrc_per_nucleus` | channel, threshold (recap, otsu, triangle, a number), min_area_px, vrc_fraction, dominance, pixel_size |

`vrc_per_nucleus` gives one row per nucleus, with `cell_id` (1, 2, 3 ... per image) to refer to a
cell by: its area, its ICP8 (mean and integrated, background subtracted), the compartments the
ICP8 forms inside it (`compartments`, `compartment_area_px`, `largest_compartment_px`,
`occupancy`), `pattern` (vrc / puncta / none) and recap's own `icp8_pos`. Its default threshold,
`recap`, uses the workspace's own ICP8-positive level (`normalization.vrc_range` and
`measurement.vrc_threshold`), so the patterns agree with the ICP8+ counts; with `pixel_size` (or
an image that records one) the areas are also in square micrometres. Report counts of each
pattern, and say which threshold was used when it is not `recap`.

Regions: `nucleus`; `cell` = nucleus grown by `ring_px` (recap segments nuclei, so cells are
approximated; give `cell_channel` to keep them inside a cytoplasm stain); `cytoplasm` = cell
minus nucleus.

## The lab's standard question

Count the nuclei, count the infected (ICP8+) ones, and measure the ICP8 signal across the image:
run the images (recap's counting), then `icp8_signal` on every image (its numbers: total, mean,
positive_area_fraction, fraction_in_nuclei, fraction_in_icp8_pos_nuclei, mean_icp8_pos_nuclei,
mean_icp8_neg_nuclei); `icp8_map` and `icp8_around_infected` when the person asks where the signal
is. The Results notebook shows them by batch.

## Good practice (say these when they matter)

- **ICP8 across the image**: compare images only at the same exposure and settings; the
  positive area depends on the threshold (Otsu per image unless a number is given: give one number
  for a whole experiment); ICP8+ / ICP8- come from recap's call or a person's marks on a corrected
  mask.

- **Pixel colocalization**: report Pearson (correlation) and Manders M1/M2 (co-occurrence)
  together; they answer different questions. Background is subtracted by default. A Pearson near
  0.9 or more with a significant Costes test (`randomizations: 100`, p < 0.05) is strong
  evidence; values near 0 mean no linear relation. Thresholds matter for M1/M2: Costes is the
  default; say which was used.
- **Object colocalization** is better than pixel methods for small, sparse spots, and for
  objects that sit next to each other without overlapping. Compare the colocalized fraction with
  the random expectation (`randomizations`), not with zero.
- **Spots**: check the count on one image in the app before running many; raise `k` if noise is
  counted, lower it if dim spots are missed; `sigma` is about the spot radius / 1.4 (px).
- **Localization**: the N/C ratio is sensitive to the ring width and to background; keep them the
  same across conditions.
- Compare conditions on the same settings, and report per-cell distributions (medians, n), not
  only one pooled number.

Run analyses with the tools (`run_analysis` in the assistant, `recap modules run quantify
<analysis> [images] --param name=value` in a terminal, or the MCP server's `run_analysis`), and
report the numbers they return. Never invent values. For plots and comparisons across images,
suggest the marimo notebook (`recap notebook analysis`).
