import React, { useEffect, useMemo, useState } from 'react';
import { Layers, Maximize2, ShieldCheck, AlertCircle } from 'lucide-react';
import ImageLightboxModal from './ImageLightboxModal';
import { api, resolveBackendUrl } from '../api';

/**
 * HuntingtonVolumetricsPanel
 *
 * Displays Zone 4 (huntington) MoGe-2 optical DEM earthworks volumetrics and
 * 3-panel 2D DEM Cut/Fill Heatmap streamed strictly from Supabase + GCS
 * via `/api/volumetrics?zone=huntington` and `/media/frames/huntington/milestone_XX_dem_diff.png`.
 */
export default function HuntingtonVolumetricsPanel({ week }) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [lightboxOpen, setLightboxOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setState((prev) => ({ ...prev, loading: true, error: null }));
    api('/api/volumetrics?zone=huntington')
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
        <span>MoGe-2 optical DEM volumetrics unavailable for Week {week}.</span>
      </section>
    );
  }

  const baseHeatmapUrl = resolveBackendUrl(
    current.heatmap_media_url || `/media/frames/huntington/milestone_${String(week).padStart(2, '0')}_dem_diff.png`
  );
  const cacheBust = state.data?.updated_at ? `?v=${encodeURIComponent(state.data.updated_at)}` : '';
  const heatmapUrl = `${baseHeatmapUrl}${cacheBust}`;
  const disclosure =
    state.data?.calibration_disclosure ||
    'Optical DEM Estimate anchored to 0.016 px solvePnP retaining-wall geometry (No site LiDAR or CAD survey).';
  const ciPct = Number(current.ci_pct ?? 11.5);
  const siteArea = Number(state.data?.site_area_m2 ?? 1687.6);
  const wallNorth = Number(current.wall_toe_north_z_m ?? 0);
  const wallWest = Number(current.wall_toe_west_south_z_m ?? 0);

  return (
    <section aria-label="MoGe-2 Optical DEM Earthworks Volumetrics" className="rounded-xl border border-line bg-canvas/50 p-3.5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Layers className="w-4 h-4 text-accent" />
          <h3 className="text-sm font-bold text-ink">
            MoGe-2 Optical DEM Volumetrics ({current.code}, {current.date})
          </h3>
        </div>
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-500/15 border border-amber-500/30 text-xs text-amber-700 dark:text-amber-300">
          <ShieldCheck className="w-3 h-3" />
          No LiDAR, {ciPct > 0 ? `±${ciPct.toFixed(1)}% CI` : 'solvePnP 0.016 px'}
        </span>
      </div>

      {/* 4-Card Optical DEM KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
        <div className="rounded border border-line/70 bg-paper/70 px-3 py-2">
          <div className="text-xs text-muted">Wall-Toe Depth Proxy</div>
          <div className="text-sm font-bold text-ink mt-0.5">
            N {wallNorth.toFixed(1)}m / W {wallWest.toFixed(1)}m
          </div>
          <div className="text-xs text-muted">
            {siteArea.toLocaleString(undefined, { maximumFractionDigits: 0 })} m² site, 0.016 px solvePnP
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
            Optical 3D Depth Map (Clean Plate + 0.016 px Boundary | 3D MoGe-2 Depth Surface)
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
          title="Click to inspect full-resolution Optical 3D Depth Map"
        >
          <img
            src={heatmapUrl}
            alt={`${current.code} MoGe-2 Optical 3D Depth Map`}
            className="w-full h-auto object-contain"
            loading="lazy"
          />
        </button>
        <p className="text-xs text-muted">{disclosure}</p>
      </div>

      <ImageLightboxModal
        isOpen={lightboxOpen}
        src={heatmapUrl}
        title={`${current.code} (${current.date}) — Zone 4 MoGe-2 Optical 3D Depth Map`}
        timestamp={current.date}
        note={disclosure}
        onClose={() => setLightboxOpen(false)}
      />
    </section>
  );
}
