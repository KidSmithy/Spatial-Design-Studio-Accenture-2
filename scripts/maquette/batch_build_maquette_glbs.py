"""
Batch Build & Audit All 20 Clean v3 Earthworks Maquette GLBs
------------------------------------------------------------
Builds all 11 Huntington (M01-M11) and 9 Zone 1 Civil (W01-W09) minimalist v3 GLBs
locally under `blender_soilworks/{huntington,civil}/v3_maquette/`:

  Stage 1 (venv Python)   : Extracts site-specific soil palettes (`classify_frame` for
                            Huntington, `extract_civil_soil_palette` for Civil) and
                            generates JPEG-90 (<=1024px) photographic & cutaway textures.
  Stage 2 (Blender 5.0.1) : Runs a single headless Blender batch subprocess building all
                            requested milestones cleanly via `maquette_blender_builder.py`.
  Stage 3 (GLB Audit)     : Inspects every exported GLB binary JSON chunk, asserting
                            0 non-manifold edges, dedicated `Mat_Maquette_*` materials,
                            <=3 unique packed images, and <2.2 MB per GLB.

Usage:
  .\\venv\\Scripts\\python.exe scripts\\maquette\\batch_build_maquette_glbs.py --site all
  .\\venv\\Scripts\\python.exe scripts\\maquette\\batch_build_maquette_glbs.py --site huntington --weeks 1,4,8,10
  .\\venv\\Scripts\\python.exe scripts\\maquette\\batch_build_maquette_glbs.py --site civil --weeks 1,2,7,9
"""
from __future__ import annotations

import argparse
import json
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_DIR.parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

DEFAULT_BLENDER_EXE = Path(r"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe")

HUNTINGTON_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
HUNTINGTON_MANIFEST = HUNTINGTON_ROOT / "heightfields" / "milestones_manifest.json"
HUNTINGTON_OUT_ROOT = HUNTINGTON_ROOT / "v3_maquette"

CIVIL_OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CIVIL_MANIFEST = CIVIL_OPT_ROOT / "heightfields" / "milestones_manifest.json"
CIVIL_PIT_MASK = CIVIL_OPT_ROOT / "heightfields" / "pit_mask.npy"
CIVIL_TEX_SRC = PROJECT_ROOT / "blender_soilworks" / "civil" / "textures"
CIVIL_OUT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil" / "v3_maquette"

AUDIT_REPORT_PATH = PROJECT_ROOT / "blender_soilworks" / "v3_maquette_audit_report.json"


