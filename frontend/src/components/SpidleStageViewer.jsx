import React, { useEffect, useState } from 'react';
import { Box } from 'lucide-react';
import { SPIDLE_STAGES, nearestSpidleStage } from '../constants/spidleStages';

// The removed parts are many stacked translucent faces; lowering their opacity keeps what is still standing visible.
const REMOVED_OPACITY = 0.12;

function StagePane({ stage, label, date }) {
  const [status, setStatus] = useState('loading'); // loading | ready | error
  const [el, setEl] = useState(null);
  const current = SPIDLE_STAGES.find((s) => s.stage === stage) || SPIDLE_STAGES[0];

  useEffect(() => {
    if (!el) return undefined;
    setStatus('loading');
    const onLoad = () => {
      for (const m of el.model?.materials || []) {
        if (m.getAlphaMode() === 'BLEND') {
          const [r, g, b] = m.pbrMetallicRoughness.baseColorFactor;
          m.pbrMetallicRoughness.setBaseColorFactor([r, g, b, REMOVED_OPACITY]);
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
  }, [el, stage]);

  return (
    <div className="relative aspect-video rounded-lg overflow-hidden bg-canvas border border-line">
      <model-viewer
        ref={setEl}
        src={current.url}
        alt={`Illustrative 3D model of Spidle Hall at demolition stage ${current.stage} of 8`}
        camera-controls=""
        touch-action="pan-y"
        shadow-intensity="0.6"
        style={{ width: '100%', height: '100%', backgroundColor: 'transparent' }}
      >
        <div slot="progress-bar" />
      </model-viewer>
      <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
        {label}{date ? ` · ${date}` : ''} · Model stage {current.stage} of {SPIDLE_STAGES.length}
      </span>
      <span className="absolute top-2 right-2 bg-accent/90 text-white text-[10px] font-mono px-2 py-0.5 rounded font-bold pointer-events-none">
        Demolished: {current.percent}%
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

// Side-by-side demolition models: the week 1 baseline (always stage 1) next to the stage closest to the
// week selected above.
export default function SpidleStageViewer({ milestoneDate, milestoneWeek, baselineDate }) {
  const selected = nearestSpidleStage(milestoneDate);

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

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <StagePane stage={SPIDLE_STAGES[0].stage} label="Week 1 (baseline)" date={baselineDate} />
        <StagePane stage={selected} label={`Week ${milestoneWeek ?? '?'}`} date={milestoneDate} />
      </div>

      <p className="text-[11px] font-mono text-muted">
        Illustrative model. Demolition stage and percentage estimated from site video, not measured.
      </p>
    </section>
  );
}
