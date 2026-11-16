from __future__ import annotations

"""
Build weekly timelines for all sites using Google ADK & Gemini multimodal vision:
- Site 1: Civil Site Clearance & Earthworks (Dual-Camera: video1.mp4 & video2.mp4)
- Site 2: Spidle Hall Demolition (Single-Camera: spidle_hall.mp4)
- Site 3: Cambridge Hall Demolition (Single-Camera: cambridge_hall.mp4)

Usage:
    python -m backend.build_timeline --site civil
    python -m backend.build_timeline --site spidle
    python -m backend.build_timeline --site cambridge
    python -m backend.build_timeline --site all          # default: builds all configured sites
"""
import argparse
import asyncio
import datetime
import json
import logging
import os
import random
import re
import shutil
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, List, Optional, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from backend.agents.adk_arbiter import AdkRunError, site_agents
from backend.config import ZoneConfig, settings
from backend.models.schemas import (
    Arbitration, CameraReading, EXCLUDED_NO_FOOTAGE, ExcludedCamera,
    FrameMeasurement, FrameTimestamp, ManifestCamera, MilestoneCamera,
    MilestoneItem, ProgressRead, TimelineManifest, VERDICT_SINGLE_SOURCE,
    WeekRecord,
)
from backend.services.agent_service import agent_service
from backend.services import media_store
from backend.services.baseline_store import baseline_store
from backend.services.footage_service import FootageService
from backend.services.progress_service import CameraFrame, measure_cameras
from backend.services.timeline_service import TimelineService, timeline_service
from backend.services.video_clock import NoFootageError
from backend.services.video_service import video_service
from backend.services.week_store import StagedWeekStore, TimelineCacheError
from backend.services.zone_service import zone_service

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


# ---------------- Dual-Camera Civil Site Builder ---------------- #

async def build_civil(
    max_weeks: Optional[int] = None,
    on_week_done: Optional[Callable[[int, int, WeekRecord], None]] = None,
    service: TimelineService = timeline_service,
    on_start: Optional[Callable[[int], None]] = None,
    fresh: bool = False,
) -> None:
    # A fresh rebuild is held in memory and written only when every week has succeeded.
    staged = StagedWeekStore(service.store) if fresh else None
    if staged is not None:
        service = TimelineService(staged)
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
        log.warning("Stored civil manifest differs from current settings; updating.")
        service.save_manifest(manifest)

    target = dates if max_weeks is None else dates[:max_weeks]
    stored_weeks = list(stored_weeks)
    done = {w.week for w in stored_weeks}
    if on_start is not None:
        on_start(len(target))
    log.info(
        "Civil footage %s to %s: %d milestones every %d days; building %d; %d already stored",
        start, end, len(dates), settings.MILESTONE_INTERVAL_DAYS, len(target), len(done & set(range(1, len(target) + 1))),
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
                camera=cam, path=frame_path, timestamp=found.timestamp.isoformat(),
                url=f"/media/frames/{frame_path.name}",
            )

        async def run(label: str, make_call, week=week):
            return await call_with_retry(f"civil week {week} {label}", throttle, make_call)

        readings, revised = await measure_cameras(iso, day, frames, stored_weeks, run)
        absent = [ExcludedCamera(camera_id=cid, code=EXCLUDED_NO_FOOTAGE, detail=why) for cid, why in missing.items()]
        arbitration = await call_with_retry(
            f"civil week {week} {iso} arbiter", throttle, lambda: agent_service.adjudicate(iso, readings, absent, revised)
        )

        record = WeekRecord(week=week, date=iso, readings=readings, arbitration=arbitration)
        service.save_week(record)
        stored_weeks.append(record)
        log.info(
            "Civil week %d (%s): saved in %.1fs | mean %.1f%% (range %.1f-%.1f) | %s",
            week, iso, time.monotonic() - started,
            arbitration.clearance_percent, arbitration.clearance_min_pct, arbitration.clearance_max_pct,
            arbitration.verdict,
        )
        if on_week_done is not None:
            on_week_done(week, len(target), record)

    if staged is not None:
        staged.commit()
        log.info("Fresh civil rebuild committed to %s.", staged.location)


# ---------------- Single-Camera Demolition Builder ---------------- #

