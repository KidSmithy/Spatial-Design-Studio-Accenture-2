import React from 'react';
import { FOCUS } from './ZoneCard';

// Small "i" that shows the full explanation on hover or keyboard focus.
// Used on the Site Overview rows and the zone Overview cards.
export default function InfoTip({ text, dark = false }) {
  return (
    <span className="relative group inline-flex shrink-0">
      <span
        tabIndex={0}
        role="img"
        aria-label={text}
        className={`w-[22px] h-[22px] rounded-full border text-xs font-bold flex items-center justify-center cursor-help ${
          dark ? 'border-white/25 text-white/75' : 'border-line bg-panel text-muted'
        } ${FOCUS}`}
      >
        i
      </span>
      <span
        role="tooltip"
        className="pointer-events-none absolute right-0 top-7 z-20 hidden w-64 rounded-xl bg-ink px-3 py-2.5 text-xs font-medium leading-relaxed text-white group-hover:block group-focus-within:block"
      >
        {text}
      </span>
    </span>
  );
}
