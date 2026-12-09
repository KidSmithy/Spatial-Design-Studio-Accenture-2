import React from 'react';

// Which model sits in the left pane of a side-by-side comparison: the first week of the zone (baseline)
// or the period before the one selected (previous week, or previous month in month view).
// Shared by the Insights stage viewers.
export default function CompareToggle({ value, onChange, previousDisabled = false, firstLabel = 'First week', previousLabel = 'Previous week' }) {
  const options = [
    { id: 'first', label: firstLabel },
    { id: 'previous', label: previousLabel, disabled: previousDisabled },
  ];
  return (
    <div role="radiogroup" aria-label="Compare the selected period with" className="flex flex-wrap items-center gap-2">
      <span className="text-[11px] font-mono text-muted">Compare with</span>
      <div className="inline-flex rounded-full bg-canvas border border-line p-0.5">
        {options.map((o) => {
          const active = value === o.id && !o.disabled;
          return (
            <button
              key={o.id}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={o.disabled}
              onClick={() => onChange(o.id)}
              className={`rounded-full px-3 py-1 text-[11px] font-mono font-semibold transition disabled:opacity-40 disabled:cursor-not-allowed ${
                active ? 'bg-ink text-white' : 'text-muted hover:text-ink'
              }`}
            >
              {o.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}