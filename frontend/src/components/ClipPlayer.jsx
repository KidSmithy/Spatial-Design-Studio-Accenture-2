import React, { useEffect, useState } from 'react';
import { Play, Loader2, ImageOff, AlertTriangle } from 'lucide-react';
import { api } from '../api';

// Shows a still frame; on click it asks the backend to cut a short clip of that camera at that date
// and plays it in place. Fills its parent, so the parent decides the size (for example aspect-video).
export default function ClipPlayer({ date, cameraId, poster, label }) {
  const [status, setStatus] = useState('idle'); // idle | loading | ready | error
  const [clip, setClip] = useState(null);
  const [error, setError] = useState(null);
  const [posterFailed, setPosterFailed] = useState(false);

  // A different date or camera is a different clip
  useEffect(() => {
    setStatus('idle');
    setClip(null);
    setError(null);
    setPosterFailed(false);
  }, [date, cameraId]);

  const load = async () => {
    setStatus('loading');
    setError(null);
    try {
      const result = await api(`/api/clip?date=${encodeURIComponent(date)}&camera_id=${encodeURIComponent(cameraId)}`);
      setClip(result);
      setStatus('ready');
    } catch (e) {
      setError(e);
      setStatus('error');
    }
  };

  if (status === 'ready' && clip) {
    return (
      <video
        key={clip.video_url}
        src={clip.video_url}
        poster={poster}
        controls
        autoPlay
        muted
        loop
        playsInline
        aria-label={`${label || cameraId} clip at ${clip.timestamp}`}
        className="absolute inset-0 w-full h-full object-cover bg-ink"
      />
    );
  }

  return (
    <div className="absolute inset-0 bg-ink">
      {poster && !posterFailed && (
        <img
          src={poster}
          alt={`${label || cameraId} frame on ${date}`}
          className="w-full h-full object-cover"
          onError={() => setPosterFailed(true)}
        />
      )}
      {posterFailed && (
        <div className="w-full h-full flex flex-col items-center justify-center text-canvas text-xs font-mono p-3 text-center">
          <ImageOff className="w-7 h-7 mb-2" />
          Frame could not be loaded
        </div>
      )}

      {status === 'idle' && (
        <button
          onClick={load}
          className="absolute inset-0 w-full h-full flex items-center justify-center group focus:outline-none"
          aria-label={`Play clip: ${label || cameraId}, ${date}`}
        >
          <span className="flex items-center gap-2 px-3.5 py-2 rounded-full bg-ink/80 text-white text-xs font-medium group-hover:bg-accent group-focus-visible:bg-accent transition">
            <Play className="w-4 h-4 fill-current" />
            Play clip
          </span>
        </button>
      )}

      {status === 'loading' && (
        <div className="absolute inset-0 bg-ink/70 flex flex-col items-center justify-center text-white text-xs font-mono gap-2 p-3 text-center">
          <Loader2 className="w-6 h-6 animate-spin" />
          Cutting the clip from the source video…
          <span className="text-white/70">The first play of a date can take about 10 s.</span>
        </div>
      )}

      {status === 'error' && (
        <div role="alert" className="absolute inset-0 bg-ink/85 flex flex-col items-center justify-center text-white text-xs gap-2 p-3 text-center">
          <AlertTriangle className="w-5 h-5 text-warn" />
          <span className="max-w-xs">{error.message}</span>
          <button onClick={load} className="px-3 py-1 rounded-full bg-accent text-white font-medium">
            Try again
          </button>
        </div>
      )}
    </div>
  );
}
