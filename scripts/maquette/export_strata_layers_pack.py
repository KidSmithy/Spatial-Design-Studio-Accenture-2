"""
Export Compact Weekly Strata Packs for Three.js Stacked / Exploded Layers
-------------------------------------------------------------------------
Exports millimeter-quantized heightfield JSON packs (~130-150 KB per site) and
per-week sanitized CCTV top photographs into `frontend/public/strata-layers/{zone}/`
so the frontend Three.js viewer can construct exact, zero-overlap, watertight
cumulative excavation layers (W02..WN) aligned 1:1 with the v3 Blender GLBs.

Usage:
  .\\venv\\Scripts\\python.exe scripts\\maquette\\export_strata_layers_pack.py --site all
"""
from __future__ import annotations

import argparse
import base64
from collections import deque
import json
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parents[1]
FRONTEND_OUT_ROOT = PROJECT_ROOT / "frontend" / "public" / "strata-layers"

HUNTINGTON_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
HUNT_HF_DIR = HUNTINGTON_ROOT / "heightfields"
HUNT_AI_DIR = HUNTINGTON_ROOT / "ai_boundary"
HUNT_TEX_DIR = HUNTINGTON_ROOT / "v3_maquette" / "textures"

CIVIL_OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CIVIL_HF_DIR = CIVIL_OPT_ROOT / "heightfields"
CIVIL_TEX_DIR = PROJECT_ROOT / "blender_soilworks" / "civil" / "v3_maquette" / "textures"
CIVIL_RAW_TEX_DIR = PROJECT_ROOT / "blender_soilworks" / "civil" / "textures"
CIVIL_BASE_Z = -4.5


def _connected_components_4(mask: np.ndarray) -> List[List[Tuple[int, int]]]:
    rows, cols = mask.shape
    visited = np.zeros_like(mask, dtype=bool)
    comps: List[List[Tuple[int, int]]] = []
    for r in range(rows):
        for c in range(cols):
            if not mask[r, c] or visited[r, c]:
                continue
            q = deque([(r, c)])
            visited[r, c] = True
            comp: List[Tuple[int, int]] = []
            while q:
                cr, cc = q.popleft()
                comp.append((cr, cc))
                for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nr, nc = cr + dr, cc + dc
                    if 0 <= nr < rows and 0 <= nc < cols and mask[nr, nc] and not visited[nr, nc]:
                        visited[nr, nc] = True
                        q.append((nr, nc))
            comps.append(comp)
    return comps


def _remove_diagonal_pinches(mask: np.ndarray, allowed: Optional[np.ndarray] = None) -> np.ndarray:
    m = mask.copy()
    rows, cols = m.shape
    for _ in range(12):
        changed = False
        for r in range(rows - 1):
            for c in range(cols - 1):
                a, b = m[r, c], m[r, c + 1]
                d, e = m[r + 1, c], m[r + 1, c + 1]
                if a and e and (not b) and (not d):
                    if allowed is None or allowed[r, c + 1]:
                        m[r, c + 1] = True
                    else:
                        m[r + 1, c + 1] = False
                    changed = True
                elif b and d and (not a) and (not e):
                    if allowed is None or allowed[r, c]:
                        m[r, c] = True
                    else:
                        m[r + 1, c] = False
                    changed = True
        if not changed:
            break
    return m


def _build_huntington_pit_cells(
    pit_mask: np.ndarray,
    vis_z0: Optional[np.ndarray],
    trim_synthetic_border: int = 3,
) -> np.ndarray:
    """Matches `_build_huntington_collar_cells(..., dilate_iters=0)` in maquette_blender_builder.py."""
    pit_cells = pit_mask[:-1, :-1] | pit_mask[:-1, 1:] | pit_mask[1:, :-1] | pit_mask[1:, 1:]
    vis_cells: Optional[np.ndarray] = None
    if vis_z0 is not None and vis_z0.shape == pit_mask.shape:
        vis_cells = vis_z0[:-1, :-1] & vis_z0[:-1, 1:] & vis_z0[1:, :-1] & vis_z0[1:, 1:]
        pit_cells = pit_cells & vis_cells

    if trim_synthetic_border > 0:
        b = int(trim_synthetic_border)
        pit_cells[:b, :] = False
        pit_cells[-b:, :] = False
        pit_cells[:, :b] = False
        pit_cells[:, -b:] = False

    comps = _connected_components_4(pit_cells)
    if len(comps) > 1:
        biggest = max(comps, key=len)
        clean = np.zeros_like(pit_cells, dtype=bool)
        for r, c in biggest:
            clean[r, c] = True
        pit_cells = clean

    allowed = np.ones_like(pit_cells, dtype=bool)
    if vis_cells is not None:
        allowed &= vis_cells
    if trim_synthetic_border > 0:
        b = int(trim_synthetic_border)
        allowed[:b, :] = False
        allowed[-b:, :] = False
        allowed[:, :b] = False
        allowed[:, -b:] = False

    pit_cells = _remove_diagonal_pinches(pit_cells, allowed)
    pit_cells &= allowed
    return pit_cells


