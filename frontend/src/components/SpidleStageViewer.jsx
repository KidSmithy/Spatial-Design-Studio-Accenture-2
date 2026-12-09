import React, { useEffect, useState } from 'react';
import { Box } from 'lucide-react';
import CompareToggle from './CompareToggle';
import { SPIDLE_STAGES, nearestSpidleStage } from '../constants/spidleStages';

// Spidle has 8 stage models, served from the bucket at models/spidle/stageN.glb.
const STAGE_COUNT = SPIDLE_STAGES.length;
const stageInfo = (stage) => SPIDLE_STAGES.find((s) => s.stage === Number(stage)) || SPIDLE_STAGES[0];

function StagePane({ stage, label }) {
  const [status, setStatus] = useState('loading'); // loading | ready | error
  const [el, setEl] = useState(null);
  const info = stageInfo(stage);

  useEffect(() => {
    if (!el) return undefined;
    setStatus('loading');
    const onLoad = () => {
      // Spidle's removed parts are many stacked see-through faces at 0.35 opacity, which hide the
      // standing building. Lower them the same way the main ModelViewer does.
      const mats = el.model?.materials;
      if (Array.isArray(mats)) {
        for (const m of mats) {
          const pbr = m.pbrMetallicRoughness;
          const color = pbr?.baseColorFactor;
          if (color && color[3] < 1 && color[0] > color[1] && color[0] > color[2]) {
            pbr.setBaseColorFactor([color[0], color[1], color[2], 0.12]);
          }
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
  }, [el, info.stage]);

  return (
    <div className="relative aspect-video rounded-lg overflow-hidden bg-canvas border border-line">
      <model-viewer
        ref={setEl}
        src={info.url}
        alt={`Illustrative 3D model of Spidle Hall at demolition stage ${info.stage} of ${STAGE_COUNT}`}
        camera-controls=""
        loading="eager"
        touch-action="pan-y"
        shadow-intensity="0.6"
        style={{ width: '100%', height: '100%', backgroundColor: 'transparent' }}
      >
        <div slot="progress-bar" />
      </model-viewer>
      <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
        {label} · {info.date} · Model stage {info.stage} of {STAGE_COUNT}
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

// Side-by-side demolition models: stage 1 (intact building) next to the stage closest to the milestone date.
export default function SpidleStageViewer({ milestoneDate, mode = 'week', previousMilestone }) {
  useEffect(() => {
    import('@google/model-viewer');
  }, []);

  const isMonth = mode === 'month';
  const [leftMode, setLeftMode] = useState('first'); // left pane: first stage or the stage for the previous period
  const stage = nearestSpidleStage(milestoneDate);
  // In month view compare against the check about a month earlier; otherwise the one a week earlier.
  const fallbackDays = isMonth ? 30 : 7;
  const earlierDate = previousMilestone?.date
    || (Number.isNaN(Date.parse(milestoneDate)) ? null : new Date(Date.parse(milestoneDate) - fallbackDays * 86400000).toISOString().slice(0, 10));
  const previousStage = earlierDate ? nearestSpidleStage(earlierDate) : 1;
  const previousDisabled = previousStage >= stage;
  const showPrevious = leftMode === 'previous' && !previousDisabled;
  const leftStage = showPrevious ? previousStage : 1;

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

      <CompareToggle value={leftMode} onChange={setLeftMode} previousDisabled={previousDisabled} firstLabel="First stage" previousLabel={isMonth ? 'Month earlier' : 'Week earlier'} />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <StagePane stage={leftStage} label={showPrevious ? `Stage ${leftStage} (${isMonth ? 'month' : 'week'} earlier)` : 'Stage 1 (baseline)'} />
        <StagePane stage={stage} label={`Stage ${stage}`} />
      </div>

      <p className="text-[11px] font-mono text-muted">
        Illustrative model fitted to site video. Hidden sides and rubble volumes are estimates.
      </p>
    </section>
  );
}