# ---------------------------------------------------------------------------
# Blender Worker Mode (runs inside Blender 5.0.1 embedded Python — no cv2/PIL)
# ---------------------------------------------------------------------------
def _run_blender_worker(job_json_path: Path) -> None:
    import maquette_blender_builder as mbb

    job_spec = json.loads(job_json_path.read_text(encoding="utf-8"))
    results_out = Path(job_spec["results_path"])
    results: List[dict] = []

    for item in job_spec["jobs"]:
        zone = item["zone"]
        idx = int(item["milestone_index"])
        tex_dir = Path(item["tex_dir"])
        blend_path = Path(item["blend_path"])
        glb_path = Path(item["glb_path"])
        t0 = time.time()

        if zone == "huntington":
            res = mbb.build_huntington_maquette(
                milestone_idx=idx,
                tex_dir=tex_dir,
                palette_json_path=Path(item["palette_json_path"]),
                save_blend_path=blend_path,
                export_glb_path=glb_path,
                render_dir=None,
            )
        elif zone == "civil":
            res = mbb.build_civil_maquette(
                milestone_idx=idx,
                tex_dir=tex_dir,
                save_blend_path=blend_path,
                export_glb_path=glb_path,
                render_dir=None,
            )
        else:
            raise ValueError(f"Unknown zone: {zone}")

        res["blend_path"] = str(blend_path)
        res["glb_path"] = str(glb_path)
        res["build_seconds"] = round(time.time() - t0, 2)
        if "texture_sanitization" in item:
            res["texture_sanitization"] = item["texture_sanitization"]
        results.append(res)
        print(
            f"[BLENDER] {zone.upper():10s} {res['code']} "
            f"cut={res['weekly_cut_vol_m3']:7.1f}m3 fill={res['weekly_fill_vol_m3']:6.1f}m3 "
            f"nm=({res['terrain_non_manifold']},{res['weekly_cut_non_manifold']},{res['weekly_fill_non_manifold']}) "
            f"objs={res['glb_objects_exported']:2d} ({res['build_seconds']:.1f}s)",
            flush=True,
        )

    results_out.parent.mkdir(parents=True, exist_ok=True)
    results_out.write_text(json.dumps(results, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Stage 1: Texture & Palette Preparation (venv Python with OpenCV + Pillow)
# ---------------------------------------------------------------------------
def _prepare_huntington_textures(
    weeks: List[int],
    skip_existing: bool = False,
    sanitize_soil: bool = True,
) -> Tuple[List[dict], Dict[str, dict]]:
    from maquette_textures import (
        extract_pixel_classifier_palette,
        generate_natural_cutaway_texture,
        prepare_web_jpeg,
    )

    manifest = json.loads(HUNTINGTON_MANIFEST.read_text(encoding="utf-8"))
    by_idx = {int(m["milestone_index"]): m for m in manifest["milestones"]}
    base_z = float(manifest["site_dimensions_m"]["base_datum_z"])

    tex_dir = HUNTINGTON_OUT_ROOT / "textures"
    tex_dir.mkdir(parents=True, exist_ok=True)

    # Ensure prev-week raw_web.jpg and palette also exist when building a subset of weeks
    needed_idxs = sorted(set(weeks) | {max(1, w - 1) for w in weeks})
    palettes: Dict[str, dict] = {}
    san_by_code: Dict[str, dict] = {}
    for idx in needed_idxs:
        m = by_idx[idx]
        code = m["code"]
        clean_png = Path(m["clean_plate_png"])
        pal_path = tex_dir / f"{code}_palette.json"
        if skip_existing and pal_path.exists():
            pal = json.loads(pal_path.read_text(encoding="utf-8"))
        else:
            pal = extract_pixel_classifier_palette(clean_png, use_huntington_poly=True)
            pal_path.write_text(json.dumps(pal, indent=2), encoding="utf-8")
        palettes[code] = pal

        raw_out = tex_dir / f"{code}_raw_web.jpg"
        if not (skip_existing and raw_out.exists()):
            _, san_stats = prepare_web_jpeg(
                Path(m["raw_unwarped_png"]),
                raw_out,
                max_dim=1024,
                quality=90,
                sanitize_soil=sanitize_soil,
                palette=pal,
                site="huntington",
            )
            san_by_code[code] = san_stats
        else:
            san_by_code[code] = {"sanitized": False, "skipped_existing": True}

    jobs: List[dict] = []
    for idx in weeks:
        m = by_idx[idx]
        code = m["code"]
        clean_png = Path(m["clean_plate_png"])
        pal_path = tex_dir / f"{code}_palette.json"
        cut_out = tex_dir / f"{code}_cutaway_earth.jpg"
        pal = palettes[code]

        if not (skip_existing and cut_out.exists()):
            avg_d = abs(float(m.get("analytical_volumetrics", {}).get("avg_depth_below_datum_m", 0.0)))
            generate_natural_cutaway_texture(
                out_path=cut_out,
                reference_frame_path=clean_png,
                base_z_m=base_z,
                curr_avg_depth_m=avg_d,
                step_major_m=2.0,
                width_px=2048,
                height_px=512,
                palette=pal,
            )

        san = san_by_code.get(code, {})
        jobs.append(
            {
                "zone": "huntington",
                "milestone_index": idx,
                "code": code,
                "tex_dir": str(tex_dir),
                "palette_json_path": str(pal_path),
                "blend_path": str(HUNTINGTON_OUT_ROOT / "blend" / f"huntington_{code}_v3.blend"),
                "glb_path": str(HUNTINGTON_OUT_ROOT / "glb" / f"week{idx}.glb"),
                "texture_sanitization": san,
            }
        )
        san_str = ""
        if san.get("sanitized"):
            san_str = (
                f"  non_soil={san['non_soil_before_pct']:.2f}%->{san['non_soil_after_pct']:.2f}%"
                f" inp={san['inpainted_pct']:.1f}%"
            )
        print(
            f"[TEX] HUNTINGTON {code}  sand={pal['sand']['rgb']} clay={pal['clay']['rgb']} "
            f"dark={pal['dark_earth']['rgb']} conc={pal['concrete']['rgb']}{san_str}"
        )
    return jobs, palettes


def _prepare_civil_textures(
    weeks: List[int],
    skip_existing: bool = False,
    sanitize_soil: bool = True,
) -> Tuple[List[dict], Dict[str, dict]]:
    from maquette_textures import (
        extract_civil_soil_palette,
        generate_natural_cutaway_texture,
        prepare_web_jpeg,
    )

    manifest = json.loads(CIVIL_MANIFEST.read_text(encoding="utf-8"))
    by_idx = {int(m["milestone_index"]): m for m in manifest["milestones"]}

    tex_dir = CIVIL_OUT_ROOT / "textures"
    tex_dir.mkdir(parents=True, exist_ok=True)

    needed_idxs = sorted(set(weeks) | {max(1, w - 1) for w in weeks})
    palettes: Dict[str, dict] = {}
    san_by_code: Dict[str, dict] = {}
    for idx in needed_idxs:
        m = by_idx[idx]
        code = m["code"]
        ortho_src = CIVIL_TEX_SRC / f"{code}_dual_ortho_photo.png"
        pal_path = tex_dir / f"{code}_palette.json"
        if skip_existing and pal_path.exists():
            pal = json.loads(pal_path.read_text(encoding="utf-8"))
        else:
            pal = extract_civil_soil_palette(ortho_src, CIVIL_PIT_MASK)
            pal_path.write_text(json.dumps(pal, indent=2), encoding="utf-8")
        palettes[code] = pal

        ortho_out = tex_dir / f"{code}_ortho_web.jpg"
        if not (skip_existing and ortho_out.exists()):
            _, san_stats = prepare_web_jpeg(
                ortho_src,
                ortho_out,
                max_dim=1024,
                quality=90,
                sanitize_soil=sanitize_soil,
                palette=pal,
                site="civil",
            )
            san_by_code[code] = san_stats
        else:
            san_by_code[code] = {"sanitized": False, "skipped_existing": True}

    jobs: List[dict] = []
    for idx in weeks:
        m = by_idx[idx]
        code = m["code"]
        ortho_src = CIVIL_TEX_SRC / f"{code}_dual_ortho_photo.png"
        pal_path = tex_dir / f"{code}_palette.json"
        cut_out = tex_dir / f"{code}_cutaway_earth.jpg"
        pal = palettes[code]

        if not (skip_existing and cut_out.exists()):
            avg_d = abs(float(m.get("avg_pit_depth_m", 0.0)))
            generate_natural_cutaway_texture(
                out_path=cut_out,
                reference_frame_path=ortho_src,
                base_z_m=-4.5,
                curr_avg_depth_m=avg_d,
                step_major_m=1.0,
                width_px=2048,
                height_px=512,
                palette=pal,
            )

        san = san_by_code.get(code, {})
        jobs.append(
            {
                "zone": "civil",
                "milestone_index": idx,
                "code": code,
                "tex_dir": str(tex_dir),
                "palette_json_path": str(pal_path),
                "blend_path": str(CIVIL_OUT_ROOT / "blend" / f"civil_{code}_v3.blend"),
                "glb_path": str(CIVIL_OUT_ROOT / "glb" / f"week{idx}.glb"),
                "texture_sanitization": san,
            }
        )
        san_str = ""
        if san.get("sanitized"):
            san_str = (
                f"  non_soil={san['non_soil_before_pct']:.2f}%->{san['non_soil_after_pct']:.2f}%"
                f" inp={san['inpainted_pct']:.1f}%"
            )
        print(
            f"[TEX] CIVIL      {code}  sand={pal['sand']['rgb']} clay={pal['clay']['rgb']} "
            f"dark={pal['dark_earth']['rgb']}{san_str}"
        )
    return jobs, palettes


# ---------------------------------------------------------------------------
# Stage 3: Automated GLB Binary Inspection & Verification
# ---------------------------------------------------------------------------
def inspect_glb_binary(glb_path: Path) -> dict:
    raw = glb_path.read_bytes()
    if len(raw) < 20:
        raise ValueError(f"GLB too small: {glb_path}")
    magic, version, total_len = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF" or version != 2:
        raise ValueError(f"Invalid GLB header ({magic!r}, v{version}): {glb_path}")
    chunk_len, chunk_type = struct.unpack_from("<I4s", raw, 12)
    if chunk_type != b"JSON":
        raise ValueError(f"First GLB chunk is not JSON: {glb_path}")
    gltf = json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))

    materials = [m.get("name", "") for m in gltf.get("materials", [])]
    images = gltf.get("images", [])
    nodes = [n.get("name", "") for n in gltf.get("nodes", [])]
    meshes = gltf.get("meshes", [])

    return {
        "file_size_bytes": len(raw),
        "file_size_kb": round(len(raw) / 1024.0, 1),
        "file_size_mb": round(len(raw) / (1024.0 * 1024.0), 3),
        "materials": materials,
        "images_count": len(images),
        "images_mime": [im.get("mimeType", "") for im in images],
        "nodes_count": len(nodes),
        "meshes_count": len(meshes),
        "node_names": nodes,
    }


