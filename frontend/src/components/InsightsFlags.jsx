import React, { useCallback, useEffect, useState } from 'react';
import { Camera } from 'lucide-react';
import { api } from '../api';
import { formatSgd } from '../paymentModel';

// "On site this week" inside Insights' "What changed" (OnSitePanel): one box with two tiles, the Lead RTO's
// site check (photo and comment) and the AI camera flags. Site checks come from /api/timeline (site_checks),
// flags from /api/sites/{zone}/flags; both are written by the Lead RTO's Telegram bot and re-read every POLL_MS.
// The same flags are drawn as markers on the Insights trend card. A flag is placed on the weekly check with
// the same date (flag.week_date), so only flags on weeks the timeline has are shown.
// The old per-week payment checks stay off this page, as in the bot.

const POLL_MS = 15000;
const HIDDEN_TYPES = ['payment_mismatch'];

// Plain names for what the camera noticed
const TYPE_LABEL = {
  velocity: 'Progress jumped',
  obstruction: 'Camera view blocked',
  low_confidence: 'AI not sure',
  site_report: 'Reported on site',
  debris: 'Debris',
  dispute: 'Readings disagree',
};

// Theme colours (tailwind.config.js): critical = open, warn = deferred / disputed, positive = resolved
const COLOR = { open: '#B93829', resolved: '#3F7A55', other: '#E39B2D' };
export const flagColor = (f) => COLOR[f.status] || COLOR.other;

