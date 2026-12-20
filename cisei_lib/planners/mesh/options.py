"""Shared mesh option definitions for HTTP requests and staged input checks."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator, ValidationInfo


class MeshLinkOptions(BaseModel):
    max_repeaters: int = Field(default=5, ge=0, le=20, description="Maximum proposed repeaters per link study.")
    max_candidates: int = Field(default=5, ge=1, le=50, description="Number of candidate paths considered during refinement.")
    segment_threshold: float = Field(default=2.0, ge=1, allow_inf_nan=False,
        description="Quality target per segment; drives improvement searches.", json_schema_extra={"unit": "metric"})
    hard_limit: float | None = Field(default=None, ge=1, allow_inf_nan=False,
        description="Explicit maximum segment cost for fallback acceptance after target retries.")
    search_heuristic: Literal["sector_band", "dual_cone"] = Field(default="sector_band", description="Spatial pole-search strategy.")
    search_midpoint: bool = Field(default=True, description="Allow midpoint-based candidate search.")
    assume_symmetric_features: bool = Field(default=False, description="Reuse forward features for the reverse direction.")
    sector_count: int = Field(default=6, ge=1, description="Angular sectors per pole expansion.")
    sector_poles: int = Field(default=3, ge=1, description="Maximum selected poles per active sector.")
    sector_bands: int = Field(default=3, ge=1, description="Radial distribution bands; not a pole-count multiplier.")
    sector_exclusions: list[int] = Field(default_factory=lambda: [0, 3], description="Zero-based excluded sectors.")
    radius_min: float = Field(default=1.0, ge=0, allow_inf_nan=False, description="Minimum search radius in km.")
    radius_max: float = Field(default=5.0, gt=0, allow_inf_nan=False, description="Maximum search radius in km.")
    radius_percent: float = Field(default=.5, ge=0, allow_inf_nan=False, description="Search radius as a fraction of link length.")
    radius_increment: float = Field(default=.5, gt=0, allow_inf_nan=False, description="Adaptive radius increment in km.")
    radius_poles: int = Field(default=10, ge=1, description="Target pole count for adaptive radius expansion.")
    cone_angle: float = Field(default=0.0, ge=0, le=180, allow_inf_nan=False, description="Cone angle in degrees; zero disables filtering.")
    cone_poles: int = Field(default=10, ge=1, description="Pole count for the optional cone strategy.")

    @model_validator(mode="after")
    def acceptance_boundary(self, info: ValidationInfo):
        if not (info.context or {}).get("partial") and self.hard_limit is not None and self.hard_limit < self.segment_threshold:
            raise ValueError("hard_limit must be greater than or equal to segment_threshold")
        if not (info.context or {}).get("partial"):
            if self.radius_min > self.radius_max:
                raise ValueError('radius_min must not exceed radius_max')
            excluded = self.sector_exclusions
            if len(set(excluded)) != len(excluded) or any(i < 0 or i >= self.sector_count for i in excluded) or len(excluded) >= self.sector_count:
                raise ValueError('sector_exclusions must be unique valid indices and leave an active sector')
        return self


class MeshNetworkOptions(MeshLinkOptions):
    preserve_planned_links: bool = Field(default=False, strict=True,
        description="Keep explicit installed links, including weak links, and restrict final candidates to the expanded forest.",
        json_schema_extra={"applies_to": ["batch"]})
    sector_exclusions: list[int] = Field(default_factory=list, description="Excluded sectors; Mesh uses all sectors by default.")
    parent_candidates: int = Field(default=3, ge=1, le=20, description="Automatic parent choices per unconnected interface.",
        json_schema_extra={"applies_to": ["batch"]})
    corridor_m: float = Field(default=1500.0, ge=0, allow_inf_nan=False,
        description="Pole selection distance from the endpoint corridor.", json_schema_extra={"unit": "m"})
    final_degree: int = Field(default=3, ge=1, le=50, description="Neighbor degree used in subsequent candidate generation.",
        json_schema_extra={"applies_to": ["batch", "candidates"]})