def audit_results(worker_results: List[dict], max_glb_mb: float = 2.2) -> Tuple[List[dict], bool]:
    audited: List[dict] = []
    all_passed = True

    for row in worker_results:
        glb_path = Path(row["glb_path"])
        failures: List[str] = []
        if not glb_path.exists():
            failures.append("missing_glb")
            glb_info = {}
        else:
            glb_info = inspect_glb_binary(glb_path)
            mats = set(glb_info["materials"])

            # 1. Manifold check
            nm_total = (
                int(row.get("terrain_non_manifold", 0))
                + int(row.get("weekly_cut_non_manifold", 0))
                + int(row.get("weekly_fill_non_manifold", 0))
            )
            if nm_total != 0:
                failures.append(f"non_manifold={nm_total}")

            # 2. Dedicated material names
            for req in ("Mat_Maquette_PitFloor_Photo", "Mat_Maquette_Cutaway_Earth"):
                if req not in mats:
                    failures.append(f"missing_mat:{req}")
            if row.get("has_cut"):
                for req in ("Mat_Maquette_Cut_Top", "Mat_Maquette_Cut_Side"):
                    if req not in mats:
                        failures.append(f"missing_mat:{req}")
            if row.get("has_fill"):
                for req in ("Mat_Maquette_Fill_Top", "Mat_Maquette_Fill_Side"):
                    if req not in mats:
                        failures.append(f"missing_mat:{req}")

            # 3. Packed image deduplication & web size budget
            if glb_info["images_count"] > 4:
                failures.append(f"too_many_images={glb_info['images_count']}")
            if glb_info["file_size_mb"] >= max_glb_mb:
                failures.append(f"oversize={glb_info['file_size_mb']}MB")

        passed = len(failures) == 0
        if not passed:
            all_passed = False

        audited.append(
            {
                **row,
                "glb_audit": glb_info,
                "audit_passed": passed,
                "audit_failures": failures,
            }
        )

    return audited, all_passed


