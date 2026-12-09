// Turns the /api/timeline response into Clearance cards and works out each card's status. Plain functions
// with no React, so the rules can be read and checked on their own. Rule values come from clearanceConfig.js.
//
// A card is a zone. Until the backend has zone ids, each zone is one camera's view: `measuredBy` is that camera
// and `seenBy` is every camera, because the backend treats all cameras as views of the same site. Only toZones()
// knows this; with zone ids both lists become the cameras that cover the zone and nothing else has to change.

import { CAMERA_LABELS, CFG, ZONE_LABELS } from './clearanceConfig.js';

export const STATUS_LABEL = {
  verified: 'Verified cleared',
  clearing: 'Clearing',
  slipping: 'Slipping',
  mismatch: 'False clear risk',
  unsure: 'Unsure',
};

// Why a card is unsure. The card headlines this instead of "Unsure".
export const UNSURE_LABEL = {
  nodata: 'No data',
  offline: 'Camera offline',
  blocked: 'View blocked',
  notinview: 'Site not in view',
  conflict: 'Cameras disagree',
  single: 'One camera only',
  stale: 'Data too old',
};

// The backend's exclusion codes, most specific first. Anything else means the camera had no footage.
const CAUSES = [
  ['OCCLUDED', 'blocked'],
  ['SITE_NOT_IN_VIEW', 'notinview'],
  ['NO_FOOTAGE', 'offline'],
];
const CAUSE_KINDS = CAUSES.map(([, kind]) => kind);

const DAY = 864e5;
const round1 = (x) => Math.round(x * 10) / 10;
const weeksText = (n) => `${n} week${n === 1 ? '' : 's'}`;

export const isUsable = (c) => !!c && c.status === 'ACTIVE' && c.included;
export const headline = (v) => (v.status === 'unsure' ? UNSURE_LABEL[v.kind] : STATUS_LABEL[v.status]);
export const needsRto = (v) => v.status === 'slipping' || v.status === 'unsure' || v.status === 'mismatch';

export const cameraEntry = (m, id) => m.cameras.find((c) => c.camera_id === id) || null;
export const cameraLabel = (data, id) => (data.cameras.find((c) => c.id === id) || { label: id }).label;

// The cause behind a camera not counting in a week ('blocked', 'notinview', 'offline'), or null if it counted
export function cameraIssue(c) {
  if (isUsable(c)) return null;
  const found = c && CAUSES.find(([code]) => code === c.exclusion_code);
  return found ? found[1] : 'offline';
}

// Single-camera sites list their day-1 frame as a `<site>_baseline` camera so the Cameras tab can show it beside
// the live view. It is not a camera, so it gets no card and does not count as a second view.
const isBaselineRef = (c) => c.camera_id.endsWith('_baseline');

export function toZones(timeline) {
  const weeks = [...timeline.milestones]
    .sort((a, b) => a.week - b.week)
    .map((m) => ({ ...m, cameras: m.cameras.filter((c) => !isBaselineRef(c)) }));
  const cameras = [];
  weeks.forEach((m) =>
    m.cameras.forEach((c) => {
      if (!cameras.some((k) => k.id === c.camera_id)) {
        cameras.push({ id: c.camera_id, label: CAMERA_LABELS[c.camera_id] || c.camera_label });
      }
    }),
  );
  const all = cameras.map((c) => c.id);
  const zones = cameras.map((c) => ({ id: c.id, label: ZONE_LABELS[c.id] || c.label, measuredBy: [c.id], seenBy: all }));
  return { weeks, cameras, zones };
}

// The zone's reading in one stored week: the equal-weight mean of its cameras that counted (the backend's rule).
// Today a zone has one camera, so this is that camera's reading as stored.
export function zoneReading(zone, m) {
  const entries = zone.measuredBy.map((id) => ({ id, c: cameraEntry(m, id) }));
  const used = entries.filter(({ c }) => isUsable(c));
  return {
    pct: used.length ? round1(used.reduce((sum, { c }) => sum + c.clearance_pct, 0) / used.length) : null,
    cameraIds: used.map(({ id }) => id),
    entries,
    out: entries.filter(({ c }) => !isUsable(c)),
    drops: used.filter(({ c }) => c.progress_dropped).map(({ id, c }) => ({ id, explanation: c.drop_explanation })),
  };
}

// No per-camera interval yet, so clearedLow cannot be checked (waiting on backend: clearance_lo_pct)
const isCleared = (r) => r.pct != null && r.pct >= CFG.clearedPct;

function daysOld(iso, now) {
  const [y, mo, d] = iso.split('-').map(Number);
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((today - new Date(y, mo - 1, d)) / DAY);
}

