import React, { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { Camera } from 'lucide-react';
import ErrorBox from './ErrorBox';
import InfoTip from './InfoTip';
import { FOCUS } from './ZoneCard';
import { HUNTINGTON_STRATA_METRICS } from './SoilStrataViewer';

const ModelViewer = lazy(() => import('./ModelViewer'));

// Zone Overview (Option 4 layout: top row from option A, progress card from option B). Reads the same /api/kpi and /api/timeline data as KpiRibbon + VelocityCurve.
//   Row 1: latest camera frame | Overall (dark focus card) | Change this week + Surface scraped
//   Row 2: Progress by week curve, with a footage strip underneath (one square per week)
//   Row 3: anything passed as children (the Monthly claim panel on Zones 2 and 3)
//   Row 4: Monthly cut layers block (Zones 1 and 4): every week's excavation stacked into one block, with the section cut

// ---------- small helpers ----------

const DAY_MONTH = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const DAY_MONTH_YEAR = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const toDate = (iso) => new Date(`${iso.slice(0, 10)}T00:00:00Z`);
const dayMonth = (iso) => (iso ? DAY_MONTH.format(toDate(iso)) : '');
const dayMonthYear = (iso) => (iso ? DAY_MONTH_YEAR.format(toDate(iso)) : '');
const round1 = (n) => Math.round(n * 10) / 10;

// Baseline reference cameras are the "before" picture, not a live camera
const isBaseline = (c) => c.camera_id?.endsWith('_baseline') || /baseline/i.test(c.camera_label || '');

// Newest stored frame from a live camera, searching back from the latest week
function latestFrame(milestones) {
  for (let i = milestones.length - 1; i >= 0; i -= 1) {
    const cam = milestones[i].cameras.find((c) => c.frame_url && !isBaseline(c));
    if (cam) return { ...cam, week: milestones[i].week };
  }
  return null;
}

// ---------- building blocks ----------

const CARD = 'bg-panel rounded-[20px] p-[22px]';

function Chip({ children, tone = 'accent' }) {
  const tones = { accent: 'bg-accent/10 text-accent-ink', positive: 'bg-positive/15 text-positive-ink', muted: 'bg-canvas text-muted' };
  return <span className={`inline-block rounded-full px-2.5 py-1 text-xs font-bold ${tones[tone]}`}>{children}</span>;
}

// ---------- cards ----------

function FrameTile({ milestones }) {
  const frame = latestFrame(milestones);
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [frame && frame.frame_url]);
  return (
    <div className="relative h-full min-h-[340px] rounded-[20px] overflow-hidden bg-[#2A2724]">
      {frame && !failed ? (
        <img src={frame.frame_url} alt="" onError={() => setFailed(true)} className="absolute inset-0 w-full h-full object-cover" />
      ) : (
        <span className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-white/75 text-sm">
          <Camera className="w-6 h-6" aria-hidden="true" />
          Latest camera frame
        </span>
      )}
      {frame && (
        <>
          <span className="absolute left-4 top-4 rounded-full bg-white/90 px-3 py-1.5 text-xs font-bold text-ink">
            {frame.camera_label}, W{frame.week}
          </span>
          {frame.timestamp && (
            <span className="absolute right-4 bottom-4 rounded-full bg-white/90 px-3 py-1.5 text-xs font-bold text-ink">
              {dayMonthYear(frame.timestamp)}, {frame.timestamp.slice(11, 16)}
            </span>
          )}
        </>
      )}
    </div>
  );
}

// Change between the last two weeks that have a reading, in plain words
function weekChange(usable) {
  const last = usable[usable.length - 1];
  const prev = usable[usable.length - 2];
  if (!last || !prev) return { delta: null, value: '—', text: 'needs two weeks with a reading' };
  const delta = round1(last.clearance_percent - prev.clearance_percent);
  const weeks = `(W${prev.week} → W${last.week})`;
  if (delta === 0) return { delta, value: 'No change', text: `same as last week ${weeks}` };
  if (delta > 0) return { delta, value: `+${delta}%`, text: `more cleared than last week ${weeks}` };
  return { delta, value: `${delta}%`, text: `less cleared than last week ${weeks}, check the footage` };
}

// Title row of a white card: label on the left, "i" on the right
function CardTitle({ title, info }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <p className="text-sm font-bold text-accent">{title}</p>
      <InfoTip text={info} />
    </div>
  );
}

