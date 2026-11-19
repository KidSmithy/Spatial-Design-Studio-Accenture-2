"""
Standalone Experimental Testbench:
Evaluate Huntington Apartments earthworks progression (10.0s to 70.0s)
using Live Molmo2-8B Point Grounding + SAM 2 Mask Segmentation hosted on Runpod GPU Pod.

ZERO dummy coordinates. ZERO simulated progressions. ZERO geometric circle heuristics.
Strictly communicates with the remote Runpod RTX 4090 GPU Worker.
"""

import os
import sys
import json
import time
import base64
from pathlib import Path
from typing import Dict, Any, List

import cv2
import numpy as np
import requests
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

VIDEO_PATH = PROJECT_ROOT / "Huntington Apartments Time Lapse [KV3wcnMOs30].mp4"
OUTPUT_DIR = PROJECT_ROOT / "scratch" / "molmo_sam2_results"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# 11 Milestone Checkpoints across active civil construction (10.0s to 70.0s)
# 10.0s is the exact frame where real site footage begins after the title card.
MILESTONES = [
    {"index": 1, "sec": 10.0, "phase": "Initial Bare Site & Surface Setup"},
    {"index": 2, "sec": 16.0, "phase": "Perimeter Shoring & Contiguous Piling"},
    {"index": 3, "sec": 22.0, "phase": "Initial Bulk Excavation Cut & Haul Ramp"},
    {"index": 4, "sec": 28.0, "phase": "Active Deep Bulk Pit Excavation"},
    {"index": 5, "sec": 34.0, "phase": "Pit Deepening & Earth Haulage Operations"},
    {"index": 6, "sec": 40.0, "phase": "Foundation Cap Piling Across Pit Floor"},
    {"index": 7, "sec": 46.0, "phase": "Subgrade Leveling & Detailed Pit Trimming"},
    {"index": 8, "sec": 52.0, "phase": "Blinding Concrete & Tower Crane Erection"},
    {"index": 9, "sec": 58.0, "phase": "Basement Slab Rebar Grid Placement"},
    {"index": 10, "sec": 64.0, "phase": "Continuous Concrete Slab Pouring"},
    {"index": 11, "sec": 70.0, "phase": "Ground Substructure & Slab Complete (100%)"},
]

# Site disturbance ROI bounding box [ymin, xmin, ymax, xmax] (normalized)
SITE_ROI = [0.18, 0.12, 0.94, 0.88]

CLASS_COLORS = {
    "excavation_pit": (0, 140, 255),      # Orange
    "graded_subgrade": (0, 215, 255),     # Yellow / Gold
    "concrete_slab": (0, 220, 0),         # Green
    "bare_earth": (42, 42, 165),          # Brown
}


def get_active_pod_url() -> str:
    """Read the active Runpod pod ID and build proxy URL."""
    pod_id_file = PROJECT_ROOT / "scratch" / "active_pod.txt"
    if not pod_id_file.exists():
        raise FileNotFoundError(f"Active pod file not found at {pod_id_file}. Run deploy_molmo_pod.py first.")
    
    with open(pod_id_file, "r", encoding="utf-8") as f:
        pod_id = f.read().strip()
    
    if not pod_id:
        raise ValueError("Pod ID in active_pod.txt is empty.")
    
    return f"https://{pod_id}-8000.proxy.runpod.net"


def extract_frame_at_second(cap: cv2.VideoCapture, target_sec: float) -> np.ndarray:
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frame_number = int(target_sec * fps)
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
    ret, frame_bgr = cap.read()
    if not ret:
        raise RuntimeError(f"Could not read frame at {target_sec}s (frame {frame_number})")
    return frame_bgr


def call_runpod_evaluator(endpoint_url: str, frame_bgr: np.ndarray, roi: List[float], phase_hint: str) -> Dict[str, Any]:
    """Send keyframe to live Runpod Molmo2-8B + SAM 2 worker."""
    _, buf = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    img_b64 = base64.b64encode(buf).decode("utf-8")

    payload = {
        "image_base64": img_b64,
        "roi": roi,
        "phase_hint": phase_hint
    }

    resp = requests.post(
        f"{endpoint_url}/evaluate",
        json=payload,
        headers={"Content-Type": "application/json"},
        timeout=180
    )

    if resp.status_code != 200:
        raise RuntimeError(f"Runpod Evaluator returned HTTP {resp.status_code}: {resp.text}")

    data = resp.json()
    if data.get("status") != "success":
        raise RuntimeError(f"Runpod Evaluator error: {data.get('message')}")

    return data


