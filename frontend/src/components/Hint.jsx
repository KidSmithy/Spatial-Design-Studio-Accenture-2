import React from 'react';
import { MousePointerClick } from 'lucide-react';

// A visible "what can I click?" hint, placed next to the thing it explains
export default function Hint({ children, className = '' }) {
  return (
    <p className={`inline-flex items-center gap-2 rounded-full bg-accent/10 px-3.5 py-1.5 text-sm font-semibold text-accent-ink ${className}`}>
      <MousePointerClick className="w-4 h-4 shrink-0" aria-hidden="true" />
      {children}
    </p>
  );
}
