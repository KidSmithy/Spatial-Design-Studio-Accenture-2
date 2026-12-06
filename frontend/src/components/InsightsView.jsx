import React, { Suspense, lazy, useEffect, useMemo, useState } from 'react';
import { ArrowRight, ChevronLeft, ChevronRight } from 'lucide-react';
import { api, showTimestamp } from '../api';
import ErrorBox from './ErrorBox';
import InfoTip from './InfoTip';
import { zoneProgress } from './ZoneStatus';
import ClipPlayer from './ClipPlayer';
import CameraOfflinePlaceholder from './CameraOfflinePlaceholder';
import BeforeAfterSlider from './BeforeAfterSlider';
import SpidleStageViewer from './SpidleStageViewer';
import CambridgeStageViewer from './CambridgeStageViewer';
import HuntingtonStageViewer from './HuntingtonStageViewer';
import CivilStageViewer from './CivilStageViewer';
import SoilStrataViewer, { HUNTINGTON_STRATA_METRICS } from './SoilStrataViewer';
import SoilLayersCard from './SoilLayersCard';
import CivilVolumetricsPanel from './CivilVolumetricsPanel';
import { FOCUS } from './ZoneCard';
import { SITES_WITH_MODELS } from '../constants/siteModels';

// Insights tab in the new look. Same data and the same /api requests as InsightsPage + UnifiedMilestoneVerification,
// shown answer first: summary and what changed, then the evidence (video, before/after, 3D), then trend and reliability.
// Nothing is left out; it is reordered and reworded. Zone 4 (Huntington) also gets its extras here:
// the colour-overlay video, its stage viewer, the soil layers and the slab / footprint figures.

// The 3D library is large, so the viewer is loaded only when a site with models is shown
const ModelViewer = lazy(() => import('./ModelViewer'));

// ---------- helpers (same rules as InsightsPage / UnifiedMilestoneVerification) ----------

const DAY_MONTH = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const DAY_MONTH_YEAR = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const toDate = (iso) => new Date(`${iso.slice(0, 10)}T00:00:00Z`);
const dayMonth = (iso) => (iso ? DAY_MONTH.format(toDate(iso)) : '');
const dayMonthYear = (iso) => (iso ? DAY_MONTH_YEAR.format(toDate(iso)) : '');
const round1 = (n) => Math.round(n * 10) / 10;
const signedPct = (n) => `${n > 0 ? '+' : ''}${round1(n)}%`;

const monthLabel = (key) => {
  const [y, m] = key.split('-').map(Number);
  return new Date(y, m - 1, 1).toLocaleString('en', { month: 'long', year: 'numeric' });
};
const monthRange = (key) => {
  const [y, m] = key.split('-').map(Number);
  const last = new Date(y, m, 0).getDate();
  return [`${key}-01`, `${key}-${String(last).padStart(2, '0')}`];
};

const isBaseline = (c) => Boolean(c.is_baseline || c.camera_id?.endsWith('_baseline'));

// Camera check in plain words (the backend's verdict)
const VERDICT = {
  CONCURRENT_AGREEMENT: { short: 'Cameras agree', long: 'both camera views give the same reading', tone: 'text-positive' },
  DISPUTE: { short: 'Cameras disagree', long: 'the camera views give different readings', tone: 'text-warn' },
  SINGLE_SOURCE: { short: '1 camera', long: 'no second view to cross-check', tone: '' },
};
const verdictOf = (v) => VERDICT[v] || VERDICT.SINGLE_SOURCE;

// Strips camera and percentage preamble from the stored notes, leaving what was seen on the ground
function cleanPhysicalCondition(text = '') {
  if (!text) return '';
  return text
    .replace(/^(Single|Two|Three|\d+)\s+[^.]+monitoring[^.]*\.\s*/i, '')
    .replace(/^(Demolition|Clearance|Site)?\s*progress\s+measured\s+at\s+[\d.]+%?[^.]*\.\s*/i, '')
    .trim();
}
// Strips a "[Camera name]: " prefix from a camera comparison
const cleanCameraComparison = (text = '') => text.replace(/^\[.*?\]:\s*/, '').trim();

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

// ---------- building blocks ----------

const CARD = 'bg-panel rounded-[20px] p-[22px]';

