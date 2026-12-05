import React from 'react';
import { CheckCircle2 } from 'lucide-react';
import { siteStatus } from '../useSiteStatus';
import { CFG } from '../clearanceConfig';

// Where a zone is at: its latest weekly check and whether it is finished.
// "Completed" uses the same rule as the Site Overview and Site Map (95%+ cleared, held for 2 weeks).

const DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });

const STATUS = {
  verified: { label: 'Completed', light: 'bg-positive/10 text-positive-ink', dark: 'bg-positive text-white' },
  clearing: { label: 'In progress', light: 'bg-accent/10 text-accent-ink', dark: 'bg-lavender text-ink' },
  need: { label: 'Needs an RTO', light: 'bg-warn/15 text-warn-ink', dark: 'bg-warn text-ink' },
};

export function zoneProgress(timelineData) {
  const milestones = [...(timelineData?.milestones || [])].sort((a, b) => a.week - b.week);
  const latest = milestones[milestones.length - 1] || null;
  const doneAt = milestones.find((m) => m.clearance_percent != null && m.clearance_percent >= CFG.clearedPct) || null;
  return {
    status: timelineData ? siteStatus(timelineData) : null,
    latest,
    latestText: latest ? `Week ${latest.week} · ${DATE.format(new Date(`${latest.date}T00:00:00Z`))}` : '',
    doneWeek: doneAt ? doneAt.week : null,
  };
}

export default function ZoneStatusChip({ status, dark = false }) {
  const s = STATUS[status];
  if (!s) return null;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold ${dark ? s.dark : s.light}`}>
      {status === 'verified' && <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />}
      {s.label}
    </span>
  );
}
