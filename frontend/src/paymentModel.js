/**
 * Monthly payment maths, calculated from the weekly scans the dashboard already
 * loads (GET /api/timeline → milestones[]: week, date, clearance_percent,
 * surface_scraped_pct). Pure functions: no data or results live here.
 *
 * For a calendar month:
 *   End   = last scan in the month
 *   Start = last scan before the month; if there is none, the first scan of the month
 *   Progress per task = End % − Start %   (percentages capped to 0–100)
 *   Value per task    = Progress / 100 × task price   (0 when progress is negative)
 *   Pay               = sum of task values
 */

const monthKey = (iso) => iso.slice(0, 7); // 'YYYY-MM'

/** Months that have scans, oldest first, as 'YYYY-MM'. */
export function listScanMonths(scans = []) {
  return [...new Set(validScans(scans).map((s) => monthKey(s.date)))].sort();
}

export function computeMonthlyPayment(scans = [], tasks = [], month) {
  const sorted = validScans(scans).sort((a, b) => a.date.localeCompare(b.date));
  const months = listScanMonths(sorted);
  if (months.length === 0) return null;

  const selected = months.includes(month) ? month : months[months.length - 1];
  const inMonth = sorted.filter((s) => monthKey(s.date) === selected);
  const before = sorted.filter((s) => s.date < inMonth[0].date);

  const end = inMonth[inMonth.length - 1];
  const hasPrevious = before.length > 0;
  const start = hasPrevious ? before[before.length - 1] : inMonth[0];

  const rows = [];
  const skipped = [];
  for (const t of tasks) {
    const startPct = readPct(start, t.field);
    const endPct = readPct(end, t.field);
    if (startPct == null || endPct == null) {
      const missingIn = [startPct == null && start, endPct == null && end].filter(Boolean);
      skipped.push({ ...t, missingIn: [...new Set(missingIn)] });
      continue;
    }
    const progress = endPct - startPct;
    const dipped = progress < 0;
    rows.push({
      ...t,
      startPct,
      endPct,
      progress: round1(progress),
      dipped,
      value: dipped ? 0 : Math.round((progress / 100) * t.price),
    });
  }

  const total = rows.reduce((sum, r) => sum + r.value, 0);
  const isLatest = selected === months[months.length - 1];
  // The latest month may still be in progress unless its last scan is on the month's last day.
  const inProgress = isLatest && end.date < lastDayOfMonth(selected);

  return {
    month: selected,
    months,
    start,
    end,
    startIsPreviousMonth: hasPrevious,
    scansInMonth: inMonth.length,
    rows,
    skipped,
    total,
    inProgress,
  };
}

function validScans(scans) {
  return (scans || []).filter((s) => s && typeof s.date === 'string' && /^\d{4}-\d{2}-\d{2}/.test(s.date));
}

/** A scan's metric as a number capped to 0–100, or null when it is missing. */
function readPct(scan, field) {
  const v = scan?.[field];
  if (v == null || v === '' || !Number.isFinite(Number(v))) return null;
  return Math.min(100, Math.max(0, Number(v)));
}

const round1 = (n) => Math.round(n * 10) / 10;

function lastDayOfMonth(yyyyMm) {
  const [y, m] = yyyyMm.split('-').map(Number);
  return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
}

// --- Formatting helpers (UTC so ISO dates never shift a day) ---

function toUtcDate(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d || 1));
}

export function formatDayMonth(iso) {
  return toUtcDate(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
}

export function formatMonthYear(yyyyMm) {
  return toUtcDate(yyyyMm).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });
}

export function formatSgd(n) {
  return `S$${Math.round(n).toLocaleString('en-US')}`;
}

export function formatPct(n) {
  return `${Number.isInteger(n) ? n : n.toFixed(1)}%`;
}

export function formatPts(n) {
  const s = Number.isInteger(n) ? String(n) : n.toFixed(1);
  return `${n > 0 ? '+' : ''}${s} pts`;
}
