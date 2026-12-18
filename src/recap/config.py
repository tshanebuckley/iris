"""Settings: pydantic models for every YAML section, the commented template, and load_config."""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Any, Literal

import numpy as np
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from recap.errors import ConfigError

log = logging.getLogger(__name__)


# =============================================================================
# Configuration (pydantic)
# =============================================================================
class StrictModel(BaseModel):
    """Unknown keys are errors, so typos in the YAML are caught instead of ignored."""

    model_config = ConfigDict(extra="forbid")


METADATA_SUGGESTED = {  # fields the lab usually records (any other name is fine)
    "viral_strain": "Virus strain the culture was infected with, e.g. KOS or 17syn+.",
    "moi": "Multiplicity of infection (infectious units per cell).",
    "organoid_age_days": "Age of the organoid when it was fixed, in days.",
    "hours_post_infection": "Time from infection to fixation, in hours.",
    "treatment": "Drug or condition, e.g. acyclovir 50 uM or mock.",
}


def metadata_field(name: str) -> str:
    """A metadata field's name as stored: lower case, words joined by _ ("Viral strain" -> "viral_strain")."""
    n = re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", n):
        raise ValueError(f"metadata field {name!r}: a name of letters, digits and _, starting with a letter")
    return n


class InputConfig(StrictModel):
    # removed in 5.0 (a workspace is every image in its folder, minus .recapignore); see deprecation_notes
    images: list[str] | None = Field(None, exclude=True)
    dapi_channel: int = Field(0, ge=0)
    vrc_channel: int = Field(1, ge=0)
    neuron_channel: int | None = Field(None, ge=0)
    stains: dict[str, int] = Field(
        default_factory=dict,
        description="Names of the stains in the image's channels, {name: channel}, e.g. {vimentin: 0, map2: 3}: "
        "which counting methods and analyses fit an image depends on its stains. DAPI and ICP8 are named by "
        "dapi_channel and vrc_channel.",
    )
    use_workspace_settings: bool | None = Field(None, exclude=True)  # removed in 5.0; see deprecation_notes
    exclude_regions: list[tuple[int, int, int, int]] = Field(
        default_factory=list,
        description="[y0, y1, x0, x1] boxes set to 0 in all channels (burned-in timestamps, scale bars).",
    )

    @field_validator("stains")
    @classmethod
    def _stain_names(cls, v: dict[str, int]) -> dict[str, int]:
        out = {}
        for name, ch in v.items():
            n = str(name).strip().lower()
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", n) or n in ("dapi", "icp8", "vrc", "marker", "nuclei"):
                raise ValueError(
                    f"stain name {name!r}: lower-case letters, digits, - and _ (not dapi, icp8, vrc or marker, "
                    "which the channel settings name)"
                )
            if ch < 0:
                raise ValueError(f"stain {name}: channel {ch} must be 0 or more")
            out[n] = int(ch)
        return out

    def stain_channels(self) -> dict[str, int]:
        """Every stain this image is known to have, {name: channel}: dapi, icp8 (also as vrc), marker (if
        a marker channel is set) and the named stains."""
        out = {"dapi": self.dapi_channel, "icp8": self.vrc_channel, "vrc": self.vrc_channel}
        if self.neuron_channel is not None:
            out["marker"] = self.neuron_channel
        return out | self.stains

    def stain_list(self) -> list[str]:
        """The image's stains for people: dapi, icp8, then the named ones (or "marker" if it has no name)."""
        named = [n for n, c in sorted(self.stains.items(), key=lambda kv: kv[1])]
        marker_named = self.neuron_channel is not None and self.neuron_channel in self.stains.values()
        extra = [] if self.neuron_channel is None or marker_named else ["marker"]
        return ["dapi", "icp8", *named, *extra]

    @model_validator(mode="after")
    def _distinct_channels(self) -> InputConfig:
        chans = [c for c in (self.dapi_channel, self.vrc_channel, self.neuron_channel) if c is not None]
        if len(chans) != len(set(chans)):
            raise ValueError(f"channel indices must be distinct, got {chans}")
        for y0, y1, x0, x1 in self.exclude_regions:
            if not (0 <= y0 < y1 and 0 <= x0 < x1):
                raise ValueError(
                    f"exclude_regions entries must be [y0, y1, x0, x1] with y0<y1, x0<x1; got {[y0, y1, x0, x1]}"
                )
        return self


