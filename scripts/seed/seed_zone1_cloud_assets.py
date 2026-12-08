"""
Plan 3 — Stage 1: One-Time GCS Asset & GLB Seeder for Zone 1 (civil)
--------------------------------------------------------------------
Idempotently uploads all Zone 1 verified assets to Google Cloud Storage:
  1. Web 3D models:
       blender_soilworks/civil/glb/week1.glb .. week9.glb
       -> gs://<GCS_BUCKET>/models/civil/week1.glb .. week9.glb
  2. Cloud-only DEM inputs (for pure-NumPy volumetric_service.py + ADK Flow 1):
       -> gs://<GCS_BUCKET>/volumetrics/civil/calibrated_cameras.json
       -> gs://<GCS_BUCKET>/volumetrics/civil/benchmark_dual_cam_report.json
       -> gs://<GCS_BUCKET>/volumetrics/civil/milestones_manifest.json
       -> gs://<GCS_BUCKET>/volumetrics/civil/heightfields/pit_mask.npy + pit_mask_W01..W09.npy
       -> gs://<GCS_BUCKET>/volumetrics/civil/heightfields/W01..W09_fused_heightfield.npy
       -> gs://<GCS_BUCKET>/volumetrics/civil/heightfields/W01..W09_mapanything_heightfield.npy
       -> gs://<GCS_BUCKET>/volumetrics/civil/clean_plates/W01..W09_cam1_clean.png (+ W04..W09_cam2_clean.png)
  3. Static cutaway JPEGs:
       Copies blender_soilworks/civil/renders/web_jpg/week01.jpg .. week09.jpg
       -> frontend/public/model-renders/civil/week01.jpg .. week09.jpg
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import mimetypes
import shutil
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.services.cloud import gcs_bucket

OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CIVIL_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil"
CAL_JSON = OPT_ROOT / "calibration" / "calibrated_cameras.json"
BM_DIR = OPT_ROOT / "benchmark_dual"
HF_DIR = OPT_ROOT / "heightfields"
CLEAN_DIR = OPT_ROOT / "clean_plates"
MANIFEST_JSON = HF_DIR / "milestones_manifest.json"
GLB_DIR = CIVIL_ROOT / "glb"
V3_GLB_DIR = CIVIL_ROOT / "v3_maquette" / "glb"
WEB_JPG_DIR = CIVIL_ROOT / "renders" / "web_jpg"
FE_RENDER_DIR = PROJECT_ROOT / "frontend" / "public" / "model-renders" / "civil"


def _local_md5_b64(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return base64.b64encode(h.digest()).decode("ascii")


def upload_blob(bucket, local_path: Path, gcs_key: str, force_ctype: str | None = None, force: bool = False) -> str:
    if not local_path.exists():
        raise FileNotFoundError(f"Missing local input file for GCS seed: {local_path}")
    blob = bucket.blob(gcs_key)
    size = local_path.stat().st_size
    if not force and blob.exists():
        blob.reload()
        if blob.size == size and blob.md5_hash == _local_md5_b64(local_path):
            print(f"  [GCS exists] {gcs_key} ({size:,} B)", flush=True)
            return "exists"
    ctype = force_ctype or mimetypes.guess_type(local_path.name)[0] or "application/octet-stream"
    blob.upload_from_filename(str(local_path), content_type=ctype)
    print(f"  [GCS upload] {gcs_key} ({size:,} B)", flush=True)
    return "uploaded"


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Zone 1 (civil) verified assets to GCS & frontend renders")
    parser.add_argument("--force", action="store_true", help="Force re-upload all blobs even if MD5 matches")
    args = parser.parse_args()
    bm_jsons = sorted(BM_DIR.glob("*.json"))
    if not bm_jsons:
        raise FileNotFoundError(f"No benchmark JSON found in {BM_DIR}")
    bm_json = bm_jsons[0]

    bucket = gcs_bucket()
    vol_prefix = "volumetrics/civil"

    uploads: list[tuple[Path, str, str | None]] = [
        (CAL_JSON, f"{vol_prefix}/calibrated_cameras.json", "application/json"),
        (bm_json, f"{vol_prefix}/benchmark_dual_cam_report.json", "application/json"),
        (MANIFEST_JSON, f"{vol_prefix}/milestones_manifest.json", "application/json"),
        (HF_DIR / "pit_mask.npy", f"{vol_prefix}/heightfields/pit_mask.npy", "application/octet-stream"),
    ]

    for w in range(1, 10):
        code = f"W{w:02d}"
        uploads.append((GLB_DIR / f"week{w}.glb", f"models/civil/week{w}.glb", "model/gltf-binary"))
        v3_glb = V3_GLB_DIR / f"week{w}.glb"
        if v3_glb.exists():
            uploads.append((v3_glb, f"models/civil/v3/week{w}.glb", "model/gltf-binary"))
        uploads.append((HF_DIR / f"pit_mask_{code}.npy", f"{vol_prefix}/heightfields/pit_mask_{code}.npy", "application/octet-stream"))
        uploads.append((HF_DIR / f"{code}_fused_heightfield.npy", f"{vol_prefix}/heightfields/{code}_fused_heightfield.npy", "application/octet-stream"))
        uploads.append((HF_DIR / f"{code}_mapanything_heightfield.npy", f"{vol_prefix}/heightfields/{code}_mapanything_heightfield.npy", "application/octet-stream"))
        uploads.append((CLEAN_DIR / f"{code}_cam1_clean.png", f"{vol_prefix}/clean_plates/{code}_cam1_clean.png", "image/png"))
        c2 = CLEAN_DIR / f"{code}_cam2_clean.png"
        if c2.exists():
            uploads.append((c2, f"{vol_prefix}/clean_plates/{code}_cam2_clean.png", "image/png"))

    print(f"[GCS Seed] Syncing {len(uploads)} Zone 1 (civil) files to gs://{bucket.name}/ ...", flush=True)
    n_up = 0
    for local_p, key, ctype in uploads:
        st = upload_blob(bucket, local_p, key, force_ctype=ctype, force=args.force)
        if st == "uploaded":
            n_up += 1

    # Stage static cutaway JPEGs into frontend/public/model-renders/civil/
    FE_RENDER_DIR.mkdir(parents=True, exist_ok=True)
    n_jpg = 0
    for w in range(1, 10):
        src = WEB_JPG_DIR / f"week{w:02d}.jpg"
        if src.exists():
            shutil.copy2(src, FE_RENDER_DIR / src.name)
            n_jpg += 1
    print(f"[Frontend Renders] Copied {n_jpg} cutaway JPEGs -> {FE_RENDER_DIR}", flush=True)
    print(f"\n[DONE] Synced {len(uploads)} GCS blobs ({n_up} newly uploaded) for Zone 1 (civil).", flush=True)


if __name__ == "__main__":
    main()
