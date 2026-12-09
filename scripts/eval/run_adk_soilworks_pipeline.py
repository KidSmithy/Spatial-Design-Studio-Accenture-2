"""
Flow 1 CLI Entrypoint: Cloud-Native Pure-Python Soilworks DEM Pipeline (Zero ADK)
--------------------------------------------------------------------------------
Clears ephemeral scratch storage upfront so the pipeline is proven 100% cloud-native
(pulls DEM inputs strictly from GCS, runs pure-NumPy quad-prism differencing, audits
physical sanity, and publishes heatmaps + metrics to GCS & Supabase).

Usage:
    .\venv\Scripts\python.exe scripts\eval\run_adk_soilworks_pipeline.py --zone huntington
    .\venv\Scripts\python.exe scripts\eval\run_adk_soilworks_pipeline.py --zone civil
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.services import media_store
from backend.services.volumetric_service import get_volumetrics, run_soilworks_pipeline


def main():
    parser = argparse.ArgumentParser(description="Run Cloud-Native Pure-Python Soilworks DEM Pipeline")
    parser.add_argument("--zone", default="huntington", choices=("huntington", "civil"), help="Zone ID to build")
    args = parser.parse_args()
    zone_id = args.zone

    print("=" * 76)
    print(f"Cloud-Native Pure-Python Soilworks DEM Pipeline (zone='{zone_id}', Zero ADK)")
    print("=" * 76)

    media_store.clear_scratch()
    print("[Scratch] Cleared ephemeral SCRATCH_DIR (videos/ preserved).", flush=True)

    result = run_soilworks_pipeline(zone_id)
    print("\n[Steps Executed]:", " -> ".join(result["steps_executed"]), flush=True)
    print(f"[Published]: {result['publish']}", flush=True)

    cloud_data = get_volumetrics(zone_id)
    ms = cloud_data["milestones"]
    expected_n = 11 if zone_id == "huntington" else 9
    assert len(ms) == expected_n, f"Expected {expected_n} milestones in Supabase, got {len(ms)}"
    last = ms[-1]
    print(f"\n[Verified Supabase] {len(ms)} milestones stored | mode={cloud_data['calibration_mode']}", flush=True)
    print(f"[Verified {last['code']}] CumNet={last['cum_net_excavated_m3']:,.1f} m3 "
          f"[{last['ci_low_m3']:,.0f}..{last['ci_high_m3']:,.0f}] | url={last['heatmap_media_url']}", flush=True)


if __name__ == "__main__":
    main()