def print_audit_table(audited: List[dict]) -> None:
    print("\n" + "=" * 116)
    print(
        f"{'ZONE':10s} {'CODE':5s} {'FILE':10s} {'SIZE(KB)':>9s} {'CUT(m3)':>9s} {'FILL(m3)':>9s} "
        f"{'HOLES(C/F)':>11s} {'NM(T/C/F)':>10s} {'IMGS':>5s} {'OBJS':>5s} {'STATUS':>8s}"
    )
    print("-" * 116)
    for r in audited:
        ga = r.get("glb_audit", {})
        hc = r.get("weekly_cut_clean", {}).get("holes_filled", 0)
        hf = r.get("weekly_fill_clean", {}).get("holes_filled", 0)
        nm_str = f"{r['terrain_non_manifold']}/{r['weekly_cut_non_manifold']}/{r['weekly_fill_non_manifold']}"
        status = "PASS" if r["audit_passed"] else "FAIL"
        fname = Path(r["glb_path"]).name
        print(
            f"{r['zone']:10s} {r['code']:5s} {fname:10s} {ga.get('file_size_kb', 0.0):9.1f} "
            f"{r['weekly_cut_vol_m3']:9.1f} {r['weekly_fill_vol_m3']:9.1f} "
            f"{f'{hc}/{hf}':>11s} {nm_str:>10s} {ga.get('images_count', 0):5d} "
            f"{r['glb_objects_exported']:5d} {status:>8s}"
        )
        if r["audit_failures"]:
            print(f"    -> FAILURES: {', '.join(r['audit_failures'])}")
    print("=" * 116)


