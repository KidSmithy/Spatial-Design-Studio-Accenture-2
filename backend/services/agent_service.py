from typing import List

from backend.agents.adk_arbiter import site_agents
from backend.config import settings
from backend.models.schemas import (
    EXCLUDED_NO_FOOTAGE, EXCLUDED_NOT_IN_VIEW, EXCLUDED_OCCLUDED, VERDICT_AGREEMENT, VERDICT_DISPUTE, VERDICT_SINGLE_SOURCE,
    SITE_WORK_GROUND_WORKS, SiteWorkType,
    Arbitration, CameraReading, ExcludedCamera,
)


class NoUsableReadingError(RuntimeError):
    """Every camera was excluded (no footage or obstructed), so there is nothing to average."""


class AgentService:
    """Project rules on top of the ADK agents. All model calls are delegated to site_agents."""

    async def adjudicate(
        self,
        date_iso: str,
        readings: List[CameraReading],
        missing: List[ExcludedCamera],
        revised_after_discussion: bool = False,
        site_work_type: SiteWorkType = SITE_WORK_GROUND_WORKS,
    ) -> Arbitration:
        """
        Combine the cameras' readings. All cameras carry equal weight; nothing depends on which camera it is.
        1. A reading is excluded only if its own measurement says foreground objects block the ground,
           or that the construction site is not in view at all.
        2. The remaining readings are averaged with equal weight.
        3. One remaining reading -> SINGLE_SOURCE. Several, with spread above DISPARITY_THRESHOLD -> DISPUTE
           (the mean and the full min/max range are reported). Otherwise CONCURRENT_AGREEMENT.
        4. If every camera is excluded there is no value: raises NoUsableReadingError.
        The ADK DisputeArbiter writes the reasoning for the verdict.
        """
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
        if not included:
            why = "; ".join(f"{e.camera_id}: {e.code} ({e.detail})" for e in excluded)
            raise NoUsableReadingError(f"No usable camera reading for {date_iso}. {why}")

        values = [r.measurement.clearance_percent for r in included]
        mean, low, high = round(sum(values) / len(values), 1), min(values), max(values)
        spread = round(high - low, 1)
        if len(included) == 1:
            verdict = VERDICT_SINGLE_SOURCE
        elif spread > settings.DISPARITY_THRESHOLD:
            verdict = VERDICT_DISPUTE
        else:
            verdict = VERDICT_AGREEMENT

        lines = []
        for r in readings:
            m = r.measurement
            line = (
                f"- {r.camera_label} at {r.timestamp}: progress since baseline {m.clearance_percent}%, "
                f"surface scraped {m.surface_scraped_percent}%, site in view: {m.site_in_view}, "
                f"obstructed view: {m.canopy_occlusion_observed}. Evidence: {m.evidence}"
            )
            if r.original_measurement is not None:
                line += (
                    f" Before the cameras re-checked against each other this reading was "
                    f"{r.original_measurement.clearance_percent}%."
                )
            if m.progress_dropped:
                line += f" Progress dropped versus last week; stated reason: {m.drop_explanation}"
            lines.append(line)
        lines += [f"- {e.camera_id} excluded ({e.code}): {e.detail}" for e in missing]
        discussion = (
            "The cameras disagreed by more than the threshold, so each re-checked its reading once "
            "against the other's before these final readings were taken.\n"
            if revised_after_discussion else ""
        )
        report = await site_agents.explain_verdict(
            f"Date: {date_iso}\nSite work type: {site_work_type}\nReadings:\n" + "\n".join(lines) + "\n"
            f"Cameras counted (equal weight): {', '.join(r.camera_label for r in included)}\n"
            f"Mean progress {mean}%, range {low}% to {high}%, spread {spread}% "
            f"(dispute threshold {settings.DISPARITY_THRESHOLD}%).\n"
            f"{discussion}"
            f"Verdict determined by the project rules: {verdict}"
        )
        return Arbitration(
            verdict=verdict,
            revised_after_discussion=revised_after_discussion,
            included_cameras=[r.camera_id for r in included],
            excluded_cameras=excluded,
            clearance_percent=mean,
            clearance_min_pct=low,
            clearance_max_pct=high,
            spread_pct=spread,
            reasoning=report.reasoning,
        )


agent_service = AgentService()
