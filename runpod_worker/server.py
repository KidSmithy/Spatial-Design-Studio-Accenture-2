"""
FastAPI Server for Runpod GPU Pod:
Molmo2-8B Point Grounding + SAM 2 Regional Mask Segmentation.
ZERO dummy fallbacks. Strictly requires GPU acceleration.
"""

import os
import io
import re
import json
import base64
import logging
from typing import Dict, List, Any, Optional
import numpy as np
from PIL import Image
import cv2

# Set up logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("molmo2_sam2_server")

import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

if not torch.cuda.is_available():
    raise RuntimeError("CUDA is strictly required for Molmo2-8B and SAM 2 inference.")

# Global model handles
molmo_model = None
molmo_processor = None
sam2_predictor = None

MOLMO_MODEL_ID = os.getenv("MOLMO_MODEL_ID", "allenai/Molmo2-8B")
SAM2_MODEL_ID = os.getenv("SAM2_MODEL_ID", "facebook/sam2.1-hiera-small")

# Regex pattern for Molmo2 pointing tokens
COORD_REGEX = re.compile(rf"<(?:points|tracks).*? coords=\"([0-9\t:;, .]+)\"/?>")
POINTS_REGEX = re.compile(r"([0-9]+)\s+([0-9]{3,4})\s+([0-9]{3,4})")

CLASS_COLORS = {
    "excavation_pit": (0, 140, 255),       # Orange
    "graded_subgrade": (0, 215, 255),      # Gold / Yellow
    "concrete_slab": (0, 220, 0),          # Green
    "bare_earth": (42, 42, 165),           # Brown
}


def load_all_models():
    """Load Molmo2-8B and SAM 2 onto GPU."""
    global molmo_model, molmo_processor, sam2_predictor

    logger.info("Loading Molmo2 model: %s", MOLMO_MODEL_ID)
    from transformers import AutoModelForImageTextToText, AutoProcessor
    molmo_processor = AutoProcessor.from_pretrained(
        MOLMO_MODEL_ID,
        trust_remote_code=True,
        dtype="auto",
        device_map="auto"
    )
    molmo_model = AutoModelForImageTextToText.from_pretrained(
        MOLMO_MODEL_ID,
        trust_remote_code=True,
        dtype="auto",
        device_map="auto"
    )
    logger.info("Molmo2 model loaded successfully on GPU.")

    logger.info("Loading SAM 2 predictor from %s", SAM2_MODEL_ID)
    from sam2.sam2_image_predictor import SAM2ImagePredictor

    sam2_predictor = SAM2ImagePredictor.from_pretrained(SAM2_MODEL_ID, device="cuda")
    logger.info("SAM 2 predictor loaded successfully on GPU.")


def parse_molmo_points(output_text: str, image_w: int, image_h: int) -> List[Dict[str, int]]:
    """Parse XML points coords returned by Molmo2-8B into pixel coordinates."""
    points = []
    for coord_match in COORD_REGEX.finditer(output_text):
        coord_str = coord_match.group(1)
        for pt_match in POINTS_REGEX.finditer(coord_str):
            # Coordinates are normalized [0 to 1000]
            x_norm = float(pt_match.group(2))
            y_norm = float(pt_match.group(3))
            px = int((x_norm / 1000.0) * image_w)
            py = int((y_norm / 1000.0) * image_h)
            if 0 <= px < image_w and 0 <= py < image_h:
                points.append({"x": px, "y": py})
    return points


def query_molmo_for_prompt(image_pil: Image.Image, prompt_str: str) -> str:
    """Run inference with Molmo2-8B given an image and prompt string."""
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt_str},
                {"type": "image", "image": image_pil},
            ],
        }
    ]
    inputs = molmo_processor.apply_chat_template(
        messages,
        tokenize=True,
        add_generation_prompt=True,
        return_tensors="pt",
        return_dict=True,
    )
    inputs = {k: v.to(molmo_model.device) for k, v in inputs.items()}
    with torch.inference_mode():
        generated_ids = molmo_model.generate(**inputs, max_new_tokens=512)
    
    generated_tokens = generated_ids[0, inputs["input_ids"].size(1):]
    return molmo_processor.tokenizer.decode(generated_tokens, skip_special_tokens=True)


app = FastAPI(title="Molmo2 + SAM 2 Civil Construction Evaluator")


class EvalRequest(BaseModel):
    image_base64: str
    roi: Optional[List[float]] = None  # [ymin, xmin, ymax, xmax] normalized
    phase_hint: Optional[str] = "Civil Earthworks"


@app.on_event("startup")
def startup_event():
    load_all_models()


@app.get("/health")
def health():
    return {
        "status": "ready",
        "gpu": torch.cuda.get_device_name(0),
        "vram_gb": round(torch.cuda.get_device_properties(0).total_memory / 1e9, 2),
        "molmo_loaded": molmo_model is not None,
        "sam2_loaded": sam2_predictor is not None
    }


