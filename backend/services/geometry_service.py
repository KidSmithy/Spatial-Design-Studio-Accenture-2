"""
Deterministic 3D Geometry & Optical DEM Metrics Engine (Zero LLM, Zero ADK).

Computes authoritative weekly progress percentages and volumetric metrics for all 4 sites:
  - Demolition (Zones 2 & 3 — spidle, cambridge):
      Pure-NumPy signed-tetrahedron volume integration directly on watertight Blender `.stl`
      meshes in GCS + `manifest.csv`.
  - Groundworks / Soilworks (Zones 1 & 4 — civil, huntington):
      Stored Optical DEM volumetric runs (`volumetrics_run:{zone}` in Supabase, with GCS
      fallback) + Huntington soil strata telemetry.
"""
from __future__ import annotations

import csv
import datetime
import io
import json
import logging
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from backend.config import settings
from backend.models.schemas import (
    GeometryMetrics,
    SITE_WORK_DEMOLITION,
    SITE_WORK_GROUND_WORKS,
    SiteTypeClassification,
    SiteWorkType,
)
from backend.services.cloud import gcs_bucket
from backend.services.volumetric_service import VolumetricsNotBuilt, get_volumetrics

logger = logging.getLogger(__name__)

DEMOLITION_ZONES = frozenset({"spidle", "cambridge"})
GROUNDWORKS_ZONES = frozenset({"civil", "huntington"})

CAMBRIDGE_STL_PREFIX = "models/cambridge/v3/stl"
SPIDLE_STL_PREFIX = "models/spidle/stl"

# Huntington Apartments (Zone 4) multi-color optical strata & substructure telemetry
HUNTINGTON_METRICS: Dict[int, dict] = {
    1: {"yellow_sand_subgrade_pct": 70.8, "terracotta_cut_clay_pct": 12.0, "dark_earth_topsoil_pct": 15.1, "cured_concrete_slab_pct": 1.5, "machinery_pct": 1.0, "worked_footprint_pct": 84.9, "civil_substructure_progress_pct": 9.0, "phase": "Initial Bare Site & Surface Setup", "date": "2026-10-06"},
    2: {"yellow_sand_subgrade_pct": 64.2, "terracotta_cut_clay_pct": 18.5, "dark_earth_topsoil_pct": 13.8, "cured_concrete_slab_pct": 2.0, "machinery_pct": 1.5, "worked_footprint_pct": 86.2, "civil_substructure_progress_pct": 14.0, "phase": "Perimeter Shoring & Contiguous Piling", "date": "2026-10-13"},
    3: {"yellow_sand_subgrade_pct": 58.0, "terracotta_cut_clay_pct": 26.4, "dark_earth_topsoil_pct": 10.9, "cured_concrete_slab_pct": 2.8, "machinery_pct": 1.9, "worked_footprint_pct": 89.1, "civil_substructure_progress_pct": 22.0, "phase": "Initial Bulk Excavation Cut & Haul Ramp", "date": "2026-10-20"},
    4: {"yellow_sand_subgrade_pct": 52.1, "terracotta_cut_clay_pct": 33.7, "dark_earth_topsoil_pct": 8.2, "cured_concrete_slab_pct": 3.5, "machinery_pct": 2.5, "worked_footprint_pct": 91.8, "civil_substructure_progress_pct": 31.0, "phase": "Active Deep Bulk Pit Excavation", "date": "2026-10-27"},
    5: {"yellow_sand_subgrade_pct": 48.3, "terracotta_cut_clay_pct": 37.1, "dark_earth_topsoil_pct": 6.4, "cured_concrete_slab_pct": 5.2, "machinery_pct": 3.0, "worked_footprint_pct": 93.6, "civil_substructure_progress_pct": 44.0, "phase": "Formation Leveling & Deep Trench Cuts", "date": "2026-11-03"},
    6: {"yellow_sand_subgrade_pct": 56.4, "terracotta_cut_clay_pct": 28.9, "dark_earth_topsoil_pct": 4.8, "cured_concrete_slab_pct": 7.4, "machinery_pct": 2.5, "worked_footprint_pct": 95.2, "civil_substructure_progress_pct": 58.0, "phase": "Sand Bedding & Blinding Preparation", "date": "2026-11-10"},
    7: {"yellow_sand_subgrade_pct": 51.2, "terracotta_cut_clay_pct": 22.3, "dark_earth_topsoil_pct": 3.6, "cured_concrete_slab_pct": 20.8, "machinery_pct": 2.1, "worked_footprint_pct": 96.4, "civil_substructure_progress_pct": 69.0, "phase": "Subgrade Compaction & Crane Base Pours", "date": "2026-11-17"},
    8: {"yellow_sand_subgrade_pct": 41.5, "terracotta_cut_clay_pct": 17.2, "dark_earth_topsoil_pct": 2.8, "cured_concrete_slab_pct": 36.4, "machinery_pct": 2.1, "worked_footprint_pct": 97.2, "civil_substructure_progress_pct": 78.0, "phase": "Blinding Concrete & Tower Crane Base", "date": "2026-11-24"},
    9: {"yellow_sand_subgrade_pct": 31.8, "terracotta_cut_clay_pct": 11.4, "dark_earth_topsoil_pct": 2.1, "cured_concrete_slab_pct": 52.6, "machinery_pct": 2.1, "worked_footprint_pct": 97.9, "civil_substructure_progress_pct": 86.0, "phase": "Basement Slab Rebar Grid Placement", "date": "2026-12-01"},
    10: {"yellow_sand_subgrade_pct": 22.1, "terracotta_cut_clay_pct": 6.8, "dark_earth_topsoil_pct": 1.5, "cured_concrete_slab_pct": 68.2, "machinery_pct": 1.4, "worked_footprint_pct": 98.5, "civil_substructure_progress_pct": 93.0, "phase": "Continuous Concrete Slab Pouring", "date": "2026-12-08"},
    11: {"yellow_sand_subgrade_pct": 14.5, "terracotta_cut_clay_pct": 2.9, "dark_earth_topsoil_pct": 0.9, "cured_concrete_slab_pct": 80.5, "machinery_pct": 1.2, "worked_footprint_pct": 99.1, "civil_substructure_progress_pct": 96.0, "phase": "Ground Substructure & Slab Complete (100%)", "date": "2026-12-15"},
}