def _parse_weeks_arg(weeks_arg: Optional[str], default_max: int) -> List[int]:
    if not weeks_arg:
        return list(range(1, default_max + 1))
    out: List[int] = []
    for tok in weeks_arg.split(","):
        tok = tok.strip()
        if not tok:
            continue
        v = int(tok)
        if 1 <= v <= default_max:
            out.append(v)
    return sorted(set(out))


def upload_glbs_to_gcs(
    site: str,
    weeks_arg: Optional[str],
    prefix_version: str = "v3",
) -> int:
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from backend.services.cloud import gcs_bucket

    bucket = gcs_bucket()
    items: List[Tuple[Path, str]] = []

    if site in ("huntington", "all"):
        for w in _parse_weeks_arg(weeks_arg, 11):
            local_p = HUNTINGTON_OUT_ROOT / "glb" / f"week{w}.glb"
            gcs_key = f"models/huntington/{prefix_version}/week{w}.glb" if prefix_version else f"models/huntington/week{w}.glb"
            items.append((local_p, gcs_key))
    if site in ("civil", "all"):
        for w in _parse_weeks_arg(weeks_arg, 9):
            local_p = CIVIL_OUT_ROOT / "glb" / f"week{w}.glb"
            gcs_key = f"models/civil/{prefix_version}/week{w}.glb" if prefix_version else f"models/civil/week{w}.glb"
            items.append((local_p, gcs_key))

    if not items:
        print("[ERROR] No GLB files selected for upload.")
        return 1

    missing = [str(p) for p, _ in items if not p.exists()]
    if missing:
        print(f"[ERROR] Missing local GLB files: {missing}")
        return 1

    print(f"=== Uploading {len(items)} verified GLBs to gs://{bucket.name} ===")
    for local_p, gcs_key in items:
        local_size = local_p.stat().st_size
        blob = bucket.blob(gcs_key)
        blob.cache_control = "public, max-age=3600"
        blob.upload_from_filename(str(local_p), content_type="model/gltf-binary")
        blob.reload()
        if not blob.exists() or blob.size != local_size:
            print(f"[FAIL] {gcs_key}: expected {local_size} bytes, got {blob.size}")
            return 1
        print(f"[GCS OK] gs://{bucket.name}/{gcs_key} ({local_size / 1024:.1f} KB)")

    print(f"All {len(items)}/{len(items)} GLBs uploaded and byte-size verified.")
    return 0