// Status for the latest week, in the prototype's order: no usable reading, cameras disagree, false clear risk,
// slipping, then the cleared checks.
function core(zone, data, v) {
  const { latest, current, readings } = v;
  const names = (ids) => ids.map((id) => cameraLabel(data, id)).join(', ');

  if (current.pct == null) {
    const kinds = current.out.map(({ c }) => cameraIssue(c));
    const many = zone.measuredBy.length > 1;
    const details = current.out
      .filter(({ c }) => c && c.exclusion_detail)
      .map(({ id, c }) => (many ? `${cameraLabel(data, id)}: ${c.exclusion_detail}` : c.exclusion_detail));
    return {
      status: 'unsure',
      kind: CAUSE_KINDS.find((k) => kinds.includes(k)),
      reason: v.lastGood ? `Last good reading ${v.lastGood.pct}% at week ${v.lastGood.week}.` : 'No earlier good reading.',
      detail: details.join(' ') || null,
    };
  }

  // DISPUTE is the backend's verdict across all cameras. With zone ids this needs a per-zone check.
  if (latest.verdict === 'DISPUTE') {
    const counted = latest.cameras.filter(isUsable).sort((a, b) => b.clearance_pct - a.clearance_pct);
    return {
      status: 'unsure',
      kind: 'conflict',
      reason: `Cameras disagree: ${counted.map((c) => `${cameraLabel(data, c.camera_id)} says ${c.clearance_pct}%`).join(', ')}. Neither number is safe.`,
      detail: latest.notes || null,
      range: [latest.clearance_min_pct, latest.clearance_max_pct],
    };
  }

  // False clear risk would be checked here: waiting on backend (reported_clearance_pct).

  if (current.drops.length) {
    return {
      status: 'slipping',
      reason: 'Less ground is cleared than in the previous week.',
      detail: current.drops.map((d) => d.explanation).filter(Boolean).join(' ') || null,
    };
  }
  const earlier = readings.slice(0, -1).filter((r) => r.pct != null);
  const peak = earlier.length ? Math.max(...earlier.map((r) => r.pct)) : null;
  if (peak != null && peak >= CFG.slipPeak && round1(peak - current.pct) >= CFG.slipDrop) {
    return { status: 'slipping', reason: `Was ${peak}% cleared, now ${current.pct}%. Cleared area is being lost.`, peak };
  }

  // Zone 4 (Huntington) single-camera substructure requires Lead RTO on-site confirmation, until the Lead RTO
  // has checked the latest week in Telegram (latest.site_check, from the site_checks table).
  if (zone.id === 'huntington_cam' || zone.id === 'huntington') {
    const check = latest.site_check;
    if (check?.decision === 'verified') {
      return { status: 'clearing', reason: `Checked on site by the Lead RTO: ${check.ai_value}% matches the site.` };
    }
    if (check?.decision === 'disputed') {
      return {
        status: 'clearing',
        reason: `Checked on site by the Lead RTO: ${check.rto_value}% on site (AI read ${check.ai_value}%). The site figure is used.`,
      };
    }
    return {
      status: 'unsure',
      kind: 'single',
      reason: 'Single-camera substructure: requires Lead RTO on-site confirmation for soil strata and foundation slab.',
    };
  }

  if (isCleared(current)) {
    if (v.run < CFG.clearedWeeks) {
      return { status: 'clearing', reason: `Cleared for ${v.run} of ${weeksText(CFG.clearedWeeks)}. Not counted as cleared yet.` };
    }
    const counted = zone.seenBy.filter((id) => isUsable(cameraEntry(latest, id)));
    const minNeeded = CFG.minCams ? Math.min(CFG.minCams, zone.seenBy.length) : 1;
    if (minNeeded > 1 && counted.length < minNeeded) {
      return {
        status: 'unsure',
        kind: 'single',
        reason: `Only ${names(counted)} counted this week. ${minNeeded} cameras are needed to confirm cleared.`,
      };
    }
    // The "Height unclear" check would go here: waiting on backend (height_change_m with its range).
    return { status: 'verified', reason: `Held cleared for ${weeksText(v.run)} in a row on ${names(current.cameraIds)}.` };
  }

  return { status: 'clearing', reason: `${current.pct}% cleared since baseline.` };
}

// Everything a card and its dialog show. `now` is passed in so the age of the data can be checked.
export function evaluate(zone, data, now = new Date()) {
  const { weeks } = data;
  if (!weeks.length) {
    return {
      zone, status: 'unsure', kind: 'nodata', reason: 'No stored week has reached the dashboard. Treat this view as not verified.',
      detail: null, latest: null, current: null, readings: [], strip: [], run: 0, lastGood: null, ageDays: null, fewer: [],
    };
  }

  const readings = weeks.map((m) => zoneReading(zone, m));
  const latest = weeks[weeks.length - 1];
  const current = readings[readings.length - 1];
  const strip = readings.map((r) => (r.pct == null ? 'x' : isCleared(r) ? 'c' : 'n'));
  let run = 0;
  for (let i = strip.length - 1; i >= 0 && strip[i] === 'c'; i--) run++;
  let lastGood = null;
  for (let i = readings.length - 1; i >= 0 && !lastGood; i--) {
    if (readings[i].pct != null) lastGood = { pct: readings[i].pct, week: weeks[i].week, date: weeks[i].date, index: i };
  }

  const v = { zone, kind: '', detail: null, range: null, latest, current, readings, strip, run, lastGood, ageDays: daysOld(latest.date, now), data };
  Object.assign(v, core(zone, data, v));

  // Cameras that see this zone but did not count this week, unless they are already the headline
  v.fewer = zone.seenBy
    .filter((id) => current.pct != null || !zone.measuredBy.includes(id))
    .map((id) => ({ id, issue: cameraIssue(cameraEntry(latest, id)) }))
    .filter(({ issue }) => issue)
    .map(({ id, issue }) => `${cameraLabel(data, id)}: ${UNSURE_LABEL[issue].toLowerCase()}`);
  return v;
}
