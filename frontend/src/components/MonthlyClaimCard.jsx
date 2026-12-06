import React, { useMemo, useState } from 'react';
import { Receipt, ClipboardList, Eye, FileCheck2, AlertTriangle, Info } from 'lucide-react';
import { PAYMENT_TASKS } from './monthlyPaymentConfig';
import {
  computeMonthlyPayment,
  listScanMonths,
  formatDayMonth,
  formatMonthYear,
  formatSgd,
  formatPct,
  formatPts,
} from '../paymentModel';

/**
 * MonthlyClaimCard
 *
 * Monthly contractor payment, calculated from the weekly scans the dashboard
 * already loads (timeline.data.milestones). Only the task prices are config
 * (monthlyPaymentConfig.js). The RTO recommends; a QS certifies. Nothing here
 * releases money.
 */
export default function MonthlyClaimCard({
  scans = [],
  tasks = PAYMENT_TASKS,
  simulatedPrices = false,
  onViewEvidence,
}) {
  const months = useMemo(() => listScanMonths(scans), [scans]);
  const [month, setMonth] = useState(null); // null = latest month
  const selectedMonth = month && months.includes(month) ? month : months[months.length - 1];

  const r = useMemo(
    () => computeMonthlyPayment(scans, tasks, selectedMonth),
    [scans, tasks, selectedMonth]
  );

  if (!r) return null;

  const { start, end } = r;

  return (
    <section
      aria-label="Monthly contractor payment"
      className="rounded-lg border border-accent/25 bg-accent/5 p-4 space-y-3 pt-3"
    >
      {/* Header row */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-accent/20">
        <div className="space-y-0.5">
          <div className="flex items-center gap-2">
            <Receipt className="w-4 h-4 text-accent" />
            <h3 className="text-xs font-mono font-semibold text-accent uppercase tracking-wider">
              Monthly payment · {formatMonthYear(r.month)}
            </h3>
            {simulatedPrices && (
              <span className="text-[10px] font-mono font-bold px-1.5 py-0.5 rounded border uppercase bg-warn/10 text-warn-ink border-warn/30">
                Simulated prices
              </span>
            )}
          </div>
          <p className="text-[11px] font-mono text-muted pl-6">
            {formatDayMonth(start.date)} → {formatDayMonth(end.date)} · Wk {start.week} → Wk {end.week}
          </p>
        </div>
        <label className="flex items-center gap-1.5 text-[11px] font-mono text-muted">
          Month
          <select
            value={r.month}
            onChange={(e) => setMonth(e.target.value)}
            className="text-xs font-mono text-ink bg-canvas border border-line rounded-lg px-2 py-1 hover:bg-line transition"
          >
            {[...months].reverse().map((m) => (
              <option key={m} value={m}>
                {formatMonthYear(m)}
              </option>
            ))}
          </select>
        </label>
      </div>

      {/* Task table */}
      <div className="bg-panel border border-line rounded-lg overflow-x-auto">
        <table className="w-full text-xs">
          <caption className="sr-only">
            Progress and value per task from {start.date} to {end.date}
          </caption>
          <thead>
            <tr className="border-b border-line text-[10px] uppercase font-mono text-muted text-left">
              <th scope="col" className="font-normal px-3.5 py-2">
                <span className="flex items-center gap-1.5">
                  <ClipboardList className="w-3.5 h-3.5" /> Task
                </span>
              </th>
              <th scope="col" className="font-normal px-3 py-2 text-right">
                Start <span className="normal-case">({formatDayMonth(start.date)})</span>
              </th>
              <th scope="col" className="font-normal px-3 py-2 text-right">
                End <span className="normal-case">({formatDayMonth(end.date)})</span>
              </th>
              <th scope="col" className="font-normal px-3 py-2 text-right">Done</th>
              <th scope="col" className="font-normal px-3.5 py-2 text-right">Value</th>
            </tr>
          </thead>
          <tbody>
            {r.rows.map((t) => (
              <tr key={t.id} className="border-b border-line/60 last:border-b-0 align-top">
                <th scope="row" className="font-normal text-left px-3.5 py-2.5">
                  <span className="text-sm font-semibold text-ink block">{t.label}</span>
                  <span className="text-[11px] font-mono text-muted">{formatSgd(t.price)}</span>
                </th>
                <td className="px-3 py-2.5 text-right font-mono text-ink">{formatPct(t.startPct)}</td>
                <td className="px-3 py-2.5 text-right font-mono text-ink">{formatPct(t.endPct)}</td>
                <td className="px-3 py-2.5 text-right font-mono">
                  <span className={t.dipped ? 'text-critical font-semibold' : 'text-ink font-semibold'}>
                    {formatPts(t.progress)}
                  </span>
                  {t.dipped && (
                    <span className="block text-[10px] text-critical leading-snug mt-0.5 max-w-[11rem] ml-auto">
                      Measured lower than last month, check scans
                    </span>
                  )}
                </td>
                <td className="px-3.5 py-2.5 text-right font-mono font-semibold text-ink">{formatSgd(t.value)}</td>
              </tr>
            ))}
            {r.rows.length === 0 && (
              <tr>
                <td colSpan={5} className="px-3.5 py-3 text-center text-muted">
                  No task can be valued this month.
                </td>
              </tr>
            )}
          </tbody>
          <tfoot>
            <tr className="border-t border-line bg-canvas/60">
              <th scope="row" colSpan={4} className="text-left px-3.5 py-2.5 text-sm font-semibold text-ink">
                {r.inProgress ? 'Pay to date' : 'Pay this month'}
              </th>
              <td className="px-3.5 py-2.5 text-right font-mono text-base font-bold text-accent">
                {formatSgd(r.total)}
              </td>
            </tr>
          </tfoot>
        </table>
      </div>

      {/* Notes: skipped tasks, start-point assumption, month still in progress */}
      {(simulatedPrices || r.skipped.length > 0 || !r.startIsPreviousMonth || r.inProgress) && (
        <ul className="space-y-1 text-[11px] text-muted">
          {simulatedPrices && (
            <li className="flex items-start gap-1.5 text-warn-ink">
              <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" />
              <span>Task prices are simulated placeholders until the contract figures are confirmed. Progress comes from real scans.</span>
            </li>
          )}
          {r.skipped.map((t) => (
            <li key={t.id} className="flex items-start gap-1.5 text-warn-ink">
              <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" />
              <span>
                {t.label} skipped: no {t.field} in{' '}
                {t.missingIn.map((s) => `Wk ${s.week} (${formatDayMonth(s.date)})`).join(' or ')}.
              </span>
            </li>
          ))}
          {!r.startIsPreviousMonth && (
            <li className="flex items-start gap-1.5">
              <Info className="w-3.5 h-3.5 mt-px shrink-0" />
              <span>No scan before this month, so progress is counted from the month's first scan.</span>
            </li>
          )}
          {r.inProgress && (
            <li className="flex items-start gap-1.5">
              <Info className="w-3.5 h-3.5 mt-px shrink-0" />
              <span>Latest month: scans so far run to {formatDayMonth(end.date)}, so the month may not be finished.</span>
            </li>
          )}
        </ul>
      )}

      {/* Footer row */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-accent/20">
        <p className="text-[11px] font-mono text-muted">
          {r.scansInMonth} scan{r.scansInMonth === 1 ? '' : 's'} in {formatMonthYear(r.month).split(' ')[0]}
        </p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onViewEvidence?.(end)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-canvas border border-line text-xs font-medium hover:bg-line transition"
            title={`Open the side-by-side comparison for Wk ${end.week} (${end.date})`}
          >
            <Eye className="w-3.5 h-3.5" /> View evidence
          </button>
          <button
            type="button"
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-accent text-white text-xs font-medium hover:opacity-90 transition shadow-xs"
          >
            <FileCheck2 className="w-3.5 h-3.5" /> Recommend for certification
          </button>
        </div>
      </div>
    </section>
  );
}
