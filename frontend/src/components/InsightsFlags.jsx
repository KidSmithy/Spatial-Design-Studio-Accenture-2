import React, { useCallback, useEffect, useState } from 'react';
import { Camera, HardHat } from 'lucide-react';
import { api } from '../api';
import { formatSgd } from '../paymentModel';

// "Lead RTO on site" on Insights (OnSitePanel): the Lead RTO's on-site report (site check with photo and
// comment) beside the AI camera flags. Site checks come from /api/timeline (site_checks), flags from
// /api/sites/{zone}/flags; both are written by the Telegram bot.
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

function dateTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : `${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}, ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`;
}

const monthWord = (key) => new Date(`${key}-01T00:00:00`).toLocaleDateString('en-GB', { month: 'long' });

/** The month's claim: total_sgd uses the site figure, ai_total_sgd the AI's reading (set when disputed). */
function useClaimImpact(zone, month, key) {
  const [claim, setClaim] = useState(null);
  useEffect(() => {
    let live = true;
    setClaim(null);
    if (!zone || !month || !key) return undefined;
    api(`/api/sites/${encodeURIComponent(zone)}/claim?month=${month}`).then(
      (c) => live && setClaim(c),
      () => {},
    );
    return () => {
      live = false;
    };
  }, [zone, month, key]);
  return claim;
}

function SectionLabel({ children, count }) {
  return (
    <p className="text-xs font-semibold text-accent-ink">
      {children}
      {count != null && <span className="ml-1.5 rounded-full bg-accent/15 px-2 py-0.5 text-[11px] font-bold text-accent-ink">{count}</span>}
    </p>
  );
}