PROMPT_DEMOLITION_MEASURE = """You are a structural demolition engineer quantifying demolition progress for {zone_name}.
You are given two images:
1. BASELINE image (taken on {baseline_date}): initial view of the building and site.
2. CURRENT frame (taken on {current_date}).

Estimate:
- share_of_remaining_cleared_percent: what percentage of the original building footprint has been demolished/leveled?
  (0 = building intact as seen in baseline, 50 = half demolished/roof & upper floors down, 100 = completely leveled/ground bare or graded).
  Note: This must be cumulative and monotonically non-decreasing over time.
- surface_scraped_percent: percentage of the ground area stripped to bare earth/rubble cleared.
- site_in_view: true if the building/site is visible.
- canopy_occlusion_observed: true if heavy foreground obstruction blocks >25% of the view.
- boxed_trees_visible: count of protected trees visible (0 if none).
- change_since_previous_week: 1-2 sentences summarizing structural teardown since last checkpoint.
- change_since_previous_month: 1-2 sentences summarizing structural teardown since last month.
- progress_dropped: false (unless visible work was undone or view shifted).
- drop_explanation: empty string unless progress_dropped is true.
- evidence: 2-3 sentences naming the exact visual evidence (which walls/roof sections collapsed, where excavators are working, rubble piles removed).

Return a valid JSON object matching the requested schema."""


async def build_zone(
    zone: ZoneConfig,
    max_weeks: Optional[int] = None,
    fresh: bool = False,
    on_start: Optional[Any] = None,
    on_week_done: Optional[Any] = None,
) -> None:
    store = zone_service.get_store(zone.id)
    manifest = store.load_manifest()
    # A fresh rebuild is held in memory and written only when every week has succeeded.
    live_store = store
    if fresh:
        store = StagedWeekStore(live_store)
    existing_weeks = {w.week: w for w in store.list_weeks()}

    dates = zone_service.get_milestone_dates(zone)
    if max_weeks:
        dates = dates[:max_weeks]

    target_weeks = len(dates)
    log.info(f"Building timeline for {zone.name} ({zone.id}): {target_weeks} milestones from {dates[0]} to {dates[-1]}")
    if on_start is not None:
        on_start(target_weeks)

    keyframes: List[Path] = []
    for d in dates:
        kf = zone_service.extract_keyframe(zone, d)
        keyframes.append(kf)

    cam_id = f"{zone.id}_cam"
    up = baseline_store.get(cam_id)
    if up is not None:
        baseline_kf = baseline_store.path_of(up)
        baseline_frame_url = up.url
        baseline_anchor = up.anchor_percent
        baseline_date = up.uploaded_at[:10]
    else:
        baseline_kf = keyframes[0]
        baseline_frame_url = f"/media/frames/{zone.id}/{keyframes[0].name}"
        baseline_anchor = 0.0
        baseline_date = dates[0].isoformat()

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    manifest_data = TimelineManifest(
        start_date=zone.start_date,
        end_date=zone.end_date,
        interval_days=zone.milestone_interval_days,
        total_weeks=target_weeks,
        cameras=[
            ManifestCamera(
                id=cam_id,
                label=f"{zone.name} Camera",
                first_timestamp=f"{zone.start_date}T12:00:00",
                last_timestamp=f"{zone.end_date}T12:00:00",
            )
        ],
    )
    store.save_manifest(manifest_data)

    last_clearance = baseline_anchor
    for idx, day in enumerate(dates):
        week_num = idx + 1
        if week_num in existing_weeks:
            log.info(f"Week {week_num} ({day}) already exists in store, skipping.")
            last_clearance = existing_weeks[week_num].arbitration.clearance_percent
            continue

        kf_path = keyframes[idx]
        day_str = day.isoformat()
        t0 = time.monotonic()

        if idx == 0:
            read = ProgressRead(
                site_in_view=True,
                share_of_remaining_cleared_percent=baseline_anchor,
                surface_scraped_percent=0.0,
                boxed_trees_visible=0,
                canopy_occlusion_observed=False,
                change_since_previous_week="Baseline milestone - pre-demolition site state.",
                change_since_previous_month="Baseline milestone - pre-demolition site state.",
                progress_dropped=False,
                drop_explanation="",
                evidence=f"Baseline view of {zone.name} prior to major teardown.",
            )
            clearance_pct = baseline_anchor
        else:
            prompt = PROMPT_DEMOLITION_MEASURE.format(
                zone_name=zone.name,
                baseline_date=baseline_date,
                current_date=day_str,
            )
            prompt += f"\nPrevious week clearance was {last_clearance}%. Current clearance should be >= {last_clearance}%."

            media_store.ensure_local(baseline_kf)
            media_store.ensure_local(kf_path)
            baseline_img = types.Part.from_bytes(data=baseline_kf.read_bytes(), mime_type="image/jpeg")
            current_img = types.Part.from_bytes(data=kf_path.read_bytes(), mime_type="image/jpeg")

            response = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=[
                    types.Part.from_text(text="BASELINE Image:"), baseline_img,
                    types.Part.from_text(text="CURRENT Image:"), current_img,
                    types.Part.from_text(text=prompt),
                ],
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
            )
            data = json.loads(response.text)
            read = ProgressRead(**data)
            clearance_pct = max(last_clearance, round(read.share_of_remaining_cleared_percent, 1))

        last_clearance = clearance_pct
        measurement = FrameMeasurement(
            **read.model_dump(exclude={"share_of_remaining_cleared_percent"}),
            share_of_remaining_cleared_percent=clearance_pct,
            clearance_percent=clearance_pct,
        )

        reading = CameraReading(
            camera_id=cam_id,
            camera_label=f"{zone.name} Camera",
            timestamp=f"{day_str}T12:00:00",
            frame_url=f"/media/frames/{zone.id}/{kf_path.name}",
            baseline_frame_url=baseline_frame_url,
            baseline_anchor_percent=baseline_anchor,
            measurement=measurement,
            original_measurement=None,
        )

        arbitration = Arbitration(
            verdict=VERDICT_SINGLE_SOURCE,
            revised_after_discussion=False,
            included_cameras=[cam_id],
            excluded_cameras=[],
            clearance_percent=clearance_pct,
            clearance_min_pct=clearance_pct,
            clearance_max_pct=clearance_pct,
            spread_pct=0.0,
            reasoning=f"Single elevated camera monitoring {zone.name}. Demolition progress measured at {clearance_pct}%. {measurement.evidence}",
        )

        record = WeekRecord(week=week_num, date=day_str, readings=[reading], arbitration=arbitration)
        store.save_week(record)
        elapsed = time.monotonic() - t0
        log.info(f"Week {week_num}/{target_weeks} ({day_str}): saved in {elapsed:.1f}s | Demolition {clearance_pct}% | {measurement.evidence[:90]}...")
        if on_week_done is not None:
            on_week_done(week_num, target_weeks, record)
        await asyncio.sleep(2.0)

    if fresh:
        store.commit()
        log.info(f"Fresh rebuild of {zone.id} committed to {live_store.location}.")
    log.info(f"Completed build for {zone.name} ({zone.id}). Total weeks: {target_weeks}")


