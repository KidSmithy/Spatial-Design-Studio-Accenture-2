from __future__ import annotations

"""
Build weekly timelines for all 4 sites using deterministic 3D/Blender/DEM geometry
and lightweight direct `google-genai` scene descriptions (Zero ADK):
  - Zone 1 (`civil`): Groundworks — Dual-Camera Optical DEM volumetrics + video1/video2
  - Zone 2 (`spidle`): Demolition — Blender watertight STL meshes + spidle_hall.mp4
  - Zone 3 (`cambridge`): Demolition — Blender watertight STL meshes + cambridge_hall.mp4
  - Zone 4 (`huntington`): Groundworks — MoGe-2 Optical DEM + strata + huntington.mp4

Usage:
    python -m backend.build_timeline --site civil
    python -m backend.build_timeline --site spidle
    python -m backend.build_timeline --site cambridge
    python -m backend.build_timeline --site huntington
    python -m backend.build_timeline --site all
"""
import argparse
import asyncio
import logging
import random
import re
import time
from typing import Any, Awaitable, Callable, List, Optional, TypeVar

from google.genai import errors as genai_errors

from backend.config import ZoneConfig, settings
from backend.models.schemas import (
    CameraReading,
    EXCLUDED_NO_FOOTAGE,
    ExcludedCamera,
    FrameTimestamp,
    ManifestCamera,
    TimelineManifest,
    WeekRecord,
)
from backend.services import media_store
from backend.services.agent_service import agent_service
from backend.services.baseline_store import baseline_store
from backend.services.footage_service import FootageService
from backend.services.geometry_service import (
    compute_zone_geometry,
    deterministic_classification,
    is_demolition_zone,
)
from backend.services.llm_client import LlmCallError
from backend.services.progress_service import CameraFrame, is_usable, measure_cameras
from backend.services.reference_frames import select_references
from backend.services.timeline_service import TimelineService, timeline_service
from backend.services.video_clock import NoFootageError
from backend.services.video_service import video_service
from backend.services.vision_service import vision_service
from backend.services.week_store import StagedWeekStore
from backend.services.zone_service import zone_service

log = logging.getLogger("build_timeline")

ALL_SITES = ["civil", "spidle", "cambridge", "huntington"]

T = TypeVar("T")

RETRYABLE_CODES = {"RESOURCE_EXHAUSTED", "UNAVAILABLE", "429", "503"}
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
    if isinstance(exc, LlmCallError):
        retryable = exc.error_code in RETRYABLE_CODES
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
        except (LlmCallError, genai_errors.APIError) as exc:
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


# ---------------- Zone 1: Dual-Camera Civil Groundworks Builder ---------------- #

