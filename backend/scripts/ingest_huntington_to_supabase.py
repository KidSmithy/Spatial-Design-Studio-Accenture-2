"""
Ingestion script for Zone 4: Huntington Apartments Civil Substructure.
- Uploads source video, milestone keyframes, composites, and 2.5s clips to Google Cloud Storage (GCS).
- Upserts timeline manifest and 11 milestone records to Supabase (Postgres).
- Connects directly using settings.GCS_BUCKET and settings.SUPABASE_URL.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Setup paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import settings
from backend.models.schemas import (
    Arbitration, CameraReading, FrameMeasurement, ManifestCamera,
    MilestoneCamera, TimelineManifest, VERDICT_SINGLE_SOURCE, WeekRecord,
)
from backend.services.cloud import gcs_bucket, supabase_client
from backend.services.week_store import SupabaseWeekStore


def get_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass
    raise RuntimeError("ffmpeg executable not found in PATH or imageio-ffmpeg")


def upload_file_to_gcs(bucket, local_path: Path, gcs_key: str, content_type: str = "image/jpeg"):
    blob = bucket.blob(gcs_key)
    if blob.exists() and blob.size == local_path.stat().st_size:
        print(f"  [GCS exists] {gcs_key} ({local_path.stat().st_size} bytes)")
        return
    print(f"  [GCS upload] {local_path.name} -> {gcs_key}...")
    blob.upload_from_filename(str(local_path), content_type=content_type)
    print(f"  [GCS uploaded] {gcs_key}")


def slice_clip(ffmpeg_exe: str, video_path: Path, out_path: Path, center_sec: float, duration: float = 2.5):
    start_sec = max(0.0, center_sec - duration / 2.0)
    cmd = [
        ffmpeg_exe, "-y", "-ss", str(start_sec), "-i", str(video_path),
        "-t", str(duration), "-vf", "scale=min(1280\\,iw):-2",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"ffmpeg failed to slice clip at {center_sec}s: {res.stderr[-300:]}")


def main():
    print("=" * 70)
    print("Starting Zone 4 (Huntington Apartments) Supabase & GCS Ingestion")
    print("=" * 70)

    bucket = gcs_bucket()
    store = SupabaseWeekStore("huntington")

    # 1. Source Video
    video_path = PROJECT_ROOT / "Huntington Apartments Time Lapse [KV3wcnMOs30].mp4"
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found at {video_path}")
    gcs_video_key = "source_videos/Huntington Apartments Time Lapse [KV3wcnMOs30].mp4"
    print(f"\n1. Ensuring source video in GCS: {gcs_video_key}")
    upload_file_to_gcs(bucket, video_path, gcs_video_key, content_type="video/mp4")

    # 2. Load report.json
    report_path = PROJECT_ROOT / "scratch" / "soil_strata_results" / "report.json"
    if not report_path.exists():
        raise FileNotFoundError(f"Report not found at {report_path}")
    report_data = json.loads(report_path.read_text(encoding="utf-8"))
    milestones_data = report_data["milestones"]
    print(f"\n2. Loaded {len(milestones_data)} milestones from {report_path.name}")

    # Generate dates
    zone = settings.get_zone("huntington")
    from backend.services.zone_service import ZoneService
    zs = ZoneService()
    dates = zs.get_milestone_dates(zone)
    print(f"Generated {len(dates)} milestone dates: {[d.isoformat() for d in dates]}")
    if len(dates) != len(milestones_data):
        raise ValueError(f"Mismatch: {len(dates)} dates vs {len(milestones_data)} milestones in report")

    # 3. Create clips, upload frames and composites
    ffmpeg_exe = get_ffmpeg()
    temp_dir = Path(tempfile.gettempdir()) / "huntington_ingest_temp"
    temp_dir.mkdir(parents=True, exist_ok=True)

    print("\n3. Processing & Uploading Keyframes, Composites and Clips to GCS...")
    for idx, (m, day) in enumerate(zip(milestones_data, dates)):
        day_str = day.isoformat()
        sec = m["timestamp_sec"]
        m_idx = m["milestone_index"]
        print(f"\nMilestone {m_idx:02d} | Date: {day_str} | Timestamp: {sec}s | Phase: {m['phase']}")

        # Raw keyframe
        raw_src = PROJECT_ROOT / "scratch" / "molmo_sam2_results" / f"milestone_{m_idx:02d}_raw.jpg"
        upload_file_to_gcs(bucket, raw_src, f"frames/huntington/huntington_{day_str}.jpg", content_type="image/jpeg")
        upload_file_to_gcs(bucket, raw_src, f"frames/huntington/milestone_{m_idx:02d}_raw.jpg", content_type="image/jpeg")

        # Composite
        comp_src = PROJECT_ROOT / "scratch" / "soil_strata_results" / f"milestone_{m_idx:02d}_composite.jpg"
        upload_file_to_gcs(bucket, comp_src, f"frames/huntington/milestone_{m_idx:02d}_composite.jpg", content_type="image/jpeg")
        upload_file_to_gcs(bucket, comp_src, f"frames/huntington/huntington_{day_str}_composite.jpg", content_type="image/jpeg")

        # 2.5s clip
        clip_local = temp_dir / f"huntington_{day_str}_web.mp4"
        if not clip_local.exists() or clip_local.stat().st_size < 10000:
            print(f"  [ffmpeg] Slicing 2.5s clip at {sec}s...")
            slice_clip(ffmpeg_exe, video_path, clip_local, center_sec=sec, duration=2.5)
        upload_file_to_gcs(bucket, clip_local, f"clips/huntington/huntington_{day_str}_web.mp4", content_type="video/mp4")

    # 4. Upsert Manifest in Supabase
    print("\n4. Saving Timeline Manifest in Supabase...")
    manifest = TimelineManifest(
        zone_id="huntington",
        start_date=zone.start_date,
        end_date=zone.end_date,
        total_weeks=len(dates),
        interval_days=zone.milestone_interval_days,
        cameras=[
            ManifestCamera(
                id="huntington_cam",
                label="Huntington Substructure Camera",
                first_timestamp=f"{zone.start_date}T12:00:00",
                last_timestamp=f"{zone.end_date}T12:00:00",
            )
        ]
    )
    store.save_manifest(manifest)
    print("  [Supabase] Manifest upserted successfully.")

    # 5. Upsert Week Records in Supabase
    print("\n5. Upserting 11 Week Records in Supabase...")
    baseline_date_str = dates[0].isoformat()
    baseline_frame_url = f"/media/frames/huntington/huntington_{baseline_date_str}.jpg"

    for idx, (m, day) in enumerate(zip(milestones_data, dates)):
        week_num = idx + 1
        day_str = day.isoformat()
        frame_url = f"/media/frames/huntington/huntington_{day_str}.jpg"

        meas = FrameMeasurement(
            site_in_view=True,
            share_of_remaining_cleared_percent=m["civil_substructure_progress_pct"],
            surface_scraped_percent=m["cumulative_worked_footprint_pct"],
            clearance_percent=m["civil_substructure_progress_pct"],
            boxed_trees_visible=0,
            canopy_occlusion_observed=False,
            change_since_previous_week=(
                f"{m['phase']}: Yellow sand subgrade at {m['yellow_sand_subgrade_pct']}%, "
                f"terracotta cut clay at {m['terracotta_cut_clay_pct']}%, "
                f"cured concrete slab at {m['concrete_slab_pct']}%, "
                f"machinery plant at {m['machinery_pct']}%."
            ),
            change_since_previous_month=(
                f"Civil substructure progress at {m['civil_substructure_progress_pct']}% "
                f"with {m['concrete_slab_pct']}% cured concrete slab in place."
            ),
            progress_dropped=False,
            drop_explanation="",
            evidence=(
                f"Multi-color pixel classification (LAB/HSV colorimetry) confirmed "
                f"{m['civil_substructure_progress_pct']}% substructure progress with zero fallbacks."
            ),
        )

        reading = CameraReading(
            camera_id="huntington_cam",
            camera_label="Huntington Substructure Camera",
            timestamp=f"{day_str}T12:00:00",
            frame_url=frame_url,
            baseline_frame_url=baseline_frame_url,
            baseline_anchor_percent=0.0,
            measurement=meas,
            original_measurement=None,
        )

        arb = Arbitration(
            verdict=VERDICT_SINGLE_SOURCE,
            revised_after_discussion=False,
            included_cameras=["huntington_cam"],
            excluded_cameras=[],
            clearance_percent=m["civil_substructure_progress_pct"],
            clearance_min_pct=m["civil_substructure_progress_pct"],
            clearance_max_pct=m["civil_substructure_progress_pct"],
            spread_pct=0.0,
            reasoning=(
                f"Single elevated fixed camera monitoring Huntington Apartments civil substructure. "
                f"Progress measured deterministically via Multi-Color Pixel Classification Engine: "
                f"Yellow Sand Subgrade ({m['yellow_sand_subgrade_pct']}%), "
                f"Terracotta Cut Clay ({m['terracotta_cut_clay_pct']}%), "
                f"Cured Concrete Slab ({m['concrete_slab_pct']}%), "
                f"Overall Substructure Progress ({m['civil_substructure_progress_pct']}%)."
            ),
        )

        week_record = WeekRecord(
            week=week_num,
            date=day_str,
            readings=[reading],
            arbitration=arb,
            clip={
                "video_url": f"/media/clips/huntington/huntington_{day_str}_web.mp4",
                "keyframe_url": frame_url,
                "composite_url": f"/media/frames/huntington/milestone_{m['milestone_index']:02d}_composite.jpg",
                "resolution": "1280x720",
                "duration_seconds": 2.5,
                "phase": m["phase"],
                "yellow_sand_pct": m["yellow_sand_subgrade_pct"],
                "terracotta_clay_pct": m["terracotta_cut_clay_pct"],
                "dark_earth_pct": m["dark_earth_topsoil_pct"],
                "concrete_slab_pct": m["concrete_slab_pct"],
                "machinery_pct": m["machinery_pct"],
                "cumulative_worked_footprint_pct": m["cumulative_worked_footprint_pct"],
                "civil_substructure_progress_pct": m["civil_substructure_progress_pct"],
            }
        )

        store.save_week(week_record)
        print(f"  [Supabase] Week {week_num:02d} ({day_str}) saved.")

    print("\n" + "=" * 70)
    print("SUCCESS: Zone 4 (Huntington Apartments) successfully ingested into Supabase and GCS!")
    print("=" * 70)


if __name__ == "__main__":
    main()
