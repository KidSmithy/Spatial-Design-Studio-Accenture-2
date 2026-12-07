"""Unit tests for deterministic 3D geometry & Optical DEM calculations (Zero ADK)."""
import datetime
import struct
from pathlib import Path

from backend.services.geometry_service import (
    build_civil_geometry,
    build_huntington_geometry,
    interpolate_spidle_weeks,
    is_demolition_zone,
    stl_signed_volume,
)


def _write_unit_cube_binary_stl(path: Path, scale: float = 1.0) -> None:
    """Write a watertight binary STL cube of side `scale` (exact volume = scale^3)."""
    s = scale
    v = [
        (0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0),
        (0, 0, s), (s, 0, s), (s, s, s), (0, s, s),
    ]
    faces = [
        (0, 2, 1), (0, 3, 2),  # bottom
        (4, 5, 6), (4, 6, 7),  # top
        (0, 1, 5), (0, 5, 4),  # front
        (2, 3, 7), (2, 7, 6),  # back
        (0, 4, 7), (0, 7, 3),  # left
        (1, 2, 6), (1, 6, 5),  # right
    ]
    buf = bytearray(80)
    buf += struct.pack("<I", len(faces))
    for i0, i1, i2 in faces:
        buf += struct.pack("<3f", 0.0, 0.0, 0.0)
        buf += struct.pack("<3f", *v[i0])
        buf += struct.pack("<3f", *v[i1])
        buf += struct.pack("<3f", *v[i2])
        buf += struct.pack("<H", 0)
    path.write_bytes(bytes(buf))


def test_stl_signed_volume_exact_cube(tmp_path):
    stl = tmp_path / "cube.stl"
    _write_unit_cube_binary_stl(stl, scale=10.0)
    vol, tris = stl_signed_volume(stl)
    assert tris == 12
    assert vol == 1000.0


def test_spidle_date_interpolation_and_clamping():
    stages = [
        {"date": "2025-10-07", "stl_solid_pct": 0.0, "stl_left_m3": 1844.2, "stl_gone_m3": 0.0},
        {"date": "2025-10-16", "stl_solid_pct": 27.24, "stl_left_m3": 1341.8, "stl_gone_m3": 502.4},
        {"date": "2025-10-22", "stl_solid_pct": 67.62, "stl_left_m3": 597.1, "stl_gone_m3": 1247.1},
        {"date": "2025-10-29", "stl_solid_pct": 91.92, "stl_left_m3": 149.1, "stl_gone_m3": 1695.1},
    ]
    dates = [
        datetime.date(2025, 10, 1),   # W1: before S01 -> 0.0%
        datetime.date(2025, 10, 22),  # W2: exact S06 -> 67.6%
        datetime.date(2025, 11, 5),   # W3: after S08 -> 100.0%
    ]
    res = interpolate_spidle_weeks(stages, dates)
    assert res[1].progress_percent == 0.0
    assert res[2].progress_percent == 67.6
    assert res[3].progress_percent == 100.0
    assert res[3].standing_m3 == 0.0


def test_civil_dem_geometry_w02_to_w03_progression():
    vol_data = {
        "site_area_m2": 912.7,
        "calibration_disclosure": "Dual-cam Optical DEM (No LiDAR).",
        "milestones": [
            {"milestone_index": 1, "cum_net_excavated_m3": 0.0, "active_pit_area_m2": 0.0, "weekly_cut_m3": 0.0, "weekly_fill_m3": 0.0, "ci_pct": 0.0},
            {"milestone_index": 2, "cum_net_excavated_m3": 30.14, "active_pit_area_m2": 138.6, "weekly_cut_m3": 30.8, "weekly_fill_m3": 0.7, "ci_pct": 15.0},
            {"milestone_index": 3, "cum_net_excavated_m3": 290.68, "active_pit_area_m2": 512.9, "weekly_cut_m3": 260.6, "weekly_fill_m3": 0.1, "ci_pct": 17.6},
            {"milestone_index": 4, "cum_net_excavated_m3": 997.02, "active_pit_area_m2": 912.7, "weekly_cut_m3": 133.9, "weekly_fill_m3": 131.3, "ci_pct": 18.3},
        ],
    }
    dates = [datetime.date(2025, 10, 8) + datetime.timedelta(days=7 * i) for i in range(4)]
    res = build_civil_geometry(vol_data, dates)
    assert res[1].progress_percent == 0.0
    assert res[2].progress_percent == 3.0
    assert res[2].secondary_percent == 15.2
    assert res[3].progress_percent == 29.2
    assert res[3].secondary_percent == 56.2
    assert res[4].progress_percent == 100.0


def test_huntington_geometry_and_domain_split():
    dates = [datetime.date(2026, 10, 6) + datetime.timedelta(days=7 * i) for i in range(3)]
    res = build_huntington_geometry(None, dates)
    assert res[1].progress_percent == 9.0
    assert res[1].slab_pct == 1.5
    assert res[3].progress_percent == 22.0
    assert is_demolition_zone("cambridge") is True
    assert is_demolition_zone("spidle") is True
    assert is_demolition_zone("civil") is False
    assert is_demolition_zone("huntington") is False
