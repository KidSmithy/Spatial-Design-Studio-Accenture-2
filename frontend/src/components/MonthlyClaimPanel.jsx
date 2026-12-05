import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowDown, Eye, FileCheck2 } from 'lucide-react';
import InfoTip from './InfoTip';
import { FOCUS } from './ZoneCard';
import { CONTRACT, MONTHLY_CLAIM } from '../paymentData';
import { computeMonthlyClaim, formatSgd, formatSgdCompact, formatDayMonth, formatMonthYear, nextMonthName } from '../paymentModel';

// Monthly claim in the zone Overview style (Option 4). Same data and maths as MonthlyClaimCard:
// the contractor's claim is checked against camera-verified progress. The RTO recommends; a QS certifies.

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

export default function MonthlyClaimPanel({ contract = CONTRACT, claim = MONTHLY_CLAIM }) {
  const r = useMemo(() => computeMonthlyClaim(contract, claim), [contract, claim]);
  const panel = useRef(null);
  const stillBelow = useStillBelow(panel);
  const retentionPct = Math.round(contract.retentionRate * 100);
  const monthName = formatMonthYear(claim.month).split(' ')[0];
  const biggestWeek = Math.max(1, ...r.weekly.map((w) => w.value));

  return (
    <section ref={panel} aria-label="Monthly contractor payment claim" className="scroll-mt-28 bg-panel rounded-[20px] p-[22px] space-y-5">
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
          <p className="text-[13px] font-semibold text-muted">Monthly claim</p>
          <h2 className="mt-1 text-xl font-extrabold tracking-tight">{formatMonthYear(claim.month)}</h2>
        </div>
        <div className="flex items-center gap-2">
          <span className="rounded-full bg-canvas px-3 py-1.5 text-xs font-semibold text-muted">
            Submitted {formatDayMonth(claim.submittedOn)} · Response due <span className="text-ink">{formatDayMonth(r.responseDue)}</span>
          </span>
          <InfoTip text="The contractor's claim is checked against camera-verified progress. The RTO recommends an amount; a QS certifies it. Nothing here releases money." />
        </div>
      </div>

      {/* The three numbers that matter */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <Stat label="Contractor claims" value={formatSgd(r.contractorClaims)} />
        <Stat
          label="Camera supports"
          value={formatSgd(r.recommended)}
          tone="accent"
          info={`Work verified by camera in ${monthName} (${formatSgd(r.verified)}) minus ${retentionPct}% held back for defects (${formatSgd(r.retention)}).`}
        />
        <Stat
          label="On hold"
          value={formatSgd(r.onHold)}
          tone={r.onHold > 0 ? 'warn' : 'ink'}
          info={
            r.onHold > 0
              ? `Held until ${r.flaggedTasks.map((t) => t.label.toLowerCase()).join(' and ') || 'the claim'} is checked on site.`
              : 'Nothing on hold: the claim matches the camera.'
          }
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Week by week */}
        <div className="lg:col-span-4">
          <p className="text-[13px] font-semibold text-muted">Camera-verified work, week by week</p>
          <div className="mt-3 flex items-end gap-2 h-28">
            {r.weekly.map((w) => (
              <div key={w.week} className="flex-1 flex flex-col items-center justify-end gap-1.5 h-full" title={`Week ${w.week} · ${w.date} · ${formatSgd(w.value)}`}>
                <span className="text-[11px] font-bold tabular-nums">{formatSgdCompact(w.value)}</span>
                <span className="w-full rounded-md bg-accent/55" style={{ height: `${Math.max(4, (w.value / biggestWeek) * 64)}px` }} />
                <span className="text-[11px] text-muted">W{w.week}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Claimed vs camera per task */}
        <div className="lg:col-span-8 overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Claimed versus camera-verified progress per task</caption>
            <thead>
              <tr className="text-left text-xs text-muted">
                <th scope="col" className="font-semibold pb-2">Task</th>
                <th scope="col" className="font-semibold pb-2 text-right">Claimed</th>
                <th scope="col" className="font-semibold pb-2 text-right">Camera</th>
                <th scope="col" className="font-semibold pb-2 text-right">Earned</th>
                <th scope="col" className="font-semibold pb-2 text-right">Status</th>
              </tr>
            </thead>
            <tbody>
              {r.taskRows.map((t) => (
                <tr key={t.id} className="border-t border-line">
                  <th scope="row" className="py-3 text-left font-normal">
                    <span className="block font-bold">{t.label}</span>
                    <span className="text-xs text-muted">
                      {t.startPct}% → {t.endPct}%
                    </span>
                  </th>
                  <td className="py-3 text-right tabular-nums">+{t.claimedGain} pts</td>
                  <td className={`py-3 text-right font-bold tabular-nums ${t.flagged ? 'text-warn-ink' : ''}`}>+{t.cameraGain} pts</td>
                  <td className="py-3 text-right font-bold tabular-nums">{formatSgd(t.earned)}</td>
                  <td className="py-3 text-right">
                    <span
                      className={`inline-block whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-bold ${
                        t.flagged ? 'bg-warn/15 text-warn-ink' : 'bg-positive/10 text-positive-ink'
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
      </div>

      {/* Footer */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
        <p className="text-xs text-muted">Week {r.nextWeek} onwards counts toward {nextMonthName(claim.month)}</p>
        <div className="flex items-center gap-2">
          <button type="button" className={`flex items-center gap-1.5 rounded-full border border-line bg-panel px-4 py-2 text-sm font-semibold hover:bg-canvas transition ${FOCUS}`}>
            <Eye className="w-4 h-4" aria-hidden="true" /> View evidence
          </button>
          <button type="button" className={`flex items-center gap-1.5 rounded-full bg-ink px-4 py-2 text-sm font-semibold text-white hover:opacity-90 transition ${FOCUS}`}>
            <FileCheck2 className="w-4 h-4" aria-hidden="true" /> Recommend for certification
          </button>
        </div>
      </div>
    </section>
  );
}