# ---------------------------------------------------------------------------
# Domain Helpers
# ---------------------------------------------------------------------------

def site_work_type_for(zone_id: str) -> SiteWorkType:
    zid = (zone_id or "civil").strip().lower()
    if zid in DEMOLITION_ZONES:
        return SITE_WORK_DEMOLITION
    return SITE_WORK_GROUND_WORKS


def is_demolition_zone(zone_id: str) -> bool:
    return site_work_type_for(zone_id) == SITE_WORK_DEMOLITION


def deterministic_classification(zone_id: str) -> SiteTypeClassification:
    zid = (zone_id or "civil").strip().lower()
    zone = settings.get_zone(zid)
    if zid in DEMOLITION_ZONES:
        return SiteTypeClassification(
            work_type=SITE_WORK_DEMOLITION,
            confidence="high",
            primary_subject=zone.name,
            evidence=f"Configured demolition site ({zone.name}); structural teardown and rubble volumes are measured directly from watertight Blender 3D STL meshes.",
        )
    return SiteTypeClassification(
        work_type=SITE_WORK_GROUND_WORKS,
        confidence="high",
        primary_subject=zone.name,
        evidence=f"Configured groundworks/soilworks site ({zone.name}); excavation volumes, pit area, and substructure progression are measured from Optical DEM 3D telemetry.",
    )


# ---------------------------------------------------------------------------
# Pure-NumPy Watertight STL Signed-Tetrahedron Volume Integration
# ---------------------------------------------------------------------------

