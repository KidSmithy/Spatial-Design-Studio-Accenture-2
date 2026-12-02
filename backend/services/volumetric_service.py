"""
Pure-Python / NumPy Optical DEM Volumetrics Service (Zero Blender, Zero Local Fallback)
-------------------------------------------------------------------------------------
100% Cloud-Native:
  - Flow 1 reads verified DEM inputs (heightfields, calibrated camera, wall-toe anchors,
    benchmark report, clean plates) strictly from Google Cloud Storage (GCS) into ephemeral
    settings.SCRATCH_DIR, computes exact bilinear quad-prism Cut/Fill volumes (m3) +
    [Low, Mid, High] (±%) confidence bands, renders 3-panel 2D DEM Cut/Fill Heatmap PNGs,
    uploads heatmaps to GCS via media_store.upload(), and persists keyed run & milestone
    records strictly to Supabase (`insight_narratives` table).
  - Flow 3 reads strictly from Supabase (`get_volumetrics`) and raises VolumetricsNotBuilt
    (HTTP 503) if cloud records are missing. Zero local file fallbacks anywhere.
"""
from __future__ import annotations

import datetime
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from backend.config import settings
from backend.services import media_store
from backend.services.cloud import supabase_client

logger = logging.getLogger(__name__)

NX, NY = 81, 85
BASE_DATUM_Z = -8.0
LAB_VOL_ERR_FLOOR_PCT = 11.5  # Verified Phase 1B MoGe-2 controlled-lab error floor

RUN_KEY_PREFIX = "volumetrics_run:"
MILESTONE_KEY_PREFIX = "volumetrics_milestone:"

# In-memory staged state for Flow 1 ADK SoilworksSurveyorAgent session before cloud publish
_STAGED_RUNS: Dict[str, dict] = {}


class VolumetricsNotBuilt(RuntimeError):
    """Raised when volumetric records have not been published to Supabase/GCS for a zone."""


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _run_cache_key(zone_id: str) -> str:
    return f"{RUN_KEY_PREFIX}{zone_id.strip().lower()}"


def _milestone_cache_key(zone_id: str, milestone_idx: int) -> str:
    return f"{MILESTONE_KEY_PREFIX}{zone_id.strip().lower()}:{milestone_idx:02d}"


# ---------------------------------------------------------------------------
# Strict GCS Input Pull Helpers (Zero Repo-Local Fallbacks)
# ---------------------------------------------------------------------------
def _ensure_gcs_scratch(gcs_key: str) -> Path:
    """Pulls a blob from GCS into ephemeral settings.SCRATCH_DIR; raises if missing in GCS."""
    local_path = Path(settings.SCRATCH_DIR) / gcs_key
    if not media_store.ensure_local(local_path):
        raise FileNotFoundError(
            f"Required volumetric asset '{gcs_key}' not found in GCS bucket '{settings.GCS_BUCKET}'."
        )
    return local_path


def _pull_gcs_json(gcs_key: str) -> dict:
    p = _ensure_gcs_scratch(gcs_key)
    return json.loads(p.read_text(encoding="utf-8"))


def _pull_gcs_npy(gcs_key: str) -> np.ndarray:
    p = _ensure_gcs_scratch(gcs_key)
    return np.load(str(p)).astype(np.float32)


# ---------------------------------------------------------------------------
# Photogrammetry & Pure-NumPy DEM Engine (Used by Flow 1 ADK Agent)
# ---------------------------------------------------------------------------
def load_benchmark_leaderboard(zone_id: str) -> dict:
    """Loads the Phase 1B 6-model benchmark JSON strictly from GCS."""
    zid = zone_id.strip().lower()
    data = _pull_gcs_json(f"volumetrics/{zid}/benchmark_2026_report.json")
    return {
        "zone_id": zid,
        "winning_model_id": data.get("winning_model_id", "moge2"),
        "winning_label": data.get("winning_label", "MoGe-2 ViT-L (2026)"),
        "winning_composite_score": data.get("winning_composite_score", 59.6),
        "methodology": data.get("methodology", ""),
        "leaderboard": data.get("leaderboard", []),
    }


