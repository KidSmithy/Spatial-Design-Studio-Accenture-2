import React, { useEffect, useState } from 'react';
import { Box } from 'lucide-react';
import CompareToggle from './CompareToggle';
import { api, resolveBackendUrl } from '../api';

// Huntington has one Blender earthworks model per dashboard week (M01..M11), served from the bucket at
// models/huntington/weekN.glb (see scripts/export_huntington_glb.py).
const WEEKS = 11;
const MAX_GAUGE_DEPTH_M = 8;
const GAUGE_TICKS = [0, 2, 4, 6, 8];
const modelUrl = (week) => resolveBackendUrl(`/media/models/huntington/v7/week${week}.glb`);
// The same fixed camera for every model, so both panes are framed identically and can be compared by eye.
// All 11 models share one site footprint (42.4 x 43.4 m), centred here.
const CAMERA_ORBIT = '35deg 65deg 95m';
const CAMERA_TARGET = '-1.2m -4m 0.6m';
// Opaque v3 weekly cut/fill materials (plus legacy v2 names) hidden in the side-by-side Site comparison cards.
const HIDDEN_MATERIALS = new Set([
  'Mat_Maquette_Cut_Top',
  'Mat_Maquette_Cut_Side',
  'Mat_Maquette_Fill_Top',
  'Mat_Maquette_Fill_Side',
  'Mat_Vol_WeeklyCut_Red',
  'Mat_Vol_WeeklyFill_Green',
]);
// Exact per-week excavation depths below 0m grade datum (meters), from volumetrics_report.json.
const DEFAULT_WEEK_DEPTHS = {
  1: { avg: 0.0, max: 0.0 },
  2: { avg: 0.47, max: 0.91 },
  3: { avg: 1.18, max: 1.82 },
  4: { avg: 2.75, max: 4.17 },
  5: { avg: 3.35, max: 4.77 },
  6: { avg: 3.77, max: 6.04 },
  7: { avg: 4.11, max: 5.82 },
  8: { avg: 4.65, max: 6.54 },
  9: { avg: 4.81, max: 7.29 },
  10: { avg: 4.75, max: 7.29 },
  11: { avg: 4.63, max: 7.46 },
};
// Recolor the outer cutaway skirt, shoring walls, and yellow datum curb for cleaner contrast on the light canvas.
const MATERIAL_TINTS = {
  Mat_Geological_Cutaway_Skirt: '#6e737b',
  Mat_RetainingWall_Concrete: '#6e737b',
  Mat_Datum_Curb: '#4f545c',
};

function DepthGaugeHud({ depth }) {
  const avg = Math.max(0, Number(depth?.avg) || 0);
  const max = Math.max(0, Number(depth?.max) || 0);
  const avgPct = Math.min(100, (avg / MAX_GAUGE_DEPTH_M) * 100);
  const maxPct = Math.min(100, (max / MAX_GAUGE_DEPTH_M) * 100);

  return (
    <div
      aria-label={`Excavation depth gauge: average ${avg.toFixed(1)} meters, max ${max.toFixed(1)} meters below grade`}
      className="absolute bottom-2 left-2 bg-ink/85 text-white rounded-md px-2 py-1.5 border border-white/10 shadow-sm pointer-events-none select-none font-mono"
    >
      <div className="text-[8px] uppercase tracking-wider text-white/60 mb-1">Depth (m)</div>
      <div className="flex items-stretch gap-1.5">
        {/* Vertical 0m -> -8m scale bar */}
        <div className="relative w-2 h-24 rounded-full bg-white/15 overflow-hidden">
          {max > 0 && (
            <div
              className="absolute top-0 inset-x-0 bg-amber-400/45"
              style={{ height: `${maxPct}%` }}
            />
          )}
          {avg > 0 && (
            <div
              className="absolute top-0 inset-x-0 bg-amber-400"
              style={{ height: `${avgPct}%` }}
            />
          )}
        </div>

        {/* Tick labels + live depth arrows */}
        <div className="relative h-24 w-20 text-[9px] leading-none">
          {GAUGE_TICKS.map((m) => (
            <span
              key={m}
              className="absolute left-0 -translate-y-1/2 text-white/55"
              style={{ top: `${(m / MAX_GAUGE_DEPTH_M) * 100}%` }}
            >
              {m === 0 ? '0m' : `-${m}m`}
            </span>
          ))}
          {avg > 0 && (
            <span
              className="absolute right-0 -translate-y-1/2 text-amber-300 font-semibold whitespace-nowrap"
              style={{ top: `${avgPct}%` }}
            >
              ◀ {avg.toFixed(1)}m
            </span>
          )}
          {max > 0 && Math.abs(maxPct - avgPct) >= 14 && (
            <span
              className="absolute right-0 -translate-y-1/2 text-orange-300 whitespace-nowrap"
              style={{ top: `${maxPct}%` }}
            >
              ▾ {max.toFixed(1)}m
            </span>
          )}
        </div>
      </div>

      <div className="mt-1.5 pt-1 border-t border-white/10 text-[9px] leading-tight space-y-0.5">
        {max === 0 ? (
          <div className="text-white/80">Grade · 0.0m</div>
        ) : (
          <>
            <div className="text-amber-300">◀ Avg -{avg.toFixed(1)}m</div>
            <div className="text-orange-300">▾ Max -{max.toFixed(1)}m</div>
          </>
        )}
      </div>
    </div>
  );
}

