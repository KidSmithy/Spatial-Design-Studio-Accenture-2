import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';

// The Lead RTO's flags on the Insights trend card (real rows from Supabase: GET /api/sites/{zone}/flags).
// A flag is placed on the weekly check with the same date (flag.week_date), so only flags on weeks the
// timeline has are shown. Statuses set in the Telegram bot appear here within POLL_MS.
// The old per-week payment checks stay off this page, as in the bot.

const POLL_MS = 15000;
const HIDDEN_TYPES = ['payment_mismatch'];

const TYPE_LABEL = {
  velocity: 'Progress rate',
  obstruction: 'Camera view blocked',
  low_confidence: 'Low AI confidence',
  site_report: 'Reported on site',
  debris: 'Debris',
  dispute: 'Disputed reading',
};

// Theme colours (tailwind.config.js): critical = open, warn = deferred / disputed, positive = resolved
const COLOR = { open: '#B93829', resolved: '#3F7A55', other: '#E39B2D' };
export const flagColor = (f) => COLOR[f.status] || COLOR.other;

const STATUS = {
  open: { word: 'Open', pill: 'bg-critical/10 text-critical' },
  acknowledged: { word: 'Acknowledged', pill: 'bg-warn/15 text-warn-ink' },
  disputed: { word: 'Disputed', pill: 'bg-warn/15 text-warn-ink' },
  deferred: { word: 'Deferred', pill: 'bg-warn/15 text-warn-ink' },
  resolved: { word: 'Resolved', pill: 'bg-positive/10 text-positive-ink' },
};

function shortDate(iso) {
  if (!iso) return '';
  const d = new Date(`${String(iso).slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

/** The site's flags, refreshed every 15 s so bot actions show up. */
export function useSiteFlags(zone) {
  const [flags, setFlags] = useState({ data: [], error: null });
  const load = useCallback(async () => {
    if (!zone) return;
    try {
      const rows = await api(`/api/sites/${encodeURIComponent(zone)}/flags?include_resolved=true`);
      setFlags({ data: rows.filter((f) => !HIDDEN_TYPES.includes(f.type) && f.week_date), error: null });
    } catch (error) {
      setFlags((prev) => ({ data: prev.data, error }));
    }
  }, [zone]);
  useEffect(() => {
    load();
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, [load]);
  return flags;
}

/** "by hanah · 8 Dec" (or "automatically" for the system), for any status but open. */
function changedBy(f) {
  if (f.status === 'open') return null;
  const by = !f.status_changed_by ? null : f.status_changed_by === 'system' ? 'automatically' : `by ${f.status_changed_by}`;
  return [by, f.status_changed_at && shortDate(f.status_changed_at)].filter(Boolean).join(' · ');
}

/** The RTO's own words for the current status. */
function reason(f) {
  return { resolved: f.resolution_note, deferred: f.defer_reason, disputed: f.dispute_reason }[f.status] || null;
}

function FlagItem({ f }) {
  const s = STATUS[f.status] || STATUS.acknowledged;
  const who = changedBy(f);
  const note = reason(f);
  return (
    <li className="flex gap-3 rounded-2xl bg-canvas px-4 py-3">
      <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: flagColor(f) }} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3">
          <p className="text-sm font-bold text-ink">{TYPE_LABEL[f.type] || f.type}</p>
          <p className="text-xs text-muted tabular-nums">
            #{f.id} · Week {f.week} · {shortDate(f.week_date)}
          </p>
        </div>
        <p className="mt-0.5 text-xs leading-relaxed text-muted">{f.message}</p>
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
          <span className={`rounded-full px-2.5 py-0.5 font-bold ${s.pill}`}>
            {s.word}
            {f.status === 'deferred' && f.deferred_until ? ` until ${shortDate(f.deferred_until)}` : ''}
          </span>
          {who && <span className="text-muted-ink">{who}</span>}
          {f.status === 'disputed' && f.corrected_value != null && (
            <span className="text-muted-ink">· RTO's figure {f.corrected_value}%</span>
          )}
        </div>
        {note && <p className="mt-1.5 text-xs italic text-muted-ink">“{note}”</p>}
      </div>
    </li>
  );
}

/** "Flagged on site" card at the top of Insights: the flags on the weeks in this period. */
export function FlagList({ flags, dates, error, className = '' }) {
  const shown = flags
    .filter((f) => dates.includes(f.week_date))
    .sort((a, b) => b.week_date.localeCompare(a.week_date) || a.id - b.id);
  const open = shown.filter((f) => f.status !== 'resolved').length;
  return (
    <section aria-label="Flagged on site" className={className}>
      <div className="flex items-center justify-between gap-3">
        <p className="text-[13px] font-semibold text-muted">
          Flagged on site
          {shown.length > 0 && (
            <span className={`ml-2 rounded-full px-2 py-0.5 text-xs font-bold ${open ? 'bg-critical/10 text-critical' : 'bg-positive/10 text-positive-ink'}`}>
              {open ? `${open} open` : 'all resolved'}
              {shown.length > open && open ? ` · ${shown.length - open} resolved` : ''}
            </span>
          )}
        </p>
        <span className="flex items-center gap-1.5 text-xs text-muted" title="Updates every 15 seconds from the Lead RTO's Telegram bot">
          <span className="h-1.5 w-1.5 rounded-full bg-positive" aria-hidden="true" />
          Live from Telegram
        </span>
      </div>
      {error && flags.length === 0 ? (
        <p className="mt-3 text-xs text-muted">Flags unavailable: {error.message}</p>
      ) : shown.length === 0 ? (
        <p className="mt-2 text-sm text-muted">No flags for this period.</p>
      ) : (
        <ul className="mt-3 grid grid-cols-1 gap-2 lg:grid-cols-2">
          {shown.map((f) => (
            <FlagItem key={f.id} f={f} />
          ))}
        </ul>
      )}
    </section>
  );
}
