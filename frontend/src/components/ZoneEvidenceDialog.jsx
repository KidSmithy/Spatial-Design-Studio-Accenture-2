import React, { useEffect, useRef, useState } from 'react';
import { Camera, CheckCircle2, ChevronLeft, ChevronRight, HelpCircle, Pause, Play } from 'lucide-react';
import { showTimestamp } from '../api';
import { CFG } from '../clearanceConfig.js';
import { UNSURE_LABEL, cameraEntry, cameraIssue, cameraLabel } from '../clearanceModel.js';
import ClipPlayer from './ClipPlayer';
import { CELL, FOCUS, StatusPill, WeekStrip, stripLabel } from './ZoneCard';

const METRICS = [
  ['pct', 'Cleared %'],
  ['height', 'Height change'],
  ['gap', 'Reported vs measured'],
];
const VERDICT_TEXT = {
  SINGLE_SOURCE: 'one camera counted',
  CONCURRENT_AGREEMENT: 'cameras agree',
  DISPUTE: 'cameras disagree',
};
const LEGEND = [
  ['c', 'Cleared'],
  ['n', 'Not cleared'],
  ['x', 'No usable reading'],
];
// Left edge of the number panel, in the status colour
const EDGE = {
  verified: 'border-l-positive',
  clearing: 'border-l-warn',
  slipping: 'border-l-accent',
  mismatch: 'border-l-critical',
  unsure: 'border-l-concrete',
};

const toggle = (pressed) =>
  `min-h-11 px-3 rounded-lg border text-sm font-medium transition ${
    pressed ? 'bg-accent-ink border-accent-ink text-white' : 'bg-panel border-line text-ink hover:border-accent'
  } ${FOCUS}`;
const button = `min-h-11 min-w-11 px-3 inline-flex items-center justify-center gap-2 rounded-lg border border-line bg-panel text-ink text-sm font-semibold hover:border-accent transition ${FOCUS}`;
const chip = 'inline-flex items-center gap-1 text-[10px] font-mono font-bold px-2 py-0.5 rounded border uppercase tracking-wide';
const weeksText = (n) => `${n} week${n === 1 ? '' : 's'}`;

function CountedChip({ counted }) {
  return counted ? (
    <span className={`${chip} bg-positive/10 text-ink border-positive`}>
      <CheckCircle2 className="w-3 h-3 text-positive" aria-hidden="true" /> Counted
    </span>
  ) : (
    <span className={`${chip} bg-hatch text-ink border-dashed border-concrete`}>
      <HelpCircle className="w-3 h-3 text-muted-ink" aria-hidden="true" /> Not counted
    </span>
  );
}

// One camera's stored frame for the chosen week. ClipPlayer shows the frame and cuts the clip on request.
function CameraFrame({ m, id, data, wide }) {
  const c = cameraEntry(m, id);
  const label = cameraLabel(data, id);
  const issue = cameraIssue(c);
  const hasFrame = !!c && c.status === 'ACTIVE' && !!c.frame_url;
  return (
    <figure className={`bg-panel border border-line rounded-xl overflow-hidden ${wide ? 'w-full max-w-3xl mx-auto' : ''}`}>
      <div className="relative aspect-video bg-ink">
        {hasFrame ? (
          <ClipPlayer date={m.date} cameraId={id} poster={c.frame_url} label={label} />
        ) : (
          <div className="absolute inset-0 flex flex-col items-center justify-center text-white text-center p-4">
            <Camera className="w-8 h-8 mb-2" aria-hidden="true" />
            <p className="text-sm font-semibold">No frame this week</p>
            {c && c.exclusion_detail && <p className="text-xs mt-1 max-w-sm">{c.exclusion_detail}</p>}
          </div>
        )}
        {hasFrame && (
          <div className="absolute top-2 right-2 bg-ink/80 px-2.5 py-1 rounded text-[11px] font-mono text-white pointer-events-none">
            {showTimestamp(c.timestamp)}
          </div>
        )}
      </div>
      <figcaption className="px-3 py-2 text-xs space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <strong className="text-ink">{label}</strong>
          <CountedChip counted={!issue} />
        </div>
        <p className="font-mono text-muted-ink">
          {issue ? UNSURE_LABEL[issue] : `${c.clearance_pct}% since baseline · range not measured · confidence not measured`}
        </p>
      </figcaption>
    </figure>
  );
}

