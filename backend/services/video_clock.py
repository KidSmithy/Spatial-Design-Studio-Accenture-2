"""
Finds frames in a video by the date-time burned into the picture, so nothing depends on frame
rate, frames per day, or where a recording starts.

A VideoClock keeps a list of probes (frame number -> timestamp read from that frame). To locate a
moment it brackets the target between known probes, guesses a frame by interpolation (with a
bisection step every third try so it always converges), reads that frame's timestamp, and repeats
until a probe lands within tolerance. The probes are saved per video, so later searches start from
a tighter bracket. Reading a timestamp is a model call; it is injected as `reader` so callers
decide how failures and rate limits are handled.

A reading is accepted only if it parses with the camera's established format and does not go
backwards relative to the neighbouring probes. A rejected reading is logged and re-read (up to
CLOCK_READ_ATTEMPTS). Any frame that is returned to a caller is also confirmed by a second,
independent read that must agree with the first.
"""
import asyncio
import datetime as _dt
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable, List, Optional, Tuple

import cv2
from pydantic import BaseModel

from backend.config import CameraConfig, settings
from backend.models.schemas import FrameTimestamp
from backend.services.cloud import supabase_client, use_cloud

log = logging.getLogger(__name__)


class NoFootageError(ValueError):
    """The requested moment has no footage for the requested camera."""


class ClockError(RuntimeError):
    """A timestamp could not be read, parsed, or is inconsistent with the other probes."""


class ClockReadRejected(ClockError):
    """Every reading of one frame failed validation, so that frame cannot be used as a probe."""


class Probe(BaseModel):
    frame: int
    timestamp: str
    text: str
    verified: bool


class ClockState(BaseModel):
    camera_id: str
    video_path: str
    frame_count: int
    fps: float
    time_format: Optional[str]
    probes: List[Probe]
    unreadable: List[int]


