import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Camera, Check, Maximize2, RefreshCw, X } from 'lucide-react';
import { api } from '../api';
import { formatSgd } from '../paymentModel';
import { SITE_ZONES } from '../constants/zones';
import { siteToday } from '../demoToday';

// "On site" inside Insights' "What changed": one store (OnSiteProvider) for the selected zone and week(s), read by
// the header badge and both cards, so they always agree.
//   Raised by you    issues the Lead RTO sent from site via Telegram (photo + comment; GET /api/sites/{zone}/issues)
//                    and progress corrections from the bot's Site check (milestone.site_check, from /api/timeline)
//   Flagged by AI    the AI camera flags for the week (GET /api/sites/{zone}/flags); "Mark reviewed" acknowledges one
//   Needs an RTO     only AI flags nobody has reviewed yet (status open). Nothing else turns it on.
// Everything is re-read every POLL_MS, when the zone or week changes, and on the refresh button.
// The same flags are drawn as markers on the Insights trend card (useSiteFlags). A flag belongs to the weekly check
// with the same date (flag.week_date), so only flags on weeks the timeline has are shown. The old per-week payment
// checks stay off this page, as in the bot.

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

// Theme colours (tailwind.config.js): critical = open, warn = deferred / disputed / reviewed, positive = resolved
const COLOR = { open: '#B93829', resolved: '#3F7A55', other: '#E39B2D' };
export const flagColor = (f) => COLOR[f.status] || COLOR.other;

const STATUS = {
  acknowledged: { word: 'Reviewed', pill: 'bg-accent/10 text-accent-ink' },
  disputed: { word: 'Camera was wrong', pill: 'bg-warn/15 text-warn-ink' },
  deferred: { word: 'Later', pill: 'bg-warn/15 text-warn-ink' },
  resolved: { word: 'Resolved on site', pill: 'bg-positive/10 text-positive-ink' },
};

const zoneName = (id) => SITE_ZONES.find((z) => z.id === id)?.name || id;

/** "Lead RTO · 3 Dec" (or "Automatic" for the system), for any status but open. People are shown by their role,
 *  not their name: only whitelisted Lead RTOs can change a flag. */
function changedBy(f) {
  if (f.status === 'open') return null;
  const by = !f.status_changed_by ? null : f.status_changed_by === 'system' ? 'Automatic' : 'Lead RTO';
  return [by, f.status_changed_at && shortDate(f.status_changed_at)].filter(Boolean).join(' · ');
}

/** The Lead RTO's own words for the current status. */
function reason(f) {
  return { resolved: f.resolution_note, deferred: f.defer_reason, disputed: f.dispute_reason }[f.status] || null;
}

function shortDate(iso) {
  if (!iso) return '';
  const d = new Date(`${String(iso).slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

/** "15 Dec, 10:42" */
function dateTime(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso || '';
  return `${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}, ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`;
}

/** The site's flags, refreshed every 15 s so bot actions show up. `reload` re-reads them now. */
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
  return useMemo(() => ({ ...flags, reload: load }), [flags, load]);
}

/** The issues raised from site for these weeks, re-read every 15 s and whenever the zone or weeks change. */
function useIssues(zone, weeks) {
  const key = weeks.join(',');
  const [issues, setIssues] = useState({ data: [], error: null, loading: true });
  const load = useCallback(async () => {
    if (!zone || !key) return;
    try {
      const q = key.split(',').map((w) => `week=${w}`).join('&');
      const rows = await api(`/api/sites/${encodeURIComponent(zone)}/issues?${q}`);
      setIssues({ data: rows, error: null, loading: false });
    } catch (error) {
      setIssues((prev) => ({ data: prev.data, error, loading: false }));
    }
  }, [zone, key]);
  useEffect(() => {
    setIssues({ data: [], error: null, loading: true });
    load();
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, [load]);
  return { ...issues, reload: load };
}

const OnSiteContext = createContext(null);
export const useOnSite = () => useContext(OnSiteContext);

/**
 * The one store for "On site". zone and period come from Insights' zone/week selector; flags is the site's
 * useSiteFlags (shared with the trend card); checked are the period's milestones with a Lead RTO site check.
 */
export function OnSiteProvider({ zone, title, weeks, dates, checked, flags, children }) {
  const issues = useIssues(zone, weeks);
  const [busy, setBusy] = useState(null);
  const [actionError, setActionError] = useState(null);

  const value = useMemo(() => {
    const aiFlags = flags.data
      .filter((f) => dates.includes(f.week_date))
      .sort((a, b) => b.week_date.localeCompare(a.week_date) || a.id - b.id);
    // Progress corrections from the bot's Site check count as raised by you (they carry a photo and a comment)
    const corrections = checked
      .filter((m) => m.site_check?.decision === 'disputed')
      .map((m) => ({
        id: `check-${m.week}`,
        kind: 'correction',
        zone_id: zone,
        week: m.week,
        comment: m.site_check.reason || '',
        image_url: m.site_check.photo_url,
        created_at: m.site_check.created_at,
        check: m.site_check,
        date: m.date,
      }));
    const raised = [...corrections, ...issues.data.map((i) => ({ ...i, kind: 'issue' }))].sort(
      (a, b) => (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0),
    );
    return {
      zone,
      title,
      weeks,
      raised,
      aiFlags,
      unreviewed: aiFlags.filter((f) => f.status === 'open'),
      loading: issues.loading,
      error: issues.error || flags.error || actionError,
      busy,
      refresh: () => {
        issues.reload();
        flags.reload?.();
      },
      markReviewed: async (f) => {
        setBusy(f.id);
        setActionError(null);
        try {
          await api(`/api/sites/${encodeURIComponent(zone)}/flags/${f.id}/acknowledge`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ author: 'Lead RTO' }),
          });
          await flags.reload?.();
        } catch (error) {
          setActionError(error);
        } finally {
          setBusy(null);
        }
      },
    };
  }, [zone, title, weeks, dates, checked, flags, issues, busy, actionError]);

  return <OnSiteContext.Provider value={value}>{children}</OnSiteContext.Provider>;
}

/** The month's claim: total_sgd uses the site figure, ai_total_sgd the camera's reading (set when corrected). */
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

function Pill({ className, children }) {
  return <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-bold ${className}`}>{children}</span>;
}