// The focus card: Overall % as a big gauge on black
function OverallCard({ pct, startDate, footprint }) {
  const value = Math.max(0, Math.min(100, pct ?? 0));
  // Heading and hero figure at the top; progress bar and details grouped at the bottom
  return (
    <section className="bg-[#E1DAF7] border border-accent/25 rounded-[20px] p-[22px] h-full flex flex-col">
      <CardTitle title="Overall" info="Average of the cameras that counted, compared with each camera's first frame (its baseline)." />

      <div className="flex-1 flex flex-col justify-between gap-4 pt-2">
        <div>
          <p className="text-[68px] leading-[0.9] font-extrabold tracking-tight tabular-nums text-ink">{pct ?? '—'}%</p>
          <p className="mt-1.5 text-base font-semibold text-accent-ink">of the zone cleared</p>
        </div>

        <div>
          {/* Progress bar: purple = cleared, white = still to clear */}
          <div
            role="progressbar"
            aria-valuenow={value}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Zone cleared"
            className="h-3 rounded-full bg-white overflow-hidden"
          >
            <div className="h-full rounded-full bg-accent" style={{ width: `${value}%` }} />
          </div>
          <div className="mt-1.5 flex justify-between text-xs font-medium text-accent-ink/80 tabular-nums">
            <span>0%</span>
            <span>100%</span>
          </div>

          {/* Supporting details */}
          <dl className="mt-3 border-t border-accent/25 pt-2.5 space-y-1 text-[13px]">
            <div className="flex items-center justify-between gap-3">
              <dt className="text-accent-ink/80">Measured since</dt>
              <dd className="font-semibold text-ink">{dayMonth(startDate)} Baseline</dd>
            </div>
            {footprint != null && (
              <div className="flex items-center justify-between gap-3">
                <dt className="text-accent-ink/80">Worked footprint</dt>
                <dd className="font-semibold text-ink tabular-nums">{footprint.toFixed(1)}%</dd>
              </div>
            )}
          </dl>
        </div>
      </div>
    </section>
  );
}

function ChangeCard({ usable }) {
  const change = weekChange(usable);
  // Weekly changes for the little bar strip (latest 7)
  const changes = usable.slice(1).map((m, i) => round1(m.clearance_percent - usable[i].clearance_percent)).slice(-7);
  const biggest = Math.max(1, ...changes.map(Math.abs));
  return (
    <section className={CARD}>
      <CardTitle
        title="Change this week"
        info="Difference in % cleared between the last two weeks that have a usable reading. Readings can vary by about ±5% from week to week."
      />
      <p className={`mt-1.5 text-[34px] leading-none font-extrabold tracking-tight tabular-nums ${change.delta < 0 ? 'text-warn-ink' : ''}`}>{change.value}</p>
      <p className="mt-1.5 text-xs text-muted">{change.text}</p>
      <div aria-hidden="true" className="mt-3 flex items-end gap-1 h-[30px]">
        {changes.map((c, i) => {
          const isLatest = i === changes.length - 1;
          const colour = c === 0 ? 'bg-line' : c < 0 ? 'bg-warn' : isLatest ? 'bg-accent' : 'bg-accent/55';
          return <span key={i} className={`flex-1 rounded-[3px] ${colour}`} style={{ height: `${Math.max(3, (Math.abs(c) / biggest) * 30)}px` }} />;
        })}
      </div>
    </section>
  );
}

// Zone 4 (Huntington): cured concrete slab, and how much it grew since Week 1
function SlabCard({ latest, first, week }) {
  const delta = Number((latest.slab - first.slab).toFixed(1));
  return (
    <section className={CARD}>
      <CardTitle title="Cured concrete slab" info={`Foundation slab and blinding coverage across the site fence (${first.slab}% in Week 1 → ${latest.slab}% in Week ${week}).`} />
      <p className="mt-1.5 text-[34px] leading-none font-extrabold tracking-tight tabular-nums">{latest.slab.toFixed(1)}%</p>
      <p className="mt-1.5 text-xs text-muted">
        of the foundation bays, {delta >= 0 ? '+' : ''}
        {delta}% since Week 1
      </p>
      <div className="mt-3 h-2 rounded-full bg-line">
        <div className="h-2 rounded-full bg-accent" style={{ width: `${Math.min(100, latest.slab)}%` }} />
      </div>
    </section>
  );
}

function ScrapedCard({ pct, week }) {
  return (
    <section className={CARD}>
      <CardTitle title="Surface scraped" info={`Share of the ground surface that has been scraped, measured on the latest camera frame${week ? ` (W${week})` : ''}.`} />
      <p className="mt-1.5 text-[34px] leading-none font-extrabold tracking-tight tabular-nums">{pct == null ? '—' : `${pct}%`}</p>
      <p className="mt-1.5 text-xs text-muted">of the ground's surface scraped, latest week{week ? ` (W${week})` : ''}</p>
      <div className="mt-3 h-2 rounded-full bg-line">
        <div className="h-2 rounded-full bg-accent" style={{ width: `${Math.min(100, pct ?? 0)}%` }} />
      </div>
    </section>
  );
}

