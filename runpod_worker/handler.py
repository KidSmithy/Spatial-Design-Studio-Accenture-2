"""
Runpod Serverless / Pod Entrypoint:
Molmo2-8B Point Grounding + SAM 2 Regional Mask Segmentation.
ZERO dummy coordinates. Strictly requires GPU acceleration.
"""

import os
import io
import re
import json
import base64
import logging
from typing import Dict, List, Any, Tuple, Optional
import numpy as np
from PIL import Image
import cv2

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("molmo2_sam2_handler")

import torch

if not torch.cuda.is_available():
    logger.warning("CUDA is not available on this machine. Models will fail if invoked locally without GPU.")

_molmo_model = None
_molmo_processor = None
_sam2_predictor = None

MOLMO_MODEL_ID = os.getenv("MOLMO_MODEL_ID", "allenai/Molmo2-8B")
SAM2_CHECKPOINT = os.getenv("SAM2_CHECKPOINT", "/workspace/checkpoints/sam2.1_hiera_small.pt")
SAM2_CONFIG = os.getenv("SAM2_CONFIG", "configs/sam2.1/sam2.1_hiera_s.yaml")

COORD_REGEX = re.compile(rf"<(?:points|tracks).*? coords=\"([0-9\t:;, .]+)\"/?>")
POINTS_REGEX = re.compile(r"([0-9]+)\s+([0-9]{3,4})\s+([0-9]{3,4})")

CLASS_COLORS = {
    "excavation_pit": (0, 140, 255),       # Orange
    "graded_subgrade": (0, 215, 255),      # Gold / Yellow
    "concrete_slab": (0, 220, 0),          # Green
    "bare_earth": (42, 42, 165),           # Brown
}


def load_models():
    """Load Molmo2-8B and SAM 2 onto GPU."""
    global _molmo_model, _molmo_processor, _sam2_predictor

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is strictly required for Molmo2-8B and SAM 2 inference.")

    if _molmo_model is None:
        logger.info("Loading Molmo2 model: %s", MOLMO_MODEL_ID)
        from transformers import AutoModelForImageTextToText, AutoProcessor
        _molmo_processor = AutoProcessor.from_pretrained(
            MOLMO_MODEL_ID,
            trust_remote_code=True,
            dtype="auto",
            device_map="auto"
        )
        _molmo_model = AutoModelForImageTextToText.from_pretrained(
            MOLMO_MODEL_ID,
            trust_remote_code=True,
            dtype="auto",
            device_map="auto"
        )
        logger.info("Molmo2 model loaded successfully on GPU.")

    if _sam2_predictor is None and os.path.exists(SAM2_CHECKPOINT):
        logger.info("Loading SAM 2 predictor from %s", SAM2_CHECKPOINT)
        from sam2.build_sam import build_sam2
        from sam2.sam2_image_predictor import SAM2ImagePredictor

        sam2_model = build_sam2(SAM2_CONFIG, SAM2_CHECKPOINT, device="cuda")
        _sam2_predictor = SAM2ImagePredictor(sam2_model)
        logger.info("SAM 2 predictor loaded successfully on GPU.")


def parse_molmo_points(output_text: str, image_w: int, image_h: int) -> List[Dict[str, int]]:
    """Parse XML points coords returned by Molmo2-8B into pixel coordinates."""
    points = []
    for coord_match in COORD_REGEX.finditer(output_text):
        coord_str = coord_match.group(1)
        for pt_match in POINTS_REGEX.finditer(coord_str):
            x_norm = float(pt_match.group(2))
            y_norm = float(pt_match.group(3))
            px = int((x_norm / 1000.0) * image_w)
            py = int((y_norm / 1000.0) * image_h)
            if 0 <= px < image_w and 0 <= py < image_h:
                points.append({"x": px, "y": py})
    return points


def query_molmo_for_prompt(image_pil: Image.Image, prompt_str: str) -> str:
    """Run inference with Molmo2-8B."""
    if _molmo_model is None or _molmo_processor is None:
        raise RuntimeError("Molmo2-8B model is not initialized on GPU.")

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt_str},
                {"type": "image", "image": image_pil},
            ],
        }
    ]
    inputs = _molmo_processor.apply_chat_template(
        messages,
        tokenize=True,
        add_generation_prompt=True,
        return_tensors="pt",
        return_dict=True,
    )
    inputs = {k: v.to(_molmo_model.device) for k, v in inputs.items()}
    with torch.inference_mode():
        generated_ids = _molmo_model.generate(**inputs, max_new_tokens=512)

    generated_tokens = generated_ids[0, inputs["input_ids"].size(1):]
    return _molmo_processor.tokenizer.decode(generated_tokens, skip_special_tokens=True)