/** A white card inside the lavender box: title with a count pill, then a one-line subtitle. */
function Tile({ title, sub, count, children }) {
  return (
    <div className="rounded-xl bg-panel p-4">
      <p className="text-sm font-bold text-accent-ink">
        {title}
        <span className="ml-1.5 rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-bold">{count}</span>
      </p>
      <p className="text-xs text-muted">{sub}</p>
      <div className="mt-3">{children}</div>
    </div>
  );
}

/** Header badge: amber while any AI flag in the period is unreviewed; nothing otherwise. */
export function NeedsRtoBadge() {
  const s = useOnSite();
  if (!s || !s.unreviewed.length) return null;
  const n = s.unreviewed.length;
  return (
    <Pill className="bg-warn/15 text-warn-ink">
      Needs an RTO · {n} {n === 1 ? 'flag' : 'flags'}
    </Pill>
  );
}

/** One row under "Raised by you": thumbnail (bigger on hover, desktop), comment, zone and time. Opens the dialog. */
function RaisedRow({ item, onOpen }) {
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        className="group flex w-full items-start gap-3 rounded-lg p-1.5 text-left transition hover:bg-accent/5"
      >
        <span className="relative shrink-0">
          {item.image_url ? (
            <img
              src={item.image_url}
              alt=""
              className="h-14 w-20 origin-top-left rounded-md object-cover shadow-sm transition duration-200 md:group-hover:relative md:group-hover:z-20 md:group-hover:scale-[2.2]"
            />
          ) : (
            <span className="flex h-14 w-20 items-center justify-center rounded-md bg-canvas text-muted">
              <Camera className="h-4 w-4" aria-hidden="true" />
            </span>
          )}
        </span>
        <span className="min-w-0 flex-1">
          {item.kind === 'correction' && (
            <Pill className="mb-1 bg-warn/15 text-warn-ink">
              Progress corrected {item.check.ai_value}% → {item.check.rto_value}%
            </Pill>
          )}
          <span className="line-clamp-2 block text-sm">{item.comment || 'No comment.'}</span>
          <span className="mt-0.5 flex items-center gap-1 text-xs text-muted">
            {zoneName(item.zone_id)} · {dateTime(item.created_at)}
            <Maximize2 className="ml-1 h-3 w-3 opacity-0 transition group-hover:opacity-100" aria-hidden="true" />
          </span>
        </span>
      </button>
    </li>
  );
}

