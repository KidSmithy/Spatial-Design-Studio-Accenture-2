import React, { useEffect, useMemo, useState } from 'react';
import {
  FileText, ChevronLeft, ChevronRight, RefreshCw, TrendingUp, TrendingDown, AlertTriangle, EyeOff, TreePine,
  Video, VideoOff, MessageCircle, Camera, ChevronDown, Info,
} from 'lucide-react';
import { api, showTimestamp } from '../api';
import ErrorBox from './ErrorBox';
import ClipPlayer from './ClipPlayer';
import CameraOfflinePlaceholder from './CameraOfflinePlaceholder';

const EVENT_STYLE = {
  PROGRESS: { icon: TrendingUp, label: 'Progress' },
  REGRESSION: { icon: TrendingDown, label: 'Progress drop' },
  DISPUTE: { icon: AlertTriangle, label: 'Cameras disagree' },
  OCCLUSION: { icon: EyeOff, label: 'View blocked' },
  TREES_BOXED: { icon: TreePine, label: 'Tree protection' },
  CAMERA_ONLINE: { icon: Video, label: 'Camera online' },
  CAMERA_OFFLINE: { icon: VideoOff, label: 'Camera offline' },
};

const SEVERITY_STYLE = {
  warning: 'border-l-critical',
  notice: 'border-l-warn',
  info: 'border-l-concrete',
};

const monthLabel = (key) => {
  const [y, m] = key.split('-').map(Number);
  return new Date(y, m - 1, 1).toLocaleString('en', { month: 'long', year: 'numeric' });
};

const monthRange = (key) => {
  const [y, m] = key.split('-').map(Number);
  const last = new Date(y, m, 0).getDate();
  return [`${key}-01`, `${key}-${String(last).padStart(2, '0')}`];
};

const signed = (n) => `${n > 0 ? '+' : ''}${n}`;

// Runs an API request whenever `url` changes and ignores answers that arrive after a newer request
function useRequest(url) {
  const [state, setState] = useState({ data: null, error: null, loading: !!url });
  useEffect(() => {
    if (!url) {
      setState({ data: null, error: null, loading: false });
      return undefined;
    }
    let current = true;
    setState({ data: null, error: null, loading: true });
    api(url)
      .then((data) => current && setState({ data, error: null, loading: false }))
      .catch((error) => current && setState({ data: null, error, loading: false }));
    return () => {
      current = false;
    };
  }, [url]);
  return state;
}

