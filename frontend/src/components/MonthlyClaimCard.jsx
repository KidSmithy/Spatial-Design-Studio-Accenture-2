import React, { useMemo } from 'react';
import { Receipt, Camera, ClipboardList, Calculator, Eye, FileCheck2, AlertTriangle } from 'lucide-react';
import { CONTRACT, MONTHLY_CLAIM } from '../paymentData';
import {
  computeMonthlyClaim,
  formatSgd,
  formatSgdCompact,
  formatDayMonth,
  formatMonthYear,
  nextMonthName,
} from '../paymentModel';

/**
 * MonthlyClaimCard
 *
 * Cross-checks the contractor's monthly payment claim against camera-verified
 * progress and recommends an amount for certification. The RTO recommends;
 * a QS certifies. Nothing here releases money.
 */
export default function MonthlyClaimCard({ contract = CONTRACT, claim = MONTHLY_CLAIM }) {
  const r = useMemo(() => computeMonthlyClaim(contract, claim), [contract, claim]);
  const retentionPct = Math.round(contract.retentionRate * 100);
  const monthName = formatMonthYear(claim.month).split(' ')[0];

  return (
    <section
      aria-label="Monthly contractor payment claim"
      className="rounded-lg border border-accent/25 bg-accent/5 p-4 space-y-3 pt-3"
    >
      {/* 1. Header row */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-accent/20">
        <div className="flex items-center gap-2">
          <Receipt className="w-4 h-4 text-accent" />
          <h3 className="text-xs font-mono font-semibold text-accent uppercase tracking-wider">
            Monthly claim · {formatMonthYear(claim.month)}
          </h3>
        </div>
        <span className="text-[11px] font-mono text-muted">
          Submitted {formatDayMonth(claim.submittedOn)} · Response due{' '}
          <span className="font-semibold text-ink">{formatDayMonth(r.responseDue)}</span>
        </span>
      </div>

      {/* 2. Camera-verified work, week by week */}
      <div className="space-y-1.5">
        <span className="text-xs font-mono font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5">
          <Camera className="w-3.5 h-3.5" />
          Camera-verified work, week by week
        </span>
        <div className="grid grid-cols-3 sm:grid-cols-5 gap-2">
          {r.weekly.map((w) => (
            <div
              key={w.week}
              className="bg-panel border border-line rounded-lg px-2.5 py-2"
              title={`Week ${w.week} · ${w.date} · ${formatSgd(w.value)}`}
            >
              <span className="text-[10px] uppercase font-mono text-muted block">Wk {w.week}</span>
              <span className="text-sm font-bold text-ink font-mono">{formatSgdCompact(w.value)}</span>
            </div>
          ))}
        </div>
      </div>

      {/* 3. Summary boxes */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="bg-panel border border-line rounded-lg p-3.5">
          <span className="text-[10px] uppercase font-mono text-muted block">Contractor claims</span>
          <span className="text-2xl font-bold text-ink">{formatSgd(r.contractorClaims)}</span>
        </div>
        <div className="bg-panel border border-accent/40 rounded-lg p-3.5 shadow-xs">
          <span className="text-[10px] uppercase font-mono text-accent block">Camera supports</span>
          <span className="text-2xl font-bold text-accent">{formatSgd(r.recommended)}</span>
        </div>
      </div>

      {/* 4. Task table */}
      <div className="bg-panel border border-line rounded-lg overflow-x-auto">
        <table className="w-full text-xs">
          <caption className="sr-only">Claimed versus camera-verified progress per task</caption>
          <thead>
            <tr className="border-b border-line text-[10px] uppercase font-mono text-muted text-left">
              <th scope="col" className="font-normal px-3.5 py-2">
                <span className="flex items-center gap-1.5">
                  <ClipboardList className="w-3.5 h-3.5" /> Task
                </span>
              </th>
              <th scope="col" className="font-normal px-3 py-2 text-right">Claimed</th>
              <th scope="col" className="font-normal px-3 py-2 text-right">Camera</th>
              <th scope="col" className="font-normal px-3 py-2 text-right">Earned</th>
              <th scope="col" className="font-normal px-3.5 py-2 text-right">Status</th>
            </tr>
          </thead>
          <tbody>
            {r.taskRows.map((t) => (
              <tr key={t.id} className="border-b border-line/60 last:border-b-0">
                <th scope="row" className="font-normal text-left px-3.5 py-2.5">
                  <span className="text-sm font-semibold text-ink block">{t.label}</span>
                  <span className="text-[11px] font-mono text-muted">
                    {t.startPct}% → {t.endPct}%
                  </span>
                </th>
                <td className="px-3 py-2.5 text-right font-mono text-ink">+{t.claimedGain} pts</td>
                <td
                  className={`px-3 py-2.5 text-right font-mono font-semibold ${
                    t.flagged ? 'text-critical' : 'text-ink'
                  }`}
                >
                  +{t.cameraGain} pts
                </td>
                <td className="px-3 py-2.5 text-right font-mono font-semibold text-ink">{formatSgd(t.earned)}</td>
                <td className="px-3.5 py-2.5 text-right">
                  <span
                    className={`inline-flex items-center gap-1 text-[10px] font-mono font-bold px-1.5 py-0.5 rounded border uppercase whitespace-nowrap ${
                      t.flagged
                        ? 'bg-critical/10 text-critical border-critical/30'
                        : 'bg-positive/10 text-positive border-positive/30'
                    }`}
                  >
                    {t.flagged ? 'Check site' : 'Match'}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* 5. How it's worked out */}
      <div className="bg-panel border border-line rounded-lg p-3.5 space-y-2">
        <span className="text-xs font-mono font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5 pb-1.5 border-b border-line/60">
          <Calculator className="w-3.5 h-3.5" />
          How it's worked out
        </span>
        <dl className="text-sm space-y-1.5">
          <div className="flex items-baseline justify-between gap-3">
            <dt className="text-ink">
              Work verified in {monthName}{' '}
              <span className="text-[11px] font-mono text-muted">(wk {r.firstWeek}–{r.lastWeek})</span>
            </dt>
            <dd className="font-mono text-ink">{formatSgd(r.verified)}</dd>
          </div>
          <div className="flex items-baseline justify-between gap-3">
            <dt className="text-muted">Minus {retentionPct}% held back for defects</dt>
            <dd className="font-mono text-muted">−{formatSgd(r.retention)}</dd>
          </div>
          <div className="flex items-baseline justify-between gap-3 pt-1.5 border-t border-line/60">
            <dt className="font-semibold text-ink">Recommended payment</dt>
            <dd className="font-mono font-bold text-accent">{formatSgd(r.recommended)}</dd>
          </div>
        </dl>
        {r.onHold > 0 && (
          <p className="flex items-start gap-1.5 text-xs text-critical pt-1.5 border-t border-line/60">
            <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" />
            <span>
              <span className="font-mono font-bold">{formatSgd(r.onHold)}</span> on hold until{' '}
              {r.flaggedTasks.map((t) => t.label.toLowerCase()).join(' and ') || 'the claim'} is checked on site.
            </span>
          </p>
        )}
      </div>

      {/* 6. Footer row */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-accent/20">
        <p className="text-[11px] font-mono text-muted">
          Week {r.nextWeek} onwards counts toward {nextMonthName(claim.month)}
        </p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-canvas border border-line text-xs font-medium hover:bg-line transition"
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
