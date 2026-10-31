"""
Build the weekly timeline from real Google ADK vision measurements.

    python -m backend.build_timeline            # all milestones
    python -m backend.build_timeline --weeks 3  # first three only (trial run)

The timeline range, milestone dates and each camera's coverage are read from the footage's own
burned-in timestamps. For every milestone date and every camera, the frame nearest the reference
time is located, measured, and the readings are combined with equal weight. Each finished week is
saved before the next starts, so a rerun resumes where the last run stopped.

Model calls (timestamp reads included) are throttled to a minimum interval. Rate-limit
(429 / RESOURCE_EXHAUSTED) and transient 503 errors are retried with exponential backoff and
jitter, honoring any retryDelay the API reports. Every other error stops the run immediately. A
frame is never skipped and no value is ever filled in.
"""
import argparse
import asyncio
import logging
import os
import random
import re
import shutil
import time
from typing import Awaitable, Callable, Optional, TypeVar

from google.genai import errors as genai_errors

from backend.agents.adk_arbiter import AdkRunError, site_agents
from backend.config import settings
from backend.models.schemas import (
    EXCLUDED_NO_FOOTAGE, ExcludedCamera, FrameTimestamp, ManifestCamera,
    TimelineManifest, WeekRecord,
)
from backend.services.agent_service import agent_service
from backend.services.footage_service import FootageService
from backend.services.progress_service import CameraFrame, measure_cameras
from backend.services.timeline_service import TimelineService, timeline_service
from backend.services.video_clock import NoFootageError
from backend.services.video_service import video_service
from backend.services.week_store import TimelineCacheError, WeekStore

log = logging.getLogger("build_timeline")

T = TypeVar("T")

