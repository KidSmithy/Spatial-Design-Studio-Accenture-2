"""
Zone 4 (Huntington) AI Pit Boundary — Part 3: Option A vs Option B Head-to-Head Evaluation
------------------------------------------------------------------------------------------
Compares Option A ($0 GPU Gemini 3.8 Flash Polygon ∩ MoGe-2 Depth) against Option B
(Runpod SAM 2.1 Hiera-Large prompted by Gemini 3.8 / Hybrid / MoGe-2) and the legacy
40.0m x 42.19m rectangular bounding box across all 10 active weeks (M02..M11).

Uses parallax-free 3D surface projection (X, Y, Z_moge2) + strict in-frame clipping
(4 <= u <= 1915, 4 <= v <= 1075) to project 2D image masks onto Huntington's 85x81
world grid, computes quantitative metrics, and saves side-by-side visual comparisons.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HUNT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
HF_DIR = HUNT_ROOT / "heightfields"
CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"
MANIFEST_PATH = HF_DIR / "milestones_manifest.json"
AI_DIR = HUNT_ROOT / "ai_boundary"
ARTIFACT_DIR = Path(r"C:\Users\Rald999\.gemini\antigravity\brain\b9fe6d51-e22f-44ea-8808-e8a87cfb3665")

IMG_W, IMG_H = 1920, 1080
ACTIVE_WEEKS = [f"M{w:02d}" for w in range(2, 12)]


def load_2d_mask(path: Path) -> np.ndarray:
    m = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if m is None:
        return np.zeros((IMG_H, IMG_W), dtype=bool)
    if m.shape != (IMG_H, IMG_W):
        m = cv2.resize(m, (IMG_W, IMG_H), interpolation=cv2.INTER_NEAREST)
    return m > 127


def clean_world_mask(mask_bool: np.ndarray, cell_area_m2: float) -> np.ndarray:
    u8 = mask_bool.astype(np.uint8) * 255
    u8 = cv2.morphologyEx(u8, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    u8 = cv2.morphologyEx(u8, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(u8, connectivity=8)
    if n_lbl <= 1:
        return np.zeros_like(mask_bool)
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    out = (labels == best).astype(np.uint8) * 255
    # Fill small interior holes (< 25 m2)
    inv = cv2.bitwise_not(out)
    n2, l2, s2, _ = cv2.connectedComponentsWithStats(inv, connectivity=8)
    h, w = out.shape
    for idx in range(1, n2):
        left, top = s2[idx, cv2.CC_STAT_LEFT], s2[idx, cv2.CC_STAT_TOP]
        right = left + s2[idx, cv2.CC_STAT_WIDTH]
        bot = top + s2[idx, cv2.CC_STAT_HEIGHT]
        if left == 0 or top == 0 or right >= w or bot >= h:
            continue
        if s2[idx, cv2.CC_STAT_AREA] * cell_area_m2 < 25.0:
            out[l2 == idx] = 255
    return out > 127


def project_2d_mask_to_world(
    mask_2d: np.ndarray,
    GX: np.ndarray,
    GY: np.ndarray,
    Z: np.ndarray,
    K: np.ndarray,
    R: np.ndarray,
    t: np.ndarray,
    cell_area_m2: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """Parallax-free 3D projection of (X, Y, Z) to 1920x1080 with strict in-frame clip."""
    rvec, _ = cv2.Rodrigues(R)
    pts3 = np.stack([GX.ravel(), GY.ravel(), Z.ravel()], axis=1).astype(np.float64)
    p2, _ = cv2.projectPoints(pts3, rvec, t.reshape(3, 1), K, None)
    p2 = p2.reshape(GX.shape[0], GX.shape[1], 2)
    u = p2[:, :, 0].astype(np.float32)
    v = p2[:, :, 1].astype(np.float32)
    vis = (u >= 4.0) & (u <= IMG_W - 5.0) & (v >= 4.0) & (v <= IMG_H - 5.0)
    sampled = cv2.remap(
        mask_2d.astype(np.float32),
        u,
        v,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0.0,
    )
    w_mask = (sampled >= 0.5) & vis
    return clean_world_mask(w_mask, cell_area_m2), vis


def iou_dice(a: np.ndarray, b: np.ndarray) -> Tuple[float, float]:
    inter = float((a & b).sum())
    union = float((a | b).sum())
    denom = float(a.sum() + b.sum())
    return (inter / union if union > 0 else 0.0), (2.0 * inter / denom if denom > 0 else 0.0)


def draw_panel(img_bgr: np.ndarray, mask_2d: np.ndarray, color_bgr: Tuple[int, int, int], title: str, subtitle: str) -> np.ndarray:
    vis = img_bgr.copy()
    ov = vis.copy()
    ov[mask_2d] = (
        0.65 * ov[mask_2d].astype(np.float32) + 0.35 * np.array(color_bgr, dtype=np.float32)
    ).astype(np.uint8)
    vis = ov
    cnts, _ = cv2.findContours(mask_2d.astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(vis, cnts, -1, color_bgr, 4, cv2.LINE_AA)
    cv2.rectangle(vis, (0, 0), (vis.shape[1], 74), (18, 22, 28), -1)
    cv2.putText(vis, title, (18, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.92, (248, 250, 252), 2, cv2.LINE_AA)
    cv2.putText(vis, subtitle, (18, 62), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (200, 215, 230), 2, cv2.LINE_AA)
    return cv2.resize(vis, (960, 540), interpolation=cv2.INTER_AREA)


def main() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    cal = manifest["calibrated_camera"]
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64)
    rvec, _ = cv2.Rodrigues(R)

    dims = manifest["site_dimensions_m"]
    site_w, site_l = float(dims["width_x"]), float(dims["length_y"])
    ny, nx = int(dims["grid_ny_nx"][0]), int(dims["grid_ny_nx"][1])
    dx_m = site_w / (nx - 1)
    dy_m = site_l / (ny - 1)
    cell_area = dx_m * dy_m

    xs = np.linspace(-site_w / 2.0, site_w / 2.0, nx)
    ys = np.linspace(site_l / 2.0, -site_l / 2.0, ny)
    GX, GY = np.meshgrid(xs, ys)

    # Precompute Z=0 in-frame mask to count legacy SE blind cells
    pts_z0 = np.stack([GX.ravel(), GY.ravel(), np.zeros(GX.size)], axis=1)
    p2_z0, _ = cv2.projectPoints(pts_z0, rvec, t.reshape(3, 1), K, None)
    p2_z0 = p2_z0.reshape(ny, nx, 2)
    vis_z0 = (p2_z0[:, :, 0] >= 4.0) & (p2_z0[:, :, 0] <= IMG_W - 5.0) & (p2_z0[:, :, 1] >= 4.0) & (p2_z0[:, :, 1] <= IMG_H - 5.0)
    blind_z0 = ~vis_z0

    # NW driveway/street outside-site probe region (upper-left corner outside the stepped NW shoring wall)
    nw_notch_probe = (GX <= -11.0) & (GY >= 11.5)

    # Build legacy rectangle 2D mask (projected Z=0 rectangle)
    hw, hl = site_w / 2.0, site_l / 2.0
    rect_3d = np.array([[-hw, hl, 0.0], [hw, hl, 0.0], [hw, -hl, 0.0], [-hw, -hl, 0.0]], dtype=np.float64)
    rect_2d, _ = cv2.projectPoints(rect_3d, rvec, t.reshape(3, 1), K, None)
    rect_mask_2d = np.zeros((IMG_H, IMG_W), dtype=np.uint8)
    cv2.fillPoly(rect_mask_2d, [np.round(rect_2d.reshape(-1, 2)).astype(np.int32).reshape(-1, 1, 2)], 255)
    rect_mask_2d_bool = rect_mask_2d > 127

    contenders = {
        "legacy_rect": {"label": "Legacy 40x42.2m Rect", "color": (50, 60, 245), "dir": None},
        "option_a_g38_moge2": {"label": "Option A: Gemini 3.8 + MoGe-2 ($0)", "color": (20, 215, 255), "dir": AI_DIR / "option_a_masks"},
        "g38_poly_raw": {"label": "Option A-Raw: Gemini 3.8 Poly ($0)", "color": (255, 190, 50), "dir": AI_DIR / "gemini38_poly_masks"},
        "sam2_g38": {"label": "Option B1: SAM 2.1 + Gemini 3.8", "color": (60, 235, 95), "dir": AI_DIR / "sam2_masks" / "gemini38_flash"},
        "sam2_hybrid": {"label": "Option B2: SAM 2.1 + Hybrid (G38+MoGe2)", "color": (245, 90, 210), "dir": AI_DIR / "sam2_masks" / "hybrid_g38_moge2"},
        "sam2_moge2": {"label": "Option B3: SAM 2.1 + MoGe-2 Only", "color": (240, 150, 70), "dir": AI_DIR / "sam2_masks" / "moge2_depth"},
    }

    sam2_meta = {}
    meta_p = AI_DIR / "sam2_masks" / "sam2_meta.json"
    if meta_p.exists():
        sam2_meta = json.loads(meta_p.read_text(encoding="utf-8"))

    world_masks: Dict[str, Dict[str, np.ndarray]] = {k: {} for k in contenders}
    masks_2d_store: Dict[str, Dict[str, np.ndarray]] = {k: {} for k in contenders}
    summary: Dict[str, dict] = {}

    for cname, cfg in contenders.items():
        consec_ious = []
        prev_w = None
        weekly_areas = {}
        blind_cells_sum = 0
        nw_leak_pcts = []
        stack = []

        for code in ACTIVE_WEEKS:
            Z = np.load(HF_DIR / f"{code}_moge2_heightfield.npy").astype(np.float64)
            if cname == "legacy_rect":
                m2d = rect_mask_2d_bool
                mw = np.ones((ny, nx), dtype=bool)
            else:
                m2d = load_2d_mask(cfg["dir"] / f"{code}.png")
                mw, _ = project_2d_mask_to_world(m2d, GX, GY, Z, K, R, t, cell_area)

            masks_2d_store[cname][code] = m2d
            world_masks[cname][code] = mw
            stack.append(mw.astype(np.int32))
            weekly_areas[code] = round(float(mw.sum()) * cell_area, 1)
            blind_cells_sum += int((mw & blind_z0).sum())
            nw_leak_pcts.append(round(100.0 * float((mw & nw_notch_probe).sum()) / max(1, int(nw_notch_probe.sum())), 1))

            if prev_w is not None:
                c_iou, _ = iou_dice(prev_w, mw)
                consec_ious.append(c_iou)
            prev_w = mw

        stack_arr = np.sum(stack, axis=0)
        consensus_50 = clean_world_mask(stack_arr >= 5, cell_area)
        union_all = clean_world_mask(stack_arr >= 1, cell_area)

        sam_mode_map = {"sam2_g38": "gemini38_flash", "sam2_hybrid": "hybrid_g38_moge2", "sam2_moge2": "moge2_depth"}
        avg_sam_score = None
        if cname in sam_mode_map:
            sm = sam_mode_map[cname]
            sc = [sam2_meta[f"{sm}:{c}"]["score_p2"] for c in ACTIVE_WEEKS if f"{sm}:{c}" in sam2_meta]
            avg_sam_score = round(float(np.mean(sc)), 4) if sc else None

        summary[cname] = {
            "label": cfg["label"],
            "consensus_area_m2": round(float(consensus_50.sum()) * cell_area, 1),
            "union_area_m2": round(float(union_all.sum()) * cell_area, 1),
            "m05_area_m2": weekly_areas["M05"],
            "m08_area_m2": weekly_areas["M08"],
            "temporal_stability_iou": round(float(np.mean(consec_ious)), 4),
            "nw_driveway_leak_pct": round(float(np.mean(nw_leak_pcts)), 1),
            "se_blind_cells_avg": round(blind_cells_sum / len(ACTIVE_WEEKS), 1),
            "avg_sam2_score": avg_sam_score,
            "weekly_areas_m2": weekly_areas,
        }
        world_masks[cname]["_consensus"] = consensus_50
        world_masks[cname]["_union"] = union_all

    # Cross-agreement between Option A and Option B
    cross = {}
    for b_key in ("sam2_g38", "sam2_hybrid", "sam2_moge2"):
        iou_c, dice_c = iou_dice(world_masks["option_a_g38_moge2"]["_consensus"], world_masks[b_key]["_consensus"])
        iou_m5, dice_m5 = iou_dice(world_masks["option_a_g38_moge2"]["M05"], world_masks[b_key]["M05"])
        iou_m8, dice_m8 = iou_dice(world_masks["option_a_g38_moge2"]["M08"], world_masks[b_key]["M08"])
        cross[f"option_a_vs_{b_key}"] = {
            "consensus_iou": round(iou_c, 4),
            "consensus_dice": round(dice_c, 4),
            "m05_iou": round(iou_m5, 4),
            "m08_iou": round(iou_m8, 4),
        }

    # Save fused world masks NPZ for easy downstream application
    npz_payload = {
        "xs": xs,
        "ys": ys,
        "vis_z0": vis_z0,
    }
    for cname in ("option_a_g38_moge2", "sam2_g38", "sam2_hybrid", "sam2_moge2"):
        npz_payload[f"{cname}_consensus"] = world_masks[cname]["_consensus"]
        npz_payload[f"{cname}_union"] = world_masks[cname]["_union"]
        for code in ACTIVE_WEEKS:
            npz_payload[f"{cname}_{code}"] = world_masks[cname][code]
    np.savez_compressed(str(AI_DIR / "zone4_world_masks.npz"), **npz_payload)

    # Render 2x2 visual comparison panels for M05 and M08
    for code in ("M05", "M08"):
        img = cv2.imread(str(CLEAN_DIR / f"{code}_clean.png"))
        panels = []
        for cname in ("legacy_rect", "option_a_g38_moge2", "sam2_g38", "sam2_hybrid"):
            s = summary[cname]
            sub = f"Area={s[f'{code.lower()}_area_m2']:.0f} m2 | Stability IoU={s['temporal_stability_iou']:.3f} | NW Leak={s['nw_driveway_leak_pct']:.1f}%"
            panels.append(draw_panel(img, masks_2d_store[cname][code], contenders[cname]["color"], s["label"], sub))
        grid = np.vstack([np.hstack([panels[0], panels[1]]), np.hstack([panels[2], panels[3]])])
        out_name = f"zone4_ab_comparison_{code}.png"
        cv2.imwrite(str(AI_DIR / out_name), grid)
        shutil.copy2(AI_DIR / out_name, ARTIFACT_DIR / out_name)

    # Render Top-Down World Footprint Comparison (85x81 upscaled cleanly)
    scale = 7
    W_p, H_p = nx * scale, ny * scale
    fp_panels = []
    for cname in ("legacy_rect", "option_a_g38_moge2", "sam2_g38", "sam2_hybrid"):
        canvas = np.full((H_p + 64, W_p, 3), 24, dtype=np.uint8)
        bg = np.full((H_p, W_p, 3), 38, dtype=np.uint8)
        # Draw SE blind region in dark crimson hatch
        b_up = cv2.resize(blind_z0.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        bg[b_up] = (45, 35, 95)
        # Draw NW driveway probe in muted blue-grey
        nw_up = cv2.resize(nw_notch_probe.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        bg[nw_up] = (80, 68, 56)
        # Draw consensus mask
        m_up = cv2.resize(world_masks[cname]["_consensus"].astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        col = contenders[cname]["color"]
        bg[m_up] = (0.45 * bg[m_up].astype(np.float32) + 0.55 * np.array(col, dtype=np.float32)).astype(np.uint8)
        cnts, _ = cv2.findContours(m_up.astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(bg, cnts, -1, col, 2, cv2.LINE_AA)
        cv2.putText(bg, "NW Notch", (12, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (210, 220, 235), 1, cv2.LINE_AA)
        cv2.putText(bg, "SE Blind", (W_p - 105, H_p - 16), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (160, 160, 255), 1, cv2.LINE_AA)
        canvas[64:, :] = bg
        s = summary[cname]
        cv2.putText(canvas, s["label"], (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (248, 250, 252), 2, cv2.LINE_AA)
        cv2.putText(
            canvas,
            f"Consensus: {s['consensus_area_m2']:.0f} m2 | NW Leak: {s['nw_driveway_leak_pct']:.1f}% | Blind: {s['se_blind_cells_avg']:.0f} cells",
            (12, 50),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.46,
            (200, 215, 230),
            1,
            cv2.LINE_AA,
        )
        fp_panels.append(canvas)

    fp_grid = np.vstack([np.hstack([fp_panels[0], fp_panels[1]]), np.hstack([fp_panels[2], fp_panels[3]])])
    cv2.imwrite(str(AI_DIR / "zone4_ab_world_footprint.png"), fp_grid)
    shutil.copy2(AI_DIR / "zone4_ab_world_footprint.png", ARTIFACT_DIR / "zone4_ab_world_footprint.png")

    cost_meta = json.loads((AI_DIR / "runpod_cost_meta.json").read_text(encoding="utf-8")) if (AI_DIR / "runpod_cost_meta.json").exists() else {}
    prompts_bundle = json.loads((AI_DIR / "prompts_bundle.json").read_text(encoding="utf-8"))
    out = {
        "option_a_elapsed_sec": prompts_bundle.get("elapsed_sec"),
        "option_b_runpod": cost_meta,
        "contenders": summary,
        "cross_agreement": cross,
    }
    (AI_DIR / "zone4_ab_metrics.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