class ClockStore:
    """One JSON file per camera. Only this class touches the files."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def _path(self, camera_id: str) -> Path:
        return self.directory / f"{camera_id}.json"

    def where(self, camera_id: str) -> str:
        return str(self._path(camera_id))

    def load(self, camera_id: str) -> Optional[ClockState]:
        path = self._path(camera_id)
        if not path.exists():
            return None
        try:
            return ClockState.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ClockError(f"{path} is not a valid clock file ({exc}). Delete it to rebuild.") from exc

    def save(self, state: ClockState) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(state.camera_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(state.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, path)


class SupabaseClockStore:
    """Same methods as ClockStore, with one row per camera in the clock_states table."""

    def where(self, camera_id: str) -> str:
        return f"the clock_states row for {camera_id} in Supabase"

    def load(self, camera_id: str) -> Optional[ClockState]:
        rows = supabase_client().table("clock_states").select("state").eq("camera_id", camera_id).execute().data
        if not rows:
            return None
        try:
            return ClockState.model_validate(rows[0]["state"])
        except ValueError as exc:
            raise ClockError(f"The stored clock for {camera_id} is not valid ({exc}). Delete it to rebuild.") from exc

    def save(self, state: ClockState) -> None:
        supabase_client().table("clock_states").upsert({
            "camera_id": state.camera_id,
            "state": json.loads(state.model_dump_json()),
            "updated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        }).execute()


def make_clock_store(directory: Path):
    """Supabase in cloud mode, the local folder otherwise."""
    return SupabaseClockStore() if use_cloud() else ClockStore(directory)


Reader = Callable[[bytes, Optional[str]], Awaitable[FrameTimestamp]]


@dataclass(frozen=True)
class Located:
    camera_id: str
    frame: int
    timestamp: datetime


class VideoClock:
    def __init__(self, camera: CameraConfig, store: ClockStore, reader: Reader):
        self.camera = camera
        self._store = store
        self._reader = reader
        self._state: Optional[ClockState] = None
        self._lock = asyncio.Lock()

    # ---- state ------------------------------------------------------------------------------

    def _video_meta(self) -> Tuple[int, float]:
        if not self.camera.path.exists():
            raise FileNotFoundError(f"Source video file not found at: {self.camera.path}")
        cap = cv2.VideoCapture(str(self.camera.path))
        if not cap.isOpened():
            raise RuntimeError(f"Unable to open video source: {self.camera.path}")
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        cap.release()
        if frames <= 0:
            raise RuntimeError(f"Video has no frames: {self.camera.path}")
        return frames, fps

    def _load(self) -> ClockState:
        if self._state is None:
            frames, fps = self._video_meta()
            existing = self._store.load(self.camera.id)
            if existing is None:
                self._state = ClockState(
                    camera_id=self.camera.id, video_path=str(self.camera.path),
                    frame_count=frames, fps=fps, time_format=None, probes=[], unreadable=[],
                )
            else:
                same_video_file = Path(existing.video_path).name == self.camera.path.name
                frames_close = abs(existing.frame_count - frames) <= 1500
                if same_video_file and (existing.frame_count == frames or frames_close):
                    existing.video_path = str(self.camera.path)
                    existing.frame_count = frames
                elif existing.frame_count != frames or existing.video_path != str(self.camera.path):
                    raise ClockError(
                        f"The saved clock for {self.camera.id} was built from a different video "
                        f"({existing.video_path}, {existing.frame_count} frames). "
                        f"Delete {self._store.where(self.camera.id)} to rebuild."
                    )
                self._state = existing
        return self._state

    @property
    def frame_count(self) -> int:
        return self._load().frame_count

    @property
    def fps(self) -> float:
        return self._load().fps

    # ---- reading timestamps -----------------------------------------------------------------

    def _grab_jpeg(self, frame: int, enhanced: bool = False) -> bytes:
        cap = cv2.VideoCapture(str(self.camera.path))
        if not cap.isOpened():
            raise RuntimeError(f"Unable to open video source: {self.camera.path}")
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
        ok, image = cap.read()
        cap.release()
        if not ok or image is None:
            raise ClockError(f"{self.camera.id}: could not read frame {frame} of {self.camera.path}")
        if enhanced:
            # A different view of the same frame: 2x upscale with local contrast enhancement
            image = cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            lightness, a, b = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2LAB))
            lightness = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(lightness)
            image = cv2.cvtColor(cv2.merge((lightness, a, b)), cv2.COLOR_LAB2BGR)
        ok, buf = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        if not ok:
            raise ClockError(f"{self.camera.id}: could not encode frame {frame}")
        return buf.tobytes()

    def _check_neighbours(self, frame: int, moment: datetime) -> Optional[str]:
        state = self._load()
        before = [p for p in state.probes if p.frame < frame]
        after = [p for p in state.probes if p.frame > frame]
        if before and datetime.fromisoformat(before[-1].timestamp) > moment:
            return f"reads {moment.isoformat()} but earlier frame {before[-1].frame} reads {before[-1].timestamp}"
        if after and datetime.fromisoformat(after[0].timestamp) < moment:
            return f"reads {moment.isoformat()} but later frame {after[0].frame} reads {after[0].timestamp}"
        return None

    async def _read(self, frame: int) -> Tuple[datetime, str, str]:
        """
        Read one frame's timestamp from the picture. A reading that cannot be parsed or goes
        backwards relative to the neighbouring probes is rejected and logged, and the frame is
        read again. Returns (moment, raw text, format). Raises ClockError if every attempt is rejected.
        """
        state = self._load()
        views = {False: await asyncio.to_thread(self._grab_jpeg, frame)}
        rejected: List[str] = []
        for attempt in range(1, settings.CLOCK_READ_ATTEMPTS + 1):
            enhanced = attempt == 2  # the second attempt shows the reader a different view
            if enhanced not in views:
                views[enhanced] = await asyncio.to_thread(self._grab_jpeg, frame, True)
            reading = await self._reader(views[enhanced], state.time_format)
            text = reading.raw_text.strip()
            fmt = state.time_format or reading.strptime_format
            problem: Optional[str] = None
            moment: Optional[datetime] = None
            if not reading.visible or not text:
                problem = "no date-time overlay read"
            else:
                try:
                    moment = datetime.strptime(text, fmt)
                except ValueError:
                    problem = f"could not parse {text!r} with format {fmt!r}"
            if problem is None:
                problem = self._check_neighbours(frame, moment)
            if problem is None:
                return moment, text, fmt
            rejected.append(f"attempt {attempt}: {problem}")
            log.warning("%s frame %d: reading rejected (%s)", self.camera.id, frame, problem)
        raise ClockReadRejected(
            f"{self.camera.id}: frame {frame}: every reading was rejected. " + " | ".join(rejected)
        )

    async def probe(self, frame: int) -> datetime:
        """Timestamp of one frame: from the saved probes, otherwise read from the picture."""
        state = self._load()
        for p in state.probes:
            if p.frame == frame:
                return datetime.fromisoformat(p.timestamp)
        if not 0 <= frame < state.frame_count:
            raise ValueError(f"{self.camera.id}: frame {frame} is outside 0..{state.frame_count - 1}")

        moment, text, fmt = await self._read(frame)
        state.time_format = fmt
        state.probes.append(Probe(frame=frame, timestamp=moment.isoformat(), text=text, verified=False))
        state.probes.sort(key=lambda p: p.frame)
        self._store.save(state)
        return moment

    async def _verify(self, frame: int) -> bool:
        """Confirm a probe with a second independent read. A disagreement drops the probe."""
        state = self._load()
        probe = next(p for p in state.probes if p.frame == frame)
        if probe.verified:
            return True
        # Re-read against the other probes only, not against the reading being checked
        state.probes.remove(probe)
        second: Optional[datetime] = None
        try:
            second = (await self._read(frame))[0]
        except ClockReadRejected:
            second = None
        finally:
            state.probes.append(probe)
            state.probes.sort(key=lambda p: p.frame)
        if second == datetime.fromisoformat(probe.timestamp):
            probe.verified = True
            self._store.save(state)
            return True
        log.warning(
            "%s frame %d: second read %s disagrees with first read %s; dropping the probe",
            self.camera.id, frame, second.isoformat() if second else "(rejected)", probe.timestamp,
        )
        state.probes.remove(probe)
        state.unreadable.append(frame)
        self._store.save(state)
        return False

    async def _confirmed(self, frame: int) -> datetime:
        """The frame's timestamp, confirmed by two agreeing reads."""
        for _ in range(settings.CLOCK_READ_ATTEMPTS):
            moment = await self.probe(frame)
            if await self._verify(frame):
                return moment
        raise ClockError(f"{self.camera.id}: frame {frame}: repeated reads never agreed")

    async def _probe_near(self, guess: int, lo: int, hi: int) -> None:
        """
        Probe `guess`; if that frame cannot be read reliably, record it as unreadable and try its
        neighbours (guess+1, guess-1, guess+2, ...), staying strictly between lo and hi.
        Any frame near the target is as good as another, so skipping an unreadable one invents nothing.
        """
        state = self._load()
        failed: List[int] = []
        for k in range(settings.CLOCK_NEIGHBOUR_TRIES + 1):
            for frame in ((guess,) if k == 0 else (guess + k, guess - k)):
                if not lo < frame < hi or frame in state.unreadable:
                    continue
                try:
                    await self.probe(frame)
                    return
                except ClockReadRejected as exc:
                    state.unreadable.append(frame)
                    self._store.save(state)
                    failed.append(frame)
                    log.warning("%s: frame %d marked unreadable, trying a neighbour (%s)", self.camera.id, frame, exc)
        raise ClockError(
            f"{self.camera.id}: no readable frame within {settings.CLOCK_NEIGHBOUR_TRIES} of frame {guess} "
            f"between frames {lo} and {hi}; unreadable: {failed}"
        )

    # ---- public API -------------------------------------------------------------------------

    async def span(self) -> Tuple[datetime, datetime]:
        """Confirmed timestamps of the first and last frames."""
        async with self._lock:
            last = self._load().frame_count - 1
            return await self._confirmed(0), await self._confirmed(last)

    async def locate(self, target: datetime, tolerance: timedelta) -> Located:
        """The frame whose burned-in time is within `tolerance` of `target`. Raises NoFootageError if none."""
        async with self._lock:
            state = self._load()
            first = await self._confirmed(0)
            last = await self._confirmed(state.frame_count - 1)
            if target < first - tolerance or target > last + tolerance:
                raise NoFootageError(
                    f"{self.camera.label}: {target.isoformat()} is outside its footage "
                    f"({first.isoformat()} to {last.isoformat()})"
                )

            for step in range(settings.LOCATE_MAX_STEPS):
                probes = [(p.frame, datetime.fromisoformat(p.timestamp)) for p in state.probes]
                best = min(probes, key=lambda p: abs(p[1] - target))
                if abs(best[1] - target) <= tolerance:
                    if await self._verify(best[0]):
                        return Located(self.camera.id, best[0], best[1])
                    continue  # the probe was dropped; search again

                lo = max((p for p in probes if p[1] < target), key=lambda p: p[0])
                hi = min((p for p in probes if p[1] > target), key=lambda p: p[0])
                if hi[0] - lo[0] <= 1:
                    raise NoFootageError(
                        f"{self.camera.label}: no frame within {tolerance} of {target.isoformat()}; "
                        f"the nearest frames are {lo[1].isoformat()} and {hi[1].isoformat()}"
                    )

                if step % 3 == 2:
                    guess = (lo[0] + hi[0]) // 2
                else:
                    fraction = (target - lo[1]) / (hi[1] - lo[1])
                    guess = lo[0] + round(fraction * (hi[0] - lo[0]))
                guess = min(max(guess, lo[0] + 1), hi[0] - 1)
                await self._probe_near(guess, lo[0], hi[0])

            raise ClockError(
                f"{self.camera.id}: did not converge on {target.isoformat()} within "
                f"{settings.LOCATE_MAX_STEPS} reads"
            )
