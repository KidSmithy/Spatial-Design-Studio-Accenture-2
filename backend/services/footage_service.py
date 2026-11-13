"""
Footage across all configured cameras: the timeline range, milestone dates, and which cameras have
a frame near a given moment. Everything is read from the footage's own burned-in timestamps.
"""
import asyncio
import datetime
from datetime import timedelta
from typing import Dict, List, Tuple

from backend.agents.adk_arbiter import site_agents
from backend.config import settings
from backend.services.calendar_service import calendar_service
from backend.services.video_clock import Located, NoFootageError, Reader, VideoClock, make_clock_store


class FootageService:
    def __init__(self, reader: Reader):
        store = make_clock_store(settings.CLOCKS_DIR)
        self.clocks: Dict[str, VideoClock] = {c.id: VideoClock(c, store, reader) for c in settings.CAMERAS}

    async def spans(self) -> Dict[str, Tuple[datetime.datetime, datetime.datetime]]:
        results = await asyncio.gather(*(clock.span() for clock in self.clocks.values()))
        return dict(zip(self.clocks.keys(), results))

    async def timeline_range(self) -> Tuple[datetime.date, datetime.date]:
        """First and last calendar date covered by any camera."""
        spans = await self.spans()
        return (
            min(first for first, _ in spans.values()).date(),
            max(last for _, last in spans.values()).date(),
        )

    async def milestone_dates(self) -> List[datetime.date]:
        start, end = await self.timeline_range()
        step = timedelta(days=settings.MILESTONE_INTERVAL_DAYS)
        dates, day = [], start
        while day <= end:
            dates.append(day)
            day += step
        return dates

    async def locate_all(self, day: datetime.date) -> Tuple[Dict[str, Located], Dict[str, str]]:
        """
        For each camera, the frame nearest the reference time on `day`.
        Returns (located, missing); `missing` maps camera id to why it has no frame there.
        """
        target = calendar_service.reference_datetime(day)
        tolerance = timedelta(minutes=settings.LOCATE_TOLERANCE_MINUTES)

        async def one(camera_id: str):
            try:
                return camera_id, await self.clocks[camera_id].locate(target, tolerance), None
            except NoFootageError as exc:
                return camera_id, None, str(exc)

        located: Dict[str, Located] = {}
        missing: Dict[str, str] = {}
        for camera_id, found, reason in await asyncio.gather(*(one(cid) for cid in self.clocks)):
            if found is not None:
                located[camera_id] = found
            else:
                missing[camera_id] = reason
        return located, missing


# For API requests: a failed model call raises immediately, with no retry.
footage_service = FootageService(site_agents.read_timestamp)
