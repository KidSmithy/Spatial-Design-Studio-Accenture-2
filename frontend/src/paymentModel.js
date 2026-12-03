/**
 * Monthly claim maths: cross-checks a contractor's payment claim against
 * camera-verified progress. Pure functions, no hardcoded results.
 *
 * Earned per task  = (camera % end − camera % start) × task price
 * Recommended      = verified work − retention
 * On hold          = (claimed work − verified work) × (1 − retention rate)
 */

const valueOfGain = (gainPts, price) => Math.round((gainPts * price) / 100);

export function computeMonthlyClaim(contract, claim) {
  const { tasks, retentionRate, matchTolerancePts, responseDays } = contract;
  const { startOfMonth, weeks, claimedEndPct } = claim;
  const endOfMonth = weeks[weeks.length - 1];

  // Verified value earned in each week, across all tasks
  const weekly = weeks.map((w, i) => {
    const prev = i === 0 ? startOfMonth : weeks[i - 1];
    const value = tasks.reduce(
      (sum, t) => sum + valueOfGain(w.pct[t.id] - prev.pct[t.id], t.price),
      0
    );
    return { week: w.week, date: w.date, value };
  });

  // Claimed vs camera, per task
  const taskRows = tasks.map((t) => {
    const startPct = startOfMonth.pct[t.id];
    const endPct = endOfMonth.pct[t.id];
    const cameraGain = endPct - startPct;
    const claimedGain = claimedEndPct[t.id] - startPct;
    const gap = claimedGain - cameraGain;
    return {
      ...t,
      startPct,
      endPct,
      claimedEndPct: claimedEndPct[t.id],
      cameraGain,
      claimedGain,
      gap,
      flagged: Math.abs(gap) > matchTolerancePts,
      earned: valueOfGain(cameraGain, t.price),
      claimedValue: valueOfGain(claimedGain, t.price),
    };
  });

  const verified = taskRows.reduce((s, r) => s + r.earned, 0);
  const claimedWork = taskRows.reduce((s, r) => s + r.claimedValue, 0);
  const retention = Math.round(verified * retentionRate);
  const recommended = verified - retention;
  const contractorClaims = Math.round(claimedWork * (1 - retentionRate));
  const onHold = Math.round(Math.max(0, claimedWork - verified) * (1 - retentionRate));

  const responseDue = addDays(claim.submittedOn, responseDays);

  return {
    weekly,
    taskRows,
    verified,
    retention,
    recommended,
    claimedWork,
    contractorClaims,
    onHold,
    flaggedTasks: taskRows.filter((r) => r.flagged),
    responseDue,
    firstWeek: weeks[0].week,
    lastWeek: endOfMonth.week,
    nextWeek: endOfMonth.week + 1,
  };
}

// --- Date & money helpers (UTC so ISO dates never shift a day) ---

function toUtcDate(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d || 1));
}

export function addDays(iso, days) {
  const d = toUtcDate(iso);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export function formatDayMonth(iso) {
  return toUtcDate(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
}

export function formatMonthYear(yyyyMm) {
  return toUtcDate(yyyyMm).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });
}

export function nextMonthName(yyyyMm) {
  const d = toUtcDate(yyyyMm);
  d.setUTCMonth(d.getUTCMonth() + 1);
  return d.toLocaleDateString('en-GB', { month: 'long', timeZone: 'UTC' });
}

export function formatSgd(n) {
  return `S$${Math.round(n).toLocaleString('en-US')}`;
}

export function formatSgdCompact(n) {
  return n >= 1000 ? `S$${(n / 1000).toFixed(1)}K` : formatSgd(n);
}
