import React, { Suspense, lazy, useEffect, useMemo, useState } from 'react';
import { ArrowRight, ChevronLeft, ChevronRight } from 'lucide-react';
import { api, resolveBackendUrl, showTimestamp } from '../api';
import ErrorBox from './ErrorBox';
import InfoTip from './InfoTip';
import { zoneProgress } from './ZoneStatus';
import ClipPlayer from './ClipPlayer';
import CameraOfflinePlaceholder from './CameraOfflinePlaceholder';
import SpidleStageViewer from './SpidleStageViewer';
import CambridgeStageViewer from './CambridgeStageViewer';
import HuntingtonStageViewer from './HuntingtonStageViewer';
import CivilStageViewer from './CivilStageViewer';
import { HUNTINGTON_STRATA_METRICS } from './SoilStrataViewer';
import SoilLayersCard from './SoilLayersCard';
import CivilVolumetricsPanel from './CivilVolumetricsPanel';
import HuntingtonVolumetricsPanel from './HuntingtonVolumetricsPanel';
import { FOCUS } from './ZoneCard';
import { SITES_WITH_MODELS } from '../constants/siteModels';
import { OnSitePanel, OnSiteProvider, flagColor, useSiteFlags } from './InsightsFlags';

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
const pct1 = (n) => `${Number(n ?? 0).toFixed(1)}%`;
const signedPct = (n) => `${n > 0 ? '+' : ''}${Number(n ?? 0).toFixed(1)}%`;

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

// Display name used inside the camera pills, without any "(Current)" suffix
const cameraName = (c) => (c?.camera_label || c?.camera_id || '').replace(/\s*\([^)]*\)/g, '').trim();

// One raw note per non-baseline camera, including cameras that had no usable footage
function rawCameraNotes(milestone) {
  return (milestone?.cameras || [])
    .filter((c) => !isBaseline(c))
    .map((c) => {
      const detail = (c.exclusion_detail || '').trim();
      if (c.status !== 'ACTIVE') {
        return {
          camera_id: c.camera_id,
          label: cameraName(c),
          available: false,
          note: `No usable footage for this check${detail ? ` (${detail})` : '.'}`,
        };
      }
      const note = cleanCameraComparison(c.evidence || '');
      return {
        camera_id: c.camera_id,
        label: cameraName(c),
        available: Boolean(note),
        note: note || 'No camera note recorded for this check.',
      };
    });
}

// Current-period notes: prefer the stored comparison, keep every camera even when one has no comparison
function mergedCameraNotes(milestone, comparisons = []) {
  const notes = rawCameraNotes(milestone).map((c) => ({ ...c }));
  const index = new Map(notes.map((c, i) => [c.camera_id, i]));
  comparisons.forEach((f) => {
    const note = cleanCameraComparison(f.comparison || '');
    if (!note) return;
    const at = index.get(f.camera_id);
    if (at == null) {
      index.set(f.camera_id, notes.length);
      notes.push({ camera_id: f.camera_id, label: cameraName(f), available: true, note });
    } else {
      notes[at] = { ...notes[at], available: true, note };
    }
  });
  return notes;
}

function domainLabels(zone) {
  if (zone === 'spidle' || zone === 'cambridge') {
    return { verb: 'demolished', kpiTitle: 'Demolished (3D STL)', sourceLabel: 'Blender STL CAD', sourceNote: 'watertight mesh volume' };
  }
  if (zone === 'huntington') {
    return { verb: 'complete', kpiTitle: 'Substructure progress', sourceLabel: 'MoGe-2 Optical DEM', sourceNote: 'wall-toe anchored, no LiDAR' };
  }
  return { verb: 'excavated', kpiTitle: 'Excavated (3D DEM)', sourceLabel: 'Dual-Cam Optical DEM', sourceNote: 'stereo grounded, no LiDAR' };
}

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
        <h2 className="text-sm font-bold text-accent">{title}</h2>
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