async def build_civil(
    max_weeks: Optional[int] = None,
    on_week_done: Optional[Callable[[int, int, WeekRecord], None]] = None,
    service: TimelineService = timeline_service,
    on_start: Optional[Callable[[int], None]] = None,
    fresh: bool = False,
) -> None:
    staged = StagedWeekStore(service.store) if fresh else None
    if staged is not None:
        service = TimelineService(staged)
    throttle = Throttle(settings.BUILD_MIN_CALL_INTERVAL_SECONDS)

    async def reader(jpeg: bytes, known_format: Optional[str]) -> FrameTimestamp:
        return await call_with_retry(
            "timestamp read", throttle, lambda: vision_service.read_timestamp(jpeg, known_format)
        )

    footage = FootageService(reader)
    spans = await footage.spans()
    dates = await footage.milestone_dates()
    start, end = await footage.timeline_range()
    classification = deterministic_classification("civil")
    site_work_type = classification.work_type

    manifest = TimelineManifest(
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        interval_days=settings.MILESTONE_INTERVAL_DAYS,
        total_weeks=len(dates),
        cameras=[
            ManifestCamera(
                id=cam.id,
                label=cam.label,
                first_timestamp=spans[cam.id][0].isoformat(),
                last_timestamp=spans[cam.id][1].isoformat(),
            )
            for cam in settings.CAMERAS
        ],
        site_classification=classification,
    )
    stored_manifest, stored_weeks = service.load_checked()
    if stored_manifest is None or stored_manifest != manifest:
        service.save_manifest(manifest)

    target = dates if max_weeks is None else dates[:max_weeks]
    geometry_by_week = compute_zone_geometry("civil", dates)

    stored_weeks = list(stored_weeks)
    done = {w.week for w in stored_weeks}
    if on_start is not None:
        on_start(len(target))
    log.info(
        "Civil footage %s to %s: %d milestones; building %d; %d already stored",
        start, end, len(dates), len(target), len(done & set(range(1, len(target) + 1))),
    )

    for week, day in enumerate(target, start=1):
        iso = day.isoformat()
        if week in done:
            log.info("Civil week %d (%s): already built, skipping", week, iso)
            continue
        started = time.monotonic()

        located, missing = await footage.locate_all(day)
        if not located:
            raise NoFootageError(f"Civil week {week} ({iso}): no camera has footage near the reference time: {missing}")

        frames = {}
        for cam in settings.CAMERAS:
            if cam.id not in located:
                continue
            found = located[cam.id]
            frame_path = await asyncio.to_thread(video_service.save_keyframe, cam, found.frame, found.timestamp)
            await asyncio.to_thread(media_store.ensure_local, frame_path)
            frames[cam.id] = CameraFrame(
                camera=cam,
                path=frame_path,
                timestamp=found.timestamp.isoformat(),
                url=f"/media/frames/{frame_path.name}",
            )

        async def run(label: str, make_call, week=week):
            return await call_with_retry(f"civil week {week} {label}", throttle, make_call)

        geo = geometry_by_week[week]
        prev_geo = geometry_by_week.get(week - 1) if week > 1 else None
        readings, revised = await measure_cameras(
            iso, day, frames, stored_weeks, run, site_work_type, geometry=geo, prev_geometry=prev_geo
        )
        absent = [ExcludedCamera(camera_id=cid, code=EXCLUDED_NO_FOOTAGE, detail=why) for cid, why in missing.items()]
        arbitration = await agent_service.adjudicate(
            iso, readings, absent, revised, site_work_type, geometry=geo
        )

        record = WeekRecord(week=week, date=iso, readings=readings, arbitration=arbitration, geometry=geo)
        service.save_week(record)
        stored_weeks.append(record)
        log.info(
            "Civil week %d (%s): saved in %.1fs | DEM %.1f%% (pit %.1f%%) | %s",
            week, iso, time.monotonic() - started,
            geo.progress_percent, geo.secondary_percent, arbitration.verdict,
        )
        if on_week_done is not None:
            on_week_done(week, len(target), record)

    if staged is not None:
        staged.commit()
        log.info("Fresh civil rebuild committed to %s.", staged.location)


# ---------------- Zones 2, 3, 4: Single-Camera Zone Builder ---------------- #

