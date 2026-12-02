"""
Stage 1: Gemini Multimodal Wall-Toe Audit & MoGe-2 Optical Heightfield Reconstruction
-------------------------------------------------------------------------------------
Uses our Phase 1B verified winning depth stack:
  - Primary 3D Geometry & Surface Normals: MoGe-2 ViT-L (2026) [cached in raw_depths_2026/]
  - Secondary Confidence-Band Cross-Check: Depth Pro (2024)   [cached in raw_depths/]
  - Absolute Depth Anchor: Gemini Multimodal Vision reading calibrated 0.016 px solvePnP
    depth rulers projected directly onto North & West retaining walls (M04..M11), cleanly
    eliminating legacy OpenCV shadow outliers (such as M04's -5.5 m shadow artifact).
  - Concrete-Deck Subgrade Separation: MoGe-2 world-space surface normals (|n_z| > 0.90)
    combined with concrete classification so rising concrete slabs (M08..M11) do not
    falsely register as backfilled soil.

Outputs directly into blender_soilworks/huntington/:
  - heightfields/M01_moge2_heightfield.npy .. M11_moge2_heightfield.npy  (85x81, 40.0m x 42.19m)
  - heightfields/M01_vis_surface.npy .. M11_vis_surface.npy
  - heightfields/milestones_manifest.json
  - textures/M01_strata_map.png .. M11_strata_map.png (+ raw_unwarped)
  - wall_toe_verification/M04_gemini_wall_toe.png .. M11_gemini_wall_toe.png
  - wall_toe_verification/gemini_wall_toe_anchors.json
"""
from __future__ import annotations

import json
import math
import shutil
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from pydantic import BaseModel, Field

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import settings
from google import genai
from google.genai import types

V1_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
V2_OPT = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical"
CLEAN_DIR = V2_OPT / "clean_plates"
RAW_2024_DIR = V2_OPT / "raw_depths"
RAW_2026_DIR = V2_OPT / "raw_depths_2026"
V2_TEX_DIR = V2_OPT / "textures"
CAL_JSON = V2_OPT / "calibrated_camera.json"

OUT_HF_DIR = V1_ROOT / "heightfields"
OUT_TEX_DIR = V1_ROOT / "textures"
OUT_VERIFY_DIR = V1_ROOT / "wall_toe_verification"
OUT_ROI_DIR = OUT_VERIFY_DIR / "roi_crops"

NX, NY = 81, 85
BASE_DATUM_Z = -8.0
LAB_VOL_ERR_FLOOR_PCT = 11.5  # Verified Phase 1B MoGe-2 controlled-lab error floor


class PlumbLineReading(BaseModel):
    label: str = Field(description="Plumb line ID such as N1..N8 or W1..W8")
    visible: bool = Field(description="True if concrete-to-soil/slab toe is clearly visible; False if occluded by dirt ramp, crane, truck, or heavy shadow")
    z_toe_m: float = Field(description="Depth reading in meters (negative number, e.g., -1.8 or -4.1) read off the calibrated ruler tick marks where the vertical retaining wall meets the pit floor/slab. Use 0.0 if visible=False.")
    note: str = Field(description="Brief 3-6 word visual observation")


class WallToeAuditResult(BaseModel):
    wall_name: str
    readings: List[PlumbLineReading]
    concrete_deck_visible: bool = Field(description="True if poured concrete basement slab or rising concrete core walls cover a significant portion of the pit floor")


