"""
Which earlier images a camera's current frame is compared with.

  baseline        the camera's first usable frame, or the image a person uploaded for it
  previous week   the latest usable frame at least one milestone interval before the date
  previous month  the latest usable frame at least MONTH_COMPARISON_DAYS before the date

"Usable" means the camera's reading counted toward that milestone (site in view, view not blocked).
Everything is recovered from the stored week records and the saved keyframe JPEGs.
"""
import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from backend.config import settings
from backend.models.schemas import CameraReading, WeekRecord
from backend.services import media_store
from backend.services.baseline_store import baseline_store


@dataclass(frozen=True)
class RefFrame:
    url: str
    path: Path
    timestamp: str
    date: str


@dataclass(frozen=True)
class References:
    baseline: Optional[RefFrame]
    week: Optional[RefFrame]
    month: Optional[RefFrame]
    anchor_percent: float
    baseline_is_uploaded: bool = False
    # This camera's most recent usable reading before the date, so a new estimate can stay consistent with it
    last_share: Optional[float] = None
    last_date: Optional[str] = None

    def labelled_images(self) -> List[Tuple[str, RefFrame]]:
        """Each distinct image once, with a label naming every role it plays, oldest role first."""
        roles = (("BASELINE", self.baseline), ("PREVIOUS MONTH", self.month), ("PREVIOUS WEEK", self.week))
        merged: List[Tuple[List[str], RefFrame]] = []
        for role, frame in roles:
            if frame is None:
                continue
            for names, existing in merged:
                if existing.path == frame.path:
                    names.append(role)
                    break
            else:
                merged.append(([role], frame))
        return [(" and ".join(names), frame) for names, frame in merged]


def _frame_path(url: str) -> Path:
    rel = url.removeprefix("/media/frames/").lstrip("/")
    path = settings.FRAMES_DIR / rel
    media_store.ensure_local(path)
    if not path.exists():
        raise FileNotFoundError(
            f"The saved frame {path} is missing. Frames are saved when a week is built; rebuild the timeline to recreate it."
        )
    return path


def _ref(reading: CameraReading, date: str) -> RefFrame:
    return RefFrame(url=reading.frame_url, path=_frame_path(reading.frame_url), timestamp=reading.timestamp, date=date)


def usable_readings(weeks: Sequence[WeekRecord], camera_id: str) -> List[Tuple[WeekRecord, CameraReading]]:
    """Readings of this camera that counted, oldest first."""
    found = []
    for rec in sorted(weeks, key=lambda w: w.date):
        if camera_id not in rec.arbitration.included_cameras:
            continue
        reading = next((r for r in rec.readings if r.camera_id == camera_id), None)
        if reading is not None:
            found.append((rec, reading))
    return found


def select_references(weeks: Sequence[WeekRecord], camera_id: str, day: datetime.date,
                      interval_days: Optional[int] = None) -> References:
    """References for the frame of `camera_id` on `day`, using only weeks dated before `day`."""
    interval_days = interval_days or settings.MILESTONE_INTERVAL_DAYS
    earlier = [(rec, r) for rec, r in usable_readings(weeks, camera_id) if datetime.date.fromisoformat(rec.date) < day]

    uploaded = baseline_store.get(camera_id)
    if uploaded is not None:
        path = baseline_store.path_of(uploaded)
        if not path.exists():
            raise FileNotFoundError(f"The uploaded baseline {path} is missing. Upload it again on the Baseline page.")
        baseline = RefFrame(url=uploaded.url, path=path, timestamp=f"uploaded {uploaded.uploaded_at}", date=uploaded.uploaded_at[:10])
        anchor, is_uploaded = uploaded.anchor_percent, True
    elif earlier:
        rec, reading = earlier[0]
        baseline = _ref(reading, rec.date)
        anchor, is_uploaded = reading.baseline_anchor_percent, False
    else:
        return References(baseline=None, week=None, month=None, anchor_percent=0.0)

    def latest_before(days: int) -> Optional[RefFrame]:
        limit = day - datetime.timedelta(days=days)
        candidates = [(rec, r) for rec, r in earlier if datetime.date.fromisoformat(rec.date) <= limit]
        return _ref(candidates[-1][1], candidates[-1][0].date) if candidates else None

    return References(
        baseline=baseline,
        week=latest_before(interval_days),
        month=latest_before(settings.MONTH_COMPARISON_DAYS),
        anchor_percent=anchor,
        baseline_is_uploaded=is_uploaded,
        last_share=earlier[-1][1].measurement.share_of_remaining_cleared_percent if earlier else None,
        last_date=earlier[-1][0].date if earlier else None,
    )