async def build_zone(
    zone: ZoneConfig,
    max_weeks: Optional[int] = None,
    fresh: bool = False,
    on_start: Optional[Any] = None,
    on_week_done: Optional[Any] = None,
) -> None:
    live_store = zone_service.get_store(zone.id)
    store = StagedWeekStore(live_store) if fresh else live_store
    throttle = Throttle(settings.BUILD_MIN_CALL_INTERVAL_SECONDS)

    all_dates = zone_service.get_milestone_dates(zone)
    dates = all_dates[:max_weeks] if max_weeks else all_dates
    target_weeks = len(dates)
    log.info("Building timeline for %s (%s): %d milestones from %s to %s", zone.name, zone.id, target_weeks, dates[0], dates[-1])
    if on_start is not None:
        on_start(target_weeks)

    cam_id = f"{zone.id}_cam"
    cam_label = f"{zone.name} Camera"
    up = baseline_store.get(cam_id)
    baseline_anchor = up.anchor_percent if up is not None else 0.0

    classification = deterministic_classification(zone.id)
    site_work_type = classification.work_type
    geometry_by_week = compute_zone_geometry(zone.id, all_dates)
    describer = (
        vision_service.describe_demolition_frame
        if is_demolition_zone(zone.id)
        else vision_service.describe_groundworks_frame
    )

    keyframes = {}
    for d in dates:
        if d not in keyframes:
            keyframes[d] = await asyncio.to_thread(zone_service.extract_keyframe, zone, d)
            await asyncio.to_thread(media_store.ensure_local, keyframes[d])

    store.save_manifest(TimelineManifest(
        start_date=zone.start_date,
        end_date=zone.end_date,
        interval_days=zone.milestone_interval_days,
        total_weeks=target_weeks,
        cameras=[ManifestCamera(
            id=cam_id,
            label=cam_label,
            first_timestamp=f"{zone.start_date}T12:00:00",
            last_timestamp=f"{zone.end_date}T12:00:00",
        )],
        site_classification=classification,
    ))

    stored_weeks = list(store.list_weeks())
    done = {w.week for w in stored_weeks}
    for idx, day in enumerate(dates):
        week_num = idx + 1
        day_str = day.isoformat()
        if week_num in done:
            log.info("Week %d (%s) already exists in store, skipping.", week_num, day_str)
            continue
        t0 = time.monotonic()
        kf_path = keyframes[day]
        frame_url = f"/media/frames/{zone.id}/{kf_path.name}"
        timestamp = f"{day_str}T12:00:00"
        refs = select_references(stored_weeks, cam_id, day, zone.milestone_interval_days)
        has_baseline = refs.baseline is not None
        anchor = refs.anchor_percent if has_baseline else baseline_anchor

        geo = geometry_by_week[week_num]
        prev_geo = geometry_by_week.get(week_num - 1) if week_num > 1 else None

        measurement = await call_with_retry(
            f"{zone.id} week {week_num} describe",
            throttle,
            lambda kf_path=kf_path, timestamp=timestamp, refs=refs, has_baseline=has_baseline, geo=geo, prev_geo=prev_geo: describer(
                kf_path,
                cam_label,
                timestamp,
                geo=geo,
                prev_geo=prev_geo,
                refs=refs if has_baseline else None,
            ),
        )

        becomes_baseline = not has_baseline and is_usable(measurement)
        reading = CameraReading(
            camera_id=cam_id,
            camera_label=cam_label,
            timestamp=timestamp,
            frame_url=frame_url,
            baseline_frame_url=refs.baseline.url if has_baseline else (frame_url if becomes_baseline else None),
            baseline_anchor_percent=anchor if (has_baseline or becomes_baseline) else 0.0,
            measurement=measurement,
            original_measurement=None,
        )
        arbitration = await agent_service.adjudicate(
            day_str, [reading], [], False, site_work_type, geometry=geo
        )
        record = WeekRecord(week=week_num, date=day_str, readings=[reading], arbitration=arbitration, geometry=geo)
        store.save_week(record)
        stored_weeks.append(record)
        log.info(
            "Week %d/%d (%s): saved in %.1fs | %s %.1f%% (%s) | %s",
            week_num, target_weeks, day_str, time.monotonic() - t0,
            site_work_type, geo.progress_percent, geo.source, measurement.evidence[:90],
        )
        if on_week_done is not None:
            on_week_done(week_num, target_weeks, record)

    if fresh:
        store.commit()
        log.info("Fresh rebuild of %s committed to %s.", zone.id, live_store.location)
    log.info("Completed build for %s (%s). Total weeks: %d", zone.name, zone.id, target_weeks)


async def build_all(
    sites: List[str],
    max_weeks: Optional[int] = None,
    fresh: bool = False,
    on_start: Optional[Any] = None,
    on_week_done: Optional[Any] = None,
) -> None:
    for site in sites:
        if site == "civil":
            log.info("--- Building Civil Clearance & Earthworks (Dual-Camera Optical DEM) ---")
            await build_civil(max_weeks=max_weeks, on_start=on_start, on_week_done=on_week_done, fresh=fresh)
        else:
            zone = settings.get_zone(site)
            log.info("--- Building %s ---", zone.name)
            await build_zone(zone, max_weeks=max_weeks, fresh=fresh, on_start=on_start, on_week_done=on_week_done)


async def rebuild(
    max_weeks: Optional[int] = None,
    site: Optional[str] = None,
    on_start: Optional[Any] = None,
    on_week_done: Optional[Any] = None,
) -> None:
    """Rebuild all site timelines or a specific site."""
    selected_sites = ALL_SITES if (not site or site == "all") else [site]
    await build_all(selected_sites, max_weeks=max_weeks, fresh=True, on_start=on_start, on_week_done=on_week_done)


def main():
    parser = argparse.ArgumentParser(description="Build weekly timelines across all projects.")
    parser.add_argument("--site", "--zone", dest="site", type=str, choices=ALL_SITES + ["all"], default="all", help="Which site to build")
    parser.add_argument("--weeks", type=int, default=None, help="Maximum number of weeks to build")
    parser.add_argument("--fresh", action="store_true", help="Rebuild from scratch")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("google").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    selected_sites = ALL_SITES if args.site == "all" else [args.site]
    asyncio.run(build_all(selected_sites, max_weeks=args.weeks, fresh=args.fresh))


if __name__ == "__main__":
    main()