@app.post("/evaluate")
def evaluate(req: EvalRequest):
    if molmo_model is None or sam2_predictor is None:
        raise HTTPException(status_code=503, detail="Models are not loaded.")

    # 1. Decode Image
    b64 = req.image_base64
    if "," in b64:
        b64 = b64.split(",")[1]
    img_data = base64.b64decode(b64)
    image_pil = Image.open(io.BytesIO(img_data)).convert("RGB")
    image_rgb = np.array(image_pil)
    h, w = image_rgb.shape[:2]

    # 2. Molmo2-8B Point Grounding
    # Positive prompts for target ground classes
    pos_prompt = (
        "Point to the active construction ground surface: "
        "excavation pit, cut trench, leveled subgrade pad, poured concrete slab, or bare earth. "
        "Do not point to machines or shadows."
    )
    neg_prompt = (
        "Point to construction machinery, drill rigs, excavators, cranes, dump trucks, "
        "deep building shadows, and standing water puddles."
    )

    pos_output = query_molmo_for_prompt(image_pil, pos_prompt)
    neg_output = query_molmo_for_prompt(image_pil, neg_prompt)

    pos_points = parse_molmo_points(pos_output, w, h)
    neg_points = parse_molmo_points(neg_output, w, h)

    # Class determination from phase or scene description
    class_prompt = "Name the single dominant ground surface visible in the central site: excavation_pit, graded_subgrade, concrete_slab, or bare_earth."
    class_output = query_molmo_for_prompt(image_pil, class_prompt).strip().lower()
    
    dom_class = "excavation_pit"
    for candidate in ["concrete_slab", "graded_subgrade", "excavation_pit", "bare_earth"]:
        if candidate in class_output:
            dom_class = candidate
            break

    # Tag class onto positive points
    for pt in pos_points:
        pt["class"] = dom_class
    for pt in neg_points:
        pt["class"] = "exclusion"

    # Strictly check that model generated points
    if not pos_points:
        logger.warning("Molmo did not return points with specific prompt; attempting broad ground prompt")
        fallback_pos = query_molmo_for_prompt(image_pil, "Point to the ground.")
        pos_points = parse_molmo_points(fallback_pos, w, h)
        for pt in pos_points:
            pt["class"] = dom_class

    if not pos_points:
        raise HTTPException(status_code=422, detail="Molmo2-8B did not detect any ground surface points in frame.")

    # 3. SAM 2 Regional Mask Segmentation
    roi = req.roi if req.roi else [0.18, 0.12, 0.94, 0.88]
    ymin, xmin, ymax, xmax = [int(roi[0]*h), int(roi[1]*w), int(roi[2]*h), int(roi[3]*w)]
    site_mask = np.zeros((h, w), dtype=bool)
    site_mask[ymin:ymax, xmin:xmax] = True
    total_site_pixels = np.count_nonzero(site_mask)

    sam2_predictor.set_image(image_rgb)
    coords = []
    labels = []
    for pt in pos_points:
        coords.append([pt["x"], pt["y"]])
        labels.append(1)  # positive foreground click
    for pt in neg_points:
        coords.append([pt["x"], pt["y"]])
        labels.append(0)  # negative background click

    masks, scores, _ = sam2_predictor.predict(
        point_coords=np.array(coords),
        point_labels=np.array(labels),
        multimask_output=False
    )
    ground_mask = (masks[0] > 0) & site_mask

    # 4. Pixel Area Calculation
    active_pixels = np.count_nonzero(ground_mask)
    progression_pct = round((active_pixels / max(1, total_site_pixels)) * 100.0, 1)
    progression_pct = min(100.0, max(0.0, progression_pct))

    class_ratio = round(active_pixels / total_site_pixels, 3)
    unworked_ratio = round(max(0.0, 1.0 - class_ratio), 3)

    # 5. Composite Overlay
    overlay_bgr = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2BGR)
    color_mask = np.zeros_like(overlay_bgr)
    color = CLASS_COLORS.get(dom_class, (0, 140, 255))
    color_mask[ground_mask] = color

    overlay_bgr[ground_mask] = cv2.addWeighted(overlay_bgr[ground_mask], 0.5, color_mask[ground_mask], 0.5, 0)
    cv2.rectangle(overlay_bgr, (xmin, ymin), (xmax, ymax), (0, 255, 0), 2)

    _, buf = cv2.imencode(".png", overlay_bgr)
    overlay_b64 = base64.b64encode(buf).decode("utf-8")

    return {
        "status": "success",
        "dominant_class": dom_class,
        "clearance_percent": progression_pct,
        "class_ratios": {
            f"{dom_class}_ratio": class_ratio,
            "unworked_ratio": unworked_ratio
        },
        "points": {
            "positive": pos_points,
            "negative": neg_points
        },
        "mask_base64": overlay_b64
    }