def inspect_wall_roi(zone_id: str, milestone: int, wall: str) -> dict:
    """Verifies calibrated depth-ruler ROI crop in GCS and returns Gemini wall-toe summary."""
    zid = zone_id.strip().lower()
    if milestone < 4 or milestone > 11:
        return {
            "zone_id": zid,
            "milestone": milestone,
            "wall": wall,
            "available": False,
            "note": "Early stripping/shoring milestone (M01-M03); deep retaining-wall toes start at M04.",
        }
    code = f"M{milestone:02d}"
    wall_norm = "north" if wall.strip().lower().startswith("n") else "west"
    roi_gcs_key = f"volumetrics/{zid}/roi_crops/{code}_{wall_norm}_ruler.png"
    roi_path = _ensure_gcs_scratch(roi_gcs_key)

    anchors = _pull_gcs_json(f"volumetrics/{zid}/gemini_wall_toe_anchors.json")
    entry = anchors.get(code, {})
    samples = [
        s for s in entry.get("samples", [])
        if (wall_norm == "north" and s.get("wall") == "North")
        or (wall_norm == "west" and str(s.get("wall", "")).startswith("West"))
    ]
    return {
        "zone_id": zid,
        "milestone": milestone,
        "code": code,
        "wall": wall_norm,
        "available": True,
        "roi_gcs_key": roi_gcs_key,
        "roi_bytes": roi_path.stat().st_size,
        "concrete_deck_visible": bool(entry.get("concrete_deck_visible", False)),
        "median_north_z_m": entry.get("north_z_m"),
        "median_west_south_z_m": entry.get("west_south_z_m"),
        "samples": samples,
    }


def raycast_wall_toe(zone_id: str, milestone: int, wall: str, uv_points: List[List[float]]) -> dict:
    """
    Pure-Python 0.016 px solvePnP vertical ray-plane intersection on retaining-wall (u, v) picks.
    Reads calibrated_camera.json strictly from GCS.
    """
    zid = zone_id.strip().lower()
    cal = _pull_gcs_json(f"volumetrics/{zid}/calibrated_camera.json")
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64)
    K_inv = np.linalg.inv(K)
    RT = R.T
    C = (-RT @ t.reshape(3, 1)).ravel()

    hw = float(cal["site_width_x_m"]) / 2.0
    hl = float(cal["site_length_y_m"]) / 2.0
    is_north = wall.strip().lower().startswith("n")
    axis = 1 if is_north else 0
    plane_val = hl if is_north else -hw

    results = []
    for pt in uv_points:
        if len(pt) < 2:
            continue
        u, v = float(pt[0]), float(pt[1])
        r_cam = K_inv @ np.array([u, v, 1.0], dtype=np.float64)
        dw = RT @ r_cam
        if abs(dw[axis]) < 1e-6:
            continue
        lam = (plane_val - C[axis]) / dw[axis]
        if lam <= 0:
            continue
        z_toe = float(C[2] + lam * dw[2])
        x_w = float(C[0] + lam * dw[0])
        y_w = float(C[1] + lam * dw[1])
        if -7.8 <= z_toe <= 0.5:
            results.append({
                "u": round(u, 1),
                "v": round(v, 1),
                "x_m": round(x_w, 2),
                "y_m": round(y_w, 2),
                "z_toe_m": round(z_toe, 3),
            })

    z_vals = [r["z_toe_m"] for r in results]
    return {
        "zone_id": zid,
        "milestone": milestone,
        "wall": "North" if is_north else "West",
        "camera_reproj_rmse_px": cal.get("anchor_reproj_rmse_px", 0.016),
        "valid_raycasts": len(results),
        "median_z_toe_m": round(float(np.median(z_vals)), 3) if z_vals else None,
        "points": results,
    }


