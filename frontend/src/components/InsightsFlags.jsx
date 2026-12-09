import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowRight, Camera, Maximize2, X } from 'lucide-react';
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
function Tile({ label, sub, count, children }) {
  return (
    <div className="rounded-xl bg-panel p-4">
      <p className="text-sm font-bold text-accent-ink">
        {label}
        {count != null && <span className="ml-1.5 rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-bold">{count}</span>}
      </p>
      {sub && <p className="text-xs text-muted">{sub}</p>}
      <div className="mt-3">{children}</div>
    </div>
  );
}

function Pill({ className, children }) {
  return <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-bold ${className}`}>{children}</span>;
}

/** One site check: confirmed, or corrected with photo, both figures, comment and the payment change. */
function SiteCheckReport({ zone, week, date, check }) {
  const [open, setOpen] = useState(false);
  const claim = useClaimImpact(zone, check.decision === 'disputed' ? date.slice(0, 7) : null, check.created_at);
  if (check.decision === 'verified') {
    return (
      <div className="space-y-1.5 text-sm">
        <Pill className="bg-positive/10 text-positive-ink">No problem found</Pill>
        <p>
          The camera's <span className="font-bold">{check.ai_value}%</span> is right.
        </p>
        <p className="text-xs text-muted">Lead RTO · {shortDate(check.created_at)}</p>
      </div>
    );
  }
  const drop = claim && claim.ai_total_sgd != null ? claim.total_sgd - claim.ai_total_sgd : null;
  const payment =
    drop != null ? (
      <>
        {monthWord(claim.month)} payment: <span className="font-bold">{formatSgd(claim.total_sgd)}</span>{' '}
        <span className={drop < 0 ? 'text-critical' : 'text-positive-ink'}>
          ({drop < 0 ? '−' : '+'}
          {formatSgd(Math.abs(drop))})
        </span>
      </>
    ) : null;
  return (
    <div className="flex flex-col gap-3 sm:flex-row">
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="group relative shrink-0 overflow-hidden rounded-lg"
        title="Open the report"
      >
        {check.photo_url ? (
          <img src={check.photo_url} alt={`Site photo, Week ${week}`} className="h-28 w-full object-cover transition group-hover:scale-105 sm:w-36" />
        ) : (
          <span className="flex h-28 w-full items-center justify-center bg-canvas text-xs text-muted sm:w-36">
            <Camera className="mr-1.5 h-4 w-4" aria-hidden="true" /> No photo
          </span>
        )}
        <span className="absolute bottom-1.5 left-1.5 flex items-center gap-1 rounded-full bg-ink/70 px-2 py-0.5 text-[11px] font-semibold text-white">
          <Maximize2 className="h-3 w-3" aria-hidden="true" /> Photo
        </span>
      </button>
      <div className="min-w-0 flex-1 space-y-1.5 text-sm">
        <Pill className="bg-warn/15 text-warn-ink">Problem found</Pill>
        <p>
          Site: <span className="text-lg font-extrabold text-accent-ink">{check.rto_value}%</span>
          <span className="ml-2 text-muted">
            Camera said <span className="line-through">{check.ai_value}%</span>
          </span>
        </p>
        {check.reason && <p className="line-clamp-2 italic">“{check.reason}”</p>}
        {payment && <p>{payment}</p>}
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="flex items-center gap-1 text-sm font-semibold text-accent-ink underline-offset-2 hover:underline"
        >
          View report <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>
      {open && <ReportDialog week={week} check={check} payment={payment} onClose={() => setOpen(false)} />}
    </div>
  );
}

/** The full site report in a pop-up: large photo, both figures, the comment, the payment change, who and when. */
function ReportDialog({ week, check, payment, onClose }) {
  const closeRef = useRef(null);
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    closeRef.current?.focus();
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  const when = new Date(check.created_at);
  const sent = Number.isNaN(when.getTime())
    ? check.created_at
    : when.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Lead RTO's site report, Week ${week}`}
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/70 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl bg-panel text-ink shadow-2xl md:flex-row"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex min-h-[240px] items-center justify-center bg-ink md:w-3/5">
          {check.photo_url ? (
            <img src={check.photo_url} alt={`Site photo, Week ${week}`} className="max-h-[60vh] w-full object-contain md:max-h-[92vh]" />
          ) : (
            <span className="text-sm text-white/70">No photo</span>
          )}
        </div>
        <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold text-accent-ink">Lead RTO's site report</p>
              <h3 className="mt-0.5 text-xl font-extrabold tracking-tight">Week {week}</h3>
            </div>
            <button
              ref={closeRef}
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="rounded-full border border-line p-1.5 text-muted hover:bg-canvas hover:text-ink"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="rounded-xl bg-accent/10 p-3">
              <p className="text-xs text-accent-ink">On site</p>
              <p className="text-[26px] font-extrabold tabular-nums text-accent-ink">{check.rto_value}%</p>
            </div>
            <div className="rounded-xl bg-canvas p-3">
              <p className="text-xs text-muted">Camera said</p>
              <p className="text-[26px] font-extrabold tabular-nums text-muted line-through">{check.ai_value}%</p>
            </div>
          </div>
          <p className="-mt-2 text-xs text-muted">{check.metric_label}</p>
          <div>
            <p className="text-xs font-semibold text-accent-ink">Comment</p>
            <p className="mt-1 text-sm leading-relaxed">{check.reason ? `“${check.reason}”` : 'No comment.'}</p>
          </div>
          {payment && (
            <div>
              <p className="text-xs font-semibold text-accent-ink">Effect on payment</p>
              <p className="mt-1 text-sm">{payment}</p>
              <p className="mt-0.5 text-xs text-muted">The payment uses the site figure, not the camera's.</p>
            </div>
          )}
          <div className="mt-auto border-t border-line pt-3 text-xs text-muted">
            Sent from site by the Lead RTO · {sent}
            {check.photo_url && (
              <>
                {' · '}
                <a href={check.photo_url} target="_blank" rel="noreferrer" className="font-semibold text-accent-ink hover:underline">
                  Open photo full size
                </a>
              </>
            )}
          </div>
        </div>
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
        <Tile label="Lead RTO's site report" sub="Found on the Lead RTO's routine check, sent from site with a photo">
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
          {!checked.length && !rtoNeeded && <p className="text-sm text-muted">No report this week.</p>}
        </Tile>
        <Tile label="Flagged by AI camera" sub="Spotted in the camera footage, for the Lead RTO to check" count={shown.length}>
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