def _encode_int16_mm(z: np.ndarray) -> str:
    arr = np.clip(np.round(z.astype(np.float64) * 1000.0), -32768, 32767).astype("<i2")
    return base64.b64encode(arr.tobytes()).decode("ascii")


def _encode_uint8_mask(mask: np.ndarray) -> str:
    arr = mask.astype(np.uint8)
    return base64.b64encode(arr.tobytes()).decode("ascii")


def _export_web_jpg(src: Path, dst: Path, max_dim: int = 1024, quality: int = 82) -> int:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im = im.convert("RGB")
        w, h = im.size
        if max(w, h) > max_dim:
            scale = max_dim / float(max(w, h))
            im = im.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.LANCZOS)
        im.save(dst, format="JPEG", quality=quality, optimize=True)
    return dst.stat().st_size


def export_huntington() -> dict:
    manifest = json.loads((HUNT_HF_DIR / "milestones_manifest.json").read_text(encoding="utf-8"))
    dims = manifest["site_dimensions_m"]
    site_w = float(dims["width_x"])
    site_l = float(dims["length_y"])
    base_z = float(dims["base_datum_z"])

    pit_mask = np.load(HUNT_AI_DIR / "pit_mask_b2_patched.npy").astype(bool)
    vis_z0 = None
    world_npz = HUNT_AI_DIR / "zone4_world_masks.npz"
    if world_npz.exists():
        with np.load(world_npz) as znpz:
            if "vis_z0" in znpz:
                vis_z0 = znpz["vis_z0"].astype(bool)

    def _trim_v(m: np.ndarray, b: int = 3) -> np.ndarray:
        out = m.astype(bool).copy()
        if vis_z0 is not None and vis_z0.shape == out.shape:
            out &= vis_z0
        out[:b, :] = False
        out[-b:, :] = False
        out[:, :b] = False
        out[:, -b:] = False
        return out

    master_pit_v = _trim_v(pit_mask, b=3)
    pit_cells = master_pit_v[:-1, :-1] & master_pit_v[:-1, 1:] & master_pit_v[1:, :-1] & master_pit_v[1:, 1:]
    pit_cells = _remove_diagonal_pinches(pit_cells, pit_cells)

    cand_npz_path = HUNT_AI_DIR / "zone4_m09_m11_bbox_candidates.npz"
    t2_v_by_code = {}
    if cand_npz_path.exists():
        with np.load(cand_npz_path) as cnpz:
            for code_k in ("M09", "M10", "M11"):
                if f"C_{code_k}" in cnpz:
                    t2_v_by_code[code_k] = _trim_v(cnpz[f"C_{code_k}"].astype(bool), b=3)

    milestones = sorted(manifest["milestones"], key=lambda m: int(m["milestone_index"]))
    out_dir = FRONTEND_OUT_ROOT / "huntington"
    out_dir.mkdir(parents=True, exist_ok=True)

    heights_b64: List[str] = []
    week_codes: List[str] = []
    week_dates: List[str] = []
    tex_bytes = 0
    ny, nx = master_pit_v.shape
    Z_prev = np.zeros((ny, nx), dtype=np.float64)

    v7_series = None
    v7_npz = HUNT_HF_DIR / "huntington_v7_sculpted_series.npz"
    if v7_npz.exists():
        with np.load(v7_npz) as znpz:
            if all(m["code"] in znpz for m in milestones):
                v7_series = {m["code"]: znpz[m["code"]].astype(np.float64).copy() for m in milestones}

    for m in milestones:
        idx = int(m["milestone_index"])
        code = m["code"]
        # Exact 1:1 match with maquette_blender_builder.py progressive shaving series (Z_k <= Z_{k-1})
        if v7_series is not None:
            Z_cur = v7_series[code]
            Z_cur[~master_pit_v] = 0.0
        else:
            Z_raw = np.flipud(np.load(m["heightfield_npy"]).astype(np.float64))
            if idx == 1:
                Z_cur = np.zeros((ny, nx), dtype=np.float64)
            else:
                active_v = t2_v_by_code.get(code, master_pit_v) if idx >= 9 else master_pit_v
                Z_cur = Z_prev.copy()
                Z_cur[active_v] = np.minimum(Z_prev[active_v], Z_raw[active_v])
                Z_cur[~master_pit_v] = 0.0
        Z_prev = Z_cur

        heights_b64.append(_encode_int16_mm(Z_cur))
        week_codes.append(code)
        week_dates.append(m.get("date", ""))

        src_tex = HUNT_TEX_DIR / f"{code}_raw_web.jpg"
        if not src_tex.exists():
            src_tex = Path(m["raw_unwarped_png"])
        tex_bytes += _export_web_jpg(src_tex, out_dir / f"week{idx}.jpg")

    payload = {
        "zone": "huntington",
        "nx": nx,
        "ny": ny,
        "xMin": -site_w / 2.0,
        "xMax": site_w / 2.0,
        "yMin": -site_l / 2.0,
        "yMax": site_l / 2.0,
        "yDescending": True,
        "baseZ": base_z,
        "weekCodes": week_codes,
        "weekDates": week_dates,
        "pitCellsB64": _encode_uint8_mask(pit_cells),
        "heightsMmB64": heights_b64,
    }
    json_path = out_dir / "heightfields.json"
    json_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    return {
        "zone": "huntington",
        "weeks": len(milestones),
        "grid": [ny, nx],
        "pit_cells_active": int(pit_cells.sum()),
        "json_kb": round(json_path.stat().st_size / 1024.0, 1),
        "textures_kb": round(tex_bytes / 1024.0, 1),
    }


