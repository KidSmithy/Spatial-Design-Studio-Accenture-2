"""
Flow 1 CLI Entrypoint: Cloud-Native ADK SoilworksSurveyorAgent Pipeline
---------------------------------------------------------------------
Clears ephemeral scratch storage upfront so the pipeline is proven 100% cloud-native
(pulls DEM inputs strictly from GCS, runs pure-NumPy quad-prism differencing via
Google ADK SoilworksSurveyorAgent, and publishes heatmaps + metrics to GCS & Supabase).

Usage:
    .\venv\Scripts\python.exe scripts\run_adk_soilworks_pipeline.py
"""
from __future__ import annotations

import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.agents.adk_soilworks import run_soilworks_surveyor_sync
from backend.services import media_store
from backend.services.volumetric_service import get_volumetrics


def main():
    print("=" * 76)
    print("Flow 1: Cloud-Native ADK SoilworksSurveyorAgent (Zero Blender, Zero Local Fallback)")
    print("=" * 76)

    # Clear ephemeral scratch first to prove zero reliance on pre-existing local temp files
    media_store.clear_scratch()
    print("[Scratch] Cleared ephemeral SCRATCH_DIR (videos/ preserved).", flush=True)

    result = run_soilworks_surveyor_sync("huntington")
    print("\n[ADK Tools Executed]:", " -> ".join(result["tools_called"]), flush=True)
    print("\n[Agent QA Summary]:\n", result["summary"], flush=True)

    # Verify live Supabase read-back immediately
    cloud_data = get_volumetrics("huntington")
    ms = cloud_data["milestones"]
    assert len(ms) == 11, f"Expected 11 milestones in Supabase, got {len(ms)}"
    print(f"\n[Verified Supabase] {len(ms)} milestones stored | mode={cloud_data['calibration_mode']}", flush=True)
    print(f"[Verified M11] CumNet={ms[-1]['cum_net_excavated_m3']:,.1f} m3 "
          f"[{ms[-1]['ci_low_m3']:,.0f}..{ms[-1]['ci_high_m3']:,.0f}] | url={ms[-1]['heatmap_media_url']}", flush=True)


if __name__ == "__main__":
    main()