class NormalizationConfig(StrictModel):
    dapi_percentiles: tuple[float, float] = (1.0, 99.8)
    vrc_range: tuple[float, float] | None = Field(
        None, description="Fixed ICP8 min/max (recommended). None = per-image percentiles."
    )
    vrc_weight: float = Field(1.0, gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> NormalizationConfig:
        lo, hi = self.dapi_percentiles
        if not 0 <= lo < hi <= 100:
            raise ValueError("dapi_percentiles must satisfy 0 <= low < high <= 100")
        if self.vrc_range is not None and self.vrc_range[0] >= self.vrc_range[1]:
            raise ValueError("vrc_range must be [min, max] with min < max")
        return self


class SegmentationConfig(StrictModel):
    method: Literal["classical", "stardist"] = "classical"

    @field_validator("method", mode="before")
    @classmethod
    def _cellpose_is_gone(cls, v):
        """Settings written when recap had Cellpose (before 5.14) load with StarDist in its place."""
        return "stardist" if v == "cellpose" else v

    diameter: float = Field(40.0, gt=0, description="Typical nuclear diameter, px.")
    sigma: float = Field(2.0, ge=0)
    threshold_method: Literal["otsu", "li", "triangle"] = "otsu"
    close_radius: int | None = Field(None, ge=0, description="None = diameter/8.")
    min_area: int | None = Field(None, ge=1, description="None = area of a diameter/2 disk.")
    h: float | None = Field(None, gt=0, description="h-maxima height. None = diameter/8.")
    merge: bool = Field(True, description="Merge touching regions with weak borders. Use false with stardist.")
    fragment_merge: Literal["off", "shape", "shape_vrc"] = Field(
        "off",
        description="Rejoin small/irregular pieces to a neighbour: shape (+size) tests, "
        "or shape_vrc = also require ICP8 across the junction.",
    )

    @field_validator("fragment_merge", mode="before")
    @classmethod
    def _yaml_off(cls, v):
        return "off" if v is False else v  # YAML 1.1 reads a bare `off` as false

    merge_ratio: float = Field(0.8, ge=0, le=2, description="Higher merges less; >1 rarely merges.")
    stardist_model: str = Field(
        "2D_versatile_fluo",
        description="Pretrained name, or a model folder (e.g. recap-data/models/stardist/v2 from `recap train`).",
    )
    cellpose_model: str | None = Field(
        None, description="Unused since 5.14 (Cellpose was removed); kept so older settings files load."
    )
    stardist_scale: float = Field(1.0, gt=0, le=4, description="Image rescale before prediction.")
    prob_thresh: float | None = Field(None, gt=0, lt=1, description="None = model default.")
    nms_thresh: float | None = Field(None, gt=0, lt=1, description="None = model default.")
    allow_overlap: bool = Field(
        False,
        description="StarDist: keep the whole predicted shape of each nucleus where shapes overlap "
        "(recap.overlap); off: each pixel belongs to one nucleus.",
    )

    def resolved(self) -> SegmentationConfig:
        """Fill derived defaults so the log shows the numbers actually used."""
        return SegmentationConfig.model_validate(
            {
                **self.model_dump(),
                "close_radius": self.close_radius if self.close_radius is not None else max(1, int(self.diameter / 8)),
                "min_area": self.min_area if self.min_area is not None else int(np.pi * (self.diameter / 4) ** 2),
                "h": self.h if self.h is not None else self.diameter / 8,
            }
        )


class MeasurementConfig(StrictModel):
    # ICP8+ / ICP8- (5.18): one threshold on the nucleus's mean ICP8 (normalised, 0 to 1: the scale of
    # normalization.vrc_range). A nucleus at or above it is ICP8+; a person can flip single nuclei
    # (Masks, sub-step B). It acts on nuclei that exist: not part of a result's fingerprint.
    icp8_min_mean: float = Field(
        0.12, ge=0, le=1, description="A nucleus is ICP8+ when its mean normalised ICP8 is at or above this."
    )
    vrc_threshold: float = Field(
        0.3, ge=0, le=1, description="Normalised ICP8 above which a pixel is ICP8-bright (icp8_area_fraction, puncta)."
    )
    infected_fraction: float = Field(
        0.05, ge=0, le=1, description="Unused since 5.18 (ICP8+ is icp8_min_mean); kept so old files load."
    )
    # A VRC (replication compartment): a solid bright ICP8 domain in a nucleus; a nucleus has one to a
    # few (mid stage) or one that fills it (late). ICP8 is smoothed (vrc_sigma) and cut at vrc_level, so
    # a compartment stays and scattered puncta do not. The mask is a starting point: a person redraws
    # it (Masks step). Not part of a result's fingerprint (levels.NOT_IN_HASH).
    vrc_sigma: float = Field(2.0, ge=0, le=10, description="px; smoothing of ICP8 before looking for a VRC.")
    vrc_level: float = Field(
        0.6, ge=0, le=1, description="Smoothed, normalised ICP8 at or above which a pixel is compartment-bright."
    )
    vrc_min_area: int = Field(20, ge=1, description="px; bright pieces smaller than this are ignored.")
    vrc_min_fraction: float = Field(
        0.12, ge=0, le=1, description="VRCs: the bright pieces together cover at least this much of the nucleus."
    )
    vrc_dominance: float = Field(
        0.5, ge=0, le=1, description="Unused since 5.12 (one VRC per nucleus); kept so old files load."
    )
    vrc_max_objects: int = Field(
        4, ge=1, le=20, description="VRCs per nucleus at most; more pieces with none of them large are puncta."
    )
    # Stages (measure.stage_of): ICP8 free; early = ICP8+ without a VRC (many small puncta); mid = one to
    # a few VRCs; late = a VRC that fills the nucleus. Puncta are counted, not masked.
    late_fraction: float = Field(
        0.5, ge=0, le=1, description="Late stage: the largest VRC covers at least this much of the nucleus."
    )
    puncta_sigma: float = Field(1.2, gt=0, le=6, description="px; about the radius of an ICP8 punctum.")
    puncta_contrast: float = Field(
        0.06, ge=0, le=1, description="A punctum stands at least this much (normalised ICP8) above its surroundings."
    )
    early_min_puncta: int = Field(
        5, ge=1, description="Unused since 5.18 (ICP8+ is icp8_min_mean); kept so old files load."
    )
    neuron_ring_px: int = Field(6, ge=1)
    # The marker mask (input.neuron_channel, e.g. Vimentin): where the marker is positive; a nucleus
    # that lies in it (with a ring neuron_ring_px wide) is marker-positive. With Vimentin: an NPC,
    # the others neurons. The mask is a starting point a person corrects (Masks step).
    marker_level: float | None = Field(
        None, ge=0, le=1, description="Marker (scaled 0 to 1) above which a pixel is positive; null: Otsu's threshold."
    )
    marker_sigma: float = Field(1.0, ge=0, le=10, description="px; smoothing of the marker before thresholding.")
    marker_min_area: int = Field(50, ge=1, description="px; smaller pieces of the marker mask are dropped.")
    marker_min_fraction: float = Field(
        0.3, ge=0, le=1, description="A nucleus is marker-positive when this share of it and its ring is in the mask."
    )
    marker_positive: str = Field("NPC", description="What a marker-positive nucleus is called (Vimentin: NPC).")
    marker_negative: str = Field("neuron", description="What a marker-negative nucleus is called.")
    min_fragment_area: int = Field(10, ge=1)


class InteractiveConfig(BaseModel):
    """Removed in recap 4.0 (Fiji tuning windows). Still accepted so old settings files load, and
    ignored. See deprecation_notes()."""

    model_config = ConfigDict(extra="allow")
    enabled: bool = False


class ValidationConfig(BaseModel):
    """Removed in recap 5.11 (the manual spot check, counted in Fiji). Still accepted so old settings
    files load, and ignored. See deprecation_notes()."""

    model_config = ConfigDict(extra="allow")
    enabled: bool = False


class OutputConfig(StrictModel):
    directory: Path = Path("results")
    save_labels: bool = True
    save_qc: bool = True


class FragmentConfig(StrictModel):
    """Thresholds for segmentation.fragment_merge."""

    candidate_area_ratio: float = Field(0.5, gt=0, le=1, description="Candidate if area < ratio x median nucleus.")
    candidate_circularity: float = Field(0.65, gt=0, le=1, description="...or circularity below this.")
    gap_px: int = Field(2, ge=0, le=6, description="Max gap bridged between pieces.")
    min_solidity: float = Field(0.93, gt=0, le=1, description="Merged object must be at least this convex.")
    max_fit_error: float = Field(0.10, gt=0, description="Ellipse-fit error of the merged outline.")
    area_percentiles: tuple[float, float] = Field((1.0, 99.0), description="Merged area range vs non-candidates.")
    max_iterations: int = Field(3, ge=1, le=10)

    @model_validator(mode="after")
    def pct(self) -> FragmentConfig:
        lo, hi = self.area_percentiles
        if not 0 <= lo < hi <= 100:
            raise ValueError("fragments.area_percentiles must satisfy 0 <= low < high <= 100")
        return self


class FilterConfig(StrictModel):
    """Final per-nucleus filters, applied after segmentation. None = filter off."""

    min_area: int | None = Field(None, ge=1, description="px; on top of segmentation.min_area.")
    max_area: int | None = Field(None, ge=1, description="px; infected nuclei swell, so keep this generous.")
    min_circularity: float | None = Field(None, gt=0, le=1, description="4*pi*area/perimeter^2.")
    min_focus: float | None = Field(
        None, gt=0, description="Relative focus score; 1.0 = median nucleus of the same image."
    )
    exclude_border: bool = Field(False, description="Drop nuclei touching the image edge or an excluded region.")
    border_px: int = Field(2, ge=0)
    border_max_missing: float | None = Field(
        None,
        ge=0,
        le=1,
        description="With exclude_border: keep border nuclei whose estimated missing "
        "(clipped) fraction is at most this. None = exclude every border nucleus.",
    )
    border_max_fit_error: float = Field(0.10, gt=0, description="Shape: max ellipse-fit error of the uncut outline.")
    border_area_percentiles: tuple[float, float] = Field(
        (1.0, 99.0), description="Size: predicted full area must lie within these percentiles of non-border nuclei."
    )

    @model_validator(mode="after")
    def _border_pct(self) -> FilterConfig:
        lo, hi = self.border_area_percentiles
        if not 0 <= lo < hi <= 100:
            raise ValueError("border_area_percentiles must satisfy 0 <= low < high <= 100")
        return self

    @model_validator(mode="after")
    def _areas(self) -> FilterConfig:
        if self.min_area is not None and self.max_area is not None and self.min_area >= self.max_area:
            raise ValueError("filters.min_area must be smaller than filters.max_area")
        return self


class QCConfig(StrictModel):
    """Per-image warnings and count ranges written to the batch summary."""

    saturation_max_fraction: float = Field(
        0.005, ge=0, le=1, description="Flag a channel with more pixels at its maximum value than this fraction."
    )
    min_nuclei: int = Field(20, ge=0, description="Flag images with fewer counted nuclei.")
    max_excluded_fraction: float = Field(
        0.30, ge=0, le=1, description="Flag if filters drop more than this fraction of nuclei."
    )
    max_out_of_focus_fraction: float = Field(0.25, ge=0, le=1)
    blurry_vs_batch: float = Field(
        0.6,
        gt=0,
        le=1,
        description="Flag an image whose median edge sharpness is "
        "below this fraction of the batch median (needs >= 3 images).",
    )
    vrc_background_max: float = Field(
        0.3, ge=0, le=1, description="Flag if the median normalised ICP8 outside nuclei exceeds this."
    )
    focus_delta: float = Field(0.10, ge=0, description="Count range: min_focus +/- this.")
    circularity_delta: float = Field(0.05, ge=0, description="Count range: min_circularity +/- this.")
    border_missing_delta: float = Field(0.05, ge=0, description="Count range: border_max_missing +/- this.")
    infected_fraction_factor: float = Field(2.0, ge=1, description="Count range: icp8_min_mean x / this.")


class PipelineConfig(StrictModel):
    input: InputConfig
    normalization: NormalizationConfig = Field(default_factory=NormalizationConfig)
    segmentation: SegmentationConfig = Field(default_factory=SegmentationConfig)
    measurement: MeasurementConfig = Field(default_factory=MeasurementConfig)
    fragments: FragmentConfig = Field(default_factory=FragmentConfig)
    filters: FilterConfig = Field(default_factory=FilterConfig)
    qc: QCConfig = Field(default_factory=QCConfig)
    validation: ValidationConfig | None = Field(None, exclude=True)  # removed in 5.11; see deprecation_notes
    output: OutputConfig = Field(default_factory=OutputConfig)
    modules: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Settings of counting methods from modules other than recap's own, by module: "
        "{module: {option: value}} (and `model:`, the trained version in use). Each module checks its own.",
    )
    metadata: dict[str, str | int | float | bool] = Field(
        default_factory=dict,
        description="Facts about the images that recap does not compute with, {field: value}, e.g. "
        "{viral_strain: KOS, organoid_age_days: 79, moi: 1}. Any field names; set for the workspace, a "
        "batch or an image (each level adds to or replaces the one above). Shown in the images table, "
        "notebooks and saved analyses; changing them leaves every result up to date.",
    )
    interactive: InteractiveConfig | None = Field(None, exclude=True)  # removed in 4.0; see deprecation_notes

    @field_validator("metadata", mode="before")
    @classmethod
    def _metadata_fields(cls, v):
        out = {}
        for name, value in (v or {}).items():
            if value is None or (isinstance(value, str) and not value.strip()):
                continue  # (an empty field is no field)
            out[metadata_field(name)] = value.strip() if isinstance(value, str) else value
        return out