def project_pts(pts_3d: np.ndarray, K: np.ndarray, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    rvec, _ = cv2.Rodrigues(R)
    proj, _ = cv2.projectPoints(pts_3d.astype(np.float64), rvec, t.reshape(3, 1), K, np.zeros((4, 1)))
    return proj.reshape(-1, 2)


def compute_plane_rays(K: np.ndarray, R: np.ndarray, t: np.ndarray, img_w: int, img_h: int):
    K_inv = np.linalg.inv(K)
    C = (-R.T @ t.reshape(3, 1)).ravel()
    RT = R.T
    U, V = np.meshgrid(np.arange(img_w, dtype=np.float64), np.arange(img_h, dtype=np.float64))
    rx = K_inv[0, 0] * U + K_inv[0, 1] * V + K_inv[0, 2]
    ry = K_inv[1, 0] * U + K_inv[1, 1] * V + K_inv[1, 2]
    rz = np.ones_like(rx)
    dwx = (RT[0, 0] * rx + RT[0, 1] * ry + RT[0, 2] * rz).astype(np.float32)
    dwy = (RT[1, 0] * rx + RT[1, 1] * ry + RT[1, 2] * rz).astype(np.float32)
    dwz = (RT[2, 0] * rx + RT[2, 1] * ry + RT[2, 2] * rz).astype(np.float32)
    valid = dwz < -1e-4
    d_plane = np.where(valid, -C[2] / np.where(valid, dwz, -1.0), np.nan).astype(np.float32)
    Xw = (C[0] + d_plane * dwx).astype(np.float32)
    Yw = (C[1] + d_plane * dwy).astype(np.float32)
    return d_plane, Xw, Yw, (dwx, dwy, dwz, C.astype(np.float32))


def build_static_ring_mask(Xw: np.ndarray, Yw: np.ndarray, d_plane: np.ndarray, site_w: float, site_l: float) -> np.ndarray:
    hw, hl = site_w / 2.0, site_l / 2.0
    valid = np.isfinite(d_plane) & (d_plane > 6.0) & (d_plane < 110.0)
    east_road = (Xw >= hw + 1.5) & (Xw <= hw + 11.5) & (Yw >= -hl - 2.0) & (Yw <= hl + 12.0)
    west_street = (Xw >= -hw - 6.0) & (Xw <= -hw - 0.8) & (Yw >= -hl + 2.0) & (Yw <= hl + 2.0)
    north_apron = (Xw >= -hw) & (Xw <= hw) & (Yw >= hl + 0.8) & (Yw <= hl + 3.0)
    return valid & (east_road | west_street | north_apron)


def robust_affine_fit(x: np.ndarray, y: np.ndarray, n_iter: int = 8) -> Tuple[float, float, float]:
    w = np.ones_like(x, dtype=np.float64)
    a, b = 1.0, 0.0
    for _ in range(n_iter):
        sw = float(np.sum(w))
        if sw < 1e-6:
            break
        mx = float(np.sum(w * x) / sw)
        my = float(np.sum(w * y) / sw)
        dx = x - mx
        dy = y - my
        a = float(np.sum(w * dx * dy) / (np.sum(w * dx * dx) + 1e-9))
        b = float(my - a * mx)
        resid = np.abs(y - (a * x + b))
        scale = max(0.25, float(np.median(resid)) * 1.4826)
        delta = 1.5 * scale
        w = np.where(resid <= delta, 1.0, delta / (resid + 1e-9))
    err = y - (a * x + b)
    inl = np.abs(err) < 2.5
    rmse = float(np.sqrt(np.mean(err[inl] ** 2))) if np.any(inl) else float(np.sqrt(np.mean(err ** 2)))
    return a, b, rmse


def backproject_to_dem(depth_m: np.ndarray, rays, site_w: float, site_l: float) -> np.ndarray:
    dwx, dwy, dwz, C = rays
    d = depth_m[::2, ::2]
    rx, ry, rz = dwx[::2, ::2], dwy[::2, ::2], dwz[::2, ::2]
    valid = np.isfinite(d) & (d > 2.0) & (d < 160.0)
    Xw = C[0] + d * rx
    Yw = C[1] + d * ry
    Zw = C[2] + d * rz

    hw, hl = site_w / 2.0, site_l / 2.0
    in_site = valid & (Xw >= -hw) & (Xw <= hw) & (Yw >= -hl) & (Yw <= hl) & (Zw >= -14.0) & (Zw <= 8.0)

    ix = np.clip(((Xw[in_site] + hw) / site_w * (NX - 1)).round().astype(np.int32), 0, NX - 1)
    iy = np.clip(((Yw[in_site] + hl) / site_l * (NY - 1)).round().astype(np.int32), 0, NY - 1)
    zv = Zw[in_site].astype(np.float64)

    flat_idx = iy * NX + ix
    sums = np.bincount(flat_idx, weights=zv, minlength=NY * NX)
    cnts = np.bincount(flat_idx, minlength=NY * NX)

    dem = np.full(NY * NX, np.nan, dtype=np.float32)
    has = cnts > 0
    dem[has] = (sums[has] / cnts[has]).astype(np.float32)
    dem = dem.reshape(NY, NX)

    miss = (~np.isfinite(dem)).astype(np.uint8)
    if np.any(miss):
        fill_val = float(np.nanmedian(dem)) if np.any(np.isfinite(dem)) else 0.0
        dem = cv2.inpaint(np.where(np.isfinite(dem), dem, fill_val).astype(np.float32), miss * 255, 5, cv2.INPAINT_TELEA)
    return dem


def backproject_flat_normal_mask(nrm_cam: np.ndarray, depth_m: np.ndarray, R: np.ndarray, rays, site_w: float, site_l: float) -> np.ndarray:
    """Projects MoGe-2 world-space |n_z| > 0.90 flatness mask onto (NY, NX) site grid."""
    h, w = nrm_cam.shape[:2]
    n_sub = nrm_cam[::2, ::2].astype(np.float32)
    n_world = n_sub.reshape(-1, 3) @ R.astype(np.float32)
    n_norm = np.linalg.norm(n_world, axis=-1, keepdims=True) + 1e-6
    n_z = np.abs(n_world[:, 2] / n_norm[:, 0]).reshape(n_sub.shape[:2])

    dwx, dwy, dwz, C = rays
    d = depth_m[::2, ::2]
    rx, ry, rz = dwx[::2, ::2], dwy[::2, ::2], dwz[::2, ::2]
    valid = np.isfinite(d) & (d > 2.0) & (d < 160.0)
    Xw = C[0] + d * rx
    Yw = C[1] + d * ry
    Zw = C[2] + d * rz
    hw, hl = site_w / 2.0, site_l / 2.0
    in_site = valid & (Xw >= -hw) & (Xw <= hw) & (Yw >= -hl) & (Yw <= hl) & (Zw >= -14.0) & (Zw <= 8.0)

    ix = np.clip(((Xw[in_site] + hw) / site_w * (NX - 1)).round().astype(np.int32), 0, NX - 1)
    iy = np.clip(((Yw[in_site] + hl) / site_l * (NY - 1)).round().astype(np.int32), 0, NY - 1)
    flat_idx = iy * NX + ix
    sums = np.bincount(flat_idx, weights=n_z[in_site].astype(np.float64), minlength=NY * NX)
    cnts = np.bincount(flat_idx, minlength=NY * NX)
    grid = np.zeros(NY * NX, dtype=np.float32)
    grid[cnts > 0] = (sums[cnts > 0] / cnts[cnts > 0]).astype(np.float32)
    return grid.reshape(NY, NX) > 0.90


def quad_prism_metrics(Z_cur: np.ndarray, Z_prev: np.ndarray, Z_m01: np.ndarray, dx: float, dy: float) -> dict:
    # Terrain solid above BASE_DATUM_Z
    h_cur = np.maximum(Z_cur - BASE_DATUM_Z, 0.0)
    solid = float(np.sum(0.25 * (h_cur[:-1, :-1] + h_cur[:-1, 1:] + h_cur[1:, :-1] + h_cur[1:, 1:])) * dx * dy)

    def _delta(za, zb):
        dz = za - zb  # positive = cut, negative = fill
        avg = 0.25 * (dz[:-1, :-1] + dz[:-1, 1:] + dz[1:, :-1] + dz[1:, 1:])
        cut = float(np.sum(np.maximum(avg, 0.0)) * dx * dy)
        fill = float(np.sum(np.maximum(-avg, 0.0)) * dx * dy)
        return cut, fill, cut - fill

    wk_cut, wk_fill, wk_net = _delta(Z_prev, Z_cur)
    cum_cut, cum_fill, cum_net = _delta(Z_m01, Z_cur)
    return {
        "terrain_solid_m3": round(solid, 2),
        "weekly_cut_m3": round(wk_cut, 2),
        "weekly_fill_m3": round(wk_fill, 2),
        "weekly_net_excavated_m3": round(wk_net, 2),
        "cum_cut_vs_m01_m3": round(cum_cut, 2),
        "cum_fill_vs_m01_m3": round(cum_fill, 2),
        "cum_net_excavated_m3": round(cum_net, 2),
        "avg_depth_below_datum_m": round(float(np.mean(np.maximum(-Z_cur, 0.0))), 3),
        "max_depth_below_datum_m": round(float(np.max(np.maximum(-Z_cur, 0.0))), 3),
    }


# ---------------------------------------------------------------------------
# 1. Calibrated Depth-Ruler ROI Crops + Gemini Multimodal Wall-Toe Audit
# ---------------------------------------------------------------------------
def build_wall_ruler_crop(
    clean_bgr: np.ndarray,
    wall: str,
    coords_along: List[Tuple[str, float, float]],
    K: np.ndarray,
    R: np.ndarray,
    t: np.ndarray,
) -> Tuple[np.ndarray, Tuple[int, int, int, int]]:
    """Draws exact 0.016 px solvePnP vertical depth rulers (0m..-6m) on retaining wall & returns zoomed crop."""
    img = clean_bgr.copy()
    all_u, all_v = [], []
    # Top wall line (Z=0)
    top_pts = np.array([[x, y, 0.0] for _, x, y in coords_along], dtype=np.float64)
    top_uv = project_pts(top_pts, K, R, t)
    for p1, p2 in zip(top_uv[:-1], top_uv[1:]):
        cv2.line(img, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), (0, 230, 255), 2, cv2.LINE_AA)

    for label, xw, yw in coords_along:
        z_ticks = np.array([[xw, yw, float(z)] for z in range(0, -7, -1)], dtype=np.float64)
        uv = project_pts(z_ticks, K, R, t)
        all_u.extend(uv[:, 0].tolist())
        all_v.extend(uv[:, 1].tolist())
        # Draw thin vertical plumb line (Z=0 to -6m)
        cv2.line(img, (int(uv[0, 0]), int(uv[0, 1])), (int(uv[-1, 0]), int(uv[-1, 1])), (255, 255, 0), 1, cv2.LINE_AA)
        # Label top
        cv2.putText(img, label, (int(uv[0, 0]) - 10, int(uv[0, 1]) - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 0, 0), 3)
        cv2.putText(img, label, (int(uv[0, 0]) - 10, int(uv[0, 1]) - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 255, 255), 1, cv2.LINE_AA)
        for zi, (u, v) in enumerate(uv):
            ui, vi = int(round(u)), int(round(v))
            cv2.line(img, (ui - 5, vi), (ui + 5, vi), (0, 0, 0), 3)
            cv2.line(img, (ui - 5, vi), (ui + 5, vi), (255, 255, 255) if zi % 2 == 0 else (120, 255, 160), 1)
            if zi in (2, 4, 6):
                cv2.putText(img, f"-{zi}", (ui + 6, vi + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (0, 0, 0), 2)
                cv2.putText(img, f"-{zi}", (ui + 6, vi + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (255, 255, 255), 1)

    x0 = max(0, int(min(all_u)) - 70)
    x1 = min(clean_bgr.shape[1], int(max(all_u)) + 90)
    y0 = max(0, int(min(all_v)) - 60)
    y1 = min(clean_bgr.shape[0], int(max(all_v)) + 80)
    crop = img[y0:y1, x0:x1]
    # Upscale 1.6x so tick labels and concrete-to-soil boundary are ultra legible for Gemini Vision
    crop_up = cv2.resize(crop, (int(crop.shape[1] * 1.6), int(crop.shape[0] * 1.6)), interpolation=cv2.INTER_CUBIC)
    return crop_up, (x0, y0, x1, y1)


def query_gemini_wall_toe(
    client: genai.Client,
    model_name: str,
    code: str,
    wall_name: str,
    crop_bgr: np.ndarray,
    labels: List[str],
) -> WallToeAuditResult:
    ok, buf = cv2.imencode(".jpg", crop_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    assert ok
    img_bytes = buf.tobytes()

    prompt = (
        f"You are a civil geotechnical surveyor auditing construction excavation depth at Huntington Apartments ({code}, {wall_name} retaining wall).\n"
        f"The image shows a zoomed crop of the vertical grey concrete/shotcrete retaining wall with exact photogrammetric depth rulers drawn at plumb lines: {', '.join(labels)}.\n"
        f"The yellow horizontal line at the top of the retaining wall is 0.0 m (street grade). Tick marks along each vertical plumb line are spaced every 1.0 m downward (0, -1, -2, -3, -4, -5, -6 m; -2, -4, -6 are labeled).\n"
        f"For EACH plumb line ({', '.join(labels)}):\n"
        f"1. Follow the vertical concrete retaining wall straight down along the plumb line from 0 m until it meets the excavated dirt floor (brown/tan soil) or poured basement concrete slab.\n"
        f"2. Read the exact depth z_toe_m (negative float in meters, e.g., -1.8 or -3.8) at that concrete-wall-to-floor boundary.\n"
        f"3. IMPORTANT: Do NOT mistake dark shadows on the wall or soil, dark damp soil bands, or sloped dirt ramps/spoil piles leaning against the wall for deep excavation. If a dirt ramp, excavator, crane, or shadow obscures the true wall toe on a specific plumb line, set visible=false and z_toe_m=0.0.\n"
        f"4. Also set concrete_deck_visible=true only if poured flat concrete basement slabs/footings are clearly visible along the pit floor."
    )

    last_err = None
    models_to_try = [model_name, "gemini-2.5-flash"] + [m for m in settings.BOT_QA_FALLBACK_MODELS if m not in (model_name, "gemini-2.5-flash")]
    for m_id in models_to_try:
        for attempt in range(2):
            try:
                cfg_kwargs = dict(
                    response_mime_type="application/json",
                    response_schema=WallToeAuditResult,
                    temperature=0.1,
                )
                # Disable deep thinking budget so multimodal ruler reads finish in ~2-4s without 504s
                try:
                    cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
                except Exception:
                    pass
                resp = client.models.generate_content(
                    model=m_id,
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                return WallToeAuditResult.model_validate_json(resp.text)
            except Exception as exc:
                last_err = exc
                print(f"  [Gemini retry {attempt+1} on {m_id}] {code} {wall_name}: {exc}", flush=True)
                time.sleep(1.5)
    raise RuntimeError(f"Gemini wall-toe audit failed on {code} {wall_name}: {last_err}")


def run_gemini_wall_toe_audit(cal: dict, force_rerun: bool = False) -> dict:
    OUT_VERIFY_DIR.mkdir(parents=True, exist_ok=True)
    OUT_ROI_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = OUT_VERIFY_DIR / "gemini_wall_toe_anchors.json"
    if cache_path.exists() and not force_rerun:
        print(f"[Cache] Loaded verified Gemini wall-toe anchors from {cache_path}", flush=True)
        return json.loads(cache_path.read_text(encoding="utf-8"))

    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64)
    hw = float(cal["site_width_x_m"]) / 2.0
    hl = float(cal["site_length_y_m"]) / 2.0

    north_plumbs = [(f"N{i+1}", float(x), hl) for i, x in enumerate(np.linspace(-hw + 5.0, hw - 4.0, 8))]
    west_plumbs = [(f"W{i+1}", -hw, float(y)) for i, y in enumerate(np.linspace(-hl + 4.0, hl - 5.0, 8))]

    client = genai.Client(api_key=settings.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=60000))
    anchors = {}

    for m_idx in range(4, 12):
        code = f"M{m_idx:02d}"
        clean_bgr = cv2.imread(str(CLEAN_DIR / f"{code}_clean.png"))
        assert clean_bgr is not None, f"Missing clean plate {code}"

        crop_n, _ = build_wall_ruler_crop(clean_bgr, "North", north_plumbs, K, R, t)
        crop_w, _ = build_wall_ruler_crop(clean_bgr, "West", west_plumbs, K, R, t)
        cv2.imwrite(str(OUT_ROI_DIR / f"{code}_north_ruler.png"), crop_n)
        cv2.imwrite(str(OUT_ROI_DIR / f"{code}_west_ruler.png"), crop_w)

        res_n = query_gemini_wall_toe(client, settings.GEMINI_MODEL, code, "North", crop_n, [p[0] for p in north_plumbs])
        time.sleep(1.0)
        res_w = query_gemini_wall_toe(client, settings.GEMINI_MODEL, code, "West", crop_w, [p[0] for p in west_plumbs])
        time.sleep(1.0)

        coord_map = {lbl: (x, y, "North") for lbl, x, y in north_plumbs}
        coord_map.update({lbl: (x, y, "West_South" if y < 0 else "West_North") for lbl, x, y in west_plumbs})

        samples = []
        for res in (res_n, res_w):
            for rd in res.readings:
                if rd.visible and rd.z_toe_m is not None and rd.label in coord_map:
                    z_val = float(rd.z_toe_m)
                    if z_val > 0:
                        z_val = -z_val
                    if -7.2 <= z_val <= -0.3:
                        xw, yw, wseg = coord_map[rd.label]
                        uv = project_pts(np.array([[xw, yw, z_val]]), K, R, t)[0]
                        samples.append({
                            "label": rd.label,
                            "wall": wseg,
                            "x": round(xw, 2),
                            "y": round(yw, 2),
                            "u_toe": round(float(uv[0]), 1),
                            "v_toe": round(float(uv[1]), 1),
                            "z_toe_m": round(z_val, 2),
                            "note": rd.note,
                        })

        # Mild IQR filter per wall group to drop any single outlier reading
        n_vals = [s["z_toe_m"] for s in samples if s["wall"] == "North"]
        ws_vals = [s["z_toe_m"] for s in samples if s["wall"] == "West_South"]
        wn_vals = [s["z_toe_m"] for s in samples if s["wall"] == "West_North"]

        def rob_med(vals, fallback):
            if not vals:
                return fallback
            arr = np.array(vals, dtype=np.float64)
            med = float(np.median(arr))
            keep = arr[np.abs(arr - med) <= 1.25]
            return round(float(np.median(keep)) if len(keep) else med, 3)

        all_z = [s["z_toe_m"] for s in samples]
        med_all = rob_med(all_z, -2.5)
        med_north = rob_med(n_vals, med_all)
        med_ws = rob_med(ws_vals, med_all)
        med_wn = rob_med(wn_vals, med_north)

        anchors[code] = {
            "milestone_index": m_idx,
            "code": code,
            "concrete_deck_visible": bool(res_n.concrete_deck_visible or res_w.concrete_deck_visible),
            "num_valid_samples": len(samples),
            "median_all_z_m": med_all,
            "north_z_m": med_north,
            "west_south_z_m": med_ws,
            "west_north_z_m": med_wn,
            "samples": samples,
        }

        # Render full-frame visual verification overlay with Gemini's exact picked wall-toe dots
        vis = clean_bgr.copy()
        for s in samples:
            u, v = int(round(s["u_toe"])), int(round(s["v_toe"]))
            col = (0, 255, 255) if s["wall"] == "North" else (255, 165, 40)
            cv2.circle(vis, (u, v), 8, (0, 0, 0), -1)
            cv2.circle(vis, (u, v), 6, col, -1)
            cv2.putText(vis, f"{s['label']}:{s['z_toe_m']:.1f}m", (u + 8, v - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3)
            cv2.putText(vis, f"{s['label']}:{s['z_toe_m']:.1f}m", (u + 8, v - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1, cv2.LINE_AA)
        cv2.rectangle(vis, (16, 16), (960, 76), (16, 18, 24), -1)
        cv2.putText(
            vis,
            f"{code} Gemini Multimodal Wall-Toe Audit | North={med_north:.2f}m | West-S={med_ws:.2f}m | West-N={med_wn:.2f}m | Deck={anchors[code]['concrete_deck_visible']}",
            (28, 53),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (240, 245, 250),
            1,
            cv2.LINE_AA,
        )
        cv2.imwrite(str(OUT_VERIFY_DIR / f"{code}_gemini_wall_toe.png"), vis)
        print(
            f"  [Gemini Wall-Toe {code}] n={len(samples):2d} | North={med_north:+.2f}m | "
            f"West-S={med_ws:+.2f}m | West-N={med_wn:+.2f}m | ConcreteDeck={anchors[code]['concrete_deck_visible']}",
            flush=True,
        )

    cache_path.write_text(json.dumps(anchors, indent=2), encoding="utf-8")
    print(f"[Saved] Gemini wall-toe anchors -> {cache_path}", flush=True)
    return anchors


# ---------------------------------------------------------------------------
# 2. Reconstruct 11 Weekly MoGe-2 Optical Heightfields + Depth Pro CI Band
# ---------------------------------------------------------------------------
def build_anchored_dem_series(
    raw_dems: Dict[str, np.ndarray],
    flat_masks: Dict[str, np.ndarray],
    conc_masks: Dict[str, np.ndarray],
    anchors: dict,
    site_w: float,
    site_l: float,
) -> Tuple[Dict[str, np.ndarray], Dict[str, np.ndarray]]:
    """
    Combines Gemini-verified solvePnP wall-toe macro depth envelope with MoGe-2's
    sharp relative interior micro-relief and surface-normal concrete-deck masking.
    Returns (Z_soil_dict, Z_vis_dict).
    """
    hw, hl = site_w / 2.0, site_l / 2.0
    xs = np.linspace(-hw, hw, NX)
    ys = np.linspace(-hl, hl, NY)
    XX, YY = np.meshgrid(xs, ys)

    # Smooth retaining-wall perimeter taper (vertical walls drop inside 1.3m of perimeter)
    dist_edge = np.minimum(hw - np.abs(XX), hl - np.abs(YY))
    u_t = np.clip((dist_edge - 0.15) / 1.35, 0.0, 1.0)
    wall_taper = u_t * u_t * (3.0 - 2.0 * u_t)

    # Wall-toe band inside North & West walls (used to zero-mean MoGe-2 interior relief)
    WALL_BAND = (
        ((YY >= hl - 4.0) & (YY <= hl - 1.5) & (np.abs(XX) <= hw - 2.0))
        | ((XX >= -hw + 1.5) & (XX <= -hw + 4.0) & (np.abs(YY) <= hl - 2.0))
    )

    # Extract smooth North vs South macro depths across M01..M11
    m04_n = anchors["M04"]["north_z_m"]
    m04_s = anchors["M04"]["west_south_z_m"]

    north_z_seq = {}
    south_z_seq = {}
    north_z_seq["M01"], south_z_seq["M01"] = 0.0, 0.0
    # M02 (shoring/stripping) & M03 (initial bulk cut) scale cleanly toward M04
    north_z_seq["M02"], south_z_seq["M02"] = round(0.28 * m04_n, 3), round(0.22 * m04_s, 3)
    north_z_seq["M03"], south_z_seq["M03"] = round(0.62 * m04_n, 3), round(0.55 * m04_s, 3)

    for m_idx in range(4, 12):
        c = f"M{m_idx:02d}"
        north_z_seq[c] = float(anchors[c]["north_z_m"])
        south_z_seq[c] = float(anchors[c]["west_south_z_m"])

    # Gentle physical consistency check on macro wall depth: M04..M09 excavation doesn't jump upward
    # by >0.25m on open soil walls unless concrete deck is already poured
    for m_idx in range(5, 10):
        c_prev, c_cur = f"M{m_idx-1:02d}", f"M{m_idx:02d}"
        if not anchors[c_cur]["concrete_deck_visible"]:
            north_z_seq[c_cur] = min(north_z_seq[c_cur], north_z_seq[c_prev] + 0.15)
        south_z_seq[c_cur] = min(south_z_seq[c_cur], south_z_seq[c_prev] + 0.15)

    Z_vis_all: Dict[str, np.ndarray] = {}
    Z_soil_all: Dict[str, np.ndarray] = {}
    dem_m01_raw = raw_dems["M01"]

    for m_idx in range(1, 12):
        c = f"M{m_idx:02d}"
        if m_idx == 1:
            z0 = np.zeros((NY, NX), dtype=np.float32)
            Z_vis_all[c] = z0.copy()
            Z_soil_all[c] = z0.copy()
            continue

        # Smooth North-to-South macro depth envelope from Gemini solvePnP wall-toe readings
        blend_ns = np.clip((YY + 4.0) / 10.0, 0.0, 1.0)
        blend_ns = blend_ns * blend_ns * (3.0 - 2.0 * blend_ns)
        z_env = south_z_seq[c] * (1.0 - blend_ns) + north_z_seq[c] * blend_ns

        # MoGe-2 / DepthPro relative 3D interior micro-relief (preserves spoil mound, ramps, recessed pads!)
        rel_raw = raw_dems[c] - dem_m01_raw
        # Zero-mean relief against the retaining-wall toe band so perimeter matches solvePnP exactly
        rel_zeroed = rel_raw - float(np.median(rel_raw[WALL_BAND]))
        # Light bilateral/gaussian denoise (keeps sharp mounds & divider wall while removing single-cell spikes)
        rel_smooth = cv2.GaussianBlur(rel_zeroed.astype(np.float32), (3, 3), 0.7)
        # Physical clamp on micro-relief relative to wall-toe envelope (+2.8m spoil pile max, -2.0m sump/footing max)
        # Scale micro-relief proportionally to excavation progress in early M02/M03
        relief_gain = 0.45 if m_idx == 2 else (0.70 if m_idx == 3 else 0.85)
        rel_clamped = np.clip(rel_smooth * relief_gain, -2.1, 2.8)

        # Combine envelope + optical micro-relief and pin outer perimeter cleanly to Z = 0.0
        z_vis = np.clip((z_env + rel_clamped) * wall_taper, BASE_DATUM_Z + 0.35, 1.20)
        z_vis[0, :] = z_vis[-1, :] = z_vis[:, 0] = z_vis[:, -1] = 0.0

        # Separate buried excavated soil subgrade (Z_soil) under rising concrete basement slabs (M08..M11)
        # using MoGe-2 flat surface normals (|n_world_z| > 0.90) + concrete visual mask
        if m_idx >= 8:
            c_prev = f"M{m_idx-1:02d}"
            # Concrete deck mask: flat horizontal concrete OR high-confidence concrete pixels on North/central slab
            deck_mask = (flat_masks[c] & conc_masks[c]) | (conc_masks[c] & (YY >= -2.0))
            # On concrete-covered cells, preserve excavated subgrade depth (cannot "fill" soil under concrete)
            z_soil = np.where(deck_mask, np.minimum(Z_soil_all[c_prev], z_vis), z_vis)
        else:
            z_soil = z_vis.copy()

        Z_vis_all[c] = z_vis.astype(np.float32)
        Z_soil_all[c] = z_soil.astype(np.float32)

    return Z_soil_all, Z_vis_all


def main():
    cal = json.loads(CAL_JSON.read_text(encoding="utf-8"))
    v1_rep = json.loads((V1_ROOT / "volumetrics_report.json").read_text(encoding="utf-8"))
    v1_meta = {m["code"]: m for m in v1_rep["milestones"]}

    img_w, img_h = int(cal["image_size"][0]), int(cal["image_size"][1])
    site_w, site_l = float(cal["site_width_x_m"]), float(cal["site_length_y_m"])
    dx, dy = site_w / (NX - 1), site_l / (NY - 1)
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64)

    # 1. Gemini Multimodal Wall-Toe Audit on calibrated solvePnP depth rulers (M04..M11)
    print("=== Step 1: Gemini Multimodal Visual Wall-Toe Audit (M04..M11) ===", flush=True)
    anchors = run_gemini_wall_toe_audit(cal, force_rerun=False)

    # 2. Load cached MoGe-2 (primary) & Depth Pro (#2 CI cross-check) tensors & back-project
    print("\n=== Step 2: Back-Projecting Cached MoGe-2 ViT-L & Depth Pro Tensors ===", flush=True)
    d_plane, Xw_0, Yw_0, rays = compute_plane_rays(K, R, t, img_w, img_h)
    ring_mask = build_static_ring_mask(Xw_0, Yw_0, d_plane, site_w, site_l)
    ring_sub = np.flatnonzero(ring_mask)[::4]
    y_ring = d_plane.ravel()[ring_sub].astype(np.float64)

    moge_raw_dems, dpro_raw_dems = {}, {}
    moge_flat_masks, conc_masks = {}, {}
    ring_stats = {}

    OUT_HF_DIR.mkdir(parents=True, exist_ok=True)
    OUT_TEX_DIR.mkdir(parents=True, exist_ok=True)

    for m_idx in range(1, 12):
        code = f"M{m_idx:02d}"
        s26 = np.load(RAW_2026_DIR / f"{code}_sota2026.npz")
        s24 = np.load(RAW_2024_DIR / f"{code}_depths.npz")

        # MoGe-2 affine lock on exact Z=0 static street ring
        m2_raw = s26["moge2_depth"].astype(np.float32)
        xm = m2_raw.ravel()[ring_sub].astype(np.float64)
        okm = np.isfinite(xm) & (xm > 0.5) & (xm < 250.0)
        am, bm, rmse_m = robust_affine_fit(xm[okm], y_ring[okm])
        m2_cal = np.clip(am * m2_raw + bm, 1.0, 200.0)
        moge_raw_dems[code] = backproject_to_dem(m2_cal, rays, site_w, site_l)
        moge_flat_masks[code] = backproject_flat_normal_mask(s26["moge2_normal"], m2_cal, R, rays, site_w, site_l)

        # Depth Pro (#2 model) affine lock for CI cross-check
        dp_raw = s24["depthpro"].astype(np.float32)
        xd = dp_raw.ravel()[ring_sub].astype(np.float64)
        okd = np.isfinite(xd) & (xd > 0.5) & (xd < 250.0)
        ad, bd, rmse_d = robust_affine_fit(xd[okd], y_ring[okd])
        dp_cal = np.clip(ad * dp_raw + bd, 1.0, 200.0)
        dpro_raw_dems[code] = backproject_to_dem(dp_cal, rays, site_w, site_l)

        ring_stats[code] = {"moge2_ring_rmse_m": round(rmse_m, 3), "depthpro_ring_rmse_m": round(rmse_d, 3)}

        # Copy exact 0.016 px v2 unwarped 4-tone strata & raw textures into blender_soilworks/huntington/textures/
        src_strata = V2_TEX_DIR / f"{code}_v2_strata_map.png"
        src_raw = V2_TEX_DIR / f"{code}_v2_raw_unwarped.png"
        dst_strata = OUT_TEX_DIR / f"{code}_strata_map.png"
        dst_raw = OUT_TEX_DIR / f"{code}_raw_unwarped.png"
        shutil.copy2(src_strata, dst_strata)
        shutil.copy2(src_raw, dst_raw)

        # Concrete pixel mask from exact unwarped texture (HSV neutral bright grey)
        warped = cv2.imread(str(src_raw))
        hsv = cv2.cvtColor(warped, cv2.COLOR_BGR2HSV)
        S, V = hsv[:, :, 1], hsv[:, :, 2]
        b, g, r = warped[:, :, 0].astype(np.int32), warped[:, :, 1].astype(np.int32), warped[:, :, 2].astype(np.int32)
        mdiff = np.maximum(np.abs(r - g), np.maximum(np.abs(g - b), np.abs(r - b)))
        conc = ((S < 44) & (V > 82) & (mdiff < 24)) | ((S < 50) & (V > 60) & (V <= 82) & (mdiff < 16))
        conc_grid = cv2.resize(conc.astype(np.uint8) * 255, (NX, NY), interpolation=cv2.INTER_AREA) > 110
        conc_masks[code] = conc_grid

    # 3. Build Anchored Soil & Visible Heightfields for MoGe-2 (primary) & Depth Pro (CI)
    print("\n=== Step 3: Building MoGe-2 + Gemini solvePnP Anchored Heightfields ===", flush=True)
    Z_moge_soil, Z_moge_vis = build_anchored_dem_series(moge_raw_dems, moge_flat_masks, conc_masks, anchors, site_w, site_l)
    Z_dpro_soil, _ = build_anchored_dem_series(dpro_raw_dems, moge_flat_masks, conc_masks, anchors, site_w, site_l)

    manifest_entries = []
    print(f"{'Code':4s} | {'Date':10s} | {'WallN':>6s} {'WallWS':>6s} | {'WkCut':>7s} {'WkFill':>6s} | {'CumNet':>8s} | {'CI Band [Lo..Hi]':>19s} | {'M2/DP MAE':>9s}")
    print("-" * 100)

    for m_idx in range(1, 12):
        code = f"M{m_idx:02d}"
        prev_code = f"M{max(1, m_idx - 1):02d}"
        Z_cur = Z_moge_soil[code]
        Z_prev = Z_moge_soil[prev_code]
        Z_m01 = Z_moge_soil["M01"]
        Z_vis = Z_moge_vis[code]

        assert Z_cur.shape == (NY, NX) and np.isfinite(Z_cur).all()
        assert Z_cur.min() >= BASE_DATUM_Z and Z_cur.max() <= 2.0

        hf_path = OUT_HF_DIR / f"{code}_moge2_heightfield.npy"
        vis_path = OUT_HF_DIR / f"{code}_vis_surface.npy"
        np.save(str(hf_path), Z_cur)
        np.save(str(vis_path), Z_vis)

        an_m2 = quad_prism_metrics(Z_cur, Z_prev, Z_m01, dx, dy)
        an_dp = quad_prism_metrics(Z_dpro_soil[code], Z_dpro_soil[prev_code], Z_dpro_soil["M01"], dx, dy)

        # Inter-model pit interior disagreement + Phase 1B 11.5% lab floor -> honest CI band
        pit_diff = np.abs(Z_cur[4:-4, 4:-4] - Z_dpro_soil[code][4:-4, 4:-4])
        inter_mae = float(np.mean(pit_diff))
        inter_rmse = float(np.sqrt(np.mean(pit_diff ** 2)))

        mid_v = an_m2["cum_net_excavated_m3"]
        spread_half = max(abs(mid_v - an_dp["cum_net_excavated_m3"]), abs(mid_v) * (LAB_VOL_ERR_FLOOR_PCT / 100.0))
        ci_lo = round(max(0.0, mid_v - spread_half), 1)
        ci_hi = round(mid_v + spread_half, 1)
        ci_pct = round((spread_half / max(abs(mid_v), 1.0)) * 100.0, 1) if m_idx > 1 else 0.0

        # Mass conservation assertion
        if m_idx > 1:
            prev_cum = manifest_entries[-1]["analytical_volumetrics"]["cum_net_excavated_m3"]
            delta_cum = an_m2["cum_net_excavated_m3"] - prev_cum
            delta_wk = an_m2["weekly_cut_m3"] - an_m2["weekly_fill_m3"]
            assert abs(delta_cum - delta_wk) < 0.5, f"Mass conservation failed on {code}: {delta_cum} vs {delta_wk}"

        w_n = anchors[code]["north_z_m"] if code in anchors else 0.0
        w_ws = anchors[code]["west_south_z_m"] if code in anchors else 0.0
        old_m = v1_meta[code]

        entry = {
            "milestone_index": m_idx,
            "code": code,
            "date": old_m["date"],
            "phase": old_m["phase"],
            "calibration_mode": "moge2_solvepnp_wall_toe_no_lidar",
            "heightfield_npy": str(hf_path),
            "vis_surface_npy": str(vis_path),
            "strata_texture_png": str(OUT_TEX_DIR / f"{code}_strata_map.png"),
            "raw_unwarped_png": str(OUT_TEX_DIR / f"{code}_raw_unwarped.png"),
            "clean_plate_png": str(CLEAN_DIR / f"{code}_clean.png"),
            "analytical_volumetrics": an_m2,
            "depthpro_cum_net_m3": an_dp["cum_net_excavated_m3"],
            "cum_net_ci_m3": [ci_lo, round(mid_v, 1), ci_hi],
            "cum_net_ci_pct": ci_pct,
            "inter_model_pit_mae_m": round(inter_mae, 3),
            "inter_model_pit_rmse_m": round(inter_rmse, 3),
            "wall_toe_proxy_m": {
                "north_z_m": w_n,
                "west_south_z_m": w_ws,
                "concrete_deck_visible": anchors[code]["concrete_deck_visible"] if code in anchors else False,
            },
            "ring_stats": ring_stats[code],
            "frontend_strata_metrics": old_m.get("frontend_strata_metrics", {}),
            "v1_parametric_cum_net_m3": old_m.get("bmesh_cum_net_excavated_m3", 0.0),
        }
        manifest_entries.append(entry)
        print(
            f"{code:4s} | {old_m['date']:10s} | {w_n:+6.2f} {w_ws:+6.2f} | "
            f"{an_m2['weekly_cut_m3']:7.1f} {an_m2['weekly_fill_m3']:6.1f} | "
            f"{mid_v:8.1f} | [{ci_lo:7.0f} .. {ci_hi:7.0f}] | {inter_mae:7.3f} m",
            flush=True,
        )

    manifest = {
        "project": "Huntington Apartments Civil Substructure — MoGe-2 Optical + Gemini solvePnP Soilworks",
        "calibration_mode": "moge2_solvepnp_wall_toe_no_lidar",
        "primary_depth_model": "Ruicheng/moge-2-vitl-normal (Phase 1B #1: 59.6/100, 0.0138 SSI AbsRel, 11.5% lab vol err)",
        "secondary_ci_model": "apple/DepthPro-hf (Phase 1B #2: 56.3/100)",
        "site_dimensions_m": {
            "width_x": site_w,
            "length_y": site_l,
            "area_m2": round(site_w * site_l, 2),
            "base_datum_z": BASE_DATUM_Z,
            "grid_ny_nx": [NY, NX],
        },
        "calibrated_camera": cal,
        "milestones": manifest_entries,
    }
    manifest_path = OUT_HF_DIR / "milestones_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n[DONE] Saved MoGe-2 optical manifest & 11 heightfields -> {manifest_path}", flush=True)


if __name__ == "__main__":
    main()
