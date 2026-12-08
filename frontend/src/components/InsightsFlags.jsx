import React, { useCallback, useEffect, useState } from 'react';
import { Camera } from 'lucide-react';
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

// Marker colours on the trend chart (same reds/ambers as the chart's own event dots)
export const FLAG_COLOR = { resolved: '#2F8F5B', open: '#B93829' };
export const flagColor = (f) => FLAG_COLOR[f.status] || '#E39B2D';

const PILL = {
  open: 'bg-[#B93829]/10 text-[#B93829]',
  acknowledged: 'bg-[#E39B2D]/15 text-[#8A5A0F]',
  disputed: 'bg-[#E39B2D]/15 text-[#8A5A0F]',
  deferred: 'bg-[#E39B2D]/15 text-[#8A5A0F]',
  resolved: 'bg-[#2F8F5B]/12 text-[#2F8F5B]',
};
const STATUS_WORD = { open: 'Open', acknowledged: 'Acknowledged', disputed: 'Disputed', deferred: 'Deferred', resolved: 'Resolved' };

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

function who(f) {
  const by = f.status_changed_by;
  if (!by || f.status === 'open') return '';
  return by === 'system' ? ' automatically' : ` by ${by}`;
}

// The RTO's own words for the current status (shown in quotes)
function detail(f) {
  if (f.status === 'resolved') return f.resolution_note;
  if (f.status === 'deferred') return f.defer_reason;
  if (f.status === 'disputed') return f.dispute_reason;
  return null;
}

/** "Flagged on site" list under the trend chart: the flags on the weeks in this period. */
export function FlagList({ flags, dates, error }) {
  const shown = flags
    .filter((f) => dates.includes(f.week_date))
    .sort((a, b) => b.week_date.localeCompare(a.week_date) || a.id - b.id);
  if (error && flags.length === 0) return <p className="mt-3 text-xs text-muted">Flags unavailable: {error.message}</p>;
  if (shown.length === 0) return <p className="mt-3 text-xs text-muted">No flags on site this period.</p>;
  return (
    <div className="mt-4 border-t border-line pt-3">
      <p className="text-[13px] font-semibold text-muted">Flagged on site this period</p>
      <ul className="mt-2 divide-y divide-line">
        {shown.map((f) => {
          const note = detail(f);
          return (
            <li key={f.id} className="py-2.5 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${PILL[f.status] || PILL.acknowledged}`}>
                  {STATUS_WORD[f.status] || f.status}
                </span>
                <span className="font-semibold">
                  #{f.id} {TYPE_LABEL[f.type] || f.type}
                </span>
                <span className="text-xs text-muted">
                  Week {f.week} · {shortDate(f.week_date)}
                </span>
                {f.photo_count > 0 && (
                  <span className="inline-flex items-center gap-1 text-xs text-muted">
                    <Camera className="w-3.5 h-3.5" aria-hidden="true" />
                    {f.photo_count}
                  </span>
                )}
              </div>
              <p className="mt-1 text-xs text-muted">{f.message}</p>
              {f.status !== 'open' && (
                <p className="mt-1 text-xs">
                  <span className="font-semibold">
                    {STATUS_WORD[f.status]}
                    {f.status === 'deferred' && f.deferred_until ? ` until ${shortDate(f.deferred_until)}` : ''}
                    {who(f)}
                    {f.status_changed_at ? `, ${shortDate(f.status_changed_at)}` : ''}
                  </span>
                  {f.status === 'disputed' && f.corrected_value != null && (
                    <span className="text-muted"> · RTO's figure {f.corrected_value}%</span>
                  )}
                  {note ? <span className="text-muted"> · “{note}”</span> : null}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      <p className="mt-1 text-xs text-muted">From the Lead RTO's Telegram bot; updates every 15 seconds.</p>
    </div>
  );
}
