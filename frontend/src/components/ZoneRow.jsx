import React, { useEffect, useState } from 'react';
import { Camera, ChevronRight } from 'lucide-react';
import { FOCUS, StatusPill, clearedFigure, latestFrame, zoneBorder } from './ZoneCard';

// One zone as a single row on the all-sites page: photo, status, why, and the cleared figure. The whole row opens
// the evidence dialog, where the camera views, clip, weeks and per-camera table are.
export default function ZoneRow({ v, data, selected, onOpen }) {
  const { zone } = v;
  const frame = latestFrame(v, data);
  const [photoFailed, setPhotoFailed] = useState(false);
  useEffect(() => setPhotoFailed(false), [frame && frame.frame_url]);
  const figure = clearedFigure(v, data);

  return (
    <button
      type="button"
      id={`zone-${zone.id}`}
      onClick={(e) => onOpen(zone.id, 'pct', null, e.currentTarget)}
      className={`scroll-mt-40 w-full text-left bg-panel border rounded-xl overflow-hidden flex items-stretch shadow-sm hover:border-accent transition ${zoneBorder(v)} ${
        selected ? 'ring-2 ring-accent-ink ring-offset-2 ring-offset-canvas' : ''
      } ${FOCUS}`}
    >
      <span className="w-28 sm:w-36 shrink-0 aspect-video self-center bg-ink flex items-center justify-center overflow-hidden">
        {frame && !photoFailed ? (
          <img src={frame.frame_url} alt="" onError={() => setPhotoFailed(true)} className="w-full h-full object-cover" />
        ) : (
          <Camera className="w-5 h-5 text-white" aria-hidden="true" />
        )}
      </span>
      {/* Side by side from sm up; on a phone the figure goes under the reason */}
      <span className="flex-1 min-w-0 px-3 py-2 flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-3">
        <span className="flex-1 min-w-0 flex flex-col gap-1">
          <span className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-bold text-ink tracking-wide uppercase">{zone.label}</span>
            <StatusPill v={v} />
          </span>
          <span className="text-sm text-ink sm:truncate">{v.reason}</span>
        </span>
        <span className="sm:shrink-0 flex flex-col sm:items-end sm:text-right">
          {figure.kind === 'none' ? (
            <span className="text-sm font-bold text-ink">{figure.text}</span>
          ) : (
            <span className={`flex items-baseline gap-1.5 sm:justify-end ${v.kind === 'stale' ? 'text-muted-ink' : 'text-ink'}`}>
              <span className="text-xl font-bold tabular-nums">{figure.text}</span>
              <span className="text-sm font-semibold">cleared</span>
            </span>
          )}
          <span className="text-[11px] font-mono text-muted-ink">
            {figure.kind === 'none' ? figure.sub : `since baseline · ${figure.sub}`}
          </span>
        </span>
      </span>
      <span className="shrink-0 pr-3 flex items-center text-muted-ink">
        <ChevronRight className="w-5 h-5" aria-hidden="true" />
        <span className="sr-only">Open camera views and clip.</span>
      </span>
    </button>
  );
}