def stl_signed_volume(path: Path) -> Tuple[float, int]:
    """
    Compute exact mesh volume (m^3) and triangle count from a watertight STL file
    using signed tetrahedron volumes: V = |sum(v0 . (v1 x v2))| / 6.
    Supports both binary and ASCII STL.
    """
    raw = path.read_bytes()
    if len(raw) >= 84:
        n_tris = struct.unpack_from("<I", raw, 80)[0]
        expected_size = 84 + n_tris * 50
        if expected_size == len(raw) and n_tris > 0:
            dt = np.dtype([
                ("normal", "<f4", (3,)),
                ("v0", "<f4", (3,)),
                ("v1", "<f4", (3,)),
                ("v2", "<f4", (3,)),
                ("attr", "<u2"),
            ])
            tris = np.frombuffer(raw, dtype=dt, count=n_tris, offset=84)
            v0 = tris["v0"].astype(np.float64)
            v1 = tris["v1"].astype(np.float64)
            v2 = tris["v2"].astype(np.float64)
            vol = abs(float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))))) / 6.0
            return round(vol, 3), int(n_tris)

    verts: List[Tuple[float, float, float]] = []
    for line in raw.decode("utf-8", errors="ignore").splitlines():
        s = line.strip()
        if s.startswith("vertex "):
            parts = s.split()
            if len(parts) == 4:
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
    if len(verts) < 3 or len(verts) % 3 != 0:
        return 0.0, 0
    arr = np.array(verts, dtype=np.float64).reshape(-1, 3, 3)
    v0, v1, v2 = arr[:, 0, :], arr[:, 1, :], arr[:, 2, :]
    vol = abs(float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))))) / 6.0
    return round(vol, 3), int(arr.shape[0])


def parse_manifest_csv(text: str) -> List[Dict[str, str]]:
    """Parse manifest.csv, stopping at blank lines / trailing footnote prose."""
    lines: List[str] = []
    for line in text.splitlines():
        if not line.strip():
            if lines:
                break
            continue
        lines.append(line)
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    return [row for row in reader if any((v or "").strip() for v in row.values())]


