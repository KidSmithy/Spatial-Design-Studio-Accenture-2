import React, { useEffect } from 'react';
import { X, ExternalLink, Calendar, Compass } from 'lucide-react';

export default function ImageLightboxModal({ isOpen, onClose, src, title, timestamp, note }) {
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen || !src) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title || 'Image preview'}
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/80 backdrop-blur-sm animate-fade-in"
      onClick={onClose}
    >
      <div
        className="relative bg-panel border border-line rounded-2xl shadow-2xl max-w-5xl w-full max-h-[92vh] flex flex-col overflow-hidden text-ink"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-line bg-canvas">
          <div className="flex items-center gap-2.5">
            <span className="p-1.5 rounded-lg bg-accent/10 text-accent">
              <Compass className="w-4 h-4" />
            </span>
            <div>
              <h3 className="text-sm font-semibold text-ink leading-tight">{title || 'Baseline Reference'}</h3>
              {timestamp && (
                <p className="text-[11px] text-muted font-mono flex items-center gap-1 mt-0.5">
                  <Calendar className="w-3 h-3 text-accent" />
                  {timestamp}
                </p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <a
              href={src}
              target="_blank"
              rel="noopener noreferrer"
              className="p-1.5 rounded-lg border border-line bg-panel text-muted hover:text-ink hover:bg-canvas transition"
              title="Open full size in new tab"
            >
              <ExternalLink className="w-4 h-4" />
            </a>
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg border border-line bg-panel text-muted hover:text-ink hover:bg-canvas transition"
              aria-label="Close image modal"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Image viewport */}
        <div className="relative flex-1 min-h-[300px] max-h-[72vh] bg-ink flex items-center justify-center overflow-auto p-2">
          <img
            src={src}
            alt={title || 'Enlarged reference view'}
            className="max-h-full max-w-full object-contain rounded select-none shadow-md"
          />
        </div>

        {/* Caption */}
        {note && (
          <div className="px-5 py-3 border-t border-line bg-canvas text-xs text-muted leading-relaxed font-sans">
            {note}
          </div>
        )}
      </div>
    </div>
  );
}
