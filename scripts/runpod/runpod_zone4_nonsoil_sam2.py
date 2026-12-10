"""
Phase 1 — Stage B: Zone 4 (huntington) M06-M11 Non-Soil SAM 2.1 GPU Batch + Shadow/Margin Post-Processing
---------------------------------------------------------------------------------------------------------
Runs `facebook/sam2.1-hiera-large` in ONE self-terminating Runpod GPU batch (~2 min, ~$0.02)
across the 6 M06..M11 CAM 05 clean plates using per-object Gemini spatial prompts from
`blender_soilworks/huntington/nonsoil_masks/nonsoil_prompts_bundle.json`.

Guaranteed `finally:` pod teardown + empty-account verification (`Remaining pods: []`).

Outputs under blender_soilworks/huntington/nonsoil_masks/:
  - {MXX}_nonsoil_raw.png               (tight SAM 2.1 per-instance union)
  - {MXX}_nonsoil_depth_mask.png        (dilated 9x9 safety margin for 3D depth exclusion)
  - {MXX}_nonsoil_tex_mask.png          (object + adjacent cast-shadow catch, dilated 5x5 for texture inpainting)
  - nonsoil_sam2_meta.json
  - zone4_nonsoil_masks_verify_grid.png (6-panel visual audit sheet)
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tarfile
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any, Dict

import cv2
import numpy as np
import requests
import runpod
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"
MASK_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington" / "nonsoil_masks"
BUNDLE_JSON = MASK_DIR / "nonsoil_prompts_bundle.json"
TARGET_CODES = ("M06", "M07", "M08", "M09", "M10", "M11")

REMOTE_HTTP_SERVER = r'''
import http.server, socketserver, subprocess, threading, json
from pathlib import Path

JOB_DIR = Path("/tmp/z4_nonsoil_sam2")
JOB_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = JOB_DIR / "run.log"
BUNDLE_OUT = JOB_DIR / "nonsoil_sam2_bundle.tar.gz"
STATE = {"started": False}

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/health":
            body = json.dumps({"ok": True, "started": STATE["started"], "done": BUNDLE_OUT.exists()}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/run.log":
            data = LOG_FILE.read_bytes() if LOG_FILE.exists() else b""
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/nonsoil_sam2_bundle.tar.gz":
            if not BUNDLE_OUT.exists():
                self.send_error(404, "Not ready")
                return
            data = BUNDLE_OUT.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/gzip")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_error(404)

    def do_PUT(self):
        if self.path != "/input.tar.gz":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        in_path = JOB_DIR / "input.tar.gz"
        remaining = length
        with in_path.open("wb") as f:
            while remaining > 0:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)

        if not STATE["started"]:
            STATE["started"] = True
            def run_job():
                cmd = (
                    "set -e; cd /tmp/z4_nonsoil_sam2; tar -xzf input.tar.gz; "
                    "echo '=== Step 1: Installing SAM 2.1 deps ==='; "
                    "pip install -q --no-cache-dir hydra-core iopath pillow opencv-python-headless huggingface_hub omegaconf; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/facebookresearch/sam2.git; "
                    "echo '=== Step 2: Running SAM 2.1 Hiera-Large per-object non-soil segmentation ==='; "
                    "python3 -u /tmp/z4_nonsoil_sam2/remote_z4_sam2_worker.py; "
                    "echo '=== Step 3: Packaging nonsoil_sam2_bundle.tar.gz ==='; "
                    "tar -czf /tmp/z4_nonsoil_sam2/nonsoil_sam2_bundle.tar.gz -C /tmp/z4_nonsoil_sam2 sam2_raw; "
                    "echo '=== ALL FINISHED ==='"
                )
                with LOG_FILE.open("wb") as lf:
                    p = subprocess.Popen(["bash", "-lc", cmd], stdout=lf, stderr=subprocess.STDOUT)
                    rc = p.wait()
                    lf.write(f"\n=== EXIT_CODE={rc} ===\n".encode())
            threading.Thread(target=run_job, daemon=True).start()

        body = b'{"uploaded": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

class ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

print("Zone 4 Non-Soil SAM2 HTTP worker listening on :8000", flush=True)
ThreadedServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

REMOTE_WORKER_SCRIPT = r'''
import json
from pathlib import Path
import cv2
import numpy as np
import torch
from sam2.sam2_image_predictor import SAM2ImagePredictor

JOB_DIR = Path("/tmp/z4_nonsoil_sam2")
bundle = json.loads((JOB_DIR / "nonsoil_prompts_bundle.json").read_text(encoding="utf-8"))
out_root = JOB_DIR / "sam2_raw"
out_root.mkdir(parents=True, exist_ok=True)

device = "cuda" if torch.cuda.is_available() else "cpu"
print(f"Loading facebook/sam2.1-hiera-large on {device}...", flush=True)
predictor = SAM2ImagePredictor.from_pretrained("facebook/sam2.1-hiera-large", device=device)

meta = {}
with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
    for code, vinfo in bundle["views"].items():
        img_bgr = cv2.imread(str(JOB_DIR / "clean_plates" / vinfo["filename"]))
        H, W = img_bgr.shape[:2]
        img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        predictor.set_image(img_rgb)

        union_mask = np.zeros((H, W), dtype=bool)
        obj_stats = []
        for idx, obj in enumerate(vinfo["objects"]):
            pos = obj.get("pos", [])
            neg = obj.get("neg", [])
            box = obj.get("box")
            pts = np.array(pos + neg, dtype=np.float32) if (pos or neg) else None
            lbls = np.array([1] * len(pos) + [0] * len(neg), dtype=np.int32) if (pos or neg) else None
            box_np = np.array(box, dtype=np.float32) if box is not None else None

            masks, scores, logits = predictor.predict(
                point_coords=pts,
                point_labels=lbls,
                box=box_np,
                multimask_output=True,
            )
            best_i = int(np.argmax(scores))
            masks2, scores2, _ = predictor.predict(
                point_coords=pts,
                point_labels=lbls,
                box=box_np,
                mask_input=logits[best_i : best_i + 1, :, :],
                multimask_output=False,
            )
            m = masks2[0] > 0.5
            # Guard against runaway background bleed: clip to padded bounding box if > 32% of frame
            if m.mean() > 0.32 and box is not None:
                bx0, by0, bx1, by1 = box
                pad = 20
                box_clip = np.zeros((H, W), dtype=bool)
                box_clip[max(0, by0 - pad) : min(H, by1 + pad), max(0, bx0 - pad) : min(W, bx1 + pad)] = True
                m = m & box_clip

            union_mask |= m
            obj_stats.append({
                "label": obj.get("label", f"obj_{idx}"),
                "score": round(float(scores2[0]), 4),
                "pixels": int(m.sum()),
            })

        cv2.imwrite(str(out_root / f"{code}_nonsoil_raw.png"), union_mask.astype(np.uint8) * 255)
        meta[code] = {
            "n_objects": len(obj_stats),
            "union_pixels": int(union_mask.sum()),
            "union_pct": round(float(union_mask.mean() * 100.0), 2),
            "objects": obj_stats,
        }
        print(f"  [SAM2.1] {code}: {len(obj_stats)} objs -> union={meta[code]['union_pixels']:,} px ({meta[code]['union_pct']}%)", flush=True)

(out_root / "nonsoil_sam2_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print("Zone 4 Non-Soil SAM 2.1 extraction complete!", flush=True)
'''


def load_runpod_key() -> str:
    load_dotenv(PROJECT_ROOT / ".env")
    k = os.getenv("RUNPOD_API_KEY", "").strip()
    if k:
        return k
    cfg = Path.home() / ".runpod" / "config.toml"
    if cfg.exists():
        data = tomllib.loads(cfg.read_text(encoding="utf-8"))
        k = str(data.get("apikey") or data.get("api_key") or "").strip()
        if k:
            return k
    raise RuntimeError("Missing RUNPOD_API_KEY in .env or ~/.runpod/config.toml")


def postprocess_and_verify(bundle: Dict[str, Any]) -> None:
    """Build depth safety masks, adjacent cast-shadow masks, texture masks, and 6-panel verify grid."""
    cw, ch = 640, 360
    hdr = 34
    rows_n, cols_n = 3, 2
    canvas = np.full((44 + rows_n * (ch + hdr), cw * cols_n + 8, 3), 20, dtype=np.uint8)
    cv2.putText(
        canvas,
        "Zone 4 M06-M11 SAM 2.1 Non-Soil Masks (Red=Object | Blue=Cast Shadow | Yellow=Depth Margin)",
        (14, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.56,
        (240, 244, 248),
        2,
        cv2.LINE_AA,
    )

    k_depth = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    k_tex = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    k_ring = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (29, 29))
    k_touch = np.ones((3, 3), dtype=np.uint8)

    for idx, code in enumerate(TARGET_CODES):
        ri, ci = divmod(idx, cols_n)
        y0 = 44 + ri * (ch + hdr)
        x0 = ci * (cw + 8)
        vinfo = bundle["views"][code]
        img = cv2.imread(str(CLEAN_DIR / vinfo["filename"]))
        H, W = img.shape[:2]

        raw_u8 = cv2.imread(str(MASK_DIR / f"{code}_nonsoil_raw.png"), cv2.IMREAD_GRAYSCALE)
        raw_bool = raw_u8 > 127

        # Adjacent cast-shadow catch strictly touching masked non-soil objects inside ground ROI
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        S_ch, V_ch = hsv[:, :, 1], hsv[:, :, 2]
        ground_roi = np.zeros((H, W), dtype=bool)
        ground_roi[int(H * 0.15) :, :] = True

        ring = (cv2.dilate(raw_u8, k_ring) > 127) & (~raw_bool) & ground_roi
        v_clean = np.where(raw_bool, 165, V_ch).astype(np.uint8)
        v_local = cv2.medianBlur(v_clean, 51).astype(np.int16)
        shadow_cand = ring & ((v_local - V_ch.astype(np.int16)) > 34) & (S_ch < 85) & (V_ch < 135)

        touch_zone = cv2.dilate(raw_u8, k_touch) > 127
        n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(
            shadow_cand.astype(np.uint8) * 255, connectivity=8
        )
        shadow_bool = np.zeros((H, W), dtype=bool)
        for lbl_i in range(1, n_lbl):
            if stats[lbl_i, cv2.CC_STAT_AREA] < 25:
                continue
            comp = labels == lbl_i
            if np.any(comp & touch_zone):
                shadow_bool |= comp

        depth_u8 = cv2.dilate(raw_u8, k_depth)
        tex_u8 = cv2.dilate(((raw_bool | shadow_bool).astype(np.uint8) * 255), k_tex)

        cv2.imwrite(str(MASK_DIR / f"{code}_nonsoil_depth_mask.png"), depth_u8)
        cv2.imwrite(str(MASK_DIR / f"{code}_nonsoil_tex_mask.png"), tex_u8)

        # Build visual audit overlay
        ov = img.copy()
        ov[raw_bool] = (ov[raw_bool].astype(np.float32) * 0.45 + np.array([30, 30, 240], dtype=np.float32) * 0.55).astype(np.uint8)
        ov[shadow_bool] = (ov[shadow_bool].astype(np.float32) * 0.45 + np.array([240, 120, 30], dtype=np.float32) * 0.55).astype(np.uint8)
        cnts, _ = cv2.findContours(depth_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(ov, cnts, -1, (0, 235, 255), 2, cv2.LINE_AA)

        cv2.rectangle(canvas, (x0, y0), (x0 + cw, y0 + hdr), (34, 38, 46), -1)
        cv2.putText(
            canvas,
            f"{code} | obj={100*raw_bool.mean():.1f}% | shadow={100*shadow_bool.mean():.1f}% | depth={100*(depth_u8>127).mean():.1f}%",
            (x0 + 10, y0 + 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.47,
            (180, 225, 255),
            1,
            cv2.LINE_AA,
        )
        canvas[y0 + hdr : y0 + hdr + ch, x0 : x0 + cw] = cv2.resize(
            ov, (cw, ch), interpolation=cv2.INTER_AREA
        )

    out_grid = MASK_DIR / "zone4_nonsoil_masks_verify_grid.png"
    cv2.imwrite(str(out_grid), canvas)
    print(f"[Post-Process] Saved depth/tex masks and {out_grid}")


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", nargs="*", default=list(TARGET_CODES), help="Subset of milestone codes to segment on Runpod")
    args = ap.parse_args()

    if not BUNDLE_JSON.exists():
        raise SystemExit(f"Missing {BUNDLE_JSON} — run scripts/huntington/zone4_nonsoil_prompts.py first!")
    full_bundle = json.loads(BUNDLE_JSON.read_text(encoding="utf-8"))
    run_bundle = {"views": {c: full_bundle["views"][c] for c in args.codes if c in full_bundle["views"]}}
    runpod.api_key = load_runpod_key()

    srv_b64 = base64.b64encode(REMOTE_HTTP_SERVER.encode("utf-8")).decode("utf-8")
    docker_args = f"bash -c 'echo {srv_b64} | base64 -d > /tmp/srv.py && python3 -u /tmp/srv.py'"

    gpu_candidates = [
        ("NVIDIA RTX A5000", "ALL", 0.27),
        ("NVIDIA RTX 2000 Ada Generation", "ALL", 0.28),
        ("NVIDIA RTX A4500", "ALL", 0.25),
        ("NVIDIA L4", "ALL", 0.39),
        ("NVIDIA GeForce RTX 3090", "ALL", 0.44),
        ("NVIDIA A40", "ALL", 0.40),
        ("NVIDIA RTX A6000", "ALL", 0.49),
        ("NVIDIA L40S", "ALL", 0.79),
        ("NVIDIA GeForce RTX 4090", "ALL", 0.69),
    ]

    pod_id = None
    hourly_rate = 0.59
    t_start = time.time()

    try:
        for gpu_id, cloud_type, est_rate in gpu_candidates:
            print(f"[Runpod] Provisioning {gpu_id} ({cloud_type}, ~${est_rate:.2f}/hr)...", flush=True)
            try:
                pod = runpod.create_pod(
                    name="zone4-nonsoil-sam2",
                    image_name="runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04",
                    gpu_type_id=gpu_id,
                    cloud_type=cloud_type,
                    container_disk_in_gb=30,
                    volume_in_gb=0,
                    ports="8000/http",
                    start_ssh=False,
                    docker_args=docker_args,
                )
                pod_id = pod.get("id")
                hourly_rate = float(pod.get("cost") or pod.get("costPerHr") or est_rate)
                print(f"[Runpod] Created Pod {pod_id} | GPU={gpu_id} | Rate=${hourly_rate:.2f}/hr", flush=True)
                break
            except Exception as exc:
                print(f"[Runpod] {gpu_id} placement failed: {exc}", flush=True)

        if not pod_id:
            raise RuntimeError("Failed to provision any Runpod GPU pod.")

        proxy_url = f"https://{pod_id}-8000.proxy.runpod.net"
        print(f"[Runpod] Waiting for HTTP worker at {proxy_url}/health ...", flush=True)
        ready = False
        for _ in range(90):
            try:
                r = requests.get(f"{proxy_url}/health", timeout=5)
                if r.status_code == 200 and r.json().get("ok"):
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(3)
        if not ready:
            raise RuntimeError(f"Pod {pod_id} HTTP worker failed to become healthy within 270s.")
        print(f"[Runpod] Worker ready in {time.time() - t_start:.1f}s!", flush=True)

        with tempfile.TemporaryDirectory() as td:
            tar_path = Path(td) / "input.tar.gz"
            worker_py = Path(td) / "remote_z4_sam2_worker.py"
            worker_py.write_text(REMOTE_WORKER_SCRIPT, encoding="utf-8")
            run_bundle_json = Path(td) / "nonsoil_prompts_bundle.json"
            run_bundle_json.write_text(json.dumps(run_bundle, indent=2), encoding="utf-8")
            with tarfile.open(tar_path, "w:gz") as tf:
                tf.add(run_bundle_json, arcname="nonsoil_prompts_bundle.json")
                tf.add(worker_py, arcname="remote_z4_sam2_worker.py")
                for vinfo in run_bundle["views"].values():
                    p = CLEAN_DIR / vinfo["filename"]
                    tf.add(p, arcname=f"clean_plates/{vinfo['filename']}")
            size_mb = tar_path.stat().st_size / (1024 * 1024)
            print(f"[Runpod] Uploading input.tar.gz ({size_mb:.2f} MB)...", flush=True)
            with tar_path.open("rb") as f:
                r = requests.put(f"{proxy_url}/input.tar.gz", data=f, timeout=180)
                r.raise_for_status()

        last_len = 0
        done = False
        for _ in range(180):
            time.sleep(4)
            try:
                lr = requests.get(f"{proxy_url}/run.log", timeout=10)
                if lr.status_code == 200 and len(lr.text) > last_len:
                    print(lr.text[last_len:], end="", flush=True)
                    last_len = len(lr.text)
                hr = requests.get(f"{proxy_url}/health", timeout=10)
                if hr.status_code == 200 and hr.json().get("done"):
                    done = True
                    break
                if "=== EXIT_CODE=" in lr.text and "=== EXIT_CODE=0 ===" not in lr.text:
                    raise RuntimeError("Remote SAM 2.1 worker exited with non-zero status.")
            except RuntimeError:
                raise
            except Exception:
                pass
        if not done:
            raise RuntimeError("Timed out waiting for nonsoil_sam2_bundle.tar.gz")

        print("\n[Runpod] Downloading nonsoil_sam2_bundle.tar.gz...", flush=True)
        out_tar = MASK_DIR / "nonsoil_sam2_bundle.tar.gz"
        with requests.get(f"{proxy_url}/nonsoil_sam2_bundle.tar.gz", stream=True, timeout=180) as r:
            r.raise_for_status()
            with out_tar.open("wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)

        with tarfile.open(out_tar, "r:gz") as tf:
            for member in tf.getmembers():
                if member.isfile():
                    dest = MASK_DIR / Path(member.name).name
                    with tf.extractfile(member) as src, dest.open("wb") as dst:
                        dst.write(src.read())
        out_tar.unlink(missing_ok=True)
        print(f"[Runpod] Extracted raw SAM 2.1 masks to {MASK_DIR}", flush=True)

    finally:
        if pod_id:
            print(f"[Runpod] Terminating Pod {pod_id}...", flush=True)
            try:
                runpod.terminate_pod(pod_id)
            except Exception as e:
                print(f"[Runpod] terminate_pod warning: {e}", flush=True)
            elapsed_min = (time.time() - t_start) / 60.0
            est_cost = (elapsed_min / 60.0) * hourly_rate
            rem = [p.get("id") for p in (runpod.get_pods() or [])]
            print(f"[Runpod] Runtime: {elapsed_min:.2f} min | Est. Cost: ${est_cost:.4f} | Remaining pods: {rem}", flush=True)

    postprocess_and_verify(full_bundle)


if __name__ == "__main__":
    main()
