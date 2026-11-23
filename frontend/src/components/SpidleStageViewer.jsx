import React, { useEffect, useRef, useState } from 'react';
import { Box, Loader2 } from 'lucide-react';
import { SPIDLE_STAGES, nearestSpidleStage } from '../constants/spidleStages';

// The removed parts are many stacked translucent faces (walls, floors, room walls). At the files' own
// opacity (0.35) they add up to a near solid block that hides what is still standing, so the viewer lowers it.
const REMOVED_OPACITY = 0.12;

// Interactive 3D model of one Spidle demolition stage. Opens on the stage closest to the milestone date
// and lets the user step through stages 1 to 8. Red translucent parts are already demolished.
export default function SpidleStageViewer({ milestoneDate }) {
  const [stage, setStage] = useState(() => nearestSpidleStage(milestoneDate));
  const [status, setStatus] = useState('loading'); // loading | ready | error
  const viewerRef = useRef(null);
  const current = SPIDLE_STAGES.find((s) => s.stage === stage) || SPIDLE_STAGES[0];

  // A different milestone opens on its own closest stage
  useEffect(() => {
    setStage(nearestSpidleStage(milestoneDate));
  }, [milestoneDate]);

  // Load the viewer (and its 3D library) only when this panel is shown
  useEffect(() => {
    import('@google/model-viewer');
  }, []);

  useEffect(() => {
    const el = viewerRef.current;
    if (!el) return undefined;
    setStatus('loading');
    const onLoad = () => {
      // Only the removed parts use a blended (see-through) material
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
  }, [stage]);

  return (
    <section aria-label="Demolition stage 3D model" className="space-y-2.5 pt-2 border-t border-line">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Box className="w-4 h-4 text-accent" />
          <h3 className="text-xs font-mono font-semibold text-ink uppercase tracking-wider">
            Demolition Stage Model
          </h3>
        </div>
        <span className="text-[11px] font-mono text-muted">
          Drag to rotate, scroll to zoom. Red parts are already demolished.
        </span>
      </div>

      <div className="relative aspect-video rounded-lg overflow-hidden bg-canvas border border-line">
        {/* React 18 sets props on custom elements as attributes, so style is used here and not className */}
        <model-viewer
          ref={viewerRef}
          src={current.url}
          alt={`Illustrative 3D model of Spidle Hall at demolition stage ${current.stage} of 8`}
          camera-controls=""
          touch-action="pan-y"
          shadow-intensity="0.6"
          style={{ width: '100%', height: '100%', backgroundColor: 'transparent' }}
        >
          {/* Replaces the built-in loading bar, which stayed visible after load; the panel shows its own state */}
          <div slot="progress-bar" />
        </model-viewer>

        <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
          Stage {current.stage} of {SPIDLE_STAGES.length} · approx. date {current.date}
        </span>
        <span className="absolute top-2 right-2 bg-accent/90 text-white text-[10px] font-mono px-2 py-0.5 rounded font-bold pointer-events-none">
          Estimated demolished: {current.percent}%
        </span>

        {status === 'loading' && (
          <div role="status" className="absolute inset-0 flex items-center justify-center gap-2 text-xs font-mono text-muted pointer-events-none">
            <Loader2 className="w-4 h-4 animate-spin" /> Loading model…
          </div>
        )}
        {status === 'error' && (
          <div role="alert" className="absolute inset-0 flex items-center justify-center text-xs font-mono text-muted bg-canvas">
            Model unavailable
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Choose demolition stage">
        {SPIDLE_STAGES.map((s) => (
          <button
            key={s.stage}
            type="button"
            onClick={() => setStage(s.stage)}
            aria-pressed={s.stage === stage}
            aria-label={`Show stage ${s.stage}`}
            className={`w-8 h-8 rounded border text-xs font-mono font-semibold transition ${
              s.stage === stage
                ? 'bg-accent text-white border-accent'
                : 'bg-canvas text-ink border-line hover:bg-line'
            }`}
          >
            {s.stage}
          </button>
        ))}
        <span className="text-[11px] font-mono text-muted ml-1">
          Opened on the stage closest to {milestoneDate}
        </span>
      </div>

      <p className="text-[11px] font-mono text-muted">
        Illustrative model. Demolition stage and percentage estimated from site video, not measured.
      </p>
    </section>
  );
}
