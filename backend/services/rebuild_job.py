"""
Runs the timeline rebuild in the background so it can be started and watched from the frontend.

One rebuild at a time. The job runs on the server's event loop as a task; state is kept in memory,
so it resets if the server restarts. A rebuild is held in memory and written to Supabase only when
every week has succeeded, so a failed or interrupted rebuild leaves the stored timeline untouched.
"""
import asyncio
import datetime
import logging
from typing import Optional

from backend.build_timeline import rebuild
from backend.config import settings
from backend.models.schemas import RebuildStatus, RebuildWeek, WeekRecord

log = logging.getLogger(__name__)

RECENT_WEEKS = 8


class RebuildBusy(RuntimeError):
    """A rebuild is already running."""


class RebuildNotReady(RuntimeError):
    """Something a rebuild needs is missing (API key, video files)."""


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


class RebuildJob:
    def __init__(self):
        self._status = RebuildStatus(state="IDLE")
        self._task: Optional[asyncio.Task] = None

    def status(self) -> RebuildStatus:
        return self._status.model_copy(deep=True)

    def start(self, weeks: Optional[int] = None, zone: Optional[str] = None) -> RebuildStatus:
        if self._task is not None and not self._task.done():
            raise RebuildBusy("A rebuild is already running.")
        if not settings.GEMINI_API_KEY:
            raise RebuildNotReady("GEMINI_API_KEY is not set, so the cameras cannot be measured.")
        target_cams = settings.get_cameras(zone) if (zone and zone != "all") else settings.get_all_cameras()
        missing = [str(c.path) for c in target_cams if not c.path.exists()]
        if missing:
            raise RebuildNotReady(f"Source video not found: {', '.join(missing)}")
        if weeks is not None and weeks < 1:
            raise RebuildNotReady("weeks must be at least 1.")

        self._status = RebuildStatus(state="RUNNING", started_at=_now(), trial_weeks=weeks)
        self._task = asyncio.get_running_loop().create_task(self._run(weeks, zone))
        return self.status()

    def cancel(self) -> bool:
        if self._task is None or self._task.done():
            return False
        self._task.cancel()
        return True

    def _on_start(self, total: int) -> None:
        self._status.total_weeks = total

    def _on_week(self, done: int, total: int, record: WeekRecord) -> None:
        self._status.weeks_done = done
        self._status.total_weeks = total
        week = RebuildWeek(
            week=record.week, date=record.date, clearance_percent=record.arbitration.clearance_percent,
            verdict=record.arbitration.verdict, revised_after_discussion=record.arbitration.revised_after_discussion,
            drops=sum(1 for r in record.readings if r.measurement.progress_dropped),
        )
        self._status.recent = [week] + self._status.recent[: RECENT_WEEKS - 1]

    async def _run(self, weeks: Optional[int], zone: Optional[str] = None) -> None:
        try:
            await rebuild(weeks, site=zone, on_start=self._on_start, on_week_done=self._on_week)
            self._status.state = "SUCCEEDED"
        except asyncio.CancelledError:
            self._status.state = "CANCELLED"
            log.warning("Rebuild cancelled; the live timeline was not changed")
        except Exception as exc:  # shown to the user; the live timeline is untouched
            log.exception("Rebuild failed")
            self._status.state = "FAILED"
            self._status.error = f"{type(exc).__name__}: {exc}"
        finally:
            self._status.finished_at = _now()


rebuild_job = RebuildJob()
