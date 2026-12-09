"""
One-Time GCS Input Seeder for Huntington Apartments Volumetric DEM Pipeline
-------------------------------------------------------------------------
Exports Depth Pro anchored heightfields (M01_depthpro_heightfield.npy .. M11_depthpro_heightfield.npy)
alongside our verified MoGe-2 heightfields, and uploads ALL required Huntington DEM inputs
to gs://<GCS_BUCKET>/volumetrics/huntington/ so Flow 1 (SoilworksSurveyorAgent) and Flow 3
run 100% cloud-natively with ZERO local disk dependency.
"""
from __future__ import annotations

import json
import mimetypes
import sys
from pathlib import Path

import cv2
import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "huntington"))

from backend.services.cloud import gcs_bucket
import huntington_moge2_prep as hmp

V1_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
V2_OPT = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical"
HF_DIR = V1_ROOT / "heightfields"
CLEAN_DIR = V2_OPT / "clean_plates"
RAW_2024_DIR = V2_OPT / "raw_depths"
RAW_2026_DIR = V2_OPT / "raw_depths_2026"
ROI_DIR = V1_ROOT / "wall_toe_verification" / "roi_crops"
ANCHORS_JSON = V1_ROOT / "wall_toe_verification" / "gemini_wall_toe_anchors.json"
CAL_JSON = V2_OPT / "calibrated_camera.json"
BM_JSON = V2_OPT / "benchmark_2026" / "benchmark_2026_report.json"
MANIFEST_JSON = HF_DIR / "milestones_manifest.json"


def export_depthpro_heightfields() -> list[Path]:
    """Generates M01..M11_depthpro_heightfield.npy using the exact same wall-toe + normal anchoring."""
    cal = json.loads(CAL_JSON.read_text(encoding="utf-8"))
    anchors = json.loads(ANCHORS_JSON.read_text(encoding="utf-8"))
    img_w, img_h = int(cal["image_size"][0]), int(cal["image_size"][1])
    site_w, site_l = float(cal["site_width_x_m"]), float(cal["site_length_y_m"])
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64)

    d_plane, Xw_0, Yw_0, rays = hmp.compute_plane_rays(K, R, t, img_w, img_h)
    ring_mask = hmp.build_static_ring_mask(Xw_0, Yw_0, d_plane, site_w, site_l)
    ring_sub = np.flatnonzero(ring_mask)[::4]
    y_ring = d_plane.ravel()[ring_sub].astype(np.float64)

    dpro_raw_dems, moge_flat_masks, conc_masks = {}, {}, {}
    for m_idx in range(1, 12):
        code = f"M{m_idx:02d}"
        s26 = np.load(RAW_2026_DIR / f"{code}_sota2026.npz")
        s24 = np.load(RAW_2024_DIR / f"{code}_depths.npz")

        m2_raw = s26["moge2_depth"].astype(np.float32)
        xm = m2_raw.ravel()[ring_sub].astype(np.float64)
        okm = np.isfinite(xm) & (xm > 0.5) & (xm < 250.0)
        am, bm, _ = hmp.robust_affine_fit(xm[okm], y_ring[okm])
        m2_cal = np.clip(am * m2_raw + bm, 1.0, 200.0)
        moge_flat_masks[code] = hmp.backproject_flat_normal_mask(s26["moge2_normal"], m2_cal, R, rays, site_w, site_l)

        dp_raw = s24["depthpro"].astype(np.float32)
        xd = dp_raw.ravel()[ring_sub].astype(np.float64)
        okd = np.isfinite(xd) & (xd > 0.5) & (xd < 250.0)
        ad, bd, _ = hmp.robust_affine_fit(xd[okd], y_ring[okd])
        dp_cal = np.clip(ad * dp_raw + bd, 1.0, 200.0)
        dpro_raw_dems[code] = hmp.backproject_to_dem(dp_cal, rays, site_w, site_l)

        warped = cv2.imread(str(V1_ROOT / "textures" / f"{code}_raw_unwarped.png"))
        hsv = cv2.cvtColor(warped, cv2.COLOR_BGR2HSV)
        S, V = hsv[:, :, 1], hsv[:, :, 2]
        b, g, r = warped[:, :, 0].astype(np.int32), warped[:, :, 1].astype(np.int32), warped[:, :, 2].astype(np.int32)
        mdiff = np.maximum(np.abs(r - g), np.maximum(np.abs(g - b), np.abs(r - b)))
        conc = ((S < 44) & (V > 82) & (mdiff < 24)) | ((S < 50) & (V > 60) & (V <= 82) & (mdiff < 16))
        conc_masks[code] = cv2.resize(conc.astype(np.uint8) * 255, (hmp.NX, hmp.NY), interpolation=cv2.INTER_AREA) > 110

    Z_dpro_soil, _ = hmp.build_anchored_dem_series(dpro_raw_dems, moge_flat_masks, conc_masks, anchors, site_w, site_l)
    out_paths = []
    for m_idx in range(1, 12):
        code = f"M{m_idx:02d}"
        p = HF_DIR / f"{code}_depthpro_heightfield.npy"
        np.save(str(p), Z_dpro_soil[code])
        out_paths.append(p)
    print(f"[Exported] {len(out_paths)} Depth Pro anchored heightfields in {HF_DIR}", flush=True)
    return out_paths