function StagePane({ week, label, date, depth }) {
  const [status, setStatus] = useState('loading'); // loading | ready | error
  const [el, setEl] = useState(null);
  const shownWeek = Math.min(Math.max(Number(week) || 1, 1), WEEKS);
  const avgDepth = Math.max(0, Number(depth?.avg) || 0);
  const maxDepth = Math.max(0, Number(depth?.max) || 0);

  useEffect(() => {
    if (!el) return undefined;
    setStatus('loading');
    const onLoad = () => {
      // Hide opaque weekly cut/fill volumes in Site comparison cards via MASK cutoff so zero ghosting remains.
      for (const m of el.model?.materials || []) {
        if (HIDDEN_MATERIALS.has(m.name)) {
          m.setAlphaMode('MASK');
          m.setAlphaCutoff(1.0);
          m.pbrMetallicRoughness.setBaseColorFactor([0, 0, 0, 0]);
        } else if (MATERIAL_TINTS[m.name]) {
          m.pbrMetallicRoughness.setBaseColorFactor(MATERIAL_TINTS[m.name]);
        }
      }
      setStatus('ready');
    };
    const onError = () => setStatus('error');
    el.addEventListener('load', onLoad);
    el.addEventListener('error', onError);
    return () => {
      el.removeEventListener('load', onLoad);
      el.removeEventListener('error', onError);
    };
  }, [el, shownWeek]);

  return (
    <div className="relative aspect-video rounded-lg overflow-hidden bg-canvas border border-line">
      <model-viewer
        ref={setEl}
        src={modelUrl(shownWeek)}
        alt={`Illustrative 3D earthworks model of Huntington Apartments for week ${shownWeek} of ${WEEKS}`}
        camera-controls=""
        loading="eager"
        camera-orbit={CAMERA_ORBIT}
        camera-target={CAMERA_TARGET}
        touch-action="pan-y"
        shadow-intensity="0.6"
        style={{ width: '100%', height: '100%', backgroundColor: 'transparent' }}
      >
        <div slot="progress-bar" />
        {/* Single camera-facing depth callout anchored at the interior NW ruler pole */}
        {status === 'ready' && (
          <div
            slot="hotspot-pit-depth"
            data-position={`-17.2m ${(-avgDepth).toFixed(2)}m -19.1m`}
            className="bg-ink/85 text-amber-300 text-[9px] leading-none font-mono px-1.5 py-0.5 rounded border border-amber-400/50 whitespace-nowrap pointer-events-none select-none shadow-sm"
          >
            {maxDepth === 0
              ? '0.0m (Grade)'
              : `↓ -${avgDepth.toFixed(1)}m avg (max -${maxDepth.toFixed(1)}m)`}
          </div>
        )}
      </model-viewer>
      <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
        {label}{date ? ` · ${date}` : ''} · Model M{String(shownWeek).padStart(2, '0')} of {WEEKS}
      </span>
      <span className="absolute top-2 right-2 bg-accent/90 text-white text-[10px] font-mono px-2 py-0.5 rounded font-bold pointer-events-none">
        Optical estimate
      </span>
      <DepthGaugeHud depth={depth} />
      {status === 'loading' && (
        <div role="status" className="absolute inset-0 flex items-center justify-center text-xs font-mono text-muted pointer-events-none">
          Loading model…
        </div>
      )}
      {status === 'error' && (
        <div role="alert" className="absolute inset-0 flex items-center justify-center text-xs font-mono text-muted bg-canvas">
          Model unavailable
        </div>
      )}
    </div>
  );
}