// Box shown while pointing at a week on the curve: that week's reading, change, and each camera
function WeekTooltip({ m, prev, leftPct }) {
  const delta = prev ? round1(m.clearance_percent - prev.clearance_percent) : null;
  const flip = leftPct > 60;
  return (
    <div
      className="pointer-events-none absolute top-2 z-10 min-w-[220px] rounded-xl bg-ink px-4 py-3 text-sm text-white shadow-xl"
      style={{ left: `${leftPct}%`, transform: flip ? 'translateX(calc(-100% - 14px))' : 'translateX(14px)' }}
    >
      <p className="text-xs font-semibold text-white/75">
        Week {m.week}, {dayMonthYear(m.date)}
      </p>
      <p className="mt-1 text-2xl font-extrabold tabular-nums">{round1(m.clearance_percent)}% cleared</p>
      <p className={`text-xs font-bold ${delta == null ? 'text-white/75' : delta < 0 ? 'text-warn' : 'text-lavender'}`}>
        {delta == null ? 'First week' : `${delta > 0 ? '+' : ''}${delta}% vs previous week`}
      </p>
      <div className="mt-2 space-y-0.5 border-t border-white/15 pt-2">
        {m.cameras
          .filter((c) => !isBaseline(c))
          .map((c) => (
            <p key={c.camera_id} className="text-xs text-white/70">
              {c.camera_label}: {c.status === 'ACTIVE' ? `${round1(c.clearance_pct)}%${c.included ? '' : ' (not counted)'}` : 'camera offline'}
            </p>
          ))}
      </div>
      <p className="mt-2 text-xs font-bold text-lavender">Click to open in Insights</p>
    </div>
  );
}