/** One site check: verified (a green line) or disputed (photo, both figures, comment, payment change). */
function SiteCheckReport({ zone, week, date, check }) {
  const claim = useClaimImpact(zone, check.decision === 'disputed' ? date.slice(0, 7) : null, check.created_at);
  if (check.decision === 'verified') {
    return (
      <div className="rounded-xl bg-accent/10 p-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="rounded-full bg-positive/10 px-2 py-0.5 text-xs font-bold text-positive-ink">Verified on site</span>
          <span className="text-xs text-muted-ink">Week {week} · by Lead RTO · {dateTime(check.created_at)}</span>
        </div>
        <p className="mt-2 text-sm">
          {check.metric_label} <span className="font-bold">{check.ai_value}%</span> matches what the Lead RTO saw on site.
        </p>
      </div>
    );
  }
  const drop = claim && claim.ai_total_sgd != null ? claim.total_sgd - claim.ai_total_sgd : null;
  return (
    <div className="rounded-xl bg-accent/10 p-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="rounded-full bg-warn/15 px-2 py-0.5 text-xs font-bold text-warn-ink">Disputed on site</span>
        <span className="text-xs text-muted-ink">Week {week} · by Lead RTO · {dateTime(check.created_at)}</span>
      </div>
      <div className="mt-3 flex flex-col gap-4 sm:flex-row">
        {check.photo_url ? (
          <a href={check.photo_url} target="_blank" rel="noreferrer" className="shrink-0" title="Open the full photo">
            <img src={check.photo_url} alt={`Lead RTO's site photo, Week ${week}`} className="h-40 w-full rounded-xl object-cover sm:w-56" />
          </a>
        ) : (
          <div className="flex h-40 w-full shrink-0 items-center justify-center rounded-xl bg-canvas text-xs text-muted sm:w-56">
            <Camera className="mr-1.5 h-4 w-4" aria-hidden="true" /> Photo unavailable
          </div>
        )}
        <div className="min-w-0 flex-1 space-y-3">
          <div className="flex gap-6">
            <div>
              <p className="text-xs text-muted">On site</p>
              <p className="text-[28px] font-extrabold leading-tight tabular-nums text-accent-ink">{check.rto_value}%</p>
            </div>
            <div>
              <p className="text-xs text-muted">AI camera read</p>
              <p className="text-[28px] font-extrabold leading-tight tabular-nums text-muted line-through decoration-2">{check.ai_value}%</p>
            </div>
          </div>
          <p className="text-xs text-muted">{check.metric_label}</p>
          {check.reason && <p className="rounded-xl bg-panel px-3 py-2 text-sm italic">“{check.reason}”</p>}
          {drop != null && (
            <p className="text-sm">
              {monthWord(claim.month)} claim <span className="text-muted line-through">{formatSgd(claim.ai_total_sgd)}</span> →{' '}
              <span className="font-bold">{formatSgd(claim.total_sgd)}</span>{' '}
              <span className={`font-semibold ${drop < 0 ? 'text-critical' : 'text-positive-ink'}`}>
                ({drop < 0 ? '−' : '+'}
                {formatSgd(Math.abs(drop))})
              </span>
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

/** One AI camera flag with its status and the Lead RTO's comment. */
function AiFlag({ f, showWeek }) {
  const s = STATUS[f.status] || STATUS.acknowledged;
  const who = changedBy(f);
  const note = reason(f);
  return (
    <li className="py-2.5">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: flagColor(f) }} aria-hidden="true" />
        <span className="font-semibold text-ink">{TYPE_LABEL[f.type] || f.type}</span>
        {showWeek && <span className="text-xs text-muted">{shortDate(f.week_date)}</span>}
        <span className={`rounded-full px-2 py-0.5 text-xs font-bold ${s.pill}`}>
          {s.word}
          {f.status === 'deferred' && f.deferred_until ? ` until ${shortDate(f.deferred_until)}` : ''}
        </span>
      </div>
      <p className="mt-0.5 pl-4 text-xs text-muted">{f.message}</p>
      {(note || who) && (
        <p className="mt-1 pl-4 text-xs text-muted-ink">
          {note && <span className="italic">“{note}” </span>}
          {who && <span>{who}</span>}
        </p>
      )}
    </li>
  );
}

/**
 * "Lead RTO on site", above the summary on Insights. Left: the on-site report for the period (a site check
 * with photo and comment), or a call for the Lead RTO when the latest week needs one (rtoNeeded, from the
 * Overview's rule in clearanceModel.js). Right: the AI camera flags in the period with the Lead RTO's status
 * and comment. Renders nothing when the period has none of these.
 */
export function OnSitePanel({ zone, title, checked, rtoNeeded, flags, dates }) {
  const shown = flags
    .filter((f) => dates.includes(f.week_date))
    .sort((a, b) => b.week_date.localeCompare(a.week_date) || a.id - b.id);
  if (!checked.length && !rtoNeeded && !shown.length) return null;
  return (
    <section aria-label="Lead RTO on site" className="mt-4 rounded-2xl border border-accent/15 bg-accent/5 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="flex items-center gap-1.5 text-xs font-semibold text-accent-ink">
          <HardHat className="h-3.5 w-3.5" aria-hidden="true" />
          Lead RTO on site · {title}
        </p>
        <span className="flex items-center gap-1.5 text-xs text-muted" title="Updates every 15 seconds from the Lead RTO's Telegram bot">
          <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden="true" />
          Live from Telegram
        </span>
      </div>
      <div className="mt-3 grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="space-y-2 lg:col-span-7">
          <SectionLabel>On-site report</SectionLabel>
          {checked.map((m) => (
            <SiteCheckReport key={m.date} zone={zone} week={m.week} date={m.date} check={m.site_check} />
          ))}
          {!checked.length && rtoNeeded && (
            <div className="flex gap-3 rounded-xl bg-accent/10 p-4">
              <HardHat className="mt-0.5 h-5 w-5 shrink-0 text-accent-ink" aria-hidden="true" />
              <div className="text-sm">
                <p className="font-bold text-accent-ink">
                  Needs a Lead RTO on site · Week {rtoNeeded.week}
                  <span className="ml-2 rounded-full bg-warn/15 px-2 py-0.5 text-xs font-bold text-warn-ink">Waiting</span>
                </p>
                <p className="mt-1 text-muted-ink">{rtoNeeded.reason}</p>
                <p className="mt-2 text-xs text-muted">
                  Waiting for the Lead RTO's check in Telegram: confirm the AI's {rtoNeeded.value}% matches the site, or dispute it with a
                  photo and a comment.
                </p>
              </div>
            </div>
          )}
          {!checked.length && !rtoNeeded && <p className="text-sm text-muted">No on-site report for this period.</p>}
        </div>
        <div className="lg:col-span-5">
          <SectionLabel count={shown.length}>AI camera flags</SectionLabel>
          {shown.length ? (
            <ul className="mt-1 divide-y divide-line">
              {shown.map((f) => (
                <AiFlag key={f.id} f={f} showWeek={dates.length > 1} />
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">No AI flags for this period.</p>
          )}
        </div>
      </div>
    </section>
  );
}
