import React, { useEffect, useMemo, useRef, useState } from 'react';
import { resolveBackendUrl } from '../api';
import {
  Building2,
  Layers,
  TrendingUp,
  ShieldCheck,
  RefreshCw,
  Camera,
  Video,
  Shovel,
  TreePine,
  AlertTriangle,
  ArrowRight,
  Calendar,
  CheckCircle2,
  Eye,
  Compass,
} from 'lucide-react';
import BeforeAfterSlider from './BeforeAfterSlider';
import ClipPlayer from './ClipPlayer';
import CameraOfflinePlaceholder from './CameraOfflinePlaceholder';
import ErrorBox from './ErrorBox';
import HuntingtonStageViewer from './HuntingtonStageViewer';
import CambridgeStageViewer from './CambridgeStageViewer';
import SpidleStageViewer from './SpidleStageViewer';
import { lazy, Suspense } from 'react';
import { SITES_WITH_MODELS } from '../constants/siteModels';
import CivilVolumetricsPanel from './CivilVolumetricsPanel';
import HuntingtonVolumetricsPanel from './HuntingtonVolumetricsPanel';

/**
 * UnifiedMilestoneVerification
 * 
 * Order of sections:
 * 1. Header (Date, Verdict, Re-run)
 * 2. Recorded Camera Footage (Playable Shift Clips) at the top
 * 3. Executive Headline Banner
 * 4. Side-by-Side Progress Comparison (Previous Week/Month vs Current Week/Month)
 * 5. Before vs Now Visual Slider
 * 6. Action Footer (Forensic Seek)
 */
// The 3D library is large, so the viewer is loaded only when a site with models is shown
const ModelViewer = lazy(() => import('./ModelViewer'));

