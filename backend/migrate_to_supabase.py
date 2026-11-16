"""
One-time copy of the OLD local records and media (the files in backend/data/ and backend/media/ that
are still in the repository) into Supabase (Postgres) and Google Cloud Storage. The app itself no
longer reads or writes those folders; this script is the only code that still does, and it is to be
removed after the migration has been run once.

    python -m backend.migrate_to_supabase            # DRY RUN: reads local files only, sends nothing
    python -m backend.migrate_to_supabase --apply    # sends everything

Safe to run again: records are upserted by key and a media file already in the bucket with the same
size is skipped. Local files are never changed or deleted. The source videos (*.mp4 in the project
root) are not part of this; only backend/data/ and backend/media/ are.

Everything is read and checked first. If any local record is unreadable, nothing is sent.
"""
import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from backend.config import settings
from backend.models.schemas import ExecutiveBriefing, InsightsNarrative
from backend.services.baseline_store import UploadedBaseline
from backend.services.cloud import gcs_bucket, supabase_client
from backend.models.schemas import TimelineManifest, WeekRecord
from backend.services.video_clock import ClockState

import mimetypes

# The old local folders (read only). They are not app settings any more.
LEGACY_DATA = settings.BACKEND_DIR / "data"
LEGACY_MEDIA = settings.BACKEND_DIR / "media"

SKIP_PREFIXES = ("temp_", "tmp_", ".")
SKIP_SUFFIXES = (".part", ".tmp")


def key_of(path: Path) -> str:
    """Bucket path of a file under the old backend/media/ folder, e.g. 'frames/cam1_20251008_114931.jpg'."""
    return Path(path).resolve().relative_to(LEGACY_MEDIA.resolve()).as_posix()


def _timeline_dir(zone_id: str) -> Path:
    return LEGACY_DATA / ("timeline" if zone_id == "civil" else f"timeline_{zone_id}")


