"""
Stage 2: Runpod GPU Dual-Model Metric Depth Extraction (Zero-SSH HTTPS Proxy Pattern)
-------------------------------------------------------------------------------------
Provisions a single short-lived NVIDIA A40 (48 GB, Secure Cloud $0.59/hr) Runpod pod
exposing 8000/http (https://<pod_id>-8000.proxy.runpod.net), uploads the 11 clean plates
via HTTP PUT, runs BOTH:
  1. depth-anything/Depth-Anything-V2-Metric-Outdoor-Large-hf  (ViT-L metric outdoor depth)
  2. apple/DepthPro-hf                                         (metric depth + focal length)
streams live logs, downloads the compressed float32 depth tensors (.npz) locally to:
  blender_soilworks/huntington_v2_optical/raw_depths/
and IMMEDIATELY terminates the pod in a guaranteed finally: block (verified 0 pods left).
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
RAW_DEPTH_DIR = OUT_ROOT / "raw_depths"

REMOTE_HTTP_SERVER = r'''
import http.server, socketserver, subprocess, threading, json
from pathlib import Path

JOB_DIR = Path("/tmp/depth_job")
JOB_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = JOB_DIR / "run.log"
BUNDLE_OUT = JOB_DIR / "depths_bundle.tar.gz"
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
        elif self.path == "/depths_bundle.tar.gz":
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
                    "set -e; cd /tmp/depth_job; tar -xzf input.tar.gz; "
                    "echo '=== Installing transformers & depth deps ==='; "
                    "pip uninstall -y torchaudio || true; "
                    "pip install -q --no-cache-dir 'transformers==4.51.3' accelerate timm pillow; "
                    "echo '=== Running Dual-Model GPU Depth Worker ==='; "
                    "python3 -u remote_depth_worker.py; "
                    "tar -czf /tmp/depth_job/depths_bundle.tar.gz -C /tmp/depth_job raw_depths; "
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
    print("Depth HTTP proxy server listening on 0.0.0.0:8000", flush=True)
    httpd.serve_forever()
'''

REMOTE_WORKER_SCRIPT = r'''
import json, time
from pathlib import Path
import numpy as np
import torch
from PIL import Image
from transformers import (
    AutoImageProcessor,
    AutoModelForDepthEstimation,
    DepthProImageProcessorFast,
    DepthProForDepthEstimation,
)

IN_DIR = Path("/tmp/depth_job/clean_plates")
OUT_DIR = Path("/tmp/depth_job/raw_depths")
OUT_DIR.mkdir(parents=True, exist_ok=True)

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"[GPU] Using device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})", flush=True)
assert torch.cuda.is_available(), "CUDA GPU is required!"

plates = sorted(IN_DIR.glob("M*_clean.png"))
print(f"[JOB] Found {len(plates)} clean plates", flush=True)
assert len(plates) == 11, f"Expected 11 clean plates, got {len(plates)}"

# Model 1: Depth Anything V2 Metric Outdoor Large
t0 = time.time()
dav2_id = "depth-anything/Depth-Anything-V2-Metric-Outdoor-Large-hf"
print(f"\n[Model 1] Loading {dav2_id}...", flush=True)
dav2_proc = AutoImageProcessor.from_pretrained(dav2_id)
dav2_model = AutoModelForDepthEstimation.from_pretrained(dav2_id).to(device).eval()
print(f"[Model 1] Loaded in {time.time() - t0:.1f}s", flush=True)

dav2_depths = {}
for p in plates:
    code = p.stem.split("_")[0]
    img = Image.open(p).convert("RGB")
    inputs = dav2_proc(images=img, return_tensors="pt").to(device)
    with torch.inference_mode():
        outputs = dav2_model(**inputs)
    post = dav2_proc.post_process_depth_estimation(outputs, target_sizes=[(img.height, img.width)])
    depth_np = post[0]["predicted_depth"].detach().cpu().numpy().astype(np.float32)
    dav2_depths[code] = depth_np
    print(f"  [DAv2-Large] {code}: min={depth_np.min():.2f}m med={np.median(depth_np):.2f}m max={depth_np.max():.2f}m", flush=True)

del dav2_model, dav2_proc
torch.cuda.empty_cache()

# Model 2: Apple Depth Pro (metric depth + predicted focal length)
t1 = time.time()
dpro_id = "apple/DepthPro-hf"
print(f"\n[Model 2] Loading {dpro_id}...", flush=True)
dpro_proc = DepthProImageProcessorFast.from_pretrained(dpro_id)
dpro_model = DepthProForDepthEstimation.from_pretrained(
    dpro_id, torch_dtype=torch.float16
).to(device).eval()
print(f"[Model 2] Loaded in {time.time() - t1:.1f}s", flush=True)

meta_entries = []
for p in plates:
    code = p.stem.split("_")[0]
    img = Image.open(p).convert("RGB")
    inputs = dpro_proc(images=img, return_tensors="pt").to(device)
    if "pixel_values" in inputs:
        inputs["pixel_values"] = inputs["pixel_values"].to(torch.float16)
    with torch.inference_mode():
        outputs = dpro_model(**inputs)
    post = dpro_proc.post_process_depth_estimation(outputs, target_sizes=[(img.height, img.width)])
    res = post[0]
    dpro_np = res["predicted_depth"].detach().cpu().numpy().astype(np.float32)
    focal_px = float(res["focal_length"].detach().cpu().item()) if res.get("focal_length") is not None else None
    fov_deg = float(res["field_of_view"].detach().cpu().item()) if res.get("field_of_view") is not None else None

    dav2_np = dav2_depths[code]
    assert np.isfinite(dav2_np).all(), f"Non-finite values in DAv2 {code}"
    assert np.isfinite(dpro_np).all(), f"Non-finite values in DepthPro {code}"

    npz_path = OUT_DIR / f"{code}_depths.npz"
    np.savez_compressed(str(npz_path), dav2_large=dav2_np, depthpro=dpro_np)
    print(
        f"  [DepthPro]   {code}: min={dpro_np.min():.2f}m med={np.median(dpro_np):.2f}m max={dpro_np.max():.2f}m "
        f"| focal={focal_px:.1f}px fov={fov_deg:.2f}deg | {npz_path.stat().st_size//1024}KB",
        flush=True,
    )
    meta_entries.append({
        "code": code,
        "resolution": [img.width, img.height],
        "dav2_stats_m": {"min": round(float(dav2_np.min()), 3), "median": round(float(np.median(dav2_np)), 3), "max": round(float(dav2_np.max()), 3)},
        "depthpro_stats_m": {"min": round(float(dpro_np.min()), 3), "median": round(float(np.median(dpro_np)), 3), "max": round(float(dpro_np.max()), 3)},
        "depthpro_focal_length_px": round(focal_px, 2) if focal_px else None,
        "depthpro_fov_deg": round(fov_deg, 3) if fov_deg else None,
        "npz_file": npz_path.name,
    })

meta = {
    "gpu": torch.cuda.get_device_name(0),
    "models": [dav2_id, dpro_id],
    "median_focal_length_px": round(float(np.median([m["depthpro_focal_length_px"] for m in meta_entries if m["depthpro_focal_length_px"]])), 2),
    "milestones": meta_entries,
}
(OUT_DIR / "depth_inference_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print("\n[DONE] All 11 dual-model depth maps saved!", flush=True)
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
    plates = sorted(CLEAN_DIR.glob("M*_clean.png"))
    if len(plates) != 11:
        raise FileNotFoundError(f"Expected 11 clean plates in {CLEAN_DIR}, found {len(plates)}")

    runpod.api_key = load_runpod_key()
    RAW_DEPTH_DIR.mkdir(parents=True, exist_ok=True)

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
                    name="huntington-depth-http-batch",
                    image_name="runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04",
                    gpu_type_id=gpu_id,
                    cloud_type=cloud_type,
                    container_disk_in_gb=40,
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
            raise RuntimeError(f"Pod {pod_id} HTTP server never became reachable at {proxy}")

        # Build input tarball and PUT to pod
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            worker_file = td_path / "remote_depth_worker.py"
            worker_file.write_text(REMOTE_WORKER_SCRIPT, encoding="utf-8")
            bundle_in = td_path / "input.tar.gz"
            with tarfile.open(bundle_in, "w:gz") as tf:
                tf.add(worker_file, arcname="remote_depth_worker.py")
                for p in plates:
                    tf.add(p, arcname=f"clean_plates/{p.name}")

            print(f"[Upload] PUT {bundle_in.stat().st_size / (1024*1024):.1f} MB -> {proxy}/input.tar.gz", flush=True)
            with bundle_in.open("rb") as f:
                r_put = requests.put(f"{proxy}/input.tar.gz", data=f, timeout=180)
            if r_put.status_code != 200:
                raise RuntimeError(f"Upload failed: HTTP {r_put.status_code} {r_put.text}")
            print(f"[Upload] Accepted: {r_put.text}", flush=True)

            # Stream logs until ALL FINISHED or EXIT_CODE
            last_len = 0
            finished_ok = False
            for step in range(180):
                time.sleep(5)
                try:
                    rl = requests.get(f"{proxy}/run.log", timeout=10)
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
                            raise RuntimeError("Remote GPU worker failed! See [GPU] log above.")
                except RuntimeError:
                    raise
                except Exception:
                    pass

            if not finished_ok:
                raise RuntimeError("Timed out waiting for Runpod GPU depth worker.")

            # Download depths_bundle.tar.gz
            bundle_out = td_path / "depths_bundle.tar.gz"
            print(f"[Download] GET {proxy}/depths_bundle.tar.gz ...", flush=True)
            with requests.get(f"{proxy}/depths_bundle.tar.gz", stream=True, timeout=300) as rg:
                rg.raise_for_status()
                with bundle_out.open("wb") as f:
                    for ch in rg.iter_content(chunk_size=1024 * 1024):
                        if ch:
                            f.write(ch)
            print(f"[Download] Received {bundle_out.stat().st_size / (1024*1024):.1f} MB", flush=True)

            with tarfile.open(bundle_out, "r:gz") as tf:
                tf.extractall(path=OUT_ROOT)

        # Verify all 11 .npz files locally
        npz_files = sorted(RAW_DEPTH_DIR.glob("M*_depths.npz"))
        assert len(npz_files) == 11, f"Expected 11 .npz files, got {len(npz_files)}"
        for f in npz_files:
            d = np.load(f)
            assert "dav2_large" in d and "depthpro" in d
            assert d["dav2_large"].shape == (1080, 1920)
            assert d["depthpro"].shape == (1080, 1920)
        print(f"[Verified] All 11 dual-model depth tensors saved in {RAW_DEPTH_DIR}", flush=True)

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