def _quad_prism_metrics(Z_cur: np.ndarray, Z_prev: np.ndarray, Z_m01: np.ndarray, dx: float, dy: float) -> dict:
    def _delta(za: np.ndarray, zb: np.ndarray) -> Tuple[float, float, float]:
        dz = za - zb  # positive = cut, negative = fill
        avg = 0.25 * (dz[:-1, :-1] + dz[:-1, 1:] + dz[1:, :-1] + dz[1:, 1:])
        cut = float(np.sum(np.maximum(avg, 0.0)) * dx * dy)
        fill = float(np.sum(np.maximum(-avg, 0.0)) * dx * dy)
        return cut, fill, cut - fill

    wk_cut, wk_fill, wk_net = _delta(Z_prev, Z_cur)
    cum_cut, cum_fill, cum_net = _delta(Z_m01, Z_cur)
    return {
        "weekly_cut_m3": round(wk_cut, 2),
        "weekly_fill_m3": round(wk_fill, 2),
        "weekly_net_excavated_m3": round(wk_net, 2),
        "cum_cut_vs_m01_m3": round(cum_cut, 2),
        "cum_fill_vs_m01_m3": round(cum_fill, 2),
        "cum_net_excavated_m3": round(cum_net, 2),
        "avg_depth_below_datum_m": round(float(np.mean(np.maximum(-Z_cur, 0.0))), 3),
        "max_depth_below_datum_m": round(float(np.max(np.maximum(-Z_cur, 0.0))), 3),
    }