def _read_weeks(directory: Path) -> Tuple[Any, List[WeekRecord]]:
    """Old local files: manifest.json and week_NN.json. Raises ValueError on an unreadable or inconsistent file."""
    manifest_path = directory / "manifest.json"
    manifest = TimelineManifest.model_validate_json(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else None
    weeks: List[WeekRecord] = []
    for path in sorted(directory.glob("week_*.json")) if directory.exists() else []:
        record = WeekRecord.model_validate_json(path.read_text(encoding="utf-8"))
        if path.name != f"week_{record.week:02d}.json":
            raise ValueError(f"{path.name} contains week {record.week}; file name and content disagree")
        weeks.append(record)
    return manifest, sorted(weeks, key=lambda r: r.week)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _as_json(model) -> Dict[str, Any]:
    return json.loads(model.model_dump_json())


def collect_records() -> Tuple[Dict[str, List[dict]], List[str]]:
    """Every local record as table rows, plus a list of problems found."""
    rows: Dict[str, List[dict]] = {
        "timeline_manifests": [], "week_records": [], "clock_states": [],
        "uploaded_baselines": [], "insight_narratives": [],
    }
    problems: List[str] = []

    for zone_id in settings.ZONES:
        try:
            manifest, weeks = _read_weeks(_timeline_dir(zone_id))
        except Exception as exc:  # unreadable or inconsistent local records
            problems.append(f"{zone_id}: {exc}")
            continue
        if manifest is not None:
            rows["timeline_manifests"].append(
                {"zone_id": zone_id, "manifest": _as_json(manifest), "updated_at": _now()}
            )
        for record in weeks:
            rows["week_records"].append({
                "zone_id": zone_id, "week": record.week, "date": record.date,
                "record": _as_json(record), "updated_at": _now(),
            })

    for camera in settings.CAMERAS:
        clock_path = LEGACY_DATA / "clocks" / f"{camera.id}.json"
        try:
            state = ClockState.model_validate_json(clock_path.read_text(encoding="utf-8")) if clock_path.exists() else None
        except Exception as exc:
            problems.append(f"clock {camera.id}: {exc}")
            continue
        if state is not None:
            rows["clock_states"].append({"camera_id": camera.id, "state": _as_json(state), "updated_at": _now()})

    baselines_file = LEGACY_DATA / "baselines.json"
    if baselines_file.exists():
        try:
            raw = json.loads(baselines_file.read_text(encoding="utf-8"))
            for camera_id, item in raw.items():
                rows["uploaded_baselines"].append(
                    {"camera_id": camera_id, "baseline": _as_json(UploadedBaseline.model_validate(item))}
                )
        except Exception as exc:
            problems.append(f"{baselines_file.name}: {exc}")

    narrative_dir = LEGACY_DATA / "insights"
    for path in sorted(narrative_dir.glob("*.json")):
        model = ExecutiveBriefing if path.name.endswith(".exec.json") else InsightsNarrative
        try:
            record = model.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception as exc:
            problems.append(f"insights/{path.name}: {exc}")
            continue
        rows["insight_narratives"].append({"cache_key": path.stem, "narrative": _as_json(record)})

    return rows, problems


def collect_media() -> List[Path]:
    files = []
    for path in sorted(LEGACY_MEDIA.rglob("*")) if LEGACY_MEDIA.exists() else []:
        if not path.is_file():
            continue
        if path.name.startswith(SKIP_PREFIXES) or path.name.endswith(SKIP_SUFFIXES):
            continue
        files.append(path)
    return files


def chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def main() -> int:
    parser = argparse.ArgumentParser(description="Copy local records and media to Supabase and Google Cloud Storage.")
    parser.add_argument("--apply", action="store_true", help="Send the data. Without this flag nothing is sent.")
    args = parser.parse_args()

    rows, problems = collect_records()
    media = collect_media()
    media_bytes = sum(p.stat().st_size for p in media)

    print("Records to copy to Supabase:")
    for table, items in rows.items():
        print(f"  {table:22s} {len(items):4d} rows")
    print(f"Media to copy to bucket '{settings.GCS_BUCKET or '(GCS_BUCKET not set)'}':")
    print(f"  {len(media)} files, {media_bytes / 1024 / 1024:.1f} MB")
    for folder in sorted({key_of(p).split('/')[0] for p in media}):
        subset = [p for p in media if key_of(p).split('/')[0] == folder]
        print(f"    {folder + '/':10s} {len(subset):4d} files, {sum(p.stat().st_size for p in subset) / 1024 / 1024:.1f} MB")
    print("Not copied: source videos (*.mp4 in the project root), timeline_backup/, temp files.")
    missing = [n for n, v in (("SUPABASE_URL", settings.SUPABASE_URL), ("SUPABASE_SERVICE_KEY", settings.SUPABASE_SERVICE_KEY),
                              ("GCS_BUCKET", settings.GCS_BUCKET), ("GCP_PROJECT_ID", settings.GCP_PROJECT_ID)) if not v]
    print(f"Settings missing in .env: {', '.join(missing) if missing else 'none'}")

    if problems:
        print("\nPROBLEMS (nothing will be sent until these are fixed):")
        for line in problems:
            print(f"  - {line}")
        return 1
    if not args.apply:
        print("\nDRY RUN: nothing was sent. Run again with --apply to send it.")
        return 0
    if missing:
        print(f"\nCannot send: set {', '.join(missing)} in .env first.")
        return 1

    client = supabase_client()
    keys = {"timeline_manifests": "zone_id", "week_records": "zone_id,week", "clock_states": "camera_id",
            "uploaded_baselines": "camera_id", "insight_narratives": "cache_key"}
    print("\nSending records...")
    for table, items in rows.items():
        for batch in chunks(items, 50):
            client.table(table).upsert(batch, on_conflict=keys[table]).execute()
        print(f"  {table}: {len(items)} rows sent")

    print("Sending media...")
    bucket = gcs_bucket()
    sent = skipped = 0
    for path in media:
        key = key_of(path)
        existing = bucket.get_blob(key)
        if existing is not None and existing.size == path.stat().st_size:
            skipped += 1
            continue
        bucket.blob(key).upload_from_filename(
            str(path), content_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        )
        sent += 1
        if sent % 20 == 0:
            print(f"  {sent} uploaded...")
    print(f"  {sent} uploaded, {skipped} already there")

    print("Checking what is now stored...")
    ok = True
    for table, items in rows.items():
        count = client.table(table).select(keys[table].split(",")[0], count="exact").execute().count
        flag = "ok" if count >= len(items) else "MISSING ROWS"
        ok &= count >= len(items)
        print(f"  {table:22s} {count:4d} in Supabase (local {len(items)}) {flag}")
    in_bucket = sum(1 for _ in bucket.list_blobs())
    flag = "ok" if in_bucket >= len(media) else "MISSING FILES"
    ok &= in_bucket >= len(media)
    print(f"  bucket files           {in_bucket:4d} in bucket (local {len(media)}) {flag}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
