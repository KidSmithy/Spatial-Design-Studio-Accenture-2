"""
Phase 1 — Stage A: Zone 4 (huntington) M06-M11 Non-Soil Object Spatial Prompter
-------------------------------------------------------------------------------
Uses Gemini Robotics-ER 2 (`gemini-robotics-er-2-preview`, fallback `gemini-3.8-flash`)
to detect every construction machine, vehicle, and loose site clutter object inside or
bordering the Zone 4 excavation pit across the 6 M06..M11 CAM 05 clean plates, while
STRICTLY KEEPING poured concrete slabs/footings and installed structural formwork intact:
  - INCLUDE (mask): cranes (tower/mobile body, tracks, mast, AND full boom/jib),
    excavators, concrete pump trucks + pump booms, mixer/dump trucks, boom lifts,
    telehandlers, skid-steers, pickup trucks, generators/trailers, site containers,
    tarps, loose stacked pipes/materials.
  - EXCLUDE (keep): poured concrete floor slabs, footings/pile caps, structural walls,
    installed structural formwork/shuttering, retaining walls, bare soil, and background
    streets/buildings/trees outside the pit.

Outputs under blender_soilworks/huntington/nonsoil_masks/:
  - nonsoil_prompts_bundle.json
  - prompts_check_grid.png
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
from google import genai
from google.genai import types

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import settings  # noqa: E402

CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"
OUT_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington" / "nonsoil_masks"

TARGET_CODES: List[str] = ["M06", "M07", "M08", "M09", "M10", "M11"]

PROMPT_TEXT = (
    "Detect EVERY construction machine, vehicle, and loose site clutter object located inside "
    "or immediately bordering the excavation pit in this elevated construction-site photo.\n"
    "You MUST INCLUDE (mask out):\n"
    "1. Cranes (tower cranes and mobile cranes) — include base/tracks/outriggers, cab, vertical "
    "mast, AND the ENTIRE extended boom/jib and cables.\n"
    "2. Heavy machinery & vehicles: excavators, backhoes, concrete pump trucks (including extended "
    "booms), concrete mixer trucks, dump trucks, telehandlers, boom/scissor lifts, skid-steers, "
    "pickup/utility trucks, generators, and trailers.\n"
    "3. Loose non-structural site clutter: shipping/site containers (job boxes), blue/plastic tarps, "
    "portable toilets, loose stacked pipes/rebar bundles, and dumpsters.\n\n"
    "STRICTLY EXCLUDE (do NOT mask):\n"
    "- Poured concrete floor slabs, concrete footings/pile caps, cured concrete decks, and structural "
    "concrete walls.\n"
    "- Installed structural formwork / shuttering / concrete forms attached to the building substructure.\n"
    "- Perimeter retaining/shoring walls, bare dirt/clay/sand pit floor, and distant background "
    "streets, cars, buildings, and trees outside the construction fence.\n\n"
    "Return ONLY valid JSON with normalized [y, x] coordinates scaled 0 to 1000:\n"
    "{\n"
    '  "objects": [\n'
    "    {\n"
    '      "label": "short_name",\n'
    '      "box_2d": [y0, x0, y1, x1],\n'
    '      "pos_points": [[y, x], ...],  // 3 to 6 points strictly ON the object (for cranes/booms, include points along the mast/boom AND base)\n'
    '      "neg_points": [[y, x], ...]   // 2 to 4 points on bare soil OR poured concrete/formwork immediately outside the object\n'
    "    }\n"
    "  ]\n"
    "}"
)


PROMPT_TEXT_AGGRESSIVE = (
    "Detect EVERY non-soil construction structure, machine, vehicle, and clutter object located "
    "inside or immediately bordering the excavation pit in this elevated construction-site photo, "
    "so that ONLY bare excavated dirt/soil/clay/sand remains unmasked inside the pit.\n"
    "You MUST INCLUDE (mask out) ALL of the following inside the pit:\n"
    "1. ALL tower cranes (full vertical white/lattice masts, bases, cables), excavators, vehicles, "
    "generators, trailers, and shipping/site containers.\n"
    "2. ALL poured concrete structures inside the pit: elevated concrete substructure decks/slabs, "
    "concrete elevator/stair core walls, square/rectangular concrete footings and pile caps.\n"
    "3. ALL timber formwork, shuttering, rebar cages, steel reinforcement mats, scaffolding, "
    "shoring props, stacked lumber/pipes, tarps, and loose construction materials.\n\n"
    "STRICTLY EXCLUDE (do NOT mask):\n"
    "- Bare brown, tan, ochre, or dark excavated dirt/soil/clay/sand pit floor and dirt slopes.\n"
    "- Perimeter shoring/retaining walls around the outer rim of the pit.\n"
    "- Distant background streets, houses, buildings, cars, and trees outside the site fence.\n\n"
    "Return ONLY valid JSON with normalized [y, x] coordinates scaled 0 to 1000:\n"
    "{\n"
    '  "objects": [\n'
    "    {\n"
    '      "label": "short_name",\n'
    '      "box_2d": [y0, x0, y1, x1],\n'
    '      "pos_points": [[y, x], ...],  // 4 to 8 points strictly ON the structure/object\n'
    '      "neg_points": [[y, x], ...]   // 2 to 4 points on bare brown dirt/soil immediately outside the object\n'
    "    }\n"
    "  ]\n"
    "}"
)


PROMPT_TEXT_ULTRA = (
    "Detect EVERY SINGLE non-soil construction object, concrete structure, slab, wall, machine, "
    "scaffold, formwork, rebar, and debris pile inside or bordering the excavation pit so that "
    "ONLY bare brown/tan dirt remains unmasked.\n"
    "You MUST INCLUDE (mask out) ALL of the following:\n"
    "1. ALL tower cranes (entire vertical white lattice masts, bases, cables), vehicles, containers.\n"
    "2. The ENTIRE elevated concrete deck AND its vertical concrete drop walls / underside.\n"
    "3. ALL concrete core walls, elevator/stair shafts, concrete footings, AND any grey/dark poured "
    "concrete basement floor slab (including shadowed concrete floor in the lower-right/south pit).\n"
    "4. ALL scaffolding, shoring props, timber formwork, wood planks, rebar cages, steel meshes, "
    "tarps, and scattered construction materials along the pit floor and west/south slopes.\n\n"
    "STRICTLY EXCLUDE (do NOT mask):\n"
    "- Bare brown/tan excavated soil/dirt slopes.\n"
    "- Outer perimeter site retaining walls and distant streets/houses/trees outside the fence.\n\n"
    "Return ONLY valid JSON with normalized [y, x] coordinates scaled 0 to 1000:\n"
    "{\n"
    '  "objects": [\n'
    "    {\n"
    '      "label": "short_name",\n'
    '      "box_2d": [y0, x0, y1, x1],\n'
    '      "pos_points": [[y, x], ...],  // 4 to 8 points strictly ON the structure/object\n'
    '      "neg_points": [[y, x], ...]   // 2 to 4 points on bare brown dirt immediately outside the object\n'
    "    }\n"
    "  ]\n"
    "}"
)


def _extract_json(text: str) -> Any:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, flags=re.S)
    if m:
        t = m.group(1).strip()
    return json.loads(t)


def _norm_pt_to_px(pt: List[float], img_w: int, img_h: int) -> List[int]:
    y_n, x_n = float(pt[0]), float(pt[1])
    x_px = int(np.clip(round(x_n / 1000.0 * img_w), 0, img_w - 1))
    y_px = int(np.clip(round(y_n / 1000.0 * img_h), 0, img_h - 1))
    return [x_px, y_px]


def _norm_box_to_px(box: List[float], img_w: int, img_h: int) -> List[int]:
    y0, x0, y1, x1 = [float(v) for v in box]
    return [
        int(np.clip(round(min(x0, x1) / 1000.0 * img_w), 0, img_w - 1)),
        int(np.clip(round(min(y0, y1) / 1000.0 * img_h), 0, img_h - 1)),
        int(np.clip(round(max(x0, x1) / 1000.0 * img_w), 0, img_w - 1)),
        int(np.clip(round(max(y0, y1) / 1000.0 * img_h), 0, img_h - 1)),
    ]


def detect_objects_gemini(
    client: genai.Client, img_path: Path, img_w: int, img_h: int, prompt_text: str = PROMPT_TEXT
) -> Tuple[str, List[Dict[str, Any]]]:
    img_bytes = img_path.read_bytes()
    models = ("gemini-robotics-er-2-preview", "gemini-3.8-flash", "gemini-2.5-flash")
    last_err: Exception | None = None
    for model in models:
        for attempt in range(3):
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                        prompt_text,
                    ],
                    config=types.GenerateContentConfig(
                        temperature=0.1,
                        response_mime_type="application/json",
                    ),
                )
                data = _extract_json(resp.text)
                objs_raw = data.get("objects", []) if isinstance(data, dict) else []
                objs_px: List[Dict[str, Any]] = []
                for obj in objs_raw:
                    box = obj.get("box_2d")
                    if not box or len(box) != 4:
                        continue
                    b_px = _norm_box_to_px(box, img_w, img_h)
                    if (b_px[2] - b_px[0]) < 8 or (b_px[3] - b_px[1]) < 8:
                        continue
                    pos_px = [_norm_pt_to_px(p, img_w, img_h) for p in obj.get("pos_points", []) if len(p) == 2]
                    neg_px = [_norm_pt_to_px(p, img_w, img_h) for p in obj.get("neg_points", []) if len(p) == 2]
                    if not pos_px:
                        pos_px = [[(b_px[0] + b_px[2]) // 2, (b_px[1] + b_px[3]) // 2]]
                    objs_px.append({
                        "label": str(obj.get("label", "object")),
                        "box": b_px,
                        "pos": pos_px,
                        "neg": neg_px,
                    })
                return model, objs_px
            except Exception as e:
                last_err = e
                wait = 2.0 * (attempt + 1)
                print(f"    [retry {attempt+1}] {model} error: {e} -> waiting {wait:.0f}s")
                time.sleep(wait)
    raise RuntimeError(f"Gemini non-soil detection failed for {img_path.name}: {last_err}")


def render_prompts_grid(bundle: Dict[str, Any], out_path: Path) -> None:
    cw, ch = 640, 360
    hdr = 34
    rows_n, cols_n = 3, 2  # 6 panels (M06..M11)
    canvas = np.full((44 + rows_n * (ch + hdr), cw * cols_n + 8, 3), 22, dtype=np.uint8)
    cv2.putText(
        canvas,
        "Zone 4 M06-M11 Gemini Non-Soil Prompts (Machinery/Clutter Only; Concrete/Formwork Kept)",
        (14, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (240, 244, 248),
        2,
        cv2.LINE_AA,
    )
    for idx, code in enumerate(TARGET_CODES):
        ri, ci = divmod(idx, cols_n)
        y0 = 44 + ri * (ch + hdr)
        x0 = ci * (cw + 8)
        vinfo = bundle["views"][code]
        img = cv2.imread(str(CLEAN_DIR / vinfo["filename"]))
        ov = img.copy()
        for o in vinfo["objects"]:
            bx0, by0, bx1, by1 = o["box"]
            cv2.rectangle(ov, (bx0, by0), (bx1, by1), (0, 230, 255), 3)
            cv2.putText(
                ov,
                o["label"][:22],
                (bx0, max(22, by0 - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (0, 230, 255),
                2,
                cv2.LINE_AA,
            )
            for px, py in o["pos"]:
                cv2.circle(ov, (px, py), 7, (40, 240, 60), -1)
            for px, py in o["neg"]:
                cv2.circle(ov, (px, py), 6, (40, 60, 240), -1)
        cv2.rectangle(canvas, (x0, y0), (x0 + cw, y0 + hdr), (34, 38, 46), -1)
        cv2.putText(
            canvas,
            f"{code} | {vinfo['model']} | {len(vinfo['objects'])} objects",
            (x0 + 10, y0 + 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.50,
            (180, 225, 255),
            1,
            cv2.LINE_AA,
        )
        canvas[y0 + hdr : y0 + hdr + ch, x0 : x0 + cw] = cv2.resize(
            ov, (cw, ch), interpolation=cv2.INTER_AREA
        )
    cv2.imwrite(str(out_path), canvas)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", nargs="*", default=TARGET_CODES, help="Subset of milestone codes to (re-)detect")
    ap.add_argument("--aggressive", action="store_true", help="Use aggressive clean-earthworks prompt (masks concrete/formwork/rebar/scaffolding too)")
    ap.add_argument("--ultra", action="store_true", help="Use ultra-aggressive prompt (masks ALL concrete slabs, shadowed slabs, walls, formwork, debris)")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bundle_path = OUT_DIR / "nonsoil_prompts_bundle.json"
    if bundle_path.exists():
        bundle: Dict[str, Any] = json.loads(bundle_path.read_text(encoding="utf-8"))
    else:
        bundle = {"views": {}}

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    prompt_text = PROMPT_TEXT_ULTRA if args.ultra else (PROMPT_TEXT_AGGRESSIVE if args.aggressive else PROMPT_TEXT)
    mode_tag = "ULTRA" if args.ultra else ("AGGRESSIVE" if args.aggressive else "STANDARD")

    for code in args.codes:
        fname = f"{code}_clean.png"
        img_path = CLEAN_DIR / fname
        if not img_path.exists():
            raise FileNotFoundError(f"Missing clean plate: {img_path}")
        img = cv2.imread(str(img_path))
        img_h, img_w = img.shape[:2]
        print(f"[Gemini/{mode_tag}] Detecting non-soil objects in {fname} ({img_w}x{img_h})...", flush=True)
        model_used, objs = detect_objects_gemini(client, img_path, img_w, img_h, prompt_text=prompt_text)
        labels = [o["label"] for o in objs]
        print(f"  -> {model_used}: {len(objs)} objects: {labels}", flush=True)
        bundle["views"][code] = {
            "code": code,
            "filename": fname,
            "width": img_w,
            "height": img_h,
            "model": model_used,
            "mode": mode_tag,
            "objects": objs,
        }

    bundle_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    render_prompts_grid(bundle, OUT_DIR / "prompts_check_grid.png")
    print(f"\n[DONE] Saved {bundle_path} and prompts_check_grid.png")


if __name__ == "__main__":
    main()
