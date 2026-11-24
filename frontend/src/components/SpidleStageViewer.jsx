import React, { useEffect, useRef, useState } from 'react';
import { Box, Loader2 } from 'lucide-react';
import { SPIDLE_STAGES, nearestSpidleStage } from '../constants/spidleStages';

// The removed parts are many stacked translucent faces (walls, floors, room walls). At the files' own
// opacity (0.35) they add up to a near solid block that hides what is still standing, so the viewer lowers it.
const REMOVED_OPACITY = 0.12;

// Interactive 3D model for the week chosen in the week picker at the top of the page: the stage model
// whose approximate date is closest to that week's date. Red translucent parts are already demolished.
export default function SpidleStageViewer({ milestoneDate, milestoneWeek }) {
  const [status, setStatus] = useState('loading'); // loading | ready | error
  const viewerRef = useRef(null);
  const stage = nearestSpidleStage(milestoneDate);
  const current = SPIDLE_STAGES.find((s) => s.stage === stage) || SPIDLE_STAGES[0];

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
          alt={`Illustrative 3D model of Spidle Hall for the week of ${milestoneDate}`}
          camera-controls=""
          touch-action="pan-y"
          shadow-intensity="0.6"
          style={{ width: '100%', height: '100%', backgroundColor: 'transparent' }}
        >
          {/* Replaces the built-in loading bar, which stayed visible after load; the panel shows its own state */}
          <div slot="progress-bar" />
        </model-viewer>

        <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
          {milestoneWeek ? `Week ${milestoneWeek} · ` : ''}{milestoneDate} · model from approx. {current.date}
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
    </section>
  );
}
