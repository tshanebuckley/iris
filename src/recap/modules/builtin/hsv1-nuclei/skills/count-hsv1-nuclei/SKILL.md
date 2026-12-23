---
name: count-hsv1-nuclei
description: "How recap counts HSV-1 infected nuclei (DAPI + ICP8) and which settings change what. Use when asked why a count is what it is, how to improve it, or what a setting does."
---

# Counting HSV-1 nuclei with recap (module hsv1-nuclei)

recap counts nuclei in images with a DAPI channel (all nuclei) and an ICP8 channel (viral
replication compartments, VRCs). Infected nuclei are often fragmented in DAPI, so recap first
**recovers** them: it scales both channels to 0-1 and takes `max(DAPI, weight x ICP8)` at each
pixel (`normalization.vrc_weight`, ICP8 scaled by `normalization.vrc_range`). Then:

1. **Segment** the recovered image: the classical method (the default: Otsu threshold +
   watershed) or StarDist (`segmentation.method: stardist`, for dense tissue). These are the only
   two: recap has no Cellpose. Settings: `segmentation.*` (diameter, thresholds).
2. **Merge fragments** of one nucleus (`segmentation.fragment_merge`).
3. **Filter** debris and unusable nuclei: `filters.min_focus`, `min_circularity`, `min_area`,
   `max_area`, clipped border nuclei (`border_max_missing`).
4. **Call infection**: a nucleus is ICP8+ when its mean scaled ICP8 (`icp8_mean_norm`, 0 to 1) is at
   least `measurement.icp8_min_mean`; a person can flip single nuclei in the app (Masks, B ICP8+).

Answering questions:
- Use the tools to get numbers (counts, settings, per-nucleus statistics, QC flags); do not guess.
- Too many nuclei: often debris or split nuclei (raise min area or min focus, check fragment
  merging). Too few: missed dim nuclei (lower thresholds) or merged neighbours.
- Wrong ICP8+ share: ICP8 range or ICP8+ pixel threshold; compare with an approved corrected mask.
- Settings belong to each image (recap.yaml only gives the values a new image starts from).
- Never change settings yourself without the person's approval (the settings tool asks).
- This module has one analysis, infection_summary: the counts, % ICP8+, the nuclei's sizes (area
  percentiles) and their ICP8+ fractions, with a table of every nucleus.