def upload_blob(bucket, local_path: Path, gcs_key: str) -> None:
    if not local_path.exists():
        raise FileNotFoundError(f"Missing local input file for GCS seed: {local_path}")
    blob = bucket.blob(gcs_key)
    size = local_path.stat().st_size
    if blob.exists() and blob.size == size:
        print(f"  [GCS exists] {gcs_key} ({size:,} B)", flush=True)
        return
    ctype = mimetypes.guess_type(local_path.name)[0] or "application/octet-stream"
    blob.upload_from_filename(str(local_path), content_type=ctype)
    print(f"  [GCS upload] {gcs_key} ({size:,} B)", flush=True)


def main():
    dpro_paths = export_depthpro_heightfields()
    bucket = gcs_bucket()
    prefix = "volumetrics/huntington"

    uploads: list[tuple[Path, str]] = [
        (CAL_JSON, f"{prefix}/calibrated_camera.json"),
        (ANCHORS_JSON, f"{prefix}/gemini_wall_toe_anchors.json"),
        (BM_JSON, f"{prefix}/benchmark_2026_report.json"),
        (MANIFEST_JSON, f"{prefix}/milestones_manifest.json"),
    ]
    for m_idx in range(1, 12):
        code = f"M{m_idx:02d}"
        uploads.append((HF_DIR / f"{code}_moge2_heightfield.npy", f"{prefix}/heightfields/{code}_moge2_heightfield.npy"))
        uploads.append((CLEAN_DIR / f"{code}_clean.png", f"{prefix}/clean_plates/{code}_clean.png"))
    for p in dpro_paths:
        uploads.append((p, f"{prefix}/heightfields/{p.name}"))
    for m_idx in range(4, 12):
        code = f"M{m_idx:02d}"
        uploads.append((ROI_DIR / f"{code}_north_ruler.png", f"{prefix}/roi_crops/{code}_north_ruler.png"))
        uploads.append((ROI_DIR / f"{code}_west_ruler.png", f"{prefix}/roi_crops/{code}_west_ruler.png"))

    print(f"\n[GCS Seed] Uploading {len(uploads)} files to gs://{bucket.name}/{prefix}/ ...", flush=True)
    for local_p, key in uploads:
        upload_blob(bucket, local_p, key)
    print(f"\n[DONE] All {len(uploads)} Huntington volumetric inputs seeded to GCS.", flush=True)


if __name__ == "__main__":
    main()
