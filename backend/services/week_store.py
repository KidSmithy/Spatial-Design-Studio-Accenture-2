"""
Storage for the measured weekly records. One JSON file per week (week_01.json, week_02.json, ...)
plus manifest.json describing the timeline being built.

This class is the only code that touches the files. The timeline and KPI logic calls only the
methods below, so moving to a database means reimplementing this class.
"""
import os
from pathlib import Path
from typing import List, Optional

from backend.models.schemas import TimelineManifest, WeekRecord


class TimelineCacheError(RuntimeError):
    """A stored record is unreadable or inconsistent."""


class WeekStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def _path(self, week: int) -> Path:
        return self.directory / f"week_{week:02d}.json"

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def load_manifest(self) -> Optional[TimelineManifest]:
        path = self.directory / "manifest.json"
        if not path.exists():
            return None
        try:
            return TimelineManifest.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise TimelineCacheError(f"{path} is not a valid manifest ({exc}). Delete it and rebuild.") from exc

    def save_manifest(self, manifest: TimelineManifest) -> None:
        self._atomic_write(self.directory / "manifest.json", manifest.model_dump_json(indent=2))

    def list_weeks(self) -> List[WeekRecord]:
        """Every stored week, sorted by week number. Empty if nothing has been built yet."""
        if not self.directory.exists():
            return []
        records: List[WeekRecord] = []
        for path in sorted(self.directory.glob("week_*.json")):
            try:
                record = WeekRecord.model_validate_json(path.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise TimelineCacheError(
                    f"{path} is not a valid week record ({exc}). Delete it and rebuild."
                ) from exc
            if path.name != self._path(record.week).name:
                raise TimelineCacheError(
                    f"{path.name} contains week {record.week}; file name and content disagree. Delete it and rebuild."
                )
            records.append(record)
        return sorted(records, key=lambda r: r.week)

    def save_week(self, record: WeekRecord) -> None:
        """Write one week atomically (temp file, then rename), replacing any earlier version."""
        self._atomic_write(self._path(record.week), record.model_dump_json(indent=2))
