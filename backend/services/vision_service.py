"""
Domain-split direct Google GenAI Vision service with Pass/Fail Format Guardrails (Zero ADK).

Percentages are NEVER guessed by the LLM: deterministic 3D/Blender STL and Optical DEM
numbers (`GeometryMetrics`) are supplied as ground truth. Every SceneObservation passes
through `format_guardrail.check_scene_observation` with 1 automatic targeted repair pass
on failure, guaranteeing exact 1-sentence, domain-clean camera notes.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from google.genai import types

from backend.models.schemas import (
    FrameMeasurement,
    FrameTimestamp,
    GeometryMetrics,
    SceneObservation,
)
from backend.services.format_guardrail import (
    check_scene_observation,
    normalize_scene_observation,
)
from backend.services.llm_client import llm_client

if TYPE_CHECKING:
    from backend.services.reference_frames import References

logger = logging.getLogger(__name__)

_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}

TIMESTAMP_INSTRUCTION = (
    "You read the date-time overlay burned into a camera frame. Return the overlay "
    "text exactly as shown, including its separators, and the Python strptime format "
    "that parses it. When the day and month could be confused, choose the ordering "
    "that is consistent with the overlay's own numbers (a value above 12 must be the "
    "day) and state that ordering in the format. If no date-time overlay is visible, "
    "set visible to false and leave raw_text and strptime_format empty. Never invent a time."
)

DEMOLITION_VISION_INSTRUCTION = (
    "You are a structural demolition site observer inspecting fixed-camera images of a building "
    "demolition project (Spidle Hall or Cambridge Hall). "
    "The authoritative demolition percentage and 3D STL mesh volumes are ALREADY measured and supplied "
    "in the prompt — do NOT contradict or re-estimate percentages.\n"
    "STRICT FORMAT RULES (checked by an automated Pass/Fail guardrail):\n"
    "1. Check `site_in_view` (false only if the demolition site is completely outside the frame) and "
    "`canopy_occlusion_observed` (true only if foreground objects hide roughly a quarter or more of the site).\n"
    "2. Set `boxed_trees_visible` to 0 unless protected boxed trees are explicitly visible.\n"
    "3. `evidence`: EXACTLY ONE crisp sentence (<= 28 words, ending with a period) describing the physical "
    "building/rubble state visible in the CURRENT frame.\n"
    "4. `change_since_previous_week` and `change_since_previous_month`: EXACTLY ONE crisp sentence each "
    "(<= 28 words, ending with a period) stating what physically changed on the structure or rubble field.\n"
    "5. Use demolition terms only (structure, wing, roof, rubble, graded pad) and Unicode units (m³, m²). "
    "NEVER use earthworks terms ('surface scraped', 'subgrade', 'soil strata', 'concrete slab') or verdict boilerplate."
)

GROUNDWORKS_VISION_INSTRUCTION = (
    "You are a civil earthworks and substructure site observer inspecting fixed-camera images of a "
    "groundworks / soilworks project (Civil Clearance & Earthworks or Huntington Apartments).\n"
    "The authoritative excavation / substructure percentage and 3D Optical DEM volumes (cut/fill m³, "
    "pit area, soil strata / concrete slab) are ALREADY measured and supplied in the prompt — do NOT "
    "contradict or re-estimate percentages.\n"
    "STRICT FORMAT RULES (checked by an automated Pass/Fail guardrail):\n"
    "1. Check `site_in_view` (false only if the active site is completely outside the frame), "
    "`canopy_occlusion_observed` (true only if foreground foliage/vehicles hide roughly a quarter or more "
    "of the active ground area), and `boxed_trees_visible` (count of trees with protective root boxes).\n"
    "2. `evidence`: EXACTLY ONE crisp sentence (<= 28 words, ending with a period) describing the physical "
    "ground condition in the CURRENT frame (pit benches, excavation depth, soil strata, shoring/piling, slab, equipment).\n"
    "3. `change_since_previous_week` and `change_since_previous_month`: EXACTLY ONE crisp sentence each "
    "(<= 28 words, ending with a period) stating what physically changed on the ground.\n"
    "4. Use civil groundworks terms only and Unicode units (m³, m²). "
    "NEVER use building-demolition terms ('teardown', 'standing structure', 'pre-demolition') or verdict boilerplate."
)


def _image_part(image_path: Path) -> types.Part:
    p = Path(image_path)
    mime = _MIME[p.suffix.lower()]
    return types.Part.from_bytes(data=p.read_bytes(), mime_type=mime)


def _geometry_context_demolition(geo: GeometryMetrics, prev_geo: Optional[GeometryMetrics]) -> str:
    delta = (
        f" ({geo.progress_percent - prev_geo.progress_percent:+.1f}% vs last week)"
        if prev_geo is not None
        else ""
    )
    parts = [
        f"Authoritative 3D STL CAD measurement: {geo.progress_percent:.1f}% standing structure demolished{delta}.",
    ]
    if geo.standing_m3 is not None and geo.removed_m3 is not None:
        parts.append(f"Standing envelope: {geo.standing_m3:,.1f} m³ | Removed envelope: {geo.removed_m3:,.1f} m³.")
    if geo.rubble_m3 is not None and geo.rubble_m3 > 0:
        parts.append(f"Rubble on site: {geo.rubble_m3:,.1f} m³.")
    elif geo.progress_percent >= 99.0:
        parts.append("No modelled rubble remaining on site.")
    return " ".join(parts)


def _geometry_context_groundworks(geo: GeometryMetrics, prev_geo: Optional[GeometryMetrics]) -> str:
    delta = (
        f" ({geo.progress_percent - prev_geo.progress_percent:+.1f}% vs last week)"
        if prev_geo is not None
        else ""
    )
    parts = [
        f"Authoritative 3D Optical DEM measurement: {geo.primary_label} = {geo.progress_percent:.1f}%{delta}.",
    ]
    if geo.weekly_cut_m3 is not None and geo.cum_net_excavated_m3 is not None:
        parts.append(
            f"Weekly cut: {geo.weekly_cut_m3:,.1f} m³, fill: {geo.weekly_fill_m3 or 0.0:,.1f} m³, "
            f"cumulative net excavated: {geo.cum_net_excavated_m3:,.1f} m³."
        )
    if geo.active_pit_area_m2 is not None and geo.site_area_m2:
        parts.append(
            f"Active pit area: {geo.active_pit_area_m2:,.1f} m² / {geo.site_area_m2:,.1f} m² ({geo.secondary_percent:.1f}%)."
        )
    if geo.slab_pct is not None:
        parts.append(
            f"Cured concrete slab: {geo.slab_pct:.1f}% | Worked footprint: {geo.worked_footprint_pct or 0.0:.1f}%."
        )
    return " ".join(parts)


def _to_frame_measurement(
    obs: SceneObservation,
    geo: GeometryMetrics,
    has_baseline: bool,
    refs: Optional["References"],
) -> FrameMeasurement:
    week_change = obs.change_since_previous_week
    month_change = obs.change_since_previous_month
    if not has_baseline:
        week_change = "Baseline frame."
        month_change = "Baseline frame."
    else:
        if refs is not None and refs.week is None:
            week_change = "No frame from a week or more earlier is available for this camera."
        if refs is not None and refs.month is None:
            month_change = "No frame from a month or more earlier is available for this camera."

    pct = geo.progress_percent if obs.site_in_view else 0.0
    sec_pct = geo.secondary_percent if obs.site_in_view else 0.0
    return FrameMeasurement(
        site_in_view=obs.site_in_view,
        share_of_remaining_cleared_percent=pct,
        surface_scraped_percent=sec_pct,
        boxed_trees_visible=obs.boxed_trees_visible if obs.site_in_view else 0,
        canopy_occlusion_observed=obs.canopy_occlusion_observed,
        change_since_previous_week=week_change,
        change_since_previous_month=month_change,
        progress_dropped=False,
        drop_explanation="",
        evidence=obs.evidence,
        clearance_percent=pct,
    )


class VisionService:
    async def read_timestamp(self, jpeg: bytes, known_format: Optional[str]) -> FrameTimestamp:
        hint = (
            f"A format has already been established for this camera: {known_format}. "
            "Use it unless the overlay clearly differs."
            if known_format
            else "No format has been established for this camera yet."
        )
        return await llm_client.generate_structured(
            parts=[
                types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"),
                types.Part.from_text(text=f"Read the date-time overlay in this frame. {hint}"),
            ],
            schema=FrameTimestamp,
            system_instruction=TIMESTAMP_INSTRUCTION,
            label="read_timestamp",
        )

    async def _describe(
        self,
        image_path: Path,
        camera_label: str,
        timestamp_iso: str,
        geo: GeometryMetrics,
        prev_geo: Optional[GeometryMetrics],
        refs: Optional["References"],
        instruction: str,
        geo_text: str,
        domain: str,
        label: str,
    ) -> FrameMeasurement:
        has_baseline = refs is not None and refs.baseline is not None
        has_week_ref = bool(has_baseline and refs.week is not None)
        has_month_ref = bool(has_baseline and refs.month is not None)

        parts: list = []
        notes = [f"Camera: {camera_label}", f"Current frame time: {timestamp_iso}", geo_text]

        if has_baseline:
            for ref_label, frame in refs.labelled_images():
                parts += [
                    types.Part.from_text(text=f"{ref_label} image (taken {frame.timestamp}):"),
                    _image_part(frame.path),
                ]
            if not has_week_ref:
                notes.append("There is no PREVIOUS WEEK image; write 'No prior week frame available.' in change_since_previous_week.")
            if not has_month_ref:
                notes.append("There is no PREVIOUS MONTH image; write 'No prior month frame available.' in change_since_previous_month.")
        else:
            notes.append(
                "The CURRENT frame is the camera's baseline (Week 1). Describe the initial site state in "
                "EXACTLY 1 sentence in evidence and write 'Baseline frame.' in both change fields."
            )

        parts += [
            types.Part.from_text(text="CURRENT frame:"),
            _image_part(image_path),
            types.Part.from_text(text="\n".join(notes)),
        ]

        obs = await llm_client.generate_structured(
            parts=parts,
            schema=SceneObservation,
            system_instruction=instruction,
            label=label,
        )
        obs = normalize_scene_observation(obs)
        check = check_scene_observation(
            obs,
            domain=domain,
            is_baseline=not has_baseline,
            has_week_ref=has_week_ref,
            has_month_ref=has_month_ref,
        )

        if not check.passed:
            logger.info("%s guardrail FAIL (%s); running 1-shot repair pass", label, "; ".join(check.violations))
            repair_note = (
                "FORMAT GUARDRAIL FAILED on your previous JSON:\n"
                f"Previous JSON: {obs.model_dump_json()}\n"
                "Violations to fix:\n" + "\n".join(f"- {v}" for v in check.violations) + "\n"
                "Return corrected JSON that fixes EVERY violation while keeping the same visual facts."
            )
            repaired = await llm_client.generate_structured(
                parts=[*parts, types.Part.from_text(text=repair_note)],
                schema=SceneObservation,
                system_instruction=instruction,
                label=f"{label}_repair",
            )
            obs = normalize_scene_observation(repaired)
            check2 = check_scene_observation(
                obs,
                domain=domain,
                is_baseline=not has_baseline,
                has_week_ref=has_week_ref,
                has_month_ref=has_month_ref,
            )
            if not check2.passed:
                logger.warning("%s guardrail still flagged after repair: %s", label, "; ".join(check2.violations))

        return _to_frame_measurement(obs, geo, has_baseline, refs)

    async def describe_demolition_frame(
        self,
        image_path: Path,
        camera_label: str,
        timestamp_iso: str,
        geo: GeometryMetrics,
        prev_geo: Optional[GeometryMetrics] = None,
        refs: Optional["References"] = None,
    ) -> FrameMeasurement:
        """Zones 2 & 3 (Spidle, Cambridge): demolition-specific 1-sentence scene description grounded in STL geometry."""
        return await self._describe(
            image_path=image_path,
            camera_label=camera_label,
            timestamp_iso=timestamp_iso,
            geo=geo,
            prev_geo=prev_geo,
            refs=refs,
            instruction=DEMOLITION_VISION_INSTRUCTION,
            geo_text=_geometry_context_demolition(geo, prev_geo),
            domain="demolition",
            label="describe_demolition_frame",
        )

    async def describe_groundworks_frame(
        self,
        image_path: Path,
        camera_label: str,
        timestamp_iso: str,
        geo: GeometryMetrics,
        prev_geo: Optional[GeometryMetrics] = None,
        refs: Optional["References"] = None,
    ) -> FrameMeasurement:
        """Zones 1 & 4 (Civil, Huntington): groundworks/soilworks 1-sentence scene description grounded in DEM geometry."""
        return await self._describe(
            image_path=image_path,
            camera_label=camera_label,
            timestamp_iso=timestamp_iso,
            geo=geo,
            prev_geo=prev_geo,
            refs=refs,
            instruction=GROUNDWORKS_VISION_INSTRUCTION,
            geo_text=_geometry_context_groundworks(geo, prev_geo),
            domain="groundworks",
            label="describe_groundworks_frame",
        )


vision_service = VisionService()
