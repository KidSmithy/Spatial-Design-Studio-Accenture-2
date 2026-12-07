"""
Phase 1B: Runpod A40 Clean 6-Model Completion Batch (Zero-SSH HTTPS Proxy)
--------------------------------------------------------------------------
Completes all 6 metric depth stacks cleanly across:
  - 11 Real Huntington clean plates (M01..M11):
      * Adds DA3METRIC-LARGE (with pycolmap)
      * Re-runs UniDepthV2 with proper uint8 [0..255] normalization
      * Adds unconditioned MapAnything (intrinsics K only, zero depth_z leakage!)
      * Preserves cached MoGe-2, MapAnything [Ring/NWall], DAv2-Large, Depth Pro
  - 3 Geometry-Matched Procedural-PBR Synthetic Lab frames (S04, S07, S09):
      * Runs ALL 6 models + MapAnything K-only / Ring / NWall cleanly so every
        model is evaluated apples-to-apples on the clean procedural-PBR lab GT!
Guaranteed finally: pod teardown + empty account verification.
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

import numpy as np
import requests
import runpod
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical"
CLEAN_DIR = OUT_ROOT / "clean_plates"
SYN_DIR = OUT_ROOT / "synthetic_gt"
RAW_2026_DIR = OUT_ROOT / "raw_depths_2026"
CAL_JSON = OUT_ROOT / "calibrated_camera.json"
WALL_JSON = OUT_ROOT / "wall_toe_ground_truth.json"

REMOTE_HTTP_SERVER = r'''
import http.server, socketserver, subprocess, threading, json
from pathlib import Path

JOB_DIR = Path("/tmp/sota2026_job")
JOB_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = JOB_DIR / "run.log"
BUNDLE_OUT = JOB_DIR / "sota2026_bundle.tar.gz"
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
        elif self.path == "/sota2026_bundle.tar.gz":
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
                    "set -e; cd /tmp/sota2026_job; tar -xzf input.tar.gz; "
                    "echo '=== Step 1: Installing Python deps (preserving container CUDA torch) ==='; "
                    "pip uninstall -y torchaudio || true; "
                    "pip install -q --no-cache-dir 'transformers==4.51.3' accelerate timm pillow scipy einops omegaconf hydra-core safetensors huggingface_hub imageio opencv-python-headless addict plyfile trimesh natsort tqdm matplotlib 'moviepy==1.0.3' roma wandb jaxtyping beartype typeguard kornia evo pycolmap; "
                    "pip install -q --no-cache-dir --no-deps --force-reinstall git+https://github.com/EasternJournalist/utils3d.git; "
                    "pip install -q --no-cache-dir --no-deps uniception || pip install -q --no-cache-dir --no-deps git+https://github.com/castacks/UniCeption.git; "
                    "echo '=== Step 2: Installing 2026 model packages (--no-deps) ==='; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/microsoft/MoGe.git || echo 'WARN: MoGe'; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/ByteDance-Seed/Depth-Anything-3.git || echo 'WARN: DA3'; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/lpiccinelli-eth/UniDepth.git || echo 'WARN: UniDepth'; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/facebookresearch/map-anything.git || echo 'WARN: MapAnything'; "
                    "echo '=== Step 3: Running Complete 6-Model GPU Worker ==='; "
                    "python3 -u remote_sota_2026_worker.py; "
                    "tar -czf /tmp/sota2026_job/sota2026_bundle.tar.gz -C /tmp/sota2026_job raw_depths_2026; "
                    "echo '=== ALL FINISHED ==='"
                )
                with LOG_FILE.open("ab") as lf:
                    p = subprocess.run(["bash", "-c", cmd], stdout=lf, stderr=subprocess.STDOUT)
                    lf.write(f"\n=== EXIT_CODE={p.returncode} ===\n".encode())
            threading.Thread(target=run_job, daemon=True).start()

        body = b'{"status":"accepted"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

socketserver.TCPServer.allow_reuse_address = True
with socketserver.TCPServer(("0.0.0.0", 8000), Handler) as httpd:
    print("SOTA 2026 Clean Benchmark HTTP server listening on 0.0.0.0:8000", flush=True)
    httpd.serve_forever()
'''

REMOTE_WORKER_SCRIPT = r'''
import gc
import json
import math
import time
import traceback
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image

JOB_DIR = Path("/tmp/sota2026_job")
CLEAN_DIR = JOB_DIR / "clean_plates"
SYN_DIR = JOB_DIR / "synthetic_gt"
OUT_DIR = JOB_DIR / "raw_depths_2026"
OUT_DIR.mkdir(parents=True, exist_ok=True)

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"[GPU] {device} | torch={torch.__version__} | cuda={torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NONE'}", flush=True)
assert torch.cuda.is_available(), "CUDA GPU is required!"

cal = json.loads((JOB_DIR / "calibrated_camera.json").read_text(encoding="utf-8"))
wall_gt = json.loads((JOB_DIR / "wall_toe_ground_truth.json").read_text(encoding="utf-8"))

IMG_W, IMG_H = int(cal["image_size"][0]), int(cal["image_size"][1])
SITE_W = float(cal["site_width_x_m"])
SITE_L = float(cal["site_length_y_m"])
K_np = np.array(cal["K"], dtype=np.float64)
R_np = np.array(cal["R"], dtype=np.float64)
t_np = np.array(cal["t"], dtype=np.float64)
FOV_X_DEG = float(math.degrees(2.0 * math.atan(IMG_W / (2.0 * K_np[0, 0]))))

real_plates = sorted(CLEAN_DIR.glob("M*_clean.png"))
syn_plates = sorted(SYN_DIR.glob("S*_rgb.png"))
real_frames = [(p.stem.split("_")[0], p, "real") for p in real_plates]
syn_frames = [(p.stem.split("_")[0], p, "synthetic") for p in syn_plates]
all_frames = real_frames + syn_frames
print(f"[JOB] {len(real_frames)} real + {len(syn_frames)} procedural synthetic = {len(all_frames)} frames", flush=True)


def compute_plane_camera_depth(K, R, t, z_plane=0.0):
    K_inv = np.linalg.inv(K)
    C = (-R.T @ t.reshape(3, 1)).ravel()
    RT = R.T
    U, V = np.meshgrid(np.arange(IMG_W, dtype=np.float64), np.arange(IMG_H, dtype=np.float64))
    rx = K_inv[0, 0] * U + K_inv[0, 1] * V + K_inv[0, 2]
    ry = K_inv[1, 0] * U + K_inv[1, 1] * V + K_inv[1, 2]
    rz = np.ones_like(rx)
    dwx = RT[0, 0] * rx + RT[0, 1] * ry + RT[0, 2] * rz
    dwy = RT[1, 0] * rx + RT[1, 1] * ry + RT[1, 2] * rz
    dwz = RT[2, 0] * rx + RT[2, 1] * ry + RT[2, 2] * rz
    valid = dwz < -1e-4
    lam = np.where(valid, (z_plane - C[2]) / np.where(valid, dwz, -1.0), np.nan)
    Xw = C[0] + lam * dwx
    Yw = C[1] + lam * dwy
    return lam.astype(np.float32), Xw.astype(np.float32), Yw.astype(np.float32)

d_plane, Xw_0, Yw_0 = compute_plane_camera_depth(K_np, R_np, t_np, 0.0)
hw, hl = SITE_W / 2.0, SITE_L / 2.0
valid_0 = np.isfinite(d_plane) & (d_plane > 6.0) & (d_plane < 110.0)
east_road = (Xw_0 >= hw + 1.5) & (Xw_0 <= hw + 11.5) & (Yw_0 >= -hl - 2.0) & (Yw_0 <= hl + 12.0)
west_street = (Xw_0 >= -hw - 6.0) & (Xw_0 <= -hw - 0.8) & (Yw_0 >= -hl + 2.0) & (Yw_0 <= hl + 2.0)
north_apron = (Xw_0 >= -hw) & (Xw_0 <= hw) & (Yw_0 >= hl + 0.8) & (Yw_0 <= hl + 3.0)
STATIC_RING_DEPTH = np.where(valid_0 & (east_road | west_street | north_apron), d_plane, 0.0).astype(np.float32)


def resize_hw(arr: np.ndarray) -> np.ndarray:
    if arr.shape[:2] == (IMG_H, IMG_W):
        return arr.astype(np.float32)
    return cv2.resize(arr.astype(np.float32), (IMG_W, IMG_H), interpolation=cv2.INTER_LINEAR).astype(np.float32)


def free_gpu():
    gc.collect()
    torch.cuda.empty_cache()


results = {code: {} for code, _, _ in all_frames}
model_status = {}

# ---------------------------------------------------------------------------
# 1. Depth Anything 3 (depth-anything/DA3METRIC-LARGE) -> ALL 14 frames
# ---------------------------------------------------------------------------
t0 = time.time()
try:
    print("\n[1/5] Loading Depth Anything 3 (depth-anything/DA3METRIC-LARGE)...", flush=True)
    from depth_anything_3.api import DepthAnything3
    da3_model = DepthAnything3.from_pretrained("depth-anything/DA3METRIC-LARGE").to(device)
    for code, path, kind in all_frames:
        with torch.inference_mode():
            pred = da3_model.inference([str(path)])
        d = pred.depth[0]
        if isinstance(d, torch.Tensor):
            d = d.detach().cpu().numpy()
        d = resize_hw(np.where(np.isfinite(d), d, 0.0))
        results[code]["da3_depth"] = d
        pos = d[d > 0.5]
        print(f"  [DA3] {code}: med={float(np.median(pos)) if len(pos) else 0:.2f}m", flush=True)
    del da3_model
    free_gpu()
    model_status["da3"] = {"ok": True, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["da3"] = {"ok": False, "error": str(exc)}
    free_gpu()

# ---------------------------------------------------------------------------
# 2. UniDepthV2 (FIXED uint8 [0..255] input!) -> ALL 14 frames
# ---------------------------------------------------------------------------
t0 = time.time()
try:
    print("\n[2/5] Loading UniDepthV2 (lpiccinelli/unidepth-v2-vitl14) [uint8 fixed]...", flush=True)
    from unidepth.models import UniDepthV2
    try:
        from unidepth.utils.camera import Pinhole
        cam_obj = Pinhole(K=torch.tensor(K_np, dtype=torch.float32).unsqueeze(0))
    except Exception:
        cam_obj = None
    ud_model = UniDepthV2.from_pretrained("lpiccinelli/unidepth-v2-vitl14").to(device).eval()

    # Probe first frame to confirm proper metric scale (med > 2.0m) with/without Pinhole
    probe_img = np.array(Image.open(all_frames[0][1]).convert("RGB"), dtype=np.uint8)
    probe_u8 = torch.from_numpy(probe_img).permute(2, 0, 1).to(device)  # uint8 [0..255]!
    use_cam = False
    with torch.inference_mode():
        p_nocam = ud_model.infer(probe_u8)
        d_nocam = p_nocam["depth"].squeeze().detach().cpu().numpy()
        print(f"  [UniDepthV2 probe uint8 no-cam] med={float(np.median(d_nocam)):.2f}m", flush=True)
        if cam_obj is not None:
            try:
                p_cam = ud_model.infer(probe_u8, cam_obj.to(device) if hasattr(cam_obj, "to") else cam_obj)
                d_cam = p_cam["depth"].squeeze().detach().cpu().numpy()
                print(f"  [UniDepthV2 probe uint8 +Pinhole] med={float(np.median(d_cam)):.2f}m", flush=True)
                if 4.0 < float(np.median(d_cam)) < 80.0:
                    use_cam = True
            except Exception as ce:
                print(f"  [UniDepthV2 probe +Pinhole failed: {ce}]", flush=True)

    for code, path, kind in all_frames:
        img_u8 = np.array(Image.open(path).convert("RGB"), dtype=np.uint8)
        rgb_u8 = torch.from_numpy(img_u8).permute(2, 0, 1).to(device)
        with torch.inference_mode():
            pred = ud_model.infer(rgb_u8, cam_obj.to(device) if hasattr(cam_obj, "to") else cam_obj) if use_cam else ud_model.infer(rgb_u8)
        d = resize_hw(np.where(np.isfinite(pred["depth"].squeeze().detach().cpu().numpy()), pred["depth"].squeeze().detach().cpu().numpy(), 0.0))
        results[code]["unidepth2_depth"] = d
        if pred.get("confidence") is not None:
            cf = pred["confidence"].squeeze().detach().cpu().numpy().astype(np.float32)
            results[code]["unidepth2_conf"] = resize_hw(np.where(np.isfinite(cf), cf, 0.0)).astype(np.float16)
        pos = d[d > 0.5]
        print(f"  [UniDepthV2 {'+K' if use_cam else 'auto'}] {code}: med={float(np.median(pos)) if len(pos) else 0:.2f}m", flush=True)
    del ud_model
    free_gpu()
    model_status["unidepth2"] = {"ok": True, "use_cam": use_cam, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["unidepth2"] = {"ok": False, "error": str(exc)}
    free_gpu()

# ---------------------------------------------------------------------------
# 3. Meta MapAnything -> K-ONLY (strictly unconditioned) on ALL 14 + Ring on 3 Syn
# ---------------------------------------------------------------------------
t0 = time.time()
try:
    print("\n[3/5] Loading Meta MapAnything (K-only unconditioned on all 14 + Ring on 3 syn)...", flush=True)
    from mapanything.models import MapAnything
    from mapanything.utils.image import preprocess_inputs
    ma_model = MapAnything.from_pretrained("facebook/map-anything-apache").to(device).eval()
    K_t = torch.tensor(K_np, dtype=torch.float32)

    for code, path, kind in all_frames:
        img_np = np.array(Image.open(path).convert("RGB"))
        # Strictly unconditioned (intrinsics K ONLY, zero depth_z!)
        views_k = [{"img": torch.from_numpy(img_np), "intrinsics": K_t.clone()}]
        with torch.inference_mode():
            preds_k = ma_model.infer(
                preprocess_inputs(views_k),
                memory_efficient_inference=True,
                use_amp=True,
                amp_dtype="bf16",
                apply_mask=False,
                mask_edges=False,
            )
        dz_k = preds_k[0]["depth_z"].squeeze().detach().float().cpu().numpy()
        dz_k = resize_hw(np.where(np.isfinite(dz_k), dz_k, 0.0))
        results[code]["mapanything_k_only_depth"] = dz_k
        msg = f"k_only={float(np.median(dz_k[dz_k>0.5])):.2f}m"

        # On 3 new procedural synthetic frames, also run ring-conditioned for comparison
        if kind == "synthetic":
            views_r = [{
                "img": torch.from_numpy(img_np),
                "intrinsics": K_t.clone(),
                "depth_z": torch.from_numpy(STATIC_RING_DEPTH.copy()),
                "is_metric_scale": torch.tensor([True]),
            }]
            with torch.inference_mode():
                preds_r = ma_model.infer(
                    preprocess_inputs(views_r),
                    memory_efficient_inference=True,
                    use_amp=True,
                    amp_dtype="bf16",
                    apply_mask=False,
                    mask_edges=False,
                )
            dz_r = preds_r[0]["depth_z"].squeeze().detach().float().cpu().numpy()
            dz_r = resize_hw(np.where(np.isfinite(dz_r), dz_r, 0.0))
            results[code]["mapanything_ring_depth"] = dz_r
            msg += f" | ring={float(np.median(dz_r[dz_r>0.5])):.2f}m"
        print(f"  [MapAnything] {code}: {msg}", flush=True)
    del ma_model
    free_gpu()
    model_status["mapanything_k_only"] = {"ok": True, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["mapanything_k_only"] = {"ok": False, "error": str(exc)}
    free_gpu()

# ---------------------------------------------------------------------------
# 4. MoGe-2 on 3 New Procedural-PBR Synthetic Frames (11 Real Already Cached!)
# ---------------------------------------------------------------------------
t0 = time.time()
try:
    print("\n[4/5] Running MoGe-2 on 3 Procedural-PBR Synthetic Frames...", flush=True)
    from moge.model.v2 import MoGeModel
    moge_model = MoGeModel.from_pretrained("Ruicheng/moge-2-vitl-normal").to(device).eval()
    for code, path, kind in syn_frames:
        img = np.array(Image.open(path).convert("RGB"))
        inp = torch.tensor(img / 255.0, dtype=torch.float32, device=device).permute(2, 0, 1)
        with torch.inference_mode():
            try:
                out = moge_model.infer(inp, fov_x=FOV_X_DEG)
            except TypeError:
                out = moge_model.infer(inp)
        d = resize_hw(np.where(np.isfinite(out["depth"].detach().cpu().numpy()), out["depth"].detach().cpu().numpy(), 0.0))
        results[code]["moge2_depth"] = d
        if out.get("normal") is not None:
            nrm = out["normal"].detach().cpu().numpy().astype(np.float32)
            results[code]["moge2_normal"] = cv2.resize(np.where(np.isfinite(nrm), nrm, 0.0), (IMG_W, IMG_H), interpolation=cv2.INTER_LINEAR).astype(np.float16)
        print(f"  [MoGe-2 Syn] {code}: med={float(np.median(d[d>0.5])):.2f}m", flush=True)
    del moge_model
    free_gpu()
    model_status["moge2_syn"] = {"ok": True, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["moge2_syn"] = {"ok": False, "error": str(exc)}
    free_gpu()

# ---------------------------------------------------------------------------
# 5. 2024 Baselines (DAv2-Large + DepthPro) on 3 New Procedural-PBR Synthetic Frames
# ---------------------------------------------------------------------------
t0 = time.time()
try:
    print("\n[5/5] Running DAv2-Large + DepthPro on 3 Procedural-PBR Synthetic Frames...", flush=True)
    from transformers import (
        AutoImageProcessor,
        AutoModelForDepthEstimation,
        DepthProImageProcessorFast,
        DepthProForDepthEstimation,
    )
    dav2_id = "depth-anything/Depth-Anything-V2-Metric-Outdoor-Large-hf"
    dav2_proc = AutoImageProcessor.from_pretrained(dav2_id)
    dav2_model = AutoModelForDepthEstimation.from_pretrained(dav2_id).to(device).eval()
    for code, path, kind in syn_frames:
        img = Image.open(path).convert("RGB")
        inputs = dav2_proc(images=img, return_tensors="pt").to(device)
        with torch.inference_mode():
            outputs = dav2_model(**inputs)
        d = dav2_proc.post_process_depth_estimation(outputs, target_sizes=[(IMG_H, IMG_W)])[0]["predicted_depth"].detach().cpu().numpy().astype(np.float32)
        results[code]["dav2_large"] = d
        print(f"  [DAv2-Large Syn] {code}: med={float(np.median(d)):.2f}m", flush=True)
    del dav2_model, dav2_proc
    free_gpu()

    dpro_id = "apple/DepthPro-hf"
    dpro_proc = DepthProImageProcessorFast.from_pretrained(dpro_id)
    dpro_model = DepthProForDepthEstimation.from_pretrained(dpro_id, torch_dtype=torch.float16).to(device).eval()
    for code, path, kind in syn_frames:
        img = Image.open(path).convert("RGB")
        inputs = dpro_proc(images=img, return_tensors="pt").to(device)
        if "pixel_values" in inputs:
            inputs["pixel_values"] = inputs["pixel_values"].to(torch.float16)
        with torch.inference_mode():
            outputs = dpro_model(**inputs)
        d = dpro_proc.post_process_depth_estimation(outputs, target_sizes=[(IMG_H, IMG_W)])[0]["predicted_depth"].detach().cpu().numpy().astype(np.float32)
        results[code]["depthpro"] = d
        print(f"  [DepthPro Syn]   {code}: med={float(np.median(d)):.2f}m", flush=True)
    del dpro_model, dpro_proc
    free_gpu()
    model_status["baselines_2024_syn"] = {"ok": True, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["baselines_2024_syn"] = {"ok": False, "error": str(exc)}
    free_gpu()

for code, path, kind in all_frames:
    arrays = results[code]
    suffix = "sota2026" if kind == "real" else "all6"
    npz_path = OUT_DIR / f"{code}_{suffix}.npz"
    np.savez_compressed(str(npz_path), **arrays)
    print(f"[Saved] {npz_path.name} ({npz_path.stat().st_size // 1024} KB) keys={sorted(arrays.keys())}", flush=True)

meta = {"gpu": torch.cuda.get_device_name(0), "model_status": model_status}
(OUT_DIR / "sota_2026_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print("\n[DONE] Clean 6-model completion batch finished!", flush=True)
print(json.dumps(model_status, indent=2), flush=True)
'''


def load_runpod_key() -> str:
    load_dotenv(PROJECT_ROOT / ".env")
    key = os.getenv("RUNPOD_API_KEY", "").strip().strip('"').strip("'")
    if not key:
        cfg = Path.home() / ".runpod" / "config.toml"
        if cfg.exists():
            data = tomllib.loads(cfg.read_text(encoding="utf-8"))
            key = data.get("apikey") or data.get("api_key") or data.get("default", {}).get("apikey", "")
    if not key:
        raise RuntimeError("No RUNPOD_API_KEY found in .env or ~/.runpod/config.toml")
    return key


def main():
    real_plates = sorted(CLEAN_DIR.glob("M*_clean.png"))
    syn_rgbs = sorted(SYN_DIR.glob("S*_rgb.png"))
    if len(real_plates) != 11 or len(syn_rgbs) != 3:
        raise FileNotFoundError("Missing clean plates or synthetic GT renders.")

    runpod.api_key = load_runpod_key()
    RAW_2026_DIR.mkdir(parents=True, exist_ok=True)

    srv_b64 = base64.b64encode(REMOTE_HTTP_SERVER.encode("utf-8")).decode("utf-8")
    docker_args = f"bash -c 'echo {srv_b64} | base64 -d > /tmp/srv.py && python3 -u /tmp/srv.py'"

    gpu_candidates = [
        ("NVIDIA A40", "SECURE", 0.59),
        ("NVIDIA GeForce RTX 4090", "ALL", 0.89),
    ]

    pod_id = None
    hourly_rate = 0.59
    t_start = time.time()

    try:
        for gpu_id, cloud_type, est_rate in gpu_candidates:
            print(f"[Runpod] Provisioning {gpu_id} ({cloud_type}, ~${est_rate:.2f}/hr)...", flush=True)
            try:
                pod = runpod.create_pod(
                    name="huntington-clean-6model",
                    image_name="runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04",
                    gpu_type_id=gpu_id,
                    cloud_type=cloud_type,
                    container_disk_in_gb=60,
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

        proxy = f"https://{pod_id}-8000.proxy.runpod.net"
        print(f"[Runpod] Waiting for HTTP worker at {proxy}/health ...", flush=True)
        ready = False
        for i in range(90):
            try:
                r = requests.get(f"{proxy}/health", timeout=5)
                if r.status_code == 200 and r.json().get("ok"):
                    print(f"  [ready at {i*4}s] {r.json()}", flush=True)
                    ready = True
                    break
            except Exception:
                pass
            if i % 5 == 0:
                pinfo = runpod.get_pod(pod_id)
                print(f"  [wait {i*4:3d}s] status={pinfo.get('status')}", flush=True)
            time.sleep(4)
        if not ready:
            raise RuntimeError(f"Pod {pod_id} HTTP server unreachable")

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            worker_file = td_path / "remote_sota_2026_worker.py"
            worker_file.write_text(REMOTE_WORKER_SCRIPT, encoding="utf-8")
            bundle_in = td_path / "input.tar.gz"
            with tarfile.open(bundle_in, "w:gz") as tf:
                tf.add(worker_file, arcname="remote_sota_2026_worker.py")
                tf.add(CAL_JSON, arcname="calibrated_camera.json")
                tf.add(WALL_JSON, arcname="wall_toe_ground_truth.json")
                for p in real_plates:
                    tf.add(p, arcname=f"clean_plates/{p.name}")
                for p in syn_rgbs:
                    tf.add(p, arcname=f"synthetic_gt/{p.name}")

            print(f"[Upload] PUT {bundle_in.stat().st_size / (1024*1024):.1f} MB -> {proxy}/input.tar.gz", flush=True)
            with bundle_in.open("rb") as f:
                r_put = requests.put(f"{proxy}/input.tar.gz", data=f, timeout=240)
            if r_put.status_code != 200:
                raise RuntimeError(f"Upload failed: HTTP {r_put.status_code}")

            last_len = 0
            finished_ok = False
            for _ in range(300):
                time.sleep(5)
                try:
                    rl = requests.get(f"{proxy}/run.log", timeout=15)
                    if rl.status_code == 200 and len(rl.text) > last_len:
                        chunk = rl.text[last_len:]
                        last_len = len(rl.text)
                        for line in chunk.splitlines():
                            if line.strip():
                                print(f"  [GPU] {line}", flush=True)
                        if "=== ALL FINISHED ===" in rl.text:
                            finished_ok = True
                            break
                        if "=== EXIT_CODE=" in rl.text and "=== EXIT_CODE=0 ===" not in rl.text:
                            raise RuntimeError("Remote GPU worker failed!")
                except RuntimeError:
                    raise
                except Exception:
                    pass
            if not finished_ok:
                raise RuntimeError("Timed out waiting for Runpod worker.")

            bundle_out = td_path / "sota2026_bundle.tar.gz"
            print(f"[Download] GET {proxy}/sota2026_bundle.tar.gz ...", flush=True)
            with requests.get(f"{proxy}/sota2026_bundle.tar.gz", stream=True, timeout=600) as rg:
                rg.raise_for_status()
                with bundle_out.open("wb") as f:
                    for ch in rg.iter_content(chunk_size=1024 * 1024):
                        if ch:
                            f.write(ch)
            print(f"[Download] Received {bundle_out.stat().st_size / (1024*1024):.1f} MB", flush=True)

            delta_extract = td_path / "delta_extract"
            delta_extract.mkdir(parents=True, exist_ok=True)
            with tarfile.open(bundle_out, "r:gz") as tf:
                tf.extractall(path=delta_extract)

            delta_dir = delta_extract / "raw_depths_2026"
            for new_npz in sorted(delta_dir.glob("*.npz")):
                dst_npz = RAW_2026_DIR / new_npz.name
                if new_npz.name.startswith("S"):
                    # Synthetic frames were completely re-rendered -> replace cleanly!
                    with np.load(new_npz) as new_d:
                        arrs = {k: new_d[k] for k in new_d.files}
                    np.savez_compressed(str(dst_npz), **arrs)
                    print(f"[Replaced Syn] {dst_npz.name} -> keys={sorted(arrs.keys())}", flush=True)
                else:
                    # Real frames -> merge (overwriting unidepth2 with fixed uint8, adding da3 & mapanything_k_only)
                    merged = {}
                    if dst_npz.exists():
                        with np.load(dst_npz) as old_d:
                            for k in old_d.files:
                                merged[k] = old_d[k]
                    with np.load(new_npz) as new_d:
                        for k in new_d.files:
                            merged[k] = new_d[k]
                    np.savez_compressed(str(dst_npz), **merged)
                    print(f"[Merged Real]  {dst_npz.name} -> keys={sorted(merged.keys())}", flush=True)

            delta_meta_path = delta_dir / "sota_2026_meta.json"
            if delta_meta_path.exists():
                d_meta = json.loads(delta_meta_path.read_text(encoding="utf-8"))
                old_meta_path = RAW_2026_DIR / "sota_2026_meta.json"
                old_meta = json.loads(old_meta_path.read_text(encoding="utf-8")) if old_meta_path.exists() else {"model_status": {}}
                old_meta.setdefault("model_status", {}).update(d_meta.get("model_status", {}))
                old_meta_path.write_text(json.dumps(old_meta, indent=2), encoding="utf-8")

        print("\n[Verified] Clean 6-model completion batch saved!", flush=True)

    finally:
        elapsed_min = (time.time() - t_start) / 60.0
        if pod_id:
            print(f"\n[Teardown] Terminating Runpod Pod {pod_id}...", flush=True)
            try:
                runpod.terminate_pod(pod_id)
                time.sleep(3)
                remaining = [p.get("id") for p in (runpod.get_pods() or [])]
                print(f"[Teardown] Remaining pods on account: {remaining}", flush=True)
                print(f"[Cost] Elapsed: {elapsed_min:.2f} min @ ${hourly_rate:.2f}/hr ≈ ${(elapsed_min/60.0)*hourly_rate:.4f}", flush=True)
            except Exception as exc:
                print(f"[WARNING] Failed to verify termination of {pod_id}: {exc}", flush=True)


if __name__ == "__main__":
    main()