/** The full issue: large photo, full comment, zone, week, time; a correction also shows both figures and the payment. */
function IssueDialog({ item, onClose }) {
  const closeRef = useRef(null);
  const claim = useClaimImpact(item.zone_id, item.kind === 'correction' ? String(item.date).slice(0, 7) : null, item.created_at);
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    closeRef.current?.focus();
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  const drop = claim && claim.ai_total_sgd != null ? claim.total_sgd - claim.ai_total_sgd : null;
  const when = new Date(item.created_at);
  const sent = Number.isNaN(when.getTime())
    ? item.created_at
    : when.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Issue raised by you, ${zoneName(item.zone_id)}, Week ${item.week}`}
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/70 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl bg-panel text-ink shadow-2xl md:flex-row"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex min-h-[220px] items-center justify-center bg-ink md:w-3/5">
          {item.image_url ? (
            <img src={item.image_url} alt={`Photo from site, Week ${item.week}`} className="max-h-[55vh] w-full object-contain md:max-h-[92vh]" />
          ) : (
            <span className="text-sm text-white/70">No photo</span>
          )}
        </div>
        <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold text-accent-ink">Raised by you</p>
              <h3 className="mt-0.5 text-xl font-extrabold tracking-tight">
                {zoneName(item.zone_id)} · Week {item.week}
              </h3>
              <p className="text-xs text-muted">{sent}</p>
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
          {item.kind === 'correction' && (
            <div className="grid grid-cols-2 gap-3">
              <div className="rounded-xl bg-accent/10 p-3">
                <p className="text-xs text-accent-ink">You saw on site</p>
                <p className="text-[26px] font-extrabold tabular-nums text-accent-ink">{item.check.rto_value}%</p>
              </div>
              <div className="rounded-xl bg-canvas p-3">
                <p className="text-xs text-muted">Camera said</p>
                <p className="text-[26px] font-extrabold tabular-nums text-muted line-through">{item.check.ai_value}%</p>
              </div>
            </div>
          )}
          <div>
            <p className="text-xs font-semibold text-accent-ink">Your comment</p>
            <p className="mt-1 whitespace-pre-line text-sm leading-relaxed">{item.comment || 'No comment.'}</p>
          </div>
          {drop != null && (
            <div>
              <p className="text-xs font-semibold text-accent-ink">Effect on payment</p>
              <p className="mt-1 text-sm">
                {new Date(`${claim.month}-01T00:00:00`).toLocaleDateString('en-GB', { month: 'long' })} payment:{' '}
                <span className="font-bold">{formatSgd(claim.total_sgd)}</span>{' '}
                <span className={drop < 0 ? 'text-critical' : 'text-positive-ink'}>
                  ({drop < 0 ? '−' : '+'}
                  {formatSgd(Math.abs(drop))})
                </span>
              </p>
              <p className="mt-0.5 text-xs text-muted">The payment uses your figure, not the camera's.</p>
            </div>
          )}
          <p className="mt-auto border-t border-line pt-3 text-xs text-muted">
            Sent from site via Telegram
            {item.image_url && (
              <>
                {' · '}
                <a href={item.image_url} target="_blank" rel="noreferrer" className="font-semibold text-accent-ink hover:underline">
                  Open photo full size
                </a>
              </>
            )}
          </p>
        </div>
      </div>
    </div>
  );
}

function RaisedByYou() {
  const s = useOnSite();
  const [open, setOpen] = useState(null);
  return (
    <Tile title="Raised by you" sub="Issues you sent from site via Telegram" count={s.raised.length}>
      {s.raised.length ? (
        <ul className="-m-1.5 space-y-1">
          {s.raised.map((item) => (
            <RaisedRow key={`${item.kind}-${item.id}`} item={item} onOpen={() => setOpen(item)} />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">{s.loading ? 'Loading…' : 'Nothing raised this week.'}</p>
      )}
      {open && <IssueDialog item={open} onClose={() => setOpen(null)} />}
    </Tile>
  );
}

/**
 * One line from a flag's stored message, which is written for audit and can run to a paragraph:
 * the first sentence, without the "(week 3, 2025-10-15)" date notes.
 * "AI confidence was 60% in week 2. Main reason: Camera 2: no footage" becomes "60% sure: Camera 2: no footage".
 */
export function shortMessage(message = '') {
  const conf = message.match(/^AI confidence was (\d+)% in week \d+\. Main reason: (.+?)\.?$/);
  if (conf) return `${conf[1]}% sure: ${conf[2]}`;
  return message
    .split(/;|\.\s/)[0]
    .replace(/\s*\((?:weeks?\s[\d-]+,\s*)?\d{4}-\d{2}-\d{2}[^)]*\)/g, '')
    .replace(/\.$/, '')
    .trim();
}

/** A deferred flag's label: "Put off until 6 Dec", or "Overdue: due 6 Dec" once that date has passed. */
function deferredLabel(f, today = siteToday()) {
  if (!f.deferred_until) return { word: 'Put off', pill: STATUS.deferred.pill };
  const due = new Date(`${String(f.deferred_until).slice(0, 10)}T23:59:59`);
  return due < today
    ? { word: `Overdue: due ${shortDate(f.deferred_until)}`, pill: 'bg-critical/10 text-critical' }
    : { word: `Put off until ${shortDate(f.deferred_until)}`, pill: STATUS.deferred.pill };
}

/** An unreviewed flag from a week before this one ("today" is siteToday()): "Overdue · flagged 22 Oct 2025". */
function overdueSince(f, today = siteToday()) {
  if (f.status !== 'open' || !f.week_date) return null;
  const flagged = new Date(`${String(f.week_date).slice(0, 10)}T12:00:00`);
  if ((today - flagged) / 864e5 < 7) return null;          // this week's flags are not overdue yet
  const sameYear = flagged.getFullYear() === today.getFullYear();
  return flagged.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }) });
}

function AiFlagRow({ f, showWeek, busy, onReview }) {
  const [more, setMore] = useState(false);
  const overdue = overdueSince(f);
  const st = f.status === 'deferred' ? deferredLabel(f) : STATUS[f.status] || STATUS.acknowledged;
  const short = shortMessage(f.message);
  const hasMore = short.length + 2 < (f.message || '').length;
  const note = reason(f);
  const who = changedBy(f);
  return (
    <li className="py-2.5 first:pt-0 last:pb-0">
      <p className="flex flex-wrap items-center gap-x-2 text-sm">
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: flagColor(f) }} aria-hidden="true" />
        <span className="font-semibold">{TYPE_LABEL[f.type] || f.type}</span>
        {showWeek && <span className="text-xs text-muted">{shortDate(f.week_date)}</span>}
      </p>
      {/* The one-line summary, or the full stored message instead of it (never both) */}
      <p className={`mt-0.5 pl-4 text-muted-ink ${more ? 'text-xs leading-relaxed' : 'text-sm'}`}>{more ? f.message : short}</p>
      {(note || who) && (
        <p className="mt-1 pl-4 text-xs">
          {note && <span className="italic">“{note}”</span>}
          {who && <span className="text-muted">{note ? ' · ' : ''}{who}</span>}
        </p>
      )}
      <div className="mt-1.5 flex flex-wrap items-center gap-2 pl-4">
        {overdue && <Pill className="bg-critical/10 text-critical">Overdue · flagged {overdue}</Pill>}
        {f.status === 'open' ? (
          <button
            type="button"
            onClick={onReview}
            disabled={busy}
            className="flex items-center gap-1 rounded-full border border-accent/30 px-2.5 py-1 text-xs font-semibold text-accent-ink transition hover:bg-accent/10 disabled:opacity-50"
          >
            <Check className="h-3.5 w-3.5" aria-hidden="true" />
            {busy ? 'Saving…' : 'Mark reviewed'}
          </button>
        ) : (
          <Pill className={st.pill}>{st.word}</Pill>
        )}
        {hasMore && (
          <button type="button" onClick={() => setMore((v) => !v)} className="text-xs font-semibold text-accent-ink hover:underline">
            {more ? 'Short version' : 'Full details'}
          </button>
        )}
      </div>
    </li>
  );
}

function FlaggedByAi() {
  const s = useOnSite();
  return (
    <Tile title="Flagged by AI" sub="Spotted in camera footage for you to check" count={s.aiFlags.length}>
      {s.aiFlags.length ? (
        <ul className="divide-y divide-line">
          {s.aiFlags.map((f) => (
            <AiFlagRow
              key={f.id}
              f={f}
              showWeek={s.weeks.length > 1}
              busy={s.busy === f.id}
              onReview={() => s.markReviewed(f)}
            />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">Nothing flagged this week.</p>
      )}
    </Tile>
  );
}

/** "On site": one lavender box with the Needs-an-RTO badge and the two cards. Reads OnSiteProvider. */
export function OnSitePanel() {
  const s = useOnSite();
  if (!s) return null;
  return (
    <section aria-label="On site" className="mt-4 rounded-2xl bg-accent/10 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-accent-ink">
          On site · {s.title}
          <NeedsRtoBadge />
        </p>
        <button
          type="button"
          onClick={s.refresh}
          className="flex items-center gap-1 rounded-full px-2 py-1 text-xs font-semibold text-accent-ink hover:bg-accent/10"
          title="Check for new reports and flags"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" /> Refresh
        </button>
      </div>
      {s.error && <p className="mt-2 text-xs text-critical">Couldn't load everything: {s.error.message}</p>}
      <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
        <RaisedByYou />
        <FlaggedByAi />
      </div>
    </section>
  );
}