function Chip({ children, className = '' }) {
  return (
    <span className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded border uppercase tracking-wide ${className}`}>
      {children}
    </span>
  );
}

function Stat({ label, value, sub, tone = 'text-ink' }) {
  return (
    <div className="bg-panel border border-line rounded-xl p-4">
      <p className="text-[11px] font-medium text-muted uppercase tracking-wider">{label}</p>
      <p className={`text-2xl font-bold mt-1 ${tone}`}>{value}</p>
      {sub && <p className="text-[11px] text-muted mt-1 font-mono">{sub}</p>}
    </div>
  );
}

function Narrative({ state, onRegenerate }) {
  return (
    <section aria-label="Period briefing" className="bg-panel border border-line rounded-xl p-5 md:p-6 space-y-4">
      <div className="flex items-center justify-between gap-3 pb-3 border-b border-line">
        <div className="flex items-center gap-2.5">
          <FileText className="w-4 h-4 text-ink/70" />
          <h2 className="text-sm font-semibold tracking-wide uppercase text-ink">
            Period Synthesis & Inspection Dispatch
          </h2>
        </div>
        {state.data && (
          <button
            onClick={onRegenerate}
            className="flex items-center gap-1.5 text-xs font-mono text-muted hover:text-ink transition"
            title="Re-run synthesis from the stored measurements"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Re-run synthesis
          </button>
        )}
      </div>

      {state.loading && (
        <div role="status" className="space-y-2.5 py-2 animate-pulse">
          <div className="h-4 bg-line rounded w-3/4" />
          <div className="h-3 bg-line rounded w-full" />
          <div className="h-3 bg-line rounded w-11/12" />
          <div className="h-3 bg-line rounded w-2/3" />
          <p className="text-xs text-muted font-mono pt-1">Synthesizing briefing from recorded measurements… about 15 s the first time.</p>
        </div>
      )}

      {state.error && <ErrorBox title="The synthesis briefing could not be generated" error={state.error} />}

      {state.data && (
        <div className="space-y-4 text-sm">
          <div>
            <p className="text-base font-semibold text-ink leading-snug">{state.data.headline}</p>
            <p className="text-ink/90 leading-relaxed mt-1.5">{state.data.summary}</p>
          </div>

          {state.data.key_findings.length > 0 && (
            <div className="pt-2 border-t border-line/60">
              <p className="text-[11px] font-mono font-medium text-muted uppercase tracking-wider mb-2">Key findings</p>
              <ul className="list-disc pl-5 space-y-1 text-ink/85">
                {state.data.key_findings.map((f) => (
                  <li key={f}>{f}</li>
                ))}
              </ul>
            </div>
          )}

          {state.data.recommendations.length > 0 && (
            <div className="pt-2 border-t border-line/60">
              <p className="text-[11px] font-mono font-medium text-muted uppercase tracking-wider mb-2">Suggested checks & action items</p>
              <ul className="list-disc pl-5 space-y-1 text-ink/85">
                {state.data.recommendations.map((f) => (
                  <li key={f}>{f}</li>
                ))}
              </ul>
            </div>
          )}

          {state.data.caveats.length > 0 && (
            <div className="rounded-lg bg-canvas border border-line p-3 text-xs text-muted mt-3">
              <p className="flex items-center gap-1.5 font-medium text-ink mb-1">
                <Info className="w-3.5 h-3.5" /> Limits of this data
              </p>
              <ul className="list-disc pl-5 space-y-1">
                {state.data.caveats.map((f) => (
                  <li key={f}>{f}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function TrendChart({ series, events }) {
  const W = 1100;
  const H = 170;
  const PX = 70;
  const PY = 24;
  const n = series.length;
  const x = (i) => (n === 1 ? W / 2 : PX + (i * (W - PX * 2)) / (n - 1));
  const y = (v) => H - PY - (v / 100) * (H - PY * 2);
  const indexOfDate = (d) => series.findIndex((p) => p.date === d);
  const path = series.map((p, i) => `${i === 0 ? 'M' : 'L'} ${x(i)} ${y(p.clearance_percent)}`).join(' ');
  const marked = events.filter((e) => e.severity !== 'info' && indexOfDate(e.date) >= 0);

  return (
    <section aria-label="Progress trend" className="bg-panel border border-line rounded-xl p-4">
      <p className="text-sm font-semibold mb-1">Progress since baseline in this period</p>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label="Progress percent at each weekly milestone">
        {[0, 50, 100].map((v) => (
          <g key={v}>
            <line x1={PX} x2={W - PX} y1={y(v)} y2={y(v)} stroke="#E2E0D8" strokeDasharray="3 4" />
            <text x={PX - 28} y={y(v) + 3} textAnchor="end" fontSize="11" fill="#78756E" fontFamily="monospace">{v}%</text>
          </g>
        ))}
        {n > 1 && <path d={path} fill="none" stroke="#C85A32" strokeWidth="2" />}
        {series.map((p, i) => (
          <g key={p.date}>
            <circle
              cx={x(i)}
              cy={y(p.clearance_percent)}
              r="4.5"
              fill={p.in_period ? '#C85A32' : '#FFFFFF'}
              stroke="#C85A32"
              strokeWidth="2"
            />
            <text x={x(i)} y={y(p.clearance_percent) - 10} textAnchor="middle" fontSize="12" fontWeight="700" fill="#1F1E1B" fontFamily="monospace">
              {p.clearance_percent}%
            </text>
            <text x={x(i)} y={H - 4} textAnchor="middle" fontSize="11" fill="#78756E" fontFamily="monospace">
              {p.date.slice(5)}
            </text>
          </g>
        ))}
        {marked.map((e) => (
          <circle
            key={e.id}
            cx={x(indexOfDate(e.date))}
            cy={PY - 6}
            r="4"
            fill={e.severity === 'warning' ? '#B93829' : '#D99B26'}
          >
            <title>{e.title}</title>
          </circle>
        ))}
      </svg>
      {series.some((p) => !p.in_period) && (
        <p className="text-[11px] text-muted font-mono">Hollow point: the milestone just before the period, for comparison.</p>
      )}
    </section>
  );
}

function EventCard({ event, onAsk, onOpenCameras, compareLabel, milestone }) {
  const style = EVENT_STYLE[event.type] || EVENT_STYLE.OCCLUSION;
  const Icon = style.icon;
  // Baseline reference image always goes on the left (first), followed by the primary/active camera
  const frames = [...event.frames].sort((a, b) => {
    const aBase = Boolean(a.is_baseline || a.camera_id?.endsWith('_baseline'));
    const bBase = Boolean(b.is_baseline || b.camera_id?.endsWith('_baseline'));
    if (aBase !== bBase) return aBase ? -1 : 1;
    return (b.camera_id === event.camera_id) - (a.camera_id === event.camera_id);
  });
  const offlineCameras = milestone?.cameras?.filter((c) => c.status !== 'ACTIVE') || [];
  const totalCards = frames.length + offlineCameras.length;

  return (
    <article className={`bg-panel border border-line border-l-4 ${SEVERITY_STYLE[event.severity]} rounded-xl p-4 space-y-3`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-start gap-2.5">
          <Icon className="w-5 h-5 text-accent mt-0.5 shrink-0" />
          <div>
            <h3 className="text-sm font-semibold text-ink">{event.title}</h3>
            <p className="text-[11px] text-muted font-mono">
              {event.date} • week {event.week}
            </p>
          </div>
        </div>
        <Chip className="bg-canvas text-muted border-line">{style.label}</Chip>
      </div>

      {event.detail && (
        <div className="text-sm text-ink/90">
          <p className="text-[11px] font-medium text-muted uppercase tracking-wider mb-0.5">Arbiter Record</p>
          <p className="leading-relaxed">{event.detail}</p>
        </div>
      )}

      <div className={`grid ${totalCards > 1 ? 'grid-cols-1 md:grid-cols-2' : 'grid-cols-1'} gap-4`}>
        {frames.map((f) => (
          <figure key={f.camera_id} className="space-y-1.5">
            <div className="relative aspect-video rounded-lg overflow-hidden bg-ink">
              <ClipPlayer date={event.date} cameraId={f.camera_id} poster={f.frame_url} label={f.camera_label} />
              <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
                {f.camera_label} • {showTimestamp(f.timestamp).slice(11)}
              </span>
            </div>
            <figcaption className="text-[11px] text-muted leading-snug space-y-1">
              <p>
                <span className={f.included ? 'text-positive font-semibold' : 'text-warn font-semibold'}>
                  {f.included ? 'Counted' : 'Left out'}
                </span>
                {f.clearance_percent != null ? ` • progress ${f.clearance_percent}%` : ''}
                {f.evidence ? ` — ${f.evidence}` : ''}
              </p>
              {f.comparison && <p><span className="font-semibold text-ink">Compared with {compareLabel}:</span> {f.comparison}</p>}
              {f.progress_dropped && (
                <p className="text-critical"><span className="font-semibold">Progress dropped.</span> {f.drop_explanation}</p>
              )}
            </figcaption>
          </figure>
        ))}

        {offlineCameras.map((c) => (
          <figure key={c.camera_id} className="space-y-1.5">
            <div className="relative aspect-video rounded-lg overflow-hidden bg-ink">
              <CameraOfflinePlaceholder
                cameraLabel={c.camera_label}
                date={event.date}
                detail={c.exclusion_detail}
              />
              <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
                {c.camera_label}
              </span>
            </div>
            <figcaption className="text-[11px] text-muted leading-snug space-y-1">
              <p>
                <span className="text-critical font-semibold uppercase font-mono">
                  CAMERA OFFLINE
                </span>
                <span className="text-muted font-mono"> • excluded from clearance</span>
              </p>
              {c.exclusion_detail && (
                <p className="text-[10px] text-muted font-mono">{c.exclusion_detail}</p>
              )}
            </figcaption>
          </figure>
        ))}
      </div>

      <div className="flex flex-wrap gap-2 pt-1">
        <button
          onClick={() => onAsk(`Explain what happened in week ${event.week} (${event.date}): ${event.title}.`)}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-accent text-white text-xs font-medium hover:opacity-90 transition"
        >
          <MessageCircle className="w-3.5 h-3.5" /> Ask AI about this
        </button>
        <button
          onClick={() => onOpenCameras(event.date)}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-canvas border border-line text-xs font-medium hover:bg-line transition"
        >
          <Camera className="w-3.5 h-3.5" /> Investigate this date
        </button>
      </div>
    </article>
  );
}

function MilestoneRow({ m, milestone }) {
  const [open, setOpen] = useState(false);
  const change = m.change_vs_reference;
  const offlineCameras = milestone?.cameras?.filter((c) => c.status !== 'ACTIVE') || [];
  return (
    <div className="border-b border-line last:border-b-0">
      <button
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left hover:bg-canvas transition"
      >
        <span className="flex items-center gap-3 text-sm">
          <span className="font-mono text-muted w-24">W{m.week} {m.date.slice(5)}</span>
          <span className="font-semibold">{m.clearance_percent}%</span>
          {change !== null && change !== 0 && (
            <span
              className={`text-xs font-mono ${change > 0 ? 'text-positive' : 'text-critical'}`}
              title={`Change versus ${m.reference_label}`}
            >
              {signed(change)}
            </span>
          )}
        </span>
        <span className="flex items-center gap-2">
          {m.revised_after_discussion && <Chip className="bg-accent/10 text-accent border-accent/40">cameras re-checked</Chip>}
          <Chip className="bg-canvas text-muted border-line">{m.verdict.replace('_', ' ')}</Chip>
          <ChevronDown className={`w-4 h-4 text-muted transition ${open ? 'rotate-180' : ''}`} />
        </span>
      </button>
      {open && (
        <div className="px-4 pb-4 space-y-2 text-sm">
          <p className="leading-relaxed">{m.reasoning}</p>
          <p className="text-xs text-muted font-mono">
            {change === null ? `No milestone to compare with (${m.reference_label}).` : `${signed(change)} points versus ${m.reference_label}.`}
          </p>
          <ul className="space-y-3 text-xs text-muted">
            {m.frames.map((f) => (
              <li key={f.camera_id} className="flex gap-3">
                {f.baseline_frame_url && (
                  <figure className="shrink-0 w-28">
                    <img src={f.baseline_frame_url} alt={`${f.camera_label} baseline`} className="w-full aspect-video object-cover rounded border border-line" />
                    <figcaption className="text-[10px] text-center mt-0.5">Baseline</figcaption>
                  </figure>
                )}
                <div className="space-y-0.5">
                  <p>
                    <span className="font-semibold text-ink">{f.camera_label}</span>{' '}
                    <span className={f.included ? 'text-positive' : 'text-warn'}>({f.included ? 'counted' : 'left out'})</span>
                    {f.clearance_percent != null ? ` progress ${f.clearance_percent}%` : ''}: {f.evidence}
                  </p>
                  {f.comparison && <p><span className="font-semibold text-ink">Versus {m.reference_label}:</span> {f.comparison}</p>}
                  {f.progress_dropped && (
                    <p className="text-critical"><span className="font-semibold">Progress dropped.</span> {f.drop_explanation}</p>
                  )}
                </div>
              </li>
            ))}
            {offlineCameras.map((c) => (
              <li key={c.camera_id} className="flex gap-3">
                <div className="shrink-0 w-28 aspect-video rounded overflow-hidden border border-line bg-ink">
                  <CameraOfflinePlaceholder cameraLabel={c.camera_label} date={m.date} detail={c.exclusion_detail} />
                </div>
                <div className="space-y-0.5">
                  <p>
                    <span className="font-semibold text-ink">{c.camera_label}</span>{' '}
                    <span className="text-critical font-mono font-bold text-[10px] uppercase px-1.5 py-0.5 rounded bg-critical/10 border border-critical/30">CAMERA OFFLINE</span>
                  </p>
                  <p className="text-xs text-muted font-mono">{c.exclusion_detail || 'No footage recorded near the evaluation timestamp.'}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export default function InsightsPage({ timeline, selectedDate, onSelectDate, onAsk, onOpenCameras, zone = 'spidle' }) {
  const [mode, setMode] = useState('week');
  const [monthPick, setMonthPick] = useState('');
  const [showRoutine, setShowRoutine] = useState(false);
  const [refresh, setRefresh] = useState({ query: '', n: 0 });

  const milestones = timeline.data ? timeline.data.milestones : [];
  const dates = milestones.map((m) => m.date);
  const weekDate = dates.includes(selectedDate) ? selectedDate : dates[dates.length - 1];
  const weekIndex = dates.indexOf(weekDate);
  const months = useMemo(() => [...new Set(dates.map((d) => d.slice(0, 7)))], [dates.join(',')]);
  const month = months.includes(monthPick) ? monthPick : weekDate ? weekDate.slice(0, 7) : '';

  const currentMilestone = timeline?.data?.milestones?.find((m) => m.date === weekDate);
  const currentOfflineCameras = currentMilestone?.cameras?.filter((c) => c.status !== 'ACTIVE') || [];

  const [start, end] = !weekDate ? ['', ''] : mode === 'week' ? [weekDate, weekDate] : monthRange(month);
  const query = start ? `start=${start}&end=${end}&compare=${mode}&zone=${encodeURIComponent(zone)}` : '';
  const insights = useRequest(query ? `/api/insights?${query}` : null);
  // Regenerate applies only to the period it was clicked for; `n` makes each click a new request
  const forceRefresh = refresh.query === query ? `&refresh=true&n=${refresh.n}` : '';
  const narrative = useRequest(query ? `/api/insights/narrative?${query}${forceRefresh}` : null);

  if (timeline.loading) {
    return <div className="bg-panel border border-line rounded-xl p-6 text-sm text-muted font-mono">Loading timeline…</div>;
  }
  if (timeline.error) return <ErrorBox title="Timeline unavailable" error={timeline.error} />;

  const data = insights.data;
  const visibleEvents = data ? data.events.filter((e) => showRoutine || e.severity !== 'info') : [];
  const routineCount = data ? data.events.length - data.events.filter((e) => e.severity !== 'info').length : 0;

  return (
    <div className="space-y-6">
      <section aria-label="Choose a period" className="bg-panel border border-line rounded-xl p-4 flex flex-wrap items-center gap-4">
        <div role="group" aria-label="Period type" className="flex p-1 rounded-lg bg-canvas border border-line text-sm">
          {[
            ['week', 'Week'],
            ['month', 'Month'],
          ].map(([id, text]) => (
            <button
              key={id}
              onClick={() => setMode(id)}
              aria-pressed={mode === id}
              className={`px-4 py-1.5 rounded-md font-medium transition ${mode === id ? 'bg-accent text-white' : 'text-muted hover:text-ink'}`}
            >
              {text}
            </button>
          ))}
        </div>

        {mode === 'week' ? (
          <div className="flex items-center gap-2">
            <button
              onClick={() => onSelectDate(dates[weekIndex - 1])}
              disabled={weekIndex <= 0}
              aria-label="Previous week"
              className="p-1.5 rounded-lg border border-line bg-canvas hover:bg-line disabled:opacity-40"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <select
              aria-label="Week"
              value={weekDate}
              onChange={(e) => onSelectDate(e.target.value)}
              className="px-3 py-1.5 rounded-lg border border-line bg-canvas text-sm font-mono"
            >
              {milestones.map((m) => (
                <option key={m.date} value={m.date}>
                  Week {m.week} · {m.date}
                </option>
              ))}
            </select>
            <button
              onClick={() => onSelectDate(dates[weekIndex + 1])}
              disabled={weekIndex >= dates.length - 1}
              aria-label="Next week"
              className="p-1.5 rounded-lg border border-line bg-canvas hover:bg-line disabled:opacity-40"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        ) : (
          <select
            aria-label="Month"
            value={month}
            onChange={(e) => setMonthPick(e.target.value)}
            className="px-3 py-1.5 rounded-lg border border-line bg-canvas text-sm font-mono"
          >
            {months.map((m) => (
              <option key={m} value={m}>
                {monthLabel(m)}
              </option>
            ))}
          </select>
        )}

        <p className="text-xs text-muted font-mono ml-auto">
          {data ? `${data.label} • ${data.stats.milestones} weekly milestone${data.stats.milestones === 1 ? '' : 's'}` : ''}
        </p>
      </section>

      {insights.error && <ErrorBox title="Insights unavailable" error={insights.error} />}
      {insights.loading && (
        <div role="status" className="bg-panel border border-line rounded-xl p-6 text-sm text-muted font-mono">
          Loading insights…
        </div>
      )}

      {data && (
        <>
          {/* Full-width Incidents and events */}
          <section aria-label="Incidents and events" className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold">Incidents and events</h2>
                <p className="text-xs text-muted">
                  Found by comparing consecutive weekly readings. Press play on any camera to watch the footage for that date.
                </p>
              </div>
              {routineCount > 0 && (
                <button
                  onClick={() => setShowRoutine(!showRoutine)}
                  aria-pressed={showRoutine}
                  className="text-xs px-3 py-1.5 rounded-lg border border-line bg-canvas hover:bg-line transition"
                >
                  {showRoutine ? 'Hide' : 'Show'} {routineCount} routine notice{routineCount === 1 ? '' : 's'}
                </button>
              )}
            </div>

            {visibleEvents.length === 0 && (
              <div className="bg-panel border border-line rounded-xl p-5 text-sm text-muted">
                No notable events in {data.label}. Progress changed by less than 8 points, the cameras agreed, and no camera was
                lost. {routineCount > 0 ? 'Routine notices are hidden.' : ''}
              </div>
            )}
            {visibleEvents.length === 0 && currentOfflineCameras.length > 0 && (
              <EventCard
                key={`offline-${currentMilestone.date}`}
                event={{
                  id: `offline-${currentMilestone.date}`,
                  type: 'CAMERA_OFFLINE',
                  severity: 'warning',
                  week: currentMilestone.week,
                  date: currentMilestone.date,
                  title: `${currentOfflineCameras.map((c) => c.camera_label).join(' & ')} Offline`,
                  detail: currentMilestone.notes || currentOfflineCameras.map((c) => c.exclusion_detail).filter(Boolean).join(' ') || 'Camera feed is offline on this milestone date.',
                  frames: currentMilestone.cameras.filter((c) => c.status === 'ACTIVE').map((c) => ({
                    camera_id: c.camera_id,
                    camera_label: c.camera_label,
                    timestamp: c.timestamp,
                    frame_url: c.frame_url,
                    included: c.included,
                    evidence: c.evidence,
                    clearance_percent: c.clearance_pct,
                    baseline_frame_url: c.baseline_frame_url,
                    comparison: c.change_since_previous_week,
                  })),
                }}
                onAsk={onAsk}
                onOpenCameras={onOpenCameras}
                compareLabel={mode === 'week' ? 'the previous week' : 'a month earlier'}
                milestone={currentMilestone}
              />
            )}
            {visibleEvents.map((e) => (
              <EventCard
                key={e.id}
                event={e}
                onAsk={onAsk}
                onOpenCameras={onOpenCameras}
                compareLabel={mode === 'week' ? 'the previous week' : 'a month earlier'}
                milestone={timeline?.data?.milestones?.find((m) => m.date === e.date)}
              />
            ))}
          </section>

          {/* Period synthesis dispatch below incidents */}
          <Narrative state={narrative} onRegenerate={() => setRefresh({ query, n: refresh.n + 1 })} />

          <section aria-label="Period figures" className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
            <Stat
              label="Progress since start"
              value={`${data.stats.end_clearance_percent}%`}
              sub={`${signed(data.stats.clearance_change)} pts vs ${data.series[0].in_period ? 'period start' : 'previous week'}`}
              tone={data.stats.clearance_change < 0 ? 'text-critical' : 'text-accent'}
            />
            <Stat label="Surface scraped" value={`${data.stats.end_surface_scraped_pct}%`} />
            <Stat label="Boxed trees" value={data.stats.trees_boxed} sub="highest seen so far" />
            <Stat
              label="Camera disputes"
              value={data.stats.disputes}
              tone={data.stats.disputes ? 'text-critical' : 'text-ink'}
              sub={`avg spread ${data.stats.average_spread_pct} pts`}
            />
            <Stat
              label="One camera counted"
              value={`${data.stats.single_source_milestones}/${data.stats.milestones}`}
              sub="weeks on a single source"
            />
            <Stat label="Views left out" value={data.stats.occluded_readings} sub="blocked or site not in view" />
          </section>

          <TrendChart series={data.series} events={data.events} />

          <section aria-label="Weekly reasoning" className="space-y-2">
            <h2 className="text-base font-semibold">Week-by-week reasoning</h2>
            <div className="bg-panel border border-line rounded-xl overflow-hidden">
              {data.milestones.map((m) => (
                <MilestoneRow
                  key={m.date}
                  m={m}
                  milestone={timeline?.data?.milestones?.find((item) => item.date === m.date)}
                />
              ))}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