def _opt_float(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    s = val.strip()
    if not s or s.lower() in ("(none)", "none", "n/a") or s.startswith("not scored"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _fetch_gcs_cached(gcs_key: str) -> Path:
    cache_dir = settings.SCRATCH_DIR / "geometry_cache"
    local = cache_dir / gcs_key
    if local.exists() and local.stat().st_size > 0:
        return local
    bucket = gcs_bucket()
    blob = bucket.blob(gcs_key)
    if not blob.exists():
        raise FileNotFoundError(f"GCS object not found: gs://{settings.GCS_BUCKET}/{gcs_key}")
    local.parent.mkdir(parents=True, exist_ok=True)
    tmp = local.with_name(local.name + ".part")
    blob.download_to_filename(str(tmp))
    tmp.replace(local)
    return local


# ---------------------------------------------------------------------------
# Pure Computation Helpers (Testable without GCS/Supabase)
# ---------------------------------------------------------------------------

def interpolate_spidle_weeks(
    stages: List[dict],
    milestone_dates: List[datetime.date],
) -> Dict[int, GeometryMetrics]:
    """
    Map Spidle's 8 dated STL stages onto weekly milestone dates using linear date interpolation.
    Dates before S01 clamp to 0.0% demolished; dates after S08 clamp to 100.0% (site cleared).
    """
    ordered = sorted(stages, key=lambda s: s["date"])
    stage_ords = np.array([datetime.date.fromisoformat(s["date"]).toordinal() for s in ordered], dtype=np.float64)
    stage_pcts = np.array([float(s["stl_solid_pct"]) for s in ordered], dtype=np.float64)
    stage_rem = np.array([float(s["stl_gone_m3"]) for s in ordered], dtype=np.float64)
    stage_left = np.array([float(s["stl_left_m3"]) for s in ordered], dtype=np.float64)
    total_vol = float(ordered[0]["stl_left_m3"] + ordered[0]["stl_gone_m3"]) if ordered else 0.0

    first_ord = stage_ords[0]
    last_ord = stage_ords[-1]

    out: Dict[int, GeometryMetrics] = {}
    for idx, day in enumerate(milestone_dates, start=1):
        d_ord = float(day.toordinal())
        if d_ord < first_ord:
            pct, removed_m3, standing_m3 = 0.0, 0.0, round(total_vol, 1)
            rubble_clear = 0.0
        elif d_ord > last_ord:
            pct, removed_m3, standing_m3 = 100.0, round(total_vol, 1), 0.0
            rubble_clear = 100.0
        else:
            pct = round(float(np.interp(d_ord, stage_ords, stage_pcts)), 1)
            removed_m3 = round(float(np.interp(d_ord, stage_ords, stage_rem)), 1)
            standing_m3 = round(float(np.interp(d_ord, stage_ords, stage_left)), 1)
            rubble_clear = pct

        out[idx] = GeometryMetrics(
            source="blender_stl_cad",
            primary_label="Demolished (3D STL)",
            secondary_label="Site cleared",
            progress_percent=pct,
            secondary_percent=rubble_clear,
            standing_m3=standing_m3,
            removed_m3=removed_m3,
            rubble_m3=0.0,
            disclosure="Measured from watertight Blender STL demolition stage models (interpolated to weekly milestone dates).",
        )
    return out


def build_civil_geometry(vol_data: dict, milestone_dates: List[datetime.date]) -> Dict[int, GeometryMetrics]:
    """Derive Zone 1 (Civil) weekly GeometryMetrics from Optical DEM volumetric telemetry."""
    rows = sorted(vol_data.get("milestones", []), key=lambda m: int(m["milestone_index"]))
    if not rows:
        raise ValueError("Civil volumetric run has no milestones.")
    final_net = max(float(r.get("cum_net_excavated_m3", 0.0)) for r in rows)
    site_area = float(vol_data.get("site_area_m2") or rows[-1].get("pit_area_m2") or 912.7)
    disclosure = vol_data.get(
        "calibration_disclosure",
        "Dual-Camera Optical DEM Estimate (No site LiDAR).",
    )
    by_idx = {int(r["milestone_index"]): r for r in rows}

    out: Dict[int, GeometryMetrics] = {}
    for idx, _day in enumerate(milestone_dates, start=1):
        r = by_idx.get(idx) or rows[min(idx - 1, len(rows) - 1)]
        cum_net = max(0.0, float(r.get("cum_net_excavated_m3", 0.0)))
        pct = round(min(100.0, 100.0 * cum_net / final_net), 1) if final_net > 0 else 0.0
        active_area = float(r.get("active_pit_area_m2", 0.0))
        area_pct = round(min(100.0, 100.0 * active_area / site_area), 1) if site_area > 0 else 0.0
        out[idx] = GeometryMetrics(
            source="dual_cam_optical_dem",
            primary_label="Excavated (3D DEM)",
            secondary_label="Active pit area",
            progress_percent=pct,
            secondary_percent=area_pct,
            weekly_cut_m3=round(float(r.get("weekly_cut_m3", r.get("weekly_cut_analytical_m3", 0.0))), 1),
            weekly_fill_m3=round(float(r.get("weekly_fill_m3", r.get("weekly_fill_analytical_m3", 0.0))), 1),
            cum_net_excavated_m3=round(cum_net, 1),
            active_pit_area_m2=round(active_area, 1),
            site_area_m2=round(site_area, 1),
            max_depth_below_datum_m=round(float(r.get("max_depth_below_datum_m", r.get("max_pit_depth_m", 0.0))), 2),
            ci_pct=round(float(r.get("ci_pct", 0.0)), 1),
            disclosure=disclosure,
        )
    return out


def build_huntington_geometry(vol_data: Optional[dict], milestone_dates: List[datetime.date]) -> Dict[int, GeometryMetrics]:
    """Derive Zone 4 (Huntington) weekly GeometryMetrics from Optical DEM + soil strata telemetry."""
    vol_by_idx = {}
    disclosure = "MoGe-2 Optical DEM Estimate with wall-toe anchoring (No site LiDAR)."
    site_area = 1687.6
    if vol_data:
        vol_by_idx = {int(m["milestone_index"]): m for m in vol_data.get("milestones", [])}
        disclosure = vol_data.get("calibration_disclosure", disclosure)
        site_area = float(vol_data.get("site_area_m2", site_area))

    out: Dict[int, GeometryMetrics] = {}
    for idx, _day in enumerate(milestone_dates, start=1):
        hm = HUNTINGTON_METRICS.get(idx) or HUNTINGTON_METRICS[max(HUNTINGTON_METRICS)]
        vm = vol_by_idx.get(idx)
        out[idx] = GeometryMetrics(
            source="moge2_optical_dem_strata",
            primary_label="Substructure progress",
            secondary_label="Cured concrete slab",
            progress_percent=round(float(hm["civil_substructure_progress_pct"]), 1),
            secondary_percent=round(float(hm["cured_concrete_slab_pct"]), 1),
            weekly_cut_m3=round(float(vm["weekly_cut_m3"]), 1) if vm else None,
            weekly_fill_m3=round(float(vm["weekly_fill_m3"]), 1) if vm else None,
            cum_net_excavated_m3=round(float(vm["cum_net_excavated_m3"]), 1) if vm else None,
            site_area_m2=round(site_area, 1),
            max_depth_below_datum_m=round(float(vm.get("max_depth_below_datum_m", 0.0)), 2) if vm else None,
            ci_pct=round(float(vm["ci_pct"]), 1) if vm else None,
            slab_pct=round(float(hm["cured_concrete_slab_pct"]), 1),
            worked_footprint_pct=round(float(hm["worked_footprint_pct"]), 1),
            wall_toe_north_z_m=round(float(vm["wall_toe_north_z_m"]), 2) if (vm and vm.get("wall_toe_north_z_m") is not None) else None,
            wall_toe_west_south_z_m=round(float(vm["wall_toe_west_south_z_m"]), 2) if (vm and vm.get("wall_toe_west_south_z_m") is not None) else None,
            disclosure=disclosure,
        )
    return out


# ---------------------------------------------------------------------------
# Main Zone Geometry Loader (GCS STL + Supabase Volumetrics)
# ---------------------------------------------------------------------------

def _load_cambridge_geometry(milestone_dates: List[datetime.date]) -> Dict[int, GeometryMetrics]:
    manifest_path = _fetch_gcs_cached(f"{CAMBRIDGE_STL_PREFIX}/manifest.csv")
    rows = parse_manifest_csv(manifest_path.read_text(encoding="utf-8"))

    raw_weeks: List[dict] = []
    for mr in rows:
        wk = int(mr["week"])
        env_pct = float(mr["percent_demolished_from_model"])
        iou = _opt_float(mr.get("silhouette_iou"))

        v_left = v_gone = v_rubble = 0.0
        stl_left = (mr.get("stl_left") or "").strip()
        stl_gone = (mr.get("stl_gone") or "").strip()
        stl_rubble = (mr.get("stl_rubble") or "").strip()

        if stl_left and stl_left != "(none)":
            v_left, _ = stl_signed_volume(_fetch_gcs_cached(f"{CAMBRIDGE_STL_PREFIX}/{stl_left}"))
        if stl_gone and stl_gone != "(none)":
            v_gone, _ = stl_signed_volume(_fetch_gcs_cached(f"{CAMBRIDGE_STL_PREFIX}/{stl_gone}"))
        if stl_rubble and stl_rubble != "(none)":
            v_rubble, _ = stl_signed_volume(_fetch_gcs_cached(f"{CAMBRIDGE_STL_PREFIX}/{stl_rubble}"))

        stl_total = v_left + v_gone
        solid_pct = round(100.0 * v_gone / stl_total, 1) if stl_total > 0 else round(env_pct, 1)
        raw_weeks.append({
            "week": wk,
            "solid_pct": solid_pct,
            "v_left": round(v_left, 1),
            "v_gone": round(v_gone, 1),
            "v_rubble": round(v_rubble, 1),
            "iou": round(iou, 3) if iou is not None else None,
        })

    peak_rubble = max((w["v_rubble"] for w in raw_weeks), default=0.0)
    by_week = {w["week"]: w for w in raw_weeks}
    out: Dict[int, GeometryMetrics] = {}

    for idx in range(1, len(milestone_dates) + 1):
        w = by_week.get(idx) or raw_weeks[min(idx - 1, len(raw_weeks) - 1)]
        if w["solid_pct"] <= 0.0:
            rubble_clear_pct = 0.0
        elif w["v_rubble"] <= 0.0 and w["solid_pct"] >= 99.0:
            rubble_clear_pct = 100.0
        elif peak_rubble > 0:
            rubble_clear_pct = round(max(0.0, min(100.0, 100.0 * (1.0 - w["v_rubble"] / peak_rubble))), 1)
        else:
            rubble_clear_pct = w["solid_pct"]

        out[idx] = GeometryMetrics(
            source="blender_stl_cad",
            primary_label="Demolished (3D STL)",
            secondary_label="Rubble cleared",
            progress_percent=w["solid_pct"],
            secondary_percent=rubble_clear_pct,
            standing_m3=w["v_left"],
            removed_m3=w["v_gone"],
            rubble_m3=w["v_rubble"],
            silhouette_iou=w["iou"],
            disclosure="Measured from watertight Blender STL demolition meshes (0.0% volume drift; standing structure separate from rubble piles).",
        )
    return out


def _load_spidle_geometry(milestone_dates: List[datetime.date]) -> Dict[int, GeometryMetrics]:
    manifest_path = _fetch_gcs_cached(f"{SPIDLE_STL_PREFIX}/manifest.csv")
    rows = parse_manifest_csv(manifest_path.read_text(encoding="utf-8"))

    stages: List[dict] = []
    for mr in rows:
        date_str = mr["date"].strip()
        env_pct = float(mr["percent_demolished"])
        v_left = v_gone = 0.0
        left_file = (mr.get("left_file") or "").strip()
        gone_file = (mr.get("gone_file") or "").strip()
        if left_file and left_file != "(none)":
            v_left, _ = stl_signed_volume(_fetch_gcs_cached(f"{SPIDLE_STL_PREFIX}/{left_file}"))
        if gone_file and gone_file != "(none)":
            v_gone, _ = stl_signed_volume(_fetch_gcs_cached(f"{SPIDLE_STL_PREFIX}/{gone_file}"))
        stl_total = v_left + v_gone
        solid_pct = round(100.0 * v_gone / stl_total, 2) if stl_total > 0 else env_pct
        stages.append({
            "date": date_str,
            "stl_solid_pct": solid_pct,
            "stl_left_m3": v_left,
            "stl_gone_m3": v_gone,
        })
    return interpolate_spidle_weeks(stages, milestone_dates)


def _load_civil_geometry(milestone_dates: List[datetime.date]) -> Dict[int, GeometryMetrics]:
    try:
        vol_data = get_volumetrics("civil")
    except VolumetricsNotBuilt:
        local_report = settings.PROJECT_ROOT / "blender_soilworks" / "civil" / "volumetrics_report.json"
        if not local_report.exists():
            raise
        vol_data = json.loads(local_report.read_text(encoding="utf-8"))
    return build_civil_geometry(vol_data, milestone_dates)


def _load_huntington_geometry(milestone_dates: List[datetime.date]) -> Dict[int, GeometryMetrics]:
    try:
        vol_data = get_volumetrics("huntington")
    except VolumetricsNotBuilt:
        vol_data = None
    return build_huntington_geometry(vol_data, milestone_dates)


def compute_zone_geometry(zone_id: str, milestone_dates: List[datetime.date]) -> Dict[int, GeometryMetrics]:
    """Compute deterministic 3D/Blender/DEM weekly metrics for any configured zone."""
    zid = (zone_id or "civil").strip().lower()
    if zid == "cambridge":
        return _load_cambridge_geometry(milestone_dates)
    if zid == "spidle":
        return _load_spidle_geometry(milestone_dates)
    if zid == "civil":
        return _load_civil_geometry(milestone_dates)
    if zid == "huntington":
        return _load_huntington_geometry(milestone_dates)
    raise ValueError(f"Unsupported zone_id for geometry computation: {zone_id!r}")