RETRYABLE_ADK_CODES = {"RESOURCE_EXHAUSTED", "UNAVAILABLE", "429", "503"}
RETRYABLE_HTTP_CODES = {429, 503}
_RETRY_DELAY = re.compile(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s")


class RateLimitExhausted(RuntimeError):
    """The model kept returning rate-limit/transient errors after every allowed retry."""


class Throttle:
    """Guarantees a minimum gap between the start of consecutive model calls."""

    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._last = float("-inf")
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            pause = self._last + self.min_interval - time.monotonic()
            if pause > 0:
                await asyncio.sleep(pause)
            self._last = time.monotonic()


def _classify(exc: Exception) -> tuple[bool, Optional[float]]:
    """(is_retryable, server-suggested delay in seconds)."""
    if isinstance(exc, AdkRunError):
        retryable = exc.error_code in RETRYABLE_ADK_CODES
    elif isinstance(exc, genai_errors.APIError):
        retryable = exc.code in RETRYABLE_HTTP_CODES
    else:
        retryable = False
    match = _RETRY_DELAY.search(str(exc))
    return retryable, float(match.group(1)) if match else None


async def call_with_retry(label: str, throttle: Throttle, make_call: Callable[[], Awaitable[T]]) -> T:
    for attempt in range(1, settings.BUILD_MAX_ATTEMPTS + 1):
        await throttle.wait()
        try:
            return await make_call()
        except (AdkRunError, genai_errors.APIError) as exc:
            retryable, hint = _classify(exc)
            if not retryable:
                raise
            if attempt == settings.BUILD_MAX_ATTEMPTS:
                raise RateLimitExhausted(
                    f"{label}: still rate limited after {attempt} attempts. Last error: {exc}"
                ) from exc
            backoff = min(
                settings.BUILD_BACKOFF_MAX_SECONDS,
                settings.BUILD_BACKOFF_BASE_SECONDS * 2 ** (attempt - 1),
            )
            wait = max(backoff, hint or 0.0) + random.uniform(0.0, 1.0)
            log.warning(
                "%s: attempt %d/%d rate limited (server hint %s); retrying in %.1fs",
                label, attempt, settings.BUILD_MAX_ATTEMPTS,
                f"{hint:.0f}s" if hint else "none", wait,
            )
            await asyncio.sleep(wait)
    raise AssertionError("unreachable")


async def build(
    max_weeks: Optional[int],
    on_week_done: Optional[Callable[[int, int, WeekRecord], None]] = None,
    service: TimelineService = timeline_service,
    on_start: Optional[Callable[[int], None]] = None,
) -> None:
    throttle = Throttle(settings.BUILD_MIN_CALL_INTERVAL_SECONDS)

    async def reader(jpeg: bytes, known_format: Optional[str]) -> FrameTimestamp:
        return await call_with_retry(
            "timestamp read", throttle, lambda: site_agents.read_timestamp(jpeg, known_format)
        )

    footage = FootageService(reader)

    spans = await footage.spans()
    dates = await footage.milestone_dates()
    start, end = await footage.timeline_range()
    manifest = TimelineManifest(
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        interval_days=settings.MILESTONE_INTERVAL_DAYS,
        total_weeks=len(dates),
        cameras=[
            ManifestCamera(
                id=cam.id, label=cam.label,
                first_timestamp=spans[cam.id][0].isoformat(), last_timestamp=spans[cam.id][1].isoformat(),
            )
            for cam in settings.CAMERAS
        ],
    )
    stored_manifest, stored_weeks = service.load_checked()
    if stored_manifest is None:
        service.save_manifest(manifest)
    elif stored_manifest != manifest:
        raise TimelineCacheError(
            f"The stored timeline was built from different footage or settings.\n"
            f"stored: {stored_manifest.model_dump_json()}\ncurrent: {manifest.model_dump_json()}\n"
            f"Delete {service.store.directory} to rebuild."
        )

    target = dates if max_weeks is None else dates[:max_weeks]
    stored_weeks = list(stored_weeks)
    done = {w.week for w in stored_weeks}
    if on_start is not None:
        on_start(len(target))
    log.info(
        "Footage %s to %s: %d milestones every %d days; building %d; %d already stored",
        start, end, len(dates), settings.MILESTONE_INTERVAL_DAYS, len(target), len(done & set(range(1, len(target) + 1))),
    )

    for week, day in enumerate(target, start=1):
        iso = day.isoformat()
        if week in done:
            log.info("week %d (%s): already built, skipping", week, iso)
            continue
        started = time.monotonic()

        located, missing = await footage.locate_all(day)
        if not located:
            raise NoFootageError(f"week {week} ({iso}): no camera has footage near the reference time: {missing}")

        frames = {}
        for cam in settings.CAMERAS:
            if cam.id not in located:
                continue
            found = located[cam.id]
            frame_path = await asyncio.to_thread(video_service.save_keyframe, cam, found.frame, found.timestamp)
            frames[cam.id] = CameraFrame(
                camera=cam, path=frame_path, timestamp=found.timestamp.isoformat(),
                url=f"/media/frames/{frame_path.name}",
            )

        async def run(label: str, make_call, week=week):
            return await call_with_retry(f"week {week} {label}", throttle, make_call)

        readings, revised = await measure_cameras(iso, day, frames, stored_weeks, run)

        absent = [ExcludedCamera(camera_id=cid, code=EXCLUDED_NO_FOOTAGE, detail=why) for cid, why in missing.items()]
        arbitration = await call_with_retry(
            f"week {week} {iso} arbiter", throttle, lambda: agent_service.adjudicate(iso, readings, absent, revised)
        )

        record = WeekRecord(week=week, date=iso, readings=readings, arbitration=arbitration)
        service.save_week(record)
        stored_weeks.append(record)
        log.info(
            "week %d (%s): saved in %.1fs | %s | mean %.1f%% (range %.1f-%.1f) | %s%s",
            week, iso, time.monotonic() - started,
            ", ".join(
                f"{r.camera_id}@{r.timestamp[5:16]}={r.measurement.clearance_percent:.1f}%"
                f"(anchor {r.baseline_anchor_percent:.0f}, share {r.measurement.share_of_remaining_cleared_percent:.0f}%)"
                f"{f' [revised from {r.original_measurement.clearance_percent:.1f}%]' if r.original_measurement else ''}"
                f"{' [DROP: ' + r.measurement.drop_explanation + ']' if r.measurement.progress_dropped else ''}"
                f"{'(obstructed)' if r.measurement.canopy_occlusion_observed else ''}"
                f"{'(site not in view)' if not r.measurement.site_in_view else ''}" for r in readings)
            + "".join(f", {cid}=no footage" for cid in missing),
            arbitration.clearance_percent, arbitration.clearance_min_pct, arbitration.clearance_max_pct,
            arbitration.verdict, " | discussed" if revised else "",
        )
        if on_week_done is not None:
            on_week_done(week, len(target), record)

    stored = len(service.load_checked()[1])
    log.info("Done. Store holds %d of %d weeks (%s)", stored, manifest.total_weeks, service.store.directory)


STAGING_DIR = settings.DATA_DIR / "timeline_rebuild"
BACKUP_DIR = settings.DATA_DIR / "timeline_backup"


async def rebuild(
    max_weeks: Optional[int] = None,
    on_start: Optional[Callable[[int], None]] = None,
    on_week_done: Optional[Callable[[int, int, WeekRecord], None]] = None,
) -> None:
    """
    Measure every week again from scratch and replace the stored timeline.

    The new weeks are written to a separate folder, so the dashboard keeps working while this runs
    and a failed run changes nothing. Only when every week is done is the new folder swapped in; the
    previous timeline is kept as `timeline_backup` (one generation) so it can be restored by hand.
    Uploaded baselines, saved frames and the video clock cache are not touched.
    """
    if STAGING_DIR.exists():
        shutil.rmtree(STAGING_DIR)
    staging = TimelineService(WeekStore(STAGING_DIR))
    await build(max_weeks, on_week_done, staging, on_start)

    live = timeline_service.store.directory
    if BACKUP_DIR.exists():
        shutil.rmtree(BACKUP_DIR)
    if live.exists():
        os.replace(live, BACKUP_DIR)
    os.replace(STAGING_DIR, live)
    log.info("Rebuild complete. New timeline is live; the previous one is in %s", BACKUP_DIR)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the weekly timeline with Google ADK vision.")
    parser.add_argument("--weeks", type=int, default=None, help="Only build the first N milestones (trial run)")
    parser.add_argument(
        "--fresh", action="store_true",
        help="Measure everything again into a new folder and swap it in when done (the old one is kept as timeline_backup)",
    )
    args = parser.parse_args()
    if args.weeks is not None and args.weeks < 1:
        parser.error("--weeks must be at least 1")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("google").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.fresh:
        asyncio.run(rebuild(args.weeks))
    else:
        asyncio.run(build(args.weeks))


if __name__ == "__main__":
    main()
