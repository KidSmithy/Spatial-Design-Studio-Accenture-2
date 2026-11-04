import React, { useEffect, useState } from 'react';
import { AlertTriangle, Camera, CheckCircle2, Contrast, HelpCircle, ImageOff, TrendingDown } from 'lucide-react';
import { showTimestamp } from '../api';
import { CFG } from '../clearanceConfig.js';
import { UNSURE_LABEL, cameraEntry, cameraIssue, cameraLabel, headline } from '../clearanceModel.js';

export const FOCUS = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-ink focus-visible:ring-offset-2';

// Text uses the -ink shades (4.5:1 or better); the base colours are only for borders, fills and icons.
// Colour is never the only signal: each status has its own icon and label, and unsure is hatched with a dashed border.
export const STATUS_STYLE = {
  verified: { Icon: CheckCircle2, pill: 'bg-positive/10 border-positive text-ink', icon: 'text-positive' },
  clearing: { Icon: Contrast, pill: 'bg-warn/10 border-warn text-warn-ink', icon: 'text-warn-ink' },
  slipping: { Icon: TrendingDown, pill: 'bg-accent/10 border-accent text-accent-ink', icon: 'text-accent-ink' },
  mismatch: { Icon: AlertTriangle, pill: 'bg-critical border-critical text-white', icon: 'text-white' },
  unsure: { Icon: HelpCircle, pill: 'bg-hatch border-dashed border-concrete text-ink', icon: 'text-muted-ink' },
};

const weeksText = (n) => `${n} week${n === 1 ? '' : 's'}`;

export function StatusPill({ v }) {
  const s = STATUS_STYLE[v.status];
  return (
    <span className={`inline-flex items-center gap-1.5 text-xs font-mono font-bold px-2 py-0.5 rounded border uppercase tracking-wide ${s.pill}`}>
      <s.Icon className={`w-3.5 h-3.5 ${s.icon}`} aria-hidden="true" />
      {headline(v)}
    </span>
  );
}

export const CELL = {
  c: 'bg-positive border-positive',
  n: 'bg-panel border-ink',
  x: 'bg-hatch border-muted',
};
const CELL_TEXT = { c: 'cleared', n: 'not cleared', x: 'no usable reading' };

// Words under the strip, as in the prototype: held, cleared so far, or how many weeks were cleared
export function stripLabel(v, cells) {
  if (!cells.length) return 'No stored weeks';
  if (v.status === 'verified') return `Held cleared ${weeksText(v.run)}`;
  if (v.run > 0) return `Cleared ${v.run} of ${weeksText(CFG.clearedWeeks)}`;
  return `Not cleared now · ${cells.filter((c) => c === 'c').length} of ${weeksText(cells.length)} cleared`;
}

// One cell per stored week, oldest first. A short strip is read out week by week, a long one as counts.
// Cells stretch to fill the row by default; the dialog passes fixed-width cells that wrap on narrow screens.
export function WeekStrip({ cells, label, className = 'h-3.5', cellClassName = 'flex-1 min-w-0' }) {
  const count = (k) => cells.filter((c) => c === k).length;
  const spoken =
    cells.length <= CFG.stripWeeks
      ? `Weeks from oldest to latest: ${cells.map((c) => CELL_TEXT[c]).join(', ')}.`
      : `${count('c')} weeks cleared, ${count('n')} not cleared, ${count('x')} with no usable reading.`;
  return (
    <div role="img" aria-label={`${label}. ${spoken}`} className={`flex gap-0.5 ${className}`}>
      {cells.map((c, i) => (
        <span key={i} className={`${cellClassName} rounded-sm border-2 ${CELL[c]}`} />
      ))}
    </div>
  );
}