export default function UnifiedMilestoneVerification({
  milestone,
  timelineMilestones = [],
  baselineCameras = [],
  zone = 'civil',
  mode = 'week',
  insightsData,
  narrativeState,
  onRegenerate,
  onOpenCameras,
}) {
  const isDemolition = zone === 'spidle' || zone === 'cambridge';
  const [useColoredVideo, setUseColoredVideo] = useState(true);

  // Active milestone and camera data
  const milestoneCameras = milestone?.cameras || [];

  // Live monitoring cameras only (strictly excluding day-1 baseline reference anchors)
  const liveMonitoringCameras = useMemo(() => {
    return milestoneCameras.filter(
      (c) => c.status === 'ACTIVE' && !c.is_baseline && !c.camera_id?.endsWith('_baseline')
    );
  }, [milestoneCameras]);

  // Displayed camera cards for the top visual footage grid:
  // For single-camera sites (e.g. Spidle Hall demolition), ensures the Day 1 baseline reference image
  // is placed on the LEFT side, while the active recorded shift video clip is on the RIGHT side.
  const displayedCameras = useMemo(() => {
    let active = milestoneCameras.filter((c) => c.status === 'ACTIVE');

    // If single camera site and no baseline camera in milestone.cameras, check baselineCameras prop
    const hasBaseline = active.some((c) => c.is_baseline || c.camera_id?.endsWith('_baseline'));
    if (!hasBaseline && active.length === 1 && baselineCameras && baselineCameras.length > 0) {
      const match = baselineCameras.find((b) => b.camera_id === active[0].camera_id) || baselineCameras[0];
      if (match) {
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
    }

    // Sort baseline to the left (first)
    return [...active].sort((a, b) => {
      const aBase = Boolean(a.is_baseline || a.camera_id?.endsWith('_baseline'));
      const bBase = Boolean(b.is_baseline || b.camera_id?.endsWith('_baseline'));
      if (aBase !== bBase) return aBase ? -1 : 1;
      return 0;
    });
  }, [milestoneCameras, baselineCameras, isDemolition]);

  const offlineCameras = milestoneCameras.filter((c) => c.status !== 'ACTIVE');

  // Milestone lookup for previous milestone
  const milestoneIndex = useMemo(() => {
    if (!timelineMilestones || !milestone) return -1;
    return timelineMilestones.findIndex((m) => m.date === milestone.date);
  }, [timelineMilestones, milestone]);

  const prevWeekMilestone = useMemo(() => {
    if (milestoneIndex > 0) {
      return timelineMilestones[milestoneIndex - 1];
    }
    return null;
  }, [timelineMilestones, milestoneIndex]);

  const prevMonthMilestone = useMemo(() => {
    if (milestoneIndex <= 0) return null;
    const curDate = new Date(milestone.date);
    for (let i = milestoneIndex - 1; i >= 0; i--) {
      const d = new Date(timelineMilestones[i].date);
      const diffDays = (curDate - d) / (1000 * 60 * 60 * 24);
      if (diffDays >= 25) {
        return timelineMilestones[i];
      }
    }
    return timelineMilestones[0];
  }, [timelineMilestones, milestoneIndex, milestone]);

  const refMilestone = mode === 'week' ? prevWeekMilestone : prevMonthMilestone;

  // Find corresponding insight milestone from insightsData for change vs reference
  const insightMilestone = useMemo(() => {
    if (!insightsData?.milestones) return null;
    return (
      insightsData.milestones.find((m) => m.date === milestone?.date) ||
      insightsData.milestones[insightsData.milestones.length - 1]
    );
  }, [insightsData, milestone]);

  // Quantitative values
  const currentClearance = milestone?.clearance_percent ?? 0;
  const scrapingPct = milestone?.surface_scraped_pct ?? 0;
  const treesBoxed = milestone?.trees_boxed ?? 0;

  // Comparison metrics
  const changeVsRef =
    insightMilestone?.change_vs_reference ??
    (refMilestone ? roundToOne(currentClearance - refMilestone.clearance_percent) : null);

  const priorClearance =
    refMilestone?.clearance_percent ??
    (changeVsRef != null ? Math.max(0, currentClearance - changeVsRef) : null);

  const priorDate = refMilestone?.date || (mode === 'week' ? 'Previous Week' : '1 Month Earlier');
  const priorWeekNum = refMilestone?.week;

  // Frame comparisons for active cameras (STRICTLY filter out dummy 'Baseline reference.' probes)
  const cameraComparisons = useMemo(() => {
    const sourceFrames =
      insightMilestone?.frames && insightMilestone.frames.length > 0
        ? insightMilestone.frames
        : liveMonitoringCameras.map((c) => ({
            camera_id: c.camera_id,
            camera_label: c.camera_label,
            comparison:
              mode === 'week'
                ? c.change_since_previous_week
                : c.change_since_previous_month || c.change_since_previous_week,
            is_baseline: false,
          }));

    return sourceFrames.filter((f) => {
      if (!f.comparison) return false;
      if (f.is_baseline || f.camera_id?.endsWith('_baseline')) return false;
      const lower = f.comparison.toLowerCase().trim();
      if (lower === 'baseline reference.' || lower === 'baseline reference' || lower === 'baseline.') return false;
      return true;
    });
  }, [insightMilestone, liveMonitoringCameras, mode]);

  // Deep link from the Monthly payment "View evidence" button: scroll to the comparison.
  const comparisonRef = useRef(null);
  useEffect(() => {
    if (window.location.hash === '#progress-comparison' && comparisonRef.current) {
      comparisonRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [milestone?.date]);

  if (!milestone) return null;

  const totalVideoCards = displayedCameras.length + offlineCameras.length;

  return (
    <article
      aria-label="RTO Milestone Progress & Verification Console"
      className="bg-panel border border-line rounded-xl p-5 md:p-6 space-y-5 shadow-sm"
    >
      {/* 1. Header Bar: Title, Milestone Tag, Arbiter Verdict & Re-run */}
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-line">
        <div className="flex items-center gap-2.5">
          {isDemolition ? (
            <Building2 className="w-5 h-5 text-accent" />
          ) : (
            <Layers className="w-5 h-5 text-accent" />
          )}
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-ink">
                {isDemolition ? 'Demolition Teardown & Site Verification' : 'Site Clearance Progress Verification'}
              </h2>
              <span className="text-[11px] font-mono font-bold px-2 py-0.5 rounded border border-line bg-canvas text-muted uppercase">
                {mode === 'month' ? `Month-end · Week ${milestone.week} · ${milestone.date}` : `Week ${milestone.week} · ${milestone.date}`}
              </span>
            </div>
            <p className="text-xs text-muted mt-0.5">
              Verified ground truth from fixed-camera vision measurement and video footage
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* Arbiter verdict badge */}
          <span
            className={`inline-flex items-center gap-1.5 text-xs font-mono font-bold px-2.5 py-1 rounded border uppercase ${
              milestone.verdict === 'CONCURRENT_AGREEMENT'
                ? 'bg-forest/10 text-forest border-forest/30'
                : milestone.verdict === 'DISPUTE'
                ? 'bg-critical/10 text-critical border-critical/30'
                : 'bg-muted/10 text-muted border-line'
            }`}
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            {milestone.verdict ? milestone.verdict.replace(/_/g, ' ') : 'VERIFIED'}
          </span>

          {narrativeState?.data && (
            <button
              onClick={onRegenerate}
              className="flex items-center gap-1.5 text-xs font-mono text-muted hover:text-ink px-2 py-1 rounded border border-line bg-canvas transition"
              title="Re-run synthesis from stored measurements"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Re-run
            </button>
          )}
        </div>
      </div>

      {/* 2. Recorded Camera Footage & Baseline Visual Comparison */}
      <section aria-label="Recorded Camera Shift Footage" className="space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Video className="w-4 h-4 text-accent" />
            <h3 className="text-xs font-mono font-semibold text-ink uppercase tracking-wider">
              {displayedCameras.some((c) => c.is_baseline || c.camera_id?.endsWith('_baseline'))
                ? `Visual Footage & Baseline Reference (${milestone.date})`
                : `Recorded Camera Footage (${milestone.date})`}
            </h3>
          </div>
          {zone === 'huntington' ? (
            <div className="inline-flex rounded-lg border border-line bg-canvas p-0.5 text-[11px] font-mono">
              <button
                type="button"
                onClick={() => setUseColoredVideo(true)}
                className={`px-2.5 py-1 rounded-md transition-colors ${
                  useColoredVideo
                    ? 'bg-accent text-white font-bold shadow-sm'
                    : 'text-muted hover:text-ink'
                }`}
              >
                Multi-Color Overlay
              </button>
              <button
                type="button"
                onClick={() => setUseColoredVideo(false)}
                className={`px-2.5 py-1 rounded-md transition-colors ${
                  !useColoredVideo
                    ? 'bg-panel text-ink font-bold shadow-sm'
                    : 'text-muted hover:text-ink'
                }`}
              >
                Raw Footage
              </button>
            </div>
          ) : (
            <span className="text-[11px] font-mono text-muted">
              {displayedCameras.some((c) => c.is_baseline || c.camera_id?.endsWith('_baseline'))
                ? 'Day 1 baseline reference (left) vs. 5.5-second shift time-lapse video (right)'
                : 'Press play on any camera to watch the 5.5-second shift time-lapse video'}
            </span>
          )}
        </div>

        <div className={`grid ${totalVideoCards > 1 ? 'grid-cols-1 md:grid-cols-2' : 'grid-cols-1 max-w-2xl mx-auto'} gap-3`}>
          {displayedCameras.map((c) => {
            const isBase = Boolean(c.is_baseline || c.camera_id?.endsWith('_baseline'));

            if (isBase) {
              return (
                <figure key={c.camera_id} className="space-y-1.5">
                  <div className="relative aspect-video rounded-lg overflow-hidden bg-ink border border-line group">
                    <img
                      src={c.frame_url || c.baseline_frame_url}
                      alt={c.camera_label || 'Day 1 Baseline Reference'}
                      className="w-full h-full object-cover"
                    />
                    <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none flex items-center gap-1">
                      <Compass className="w-3 h-3 text-accent" />
                      {isDemolition ? 'Day 1 Pre-Demolition Reference' : 'Baseline Reference'}
                    </span>
                    <span className="absolute top-2 right-2 bg-accent/90 text-white text-[10px] font-mono px-2 py-0.5 rounded font-bold uppercase pointer-events-none">
                      Baseline Anchor
                    </span>
                  </div>
                  <figcaption className="text-[11px] text-muted flex items-center justify-between font-mono">
                    <span>
                      <span className="text-accent font-semibold">Baseline Anchor</span>
                      {' · '}
                      {c.clearance_pct != null ? `${c.clearance_pct.toFixed(1)}% initial anchor` : 'Day 1'}
                    </span>
                    <span>{c.camera_label?.replace(/\s*\(Baseline\)/i, '') || 'Pre-Demolition State'}</span>
                  </figcaption>
                </figure>
              );
            }

            return (
              <figure key={c.camera_id} className="space-y-1.5">
                <div className="relative aspect-video rounded-lg overflow-hidden bg-ink border border-line">
                  {zone === 'huntington' && useColoredVideo ? (
                    <video
                      key={`colored-${milestone.date}`}
                      src={resolveBackendUrl(`/media/clips/huntington/huntington_${milestone.date}_colored_web.mp4`)}
                      poster={c.frame_url}
                      controls
                      autoPlay
                      muted
                      playsInline
                      aria-label={`${c.camera_label} Multi-Color Classified Video`}
                      className="absolute inset-0 w-full h-full object-cover bg-ink"
                    />
                  ) : (
                    <ClipPlayer
                      date={milestone.date}
                      cameraId={c.camera_id}
                      poster={c.frame_url}
                      label={c.camera_label}
                    />
                  )}
                  <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
                    {c.camera_label} · {c.timestamp ? c.timestamp.slice(11, 19) : '12:00:00'}
                  </span>
                </div>
                <figcaption className="text-[11px] text-muted flex items-center justify-between font-mono">
                  <span>
                    <span className={c.included ? 'text-forest font-semibold' : 'text-warn font-semibold'}>
                      {c.included ? 'Counted' : 'Excluded'}
                    </span>
                    {' · '}
                    {c.clearance_pct != null ? `${c.clearance_pct.toFixed(1)}% cleared` : ''}
                  </span>
                  <span>{c.camera_label}</span>
                </figcaption>
              </figure>
            );
          })}

          {offlineCameras.map((c) => (
            <figure key={c.camera_id} className="space-y-1.5">
              <div className="relative aspect-video rounded-lg overflow-hidden bg-ink border border-line">
                <CameraOfflinePlaceholder
                  cameraLabel={c.camera_label}
                  date={milestone.date}
                  detail={c.exclusion_detail}
                />
                <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
                  {c.camera_label}
                </span>
              </div>
              <figcaption className="text-[11px] text-muted flex items-center justify-between font-mono">
                <span className="text-critical font-semibold uppercase">
                  CAMERA OFFLINE
                </span>
                <span>{c.camera_label}</span>
              </figcaption>
            </figure>
          ))}
        </div>
      </section>


      {/* Huntington only: week 1 bare site next to the earthworks model for this milestone */}
      {zone === 'huntington' && <HuntingtonStageViewer milestoneDate={milestone.date} milestoneWeek={milestone.week} baselineDate={timelineMilestones[0]?.date} />}

      {/* Cambridge only: week 1 intact building next to the demolition model for this milestone */}
      {zone === 'cambridge' && <CambridgeStageViewer milestoneDate={milestone.date} milestoneWeek={milestone.week} baselineDate={timelineMilestones[0]?.date} />}

      {/* Spidle only: stage 1 intact building next to the stage closest to this milestone */}
      {zone === 'spidle' && <SpidleStageViewer milestoneDate={milestone.date} />}

      {/* Loading & Error States for Synthesis */}
      {narrativeState?.loading && (
        <div role="status" className="space-y-2 py-1 animate-pulse">
          <div className="h-4 bg-line rounded w-3/4" />
          <div className="h-3 bg-line rounded w-full" />
          <p className="text-xs text-muted font-mono">Synthesizing briefing from measurements…</p>
        </div>
      )}
      {narrativeState?.error && (
        <ErrorBox title="Synthesis briefing unavailable" error={narrativeState.error} />
      )}

      {/* 2b. 3D model of the site for this week (sites with stored models) */}
      {SITES_WITH_MODELS.includes(zone) && milestone?.week && (
        <Suspense fallback={null}>
          <ModelViewer zone={zone} week={milestone.week} date={milestone.date} />
        </Suspense>
      )}

      {/* 2c. Optical DEM volumetrics & 2D Cut/Fill Map (Zone 1 Civil & Zone 4 Huntington) */}
      {zone === 'civil' && milestone?.week && (
        <CivilVolumetricsPanel week={milestone.week} />
      )}
      {zone === 'huntington' && milestone?.week && (
        <HuntingtonVolumetricsPanel week={milestone.week} />
      )}

      {/* 3. Executive Headline */}
      {narrativeState?.data?.headline && (
        <div className="bg-canvas/60 p-3 rounded-lg border border-line/70">
          <p className="text-sm font-semibold text-ink leading-snug">
            {narrativeState.data.headline}
          </p>
        </div>
      )}

      {/* 4. In-Depth Side-by-Side Comparison: Previous Week/Month vs Current Week/Month */}
      <section
        id="progress-comparison"
        ref={comparisonRef}
        aria-label="Side-by-side progress comparison"
        className="rounded-lg border border-accent/25 bg-accent/5 p-4 space-y-3 pt-3 border-t border-line"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-accent/20">
          <div className="flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-accent" />
            <h3 className="text-xs font-mono font-semibold text-accent uppercase tracking-wider">
              Side-by-Side Progress Comparison ({mode === 'week' ? 'Week-over-Week' : 'Month-over-Month'})
            </h3>
          </div>

          {/* Central Velocity Delta Badge */}
          <div className="flex items-center gap-2 font-mono text-xs">
            <span className="text-muted">Net Gain:</span>
            <span className="px-2 py-0.5 rounded bg-forest/15 border border-forest/30 text-forest font-bold">
              {changeVsRef != null
                ? `${changeVsRef > 0 ? '+' : ''}${changeVsRef.toFixed(1)} pts`
                : 'Baseline Week'}
            </span>
            <span className="text-muted">
              ({priorClearance != null ? `${priorClearance.toFixed(1)}%` : '0%'} ➔ {currentClearance.toFixed(1)}%)
            </span>
          </div>
        </div>

        {/* Two-Column Side-by-Side Cards */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {/* Left Card: Previous Week / Month */}
          <div className="bg-panel border border-line rounded-lg p-3.5 space-y-2">
            <div className="flex items-center justify-between pb-1.5 border-b border-line/60">
              <span className="text-xs font-mono font-semibold text-muted uppercase flex items-center gap-1.5">
                <Calendar className="w-3.5 h-3.5" />
                {mode === 'week' ? 'Previous Week' : 'Previous Month Benchmark'}
              </span>
              <span className="text-[11px] font-mono text-muted">
                {priorWeekNum ? `Week ${priorWeekNum} · ` : ''}{priorDate}
              </span>
            </div>

            <div className="flex items-baseline justify-between">
              <div>
                <span className="text-[10px] uppercase font-mono text-muted block">Clearance Status</span>
                <span className="text-2xl font-bold text-ink">
                  {priorClearance != null ? `${priorClearance.toFixed(1)}%` : '—'}
                </span>
              </div>
              <span className="text-[11px] font-mono text-muted bg-canvas px-2 py-0.5 rounded border border-line">
                Benchmark Point
              </span>
            </div>

            <div className="pt-2 border-t border-line/60 space-y-1.5">
              <span className="text-xs font-mono font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5">
                <Eye className="w-3.5 h-3.5 text-muted" />
                Physical Site Condition
              </span>
              <div className="p-3 rounded-lg bg-canvas/80 border border-line text-[14.5px] text-ink leading-relaxed font-sans shadow-2xs">
                {cleanPhysicalCondition(refMilestone?.notes) ||
                  `Site condition prior to this milestone (${priorDate}).`}
              </div>
            </div>
          </div>

          {/* Right Card: Current Week / Month */}
          <div className="bg-panel border border-accent/40 rounded-lg p-3.5 space-y-2.5 shadow-xs">
            <div className="flex items-center justify-between pb-1.5 border-b border-accent/20">
              <span className="text-xs font-mono font-semibold text-accent uppercase flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5" />
                {mode === 'week' ? 'Current Week' : 'Current Month'}
              </span>
              <span className="text-[11px] font-mono text-muted">
                Week {milestone.week} · {milestone.date}
              </span>
            </div>

            <div className="flex items-baseline justify-between">
              <div>
                <span className="text-[10px] uppercase font-mono text-muted block">Measured Clearance</span>
                <div className="flex items-baseline gap-1.5">
                  <span className="text-2xl font-bold text-accent">{currentClearance.toFixed(1)}%</span>
                  {changeVsRef != null && (
                    <span className="text-xs font-bold text-forest font-mono">
                      (+{changeVsRef.toFixed(1)} pts)
                    </span>
                  )}
                </div>
              </div>
              <div className="text-right font-mono text-[11px]">
                <span className="text-muted block text-[10px] uppercase">
                  {isDemolition ? 'Debris / Scraping' : 'Surface Scraped'}
                </span>
                <span className="font-semibold text-ink">{scrapingPct.toFixed(1)}%</span>
              </div>
            </div>

            {/* Camera-Verified Physical Changes (High contrast, readable font) */}
            <div className="pt-2 border-t border-accent/20 space-y-1.5">
              <span className="text-xs font-mono font-semibold text-accent uppercase tracking-wider flex items-center gap-1.5">
                <Camera className="w-3.5 h-3.5 text-accent" />
                Camera-Verified Physical Changes
              </span>
              <div className="p-3 rounded-lg bg-canvas border-l-3 border-accent text-[14.5px] text-ink leading-relaxed font-sans shadow-2xs space-y-2">
                {cameraComparisons.length > 0 ? (
                  cameraComparisons.map((c) => (
                    <p key={c.camera_id} className="leading-relaxed">
                      {liveMonitoringCameras.length > 1 && (
                        <span className="inline-block text-[11px] font-semibold text-accent font-mono bg-accent/10 border border-accent/25 px-1.5 py-0.5 rounded mr-1.5 uppercase">
                          {c.camera_label?.replace(/\s*\([^)]*\)/g, '') || c.camera_id}
                        </span>
                      )}
                      {cleanCameraComparison(c.comparison)}
                    </p>
                  ))
                ) : (
                  <p className="leading-relaxed">
                    {cleanPhysicalCondition(milestone.notes) || 'Measured and verified from active site cameras.'}
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 5. Visual Evidence: Before vs Now Comparison Slider */}
      {Number(milestone.week) > 1 && (
        <section aria-label="Visual Progress Comparison Slider" className="space-y-2 pt-2 border-t border-line">
          <BeforeAfterSlider
            milestone={milestone}
            baselineCameras={baselineCameras}
            zone={zone}
          />
        </section>
      )}

      {/* 6. Action Footer: Daily Forensic Seek */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-line">
        <div className="flex items-center gap-2">
          <button
            onClick={() => onOpenCameras(milestone.date)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-canvas border border-line text-xs font-medium hover:bg-line transition"
          >
            <Camera className="w-3.5 h-3.5" /> Daily forensic seek
          </button>
        </div>

        <p className="text-[11px] font-mono text-muted">
          Milestone: {milestone.date} · Verdict: {milestone.verdict || 'SINGLE_SOURCE'}
        </p>
      </div>
    </article>
  );
}

function roundToOne(n) {
  return Math.round(n * 10) / 10;
}

/**
 * Strips leading camera sensor and percentage metadata from milestone reasoning,
 * leaving only the physical on-ground clearance observations.
 */
function cleanPhysicalCondition(text = '') {
  if (!text) return '';
  return text
    .replace(/^(Single|Two|Three|\d+)\s+[^.]+monitoring[^.]*\.\s*/i, '')
    .replace(/^(Demolition|Clearance|Site)?\s*progress\s+measured\s+at\s+[\d.]+%?[^.]*\.\s*/i, '')
    .trim();
}

/**
 * Strips bracketed camera headers (e.g. `[Spidle Hall Demolition (Current)]: `)
 * from pre-composed camera comparison text.
 */
function cleanCameraComparison(text = '') {
  if (!text) return '';
  return text.replace(/^\[.*?\]:\s*/, '').trim();
}
