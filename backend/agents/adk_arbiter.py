from __future__ import annotations

"""
The only module in this backend that talks to a model. Every call goes through a Google ADK
agent and Runner. Failures raise AdkRunError (or the underlying google.genai error); nothing
is swallowed and no default values are substituted.

Prompts define the task and the quantities to read off an image. They do not describe the scene:
everything about the site must come from the image itself.

Credentials: google-genai reads GEMINI_API_KEY (loaded from .env by backend.config) on its own.
"""
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError
from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from backend.config import settings
from backend.models.schemas import (
    ArbiterReport, FrameMeasurement, FrameTimestamp, MachineryAnalysis, ProgressRead,
)

if TYPE_CHECKING:  # type only: backend.services imports this module, so a real import would be circular
    from backend.services.reference_frames import References

APP_NAME = "civil_site"
USER_ID = "lead_rto"

T = TypeVar("T", bound=BaseModel)


class AdkRunError(RuntimeError):
    """An ADK agent did not return a usable, schema-valid answer."""

    def __init__(self, message: str, error_code: str | None = None):
        super().__init__(message)
        self.error_code = error_code


_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4"}


class SiteAgents:
    def __init__(self):
        self._sessions = InMemorySessionService()

        self.timestamp_reader = LlmAgent(
            name="TimestampReader",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You read the date-time overlay burned into a camera frame. Return the overlay "
                "text exactly as shown, including its separators, and the Python strptime format "
                "that parses it. When the day and month could be confused, choose the ordering "
                "that is consistent with the overlay's own numbers (a value above 12 must be the "
                "day) and state that ordering in the format. If no date-time overlay is visible, "
                "set visible to false and leave raw_text and strptime_format empty. Never invent "
                "a time."
            ),
            output_schema=FrameTimestamp,
        )
        self.vision_analyst = LlmAgent(
            name="ForensicVisionAnalyst",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You are an expert forensic engineer inspecting a 5.5-second video clip from a fixed "
                "camera at a civil construction site. Analyze temporal motion and dynamic site activity "
                "across the clip. Distinguish active_machinery (equipment with visible motion, rotating "
                "cabs, moving booms, driving, or active exhaust) from idle_equipment (parked, stationary, "
                "engine off). Count workers and identify specific worker_operations observed in motion "
                "(e.g. tree containment boxing, hand clearing, digging, surveying, guiding machinery, walking). "
                "Observe hauling_movements (such as dump trucks arriving, loading, hauling, dumping, or departing). "
                "Report only what is visibly seen in the video clip. When something is not visible or not observed, "
                "use an empty list, 0 or false."
            ),
            output_schema=MachineryAnalysis,
        )
        self.frame_measurer = LlmAgent(
            name="FrameMeasurer",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You measure construction progress from fixed-camera images of a civil construction "
                "site. You are given labelled images from ONE camera: a BASELINE image (the first "
                "usable view of the site), sometimes a PREVIOUS MONTH image and a PREVIOUS WEEK image, "
                "and the CURRENT frame. Judge only what is visible; do not assume what the site should "
                "contain, and name the visual evidence you used.\n"
                "Progress is measured against the BASELINE. Look at the ground that was NOT yet "
                "cleared in the BASELINE (original surface, vegetation or structures still in place). "
                "share_of_remaining_cleared_percent is the percent of that ground which is cleared in "
                "the CURRENT frame: 0 means nothing more has been cleared since the baseline, 100 means "
                "all of it is cleared. It is cumulative since the baseline, not since last week. Ground "
                "that was already cleared in the baseline does not count either way.\n"
                "Compare the images by what is on the ground, not by exact pixels: the camera may shift "
                "slightly. If the CURRENT view no longer matches the baseline view (it was re-aimed or "
                "zoomed), estimate only from the part you can match and say so in the evidence.\n"
                "Describe what changed since the PREVIOUS WEEK and PREVIOUS MONTH images in "
                "change_since_previous_week and change_since_previous_month. If one of those images was "
                "not supplied, say so in that field. Your number and your description must agree: if "
                "you describe large new clearing or excavation, the share must rise by a matching "
                "amount, and if you report almost no change, the share must stay close to the "
                "previous reading.\n"
                "Set progress_dropped to true only when visibly LESS ground is cleared in the CURRENT "
                "frame than in the PREVIOUS WEEK image, and then give the visible reason in "
                "drop_explanation (for example the view shifted, vegetation regrew, a stockpile or vehicle "
                "now covers cleared ground, or part of the ground is hidden). Do not guess a reason you "
                "cannot see; say what is visible.\n"
                "First decide site_in_view: set it to false when the CURRENT frame shows only the "
                "surroundings of the site (for example roads, buildings, landscaping) and none of the "
                "construction area itself. In that case there is nothing to measure, so set every "
                "number to 0 and use the evidence field to say what the frame shows instead. Set "
                "canopy_occlusion_observed to true only when foreground objects hide roughly a quarter "
                "or more of the ground area, so that your numbers would be unreliable. Foliage or "
                "objects at the frame edge that leave most of the ground visible do not count. When it "
                "is true, your numbers describe only the part of the ground you can actually see.\n"
                "If the message says the CURRENT frame is the camera's baseline, there is nothing to "
                "compare: still decide site_in_view and occlusion and read the surface and tree "
                "figures, then follow the message's instructions for the other fields.\n"
                "If the message includes another camera's reading, treat it only as a cross-check. "
                "Cameras can see different parts of the site, so a difference is not an error. Re-examine "
                "your own images and revise your estimate only if they support it. Say in the evidence "
                "field whether you kept or revised your estimate and why."
            ),
            output_schema=ProgressRead,
        )
        self.dispute_arbiter = LlmAgent(
            name="DisputeArbiter",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You explain how readings from several cameras covering the same site were "
                "combined. Each reading is a camera's progress since its own baseline frame (0% is "
                "the baseline, 100% is everything not cleared at the baseline now cleared). All "
                "cameras carry equal weight. A reading is excluded only when the camera had no "
                "footage, did not show the site, or its own evidence shows the ground was obstructed. "
                "You are given the readings, the exclusions, and the verdict already computed by the "
                "project rules. If the cameras disagreed and re-checked their readings once against "
                "each other, the message says so and gives the readings before and after; mention "
                "whether the readings moved. If a camera reports that progress dropped, mention its "
                "stated reason. Explain in two to three sentences why that verdict follows. Do "
                "not change the verdict and do not introduce numbers that were not supplied."
            ),
            output_schema=ArbiterReport,
        )

        self._runners = {
            agent.name: Runner(app_name=APP_NAME, agent=agent, session_service=self._sessions)
            for agent in (
                self.timestamp_reader, self.vision_analyst, self.frame_measurer, self.dispute_arbiter,
            )
        }

    async def _run(self, agent: LlmAgent, parts: list, schema: Type[T]) -> T:
        runner = self._runners[agent.name]
        session = await self._sessions.create_session(app_name=APP_NAME, user_id=USER_ID)
        message = types.Content(role="user", parts=parts)

        final_text = None
        async for event in runner.run_async(
            user_id=USER_ID, session_id=session.id, new_message=message
        ):
            if event.error_code or event.error_message:
                raise AdkRunError(
                    f"{agent.name} failed: {event.error_code}: {event.error_message}",
                    error_code=event.error_code,
                )
            if event.is_final_response() and event.content and event.content.parts:
                text = event.content.parts[0].text
                if text:
                    final_text = text

        if not final_text:
            raise AdkRunError(f"{agent.name} returned no final response")
        try:
            return schema.model_validate_json(final_text)
        except ValidationError as exc:
            raise AdkRunError(
                f"{agent.name} returned output that does not match {schema.__name__}: "
                f"{exc}. Raw output: {final_text[:500]}"
            ) from exc

    @staticmethod
    def _image_part(image_path: Path) -> types.Part:
        image_path = Path(image_path)
        mime = _MIME[image_path.suffix.lower()]
        return types.Part.from_bytes(data=image_path.read_bytes(), mime_type=mime)

    async def read_timestamp(self, jpeg: bytes, known_format: Optional[str]) -> FrameTimestamp:
        """Read the burned-in date-time from one JPEG frame."""
        hint = (
            f"A format has already been established for this camera: {known_format}. "
            "Use it unless the overlay clearly differs."
            if known_format
            else "No format has been established for this camera yet."
        )
        return await self._run(
            self.timestamp_reader,
            [
                types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"),
                types.Part.from_text(text=f"Read the date-time overlay in this frame. {hint}"),
            ],
            FrameTimestamp,
        )

    async def analyze_machinery(
        self, video_path: Path, camera_label: str, timestamp_iso: str, query: str
    ) -> MachineryAnalysis:
        prompt = (
            f"Camera: {camera_label}\nClip time: {timestamp_iso}\n"
            f"Inspection query: {query}\nAnalyse the dynamic motion, equipment activity, worker operations, and site events in this video clip."
        )
        media_path = Path(video_path)
        mime = _MIME.get(media_path.suffix.lower(), "video/mp4" if media_path.suffix.lower() == ".mp4" else "image/jpeg")
        part = types.Part.from_bytes(data=media_path.read_bytes(), mime_type=mime)
        return await self._run(
            self.vision_analyst,
            [part, types.Part.from_text(text=prompt)],
            MachineryAnalysis,
        )

    async def measure_frame(
        self,
        image_path: Path,
        camera_label: str,
        timestamp_iso: str,
        refs: Optional["References"] = None,
        anchor_percent: float = 0.0,
        peer_note: Optional[str] = None,
        drop_note: Optional[str] = None,
    ) -> FrameMeasurement:
        """
        Measure one frame as progress since the camera's baseline.

        With `refs` that have a baseline, the baseline and any previous-week/month images are sent
        before the current frame. Without one, the frame is itself the baseline and counts as
        `anchor_percent`. `peer_note` carries the other camera's reading for the discussion round.
        The model returns the share of the remaining ground cleared; the progress percentage is
        computed here: anchor + (100 - anchor) * share / 100.
        """
        has_baseline = refs is not None and refs.baseline is not None
        anchor = refs.anchor_percent if has_baseline else anchor_percent

        parts: list = []
        notes = [f"Camera: {camera_label}", f"Current frame time: {timestamp_iso}"]
        if has_baseline:
            for label, frame in refs.labelled_images():
                parts += [types.Part.from_text(text=f"{label} image (taken {frame.timestamp}):"), self._image_part(frame.path)]
            if refs.week is None:
                notes.append("There is no PREVIOUS WEEK image; say so in change_since_previous_week and set progress_dropped to false.")
            if refs.month is None:
                notes.append("There is no PREVIOUS MONTH image; say so in change_since_previous_month.")
            notes.append("Measure the CURRENT frame against the BASELINE.")
            if refs.last_share is not None:
                notes.append(
                    f"For consistency: your recorded share_of_remaining_cleared_percent for this camera at its "
                    f"previous reading ({refs.last_date}) was {refs.last_share}%. Cleared ground rarely comes "
                    f"back, so keep your estimate at or above that unless the images show it did. If you give a "
                    f"lower number, set progress_dropped to true and explain what you see."
                )
        else:
            notes.append(
                "The CURRENT frame is this camera's baseline; no earlier image exists. Set "
                "share_of_remaining_cleared_percent to 0, progress_dropped to false, drop_explanation to an "
                "empty string, and write 'Baseline frame.' in both change fields."
            )
        if peer_note:
            notes.append("Another camera's reading, for cross-checking only:\n" + peer_note)
        if drop_note:
            notes.append(drop_note)
        parts += [types.Part.from_text(text="CURRENT frame:"), self._image_part(image_path),
                  types.Part.from_text(text="\n".join(notes))]

        read = None
        for attempt in (1, 2):
            try:
                read = await self._run(self.frame_measurer, parts, ProgressRead)
                break
            except AdkRunError as exc:
                # A schema mismatch (for example a drop reported without a reason) is worth one more try.
                if attempt == 2 or exc.error_code is not None or "does not match" not in str(exc):
                    raise
        return self.to_measurement(read, anchor, has_baseline, refs)

    @staticmethod
    def to_measurement(read: ProgressRead, anchor: float, has_baseline: bool, refs: Optional["References"]) -> FrameMeasurement:
        """Fill what the model cannot know, and compute the progress percentage in code."""
        data = read.model_dump()
        if not has_baseline:
            data.update(
                share_of_remaining_cleared_percent=0.0, progress_dropped=False, drop_explanation="",
                change_since_previous_week="Baseline frame.", change_since_previous_month="Baseline frame.",
            )
        else:
            if refs.week is None:
                data.update(
                    progress_dropped=False, drop_explanation="",
                    change_since_previous_week="No frame from a week or more earlier is available for this camera.",
                )
            if refs.month is None:
                data["change_since_previous_month"] = "No frame from a month or more earlier is available for this camera."
        if not data["site_in_view"]:
            data.update(share_of_remaining_cleared_percent=0.0, surface_scraped_percent=0.0, progress_dropped=False, drop_explanation="")
            progress = 0.0
        else:
            progress = round(anchor + (100.0 - anchor) * data["share_of_remaining_cleared_percent"] / 100.0, 1)
        return FrameMeasurement(**data, clearance_percent=progress)

    async def explain_verdict(self, prompt: str) -> ArbiterReport:
        return await self._run(
            self.dispute_arbiter, [types.Part.from_text(text=prompt)], ArbiterReport
        )


site_agents = SiteAgents()