async def build_all(
    sites: List[str],
    max_weeks: Optional[int] = None,
    fresh: bool = False,
    on_start: Optional[Any] = None,
    on_week_done: Optional[Any] = None,
) -> None:
    for site in sites:
        if site == "civil":
            log.info("--- Building Civil Clearance & Earthworks (Dual-Camera) ---")
            await build_civil(max_weeks=max_weeks, on_start=on_start, on_week_done=on_week_done, fresh=fresh)
        else:
            zone = settings.get_zone(site)
            log.info(f"--- Building {zone.name} ---")
            await build_zone(zone, max_weeks=max_weeks, fresh=fresh, on_start=on_start, on_week_done=on_week_done)


async def rebuild(
    max_weeks: Optional[int] = None,
    site: Optional[str] = None,
    on_start: Optional[Any] = None,
    on_week_done: Optional[Any] = None,
) -> None:
    """Rebuild all site timelines or a specific site."""
    selected_sites = ["civil", "spidle", "cambridge"] if (not site or site == "all") else [site]
    await build_all(selected_sites, max_weeks=max_weeks, fresh=True, on_start=on_start, on_week_done=on_week_done)


def main():
    parser = argparse.ArgumentParser(description="Build weekly timelines across all projects.")
    parser.add_argument("--site", "--zone", dest="site", type=str, choices=["civil", "spidle", "cambridge", "all"], default="all", help="Which site to build")
    parser.add_argument("--weeks", type=int, default=None, help="Maximum number of weeks to build")
    parser.add_argument("--fresh", action="store_true", help="Rebuild from scratch")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("google").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    selected_sites = ["civil", "spidle", "cambridge"] if args.site == "all" else [args.site]
    asyncio.run(build_all(selected_sites, max_weeks=args.weeks, fresh=args.fresh))


if __name__ == "__main__":
    main()