const STATUS = {
  open: { word: 'Action on site needed', pill: 'bg-critical/10 text-critical' },
  acknowledged: { word: 'Seen', pill: 'bg-warn/15 text-warn-ink' },
  disputed: { word: 'Camera was wrong', pill: 'bg-warn/15 text-warn-ink' },
  deferred: { word: 'Later', pill: 'bg-warn/15 text-warn-ink' },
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

/** "Lead RTO · 8 Dec" (or "Automatic" for the system), for any status but open. People are shown by their
 *  role, not their name: only whitelisted Lead RTOs can change a flag. */
function changedBy(f) {
  if (f.status === 'open') return null;
  const by = !f.status_changed_by ? null : f.status_changed_by === 'system' ? 'Automatic' : 'Lead RTO';
  return [by, f.status_changed_at && shortDate(f.status_changed_at)].filter(Boolean).join(' · ');
}

/** The RTO's own words for the current status. */
function reason(f) {
  return { resolved: f.resolution_note, deferred: f.defer_reason, disputed: f.dispute_reason }[f.status] || null;
}

const monthWord = (key) => new Date(`${key}-01T00:00:00`).toLocaleDateString('en-GB', { month: 'long' });

/** The month's claim: total_sgd uses the site figure, ai_total_sgd the camera's reading (set when disputed). */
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

/** A white tile inside the lavender box, with a small purple label on top. */
function Tile({ label, count, children }) {
  return (
    <div className="rounded-xl bg-panel p-4">
      <p className="text-xs font-semibold text-accent-ink">
        {label}
        {count != null && <span className="ml-1.5 rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-bold">{count}</span>}
      </p>
      <div className="mt-2">{children}</div>
    </div>
  );
}

function Pill({ className, children }) {
  return <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-bold ${className}`}>{children}</span>;
}

/** One site check: confirmed, or corrected with photo, both figures, comment and the payment change. */
function SiteCheckReport({ zone, week, date, check }) {
  const claim = useClaimImpact(zone, check.decision === 'disputed' ? date.slice(0, 7) : null, check.created_at);
  if (check.decision === 'verified') {
    return (
      <div className="space-y-1.5 text-sm">
        <Pill className="bg-positive/10 text-positive-ink">Checked on site</Pill>
        <p>
          The camera's <span className="font-bold">{check.ai_value}%</span> is right.
        </p>
        <p className="text-xs text-muted">Lead RTO · {shortDate(check.created_at)}</p>
      </div>
    );
  }
  const drop = claim && claim.ai_total_sgd != null ? claim.total_sgd - claim.ai_total_sgd : null;
  return (
    <div className="flex flex-col gap-3 sm:flex-row">
      {check.photo_url ? (
        <a href={check.photo_url} target="_blank" rel="noreferrer" className="shrink-0" title="Open the photo">
          <img src={check.photo_url} alt={`Site photo, Week ${week}`} className="h-32 w-full rounded-lg object-cover sm:w-40" />
        </a>
      ) : (
        <div className="flex h-32 w-full shrink-0 items-center justify-center rounded-lg bg-canvas text-xs text-muted sm:w-40">
          <Camera className="mr-1.5 h-4 w-4" aria-hidden="true" /> No photo
        </div>
      )}
      <div className="min-w-0 flex-1 space-y-1.5 text-sm">
        <Pill className="bg-warn/15 text-warn-ink">Corrected on site</Pill>
        <p>
          Site: <span className="text-lg font-extrabold text-accent-ink">{check.rto_value}%</span>
          <span className="ml-2 text-muted">
            Camera: <span className="line-through">{check.ai_value}%</span>
          </span>
        </p>
        {check.reason && <p className="italic text-ink">“{check.reason}”</p>}
        {drop != null && (
          <p>
            {monthWord(claim.month)} payment: <span className="font-bold">{formatSgd(claim.total_sgd)}</span>{' '}
            <span className={drop < 0 ? 'text-critical' : 'text-positive-ink'}>
              ({drop < 0 ? '−' : '+'}
              {formatSgd(Math.abs(drop))})
            </span>
          </p>
        )}
        <p className="text-xs text-muted">Lead RTO · {shortDate(check.created_at)}</p>
      </div>
    </div>
  );
}

/** One AI camera flag: what was noticed, its status and the Lead RTO's comment. */
function AiFlag({ f, showWeek }) {
  const s = STATUS[f.status] || STATUS.acknowledged;
  const who = changedBy(f);
  const note = reason(f);
  return (
    <li className="py-2 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: flagColor(f) }} aria-hidden="true" />
        <span className="font-semibold">{TYPE_LABEL[f.type] || f.type}</span>
        {showWeek && <span className="text-xs text-muted">{shortDate(f.week_date)}</span>}
        <Pill className={s.pill}>
          {s.word}
          {f.status === 'deferred' && f.deferred_until ? ` (by ${shortDate(f.deferred_until)})` : ''}
        </Pill>
      </div>
      <p className="mt-0.5 pl-4 text-xs text-muted">{f.message}</p>
      {(note || who) && (
        <p className="mt-0.5 pl-4 text-xs">
          {note && <span className="italic">“{note}” </span>}
          {who && <span className="text-muted">{who}</span>}
        </p>
      )}
    </li>
  );
}

/**
 * "On site this week": one lavender box, two white tiles. Left: the Lead RTO's site check for the period, or
 * "Action on site needed" when the latest week needs one (rtoNeeded, from the Overview's rule in
 * clearanceModel.js). Right: the AI camera flags in the period. Renders nothing when the period has none of these.
 */
export function OnSitePanel({ zone, title, checked, rtoNeeded, flags, dates }) {
  const shown = flags
    .filter((f) => dates.includes(f.week_date))
    .sort((a, b) => b.week_date.localeCompare(a.week_date) || a.id - b.id);
  if (!checked.length && !rtoNeeded && !shown.length) return null;
  return (
    <section aria-label="On site" className="mt-4 rounded-2xl bg-accent/10 p-4">
      <p className="text-sm font-semibold text-accent-ink">On site · {title}</p>
      <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Tile label="Site check">
          {checked.map((m) => (
            <SiteCheckReport key={m.date} zone={zone} week={m.week} date={m.date} check={m.site_check} />
          ))}
          {!checked.length && rtoNeeded && (
            <div className="space-y-1.5 text-sm">
              <Pill className="bg-critical/10 text-critical">Action on site needed</Pill>
              <p>
                Only one camera sees this zone. Check the camera's <span className="font-bold">{rtoNeeded.value}%</span> on site.
              </p>
            </div>
          )}
          {!checked.length && !rtoNeeded && <p className="text-sm text-muted">No check needed.</p>}
        </Tile>
        <Tile label="AI camera flags" count={shown.length}>
          {shown.length ? (
            <ul className="divide-y divide-line">
              {shown.map((f) => (
                <AiFlag key={f.id} f={f} showWeek={dates.length > 1} />
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">No flags.</p>
          )}
        </Tile>
      </div>
    </section>
  );
}