def deprecation_notes(cfg: PipelineConfig) -> list[str]:
    """Messages about settings that no longer have an effect (shown by validate and run)."""
    notes = []
    if cfg.interactive is not None:
        notes.append(
            "The `interactive` section was removed in recap 4.0 (tuning in Fiji windows) and is ignored"
            + (" (interactive.enabled: true has no effect)" if cfg.interactive.enabled else "")
            + "."
        )
    if cfg.validation is not None:
        notes.append(
            "The `validation` section (the manual spot check, counted in Fiji) was removed in recap 5.11 and is "
            "ignored: masks are checked, corrected and approved image by image in the app."
        )
    if cfg.input.images:
        notes.append(
            "input.images was removed in recap 5.0 and is ignored: a workspace is every image in its folder. "
            "To leave images out, list them in the workspace's .recapignore (recap ignore IMAGE, or Ignore in the app)."
        )
    if cfg.input.use_workspace_settings is not None:
        notes.append(
            "input.use_workspace_settings was removed in recap 5.0 and is ignored: the batch and image "
            "settings are in recap.yaml (batches: and images:), so delete them there to stop using them."
        )
    return notes


TEMPLATE = """\
# recap (Reconstruction of Cellular Architecture and Phenotypes) configuration
input:
  dapi_channel: 0         # 0-based channel indices
  vrc_channel: 1          # ICP8 / ICP4 / click-labelled viral DNA
  neuron_channel: null    # e.g. 2 for MAP2 or bIII-tubulin; null to skip
  stains: {}              # names of the other stains, {name: channel}, e.g. {vimentin: 0}: analyses are offered by them
  exclude_regions: []     # [y0, y1, x0, x1] boxes blanked before analysis (timestamps, scale bars)

normalization:
  dapi_percentiles: [1.0, 99.8]
  vrc_range: null         # [min, max] from an infected control; strongly recommended
  vrc_weight: 1.0

segmentation:
  method: classical       # classical | stardist  (stardist for dense tissue)
  diameter: 40            # typical nuclear diameter, px
  sigma: 2.0
  threshold_method: otsu  # otsu | li | triangle
  close_radius: null      # null = diameter/8
  min_area: null          # null = area of a disk of diameter/2
  h: null                 # h-maxima height, null = diameter/8
  merge: true             # set false for stardist
  fragment_merge: "off"   # "off" | shape | shape_vrc : rejoin pieces of split nuclei
  merge_ratio: 0.8        # higher = fewer merges
  stardist_model: 2D_versatile_fluo   # or a trained version: recap-data/models/stardist/v2
  stardist_scale: 1.0     # <1 if nuclei are larger than ~25 px across
  prob_thresh: null       # null = model default
  nms_thresh: null        # null = model default
  allow_overlap: false    # StarDist: keep each nucleus's whole shape where nuclei overlap

measurement:
  icp8_min_mean: 0.12     # a nucleus is ICP8+ when its mean normalised ICP8 (0 to 1) is at or above this
  vrc_threshold: 0.3      # normalised ICP8 above which a pixel is ICP8-bright (icp8_area_fraction, puncta)
  vrc_sigma: 2.0          # px; ICP8 is smoothed before looking for a VRC: a compartment stays, puncta fade
  vrc_level: 0.6          # smoothed ICP8 (0 to 1) at or above which a pixel is compartment-bright
  vrc_min_area: 20        # px; bright pieces smaller than this are ignored
  vrc_min_fraction: 0.12  # VRCs: the bright pieces together cover at least this much of the nucleus
  vrc_dominance: 0.5      # unused since 5.12 (kept so old files load)
  vrc_max_objects: 4      # VRCs per nucleus at most; more pieces with none of them large are puncta
  late_fraction: 0.5      # late stage: the largest VRC covers at least this much of the nucleus
  puncta_sigma: 1.2       # px; about the radius of an ICP8 punctum (a prereplicative site)
  puncta_contrast: 0.06   # a punctum stands at least this much (normalised ICP8) above its surroundings
  early_min_puncta: 5     # a nucleus with at least this many puncta is ICP8+ (early stage)
  neuron_ring_px: 6
  marker_level: null      # marker mask (input.neuron_channel): scaled marker above this is positive; null = Otsu
  marker_sigma: 1.0       # px; smoothing before thresholding
  marker_min_area: 50     # px; smaller pieces of the marker mask are dropped
  marker_min_fraction: 0.3  # a nucleus is marker-positive when this share of it and its ring is in the mask
  marker_positive: NPC    # what marker-positive nuclei are called (Vimentin: NPC) ...
  marker_negative: neuron # ... and the others
  min_fragment_area: 10

fragments:                # thresholds for segmentation.fragment_merge
  candidate_area_ratio: 0.5   # piece if area < 0.5 x median nucleus ...
  candidate_circularity: 0.65 # ... or circularity below this
  gap_px: 2                   # max gap bridged between pieces
  min_solidity: 0.93          # merged object must be this convex (merged neighbour pairs rarely are)
  max_fit_error: 0.10         # merged outline must fit an ellipse
  area_percentiles: [1, 99]   # merged area within the normal range of nuclei
  max_iterations: 3

filters:                  # final per-nucleus filters; null = off
  min_area: null          # px, on top of segmentation.min_area
  max_area: null          # px; infected nuclei swell, keep generous (e.g. 4x a typical nucleus)
  min_circularity: null   # 0-1; ~0.65 drops crescents and clipped pieces, keeps elongated nuclei
  min_focus: null         # relative to the image's median nucleus; ~0.65 drops dim, blurred nuclei
  exclude_border: false   # drop nuclei touching the image edge or an exclude_regions box
  border_px: 2
  border_max_missing: null    # e.g. 0.15: keep border nuclei estimated <=15% clipped (null = drop all)
  border_max_fit_error: 0.10  # shape check for kept border nuclei
  border_area_percentiles: [1, 99]   # size check: predicted full area vs non-border nuclei

qc:                       # per-image warnings (qc_flags) and count ranges in the batch summary
  saturation_max_fraction: 0.005  # flag a channel with more pixels at its maximum value
  min_nuclei: 20                  # flag images with fewer counted nuclei
  max_excluded_fraction: 0.30     # flag if filters drop more than 30% of nuclei
  max_out_of_focus_fraction: 0.25
  blurry_vs_batch: 0.6            # flag images < 0.6 x the batch median sharpness (>= 3 images)
  vrc_background_max: 0.3         # flag high ICP8 background (normalised, outside nuclei)
  focus_delta: 0.10               # count range: each cutoff moved down and up by these amounts
  circularity_delta: 0.05
  border_missing_delta: 0.05
  infected_fraction_factor: 2.0   # icp8_min_mean divided and multiplied by this

output:
  directory: results
  save_labels: true
  save_qc: true

# Settings of counting methods from other modules (recap modules list), by module, e.g.
#   modules:
#     otsu-count: {min_area: 60}
# A staining batch or an image can change them too, like the sections above.
modules: {}

# Facts about the images that recap does not compute with (any field names), e.g.
#   metadata: {viral_strain: KOS, moi: 1, organoid_age_days: 79}
# A staining batch or an image can add its own or replace these. Shown with every image and saved analysis.
metadata: {}
"""