def _render_dem_diff_heatmap(
    clean_img_path: Path,
    Z_cur: np.ndarray,
    Z_prev: np.ndarray,
    cal: dict,
    m_meta: dict,
    out_png: Path,
) -> Path:
    """
    Renders a crisp 1680x540 3-panel 2D DEM Cut/Fill Heatmap PNG:
      Panel 1: Clean Plate (1920x1080) with calibrated 0.016px pit boundary
      Panel 2: Top-Down MoGe-2 Elevation DEM (0m Grade to -6.5m Pit, Turbo + colorbar)
      Panel 3: Weekly Cut (Red) / Fill (Green) Heatmap + m3 & [Low..High] CI HUD
    """
    panel_w, panel_h = 560, 540
    header_h = 54
    plot_h = panel_h - header_h

    clean = cv2.imread(str(clean_img_path))
    if clean is None:
        raise RuntimeError(f"Failed to decode clean plate {clean_img_path}")

    # Draw calibrated site boundary polygon onto clean plate
    corners = np.array(cal["img_corners_px"], dtype=np.int32).reshape(-1, 1, 2)
    clean_ov = clean.copy()
    cv2.polylines(clean_ov, [corners], isClosed=True, color=(0, 220, 255), thickness=3, lineType=cv2.LINE_AA)
    p1_body = cv2.resize(clean_ov, (panel_w, plot_h), interpolation=cv2.INTER_AREA)

    # Panel 2: Top-Down Elevation DEM (flipped vertically so North +Y is up)
    z_norm = np.clip((Z_cur - (-6.5)) / (0.5 - (-6.5)), 0.0, 1.0)
    z_u8 = (z_norm[::-1, :] * 255.0).astype(np.uint8)
    z_cm = cv2.applyColorMap(z_u8, cv2.COLORMAP_TURBO)
    p2_map = cv2.resize(z_cm, (panel_w - 64, plot_h - 24), interpolation=cv2.INTER_NEAREST)
    p2_body = np.full((plot_h, panel_w, 3), 20, dtype=np.uint8)
    p2_body[12 : 12 + p2_map.shape[0], 12 : 12 + p2_map.shape[1]] = p2_map

    # Vertical elevation colorbar on right side of Panel 2
    cb_x = panel_w - 42
    cb_h = plot_h - 44
    grad = np.linspace(255, 0, cb_h, dtype=np.uint8)[:, None]
    cb_col = cv2.applyColorMap(np.repeat(grad, 16, axis=1), cv2.COLORMAP_TURBO)
    p2_body[22 : 22 + cb_h, cb_x : cb_x + 16] = cb_col
    for val_z, frac in ((0.5, 0.0), (-2.0, 0.36), (-4.0, 0.64), (-6.5, 1.0)):
        yy = int(22 + frac * (cb_h - 1))
        cv2.putText(p2_body, f"{val_z:+.0f}m" if val_z != 0.5 else "0m", (cb_x - 36 if val_z < 0 else cb_x - 24, yy + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (220, 225, 235), 1, cv2.LINE_AA)

    # Panel 3: Weekly Cut (Red) / Fill (Green) Heatmap
    dz = Z_prev - Z_cur  # >0 = Cut (Red), <0 = Fill (Green)
    dz_flip = dz[::-1, :]
    heat = np.full((NY, NX, 3), 26, dtype=np.uint8)
    cut_mag = np.clip(dz_flip / 2.2, 0.0, 1.0)
    fill_mag = np.clip(-dz_flip / 1.5, 0.0, 1.0)
    # Cut -> Red/Orange (BGR: B=30, G=50..110, R=120..255)
    cut_px = dz_flip > 0.03
    heat[cut_px, 2] = np.clip(110 + 145 * cut_mag[cut_px], 0, 255).astype(np.uint8)
    heat[cut_px, 1] = np.clip(40 + 45 * (1.0 - cut_mag[cut_px]), 0, 255).astype(np.uint8)
    heat[cut_px, 0] = 28
    # Fill -> Green (BGR: B=40, G=110..235, R=35)
    fill_px = dz_flip < -0.03
    heat[fill_px, 1] = np.clip(110 + 125 * fill_mag[fill_px], 0, 255).astype(np.uint8)
    heat[fill_px, 2] = 35
    heat[fill_px, 0] = 45

    p3_map = cv2.resize(heat, (panel_w - 24, plot_h - 54), interpolation=cv2.INTER_NEAREST)
    p3_body = np.full((plot_h, panel_w, 3), 20, dtype=np.uint8)
    p3_body[10 : 10 + p3_map.shape[0], 12 : 12 + p3_map.shape[1]] = p3_map
    # Bottom HUD bar in Panel 3
    hud_y = plot_h - 36
    cv2.rectangle(p3_body, (12, hud_y), (panel_w - 12, plot_h - 8), (32, 36, 44), -1)
    cv2.putText(
        p3_body,
        f"Cut: {m_meta['weekly_cut_m3']:,.0f} m3 (Red) | Fill: {m_meta['weekly_fill_m3']:,.0f} m3 (Green) | Net: {m_meta['cum_net_excavated_m3']:,.0f} m3",
        (20, hud_y + 19),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.38,
        (235, 240, 248),
        1,
        cv2.LINE_AA,
    )

    # Combine 3 panels with crisp headers
    canvas = np.full((panel_h, panel_w * 3, 3), 16, dtype=np.uint8)
    titles = [
        (f"{m_meta['code']} ({m_meta['date']}) - Clean Plate + 0.016px Boundary", m_meta["phase"][:54]),
        ("Top-Down MoGe-2 Elevation DEM (40.0m x 42.19m)", f"Wall-Toe Proxy: N {m_meta['wall_toe_north_z_m']:+.2f}m / W {m_meta['wall_toe_west_south_z_m']:+.2f}m"),
        ("Weekly Cut / Fill Heatmap (Pure-NumPy DEM Diff)", f"Cum. Net: {m_meta['cum_net_excavated_m3']:,.1f} m3 (CI [{m_meta['ci_low_m3']:,.0f}..{m_meta['ci_high_m3']:,.0f}] | No LiDAR)"),
    ]
    bodies = [p1_body, p2_body, p3_body]
    for idx, ((t1, t2), body) in enumerate(zip(titles, bodies)):
        x0 = idx * panel_w
        cv2.rectangle(canvas, (x0, 0), (x0 + panel_w - 1, header_h - 1), (22, 26, 34), -1)
        cv2.putText(canvas, t1, (x0 + 12, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (245, 248, 252), 1, cv2.LINE_AA)
        cv2.putText(canvas, t2, (x0 + 12, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.37, (140, 205, 250), 1, cv2.LINE_AA)
        canvas[header_h:, x0 : x0 + panel_w] = body
        if idx > 0:
            cv2.line(canvas, (x0, 0), (x0, panel_h - 1), (45, 52, 64), 2)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(out_png), canvas):
        raise RuntimeError(f"Failed to write heatmap PNG to {out_png}")
    return out_png


def run_dem_differencing_from_gcs(
    zone_id: str,
    primary_model: str = "moge2",
    secondary_model: str = "depthpro",
) -> dict:
    """
    Pulls all DEM inputs strictly from GCS, runs pure-NumPy quad-prism differencing,
    renders 11 2D DEM Cut/Fill Heatmap PNGs into SCRATCH_DIR, and stages the run in memory.
    """
    zid = zone_id.strip().lower()
    cal = _pull_gcs_json(f"volumetrics/{zid}/calibrated_camera.json")
    anchors = _pull_gcs_json(f"volumetrics/{zid}/gemini_wall_toe_anchors.json")
    manifest = _pull_gcs_json(f"volumetrics/{zid}/milestones_manifest.json")
    bm = _pull_gcs_json(f"volumetrics/{zid}/benchmark_2026_report.json")

    dims = manifest["site_dimensions_m"]
    site_w, site_l = float(dims["width_x"]), float(dims["length_y"])
    dx, dy = site_w / (NX - 1), site_l / (NY - 1)

    z_pri_all: Dict[str, np.ndarray] = {}
    z_sec_all: Dict[str, np.ndarray] = {}
    clean_paths: Dict[str, Path] = {}

    for m_idx in range(1, 12):
        code = f"M{m_idx:02d}"
        z_pri_all[code] = _pull_gcs_npy(f"volumetrics/{zid}/heightfields/{code}_{primary_model}_heightfield.npy")
        z_sec_all[code] = _pull_gcs_npy(f"volumetrics/{zid}/heightfields/{code}_{secondary_model}_heightfield.npy")
        clean_paths[code] = _ensure_gcs_scratch(f"volumetrics/{zid}/clean_plates/{code}_clean.png")

    milestones_out: List[dict] = []
    heatmap_paths: List[Tuple[str, Path]] = []

    for m_entry in manifest["milestones"]:
        m_idx = int(m_entry["milestone_index"])
        code = m_entry["code"]
        prev_code = f"M{max(1, m_idx - 1):02d}"

        Z_cur = z_pri_all[code]
        Z_prev = z_pri_all[prev_code]
        Z_m01 = z_pri_all["M01"]

        an_pri = _quad_prism_metrics(Z_cur, Z_prev, Z_m01, dx, dy)
        an_sec = _quad_prism_metrics(z_sec_all[code], z_sec_all[prev_code], z_sec_all["M01"], dx, dy)

        pit_diff = np.abs(Z_cur[4:-4, 4:-4] - z_sec_all[code][4:-4, 4:-4])
        inter_mae = round(float(np.mean(pit_diff)), 3)

        mid_v = an_pri["cum_net_excavated_m3"]
        spread_half = max(abs(mid_v - an_sec["cum_net_excavated_m3"]), abs(mid_v) * (LAB_VOL_ERR_FLOOR_PCT / 100.0))
        ci_lo = round(max(0.0, mid_v - spread_half), 1)
        ci_hi = round(mid_v + spread_half, 1)
        ci_pct = round((spread_half / max(abs(mid_v), 1.0)) * 100.0, 1) if m_idx > 1 else 0.0

        if m_idx > 1:
            prev_cum = milestones_out[-1]["cum_net_excavated_m3"]
            d_cum = mid_v - prev_cum
            d_wk = an_pri["weekly_cut_m3"] - an_pri["weekly_fill_m3"]
            assert abs(d_cum - d_wk) < 0.5, f"Mass conservation failed on {code}: {d_cum} vs {d_wk}"

        anc_entry = anchors.get(code, {})
        w_n = float(anc_entry.get("north_z_m", 0.0))
        w_ws = float(anc_entry.get("west_south_z_m", 0.0))
        deck_vis = bool(anc_entry.get("concrete_deck_visible", False))

        heatmap_gcs_key = f"frames/{zid}/milestone_{m_idx:02d}_dem_diff.png"
        heatmap_media_url = f"/media/{heatmap_gcs_key}"
        scratch_png = Path(settings.SCRATCH_DIR) / heatmap_gcs_key

        row_obj = {
            "zone_id": zid,
            "milestone_index": m_idx,
            "code": code,
            "date": m_entry["date"],
            "phase": m_entry["phase"],
            **an_pri,
            "ci_low_m3": ci_lo,
            "ci_high_m3": ci_hi,
            "ci_pct": ci_pct,
            "depthpro_cum_net_m3": an_sec["cum_net_excavated_m3"],
            "inter_model_pit_mae_m": inter_mae,
            "wall_toe_north_z_m": round(w_n, 2),
            "wall_toe_west_south_z_m": round(w_ws, 2),
            "concrete_deck_visible": deck_vis,
            "heatmap_gcs_key": heatmap_gcs_key,
            "heatmap_media_url": heatmap_media_url,
            "calibration_mode": "moge2_solvepnp_wall_toe_no_lidar",
            "frontend_strata_metrics": m_entry.get("frontend_strata_metrics", {}),
        }
        _render_dem_diff_heatmap(clean_paths[code], Z_cur, Z_prev, cal, row_obj, scratch_png)
        heatmap_paths.append((heatmap_gcs_key, scratch_png))
        milestones_out.append(row_obj)

    run_payload = {
        "zone_id": zid,
        "calibration_mode": "moge2_solvepnp_wall_toe_no_lidar",
        "calibration_disclosure": "Optical DEM Estimate anchored to 0.016 px solvePnP retaining-wall geometry (No site LiDAR or CAD survey).",
        "primary_depth_model": manifest.get("primary_depth_model", "Ruicheng/moge-2-vitl-normal"),
        "secondary_ci_model": manifest.get("secondary_ci_model", "apple/DepthPro-hf"),
        "site_width_x_m": site_w,
        "site_length_y_m": site_l,
        "site_area_m2": float(dims["area_m2"]),
        "base_datum_z_m": BASE_DATUM_Z,
        "camera_reproj_rmse_px": float(cal.get("anchor_reproj_rmse_px", 0.016)),
        "benchmark_summary": {
            "winning_model_id": bm.get("winning_model_id"),
            "winning_label": bm.get("winning_label"),
            "winning_composite_score": bm.get("winning_composite_score"),
            "leaderboard": bm.get("leaderboard", []),
        },
        "updated_at": _now_iso(),
    }

    _STAGED_RUNS[zid] = {
        "run": run_payload,
        "milestones": milestones_out,
        "heatmap_paths": heatmap_paths,
    }
    return {
        "zone_id": zid,
        "milestones_computed": len(milestones_out),
        "peak_cum_net_m3": max(m["cum_net_excavated_m3"] for m in milestones_out),
        "final_m11_cum_net_m3": milestones_out[-1]["cum_net_excavated_m3"],
        "final_m11_ci_m3": [milestones_out[-1]["ci_low_m3"], milestones_out[-1]["ci_high_m3"]],
        "heatmaps_rendered": len(heatmap_paths),
        "mass_conservation_passed": True,
    }


def audit_staged_milestone(zone_id: str, milestone: int) -> dict:
    """Runs physical sanity checks on a staged milestone before cloud publish."""
    zid = zone_id.strip().lower()
    staged = _STAGED_RUNS.get(zid)
    if not staged:
        return {"error": f"No staged DEM differencing run for zone '{zid}'. Call run_dem_differencing first."}
    rows = staged["milestones"]
    cur = next((r for r in rows if r["milestone_index"] == milestone), None)
    if cur is None:
        return {"error": f"Milestone {milestone} not found (expected 1..11)."}

    warnings = []
    if milestone > 1:
        prev = next(r for r in rows if r["milestone_index"] == milestone - 1)
        d_cum = cur["cum_net_excavated_m3"] - prev["cum_net_excavated_m3"]
        d_wk = cur["weekly_cut_m3"] - cur["weekly_fill_m3"]
        if abs(d_cum - d_wk) >= 0.5:
            warnings.append(f"Mass conservation delta {d_cum:.2f} vs {d_wk:.2f}")
        if milestone <= 9 and d_cum < -50.0:
            warnings.append(f"Unexpected excavation inversion during active dig phase: {d_cum:.1f} m3")
    if cur["ci_pct"] > 35.0:
        warnings.append(f"High inter-model spread: ±{cur['ci_pct']:.1f}%")

    return {
        "zone_id": zid,
        "milestone": milestone,
        "code": cur["code"],
        "status": "PASS" if not warnings else "WARNING",
        "warnings": warnings,
        "weekly_cut_m3": cur["weekly_cut_m3"],
        "weekly_fill_m3": cur["weekly_fill_m3"],
        "cum_net_excavated_m3": cur["cum_net_excavated_m3"],
        "ci_band_m3": [cur["ci_low_m3"], cur["ci_high_m3"]],
        "concrete_deck_visible": cur["concrete_deck_visible"],
        "wall_toe_north_z_m": cur["wall_toe_north_z_m"],
        "wall_toe_west_south_z_m": cur["wall_toe_west_south_z_m"],
    }


def publish_staged_to_cloud(zone_id: str, confirm_sync: bool) -> dict:
    """Uploads all 11 2D DEM heatmaps to GCS and upserts run + milestones into Supabase."""
    if not confirm_sync:
        return {"published": False, "reason": "confirm_sync was false"}
    zid = zone_id.strip().lower()
    staged = _STAGED_RUNS.get(zid)
    if not staged:
        return {"error": f"No staged DEM differencing run for zone '{zid}'. Call run_dem_differencing first."}

    uploaded_keys = []
    for gcs_key, local_png in staged["heatmap_paths"]:
        if not local_png.exists():
            raise FileNotFoundError(f"Staged heatmap missing at {local_png}")
        media_store.upload(local_png)  # Uploads to GCS and removes ephemeral scratch file!
        uploaded_keys.append(gcs_key)

    db = supabase_client()
    rows_to_upsert = [
        {"cache_key": _run_cache_key(zid), "narrative": staged["run"]},
    ]
    for m in staged["milestones"]:
        rows_to_upsert.append({
            "cache_key": _milestone_cache_key(zid, int(m["milestone_index"])),
            "narrative": m,
        })
    db.table("insight_narratives").upsert(rows_to_upsert).execute()

    return {
        "published": True,
        "zone_id": zid,
        "supabase_rows_upserted": len(rows_to_upsert),
        "gcs_heatmaps_uploaded": len(uploaded_keys),
        "sample_media_url": staged["milestones"][-1]["heatmap_media_url"],
    }


# ---------------------------------------------------------------------------
# Strict Cloud-Only Runtime Reader (Zero Local Fallback)
# ---------------------------------------------------------------------------
def get_volumetrics(zone_id: str = "huntington") -> dict:
    """
    Reads volumetric run + all milestone rows strictly from Supabase `insight_narratives`.
    Raises VolumetricsNotBuilt (HTTP 503) if missing — zero local fallback.
    """
    zid = zone_id.strip().lower()
    db = supabase_client()
    run_key = _run_cache_key(zid)
    ms_prefix = f"{MILESTONE_KEY_PREFIX}{zid}:"

    run_rows = db.table("insight_narratives").select("narrative").eq("cache_key", run_key).execute().data
    if not run_rows:
        raise VolumetricsNotBuilt(
            f"Volumetric DEM data for zone '{zid}' has not been built in Supabase yet. "
            f"Run scripts/run_adk_soilworks_pipeline.py to compute and publish."
        )

    ms_rows = (
        db.table("insight_narratives")
        .select("cache_key,narrative")
        .like("cache_key", f"{ms_prefix}%")
        .order("cache_key")
        .execute()
        .data
    )
    if not ms_rows:
        raise VolumetricsNotBuilt(
            f"Volumetric milestone rows for zone '{zid}' are missing in Supabase."
        )

    milestones = sorted((r["narrative"] for r in ms_rows), key=lambda m: int(m["milestone_index"]))
    run_meta = dict(run_rows[0]["narrative"])
    run_meta["milestones"] = milestones
    return run_meta