function NumberRow({ label, onClick, opens, value, sub }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full min-h-11 text-left py-2.5 px-1 border-b border-line flex flex-col gap-0.5 hover:bg-canvas transition ${FOCUS}`}
    >
      <span className="text-[11px] font-mono uppercase tracking-wider text-muted-ink">{label}</span>
      {value}
      <span className="text-xs font-mono text-muted-ink">{sub}</span>
      <span className="sr-only">{opens}</span>
    </button>
  );
}

const NotMeasured = () => <span className="text-base font-semibold text-muted-ink">Not measured</span>;

// The stored frame of the zone's camera to display on Clearance cards/rows.
// For Civil Site Clearance (cam1 / cam2), uses verified active frame from Week 5 (or Week 4).
export const latestFrame = (v, data) => {
  const zoneId = v?.zone?.id;
  const isCivil = zoneId === 'cam1' || zoneId === 'cam2';

  if (isCivil) {
    const weeksList = data?.weeks || v?.data?.weeks;
    if (weeksList) {
      const w5 = weeksList.find((w) => w.week === 5);
      const camW5 = w5?.cameras?.find((c) => c.camera_id === zoneId && c.frame_url);
      if (camW5) return camW5;

      const w4 = weeksList.find((w) => w.week === 4);
      const camW4 = w4?.cameras?.find((c) => c.camera_id === zoneId && c.frame_url);
      if (camW4) return camW4;
    }
  }

  if (v?.current) {
    const entry = v.current.entries?.map((e) => e.c).find((c) => c && c.frame_url);
    if (entry) return entry;
  }

  const weeksList = data?.weeks || v?.data?.weeks;
  if (weeksList) {
    for (let i = weeksList.length - 1; i >= 0; i--) {
      const match = weeksList[i].cameras?.find((c) => c.camera_id === zoneId && c.frame_url);
      if (match) return match;
    }
  }

  return null;
};

export const zoneBorder = (v) =>
  v.status === 'unsure' ? 'border-dashed border-concrete' : v.status === 'mismatch' ? 'border-2 border-critical' : 'border-line';

// "Cleared since baseline": the range when cameras disagree (kind 'range'), one reading ('pct'), or no safe number ('none')
export function clearedFigure(v, data) {
  const { zone, current, latest } = v;
  const names = (ids) => ids.map((id) => cameraLabel(data, id)).join(', ');
  if (v.range) {
    return {
      kind: 'range',
      text: `${v.range[0]} to ${v.range[1]}%`,
      sub: `${names(zone.seenBy.filter((id) => !cameraIssue(cameraEntry(latest, id))))} disagree · week ${latest.week}`,
    };
  }
  if (current && current.pct != null) {
    return { kind: 'pct', text: `${current.pct}%`, sub: `${names(current.cameraIds)} · week ${latest.week}` };
  }
  return {
    kind: 'none',
    text: 'No safe number',
    sub: v.lastGood ? `Last good ${v.lastGood.pct}% cleared · week ${v.lastGood.week}` : 'No earlier good reading',
  };
}

// One zone. Today a zone is one camera's view, so the photo is that camera's latest frame.
export default function ZoneCard({ v, data, selected, onOpen }) {
  const { zone, latest } = v;
  const frame = latestFrame(v, data);
  const [photoFailed, setPhotoFailed] = useState(false);
  useEffect(() => setPhotoFailed(false), [frame && frame.frame_url]);

  const names = (ids) => ids.map((id) => cameraLabel(data, id)).join(', ');
  const open = (metric, cameraId) => (e) => onOpen(zone.id, metric, cameraId, e.currentTarget);
  const opens = `Open camera views and clip for ${zone.label}.`;
  const stale = v.kind === 'stale';
  const big = `text-[28px] font-bold leading-tight tabular-nums ${stale ? 'text-muted-ink' : 'text-ink'}`;
  const cells = v.strip.slice(-CFG.stripWeeks);
  const shownWeeks = data.weeks.slice(-CFG.stripWeeks);
  const border = zoneBorder(v);

  const figure = clearedFigure(v, data);
  const cleared = {
    sub: figure.sub,
    value:
      figure.kind === 'none' ? (
        <span className="text-base font-semibold text-ink">{figure.text}</span>
      ) : figure.kind === 'pct' ? (
        <span className="flex items-baseline gap-2 flex-wrap">
          <span className={big}>{figure.text}</span>
          <span className="text-xs font-semibold text-muted-ink">Range not measured</span>
        </span>
      ) : (
        <span className={big}>{figure.text}</span>
      ),
  };

  return (
    <article
      id={`zone-${zone.id}`}
      aria-labelledby={`zone-${zone.id}-title`}
      className={`scroll-mt-40 bg-panel border rounded-xl overflow-hidden flex flex-col shadow-sm ${border} ${
        selected ? 'ring-2 ring-accent-ink ring-offset-2 ring-offset-canvas' : ''
      }`}
    >
      <div className="px-4 py-2.5 bg-canvas border-b border-line flex flex-wrap items-center justify-between gap-2">
        <h4 id={`zone-${zone.id}-title`} className="text-xs font-bold text-ink tracking-wide uppercase">
          {zone.label}
        </h4>
        {latest && (
          <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded border uppercase tracking-wide bg-panel text-muted-ink border-line">
            Week {latest.week} · {latest.date}
          </span>
        )}
      </div>

      <div className="relative aspect-video bg-ink flex items-center justify-center overflow-hidden">
        {frame && !photoFailed ? (
          <img
            src={frame.frame_url}
            alt={`${cameraLabel(data, frame.camera_id)} frame from ${showTimestamp(frame.timestamp)}, week ${latest.week}.${
              frame.evidence ? ` Model's description: ${frame.evidence}` : ''
            }`}
            onError={() => setPhotoFailed(true)}
            className="w-full h-full object-contain"
          />
        ) : (
          <div className="text-center text-white p-6">
            {frame ? <ImageOff className="w-8 h-8 mx-auto mb-2" aria-hidden="true" /> : <Camera className="w-8 h-8 mx-auto mb-2" aria-hidden="true" />}
            <p className="text-sm font-semibold">{frame ? 'Photo unavailable' : 'No frame this week'}</p>
            <p className="text-xs mt-1">
              {frame ? 'The frame file could not be loaded.' : `${names(zone.measuredBy)} sent no frame for the latest stored week.`}
            </p>
          </div>
        )}
        {frame && (
          <div className="absolute top-2 right-2 bg-ink/80 px-2.5 py-1 rounded text-[11px] font-mono text-white pointer-events-none">
            {showTimestamp(frame.timestamp)}
          </div>
        )}
      </div>

      <div className="p-4 flex flex-col gap-3">
        <div className="space-y-1.5">
          <StatusPill v={v} />
          <p className="text-sm text-ink">{v.reason}</p>
          {v.detail && <p className="text-xs text-muted-ink">{v.detail}</p>}
          {v.fewer && v.fewer.length > 0 && (
            <p className="text-xs text-ink">
              <span className="font-semibold">Fewer cameras:</span> {v.fewer.join('; ')}.
            </p>
          )}
        </div>

        <div className="border-t border-line">
          <NumberRow label="Cleared since baseline" onClick={open('pct', null)} opens={opens} {...cleared} />
          <NumberRow label="Height vs baseline" onClick={open('height', null)} opens={opens} value={<NotMeasured />} sub="No height data yet" />
          <NumberRow
            label="Reported vs measured"
            onClick={open('gap', null)}
            opens={opens}
            value={<NotMeasured />}
            sub="No reported figure in the data"
          />
        </div>

        <div role="group" aria-label={`Cameras for ${zone.label}`} className="grid grid-cols-2 gap-2">
          {zone.seenBy.map((id) => {
            const issue = latest ? cameraIssue(cameraEntry(latest, id)) : 'nodata';
            const small = issue ? UNSURE_LABEL[issue].toLowerCase() : zone.measuredBy.includes(id) ? 'this view' : 'cross-check';
            return (
              <button
                key={id}
                type="button"
                onClick={open('pct', id)}
                className={`min-h-11 px-3 py-1 rounded-full border bg-panel text-ink text-xs font-bold flex flex-col items-center justify-center leading-tight hover:border-accent hover:text-accent-ink transition ${
                  issue ? 'border-dashed border-critical' : 'border-line'
                } ${FOCUS}`}
              >
                {cameraLabel(data, id)}
                <span className={issue ? 'text-critical font-semibold' : 'font-normal text-muted-ink'}>{small}</span>
                <span className="sr-only">Open this camera's view and clip.</span>
              </button>
            );
          })}
        </div>

        {cells.length > 0 && (
          <div className="space-y-1">
            <WeekStrip cells={cells} label={stripLabel(v, cells)} />
            <p className="text-xs font-mono text-muted-ink">
              {stripLabel(v, cells)} · weeks {shownWeeks[0].week} to {shownWeeks[shownWeeks.length - 1].week}
            </p>
          </div>
        )}
      </div>
    </article>
  );
}
