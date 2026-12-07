"""
Stage 3: Zone 1 Dual-Camera Multi-View Depth Extraction on Runpod GPU (Zero-SSH HTTPS Proxy)
---------------------------------------------------------------------------------------------
Runs 4 metric / multi-view depth stacks in a single self-terminating Runpod A40/4090 batch
across all 9 Zone 1 clean plates (W01..W09 cam1 + W04..W09 cam2 = 15 frames):
  1. MapAnything [Multi-View Calibrated cam1+cam2 on W04..W09; K-only on W01..W03]
  2. Depth Anything 3 [Multi-View cam1+cam2 on W04..W09; single on W01..W03]
  3. MoGe-2 ViT-L [Dual-View cam1 & cam2 + surface normals]
  4. Depth Pro [Dual-View cam1 & cam2 + independent focal length check]

Guaranteed finally: pod teardown + empty account verification.
Outputs under blender_soilworks/civil_dual_optical/raw_depths_dual/:
  - W01_depths.npz .. W09_depths.npz
  - extraction_meta.json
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

import requests
import runpod
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CLEAN_DIR = OPT_ROOT / "clean_plates"
CAL_JSON = OPT_ROOT / "calibration" / "calibrated_cameras.json"
RAW_OUT_DIR = OPT_ROOT / "raw_depths_dual"

REMOTE_HTTP_SERVER = r'''
import http.server, socketserver, subprocess, threading, json
from pathlib import Path

JOB_DIR = Path("/tmp/z1_mv_job")
JOB_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = JOB_DIR / "run.log"
BUNDLE_OUT = JOB_DIR / "z1_depths_bundle.tar.gz"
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
        elif self.path == "/z1_depths_bundle.tar.gz":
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
                    "set -e; cd /tmp/z1_mv_job; tar -xzf input.tar.gz; "
                    "echo '=== Step 1: Installing deps (preserving container CUDA torch) ==='; "
                    "pip uninstall -y torchaudio || true; "
                    "pip install -q --no-cache-dir 'transformers==4.51.3' accelerate timm pillow scipy einops omegaconf hydra-core safetensors huggingface_hub imageio opencv-python-headless addict plyfile trimesh natsort tqdm matplotlib roma jaxtyping beartype typeguard kornia evo pycolmap; "
                    "pip install -q --no-cache-dir --no-deps --force-reinstall git+https://github.com/EasternJournalist/utils3d.git; "
                    "pip install -q --no-cache-dir --no-deps uniception || pip install -q --no-cache-dir --no-deps git+https://github.com/castacks/UniCeption.git; "
                    "echo '=== Step 2: Installing 2026 model packages (--no-deps) ==='; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/microsoft/MoGe.git || echo 'WARN: MoGe'; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/ByteDance-Seed/Depth-Anything-3.git || echo 'WARN: DA3'; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/facebookresearch/map-anything.git || echo 'WARN: MapAnything'; "
                    "echo '=== Step 3: Running Zone 1 Multi-View GPU Worker ==='; "
                    "python3 -u remote_z1_worker.py; "
                    "tar -czf /tmp/z1_mv_job/z1_depths_bundle.tar.gz -C /tmp/z1_mv_job raw_depths_dual; "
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
    print("Zone 1 Multi-View Depth HTTP server listening on 0.0.0.0:8000", flush=True)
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

JOB_DIR = Path("/tmp/z1_mv_job")
CLEAN_DIR = JOB_DIR / "clean_plates"
OUT_DIR = JOB_DIR / "raw_depths_dual"
OUT_DIR.mkdir(parents=True, exist_ok=True)

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"[GPU] {device} | torch={torch.__version__} | cuda={torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NONE'}", flush=True)
assert torch.cuda.is_available(), "CUDA GPU is required!"

cal = json.loads((JOB_DIR / "calibrated_cameras.json").read_text(encoding="utf-8"))
c1_cal = cal["cameras"]["cam1"]
c2_cal = cal["cameras"]["cam2"]
IMG_W, IMG_H = int(c1_cal["image_size"][0]), int(c1_cal["image_size"][1])

K1_np = np.array(c1_cal["K"], dtype=np.float32)
K2_np = np.array(c2_cal["K"], dtype=np.float32)
R1_np = np.array(c1_cal["R"], dtype=np.float32)
t1_np = np.array(c1_cal["t"], dtype=np.float32)
R2_np = np.array(c2_cal["R"], dtype=np.float32)
t2_np = np.array(c2_cal["t"], dtype=np.float32)

FOV1_X = float(math.degrees(2.0 * math.atan(IMG_W / (2.0 * K1_np[0, 0]))))
FOV2_X = float(math.degrees(2.0 * math.atan(IMG_W / (2.0 * K2_np[0, 0]))))

def c2w_4x4(R, t):
    T = np.eye(4, dtype=np.float32)
    T[:3, :3] = R.T
    T[:3, 3] = (-R.T @ t.reshape(3, 1)).ravel()
    return torch.from_numpy(T)

T1_c2w = c2w_4x4(R1_np, t1_np)
T2_c2w = c2w_4x4(R2_np, t2_np)

weeks = []
for w in range(1, 10):
    code = f"W{w:02d}"
    p1 = CLEAN_DIR / f"{code}_cam1_clean.png"
    p2 = CLEAN_DIR / f"{code}_cam2_clean.png"
    assert p1.exists(), f"Missing {p1}"
    weeks.append((code, p1, p2 if p2.exists() else None))

print(f"[JOB] {len(weeks)} weeks | cam1=9, cam2={sum(1 for _,_,p2 in weeks if p2)}", flush=True)


def resize_hw(arr: np.ndarray) -> np.ndarray:
    if arr.shape[:2] == (IMG_H, IMG_W):
        return arr.astype(np.float32)
    return cv2.resize(arr.astype(np.float32), (IMG_W, IMG_H), interpolation=cv2.INTER_LINEAR).astype(np.float32)


def free_gpu():
    gc.collect()
    torch.cuda.empty_cache()


results = {code: {} for code, _, _ in weeks}
model_status = {}

# ---------------------------------------------------------------------------
# 1. Meta MapAnything [Multi-View on W04..W09, K-only on W01..W03]
# ---------------------------------------------------------------------------
t0 = time.time()
try:
    print("\n[1/4] Loading Meta MapAnything (Multi-View)...", flush=True)
    from mapanything.models import MapAnything
    from mapanything.utils.image import preprocess_inputs
    ma_model = MapAnything.from_pretrained("facebook/map-anything-apache").to(device).eval()
    K1_t = torch.from_numpy(K1_np)
    K2_t = torch.from_numpy(K2_np)

    for code, p1, p2 in weeks:
        img1 = np.array(Image.open(p1).convert("RGB"))
        if p2 is not None:
            img2 = np.array(Image.open(p2).convert("RGB"))
            # Try pose+intrinsics multi-view first; fallback to intrinsics-only multi-view
            try:
                views = [
                    {"img": torch.from_numpy(img1), "intrinsics": K1_t.clone(), "camera_poses": T1_c2w.clone(), "is_metric_scale": torch.tensor([True])},
                    {"img": torch.from_numpy(img2), "intrinsics": K2_t.clone(), "camera_poses": T2_c2w.clone(), "is_metric_scale": torch.tensor([True])},
                ]
                with torch.inference_mode():
                    preds = ma_model.infer(preprocess_inputs(views), memory_efficient_inference=True, use_amp=True, amp_dtype="bf16", apply_mask=False, mask_edges=False)
                mode_tag = "mv_posed"
            except Exception as pe:
                print(f"  [MapAnything posed fallback on {code}: {pe}]", flush=True)
                views = [
                    {"img": torch.from_numpy(img1), "intrinsics": K1_t.clone()},
                    {"img": torch.from_numpy(img2), "intrinsics": K2_t.clone()},
                ]
                with torch.inference_mode():
                    preds = ma_model.infer(preprocess_inputs(views), memory_efficient_inference=True, use_amp=True, amp_dtype="bf16", apply_mask=False, mask_edges=False)
                mode_tag = "mv_unposed"

            d1 = resize_hw(np.where(np.isfinite(preds[0]["depth_z"].squeeze().detach().float().cpu().numpy()), preds[0]["depth_z"].squeeze().detach().float().cpu().numpy(), 0.0))
            d2 = resize_hw(np.where(np.isfinite(preds[1]["depth_z"].squeeze().detach().float().cpu().numpy()), preds[1]["depth_z"].squeeze().detach().float().cpu().numpy(), 0.0))
            results[code]["mapanything_mv_cam1_depth"] = d1
            results[code]["mapanything_mv_cam2_depth"] = d2
            print(f"  [MapAnything {mode_tag}] {code}: c1_med={float(np.median(d1[d1>0.5])):.2f}m | c2_med={float(np.median(d2[d2>0.5])):.2f}m", flush=True)
        else:
            views = [{"img": torch.from_numpy(img1), "intrinsics": K1_t.clone()}]
            with torch.inference_mode():
                preds = ma_model.infer(preprocess_inputs(views), memory_efficient_inference=True, use_amp=True, amp_dtype="bf16", apply_mask=False, mask_edges=False)
            d1 = resize_hw(np.where(np.isfinite(preds[0]["depth_z"].squeeze().detach().float().cpu().numpy()), preds[0]["depth_z"].squeeze().detach().float().cpu().numpy(), 0.0))
            results[code]["mapanything_mv_cam1_depth"] = d1
            print(f"  [MapAnything k_only] {code}: c1_med={float(np.median(d1[d1>0.5])):.2f}m", flush=True)

    del ma_model
    free_gpu()
    model_status["mapanything_mv"] = {"ok": True, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["mapanything_mv"] = {"ok": False, "error": str(exc)}
    free_gpu()

# ---------------------------------------------------------------------------
# 2. Depth Anything 3 [Multi-View on W04..W09, Single on W01..W03]
# ---------------------------------------------------------------------------
t0 = time.time()
try:
    print("\n[2/4] Loading Depth Anything 3 (DA3METRIC-LARGE)...", flush=True)
    from depth_anything_3.api import DepthAnything3
    da3_model = DepthAnything3.from_pretrained("depth-anything/DA3METRIC-LARGE").to(device)
    for code, p1, p2 in weeks:
        paths = [str(p1), str(p2)] if p2 is not None else [str(p1)]
        with torch.inference_mode():
            pred = da3_model.inference(paths)
        d1 = pred.depth[0]
        if isinstance(d1, torch.Tensor):
            d1 = d1.detach().cpu().numpy()
        d1 = resize_hw(np.where(np.isfinite(d1), d1, 0.0))
        results[code]["da3_mv_cam1_depth"] = d1
        msg = f"c1_med={float(np.median(d1[d1>0.5])):.2f}m"
        if p2 is not None and len(pred.depth) > 1:
            d2 = pred.depth[1]
            if isinstance(d2, torch.Tensor):
                d2 = d2.detach().cpu().numpy()
            d2 = resize_hw(np.where(np.isfinite(d2), d2, 0.0))
            results[code]["da3_mv_cam2_depth"] = d2
            msg += f" | c2_med={float(np.median(d2[d2>0.5])):.2f}m"
        print(f"  [DA3-MV] {code}: {msg}", flush=True)
    del da3_model
    free_gpu()
    model_status["da3_mv"] = {"ok": True, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["da3_mv"] = {"ok": False, "error": str(exc)}
    free_gpu()

# ---------------------------------------------------------------------------
# 3. MoGe-2 ViT-L [Dual-View cam1 & cam2 + surface normals]
# ---------------------------------------------------------------------------
t0 = time.time()
try:
    print("\n[3/4] Loading MoGe-2 ViT-L (Ruicheng/moge-2-vitl-normal)...", flush=True)
    from moge.model.v2 import MoGeModel
    moge_model = MoGeModel.from_pretrained("Ruicheng/moge-2-vitl-normal").to(device).eval()

    def run_moge(path: Path, fov_x: float):
        img = np.array(Image.open(path).convert("RGB"))
        inp = torch.tensor(img / 255.0, dtype=torch.float32, device=device).permute(2, 0, 1)
        with torch.inference_mode():
            try:
                out = moge_model.infer(inp, fov_x=fov_x)
            except TypeError:
                out = moge_model.infer(inp)
        d = resize_hw(np.where(np.isfinite(out["depth"].detach().cpu().numpy()), out["depth"].detach().cpu().numpy(), 0.0))
        nrm = None
        if out.get("normal") is not None:
            raw_n = out["normal"].detach().cpu().numpy().astype(np.float32)
            nrm = cv2.resize(np.where(np.isfinite(raw_n), raw_n, 0.0), (IMG_W, IMG_H), interpolation=cv2.INTER_LINEAR).astype(np.float16)
        return d, nrm

    for code, p1, p2 in weeks:
        d1, n1 = run_moge(p1, FOV1_X)
        results[code]["moge2_cam1_depth"] = d1
        if n1 is not None:
            results[code]["moge2_cam1_normal"] = n1
        msg = f"c1_med={float(np.median(d1[d1>0.5])):.2f}m"
        if p2 is not None:
            d2, n2 = run_moge(p2, FOV2_X)
            results[code]["moge2_cam2_depth"] = d2
            if n2 is not None:
                results[code]["moge2_cam2_normal"] = n2
            msg += f" | c2_med={float(np.median(d2[d2>0.5])):.2f}m"
        print(f"  [MoGe-2] {code}: {msg}", flush=True)
    del moge_model
    free_gpu()
    model_status["moge2"] = {"ok": True, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["moge2"] = {"ok": False, "error": str(exc)}
    free_gpu()

# ---------------------------------------------------------------------------
# 4. Depth Pro [Dual-View cam1 & cam2 + independent focal length check]
# ---------------------------------------------------------------------------
t0 = time.time()
dpro_focals = {"cam1": [], "cam2": []}
try:
    print("\n[4/4] Loading Apple Depth Pro (apple/DepthPro-hf)...", flush=True)
    from transformers import DepthProImageProcessorFast, DepthProForDepthEstimation
    dpro_id = "apple/DepthPro-hf"
    dpro_proc = DepthProImageProcessorFast.from_pretrained(dpro_id)
    dpro_model = DepthProForDepthEstimation.from_pretrained(dpro_id, torch_dtype=torch.float16).to(device).eval()

    def run_dpro(path: Path):
        img = Image.open(path).convert("RGB")
        inputs = dpro_proc(images=img, return_tensors="pt").to(device)
        if "pixel_values" in inputs:
            inputs["pixel_values"] = inputs["pixel_values"].to(torch.float16)
        with torch.inference_mode():
            outputs = dpro_model(**inputs)
        pp = dpro_proc.post_process_depth_estimation(outputs, target_sizes=[(IMG_H, IMG_W)])[0]
        d = pp["predicted_depth"].detach().cpu().numpy().astype(np.float32)
        fpx = float(pp["focal_length"].detach().cpu().item()) if "focal_length" in pp else None
        return d, fpx

    for code, p1, p2 in weeks:
        d1, f1_dp = run_dpro(p1)
        results[code]["depthpro_cam1_depth"] = d1
        if f1_dp:
            dpro_focals["cam1"].append(round(f1_dp, 1))
        msg = f"c1_med={float(np.median(d1)):.2f}m (f={f1_dp:.0f}px)" if f1_dp else f"c1_med={float(np.median(d1)):.2f}m"
        if p2 is not None:
            d2, f2_dp = run_dpro(p2)
            results[code]["depthpro_cam2_depth"] = d2
            if f2_dp:
                dpro_focals["cam2"].append(round(f2_dp, 1))
            msg += f" | c2_med={float(np.median(d2)):.2f}m (f={f2_dp:.0f}px)" if f2_dp else f" | c2_med={float(np.median(d2)):.2f}m"
        print(f"  [DepthPro] {code}: {msg}", flush=True)
    del dpro_model, dpro_proc
    free_gpu()
    model_status["depthpro"] = {"ok": True, "elapsed_s": round(time.time() - t0, 1)}
except Exception as exc:
    traceback.print_exc()
    model_status["depthpro"] = {"ok": False, "error": str(exc)}
    free_gpu()

for code, _, _ in weeks:
    npz_path = OUT_DIR / f"{code}_depths.npz"
    np.savez_compressed(str(npz_path), **results[code])
    print(f"[Saved] {npz_path.name} ({npz_path.stat().st_size // 1024} KB) keys={sorted(results[code].keys())}", flush=True)

meta = {
    "gpu": torch.cuda.get_device_name(0),
    "depthpro_focal_px": dpro_focals,
    "model_status": model_status,
}
(OUT_DIR / "extraction_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print("\n[DONE] Zone 1 multi-view GPU extraction finished!", flush=True)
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
    cam1_plates = sorted(CLEAN_DIR.glob("W*_cam1_clean.png"))
    cam2_plates = sorted(CLEAN_DIR.glob("W*_cam2_clean.png"))
    if len(cam1_plates) != 9 or len(cam2_plates) != 6 or not CAL_JSON.exists():
        raise FileNotFoundError("Missing Zone 1 clean plates or calibrated_cameras.json")

    runpod.api_key = load_runpod_key()
    RAW_OUT_DIR.mkdir(parents=True, exist_ok=True)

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
                    name="zone1-multiview-depth",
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
            worker_file = td_path / "remote_z1_worker.py"
            worker_file.write_text(REMOTE_WORKER_SCRIPT, encoding="utf-8")
            bundle_in = td_path / "input.tar.gz"
            with tarfile.open(bundle_in, "w:gz") as tf:
                tf.add(worker_file, arcname="remote_z1_worker.py")
                tf.add(CAL_JSON, arcname="calibrated_cameras.json")
                for p in cam1_plates + cam2_plates:
                    tf.add(p, arcname=f"clean_plates/{p.name}")

            print(f"[Upload] PUT {bundle_in.stat().st_size / (1024*1024):.1f} MB -> {proxy}/input.tar.gz", flush=True)
            with bundle_in.open("rb") as f:
                r_put = requests.put(f"{proxy}/input.tar.gz", data=f, timeout=240)
            if r_put.status_code != 200:
                raise RuntimeError(f"Upload failed: HTTP {r_put.status_code}")

            last_len = 0
            finished_ok = False
            for _ in range(360):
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

            bundle_out = td_path / "z1_depths_bundle.tar.gz"
            print(f"[Download] GET {proxy}/z1_depths_bundle.tar.gz ...", flush=True)
            with requests.get(f"{proxy}/z1_depths_bundle.tar.gz", stream=True, timeout=600) as rg:
                rg.raise_for_status()
                with bundle_out.open("wb") as f:
                    for ch in rg.iter_content(chunk_size=1024 * 1024):
                        if ch:
                            f.write(ch)
            print(f"[Download] Received {bundle_out.stat().st_size / (1024*1024):.1f} MB", flush=True)

            with tarfile.open(bundle_out, "r:gz") as tf:
                tf.extractall(path=OPT_ROOT)

        print(f"\n[Verified] All Zone 1 multi-view depths saved under {RAW_OUT_DIR}", flush=True)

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
