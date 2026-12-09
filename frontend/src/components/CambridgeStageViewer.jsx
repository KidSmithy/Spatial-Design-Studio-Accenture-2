import React, { useEffect, useState } from 'react';
import { Box } from 'lucide-react';
import CompareToggle from './CompareToggle';
import { resolveBackendUrl } from '../api';

// Cambridge has one 3D model per dashboard week (1..14), served from the bucket at models/cambridge/v3/weekN.glb.
const WEEKS = 14;
const modelUrl = (week) => resolveBackendUrl(`/media/models/cambridge/v3/week${week}.glb`);

function StagePane({ week, label, date }) {
  const [status, setStatus] = useState('loading'); // loading | ready | error
  const [el, setEl] = useState(null);
  const shownWeek = Math.min(Math.max(Number(week) || 1, 1), WEEKS);

  useEffect(() => {
    if (!el) return undefined;
    setStatus('loading');
    const onLoad = () => setStatus('ready');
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
        alt={`Illustrative 3D model of Cambridge Hall at demolition week ${shownWeek} of ${WEEKS}`}
        camera-controls=""
        loading="eager"
        touch-action="pan-y"
        shadow-intensity="0.6"
        style={{ width: '100%', height: '100%', backgroundColor: 'transparent' }}
      >
        <div slot="progress-bar" />
      </model-viewer>
      <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
        {label}{date ? ` · ${date}` : ''} · Model week {shownWeek} of {WEEKS}
      </span>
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

// Side-by-side demolition models: the week 1 baseline (intact building) next to the week selected above.
export default function CambridgeStageViewer({ milestoneDate, milestoneWeek, milestones = [], mode = 'week', previousMilestone }) {
  const [leftMode, setLeftMode] = useState('first'); // left pane: first week or the previous period
  const isMonth = mode === 'month';
  const dateOfWeek = (w) => milestones.find((m) => m.week === w)?.date;
  const current = Math.min(Math.max(Number(milestoneWeek) || 1, 1), WEEKS);
  const previousWeek = Number(previousMilestone?.week) || null;
  const previousDisabled = !previousWeek || previousWeek >= current;
  const showPrevious = leftMode === 'previous' && !previousDisabled;
  const leftWeek = showPrevious ? Math.max(1, Math.min(previousWeek, current - 1)) : 1;
  useEffect(() => {
    import('@google/model-viewer');
  }, []);

  return (
    <section aria-label="Demolition stage 3D model comparison" className="space-y-2.5 pt-2 border-t border-line">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Box className="w-4 h-4 text-accent" />
          <h3 className="text-xs font-mono font-semibold text-ink uppercase tracking-wider">Demolition Stage Model</h3>
        </div>
        <span className="text-[11px] font-mono text-muted">
          Drag to rotate, scroll to zoom. Red parts are already demolished.
        </span>
      </div>

      <CompareToggle value={leftMode} onChange={setLeftMode} previousDisabled={previousDisabled} firstLabel="First week" previousLabel={isMonth ? 'Month earlier' : 'Week earlier'} />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <StagePane week={leftWeek} label={showPrevious ? `Week ${leftWeek} (${isMonth ? 'month' : 'week'} earlier)` : 'Week 1 (baseline)'} date={dateOfWeek(leftWeek)} />
        <StagePane week={milestoneWeek} label={`Week ${milestoneWeek ?? '?'}`} date={milestoneDate} />
      </div>

      <p className="text-[11px] font-mono text-muted">
        Illustrative model fitted to site video. Hidden sides and rubble volumes are estimates.
      </p>
    </section>
  );
}