function CardHead({ title, sub, info, children }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 className="text-[13px] font-semibold text-muted">{title}</h2>
        {sub && <p className="mt-1 text-xs text-muted">{sub}</p>}
      </div>
      <div className="flex items-center gap-2">
        {children}
        {info && <InfoTip text={info} />}
      </div>
    </div>
  );
}

// ---------- sections ----------

function PeriodBar({ mode, onMode, milestones, weekDate, weekIndex, onSelectDate, month, months, monthEndDate, refLabel, data, progress }) {
  const dates = milestones.map((m) => m.date);
  return (
    <section aria-label="Choose a period" className="bg-panel rounded-[20px] px-5 py-3.5 flex flex-wrap items-center gap-4">
      <div role="group" aria-label="Period type" className="flex p-1 rounded-full bg-canvas text-sm">
        {[
          ['week', 'Week'],
          ['month', 'Month'],
        ].map(([id, text]) => (
          <button
            key={id}
            type="button"
            onClick={() => onMode(id)}
            aria-pressed={mode === id}
            className={`px-4 py-1.5 rounded-full font-semibold transition ${mode === id ? 'bg-ink text-white' : 'text-muted hover:text-ink'} ${FOCUS}`}
          >
            {text}
          </button>
        ))}
      </div>

      {mode === 'week' ? (
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onSelectDate(dates[weekIndex - 1])}
            disabled={weekIndex <= 0}
            aria-label="Previous week"
            className={`w-9 h-9 rounded-full border border-line flex items-center justify-center hover:bg-canvas disabled:opacity-40 ${FOCUS}`}
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
          <select
            aria-label="Week"
            value={weekDate}
            onChange={(e) => onSelectDate(e.target.value)}
            className="rounded-full border border-line bg-panel px-4 py-2 text-sm font-bold cursor-pointer outline-none focus:ring-2 focus:ring-accent"
          >
            {milestones.map((m) => (
              <option key={m.date} value={m.date}>
                Week {m.week} · {dayMonthYear(m.date)}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => onSelectDate(dates[weekIndex + 1])}
            disabled={weekIndex >= dates.length - 1}
            aria-label="Next week"
            className={`w-9 h-9 rounded-full border border-line flex items-center justify-center hover:bg-canvas disabled:opacity-40 ${FOCUS}`}
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>
      ) : (
        <select
          aria-label="Month"
          value={month}
          onChange={(e) => onSelectDate(monthEndDate(e.target.value))}
          className="rounded-full border border-line bg-panel px-4 py-2 text-sm font-bold cursor-pointer outline-none focus:ring-2 focus:ring-accent"
        >
          {months.map((m) => (
            <option key={m} value={m}>
              {monthLabel(m)}
            </option>
          ))}
        </select>
      )}

      {refLabel && (
        <p className="text-sm text-muted">
          compared with <b className="text-ink">{refLabel}</b>
        </p>
      )}

      {/* Right: month summary, and a jump back to the latest week (the latest check itself is in the top bar) */}
      <div className="ml-auto flex flex-wrap items-center gap-2">
        {/* Month view only: how many weekly checks the month's figures are based on (in week view it would repeat the dropdown) */}
        {data && mode === 'month' && (
          <span className="rounded-full bg-canvas px-3 py-1.5 text-xs font-semibold text-muted">
            {data.label} · {data.stats.milestones} weekly check{data.stats.milestones === 1 ? '' : 's'}
          </span>
        )}
        {progress.latest && weekDate !== progress.latest.date && (
          <button
            type="button"
            onClick={() => onSelectDate(progress.latest.date)}
            className={`rounded-full bg-ink px-3.5 py-1.5 text-xs font-semibold text-white hover:opacity-90 ${FOCUS}`}
          >
            Go to latest week
          </button>
        )}
      </div>
    </section>
  );
}

function SummaryCard({ title, narrative, onRegenerate, stats, compareText, verdict, strata }) {
  const v = verdictOf(verdict);
  return (
    <section aria-label="Summary" className="bg-ink text-white rounded-[20px] p-[22px] h-full flex flex-col">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-[13px] font-semibold text-white/60">{title}</h2>
        <InfoTip dark text="Written by AI from the camera measurements for this period. Regenerate it if the measurements were updated." />
      </div>

      {narrative.loading && (
        <div role="status" className="mt-3 space-y-2 animate-pulse">
          <div className="h-5 rounded bg-white/15 w-11/12" />
          <div className="h-5 rounded bg-white/15 w-3/4" />
          <p className="pt-1 text-xs text-white/50">Writing the summary from the measurements… about 15 s the first time.</p>
        </div>
      )}
      {narrative.error && (
        <div className="mt-3">
          <ErrorBox title="The summary could not be written" error={narrative.error} />
        </div>
      )}
      {narrative.data?.headline && <p className="mt-3 text-[22px] leading-snug font-bold">{narrative.data.headline}</p>}
      {narrative.data && (
        <p className="mt-2 text-xs text-white/50">
          Summary written by AI from the camera measurements ·{' '}
          <button type="button" onClick={onRegenerate} className={`underline text-lavender hover:text-white ${FOCUS}`}>
            Regenerate summary
          </button>
        </p>
      )}

      <div className={`mt-auto pt-5 grid gap-4 border-t border-white/15 ${strata ? 'grid-cols-4' : 'grid-cols-3'}`}>
        <div>
          <p className="text-xs text-white/60">Cleared since Day 1</p>
          <p className="text-[30px] font-extrabold leading-tight tabular-nums">{stats.end_clearance_percent}%</p>
          <p className={`text-xs ${stats.clearance_change < 0 ? 'text-warn' : 'text-white/60'}`}>
            {stats.clearance_change === 0 ? `no change vs ${compareText}` : `${signedPct(stats.clearance_change)} vs ${compareText}`}
          </p>
        </div>
        {strata ? (
          <>
            <div>
              <p className="text-xs text-white/60">Cured concrete slab</p>
              <p className="text-[30px] font-extrabold leading-tight tabular-nums">{strata.slab.toFixed(1)}%</p>
              <p className="text-xs text-white/60">of the foundation bays</p>
            </div>
            <div>
              <p className="text-xs text-white/60">Worked footprint</p>
              <p className="text-[30px] font-extrabold leading-tight tabular-nums">{strata.footprint.toFixed(1)}%</p>
              <p className="text-xs text-white/60">stabilised pit floor</p>
            </div>
          </>
        ) : (
          <div>
            <p className="text-xs text-white/60">Surface scraped</p>
            <p className="text-[30px] font-extrabold leading-tight tabular-nums">{stats.end_surface_scraped_pct}%</p>
            <p className="text-xs text-white/60">of the ground's surface</p>
          </div>
        )}
        <div>
          <p className="text-xs text-white/60">Camera check</p>
          <p className={`mt-1.5 text-lg font-extrabold leading-tight ${v.tone}`}>{v.short}</p>
          <p className="text-xs text-white/60">{v.long}</p>
        </div>
      </div>
    </section>
  );
}

function WhatChangedCard({ mode, milestone, refMilestone, priorClearance, currentClearance, changeVsRef, scrapingPct, comparisons, multiCamera }) {
  const isWeek = mode === 'week';
  const badge =
    changeVsRef == null
      ? 'First week'
      : `${changeVsRef === 0 ? 'No change' : signedPct(changeVsRef)} · ${priorClearance != null ? `${round1(priorClearance)}%` : '0%'} → ${round1(currentClearance)}%`;
  return (
    <section aria-label="What changed" className={`${CARD} h-full`}>
      <CardHead
        title={isWeek ? 'What changed since last week' : 'What changed since last month'}
        info={`Change in % cleared between ${refMilestone ? `Week ${refMilestone.week}` : 'the previous check'} and Week ${milestone.week}. The written descriptions come from the camera footage.`}
      >
        <span className={`rounded-full px-3 py-1 text-xs font-bold ${changeVsRef < 0 ? 'bg-warn/15 text-warn-ink' : 'bg-canvas'}`}>{badge}</span>
      </CardHead>
      <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="rounded-2xl bg-canvas p-4">
          <p className="text-xs font-semibold text-muted">
            {isWeek ? 'Last week' : 'Last month'}
            {refMilestone ? ` · Week ${refMilestone.week} · ${dayMonth(refMilestone.date)}` : ''}
          </p>
          <p className="text-[26px] font-extrabold tabular-nums">
            {priorClearance != null ? `${round1(priorClearance)}%` : '—'} <span className="text-sm font-semibold text-muted">cleared</span>
          </p>
          <p className="mt-2 text-xs font-semibold text-muted">What the camera saw</p>
          <p className="mt-1 text-sm leading-relaxed">
            {cleanPhysicalCondition(refMilestone?.notes) || 'No earlier check to compare with.'}
          </p>
        </div>
        <div className="rounded-2xl bg-accent/10 p-4">
          <p className="text-xs font-semibold text-accent-ink">
            {isWeek ? 'This week' : 'This month'} · Week {milestone.week} · {dayMonth(milestone.date)}
          </p>
          <p className="text-[26px] font-extrabold tabular-nums">
            {round1(currentClearance)}%{' '}
            <span className="text-sm font-semibold text-muted">cleared · {round1(scrapingPct)}% surface scraped</span>
          </p>
          <p className="mt-2 text-xs font-semibold text-accent-ink">What changed</p>
          <div className="mt-1 space-y-2 text-sm leading-relaxed">
            {comparisons.length > 0 ? (
              comparisons.map((c) => (
                <p key={c.camera_id}>
                  {multiCamera && (
                    <span className="mr-1.5 rounded-full bg-accent/15 px-2 py-0.5 text-[11px] font-bold text-accent-ink">
                      {c.camera_label?.replace(/\s*\([^)]*\)/g, '') || c.camera_id}
                    </span>
                  )}
                  {cleanCameraComparison(c.comparison)}
                </p>
              ))
            ) : (
              <p>{cleanPhysicalCondition(milestone.notes) || 'Measured and verified from active site cameras.'}</p>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

function FootageCard({ milestone, cameras, offlineCameras, isDemolition, onOpenCameras, zone }) {
  const [colourOverlay, setColourOverlay] = useState(true); // Huntington only: colour-classified video or raw footage
  const [overlayMissing, setOverlayMissing] = useState(null); // date whose colour video failed to load; raw footage is shown instead
  const showOverlay = zone === 'huntington' && colourOverlay && overlayMissing !== milestone.date;
  const hasBaseline = cameras.some(isBaseline);
  const total = cameras.length + offlineCameras.length;
  const tag = 'absolute left-3 top-3 rounded-full bg-white/90 px-3 py-1 text-xs font-bold text-ink pointer-events-none';
  return (
    <section aria-label="Camera footage" className={`${CARD} space-y-4`}>
      <CardHead
        title={`Camera footage · ${dayMonthYear(milestone.date)}`}
        sub={hasBaseline ? "Day 1 photo on the left, this week's 5.5-second shift video on the right" : 'Press play on any camera to watch the 5.5-second shift video'}
      >
        {zone === 'huntington' && (
          <div role="group" aria-label="Video type" className="flex p-1 rounded-full bg-canvas text-xs">
            {[
              [true, 'Colour overlay'],
              [false, 'Raw footage'],
            ].map(([value, text]) => (
              <button
                key={text}
                type="button"
                onClick={() => setColourOverlay(value)}
                aria-pressed={colourOverlay === value}
                className={`px-3 py-1.5 rounded-full font-semibold transition ${colourOverlay === value ? 'bg-ink text-white' : 'text-muted hover:text-ink'} ${FOCUS}`}
              >
                {text}
              </button>
            ))}
          </div>
        )}
        <button
          type="button"
          onClick={() => onOpenCameras(milestone.date)}
          className={`flex items-center gap-1.5 rounded-full border border-line px-4 py-2 text-sm font-semibold hover:bg-canvas transition ${FOCUS}`}
        >
          Check day by day in Daily Inspection <ArrowRight className="w-4 h-4" aria-hidden="true" />
        </button>
      </CardHead>
      <div className={`grid gap-4 ${total > 1 ? 'grid-cols-1 md:grid-cols-2' : 'grid-cols-1 max-w-3xl mx-auto'}`}>
        {cameras.map((c) =>
          isBaseline(c) ? (
            <figure key={c.camera_id}>
              <div className="relative aspect-video rounded-2xl overflow-hidden bg-ink">
                <img src={c.frame_url || c.baseline_frame_url} alt={c.camera_label || 'Day 1 photo'} className="w-full h-full object-cover" />
                <span className={tag}>{isDemolition ? 'Day 1 · before demolition' : 'Day 1 · starting point'}</span>
              </div>
              <figcaption className="mt-2 text-xs text-muted">
                Starting point · {c.clearance_pct != null ? `${round1(c.clearance_pct)}% cleared` : 'Day 1'} ·{' '}
                {c.camera_label?.replace(/\s*\(Baseline\)/i, '') || 'Before work started'}
              </figcaption>
            </figure>
          ) : (
            <figure key={c.camera_id}>
              <div className="relative aspect-video rounded-2xl overflow-hidden bg-ink">
                {showOverlay ? (
                  <video
                    key={`colored-${milestone.date}`}
                    src={`/media/clips/huntington/huntington_${milestone.date}_colored_web.mp4`}
                    poster={c.frame_url}
                    controls
                    autoPlay
                    muted
                    playsInline
                    aria-label={`${c.camera_label} colour-classified video`}
                    onError={() => setOverlayMissing(milestone.date)}
                    className="absolute inset-0 w-full h-full object-cover bg-ink"
                  />
                ) : (
                  <ClipPlayer date={milestone.date} cameraId={c.camera_id} poster={c.frame_url} label={c.camera_label} />
                )}
                <span className={tag}>
                  {dayMonth(milestone.date)} · {c.timestamp ? showTimestamp(c.timestamp).slice(11, 16) : '12:00'} shift video
                </span>
              </div>
              <figcaption className="mt-2 text-xs text-muted">
                <b className={c.included ? 'text-positive-ink' : 'text-warn-ink'}>{c.included ? 'Counted' : 'Left out'}</b>
                {c.clearance_pct != null ? ` · ${round1(c.clearance_pct)}% cleared` : ''} · {c.camera_label}
                {zone === 'huntington' && colourOverlay && overlayMissing === milestone.date && ' · no colour-overlay video for this week, showing raw footage'}
              </figcaption>
            </figure>
          )
        )}
        {offlineCameras.map((c) => (
          <figure key={c.camera_id}>
            <div className="relative aspect-video rounded-2xl overflow-hidden bg-ink">
              <CameraOfflinePlaceholder cameraLabel={c.camera_label} date={milestone.date} detail={c.exclusion_detail} />
              <span className={tag}>{c.camera_label}</span>
            </div>
            <figcaption className="mt-2 text-xs text-muted">
              <b className="text-warn-ink">Camera offline</b> · left out of this reading
              {c.exclusion_detail ? ` · ${c.exclusion_detail}` : ''}
            </figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}

function ModelsCard({ zone, milestone, timelineMilestones }) {
  // Week 1 is the baseline, so a side-by-side against itself adds nothing: the comparison starts from week 2
  const hasStages = (zone === 'spidle' || zone === 'cambridge' || zone === 'huntington' || zone === 'civil') && Number(milestone?.week) > 1;
  const hasModel = SITES_WITH_MODELS.includes(zone) && milestone?.week;
  const hasVolumes = zone === 'civil' && milestone?.week;
  if (!hasStages && !hasModel && !hasVolumes) return null;
  return (
    <section aria-label="3D models" className={`${CARD} space-y-4`}>
      <CardHead
        title={hasVolumes && !hasStages && !hasModel ? 'Ground volumes (estimates)' : '3D models (estimates)'}
        sub="Fitted to the site video. Hidden sides and rubble volumes are estimates, so use them as a guide, not a measurement."
      />
      {hasStages && zone === 'cambridge' && <CambridgeStageViewer milestoneDate={milestone.date} milestoneWeek={milestone.week} milestones={timelineMilestones} />}
      {hasStages && zone === 'spidle' && <SpidleStageViewer milestoneDate={milestone.date} />}
      {hasStages && zone === 'huntington' && <HuntingtonStageViewer milestoneDate={milestone.date} milestoneWeek={milestone.week} milestones={timelineMilestones} />}
      {hasStages && zone === 'civil' && <CivilStageViewer milestoneDate={milestone.date} milestoneWeek={milestone.week} milestones={timelineMilestones} />}
      {hasModel && (
        <Suspense fallback={null}>
          <ModelViewer zone={zone} week={milestone.week} date={milestone.date} />
        </Suspense>
      )}
      {hasVolumes && <CivilVolumetricsPanel week={milestone.week} />}
    </section>
  );
}

function TrendCard({ series, events }) {
  const W = 1000;
  const H = 190;
  const PX = 64; // room on the left for the 0% / 50% / 100% labels
  const PY = 30;
  const n = series.length;
  const x = (i) => (n === 1 ? W / 2 : PX + (i * (W - PX * 2)) / (n - 1));
  const y = (v) => H - PY - (v / 100) * (H - PY * 2);
  const indexOfDate = (d) => series.findIndex((p) => p.date === d);
  const line = series.map((p, i) => `${x(i)},${y(p.clearance_percent)}`).join(' ');
  const marked = events.filter((e) => e.severity !== 'info' && indexOfDate(e.date) >= 0);
  return (
    <section aria-label="Progress over this period" className={`${CARD} h-full`}>
      <CardHead
        title="Progress over this period"
        info="% cleared at each weekly check in this period. Amber and red dots above a week mark something to look at (hover them)."
      />
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-3 block w-full" role="img" aria-label="Progress percent at each weekly check">
        {[0, 50, 100].map((v) => (
          <g key={v}>
            <line x1={PX} x2={W - PX} y1={y(v)} y2={y(v)} stroke="#E4E2E8" strokeDasharray="4 6" />
            <text x={PX - 10} y={y(v) + 4} textAnchor="end" fontSize="12" fill="#6D6B76">
              {v}%
            </text>
          </g>
        ))}
        {n > 1 && <polyline points={line} fill="none" stroke="#5B4A9E" strokeWidth="4" strokeLinejoin="round" strokeLinecap="round" />}
        {series.map((p, i) => (
          <g key={p.date}>
            <circle cx={x(i)} cy={y(p.clearance_percent)} r="6" fill={p.in_period ? '#5B4A9E' : '#FFFFFF'} stroke="#5B4A9E" strokeWidth="3" />
            <text x={x(i)} y={y(p.clearance_percent) - 12} textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'} fontSize="13" fontWeight="700" fill="#1E1D24">
              {p.clearance_percent}%
            </text>
            <text x={x(i)} y={H - 6} textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'} fontSize="12" fill="#6D6B76">
              {dayMonth(p.date)}
            </text>
          </g>
        ))}
        {marked.map((e) => (
          <circle key={e.id} cx={x(indexOfDate(e.date))} cy={8} r="5" fill={e.severity === 'warning' ? '#B93829' : '#E39B2D'}>
            <title>{e.title}</title>
          </circle>
        ))}
      </svg>
      {series.some((p) => !p.in_period) && <p className="mt-1 text-xs text-muted">White dot: the week before this period, for comparison</p>}
    </section>
  );
}

function ReliabilityCard({ stats }) {
  const rows = [
    ['Cameras disagreed', stats.disputes, `avg gap ${stats.average_spread_pct}%`, stats.disputes > 0],
    ['Weeks with only one camera', `${stats.single_source_milestones} of ${stats.milestones}`, null, false],
    ['Views left out', stats.occluded_readings, 'blocked or site not in view', false],
  ];
  return (
    <section aria-label="How reliable is this reading" className={`${CARD} h-full`}>
      <CardHead title="How reliable is this reading?" info="Checks on the camera readings behind the numbers above." />
      <dl className="mt-3 divide-y divide-line text-sm">
        {rows.map(([label, value, note, alert]) => (
          <div key={label} className="flex items-baseline justify-between gap-3 py-2.5">
            <dt>
              {label} {note && <span className="text-xs text-muted">({note})</span>}
            </dt>
            <dd className={`font-bold tabular-nums ${alert ? 'text-warn-ink' : ''}`}>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

// ---------- page ----------

export default function InsightsView({ timeline, selectedDate, onSelectDate, onOpenCameras, zone = 'spidle' }) {
  const [mode, setMode] = useState('week');
  const [refresh, setRefresh] = useState({ query: '', n: 0 });

  const milestones = timeline.data ? timeline.data.milestones : [];
  const dates = milestones.map((m) => m.date);
  const weekDate = dates.includes(selectedDate) ? selectedDate : dates[dates.length - 1];
  const weekIndex = dates.indexOf(weekDate);
  const months = useMemo(() => [...new Set(dates.map((d) => d.slice(0, 7)))], [dates.join(',')]);
  // The month always follows the selected week; a month is shown as its last weekly check
  const month = weekDate ? weekDate.slice(0, 7) : '';
  const monthEndDate = (key) => [...dates].reverse().find((d) => d.startsWith(key));
  const changeMode = (next) => {
    setMode(next);
    if (next === 'month' && weekDate) {
      const end = monthEndDate(month);
      if (end && end !== weekDate) onSelectDate(end);
    }
  };

  const isDemolition = zone === 'spidle' || zone === 'cambridge';
  const [start, end] = !weekDate ? ['', ''] : mode === 'week' ? [weekDate, weekDate] : monthRange(month);
  const query = start ? `start=${start}&end=${end}&compare=${mode}&zone=${encodeURIComponent(zone)}` : '';
  const insights = useRequest(query ? `/api/insights?${query}` : null);
  const baselines = useRequest(zone ? `/api/baselines?zone=${encodeURIComponent(zone)}` : '/api/baselines');
  // Regenerate applies only to the period it was clicked for; `n` makes each click a new request
  const forceRefresh = refresh.query === query ? `&refresh=true&n=${refresh.n}` : '';
  const narrative = useRequest(query ? `/api/insights/narrative?${query}${forceRefresh}` : null);

  const milestone = milestones[weekIndex];

  // Previous check to compare with: the week before, or about a month before in month view
  const refMilestone = useMemo(() => {
    if (weekIndex <= 0) return null;
    if (mode === 'week') return milestones[weekIndex - 1];
    const cur = new Date(milestone.date);
    for (let i = weekIndex - 1; i >= 0; i -= 1) {
      if ((cur - new Date(milestones[i].date)) / 86400000 >= 25) return milestones[i];
    }
    return milestones[0];
  }, [milestones, weekIndex, mode, milestone]);

  // Cameras for the footage card: the Day 1 photo first (added from /api/baselines for single-camera sites)
  const milestoneCameras = milestone?.cameras || [];
  const liveCameras = milestoneCameras.filter((c) => c.status === 'ACTIVE' && !isBaseline(c));
  const offlineCameras = milestoneCameras.filter((c) => c.status !== 'ACTIVE');
  const footageCameras = useMemo(() => {
    let active = milestoneCameras.filter((c) => c.status === 'ACTIVE');
    const baselineCams = baselines.data?.cameras || [];
    if (!active.some(isBaseline) && active.length === 1 && baselineCams.length > 0) {
      const match = baselineCams.find((b) => b.camera_id === active[0].camera_id) || baselineCams[0];
      active = [
        {
          camera_id: `${active[0].camera_id}_baseline`,
          camera_label: isDemolition ? 'Baseline Reference (Day 1)' : 'Baseline Reference',
          status: 'ACTIVE',
          is_baseline: true,
          frame_url: active[0].baseline_frame_url || match.image_url,
          clearance_pct: match.anchor_percent ?? 0,
          timestamp: match.taken_at,
          included: true,
        },
        ...active,
      ];
    }
    return [...active].sort((a, b) => isBaseline(b) - isBaseline(a));
  }, [milestoneCameras, baselines.data, isDemolition]);

  const data = insights.data;
  const insightMilestone = data?.milestones?.find((m) => m.date === milestone?.date) || data?.milestones?.[data.milestones.length - 1];
  const currentClearance = milestone?.clearance_percent ?? 0;
  const changeVsRef = insightMilestone?.change_vs_reference ?? (refMilestone ? round1(currentClearance - refMilestone.clearance_percent) : null);
  const priorClearance = refMilestone?.clearance_percent ?? (changeVsRef != null ? Math.max(0, currentClearance - changeVsRef) : null);
  const comparisons = (
    insightMilestone?.frames?.length
      ? insightMilestone.frames
      : liveCameras.map((c) => ({
          camera_id: c.camera_id,
          camera_label: c.camera_label,
          comparison: mode === 'week' ? c.change_since_previous_week : c.change_since_previous_month || c.change_since_previous_week,
        }))
  ).filter((f) => {
    if (!f.comparison || isBaseline(f)) return false;
    return !['baseline reference.', 'baseline reference', 'baseline.'].includes(f.comparison.toLowerCase().trim());
  });

  if (timeline.loading) return <div className={`${CARD} text-sm text-muted`}>Loading timeline…</div>;
  if (timeline.error) return <ErrorBox title="Timeline unavailable" error={timeline.error} />;

  const refLabel = refMilestone ? `Week ${refMilestone.week} · ${dayMonth(refMilestone.date)}` : null;
  // Huntington: slab and footprint figures for this week (same source as InsightsPage)
  const strataRow = zone === 'huntington' ? HUNTINGTON_STRATA_METRICS[milestone?.week || 1] : null;
  const strata = strataRow ? { slab: strataRow.slab ?? 0, footprint: strataRow.footprint ?? 0 } : null;
  const compareText = data?.series?.[0]?.in_period ? 'the start of this period' : refMilestone ? `Week ${refMilestone.week}` : 'the week before';

  return (
    <div className="space-y-4">
      <PeriodBar
        mode={mode}
        onMode={changeMode}
        milestones={milestones}
        weekDate={weekDate}
        weekIndex={weekIndex}
        onSelectDate={onSelectDate}
        month={month}
        months={months}
        monthEndDate={monthEndDate}
        refLabel={refLabel}
        data={data}
        progress={zoneProgress(timeline.data)}
      />

      {insights.error && <ErrorBox title="Insights unavailable" error={insights.error} />}
      {insights.loading && (
        <div role="status" className={`${CARD} text-sm text-muted`}>
          Loading insights…
        </div>
      )}

      {data && milestone && (
        <>
          {/* 1. The answer first: summary and what changed */}
          <div className="grid grid-cols-12 gap-4">
            <div className="col-span-12 xl:col-span-5">
              <SummaryCard
                title={mode === 'month' ? `${monthLabel(month)} at a glance` : `Week ${milestone.week} at a glance`}
                narrative={narrative}
                onRegenerate={() => setRefresh({ query, n: refresh.n + 1 })}
                stats={data.stats}
                compareText={compareText}
                verdict={milestone.verdict}
                strata={strata}
              />
            </div>
            <div className="col-span-12 xl:col-span-7">
              <WhatChangedCard
                mode={mode}
                milestone={milestone}
                refMilestone={refMilestone}
                priorClearance={priorClearance}
                currentClearance={currentClearance}
                changeVsRef={changeVsRef}
                scrapingPct={milestone.surface_scraped_pct ?? 0}
                comparisons={comparisons}
                multiCamera={liveCameras.length > 1}
              />
            </div>
          </div>

          {/* 2. The evidence: video, before/after, 3D */}
          <FootageCard milestone={milestone} cameras={footageCameras} offlineCameras={offlineCameras} isDemolition={isDemolition} onOpenCameras={onOpenCameras} zone={zone} />
          {/* Week 1 is the baseline, so there is nothing to compare it with yet */}
          {Number(milestone.week) > 1 && <BeforeAfterSlider milestone={milestone} baselineCameras={baselines.data?.cameras || []} zone={zone} />}
          <ModelsCard zone={zone} milestone={milestone} timelineMilestones={milestones} />

          {/* Huntington only: soil layers for this week */}
          {zone === 'huntington' && (
            <section aria-label="Soil layers" className={`${CARD} space-y-3`}>
              <CardHead title="Soil layers" sub="What each layer of the pit looked like this week" />
              <SoilStrataViewer embedded={true} timeline={timeline} selectedDate={weekDate} mode={mode} onSelectDate={onSelectDate} />
            </section>
          )}
          {zone === 'huntington' && milestones.length > 0 && (
            <SoilLayersCard milestones={milestones} latestWeek={milestones[milestones.length - 1].week} onOpenWeek={onSelectDate} />
          )}

          {/* 3. Trend and how reliable the reading is */}
          <div className="grid grid-cols-12 gap-4">
            <div className="col-span-12 xl:col-span-8">
              <TrendCard series={data.series} events={data.events} />
            </div>
            <div className="col-span-12 xl:col-span-4">
              <ReliabilityCard stats={data.stats} />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
