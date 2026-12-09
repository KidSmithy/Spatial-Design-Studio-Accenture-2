import React, { useEffect, useMemo, useState } from 'react';
import { Layers, Maximize2, AlertCircle } from 'lucide-react';
import ImageLightboxModal from './ImageLightboxModal';
import { api, resolveBackendUrl } from '../api';

/**
 * CivilVolumetricsPanel
 *
 * Displays Zone 1 (civil) dual-camera optical DEM earthworks volumetrics and
 * 3-panel 2D DEM Cut/Fill Heatmap streamed strictly from Supabase + GCS
 * via `/api/volumetrics?zone=civil` and `/media/frames/civil/milestone_XX_dem_diff.png`.
 */
export default function CivilVolumetricsPanel({ week }) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [lightboxOpen, setLightboxOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setState((prev) => ({ ...prev, loading: true, error: null }));
    api('/api/volumetrics?zone=civil')
      .then((data) => {
        if (!cancelled) setState({ data, error: null, loading: false });
      })
      .catch((err) => {
        if (!cancelled) setState({ data: null, error: err, loading: false });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const { current, monthly } = useMemo(() => {
    const rows = state.data?.milestones || [];
    const cur = rows.find((m) => Number(m.milestone_index) === Number(week)) || null;
    if (!cur) return { current: null, monthly: null };
    const w = Math.max(1, Number(week) || 1);
    const mIdx = Math.floor((w - 1) / 4);
    const startW = mIdx * 4 + 1;
    const inMonth = rows.filter((m) => {
      const idx = Number(m.milestone_index);
      return idx >= startW && idx <= w;
    });
    const cut = inMonth.reduce((sum, m) => sum + (Number(m.weekly_cut_m3) || 0), 0);
    const fill = inMonth.reduce((sum, m) => sum + (Number(m.weekly_fill_m3) || 0), 0);
    const net = inMonth.reduce((sum, m) => sum + (Number(m.weekly_net_excavated_m3) || 0), 0);
    return {
      current: cur,
      monthly: {
        label: `M${mIdx + 1} · W${startW}–W${w}`,
        cut,
        fill,
        net,
      },
    };
  }, [state.data, week]);

  if (state.loading) {
    return (
      <section aria-label="Optical DEM Earthworks Volumetrics" className="rounded-xl border border-line bg-canvas/50 p-3.5 animate-pulse">
        <div className="h-3 bg-line rounded w-56 mb-2" />
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-14 bg-line/60 rounded" />
          ))}
        </div>
      </section>
    );
  }

  if (state.error || !current) {
    return (
      <section aria-label="Optical DEM Earthworks Volumetrics" className="rounded-xl border border-line bg-canvas/50 p-3 text-xs text-muted flex items-center gap-2">
        <AlertCircle className="w-4 h-4 text-amber-500 shrink-0" />
        <span>Dual-camera optical DEM volumetrics unavailable for Week {week}.</span>
      </section>
    );
  }

  const heatmapUrl = resolveBackendUrl(current.heatmap_media_url || `/media/frames/civil/milestone_${String(week).padStart(2, '0')}_dem_diff.png`);
  const disclosure = state.data?.calibration_disclosure || 'Dual-Camera Optical DEM Estimate (No site LiDAR).';

  return (
    <section aria-label="Dual-Camera Optical DEM Earthworks Volumetrics" className="rounded-xl border border-line bg-canvas/50 p-3.5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Layers className="w-4 h-4 text-accent" />
          <h3 className="text-sm font-bold text-ink">
            Dual-Cam Optical DEM Volumetrics ({current.code}, {current.date})
          </h3>
        </div>
      </div>

      {/* 4-Card Optical DEM KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
        <div className="rounded border border-line/70 bg-paper/70 px-3 py-2">
          <div className="text-xs text-muted">Active AI Pit Area</div>
          <div className="text-sm font-bold text-ink mt-0.5">
            {Number(current.active_pit_area_m2 ?? 0).toLocaleString(undefined, { maximumFractionDigits: 0 })} m²
          </div>
          <div className="text-xs text-muted">
            of {Number(state.data?.site_area_m2 ?? 913).toLocaleString(undefined, { maximumFractionDigits: 0 })} m² master
          </div>
        </div>

        <div className="rounded border border-line/70 bg-paper/70 px-3 py-2">
          <div className="text-xs text-muted">Monthly Cut / Fill ({monthly?.label})</div>
          <div className="text-sm font-bold text-ink mt-0.5">
            <span className="text-red-500">+{Number(monthly?.cut ?? current.weekly_cut_m3).toLocaleString(undefined, { maximumFractionDigits: 1 })}</span>
            {' / '}
            <span className="text-emerald-600">-{Number(monthly?.fill ?? current.weekly_fill_m3).toLocaleString(undefined, { maximumFractionDigits: 1 })}</span> m³
          </div>
          <div className="text-xs text-muted">
            Net {Number(monthly?.net ?? current.weekly_net_excavated_m3) >= 0 ? '+' : ''}
            {Number(monthly?.net ?? current.weekly_net_excavated_m3).toLocaleString(undefined, { maximumFractionDigits: 1 })} m³
          </div>
        </div>

        <div className="rounded border border-line/70 bg-paper/70 px-3 py-2">
          <div className="text-xs text-muted">Cumulative Net Cut</div>
          <div className="text-sm font-bold text-accent mt-0.5">
            {Number(current.cum_net_excavated_m3).toLocaleString(undefined, { maximumFractionDigits: 1 })} m³
          </div>
          <div className="text-xs text-muted">
            CI [{Number(current.ci_low_m3).toLocaleString(undefined, { maximumFractionDigits: 0 })}..{Number(current.ci_high_m3).toLocaleString(undefined, { maximumFractionDigits: 0 })} m³]
          </div>
        </div>

        <div className="rounded border border-line/70 bg-paper/70 px-3 py-2">
          <div className="text-xs text-muted">Max Pit Depth</div>
          <div className="text-sm font-bold text-ink mt-0.5">
            -{Number(current.max_depth_below_datum_m ?? 0).toFixed(2)} m
          </div>
          <div className="text-xs text-muted">
            Avg -{Number(current.avg_depth_below_datum_m ?? 0).toFixed(2)} m below grade
          </div>
        </div>
      </div>

      {/* 3-Panel 2D DEM Cut/Fill Heatmap */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between">
          <span className="text-xs text-muted">
            2D DEM Cut/Fill Map (Cam1 + SAM 2.1 Hybrid AI Rim | Elevation DEM | Cut/Fill Heatmap)
          </span>
          <button
            type="button"
            onClick={() => setLightboxOpen(true)}
            className="inline-flex items-center gap-1 text-xs text-accent hover:underline"
          >
            <Maximize2 className="w-3 h-3" />
            Enlarge
          </button>
        </div>
        <button
          type="button"
          onClick={() => setLightboxOpen(true)}
          className="block w-full rounded-md overflow-hidden border border-line hover:border-accent/60 transition bg-slate-950"
          title="Click to inspect full-resolution 2D DEM Cut/Fill Map"
        >
          <img
            src={heatmapUrl}
            alt={`${current.code} Dual-Camera 2D DEM Cut/Fill Heatmap`}
            className="w-full h-auto object-contain"
            loading="lazy"
          />
        </button>
        <p className="text-xs text-muted">{disclosure}</p>
      </div>

      <ImageLightboxModal
        isOpen={lightboxOpen}
        src={heatmapUrl}
        title={`${current.code} (${current.date}) — Zone 1 Dual-Camera 2D DEM Cut/Fill Map`}
        timestamp={current.date}
        note={disclosure}
        onClose={() => setLightboxOpen(false)}
      />
    </section>
  );
}