// Camera views, numbers and clip for one card. A native modal dialog: the page behind is inert, Esc closes it,
// and the page puts focus back on the button that opened it. `!m-auto` keeps it centred: the page's space-y
// wrappers would otherwise give it a top margin.
export default function ZoneEvidenceDialog({ v, data, initial, onClose }) {
  const ref = useRef(null);
  const { zone, latest, current } = v;
  const last = data.weeks.length - 1;
  const [metric, setMetric] = useState(initial.metric);
  const [cam, setCam] = useState(initial.cameraId);
  const defaultIndex = () => {
    if (v.zone?.id === 'cam1' || v.zone?.id === 'cam2') {
      const idx5 = data.weeks.findIndex((w) => w.week === 5);
      if (idx5 !== -1) return idx5;
    }
    return last;
  };
  const [index, setIndex] = useState(defaultIndex);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const d = ref.current;
    if (!d.open) d.showModal();
    d.addEventListener('close', onClose);
    return () => d.removeEventListener('close', onClose);
  }, [onClose]);

  useEffect(() => {
    if (!playing) return undefined;
    const tick = setInterval(() => setIndex((i) => Math.min(i + 1, last)), CFG.playStepMs);
    return () => clearInterval(tick);
  }, [playing, last]);
  useEffect(() => {
    if (playing && index >= last) setPlaying(false);
  }, [playing, index, last]);

  const close = () => ref.current.close();
  const play = () => {
    if (playing) return setPlaying(false);
    if (index >= last) setIndex(0);
    return setPlaying(true);
  };
  const step = (d) => {
    setPlaying(false);
    setIndex((i) => Math.max(0, Math.min(last, i + d)));
  };

  const names = (ids) => ids.map((id) => cameraLabel(data, id)).join(', ');
  const m = data.weeks[index];
  const r = v.readings[index];
  const weekText = `Week ${m.week} · ${m.date}${index === last ? ' (latest)' : ''} · ${r.pct != null ? `${r.pct}%` : 'no usable reading'}`;
  const shownCams = (cam ? [cam] : zone.seenBy).slice().sort((a, b) => {
    const aBase = Boolean(a?.endsWith('_baseline'));
    const bBase = Boolean(b?.endsWith('_baseline'));
    if (aBase !== bBase) return aBase ? -1 : 1;
    return 0;
  });
  const frame = current && current.entries.map((e) => e.c).find((c) => c && c.timestamp);

  let number;
  if (metric === 'height') {
    number = { big: 'Not measured', lines: ['The data has no height measurement yet.'] };
  } else if (metric === 'gap') {
    number = { big: 'Not measured', lines: ['The data has no reported figure yet, so reported and measured cannot be compared.'] };
  } else if (v.range) {
    const counted = zone.seenBy.filter((id) => !cameraIssue(cameraEntry(latest, id)));
    number = {
      big: `${v.range[0]} to ${v.range[1]}%`,
      small: 'no single safe number',
      lines: [`Source: ${names(counted)} disagree · week ${latest.week} (${latest.date}).`, 'Check each camera in the table below.'],
    };
  } else if (current && current.pct != null) {
    number = {
      big: `${current.pct}%`,
      small: 'cleared since baseline · range not measured',
      lines: [
        `Source: ${names(current.cameraIds)}${frame ? ` · frame ${showTimestamp(frame.timestamp)}` : ''} · week ${latest.week} · confidence not measured.`,
        `All counted cameras this week: ${latest.clearance_percent}% (lowest ${latest.clearance_min_pct}%, highest ${latest.clearance_max_pct}%), ${VERDICT_TEXT[latest.verdict] || latest.verdict}.`,
        `${stripLabel(v, v.strip)}. Cleared only counts if it holds for ${weeksText(CFG.clearedWeeks)} in a row.`,
      ],
    };
  } else {
    number = {
      big: 'No safe number',
      lines: [v.lastGood ? `Last good reading: ${v.lastGood.pct}% at week ${v.lastGood.week} (${v.lastGood.date}).` : 'No earlier good reading.'],
    };
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby="evidence-title"
      onClick={(e) => e.target === ref.current && close()}
      className="open:flex open:flex-col p-0 border-0 !m-auto w-[min(1080px,calc(100vw_-_32px))] max-w-none max-h-[calc(100dvh_-_32px)] rounded-2xl bg-panel text-ink shadow-2xl overflow-hidden backdrop:bg-ink/60 max-sm:w-screen max-sm:h-dvh max-sm:max-h-none max-sm:rounded-none"
    >
      <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-line">
        <h2 id="evidence-title" className="text-base font-bold flex flex-wrap items-center gap-2">
          {zone.label}
          {cam && zone.measuredBy[0] !== cam ? `, ${cameraLabel(data, cam)}` : ''}
          <StatusPill v={v} />
        </h2>
        <button type="button" onClick={close} className={button}>
          Close
        </button>
      </div>

      <div className="p-4 overflow-auto flex flex-col gap-4">
        <div className="space-y-1">
          <p className="text-sm text-ink">{v.reason}</p>
          {v.detail && <p className="text-xs text-muted-ink">{v.detail}</p>}
        </div>

        <div role="group" aria-label="Which number to inspect" className="flex flex-wrap gap-2">
          {METRICS.map(([id, text]) => (
            <button key={id} type="button" aria-pressed={metric === id} onClick={() => setMetric(id)} className={toggle(metric === id)}>
              {text}
            </button>
          ))}
        </div>
        <div role="group" aria-label="Camera view" className="flex flex-wrap gap-2">
          {zone.seenBy.map((id) => (
            <button key={id} type="button" aria-pressed={cam === id} onClick={() => setCam(id)} className={toggle(cam === id)}>
              {cameraLabel(data, id)}
            </button>
          ))}
          <button type="button" aria-pressed={!cam} onClick={() => setCam(null)} className={toggle(!cam)}>
            All cameras
          </button>
        </div>

        <div className={`grid gap-3 md:grid-cols-[auto_1fr] md:items-center p-4 rounded-xl bg-canvas border border-line border-l-4 ${EDGE[v.status]}`}>
          <div>
            <p className="text-[28px] font-bold leading-tight tabular-nums">{number.big}</p>
            {number.small && <p className="text-xs font-mono text-muted-ink">{number.small}</p>}
          </div>
          <div className="space-y-1 text-sm">
            {number.lines.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </div>
        </div>

        <div className={shownCams.length > 1 ? 'grid gap-3 md:grid-cols-2' : 'flex'}>
          {shownCams.map((id) => (
            <CameraFrame key={id} m={m} id={id} data={data} wide={shownCams.length === 1} />
          ))}
        </div>

        <div role="group" aria-label="Week controls" className="flex flex-wrap items-center gap-2 p-3 border border-line rounded-xl">
          <button type="button" onClick={play} aria-label={playing ? 'Pause' : 'Play through the weeks'} className={button}>
            {playing ? <Pause className="w-4 h-4" aria-hidden="true" /> : <Play className="w-4 h-4" aria-hidden="true" />}
            {playing ? 'Pause' : 'Play'}
          </button>
          <button type="button" onClick={() => step(-1)} aria-label="Previous week" className={button}>
            <ChevronLeft className="w-5 h-5" aria-hidden="true" />
          </button>
          <button type="button" onClick={() => step(1)} aria-label="Next week" className={button}>
            <ChevronRight className="w-5 h-5" aria-hidden="true" />
          </button>
          <label className="flex-1 min-w-[180px]">
            <span className="sr-only">Choose a stored week</span>
            <input
              type="range"
              min="0"
              max={last}
              step="1"
              value={index}
              aria-valuetext={weekText}
              onChange={(e) => {
                setPlaying(false);
                setIndex(Number(e.target.value));
              }}
              className="w-full h-11 accent-accent-ink cursor-pointer"
            />
          </label>
          <output className="text-xs font-mono font-semibold text-ink">{weekText}</output>
          <span className="text-xs font-mono text-muted-ink">{metric === 'height' ? 'Height map' : 'Model mask'}: not measured</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs border-collapse">
            <caption className="sr-only">
              Readings per camera for week {m.week}, {m.date}
            </caption>
            <thead>
              <tr className="text-left text-muted-ink border-b border-concrete">
                {['Camera', 'Cleared', 'Range', 'Confidence', 'Counted in the number'].map((h) => (
                  <th key={h} scope="col" className="py-2 px-2 font-semibold">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.cameras.map(({ id, label }) => {
                const c = cameraEntry(m, id);
                const issue = cameraIssue(c);
                if (!zone.seenBy.includes(id)) {
                  return (
                    <tr key={id} className="border-b border-line">
                      <th scope="row" className="py-2 px-2 text-left font-semibold">{label}</th>
                      <td colSpan={4} className="py-2 px-2 text-muted-ink">Does not see this zone</td>
                    </tr>
                  );
                }
                return (
                  <tr key={id} className="border-b border-line align-top">
                    <th scope="row" className="py-2 px-2 text-left font-semibold text-ink">{label}</th>
                    <td className="py-2 px-2 font-mono">{c && c.status === 'ACTIVE' ? `${c.clearance_pct}%` : 'No frame'}</td>
                    <td className="py-2 px-2 text-muted-ink">Not measured</td>
                    <td className="py-2 px-2 text-muted-ink">Not measured</td>
                    <td className="py-2 px-2">
                      <CountedChip counted={!issue} />
                      {issue && (
                        <span className="block mt-1 text-ink">
                          {UNSURE_LABEL[issue]}
                          {c && c.exclusion_detail ? `: ${c.exclusion_detail}` : ''}
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="space-y-1.5 text-xs">
          <h3 className="text-sm font-semibold text-ink">Week {m.week} notes</h3>
          <p>
            <span className="font-mono text-muted-ink">Verdict: </span>
            {VERDICT_TEXT[m.verdict] || m.verdict}
            {m.revised_after_discussion ? ', after the cameras re-checked against each other' : ''}. {m.notes}
          </p>
          {shownCams.map((id) => {
            const c = cameraEntry(m, id);
            if (!c || c.status !== 'ACTIVE') return null;
            return (
              <p key={id}>
                <span className="font-mono text-muted-ink">{cameraLabel(data, id)}: </span>
                {c.evidence}
                {c.change_since_previous_week ? ` Since the previous week: ${c.change_since_previous_week}` : ''}
                {c.progress_dropped && c.drop_explanation ? ` Progress dropped: ${c.drop_explanation}` : ''}
              </p>
            );
          })}
        </div>

        <div className="space-y-2">
          <h3 className="text-sm font-semibold text-ink">Does it stay cleared?</h3>
          <WeekStrip cells={v.strip} label={stripLabel(v, v.strip)} className="flex-wrap" cellClassName="flex-none w-3 h-5" />
          <div className="flex flex-wrap justify-between gap-2 text-xs font-mono text-muted-ink">
            <span>
              Week {data.weeks[0].week} · {data.weeks[0].date}
            </span>
            <span>
              Week {latest.week} · {latest.date} (latest)
            </span>
          </div>
          <div className="flex flex-wrap gap-4 text-xs">
            {LEGEND.map(([k, text]) => (
              <span key={k} className="inline-flex items-center gap-1.5">
                <span className={`inline-block w-5 h-3 rounded-sm border-2 ${CELL[k]}`} aria-hidden="true" />
                {text}
              </span>
            ))}
          </div>
        </div>

        <p className="text-xs text-muted-ink">
          Photos are the stored noon frame of each week. Play clip cuts a short video from the source footage. Model mask and
          height map are not measured yet.
        </p>
      </div>
    </dialog>
  );
}
