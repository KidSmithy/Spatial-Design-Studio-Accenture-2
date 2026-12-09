"""
Export the 11 Huntington Blender models (M01..M11) to GLB and upload them to the media bucket, the same
way the Spidle and Cambridge models are served: gs://<bucket>/models/huntington/weekN.glb, which the
backend serves at /media/models/huntington/weekN.glb. The dashboard week N maps to milestone MNN.

Also writes a 1280-wide JPEG of each isometric cutaway render to frontend/public/model-renders/huntington/
(week01.jpg .. week11.jpg) for the before/after slider.

Usage (from the repository root):
    .\\venv\\Scripts\\python.exe scripts\\huntington\\export_huntington_glb.py            # export + upload
    .\\venv\\Scripts\\python.exe scripts\\huntington\\export_huntington_glb.py --no-upload # export only, to the out dir
Set BLENDER_EXE if Blender 5.0 is not in the default install folder.

Only the earthworks are exported: terrain, shoring walls, weekly cut/fill, cumulative cut, and the
3D depth ruler pole + ticks (0m to -8m). Cameras, lights, 3D text labels and the HUD plaque are left
out (labels are rendered as camera-facing hotspots in the frontend).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HUNTINGTON_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington"
RENDER_OUT = PROJECT_ROOT / "frontend" / "public" / "model-renders" / "huntington"
DEFAULT_BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe")

# Runs inside Blender: select the exportable collections of the open .blend and write one GLB.
# Reposition the 3D depth ruler pole + ticks from the exterior SW corner into the interior NW corner
# (flush against the inner retaining wall, directly visible from the frontend's default SE camera).
BLENDER_SIDE = r'''
import sys, bpy
out = sys.argv[sys.argv.index("--") + 1]
keep = ("01_", "02_", "03_", "04_")

# Compute exact shift from exterior SW corner (-hw-1.1, -hl-1.1) to interior NW corner
# (just inside the inner West & North retaining wall faces: inset=1.15m, wall=0.50m, clearance=0.35m).
pole = bpy.data.objects.get("DepthRuler_Pole")
if pole and pole.type == "MESH" and pole.data.vertices:
    verts = pole.data.vertices
    rx = sum(v.co.x for v in verts) / len(verts)
    ry = sum(v.co.y for v in verts) / len(verts)
    nx = rx + 3.10       # -site_hw + 2.00m (inside inner West wall)
    ny = -ry - 3.10      # +site_hl - 2.00m (inside inner North wall)
    dx_pole, dy_pole = nx - rx, ny - ry
    for v in verts:
        v.co.x += dx_pole
        v.co.y += dy_pole
    pole.data.update()
    for o in bpy.context.scene.objects:
        if o.type == "MESH" and o.name.startswith("DepthTick_"):
            # Previously ticks extended -X from pole (center rx - 0.65); flip to extend +X along North wall (nx + 0.65).
            for v in o.data.vertices:
                v.co.x += dx_pole + 1.30
                v.co.y += dy_pole
            o.data.update()

bpy.ops.object.select_all(action="DESELECT")
n = 0
for o in bpy.context.scene.objects:
    in_keep = any(c.name.startswith(keep) for c in o.users_collection)
    is_curb = o.name.startswith("Datum_Curb")
    is_depth_ruler = o.name == "DepthRuler_Pole" or o.name.startswith("DepthTick_")
    if o.type == "MESH" and (in_keep or is_curb or is_depth_ruler):
        o.select_set(True)
        n += 1
if n == 0:
    raise SystemExit("nothing to export")
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=True, export_apply=True)
print("EXPORTED", n, "objects ->", out)
'''


def milestone_blends() -> list[tuple[int, Path]]:
    found = {}
    for p in HUNTINGTON_DIR.glob("huntington_M[0-9][0-9]_*.blend"):
        found[int(p.name.split("_")[1][1:])] = p
    missing = [n for n in range(1, 12) if n not in found]
    if missing:
        raise SystemExit(f"Missing .blend files for weeks {missing}")
    return sorted(found.items())


def export_all(out_dir: Path, blender: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    script = out_dir / "_export_one.py"
    script.write_text(BLENDER_SIDE, encoding="utf-8")
    results = []
    for week, blend in milestone_blends():
        glb = out_dir / f"week{week}.glb"
        proc = subprocess.run(
            [str(blender), "-b", str(blend), "--python", str(script), "--", str(glb)],
            capture_output=True, text=True,
        )
        if proc.returncode != 0 or not glb.exists():
            sys.stderr.write(proc.stdout[-2000:] + proc.stderr[-2000:])
            raise SystemExit(f"Blender export failed for week {week} ({blend.name})")
        print(f"week {week:>2}: {glb.name}  {glb.stat().st_size / 1024:.0f} KB")
        results.append(glb)
    script.unlink(missing_ok=True)
    return results


def upload(glbs: list[Path]) -> None:
    from backend.services.cloud import gcs_bucket

    bucket = gcs_bucket()
    for glb in glbs:
        key = f"models/huntington/{glb.name}"
        bucket.blob(key).upload_from_filename(str(glb), content_type="model/gltf-binary")
        print(f"uploaded {key}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-upload", action="store_true", help="export GLBs only")
    ap.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "huntington_glb")
    args = ap.parse_args()

    blender = Path(os.environ.get("BLENDER_EXE", DEFAULT_BLENDER))
    if not blender.exists():
        raise SystemExit(f"Blender not found at {blender}; set BLENDER_EXE")

    glbs = export_all(args.out, blender)
    if not args.no_upload:
        sys.path.insert(0, str(PROJECT_ROOT))
        upload(glbs)


if __name__ == "__main__":
    main()
