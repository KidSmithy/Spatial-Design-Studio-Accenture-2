"""
The only module in this backend that talks to a model. Every call goes through a Google ADK
agent and Runner. Failures raise AdkRunError (or the underlying google.genai error); nothing
is swallowed and no default values are substituted.

Prompts define the task and the quantities to read off an image. They do not describe the scene:
everything about the site must come from the image itself.

Credentials: google-genai reads GEMINI_API_KEY (loaded from .env by backend.config) on its own.
"""
from pathlib import Path
from typing import List, Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError
from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from backend.config import settings
from backend.models.schemas import (
    ArbiterReport, FrameMeasurement, FrameTimestamp, MachineryAnalysis,
)

APP_NAME = "civil_site"
USER_ID = "lead_rto"

T = TypeVar("T", bound=BaseModel)


class AdkRunError(RuntimeError):
    """An ADK agent did not return a usable, schema-valid answer."""

    def __init__(self, message: str, error_code: str | None = None):
        super().__init__(message)
        self.error_code = error_code


_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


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
                "You are an engineer inspecting one frame from a fixed camera at a civil "
                "construction site. Report only what is visible in the image. Do not assume what "
                "the site contains or what activity is typical. When something is not visible, "
                "use an empty list, 0 or false."
            ),
            output_schema=MachineryAnalysis,
        )
        self.frame_measurer = LlmAgent(
            name="FrameMeasurer",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You measure construction progress from one frame taken by a fixed camera at a "
                "civil construction site. Estimate each requested quantity only from what is "
                "visible in this frame, and name the visual evidence you used. Do not assume what "
                "the site should contain. The camera name is supplied; judge only what that "
                "camera can see. First decide site_in_view: set it to false when the frame shows "
                "only the surroundings of the site (for example roads, buildings, landscaping) "
                "and none of the construction area itself. In that case there is nothing to "
                "measure, so set every number to 0 and use the evidence field to say what the "
                "frame shows instead. Set canopy_occlusion_observed to true only when foreground "
                "objects hide roughly a quarter or more of the ground area, so that your numbers "
                "would be unreliable. Foliage or objects at the frame edge that leave most of the "
                "ground visible do not count. When it is true, your numbers describe only the "
                "part of the ground you can actually see."
            ),
            output_schema=FrameMeasurement,
        )
        self.dispute_arbiter = LlmAgent(
            name="DisputeArbiter",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You explain how readings from several cameras covering the same site were "
                "combined. All cameras carry equal weight. A reading is excluded only when the "
                "camera had no footage or its own evidence shows the ground was obstructed. You "
                "are given the readings, the exclusions, and the verdict already computed by the "
                "project rules. Explain in two to three sentences why that verdict follows. Do "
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
        self, image_path: Path, camera_label: str, timestamp_iso: str, query: str
    ) -> MachineryAnalysis:
        prompt = (
            f"Camera: {camera_label}\nFrame time: {timestamp_iso}\n"
            f"Inspection query: {query}\nAnalyse this frame."
        )
        return await self._run(
            self.vision_analyst,
            [self._image_part(image_path), types.Part.from_text(text=prompt)],
            MachineryAnalysis,
        )

    async def measure_frame(self, image_path: Path, camera_label: str, timestamp_iso: str) -> FrameMeasurement:
        prompt = f"Camera: {camera_label}\nFrame time: {timestamp_iso}\nMeasure this frame."
        return await self._run(
            self.frame_measurer,
            [self._image_part(image_path), types.Part.from_text(text=prompt)],
            FrameMeasurement,
        )

    async def explain_verdict(self, prompt: str) -> ArbiterReport:
        return await self._run(
            self.dispute_arbiter, [types.Part.from_text(text=prompt)], ArbiterReport
        )


site_agents = SiteAgents()
