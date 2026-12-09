import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowDown, Eye, AlertTriangle, Info } from 'lucide-react';
import InfoTip from './InfoTip';
import ClaimReview from './ClaimReview';
import { FOCUS } from './ZoneCard';
import { PAYMENT_TASKS } from './monthlyPaymentConfig';
import { computeMonthlyPayment, listScanMonths, formatSgd, formatDayMonth, formatMonthYear, formatPct, formatPts } from '../paymentModel';

// Monthly payment in the zone Overview style. Calculated from the weekly scans (see paymentModel.js);
// task prices live in monthlyPaymentConfig.js. The RTO recommends; a QS certifies.

function Stat({ label, value, tone = 'ink', info }) {
  const tones = { ink: 'text-ink', accent: 'text-accent', warn: 'text-warn-ink' };
  return (
    <div className="rounded-2xl bg-canvas px-5 py-4">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[13px] font-semibold text-muted">{label}</p>
        {info && <InfoTip text={info} />}
      </div>
      <p className={`mt-1 text-[30px] leading-tight font-extrabold tracking-tight tabular-nums ${tones[tone]}`}>{value}</p>
    </div>
  );
}

// True while the element is still below the bottom of the screen (not yet scrolled to)
function useStillBelow(ref) {
  const [below, setBelow] = useState(false);
  useEffect(() => {
    if (!ref.current || typeof IntersectionObserver === 'undefined') return undefined;
    const observer = new IntersectionObserver(([entry]) => {
      setBelow(!entry.isIntersecting && entry.boundingClientRect.top > 0);
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [ref]);
  return below;
}

export default function MonthlyClaimPanel({ siteId, scans = [], tasks = PAYMENT_TASKS, simulatedPrices = false, onViewEvidence }) {
  const months = useMemo(() => listScanMonths(scans), [scans]);
  const [month, setMonth] = useState(null); // null = latest month
  const selectedMonth = month && months.includes(month) ? month : months[months.length - 1];
  const r = useMemo(() => computeMonthlyPayment(scans, tasks, selectedMonth), [scans, tasks, selectedMonth]);
  const panel = useRef(null);
  const stillBelow = useStillBelow(panel);

  if (!r) return null;

  const { start, end } = r;
  // A scan in this claim's period whose progress is the Lead RTO's site assessment (a disputed site check)
  const siteAssessed = [start, end].find((s) => s?.site_check?.decision === 'disputed');
  const monthName = formatMonthYear(r.month).split(' ')[0];
  const biggest = Math.max(1, ...r.rows.map((t) => t.value));
  const dipped = r.rows.filter((t) => t.dipped);

  return (
    <section ref={panel} aria-label="Monthly contractor payment" className="scroll-mt-28 bg-panel rounded-[20px] p-[22px] space-y-5">
      {/* Floating shortcut, shown only until the user reaches the claim */}
      {stillBelow && (
        <button
          type="button"
          onClick={() => panel.current.scrollIntoView({ behavior: 'smooth', block: 'start' })}
          className={`fixed bottom-6 right-6 z-40 flex items-center gap-2 rounded-full bg-ink px-5 py-3 text-sm font-semibold text-white shadow-lg hover:opacity-90 transition ${FOCUS}`}
        >
          Monthly claim <ArrowDown className="w-4 h-4" aria-hidden="true" />
        </button>
      )}
      {/* Title row */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <p className="text-[13px] font-semibold text-muted">Monthly payment</p>
            {simulatedPrices && (
              <span className="rounded-full bg-warn/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-warn-ink">
                Simulated prices
              </span>
            )}
          </div>
          <h2 className="mt-1 text-xl font-extrabold tracking-tight">{formatMonthYear(r.month)}</h2>
        </div>
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 rounded-full bg-canvas px-3 py-1.5 text-xs font-semibold text-muted">
            Month
            <select
              value={r.month}
              onChange={(e) => setMonth(e.target.value)}
              className={`bg-transparent text-ink font-semibold ${FOCUS}`}
            >
              {[...months].reverse().map((m) => (
                <option key={m} value={m}>{formatMonthYear(m)}</option>
              ))}
            </select>
          </label>
          <InfoTip text="Calculated from camera scans: progress per task between the last scan before the month and the last scan in it, times the task price. The RTO recommends; a QS certifies. Nothing here releases money." />
        </div>
      </div>

      {/* The numbers that matter */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <Stat
          label={r.inProgress ? 'This period so far' : 'Pay this month'}
          value={formatSgd(r.total)}
          tone="accent"
          info="Sum of each task's progress between the two scans below, times its price. This is the value earned in the period, not a cumulative total."
        />
        <Stat label="Period" value={`${formatDayMonth(start.date)} to ${formatDayMonth(end.date)}`} info={`Week ${start.week} to week ${end.week}.`} />
        <Stat
          label={`Scans in ${monthName}`}
          value={String(r.scansInMonth)}
          tone={dipped.length > 0 ? 'warn' : 'ink'}
          info={dipped.length > 0 ? `${dipped.map((t) => t.label).join(' and ')} measured lower than last month. Check the scans.` : undefined}
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Value per task */}
        <div className="lg:col-span-4">
          <p className="text-[13px] font-semibold text-muted">Value earned per task</p>
          <div className="mt-3 flex items-end gap-4 h-28">
            {r.rows.map((t) => (
              <div key={t.id} className="flex-1 flex flex-col items-center justify-end gap-1.5 h-full" title={`${t.label}: ${formatSgd(t.value)}`}>
                <span className="text-[11px] font-bold tabular-nums">{formatSgd(t.value)}</span>
                <span className="w-full rounded-md bg-accent/55" style={{ height: `${Math.max(4, (t.value / biggest) * 64)}px` }} />
                <span className="text-[11px] text-muted text-center">{t.label}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Progress per task */}
        <div className="lg:col-span-8 overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Progress and value per task from {start.date} to {end.date}</caption>
            <thead>
              <tr className="text-left text-xs text-muted">
                <th scope="col" className="font-semibold pb-2">Task</th>
                <th scope="col" className="font-semibold pb-2 text-right">Start ({formatDayMonth(start.date)})</th>
                <th scope="col" className="font-semibold pb-2 text-right">End ({formatDayMonth(end.date)})</th>
                <th scope="col" className="font-semibold pb-2 text-right">Done</th>
                <th scope="col" className="font-semibold pb-2 text-right">Value</th>
              </tr>
            </thead>
            <tbody>
              {r.rows.map((t) => (
                <tr key={t.id} className="border-t border-line">
                  <th scope="row" className="py-3 text-left font-normal">
                    <span className="block font-bold">{t.label}</span>
                    <span className="text-xs text-muted">{formatSgd(t.price)}</span>
                  </th>
                  <td className="py-3 text-right tabular-nums">{formatPct(t.startPct)}</td>
                  <td className="py-3 text-right tabular-nums">{formatPct(t.endPct)}</td>
                  <td className={`py-3 text-right font-bold tabular-nums ${t.dipped ? 'text-warn-ink' : ''}`}>{formatPts(t.progress)}</td>
                  <td className="py-3 text-right font-bold tabular-nums">{formatSgd(t.value)}</td>
                </tr>
              ))}
              {r.rows.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-3 text-center text-muted">No task can be valued this month.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Notes: Lead RTO site figure used, simulated prices, skipped tasks, start-point assumption, month still in progress */}
      {(siteAssessed || simulatedPrices || r.skipped.length > 0 || !r.startIsPreviousMonth || r.inProgress) && (
        <ul className="space-y-1 text-xs text-muted">
          {siteAssessed && (
            <li className="flex items-start gap-1.5 font-semibold text-warn-ink">
              <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
              <span>
                Uses the Lead RTO's site assessment for Week {siteAssessed.week}: {siteAssessed.clearance_percent}% (AI read{' '}
                {siteAssessed.ai_clearance_percent}%).
              </span>
            </li>
          )}
          {simulatedPrices && (
            <li className="flex items-start gap-1.5 text-warn-ink">
              <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
              <span>Task prices are simulated placeholders until the contract figures are confirmed. Progress comes from real scans.</span>
            </li>
          )}
          {r.skipped.map((t) => (
            <li key={t.id} className="flex items-start gap-1.5 text-warn-ink">
              <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
              <span>
                {t.label} skipped: no {t.field} in {t.missingIn.map((s) => `Wk ${s.week} (${formatDayMonth(s.date)})`).join(' or ')}.
              </span>
            </li>
          ))}
          {!r.startIsPreviousMonth && (
            <li className="flex items-start gap-1.5">
              <Info className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
              <span>No scan before this month, so progress is counted from the month's first scan.</span>
            </li>
          )}
          {r.inProgress && (
            <li className="flex items-start gap-1.5">
              <Info className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
              <span>Latest month: scans so far run to {formatDayMonth(end.date)}, so the month may not be finished.</span>
            </li>
          )}
        </ul>
      )}

      {/* Footer */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
        <p className="text-xs text-muted">Week {start.week} to week {end.week}</p>
        <button
          type="button"
          onClick={() => onViewEvidence?.(end)}
          className={`flex items-center gap-1.5 rounded-full border border-line bg-panel px-4 py-2 text-sm font-semibold hover:bg-canvas transition ${FOCUS}`}
        >
          <Eye className="w-4 h-4" aria-hidden="true" /> View evidence
        </button>
      </div>

      {/* Lead RTO decision: recommend for certification or question (also from the Telegram bot's /finance) */}
      {siteId && <ClaimReview siteId={siteId} month={r.month} />}
    </section>
  );
}