def workspace_template() -> str:
    """The settings file of a new workspace (recap.yaml): every image in the folder."""
    return TEMPLATE.replace(
        "# recap (Reconstruction of Cellular Architecture and Phenotypes) configuration\n",
        "# recap workspace settings: every image in this folder (except those in .recapignore).\n"
        "# Staining batches and single images can change some of these values: they are kept at the\n"
        "# end of this file under batches: and images: (the app's Settings tab and `recap settings set`\n"
        "# write them there).\n",
    )


def load_config(path: Path) -> tuple[dict[str, Any], PipelineConfig, str]:
    text = path.read_text(encoding="utf-8")
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        hint = ""
        if re.search(r'"[^"\n]*\\', text):
            hint = (
                "\nHint: backslashes inside double quotes are escape characters in YAML. Write Windows "
                "paths with forward slashes (C:/Users/me/data/*.tif), in single quotes, or unquoted."
            )
        raise ConfigError(f"{path} is not valid YAML:\n{e}{hint}") from e
    cfg = PipelineConfig.model_validate(base_settings(raw))
    return raw, cfg, hashlib.sha256(text.encode()).hexdigest()


LEVEL_SECTIONS = ("batches", "images")  # a workspace's recap.yaml: the settings of each batch and image


def base_settings(raw: dict[str, Any]) -> dict[str, Any]:
    """A settings file's own settings, without the batches: and images: sections."""
    if not isinstance(raw, dict):
        raise ConfigError("a settings file must be a mapping of sections (input:, filters:, ...)")
    return {k: v for k, v in raw.items() if k not in LEVEL_SECTIONS}