def decode_base64_image(b64_str: str) -> np.ndarray:
    if "," in b64_str:
        b64_str = b64_str.split(",")[1]
    img_data = base64.b64decode(b64_str)
    pil_img = Image.open(io.BytesIO(img_data)).convert("RGB")
    return np.array(pil_img)


def encode_image_to_base64(img_bgr: np.ndarray) -> str:
    _, buffer = cv2.imencode(".png", img_bgr)
    return base64.b64encode(buffer).decode("utf-8")


def process_image(event: Dict[str, Any]) -> Dict[str, Any]:
    input_data = event.get("input", {})
    image_b64 = input_data.get("image_base64")
    if not image_b64:
        return {"status": "error", "message": "Missing image_base64 in input"}

    image_rgb = decode_base64_image(image_b64)
    image_pil = Image.fromarray(image_rgb)
    h, w = image_rgb.shape[:2]

    # 1. Molmo2-8B Point Grounding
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

    class_prompt = "Name the single dominant ground surface visible in the central site: excavation_pit, graded_subgrade, concrete_slab, or bare_earth."
    class_output = query_molmo_for_prompt(image_pil, class_prompt).strip().lower()

    dom_class = "excavation_pit"
    for candidate in ["concrete_slab", "graded_subgrade", "excavation_pit", "bare_earth"]:
        if candidate in class_output:
            dom_class = candidate
            break

    for pt in pos_points:
        pt["class"] = dom_class
    for pt in neg_points:
        pt["class"] = "exclusion"

    if not pos_points:
        raise RuntimeError("Molmo2-8B did not detect any ground surface points in frame.")

    # 2. SAM 2 Regional Segmentation
    if _sam2_predictor is None:
        raise RuntimeError("SAM 2 predictor is not initialized on GPU.")

    roi = input_data.get("roi") or [0.18, 0.12, 0.94, 0.88]
    ymin, xmin, ymax, xmax = [int(roi[0]*h), int(roi[1]*w), int(roi[2]*h), int(roi[3]*w)]
    site_mask = np.zeros((h, w), dtype=bool)
    site_mask[ymin:ymax, xmin:xmax] = True
    total_site_pixels = np.count_nonzero(site_mask)

    _sam2_predictor.set_image(image_rgb)
    coords = []
    labels = []
    for pt in pos_points:
        coords.append([pt["x"], pt["y"]])
        labels.append(1)
    for pt in neg_points:
        coords.append([pt["x"], pt["y"]])
        labels.append(0)

    masks, scores, _ = _sam2_predictor.predict(
        point_coords=np.array(coords),
        point_labels=np.array(labels),
        multimask_output=False
    )
    ground_mask = (masks[0] > 0) & site_mask

    # 3. Calculations
    active_pixels = np.count_nonzero(ground_mask)
    progression_pct = round((active_pixels / max(1, total_site_pixels)) * 100.0, 1)
    progression_pct = min(100.0, max(0.0, progression_pct))

    class_ratio = round(active_pixels / total_site_pixels, 3)
    unworked_ratio = round(max(0.0, 1.0 - class_ratio), 3)

    # 4. Color Overlay
    overlay_bgr = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2BGR)
    color_mask = np.zeros_like(overlay_bgr)
    color = CLASS_COLORS.get(dom_class, (0, 140, 255))
    color_mask[ground_mask] = color
    overlay_bgr[ground_mask] = cv2.addWeighted(overlay_bgr[ground_mask], 0.5, color_mask[ground_mask], 0.5, 0)
    cv2.rectangle(overlay_bgr, (xmin, ymin), (xmax, ymax), (0, 255, 0), 2)

    overlay_b64 = encode_image_to_base64(overlay_bgr)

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


def handler(event: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return process_image(event)
    except Exception as exc:
        logger.exception("Error processing event: %s", exc)
        return {"status": "error", "message": str(exc)}


if __name__ == "__main__":
    load_models()
    try:
        import runpod
        runpod.serverless.start({"handler": handler})
    except Exception as e:
        logger.info("Running locally or standalone: %s", e)