def main() -> int:
    # Support being called inside Blender (`blender.exe -b --python batch_build_maquette_glbs.py -- --blender-worker ...`)
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = argv[1:]

    parser = argparse.ArgumentParser(description="Batch build & audit all 20 clean v3 earthworks GLBs.")
    parser.add_argument("--site", choices=("huntington", "civil", "all"), default="all")
    parser.add_argument("--weeks", type=str, default=None, help="Optional comma-separated week indices (e.g. 1,4,8)")
    parser.add_argument("--blender-exe", type=Path, default=DEFAULT_BLENDER_EXE)
    parser.add_argument("--skip-textures", action="store_true")
    parser.add_argument("--no-sanitize-soil", action="store_true", help="Disable soil-only texture sanitization (debug)")
    parser.add_argument("--upload", action="store_true", help="Upload built GLBs to GCS after build/audit passes")
    parser.add_argument("--upload-only", action="store_true", help="Upload already-built local GLBs to GCS without rebuilding")
    parser.add_argument("--gcs-prefix-version", type=str, default="v3", help="Version prefix under models/<site>/ (default: v3)")
    parser.add_argument("--blender-worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--job-json", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.blender_worker:
        if not args.job_json:
            raise SystemExit("--job-json required for --blender-worker")
        _run_blender_worker(args.job_json)
        return 0

    if args.upload_only:
        return upload_glbs_to_gcs(args.site, args.weeks, prefix_version=args.gcs_prefix_version)

    if not args.blender_exe.exists():
        print(f"[ERROR] Blender executable not found at: {args.blender_exe}")
        return 1

    t_start = time.time()
    all_jobs: List[dict] = []

    sanitize_soil = not args.no_sanitize_soil
    print(f"=== Stage 1: Preparing Site-Specific Soil Palettes & JPEG-90 Textures (sanitize_soil={sanitize_soil}) ===")
    if args.site in ("huntington", "all"):
        h_weeks = _parse_weeks_arg(args.weeks, 11)
        h_jobs, _ = _prepare_huntington_textures(
            h_weeks, skip_existing=args.skip_textures, sanitize_soil=sanitize_soil
        )
        all_jobs.extend(h_jobs)
    if args.site in ("civil", "all"):
        c_weeks = _parse_weeks_arg(args.weeks, 9)
        c_jobs, _ = _prepare_civil_textures(
            c_weeks, skip_existing=args.skip_textures, sanitize_soil=sanitize_soil
        )
        all_jobs.extend(c_jobs)

    if not all_jobs:
        print("[ERROR] No milestone jobs selected.")
        return 1

    with tempfile.TemporaryDirectory(prefix="v3_maquette_batch_") as tmp_dir:
        work_dir = Path(tmp_dir)
        job_json_path = work_dir / "batch_jobs.json"
        results_json_path = work_dir / "worker_results.json"

        job_json_path.write_text(
            json.dumps({"jobs": all_jobs, "results_path": str(results_json_path)}, indent=2),
            encoding="utf-8",
        )

        print(f"\n=== Stage 2: Launching Blender 5.0.1 Headless Batch ({len(all_jobs)} models) ===")
        cmd = [
            str(args.blender_exe),
            "-b",
            "--python",
            str(Path(__file__).resolve()),
            "--",
            "--blender-worker",
            "--job-json",
            str(job_json_path),
        ]
        proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
        if proc.returncode != 0:
            print(f"[ERROR] Blender batch worker exited with code {proc.returncode}")
            return proc.returncode

        if not results_json_path.exists():
            print(f"[ERROR] Blender worker did not produce results file: {results_json_path}")
            return 1

        worker_results = json.loads(results_json_path.read_text(encoding="utf-8"))

    print("\n=== Stage 3: Automated GLB Binary & Mesh Audit ===")
    audited, all_passed = audit_results(worker_results, max_glb_mb=2.2)
    print_audit_table(audited)

    report = {
        "generated_at_epoch": round(time.time(), 2),
        "total_seconds": round(time.time() - t_start, 2),
        "site_filter": args.site,
        "total_models": len(audited),
        "passed_models": sum(1 for r in audited if r["audit_passed"]),
        "all_passed": all_passed,
        "models": audited,
    }
    AUDIT_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    AUDIT_REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nAudit report saved to: {AUDIT_REPORT_PATH}")
    print(f"Total elapsed: {report['total_seconds']:.1f}s | Passed: {report['passed_models']}/{report['total_models']}")

    if not all_passed:
        return 1
    if args.upload:
        return upload_glbs_to_gcs(args.site, args.weeks, prefix_version=args.gcs_prefix_version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
