import os
import cv2
import logging
from typing import List
from PIL import Image

logger = logging.getLogger(__name__)


def tool_crop_roi(image_path: str, bbox: List[float], output_suffix: str = "crop") -> str:
    """
    Crop a normalized bounding box [ymin, xmin, ymax, xmax] from an image and save it next to the
    original. Raises on a missing image or an invalid box; returns the saved crop path.
    """
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Image not found for ROI crop: {image_path}")
    ymin, xmin, ymax, xmax = bbox
    if not (0.0 <= ymin < ymax <= 1.0 and 0.0 <= xmin < xmax <= 1.0):
        raise ValueError(f"Invalid normalized bbox [ymin, xmin, ymax, xmax]: {bbox}")

    with Image.open(image_path) as img:
        w, h = img.size
        cropped = img.crop((int(xmin * w), int(ymin * h), int(xmax * w), int(ymax * h)))
        base, ext = os.path.splitext(image_path)
        crop_path = f"{base}_{output_suffix}{ext}"
        cropped.save(crop_path, quality=95)
    logger.info("Saved ROI crop to %s", crop_path)
    return crop_path


def tool_extract_timestamp(image_path: str) -> str:
    """
    Save the top-right corner (burned-in camera timestamp) of an image next to the original.
    Raises on a missing or unreadable image; returns the saved crop path.
    """
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Image not found for timestamp crop: {image_path}")
    img = cv2.imread(image_path)
    if img is None:
        raise RuntimeError(f"Could not decode image: {image_path}")
    h, w = img.shape[:2]
    # Top-right timestamp area (y: 0 to 70, x: 65% to 100%)
    ts_crop = img[0:70, int(w * 0.65):w]
    base, ext = os.path.splitext(image_path)
    ts_path = f"{base}_ts{ext}"
    if not cv2.imwrite(ts_path, ts_crop):
        raise RuntimeError(f"Could not write timestamp crop: {ts_path}")
    return ts_path
