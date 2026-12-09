"""
Phase 1 — Stage A: Zone 1 (civil) W07-W09 Vehicle, Machinery & Site Clutter Spatial Prompter
--------------------------------------------------------------------------------------------
Uses Gemini Robotics-ER 2 (`gemini-robotics-er-2-preview`, fallback `gemini-3.8-flash`) to
detect every stationary non-soil object inside or bordering the Zone 1 excavation pit across
the 6 W07..W09 clean plates (cam1 & cam2):
  - Rotary drilling rig (tracks, cab, AND full vertical mast)
  - Mobile crane (wheels, outriggers, cab, AND full boom)
  - Telehandler, boom lift, skid-steer/loader, generator/trailer
  - Pickup trucks & utility vehicles
  - Static grey site container (job box) & steel beam rack / drilling materials

Outputs under blender_soilworks/civil_dual_optical/vehicle_masks/:
  - vehicle_prompts_bundle.json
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

from backend.config import settings

OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CLEAN_DIR = OPT_ROOT / "clean_plates"
OUT_DIR = OPT_ROOT / "vehicle_masks"

IMG_W, IMG_H = 1280, 720
TARGET_VIEWS: List[Tuple[str, str]] = [
    ("W07", "cam1"),
    ("W07", "cam2"),
    ("W08", "cam1"),
    ("W08", "cam2"),
    ("W09", "cam1"),
    ("W09", "cam2"),
]

PROMPT_TEXT = (
    "Detect EVERY construction vehicle, heavy machine, and non-soil site clutter object "
    "located inside or immediately bordering the dirt excavation pit and construction work "
    "apron in this photo.\n"
    "You MUST include:\n"
    "1. Tall rotary drilling rig — include its tracks, yellow body/cab, AND its ENTIRE tall vertical mast.\n"
    "2. Mobile crane — include its wheels, outriggers, cab, AND its ENTIRE extended boom.\n"
    "3. All pickup trucks, telehandlers, boom lifts, skid-steers, loaders, red generators/trailers.\n"
    "4. Static site clutter inside/along the pit: the grey shipping/site container (job box) and "
    "any steel beam racks, metal frames, or stacked drilling materials on the pit floor.\n"
    "STRICTLY EXCLUDE distant parked cars in background parking lots far behind the trees/buildings, "
    "buildings, trees, and bare dirt/pit walls.\n\n"
    "Return ONLY valid JSON with normalized [y, x] coordinates scaled 0 to 1000:\n"
    "{\n"
    '  "objects": [\n'
    "    {\n"
    '      "label": "short_name",\n'
    '      "box_2d": [y0, x0, y1, x1],\n'
    '      "pos_points": [[y, x], ...],  // 3 to 6 points strictly ON the object (for cranes/rigs, include points along the mast/boom AND base)\n'
    '      "neg_points": [[y, x], ...]   // 2 to 4 points on bare dirt/soil immediately outside the object\n'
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


def _norm_pt_to_px(pt: List[float]) -> List[int]:
    y_n, x_n = float(pt[0]), float(pt[1])
    x_px = int(np.clip(round(x_n / 1000.0 * IMG_W), 0, IMG_W - 1))
    y_px = int(np.clip(round(y_n / 1000.0 * IMG_H), 0, IMG_H - 1))
    return [x_px, y_px]


def _norm_box_to_px(box: List[float]) -> List[int]:
    y0, x0, y1, x1 = [float(v) for v in box]
    return [
        int(np.clip(round(min(x0, x1) / 1000.0 * IMG_W), 0, IMG_W - 1)),
        int(np.clip(round(min(y0, y1) / 1000.0 * IMG_H), 0, IMG_H - 1)),
        int(np.clip(round(max(x0, x1) / 1000.0 * IMG_W), 0, IMG_W - 1)),
        int(np.clip(round(max(y0, y1) / 1000.0 * IMG_H), 0, IMG_H - 1)),
    ]


def detect_objects_gemini(client: genai.Client, img_path: Path) -> Tuple[str, List[Dict[str, Any]]]:
    img_bytes = img_path.read_bytes()
    models = ("gemini-robotics-er-2-preview", "gemini-3.8-flash")
    last_err: Exception | None = None
    for model in models:
        for attempt in range(3):
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                        PROMPT_TEXT,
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
                    b_px = _norm_box_to_px(box)
                    if (b_px[2] - b_px[0]) < 8 or (b_px[3] - b_px[1]) < 8:
                        continue
                    pos_px = [_norm_pt_to_px(p) for p in obj.get("pos_points", []) if len(p) == 2]
                    neg_px = [_norm_pt_to_px(p) for p in obj.get("neg_points", []) if len(p) == 2]
                    if not pos_px:
                        pos_px = [[(b_px[0] + b_px[2]) // 2, (b_px[1] + b_px[3]) // 2]]
                    objs_px.append({
                        "label": str(obj.get("label", "object")),
                        "box": b_px,
                        "pos": pos_px,
                        "neg": neg_px,
                    })
                if objs_px:
                    return model, objs_px
            except Exception as e:
                last_err = e
                wait = 2.0 * (attempt + 1)
                print(f"    [retry {attempt+1}] {model} error: {e} -> waiting {wait:.0f}s")
                time.sleep(wait)
    raise RuntimeError(f"Gemini vehicle detection failed for {img_path.name}: {last_err}")


def render_prompts_grid(bundle: Dict[str, Any], out_path: Path) -> None:
    cw, ch = 640, 360
    hdr = 34
    rows_n = 3  # W07, W08, W09
    canvas = np.full((44 + rows_n * (ch + hdr), cw * 2 + 8, 3), 22, dtype=np.uint8)
    cv2.putText(
        canvas,
        "Zone 1 W07-W09 Gemini Vehicle/Clutter Spatial Prompts (Boxes + Green Pos / Red Neg)",
        (14, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.62,
        (240, 244, 248),
        2,
        cv2.LINE_AA,
    )
    weeks = ["W07", "W08", "W09"]
    for ri, code in enumerate(weeks):
        y0 = 44 + ri * (ch + hdr)
        for ci, cam in enumerate(("cam1", "cam2")):
            x0 = ci * (cw + 8)
            key = f"{code}_{cam}"
            vinfo = bundle["views"][key]
            img = cv2.imread(str(CLEAN_DIR / vinfo["filename"]))
            ov = img.copy()
            for o in vinfo["objects"]:
                bx0, by0, bx1, by1 = o["box"]
                cv2.rectangle(ov, (bx0, by0), (bx1, by1), (0, 230, 255), 2)
                cv2.putText(
                    ov,
                    o["label"][:18],
                    (bx0, max(16, by0 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.46,
                    (0, 230, 255),
                    1,
                    cv2.LINE_AA,
                )
                for px, py in o["pos"]:
                    cv2.circle(ov, (px, py), 5, (40, 240, 60), -1)
                for px, py in o["neg"]:
                    cv2.circle(ov, (px, py), 4, (40, 60, 240), -1)
            cv2.rectangle(canvas, (x0, y0), (x0 + cw, y0 + hdr), (34, 38, 46), -1)
            cv2.putText(
                canvas,
                f"{key} | {vinfo['model']} | {len(vinfo['objects'])} objects",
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
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    bundle: Dict[str, Any] = {"views": {}}

    for code, cam in TARGET_VIEWS:
        key = f"{code}_{cam}"
        fname = f"{code}_{cam}_clean.png"
        img_path = CLEAN_DIR / fname
        if not img_path.exists():
            raise FileNotFoundError(f"Missing clean plate: {img_path}")
        print(f"[Gemini] Detecting vehicles/clutter in {fname}...", flush=True)
        model_used, objs = detect_objects_gemini(client, img_path)
        labels = [o["label"] for o in objs]
        print(f"  -> {model_used}: {len(objs)} objects: {labels}", flush=True)
        bundle["views"][key] = {
            "code": code,
            "cam": cam,
            "filename": fname,
            "model": model_used,
            "objects": objs,
        }

    bundle_path = OUT_DIR / "vehicle_prompts_bundle.json"
    bundle_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    render_prompts_grid(bundle, OUT_DIR / "prompts_check_grid.png")
    print(f"\n[DONE] Saved {bundle_path} and prompts_check_grid.png")


if __name__ == "__main__":
    main()
