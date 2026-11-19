"""
Storage for the measured weekly records. One JSON file per week (week_01.json, week_02.json, ...)
plus manifest.json describing the timeline being built.

These classes are the only code that touches the records. The timeline and KPI logic calls only the
methods below. WeekStore keeps files; SupabaseWeekStore keeps the same records in Postgres, one
row per week. make_week_store() picks one from STORAGE_BACKEND.
"""
import datetime
import json
import os
from pathlib import Path
from typing import List, Optional

from backend.models.schemas import TimelineManifest, WeekRecord
from backend.services.cloud import supabase_client, use_cloud


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class TimelineCacheError(RuntimeError):
    """A stored record is unreadable or inconsistent."""


class WeekStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    @property
    def location(self) -> str:
        """Where the records live, for error messages."""
        return str(self.directory)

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


class SupabaseWeekStore:
    """Same methods as WeekStore, with records in the week_records and timeline_manifests tables."""

    def __init__(self, zone_id: str):
        self.zone_id = zone_id

    @property
    def location(self) -> str:
        return f"Supabase (zone '{self.zone_id}')"

    def load_manifest(self) -> Optional[TimelineManifest]:
        rows = supabase_client().table("timeline_manifests").select("manifest").eq("zone_id", self.zone_id).execute().data
        if not rows:
            return None
        try:
            return TimelineManifest.model_validate(rows[0]["manifest"])
        except ValueError as exc:
            raise TimelineCacheError(f"The stored manifest for '{self.zone_id}' is not valid ({exc}). Delete it and rebuild.") from exc

    def save_manifest(self, manifest: TimelineManifest) -> None:
        supabase_client().table("timeline_manifests").upsert(
            {"zone_id": self.zone_id, "manifest": json.loads(manifest.model_dump_json()), "updated_at": _now()}
        ).execute()

    def list_weeks(self) -> List[WeekRecord]:
        rows = supabase_client().table("week_records").select("week,record").eq("zone_id", self.zone_id).order("week").execute().data
        records: List[WeekRecord] = []
        for row in rows:
            try:
                record = WeekRecord.model_validate(row["record"])
            except ValueError as exc:
                raise TimelineCacheError(
                    f"Week {row['week']} of '{self.zone_id}' is not a valid week record ({exc}). Delete it and rebuild."
                ) from exc
            if record.week != row["week"]:
                raise TimelineCacheError(
                    f"Row for week {row['week']} of '{self.zone_id}' contains week {record.week}. Delete it and rebuild."
                )
            records.append(record)
        return records

    def save_week(self, record: WeekRecord) -> None:
        supabase_client().table("week_records").upsert(
            {"zone_id": self.zone_id, "week": record.week, "date": record.date,
             "record": json.loads(record.model_dump_json()), "updated_at": _now()}
        ).execute()


def make_week_store(zone_id: str, directory: Path):
    """The store for one site: Supabase in cloud mode, the local folder otherwise."""
    return SupabaseWeekStore(zone_id) if use_cloud() else WeekStore(directory)