// Width and height of an element in pixels, kept up to date when the window is resized
function useSize(ref) {
  const [size, setSize] = useState({ w: 1000, h: 220 });
  useEffect(() => {
    if (!ref.current || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width && height) setSize({ w: Math.round(width), h: Math.round(height) });
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [ref]);
  return size;
}

function ProgressCurve({ milestones, startDate, selectedDate, onOpenWeek, footer }) {
  const [hovered, setHovered] = useState(null); // index of the week under the pointer
  // The chart's height follows the screen height so the whole card, footage strip included, fits without scrolling.
  // It is drawn at its real pixel size so the dots stay round.
  const box = useRef(null);
  const { w: W, h: H } = useSize(box);
  const PAD = 20;
  const x = (i) => PAD + (i * (W - PAD * 2)) / Math.max(1, milestones.length - 1);
  const y = (pct) => H - PAD - (pct / 100) * (H - PAD * 2);
  const points = milestones.map((m, i) => ({ m, i })).filter(({ m }) => m.clearance_percent != null);
  const line = points.map(({ m, i }) => `${x(i)},${y(m.clearance_percent)}`).join(' ');
  const area = points.length ? `${x(points[0].i)},${H - PAD} ${line} ${x(points[points.length - 1].i)},${H - PAD}` : '';
  const latest = [...milestones].reverse().find((m) => m.clearance_percent != null);
  // First week the zone reached its latest figure, e.g. a zone at 100% since Week 6 reads "100% by Week 6"
  const latestPct = latest ? Math.round(latest.clearance_percent) : null;
  const reachedAt = latest ? milestones.find((m) => m.clearance_percent != null && Math.round(m.clearance_percent) >= latestPct) : null;
  const completed = latestPct === 100; // green only once the zone is fully cleared
  const markWeek = reachedAt?.week;
  const markColour = completed ? '#3F7A55' : '#5B4A9E';
  // Every week labelled up to 12 weeks; beyond that every 2nd (or 3rd...) week, counted back from the latest so it is always shown
  const step = Math.ceil(milestones.length / 12);
  const labelIdx = [];
  for (let k = milestones.length - 1; k >= 0; k -= step) labelIdx.push(k);

  return (
    <section className={CARD}>
      <div className="flex items-start justify-between gap-3 mb-3.5">
        <div>
          <p className="text-sm font-bold text-accent">Progress by week</p>
          <p className="mt-1.5 text-xs text-muted">% cleared each week</p>
        </div>
        <div className="flex items-center gap-2">
          {latest && (
            <Chip tone={completed ? 'positive' : 'accent'}>
              {completed ? `Completed in Week ${reachedAt.week}` : `${latestPct}% by Week ${reachedAt.week}`}
            </Chip>
          )}
          <InfoTip text={`Each point is the % of ground cleared that week, measured against the ${dayMonth(startDate)} baseline. Click a point to open that week in Insights.`} />
        </div>
      </div>
      <div ref={box} className="relative h-[clamp(160px,calc(100vh-660px),320px)]">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Cleared percent by week: ${points.map(({ m }) => Math.round(m.clearance_percent)).join(', ')}`} className="block w-full h-full">
        <defs>
          <linearGradient id="zoneProgressFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#5B4A9E" stopOpacity="0.28" />
            <stop offset="1" stopColor="#5B4A9E" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0, 50, 100].map((p) => (
          <line key={p} x1={PAD} x2={W - PAD} y1={y(p)} y2={y(p)} stroke="#E4E2E8" strokeDasharray="4 6" />
        ))}
        {area && <polygon points={area} fill="url(#zoneProgressFill)" />}
        <polyline points={line} fill="none" stroke="#5B4A9E" strokeWidth="4" strokeLinejoin="round" strokeLinecap="round" />
        {points.map(({ m, i }) => {
          const selected = m.date === selectedDate;
          return (
            <g
              key={m.date}
              role="button"
              tabIndex={0}
              aria-label={`Week ${m.week}, ${dayMonth(m.date)}: ${round1(m.clearance_percent)}% cleared. Open in Insights`}
              className={`cursor-pointer ${FOCUS}`}
              onClick={() => onOpenWeek(m.date)}
              onMouseEnter={() => setHovered(i)}
              onMouseLeave={() => setHovered(null)}
              onFocus={() => setHovered(i)}
              onBlur={() => setHovered(null)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onOpenWeek(m.date);
                }
              }}
            >
              <circle cx={x(i)} cy={y(m.clearance_percent)} r="14" fill="transparent" />
              <circle
                cx={x(i)}
                cy={y(m.clearance_percent)}
                r={selected || hovered === i || m.week === markWeek ? 7 : 5}
                fill={m.week === markWeek || (completed && m.week > markWeek) ? markColour : selected || hovered === i ? '#5B4A9E' : '#FFFFFF'}
                stroke={m.week === markWeek || (completed && m.week > markWeek) ? markColour : '#5B4A9E'}
                strokeWidth="3"
              />
            </g>
          );
        })}
      </svg>
      {hovered != null && (
        <WeekTooltip
          m={milestones[hovered]}
          prev={[...milestones.slice(0, hovered)].reverse().find((p) => p.clearance_percent != null)}
          leftPct={(x(hovered) / W) * 100}
        />
      )}
      </div>
      <div className="relative mt-1.5 h-4">
        {labelIdx.map((i) => (
          <span
            key={i}
            className={`absolute text-xs whitespace-nowrap ${
              completed && milestones[i].week >= markWeek
                ? '-mt-0.5 rounded-full px-2 py-0.5 font-bold bg-positive/15 text-positive-ink'
                : i === milestones.length - 1
                ? '-mt-0.5 rounded-full px-2 py-0.5 font-bold bg-lavender/50 text-accent-ink'
                : hovered === i
                ? 'font-bold text-ink'
                : 'text-muted'
            }`}
            style={{ left: `${(x(i) / W) * 100}%`, transform: i === 0 ? 'none' : i === milestones.length - 1 ? 'translateX(-100%)' : 'translateX(-50%)' }}
          >
            W{milestones[i].week}, {dayMonth(milestones[i].date)}
          </span>
        ))}
      </div>
      {footer}
    </section>
  );
}

// One square per week under the curve: purple = usable video that week, grey = none
function FootageStrip({ k, milestones }) {
  const liveCams = k.cameras.filter((c) => !isBaseline(c));
  const hadFootage = milestones.map((m) => m.cameras.some((c) => !isBaseline(c) && c.status === 'ACTIVE'));
  const weeksWith = hadFootage.filter(Boolean).length;
  const camText = liveCams.length === 1 ? '1 camera' : `${liveCams.length} cameras`;
  return (
    <div className="mt-4 flex items-center gap-4 border-t border-line pt-4">
      <p className="text-[13px] text-muted whitespace-nowrap">
        <span className="font-semibold">Footage</span>, <span className="font-bold text-ink">{weeksWith} of {milestones.length}</span> weeks have usable video, {camText}
      </p>
      <div className="flex-1 flex gap-1" aria-hidden="true">
        {hadFootage.map((ok, i) => (
          <span key={milestones[i].week} title={`W${milestones[i].week}: ${ok ? 'video' : 'no video'}`} className={`flex-1 h-2.5 rounded ${ok ? 'bg-accent' : 'bg-line'}`} />
        ))}
      </div>
      <InfoTip
        text={`Each square is one week. Purple: at least one camera had usable video near 12:00. Grey: no usable video that week.${
          liveCams.length > 1 && k.perspective_agreement_percent != null ? ` The cameras agreed in ${k.perspective_agreement_percent}% of the weeks both worked.` : ''
        }`}
      />
    </div>
  );
}

// Every month/week excavated slab stacked into one block (Zones 1 and 4). The layer stack and the
// section cut live here; the Insights week model shows the terrain, rim and shoring.
function WeeklyLayersCard({ zone, latest }) {
  return (
    <section aria-label="Monthly cut layers" className={`${CARD} space-y-3`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[13px] font-semibold text-muted">Monthly cut layers</p>
          <p className="mt-1 max-w-3xl text-xs text-muted">
            Excavation stacked into monthly cut blocks (Weeks 1–4, Weeks 5–8, etc.) up to the latest check.
            Switch between monthly and weekly slabs, hide a slab to inspect earlier progress, slide to explode the stack, or turn on Section cut to look inside.
          </p>
        </div>
        <InfoTip text="Built from optical depth heightfields (MoGe-2, wall-toe anchored). Slab volumes are estimates within the stated confidence band; no LiDAR." />
      </div>
      <Suspense fallback={<div className="h-[440px] rounded-lg border border-line bg-canvas/60" />}>
        <ModelViewer zone={zone} week={latest.week} date={latest.date} stackOnly heightClass="h-[440px]" />
      </Suspense>
    </section>
  );
}

// ---------- page section ----------

export default function ZoneOverviewCards({ kpi, timeline, selectedDate, onOpenWeek, zone, children }) {
  if (kpi.loading || timeline.loading) {
    return <section className={`${CARD} text-sm text-muted`}>Loading zone overview…</section>;
  }
  if (kpi.error || timeline.error) {
    return (
      <div className="space-y-3">
        {kpi.error && <ErrorBox title="Site KPIs unavailable" error={kpi.error} />}
        {timeline.error && <ErrorBox title="Timeline unavailable" error={timeline.error} />}
      </div>
    );
  }

  const k = kpi.data;
  const { start_date: startDate } = timeline.data;
  const milestones = [...timeline.data.milestones].sort((a, b) => a.week - b.week);
  const usable = milestones.filter((m) => m.clearance_percent != null);
  const latest = milestones[milestones.length - 1];
  const hasWeeklyLayers = (zone === 'civil' || zone === 'huntington') && latest?.week >= 2;
  // Zone 4 (Huntington): soil-layer figures for the latest week (slab card, footprint under the gauge)
  const strata = zone === 'huntington' ? HUNTINGTON_STRATA_METRICS[k.weeks_measured] || HUNTINGTON_STRATA_METRICS[11] : null;

  return (
    <div className="grid grid-cols-12 gap-4">
      <div className="col-span-12 lg:col-span-6">
        <FrameTile milestones={milestones} />
      </div>
      <div className="col-span-12 md:col-span-6 lg:col-span-3">
        <OverallCard pct={k.overall_clearance_percent} startDate={startDate} footprint={strata ? strata.footprint : null} />
      </div>
      <div className="col-span-12 md:col-span-6 lg:col-span-3 flex flex-col gap-4 [&>section]:flex-1">
        <ChangeCard usable={usable} />
        {strata ? (
          <SlabCard latest={strata} first={HUNTINGTON_STRATA_METRICS[1]} week={k.weeks_measured} />
        ) : (
          <ScrapedCard pct={k.surface_scraping_pct} week={k.weeks_measured} />
        )}
      </div>
      <div className="col-span-12">
        <ProgressCurve
          milestones={milestones}
          startDate={startDate}
          selectedDate={selectedDate}
          onOpenWeek={onOpenWeek}
          footer={<FootageStrip k={k} milestones={milestones} />}
        />
      </div>
      {/* Extra sections for some zones (monthly claim, soil layers); nothing is drawn when there are none */}
      {React.Children.toArray(children).map((child) => (
        <div key={child.key} className="col-span-12">
          {child}
        </div>
      ))}
      {hasWeeklyLayers && (
        <div className="col-span-12">
          <WeeklyLayersCard zone={zone} latest={latest} />
        </div>
      )}
    </div>
  );
}
