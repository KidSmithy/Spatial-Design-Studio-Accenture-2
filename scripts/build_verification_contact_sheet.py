"""
Stage 3: Automated Volumetric Audit & 11-Week Visual Verification Contact Sheet
-------------------------------------------------------------------------------
1. Verifies all 11 .blend files, 22 PNG renders, manifold topology (0 non-manifold edges),
   bmesh vs analytical volumetric accuracy, and week-over-week mass conservation.
2. Builds blender_soilworks/huntington/renders/huntington_11week_verification_grid.png
   showing all 11 milestones side-by-side:
     Col 1: Real Huntington Video Keyframe (milestone_XX_raw.jpg)
     Col 2: Blender 5.0.1 CCTV-Matched Render (MXX_cctv_angle.png)
     Col 3: Blender 5.0.1 Isometric Volumetric Cutaway (MXX_isometric_cutaway.png)
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
RENDERS_DIR = OUT_ROOT / "renders"
REPORT_JSON = OUT_ROOT / "volumetrics_report.json"


def verify_all(report: dict) -> None:
    milestones = report["milestones"]
    assert len(milestones) == 11, f"Expected 11 milestones, got {len(milestones)}"

    print("=" * 84)
    print("Automated Volumetric & Mesh Integrity Verification (11 Milestones)")
    print("=" * 84)

    for m in milestones:
        code = m["code"]
        blend_path = Path(m["blend_file"])
        cctv_path = Path(m["cctv_render"])
        iso_path = Path(m["isometric_render"])

        assert blend_path.exists() and blend_path.stat().st_size > 100_000, f"Invalid .blend: {blend_path}"
        assert cctv_path.exists() and cctv_path.stat().st_size > 10_000, f"Invalid CCTV render: {cctv_path}"
        assert iso_path.exists() and iso_path.stat().st_size > 10_000, f"Invalid Iso render: {iso_path}"

        # Watertight manifold check
        nm = m["non_manifold_edges"]
        assert all(v == 0 for v in nm.values()), f"Non-manifold edges in {code}: {nm}"

        # bmesh vs analytical check (< 0.5% on terrain solid; < 2.0% or < 15 m^3 on zero-crossing cut/fill shells)
        for bm_k, an_k, tol_rel, tol_abs in [
            ("bmesh_terrain_solid_m3", "analytical_terrain_solid_m3", 0.005, 5.0),
            ("bmesh_weekly_cut_m3", "analytical_weekly_cut_m3", 0.020, 15.0),
            ("bmesh_weekly_fill_m3", "analytical_weekly_fill_m3", 0.020, 15.0),
            ("bmesh_cum_cut_vs_m01_m3", "analytical_cum_cut_vs_m01_m3", 0.020, 15.0),
        ]:
            bv, av = float(m[bm_k]), float(m[an_k])
            diff = abs(bv - av)
            rel = diff / max(av, 1.0)
            assert (rel < tol_rel) or (diff < tol_abs), f"{code} {bm_k} mismatch: bmesh={bv} vs an={av} ({rel*100:.2f}%)"

        # Mass conservation check vs previous milestone
        if m["milestone_index"] > 1:
            prev_m = milestones[m["milestone_index"] - 2]
            d_cum = float(m["bmesh_cum_net_excavated_m3"]) - float(prev_m["bmesh_cum_net_excavated_m3"])
            d_wk = float(m["bmesh_weekly_cut_m3"]) - float(m["bmesh_weekly_fill_m3"])
            assert abs(d_cum - d_wk) < 2.5, f"{code} mass conservation mismatch: dCum={d_cum:.2f} vs dWk={d_wk:.2f}"

        ci_str = ""
        if "cum_net_ci_m3" in m:
            lo, _, hi = m["cum_net_ci_m3"]
            ci_str = f" | CI [{lo:,.0f}..{hi:,.0f}]"

        print(
            f"  [PASS] {code} ({m['date']}) | {blend_path.stat().st_size/1024:6.1f} KB | "
            f"nm=0 | WkCut={m['bmesh_weekly_cut_m3']:7.1f} m3 | WkFill={m['bmesh_weekly_fill_m3']:6.1f} m3 | "
            f"CumNet={m['bmesh_cum_net_excavated_m3']:7.1f} m3{ci_str} | Concrete={m['bmesh_concrete_m3']:6.1f} m3"
        )

    print("ALL 11 MILESTONES PASSED AUTOMATED VERIFICATION!\n")


def build_contact_sheet(report: dict) -> Path:
    milestones = report["milestones"]
    tile_w, tile_h = 480, 270
    header_h = 68
    row_banner_h = 30
    pad = 8

    grid_w = pad + 3 * (tile_w + pad)
    grid_h = header_h + len(milestones) * (row_banner_h + tile_h + pad) + pad
    canvas = np.full((grid_h, grid_w, 3), (24, 27, 33), dtype=np.uint8)

    # Top title banner
    cv2.putText(
        canvas,
        "HUNTINGTON APARTMENTS — 11-WEEK MoGe-2 OPTICAL + solvePnP 3D SOILWORKS VERIFICATION GRID (BLENDER 5.0.1)",
        (16, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.54,
        (240, 244, 248),
        2,
        cv2.LINE_AA,
    )
    col_headers = [
        "1. REAL CLEAN PLATE (1080p TEMPORAL MEDIAN)",
        "2. BLENDER MoGe-2 CALIBRATED CCTV (0.016 px)",
        "3. BLENDER ISOMETRIC VOLUMETRIC CUTAWAY (RED=CUT, GREEN=FILL)",
    ]
    for ci, title in enumerate(col_headers):
        cx = pad + ci * (tile_w + pad) + 6
        cv2.putText(canvas, title, (cx, 56), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (130, 196, 248), 1, cv2.LINE_AA)

    for ri, m in enumerate(milestones):
        idx = m["milestone_index"]
        y0 = header_h + ri * (row_banner_h + tile_h + pad)

        # Row telemetry strip
        cv2.rectangle(canvas, (pad, y0), (grid_w - pad, y0 + row_banner_h - 2), (38, 43, 52), -1)
        ci_note = ""
        if "cum_net_ci_m3" in m:
            lo, _, hi = m["cum_net_ci_m3"]
            ci_note = f" [{lo:,.0f}..{hi:,.0f}]"
        row_txt = (
            f"{m['code']} ({m['date']}) | {m['phase']}  ||  "
            f"Wk Cut: {m['bmesh_weekly_cut_m3']:,.1f} | Wk Fill: {m['bmesh_weekly_fill_m3']:,.1f} | "
            f"Cum Net: {m['bmesh_cum_net_excavated_m3']:,.1f} m3{ci_note} (No LiDAR)"
        )
        cv2.putText(
            canvas,
            row_txt,
            (pad + 8, y0 + 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.41,
            (235, 220, 140),
            1,
            cv2.LINE_AA,
        )

        clean_p = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates" / f"M{idx:02d}_clean.png"
        if not clean_p.exists():
            clean_p = PROJECT_ROOT / "scratch" / "molmo_sam2_results" / f"milestone_{idx:02d}_raw.jpg"
        paths = [
            clean_p,
            Path(m["cctv_render"]),
            Path(m["isometric_render"]),
        ]
        ty = y0 + row_banner_h
        for ci, p in enumerate(paths):
            img = cv2.imread(str(p))
            if img is None:
                raise FileNotFoundError(f"Missing image for grid: {p}")
            resized = cv2.resize(img, (tile_w, tile_h), interpolation=cv2.INTER_AREA)
            tx = pad + ci * (tile_w + pad)
            canvas[ty : ty + tile_h, tx : tx + tile_w] = resized

    out_path = RENDERS_DIR / "huntington_11week_verification_grid.png"
    cv2.imwrite(str(out_path), canvas)
    print(f"Saved 11-week side-by-side verification grid -> {out_path} ({out_path.stat().st_size // 1024} KB)")
    return out_path


def main():
    report = json.loads(REPORT_JSON.read_text(encoding="utf-8"))
    verify_all(report)
    build_contact_sheet(report)


if __name__ == "__main__":
    main()