def draw_points_visualization(frame_bgr: np.ndarray, points_data: dict, roi: list) -> np.ndarray:
    """Render the exact 2D pixel coordinates returned by Molmo2-8B."""
    vis = frame_bgr.copy()
    h, w = vis.shape[:2]
    ymin, xmin, ymax, xmax = [int(roi[0]*h), int(roi[1]*w), int(roi[2]*h), int(roi[3]*w)]

    # Draw Site ROI
    cv2.rectangle(vis, (xmin, ymin), (xmax, ymax), (255, 255, 0), 2)
    cv2.putText(vis, "Site Boundary (ROI)", (xmin + 10, ymin + 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

    # Draw Positive Points
    for pt in points_data.get("positive", []):
        px, py = pt["x"], pt["y"]
        cls = pt.get("class", "ground")
        cv2.circle(vis, (px, py), 10, (0, 255, 0), -1)
        cv2.circle(vis, (px, py), 13, (0, 0, 0), 2)
        cv2.putText(vis, f"+ {cls}", (px + 15, py + 5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

    # Draw Negative Points
    for pt in points_data.get("negative", []):
        nx, ny = pt["x"], pt["y"]
        cls = pt.get("class", "exclusion")
        cv2.drawMarker(vis, (nx, ny), (0, 0, 255), markerType=cv2.MARKER_TILTED_CROSS, markerSize=20, thickness=3)
        cv2.putText(vis, f"- {cls}", (nx + 15, ny + 5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)

    return vis


def create_3panel_composite(original: np.ndarray, points_vis: np.ndarray, mask_vis: np.ndarray, title: str) -> np.ndarray:
    target_w, target_h = 640, 360
    p1 = cv2.resize(original, (target_w, target_h))
    p2 = cv2.resize(points_vis, (target_w, target_h))
    p3 = cv2.resize(mask_vis, (target_w, target_h))

    cv2.putText(p1, "1. Camera Keyframe", (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2)
    cv2.putText(p2, "2. Molmo2-8B Point Grounding", (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 255, 255), 2)
    cv2.putText(p3, "3. SAM 2 Regional Mask", (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 255, 0), 2)

    composite = np.hstack([p1, p2, p3])
    banner = np.zeros((55, composite.shape[1], 3), dtype=np.uint8)
    cv2.putText(banner, title, (20, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 255, 255), 2)

    return np.vstack([banner, composite])


def main():
    print("==================================================================")
    print("Runpod Live Molmo2-8B + SAM 2 Evaluation on Huntington Apartments")
    print(f"Video: {VIDEO_PATH.name}")
    print("Zero Dummy Fallbacks. Live GPU Point Grounding & Regional Segmentation.")
    print("==================================================================\n")

    pod_url = get_active_pod_url()
    print(f"Connecting to Runpod Pod URL: {pod_url}")
    
    # Check health
    health_resp = requests.get(f"{pod_url}/health", timeout=10)
    if health_resp.status_code != 200:
        raise RuntimeError(f"Runpod health check failed: {health_resp.status_code} {health_resp.text}")
    print(f"Pod Health Check Passed: {health_resp.json()}\n")

    cap = cv2.VideoCapture(str(VIDEO_PATH))
    results = []

    for m in MILESTONES:
        idx = m["index"]
        sec = m["sec"]
        phase = m["phase"]
        mm = int(sec // 60)
        ss = sec % 60
        ts_str = f"{mm:02d}:{ss:04.1f}"

        print(f"\n[{idx}/11] Evaluating Milestone {idx:02d} | Timestamp: {ts_str} ({sec:.1f}s) | Phase: {phase}")

        frame_bgr = extract_frame_at_second(cap, sec)
        raw_frame_path = OUTPUT_DIR / f"milestone_{idx:02d}_frame.jpg"
        cv2.imwrite(str(raw_frame_path), frame_bgr)

        # Send frame to Runpod GPU worker
        t0 = time.time()
        eval_result = call_runpod_evaluator(pod_url, frame_bgr, SITE_ROI, phase)
        dt = time.time() - t0

        dom_class = eval_result["dominant_class"]
        clearance_pct = eval_result["clearance_percent"]
        class_ratios = eval_result["class_ratios"]
        points = eval_result["points"]
        
        pos_count = len(points.get("positive", []))
        neg_count = len(points.get("negative", []))
        print(f"    -> Inferred in {dt:.2f}s | Dominant: {dom_class} | Clearance: {clearance_pct}% | Points: +{pos_count} / -{neg_count}")

        # Decode SAM 2 mask overlay
        mask_bytes = base64.b64decode(eval_result["mask_base64"])
        mask_np = np.frombuffer(mask_bytes, np.uint8)
        mask_overlay_bgr = cv2.imdecode(mask_np, cv2.IMREAD_COLOR)

        # Render Molmo2 points
        points_vis = draw_points_visualization(frame_bgr, points, SITE_ROI)

        # Composite 3 panels
        title_str = f"Milestone {idx:02d} | Time: {ts_str} | Phase: {phase} | Dominant: {dom_class} | Evaluated: {clearance_pct}%"
        composite = create_3panel_composite(frame_bgr, points_vis, mask_overlay_bgr, title_str)

        composite_path = OUTPUT_DIR / f"milestone_{idx:02d}_composite.jpg"
        cv2.imwrite(str(composite_path), composite)

        results.append({
            "milestone": idx,
            "timestamp_seconds": sec,
            "timestamp_formatted": ts_str,
            "phase": phase,
            "dominant_class": dom_class,
            "clearance_percent": clearance_pct,
            "class_ratios": class_ratios,
            "points_count": {"positive": pos_count, "negative": neg_count},
            "points": points,
            "composite_image": str(composite_path.name),
            "inference_duration_seconds": round(dt, 2)
        })

    cap.release()

    # Save structured report
    report_json_path = OUTPUT_DIR / "report.json"
    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    # Generate Markdown summary
    report_md_path = OUTPUT_DIR / "report.md"
    with open(report_md_path, "w", encoding="utf-8") as f:
        f.write("# Live Runpod Molmo2-8B + SAM 2 Site Clearance & Earthworks Progression\n\n")
        f.write(f"**Video:** `{VIDEO_PATH.name}`  \n")
        f.write(f"**Execution Host:** Runpod NVIDIA GeForce RTX 4090 GPU  \n")
        f.write(f"**Models:** `allenai/Molmo2-8B` (Point Grounding) + `facebook/sam2.1-hiera-small` (Mask Segmentation)  \n")
        f.write(f"**Evaluation Range:** 10.0s (First Live Keyframe) to 70.0s (Basement Slab Complete)  \n\n")
        f.write("| Milestone | Time | Phase | Dominant Class | Evaluated Progress | Points (+ / -) | Latency |\n")
        f.write("|:---:|:---:|:---|:---|:---:|:---:|:---:|\n")
        for r in results:
            pos_c = r['points_count']['positive']
            neg_c = r['points_count']['negative']
            f.write(f"| {r['milestone']:02d} | {r['timestamp_formatted']} | {r['phase']} | `{r['dominant_class']}` | **{r['clearance_percent']}%** | +{pos_c} / -{neg_c} | {r['inference_duration_seconds']}s |\n")
        f.write("\n\n## Visual Composites\n")
        for r in results:
            f.write(f"### Milestone {r['milestone']:02d} ({r['timestamp_formatted']}) - {r['phase']}\n")
            f.write(f"![Milestone {r['milestone']:02d} Composite]({r['composite_image']})\n\n")

    print("\n==================================================================")
    print("ALL 11 MILESTONES EVALUATED SUCCESSFULLY VIA RUNPOD GPU!")
    print(f"Results saved to: {OUTPUT_DIR}")
    print("==================================================================")


if __name__ == "__main__":
    main()