function PeriodBar({ mode, onMode, milestones, weekDate, weekIndex, onSelectDate, month, months, monthEndDate, refLabel, progress }) {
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
                Week {m.week}, {dayMonthYear(m.date)}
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

      {/* Right: a jump back to the latest week (the latest check itself is in the top bar) */}
      <div className="ml-auto flex flex-wrap items-center gap-2">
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

function SummaryCard({ title, mode, narrative, stats, compareText, verdict, strata, zone, geometry }) {
  const v = verdictOf(verdict);
  const labels = domainLabels(zone);
  const execChanges = narrative.data?.executive?.key_changes || [];
  const headline = narrative.data?.executive?.headline || narrative.data?.headline;
  const rubbleM3 = geometry?.rubble_m3;
  const standingM3 = geometry?.standing_m3;

  // Uniform Column 2 across all 4 sites (3-column KPI grid everywhere)
  let col2Label = 'Active pit area';
  let col2Value = pct1(geometry?.secondary_percent ?? stats.end_surface_scraped_pct);
  let col2Sub =
    geometry?.active_pit_area_m2 != null && geometry?.site_area_m2
      ? `${Math.round(geometry.active_pit_area_m2).toLocaleString()} / ${Math.round(geometry.site_area_m2).toLocaleString()} m²`
      : 'of master pit area';

  if (zone === 'cambridge') {
    col2Label = 'Rubble on site';
    col2Value = rubbleM3 != null && rubbleM3 > 0 ? `${Math.round(rubbleM3).toLocaleString()} m³` : '0 m³';
    col2Sub = rubbleM3 != null && rubbleM3 > 0 ? 'modelled in 3D STL' : 'site cleared of rubble';
  } else if (zone === 'spidle') {
    col2Label = 'Standing envelope';
    col2Value = standingM3 != null && standingM3 > 0 ? `${Math.round(standingM3).toLocaleString()} m³` : '0 m³';
    col2Sub = standingM3 != null && standingM3 > 0 ? 'remaining in 3D STL' : 'structure fully removed';
  } else if (zone === 'huntington') {
    const slab = geometry?.slab_pct ?? strata?.slab ?? stats.end_surface_scraped_pct;
    const fp = geometry?.worked_footprint_pct ?? strata?.footprint;
    col2Label = 'Cured concrete slab';
    col2Value = pct1(slab);
    col2Sub = fp != null ? `${Number(fp).toFixed(1)}% worked footprint` : 'of foundation bays';
  }

  return (
    <section aria-label="Summary" className="bg-ink text-white rounded-[20px] p-[22px] h-full flex flex-col">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-lavender">{title}</h2>
        <InfoTip
          dark
          text={`Structured by AI strictly from deterministic 3D/Blender/DEM measurements and camera scene notes for this ${mode === 'month' ? 'month' : 'week'}.`}
        />
      </div>

      {narrative.loading && (
        <div role="status" className="mt-3 space-y-2 animate-pulse">
          <div className="h-5 rounded bg-white/15 w-11/12" />
          <div className="h-5 rounded bg-white/15 w-3/4" />
          <p className="pt-1 text-xs text-white/75">Structuring summary from 3D measurements…</p>
        </div>
      )}
      {narrative.error && (
        <div className="mt-3">
          <ErrorBox title="The summary could not be written" error={narrative.error} />
        </div>
      )}
      {headline && <p className="mt-3 text-[19px] leading-snug font-bold">{headline}</p>}
      {execChanges.length > 0 && (
        <ul className="mt-3 space-y-2.5 text-sm text-white/85">
          {execChanges.slice(0, 3).map((item, idx) => {
            const isFin = item.category === 'FINANCIAL';
            return (
              <li
                key={idx}
                className="flex flex-col items-start gap-2 leading-snug rounded-[20px] border border-lavender bg-white text-ink px-5 py-4 shadow-lg shadow-black/20"
              >
                <span
                  className={`shrink-0 rounded-full px-3 py-0.5 text-xs font-bold ${
                    isFin ? 'bg-accent text-white' : 'bg-lavender/40 text-accent-ink'
                  }`}
                >
                  {item.category}
                </span>
                <span className="text-ink">{item.text}</span>
              </li>
            );
          })}
        </ul>
      )}
      <div className="mt-auto pt-5 grid grid-cols-3 gap-4 border-t border-white/15">
        <div>
          <p className="text-xs text-white/75">{labels.kpiTitle}</p>
          <p className="text-[28px] font-extrabold leading-tight tabular-nums">{pct1(stats.end_clearance_percent)}</p>
          <p className={`text-xs ${stats.clearance_change < 0 ? 'text-warn' : 'text-white/75'}`}>
            {stats.clearance_change === 0 ? `no change vs ${compareText}` : `${signedPct(stats.clearance_change)} vs ${compareText}`}
          </p>
        </div>
        <div>
          <p className="text-xs text-white/75">{col2Label}</p>
          <p className="text-[28px] font-extrabold leading-tight tabular-nums">{col2Value}</p>
          <p className="text-xs text-white/75">{col2Sub}</p>
        </div>
        <div>
          <p className="text-xs text-white/75">Camera check</p>
          <p className={`mt-1.5 text-lg font-extrabold leading-tight ${v.tone}`}>{v.short}</p>
          <p className="text-xs text-white/75">{v.long}</p>
        </div>
      </div>
    </section>
  );
}

function WhatChangedCard({ mode, zone, milestone, refMilestone, priorClearance, currentClearance, changeVsRef, scrapingPct, comparisons, geometry, cameraBriefing, flags = null }) {
  const [showCam2, setShowCam2] = useState(false);
  const isWeek = mode === 'week';
  const sameMonth = !isWeek && refMilestone?.date?.slice(0, 7) === milestone?.date?.slice(0, 7);
  const labels = domainLabels(zone);
  const priorNotes = rawCameraNotes(refMilestone);
  const currentNotes = mergedCameraNotes(milestone, comparisons);
  const hasSecondCamera = priorNotes.length > 1 || currentNotes.length > 1;
  const rawView = showCam2 || !hasSecondCamera;
  const briefingData = cameraBriefing?.data;
  const briefingMatches =
    briefingData?.current?.date === milestone?.date &&
    (briefingData?.prior?.date ?? null) === (refMilestone?.date ?? null);
  const combined = briefingMatches ? briefingData : null;
  const briefingLoading = Boolean(cameraBriefing?.loading) || Boolean(briefingData && !briefingMatches);
  const pill = 'mr-1.5 inline-block rounded-full bg-accent/15 px-2 py-0.5 text-xs font-bold text-accent-ink';

  const badge =
    changeVsRef == null
      ? 'First week'
      : `${changeVsRef === 0 ? 'No change' : signedPct(changeVsRef)}, ${priorClearance != null ? pct1(priorClearance) : '0.0%'} → ${pct1(currentClearance)}`;

  const renderNotes = (notes, combinedText, fallback) => {
    if (!rawView) {
      if (combinedText) {
        return (
          <p>
            <span className={pill}>Both cameras</span>
            {cleanCameraComparison(combinedText)}
          </p>
        );
      }
      if (briefingLoading) {
        return (
          <div role="status" className="space-y-2 animate-pulse">
            <div className="h-4 rounded bg-line w-11/12" />
            <div className="h-4 rounded bg-line w-2/3" />
            <p className="text-xs text-muted">Combining both camera views…</p>
          </div>
        );
      }
    }
    if (notes.length === 0) return <p>{fallback}</p>;
    return notes.map((c) => (
      <p key={c.camera_id}>
        {notes.length > 1 && <span className={pill}>{c.label}</span>}
        <span className={c.available ? undefined : 'text-muted italic'}>{c.note}</span>
      </p>
    ));
  };

  let secondarySub = '';
  if (zone === 'cambridge') {
    if (geometry?.rubble_m3 != null && geometry.rubble_m3 > 0) {
      secondarySub = `, ${Math.round(geometry.rubble_m3).toLocaleString()} m³ rubble on site`;
    } else if (currentClearance >= 99) {
      secondarySub = ', site cleared of rubble';
    }
  } else if (zone === 'spidle') {
    if (geometry?.standing_m3 != null && geometry.standing_m3 > 0) {
      secondarySub = `, ${Math.round(geometry.standing_m3).toLocaleString()} m³ standing`;
    } else if (currentClearance >= 99) {
      secondarySub = ', structure removed';
    }
  } else if (zone === 'huntington') {
    const slab = geometry?.slab_pct ?? scrapingPct;
    secondarySub = `, ${pct1(slab)} cured slab`;
    if (geometry?.cum_net_excavated_m3 != null) {
      secondarySub += `, ${Math.round(geometry.cum_net_excavated_m3).toLocaleString()} m³ cut`;
    }
  } else {
    const pitPct = geometry?.secondary_percent ?? scrapingPct;
    secondarySub = `, ${pct1(pitPct)} active pit`;
    if (geometry?.weekly_cut_m3 != null && geometry.weekly_cut_m3 > 0) {
      secondarySub += `, +${Math.round(geometry.weekly_cut_m3).toLocaleString()} m³ cut`;
    }
  }

  return (
    <section id="progress-comparison" aria-label="What changed" className={`${CARD} h-full flex flex-col scroll-mt-24`}>
      <CardHead
        title={isWeek ? 'What changed since last week' : sameMonth ? 'What changed this month' : 'What changed since last month'}
        info={`3D ${labels.sourceLabel} change between ${refMilestone ? `Week ${refMilestone.week}` : 'the previous check'} and Week ${milestone.week}. Scene notes are combined across both cameras, or shown per camera on demand.`}
      >
        {hasSecondCamera && (
          <button
            type="button"
            onClick={() => setShowCam2((v) => !v)}
            className={`rounded-full border border-line px-2.5 py-1 text-xs font-semibold text-muted hover:text-ink hover:bg-canvas transition ${FOCUS}`}
          >
            {showCam2 ? 'Show combined note' : 'Show Cam 2 note'}
          </button>
        )}
        <span className={`rounded-full px-3 py-1 text-xs font-bold ${changeVsRef < 0 ? 'bg-warn/15 text-warn-ink' : 'bg-canvas'}`}>{badge}</span>
      </CardHead>
      <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-4 flex-1">
        {/* First week: keep the same left/right layout, with an empty left side */}
        {!refMilestone ? (
          <div className="rounded-2xl bg-canvas p-4">
            <p className="text-sm font-bold text-accent-ink">{isWeek ? 'Last week' : 'Last month'}</p>
            <p className="text-[26px] font-extrabold tabular-nums text-muted">—</p>
            <p className="mt-2 text-sm font-bold uppercase tracking-wide text-muted">Site condition</p>
            <p className="mt-1 text-sm leading-relaxed text-muted">First week, nothing to compare yet.</p>
          </div>
        ) : (
          <div className="rounded-2xl bg-canvas p-4">
            <p className="text-sm font-bold text-accent-ink">
              {isWeek ? 'Last week' : sameMonth ? 'Start of month' : 'Last month'}
              {refMilestone ? `, Week ${refMilestone.week}, ${dayMonth(refMilestone.date)}` : ''}
            </p>
            <p className="text-[26px] font-extrabold tabular-nums">
              {priorClearance != null ? pct1(priorClearance) : '—'} <span className="text-sm font-semibold text-muted">{labels.verb}</span>
            </p>
            <p className="mt-2 text-sm font-bold uppercase tracking-wide text-muted">Site condition</p>
            <div className="mt-1 space-y-1.5 text-sm leading-relaxed">
              {renderNotes(priorNotes, combined?.prior?.combined, cleanPhysicalCondition(refMilestone?.notes) || 'No earlier check to compare with.')}
            </div>
          </div>
        )}
        <div className="rounded-2xl bg-accent/10 p-4">
          <p className="text-sm font-bold text-accent-ink">
            {isWeek ? 'This week' : sameMonth ? 'End of month' : 'This month'}, Week {milestone.week}, {dayMonth(milestone.date)}
          </p>
          <p className="text-[26px] font-extrabold tabular-nums">
            {pct1(currentClearance)}{' '}
            <span className="text-sm font-semibold text-muted">
              {labels.verb}{secondarySub}
            </span>
          </p>
          {milestone.site_check?.decision === 'disputed' && (
            <p className="text-xs font-semibold text-warn-ink">
              Lead RTO site assessment · AI read {pct1(milestone.ai_clearance_percent ?? milestone.site_check.ai_value)}
            </p>
          )}
          <p className="mt-2 text-sm font-bold uppercase tracking-wide text-accent-ink">New work observed</p>
          <div className="mt-1 space-y-2 text-sm leading-relaxed">
            {renderNotes(currentNotes, combined?.current?.combined, cleanPhysicalCondition(milestone.notes) || 'Measured and verified from 3D site geometry.')}
          </div>
        </div>
      </div>
      {/* Lead RTO on site: on-site report and AI camera flags (live from Telegram); nothing when there are none */}
      {flags}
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
        title={`Camera footage, ${dayMonthYear(milestone.date)}`}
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
                <span className={tag}>{isDemolition ? 'Day 1, before demolition' : 'Day 1, starting point'}</span>
              </div>
              <figcaption className="mt-2 text-xs text-muted">
                Starting point, {c.clearance_pct != null ? `${round1(c.clearance_pct)}% cleared` : 'Day 1'},{' '}
                {c.camera_label?.replace(/\s*\(Baseline\)/i, '') || 'Before work started'}
              </figcaption>
            </figure>
          ) : (
            <figure key={c.camera_id}>
              <div className="relative aspect-video rounded-2xl overflow-hidden bg-ink">
                {showOverlay ? (
                  <video
                    key={`colored-${milestone.date}`}
                    src={resolveBackendUrl(`/media/clips/huntington/huntington_${milestone.date}_colored_web.mp4`)}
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
                  {dayMonth(milestone.date)}, {c.timestamp ? showTimestamp(c.timestamp).slice(11, 16) : '12:00'} shift video
                </span>
              </div>
              <figcaption className="mt-2 text-xs text-muted">
                <b className={c.included ? 'text-positive-ink' : 'text-warn-ink'}>{c.included ? 'Counted' : 'Left out'}</b>
                {c.clearance_pct != null ? `, ${round1(c.clearance_pct)}% cleared` : ''}, {c.camera_label}
                {zone === 'huntington' && colourOverlay && overlayMissing === milestone.date && ', no colour-overlay video for this week, showing raw footage'}
              </figcaption>
            </figure>
          )
        )}
        {offlineCameras.map((c) => (
          <figure key={c.camera_id}>
            <div className="relative aspect-video rounded-2xl overflow-hidden bg-ink">
              <CameraOfflinePlaceholder cameraLabel={c.camera_label} date={milestone.date} />
              <span className={tag}>{c.camera_label}</span>
            </div>
            <figcaption className="mt-2 text-xs text-muted">
              <b className="text-warn-ink">Camera offline</b>, left out of this reading
            </figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}

function ModelsCard({ zone, milestone, timelineMilestones, mode, previousMilestone }) {
  // Week 1 is the baseline, so a side-by-side against itself adds nothing: the comparison starts from week 2
  const hasStages = (zone === 'spidle' || zone === 'cambridge' || zone === 'huntington' || zone === 'civil') && Number(milestone?.week) > 1;
  const hasModel = SITES_WITH_MODELS.includes(zone) && milestone?.week;
  const hasVolumes = (zone === 'civil' || zone === 'huntington') && milestone?.week;
  if (!hasStages && !hasModel && !hasVolumes) return null;
  return (
    <section aria-label="3D models" className={`${CARD} space-y-4`}>
      <CardHead
        title={hasVolumes && !hasStages && !hasModel ? 'Ground volumes (estimates)' : '3D models (estimates)'}
        sub="Fitted to the site video. Hidden sides and rubble volumes are estimates, so use them as a guide, not a measurement."
      />
      {hasStages && zone === 'cambridge' && <CambridgeStageViewer milestoneDate={milestone.date} milestoneWeek={milestone.week} milestones={timelineMilestones} mode={mode} previousMilestone={previousMilestone} />}
      {hasStages && zone === 'spidle' && <SpidleStageViewer milestoneDate={milestone.date} mode={mode} previousMilestone={previousMilestone} />}
      {hasStages && zone === 'huntington' && <HuntingtonStageViewer milestoneDate={milestone.date} milestoneWeek={milestone.week} milestones={timelineMilestones} mode={mode} previousMilestone={previousMilestone} />}
      {hasStages && zone === 'civil' && <CivilStageViewer milestoneDate={milestone.date} milestoneWeek={milestone.week} milestones={timelineMilestones} mode={mode} previousMilestone={previousMilestone} />}
      {hasModel && (
        <Suspense fallback={null}>
          <ModelViewer zone={zone} week={milestone.week} date={milestone.date} />
        </Suspense>
      )}
      {hasVolumes && zone === 'civil' && <CivilVolumetricsPanel week={milestone.week} />}
      {hasVolumes && zone === 'huntington' && <HuntingtonVolumetricsPanel week={milestone.week} />}
    </section>
  );
}

function TrendCard({ series, events, flags = { data: [], error: null } }) {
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
  // Lead RTO flags (Supabase), stacked under the event dots of the same week; green once resolved
  const flagged = flags.data.filter((f) => indexOfDate(f.week_date) >= 0);
  const stackAt = {};
  marked.forEach((e) => { stackAt[e.date] = (stackAt[e.date] || 0) + 1; });
  const flagDots = flagged.map((f) => {
    const k = stackAt[f.week_date] || 0;
    stackAt[f.week_date] = k + 1;
    return { f, cy: 8 + k * 13 };
  });
  return (
    <section aria-label="Progress over this period" className={`${CARD} h-full`}>
      <CardHead
        title="Progress over this period"
        info="% cleared at each weekly check in this period. Amber and red dots above a week mark something to look at (hover them). Square markers are the Lead RTO's flags: red open, amber in progress, green resolved."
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
              {pct1(p.clearance_percent)}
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
        {flagDots.map(({ f, cy }) => (
          <rect key={`flag-${f.id}`} x={x(indexOfDate(f.week_date)) - 5} y={cy - 5} width="10" height="10" rx="2" fill={flagColor(f)}>
            <title>{`#${f.id} ${f.status}: ${f.message}`}</title>
          </rect>
        ))}
      </svg>
      {series.some((p) => !p.in_period) && <p className="mt-1 text-xs text-muted">White dot: the week before this period, for comparison</p>}
    </section>
  );
}

function ReliabilityCard({ stats, zone, geometry }) {
  const labels = domainLabels(zone);
  const accuracyNote = geometry?.ci_pct
    ? `±${geometry.ci_pct}% CI, no LiDAR`
    : geometry?.silhouette_iou
      ? `silhouette IoU ${geometry.silhouette_iou}`
      : labels.sourceNote;
  const rows = [
    ['3D measurement engine', labels.sourceLabel, accuracyNote, false],
    ['Cameras disagreed', stats.disputes, `avg gap ${stats.average_spread_pct}%`, stats.disputes > 0],
    ['Weeks with only one camera', `${stats.single_source_milestones} of ${stats.milestones}`, null, false],
    ['Views left out', stats.occluded_readings, 'blocked or site not in view', false],
  ];
  return (
    <section aria-label="How reliable is this reading" className={`${CARD} h-full`}>
      <CardHead title="How reliable is this reading?" info="3D geometry provenance and camera health checks behind the numbers above." />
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
  // Reload the period's figures when a Lead RTO site check changes (it can replace a week's progress)
  const checkKey = milestones
    .filter((m) => m.site_check)
    .map((m) => `${m.week}:${m.site_check.decision}:${m.site_check.created_at}`)
    .join('|');
  const insights = useRequest(query ? `/api/insights?${query}${checkKey ? `&checks=${encodeURIComponent(checkKey)}` : ''}` : null);
  const baselines = useRequest(zone ? `/api/baselines?zone=${encodeURIComponent(zone)}` : '/api/baselines');
  const narrative = useRequest(query ? `/api/insights/narrative?${query}` : null);

  const milestone = milestones[weekIndex];
  const siteFlags = useSiteFlags(zone);

  // Deep link from the Monthly payment "View evidence" button: scroll to the week/month comparison.
  // `insights.data` is in the deps because the section only renders once the insights request resolves.
  useEffect(() => {
    if (window.location.hash !== '#progress-comparison') return;
    document.getElementById('progress-comparison')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [milestone?.date, mode, insights.data]);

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

  // One AI-merged note per side, only for sites with more than one configured camera (Zone 1)
  const hasMultipleCameras = milestoneCameras.filter((c) => !isBaseline(c)).length > 1;
  const cameraBriefingQuery =
    hasMultipleCameras && milestone
      ? `zone=${encodeURIComponent(zone)}&current=${milestone.date}&compare=${mode}${refMilestone ? `&reference=${refMilestone.date}` : ''}`
      : '';
  const cameraBriefing = useRequest(cameraBriefingQuery ? `/api/insights/camera-briefing?${cameraBriefingQuery}` : null);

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
    const low = f.comparison.toLowerCase().trim();
    if (['baseline reference.', 'baseline reference', 'baseline.', 'baseline frame.'].includes(low)) return false;
    if (low.startsWith('no frame from a ') || low.startsWith('no prior ')) return false;
    return true;
  });

  // The selected period (one week, or the weeks of a month) for the On site store
  const periodKey = data ? data.series.filter((p) => p.in_period).map((p) => p.date).join(',') : '';
  const periodDates = useMemo(() => (periodKey ? periodKey.split(',') : []), [periodKey]);
  const periodWeeks = useMemo(
    () => milestones.filter((m) => periodDates.includes(m.date)).map((m) => m.week),
    [milestones, periodDates],
  );
  const checkedKey = milestones.filter((m) => m.site_check && periodDates.includes(m.date)).map((m) => `${m.week}:${m.site_check.created_at}`).join('|');
  const periodChecked = useMemo(
    () => milestones.filter((m) => m.site_check && periodDates.includes(m.date)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [checkedKey],
  );

  if (timeline.loading) return <div className={`${CARD} text-sm text-muted`}>Loading timeline…</div>;
  if (timeline.error) return <ErrorBox title="Timeline unavailable" error={timeline.error} />;

  const refLabel = refMilestone
    ? mode === 'month'
      ? `a month earlier (Week ${refMilestone.week}, ${dayMonth(refMilestone.date)})`
      : `Week ${refMilestone.week}, ${dayMonth(refMilestone.date)}`
    : null;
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
        progress={zoneProgress(timeline.data)}
      />

      {insights.error && <ErrorBox title="Insights unavailable" error={insights.error} />}
      {insights.loading && (
        <div role="status" className={`${CARD} text-sm text-muted`}>
          Loading insights…
        </div>
      )}

      {data && milestone && (
        <OnSiteProvider
          zone={zone}
          title={mode === 'month' ? monthLabel(month) : `Week ${milestone.week} · ${dayMonth(milestone.date)}`}
          weeks={periodWeeks}
          dates={periodDates}
          checked={periodChecked}
          flags={siteFlags}
        >
          {/* 1. The answer first: summary and what changed */}
          <div className="grid grid-cols-12 gap-4">
            <div className="col-span-12 xl:col-span-5">
              <SummaryCard
                title={mode === 'month' ? `${monthLabel(month)} at a glance` : `Week ${milestone.week} at a glance`}
                mode={mode}
                narrative={narrative}
                stats={data.stats}
                compareText={compareText}
                verdict={milestone.verdict}
                strata={strata}
                zone={zone}
                geometry={milestone.geometry || insightMilestone?.geometry}
              />
            </div>
            <div className="col-span-12 xl:col-span-7">
              <WhatChangedCard
                mode={mode}
                zone={zone}
                milestone={milestone}
                refMilestone={refMilestone}
                priorClearance={priorClearance}
                currentClearance={currentClearance}
                changeVsRef={changeVsRef}
                scrapingPct={milestone.surface_scraped_pct ?? 0}
                comparisons={comparisons}
                geometry={milestone.geometry || insightMilestone?.geometry}
                cameraBriefing={cameraBriefing}
                flags={<OnSitePanel />}
              />
            </div>
          </div>

          {/* 2. The evidence: video, before/after, 3D */}
          <FootageCard milestone={milestone} cameras={footageCameras} offlineCameras={offlineCameras} isDemolition={isDemolition} onOpenCameras={onOpenCameras} zone={zone} />
          <ModelsCard zone={zone} milestone={milestone} timelineMilestones={milestones} mode={mode} previousMilestone={refMilestone} />

          {/* Huntington only: compact weekly soil layers breakdown */}
          {zone === 'huntington' && milestones.length > 0 && (
            <SoilLayersCard milestones={milestones} latestWeek={milestones[milestones.length - 1].week} onOpenWeek={onSelectDate} />
          )}

          {/* 3. Trend and how reliable the reading is */}
          <div className="grid grid-cols-12 gap-4">
            <div className="col-span-12 xl:col-span-8">
              <TrendCard series={data.series} events={data.events} flags={siteFlags} />
            </div>
            <div className="col-span-12 xl:col-span-4">
              <ReliabilityCard stats={data.stats} zone={zone} geometry={milestone.geometry || insightMilestone?.geometry} />
            </div>
          </div>
        </OnSiteProvider>
      )}
    </div>
  );
}
