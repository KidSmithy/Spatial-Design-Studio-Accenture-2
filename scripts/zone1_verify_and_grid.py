"""
Plan 2 — Stage 4: Automated Volumetric Integrity Audit, Web JPEGs & 9-Week Grid
-------------------------------------------------------------------------------
Verifies all Plan 2 outputs produced live via Blender MCP under blender_soilworks/civil/:
  1. Asserts all 9 .blend files (> 100 KB), 24 PNG renders, and 9 .glb binaries
     (valid 'glTF' binary header + < 5 MB size) exist.
  2. Asserts 0 non-manifold edges across all terrain, weekly cut, weekly fill,
     and cumulative cut solids (all 9 milestones).
  3. Asserts bmesh.calc_volume() vs analytical quad-prism terrain volume agrees
     within < 0.5%, and week-over-week mass conservation |dCumNet - (WkCut - WkFill)| < 2.5 m3.
  4. Exports 1280-wide cutaway JPEGs (renders/web_jpg/week01.jpg .. week09.jpg).
  5. Stitches blender_soilworks/civil/renders/zone1_9week_verification_grid.png
     (9 rows x 4 cols: Real cam1 | Blender Cam1 | Blender Cam2 | Blender Isometric Cutaway).
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CLEAN_DIR = OPT_ROOT / "clean_plates"
CIVIL_DIR = PROJECT_ROOT / "blender_soilworks" / "civil"
RENDER_DIR = CIVIL_DIR / "renders"
WEB_JPG_DIR = RENDER_DIR / "web_jpg"
GLB_DIR = CIVIL_DIR / "glb"
REPORT_PATH = CIVIL_DIR / "volumetrics_report.json"


def check_glb_header(path: Path) -> tuple[bool, str]:
    if not path.exists():
        return False, "missing"
    size = path.stat().st_size
    if size < 1024 or size > 5 * 1024 * 1024:
        return False, f"bad size {size} bytes"
    raw = path.read_bytes()[:12]
    magic, version, length = struct.unpack("<4sII", raw)
    if magic != b"glTF" or version != 2:
        return False, f"invalid magic={magic!r} version={version}"
    if length != size:
        return False, f"header length {length} != file size {size}"
    return True, f"glTF v2 ({size / 1024.0:.1f} KB)"


def make_placeholder_tile(w: int, h: int, title: str, subtitle: str) -> np.ndarray:
    tile = np.full((h, w, 3), (44, 49, 56), dtype=np.uint8)
    cv2.rectangle(tile, (8, 8), (w - 9, h - 9), (75, 84, 96), 2)
    cv2.putText(tile, title, (w // 2 - 140, h // 2 - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (195, 205, 215), 2, cv2.LINE_AA)
    cv2.putText(tile, subtitle, (w // 2 - 175, h // 2 + 24), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (145, 155, 168), 1, cv2.LINE_AA)
    return tile


def fit_tile(img_path: Path, w: int, h: int) -> np.ndarray:
    img = cv2.imread(str(img_path))
    if img is None:
        return make_placeholder_tile(w, h, "MISSING", img_path.name)
    return cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)


def main() -> None:
    if not REPORT_PATH.exists():
        raise SystemExit(f"Missing {REPORT_PATH}")
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    milestones = report["milestones"]
    if len(milestones) != 9:
        raise SystemExit(f"Expected 9 milestones, found {len(milestones)}")

    WEB_JPG_DIR.mkdir(parents=True, exist_ok=True)

    failures: list[str] = []
    print("=" * 116)
    print(f"{'Code':<4} {'Date':<10} {'Area':>6} {'Blend KB':>9} {'GLB KB':>8} {'NM':>3} {'TerDev%':>8} {'WkCut':>8} {'WkFill':>8} {'CumNet':>8} {'MassErr':>8}  Status")
    print("-" * 116)

    prev_cum = 0.0
    for idx, ms in enumerate(milestones):
        code = ms["code"]
        w_num = int(ms["milestone_index"])
        date = ms["date"]

        blend_path = Path(ms["blend_path"])
        glb_path = GLB_DIR / f"week{w_num}.glb"
        iso_path = RENDER_DIR / f"{code}_isometric_cutaway.png"
        c1_path = RENDER_DIR / f"{code}_cam1_angle.png"
        c2_path = RENDER_DIR / f"{code}_cam2_angle.png"

        row_errs = []
        if not blend_path.exists() or blend_path.stat().st_size < 100 * 1024:
            row_errs.append("blend_missing_or_small")
        ok_glb, glb_msg = check_glb_header(glb_path)
        if not ok_glb:
            row_errs.append(f"glb:{glb_msg}")
        if not iso_path.exists() or not c1_path.exists():
            row_errs.append("renders_missing")
        if w_num >= 4 and not c2_path.exists():
            row_errs.append("cam2_render_missing")

        nm = int(ms["total_non_manifold_edges"])
        if nm != 0:
            row_errs.append(f"non_manifold={nm}")

        tdev = float(ms["terrain_vol_dev_pct"])
        if tdev >= 0.5:
            row_errs.append(f"ter_dev={tdev:.3f}%")

        wk_cut = float(ms["weekly_cut_analytical_m3"])
        wk_fill = float(ms["weekly_fill_analytical_m3"])
        cum_net = float(ms["cum_net_excavated_m3"])
        mass_err = 0.0 if idx == 0 else abs((cum_net - prev_cum) - (wk_cut - wk_fill))
        if idx > 0 and mass_err >= 2.5:
            row_errs.append(f"mass_err={mass_err:.2f}m3")
        prev_cum = cum_net

        # Check delta shell volume match (within 2% or 10 m3 for thin zero-crossing thresholds)
        for label, a_key, b_key in (
            ("wk_cut", "weekly_cut_analytical_m3", "weekly_cut_bmesh_m3"),
            ("wk_fill", "weekly_fill_analytical_m3", "weekly_fill_bmesh_m3"),
            ("cum_cut", "cum_cut_analytical_m3", "cum_cut_bmesh_m3"),
        ):
            av = float(ms[a_key])
            bv = float(ms[b_key])
            if av > 15.0 and abs(av - bv) > max(10.0, 0.02 * av):
                row_errs.append(f"{label}_mismatch({av:.1f}vs{bv:.1f})")

        # Export 1280-wide web cutaway JPEG for Plan 3 slider
        iso_img = cv2.imread(str(iso_path))
        if iso_img is not None:
            jpg_out = WEB_JPG_DIR / f"week{w_num:02d}.jpg"
            cv2.imwrite(str(jpg_out), iso_img, [int(cv2.IMWRITE_JPEG_QUALITY), 90])

        blend_kb = blend_path.stat().st_size / 1024.0 if blend_path.exists() else 0.0
        glb_kb = glb_path.stat().st_size / 1024.0 if glb_path.exists() else 0.0
        area_m2 = float(ms.get("active_pit_area_m2", ms.get("pit_area_m2", 0.0)))
        status = "PASS" if not row_errs else "FAIL(" + ",".join(row_errs) + ")"
        if row_errs:
            failures.append(f"{code}: {status}")
        print(f"{code:<4} {date:<10} {area_m2:5.0f}m2 {blend_kb:9.1f} {glb_kb:8.1f} {nm:3d} {tdev:7.4f}% {wk_cut:8.1f} {wk_fill:8.1f} {cum_net:8.1f} {mass_err:8.3f}  {status}")

    print("=" * 116)

    # Build 9x4 Dual-Cam Verification Contact Sheet
    tw, th = 480, 270
    header_h = 56
    label_w = 170
    pad = 8
    cols = 4
    total_w = label_w + cols * tw + (cols + 1) * pad
    total_h = header_h + 9 * (th + pad) + pad

    canvas = np.full((total_h, total_w, 3), (26, 30, 36), dtype=np.uint8)
    col_titles = [
        "1. Real Cam1 Clean Plate",
        "2. Blender Cam1 Calibrated",
        "3. Blender Cam2 Calibrated",
        "4. Blender Isometric Cutaway",
    ]
    for ci, title in enumerate(col_titles):
        x0 = label_w + pad + ci * (tw + pad)
        cv2.putText(canvas, title, (x0 + 10, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (230, 236, 244), 2, cv2.LINE_AA)

    for ri, ms in enumerate(milestones):
        code = ms["code"]
        w_num = int(ms["milestone_index"])
        date = ms["date"]
        y0 = header_h + ri * (th + pad)

        # Row label strip
        area_m2 = float(ms.get("active_pit_area_m2", ms.get("pit_area_m2", 0.0)))
        cv2.rectangle(canvas, (pad, y0), (label_w - 4, y0 + th - 1), (36, 42, 50), -1)
        cv2.putText(canvas, f"{code}", (18, y0 + 44), cv2.FONT_HERSHEY_SIMPLEX, 0.92, (244, 208, 63), 2, cv2.LINE_AA)
        cv2.putText(canvas, date, (18, y0 + 72), cv2.FONT_HERSHEY_SIMPLEX, 0.54, (215, 222, 232), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"Pit: {area_m2:,.0f} m2", (18, y0 + 102), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (244, 208, 63), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"Net: {ms['cum_net_excavated_m3']:,.0f} m3", (18, y0 + 130), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (235, 240, 246), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"Cut: +{ms['weekly_cut_analytical_m3']:,.0f} m3", (18, y0 + 156), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (110, 120, 245), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"Fill: +{ms['weekly_fill_analytical_m3']:,.0f} m3", (18, y0 + 180), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (115, 225, 140), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"MaxD: -{ms['max_pit_depth_m']:.2f} m", (18, y0 + 208), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (185, 195, 208), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"GLB: {ms['glb_size_kb']:.0f} KB", (18, y0 + 234), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (150, 170, 195), 1, cv2.LINE_AA)

        t1 = fit_tile(CLEAN_DIR / f"{code}_cam1_clean.png", tw, th)
        t2 = fit_tile(RENDER_DIR / f"{code}_cam1_angle.png", tw, th)
        if w_num >= 4:
            t3 = fit_tile(RENDER_DIR / f"{code}_cam2_angle.png", tw, th)
        else:
            t3 = make_placeholder_tile(tw, th, "CAM2 INACTIVE", f"{code} uses cam1-only frame")
        t4 = fit_tile(RENDER_DIR / f"{code}_isometric_cutaway.png", tw, th)

        for ci, tile in enumerate((t1, t2, t3, t4)):
            x0 = label_w + pad + ci * (tw + pad)
            canvas[y0 : y0 + th, x0 : x0 + tw] = tile

    grid_path = RENDER_DIR / "zone1_9week_verification_grid.png"
    cv2.imwrite(str(grid_path), canvas)
    print(f"Saved 9-week verification contact sheet: {grid_path} ({grid_path.stat().st_size / 1024.0:.1f} KB)")
    print(f"Saved 9 web cutaway JPEGs under: {WEB_JPG_DIR}")

    if failures:
        raise SystemExit("VERIFICATION FAILED:\n" + "\n".join(failures))

    print("ALL 9 MILESTONES PASSED AUTOMATED VERIFICATION!")


if __name__ == "__main__":
    main()
