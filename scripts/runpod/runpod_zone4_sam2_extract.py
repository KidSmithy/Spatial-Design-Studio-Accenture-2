"""
Zone 4 (Huntington) AI Pit Boundary — Part 2: Option B (SAM 2.1 Hiera-Large on Runpod GPU)
------------------------------------------------------------------------------------------
Runs `facebook/sam2.1-hiera-large` in ONE self-terminating Runpod GPU batch (~1.5-2.5 min)
across all 10 Huntington clean plates (M02..M11) for ALL 3 prompt modes:
  1. moge2_depth      (MoGe-2 3D depth-drop prompts)
  2. gemini38_flash   (Gemini 3.8 Flash semantic pos/neg + box)
  3. hybrid_g38_moge2 (Gemini 3.8 Flash + MoGe-2 3D depth interior seeds — Zone 1 winner stack)

Guaranteed finally: pod teardown + empty account verification.
Outputs under blender_soilworks/huntington/ai_boundary/sam2_masks/{mode}/{MXX}.png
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

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"
AI_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington" / "ai_boundary"
BUNDLE_JSON = AI_DIR / "prompts_bundle.json"

REMOTE_HTTP_SERVER = r'''
import http.server, socketserver, subprocess, threading, json
from pathlib import Path

JOB_DIR = Path("/tmp/z4_sam2_job")
JOB_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = JOB_DIR / "run.log"
BUNDLE_OUT = JOB_DIR / "sam2_masks_bundle.tar.gz"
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
        elif self.path == "/sam2_masks_bundle.tar.gz":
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
                    "set -e; cd /tmp/z4_sam2_job; tar -xzf input.tar.gz; "
                    "echo '=== Step 1: Installing SAM 2.1 deps ==='; "
                    "pip install -q --no-cache-dir hydra-core iopath pillow opencv-python-headless huggingface_hub omegaconf; "
                    "pip install -q --no-cache-dir --no-deps git+https://github.com/facebookresearch/sam2.git; "
                    "echo '=== Step 2: Running SAM 2.1 Hiera-Large on Zone 4 (M02..M11) ==='; "
                    "python3 -u /tmp/z4_sam2_job/remote_sam2_worker.py; "
                    "echo '=== Step 3: Packaging sam2_masks_bundle.tar.gz ==='; "
                    "tar -czf /tmp/z4_sam2_job/sam2_masks_bundle.tar.gz -C /tmp/z4_sam2_job sam2_masks; "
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

print("Zone 4 SAM2 HTTP worker listening on :8000", flush=True)
ThreadedServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

REMOTE_WORKER_SCRIPT = r'''
import json
from pathlib import Path
import cv2
import numpy as np
import torch
from sam2.sam2_image_predictor import SAM2ImagePredictor

JOB_DIR = Path("/tmp/z4_sam2_job")
bundle = json.loads((JOB_DIR / "prompts_bundle.json").read_text(encoding="utf-8"))
out_root = JOB_DIR / "sam2_masks"
out_root.mkdir(parents=True, exist_ok=True)

device = "cuda" if torch.cuda.is_available() else "cpu"
print(f"Loading facebook/sam2.1-hiera-large on {device}...", flush=True)
predictor = SAM2ImagePredictor.from_pretrained("facebook/sam2.1-hiera-large", device=device)

modes = ("moge2_depth", "gemini38_flash", "hybrid_g38_moge2")
for m in modes:
    (out_root / m).mkdir(parents=True, exist_ok=True)

meta = {}
with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
    for v in bundle["views"]:
        code, fname = v["code"], v["filename"]
        img_bgr = cv2.imread(str(JOB_DIR / "clean_plates" / fname))
        img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        predictor.set_image(img_rgb)

        for mode in modes:
            pdict = bundle[mode].get(code, {})
            pos = pdict.get("pos", [])
            neg = pdict.get("neg", [])
            box = pdict.get("box", None)

            pts = np.array(pos + neg, dtype=np.float32) if (pos or neg) else None
            lbls = np.array([1] * len(pos) + [0] * len(neg), dtype=np.int32) if (pos or neg) else None
            box_np = np.array(box, dtype=np.float32) if box is not None else None

            if pts is None and box_np is None:
                continue

            # Pass 1: multimask output (select best IoU-predicted mask)
            masks, scores, logits = predictor.predict(
                point_coords=pts,
                point_labels=lbls,
                box=box_np,
                multimask_output=True,
            )
            best_i = int(np.argmax(scores))

            # Pass 2: high-precision refinement with best low-res logit mask
            masks2, scores2, _ = predictor.predict(
                point_coords=pts,
                point_labels=lbls,
                box=box_np,
                mask_input=logits[best_i : best_i + 1, :, :],
                multimask_output=False,
            )
            m_u8 = (masks2[0] > 0.5).astype(np.uint8) * 255
            cv2.imwrite(str(out_root / mode / f"{code}.png"), m_u8)
            meta[f"{mode}:{code}"] = {
                "score_p1": round(float(scores[best_i]), 4),
                "score_p2": round(float(scores2[0]), 4),
                "pixels": int((m_u8 > 127).sum()),
            }
            print(f"  [SAM2.1 {mode:<16s}] {code}: score={scores2[0]:.3f} | pixels={meta[f'{mode}:{code}']['pixels']:,}", flush=True)

(out_root / "sam2_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print("Zone 4 SAM 2.1 extraction complete!", flush=True)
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


def main() -> None:
    if not BUNDLE_JSON.exists():
        raise SystemExit(f"Missing {BUNDLE_JSON} — run zone4_ai_boundary_prompts.py first!")
    bundle = json.loads(BUNDLE_JSON.read_text(encoding="utf-8"))
    runpod.api_key = load_runpod_key()

    srv_b64 = base64.b64encode(REMOTE_HTTP_SERVER.encode("utf-8")).decode("utf-8")
    docker_args = f"bash -c 'echo {srv_b64} | base64 -d > /tmp/srv.py && python3 -u /tmp/srv.py'"

    gpu_candidates = [
        ("NVIDIA A40", "SECURE", 0.59),
        ("NVIDIA GeForce RTX 4090", "ALL", 0.89),
        ("NVIDIA RTX A5000", "ALL", 0.27),
    ]

    pod_id = None
    gpu_used = None
    hourly_rate = 0.59
    t_start = time.time()

    try:
        for gpu_id, cloud_type, est_rate in gpu_candidates:
            print(f"[Runpod] Provisioning {gpu_id} ({cloud_type}, ~${est_rate:.2f}/hr)...", flush=True)
            try:
                pod = runpod.create_pod(
                    name="zone4-sam2-boundary",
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
                gpu_used = gpu_id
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
            worker_file = td_path / "remote_sam2_worker.py"
            worker_file.write_text(REMOTE_WORKER_SCRIPT, encoding="utf-8")
            bundle_in = td_path / "input.tar.gz"
            with tarfile.open(bundle_in, "w:gz") as tf:
                tf.add(worker_file, arcname="remote_sam2_worker.py")
                tf.add(BUNDLE_JSON, arcname="prompts_bundle.json")
                for v in bundle["views"]:
                    p = CLEAN_DIR / v["filename"]
                    tf.add(p, arcname=f"clean_plates/{p.name}")

            print(f"[Upload] PUT {bundle_in.stat().st_size / (1024*1024):.1f} MB -> {proxy}/input.tar.gz", flush=True)
            with bundle_in.open("rb") as f:
                r_put = requests.put(f"{proxy}/input.tar.gz", data=f, timeout=240)
            if r_put.status_code != 200:
                raise RuntimeError(f"Upload failed: HTTP {r_put.status_code}")

            last_len = 0
            finished_ok = False
            for _ in range(180):
                time.sleep(4)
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
                            raise RuntimeError("Remote SAM 2.1 GPU worker failed!")
                except RuntimeError:
                    raise
                except Exception:
                    pass
            if not finished_ok:
                raise RuntimeError("Timed out waiting for Runpod SAM 2.1 worker.")

            bundle_out = td_path / "sam2_masks_bundle.tar.gz"
            print(f"[Download] GET {proxy}/sam2_masks_bundle.tar.gz ...", flush=True)
            with requests.get(f"{proxy}/sam2_masks_bundle.tar.gz", stream=True, timeout=300) as rg:
                rg.raise_for_status()
                with bundle_out.open("wb") as f:
                    for ch in rg.iter_content(chunk_size=1024 * 1024):
                        if ch:
                            f.write(ch)
            print(f"[Download] Received {bundle_out.stat().st_size / 1024.0:.1f} KB", flush=True)

            with tarfile.open(bundle_out, "r:gz") as tf:
                tf.extractall(path=AI_DIR)

        elapsed_min = (time.time() - t_start) / 60.0
        cost_meta = {
            "pod_id": pod_id,
            "gpu": gpu_used,
            "hourly_rate_usd": hourly_rate,
            "elapsed_min": round(elapsed_min, 2),
            "est_cost_usd": round((elapsed_min / 60.0) * hourly_rate, 4),
        }
        (AI_DIR / "runpod_cost_meta.json").write_text(json.dumps(cost_meta, indent=2), encoding="utf-8")
        print(f"\n[Verified] All Zone 4 SAM 2.1 masks saved under {AI_DIR / 'sam2_masks'}", flush=True)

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
