import React from 'react';
import { VideoOff } from 'lucide-react';

export default function CameraOfflinePlaceholder({
  cameraLabel = 'Camera',
  date,
  detail,
  error,
}) {
  return (
    <div className="relative w-full h-full bg-ink flex flex-col items-center justify-center p-6 text-center select-none overflow-hidden border border-line/30">
      {/* CCTV Technical Corner Reticles */}
      <div className="absolute top-2 left-2 w-3 h-3 border-t-2 border-l-2 border-white/20 pointer-events-none" />
      <div className="absolute top-2 right-2 w-3 h-3 border-t-2 border-r-2 border-white/20 pointer-events-none" />
      <div className="absolute bottom-2 left-2 w-3 h-3 border-b-2 border-l-2 border-white/20 pointer-events-none" />
      <div className="absolute bottom-2 right-2 w-3 h-3 border-b-2 border-r-2 border-white/20 pointer-events-none" />

      {/* Top Signal Indicator */}
      <div className="absolute top-3 left-3 flex items-center gap-1.5 px-2 py-0.5 rounded bg-black/60 border border-white/10 text-[10px] font-mono text-critical uppercase font-bold tracking-wider">
        <span className="w-1.5 h-1.5 rounded-full bg-critical animate-pulse" />
        NO SIGNAL
      </div>

      {date && (
        <div className="absolute top-3 right-3 px-2 py-0.5 rounded bg-black/60 border border-white/10 text-[10px] font-mono text-stone-400">
          {date}
        </div>
      )}

      {/* Center Icon & Offline Messaging */}
      <div className="max-w-sm flex flex-col items-center z-10 space-y-2">
        <div className="w-12 h-12 rounded-full bg-critical/10 border border-critical/30 flex items-center justify-center mb-1">
          <VideoOff className="w-6 h-6 text-critical" />
        </div>
        <p className="text-sm font-bold font-mono tracking-widest text-critical uppercase">
          CAMERA OFFLINE
        </p>
        <p className="text-xs font-mono font-semibold text-white/90">
          {cameraLabel}
        </p>
        {(detail || error) && (
          <p className="text-[11px] font-mono text-stone-400 leading-relaxed max-w-xs mt-1">
            {detail || error}
          </p>
        )}
      </div>
    </div>
  );
}
