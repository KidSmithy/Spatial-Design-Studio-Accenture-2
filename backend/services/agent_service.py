"""
Deterministic weekly arbitration & provenance assembly (Zero LLM, Zero ADK).

Combines camera visibility/occlusion checks with deterministic 3D/Blender STL or Optical DEM
geometry metrics (`GeometryMetrics`) to produce `Arbitration`.
"""
from typing import List, Optional

from backend.config import settings
from backend.models.schemas import (
    Arbitration,
    CameraReading,
    EXCLUDED_NOT_IN_VIEW,
    EXCLUDED_OCCLUDED,
    ExcludedCamera,
    GeometryMetrics,
    SITE_WORK_GROUND_WORKS,
    SiteWorkType,
    VERDICT_AGREEMENT,
    VERDICT_DISPUTE,
    VERDICT_SINGLE_SOURCE,
)


class NoUsableReadingError(RuntimeError):
    """Every camera was excluded (no footage or obstructed), so there is nothing to average."""


def _deterministic_reasoning(
    geometry: Optional[GeometryMetrics],
    included: List[CameraReading],
    excluded: List[ExcludedCamera],
    mean: float,
    verdict: str,
) -> str:
    cam_names = ", ".join(r.camera_label for r in included)
    excl_note = ""
    if excluded:
        excl_bits = ", ".join(f"{e.camera_id} ({e.code.lower().replace('_', ' ')})" for e in excluded)
        excl_note = f" Excluded: {excl_bits}."

    if geometry is not None:
        if geometry.source == "blender_stl_cad":
            rubble = (
                f" {geometry.rubble_m3:,.1f} m³ rubble modelled on site."
                if (geometry.rubble_m3 is not None and geometry.rubble_m3 > 0)
                else ""
            )
            return (
                f"Measured from watertight Blender STL CAD mesh: {geometry.progress_percent:.1f}% standing "
                f"structure demolished.{rubble} Verified visually via {cam_names}.{excl_note}"
            )
        if geometry.source == "dual_cam_optical_dem":
            cut_str = (
                f" ({geometry.cum_net_excavated_m3:,.1f} m³ cum. net cut, "
                f"{geometry.active_pit_area_m2 or 0.0:,.0f} m² active pit)"
                if geometry.cum_net_excavated_m3 is not None
                else ""
            )
            return (
                f"Measured via dual-camera Optical DEM: {geometry.progress_percent:.1f}% excavated{cut_str}. "
                f"Active cameras: {cam_names}.{excl_note}"
            )
        if geometry.source == "moge2_optical_dem_strata":
            slab = f", {geometry.slab_pct:.1f}% cured slab" if geometry.slab_pct is not None else ""
            vol = (
                f", {geometry.cum_net_excavated_m3:,.1f} m³ cum. net cut"
                if geometry.cum_net_excavated_m3 is not None
                else ""
            )
            return (
                f"Measured via MoGe-2 Optical DEM & strata telemetry: {geometry.progress_percent:.1f}% "
                f"substructure{slab}{vol}. Verified visually via {cam_names}.{excl_note}"
            )

    return f"Progress measured at {mean:.1f}% ({verdict}) from {cam_names}.{excl_note}"


class AgentService:
    """Deterministic project rules for combining camera readings and 3D geometry."""

    async def adjudicate(
        self,
        date_iso: str,
        readings: List[CameraReading],
        missing: List[ExcludedCamera],
        revised_after_discussion: bool = False,
        site_work_type: SiteWorkType = SITE_WORK_GROUND_WORKS,
        geometry: Optional[GeometryMetrics] = None,
    ) -> Arbitration:
        included = [
            r for r in readings
            if r.measurement.site_in_view and not r.measurement.canopy_occlusion_observed
        ]
        excluded = list(missing) + [
            ExcludedCamera(
                camera_id=r.camera_id,
                code=EXCLUDED_NOT_IN_VIEW if not r.measurement.site_in_view else EXCLUDED_OCCLUDED,
                detail=r.measurement.evidence,
            )
            for r in readings
            if not r.measurement.site_in_view or r.measurement.canopy_occlusion_observed
        ]
        if not included and geometry is None:
            why = "; ".join(f"{e.camera_id}: {e.code} ({e.detail})" for e in excluded)
            raise NoUsableReadingError(f"No usable camera reading for {date_iso}. {why}")

        if geometry is not None:
            mean = low = high = round(float(geometry.progress_percent), 1)
            spread = 0.0
        else:
            values = [r.measurement.clearance_percent for r in included]
            mean, low, high = round(sum(values) / len(values), 1), min(values), max(values)
            spread = round(high - low, 1)

        if len(included) <= 1:
            verdict = VERDICT_SINGLE_SOURCE
        elif spread > settings.DISPARITY_THRESHOLD:
            verdict = VERDICT_DISPUTE
        else:
            verdict = VERDICT_AGREEMENT

        reasoning = _deterministic_reasoning(geometry, included, excluded, mean, verdict)
        return Arbitration(
            verdict=verdict,
            revised_after_discussion=revised_after_discussion,
            included_cameras=[r.camera_id for r in included],
            excluded_cameras=excluded,
            clearance_percent=mean,
            clearance_min_pct=low,
            clearance_max_pct=high,
            spread_pct=spread,
            reasoning=reasoning,
        )


agent_service = AgentService()