// Side-by-side earthworks models: the week 1 baseline (bare site) next to the week selected above.
export default function HuntingtonStageViewer({ milestoneDate, milestoneWeek, milestones = [], mode = 'week', previousMilestone }) {
  const [leftMode, setLeftMode] = useState('first'); // left pane: first week or the previous period
  const isMonth = mode === 'month';
  const dateOfWeek = (w) => milestones.find((m) => m.week === w)?.date;
  const [weekDepths, setWeekDepths] = useState(DEFAULT_WEEK_DEPTHS);

  useEffect(() => {
    import('@google/model-viewer');
  }, []);

  useEffect(() => {
    let cancelled = false;
    api('/api/volumetrics?zone=huntington')
      .then((data) => {
        if (cancelled || !Array.isArray(data?.milestones)) return;
        const next = { ...DEFAULT_WEEK_DEPTHS };
        for (const m of data.milestones) {
          const idx = Number(m.milestone_index);
          if (idx >= 1 && idx <= WEEKS) {
            next[idx] = {
              avg: Number(m.avg_depth_below_datum_m) || 0,
              max: Number(m.max_depth_below_datum_m) || 0,
            };
          }
        }
        setWeekDepths(next);
      })
      .catch(() => {
        // Keep DEFAULT_WEEK_DEPTHS fallback silently.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const activeWeek = Math.min(Math.max(Number(milestoneWeek) || 1, 1), WEEKS);
  const current = activeWeek;
  const previousWeek = Number(previousMilestone?.week) || null;
  const previousDisabled = !previousWeek || previousWeek >= current;
  const showPrevious = leftMode === 'previous' && !previousDisabled;
  const leftWeek = showPrevious ? Math.max(1, Math.min(previousWeek, current - 1)) : 1;

  return (
    <section aria-label="Earthworks stage 3D model comparison" className="space-y-2.5 pt-2 border-t border-line">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Box className="w-4 h-4 text-accent" />
          <h3 className="text-xs font-mono font-semibold text-ink uppercase tracking-wider">Earthworks Stage Model</h3>
        </div>
        <span className="text-[11px] font-mono text-muted">
          Drag to rotate, scroll to zoom. Interior pole marks 2m depth ticks; use the 3D Model viewer below to inspect Monthly Cut / Fill.
        </span>
      </div>

      <CompareToggle value={leftMode} onChange={setLeftMode} previousDisabled={previousDisabled} firstLabel="First week" previousLabel={isMonth ? 'Month earlier' : 'Week earlier'} />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <StagePane week={leftWeek} label={showPrevious ? `Week ${leftWeek} (${isMonth ? 'month' : 'week'} earlier)` : 'Week 1 (baseline)'} date={dateOfWeek(leftWeek)} depth={weekDepths[leftWeek]} />
        <StagePane week={activeWeek} label={`Week ${milestoneWeek ?? '?'}`} date={milestoneDate} depth={weekDepths[activeWeek]} />
      </div>

      <p className="text-[11px] font-mono text-muted">
        Optical depth estimate anchored to retaining-wall geometry, with no LiDAR. Volumes carry the confidence band shown in the volumetrics panel.
      </p>
    </section>
  );
}
