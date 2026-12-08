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
  resolved: { word: 'Resolved on site', pill: 'bg-positive/10 text-positive-ink' },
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

/** "by Lead RTO · 8 Dec" (or "automatically" for the system), for any status but open. People are shown by
 *  their role, not their name: only whitelisted Lead RTOs can change a flag. */
function changedBy(f) {
  if (f.status === 'open') return null;
  const by = !f.status_changed_by ? null : f.status_changed_by === 'system' ? 'automatically' : 'by Lead RTO';
  return [by, f.status_changed_at && shortDate(f.status_changed_at)].filter(Boolean).join(' · ');
}

/** The RTO's own words for the current status. */
function reason(f) {
  return { resolved: f.resolution_note, deferred: f.defer_reason, disputed: f.dispute_reason }[f.status] || null;
}

/**
 * The Lead RTO's site check of this week (milestone.site_check from /api/timeline). Verified: one green line.
 * Disputed: the RTO's site assessment against the AI's reading, the reason and the photo. Nothing when unchecked.
 */
export function SiteCheckStrip({ check, week }) {
  if (!check) return null;
  const when = shortDate(check.created_at);
  if (check.decision === 'verified') {
    return (
      <div className="mt-4 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-2xl border border-positive/30 bg-positive/5 px-4 py-2.5 text-sm">
        <span className="h-2 w-2 shrink-0 rounded-full bg-positive" aria-hidden="true" />
        <span className="font-semibold text-ink">Site check</span>
        <span className="rounded-full bg-positive/10 px-2 py-0.5 text-xs font-bold text-positive-ink">Verified on site</span>
        <span className="text-xs text-muted-ink">
          by Lead RTO · {when} · {check.metric_label} {check.ai_value}% matches the site
        </span>
      </div>
    );
  }
  return (
    <div className="mt-4 flex gap-3 rounded-2xl border border-warn/40 bg-warn/5 px-4 py-3">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <span className="h-2 w-2 shrink-0 rounded-full bg-warn" aria-hidden="true" />
          <span className="font-semibold text-ink">Site check · Week {week}</span>
          <span className="rounded-full bg-warn/15 px-2 py-0.5 text-xs font-bold text-warn-ink">Disputed on site</span>
          <span className="text-xs text-muted-ink">by Lead RTO · {when}</span>
        </div>
        <p className="mt-1.5 pl-4 text-sm">
          {check.metric_label}: <span className="font-bold">{check.rto_value}%</span>{' '}
          <span className="text-muted">Lead RTO site assessment · AI read {check.ai_value}%</span>
        </p>
        {check.reason && <p className="mt-0.5 pl-4 text-xs italic text-muted-ink">“{check.reason}”</p>}
        <p className="mt-1 pl-4 text-xs text-muted">This week's figures and the monthly claim use the site assessment.</p>
      </div>
      {check.photo_url && (
        <a href={check.photo_url} target="_blank" rel="noreferrer" className="shrink-0" title="Open the site photo">
          <img src={check.photo_url} alt="Site photo from the Lead RTO" className="h-20 w-28 rounded-xl object-cover" />
        </a>
      )}
    </div>
  );
}

/**
 * Compact "Flagged issues" strip inside "What changed": one line per flag in this period. Renders
 * nothing when the period has no flags, so it takes no space. The full message is the row's tooltip.
 */
export function FlagStrip({ flags, dates }) {
  const shown = flags
    .filter((f) => dates.includes(f.week_date))
    .sort((a, b) => b.week_date.localeCompare(a.week_date) || a.id - b.id);
  if (shown.length === 0) return null;
  return (
    <div className="mt-4 rounded-2xl border border-line px-4 py-2" aria-label="Flagged issues">
      <div className="flex items-center justify-between gap-3 text-xs">
        <span className="font-semibold text-muted">Flagged issues</span>
        <span className="flex items-center gap-1.5 text-muted" title="Updates every 15 seconds from the Lead RTO's Telegram bot">
          <span className="h-1.5 w-1.5 rounded-full bg-positive" aria-hidden="true" />
          Live from Telegram
        </span>
      </div>
      <ul className="divide-y divide-line">
        {shown.map((f) => {
          const s = STATUS[f.status] || STATUS.acknowledged;
          const who = changedBy(f);
          const note = reason(f);
          return (
            <li key={f.id} className="py-2">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: flagColor(f) }} aria-hidden="true" />
                <span className="font-semibold text-ink">{TYPE_LABEL[f.type] || f.type}</span>
                <span className="text-xs text-muted">#{f.id}</span>
                <span className={`rounded-full px-2 py-0.5 text-xs font-bold ${s.pill}`}>
                  {s.word}
                  {f.status === 'deferred' && f.deferred_until ? ` until ${shortDate(f.deferred_until)}` : ''}
                </span>
                {who && <span className="text-xs text-muted-ink">{who}</span>}
                {note && <span className="min-w-0 truncate text-xs italic text-muted-ink">“{note}”</span>}
              </div>
              {/* What the system measured (e.g. the confidence and its main reason); one line, full text on hover */}
              <p className="mt-0.5 truncate pl-4 text-xs text-muted" title={f.message}>
                {f.message}
              </p>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

