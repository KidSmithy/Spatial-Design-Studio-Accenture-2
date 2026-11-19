"""
Storage for the measured weekly records, in Supabase Postgres: one row per week in week_records and
one row per site in timeline_manifests.

SupabaseWeekStore is the only code that touches the records. The timeline and KPI logic calls only
the methods below. StagedWeekStore holds a rebuild in memory and writes it only when every week has
succeeded.
"""
import datetime
import json
from typing import List, Optional

from backend.models.schemas import TimelineManifest, WeekRecord
from backend.services.cloud import supabase_client


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class TimelineCacheError(RuntimeError):
    """A stored record is unreadable or inconsistent."""


class SupabaseWeekStore:
    """Records in the week_records and timeline_manifests tables."""

    def __init__(self, zone_id: str):
        self.zone_id = zone_id

    @property
    def location(self) -> str:
        """Where the records live, for error messages."""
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
        """Every stored week, sorted by week number. Empty if nothing has been built yet."""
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

    def delete_weeks_except(self, keep: List[int]) -> None:
        """Delete this site's week rows whose week number is not in `keep`."""
        table = supabase_client().table("week_records")
        stored = [row["week"] for row in table.select("week").eq("zone_id", self.zone_id).execute().data]
        for week in stored:
            if week not in keep:
                table.delete().eq("zone_id", self.zone_id).eq("week", week).execute()


class StagedWeekStore:
    """
    A fresh rebuild held in memory. Reads see only what has been staged (so a rebuild never mixes in
    old weeks); nothing reaches Supabase until commit(). commit() writes every new week first, and
    only then deletes old rows that were not rewritten. If a week fails before commit(), the stored
    rows are untouched.
    """

    def __init__(self, store: SupabaseWeekStore):
        self._store = store
        self._manifest: Optional[TimelineManifest] = None
        self._weeks: dict = {}

    @property
    def location(self) -> str:
        return f"{self._store.location}, staged rebuild"

    def load_manifest(self) -> Optional[TimelineManifest]:
        return self._manifest

    def save_manifest(self, manifest: TimelineManifest) -> None:
        self._manifest = manifest

    def list_weeks(self) -> List[WeekRecord]:
        return [self._weeks[w] for w in sorted(self._weeks)]

    def save_week(self, record: WeekRecord) -> None:
        self._weeks[record.week] = record

    def commit(self) -> None:
        if self._manifest is not None:
            self._store.save_manifest(self._manifest)
        for record in self.list_weeks():
            self._store.save_week(record)
        self._store.delete_weeks_except(sorted(self._weeks))


def make_week_store(zone_id: str) -> SupabaseWeekStore:
    return SupabaseWeekStore(zone_id)