def export_civil() -> dict:
    manifest = json.loads((CIVIL_HF_DIR / "milestones_manifest.json").read_text(encoding="utf-8"))
    bounds = manifest["site_bounds_m"]
    pit_mask = np.load(CIVIL_HF_DIR / "pit_mask.npy").astype(bool)
    pit_cells = pit_mask[:-1, :-1] | pit_mask[:-1, 1:] | pit_mask[1:, :-1] | pit_mask[1:, 1:]
    pit_cells = _remove_diagonal_pinches(pit_cells)

    milestones = sorted(manifest["milestones"], key=lambda m: int(m["milestone_index"]))
    out_dir = FRONTEND_OUT_ROOT / "civil"
    out_dir.mkdir(parents=True, exist_ok=True)

    heights_b64: List[str] = []
    week_codes: List[str] = []
    week_dates: List[str] = []
    tex_bytes = 0
    ny, nx = 0, 0

    for m in milestones:
        idx = int(m["milestone_index"])
        code = m["code"]
        z = np.load(CIVIL_HF_DIR / f"{code}_fused_heightfield.npy").astype(np.float64)
        ny, nx = z.shape
        heights_b64.append(_encode_int16_mm(z))
        week_codes.append(code)
        week_dates.append(m.get("date", ""))

        src_tex = CIVIL_TEX_DIR / f"{code}_ortho_web.jpg"
        if not src_tex.exists():
            src_tex = CIVIL_RAW_TEX_DIR / f"{code}_dual_ortho_photo.png"
        tex_bytes += _export_web_jpg(src_tex, out_dir / f"week{idx}.jpg")

    payload = {
        "zone": "civil",
        "nx": nx,
        "ny": ny,
        "xMin": float(bounds["x_min"]),
        "xMax": float(bounds["x_max"]),
        "yMin": float(bounds["y_min"]),
        "yMax": float(bounds["y_max"]),
        "yDescending": False,
        "baseZ": CIVIL_BASE_Z,
        "weekCodes": week_codes,
        "weekDates": week_dates,
        "pitCellsB64": _encode_uint8_mask(pit_cells),
        "heightsMmB64": heights_b64,
    }
    json_path = out_dir / "heightfields.json"
    json_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    return {
        "zone": "civil",
        "weeks": len(milestones),
        "grid": [ny, nx],
        "pit_cells_active": int(pit_cells.sum()),
        "json_kb": round(json_path.stat().st_size / 1024.0, 1),
        "textures_kb": round(tex_bytes / 1024.0, 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export compact Three.js weekly strata packs.")
    parser.add_argument("--site", choices=["all", "huntington", "civil"], default="all")
    args = parser.parse_args()

    results = []
    if args.site in ("all", "huntington"):
        results.append(export_huntington())
    if args.site in ("all", "civil"):
        results.append(export_civil())

    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
